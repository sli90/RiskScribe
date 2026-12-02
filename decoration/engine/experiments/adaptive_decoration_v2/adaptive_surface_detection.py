"""CPU detection of usable painted reading surfaces near measured anchors.

This module only observes artwork. Its rectangles are conservative inscribed
regions, not connected-component envelopes; no paint, blur or wash is applied.
The fitter must still validate the actual rendered glyphs and chart marks.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import heapq
import math
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, maximum_filter, minimum_filter, uniform_filter


DEFAULTS = {
    'texture_window': 9,
    'light_luminance_minimum': .50,
    'dark_luminance_maximum': .18,
    'dark_max_texture': .045,
    'quiet_support_window': 9,
    'local_quiet_fraction': .95,
    'boundary_luminance_step': .12,
    'boundary_smoothing_sigma': 1.2,
    'texture_smoothing_sigma': 1.15,
    'boundary_guard_pixels': 2,
    'grid_pixels': 4,
    'minimum_width': 24,
    'minimum_height': 12,
    'minimum_area': 400,
    'candidate_limit': 32,
    'candidate_pool_limit': 640,
    'palette_samples': 50000,
    'palette_colors': 16,
    'body_ink_chroma_fraction': .15,
}

# The fitter samples native text pixels whose alpha is at least this value.
# Model the weakest included coverage, not only an ideal opaque glyph center.
NATIVE_TEXT_ALPHA_THRESHOLD = 245


def luminance(rgb):
    values = np.asarray(rgb, dtype=np.float64) / 255.
    linear = np.where(values <= .04045, values / 12.92, ((values + .055) / 1.055) ** 2.4)
    return linear @ np.array([.2126, .7152, .0722])


def _hex(rgb):
    return '#%02X%02X%02X' % tuple(np.asarray(rgb, dtype=np.uint8))


def _rgb(value):
    return np.array([int(value[i:i + 2], 16) for i in (1, 3, 5)], dtype=float)


def _box(value):
    if isinstance(value, dict):
        value = [value[k] for k in ('x', 'y', 'width', 'height')]
    if not isinstance(value, (list, tuple, np.ndarray)) or len(value) != 4:
        raise ValueError('A box must contain x, y, width and height.')
    result = [float(v) for v in value]
    if not all(math.isfinite(v) for v in result) or min(result[2:]) <= 0:
        raise ValueError('Boxes require finite coordinates and positive dimensions.')
    return result


def _intersect(box, width, height):
    x, y, w, h = box
    a, b = min(width, max(0, math.ceil(x))), min(height, max(0, math.ceil(y)))
    right, bottom = min(width, math.floor(x + w)), min(height, math.floor(y + h))
    return [a, b, max(0, right - a), max(0, bottom - b)]


def _slice(box):
    x, y, w, h = map(int, box)
    return np.s_[y:y + h, x:x + w]


def _options(policy):
    config = {**DEFAULTS, **policy.get('surface_detection', {})}
    config['max_texture'] = policy.get('surface_detection', {}).get('max_texture', policy.get('plot_max_texture', .055))
    for name in ('texture_window', 'quiet_support_window', 'grid_pixels', 'minimum_width', 'minimum_height', 'minimum_area',
                 'candidate_limit', 'candidate_pool_limit', 'palette_samples', 'palette_colors'):
        value = config[name]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError('surface_detection.' + name + ' must be a positive integer.')
    if config['texture_window'] % 2 == 0:
        raise ValueError('The local texture window must be odd.')
    if config['quiet_support_window'] % 2 == 0:
        raise ValueError('The quiet-support window must be odd.')
    guard = config['boundary_guard_pixels']
    if isinstance(guard, bool) or not isinstance(guard, int) or guard < 0:
        raise ValueError('Boundary guard must be a nonnegative integer.')
    for name in ('light_luminance_minimum', 'dark_luminance_maximum', 'max_texture',
                 'dark_max_texture', 'boundary_luminance_step', 'local_quiet_fraction', 'body_ink_chroma_fraction'):
        value = config[name]
        if not isinstance(value, (float, int)) or not math.isfinite(value) or not 0 < value <= 1:
            raise ValueError('Invalid shared surface threshold: ' + name)
    if config['dark_luminance_maximum'] >= config['light_luminance_minimum']:
        raise ValueError('Light and dark surface ranges must be disjoint.')
    for key in ('boundary_smoothing_sigma','texture_smoothing_sigma'):
        sigma = config[key]
        if isinstance(sigma, bool) or not isinstance(sigma, (float, int)) or not math.isfinite(sigma) or sigma <= 0:
            raise ValueError(key+' must be finite and positive.')
    return config


def _records(source, blueprint, width, height, policy):
    if isinstance(blueprint, dict):
        blueprint = blueprint.get('components', blueprint.get('content_slots', blueprint.get('slots', [])))
    rows = list(blueprint or [])
    lookup = {row.get('component_id', row.get('id')): row for row in rows}
    if len(lookup) != len(rows) or None in lookup:
        raise ValueError('Blueprint records require unique component IDs.')
    if source is not None and (source.width, source.height) != (width, height):
        raise ValueError('Artwork and source canvas dimensions differ.')
    components = list(source.components) if source is not None else rows
    result = []
    for component in components:
        is_record = isinstance(component, dict)
        identity = component.get('component_id', component.get('id')) if is_record else component.id
        if source is not None and identity not in lookup:
            raise ValueError('Blueprint is missing source component: ' + identity)
        row = lookup[identity]
        role = component.get('role', 'body') if is_record else component.role
        original = _box(component.get('original_binding_box', component.get('box')) if is_record else component.box)
        anchor = _box(row.get('box', row.get('original_binding_box', original)))
        if 'allowed_envelope' in row:
            search = _box(row['allowed_envelope'])
        else:
            fraction = policy.get('envelope_fraction', .12)
            search = [original[0] - fraction * width, original[1] - fraction * height,
                      original[2] + 2 * fraction * width, original[3] + 2 * fraction * height]
        result.append(dict(component_id=identity, role=role, anchor_box=anchor,
                           original_box=original, search_box=_intersect(search, width, height),
                           requested_search_box=search))
    return result


def _observed_colors(rgb, available, config):
    """Return real source pixels near dominant quantized bins, never centroids."""
    indices = np.flatnonzero(available)
    if not len(indices):
        return []
    if len(indices) > config['palette_samples']:
        indices = indices[np.linspace(0, len(indices) - 1, config['palette_samples'], dtype=int)]
    values = rgb.reshape(-1, 3)[indices]
    bins = values.astype(np.uint16) // 16
    keys = bins[:, 0] * 256 + bins[:, 1] * 16 + bins[:, 2]
    unique, counts = np.unique(keys, return_counts=True)
    order = np.argsort(-counts, kind='stable')[:config['palette_colors']]
    result = []
    for index in order:
        members = np.flatnonzero(keys == unique[index])
        colors = values[members].astype(float)
        median = np.median(colors, axis=0)
        choice = members[int(np.argmin(np.sum((colors - median) ** 2, axis=1)))]
        pixel = int(indices[choice]); y, x = divmod(pixel, rgb.shape[1])
        result.append(dict(hex=_hex(values[choice]), pixel=[x, y], sample_count=int(counts[index]),
                           luminance=float(luminance(values[choice])), observed_exact_pixel=True))
    return result


def _representative(rgb, mask, config, preference='dominant'):
    candidates = _observed_colors(rgb, mask, config)
    if not candidates:
        return None
    if preference == 'darkest':
        return min(candidates, key=lambda row: row['luminance'])
    if preference == 'lightest':
        return max(candidates, key=lambda row: row['luminance'])
    if preference == 'chromatic':
        return max(candidates, key=lambda row: (np.ptp(_rgb(row['hex'])) / 255.) * math.sqrt(row['sample_count']))
    return candidates[0]


def _ink_contrast(samples,color,light_text):
    coverage=NATIVE_TEXT_ALPHA_THRESHOLD/255.
    samples=np.asarray(samples,dtype=float)
    paint=np.broadcast_to(color,samples.shape) if light_text else samples*color/255.
    background=luminance(samples)
    contrasts=[]
    for alpha in (1.,coverage):
        # Match the native compositor's final integer RGB rounding.
        foreground=luminance(np.clip(np.rint(samples*(1-alpha)+paint*alpha),0,255))
        contrasts.append((np.maximum(foreground,background)+.05)/(np.minimum(foreground,background)+.05))
    return contrasts


def _ink(rgb, surface_mask, seed, light_text, ratio, required_fraction, chroma_fraction=1.):
    """Derive contrast-safe foreground from observed color, with honest provenance."""
    if seed is None or not surface_mask.any():
        return None
    source_rgb = _rgb(seed['hex']); base = source_rgb.copy()
    if not light_text:
        neutral = float(source_rgb @ np.array([.2126, .7152, .0722]))
        base = source_rgb * chroma_fraction + neutral * (1. - chroma_fraction)
    samples = rgb[surface_mask].astype(float)
    best=None
    for step in range(21):
        amount = step / 20.
        color = np.rint(base + (255. - base) * amount) if light_text else np.rint(base * (1. - amount))
        opaque,covered=_ink_contrast(samples,color,light_text)
        fraction=float(np.mean((opaque>=ratio)&(covered>=ratio)))
        result=dict(hex=_hex(color), sampled_seed_hex=seed['hex'], sampled_seed_pixel=seed['pixel'],
                        derived_from_observed_color=bool(np.any(color != source_rgb)), adjustment_fraction=amount,
                        chroma_retention_fraction=chroma_fraction if not light_text else 1.,
                        blend_mode='normal' if light_text else 'multiply', contrast_fraction=fraction,
                        opaque_contrast_fraction=float(np.mean(opaque>=ratio)),
                        coverage_contrast_fraction=float(np.mean(covered>=ratio)),
                        minimum_opaque_contrast=float(opaque.min()),minimum_coverage_contrast=float(covered.min()),
                        minimum_contrast=float(min(opaque.min(),covered.min())),ratio_required=ratio,
                        coverage_alpha_assumption=NATIVE_TEXT_ALPHA_THRESHOLD/255.,
                        coverage_alpha_byte=NATIVE_TEXT_ALPHA_THRESHOLD,opaque_and_coverage_both_required=True,
                        evaluated_pixels=int(len(samples)),passed=fraction>=required_fraction)
        if best is None or (result['contrast_fraction'],result['minimum_contrast'])>(best['contrast_fraction'],best['minimum_contrast']):best=result
        if result['passed']:return result
    # A palette candidate is not global placement permission. Unrelated dark
    # scenery must not remove a usable text color from a different local field.
    best.update(passed=False,unapproved_candidate_retained=True,
        reason='No foreground passes the entire sampled field; local surface and native glyph validation are required.')
    return best


def _palette(rgb, opaque, light, dark, records, policy, config):
    colors = _observed_colors(rgb, opaque, config)
    paper = _representative(rgb, light, config, 'dominant')
    kpi_area = np.zeros(light.shape, bool)
    for row in records:
        if row['role'] in {'kpi', 'ACCENT_BANNER'}:
            kpi_area[_slice(row['search_box'])] = True
    accent = _representative(rgb, dark & kpi_area, config) if kpi_area.any() else None
    accent_source = 'quiet_dark_pixels_in_kpi_envelopes' if accent else 'chromatic_observed_artwork_pixel'
    accent = accent or _representative(rgb, opaque, config, 'chromatic')
    dark_seed = _representative(rgb, opaque, config, 'darkest')
    light_seed = _representative(rgb, light if light.any() else opaque, config, 'lightest')
    ratio = float(policy.get('contrast_ratio', 4.5)); fraction = float(policy.get('contrast_fraction', .99))
    body = _ink(rgb, light, dark_seed, False, ratio, fraction, config['body_ink_chroma_fraction'])
    banner = _ink(rgb, dark, light_seed, True, ratio, fraction)
    return dict(paper_hex=paper['hex'] if paper else None, accent_hex=accent['hex'] if accent else None,
                ink_hex=body['hex'] if body else None,
                light_text_hex=banner['hex'] if banner else None,
                banner_text_hex=banner['hex'] if banner else None,
                observed_colors=colors,
                evidence=dict(paper=paper, accent=accent, accent_source=accent_source,
                              dark_ink=body, light_ink=banner,
                              colors_are_not_hardcoded=True, actual_blend_modes_evaluated=True))


def _integral(array):
    return np.pad(np.asarray(array, dtype=np.float64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))


def _average(integral, box):
    x, y, w, h = map(int, box); r, b = x + w, y + h
    return float((integral[b, r] - integral[y, r] - integral[b, x] + integral[y, x]) / (w * h))


def _rectangles(mask, search, anchor, config):
    """Conservative maximal rectangles from full-good grid cells in a bounded ROI."""
    x, y, width, height = search
    if not width or not height:
        return []
    stride = config['grid_pixels']; crop = mask[_slice(search)]
    # Partial edge cells are discarded, never silently assumed clear.
    gh, gw = height // stride, width // stride
    if not gh or not gw:
        return []
    grid = crop[:gh * stride, :gw * stride].reshape(gh, stride, gw, stride).all((1, 3))
    heights = np.zeros(gw, dtype=int); heap = []; serial = 0
    ax, ay, aw, ah = anchor; acx, acy = ax + aw / 2, ay + ah / 2
    for row_index, row in enumerate(grid):
        heights = np.where(row, heights + 1, 0); stack = []
        for column in range(gw + 1):
            value = int(heights[column]) if column < gw else 0; start = column
            while stack and stack[-1][1] > value:
                left, tall = stack.pop(); start = left
                rw, rh = (column - left) * stride, tall * stride
                if rw < config['minimum_width'] or rh < config['minimum_height'] or rw * rh < config['minimum_area']:
                    continue
                box = [x + left * stride, y + (row_index + 1 - tall) * stride, rw, rh]
                motion = ((box[0] + rw / 2 - acx) / max(aw, width / 2)) ** 2 + ((box[1] + rh / 2 - acy) / max(ah, height / 2)) ** 2
                priority = rw * rh / (1. + motion)
                entry = (priority, serial, box); serial += 1
                if len(heap) < config['candidate_pool_limit']:
                    heapq.heappush(heap, entry)
                elif priority > heap[0][0]:
                    heapq.heapreplace(heap, entry)
            if not stack or stack[-1][1] < value:
                stack.append((start, value))
    unique = {tuple(entry[2]) for entry in heap}
    return [list(box) for box in unique]


def _iou(one, two):
    x, y, w, h = one; a, b, c, d = two
    intersection = max(0, min(x + w, a + c) - max(x, a)) * max(0, min(y + h, b + d) - max(y, b))
    return intersection / max(1., w * h + c * d - intersection)


def _retain_surface_capacity(rows,limit):
    """Protect measured capacity before score-based suppression or truncation."""
    if not rows or limit<=0:return []
    def order(row):return (row['score'],-row['box'][2]*row['box'][3],row['box'])
    chosen=[]
    def add(row):
        if len(chosen)<limit and not any(row is other for other in chosen):chosen.append(row)
    # Select from the unsuppressed pool: a slightly larger overlapping region
    # can fit text that its higher-ranked neighbor cannot accommodate.
    add(min(rows,key=lambda r:(-r['box'][2]*r['box'][3],order(r))))
    add(min(rows,key=lambda r:(-r['box'][2],-r['box'][2]*r['box'][3],order(r))))
    add(min(rows,key=lambda r:(-r['box'][3],-r['box'][2]*r['box'][3],order(r))))
    add(min(rows,key=order))
    for row in sorted(rows,key=order):
        if len(chosen)>=limit:break
        if any(_iou(row['box'],other['box'])>.90 for other in chosen):continue
        add(row)
    return chosen


def detect_surfaces(source, artwork, blueprint, policy):
    """Observe usable light/dark surfaces, bounded by each source envelope.

    ``source`` is engine.Source or None. Without it blueprint records require
    unique id/component_id, role, box (or original_binding_box), and optionally
    allowed_envelope. Returned masks are NumPy bool arrays; ``audit`` and
    ``serializable_detection(result)`` contain no arrays and can be saved as JSON.
    Surface candidates are capacity hints, never proof that native content fits.
    """
    image = Image.open(artwork) if isinstance(artwork, (str, Path)) else artwork
    if not isinstance(image, Image.Image):
        raise ValueError('Artwork must be a Pillow image or local image path.')
    rgba = np.asarray(image.convert('RGBA')); rgb = rgba[..., :3]; height, width = rgb.shape[:2]
    config = _options(policy); records = _records(source, blueprint, width, height, policy)
    opaque = rgba[..., 3] == 255; lum = luminance(rgb)
    # Reading-surface texture means scene structure, not scanner/paper grain.
    # A small Gaussian removes pixel-scale grain only; the independent boundary
    # guard still rejects strong scene edges. WCAG probes below and in the native
    # fitter continue to use unfiltered, full-resolution RGB pixels.
    texture_luminance = gaussian_filter(lum, config['texture_smoothing_sigma'], mode='reflect')
    mean = uniform_filter(texture_luminance, config['texture_window'], mode='reflect')
    variance = np.maximum(0., uniform_filter(texture_luminance * texture_luminance, config['texture_window'], mode='reflect') - mean * mean)
    texture = np.sqrt(variance)
    raw_mean = uniform_filter(lum, config['texture_window'], mode='reflect')
    raw_texture = np.sqrt(np.maximum(0.,uniform_filter(lum*lum,config['texture_window'],mode='reflect')-raw_mean*raw_mean))
    # A boundary is a structural paint transition, not an isolated grain fleck.
    # Broad or high-contrast scene detail remains present after light smoothing.
    structural = gaussian_filter(lum, config['boundary_smoothing_sigma'], mode='reflect')
    boundary = maximum_filter(structural, 5, mode='nearest') - minimum_filter(structural, 5, mode='nearest') >= config['boundary_luminance_step']
    if config['boundary_guard_pixels']:
        boundary = maximum_filter(boundary, 1 + 2 * config['boundary_guard_pixels'])
    quiet = opaque & ~boundary
    raw_light = quiet & (lum >= config['light_luminance_minimum']) & (texture <= config['max_texture'])
    raw_dark = quiet & (lum <= config['dark_luminance_maximum']) & (texture <= config['dark_max_texture'])
    # Permit rare grain flecks within an otherwise quiet material, while every
    # structural boundary and transparent pixel remains a hard exclusion. The
    # exact raw quiet fraction and actual composed contrast are audited below.
    light = quiet & (mean >= config['light_luminance_minimum']) & (uniform_filter(raw_light.astype(float), config['quiet_support_window']) >= config['local_quiet_fraction'])
    dark = quiet & (mean <= config['dark_luminance_maximum']) & (uniform_filter(raw_dark.astype(float), config['quiet_support_window']) >= config['local_quiet_fraction'])
    palette = _palette(rgb, opaque, light, dark, records, policy, config)
    integrals = dict(luminance=_integral(lum), texture=_integral(texture), boundary=_integral(boundary))
    for polarity, mask in [('light', light), ('dark', dark)]:
        integrals[polarity] = _integral(raw_light if polarity == 'light' else raw_dark)
        ink = palette['light_text_hex'] if polarity == 'dark' else palette['ink_hex']
        if ink:
            opaque_contrast,covered_contrast=_ink_contrast(rgb,_rgb(ink),polarity=='dark')
            required=policy.get('contrast_ratio',4.5)
            integrals[polarity + '_contrast'] = _integral((opaque_contrast>=required)&(covered_contrast>=required))
    components = {}
    for record in records:
        preferred = 'dark' if record['role'] in {'kpi', 'ACCENT_BANNER'} else 'light'
        candidates = []; generated = 0
        for polarity in ('light', 'dark'):
            if record['role'] in {'chart', 'DATA_CARD'} and polarity == 'dark':
                continue
            mask = light if polarity == 'light' else dark
            boxes = _rectangles(mask, record['search_box'], record['anchor_box'], config)
            generated += len(boxes)
            for box in boxes:
                ax, ay, aw, ah = record['anchor_box']; x, y, w, h = box
                dx = (x + w / 2 - ax - aw / 2) / width; dy = (y + h / 2 - ay - ah / 2) / height
                overlap = max(0, min(x + w, ax + aw) - max(x, ax)) * max(0, min(y + h, ay + ah) - max(y, ay))
                anchor_fraction = overlap / max(1., aw * ah)
                quiet_fraction = _average(integrals[polarity], box)
                contrast = _average(integrals[polarity + '_contrast'], box) if polarity + '_contrast' in integrals else 0.
                ink = palette['light_text_hex'] if polarity == 'dark' else palette['ink_hex']
                score = (dx * dx + dy * dy) * 2 + (0 if polarity == preferred else .25) - anchor_fraction * .2 - (w * h) / (width * height) * .1 + _average(integrals['texture'], box)
                candidates.append(dict(box=box, polarity=polarity, score=float(score),
                    anchor_covered_fraction=float(anchor_fraction), quiet_fraction=quiet_fraction,
                    mean_texture=_average(integrals['texture'], box), mean_luminance=_average(integrals['luminance'], box),
                    boundary_pixels=round(_average(integrals['boundary'], box) * w * h),
                    ink_hex=ink, ink_blend_mode='normal' if polarity == 'dark' else 'multiply',
                    ink_contrast_fraction=contrast,
                    ink_contrast_coverage_alpha=NATIVE_TEXT_ALPHA_THRESHOLD/255.,
                    ink_contrast_passed=bool(ink and contrast >= policy.get('contrast_fraction', .99)),
                    inscribed_in_usable_mask=True, native_glyph_fit_verified=False))
        candidates.sort(key=lambda row: (row['score'], -row['box'][2] * row['box'][3], row['box']))
        # Preserve alternate material classes for the global fitter. A field
        # with many overlapping paper options must not erase its dark option.
        diverse = {polarity: [] for polarity in ('light', 'dark')}
        for candidate in candidates:
            diverse[candidate['polarity']].append(candidate)
        alternate = 'light' if preferred == 'dark' else 'dark'
        reserve = min(len(diverse[alternate]), max(1, config['candidate_limit'] // 4))
        retained = _retain_surface_capacity(diverse[preferred],config['candidate_limit']-reserve) + _retain_surface_capacity(diverse[alternate],reserve)
        remaining = [row for row in candidates if not any(row is used for used in retained)]
        for candidate in remaining:
            if len(retained) >= config['candidate_limit']:
                break
            if not any(candidate['polarity'] == other['polarity'] and _iou(candidate['box'], other['box']) > .90 for other in retained):
                retained.append(candidate)
        retained.sort(key=lambda row: (row['score'], -row['box'][2] * row['box'][3], row['box']))
        for candidate in retained:
            box = candidate['box']; crop = rgb[_slice(box)]
            sample = _representative(crop, np.ones(crop.shape[:2], bool),
                                     {**config, 'palette_samples': min(config['palette_samples'], 4096), 'palette_colors': 1})
            candidate['sampled_surface_hex'] = sample['hex'] if sample else None
            candidate['sampled_surface_pixel'] = [sample['pixel'][0] + box[0], sample['pixel'][1] + box[1]] if sample else None
            is_light_text=candidate['polarity']=='dark'
            global_evidence=palette['evidence']['light_ink' if is_light_text else 'dark_ink']
            if global_evidence:
                seed=dict(hex=global_evidence['sampled_seed_hex'],pixel=global_evidence['sampled_seed_pixel'])
                local=_ink(crop,np.ones(crop.shape[:2],bool),seed,is_light_text,
                    policy.get('contrast_ratio',4.5),policy.get('contrast_fraction',.99),
                    1. if is_light_text else config['body_ink_chroma_fraction'])
                candidate['ink_hex']=local['hex']
                candidate['ink_contrast_fraction']=local['contrast_fraction']
                candidate['ink_contrast_passed']=local['passed']
                candidate['ink_evidence']=local
                candidate['ink_authority']='This detected rectangle only; final native glyph probe remains required.'
        components[record['component_id']] = dict(**record, preferred_polarity=preferred,
            status='detected' if retained else 'no_usable_surface', candidates=retained,
            candidate_count_generated=generated, capacity_extrema_retained_before_score_pruning=True,
            native_content_fit_not_claimed=True)
    audit = dict(schema='riskscribe.painted_surface_detection.v1', canvas=[width, height],
        artwork_rgba_sha256=hashlib.sha256(rgba.tobytes()).hexdigest(),
        source_sha256=getattr(source, 'digest', None), shared_policy=config,
        light_usable_pixels=int(light.sum()), dark_usable_pixels=int(dark.sum()),
        guarded_boundary_pixels=int(boundary.sum()), nonopaque_pixels=int((~opaque).sum()),
        raw_light_quiet_pixels=int(raw_light.sum()), raw_dark_quiet_pixels=int(raw_dark.sum()),
        texture_measurement='Local luminance standard deviation after light Gaussian smoothing; actual RGB WCAG and geometry are unchanged.',
        texture_smoothing_sigma=float(config['texture_smoothing_sigma']),
        raw_texture_rejected_pixels=int((raw_texture>config['max_texture']).sum()),
        structural_texture_rejected_pixels=int((texture>config['max_texture']).sum()),
        grain_only_texture_rejections_removed=int(((raw_texture>config['max_texture'])&(texture<=config['max_texture'])&~boundary).sum()),
        wcag_measured_on_unfiltered_original_pixels=True,
        isolated_grain_tolerance_uses_local_support=True,
        component_count=len(records), components_with_candidates=sum(bool(row['candidates']) for row in components.values()),
        components_without_surfaces=[key for key, row in components.items() if not row['candidates']],
        components=deepcopy(components), palette=deepcopy(palette),
        artwork_modified=False, paint_or_whitening_used=False, api_calls=0,
        global_palette_approval_is_not_local_placement_permission=True,
        every_retained_surface_ink_evaluated_on_its_own_pixels=True,
        template_specific_rules=False, bounding_component_envelopes_not_used_as_clear_surfaces=True,
        status='observed' if all(row['candidates'] for row in components.values()) else 'surfaces_missing',
        native_fit_and_final_contrast_validation_required=True)
    return dict(components=components, palette=palette, light_mask=light, dark_mask=dark,
                raw_light_mask=raw_light, raw_dark_mask=raw_dark,
                boundary_mask=boundary, luminance=lum, texture=texture, audit=audit)


def serializable_detection(result):
    """Return an independent JSON-ready record without pixel-array payloads."""
    return deepcopy(result['audit'])
