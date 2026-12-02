"""One entry point for the standalone generic decoration workflow.

Default: CPU capacity only. Remote work requires --allow-paid explicitly.
An existing artwork can be fitted without API access using --artwork.
"""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys

from PIL import Image
import engine as e
from report import ocr

HERE=Path(__file__).resolve().parent


def repair_component(source,problem,failed):
    protected={c.id for c in source.components if c.role=='media' and not c.paragraphs}
    issues=[r['component_id'] for key in ('plot_reading_surface_checks','contrast_by_component')
        for r in failed.get(key,[]) if not r['passed'] and r['component_id'] not in protected]
    if issues:return issues[0]
    if problem.get('component') and problem['component'] not in protected:return problem['component']
    counts={key:value for key,value in problem.get('component_candidate_counts',{}).items() if key not in protected}
    return min(counts,key=counts.get) if counts else None


def legacy_main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--registry',type=Path)
    p.add_argument('--scaffold',type=Path)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--policy',type=Path,default=HERE/'policy.json')
    p.add_argument('--artwork',type=Path)
    p.add_argument('--artwork-review',type=Path,help='Explicit, image-hashed visual review of an OCR false positive.')
    p.add_argument('--allow-paid',action='store_true')
    p.add_argument('--skip-refinements',action='store_true')
    p.add_argument('--require-refinements',action='store_true',help='Reject an incomplete refinement sequence; do not export the earlier stage.')
    a=p.parse_args(); root=a.output.resolve(); root.mkdir(parents=True,exist_ok=False)
    common=['--source',str(a.source.resolve()),'--policy',str(a.policy.resolve())]
    if a.registry: common+=['--registry',str(a.registry.resolve())]
    if a.scaffold: common+=['--scaffold',str(a.scaffold.resolve())]
    registry=['--registry',str(a.registry.resolve())] if a.registry else []
    history=[]
    def command(label,args):
        child=[sys.executable,'-X','utf8',*map(str,args)]
        with (root/(label+'.log')).open('w',encoding='utf-8') as stream:
            result=subprocess.run(child,stdout=stream,stderr=subprocess.STDOUT,timeout=600)
        history.append(dict(stage=label,returncode=result.returncode,command=child))
        e.write(root/'execution_history.json',history)
        return result.returncode==0
    capacity=root/'00_capacity'
    if not command('capacity',[HERE/'run.py','preflight',*common,'--output',capacity]):
        e.write(root/'pipeline_status.json',dict(status='capacity_failed',paid_work_started=False)); return 2
    if not a.allow_paid and not a.artwork:
        e.write(root/'pipeline_status.json',dict(status='capacity_ready',paid_work_started=False,
            next_step='Review the blueprint, then explicitly allow paid work in a NEW output folder.'))
        print('Capacity ready. No remote API calls were made.'); return 0
    if a.artwork:
        artwork=a.artwork.resolve()
        e.write(root/'artwork_reuse.json',dict(source=str(artwork),image_sha256=e.sha(artwork.read_bytes()),new_image_calls=0))
    else:
        for stage in ('brief','artwork'):
            if not command(stage,[HERE/'workflow.py',stage,'--experiment',capacity,*registry]):
                e.write(root/'pipeline_status.json',dict(status=stage+'_failed')); return 2
        artwork=capacity/'artwork.png'
    artwork_check=ocr(artwork)
    if artwork_check['status']!='passed' and a.artwork_review:
        review=e.read(a.artwork_review)
        if review.get('image_sha256')!=e.sha(artwork.read_bytes()) or review.get('decision')!='false_positive' \
                or review.get('detected_strings')!=artwork_check['credible_detected_strings'] or not review.get('reviewer'):
            raise ValueError('OCR review is incomplete or does not match this exact artwork.')
        e.write(root/'artwork_visual_review.json',review)
        artwork_check.update(raw_ocr_status=artwork_check['status'],status='passed',
            acceptance_method='explicit_image_hashed_visual_false_positive_review')
    e.write(root/'artwork_ocr.json',artwork_check)
    if artwork_check['status']!='passed':
        e.write(root/'pipeline_status.json',dict(status='artwork_text_requires_review')); return 2
    current=root/'01_A'
    passed=command('native_A',[HERE/'run.py','fit',*common,'--artwork',artwork,'--output',current])
    if not passed and a.allow_paid:
        problem=e.read(current/'fit_report.json') if (current/'fit_report.json').exists() else {}
        failed=e.read(current/'validation_report.json') if (current/'validation_report.json').exists() else {}
        component=repair_component(e.load_source(a.source,a.registry,a.scaffold),problem,failed)
        if component and command('local_repair',[HERE/'workflow.py','cleanup','--experiment',capacity,*registry,'--artwork',artwork,'--component',component]):
            command('repair_color_matching',[HERE/'workflow.py','reblend','--experiment',capacity,'--artwork',artwork])
            repaired=capacity/'artwork_repaired_blended.png'
            if not repaired.exists(): repaired=capacity/'artwork_repaired.png'
            check=ocr(repaired); e.write(root/'repair_ocr.json',check)
            if check['status']=='passed':
                candidate=root/'02_A_repaired'
                passed=command('repaired_native_A',[HERE/'run.py','fit',*common,'--artwork',repaired,'--output',candidate])
                if passed: current=candidate
            else:
                e.write(root/'pipeline_status.json',dict(status='repair_artwork_text_requires_review',
                    artwork=str(repaired),image_sha256=e.sha(repaired.read_bytes()),simplified_fallback_used=False))
                return 2
    if not passed:
        e.write(root/'pipeline_status.json',dict(status='no_valid_native_composition',original_unchanged=True)); return 2
    warnings=[]
    if a.allow_paid and not a.skip_refinements:
        for stage,name in (('typography','03_typography_B'),('components','04_component_B')):
            candidate=root/name
            if command(stage,[HERE/'refine.py',stage,'--baseline',current,*registry,'--output',candidate]): current=candidate
            else:
                if a.require_refinements:
                    e.write(root/'pipeline_status.json',dict(status=stage+'_requires_correction',
                        simplified_fallback_used=False,final_exported=False,failed_stage=str(candidate)))
                    return 2
                warnings.append(stage+' did not pass; the last validated stage is retained.')
                break
    source=e.load_source(a.source,a.registry,a.scaffold); policy=e.read(current/'policy.json')
    plan=e.read(current/'fit_plan.json'); xml=e.SafeET.fromstring((current/'final_infographic.svg').read_bytes())
    audit=e.audit(source,plan,xml,policy,Image.open(current/'artwork.png').convert('RGB'))
    e.write(root/'independent_audit.json',audit)
    if audit['status']!='passed':
        e.write(root/'pipeline_status.json',dict(status='independent_validation_failed')); return 2
    destination=root/'final'; destination.mkdir()
    for name in ('final_infographic.svg','final_infographic.png','validation_report.json','fit_plan.json'):
        shutil.copy2(current/name,destination/name)
    e.write(root/'pipeline_status.json',dict(status='validated_draft',selected_stage=current.name,
        source_sha256=source.digest,canonical_record_count=audit['canonical_record_count'],warnings=warnings,
        human_aesthetic_review_required=True,platform_modified=False))
    (root/'index.html').write_text('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Validated infographic draft</title><main style="max-width:1300px;margin:24px auto;padding:16px;font:16px/1.5 system-ui"><h1>Validated infographic draft</h1><p>Technical validation passed. Human aesthetic and semantic review is still required.</p><p><a href="independent_audit.json">Independent audit</a> | <a href="pipeline_status.json">Execution status</a> | <a href="final/final_infographic.svg">SVG</a></p><a href="final/final_infographic.png"><img style="width:100%;height:auto" src="final/final_infographic.png" alt="Validated infographic draft"></a></main></html>',encoding='utf-8')
    print(dict(status='validated_draft',result=str(destination/'final_infographic.png'),warnings=warnings))
    return 0


def main():
    """The winning full-page/surface-reflow architecture is the default."""
    if '--legacy-refinements' in sys.argv:
        sys.argv.remove('--legacy-refinements')
        return legacy_main()
    from standard_pipeline import main as standard_main
    return standard_main()


if __name__=='__main__': raise SystemExit(main())
