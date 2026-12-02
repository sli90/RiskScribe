"""Small live gallery for the isolated pipeline; diagnostics never imply approval."""
from __future__ import annotations

from collections import Counter
import html
import json
import os
from pathlib import Path
from urllib.parse import quote


def read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return default


def build(r, root, cases, models, complete=False):
    root = Path(root)
    def link(path):
        return quote(os.path.relpath(path, root).replace('\\', '/'), safe='/@:') if path and Path(path).is_file() else None
    records, cards = [], []
    for case in cases:
        info = read(root / 'inputs' / case / 'case_info.json', {})
        for model in models:
            folder = root / 'jobs' / model / case
            job = read(folder / 'job.json', {})
            pending = read(folder / 'pending_b.json', {})
            art = job.get('artwork_path') or pending.get('artwork_path')
            if not art:
                completed = sorted(folder.glob('prepared_*/adapter_result.json'))
                if completed:
                    art = read(completed[-1], {}).get('artwork_path')
            terminal = bool(job.get('terminal'))
            outcome = job.get('execution_outcome', 'waiting_for_spread' if pending else 'in_progress')
            labels = {'native_fit_pass': 'Native fit completed', 'seam_rescue_pass': 'Native fit completed after seam repair',
                'planned_route_b': 'Route B planned placement', 'placement_fallback': 'Placement fallback - inspect diagnostics',
                'execution_fallback': 'Execution fallback - inspect diagnostics', 'in_progress': 'In progress',
                'waiting_for_spread': 'Waiting for the shared spread brief'}
            if not folder.exists():
                outcome = 'prepared_no_api_calls'
                labels[outcome] = 'Prepared - no API calls'
            row = dict(case_id=case, model=model, terminal=terminal,
                route=job.get('route', pending.get('route', info.get('route'))),
                initial_route=info.get('route'), outcome=outcome, status_label=labels.get(outcome, outcome),
                original_png=link(root / 'originals' / (case + '.png')), artwork=link(art),
                final_png=link(job.get('final', {}).get('png')), final_svg=link(job.get('final', {}).get('svg')),
                diagnostics={key: job.get('diagnostics', {}).get(key, {}).get('passed') for key in ('canonical', 'chromium', 'wcag')},
                api_calls=job.get('api_calls', {}), error=job.get('error'))
            records.append(row)
            panels = []
            for title, path in [('Native SVG', row['original_png']), ('Background used', row['artwork']), ('Final composite', row['final_png'])]:
                panels.append('<div><h3>' + title + '</h3>' + ('<a href="' + path + '"><img src="' + path + '"></a>' if path else '<p>Pending</p>') + '</div>')
            name = html.escape(case + ' | ' + r.p().PROFILES[model]['label'])
            detail = ' | '.join(key + ': ' + ('pass' if value else 'fail' if value is False else 'pending') for key, value in row['diagnostics'].items())
            cards.append('<section><h2>' + name + '</h2><p><strong>' + html.escape(row['status_label']) +
                '</strong></p><p>' + html.escape(detail) + '</p><div class="stages">' + ''.join(panels) + '</div>' +
                ('<p><a href="' + row['final_svg'] + '">Final SVG</a></p>' if row['final_svg'] else '') + '</section>')
    summary = dict(complete=complete, planned_jobs=len(records), completed=sum(x['terminal'] for x in records),
        outcomes=dict(Counter(x['outcome'] for x in records)), records=records,
        diagnostics_passive=True, artistic_approval_claimed=False)
    r.save(root / 'batch_summary.json', summary)
    page = '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' + ('' if complete else '<meta http-equiv="refresh" content="20">') + '<title>RiskScribe decoration results</title><style>body{font:16px Arial,sans-serif;margin:24px;color:#24373e}.stages{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}img{width:100%;height:auto}section{border-top:1px solid #cdd4d4;margin-top:28px;padding-top:16px}h3{font-size:15px}@media(max-width:800px){.stages{grid-template-columns:1fr}}</style><h1>RiskScribe decoration results</h1><p>' + str(summary['completed']) + ' / ' + str(summary['planned_jobs']) + ' exports available. Diagnostic results and fallback exports are shown separately from aesthetic evaluation.</p>' + ''.join(cards) + '</html>'
    temp = root / 'GALLERY.html.writing'; temp.write_text(page, encoding='utf-8')
    try:
        os.replace(temp, root / 'GALLERY.html')
    except PermissionError:
        r.emit(dict(event='gallery_temporarily_locked', inference_continues=True))
    return summary
