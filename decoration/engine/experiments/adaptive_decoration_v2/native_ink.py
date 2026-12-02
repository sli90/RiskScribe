"""Native pigment synchronization with additional quantitative contrast headroom.

This isolated adapter copies only the original synchronizers. Canonical binding,
geometry checks, injective hue-preserving darkening, and export validation remain
the unchanged automatic_decoration.validation implementation. A successful sync
is never an independent validation pass; callers MUST run validation.validate_fit.
"""
from pathlib import Path
import re
import shutil
import sys
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageFilter

_ORIGINAL = Path(__file__).resolve().parent.parent / "automatic_decoration"
if str(_ORIGINAL) not in sys.path:
    sys.path.insert(0, str(_ORIGINAL))
import validation as independent_validation
if Path(independent_validation.__file__).resolve() != (_ORIGINAL / "validation.py").resolve():
    raise ImportError("Native ink synchronization requires the unchanged original validator.")

from validation import (
    e, _packet, _groups, _native_group, bind_quantitative, _paint_colors,
    mask_for, _blend_mode, _rgb, _canvas, render_outline_masks, read, _owner,
    _text_nodes, isolated_alpha, render_and_validate, save_report, safe_message,
)

QUANTITATIVE_HEADROOM_RATIO = 4.5


def _check_quantitative_target(value):
    if not np.isfinite(value) or value < QUANTITATIVE_HEADROOM_RATIO or value > 21:
        raise ValueError("Quantitative headroom must be between 4.5 and 21; independent export contrast remains 3:1.")


def _synchronize_quantitative(original, page, plans, back, masks, width, height, *, target_ratio=4.5):
    """Darken certified data and legend pigments without repainting references."""
    _check_quantitative_target(target_ratio)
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
                fraction = float(np.mean(ratio >= target_ratio))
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
            target_ratio=target_ratio, required_exported_ratio=3., required_fraction=.99,
            alpha_threshold=230, injective=True, geometry_changed=False,
            reference_grid_and_frame_paint_changed=False,
            method='Per-chart hue-preserving RGB darkening of proved data and matching legend swatches')
        row['quantitative_palette_sync'] = receipt
        changes.append(dict(component_id=identity, **receipt))
    return changes


def synchronize_ink(source_svg, fit_dir, new_fit_dir, artwork_path, *, target_ratio=6.0, quantitative_target_ratio=4.5):
    """Move the sampled native pigment toward a contrast endpoint, never paint."""
    source_path, fit, target, artwork = map(lambda p: Path(p).resolve(), (source_svg, fit_dir, new_fit_dir, artwork_path))
    if target.exists():
        raise FileExistsError('Ink synchronization requires a fresh fit directory.')
    if not np.isfinite(target_ratio) or target_ratio < 4.5 or target_ratio > 21:
        raise ValueError('The native contrast target must be between 4.5 and 21.')
    _check_quantitative_target(quantitative_target_ratio)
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
        quantitative_changes = _synchronize_quantitative(original, page, by_id, back, masks, width, height, target_ratio=quantitative_target_ratio)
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
                        quantitative_palette_changes=quantitative_changes, quantitative_target_ratio=quantitative_target_ratio,
                        artwork_changed=False, geometry_changed=False, words_or_values_changed=False,
                        actual_chromium_pixel_validation_required=True))
        save_report(target / 'validation_report.json', base)
        for name in ('fitting_detection_plan.json', 'surface_detection.json', 'global_packing.json', 'source_font_contract.json'):
            if (fit / name).is_file():
                shutil.copyfile(fit / name, target / name)
        return dict(status=base['status'], passed=base['passed'], output=str(target), changes=traces,
                    quantitative_palette_changes=quantitative_changes,
                    target_ratio=target_ratio, quantitative_target_ratio=quantitative_target_ratio, geometry_changed=False, artwork_changed=False, remote_calls=0)
    except Exception as error:
        save_report(target / 'validation_report.json', dict(status='failed', passed=False,
            error_class=type(error).__name__, error=safe_message(error), remote_calls=0,
            artwork_changed=False, source_fit_preserved=True))
        raise

