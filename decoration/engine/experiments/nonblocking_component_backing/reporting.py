"""Portable comparisons and passive metrics for CPU component backing.

This module never approves an image, calls a model, or changes a native SVG.
Every supplied case is displayed, including cases with failed diagnostics.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from html import escape
import json
import math
import os
from pathlib import Path
from statistics import mean

from PIL import Image, ImageDraw, ImageFont, ImageOps


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.writing')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def _dict(value):
    return value if isinstance(value, dict) else {}


def _fraction(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) and 0 <= result <= 1 else None


def _status(value):
    if isinstance(value, bool):
        return value
    if not isinstance(value, dict):
        return None
    for key in ('passed', 'pass'):
        if isinstance(value.get(key), bool):
            return value[key]
    if value.get('status') in ('passed', 'pass', 'ok'):
        return True
    if value.get('status') in ('failed', 'fail', 'error'):
        return False
    return None


def _canonical_status(value):
    """Do not confuse contrast failure with canonical-content failure."""
    value = _dict(value)
    if 'complete_source_metadata_unchanged' in value:
        checks = [value.get('complete_source_metadata_unchanged'), value.get('all_components_present_once')]
        for component in value.get('components', []):
            checks += [component.get('wording_display_strings_exact', component.get('wording_exact')),
                       component.get('glyph_reference_sequence_and_path_shapes_exact', component.get('glyphs_exact')),
                       component.get('informative_images_preserved', component.get('images_exact'))]
        checks += [row.get('passed') for row in value.get('quantitative_geometry', [])]
        return all(check is True for check in checks)
    return _status(value)


def _contrast_samples(value, key):
    """Read the unchanged independent validator's per-component statistics."""
    results = []
    if isinstance(value, dict):
        if key in value:
            rows = value[key] if isinstance(value[key], list) else [value[key]]
            for row in rows:
                row = _dict(row)
                node = _dict(row.get('contrast', row))
                fraction = _fraction(node.get('passing_fraction'))
                if fraction is not None:
                    pixels = node.get('pixels', 1)
                    weight = float(pixels) if isinstance(pixels, (int, float)) and pixels > 0 else 1.
                    results.append((fraction, weight))
        for name, child in value.items():
            if name != key and isinstance(child, (dict, list)):
                results.extend(_contrast_samples(child, key))
    elif isinstance(value, list):
        for child in value:
            results.extend(_contrast_samples(child, key))
    return results


def _weighted_fraction(samples):
    if not samples:
        return None
    return sum(fraction * pixels for fraction, pixels in samples) / sum(pixels for _, pixels in samples)


def _contrast_fractions(value):
    value = _dict(value)
    text = next((_fraction(value[key]) for key in ('text_pass_fraction', 'text_passing_fraction', 'text_pass_rate')
                 if _fraction(value.get(key)) is not None), None)
    marks = next((_fraction(value[key]) for key in ('quantitative_pass_fraction', 'mark_pass_fraction', 'marks_pass_fraction', 'quantitative_pass_rate')
                  if _fraction(value.get(key)) is not None), None)
    if text is None:
        text = _weighted_fraction(_contrast_samples(value, 'text_contrast'))
    if marks is None:
        marks = _weighted_fraction(_contrast_samples(value, 'quantitative_contrast'))
    return text, marks


def _path(root, folder, report, names, default):
    artifacts = _dict(report.get('paths', report.get('artifacts')))
    value = next((report.get(name, artifacts.get(name)) for name in names
                  if report.get(name, artifacts.get(name))), None)
    if value is None:
        return folder / default
    result = Path(value)
    if result.is_absolute():
        return result
    if (folder / result).exists():
        return folder / result
    return root / result


def _relative(path, root):
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _normalize(root, report):
    identity = str(report['case_id'])
    folder = root / 'cases' / identity
    diagnostics = _dict(report.get('diagnostics'))
    wcag = _dict(diagnostics.get('wcag', diagnostics.get('contrast', report.get('independent_pixel_validation', {}))))
    canonical = diagnostics.get('canonical', diagnostics.get('preservation', wcag))
    chromium = diagnostics.get('chromium', diagnostics.get('geometry', report.get('browser_validation', {})))
    text_fraction, mark_fraction = _contrast_fractions(wcag)
    backing = _dict(report.get('backing'))
    coverage = _fraction(backing.get('coverage_fraction', report.get('backing_coverage_fraction')))
    mode = report.get('mode')
    if not isinstance(mode, str) or not mode:
        mode = 'native_source_fallback' if report.get('geometry_fallback') else ('raw_clean' if coverage == 0 else 'adaptive_backing')
    paths = dict(
        final_png_path=_path(root, folder, report, ('final_png_path', 'final_png', 'png'), 'final_infographic.png'),
        final_svg_path=_path(root, folder, report, ('final_svg_path', 'final_svg', 'svg'), 'final_infographic.svg'),
        original_layout_path=_path(root, folder, report, ('original_layout_path', 'original_layout', 'original_png'), 'original_layout.png'),
        report_path=folder / 'report.json')
    canvas = report.get('canvas', backing.get('canvas'))
    if not isinstance(canvas, (list, tuple)) or len(canvas) != 2:
        try:
            with Image.open(paths['final_png_path']) as image:
                canvas = list(image.size)
        except (OSError, ValueError):
            canvas = None
    pixels = int(canvas[0]) * int(canvas[1]) if canvas and all(isinstance(v, (int, float)) and v > 0 for v in canvas) else None
    selection = _dict(report.get('attempt_selection'))
    selected_attempt = report.get('selected_attempt', report.get('source_attempt', selection.get('selected_attempt')))
    row = dict(case_id=identity, status='exported' if all(paths[key].is_file() for key in ('final_png_path', 'final_svg_path', 'report_path')) else 'export_incomplete',
               mode=mode, selected_attempt=selected_attempt,
               backing_coverage_fraction=coverage, canvas=canvas, canvas_pixels=pixels,
               canonical_preservation_passed=_canonical_status(canonical), chromium_geometry_passed=_status(chromium),
               wcag_passed=_status(wcag), text_pass_fraction=text_fraction, quantitative_pass_fraction=mark_fraction,
               hero_excluded_count=report.get('hero_excluded_count', backing.get('hero_excluded_count', 0)),
               raw_component_metrics=report.get('raw_component_metrics', selection.get('raw_component_metrics')),
               diagnostics_are_passive=True, final_export_withheld=False,
               paths={key: _relative(value, root) for key, value in paths.items()},
               source_report_path=_relative(paths['report_path'], root))
    return row, paths


def _diagnostic_summary(rows, key):
    values = [row[key] for row in rows]
    measured = [value for value in values if isinstance(value, bool)]
    return dict(passed_case_count=sum(value is True for value in values),
                failed_case_count=sum(value is False for value in values),
                unmeasured_case_count=sum(value is None for value in values),
                measured_case_count=len(measured), total_case_count=len(rows),
                pass_rate_of_measured=sum(measured) / len(measured) if measured else None)


def _model_counts(reports):
    """Display recorded current-run counts; never hide an unexpected call."""
    counts = dict(image_generations=0, masked_edits=0, vlm_visual_reviews=0, unclassified=0)
    aliases = dict(image_generations=('image_generations', 'full_page_generations'),
                   masked_edits=('masked_edits', 'masked_image_edits'),
                   vlm_visual_reviews=('vlm_visual_reviews', 'visual_reviews', 'final_composite_reviews'))
    for report in reports:
        value = report.get('model_calls', report.get('api_calls', {}))
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            counts['unclassified'] += max(0, int(value))
            continue
        value = _dict(value)
        subtotal = 0
        for target, names in aliases.items():
            actual = next((value[name] for name in names if isinstance(value.get(name), (int, float)) and not isinstance(value[name], bool)), 0)
            actual = max(0, int(actual))
            counts[target] += actual
            subtotal += actual
        total = value.get('total', subtotal)
        if isinstance(total, (int, float)) and total > subtotal:
            counts['unclassified'] += int(total - subtotal)
    counts['total'] = sum(counts.values())
    return counts


def _font(size, bold=False):
    for path in (('C:/Windows/Fonts/segoeuib.ttf' if bold else 'C:/Windows/Fonts/segoeui.ttf'),
                 ('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf')):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _thumb(source, target):
    try:
        with Image.open(source) as image:
            result = image.convert('RGB')
        result.thumbnail((1100, 1450), Image.Resampling.LANCZOS)
        result.save(target)
        return result
    except (OSError, ValueError):
        return None


def _percent(value):
    return 'not measured' if value is None else f'{100 * value:.1f}%'


def _label(value):
    return 'pass' if value is True else ('warning' if value is False else 'not measured')


def _badge(label, value=None, *, custom=False):
    text = label if custom else f'{label}: {_label(value)}'
    css = 'metric' if custom or value is None else ('pass' if value else 'warning')
    return f'<span class="badge {css}">{escape(text)}</span>'


def generate(root, case_reports=None):
    """Export the all-case gallery, contact sheet and non-blocking summary.

    Reports are never rewritten here. Failed or unknown diagnostics do not
    suppress a case, its image, or its downloadable native exports.
    """
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if case_reports is None:
        case_reports = [_read(path) for path in sorted((root / 'cases').glob('*/report.json'))]
    reports = sorted(list(case_reports), key=lambda report: str(report['case_id']))
    rows, sources = [], {}
    for report in reports:
        row, paths = _normalize(root, report)
        rows.append(row)
        sources[row['case_id']] = paths
    modes = Counter(row['mode'] for row in rows)
    fractions = [row['backing_coverage_fraction'] for row in rows if row['backing_coverage_fraction'] is not None]
    area_rows = [row for row in rows if row['canvas_pixels'] and row['backing_coverage_fraction'] is not None]
    total_pixels = sum(row['canvas_pixels'] for row in area_rows)
    text = [row['text_pass_fraction'] for row in rows if row['text_pass_fraction'] is not None]
    marks = [row['quantitative_pass_fraction'] for row in rows if row['quantitative_pass_fraction'] is not None]
    summary = dict(schema='riskscribe.nonblocking_component_backing_batch.v1',
        updated_at=datetime.now(timezone.utc).isoformat(), case_count=len(rows),
        exported_case_count=sum(row['status'] == 'exported' for row in rows),
        all_cases_exported=bool(rows) and all(row['status'] == 'exported' for row in rows),
        status_counts=dict(Counter(row['status'] for row in rows)), diagnostics_are_passive=True,
        export_withholding_enabled=False, visual_review_performed=False,
        model_calls=_model_counts(reports),
        backing=dict(raw_clean_case_count=modes['raw_clean'], adaptive_backing_case_count=modes['adaptive_backing'],
                     native_source_fallback_case_count=modes['native_source_fallback'], mode_counts=dict(modes),
                     measured_case_count=len(fractions), minimum_coverage_fraction=min(fractions) if fractions else None,
                     maximum_coverage_fraction=max(fractions) if fractions else None,
                     mean_case_coverage_fraction=mean(fractions) if fractions else None,
                     canvas_pixel_weighted_coverage_fraction=(sum(row['canvas_pixels'] * row['backing_coverage_fraction'] for row in area_rows) / total_pixels) if total_pixels else None,
                     coverage_definition='Fraction of canvas pixels reached by the procedural backing alpha, as recorded by the compositor.'),
        diagnostic_pass_rates=dict(canonical=_diagnostic_summary(rows, 'canonical_preservation_passed'),
                                   chromium_geometry=_diagnostic_summary(rows, 'chromium_geometry_passed'),
                                   wcag=_diagnostic_summary(rows, 'wcag_passed'),
                                   text_mean_case_passing_fraction=mean(text) if text else None,
                                   quantitative_mean_case_passing_fraction=mean(marks) if marks else None,
                                   sample_fraction_scope='Per-case fractions are eligible native-ink pixel pass rates; means here weight cases equally.'),
        no_aesthetic_approval_claimed=True, cases=rows)
    _write(root / 'batch_summary.json', summary)
    _gallery(root, rows, sources, summary)
    return summary


def _gallery(root, rows, sources, summary):
    assets = root / 'gallery_assets'
    assets.mkdir(exist_ok=True)
    columns, cell_w, cell_h, top = 4, 370, 565, 110
    sheet = Image.new('RGB', (columns * cell_w + 24, top + cell_h * max(1, math.ceil(len(rows) / columns)) + 14), '#f3f0e8')
    draw = ImageDraw.Draw(sheet)
    draw.text((22, 15), 'RiskScribe | CPU component backing', font=_font(26, True), fill='#293d3d')
    draw.text((22, 53), f'{summary["exported_case_count"]}/{len(rows)} exported | {summary["model_calls"]["total"]} model calls | diagnostics are passive', font=_font(19), fill='#425654')
    cards = []
    for index, row in enumerate(rows):
        identity, paths = row['case_id'], sources[row['case_id']]
        original_name, decorated_name = identity + '_original.png', identity + '_decorated.png'
        original = _thumb(paths['original_layout_path'], assets / original_name)
        decorated = _thumb(paths['final_png_path'], assets / decorated_name)
        x, y = 12 + (index % columns) * cell_w, top + (index // columns) * cell_h
        draw.rounded_rectangle((x, y, x + cell_w - 14, y + cell_h - 14), radius=7, fill='#fffdf7', outline='#d9d8cb')
        draw.text((x + 13, y + 10), identity, font=_font(22, True), fill='#293d3d')
        draw.text((x + 13, y + 40), f'{row["mode"]} | backing {_percent(row["backing_coverage_fraction"])}', font=_font(16), fill='#425654')
        draw.text((x + 13, y + 63), f'Text {_percent(row["text_pass_fraction"])} | marks {_percent(row["quantitative_pass_fraction"])}', font=_font(15), fill='#425654')
        if decorated is not None:
            small = ImageOps.contain(decorated, (326, 436), Image.Resampling.LANCZOS)
            sheet.paste(small, (x + 13 + (326 - small.width) // 2, y + 96))
        else:
            draw.text((x + 13, y + 130), 'Output file unavailable', font=_font(17), fill='#8d562d')
        figures = []
        for label, image, name in (('Original layout', original, original_name), ('Decorated output', decorated, decorated_name)):
            picture = f'<img loading="lazy" src="gallery_assets/{name}" alt="{escape(identity)} {label.lower()}">' if image is not None else '<div class="missing">Image file unavailable; see diagnostic report.</div>'
            figures.append(f'<figure><figcaption>{label}</figcaption>{picture}</figure>')
        badges = ''.join((_badge(row['mode'], custom=True),
                          _badge('Backing ' + _percent(row['backing_coverage_fraction']), custom=True),
                          _badge('WCAG text ' + _percent(row['text_pass_fraction']), custom=True),
                          _badge('WCAG marks ' + _percent(row['quantitative_pass_fraction']), custom=True),
                          _badge('Chromium geometry', row['chromium_geometry_passed']),
                          _badge('Canonical content', row['canonical_preservation_passed'])))
        links = []
        for key, label in (('final_png_path', 'PNG'), ('final_svg_path', 'Native SVG'), ('report_path', 'Diagnostic report')):
            local = _relative(paths[key], root)
            if local and paths[key].is_file():
                links.append(f'<a href="{escape(local, quote=True)}">{label}</a>')
        attempt = f'Cached painting attempt {row["selected_attempt"]}' if row['selected_attempt'] is not None else 'Cached painting'
        cards.append(f'<article data-case-id="{escape(identity, quote=True)}" data-mode="{escape(row["mode"], quote=True)}"><header><h2>{escape(identity)}</h2><p>{escape(attempt)}</p></header><div class="badges">{badges}</div><div class="comparison">{"".join(figures)}</div><nav>{"".join(links)}</nav></article>')
    sheet.save(root / 'CONTACT_SHEET.png')
    summary_text = (f'{summary["exported_case_count"]}/{len(rows)} exported; '
                    f'{summary["backing"]["raw_clean_case_count"]} raw_clean; '
                    f'{summary["backing"]["adaptive_backing_case_count"]} adaptive_backing; '
                    f'{summary["backing"]["native_source_fallback_case_count"]} native source fallbacks. '
                    f'Mean backed canvas: {_percent(summary["backing"]["mean_case_coverage_fraction"])}. '
                    f'{summary["model_calls"]["image_generations"]} image generations, '
                    f'{summary["model_calls"]["masked_edits"]} masked edits, '
                    f'{summary["model_calls"]["vlm_visual_reviews"]} VLM reviews; '
                    f'{summary["model_calls"]["total"]} recorded model calls total.')
    page = '''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RiskScribe CPU backing comparisons</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f0e8;color:#293d3d;font:16px/1.5 system-ui,Segoe UI,Arial,sans-serif}main{max-width:1440px;margin:auto;padding:28px 20px}h1{font-size:clamp(25px,4vw,42px);line-height:1.15}h2{margin:0;font-size:24px}p{overflow-wrap:anywhere}nav,.badges{display:flex;gap:10px;flex-wrap:wrap}nav{margin:15px 0}a{color:#245d63;text-underline-offset:3px}article{margin:26px 0;padding:22px;background:#fffdf7;border:1px solid #d9d8cb;border-radius:10px;min-width:0}article header{display:flex;align-items:baseline;justify-content:space-between;gap:16px;flex-wrap:wrap}article header p{margin:0 0 12px}.badge{display:inline-block;padding:5px 10px;border-radius:15px;background:#eae8df;font-size:13px;overflow-wrap:anywhere;max-width:100%}.pass{background:#dfece4;color:#264a3c}.warning{background:#f8e4c9;color:#754711}.comparison{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:20px;margin-top:20px;align-items:start}figure{margin:0;min-width:0}figcaption{font-weight:650;margin-bottom:10px}img{display:block;width:100%;height:auto;object-fit:contain;border:1px solid #e0ded4;background:#f8f6f1}.missing{padding:60px 15px;background:#eee9df}.notice{padding:16px 20px;background:#e9e7dc;border-left:4px solid #607b73}.controls{display:flex;gap:16px;flex-wrap:wrap;margin:18px 0}button,select{font:inherit;max-width:100%;padding:7px 10px;background:#fffdf7;color:#293d3d;border:1px solid #a8b4ad;border-radius:5px}body.outputs-only .comparison{grid-template-columns:minmax(0,1fr)}body.outputs-only figure:first-child{display:none}body.outputs-only figure:last-child{max-width:1000px;margin:auto}article[hidden]{display:none}@media(max-width:640px){main{padding:20px 12px}article{padding:14px}.comparison{grid-template-columns:minmax(0,1fr);gap:20px}.controls{gap:10px}nav{gap:14px}}
</style></head><body><main><h1>CPU component backing comparisons</h1>'''
    page += f'<p>{escape(summary_text)}</p><p class="notice">Every case is exported. Diagnostics are passive: the badges report measurements, not aesthetic approval or an export gate. Native content remains the source of the words, glyphs, and data. No model visual review was run.</p>'
    options = '<option value="all">All cases</option>' + ''.join(f'<option value="{escape(mode, quote=True)}">{escape(mode)}</option>' for mode in sorted({row['mode'] for row in rows}))
    page += '<nav><a href="CONTACT_SHEET.png">All-case contact sheet</a><a href="batch_summary.json">Batch diagnostics JSON</a></nav><div class="controls"><button id="toggle-view" type="button" aria-pressed="false">Show decorated outputs only</button><label>Cases <select id="mode-filter">' + options + '</select></label></div>'
    page += ''.join(cards)
    page += '''</main><script>
document.getElementById('toggle-view').addEventListener('click',function(){const only=document.body.classList.toggle('outputs-only');this.setAttribute('aria-pressed',String(only));this.textContent=only?'Show original and decorated':'Show decorated outputs only';});
document.getElementById('mode-filter').addEventListener('change',function(){for(const card of document.querySelectorAll('article[data-mode]'))card.hidden=this.value!=='all'&&card.dataset.mode!==this.value;});
</script></body></html>'''
    (root / 'GALLERY.html').write_text(page, encoding='utf-8')

