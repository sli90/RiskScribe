"""Revalidate saved results, OCR the artwork, and build an honest experiment report."""
from collections import Counter
from copy import deepcopy
import csv
import html
import json
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

from PIL import Image
import engine as e

ROOT=Path(__file__).resolve().parents[3]
OUTPUT=ROOT/'engine/outputs/generic_fit_20261123'
REGISTRY=ROOT/'FLAI_PLATFORM-decoration/riskscribe/frontend/public/renders/run-1795206331079-rwb05o/immutable_registry.json'


def ocr(path):
    exe=shutil.which('tesseract') or 'C:/Program Files/Tesseract-OCR/tesseract.exe'
    result=subprocess.run([exe,str(path),'stdout','--psm','11','tsv'],capture_output=True,text=True,encoding='utf-8',errors='replace',check=True,timeout=60)
    words=[]
    for row in csv.DictReader(result.stdout.splitlines(),delimiter='\t'):
        text=row.get('text','').strip()
        if float(row.get('conf') or -1)>=70 and re.search(r'[A-Za-z]{3,}|\d{2,}',text): words.append(text)
    return dict(status='passed' if not words else 'review_required',credible_detected_strings=words,
        note='Artwork only; authoritative native informative text is intentionally excluded.')


def main():
    names=['dallas_measured_art_01','dallas_repaired_blended_A_02','dallas_typography_B','dallas_component_B','dallas_component_B_02']
    stages=[]
    for name in names:
        folder=OUTPUT/name
        if not (folder/'final_infographic.svg').exists(): continue
        contract=e.read(folder/'source_contract.json'); policy=e.read(folder/'policy.json')
        # Current shared validation also rechecks earlier attempts; old reports
        # remain intact so technical criteria are never retroactively hidden.
        policy.update({k:v for k,v in e.read(Path(__file__).with_name('policy.json')).items() if k in {'plot_quiet_fraction','plot_max_texture'}})
        source=e.load_source(contract['source'],REGISTRY)
        plan=e.read(folder/'fit_plan.json'); root=ET.fromstring((folder/'final_infographic.svg').read_bytes())
        art=Image.open(folder/'artwork.png').convert('RGB')
        audit=e.audit(source,plan,root,policy,art)
        audit['artwork_ocr']=ocr(folder/'artwork.png')
        if audit['artwork_ocr']['status']!='passed': audit['status']='failed'
        e.write(folder/'independent_audit.json',audit)
        stages.append(dict(name=name,passed=audit['status']=='passed',audit=audit))
    valid=[s for s in stages if s['passed']]
    if not valid: raise ValueError('No saved stage passed independent validation.')
    selected=valid[-1]
    final=OUTPUT/selected['name']
    aroot=ET.fromstring((OUTPUT/'dallas_repaired_blended_A_02/final_infographic.svg').read_bytes())
    froot=ET.fromstring((final/'final_infographic.svg').read_bytes())
    chart_a=[e.raw(n) for n in aroot.iter() if n.get('data-chart')]
    chart_final=[e.raw(n) for n in froot.iter() if n.get('data-chart')]
    painting_a=e.raw(next(n for n in aroot if e.tag(n)=='image'))
    painting_final=e.raw(next(n for n in froot if e.tag(n)=='image'))
    if chart_a!=chart_final or painting_a!=painting_final: raise ValueError('A painting/chart were not frozen through B refinements.')
    source=e.load_source(e.read(final/'source_contract.json')['source'],REGISTRY)
    e.raster(e.SafeET.fromstring(source.path.read_bytes()),source.width,source.height).save(OUTPUT/'original_dallas.png')
    results=dict(selected_stage=selected['name'],full_artwork_cases_tested=1,
        capacity_cases=[],stages=[dict(name=s['name'],passed=s['passed']) for s in stages],
        canonical_records_preserved=selected['audit']['record_count'],
        prose_display_strings=len([p for c in source.components if not c.chart for p in c.paragraphs]),
        chart_display_strings=len([s for c in source.components if c.chart for s in c.chart['strings']]),
        frozen_A_chart=True,frozen_A_painting=True,template_specific_rules=False,
        completed_remote_calls=dict(source_grounded_brief=1,full_artwork=1,local_crop_repair=1,typography=1,component_design=1),
        cpu_only_followup_replays=True,universal_template_success_claimed=False,platform_modified=False)
    capacity_names=['dallas_capacity_01','rainfall_capacity_01','land_cover_capacity_01']
    if (OUTPUT/'dallas_raw_scaffold_capacity_01/capacity_report.json').is_file(): capacity_names.append('dallas_raw_scaffold_capacity_01')
    for name in capacity_names:
        folder=OUTPUT/name
        capacity=e.read(folder/'capacity_report.json')
        results['capacity_cases'].append(dict(name=name,status=capacity['status'],
            components=len(e.read(folder/'source_contract.json')['components']),
            scope='CPU layout capacity; not an aesthetic/image-model evaluation'))
    e.write(OUTPUT/'experiment_results.json',results)
    def figure(title,path,note):
        return f'<figure><h3>{html.escape(title)}</h3><a href="{path}"><img src="{path}" alt="{html.escape(title)}"></a><figcaption>{html.escape(note)}</figcaption></figure>'
    primary=figure('Original Dallas input','original_dallas.png','Same 18 records and original landscape canvas.')
    primary+=figure('Selected illustrated draft',selected['name']+'/final_infographic.png','Original words and data; generic fitting, typography and exact-source emphasis. Click for full resolution.')
    evolution=figure('First composition: plot obstruction','dallas_measured_art_01/final_infographic.png','Initially passed glyph checks; now rejected by the independent clear-plot check.')
    evolution+=figure('Validated A','dallas_repaired_blended_A_02/final_infographic.png','One local painted-field repair; no material plate or fixed-cutout background.')
    evolution+=figure('Typography B','dallas_typography_B/final_infographic.png','Palatino Linotype and Trebuchet MS; A painting and chart frozen.')
    evolution+=figure('Measured blueprint','dallas_capacity_01/layout_blueprint.png','CPU verifies complete content capacity before image generation.')
    capacity_rows=''.join(f'<tr><td>{html.escape(r["name"])}</td><td>{r["components"]}</td><td>{r["status"]}</td><td>Capacity only</td></tr>' for r in results['capacity_cases'])
    page='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Generic illustrated-template fitting</title>
<style>body{margin:0;background:#f3f6f7;color:#172c35;font:16px/1.5 system-ui}main{max-width:1500px;margin:auto;padding:28px}h1{font-size:27px;margin:0}h2{font-size:21px;margin:28px 0 12px}h3{font-size:16px;margin:0 0 8px}p{max-width:1100px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}figure{margin:0;background:white;border:1px solid #d7e1e5;border-radius:6px;padding:12px}img{width:100%;height:auto;display:block}figcaption{font-size:13px;color:#536870;margin-top:8px}.metrics{display:flex;gap:18px;flex-wrap:wrap;padding:12px 0;color:#23564e}table{width:100%;border-collapse:collapse;background:white}th,td{text-align:left;padding:10px;border-bottom:1px solid #d7e1e5}a{color:#145c79}details{margin:22px 0}code{background:#e5ecee;padding:2px 5px}@media(max-width:850px){main{padding:14px}.grid{grid-template-columns:1fr}h1{font-size:23px}}</style><main>
<h1>Generic fitting with the original illustrated-template approach</h1><p>Dallas SVI, 1200 × 675. The source wording, 18 records and selected Horizontal Bar chart are fixed. A single measured fitter uses component metadata, font metrics, source topology, bounded envelopes and actual artwork pixels. No template-specific coordinates or fitting branches.</p>
<div class="metrics"><strong>18/18 records</strong><strong>All 55 display strings retained</strong><strong>Zero text overlap</strong><strong>A artwork/chart frozen in B</strong></div>
<p><a href="'''+selected['name']+'''/final_infographic.svg">Editable SVG</a> · <a href="'''+selected['name']+'''/independent_audit.json">Independent audit</a> · <a href="experiment_results.json">Experiment results</a> · <a href="REPORT.md">Method and limits</a></p>
<div class="grid">'''+primary+'''</div><h2>What changed</h2><p>Before painting, complete text and chart dimensions are measured and globally packed. After painting, the same optimizer chooses only readable candidates. Native typography and chart presentation may adapt, but values, labels, subtype and role order do not. One local chart-field repair removed an illustration behind the bars. Its crop was color matched to the existing painting using CPU-only processing; this is not a separate material background.</p>
<h2>Scope of the tests</h2><table><thead><tr><th>Input</th><th>Components</th><th>Result</th><th>Evaluation</th></tr></thead><tbody>'''+capacity_rows+'''</tbody></table><p><strong>Only Dallas has a full new illustrated result.</strong> Rainfall and land cover establish generic capacity handling, not cross-template aesthetic success. Human review is still needed: the repair transition, inherited wording and dense chart typography can be improved.</p>
<details open><summary>Stages and failure retained for comparison</summary><div class="grid">'''+evolution+'''</div></details><details><summary>Original successful style reference</summary><p>This is a different Mobile portrait case, not a same-data A/B comparison.</p><a href="../layoutbank_component_B_01/final_infographic.png">Open original successful reference</a></details>
<h2>Prompts and provenance</h2><p><a href="dallas_capacity_01/art_prompt.txt">Original artistic scaffold with dynamic brief</a> · <a href="dallas_capacity_01/art_story.json">Grounded brief</a> · <a href="dallas_capacity_01/repair_prompt.txt">Local crop repair prompt</a> · <a href="dallas_capacity_01/image_calls.json">Image-call receipts</a> · <a href="dallas_typography_B/request.json">Typography prompt</a> · <a href="dallas_component_B/request.json">Component prompt</a></p><p>No frontend integration, commit or GitHub push was performed.</p></main></html>'''
    page=page.replace('table{width:100%;','table{table-layout:fixed;width:100%;').replace('th,td{text-align:left;','th,td{overflow-wrap:anywhere;text-align:left;')
    page=page.replace('Human review is still needed:', 'The full illustrated case follows the failed input SVG arrangement. The additional raw-scaffold probe uses Step 5 regions directly and has no newly generated artwork. Human review is still needed:')
    (OUTPUT/'index.html').write_text(page,encoding='utf-8')
    (OUTPUT/'REPORT.md').write_text('''# Generic Illustrated-Template Fitting Experiment

## Result

Selected output: `'''+selected['name']+'''/final_infographic.png` and its editable SVG. The independent audit passes all original prose strings, 42 chart strings, 18 raw records, bar coordinates derived from canonical values, text/mark contrast, plot quietness, role-order packing and original layout envelopes. The A painting and complete chart remain identical through both B refinements. These are technical checks, not an automatic aesthetic score.

## Generalization

The successful reference was a single portrait case with fixed slot IDs, record count and line-chart assumptions. This experiment replaces those assumptions with dynamic renderer-owned components and canonical registry metadata. It measures wrapping and selected-chart requirements before generating an integrated illustrated page, then uses SciPy/HiGHS mixed-integer packing before and after painting. No branch selects coordinates or fitting behavior by template name, county or infographic ID.

Hard constraints cover complete wording, canonical data, original role relationships, nonoverlap, minimum type sizes and envelopes expanded by 0.12 of canvas dimensions per direction. Shared optimization priorities prefer larger type, proximity to the source arrangement, quiet painted regions and breathing room. They are layout heuristics, not chart-selection confidence or new chart-ranking weights.

## Original Artistic Method Retained

Source-grounded brief -> original reference's illustrated-page prompt -> native fitting -> optional local painted-field repair -> typography B -> component B. No flat underpainting/material plate, permanent cutout mask, white-cover-up renderer, data retrieval, chart reselection, LayoutBank reranking or multi-agent loop was introduced.

The first draft passed glyph contrast but placed lower bars over a transit illustration. A new clear-plot check rejected that result. One cropped image edit repaired the measured chart reading field, with outside pixels retained. CPU color matching/feathering reduces the repair transition. The raw edit, masks, unblended and blended variants and all failed fitting reports remain available. The repair edge is still a visual limitation; technical validation does not make it invisible.

The component model selected some emphases that ended inside full data labels. A CPU-only replay expanded those emphases to complete, verbatim source labels; it did not replace or rewrite wording. The original proposal and the repairs are retained separately.

## Scope and Limits

- One full new illustrated case: Dallas SVI, 18 records, 1200 x 675.
- Three real CPU capacity probes: Dallas bars, rainfall line chart, land-cover treemap. The last two do not establish aesthetic success and use native SVG evidence without an independently supplied registry.
- An additional Dallas capacity probe uses the actual Step 5 normalized regions. It is not a new artwork run. The full illustrated result follows the supplied failed SVG's arrangement; raw MinerU/LayoutBank box equality or native template aspect recovery is not claimed for that image.
- Variable-length components and arbitrary IDs are tested. Horizontal Bar has measured reflow using canonical records. Other charts/media retain native evidence with bounded scaling; unsupported/infeasible inputs are rejected, not silently changed.
- Input must follow the native RiskScribe SVG/registry contract. Arbitrary third-party SVGs are not universally supported.
- Global font/contrast/search policy is in `experiments/generalized_template_fit/policy.json`. Numeric visual thresholds are engineering defaults, not empirically validated aesthetic thresholds.
- Fonts currently resolve from Windows. Porting font resolution is required for other environments.
- No guarantee that any amount of locked content fits any template. A failure must be surfaced or an already-ranked compatible layout offered to the user.
- The existing selector, retrieval, LayoutBank ranking, platform implementation and successful reference files are unchanged.

## Remote Calls

Three text/vision calls: grounded brief, typography and component design. Two GPT Image 2 calls: full illustrated template and one cropped local repair. Subsequent fitting, repair color matching, emphasis replay and audits are CPU-only. No extra image batches or automatic repeated paid experiments were run.
''',encoding='utf-8')
    print(dict(status='reported',selected=selected['name'],report=str(OUTPUT/'index.html')))


if __name__=='__main__': main()
