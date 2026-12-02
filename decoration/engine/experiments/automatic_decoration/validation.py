"""Independent immutable-content, geometry and same-renderer pixel validation.

No model calls are made here. Failed reports are retained when a check is
repeated. Ink synchronization writes a new fit directory and never repaints the
artwork or changes the native geometry.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageChops, ImageFilter

HERE = Path(__file__).resolve().parent
GENERAL = HERE.parent / 'generalized_template_fit'
if str(GENERAL) not in sys.path:
    sys.path.insert(0, str(GENERAL))
import engine as e
from native_browser import render_and_validate
try:
    from .chrome_masks import render_outline_masks, safe_message
    from .quantitative_marks import bind_quantitative
except ImportError:
    from chrome_masks import render_outline_masks, safe_message
    from quantitative_marks import bind_quantitative

OWNERS = {'native-verified-content', 'renderer-owned-content'}
GEOMETRY = {'d', 'points', 'x', 'y', 'x1', 'x2', 'y1', 'y2', 'cx', 'cy', 'r', 'rx', 'ry',
            'width', 'height', 'transform', 'viewBox', 'href', '{http://www.w3.org/1999/xlink}href'}
SHAPES = {'path', 'rect', 'line', 'polyline', 'polygon', 'circle', 'ellipse', 'image'}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def digest(value):
    return hashlib.sha256(value).hexdigest()


def save_report(path, value):
    """Keep prior failed or obsolete evidence instead of silently replacing it."""
    path = Path(path)
    payload = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding='utf-8') != payload:
        number = 1
        while path.with_name(path.stem + f'.history_{number:03d}' + path.suffix).exists():
            number += 1
        shutil.copyfile(path, path.with_name(path.stem + f'.history_{number:03d}' + path.suffix))
    path.write_text(payload, encoding='utf-8')


def _canvas(root):
    def number(value):
        match = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(?:px)?\s*', value or '')
        if not match:
            raise ValueError('Normalized SVG requires explicit pixel dimensions.')
        result = float(match[1])
        if not result.is_integer() or result <= 0:
            raise ValueError('Native SVG dimensions must be positive integers.')
        return int(result)
    return number(root.get('width')), number(root.get('height'))


def _owner(root):
    matches = [node for node in root.iter() if node.get('id') in OWNERS]
    if len(matches) != 1:
        raise ValueError('Exactly one native content owner is required.')
    return matches[0]


def _safe_svg(root):
    for node in root.iter():
        if e.tag(node) in {'script', 'foreignObject', 'animate', 'set'}:
            raise ValueError('Active SVG is not a native validation input.')
        for key, value in node.attrib.items():
            if key.rsplit('}', 1)[-1].lower().startswith('on'):
                raise ValueError('SVG event handlers are not supported.')
            if key.rsplit('}', 1)[-1] == 'href' and not (value.startswith('#') or re.match(r'^data:image/(?:png|jpeg|webp);base64,', value)):
                raise ValueError('External SVG resources are not supported.')
        values = list(node.attrib.values()) + ([node.text or ''] if e.tag(node) == 'style' else [])
        for value in values:
            if re.search(r'@import', value, re.I) or any(not url.strip().strip('\"\'').startswith('#')
                for url in re.findall(r'url\(([^)]*)\)', value, re.I)):
                raise ValueError('External SVG stylesheets are not supported.')


def _groups(root, *, source=False):
    if source:
        rows = [node for node in root if node.get('data-content-id')]
        if rows:
            key = 'data-content-id'
        else:
            rows = [node for node in _owner(root) if node.get('data-component') or node.get('data-binding-id')]
            key = None
    else:
        rows = [node for node in _owner(root) if node.get('data-component') or node.get('data-binding-id')]
        key = None
    identities = [(node.get(key) if key else node.get('data-component') or node.get('data-binding-id')) for node in rows]
    if not rows or len(identities) != len(set(identities)):
        raise ValueError('Native components must be present once with unique IDs.')
    return dict(zip(identities, rows))


def _packet(root):
    rows = [node for node in root if e.tag(node) == 'metadata' and node.get('id') == 'riskscribe-manifest']
    if len(rows) > 1:
        raise ValueError('Duplicate canonical manifests are not allowed.')
    return json.loads(rows[0].text or '{}') if rows else None


def _text_nodes(group):
    """Return text owners once, without counting nested tspans twice."""
    result = []
    def visit(node, inside=False):
        selected = node.get('data-text') is not None or e.tag(node) == 'text'
        if selected and not inside:
            result.append(node)
            return
        for child in node:
            visit(child, inside or selected)
    visit(group)
    return result


def _words(group):
    annotated = [node.get('data-text') for node in group.iter() if node.get('data-text') is not None]
    actual_text = ' '.join(''.join(node.itertext()) for node in group.iter() if e.tag(node) == 'text')
    if annotated:
        return 'outline', Counter(annotated), tuple(actual_text.split())
    # Text layout may change node/line boundaries, but its ordered words cannot.
    text = ' '.join(''.join(node.itertext()) for node in _text_nodes(group))
    return 'text', tuple(text.split())


def mask_for(nodes, root, width, height):
    """Cairo bounds only; contrast alpha always comes from Chromium."""
    page = e.canvas(width, height)
    for child in root:
        if e.tag(child) in {'defs', 'style'}:
            page.append(deepcopy(child))
    parents = {child: parent for parent in root.iter() for child in parent}
    for node in nodes:
        copy = deepcopy(node)
        ancestor = parents.get(node)
        while ancestor is not None and ancestor is not root:
            attributes = {key: value for key, value in ancestor.attrib.items()
                          if key in {'transform', 'opacity', 'clip-path', 'mask', 'style'}}
            wrapper = e.el('g', attributes)
            wrapper.append(copy)
            copy = wrapper
            ancestor = parents.get(ancestor)
        page.append(copy)
    return np.asarray(e.raster(page, width, height).getchannel('A'))


def isolated_alpha(actual, reference):
    """Attribute separated components using conservative native ink bounds."""
    bounds = Image.fromarray(reference).getbbox()
    result = np.zeros_like(actual)
    if bounds:
        x, y, right, bottom = bounds
        x, y = max(0, x - 2), max(0, y - 2)
        right, bottom = min(actual.shape[1], right + 2), min(actual.shape[0], bottom + 2)
        result[y:bottom, x:right] = actual[y:bottom, x:right]
    return result


def check_ratio(mask, background_luma, final_luma, minimum, threshold, fraction=.99):
    selected = mask >= threshold
    if not selected.any():
        return dict(passed=False, pixels=0, reason='No eligible native ink samples',
                    required_ratio=minimum, required_fraction=fraction, alpha_threshold=threshold)
    a, b = background_luma[selected], final_luma[selected]
    ratio = (np.maximum(a, b) + .05) / (np.minimum(a, b) + .05)
    passing = float(np.mean(ratio >= minimum))
    return dict(passed=passing >= fraction, pixels=int(selected.sum()), required_ratio=minimum,
                required_fraction=fraction, alpha_threshold=threshold, passing_fraction=passing,
                minimum_ratio=float(ratio.min()), first_percentile_ratio=float(np.quantile(ratio, .01)))


def _glyph_identity(source, target, definitions):
    before = [node.get('href') or node.get('{http://www.w3.org/1999/xlink}href')
              for node in source.iter() if e.tag(node) == 'use']
    copied = [node for node in target.iter() if node.get('data-original-glyph-ref')]
    after = [node.get('data-original-glyph-ref') for node in copied]
    if before:
        return before == after and all(
            len(node) == 1 and e.tag(node[0]) == 'path' and
            node.get('data-original-glyph-ref', '')[1:] in definitions and
            node[0].get('d') == definitions[node.get('data-original-glyph-ref')[1:]].get('d')
            for node in copied)
    if copied:
        return False
    # Direct outlined paths are also immutable; editable text is checked above.
    before_paths = [node.get('d') for owner in _text_nodes(source) for node in owner.iter() if e.tag(node) == 'path']
    after_paths = [node.get('d') for owner in _text_nodes(target) for node in owner.iter() if e.tag(node) == 'path']
    return before_paths == after_paths


def _native_group(group, identity):
    return next((node for node in group.iter() if node.get('data-content-id') == identity), group)


def _shape_inventory(group, box=None, *, excluded_nodes=()):
    """Internal non-text geometry/paint; outer component fitting is excluded."""
    result = []
    def visit(node, transforms=(), paint=()):
        if any(node is excluded for excluded in excluded_nodes):
            return
        if node.get('data-text') is not None or e.tag(node) in {'text', 'tspan', 'defs', 'style', 'metadata'}:
            return
        chain = transforms + ((node.get('transform'),) if node.get('transform') else ())
        pigments = paint + tuple((key, node.get(key)) for key in
                                ('fill', 'stroke', 'opacity', 'fill-opacity', 'stroke-opacity', 'stroke-width', 'style')
                                if node.get(key) is not None)
        if e.tag(node) in SHAPES:
            result.append(dict(tag=e.tag(node), geometry={key: value for key, value in node.attrib.items() if key in GEOMETRY},
                               transforms=chain, paint=pigments))
        for child in node:
            visit(child, chain, pigments)
    visit(group)
    return result


def _numeric_field(chart):
    columns = chart.get('table', {}).get('columns', [])
    quantitative = {row['name'] for row in columns if row.get('type') in {'number', 'integer', 'float', 'numeric'}}
    encoding = chart.get('encoding', {})
    for key in ('value', 'y', 'x'):
        value = encoding.get(key)
        value = value.get('field') if isinstance(value, dict) else value
        if value in quantitative:
            return value
    if len(quantitative) == 1:
        return next(iter(quantitative))
    raise ValueError('A modified horizontal bar chart needs an unambiguous canonical quantitative field.')


def _certified_frames(root, group, box, chart):
    if root is None or box is None:
        return ()
    try:
        from .native_layout import certified_nondata_frame_nodes
    except ImportError:
        from native_layout import certified_nondata_frame_nodes
    return certified_nondata_frame_nodes(root, group, box, chart)


def _paint_colors(nodes):
    return {value.lower() for node in nodes for key in ('fill', 'stroke')
            if re.fullmatch(r'#[0-9a-fA-F]{6}', value := node.get(key, ''))}


def _palette_audit(before, chart, receipt):
    """Replay a narrow pigment permission; never trust a receipt's pass flag."""
    expected = deepcopy(before)
    binding = bind_quantitative(expected, chart)
    color_map = receipt.get('color_map', {}) if receipt else {}
    if not color_map:
        return expected, dict(passed=True, applied=False)
    if not binding['passed'] or not isinstance(color_map, dict):
        return expected, dict(passed=False, reason='Palette change has no canonical mark proof.')
    source_colors = _paint_colors(binding['nodes'])
    valid = set(color_map) == source_colors and len(set(color_map.values())) == len(color_map)
    try:
        for original, target in color_map.items():
            a, b = _rgb(original), _rgb(target)
            # A common RGB scale retains hue/chroma direction and cannot invent
            # a semantic recoloring. Quantization allows at most one channel.
            scale = float(np.dot(a, b) / np.dot(a, a)) if np.any(a) else 1.
            valid = valid and 0 <= scale <= 1.000001 and bool(np.all(b <= a)) and bool(
                np.all(np.abs(b - a * scale) <= 1.01))
        if not valid:
            return expected, dict(passed=False, reason='Pigment map is not complete, injective, hue-preserving darkening.')
        for node in binding['nodes']:
            for key in ('fill', 'stroke'):
                value = node.get(key, '').lower()
                if value in color_map:
                    node.set(key, color_map[value])
        return expected, dict(passed=True, applied=True, color_map=color_map,
                              method='independently_replayed_injective_rgb_darkening')
    except (TypeError, ValueError):
        return expected, dict(passed=False, reason='Invalid native pigment-map receipt.')


def _chart_checks(packet, source_groups, final_groups, plans, source_root=None):
    results = []
    if packet is None:
        return results
    boxes = packet.get('layout', {}).get('boxes', {})
    for chart in packet.get('manifest', {}).get('content', []):
        if chart.get('kind') != 'chart':
            continue
        identity = chart['id']
        rows = chart.get('table', {}).get('rows', [])
        before = _native_group(source_groups[identity], identity)
        after = _native_group(final_groups[identity], identity)
        frames = _certified_frames(source_root, before, boxes.get(identity), chart)
        reflow = plans[identity].get('native_reflow', {})
        bars = sorted([node for node in after.iter() if node.get('data-record-index') is not None],
                      key=lambda node: int(node.get('data-record-index')))
        compacted = bool(reflow.get('chart_plot_compacted'))
        explicit_bars = bool(bars) and chart.get('chart_type') == 'bar' and chart.get('encoding', {}).get('orientation') == 'horizontal'
        if compacted or explicit_bars:
            if chart.get('chart_type') != 'bar' or chart.get('encoding', {}).get('orientation') != 'horizontal':
                raise ValueError('Only a declared horizontal bar chart may use plot-width reflow.')
            box = boxes.get(identity)
            original_bars = []
            for node in before.iter():
                if e.tag(node) != 'rect':
                    continue
                if not any(node is frame for frame in frames):
                    original_bars.append(node)
            field = _numeric_field(chart)
            values = np.asarray([row[field] for row in rows], dtype=float)
            widths = np.asarray([float(node.get('width')) for node in bars])
            position_keys = ('x', 'y', 'height', 'rx', 'ry', 'transform')
            row_geometry = (len(original_bars) == len(bars) and
                            all({key: a.get(key) for key in position_keys} == {key: b.get(key) for key in position_keys}
                                for a, b in zip(original_bars, bars)))
            factor = float(reflow.get('plot_width_factor', 1.))
            common_factor = bool(len(original_bars) == len(bars) and
                np.allclose(widths, np.array([float(node.get('width')) for node in original_bars]) * factor, rtol=1e-9, atol=1e-9))
            represented = bool(row_geometry and common_factor and len(widths) == len(values) and len(values) and np.all(values >= 0) and
                               values.max() > 0 and widths.max() > 0 and
                               np.allclose(widths / widths.max(), values / values.max(), rtol=0, atol=1e-7))
            results.append(dict(component_id=identity, records=len(rows), marks=len(bars),
                                method='canonical_horizontal_bar_proportions', quantitative_field=field,
                                passed=represented, row_positions_and_zero_baselines_unchanged=row_geometry,
                                common_plot_factor_preserved=common_factor, absolute_ratio_tolerance=1e-7))
        else:
            expected, palette = _palette_audit(before, chart, plans[identity].get('quantitative_palette_sync'))
            # Only the exact independently certified non-data wrapper may be
            # absent; a same-size data rectangle can never disappear here.
            frame_attributes = [dict(node.attrib) for node in frames]
            expected_frames = [node for node in expected if dict(node.attrib) in frame_attributes]
            after_frames = [node for node in after if dict(node.attrib) in frame_attributes]
            unchanged = (_shape_inventory(expected, excluded_nodes=expected_frames) ==
                         _shape_inventory(after, excluded_nodes=after_frames))
            results.append(dict(component_id=identity, records=len(rows), method='frozen_native_geometry_and_audited_paint',
                                passed=bool(unchanged and palette['passed']), exact_nondata_frames_certified=len(frames),
                                palette_audit=palette))
    return results


def _inside(bounds, surface):
    if not bounds:
        return False
    x, y, width, height = surface
    return bounds[0] >= x - .5 and bounds[1] >= y - .5 and bounds[2] <= x + width + .5 and bounds[3] <= y + height + .5


def _reading_order(packet, plans):
    if packet is None:
        return []
    boxes = packet.get('layout', {}).get('boxes', {})
    relations = set()
    for first, a in boxes.items():
        for second, b in boxes.items():
            if first == second:
                continue
            x_overlap = min(a[0] + a[2], b[0] + b[2]) > max(a[0], b[0])
            y_overlap = min(a[1] + a[3], b[1] + b[3]) > max(a[1], b[1])
            if x_overlap and a[1] + a[3] <= b[1]:
                relations.add((first, second, 'y'))
            if y_overlap and a[0] + a[2] <= b[0]:
                relations.add((first, second, 'x'))
    edges = packet.get('manifest', {}).get('relationships', {}).get('reading_order', [])
    for first, second in edges:
        if first not in boxes or second not in boxes:
            raise ValueError('A declared reading edge has no native layout block.')
        a, b = boxes[first], boxes[second]
        if a[1] + a[3] <= b[1]:
            relations.add((first, second, 'y'))
        elif a[0] + a[2] <= b[0]:
            relations.add((first, second, 'x'))
        else:
            raise ValueError('A declared reading edge contradicts the original spatial reading direction.')
    failures = []
    for first, second, axis in sorted(relations):
        a, b = plans[first]['box'], plans[second]['box']
        index = 0 if axis == 'x' else 1
        extent = 2 if axis == 'x' else 3
        if a[index] + a[extent] > b[index] + .5:
            failures.append(dict(first=first, second=second, axis=axis))
    return failures


def validate_fit(fit_dir, source_svg, artwork_path, *, model='outline'):
    """Validate immutable source facts and actual native exported pixels."""
    fit, source_path, artwork = map(lambda p: Path(p).resolve(), (fit_dir, source_svg, artwork_path))
    report_path = fit / 'independent_pixel_validation.json'
    try:
        original = e.SafeET.fromstring(source_path.read_bytes())
        svg_path = fit / 'final_infographic.svg'
        final = e.SafeET.fromstring(svg_path.read_bytes())
        _safe_svg(original)
        _safe_svg(final)
        width, height = _canvas(final)
        art = Image.open(artwork).convert('RGB')
        printed = Image.open(fit / 'final_infographic.png').convert('RGB')
        with Image.open(artwork) as raw_art, Image.open(fit / 'final_infographic.png') as raw_print:
            if raw_art.convert('RGBA').getchannel('A').getextrema() != (255, 255) or raw_print.convert('RGBA').getchannel('A').getextrema() != (255, 255):
                raise ValueError('Artwork and final composite must be opaque.')
        if art.size != printed.size or art.size != (width, height) or _canvas(original) != (width, height):
            raise ValueError('Native source, artwork, SVG and PNG canvas dimensions must agree.')
        browser_path = fit / 'browser/geometry.json'
        raster_path = fit / 'browser/rendered.png'
        browser_report_path = fit / 'browser_validation.json'
        if not browser_path.is_file() or not raster_path.is_file() or not browser_report_path.is_file():
            raise ValueError('Actual Chromium export evidence is missing.')
        measured = read(browser_path)
        browser_report = read(browser_report_path)
        if measured.get('source_svg_sha256') != digest(svg_path.read_bytes()) or browser_report.get('passed') is not True:
            raise ValueError('Chromium export evidence does not certify this final SVG.')
        if measured.get('out_of_canvas_components') or measured.get('out_of_canvas_text'):
            raise ValueError('Rendered native information leaves the canvas.')
        with Image.open(raster_path) as raster:
            if raster.size != printed.size or ImageChops.difference(raster.convert('RGB'), printed).getbbox():
                raise ValueError('The published PNG differs from the exact Chromium SVG export.')
        images = [node for node in final if e.tag(node) == 'image']
        embedded = False
        if len(images) == 1:
            value = images[0].get('href') or images[0].get('{http://www.w3.org/1999/xlink}href', '')
            if re.match(r'^data:image/png;base64,', value):
                embedded = digest(base64.b64decode(value.split(',', 1)[1], validate=True)) == digest(artwork.read_bytes())
            embedded = embedded and float(images[0].get('x', 0)) == float(images[0].get('y', 0)) == 0 and float(images[0].get('width')) == width and float(images[0].get('height')) == height and not images[0].get('transform') and float(images[0].get('opacity', 1)) == 1
        allowed_roots = {'defs', 'style', 'metadata', 'title', 'desc', 'image'}
        if any(e.tag(node) not in allowed_roots and node.get('id') not in OWNERS for node in final):
            raise ValueError('Unexpected visible content exists outside the native owner.')
        packet, final_packet = _packet(original), _packet(final)
        metadata_identity = packet == final_packet
        if packet is not None and packet.get('content_hash'):
            canonical = json.dumps(packet['manifest'], sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
            if digest(canonical) != packet['content_hash']:
                raise ValueError('Canonical source content hash is invalid.')
        source_groups, final_groups = _groups(original, source=True), _groups(final)
        components_once = set(source_groups) == set(final_groups)
        if not components_once:
            raise ValueError('Final components differ from the complete source component set.')
        plan_rows = read(fit / 'fit_plan.json')
        plans = {row['component_id']: row for row in plan_rows}
        if len(plans) != len(plan_rows) or set(plans) != set(source_groups):
            raise ValueError('The fitted plan must contain every component once.')
        definitions = {node.get('id'): node for node in original.iter() if e.tag(node) == 'path' and node.get('id')}
        masks = render_outline_masks(svg_path, fit / 'chromium_alpha')
        background_luma, final_luma = e.light(np.asarray(art)), e.light(np.asarray(printed))
        components = []
        for identity, source in source_groups.items():
            target = final_groups[identity]
            words_exact = _words(source) == _words(target)
            glyph_exact = _glyph_identity(source, target, definitions)
            original_images = [row for row in _shape_inventory(_native_group(source, identity)) if row['tag'] == 'image']
            final_images = [row for row in _shape_inventory(_native_group(target, identity)) if row['tag'] == 'image']
            media_exact = original_images == final_images
            texts = _text_nodes(target)
            reference = mask_for(texts, final, width, height)
            alpha = isolated_alpha(masks['text_alpha'], reference)
            has_words = bool(_text_nodes(source))
            contrast = check_ratio(alpha, background_luma, final_luma, 4.5, 245) if has_words else dict(passed=True, status='not_required', pixels=0)
            bounds = Image.fromarray(alpha).getbbox()
            surface = plans[identity].get('surface_box', plans[identity]['box'])
            inside = _inside(bounds, surface) if has_words else True
            quantitative = []
            nodes = [node for node in target.iter() if node.get('data-record-index') is not None]
            if nodes:
                for node in nodes:
                    quant_alpha = isolated_alpha(masks['bar_alpha'], mask_for([node], final, width, height))
                    quantitative.append(dict(record_index=int(node.get('data-record-index')),
                        contrast=check_ratio(quant_alpha, background_luma, final_luma, 3., 230),
                        bounds_inside_observed_surface=_inside(Image.fromarray(quant_alpha).getbbox(), surface)))
            elif any(row.get('id') == identity and row.get('kind') == 'chart' for row in (packet or {}).get('manifest', {}).get('content', [])):
                native = _native_group(target, identity)
                chart = next(row for row in packet['manifest']['content'] if row.get('id') == identity)
                binding = bind_quantitative(native, chart)
                if not binding['passed']:
                    raise ValueError('Unproved quantitative marks for ' + identity + ': ' + binding['reason'])
                selected = binding['nodes']
                quant_alpha = isolated_alpha(masks['bar_alpha'], mask_for(selected, final, width, height))
                if selected:
                    quantitative.append(dict(kind='frozen_chart_geometry', contrast=check_ratio(quant_alpha, background_luma, final_luma, 3., 230),
                        binding={key: value for key, value in binding.items() if key != 'nodes'},
                        bounds_inside_observed_surface=_inside(Image.fromarray(quant_alpha).getbbox(), surface)))
            components.append(dict(component_id=identity, wording_display_strings_exact=words_exact,
                glyph_reference_sequence_and_path_shapes_exact=glyph_exact,
                informative_images_preserved=media_exact,
                text_bounds_inside_observed_surface=inside, text_contrast=contrast, quantitative_contrast=quantitative))
        charts = _chart_checks(packet, source_groups, final_groups, plans, original)
        reading_failures = _reading_order(packet, plans)
        pair_conflicts = []
        for index, row in enumerate(plan_rows):
            x, y, w, h = row['box']
            for other in plan_rows[index + 1:]:
                a, b, c, d = other['box']
                if min(x + w, a + c) > max(x, a) and min(y + h, b + d) > max(y, b):
                    pair_conflicts.append([row['component_id'], other['component_id']])
        hard_passed = bool(embedded and metadata_identity and components_once and not pair_conflicts and not reading_failures and
            all(row['passed'] for row in charts) and all(
                row['wording_display_strings_exact'] and row['glyph_reference_sequence_and_path_shapes_exact'] and
                row['informative_images_preserved'] and row['text_bounds_inside_observed_surface'] for row in components))
        text_passed = all(row['text_contrast']['passed'] for row in components)
        quantitative_passed = all(mark['contrast']['passed'] and mark.get('bounds_inside_observed_surface', True)
                                  for row in components for mark in row['quantitative_contrast'])
        eligible_failed_text = all(row['text_contrast'].get('pixels', 0) > 0 for row in components if not row['text_contrast']['passed'])
        passed = hard_passed and text_passed and quantitative_passed
        report = dict(status='passed' if passed else 'failed', passed=passed, model=model, canvas=[width, height],
            source_svg_sha256=digest(source_path.read_bytes()), final_svg_sha256=digest(svg_path.read_bytes()),
            final_png_sha256=digest((fit / 'final_infographic.png').read_bytes()), artwork_sha256=digest(artwork.read_bytes()),
            embedded_artwork_bytes_unchanged=embedded, complete_source_metadata_unchanged=metadata_identity,
            all_components_present_once=components_once, overlap_pairs=pair_conflicts,
            reading_order_violations=reading_failures,
            png_from_exact_chromium_svg_export=True,
            retryable_ink_only=bool(hard_passed and quantitative_passed and not text_passed and eligible_failed_text),
            canonical_records=sum(len(row.get('table', {}).get('rows', [])) for row in (packet or {}).get('manifest', {}).get('content', []) if row.get('kind') == 'chart'),
            quantitative_geometry=charts, components=components, same_renderer_alpha_receipt=masks['receipt'],
            measurement='Actual exported Chromium PNG vs original artwork at alpha positions from the same Chromium blend/opacity/clip machinery.',
            remote_calls=0, human_aesthetic_approval_claimed=False)
    except Exception as error:
        report = dict(status='failed', passed=False, error_class=type(error).__name__, error=safe_message(error),
                      source_svg=str(source_path), fit_dir=str(fit), remote_calls=0, partial_success_not_claimed=True,
                      retryable_ink_only=False)
    save_report(report_path, report)
    return report


def _rgb(value):
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', value or ''):
        raise ValueError('Native ink synchronization requires an explicit six-digit RGB seed.')
    return np.asarray([int(value[i:i + 2], 16) for i in (1, 3, 5)])


def _blend_mode(component, row):
    declared = row.get('ink_blend_mode', row.get('blend_mode'))
    if declared in {'normal', 'multiply'}:
        return declared
    return 'multiply' if re.search(r'mix-blend-mode\s*:\s*multiply', component.get('style', '')) else 'normal'


def _synchronize_quantitative(original, page, plans, back, masks, width, height):
    """Darken certified data and legend pigments without repainting references."""
    packet = _packet(original)
    if packet is None:
        return []
    source_groups, final_groups = _groups(original, source=True), _groups(page)
    changes = []
    for chart in packet.get('manifest', {}).get('content', []):
        if chart.get('kind') != 'chart':
            continue
        identity = chart['id']
        source = _native_group(source_groups[identity], identity)
        component = final_groups[identity]
        native = _native_group(component, identity)
        before, after = bind_quantitative(source, chart), bind_quantitative(native, chart)
        if not before['passed'] or not after['passed'] or len(before['nodes']) != len(after['nodes']):
            raise ValueError('Native palette synchronization lacks a complete canonical mark binding: ' + identity)
        row = plans[identity]
        mode = _blend_mode(component, row)
        color_map, used = {}, set()
        for original_color in sorted(_paint_colors(before['nodes'])):
            paired = [(a, b) for a, b in zip(before['nodes'], after['nodes']) if
                      any(a.get(key, '').lower() == original_color for key in ('fill', 'stroke'))]
            reference = mask_for([b for a, b in paired], page, width, height)
            # Bounds only attribution would also select unrelated pigments in
            # the same chart. A tiny native-ink neighborhood keeps AA samples.
            neighborhood = np.asarray(Image.fromarray(reference).filter(ImageFilter.MaxFilter(5))) > 0
            selected = (masks['bar_alpha'] >= 230) & neighborhood
            if not selected.any():
                raise ValueError('No eligible quantitative samples for ' + identity + '/' + original_color)
            alpha = masks['bar_alpha'][selected, None] / 255.
            background = back[selected]
            luma = e.light(background)
            seed, chosen = _rgb(original_color), None
            for scale in np.linspace(1., 0., 1001):
                color = np.rint(seed * scale).astype(int)
                candidate = '#%02x%02x%02x' % tuple(color)
                if candidate in used:
                    continue
                pigment = background * color / 255. if mode == 'multiply' else color
                printed = background * (1 - alpha) + pigment * alpha
                actual = e.light(printed)
                ratio = (np.maximum(luma, actual) + .05) / (np.minimum(luma, actual) + .05)
                fraction = float(np.mean(ratio >= 3.3))
                if fraction >= .99:
                    chosen = candidate
                    break
            if chosen is None:
                raise ValueError('Certified chart pigment cannot meet contrast while retaining distinct colors: ' + identity)
            color_map[original_color] = chosen
            used.add(chosen)
        for a, b in zip(before['nodes'], after['nodes']):
            for key in ('fill', 'stroke'):
                color = a.get(key, '').lower()
                if color in color_map:
                    b.set(key, color_map[color])
        receipt = dict(color_map=color_map, canonical_binding_method=before['method'],
            target_ratio=3.3, required_exported_ratio=3., required_fraction=.99,
            alpha_threshold=230, injective=True, geometry_changed=False,
            reference_grid_and_frame_paint_changed=False,
            method='Per-chart hue-preserving RGB darkening of proved data and matching legend swatches')
        row['quantitative_palette_sync'] = receipt
        changes.append(dict(component_id=identity, **receipt))
    return changes


def synchronize_ink(source_svg, fit_dir, new_fit_dir, artwork_path, *, target_ratio=6.0):
    """Move the sampled native pigment toward a contrast endpoint, never paint."""
    source_path, fit, target, artwork = map(lambda p: Path(p).resolve(), (source_svg, fit_dir, new_fit_dir, artwork_path))
    if target.exists():
        raise FileExistsError('Ink synchronization requires a fresh fit directory.')
    if not np.isfinite(target_ratio) or target_ratio < 4.5 or target_ratio > 21:
        raise ValueError('The native contrast target must be between 4.5 and 21.')
    original = e.SafeET.fromstring(source_path.read_bytes())
    page = e.SafeET.fromstring((fit / 'final_infographic.svg').read_bytes())
    width, height = _canvas(page)
    if _canvas(original) != (width, height):
        raise ValueError('Ink synchronization cannot change the source canvas.')
    back = np.asarray(Image.open(artwork).convert('RGB'), dtype=float)
    if back.shape[:2] != (height, width):
        raise ValueError('Artwork and native SVG dimensions differ.')
    masks = render_outline_masks(fit / 'final_infographic.svg', fit / 'chromium_alpha')
    plans = read(fit / 'fit_plan.json')
    by_id = {row['component_id']: row for row in plans}
    traces = []
    target.mkdir(parents=True)
    try:
        quantitative_changes = _synchronize_quantitative(original, page, by_id, back, masks, width, height)
        for component in _owner(page):
            identity = component.get('data-component') or component.get('data-binding-id')
            if identity is None:
                continue
            texts = _text_nodes(component)
            if not texts:
                continue
            alpha_mask = isolated_alpha(masks['text_alpha'], mask_for(texts, page, width, height))
            selected = alpha_mask >= 245
            if not selected.any():
                raise ValueError('No eligible rendered native text samples for ' + identity)
            alpha = alpha_mask[selected, None] / 255.
            background = back[selected]
            luma = e.light(background)
            row = by_id[identity]
            seed_hex = row.get('ink') or texts[0].get('fill')
            seed = _rgb(seed_hex)
            mode = _blend_mode(component, row)
            light = mode == 'normal' and float(e.light(seed)) > float(np.median(luma))
            endpoint = np.full(3, 255.) if light else np.zeros(3)
            chosen = None
            for amount in np.linspace(0., 1., 101):
                color = np.rint(seed * (1 - amount) + endpoint * amount).astype(int)
                paint = color if mode == 'normal' else background * color / 255.
                printed = background * (1 - alpha) + paint * alpha
                result_luma = e.light(printed)
                ratios = (np.maximum(luma, result_luma) + .05) / (np.minimum(luma, result_luma) + .05)
                fraction = float(np.mean(ratios >= target_ratio))
                if fraction >= .99:
                    chosen = '#%02X%02X%02X' % tuple(color)
                    break
            if chosen is None:
                raise ValueError('The native contrast endpoint cannot meet the requested target: ' + identity)
            for node in texts:
                node.set('fill', chosen)
                # Inline fill is an explicit native styling authority too.
                if re.search(r'(?:^|;)\s*fill\s*:', node.get('style', '')):
                    node.set('style', re.sub(r'((?:^|;)\s*fill\s*:)\s*[^;]+', r'\1' + chosen, node.get('style')))
            row['ink'] = chosen
            row['text_contrast'] = dict(passed=True, required_ratio=4.5, headroom_target_ratio=target_ratio,
                required_fraction=.99, fraction=fraction, minimum_ratio=float(ratios.min()), alpha_threshold=245,
                blend=mode, measurement='Same Chromium native alpha with locked artwork; exported pixels verified separately.')
            traces.append(dict(component_id=identity, original_ink=seed_hex, synchronized_ink=chosen,
                endpoint='light' if light else 'dark', endpoint_mix=float(amount), blend_mode=mode,
                mathematical_target_ratio=target_ratio))
        svg = target / 'final_infographic.svg'
        svg.write_bytes(e.raw(page))
        browser = render_and_validate(svg, target / 'final_infographic.png', SimpleNamespace(width=width, height=height), plans)
        save_report(target / 'browser_validation.json', browser)
        save_report(target / 'fit_plan.json', plans)
        base = read(fit / 'validation_report.json') if (fit / 'validation_report.json').is_file() else dict(passed=True)
        base.update(passed=bool(base.get('passed') and browser['passed']),
                    status='passed' if base.get('passed') and browser['passed'] else 'failed',
                    native_ink_contrast_sync=dict(source_fit=str(fit), target_ratio=target_ratio, changes=traces,
                        quantitative_palette_changes=quantitative_changes,
                        artwork_changed=False, geometry_changed=False, words_or_values_changed=False,
                        actual_chromium_pixel_validation_required=True))
        save_report(target / 'validation_report.json', base)
        for name in ('fitting_detection_plan.json', 'surface_detection.json', 'global_packing.json', 'source_font_contract.json'):
            if (fit / name).is_file():
                shutil.copyfile(fit / name, target / name)
        return dict(status=base['status'], passed=base['passed'], output=str(target), changes=traces,
                    quantitative_palette_changes=quantitative_changes,
                    target_ratio=target_ratio, geometry_changed=False, artwork_changed=False, remote_calls=0)
    except Exception as error:
        save_report(target / 'validation_report.json', dict(status='failed', passed=False,
            error_class=type(error).__name__, error=safe_message(error), remote_calls=0,
            artwork_changed=False, source_fit_preserved=True))
        raise
