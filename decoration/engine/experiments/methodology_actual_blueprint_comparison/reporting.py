"""OpenAI/Claude report for fresh generation from actual infographic blueprints.

Historical v4 composites are visual references only. This independently loaded
reporting module never edits the preserved cached or two-model implementations.
"""
from __future__ import annotations

import html
import importlib.util
import json
import os
from pathlib import Path
import re
import zipfile

HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
SOURCE = PIPELINE / 'outputs/frozen_multimodel_20261128_v4'
spec = importlib.util.spec_from_file_location('_actual_blueprint_three_model_reporting',
    HERE.parent / 'methodology_cached_comparison/reporting.py')
cached = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cached)
CASES, PROFILES, LABELS = cached.CASES, ('gpt', 'claude'), cached.LABELS
cached.PROFILES = PROFILES
cached.base.PROFILES = PROFILES
base = cached.base
_original_row, _original_card = cached._row, cached._card
_original_gallery, _original_package = cached._gallery, cached._package


def _blueprint(root, profile, case):
    folder = root / 'jobs' / profile / case
    job = base._read(folder / 'job.json', {})
    attempt = (job.get('selected') or {}).get('artwork', {}).get('attempt')
    paths = [folder / 'spread/adapter_request.json']
    if attempt in (1, 2):
        paths.append(folder / f'prepared_{attempt:02d}/adapter_request.json')
    paths += [folder / 'prepared_02/adapter_request.json', folder / 'prepared_01/adapter_request.json']
    for path in paths:
        request = base._read(path, {})
        source = base._resolve(request.get('blueprint_path'), root, folder)
        if source:
            return base._relative(source, root)
    return None


def _row(root, profile, case, initial):
    row = _original_row(root, profile, case, initial)
    row.pop('cached_artwork_reused', None)
    row['generation_input'] = 'actual_informative_blueprint_and_grounded_brief'
    row['earlier_artwork_adopted_as_new'] = False
    row['full_page_blueprint'] = _blueprint(root, profile, case)
    return row


def _fresh_text(text):
    return (text.replace('three provider workflows', 'two provider workflows')
        .replace('three workflows', 'two workflows')
        .replace('of 60 workflows', 'of 40 workflows')
        .replace('Method-aligned cached comparison', 'Actual-blueprint methodology comparison')
        .replace('method-aligned cached comparison', 'actual-blueprint methodology comparison')
        .replace('Cached initial painting with one eligible seam edit.', 'Freshly generated painting with one eligible seam edit.')
        .replace('Cached initial painting; no new full-page request.', 'Fresh full-page generation is recorded separately from any seam edit.')
        .replace('Method-aligned composite', 'Fresh method-aligned composite'))


def _card(root, row):
    card = _fresh_text(_original_card(root, row))
    if row.get('full_page_blueprint'):
        url = cached.quote(row['full_page_blueprint'], safe='/@:')
        card = card.rsplit('</article>', 1)[0] + '<p class="links"><a href="' + url + '">Actual full-page model blueprint</a></p></article>'
    return card


def _gallery(root, cases, summary):
    _original_gallery(root, cases, summary)
    path = root / 'GALLERY.html'
    page = _fresh_text(path.read_text(encoding='utf-8'))
    page = page.replace(
        'Twenty canonical layouts, two provider workflows. Existing provider paintings are reused where available; native composition follows the documented Route A/B procedure. Each pair shows the earlier v4 final composite and the new method-aligned result.',
        'Twenty canonical layouts, two provider workflows. This experiment requests fresh artwork from each model using the actual informative infographic blueprint and a grounded scene brief. Each pair shows the earlier v4 final composite and the new method-aligned result. No earlier painting is adopted as a fresh generation.')
    page = page.replace(
        'An earlier final image may contain historical repairs; the re-evaluation starts from the recorded initial painting, not from a chosen successful final.',
        'Earlier final images are historical visual references only. The new workflow supplies the actual native infographic as a visual blueprint; generated scenery must contain no intentional native words, numbers or chart marks. Native content is composed locally afterwards.')
    table = '<div class="table-scroll"><table><tr><th>Workflow</th><th>Finished / 20</th><th>PNG exports</th><th>SVG exports</th><th>All passive checks pass</th><th>Fresh prepared pages</th><th>Expanded-page calls</th><th>Seam calls</th></tr>'
    for profile in PROFILES:
        row = summary['profiles'][profile]
        table += '<tr><td>' + LABELS[profile] + '</td>' + ''.join('<td>' + str(row[key]) + '</td>'
            for key in ['terminal', 'png_exports', 'svg_exports', 'all_passive_diagnostics_passed'])
        table += ''.join('<td>' + str(row['api_calls'][key]) + '</td>'
            for key in ['prepared_full_pages', 'spread_generation', 'masked_edit']) + '</tr>'
    table += '</table></div>'
    page, count = re.subn(r'<div class="table-scroll"><table>.*?</table></div>', lambda _: table, page, count=1, flags=re.S)
    if count != 1:
        raise ValueError('Expected the report summary table before replacing its fresh-call columns.')
    page = page.replace('grid-template-columns:repeat(3,minmax(0,1fr))',
                        'grid-template-columns:repeat(2,minmax(0,1fr))')
    if not summary['complete']:
        page = page.replace('<meta charset="utf-8">',
            '<meta charset="utf-8"><meta http-equiv="refresh" content="20">', 1)
        page = page.replace('</h1>', '</h1><p id="live-gallery-note">'
            'Live gallery: refreshes automatically every 20 seconds. '
            'New images appear as each workflow finishes.</p>', 1)
    persistent_filter = '''<script>(()=>{
      const buttons=[...document.querySelectorAll('[data-filter]')];
      for(const button of buttons)button.addEventListener('click',()=>{
        try{history.replaceState(null,'','#route='+button.dataset.filter);}catch(_){}
      });
      const selected=new URLSearchParams(location.hash.slice(1)).get('route');
      const button=buttons.find(b=>b.dataset.filter===selected);if(button)button.click();
    })();</script>'''
    page=page.replace('</html>',persistent_filter+'</html>',1)
    temporary = path.with_name(path.name + '.actual-blueprint.writing')
    temporary.write_text(page, encoding='utf-8')
    os.replace(temporary, path)


def _package(root, profile, cases):
    package = _original_package(root, profile, cases)
    path = Path(package['archive'])
    temporary = path.with_name(path.name + '.actual-blueprint.writing')
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=4) as target:
        for entry in source.infolist():
            data = source.read(entry.filename)
            if entry.filename.endswith('.html') or entry.filename == 'README.txt':
                text = _fresh_text(data.decode('utf-8'))
                if entry.filename == 'README.txt':
                    text += ('Fresh model requests use actual informative infographic blueprints plus grounded briefs. '
                             'Earlier v4 paintings are not adopted as new generation results. Native content bypasses artwork generation.\n')
                data = text.encode('utf-8')
            target.writestr(entry, data)
    with zipfile.ZipFile(temporary) as result:
        if result.testzip() is not None:
            raise ValueError('Fresh actual-blueprint result package failed its CRC check.')
    os.replace(temporary, path)
    package.update(sha256=base._sha(path), bytes=path.stat().st_size,
                   generation_input='actual_informative_blueprint_and_grounded_brief',
                   earlier_artwork_adopted_as_new=False)
    return package


cached._row, cached._card = _row, _card
cached._gallery, cached._package = _gallery, _package


def build(root, *, complete=False):
    cached.SOURCE = SOURCE
    if complete:
        records=[base._read(Path(root)/'jobs'/profile/case/'job.json',{})
                 for profile in PROFILES for case in CASES]
        if not all(record.get('terminal') for record in records):
            raise ValueError('Final packages require all 40 terminal outcomes.')
    summary = cached.build(root, complete=complete)
    summary['planned_workflows']=len(CASES)*len(PROFILES)
    summary['schema'] = 'riskscribe.methodology.actual_blueprint_comparison_batch.v1'
    summary['historical_comparison_source_run'] = summary.pop('source_run')
    summary.update(fresh_artwork_requested=True,
        generation_input='actual_informative_blueprint_and_grounded_brief',
        earlier_artwork_adopted_as_new=False,
        artwork_preparation_is_separate_from_postfit_seam_budget=True)
    base._write(Path(root) / 'batch_summary.json', summary)
    return summary
