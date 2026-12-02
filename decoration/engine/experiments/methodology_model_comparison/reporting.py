"""Offline gallery and portable exports for the documented-method comparison.

Reporting never invokes a model, changes case artifacts, adds approval scores,
or hides exports with diagnostic warnings.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import html
import json
import os
from pathlib import Path
from urllib.parse import quote
import zipfile

from PIL import Image, ImageDraw, ImageFont, ImageOps

CASES = tuple(f'case_{i:02d}' for i in range(1, 21))
PROFILES = ('gpt', 'claude')
LABELS = {'gpt': 'OpenAI', 'claude': 'Claude'}
ROUTES = {'immersive_in_place': 'A', 'expanded_editorial_spread': 'B', 'A': 'A', 'B': 'B'}
CALL_KEYS = ('direction_a', 'direction_b_shared_allocation', 'prepared_full_pages', 'spread_generation', 'masked_edit', 'vlm')


def _read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return default


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.writing')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def _sha(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def _resolve(value, root, folder=None):
    if not isinstance(value, (str, Path)) or not str(value):
        return None
    value = Path(value)
    options = [value] if value.is_absolute() else ([folder / value] if folder else []) + [root / value]
    return next((path.resolve() for path in options if path.is_file()), None)


def _relative(path, root):
    return os.path.relpath(path, root).replace('\\', '/') if path else None


def _url(path, root):
    return quote(_relative(path, root), safe='/@:')


def _route(value):
    return ROUTES.get(value)


def _diagnostic(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, dict) and isinstance(value.get('passed'), bool):
        return value['passed']
    return None


def _record(root, profile, case, initial):
    folder = root / 'jobs' / profile / case
    path = folder / 'job.json'
    job = _read(path)
    if not isinstance(job, dict):
        return {'case_id': case, 'profile_id': profile, 'recorded': False, 'terminal': False,
                'status': 'pending', 'initial_route': initial, 'route': initial,
                'final_png': None, 'final_svg': None, 'artwork': None, 'job_report': None,
                'diagnostics': {key: None for key in ('canonical', 'chromium', 'wcag')},
                'api_calls': {key: 0 for key in CALL_KEYS}, 'warnings': [], 'method_contract_passed': None}
    if job.get('profile_id') != profile or job.get('case_id') != case:
        raise ValueError('A case report identity differs from its folder.')
    final = job.get('final') or {}
    resolved = {kind: _resolve(final.get(kind), root, folder) for kind in ('png', 'svg')}
    diagnostics = {key: _diagnostic(job.get('diagnostics', {}).get(key)) for key in ('canonical', 'chromium', 'wcag')}
    calls = {key: job.get('api_calls', {}).get(key, 0) for key in CALL_KEYS}
    calls = {key: value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0 for key, value in calls.items()}
    return {'case_id': case, 'profile_id': profile, 'recorded': True,
            'terminal': bool(job.get('terminal')), 'status': job.get('status', 'unknown'),
            'initial_route': _route(job.get('initial_route')) or initial,
            'route': _route(job.get('route')) or initial,
            'final_png': _relative(resolved['png'], root), 'final_svg': _relative(resolved['svg'], root),
            'artwork': _relative(_resolve(job.get('artwork_path'), root, folder), root),
            'job_report': _relative(path, root), 'diagnostics': diagnostics, 'api_calls': calls,
            'method_contract_passed': _diagnostic(job.get('method_contract_passed')),
            'warnings': job.get('warnings') or [], 'error': str(job.get('error', '')),
            'source_svg_sha256': job.get('source_svg_sha256'),
            'all_passive_diagnostics_passed': all(value is True for value in diagnostics.values())}


def _aggregate(rows):
    return {'planned': len(rows), 'recorded': sum(row['recorded'] for row in rows),
            'terminal': sum(row['terminal'] for row in rows),
            'pending': sum(not row['terminal'] for row in rows),
            'png_exports': sum(bool(row['final_png']) for row in rows),
            'svg_exports': sum(bool(row['final_svg']) for row in rows),
            'stage_failed': sum(row['terminal'] and row['status'] == 'stage_failed' for row in rows),
            'terminal_without_png': sum(row['terminal'] and not row['final_png'] for row in rows),
            'all_passive_diagnostics_passed': sum(row.get('all_passive_diagnostics_passed', False) for row in rows),
            'method_contract_passed': sum(row['method_contract_passed'] is True for row in rows),
            'diagnostics': {key: {'passed': sum(row['diagnostics'][key] is True for row in rows),
                                  'failed': sum(row['diagnostics'][key] is False for row in rows),
                                  'unmeasured': sum(row['diagnostics'][key] is None for row in rows)}
                            for key in ('canonical', 'chromium', 'wcag')},
            'api_calls': {key: round(sum(row['api_calls'][key] for row in rows), 9) for key in CALL_KEYS}}


def _status(row):
    if not row['terminal']:
        return 'Pending' if not row['recorded'] else 'In progress'
    if not row['final_png']:
        return 'Stage failed — no final PNG' if row['status'] == 'stage_failed' else 'No final PNG available'
    if row['status'] == 'stage_failed':
        return 'Export available — stage failure recorded'
    if row.get('all_passive_diagnostics_passed'):
        return 'Exported — passive diagnostics passed'
    return 'Exported — inspect passive diagnostics'


def _text(value):
    return 'pass' if value is True else 'warning' if value is False else 'unmeasured'


def _badge(route):
    return '<span class="route route-' + (route or 'unknown').lower() + '">Route ' + (route or 'unrecorded') + '</span>'


def _card(row, root):
    label = LABELS[row['profile_id']]
    route = 'Initial ' + _badge(row['initial_route']) + ' → Final ' + _badge(row['route'])
    figure = ('<a href="' + quote(row['final_png'], safe='/@:') + '"><img loading="lazy" src="' +
              quote(row['final_png'], safe='/@:') + '" alt="' + row['case_id'] + ' ' + label + ' final result"></a>') if row['final_png'] else (
              '<div class="missing">No final image is available. ' +
              ('The workflow is pending.' if not row['terminal'] else 'Inspect the saved stage failure.') + '</div>')
    links = ' · '.join('<a href="' + quote(row[key], safe='/@:') + '">' + name + '</a>'
                       for key, name in [('final_png', 'Final PNG'), ('final_svg', 'Native SVG'),
                                         ('artwork', 'Artwork used'), ('job_report', 'Case report')]
                       if row[key])
    diagnostics = '<br>'.join(label + ': ' + _text(row['diagnostics'][key]) for key, label in [
        ('canonical', 'Canonical preservation'), ('chromium', 'Chromium geometry'), ('wcag', 'Pixel contrast')])
    warnings = ''
    if row['warnings'] or row.get('error'):
        warnings = '<details><summary>Warnings and errors</summary><pre>' + html.escape(json.dumps(
            {'warnings': row['warnings'], 'error': row.get('error', '')}, indent=2, ensure_ascii=False)) + '</pre></details>'
    return ('<article><h3>' + label + '</h3><p class="routes">' + route + '</p>'
            '<p class="status">' + html.escape(_status(row)) + '</p>' + figure +
            '<p class="links">' + links + '</p><p class="diagnostics">' + diagnostics + '<br>'
            'Method contract: ' + _text(row['method_contract_passed']) + '</p>' + warnings + '</article>')


def _gallery(root, cases, summary):
    counts = summary['initial_route_counts']
    total = summary['totals']
    table = '<div class="table-scroll"><table><tr><th>Workflow</th><th>Finished / 20</th><th>PNG exports</th><th>SVG exports</th><th>All passive checks pass</th><th>Failed stages</th></tr>'
    for profile in PROFILES:
        row = summary['profiles'][profile]
        table += '<tr><td>' + LABELS[profile] + '</td>' + ''.join('<td>' + str(row[key]) + '</td>'
            for key in ('terminal', 'png_exports', 'svg_exports', 'all_passive_diagnostics_passed', 'stage_failed')) + '</tr>'
    table += '</table></div>'
    filters = '<nav aria-label="Filter cases by initial route" class="filters"><strong>Initial layout route</strong><div class="buttons">'
    for value, label in [('all', 'All cases'), ('A', 'Route A'), ('B', 'Route B')]:
        count = len(cases) if value == 'all' else counts.get(value, 0)
        filters += '<button type="button" data-filter="' + value + '" aria-pressed="' + str(value == 'all').lower() + '">' + label + ' (' + str(count) + ')</button>'
    filters += '</div><p id="filter-count" role="status" aria-live="polite">Showing all 20 cases.</p></nav>'
    sections = []
    for case in cases:
        original = ('<a href="' + quote(case['original'], safe='/@:') + '"><img loading="lazy" src="' +
                    quote(case['original'], safe='/@:') + '" alt="' + case['case_id'] + ' original layout"></a>') if case['original'] else '<div class="missing">Original preview unavailable.</div>'
        sections.append('<section data-route="' + (case['initial_route'] or 'unknown') + '"><h2>' + case['case_id'] +
            ' ' + _badge(case['initial_route']) + '</h2><div class="case"><article><h3>Original native SVG</h3>' + original +
            '</article>' + ''.join(_card(case['profiles'][p], root) for p in PROFILES) + '</div></section>')
    packages = ''
    if summary['packages']:
        packages = '<p>' + ' · '.join('<a href="' + quote(Path(p['archive']).name) + '">' + LABELS[p['profile_id']] + ' portable results ZIP</a>' for p in summary['packages']) + '</p>'
    script = '''<script>(()=>{const rows=[...document.querySelectorAll('section[data-route]')];const buttons=[...document.querySelectorAll('[data-filter]')];function apply(value){const selected=['A','B'].includes(value)?value:'all';let count=0;for(const row of rows){row.hidden=selected!=='all'&&row.dataset.route!==selected;if(!row.hidden)count++;}for(const button of buttons)button.setAttribute('aria-pressed',String(button.dataset.filter===selected));document.getElementById('filter-count').textContent=`Showing ${count} of ${rows.length} cases — ${selected==='all'?'all routes':'initial Route '+selected}.`;}for(const button of buttons)button.addEventListener('click',()=>apply(button.dataset.filter));apply('all');})();</script>'''
    style = '''body{font:16px Arial,sans-serif;line-height:1.45;color:#17323b;background:#f4f2ed;margin:24px}h1{font-size:28px}h2{margin-top:36px}.case{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}article{background:#fff;border:1px solid #ccd7d7;padding:12px;min-width:0}h3{font-size:18px;margin:0 0 10px}img{width:100%;height:auto;display:block}a{color:#24676c}.status{font-weight:bold}.missing{padding:24px 14px;min-height:220px;background:#edf0ed}.links,.diagnostics,.routes{font-size:13px}.route{display:inline-block;padding:2px 8px;border-radius:4px;font-size:13px;font-weight:bold}.route-a{background:#dcece4;color:#244f3b}.route-b{background:#d4e8f4;color:#214c67}.filters{position:sticky;top:0;z-index:3;background:#f4f2ed;border-block:1px solid #ccd7d7;padding:12px 0;margin-top:22px}.buttons{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}button{font:inherit;font-weight:bold;min-height:44px;padding:8px 14px;border:1px solid #8da5a8;border-radius:5px;color:#17323b;background:white;cursor:pointer}button[aria-pressed="true"]{background:#24676c;color:white}button:focus-visible{outline:3px solid #9b6728;outline-offset:3px}#filter-count{font-size:14px;margin:8px 0 0}section[hidden]{display:none!important}table{border-collapse:collapse;background:#fff}th,td{padding:8px 12px;border:1px solid #ccd7d7;text-align:left}.table-scroll{overflow-x:auto}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}@media(max-width:900px){.case{grid-template-columns:1fr}body{margin:16px}}'''
    page = ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Documented methodology — OpenAI and Claude comparison</title><style>' + style + '</style>'
        '<h1>Documented methodology comparison</h1><p>Twenty canonical layouts, OpenAI and Claude. Artwork preparation is recorded separately from Route A fitting and its optional single seam repair. Route B plans an expanded spread before its single artwork request.</p>'
        '<p>OpenAI supplies raster artwork; Claude supplies SVG artwork rendered locally. Native content remains code-owned. Diagnostics are passive and do not withhold exports. No aesthetic approval score or model-review veto is applied.</p>'
        '<p>' + str(total['terminal']) + ' of 40 workflows finished; ' + str(total['png_exports']) + ' PNG and ' + str(total['svg_exports']) + ' SVG exports currently available.</p>' + table +
        '<p><a href="CONTACT_SHEET.png">Contact sheet</a> · <a href="batch_summary.json">Batch summary</a> · <a href="failure_breakdown.json">Failures and warnings</a></p>' + packages + filters + ''.join(sections) +
        '<p>Filters use the shared initial route. Each workflow records its final route separately because a Route A fitting failure may escalate to Route B before any seam dispatch. A diagnostic pass is not a claim of artistic quality or complete accessibility conformance.</p>' + script + '</html>')
    temporary = root / 'GALLERY.html.writing'
    temporary.write_text(page, encoding='utf-8')
    os.replace(temporary, root / 'GALLERY.html')


def _font(size, bold=False):
    names = ['C:/Windows/Fonts/arialbd.ttf' if bold else 'C:/Windows/Fonts/arial.ttf',
             '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf' if bold else '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf']
    return next((ImageFont.truetype(path, size) for path in names if Path(path).is_file()), ImageFont.load_default())


def _contact_sheet(root, cases):
    gap, column, height, header = 14, 306, 304, 90
    sheet = Image.new('RGB', (column * 3 + gap * 4, header + len(cases) * height + gap), '#f4f2ed')
    draw = ImageDraw.Draw(sheet)
    draw.text((gap, 15), 'Documented methodology — all 20 cases', fill='#17323b', font=_font(25, True))
    for index, title in enumerate(['Original layout', 'OpenAI', 'Claude']):
        draw.text((gap + index * (column + gap), 56), title, fill='#17323b', font=_font(18, True))
    for index, case in enumerate(cases):
        top = header + index * height
        rows = [(case['original'], case['case_id'] + ' | initial Route ' + (case['initial_route'] or '?'))]
        rows += [(case['profiles'][p]['final_png'], 'Route ' + (case['profiles'][p]['route'] or '?') + ' | ' +
                  ('export available' if case['profiles'][p]['final_png'] else 'no final PNG')) for p in PROFILES]
        for col, (path, label) in enumerate(rows):
            left = gap + col * (column + gap)
            draw.text((left, top), label, fill='#17323b', font=_font(14, True))
            box = (column, height - 34)
            draw.rectangle([left, top + 24, left + column, top + height - 10], fill='white', outline='#ccd7d7')
            if path:
                with Image.open(root / path) as image:
                    resized = ImageOps.contain(image.convert('RGB'), box, Image.Resampling.LANCZOS)
                sheet.paste(resized, (left + (box[0] - resized.width) // 2, top + 25 + (box[1] - resized.height) // 2))
            else:
                draw.text((left + 12, top + 90), 'No final PNG available' if col else 'No original preview', fill='#52676f', font=_font(15))
    temporary = root / 'CONTACT_SHEET.writing.png'
    sheet.save(temporary, dpi=(150, 150))
    os.replace(temporary, root / 'CONTACT_SHEET.png')


def _package(root, profile, cases):
    target = root / (LABELS[profile] + '_20_Results.zip')
    temporary = root / (target.name + '.writing')
    copied = set()
    cards = []
    with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=4) as bundle:
        bundle.writestr('README.txt', 'Twenty documented-method outcomes. Native exports and passive diagnostics are separate. Missing images remain recorded failures. Artwork medium: ' + ('raster' if profile == 'gpt' else 'SVG rendered locally') + '. No aesthetic approval scores are asserted.\n')
        for case in cases:
            row = case['profiles'][profile]
            base = case['case_id']
            report = dict(row, original=case['original'])
            bundle.writestr(base + '/report.json', json.dumps(report, indent=2, ensure_ascii=False) + '\n')
            exported = {}
            for key, filename in [('final_png', 'final_infographic.png'), ('final_svg', 'final_infographic.svg'),
                                  ('artwork', 'artwork.png')]:
                if row[key]:
                    name = base + '/' + filename
                    bundle.write(root / row[key], name)
                    copied.add(name)
                    exported[key] = name
            if row['job_report']:
                bundle.write(root / row['job_report'], base + '/job.json')
            if case['original']:
                bundle.write(root / case['original'], base + '/original_layout.png')
            visual = '<img src="' + exported['final_png'] + '" alt="' + base + '">' if exported.get('final_png') else '<p>No final PNG available.</p>'
            cards.append('<article><h2>' + base + '</h2><p>Initial Route ' + (case['initial_route'] or '?') + ' → Final Route ' +
                         (row['route'] or '?') + '</p><p>' + html.escape(_status(row)) + '</p>' + visual +
                         '<p><a href="' + base + '/report.json">Passive diagnostics</a></p></article>')
        bundle.writestr('INDEX.html', '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>' + LABELS[profile] + ' results</title><style>body{font:16px Arial;margin:24px;color:#17323b}main{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:20px}article{min-width:0}img{width:100%;height:auto}@media(max-width:800px){main{grid-template-columns:1fr}}</style>'
            '<h1>' + LABELS[profile] + ' — 20 recorded outcomes</h1><p>Exports retain passive diagnostics. No aesthetic approval scores are asserted.</p><main>' + ''.join(cards) + '</main></html>')
    with zipfile.ZipFile(temporary) as bundle:
        if bundle.testzip() is not None:
            raise ValueError('Portable results ZIP failed its CRC check.')
    os.replace(temporary, target)
    return {'profile_id': profile, 'archive': str(target), 'sha256': _sha(target), 'bytes': target.stat().st_size,
            'png_exports': sum(bool(case['profiles'][profile]['final_png']) for case in cases), 'outcomes': len(cases)}


def build(root, *, complete=False):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    unexpected = [path.name for path in (root / 'jobs').iterdir() if path.is_dir() and path.name not in PROFILES] if (root / 'jobs').is_dir() else []
    if unexpected:
        raise ValueError('This comparison only includes OpenAI and Claude.')
    cases = []
    for case in CASES:
        info = _read(root / 'inputs' / case / 'case_info.json', {})
        initial = _route(info.get('route') or info.get('routing', {}).get('route'))
        original = root / 'originals' / (case + '.png')
        cases.append({'case_id': case, 'initial_route': initial,
                      'original': _relative(original, root) if original.is_file() else None,
                      'profiles': {profile: _record(root, profile, case, initial) for profile in PROFILES}})
    records = [case['profiles'][profile] for case in cases for profile in PROFILES]
    summary = {'schema': 'riskscribe.methodology.comparison_batch.v1', 'case_count': 20, 'profile_ids': list(PROFILES),
               'planned_workflows': 40, 'complete': all(row['terminal'] for row in records),
               'initial_route_counts': dict(Counter(case['initial_route'] or 'unknown' for case in cases)),
               'profiles': {profile: _aggregate([case['profiles'][profile] for case in cases]) for profile in PROFILES},
               'totals': _aggregate(records), 'cases': cases, 'packages': [],
               'diagnostics_are_passive': True, 'aesthetic_approval_claimed': False,
               'shared_direction_calls_are_allocated_not_extra_calls_per_case': True}
    if complete and not summary['complete']:
        raise ValueError('Final packages require all 40 terminal outcomes.')
    failures = [row for row in records if row['terminal'] and (row['status'] == 'stage_failed' or not row['final_png'] or
                not row.get('all_passive_diagnostics_passed') or row['method_contract_passed'] is not True or row['warnings'])]
    _write(root / 'failure_breakdown.json', {'schema': 'riskscribe.methodology.failures_and_warnings.v1',
        'terminal_workflows_with_failures_or_warnings': len(failures), 'workflows': failures,
        'diagnostic_warnings_do_not_withhold_exports': True})
    _contact_sheet(root, cases)
    if complete:
        summary['packages'] = [_package(root, profile, cases) for profile in PROFILES]
    _write(root / 'batch_summary.json', summary)
    _gallery(root, cases, summary)
    return summary
