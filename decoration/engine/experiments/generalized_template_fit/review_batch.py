"""Prepare and run a bounded, strict illustrated review gallery."""
import argparse
import html
from pathlib import Path
import re
import shutil
import subprocess
import sys

import engine as e
from integrated_report import lineage

HERE=Path(__file__).resolve().parent
WORKSPACE=HERE.parents[2]


def report(root,manifest):
    notes=e.read(root/'visual_review.json') if (root/'visual_review.json').exists() else {}
    rows=[]; sections=[]; thumbs=[]
    for case in manifest['cases']:
        folder=root/'cases'/case['id'];inputs=folder/case.get('inputs_dir','inputs');run=folder/case.get('run_dir','run')
        state=e.read(folder/'state.json') if (folder/'state.json').exists() else dict(status='not_started')
        status=e.read(run/'pipeline_status.json') if (run/'pipeline_status.json').exists() else state
        final=run/'final/final_infographic.png';checked=None
        if status['status']=='validated_draft' and final.exists():
            try: checked=lineage(run,inputs)
            except Exception as ex: checked=dict(passed=False,error=str(ex))
        accepted=bool(checked and checked['passed'])
        transform=e.read(inputs/'composition_transform.json') if (inputs/'composition_transform.json').exists() else {}
        rows.append(dict(id=case['id'],label=case['label'],layout=case['layout'],
            newly_generated='source' in case,status=status['status'],accepted_full_illustrated_result=accepted,
            canvas=checked.get('final_canvas') if checked else transform.get('output_canvas'),
            original_input_audit=checked,visual_review=notes.get(case['id']),scope=case['scope']))
        def link(path,label):
            return f'<a href="{html.escape(path.relative_to(root).as_posix())}">{html.escape(label)}</a>' if path.exists() else ''
        art_origin=folder/case.get('reuse_artwork_run',case.get('run_dir','run'))
        links=' | '.join(filter(None,[link(run/'final/final_infographic.png','Full PNG'),link(run/'final/final_infographic.svg','SVG'),
            link(run/'original_input_audit.json','Original-input audit'),link(run/'independent_audit.json','Rendered audit'),
            link(art_origin/'00_capacity/art_prompt.txt','Artwork prompt'),link(run/'03_typography_B/request.json','Typography prompt'),
            link(run/'04_component_B/request.json','Decoration prompt'),link(inputs/'composition_transform.json','Layout transform'),
            link(inputs/'composition_guide.png','Measured guide'),link(art_origin/'00_capacity/artwork.png','Artwork only'),
            link(run/'artwork_visual_review.json','OCR visual review'),
            link(folder/(case.get('run_dir','run')+'.log') if (folder/(case.get('run_dir','run')+'.log')).exists() else folder/'generation.log','Execution log')]))
        badge='New generation' if 'source' in case else 'Previous corrected reference'
        visual=html.escape(notes.get(case['id'],'Visual assessment pending; a technical pass alone does not certify aesthetics.'))
        if accepted:
            rel=final.relative_to(root).as_posix()
            thumbs.append(f'<a class="thumb" href="#{case["id"]}"><img src="{rel}" alt="{html.escape(case["label"])}"><strong>{html.escape(case["label"])}</strong><span>{html.escape(case["layout"])}</span><small>{badge}</small></a>')
            result=f'<figure><figcaption>Full illustrated result</figcaption><a href="{rel}"><img src="{rel}" alt="Illustrated {html.escape(case["label"])}"></a></figure>'
        else: result='<figure><figcaption>No accepted full result yet</figcaption><p>No simpler output or earlier stage is substituted.</p></figure>'
        original=inputs/'original.png'
        before=f'<figure><figcaption>Original saved draft</figcaption><img src="{original.relative_to(root).as_posix()}" alt="Original {html.escape(case["label"])}"></figure>' if original.exists() else ''
        revision=f'<p>{html.escape(case["revision_reason"])}</p>' if case.get('revision_reason') else ''
        canvas=(checked or {}).get('final_canvas') or transform.get('output_canvas')
        sections.append(f'<section id="{case["id"]}"><h2>{html.escape(case["label"])}</h2><p class="meta">{html.escape(case["layout"])} · {badge} · {html.escape(status["status"])} · Canvas {canvas}</p><p>{html.escape(case["scope"])}</p>{revision}<p>{visual}</p><p>{links}</p><div class="comparison">{before}{result}</div></section>')
    count=sum(r['accepted_full_illustrated_result'] for r in rows)
    fresh=sum(r['newly_generated'] and r['accepted_full_illustrated_result'] for r in rows)
    e.write(root/'results.json',dict(cases=rows,accepted=count,new_results=fresh,reference_results=count-fresh,
        simplified_fallback_enabled=False,platform_modified=False,committed=False,pushed=False))
    page='''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Infographic layout review</title><style>*{box-sizing:border-box}body{margin:0;background:#f5f8f7;color:#163034;font:15px/1.55 system-ui}header,main{max-width:1560px;margin:auto;padding:28px}h1,h2{font-family:Georgia}h1{font-size:34px;margin:0 0 12px}h2{font-size:26px}p{max-width:1100px}a{color:#086b70}.gallery{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:22px;padding:18px 0}.thumb{color:inherit;text-decoration:none;display:grid;gap:6px;align-content:start}.thumb img{height:300px;width:100%;object-fit:contain;background:#e6ece9}.thumb strong{font-size:18px}.thumb span,.meta,small{color:#50666a}.comparison{display:grid;grid-template-columns:1fr 1fr;gap:24px;align-items:start}section{padding:24px 0;border-top:1px solid #bbccce}figure{margin:0;min-width:0}figcaption{font-weight:600;margin:8px 0}img{width:100%;height:auto;display:block}@media(max-width:850px){.gallery{grid-template-columns:repeat(2,minmax(0,1fr))}.comparison{grid-template-columns:1fr}.thumb img{height:250px}}@media(max-width:480px){header,main{padding:16px}h1{font-size:28px}.gallery{grid-template-columns:1fr}.thumb img{height:360px}}</style></head><body>'''
    page+=f'<header><h1>Infographics across different layouts</h1><p>{fresh} new full illustrated results and {count-fresh} clearly labeled previous references are currently available. Click an example to inspect its original/result comparison, full-size PNG, editable SVG, prompts and audits.</p><p>One measured-composition approach; original values, wording, chart choices and relative block order are preserved. Unoccupied row bands may be removed to shorten the canvas. No plain rendering or earlier stage is substituted for a failed full design. All examples still require human visual and semantic review.</p><p><a href="README.md">Scope and method</a> | <a href="results.json">Structured results</a> | <a href="manifest.json">Inputs</a></p><div class="gallery">'+''.join(thumbs)+'</div></header><main>'+''.join(sections)+'</main></body></html>'
    (root/'index.html').write_text(page,encoding='utf-8')


def copy_reference(case,folder):
    source_inputs=WORKSPACE/case['reuse_inputs'];source_run=WORKSPACE/case['reuse_run']
    if e.read(source_run/'pipeline_status.json')['status']!='validated_draft': raise ValueError('Reference is not complete.')
    shutil.copytree(source_inputs,folder/'inputs')
    run=folder/'run';run.mkdir()
    shutil.copytree(source_run/'final',run/'final')
    for path in ('pipeline_status.json','independent_audit.json','original_input_audit.json',
        '00_capacity/art_prompt.txt','00_capacity/art_request.json','00_capacity/art_receipt.json',
        '00_capacity/artwork.png','00_capacity/image_calls.json',
        '03_typography_B/request.json','03_typography_B/proposal.json','03_typography_B/receipt.json',
        '04_component_B/request.json','04_component_B/proposal.json','04_component_B/receipt.json'):
        source=source_run/path
        if source.exists():
            dest=run/path;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,dest)
    e.write(folder/'state.json',dict(status='validated_draft',reused_from=str(source_run),new_api_calls=0))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',choices=['prepare','queue','generate','report'])
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--manifest',type=Path,default=HERE/'review_batch.json')
    p.add_argument('--allow-paid',action='store_true')
    p.add_argument('--resume-prepare',action='store_true',help='CPU only: prepare a failed source after retaining its first packet.')
    a=p.parse_args();root=a.output.resolve();manifest=e.read(a.manifest)
    if any(not re.fullmatch('[a-z0-9_]+',c['id']) for c in manifest['cases']): raise ValueError('Unsafe case id.')
    if a.stage=='prepare' and not a.resume_prepare:
        root.mkdir(parents=True,exist_ok=False);e.write(root/'manifest.json',manifest)
        (root/'README.md').write_text('''# Infographic Layout Review\n\nFour new cases are requested: square wildfire safety, compact portrait camping, tall portrait asthma awareness, and landscape land cover with a native treemap. The two previously corrected line/bubble results are copied as references and explicitly labeled; they are not claimed as new generations.\n\nAll new examples use prepare_integrated.py and pipeline.py --allow-paid --require-refinements. The primary illustrated method is retained: measured native content, content-aware GPT Image 2 artwork, validated fitting, typography B, and component B. Canonical words/values and chart subtypes remain unchanged; canvas height can shrink by removing empty bands. There are no per-template coordinate fixes or simplified fallback outputs.\n\nEach new paid case is bounded to one painting, at most one local repair, one brief, and two design proposals. Original-input and rendered audits are linked. The three guidance inputs contain saved requirement-grounded concept copy, not newly retrieved statistical evidence; the land-cover input has eight canonical records. Prior references have six river-gauge records and one hundred rainfall observations. This is a layout/decoration evaluation, not medical review, retrieval evaluation or a universal aesthetic success claim.\n\nExact GPT Image 2/API prompts and receipts are retained with each example. Root .env is used locally and never copied. Sources and the platform remain unchanged. Nothing is committed or pushed.\n\nCommands from the workspace root:\n\n```powershell\npython engine/experiments/generalized_template_fit/review_batch.py prepare --output PATH/new_gallery\npython engine/experiments/generalized_template_fit/review_batch.py generate --allow-paid --output PATH/new_gallery\npython engine/experiments/generalized_template_fit/review_batch.py report --output PATH/new_gallery\n```\n''',encoding='utf-8')
    elif e.read(root/'manifest.json')!=manifest: raise ValueError('Manifest changed.')
    if a.stage=='report':report(root,manifest);return
    if a.stage=='queue':
        for case in manifest['cases']:
            if 'reuse_run' in case:continue
            folder=root/'cases'/case['id'];inputs=folder/case.get('inputs_dir','inputs');run=folder/case.get('run_dir','run')
            if run.exists():continue
            if not (inputs/'composition_transform.json').exists():raise ValueError('Selected composition packet is incomplete.')
            if (folder/'state.json').exists():
                count=len(list(folder.glob('attempt_state_*.json')))
                shutil.copy2(folder/'state.json',folder/f'attempt_state_{count:02}.json')
            e.write(folder/'state.json',dict(status='prepared',selected_inputs=str(inputs),selected_run=str(run),
                reason=case.get('revision_reason','Initial full design attempt')))
        report(root,manifest);return
    if a.stage=='generate' and not a.allow_paid:raise ValueError('Explicit --allow-paid required.')
    for case in manifest['cases']:
        folder=root/'cases'/case['id']
        if a.stage=='prepare':
            if a.resume_prepare and (folder/'state.json').exists():
                previous=e.read(folder/'state.json')
                if previous['status']!='prepare_failed':
                    print(case['id'],'existing prepared case retained',flush=True);continue
                if (folder/'inputs').exists():raise ValueError('Retain the failed input packet in a separate directory before a CPU retry.')
                if (folder/'initial_state.json').exists():raise ValueError('A CPU source retry was already attempted.')
                shutil.copy2(folder/'state.json',folder/'initial_state.json')
            folder.mkdir(parents=True,exist_ok=a.resume_prepare)
            if 'reuse_run' in case:
                copy_reference(case,folder);report(root,manifest);print(case['id'],'reference copied',flush=True);continue
            source=WORKSPACE/case['source']
            cmd=[sys.executable,'-X','utf8',str(HERE/'prepare_integrated.py'),'--source',str(source),
                '--registry',str(source.with_name('immutable_registry.json')),'--output',str(folder/case.get('inputs_dir','inputs'))]
        else:
            state=e.read(folder/'state.json')
            if 'reuse_run' in case or state['status']!='prepared':
                print(case['id'],'skipped:',state['status'],flush=True);continue
            run=folder/case.get('run_dir','run');inputs=folder/case.get('inputs_dir','inputs')
            if run.exists(): raise ValueError('Refusing to repeat a paid attempt.')
            cmd=[sys.executable,'-X','utf8',str(HERE/'pipeline.py'),'--source',str(inputs/'source.svg'),
                '--registry',str(inputs/'immutable_registry.json'),'--policy',str(inputs/'policy.json'),
                '--output',str(run),'--allow-paid','--require-refinements']
            previous=folder/case.get('reuse_artwork_run','no_previous_art')/'00_capacity/artwork.png'
            if previous.exists():
                cmd+=['--artwork',str(previous),'--artwork-review',str(folder/'artwork_review.json')]
        e.write(folder/'state.json',dict(status=a.stage+'_running',command=cmd));report(root,manifest)
        print(case['id'],a.stage,'started',flush=True)
        try:
            with (folder/('preparation.log' if a.stage=='prepare' else case.get('run_dir','run')+'.log')).open('w',encoding='utf-8') as log:
                result=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,timeout=1800)
            status='prepared' if a.stage=='prepare' and result.returncode==0 else 'prepare_failed'
            if a.stage=='generate':
                status=e.read(run/'pipeline_status.json')['status'] if (run/'pipeline_status.json').exists() else 'generation_error'
            e.write(folder/'state.json',dict(status=status,returncode=result.returncode,command=cmd))
        except Exception as ex:e.write(folder/'state.json',dict(status='execution_error',error=str(ex),command=cmd))
        report(root,manifest);print(case['id'],e.read(folder/'state.json')['status'],flush=True)


if __name__=='__main__':main()
