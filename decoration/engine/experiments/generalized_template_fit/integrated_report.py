"""Compare full illustrated results and verify against the ORIGINAL inputs."""
from collections import Counter
import html
from pathlib import Path

import engine as e
from chart_reflow import verify

ROOT=Path(__file__).resolve().parents[3]
OUTPUT=ROOT/'engine/outputs/integrated_composition_20261123'
CASES=[dict(id='river',label='River gauge: six observations',inputs='inputs_readable'),
       dict(id='rainfall',label='Rainfall: two series, one hundred observations',inputs='inputs_hierarchy')]


def lineage(folder,inputs):
    transform=e.read(inputs/'composition_transform.json')
    source_path=Path(transform['original_source']);registry=source_path.with_name('immutable_registry.json')
    original=e.load_source(source_path,registry)
    final=e.SafeET.fromstring((folder/'final/final_infographic.svg').read_bytes())
    plan=e.read(folder/'final/fit_plan.json');boxes={r['component_id']:r['box'] for r in plan}
    expected=[q['text'] for c in original.components if not c.chart for q in c.paragraphs]
    actual=[e.norm(''.join(n.itertext())) for n in final.iter() if n.get('data-source-text-id')]
    retained=e.audit(original,plan,final,e.read(inputs/'policy.json'))
    charts=[]
    for c in original.components:
        if not c.chart: continue
        node=next(n for n in final.iter() if n.get('data-component')==c.id)
        strings=[e.norm(''.join(n.itertext())) for n in node.iter() if e.tag(n)=='text']
        if node.get('data-canonical-reflow'):
            check=verify(c,node)
        elif c.chart['kind']=='horizontal-bar':
            check=dict(passed=retained['data_geometry_verified'],records=len(c.chart['records']),verification='canonical_bar_geometry')
        else:
            check=dict(passed=retained['retained_native_chart_payloads_unchanged'],records=len(c.chart['records']),verification='unchanged_native_chart_payload')
        charts.append(dict(id=c.id,display_strings_unchanged=Counter(strings)==Counter(c.chart['strings']),**check))
    order=all(e.valid_pair(a,boxes[a.id],b,boxes[b.id],0)
        for i,a in enumerate(original.components) for b in original.components[i+1:])
    same_registry=e.sha(registry.read_bytes())==e.sha((inputs/'immutable_registry.json').read_bytes())
    audit=dict(passed=expected==actual and all(c['passed'] and c['display_strings_unchanged'] for c in charts)
        and order and same_registry and original.digest==transform['original_source_sha256']
        and retained['retained_native_media_payloads_unchanged'],
        original_source_sha256=original.digest,original_registry_unchanged=same_registry,
        original_prose_order_and_words_unchanged=expected==actual,original_layout_order_preserved=order,
        native_media_payloads_unchanged=retained['retained_native_media_payloads_unchanged'],
        original_canvas=transform['original_canvas'],final_canvas=[int(float(final.get('width'))),int(float(final.get('height')))],
        chart_checks=charts,plain_or_simplified_fallback_used=False)
    e.write(folder/'original_input_audit.json',audit)
    return audit


def main():
    notes=e.read(OUTPUT/'visual_review.json') if (OUTPUT/'visual_review.json').exists() else {}
    rows=[];sections=[]
    for case in CASES:
        root=OUTPUT/case['id']; inputs=root/case['inputs'];run=root/'run'
        state=e.read(run/'pipeline_status.json') if (run/'pipeline_status.json').exists() else dict(status='running_or_not_started')
        checked=None
        if state['status']=='validated_draft': checked=lineage(run,inputs)
        final=run/'final/final_infographic.png'
        valid=bool(checked and checked['passed'] and final.exists())
        rows.append(dict(id=case['id'],status=state['status'],original_input_audit=checked,
            valid_full_illustrated_result=valid,visual_review=notes.get(case['id'])))
        def link(path,label):
            return f'<a href="{path.relative_to(OUTPUT).as_posix()}">{html.escape(label)}</a>' if path.exists() else ''
        links=' | '.join(filter(None,[link(run/'original_input_audit.json','Original-input audit'),
            link(run/'independent_audit.json','Rendered audit'),link(run/'final/final_infographic.svg','SVG'),
            link(inputs/'composition_transform.json','Composition transform'),link(inputs/'composition_guide.png','Measured guide'),
            link(run/'00_capacity/art_prompt.txt','Artwork prompt'),link(run/'00_capacity/artwork.png','Artwork only'),
            link(run/'03_typography_B/request.json','Typography prompt'),link(run/'04_component_B/request.json','Decoration prompt')]))
        original=inputs/'original.png'
        figures=f'<figure><figcaption>Original saved draft</figcaption><a href="{original.relative_to(OUTPUT).as_posix()}"><img src="{original.relative_to(OUTPUT).as_posix()}" alt="Original {case["id"]}"></a></figure>'
        if valid:
            figures+=f'<figure><figcaption>Full illustrated result</figcaption><a href="{final.relative_to(OUTPUT).as_posix()}"><img src="{final.relative_to(OUTPUT).as_posix()}" alt="Full illustrated {case["id"]}"></a></figure>'
        else: figures+='<figure><figcaption>No complete accepted result yet</figcaption><p>No simpler design or earlier stage is substituted.</p></figure>'
        sections.append(f'<section><h2>{html.escape(case["label"])}</h2><p>{html.escape(state["status"])}</p><p>{links}</p><p>{html.escape(notes.get(case["id"],"Visual review pending; technical validity alone does not establish aesthetic quality."))}</p><div class="compare">{figures}</div></section>')
    e.write(OUTPUT/'results.json',dict(cases=rows,full_results=sum(r['valid_full_illustrated_result'] for r in rows),
        simple_fallback_enabled=False,retrieval_changed=False,chart_selection_changed=False,platform_modified=False))
    (OUTPUT/'index.html').write_text('''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Integrated composition tests</title><style>*{box-sizing:border-box}body{margin:0;background:#f6f8f8;color:#172d30;font:15px/1.55 system-ui}main{max-width:1560px;margin:auto;padding:28px}h1,h2{font-family:Georgia}h1{font-size:34px}h2{font-size:25px}p{max-width:1100px}section{padding:24px 0;border-top:1px solid #bdcbce}.compare{display:grid;grid-template-columns:1fr 1fr;gap:24px;align-items:start}figure{margin:0;min-width:0}figcaption{font-weight:600;margin:8px 0}img{width:100%;height:auto;display:block}a{color:#086a70}@media(max-width:800px){main{padding:16px}.compare{grid-template-columns:1fr}h1{font-size:28px}}</style></head><body><main><h1>Integrated composition, without simplified fallbacks</h1><p>Same original words, records, field mappings and chart types. Charts are re-rendered from canonical records; only unoccupied horizontal bands are removed to compact the selected arrangement. The original relative block order is checked again on the final result.</p><p>Only a complete illustrated composition with both refinement stages and independent validation can appear as a result here. No plain chart, alternate layout or earlier rendering stage is substituted. Human aesthetic and semantic review remains required. These saved inputs retain legacy wording; this experiment does not claim to correct upstream narrative quality.</p><p><a href="results.json">Structured results</a> | <a href="README.md">Method and limitations</a></p>'''+''.join(sections)+'</main></body></html>',encoding='utf-8')
    print([(r['id'],r['status'],r['valid_full_illustrated_result']) for r in rows])


if __name__=='__main__': main()
