"""Three-case editorial-spread comparisons with passive diagnostics only.

This module reads finished exports. It does not call a model, approve a design,
change a native SVG, or suppress a case because a diagnostic failed.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
from html import escape
import json
import math
from pathlib import Path
import shutil

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
CASES = ('case_01', 'case_12', 'case_16')
DEFAULT_RUN06 = PIPELINE/'outputs/automatic_20_cases_20261126_run06/cases/case_16'


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)+'\n', encoding='utf-8')


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _dict(value):
    return value if isinstance(value, dict) else {}


def _status(value):
    if isinstance(value, bool):
        return value
    value = _dict(value)
    for name in ('passed', 'pass'):
        if isinstance(value.get(name), bool):
            return value[name]
    if value.get('status') in ('passed', 'pass', 'ok'):
        return True
    if value.get('status') in ('failed', 'fail', 'error', 'diagnostic_error'):
        return False
    return None


def _number(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _fraction(value):
    value = _number(value)
    return value if value is not None and 0 <= value <= 1 else None


def _path(root, folder, report, keys, fallback):
    paths = _dict(report.get('paths', report.get('artifacts')))
    value = next((report.get(key, paths.get(key)) for key in keys if report.get(key, paths.get(key))), None)
    if value is None:
        return folder/fallback
    path = Path(value)
    if path.is_absolute():
        return path
    return folder/path if (folder/path).exists() else root/path


def _relative(path, root):
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _canvas(value, path):
    if isinstance(value, (list, tuple)) and len(value) == 2 and all(_number(n) and float(n) > 0 for n in value):
        return [int(value[0]), int(value[1])]
    try:
        with Image.open(path) as image:
            return list(image.size)
    except (OSError, ValueError):
        return None


def _jobs(folder, report):
    """Count current semantic generation jobs, including attempted failures."""
    ledgers = []
    for path in (folder/'artwork/image_calls.json', folder/'generation/image_calls.json', folder/'image_calls.json'):
        if path.is_file():
            value = _read(path)
            if isinstance(value, list):
                ledgers.extend(value)
    unique = {}
    for index, row in enumerate(ledgers):
        key = row.get('request_fingerprint', row.get('request_sha256', f'ledger_entry_{index}'))
        unique[key] = row
    calls = report.get('image_calls', report.get('image_generation_calls'))
    models = _dict(report.get('model_calls'))
    if not isinstance(calls, (int, float)) or isinstance(calls, bool):
        calls = next((models.get(key) for key in ('full_spread_generations', 'image_generations', 'full_page_generations')
                      if isinstance(models.get(key), (int, float)) and not isinstance(models.get(key), bool)), 0)
    declared = max(0, int(calls))
    observed = len(unique) if unique else declared
    reviews = next((report.get(key, models.get(key)) for key in ('vlm_reviews', 'vlm_visual_reviews', 'visual_review_calls')
                    if isinstance(report.get(key, models.get(key)), (int, float))), 0)
    edits = next((report.get(key, models.get(key)) for key in ('masked_edits', 'masked_image_edits')
                  if isinstance(report.get(key, models.get(key)), (int, float))), 0)
    return dict(full_spread_generations=observed, declared_image_calls=declared,
                ledger_found=bool(unique), ledger_declaration_match=not unique or observed == declared,
                masked_edits=max(0, int(edits)), vlm_reviews=max(0, int(reviews)),
                counting_scope='Current semantic jobs, not transport HTTP retries or historical run06 calls.')


def _normal(root, report):
    identity = str(report.get('case_id', report.get('caseid')))
    folder = root/'cases'/identity
    plan = _dict(report.get('layout', report.get('spread_plan', report.get('plan'))))
    diagnostics = _dict(report.get('diagnostics'))
    original = _path(root, folder, report, ('original_layout_path', 'original_png_path', 'original_png'), 'original_layout.png')
    final = _path(root, folder, report, ('final_png_path', 'final_png', 'png'), 'final_infographic.png')
    svg = _path(root, folder, report, ('final_svg_path', 'final_svg', 'svg'), 'final_infographic.svg')
    source_size = _canvas(report.get('original_canvas', plan.get('original_canvas', plan.get('original_size'))), original)
    target_size = _canvas(report.get('expanded_canvas', plan.get('expanded_canvas', plan.get('canvas'))), final)
    if target_size is None and plan.get('width') and plan.get('height'):
        target_size = [plan['width'], plan['height']]
    scenic = _fraction(report.get('scenic_fraction', plan.get('scenic_fraction')))
    if scenic is None:
        scenic_box = plan.get('scenic_box')
        if isinstance(scenic_box, (list, tuple)) and len(scenic_box) == 4 and target_size:
            scenic = _fraction(float(scenic_box[3])/target_size[1])
    width_fixed = source_size[0] == target_size[0] if source_size and target_size else None
    expansion = target_size[1]/source_size[1]-1 if source_size and target_size else None
    jobs = _jobs(folder, report)
    row = dict(case_id=identity, exported=all(path.is_file() for path in (final, svg, folder/'report.json')),
        diagnostic_veto=False, stage_mode=report.get('stage_mode', plan.get('stage_mode', plan.get('mode', 'unreported'))),
        original_canvas=source_size, expanded_canvas=target_size, fixed_width=width_fixed,
        height_expansion_fraction=expansion, scenic_fraction=scenic,
        canonical_preservation_passed=_status(diagnostics.get('canonical', diagnostics.get('preservation'))),
        chromium_geometry_passed=_status(diagnostics.get('chromium', diagnostics.get('geometry', diagnostics.get('chromium_geometry')))),
        wcag_passed=_status(diagnostics.get('wcag', diagnostics.get('contrast'))),
        jobs=jobs, image_budget_respected=jobs['full_spread_generations'] <= 1 and jobs['masked_edits'] == 0 and jobs['vlm_reviews'] == 0,
        paths=dict(original_layout=_relative(original, root), final_png=_relative(final, root), final_svg=_relative(svg, root),
                   report=_relative(folder/'report.json', root)),
        warnings=report.get('warnings', []), aesthetic_approval_claimed=False)
    return row, dict(original=original, final=final, svg=svg, report=folder/'report.json')


def copy_run06_reference(root, run06_case_dir=None):
    """Copy a previously approved PNG after validating its frozen manifest."""
    source = Path(run06_case_dir or DEFAULT_RUN06).resolve()
    report_path, manifest_path = source/'report.json', source/'manifest.json'
    report, manifest = _read(report_path), _read(manifest_path)
    if (report.get('status') != 'completed' or report.get('final_exported') is not True
            or manifest.get('status') != 'completed' or not report.get('completion_route')
            or report.get('completion_route') != manifest.get('completion_route')):
        raise ValueError('The run06 comparison source is not an approved completed export.')
    required = ('report.json', 'final/final_infographic.png', 'final/final_infographic.svg',
                'final/independent_pixel_validation.json', 'final/browser_validation.json')
    for name in required:
        expected = _dict(manifest.get('files', {}).get(name)).get('sha256')
        if not expected or not (source/name).is_file() or _sha(source/name) != expected:
            raise ValueError('The run06 comparison artifact does not match its frozen manifest: '+name)
    proof, browser = _read(source/'final/independent_pixel_validation.json'), _read(source/'final/browser_validation.json')
    if proof.get('passed') is not True or browser.get('passed') is not True:
        raise ValueError('The run06 comparison lacks passed native/geometry/contrast diagnostics.')
    png = source/'final/final_infographic.png'
    target = Path(root)/'gallery_assets/case_16_run06_reference.png'
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and _sha(target) != _sha(png):
        raise ValueError('An existing run06 comparison copy differs; preserve it instead of overwriting.')
    if not target.exists():
        shutil.copyfile(png, target)
    receipt = dict(source_case_dir=str(source), source_png=str(png), source_png_sha256=_sha(png),
        source_report_sha256=_sha(report_path), source_manifest_sha256=_sha(manifest_path),
        source_completion_route=report['completion_route'], previous_approval_verified=True,
        copied_png=_relative(target, Path(root)), copied_png_sha256=_sha(target), source_modified=False,
        new_model_calls=0, reference_is_historical_approval=True)
    _write(Path(root)/'gallery_assets/case_16_run06_provenance.json', receipt)
    return target, receipt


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
            image = image.convert('RGB')
        image.thumbnail((1600, 2400), Image.Resampling.LANCZOS)
        image.save(target)
        return True
    except (OSError, ValueError):
        return False


def _label(value):
    return 'pass' if value is True else ('warning' if value is False else 'unmeasured')


def _diagnostic_text(row):
    return ' · '.join(f'{name}: {_label(row[key])}' for name, key in (
        ('Canonical', 'canonical_preservation_passed'), ('Geometry', 'chromium_geometry_passed'), ('WCAG', 'wcag_passed')))


def _percent(value):
    return f'{value*100:.1f}%' if value is not None else 'unmeasured'


def _comparison(root, rows, paths, reference):
    """Use one scale per case so unchanged width and added height are visible."""
    column_width, maximum_height, gap, margin = 432, 850, 24, 32
    sheet_width = 3*column_width+2*gap+2*margin
    title_font, text_font, label_font = _font(28, True), _font(18), _font(21, True)
    sections = []
    for row in rows:
        specs = [('Original Layout', paths[row['case_id']]['original']), ('Expanded Editorial Spread', paths[row['case_id']]['final'])]
        if row['case_id'] == 'case_16':
            specs.append(('run06 approved output', reference))
        images = []
        for label, path in specs:
            try:
                if path is None:
                    raise ValueError('No comparison source is available.')
                with Image.open(path) as image:
                    images.append((label, image.convert('RGB')))
            except (OSError, ValueError, TypeError):
                images.append((label, None))
        available = [image for _, image in images if image is not None]
        scale = min(column_width/max((image.width for image in available), default=column_width),
                    maximum_height/max((image.height for image in available), default=maximum_height))
        height = max((round(image.height*scale) for image in available), default=350)
        sections.append((row, images, scale, height))
    sheet_height = 110+sum(height+160 for _, _, _, height in sections)
    sheet = Image.new('RGB', (sheet_width, sheet_height), '#ebe2cc')
    draw = ImageDraw.Draw(sheet)
    draw.text((margin, 20), 'RiskScribe | Expanded Editorial Spread Pilot', font=title_font, fill='#283d3b')
    draw.text((margin, 64), 'Original native layout and expanded spread · diagnostics are passive', font=text_font, fill='#4f5548')
    top = 110
    for row, images, scale, height in sections:
        identity = row['case_id']
        heading = f"{identity} · {str(row['stage_mode']).replace('_', ' ')} · height +{_percent(row['height_expansion_fraction'])} · scenic stage {_percent(row['scenic_fraction'])}"
        draw.text((margin, top), heading, font=label_font, fill='#283d3b')
        draw.text((margin, top+31), _diagnostic_text(row), font=text_font, fill='#4f5548')
        left = (sheet_width-(len(images)*column_width+(len(images)-1)*gap))//2
        for index, (label, image) in enumerate(images):
            x = left+index*(column_width+gap)
            draw.text((x, top+70), label, font=label_font, fill='#283d3b')
            if image is not None:
                target = image.resize((max(1, round(image.width*scale)), max(1, round(image.height*scale))), Image.Resampling.LANCZOS)
                sheet.paste(target, (x+(column_width-target.width)//2, top+108))
            else:
                draw.text((x+12, top+130), 'Comparison image unavailable', font=text_font, fill='#875642')
        top += height+160
    sheet.save(root/'PILOT_COMPARISON.png')


def generate(root, reports=None, *, run06_case_dir=None):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if reports is None:
        reports = [_read(root/'cases'/identity/'report.json') if (root/'cases'/identity/'report.json').is_file()
                   else dict(case_id=identity) for identity in CASES]
    mapped = {str(report.get('case_id', report.get('caseid'))): report for report in reports}
    if len(mapped) != len(reports) or set(mapped)-set(CASES):
        raise ValueError('This reporting experiment is restricted to case_01, case_12 and case_16.')
    rows, paths = [], {}
    for identity in CASES:
        row, local = _normal(root, mapped.get(identity, dict(case_id=identity)))
        rows.append(row); paths[identity] = local
    assets = root/'gallery_assets'; assets.mkdir(exist_ok=True)
    reference, reference_receipt = None, None
    reference_error = None
    try:
        reference, reference_receipt = copy_run06_reference(root, run06_case_dir)
    except (OSError, ValueError, KeyError, TypeError) as error:
        reference_error = str(error)
    next(row for row in rows if row['case_id'] == 'case_16')['run06_reference'] = reference_receipt or dict(
        previous_approval_verified=False, diagnostic_error=reference_error, source_modified=False)
    total_jobs = {key:sum(row['jobs'][key] for row in rows) for key in ('full_spread_generations', 'masked_edits', 'vlm_reviews')}
    checks = {name:dict(passed=sum(row[key] is True for row in rows), warnings=sum(row[key] is False for row in rows),
                       unmeasured=sum(row[key] is None for row in rows), total=len(rows))
              for name, key in (('canonical', 'canonical_preservation_passed'), ('chromium', 'chromium_geometry_passed'), ('wcag', 'wcag_passed'))}
    summary = dict(schema='riskscribe.editorial_spread_pilot_summary.v1', updated_at=datetime.now(timezone.utc).isoformat(),
        case_count=3, exported_case_count=sum(row['exported'] for row in rows), all_cases_exported=all(row['exported'] for row in rows),
        cohort=list(CASES), stage_modes=dict(Counter(row['stage_mode'] for row in rows)), model_calls=total_jobs,
        maximum_full_spread_generations_per_case=1, maximum_full_spread_generations_total=3,
        image_budget_respected=all(row['image_budget_respected'] for row in rows) and total_jobs['full_spread_generations'] <= 3,
        exactly_three_full_spread_generations=total_jobs['full_spread_generations'] == 3,
        diagnostics_are_passive=True, export_veto=False, blocking_vlm_reviews=0, aesthetic_approval_claimed=False,
        diagnostic_counts=checks, run06_reference_error=reference_error, cases=rows)
    _write(root/'PILOT_SUMMARY.json', summary)
    _comparison(root, rows, paths, reference)
    html = ['''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Expanded Editorial Spread Pilot</title><style>
*{box-sizing:border-box}body{margin:0;background:#ebe2cc;color:#283d3b;font:16px/1.5 Segoe UI,Arial,sans-serif}main{max-width:1600px;margin:auto;padding:28px 20px}h1{font-size:clamp(27px,4vw,44px);line-height:1.15}h2{font-size:25px}article{margin:35px 0 55px;padding:22px;background:#f6efde;border:1px solid #cfc3a8;border-radius:10px}.pairs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:22px;align-items:start}.pairs.three{grid-template-columns:repeat(3,minmax(0,1fr))}figure{margin:0;min-width:0}figcaption{font-weight:700;margin:0 0 12px}img{display:block;width:100%;height:auto}.badges,nav{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}.badge{font-size:14px;border-radius:16px;padding:4px 12px;background:#e1e6d5;border:1px solid #bcc8aa}.badge.warning{background:#f4dfbc;border-color:#d1aa78;color:#744721}.badge.unmeasured{background:#e2ddd2;color:#5a5a50}.placeholder{padding:60px 16px;background:#e5dcc6;min-height:150px}.muted{color:#5c6254}a{color:#235f64}p,code,b{overflow-wrap:anywhere}button{padding:8px 14px;border:1px solid #9ca58f;border-radius:5px;background:#f4eddc;color:#283d3b;cursor:pointer}.outputs-only figure.original{display:none}.outputs-only .pairs{grid-template-columns:1fr}.outputs-only .pairs.three{grid-template-columns:repeat(2,minmax(0,1fr))}@media(max-width:800px){main{padding:18px 12px}article{padding:15px}.pairs,.pairs.three,.outputs-only .pairs.three{grid-template-columns:1fr}}
</style><main><h1>Expanded Editorial Spread Pilot</h1>
<p>Three canonical layouts with a larger scenic stage. Every new output is shown; preservation, geometry and contrast results are passive diagnostics, not an editorial approval.</p>''']
    html.append(f'<p>{summary["exported_case_count"]}/3 export sets · {total_jobs["full_spread_generations"]}/3 full-spread generation jobs · {total_jobs["masked_edits"]} masked edits · {total_jobs["vlm_reviews"]} VLM review calls.</p>')
    html.append('<nav><a href="PILOT_COMPARISON.png">Comparison sheet</a><a href="PILOT_SUMMARY.json">Pilot summary</a><button id="compare-toggle" type="button" aria-pressed="false">Show expanded outputs only</button></nav>')
    for row in rows:
        identity=row['case_id'];local=paths[identity]
        html.append(f'<article data-case="{identity}"><h2>{identity}</h2><p>{escape(str(row["stage_mode"]).replace("_"," "))} · fixed width: {escape(str(row["fixed_width"]))} · height +{_percent(row["height_expansion_fraction"])} · scenic stage {_percent(row["scenic_fraction"])}</p><div class="badges">')
        for label,key in (('Canonical','canonical_preservation_passed'),('Chromium geometry','chromium_geometry_passed'),('WCAG contrast','wcag_passed')):
            status=_label(row[key]);html.append(f'<span class="badge {status}" data-diagnostic="{key}">{label}: {status}</span>')
        html.append('</div>')
        specs=[('Original Layout',local['original'],'original'),('Expanded Editorial Spread',local['final'],'expanded')]
        if identity=='case_16':specs.append(('run06 approved output',reference,'run06'))
        html.append('<div class="pairs'+(' three' if identity=='case_16' else '')+'">')
        for label,path,role in specs:
            html.append(f'<figure class="{role}" data-role="{role}"><figcaption>{label}</figcaption>')
            target=assets/f'{identity}_{role}.png'
            if path is not None and (path==reference or _thumb(path,target)):
                asset=reference if path==reference else target
                src=_relative(asset,root)
                full=_relative(path,root) or src
                html.append(f'<a href="{escape(full,quote=True)}"><img loading="lazy" src="{escape(src,quote=True)}" alt="{identity} {label}"></a>')
            else:html.append('<div class="placeholder">Comparison image unavailable; no new export has been hidden by a diagnostic.</div>')
            html.append('</figure>')
        html.append('</div><nav>')
        for label,key in (('PNG','final_png'),('SVG','final_svg'),('Report','report')):
            if local[{'final_png':'final','final_svg':'svg','report':'report'}[key]].is_file() and row['paths'][key]:
                html.append(f'<a href="{escape(row["paths"][key],quote=True)}">{label}</a>')
        if identity=='case_16' and reference_receipt:
            html.append('<a href="gallery_assets/case_16_run06_provenance.json">run06 reference provenance</a>')
        html.append('</nav></article>')
    html.append('''<script>document.getElementById('compare-toggle').addEventListener('click',function(){const enabled=document.body.classList.toggle('outputs-only');this.setAttribute('aria-pressed',String(enabled));this.textContent=enabled?'Show original comparisons':'Show expanded outputs only';});</script></main></html>''')
    (root/'PILOT_GALLERY.html').write_text(''.join(html),encoding='utf-8')
    return summary
