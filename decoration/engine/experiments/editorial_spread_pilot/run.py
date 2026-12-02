"""Three complete expanded spreads; native content and checks stay local."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
import os
import shutil
import subprocess
import sys
import json
import numpy as np
from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from common import CASES,PIPELINE,source_cache,read,write,sha,now,preserve_inputs,verify_preservation


def plain(value):
    if isinstance(value,np.ndarray):return None
    if isinstance(value,np.generic):return value.item()
    if isinstance(value,Path):return str(value.resolve())
    if isinstance(value,dict):return {str(k):plain(v) for k,v in value.items() if not isinstance(v,np.ndarray) and not callable(v)}
    if isinstance(value,(list,tuple)):return [plain(v) for v in value]
    return value


def prepare_case(source,output,identity):
    from layout import plan_spread,frozen
    from art_direction import build_art_direction
    import native
    output=Path(output).resolve()
    protected=(Path(source).resolve(),PIPELINE/'outputs/automatic_20_cases_20261126_run06',PIPELINE/'outputs/nonblocking_20_cases_cpu_v1')
    if not output.is_relative_to(PIPELINE.parent) or any(output.is_relative_to(path.resolve()) for path in protected):
        raise ValueError('Pilot outputs must stay in the workspace and outside all protected prior runs.')
    cache=source_cache(source,identity);folder=output/'cases'/identity;folder.mkdir(parents=True,exist_ok=True)
    # Plan and brief reuse is bound to the verified source and native layout.
    plan_path=folder/'layout_plan.json'
    if plan_path.exists():
        plan=read(plan_path)
        if plan['source_svg_sha256']!=cache['source_svg_sha256']:raise ValueError('Prepared canonical source differs.')
    else:plan=plan_spread(cache,folder)
    if 'scenic_fraction' not in plan:plan['scenic_fraction']=plan['scenic_height_fraction'];write(plan_path,plan)
    direction_path=folder/'art_direction.json'
    if direction_path.exists():direction=read(direction_path)
    else:direction=build_art_direction(cache,plan,folder)
    original=folder/'original_layout.png'
    if not original.exists():
        source_obj,_,_,_=frozen._source(cache['source_svg'])
        frozen.e.raster(frozen.e.SafeET.fromstring(Path(cache['source_svg']).read_bytes()),source_obj.width,source_obj.height).convert('RGB').save(original)
    preflight=folder/'native_preflight'
    if not (preflight/'preflight_receipt.json').exists():
        prepared=native.prepare_foreground(cache,plan,direction,preflight)
        write(preflight/'preflight_receipt.json',plain(prepared))
    from image_backend import generate_spread
    generated=folder/'artwork/generation'
    generate_spread(identity,generated,folder/'layout_blueprint.png',folder/'image_prompt.txt',
                    (plan['width'],plan['height']),allow_paid=False)
    return cache,folder,plan,direction


def preserve_composition(folder):
    """Version only this pilot's CPU composition; never move artwork inputs."""
    folder=Path(folder).resolve();history=(folder/'composition_history').resolve()
    if not history.is_relative_to(folder):raise ValueError('Composition history leaves this pilot case.')
    history.mkdir(exist_ok=True)
    index=1
    while (history/f'revision_{index:02d}').exists():index+=1
    archive=(history/f'revision_{index:02d}').resolve()
    if not archive.is_relative_to(folder):raise ValueError('Composition archive leaves this pilot case.')
    archive.mkdir()
    names={'final_infographic.png','final_infographic.svg','report.json','manifest.json','native_composition.json',
           'expanded_reference.svg','native_style.json','material_artwork.png','adapted_artwork.png','safeguard_alpha.png',
           'initial_native_composite','browser','chromium_alpha','browser_validation.json','fit_plan.json',
           'canonical_preservation.json','independent_pixel_validation.json'}
    if (folder/'report.json').is_file():names.update(read(folder/'report.json').get('published_native_artifacts',[]))
    protected_names={'artwork','layout_blueprint.png','layout_plan.json','stage_mask.png','art_direction.json','image_prompt.txt',
                     'original_layout.png','native_preflight','composition_history','cpu_compositions','execution.log'}
    moved={}
    for name in names:
        if Path(name).name!=name or name in protected_names:raise ValueError('A protected pilot input cannot enter CPU history.')
        source=(folder/name).resolve();target=(archive/name).resolve()
        if not source.is_relative_to(folder) or not target.is_relative_to(archive):raise ValueError('CPU history path leaves this pilot case.')
        if not source.exists():continue
        if target.exists():raise ValueError('A composition checkpoint must never be overwritten.')
        # Both absolute targets are verified inside the named new pilot case
        # before any recursive directory move. Earlier runs are never targets.
        shutil.move(str(source),str(target));moved[str(source)]=str(target)
    write(archive/'PATH_MAP.json',dict(reason='Preserved CPU composition before automatic local material/wash refinement.',
        created_at=now(),original_to_archived=moved,generated_artwork_moved=False,image_calls=0))
    return archive


def case_job(source,output,identity,*,allow_paid=False,compose_only=False):
    from image_backend import generate_spread,safe_error
    import native
    cache,folder,plan,direction=prepare_case(source,output,identity)
    if not allow_paid and not compose_only:return dict(case_id=identity,status='prepared_no_api_calls',image_calls=0)
    prior_complete=(folder/'manifest.json').is_file()
    if prior_complete:
        manifest=read(folder/'manifest.json')
        if not all((folder/name).is_file() and sha(folder/name)==expected for name,expected in manifest['files'].items()):
            raise ValueError('A completed pilot export changed; preserve it for inspection.')
        previous=read(folder/'report.json')
        if not compose_only and previous.get('composition_runtime_sha256')==sha(HERE/'native.py'):
            return previous
    generation_folder=folder/'artwork/generation';generation_error=None
    try:
        if compose_only:
            ledger=read(generation_folder/'image_calls.json')
            if len(ledger)!=1 or ledger[0].get('status')!='completed':raise ValueError('No completed single generation to compose.')
            generation=ledger[0]
            if sha(generation['artwork_path'])!=generation['artwork_sha256']:raise ValueError('Generated artwork changed.')
        else:
            generation=generate_spread(identity,generation_folder,folder/'layout_blueprint.png',folder/'image_prompt.txt',
                (plan['width'],plan['height']),allow_paid=True)
        artwork=Path(generation['artwork_path'])
    except Exception as error:
        # A failed or uncertain paid request is never submitted twice. Native
        # content still exports and the image-generation failure is explicit.
        generation_error=dict(error_type=type(error).__name__,error=safe_error(error))
        generation=read(generation_folder/'image_calls.json')[0] if (generation_folder/'image_calls.json').exists() else dict(status='not_dispatched')
        artwork=folder/'generation_failure_paper.png'
        color=direction['palette'].get('paper_hex','#F8F3E8')
        Image.new('RGB',(plan['width'],plan['height']),color).save(artwork)
    staging_root=(folder/'cpu_compositions').resolve()
    if not staging_root.is_relative_to(folder):raise ValueError('CPU staging leaves this pilot case.')
    staging_root.mkdir(exist_ok=True);number=1
    while (staging_root/f'composition_{number:02d}').exists():number+=1
    staging=staging_root/f'composition_{number:02d}'
    # Compose completely before versioning a currently exported result. If a
    # non-diagnostic implementation error occurs, the old exports stay intact.
    result=native.compose(cache,plan,artwork,staging,direction)
    required=('final_infographic.png','final_infographic.svg')
    if not all((staging/name).is_file() for name in required):raise ValueError('CPU composition did not produce both native artifacts.')
    protected_names={'artwork','layout_blueprint.png','layout_plan.json','stage_mask.png','art_direction.json','image_prompt.txt',
                     'original_layout.png','native_preflight','composition_history','cpu_compositions','execution.log'}
    produced=list(staging.iterdir())
    if any(path.name in protected_names for path in produced):raise ValueError('A CPU composition cannot overwrite a locked pilot input.')
    if prior_complete:preserve_composition(folder)
    for path in produced:
        target=(folder/path.name).resolve()
        if not target.is_relative_to(folder):raise ValueError('Native publication leaves this pilot case.')
        if path.is_dir():shutil.copytree(path,target)
        else:shutil.copyfile(path,target)
    diagnostics=plain(result.get('diagnostics',{}))
    report=dict(schema='riskscribe.editorial_spread_case.v1',case_id=identity,status='exported',exported=True,
        generated_at=now(),stage_mode=plan['stage_mode'],original_canvas=[plan['original_width'],plan['original_height']],
        expanded_canvas=[plan['width'],plan['height']],height_expansion_fraction=.32,
        scenic_fraction=plan['scenic_fraction'],scenic_box=plan['scenic_box'],
        source_svg_sha256=cache['source_svg_sha256'],source_input_sha256=cache['input_sha256'],
        original_layout_path=str(folder/'original_layout.png'),layout_blueprint_path=str(folder/'layout_blueprint.png'),
        final_png_path=str(folder/'final_infographic.png'),final_svg_path=str(folder/'final_infographic.svg'),
        art_direction_path=str(folder/'art_direction.json'),prompt_path=str(folder/'image_prompt.txt'),
        image_calls=int((generation_folder/'image_calls.json').exists()),full_spread_generations=int(generation.get('status')=='completed'),
        image_generation=generation,generation_error=generation_error,
        diagnostics=diagnostics,native_composition=plain(result),layout_diagnostics=plan['diagnostics'],
        published_native_artifacts=[path.name for path in produced],validated_composition_path=str(staging),
        published_bytes_match_validated=all(sha(staging/name)==sha(folder/name) for name in required),
        canonical_native_content_locked=True,intrinsic_chart_geometry_locked=True,glyph_scaling_used=False,
        composition_runtime_sha256=sha(HERE/'native.py'),composition_runner_sha256=sha(HERE/'run.py'),
        theme_llm_calls=0,masked_edits=0,vlm_reviews=0,blocking_vlm_vetoes=0,diagnostics_are_passive=True,
        export_veto=False,artistic_approval_claimed=False,manual_per_case_edits=False)
    write(folder/'report.json',report)
    files={name:sha(folder/name) for name in ('final_infographic.png','final_infographic.svg','report.json')}
    write(folder/'manifest.json',dict(schema='riskscribe.editorial_spread_exports.v1',exported=True,files=files))
    print(json.dumps(dict(case_id=identity,status='exported',generation_status=generation.get('status'),stage_mode=plan['stage_mode'])),flush=True)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-run',type=Path,default=PIPELINE/'outputs/automatic_20_cases_20261125_run03')
    parser.add_argument('--output',type=Path,default=PIPELINE/'outputs/editorial_spread_pilot_v1')
    parser.add_argument('--case',choices=CASES)
    parser.add_argument('--prepare-only',action='store_true')
    parser.add_argument('--allow-image-calls',action='store_true')
    parser.add_argument('--compose-only',action='store_true')
    args=parser.parse_args()
    if args.case:
        result=case_job(args.source_run,args.output,args.case,allow_paid=args.allow_image_calls,compose_only=args.compose_only)
        return 0 if result.get('status') in {'exported','prepared_no_api_calls'} else 2
    root=args.output.resolve();root.mkdir(parents=True,exist_ok=True)
    snapshot=preserve_inputs(root,[args.source_run,PIPELINE/'outputs/automatic_20_cases_20261126_run06',
                                 PIPELINE/'outputs/nonblocking_20_cases_cpu_v1'])
    write(root/'pilot_request.json',dict(schema='riskscribe.editorial_spread_pilot_request.v1',cases=list(CASES),
        source_run=str(args.source_run.resolve()),policy=read(HERE/'policy.json'),
        runtime={str(p):sha(p) for p in sorted(HERE.rglob('*.py')) if not p.name.startswith('test_') and '__pycache__' not in p.parts},
        image_model='gpt-image-2',maximum_image_calls=3,maximum_image_calls_per_case=1,theme_llm_calls=0,vlm_reviews=0))
    def worker(identity):
        folder=root/'cases'/identity;folder.mkdir(parents=True,exist_ok=True)
        command=[sys.executable,str(HERE/'run.py'),'--source-run',str(args.source_run.resolve()),'--output',str(root),'--case',identity]
        if args.allow_image_calls:command.append('--allow-image-calls')
        if args.compose_only:command.append('--compose-only')
        if args.prepare_only:command.append('--prepare-only')
        environment=dict(os.environ,OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
        with (folder/'execution.log').open('a',encoding='utf-8') as stream:
            completed=subprocess.run(command,stdout=stream,stderr=subprocess.STDOUT,env=environment)
        print(json.dumps(dict(case_id=identity,exit_code=completed.returncode)),flush=True)
        return dict(case_id=identity,exit_code=completed.returncode)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results=[job.result() for job in as_completed([pool.submit(worker,identity) for identity in CASES])]
    if args.prepare_only or (not args.allow_image_calls and not args.compose_only):
        write(root/'PREPARATION.json',dict(cases=results,image_calls=0,theme_llm_calls=0,vlm_reviews=0))
        return 0 if all(row['exit_code']==0 for row in results) else 2
    from reporting import generate
    summary=generate(root)
    ledgers={identity:read(root/'cases'/identity/'artwork/generation/image_calls.json')
             if (root/'cases'/identity/'artwork/generation/image_calls.json').exists() else [] for identity in CASES}
    exports={identity:all((root/'cases'/identity/name).is_file() for name in ('final_infographic.png','final_infographic.svg','report.json')) for identity in CASES}
    preservation=verify_preservation(snapshot)
    write(root/'PILOT_AUDIT.json',dict(schema='riskscribe.editorial_spread_pilot_audit.v1',cases=list(CASES),workers=results,
        all_three_exported=all(exports.values()),exports=exports,image_jobs_total=sum(map(len,ledgers.values())),
        maximum_image_jobs_total=3,per_case_job_counts={identity:len(rows) for identity,rows in ledgers.items()},
        image_budget_passed=all(len(rows)<=1 for rows in ledgers.values()) and sum(map(len,ledgers.values()))<=3,
        successful_image_jobs=sum(row.get('status')=='completed' for rows in ledgers.values() for row in rows),
        sdk_transport_retries=0,theme_llm_calls=0,masked_edits=0,vlm_reviews=0,blocking_vlm_vetoes=0,
        prior_preservation=preservation,diagnostic_veto=False,artistic_approval_claimed=False))
    return 0 if all(exports.values()) and preservation['passed'] else 2

if __name__=='__main__':raise SystemExit(main())
