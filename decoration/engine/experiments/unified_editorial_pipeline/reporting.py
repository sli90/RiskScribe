"""All-case comparisons and passive metrics for the unified editorial runner.

Only this run's explicit API ledgers or declared current-run counts contribute
to NEW calls. Historical model usage is reported separately. No diagnostic
suppresses an export, changes a native SVG, or constitutes aesthetic approval.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
from html import escape
import json
import math
import os
from pathlib import Path
from statistics import mean

from PIL import Image, ImageDraw, ImageFont, ImageOps

CASES = tuple(f'case_{i:02d}' for i in range(1, 21))
CALL_KINDS = ('art_direction', 'image_generation', 'masked_edit', 'vlm')
CALL_ALIASES = {
    'art_direction': ('art_direction', 'art_direction_calls', 'theme_calls', 'theme_llm_calls', 'theme_attempts'),
    'image_generation': ('image_generation', 'image_generations', 'full_spread_generations', 'full_page_generations', 'image_calls'),
    'masked_edit': ('masked_edit', 'masked_edits', 'masked_image_edits'),
    'vlm': ('vlm', 'vlm_reviews', 'vlm_visual_reviews', 'visual_reviews', 'final_composite_reviews'),
}


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.writing')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def _dict(value):
    return value if isinstance(value, dict) else {}


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _fraction(value):
    value = _number(value)
    return value if value is not None and 0 <= value <= 1 else None


def _status(value):
    if isinstance(value, bool):
        return value
    value = _dict(value)
    for key in ('passed', 'pass'):
        if isinstance(value.get(key), bool):
            return value[key]
    if value.get('status') in ('passed', 'pass', 'ok'):
        return True
    if value.get('status') in ('failed', 'fail', 'error', 'diagnostic_error'):
        return False
    return None


def _canonical_status(value):
    """Canonical checks stay separate from an overall pixel/contrast result."""
    if not isinstance(value, dict) or 'complete_source_metadata_unchanged' not in value:
        return _status(value)
    checks = [value.get('complete_source_metadata_unchanged'), value.get('all_components_present_once')]
    keys = ('wording_display_strings_exact', 'wording_exact', 'display_strings_exact',
            'glyph_reference_sequence_and_path_shapes_exact', 'glyphs_exact',
            'informative_images_preserved', 'images_exact', 'chart_geometry_exact',
            'native_nontext_geometry_exact')
    for component in value.get('components', []):
        checks.extend(component[key] for key in keys if key in component)
    checks.extend(row.get('passed') for row in value.get('quantitative_geometry', []))
    return all(check is True for check in checks)


def _contrast_samples(value, key):
    rows = []
    if isinstance(value, dict):
        if key in value:
            for row in value[key] if isinstance(value[key], list) else [value[key]]:
                row = _dict(row)
                node = _dict(row.get('contrast', row))
                fraction = _fraction(node.get('passing_fraction'))
                if fraction is not None:
                    pixels = _number(node.get('pixels'))
                    rows.append((fraction, pixels if pixels and pixels > 0 else 1.))
        for name, child in value.items():
            if name != key and isinstance(child, (dict, list)):
                rows.extend(_contrast_samples(child, key))
    elif isinstance(value, list):
        for child in value:
            rows.extend(_contrast_samples(child, key))
    return rows


def _contrast_fractions(value):
    value = _dict(value)
    def fraction(names, key):
        direct = next((_fraction(value[name]) for name in names if _fraction(value.get(name)) is not None), None)
        samples = _contrast_samples(value, key)
        return direct if direct is not None else (sum(f * n for f, n in samples) / sum(n for _, n in samples) if samples else None)
    return (fraction(('text_pass_fraction', 'text_passing_fraction', 'text_pass_rate'), 'text_contrast'),
            fraction(('quantitative_pass_fraction', 'mark_pass_fraction', 'marks_pass_fraction', 'quantitative_pass_rate'), 'quantitative_contrast'))


def _relative(path, root):
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return None


def _path(root, folder, report, keys, fallback):
    paths = _dict(report.get('paths', report.get('artifacts')))
    value = next((report.get(key, paths.get(key)) for key in keys if report.get(key, paths.get(key))), None)
    if value is None:
        return folder / fallback
    path = Path(value)
    if path.is_absolute():
        return path
    return folder / path if (folder / path).exists() else root / path


def _declared_calls(report):
    value = report.get('api_calls', report.get('model_calls', {}))
    if _number(value) is not None:
        return dict.fromkeys(CALL_KINDS, 0) | {'unclassified': max(0, int(value))}
    value = _dict(value)
    result = {kind: max(0, int(next((_number(value[name]) for name in aliases if _number(value.get(name)) is not None), 0)))
              for kind, aliases in CALL_ALIASES.items()}
    total = _number(value.get('total'))
    result['unclassified'] = max(0, int(total) - sum(result.values())) if total is not None else 0
    return result


def _ledger_rows(value):
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        for key in ('calls', 'jobs', 'attempts', 'requests', 'events'):
            if isinstance(value.get(key), list):
                return _ledger_rows(value[key])
        return [value]
    return []


def call_counts(root, folder, report):
    """Count NEW semantic attempts; copied historical receipts are never scanned.

    Explicit ``api_ledgers`` paths must reside inside the current output root.
    A cached/reused entry or application_api_calls=0 contributes zero. Failed
    and started attempts otherwise count, so an unsuccessful call is not hidden.
    """
    root, folder = Path(root).resolve(), Path(folder).resolve()
    explicit = _dict(report.get('api_ledgers'))
    conventional = {
        'art_direction': ('theme/art_direction_calls.json', 'art_direction_calls.json', 'theme_calls.json'),
        'image_generation': ('artwork/generation/image_calls.json', 'generation/image_calls.json', 'image_calls.json'),
        'masked_edit': ('seam/image_calls.json', 'seam_rescue/image_calls.json', 'masked_edit_calls.json'),
        'vlm': ('visual_review_calls.json',),
    }
    declared = _declared_calls(report)
    declaration = report.get('api_calls', report.get('model_calls'))
    counts, evidence, warnings = {}, {}, []
    for kind in CALL_KINDS:
        requested = explicit.get(kind)
        candidates = (requested if isinstance(requested, list) else ([requested] if requested else [])) if kind in explicit else conventional[kind]
        ledgers, unique = [], {}
        for value in candidates:
            path = Path(value)
            if not path.is_absolute():
                # A root-level shared ledger is never a per-case fallback.
                path = folder / path if not requested or (folder / path).exists() else root / path
            if not path.is_file():
                continue
            relative = _relative(path, root)
            if relative is None:
                warnings.append(f'{kind}: historical/external ledger excluded: {path}')
                continue
            try:
                rows = _ledger_rows(_read(path))
            except (OSError, ValueError) as error:
                warnings.append(f'{kind}: unreadable ledger {relative}: {error}')
                continue
            ledgers.append(relative)
            for index, row in enumerate(rows):
                if row.get('reused') is True or row.get('cached') is True or row.get('status') in ('reused', 'cached', 'skipped', 'planned', 'not_started'):
                    continue
                key = row.get('request_fingerprint', row.get('request_sha256', row.get('request_id', f'{relative}:{index}')))
                actual = next((_number(row[name]) for name in ('application_api_calls', 'application_image_calls', 'api_call_count')
                               if _number(row.get(name)) is not None), None)
                unique[str(key)] = max(0, int(actual)) if actual is not None else 1
        counts[kind] = sum(unique.values()) if ledgers else declared[kind]
        declared_present = isinstance(declaration, dict) and any(name in declaration for name in CALL_ALIASES[kind])
        evidence[kind] = dict(ledgers=ledgers, ledger_found=bool(ledgers), declared=declared[kind] if declared_present else None,
                              observed=counts[kind], declaration_matches=(counts[kind] == declared[kind]) if ledgers and declared_present else None)
        if ledgers and declared_present and counts[kind] != declared[kind]:
            warnings.append(f'{kind}: ledger count {counts[kind]} differs from declared {declared[kind]}')
    counts['unclassified'] = declared['unclassified']
    counts['total'] = sum(counts.values())
    return dict(counts=counts, evidence=evidence, warnings=warnings,
                counting_scope='Current-run recorded semantic API attempts; historical usage and transport retries excluded.')


def historical_inventory(run03=None, run06=None):
    """Read frozen audit/summary counts without copying their calls into NEW."""
    result = {}
    if run03:
        path = Path(run03) / 'final_audit.json'
        value = _read(path)
        result['run03'] = dict(source=str(path.resolve()), source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            cached_inventory=dict(image_generation=value.get('semantic_image_attempts'), art_direction=value.get('theme_attempts')),
            new_at_that_run=dict(image_generation=value.get('new_semantic_image_attempts'), art_direction=value.get('new_theme_attempts')),
            reused_at_that_run=dict(image_generation=value.get('reused_semantic_image_attempts'), art_direction=value.get('reused_theme_attempts')))
    if run06:
        path = Path(run06) / 'batch_summary.json'
        value = _read(path)
        jobs = _dict(value.get('current_run_model_jobs'))
        result['run06'] = dict(source=str(path.resolve()), source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            new_at_that_run=dict(masked_edit=jobs.get('masked_image_edits'), vlm=jobs.get('final_composite_reviews'),
                                 image_generation=value.get('full_page_regenerations')),
            approved_export_count=_dict(value.get('status_counts')).get('completed'))
    result['counting_note'] = 'Historical counts describe their named runs and are not added to this run\'s NEW API calls; histories may share cached lineage.'
    return result


def _normal(root, report):
    identity = str(report['case_id'])
    folder = root / 'cases' / identity
    diagnostics = _dict(report.get('diagnostics'))
    wcag = _dict(diagnostics.get('wcag', diagnostics.get('contrast', report.get('independent_pixel_validation'))))
    text, marks = _contrast_fractions(wcag)
    plan = _dict(report.get('layout', report.get('plan', report.get('spread_plan'))))
    theme = _dict(report.get('art_direction'))
    route = report.get('route', report.get('final_route', 'unreported'))
    route_code = 'A' if route in ('A', 'immersive_in_place') else ('B' if route in ('B', 'expanded_editorial_spread') else '?')
    paths = dict(original=_path(root, folder, report, ('original_layout', 'original_layout_path', 'original_png'), 'original_layout.png'),
                 final=_path(root, folder, report, ('final_png', 'final_png_path', 'png'), 'final_infographic.png'),
                 svg=_path(root, folder, report, ('final_svg', 'final_svg_path', 'svg'), 'final_infographic.svg'), report=folder / 'report.json')
    calls = call_counts(root, folder, report)
    row = dict(case_id=identity, exported=all(paths[key].is_file() for key in ('final', 'svg', 'report')),
        route=route, route_code=route_code, initial_route=report.get('initial_route', route),
        route_reason=report.get('route_reason', report.get('routing_reason')),
        scenic_placement=report.get('scenic_placement', report.get('stage_mode', plan.get('scenic_placement', plan.get('stage_mode', 'in_place' if route_code == 'A' else 'unreported')))),
        editorial_medium=report.get('editorial_medium', theme.get('editorial_medium', theme.get('medium', theme.get('art_style', 'historical artwork' if report.get('reuse') else 'unreported')))),
        canonical_preservation_passed=_canonical_status(diagnostics.get('canonical', diagnostics.get('preservation', wcag))),
        chromium_geometry_passed=_status(diagnostics.get('chromium', diagnostics.get('geometry', diagnostics.get('chromium_geometry')))),
        wcag_passed=_status(wcag), text_pass_fraction=text, quantitative_pass_fraction=marks,
        api_calls=calls['counts'], api_call_evidence=calls['evidence'], api_count_warnings=calls['warnings'],
        reuse=report.get('reuse'), provenance=report.get('provenance'), shared_art_direction=report.get('shared_art_direction'),
        source_svg_sha256=report.get('source_svg_sha256'), source_input_sha256=report.get('source_input_sha256'),
        warnings=report.get('warnings', []), diagnostic_veto=False, final_export_withheld=False,
        paths={key: _relative(path, root) for key, path in paths.items()})
    return row, paths


def _diagnostic_summary(rows, key):
    values = [row[key] for row in rows]
    measured = [value for value in values if isinstance(value, bool)]
    return dict(passed_case_count=sum(value is True for value in values), failed_case_count=sum(value is False for value in values),
                unmeasured_case_count=sum(value is None for value in values), measured_case_count=len(measured),
                total_case_count=len(rows), pass_rate_of_measured=sum(measured) / len(measured) if measured else None)


def generate(root, reports=None, historical=None, *, expected_case_ids=CASES, global_ledgers=None):
    """Write the comparison gallery/contact sheet/summary; never rewrite reports.

    Missing cases remain visible as explicit incomplete cards. Passing an
    alternate expected_case_ids is useful for small local CPU smoke tests.
    """
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if reports is None:
        reports = [_read(path) for path in sorted((root / 'cases').glob('*/report.json'))]
    reports = list(reports)
    by_id = {str(report['case_id']): report for report in reports}
    if len(by_id) != len(reports):
        raise ValueError('Duplicate case_id values would obscure a case in the gallery.')
    expected = tuple(str(identity) for identity in expected_case_ids)
    identities = list(expected) + sorted(set(by_id) - set(expected))
    rows, sources = [], {}
    for identity in identities:
        row, paths = _normal(root, by_id.get(identity, dict(case_id=identity, missing_report=True)))
        rows.append(row)
        sources[identity] = paths
    text = [row['text_pass_fraction'] for row in rows if row['text_pass_fraction'] is not None]
    marks = [row['quantitative_pass_fraction'] for row in rows if row['quantitative_pass_fraction'] is not None]
    direct_calls = {kind: sum(row['api_calls'][kind] for row in rows) for kind in (*CALL_KINDS, 'unclassified', 'total')}
    if global_ledgers is None:
        global_ledgers = {'art_direction': 'theme/art_direction_calls.json'} if (root / 'theme/art_direction_calls.json').is_file() else {}
    # Suppress conventional discovery here: only explicit shared/global ledgers
    # belong to the batch rather than to an individual case.
    explicit_global = {kind: global_ledgers.get(kind, []) for kind in CALL_KINDS}
    shared = call_counts(root, root, dict(api_ledgers=explicit_global, api_calls={})) if global_ledgers else None
    shared_calls = shared['counts'] if shared else dict.fromkeys((*CALL_KINDS, 'unclassified', 'total'), 0)
    calls = {kind: direct_calls[kind] + shared_calls[kind] for kind in direct_calls}
    summary = dict(schema='riskscribe.unified_editorial_batch.v1', updated_at=datetime.now(timezone.utc).isoformat(),
        expected_case_count=len(expected), case_count=len(rows), received_case_report_count=len(reports),
        missing_case_reports=[identity for identity in expected if identity not in by_id],
        exported_case_count=sum(row['exported'] for row in rows), all_cases_exported=bool(rows) and all(row['exported'] for row in rows),
        route_distribution=dict(Counter(row['route'] for row in rows)), initial_route_distribution=dict(Counter(row['initial_route'] for row in rows)),
        scenic_placement_distribution=dict(Counter(row['scenic_placement'] for row in rows)),
        editorial_medium_distribution=dict(Counter(row['editorial_medium'] for row in rows)),
        direct_api_calls=direct_calls, shared_api_calls=shared_calls, shared_api_call_evidence=shared,
        new_api_calls=calls, historical_api_usage=historical or {},
        api_counting_scope='NEW semantic API attempts in this output run only. Historical run03/run06 usage is separate; transport retries are not semantic calls.',
        diagnostics_are_passive=True, export_withholding_enabled=False, aesthetic_approval_claimed=False,
        diagnostic_pass_rates=dict(canonical=_diagnostic_summary(rows, 'canonical_preservation_passed'),
            chromium_geometry=_diagnostic_summary(rows, 'chromium_geometry_passed'), wcag=_diagnostic_summary(rows, 'wcag_passed'),
            text_mean_case_passing_fraction=mean(text) if text else None, quantitative_mean_case_passing_fraction=mean(marks) if marks else None,
            pixel_fraction_definition='Eligible native-ink pixels meeting text >=4.5:1 or quantitative marks >=3.0:1; component pass criterion remains >=99%. Means here weight measured cases equally.'),
        cases=rows)
    _write(root / 'batch_summary.json', summary)
    _gallery(root, rows, sources, summary)
    return summary


def _font(size, bold=False):
    for path in (('C:/Windows/Fonts/segoeuib.ttf' if bold else 'C:/Windows/Fonts/segoeui.ttf'), 'DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _percent(value):
    return 'not measured' if value is None else f'{100 * value:.1f}%'


def _badge(label, value=None, *, custom=False):
    text = label if custom else f'{label}: ' + ('pass' if value is True else 'warning' if value is False else 'not measured')
    css = 'metric' if custom or value is None else ('pass' if value else 'warning')
    return f'<span class="badge {css}">{escape(str(text))}</span>'


def _thumb(source, target):
    try:
        with Image.open(source) as image:
            image = image.convert('RGB')
        image.thumbnail((1200, 2200), Image.Resampling.LANCZOS)
        image.save(target)
        return image
    except (OSError, ValueError):
        return None


def _gallery(root, rows, sources, summary):
    assets = root / 'gallery_assets'
    assets.mkdir(exist_ok=True)
    columns, cell_w, cell_h, top = 4, 390, 610, 106
    sheet = Image.new('RGB', (columns * cell_w + 24, top + cell_h * max(1, math.ceil(len(rows) / columns)) + 14), '#ede8dc')
    draw = ImageDraw.Draw(sheet)
    draw.text((23, 15), 'RiskScribe | Unified editorial pipeline', font=_font(27, True), fill='#283e3c')
    draw.text((23, 54), f'{summary["exported_case_count"]}/{len(rows)} exported | {summary["new_api_calls"]["total"]} NEW API calls | passive diagnostics', font=_font(19), fill='#4c5953')
    cards = []
    for index, row in enumerate(rows):
        identity, paths = row['case_id'], sources[row['case_id']]
        original_name, final_name = identity + '_original.png', identity + '_decorated.png'
        original = _thumb(paths['original'], assets / original_name)
        final = _thumb(paths['final'], assets / final_name)
        x, y = 12 + index % columns * cell_w, top + index // columns * cell_h
        draw.rounded_rectangle((x, y, x + cell_w - 14, y + cell_h - 14), radius=7, fill='#f8f3e8', outline='#d4cdbd')
        draw.text((x + 13, y + 10), f'{identity} | Route {row["route_code"]}', font=_font(21, True), fill='#283e3c')
        draw.text((x + 13, y + 41), str(row['scenic_placement'])[:43], font=_font(15), fill='#4c5953')
        draw.text((x + 13, y + 65), f'Text {_percent(row["text_pass_fraction"])} | marks {_percent(row["quantitative_pass_fraction"])}', font=_font(15), fill='#4c5953')
        if final is not None:
            small = ImageOps.contain(final, (348, 480), Image.Resampling.LANCZOS)
            sheet.paste(small, (x + 13 + (348 - small.width) // 2, y + 100))
        else:
            draw.text((x + 13, y + 132), 'Export incomplete: see report', font=_font(16), fill='#885b32')
        figures = []
        for label, image, name in (('Original layout', original, original_name), ('Final decorated output', final, final_name)):
            picture = f'<img loading="lazy" src="gallery_assets/{name}" alt="{escape(identity)} {label.lower()}">' if image is not None else '<div class="missing">Image unavailable; case remains listed.</div>'
            figures.append(f'<figure><figcaption>{label}</figcaption>{picture}</figure>')
        call_label = f'NEW API calls {row["api_calls"]["total"]}'
        if row.get('shared_art_direction'):
            call_label = f'{row["api_calls"]["total"]} direct + shared brief'
        badges = ''.join((_badge(f'Route {row["route_code"]}: {row["route"]}', custom=True), _badge(row['scenic_placement'], custom=True),
            _badge(row['editorial_medium'], custom=True), _badge('WCAG text ' + _percent(row['text_pass_fraction']), custom=True),
            _badge('WCAG marks ' + _percent(row['quantitative_pass_fraction']), custom=True), _badge('Chromium geometry', row['chromium_geometry_passed']),
            _badge('Canonical content', row['canonical_preservation_passed']), _badge(call_label, custom=True)))
        links = []
        for key, label in (('final', 'PNG'), ('svg', 'Native SVG'), ('report', 'Diagnostic report')):
            relative = _relative(paths[key], root)
            if relative and paths[key].is_file():
                links.append(f'<a href="{escape(relative, quote=True)}">{label}</a>')
        note = 'Historical approved export reused exactly.' if _dict(row.get('reuse')).get('approved_origin') or _dict(row.get('reuse')).get('exact_approved_export_bytes_preserved') else str(row.get('route_reason') or '')
        cards.append(f'<article data-case-id="{escape(identity, quote=True)}" data-route="{row["route_code"]}"><header><h2>{escape(identity)}</h2><p>{escape(note)}</p></header><div class="badges">{badges}</div><div class="comparison">{"".join(figures)}</div><nav>{"".join(links)}</nav></article>')
    sheet.save(root / 'CONTACT_SHEET.png')
    routes = ', '.join(f'{key}: {value}' for key, value in summary['route_distribution'].items())
    page = '''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RiskScribe unified editorial comparisons</title><style>
*{box-sizing:border-box}body{margin:0;background:#ede8dc;color:#283e3c;font:16px/1.5 system-ui,Segoe UI,Arial,sans-serif}main{max-width:1500px;margin:auto;padding:28px 20px}h1{font-size:clamp(25px,4vw,42px);line-height:1.15}h2{margin:0;font-size:24px}p{overflow-wrap:anywhere}nav,.badges{display:flex;gap:10px;flex-wrap:wrap}nav{margin:15px 0}a{color:#245d63;text-underline-offset:3px}article{margin:26px 0;padding:22px;background:#f8f3e8;border:1px solid #d4cdbd;border-radius:10px;min-width:0}article header{display:flex;align-items:baseline;justify-content:space-between;gap:16px;flex-wrap:wrap}article header p{margin:0 0 12px}.badge{display:inline-block;padding:5px 10px;border-radius:15px;background:#e8e3d7;font-size:13px;overflow-wrap:anywhere;max-width:100%}.pass{background:#dfece4;color:#264a3c}.warning{background:#f8e4c9;color:#754711}.comparison{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:20px;margin-top:20px;align-items:start}figure{margin:0;min-width:0}figcaption{font-weight:650;margin-bottom:10px}img{display:block;width:100%;height:auto;object-fit:contain;background:#f8f3e8}.missing{padding:60px 15px;background:#e8e3d7}.notice{padding:16px 20px;background:#e6e1d5;border-left:4px solid #607b73}.controls{display:flex;gap:16px;flex-wrap:wrap;margin:18px 0}button,select{font:inherit;max-width:100%;padding:7px 10px;background:#f8f3e8;color:#283e3c;border:1px solid #a8b4ad;border-radius:5px}body.outputs-only .comparison{grid-template-columns:minmax(0,1fr)}body.outputs-only figure:first-child{display:none}body.outputs-only figure:last-child{max-width:1100px;width:100%;margin:auto}article[hidden]{display:none}@media(max-width:640px){main{padding:20px 12px}article{padding:14px}.comparison{grid-template-columns:minmax(0,1fr);gap:20px}.controls{gap:10px}nav{gap:14px}}
</style></head><body><main><h1>Unified editorial comparisons</h1>'''
    page += f'<p>{summary["exported_case_count"]}/{len(rows)} exported. {escape(routes)}. {summary["new_api_calls"]["total"]} NEW recorded API calls.</p>'
    page += '<p class="notice">Every case remains visible. Diagnostics are passive measurements, not aesthetic approval or export gates. NEW counts belong only to this run; historical run03/run06 calls are recorded separately in the batch summary. Native SVG content supplies the wording, glyphs, and data.</p>'
    page += '<nav><a href="CONTACT_SHEET.png">All-case contact sheet</a><a href="batch_summary.json">Batch diagnostics JSON</a>'
    if (root / 'final_audit.json').is_file():
        page += '<a href="final_audit.json">Final audit JSON</a>'
    page += '</nav><div class="controls"><button id="toggle-view" type="button" aria-pressed="false">Show decorated outputs only</button><label>Route <select id="route-filter"><option value="all">All cases</option><option value="A">Route A</option><option value="B">Route B</option></select></label></div>'
    page += ''.join(cards)
    page += '''</main><script>
document.getElementById('toggle-view').addEventListener('click',function(){const only=document.body.classList.toggle('outputs-only');this.setAttribute('aria-pressed',String(only));this.textContent=only?'Show original and decorated':'Show decorated outputs only';});
document.getElementById('route-filter').addEventListener('change',function(){for(const card of document.querySelectorAll('article[data-route]'))card.hidden=this.value!=='all'&&card.dataset.route!==this.value;});
</script></body></html>'''
    (root / 'GALLERY.html').write_text(page, encoding='utf-8')
