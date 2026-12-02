"""Truthful execution-stage views for the supplemental recovery invocation.

All generation, fitting and composition remain in the preserved controller.
This module only rewrites mutable report files and reads recorded artifacts.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import html
import importlib.util
import json
import os
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('_brief_recovery_actual_reporting',
    HERE.parent / 'methodology_actual_blueprint_comparison/reporting.py')
original = importlib.util.module_from_spec(spec)
spec.loader.exec_module(original)
base = original.base
PROFILES = ('gpt', 'claude')
LABELS = {'gpt': 'OpenAI', 'claude': 'Claude'}


def _read(path, default=None):
    return base._read(path, default)


def _sha(path):
    return base._sha(path)


def _rel(path, root):
    return os.path.relpath(path, root).replace('\\', '/') if path else None


def _path(value, root, folder=None):
    return base._resolve(value, root, folder)


def _result_paths(folder, prefix):
    return sorted(folder.glob(prefix + '*/result.json'), key=lambda p: p.stat().st_mtime, reverse=True)


def execution_status(folder, job):
    """Read the completed execution path, not just its contrast result."""
    if not job or not job.get('terminal'):
        return {'code': 'pending', 'label': 'Pending or in progress',
                'detail': 'A terminal result has not been recorded.', 'evidence': None}
    if job.get('native_paper_fallback') or job.get('retained_artwork_cpu_fallback') or job.get('status') == 'stage_failed':
        kind = 'native paper' if job.get('native_paper_fallback') else 'retained artwork' if job.get('retained_artwork_cpu_fallback') else 'recorded export'
        return {'code': 'execution_fallback', 'label': 'Execution fallback — ' + kind,
                'detail': 'A provider or execution stage failed. The available native export is a fallback, even if its passive diagnostics pass.',
                'evidence': 'job.json'}
    route = base._route(job.get('route'))
    if route == 'B':
        return {'code': 'route_b_planned_placement', 'label': 'Route B — planned native placement',
                'detail': 'Native groups retain scale one and use the expanded layout plan. This is planned placement, not Route A observed-surface fitting.',
                'evidence': 'pending_b.json' if (folder / 'pending_b.json').is_file() else 'job.json'}
    for path in _result_paths(folder, 'after_seam'):
        result = _read(path, {})
        if result.get('warning') == 'local_cpu_fallback_after_one_seam_no_regeneration':
            return {'code': 'passive_after_seam_fallback',
                    'label': 'Route A — passive composition after seam; native fit unresolved',
                    'detail': 'The single seam edit was followed by a local composition fallback. Passing contrast or geometry diagnostics do not establish a completed surface fit.',
                    'evidence': str(path.relative_to(folder)).replace('\\', '/')}
        final = result.get('final') or {}
        if final.get('validated_native_fit_reused'):
            return {'code': 'completed_native_surface_fit_after_seam',
                    'label': 'Route A — completed native surface fit after one seam',
                    'detail': 'Native surface fitting completed after the eligible single seam edit. This is not an aesthetic approval.',
                    'evidence': str(path.relative_to(folder)).replace('\\', '/')}
    for path in _result_paths(folder, 'route_a'):
        result = _read(path, {})
        if result.get('status') == 'native_pass':
            return {'code': 'completed_native_surface_fit', 'label': 'Route A — completed native surface fit',
                    'detail': 'Observed-surface fitting and joint native placement completed. The fitter does not require every painted card to receive a separate block.',
                    'evidence': str(path.relative_to(folder)).replace('\\', '/')}
    return {'code': 'unresolved_execution_evidence', 'label': 'Export available — inspect execution evidence',
            'detail': 'The export is available, but no completed native-surface-fit receipt was found. Passive checks alone are not treated as proof of that fitting stage.',
            'evidence': 'job.json'}


def _brief_path(folder, job, root):
    shared = job.get('shared_direction') or {}
    shared_path = shared.get('path')
    candidates = ([Path(shared_path) / 'art_directions.json'] if shared_path else []) + [folder / 'direction/art_direction.json']
    return next((path.resolve() for path in candidates if path.is_file()), None)


def _prompt_path(folder, job):
    attempt = (job.get('selected') or {}).get('artwork', {}).get('attempt')
    candidates = [folder / 'spread/source_prompt.txt']
    if attempt in (1, 2):
        candidates.append(folder / f'prepared_{attempt:02d}/source_prompt.txt')
    candidates += [folder / 'prepared_02/source_prompt.txt', folder / 'prepared_01/source_prompt.txt']
    return next((path.resolve() for path in candidates if path.is_file()), None)


def _stages(root, summary):
    records = []
    for case in summary['cases']:
        for profile in PROFILES:
            row = case['profiles'][profile]
            folder = root / 'jobs' / profile / case['case_id']
            job = _read(folder / 'job.json', {})
            state = execution_status(folder, job)
            record = {'case_id': case['case_id'], 'profile_id': profile,
                'initial_route': row['initial_route'], 'route': row['route'],
                'terminal': row['terminal'], 'job_status': row['status'],
                'execution_status': state,
                'native_preview': case.get('original'),
                'background_used': row.get('artwork'),
                'final_png': row.get('final_png'), 'final_svg': row.get('final_svg'),
                'diagnostics': row['diagnostics'], 'warnings': row.get('warnings', []),
                'job_report': row.get('job_report'),
                'brief': _rel(_brief_path(folder, job, root), root),
                'full_page_prompt': _rel(_prompt_path(folder, job), root),
                'model_blueprint': row.get('full_page_blueprint'),
                'aesthetic_approval_claimed': False}
            if state['evidence']:
                record['execution_evidence'] = _rel(folder / state['evidence'], root)
            records.append(record)
    return records


def _asset(path, caption, root, missing):
    if not path:
        image = '<div class="missing">' + html.escape(missing) + '</div>'
    else:
        url = quote(path, safe='/@:')
        image = '<a href="' + url + '"><img loading="lazy" src="' + url + '" alt="' + html.escape(caption, quote=True) + '"></a>'
    return '<article><h3>' + html.escape(caption) + '</h3>' + image + '</article>'


def _gallery(root, summary, records):
    complete = summary['complete']
    meta = '' if complete else '<meta http-equiv="refresh" content="20">'
    controls = '<nav class="filters"><div><strong>Initial route</strong><div class="buttons" role="group" aria-label="Initial route filter">'
    for route, label in [('all', 'All routes'), ('A', 'Route A'), ('B', 'Route B')]:
        controls += '<button type="button" data-route-filter="' + route + '" aria-pressed="' + str(route == 'all').lower() + '">' + label + '</button>'
    controls += '</div></div><div><strong>Model workflow</strong><div class="buttons" role="group" aria-label="Model filter">'
    for profile, label in [('all', 'Both models'), ('gpt', 'OpenAI'), ('claude', 'Claude')]:
        controls += '<button type="button" data-model-filter="' + profile + '" aria-pressed="' + str(profile == 'all').lower() + '">' + label + '</button>'
    controls += '</div></div><p id="filter-count" role="status" aria-live="polite">Showing all 40 workflows.</p></nav>'
    sections = []
    for row in records:
        state = row['execution_status']
        links = []
        for key, label in [('final_svg', 'Final SVG'), ('brief', 'Art brief'), ('full_page_prompt', 'Full-page prompt'),
                           ('model_blueprint', 'Recorded model blueprint'), ('execution_evidence', 'Execution evidence'), ('job_report', 'Case report')]:
            if row.get(key):
                links.append('<a href="' + quote(row[key], safe='/@:') + '">' + label + '</a>')
        diagnostics = ' · '.join(label + ': ' + base._text(row['diagnostics'][key]) for key, label in [
            ('canonical', 'Canonical'), ('chromium', 'Chromium'), ('wcag', 'Pixel contrast')])
        body = _asset(row['native_preview'], '1  Native SVG content', root, 'Original preview unavailable.')
        body += '<span class="arrow" aria-hidden="true">→</span>'
        body += _asset(row['background_used'], '2  Background actually used', root, 'No final composition background is available yet.')
        body += '<span class="arrow" aria-hidden="true">→</span>'
        body += _asset(row['final_png'], '3  Final native composite', root, 'No final PNG is available yet.')
        sections.append('<section class="pipeline-row" data-route="' + (row['initial_route'] or 'unknown') + '" data-model="' + row['profile_id'] + '">'
            '<h2>' + row['case_id'] + ' · ' + LABELS[row['profile_id']] + '</h2><p>Initial Route ' + (row['initial_route'] or '?') +
            ' → Final Route ' + (row['route'] or '?') + '</p><p class="execution-status">' + html.escape(state['label']) + '</p>'
            '<p>' + html.escape(state['detail']) + '</p><div class="stages">' + body + '</div><p class="diagnostics">' + diagnostics +
            '</p><p class="links">' + ' · '.join(links) + '</p></section>')
    style = '''body{font:16px Arial,sans-serif;line-height:1.45;margin:24px;background:#f4f2ed;color:#17323b}h1{font-size:28px}h2{font-size:22px;margin:0 0 8px}h3{font-size:16px;margin:0 0 10px}a{color:#24676c}.pipeline-row{border-top:1px solid #ccd7d7;padding-top:24px;margin-top:36px}.stages{display:grid;grid-template-columns:minmax(0,1fr) 28px minmax(0,1fr) 28px minmax(0,1fr);gap:12px;align-items:start}article{min-width:0;background:white;border:1px solid #ccd7d7;padding:12px}img{width:100%;height:auto;display:block}.arrow{font-size:30px;padding-top:100px;color:#24676c}.missing{padding:20px 12px;min-height:220px;background:#edf0ed}.execution-status{font-weight:bold}.diagnostics,.links{font-size:14px}.filters{position:sticky;top:0;z-index:5;background:#f4f2ed;border-block:1px solid #ccd7d7;padding:12px 0;margin-top:24px;display:flex;flex-wrap:wrap;gap:12px 24px}.buttons{display:flex;flex-wrap:wrap;gap:8px;margin-top:6px}button{font:inherit;font-weight:bold;min-height:44px;border:1px solid #8da5a8;border-radius:5px;background:white;color:#17323b;padding:8px 13px;cursor:pointer}button[aria-pressed="true"]{background:#24676c;color:white}button:focus-visible{outline:3px solid #9b6728;outline-offset:3px}#filter-count{width:100%;font-size:14px;margin:0}.pipeline-row[hidden]{display:none!important}@media(max-width:800px){body{margin:16px}.stages{grid-template-columns:1fr}.arrow{padding:0;text-align:center;transform:rotate(90deg)}.filters{position:static}}'''
    script = '''<script>(()=>{let route='all',model='all';const rows=[...document.querySelectorAll('.pipeline-row')];const rb=[...document.querySelectorAll('[data-route-filter]')],mb=[...document.querySelectorAll('[data-model-filter]')];function apply(){let count=0;for(const row of rows){row.hidden=(route!=='all'&&row.dataset.route!==route)||(model!=='all'&&row.dataset.model!==model);if(!row.hidden)count++;}for(const b of rb)b.setAttribute('aria-pressed',String(b.dataset.routeFilter===route));for(const b of mb)b.setAttribute('aria-pressed',String(b.dataset.modelFilter===model));document.getElementById('filter-count').textContent=`Showing ${count} of ${rows.length} workflows.`;}for(const b of rb)b.addEventListener('click',()=>{route=b.dataset.routeFilter;apply();});for(const b of mb)b.addEventListener('click',()=>{model=b.dataset.modelFilter;apply();});apply();})();</script>'''
    page = ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' + meta +
        '<title>Full pipeline stages — OpenAI and Claude</title><style>' + style + '</style><h1>Full pipeline stages</h1>'
        '<p>Each workflow shows native SVG content, the background actually used by its compositor, and the final native result. The background may include CPU washes or an explicitly recorded fallback. It is not necessarily the untouched model painting.</p>'
        '<p>Execution status distinguishes completed Route A surface fitting, Route B planned placement, and fallback composition. A passive contrast or geometry pass does not imply that a native surface fit succeeded, that every painted card was filled, or that the design received aesthetic approval.</p>'
        '<p><a href="GALLERY.html">Before/after gallery</a> · <a href="PIPELINE_STAGES.json">Stage records</a> · <a href="batch_summary.json">Batch summary</a></p>' +
        ('<p>This incomplete gallery refreshes every 20 seconds.</p>' if not complete else '<p>All 40 workflow outcomes are terminal.</p>') + controls + ''.join(sections) + script + '</html>')
    target = root / 'FULL_PIPELINE_GALLERY.html'
    temporary = target.with_name(target.name + '.writing')
    temporary.write_text(page, encoding='utf-8')
    os.replace(temporary, target)


def build(root, *, complete=False):
    root = Path(root).resolve()
    summary = original.build(root, complete=complete)
    if summary['profile_ids'] != list(PROFILES) or summary['planned_workflows'] != 40:
        raise ValueError('The execution-stage report is scoped to 20 OpenAI and 20 Claude workflows.')
    rows = _stages(root, summary)
    stages = {'schema': 'riskscribe.actual_blueprint.pipeline_stages.v1', 'planned_workflows': 40,
              'complete': summary['complete'], 'records': rows,
              'execution_status_counts': dict(Counter(row['execution_status']['code'] for row in rows)),
              'aesthetic_approval_claimed': False, 'report_model_calls': 0}
    base._write(root / 'PIPELINE_STAGES.json', stages)
    _gallery(root, summary, rows)
    gallery = root / 'GALLERY.html'
    page = gallery.read_text(encoding='utf-8')
    page = page.replace('Fresh method-aligned composite', 'Fresh composite — inspect execution status')
    page = page.replace('</h1>', '</h1><p><a href="FULL_PIPELINE_GALLERY.html">View every full pipeline and its recorded execution status</a></p>', 1)
    if not summary['complete'] and 'http-equiv="refresh"' not in page:
        page = page.replace('<meta charset="utf-8">', '<meta charset="utf-8"><meta http-equiv="refresh" content="20">', 1)
    temporary = gallery.with_name(gallery.name + '.execution-status.writing')
    temporary.write_text(page, encoding='utf-8')
    os.replace(temporary, gallery)
    summary.update(full_pipeline_gallery='FULL_PIPELINE_GALLERY.html', pipeline_stage_records='PIPELINE_STAGES.json',
                   execution_status_counts=stages['execution_status_counts'])
    base._write(root / 'batch_summary.json', summary)
    return summary
