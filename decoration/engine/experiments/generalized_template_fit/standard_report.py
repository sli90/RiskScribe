"""English, image-first reporting for whole-page illustration and native reflow.

This module reads artifacts only. It neither runs models nor changes artwork,
native content, validation status or the experiment's source authority.
"""
from __future__ import annotations

import argparse
import hashlib
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import quote,unquote,urlparse

from PIL import Image


def _sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def _write(path,value):Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def _safe(value):return re.sub(r'sk-[A-Za-z0-9_-]{8,}','[REDACTED]',str(value))
def _escape(value):return html.escape(_safe(value),quote=True)


def _read(path,issues):
    if not path.is_file():return None
    try:return json.loads(path.read_text(encoding='utf-8-sig'))
    except (ValueError,OSError) as error:
        issues.append('Could not read '+path.name+': '+_safe(error));return None


def _within(root,path):
    path=Path(path).resolve()
    try:path.relative_to(root)
    except ValueError:raise ValueError('Report artifact paths must remain inside this run directory.')
    return path


def _path(root,value,base):
    if not value:return None
    value=Path(value)
    return _within(root,value if value.is_absolute() else base/value)


def _relative(root,path):return path.relative_to(root).as_posix() if path else None
def _url(root,path):return quote(_relative(root,path),safe='/')


def _image(path,issues):
    if path is None or not path.is_file():return None
    try:
        with Image.open(path) as image:
            image.verify()
        return path
    except (ValueError,OSError) as error:issues.append('Unreadable image '+path.name+': '+_safe(error));return None


def _figure(root,path,caption,alt,lead=False):
    if path is None:return ''
    with Image.open(path) as image:width,height=image.size
    url=_url(root,path)
    return f'<figure class="{"lead" if lead else "comparison-image"}"><figcaption>{_escape(caption)}</figcaption><a href="{url}"><img src="{url}" width="{width}" height="{height}" loading="lazy" alt="{_escape(alt)}"></a></figure>'


def _link(root,path,label):return f'<a href="{_url(root,path)}">{_escape(label)}</a>' if path and path.is_file() else ''


def _canonical_count(adapter,contract):
    value=contract.get('canonical_record_count')
    if isinstance(value,int) and not isinstance(value,bool) and value>=0:return value
    components=adapter.get('components')
    if isinstance(components,list) and all(isinstance(row.get('canonical_record_count'),int) and row['canonical_record_count']>=0 for row in components):
        return sum(row['canonical_record_count'] for row in components)
    return None


def _recorded_jobs(root,folder,issues):
    ledger_path=folder/'artwork/image_calls.json';ledger=_read(ledger_path,issues) or [];jobs=[]
    if not isinstance(ledger,list):issues.append('Image-call ledger is not a list.');return [],ledger_path
    for receipt in ledger:
        if not isinstance(receipt,dict):continue
        model=receipt.get('model_requested');command=receipt.get('command') or []
        raw=None
        try:
            raw=_path(root,receipt.get('raw_artwork_path'),folder/'artwork')
            if not raw or not raw.exists():raw=folder/'artwork'/f'model_artwork_attempt_{int(receipt.get("semantic_attempt",0)):02d}.png'
        except (ValueError,TypeError):pass
        explicit=(isinstance(command,list) and '--model' in command and command.index('--model')+1<len(command)
                  and command[command.index('--model')+1]==model)
        official=bool(re.fullmatch(r'[a-fA-F0-9]{64}',str(receipt.get('official_cli_sha256','')))
                      and Path(receipt.get('official_cli_path','')).name=='image_gen.py')
        output_verified=bool(raw and raw.is_file() and receipt.get('raw_artwork_sha256')==_sha(raw))
        generated=bool(receipt.get('status')=='completed' and explicit and official and output_verified)
        if receipt.get('status')=='completed' and not generated:issues.append('A completed image receipt lacks complete CLI/hash evidence; its model is not claimed as run.')
        jobs.append(dict(attempt=receipt.get('semantic_attempt'),status=receipt.get('status'),model_requested=model,
            generated_with_recorded_model=generated,raw_output_hash_verified=output_verified,
            model_claim= model if generated else None,receipt=_relative(root,ledger_path),
            returned_model_metadata_available=receipt.get('output_model_metadata_available',False),
            stock_sdk_transport_retries=receipt.get('official_cli_sdk_default_max_retries'),
            wrapper_retries=receipt.get('wrapper_retry_count')))
    return jobs,ledger_path


def _failure_reason(status,validation,capacity,fit,issues):
    state=status.get('status','not_started')
    if state=='capacity_ready':return 'The measured blueprint is ready. Artwork generation and final composition have not completed.'
    if state=='no_usable_layout_capacity':return 'The complete source content has no usable measured blueprint under the current layout limits.'
    if state=='execution_error':return 'Execution stopped: '+_safe(status.get('error','see the saved execution error.'))
    if state=='no_valid_surface_reflow':
        last=status.get('last_failure') or {}
        if last.get('reason')=='artwork_contains_possible_text':return 'Possible generated lettering was detected in the artwork, so no native final was accepted.'
        return 'The painted page did not provide a validated fit for all original content within the permitted reflow and font limits.'
    if state=='validated_draft':return 'The saved final is incomplete or its required validation artifacts do not pass. It is not presented as a complete result.'
    if state in ('not_started','running','prepared'):return 'This case is pending. Available source and artwork stages are shown below.'
    return 'No validated native final is available. Saved stage status: '+_safe(state)+'.'


def _case(root,entry):
    identity=entry.get('id');label=entry.get('label') or identity
    if not isinstance(identity,str) or not identity or identity in ('.','..') or '/' in identity or '\\' in identity:
        raise ValueError('Every manifest case requires a unique simple ID.')
    folder=_within(root,root/'cases'/identity);issues=[]
    status=_read(folder/'pipeline_status.json',issues) or dict(status='not_started')
    contract=_read(folder/'blueprint_contract.json',issues) or {}
    adapter=_read(folder/'source/SOURCE_ADAPTER.json',issues) or contract.get('source') or {}
    validation=_read(folder/'final/validation_report.json',issues) or {}
    browser=_read(folder/'final/browser_validation.json',issues) or validation.get('browser') or {}
    blueprint=_image(folder/'blueprint/layout_blueprint.png',issues)
    png=_image(folder/'final/final_infographic.png',issues);svg=folder/'final/final_infographic.svg'
    final_valid=bool(status.get('status')=='validated_draft' and png and svg.is_file() and validation.get('passed') is True and browser.get('passed') is True)
    if final_valid and status.get('final_receipt'):
        try:
            receipt_path=_path(root,status['final_receipt'],folder)
            receipt=_read(receipt_path,issues) or {}
            files=receipt.get('files',{})
            proof=receipt.get('passed') is True and bool(files)
            for filename,expected in files.items():
                artifact=_path(root,filename,folder)
                proof=proof and artifact.is_file() and _sha(artifact)==expected
            if not proof:
                final_valid=False;issues.append('The final export receipt is missing or its artifact hashes no longer match.')
        except (ValueError,TypeError):
            final_valid=False;issues.append('The final export receipt contains an invalid artifact path.')
    selected=None
    try:selected=_path(root,status.get('selected_fit'),folder)
    except ValueError:issues.append('Selected fit path leaves this run directory; it is not linked.')
    if not selected:
        history=_read(folder/'resilience_history.json',issues) or []
        if isinstance(history,list) and history:
            try:selected=_path(root,history[-1].get('report'),folder)
            except (ValueError,AttributeError):pass
    if not selected:
        fits=sorted(folder.glob('fit_attempt_*')) if folder.exists() else []
        selected=fits[-1] if fits else folder/'fit_attempt_01'
    fit=_read(selected/'fit_report.json',issues) or {}
    surfaces=_read(selected/'detected_surfaces.json',issues) or {}
    capacity=_read(folder/'blueprint/capacity_report.json',issues) or {}
    art=_image(folder/'final/artwork.png',issues)
    if not art:
        candidates=sorted((folder/'artwork').glob('artwork_attempt_*.png')) if (folder/'artwork').exists() else []
        for candidate in reversed(candidates):
            art=_image(candidate,issues)
            if art:break
    jobs,ledger_path=_recorded_jobs(root,folder,issues)
    direction=_read(folder/'art_direction/art_direction_receipt.json',issues) or {}
    spec_path=folder/'art_direction/art_direction.json';prompt_path=folder/'art_direction/art_prompt.txt'
    direction_verified=bool(direction.get('status')=='completed' and direction.get('model_returned')==direction.get('model_requested')
        and direction.get('response_id') and spec_path.is_file() and direction.get('spec_sha256')==_sha(spec_path)
        and prompt_path.is_file() and direction.get('prompt_sha256')==_sha(prompt_path))
    chart_types=contract.get('chart_types') or [row.get('chart_kind') for row in adapter.get('components',[]) if row.get('chart_kind')]
    count=_canonical_count(adapter,contract)
    draft=adapter.get('contains_unreviewed_requirement_draft') is True
    authority=adapter.get('geometry_authority') or 'Source geometry authority has not been recorded yet.'
    row=dict(id=identity,label=str(label),status=status.get('status','not_started'),technical_validated_draft=final_valid,
        canonical_record_count=count,chart_types=chart_types,geometry_authority=authority,
        raw_layout_equals_occupied_geometry_claimed=False,contains_unreviewed_requirement_draft=draft,
        source_adapter=_relative(root,folder/'source/SOURCE_ADAPTER.json') if (folder/'source/SOURCE_ADAPTER.json').exists() else None,
        final_png=_relative(root,png) if final_valid else None,final_svg=_relative(root,svg) if final_valid else None,
        artwork=_relative(root,art),blueprint=_relative(root,blueprint),
        reason=None if final_valid else _failure_reason(status,validation,capacity,fit,issues),
        image_jobs=jobs,verified_image_models=sorted({job['model_claim'] for job in jobs if job['model_claim']}),
        verified_art_direction_model=direction.get('model_returned') if direction_verified else None,
        detected_surface_status=surfaces.get('status'),components_without_surfaces=surfaces.get('components_without_surfaces',[]),
        image_jobs_recorded=len(jobs),semantic_image_jobs_completed=sum(job['generated_with_recorded_model'] for job in jobs),
        minimum_font_reduction_used=status.get('minimum_font_reduction_used'),
        artwork_modified_by_fitter=status.get('artwork_modified_by_fitter'),
        white_cover_up_boxes_added=status.get('white_cover_up_boxes_added'),
        source_content_dropped=status.get('source_content_dropped'),
        aesthetic_approval=False,human_editorial_review_required=True,warnings=issues)
    summary='Complete native composite · technical checks passed' if final_valid else 'No validated native final · '+_safe(row['status']).replace('_',' ')
    hero=_figure(root,png,'Native final · editorial review pending',str(label)+' native final',True) if final_valid else _figure(root,art,'Generated artwork · no validated native final',str(label)+' generated artwork',True)
    if not hero:hero='<p class="empty-state">No generated image is available for this stage yet.</p>'
    notice=('<p class="provenance-note">This source contains an unreviewed requirement draft. Its wording is preserved for this experiment; it is not verified guidance.</p>' if draft else '')
    reason='<p class="failure-reason">'+_escape(row['reason'])+'</p>' if row['reason'] else ''
    comparison=_figure(root,blueprint,'Measured native blueprint',str(label)+' measured blueprint')+_figure(root,art,'Full illustrated page before native reflow',str(label)+' full illustrated page')
    links=' · '.join(filter(None,[_link(root,folder/'pipeline_status.json','Stage status'),_link(root,folder/'source/SOURCE_ADAPTER.json','Source provenance'),
        _link(root,folder/'final/validation_report.json','Final validation'),_link(root,folder/'final/browser_validation.json','Native browser checks'),
        _link(root,svg,'Native SVG') if final_valid else '',_link(root,spec_path,'Art direction JSON'),_link(root,prompt_path,'Artwork prompt'),
        _link(root,ledger_path,'Image call receipts'),_link(root,selected/'detected_surfaces.json','Detected reading surfaces'),_link(root,selected/'fit_report.json','Surface fit report')]))
    models=', '.join(row['verified_image_models']) or 'No completed image-model execution verified from receipts'
    records=str(count) if count is not None else 'not recorded yet'
    engineering=f'''<details class="engineering"><summary>Method, provenance and validation</summary><dl><dt>Source geometry authority</dt><dd>{_escape(authority)}</dd><dt>Canonical records</dt><dd>{records}</dd><dt>Selected chart types</dt><dd>{_escape(', '.join(chart_types) or 'No chart recorded')}</dd><dt>Verified completed image jobs</dt><dd>{_escape(models)}</dd><dt>Artwork policy</dt><dd>Full-page generation followed by detected-surface native reflow. No masks, local image cleanup or paper cover-up plates in this workflow.</dd><dt>Review status</dt><dd>Technical checks do not establish editorial or semantic approval.</dd></dl><p>{links}</p>{''.join('<p class="warning">'+_escape(issue)+'</p>' for issue in issues)}</details>'''
    section=f'<section id="{_escape(identity)}"><header><h2>{_escape(label)}</h2><p class="status">{_escape(summary)}</p></header>{notice}{reason}{hero}<details class="comparison"><summary>Compare blueprint and complete artwork</summary><div class="compare">{comparison or "<p>No comparison images are available yet.</p>"}</div></details>{engineering}</section>'
    return row,section


class _Links(HTMLParser):
    def __init__(self):super().__init__();self.assets=[];self.images=0;self.external=[]
    def handle_starttag(self,tag,attrs):
        values=dict(attrs)
        if tag=='img':self.images+=1
        for name in ('src','href'):
            value=values.get(name)
            if not value or value.startswith('#'):continue
            if urlparse(value).scheme or value.startswith('//'):self.external.append(value)
            else:self.assets.append(value)


def build_report(run_root,*,test_counts=None):
    root=Path(run_root).resolve();issues=[];manifest=_read(root/'ACTIVE_CASES.json',issues)
    if not isinstance(manifest,dict) or not isinstance(manifest.get('cases'),list) or not manifest['cases']:
        raise ValueError('ACTIVE_CASES.json must explicitly list the active comparison cases.')
    entries=manifest['cases'];ids=[entry.get('id') for entry in entries]
    if len(set(ids))!=len(ids):raise ValueError('Active case IDs must be unique.')
    if test_counts is not None and (isinstance(test_counts,bool) or not isinstance(test_counts,(int,dict)) or isinstance(test_counts,int) and test_counts<0):
        raise ValueError('Test counts must be a nonnegative integer or structured receipt.')
    rows=[];sections=[]
    for entry in entries:
        row,section=_case(root,entry);rows.append(row);sections.append(section)
    # Keep manifest order in structured evidence, while leading the visual
    # gallery with completed native composites rather than artwork-only fails.
    display=sorted(zip(rows,sections),key=lambda pair:not pair[0]['technical_validated_draft'])
    sections=[section for _,section in display]
    known=[row['canonical_record_count'] for row in rows if row['canonical_record_count'] is not None]
    complete=sum(row['technical_validated_draft'] for row in rows)
    results=dict(schema='riskscribe.standard_whole_page_report.v1',architecture='blueprint_full_page_surface_reflow',
        cases=rows,active_case_count=len(rows),technically_validated_native_finals=complete,
        gallery_display_order=[row['id'] for row,_ in display],
        known_canonical_records=sum(known),canonical_record_counts_complete=len(known)==len(rows),
        image_models_verified_from_receipts=sorted({model for row in rows for model in row['verified_image_models']}),
        model_calls_executed_by_reporter=0,declared_cpu_test_counts=test_counts,
        raw_layout_and_occupied_geometry_are_distinct=True,case_specific_geometry_or_palette_rules=False,
        original_outputs_unchanged=True,universal_template_success_claimed=False,aesthetic_approval=False,
        human_editorial_review_required=True,report_warnings=issues)
    _write(root/'RESULTS.json',results)
    count_note=(f'{sum(known)} canonical records across the prepared source packets.' if len(known)==len(rows) else
                f'{sum(known)} known canonical records; {len(rows)-len(known)} source packets are not recorded yet.')
    test_note='<p class="test-note">CPU test receipt: '+_escape(json.dumps(test_counts,ensure_ascii=False) if isinstance(test_counts,dict) else str(test_counts)+' passed')+'.</p>' if test_counts is not None else ''
    title='Editorial infographic comparison'
    review_links=' · '.join(_link(root,root/name,label) for name,label in
        (('VISUAL_NOTES.md','Editorial observations'),('INDEPENDENT_REVIEW.json','Independent local review')) if (root/name).is_file())
    review_note='<p>'+review_links+'</p>' if review_links else ''
    page=f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#f4f3ef;color:#202c2d;font:16px/1.55 system-ui,sans-serif}}main{{max-width:1440px;margin:auto;padding:30px}}h1,h2{{font-family:Georgia,serif;line-height:1.15}}h1{{font-size:38px;margin:0 0 12px}}h2{{font-size:30px;margin:0 0 8px}}p{{max-width:1040px}}a{{color:#245d64;overflow-wrap:anywhere}}.intro{{padding-bottom:18px}}.intro p{{margin:8px 0}}section{{border-top:1px solid #c7cfcb;padding:28px 0 38px}}.status{{margin:8px 0 18px;color:#53615f}}figure{{margin:0;min-width:0}}figcaption{{font-size:14px;color:#53615f;padding:8px 0}}img{{display:block;width:100%;height:auto}}.lead img{{max-height:86vh;object-fit:contain}}.lead{{margin:14px 0 20px}}.compare{{display:grid;grid-template-columns:1fr 1fr;gap:24px;align-items:start;margin-top:14px}}details{{border-top:1px solid #d2d8d1;margin-top:16px;padding-top:12px}}summary{{cursor:pointer;font-weight:600}}dl{{display:grid;grid-template-columns:minmax(160px,230px) minmax(0,1fr);gap:8px 18px;max-width:1040px}}dt{{font-weight:600}}dd{{margin:0;overflow-wrap:anywhere}}.failure-reason,.provenance-note,.warning{{padding:12px 16px;background:#ebe4d7;border-radius:4px}}.empty-state{{padding:24px;background:#e9eae4}}.test-note{{font-size:14px}}footer{{padding-top:18px;color:#53615f}}@media(max-width:760px){{main{{padding:18px 14px}}h1{{font-size:30px}}h2{{font-size:25px}}.compare{{grid-template-columns:1fr}}dl{{grid-template-columns:1fr;gap:4px}}dd{{margin-bottom:10px}}section{{padding-top:22px}}}}
</style></head><body><main><div class="intro"><h1>{title}</h1><p>{complete} of {len(rows)} cases have complete technically validated native composites. Editorial review remains open.</p><p>{_escape(count_note)}</p><p>Measured blueprint → complete illustrated page → observed reading surfaces → bounded native SVG reflow.</p><p><a href="RESULTS.json">Structured results</a> · <a href="RESULTS.md">Results and limitations</a> · <a href="REPORT_CHECKS.json">Report integrity checks</a></p>{test_note}{review_note}</div>{''.join(sections)}<footer><p>Source geometry follows each packet's recorded authority. Raw selected Step 5 regions and supplied SVG occupied regions are distinct. A finished image is shown only when its required native validation artifacts pass; generated art alone is not a completed infographic.</p></footer></main></body></html>'''
    (root/'index.html').write_text(page,encoding='utf-8')
    lines=['# Editorial infographic comparison','',f'{complete} of {len(rows)} active cases have complete technically validated native composites.',
        count_note,'','Technical validation is not aesthetic or semantic approval. Original words, chart authority and source provenance remain separate checks.',
        '','| Case | Stage | Native final | Canonical records |','| --- | --- | --- | --- |']
    for row in rows:
        lines.append('| '+row['label'].replace('|','\\|')+' | '+row['status']+' | '+('Available; editorial review pending' if row['technical_validated_draft'] else 'Unavailable')+' | '+str(row['canonical_record_count'] if row['canonical_record_count'] is not None else 'Pending')+' |')
    for row in rows:
        lines+=['',row['label']+': '+(row['reason'] or 'Native technical checks passed; editorial review remains open.'),'Geometry authority: '+row['geometry_authority']+'.']
        if row['contains_unreviewed_requirement_draft']:lines.append('The source includes an unreviewed requirement draft; preserved wording is not verified guidance.')
    lines+=['','Model names are reported as executed only when completed official CLI receipts and raw-output hashes support that claim.',
        'No model is called by this report. No mask, local cleanup or paper wash is added by this reporting step.']
    if test_counts is not None:lines+=['','CPU test receipt: '+json.dumps(test_counts,ensure_ascii=False)+'.']
    (root/'RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    parser=_Links();parser.feed(page)
    broken=[]
    for value in parser.assets:
        try:asset=_within(root,root/unquote(urlparse(value).path))
        except ValueError:broken.append(value);continue
        if not asset.is_file() and asset.name!='REPORT_CHECKS.json':broken.append(value)
    checks=dict(schema='riskscribe.standard_report_checks.v1',passed=not broken and not parser.external,
        local_links_checked=len(parser.assets),image_count=parser.images,broken_links=broken,external_assets_or_links=parser.external,
        report_sha256=_sha(root/'index.html'),active_cases_in_manifest_order=ids,
        missing_final_cases_present=[row['id'] for row in rows if not row['technical_validated_draft']],
        browser_layout_checked=False,browser_QA_required=True,aesthetic_approval=False,model_calls=0)
    _write(root/'REPORT_CHECKS.json',checks)
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run-root',type=Path,required=True)
    parser.add_argument('--tests-passed',type=int);args=parser.parse_args()
    print(json.dumps(build_report(args.run_root,test_counts=args.tests_passed),indent=2))


if __name__=='__main__':main()
