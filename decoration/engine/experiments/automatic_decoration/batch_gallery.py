"""Read-only result inspection, contact sheet and portable batch packaging.

This module never invokes models or changes inputs, artwork or validated finals.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import textwrap
from urllib.parse import quote
import zipfile

from PIL import Image, ImageDraw, ImageFont, ImageOps


def _read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {} if default is None else default


def _write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.writing')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    temporary.replace(path)


def _inside(root, path):
    result = Path(path).resolve()
    if not result.is_relative_to(root):
        raise ValueError('Gallery asset path leaves the batch output.')
    return result


def _href(root, path):
    return quote(_inside(root, path).relative_to(root).as_posix(), safe='/')


def _font(size, bold=False):
    for name in ([r'C:/Windows/Fonts/segoeuib.ttf', 'DejaVuSans-Bold.ttf'] if bold else
                 [r'C:/Windows/Fonts/segoeui.ttf', 'DejaVuSans.ttf']):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _thumbnail(source, destination, max_size=(700, 900)):
    try:
        with Image.open(source) as source_image:
            image = ImageOps.exif_transpose(source_image).convert('RGB')
            image.thumbnail(max_size, Image.Resampling.LANCZOS)
            image.save(destination, 'PNG', optimize=True)
        return True
    except (OSError, ValueError, Image.DecompressionBombError):
        return False


def _original_preview(packet, destination):
    """Read one preview from the packet; never extract ZIP paths."""
    if not packet.is_file():
        return False
    try:
        with zipfile.ZipFile(packet) as archive:
            matches = [item for item in archive.infolist()
                       if item.filename.rsplit('/', 1)[-1] == 'preview.png'
                       and '__MACOSX' not in item.filename.split('/')
                       and item.file_size <= 32 * 1024 * 1024]
            if len(matches) != 1:
                return False
            from io import BytesIO
            return _thumbnail(BytesIO(archive.read(matches[0])), destination)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError):
        return False


def _reason(status, report):
    for value in (report.get('reason'), report.get('message'), status.get('message')):
        if isinstance(value, str) and value.strip():
            return value[:1000]
    errors = status.get('errors')
    if errors:
        return str(errors[0])[:1000]
    return 'The automatic runner has not produced a validated final composite.'


def build_gallery(output):
    """Build a responsive HTML gallery, all-case sheet and credential-free ZIP.

    ``output/batch_manifest.json`` must contain ``cases`` with unique ``case_id``
    values. Each result lives at ``cases/{case_id}``; input packets may live at
    ``inputs/{case_id}.zip``. Returns a mapping of deliverable names to paths.
    Repeated calls refresh derived presentation files without touching results.
    """
    root = Path(output).resolve()
    manifest = _read(root / 'batch_manifest.json')
    cases = manifest.get('cases')
    if not isinstance(cases, list) or not cases:
        raise ValueError('A nonempty batch_manifest.json cases list is required.')
    assets = root / 'gallery_assets'
    assets.mkdir(parents=True, exist_ok=True)
    rows, seen = [], set()
    for index, case in enumerate(cases):
        identifier = case.get('case_id')
        if (not isinstance(identifier, str) or not identifier or identifier in seen
                or identifier in {'.', '..'} or any(ch in identifier for ch in ('/', '\\', ':', '\x00'))):
            raise ValueError('Batch case IDs must be unique nonempty strings.')
        seen.add(identifier)
        folder = _inside(root, root / 'cases' / identifier)
        status = _read(folder / 'status.json')
        report = _read(folder / 'report.json')
        state = status.get('status', status.get('state', 'pending'))
        png, svg = folder / 'final/final_infographic.png', folder / 'final/final_infographic.svg'
        complete = state == 'completed' and png.is_file() and svg.is_file()
        if state == 'completed' and not complete:
            state = 'incomplete_export'
        stem = f'{index + 1:03d}'
        original = assets / (stem + '_original.png')
        packet = root / 'inputs' / (identifier + '.zip')
        if not packet.is_file() and case.get('input_path'):
            candidate = Path(case['input_path'])
            if candidate.is_absolute() and candidate.is_relative_to(root):
                packet = candidate
        has_original = _original_preview(packet, original)
        final_thumb = assets / (stem + '_decorated.png')
        has_final = complete and _thumbnail(png, final_thumb)
        report_file = folder / 'report.json'
        if not report_file.is_file() and (folder / 'error_report.json').is_file():
            report_file = folder / 'error_report.json'
            report = _read(report_file)
        row = dict(case_id=identifier, status=state, validated_final=complete,
                   message='Validated automatic composite.' if complete else _reason(status, report),
                   png=_href(root, png) if complete else None,
                   svg=_href(root, svg) if complete else None,
                   report=_href(root, report_file) if report_file.is_file() else None,
                   original_preview=_href(root, original) if has_original else None,
                   decorated_preview=_href(root, final_thumb) if has_final else None)
        rows.append(row)
    counts = Counter(row['status'] for row in rows)
    completed = sum(row['validated_final'] for row in rows)
    terminal = all(row['status'] in {'completed', 'failed', 'unsupported', 'incomplete_export'} for row in rows)
    summary = dict(schema='riskscribe.automatic_batch_gallery.v1',
                   created_at=datetime.now(timezone.utc).isoformat(),
                   total_cases=len(rows), completed_cases=completed,
                   other_cases=len(rows) - completed, status_counts=dict(counts),
                   all_cases_terminal=terminal,
                   scope='Results from the automatic runner. A validated export is technical validation, not a universal aesthetic guarantee.',
                   cases=rows)
    _write_json(root / 'gallery_summary.json', summary)
    html_cards = []
    for row in rows:
        views = []
        for title, field in [('Original layout', 'original_preview'), ('Automatic decoration', 'decorated_preview')]:
            if row[field]:
                content = f'<img loading="lazy" src="{escape(row[field], quote=True)}" alt="{escape(row["case_id"] + ": " + title, quote=True)}">'
            else:
                content = '<div class="placeholder">' + ('No validated final exported' if field == 'decorated_preview' else 'No source preview available') + '</div>'
            views.append(f'<figure><figcaption>{title}</figcaption>{content}</figure>')
        links = ' '.join(f'<a href="{escape(row[field], quote=True)}">{label}</a>'
                         for field, label in [('png', 'PNG'), ('svg', 'SVG'), ('report', 'Report')]
                         if row[field])
        css = 'complete' if row['validated_final'] else 'other'
        html_cards.append(f'<article><header><h2>{escape(row["case_id"])}</h2><span class="badge {css}">{escape(str(row["status"]).replace("_", " "))}</span></header>'
                          f'<p class="message">{escape(row["message"])}</p><div class="views">{"".join(views)}</div><nav>{links}</nav></article>')
    page = '''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>RiskScribe automatic decoration batch</title><style>
:root{color-scheme:light;font-family:Segoe UI,Arial,sans-serif;color:#243e42;background:#f4f1e9}*{box-sizing:border-box}
body{margin:0}main{max-width:1450px;margin:auto;padding:36px 24px 60px}h1{font-size:clamp(26px,4vw,44px);line-height:1.12;margin:8px 0 14px}p{line-height:1.5}
.eyebrow{font-size:12px;letter-spacing:2px;font-weight:700}.intro{max-width:870px}.totals{display:flex;gap:12px;flex-wrap:wrap;margin:24px 0}.total{padding:14px 20px;border:1px solid #d5dcd4;border-radius:10px;background:#fffdf6}.total strong{font-size:25px;margin-right:7px}
.links{display:flex;flex-wrap:wrap;gap:12px;margin-bottom:30px}a{color:#1c686b}article{border:1px solid #d5dcd4;background:#fffdf7;border-radius:12px;padding:22px;margin:24px 0}header{display:flex;justify-content:space-between;gap:16px;align-items:center}h2{font-size:23px;margin:0}.badge{border-radius:20px;font-size:12px;padding:7px 11px;white-space:nowrap}.complete{background:#dfeae4;color:#215e4b}.other{background:#f0e6d8;color:#694b22}.message{font-size:13px;color:#566668;overflow-wrap:anywhere}.views{display:grid;grid-template-columns:1fr 1fr;gap:20px}figure{margin:0;min-width:0}figcaption{font-size:12px;font-weight:600;margin:8px 0 10px}figure img{display:block;max-width:100%;max-height:1050px;object-fit:contain;object-position:top;margin:0 auto;border-radius:4px}.placeholder{min-height:260px;display:flex;align-items:center;justify-content:center;background:#f0ede5;border-radius:4px;padding:20px;color:#67716b;font-size:14px;text-align:center}nav{display:flex;gap:10px;flex-wrap:wrap;margin-top:18px}nav a{border:1px solid #a4bfb6;border-radius:6px;padding:8px 15px;text-decoration:none}@media(max-width:650px){main{padding:24px 14px}article{padding:16px}.views{grid-template-columns:1fr}header{align-items:flex-start}.total{padding:12px 15px}}
</style></head><body><main><div class="eyebrow">RISKSCRIBE</div>
<h1>Automatic decoration batch</h1><p class="intro">Original layout packets and automatic illustrated composites, with native content restored and checked by the runner. Cases without a validated export retain their failure report.</p>
'''
    page += f'<div class="totals"><div class="total"><strong>{len(rows)}</strong> cases</div><div class="total"><strong>{completed}</strong> validated exports</div><div class="total"><strong>{len(rows)-completed}</strong> other results</div></div>'
    page += '<div class="links"><a href="CONTACT_SHEET.png">All-case contact sheet</a><a href="gallery_summary.json">Batch summary</a><a href="decorated_batch.zip">Download complete batch</a></div>'
    page += ''.join(html_cards) + '<p class="message">Technical validation does not imply that every template has received aesthetic approval. No missing or failed result is presented as a completed infographic.</p></main></body></html>'
    (root / 'GALLERY.html').write_text(page, encoding='utf-8')

    # One original-aspect preview per case, including visible failure cells.
    columns = min(4, len(rows))
    tile_w, tile_h = 360, 530
    row_count = (len(rows) + columns - 1) // columns
    sheet = Image.new('RGB', (columns * tile_w + 40, row_count * tile_h + 110), '#F4F1E9')
    draw = ImageDraw.Draw(sheet)
    draw.text((20, 15), 'RiskScribe | Automatic decoration', font=_font(27, True), fill='#243E42')
    draw.text((20, 55), f'{completed} validated exports / {len(rows)} cases', font=_font(18), fill='#566668')
    for index, row in enumerate(rows):
        x, y = 20 + (index % columns) * tile_w, 95 + (index // columns) * tile_h
        draw.rounded_rectangle((x, y, x + tile_w - 15, y + tile_h - 15), radius=10, fill='#FFFDF7', outline='#D5DCD4')
        draw.text((x + 12, y + 10), row['case_id'], font=_font(20, True), fill='#243E42')
        draw.text((x + 12, y + 39), str(row['status']).replace('_', ' '), font=_font(15), fill='#215E4B' if row['validated_final'] else '#83532C')
        if row['decorated_preview']:
            with Image.open(assets / f'{index + 1:03d}_decorated.png') as image:
                thumb = ImageOps.contain(image, (tile_w - 39, tile_h - 88), Image.Resampling.LANCZOS)
                sheet.paste(thumb, (x + 12 + (tile_w - 39 - thumb.width) // 2, y + 68))
        else:
            message = 'No validated final exported\n\n' + row['message']
            lines = '\n'.join(textwrap.fill(line, width=34) for line in message.splitlines())
            bounded_lines = lines.splitlines()
            if len(bounded_lines) > 17:
                bounded_lines = bounded_lines[:16] + ['See the case report for details.']
            draw.multiline_text((x + 14, y + 100), '\n'.join(bounded_lines), font=_font(16), fill='#83532C', spacing=6)
    sheet.save(root / 'CONTACT_SHEET.png', optimize=True)

    # Explicit allowlist excludes credentials, environment files and API logs.
    package_files = [root / name for name in ('GALLERY.html', 'CONTACT_SHEET.png', 'gallery_summary.json', 'batch_manifest.json')]
    package_files += [p for p in assets.glob('*.png') if p.is_file()]
    for row in rows:
        folder = _inside(root, root / 'cases' / row['case_id'])
        for name in ('status.json', 'report.json', 'error_report.json', 'generation_reuse.json'):
            if (folder / name).is_file():
                package_files.append(folder / name)
        for prefix in ('art_direction', 'reused_generation/art_direction'):
            for name in ('art_direction.json', 'art_prompt.txt', 'art_prompt_retry.txt'):
                if (folder / prefix / name).is_file():
                    package_files.append(folder / prefix / name)
        if row['validated_final']:
            package_files.extend(folder / 'final' / name for name in ('final_infographic.png', 'final_infographic.svg'))
            for name in ('validation_report.json', 'independent_pixel_validation.json', 'browser_validation.json'):
                if (folder / 'final' / name).is_file():
                    package_files.append(folder / 'final' / name)
    temporary = root / 'decorated_batch.zip.writing'
    with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(set(package_files)):
            if file.is_file():
                archive.write(file, _inside(root, file).relative_to(root).as_posix())
    with zipfile.ZipFile(temporary) as archive:
        if archive.testzip() is not None:
            raise ValueError('The batch result archive failed its CRC check.')
    temporary.replace(root / 'decorated_batch.zip')
    return {name: str(root / filename) for name, filename in
            [('gallery', 'GALLERY.html'), ('contact_sheet', 'CONTACT_SHEET.png'),
             ('summary', 'gallery_summary.json'), ('archive', 'decorated_batch.zip')]}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    print(json.dumps(build_gallery(parser.parse_args().output), indent=2))
