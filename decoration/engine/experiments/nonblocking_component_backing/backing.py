"""Deterministic CPU watercolor-parchment backing, without approval gates.

Only failed component surfaces receive paint.  Shapes are a pixel union of
individual padded boxes and short shared-span bridges, never their enclosing
rectangle.  A noisy distance contour gives a deckled edge; its antialiasing is
three pixels wide, with no Gaussian opacity halo.  Native content is not read
or changed here.  All returned measurements are diagnostics, not export vetoes.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Callable

import cv2
import numpy as np


def _rgb(value):
    if isinstance(value, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        return np.array([int(value[i:i+2], 16) for i in (1, 3, 5)], np.float32)
    return None


def palette_paper(art_direction=None):
    direction = art_direction or {}
    palette = direction.get('palette', direction)
    for key in ('paper_hex', 'card_hex', 'reading_surface_hex'):
        color = _rgb(palette.get(key))
        if color is not None:
            return color, key
    return np.array([246, 239, 224], np.float32), 'generic_warm_paper_fallback'


def _box(value, shape):
    h, w = shape
    x, y, bw, bh = map(float, value)
    x0, y0 = max(0, math.floor(x)), max(0, math.floor(y))
    x1, y1 = min(w, math.ceil(x+bw)), min(h, math.ceil(y+bh))
    return (x0, y0, max(0, x1-x0), max(0, y1-y0))


def _draw_box(mask, box, pad=0):
    x, y, w, h = box
    y0, y1 = max(0, y-pad), min(mask.shape[0], y+h+pad)
    x0, x1 = max(0, x-pad), min(mask.shape[1], x+w+pad)
    if x1 > x0 and y1 > y0:
        mask[y0:y1, x0:x1] = 1


def sample_paper(raw_rgb, art_direction=None, reading_boxes=()):
    """Find same-painting warm low-detail paper and retain only its fine grain."""
    raw = np.asarray(raw_rgb, np.uint8)
    h, w = raw.shape[:2]
    base, palette_key = palette_paper(art_direction)
    tile_size = min(48, h, w)
    if tile_size < 4:
        return base, np.zeros((1, 1, 3), np.float32), dict(
            method='art_direction_palette_fallback', sampled_rgb=base.tolist(),
            palette_key=palette_key, sample_box=None, fine_grain_rms=0.)
    rgb = raw.astype(np.float32)
    luminance = cv2.cvtColor(rgb/255., cv2.COLOR_RGB2GRAY)
    # Smoothing is used only for sample ranking, never as an opacity mask.
    smooth = cv2.GaussianBlur(luminance, (0, 0), 1.25)
    candidates, seen = [], set()
    regions = [(_box(box, (h, w)), 'reading_zone') for box in reading_boxes]
    regions.append(((0, 0, w, h), 'page'))
    for (x, y, bw, bh), origin in regions:
        if min(bw, bh) < tile_size:
            continue
        step = max(16, tile_size)
        xs = sorted(set(range(x, x+bw-tile_size+1, step)) | {x+bw-tile_size})
        ys = sorted(set(range(y, y+bh-tile_size+1, step)) | {y+bh-tile_size})
        for top in ys:
            for left in xs:
                if (left, top) in seen:
                    continue
                seen.add((left, top))
                tile = rgb[top:top+tile_size, left:left+tile_size]
                median = np.median(tile.reshape(-1, 3), axis=0)
                light = smooth[top:top+tile_size, left:left+tile_size]
                variance = float(np.var(light))
                spread = float(np.percentile(light, 95)-np.percentile(light, 5))
                distance = float(np.linalg.norm(median-base))
                warm = median[0] >= median[2]-3 and median[1] >= median[2]-8
                if (float(np.median(light)) >= .73 and variance <= .0005
                        and spread <= .07 and distance <= 75 and warm):
                    # Variance leads; color distance resolves equally quiet sky
                    # versus paper. No canvas- or topic-specific coordinates.
                    score = variance*800 + spread*.2 + distance/1000
                    candidates.append((score, top, left, origin, median, variance, spread))
    if candidates:
        _, top, left, origin, base, variance, spread = min(candidates, key=lambda x: x[:3])
        tile = rgb[top:top+tile_size, left:left+tile_size]
        grain = tile-cv2.GaussianBlur(tile, (0, 0), 1.05)
        grain -= grain.mean(axis=(0, 1), keepdims=True)
        grain = np.clip(grain, -3., 3.)
        audit = dict(method='same_painting_low_variance_warm_paper', sample_box=[left, top, tile_size, tile_size],
            sample_origin=origin, sampled_rgb=np.rint(base).astype(int).tolist(), palette_key=palette_key,
            smoothed_luminance_variance=variance, luminance_p95_p05=spread,
            fine_grain_rms=float(np.sqrt(np.mean(grain**2))), candidate_patches=len(candidates))
        return base, grain, audit
    return base, np.zeros((tile_size, tile_size, 3), np.float32), dict(
        method='art_direction_palette_fallback', sampled_rgb=np.rint(base).astype(int).tolist(),
        palette_key=palette_key, sample_box=None, fine_grain_rms=0., candidate_patches=0,
        fallback_reason='No same-painting patch met warm-paper and low-variance sampling criteria.')


def _noise(shape, seed):
    """Smooth multi-octave deterministic noise in the original pixel units."""
    h, w = shape
    rng = np.random.default_rng(seed)
    field = np.zeros(shape, np.float32)
    for spacing, weight in ((115, 2.8), (43, 2.3), (17, 1.65), (7, .65)):
        coarse = rng.normal(0, 1, (max(2, math.ceil(h/spacing)+1), max(2, math.ceil(w/spacing)+1))).astype(np.float32)
        layer = cv2.resize(coarse, (w, h), interpolation=cv2.INTER_CUBIC)
        layer = (layer-float(layer.mean()))/max(float(layer.std()), .01)
        field += layer*weight
    # Outward displacement keeps the padded inner core solid and bridges intact.
    # A bounded macro wash plus the finest octave avoids long clipped plateaus
    # that would otherwise turn a locally dark noise excursion into a ruler edge.
    return np.clip(4.5+2.*np.tanh(field/5.)+1.2*layer, .1, 10.)


def _support(shape, rows, gap=45, padding=18):
    support = np.zeros(shape, np.uint8)
    boxes = [_box(row['box'], shape) for row in rows]
    bridges = []
    for box in boxes:
        _draw_box(support, box, padding)
    for i, a in enumerate(boxes):
        ax, ay, aw, ah = a
        for j in range(i+1, len(boxes)):
            bx, by, bw, bh = boxes[j]
            overlap_x = min(ax+aw, bx+bw)-max(ax, bx)
            overlap_y = min(ay+ah, by+bh)-max(ay, by)
            vertical_gap = max(ay, by)-min(ay+ah, by+bh)
            horizontal_gap = max(ax, bx)-min(ax+aw, bx+bw)
            corridor = None
            if overlap_x > 0 and 0 <= vertical_gap < gap:
                corridor = [max(ax, bx), min(ay+ah, by+bh), overlap_x, vertical_gap]
            elif overlap_y > 0 and 0 <= horizontal_gap < gap:
                corridor = [min(ax+aw, bx+bw), max(ay, by), horizontal_gap, overlap_y]
            if corridor is not None:
                _draw_box(support, corridor, padding)
                bridges.append(dict(components=[rows[i]['component_id'], rows[j]['component_id']],
                                    corridor_box=corridor, gap_pixels=max(vertical_gap, horizontal_gap, 0)))
    return support, bridges


def _result(value):
    if isinstance(value, (bool, np.bool_)):
        return dict(passed=bool(value))
    if isinstance(value, dict):
        result = dict(value)
        if isinstance(result.get('passed'), (bool, np.bool_)):
            result['passed'] = bool(result['passed'])
        return result
    return dict(passed=False, diagnostic_error='Callback did not return a metric dictionary.')


def render_backings(raw_rgb, components, *, art_direction=None, seed=0,
                    protected_mask=None, opacity_evaluator: Callable | None=None):
    """Return adapted RGB art plus exact opacity and passive diagnostic records.

    ``opacity_evaluator(component_row, candidate_rgb)`` supplies the native
    glyph/mark measurement. A failed or unavailable check never stops rendering;
    the cap is used and its failing result remains in the diagnostics.
    """
    raw = np.asarray(raw_rgb, np.uint8)
    if raw.ndim != 3 or raw.shape[2] != 3:
        raise ValueError('raw_rgb must be an H x W x 3 RGB array.')
    shape = raw.shape[:2]
    rows = [dict(row) for row in components]
    protected = np.zeros(shape, np.uint8)
    if protected_mask is not None:
        protected |= (np.asarray(protected_mask) > 0).astype(np.uint8)
    failing = []
    for row in rows:
        row['box'] = list(_box(row['box'], shape))
        if not row.get('needs_backing') or row.get('hero_dark'):
            _draw_box(protected, row['box'])
        else:
            failing.append(row)
    alpha = np.zeros(shape, np.float32)
    if not failing:
        return dict(artwork=raw.copy(), alpha=alpha, islands=[], components=[dict(row,
            backing_applied=False, fill_opacity=0., reason='dark_accent_preserved' if row.get('hero_dark') else 'raw_readable') for row in rows],
            paper_sample=dict(method='not_needed'), diagnostics=dict(mode='raw_clean', canvas_backed_fraction=0.,
            backed_pixel_count=0, changed_pixel_count=0, changed_protected_pixels=0, api_calls=0))
    base, grain, sampling = sample_paper(raw, art_direction, [r['box'] for r in rows if not r.get('needs_backing')])
    support, bridges = _support(shape, failing)
    # Signed-distance contour, displaced in pixel units; no blur of the mask.
    inside = cv2.distanceTransform(support, cv2.DIST_L2, 5)
    outside = cv2.distanceTransform(1-support, cv2.DIST_L2, 5)
    try:
        stable_seed = int(seed)
    except (TypeError, ValueError):
        stable_seed = int(hashlib.sha256(str(seed).encode()).hexdigest()[:16], 16)
    signed = inside-outside+_noise(shape, stable_seed)
    transition = np.clip((signed+1.5)/3., 0., 1.)
    contour = transition*transition*(3.-2.*transition)
    contour[protected > 0] = 0.
    count, labels = cv2.connectedComponents((contour > 0).astype(np.uint8), connectivity=8)
    for label in range(1, count):
        region = labels == label
        if not np.any(support[region]):
            contour[region] = 0.
    count, labels = cv2.connectedComponents((contour > 0).astype(np.uint8), connectivity=8)
    rng = np.random.default_rng(stable_seed)
    tiled = np.tile(grain, (math.ceil(shape[0]/grain.shape[0]), math.ceil(shape[1]/grain.shape[1]), 1))[:shape[0], :shape[1]]
    paper = np.clip(base[None, None, :]+tiled+rng.normal(0, .16, (*shape, 1)), 0, 255).astype(np.float32)
    # Pooling lies just inside the deckled perimeter and never under its core.
    edge_depth = cv2.distanceTransform((contour >= .5).astype(np.uint8), cv2.DIST_L2, 5)
    pooling = np.clip(1.-edge_depth/3.5, 0, 1)*.20
    pooling[contour < .5] = 0.
    warmer = base*np.array([.94, .925, .90], np.float32)
    paper = paper*(1.-pooling[..., None])+warmer[None, None, :]*pooling[..., None]
    adapted = raw.copy()
    islands, component_metrics = [], {}
    for label in range(1, count):
        region = labels == label
        ys, xs = np.where(region)
        if len(xs) == 0:
            continue
        y0, y1, x0, x1 = ys.min(), ys.max()+1, xs.min(), xs.max()+1
        associated = []
        for row in failing:
            x, y, w, h = row['box']
            if region[y:y+h, x:x+w].any():
                associated.append(row)
        if not associated:
            continue
        local_shape = contour[y0:y1, x0:x1]*(region[y0:y1, x0:x1])
        evaluations, chosen, final_metrics = [], .96, {}
        choices = [round(.82+.01*i, 2) for i in range(15)]
        if opacity_evaluator is None:
            choices = [float(np.clip(max(r.get('opacity', .96) for r in associated), .82, .96))]
        for opacity in choices:
            a = local_shape*opacity
            candidate = adapted.copy()
            candidate[y0:y1, x0:x1] = np.rint(adapted[y0:y1, x0:x1].astype(np.float32)*(1-a[..., None])+paper[y0:y1, x0:x1]*a[..., None]).astype(np.uint8)
            metrics = {}
            for row in associated:
                try:
                    metrics[row['component_id']] = _result(opacity_evaluator(row, candidate)) if opacity_evaluator else dict(passed=None, diagnostic='No native contrast callback; requested opacity or cap used.')
                except Exception as error:
                    metrics[row['component_id']] = dict(passed=False, diagnostic_error=type(error).__name__+': '+str(error))
            evaluations.append(dict(opacity=opacity, components=metrics))
            chosen, final_metrics = opacity, metrics
            if opacity_evaluator is None or all(m.get('passed') is True for m in metrics.values()):
                break
        a = local_shape*chosen
        adapted[y0:y1, x0:x1] = np.rint(adapted[y0:y1, x0:x1].astype(np.float32)*(1-a[..., None])+paper[y0:y1, x0:x1]*a[..., None]).astype(np.uint8)
        alpha[y0:y1, x0:x1] = np.maximum(alpha[y0:y1, x0:x1], a)
        component_metrics.update({key:dict(fill_opacity=chosen, contrast=value) for key, value in final_metrics.items()})
        islands.append(dict(island_id=len(islands)+1, component_ids=[r['component_id'] for r in associated],
            box=[int(x0), int(y0), int(x1-x0), int(y1-y0)], fill_opacity=float(chosen),
            covered_pixels=int(region.sum()), opacity_search=evaluations,
            contrast_passed=all(m.get('passed') is True for m in final_metrics.values()) if opacity_evaluator else None))
    changed = np.any(adapted != raw, axis=2)
    component_rows = []
    for row in rows:
        metric = component_metrics.get(row['component_id'], {})
        component_rows.append(dict(row, backing_applied=bool(metric), fill_opacity=metric.get('fill_opacity', 0.),
            backing_contrast=metric.get('contrast'),
            reason='dark_accent_preserved' if row.get('hero_dark') else ('adaptive_backing' if metric else 'raw_readable')))
    return dict(artwork=adapted, alpha=alpha, islands=islands, components=component_rows,
        paper_sample=sampling, diagnostics=dict(mode='adaptive_backing', canvas_backed_fraction=float(np.mean(alpha > 0)),
        backed_pixel_count=int(np.count_nonzero(alpha)), changed_pixel_count=int(changed.sum()),
        changed_protected_pixels=int(np.count_nonzero(changed & (protected > 0))),
        changed_outside_alpha_pixels=int(np.count_nonzero(changed & (alpha == 0))),
        island_count=len(islands), bridges=bridges, seed_padding=18, contour_displacement_range_pixels=[.1, 10.],
        edge_antialias_width_pixels=3., pigment_pooling_width_pixels=3.5, maximum_pooling_alpha=.20,
        opacity_search_range=[.82, .96], opacity_search_step=.01, broad_blurred_halo=False,
        source_content_modified=False, api_calls=0))
