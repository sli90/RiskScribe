"""Sequential, bounded comparison of existing layouts using one shared policy."""
import argparse
import html
import json
from pathlib import Path
import shutil
import subprocess
import sys

import engine as e

HERE=Path(__file__).resolve().parent
WORKSPACE=HERE.parents[2]


def report(root,manifest):
    sections=[]; rows=[]
    visual_reviews=e.read(root/'visual_review.json') if (root/'visual_review.json').exists() else {}
    for case in manifest['cases']:
        folder=root/case['id']; state=e.read(folder/'status.json') if (folder/'status.json').exists() else {'status':'not_started'}
        execution=folder/'execution'; status=e.read(execution/'pipeline_status.json') if (execution/'pipeline_status.json').exists() else {}
        validation=e.read(execution/'independent_audit.json') if (execution/'independent_audit.json').exists() else {}
        screenings=sorted(path for path in folder.glob('screening*') if path.is_dir())
        screening=screenings[-1] if screenings else folder/'screening'
        contract=e.read(screening/'00_capacity/source_contract.json') if (screening/'00_capacity/source_contract.json').exists() else {}
        registry=e.read(WORKSPACE/case['registry'])
        input_records=sum(len(registry.get('data_targets',{}).get(c['chart']['target'],{}).get('records',[]))
            for c in contract.get('components',[]) if c.get('chart'))
        final=execution/'final/final_infographic.png'
        image_ledger=execution/'00_capacity/image_calls.json'
        image_calls=e.read(image_ledger) if image_ledger.exists() else []
        text_receipts=[path for path in [execution/'00_capacity/art_receipt.json',execution/'03_typography_B/receipt.json',execution/'04_component_B/receipt.json'] if path.exists()]
        def link(path,title):
            return f'<a href="{html.escape(path.relative_to(root).as_posix())}">{html.escape(title)}</a>' if path.exists() else ''
        original=folder/'original.png'
        before=f'<figure><figcaption>Original saved draft</figcaption><a href="{case["id"]}/original.png"><img loading="lazy" src="{case["id"]}/original.png" alt="Original {html.escape(case["label"])}"></a></figure>' if original.exists() else ''
        after=f'<figure><figcaption>Validated illustrated result</figcaption><a href="{case["id"]}/execution/final/final_infographic.png"><img loading="lazy" src="{case["id"]}/execution/final/final_infographic.png" alt="Illustrated {html.escape(case["label"])}"></a></figure>' if final.exists() else '<figure class="empty"><figcaption>No validated illustrated output</figcaption><p>The failure is retained. The source has not been changed and a rejected draft is not presented as a pass.</p></figure>'
        reason=state.get('error') or status.get('warnings') or ''
        label=status.get('status') or state['status']
        if label=='capacity_failed':
            capacity_path=screening/'00_capacity/capacity_report.json'
            if capacity_path.exists():
                capacity=e.read(capacity_path)
                reason='No paid generation: shared measured candidate pool '+capacity['status']+'. '+capacity.get('message',capacity.get('reason',''))
        if label=='no_valid_native_composition':
            reason='Artwork-aware packing failed after the bounded local repair. No content was deleted and no chart was substituted to force an output.'
        canvas=contract.get('canvas',[])
        summary=dict(id=case['id'],label=case['label'],status=label,canvas=canvas,source=case['source'],
            chart_types=[c['chart']['kind'] for c in contract.get('components',[]) if c.get('chart')],
            canonical_records=validation.get('canonical_record_count'),glyph_overlap_pixels=validation.get('glyph_overlap_pixels'),
            input_record_count=input_records,
            prose_unchanged=validation.get('prose_strings_unchanged'),chart_strings_unchanged=validation.get('chart_display_strings_unchanged'),
            native_charts_preserved=validation.get('retained_native_chart_payloads_unchanged'),
            native_media_preserved=validation.get('retained_native_media_payloads_unchanged'),warnings=reason,
            selected_stage=status.get('selected_stage'),completed_image_calls=sum(r['status']=='completed' for r in image_calls),
            completed_text_calls=len(text_receipts))
        summary['visual_review']=visual_reviews.get(case['id'])
        rows.append(summary)
        links=' | '.join(filter(None,[link(folder/'status.json','Status'),link(execution/'independent_audit.json','Independent audit'),
            link(execution/'final/final_infographic.svg','Editable SVG'),link(execution/'00_capacity/art_prompt.txt','Artwork prompt'),
            link(execution/'00_capacity/artwork.png','Artwork only'),link(execution/'execution_history.json','Execution history'),
            link(execution/'03_typography_B/request.json','Typography prompt'),link(execution/'04_component_B/request.json','Foreground prompt'),
            link(execution/'01_A/fit_report.json','Initial fit diagnostics'),link(execution/'02_A_repaired/fit_report.json','Repaired fit diagnostics'),
            link(screening/'00_capacity/layout_blueprint.png','Measured blueprint'),link(folder/'execution.log','Run log')]))
        verified=summary['canonical_records'] if validation else 'not validated'
        overlap=str(summary['glyph_overlap_pixels'])+' pixels' if validation else 'not validated'
        details=f'Canvas: {canvas}. Input records: {input_records}; verified output records: {verified}. Text overlap: {overlap}. Selected stage: {summary["selected_stage"] or "none"}.'
        visual=f'<p><strong>Visual assessment:</strong> {html.escape(visual_reviews[case["id"]])}</p>' if case['id'] in visual_reviews else ''
        sections.append(f'<section id="{case["id"]}"><h2>{html.escape(case["label"])}</h2><p class="status">{html.escape(label)}</p><p>{html.escape(details)}</p><p class="note">{html.escape(case["content_scope"])}</p>{visual}<p>{links}</p><div class="comparison">{before}{after}</div><p class="note">{html.escape(str(reason))}</p></section>')
    passed=sum(r['status']=='validated_draft' for r in rows)
    chart_rows=[r for r in rows if r['chart_types']]
    chart_passed=sum(r['status']=='validated_draft' for r in chart_rows)
    e.write(root/'results.json',dict(cases=rows,validated=passed,total=len(rows),per_template_rules=False,
        native_chart_cases=len(chart_rows),validated_native_chart_cases=chart_passed,
        geometry_authority=manifest['geometry_authority'],platform_modified=False,human_aesthetic_review_required=True))
    nav=' '.join(f'<a href="#{c["id"]}">{html.escape(c["id"].replace("_"," "))}</a>' for c in manifest['cases'])
    page='''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Additional layout tests</title><style>*{box-sizing:border-box}body{margin:0;background:#f6f8f8;color:#172d30;font:15px/1.55 system-ui}header,main{max-width:1640px;margin:auto;padding:28px}h1{font:700 34px Georgia;margin:0 0 12px}h2{font:700 25px Georgia;margin:0}p{max-width:1050px}.note{color:#4d6266;font-size:13px}nav{display:flex;flex-wrap:wrap;gap:16px}a{color:#086b70}section{padding:28px 0;border-top:1px solid #becdd0}.comparison{display:grid;grid-template-columns:1fr 1fr;gap:20px;align-items:start}figure{margin:0;min-width:0}figcaption{font-weight:600;padding:8px 0}img{width:100%;height:auto;display:block;background:#e9eeee}.empty{padding:30px;background:#e9eeee}.status{display:inline-block;background:#d7ece8;color:#174c44;padding:3px 9px;margin:12px 0 0}code{overflow-wrap:anywhere}@media(max-width:800px){.comparison{grid-template-columns:1fr}header,main{padding:18px}h1{font-size:28px}}</style></head><body>'''
    page+=f'<header><h1>Illustrated composition across five additional layouts</h1><p>{passed} of {len(rows)} cases currently have a technically validated illustrated result. Native-chart cases: {chart_passed}/{len(chart_rows)} validated. This is a small engineering test, not a universal-template success rate or an aesthetic score.</p><p>One fitter and one policy. Final outputs must retain original wording, records, native chart payloads and selected-layout image assets. The SVG arrangement is the geometry guide; raw MinerU box equality is not claimed. Nothing was pushed or changed in the platform.</p><nav>{nav}</nav><p><a href="results.json">Structured results</a> | <a href="manifest.json">Input manifest</a> | <a href="REPORT.md">Scope and findings</a></p></header><main>'+''.join(sections)+'</main></body></html>'
    (root/'index.html').write_text(page,encoding='utf-8')
    md=['# Additional Layout Tests','',f'Technically validated illustrated results: {passed}/{len(rows)}. Native-chart cases: {chart_passed}/{len(chart_rows)} validated.','',
        'Five saved layouts use one shared fitting policy. No words or data are newly generated. Three inputs contain previously generated concept copy, not validated statistical facts; two contain previously retrieved chart records. This experiment evaluates decoration and retention, not upstream content correctness.','',
        manifest['geometry_authority'],'',
        'Image requests follow source orientation. Final exports retain the source canvas. Image-model aspect limits can require a small request/export aspect difference; original native text/chart/media is inserted afterward, not rasterized by the model.','',
        'Each paid case has at most one full artwork, one local crop repair, one grounded brief and two text/design proposals. Failed paid calls are never automatically repeated. CPU-only screening is performed first. Original failed screenings are retained. A shared optimizer fallback retries identical constraints with presolve disabled if presolve reports infeasibility; this corrected a false rejection of the tall rainfall input. No fonts, tolerances or data constraints are relaxed. No per-template rules, chart changes, retrieval changes, commits or pushes.','',
        'Technical passes require independent integrity, geometry, glyph and text-contrast checks. Bar-specific plot/mark checks do not constitute universal mark-level readability verification for every native chart subtype. Human assessment of artistic integration, chart readability at intended display size and semantic appropriateness is still required.','',
        '| Case | Canvas | Status | Input Records |','|---|---|---|---|']
    md += [f'| {r["id"]} | {r["canvas"]} | {r["status"]} | {r["input_record_count"]} |' for r in rows]
    md += ['','See `index.html` for original/result comparisons, source scope and links to exact prompts, artwork, independent audits and run logs.']
    if visual_reviews:
        md += ['','## Visual Findings','']
        md += [f'- **{case["id"]}:** {visual_reviews[case["id"]]}' for case in manifest['cases'] if case['id'] in visual_reviews]
        md += ['','These are qualitative inspections, not numerical aesthetic scores. Native line/bubble evidence currently uses bounded uniform scaling rather than full measured reflow. A technical integrity pass does not prove that a preserved image blends seamlessly with the painting, that typography fills the available area well, or that every native chart mark is readable.']
    (root/'REPORT.md').write_text('\n'.join(md)+'\n',encoding='utf-8')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',choices=['screen','generate','report'])
    p.add_argument('--manifest',type=Path,default=HERE/'layout_batch_20261123.json')
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--allow-paid',action='store_true')
    p.add_argument('--resume-screen',action='store_true',help='CPU only: screen previously unsupported sources; keep earlier status.')
    p.add_argument('--retry-capacity',action='store_true',help='CPU only: recheck failed capacity in a new screening folder.')
    a=p.parse_args(); root=a.output.resolve(); manifest=e.read(a.manifest)
    if a.stage=='screen' and not a.resume_screen:
        root.mkdir(parents=True,exist_ok=False); e.write(root/'manifest.json',manifest)
        shutil.copy2(HERE/'policy.json',root/'shared_policy.json')
    else:
        if e.read(root/'manifest.json')!=manifest: raise ValueError('Manifest changed.')
        if (root/'shared_policy.json').read_bytes()!=(HERE/'policy.json').read_bytes(): raise ValueError('Policy changed after screening.')
    if a.stage=='report': report(root,manifest); return
    if a.stage=='generate' and not a.allow_paid: raise ValueError('Paid execution requires --allow-paid.')
    for case in manifest['cases']:
        folder=root/case['id']; folder.mkdir(exist_ok=True)
        source=WORKSPACE/case['source']; registry=WORKSPACE/case['registry']
        screening_name='screening'
        if a.stage=='screen':
            if (folder/'screening').exists():
                previous=e.read(folder/'status.json')
                if a.resume_screen and a.retry_capacity and previous['status']=='capacity_failed':
                    screening_name='screening_retry_01'
                    if (folder/screening_name).exists(): raise ValueError('CPU retry already exists.')
                    shutil.copy2(folder/'status.json',folder/'previous_capacity_status.json')
                elif a.resume_screen:
                    print(case['id'],'existing screening retained',flush=True); continue
                else: raise ValueError('Screening already attempted.')
            if (folder/'status.json').exists() and screening_name=='screening':
                if (folder/'previous_source_status.json').exists(): raise ValueError('Only one CPU source-rescreen is allowed.')
                shutil.copy2(folder/'status.json',folder/'previous_source_status.json')
            try:
                parsed=e.load_source(source,registry)
                e.raster(e.SafeET.fromstring(source.read_bytes()),parsed.width,parsed.height).save(folder/'original.png')
            except Exception as ex:
                e.write(folder/'status.json',dict(status='unsupported_source',error=str(ex))); report(root,manifest)
                print(case['id'],'unsupported_source',str(ex),flush=True); continue
        else:
            status=e.read(folder/'status.json')
            if status['status']!='capacity_ready':
                print(case['id'],'skipped:',status['status'],flush=True); continue
        target=folder/(screening_name if a.stage=='screen' else 'execution')
        if target.exists(): raise ValueError('Refusing to repeat an attempted run: '+str(target))
        cmd=[sys.executable,'-X','utf8',str(HERE/'pipeline.py'),'--source',str(source),'--registry',str(registry),
             '--policy',str(root/'shared_policy.json'),'--output',str(target)]
        if a.stage=='generate': cmd.append('--allow-paid')
        e.write(folder/'status.json',dict(status=a.stage+'_running',command=cmd))
        report(root,manifest); print(case['id'],a.stage,'started',flush=True)
        try:
            with (folder/(target.name+'.log')).open('w',encoding='utf-8') as stream:
                result=subprocess.run(cmd,stdout=stream,stderr=subprocess.STDOUT,timeout=1800)
            status=e.read(target/'pipeline_status.json') if (target/'pipeline_status.json').exists() else dict(status='execution_error')
            e.write(folder/'status.json',{**status,'returncode':result.returncode,'command':cmd})
        except Exception as ex:
            e.write(folder/'status.json',dict(status='execution_error',error=str(ex),command=cmd))
        report(root,manifest); print(case['id'],e.read(folder/'status.json')['status'],flush=True)


if __name__=='__main__': main()
