"""Deterministic preparation and composition for a seam-only artwork rescue.

This module does not call an image model, touch SVG content, or approve exports.
All coordinates are full-resolution raster ``[x, y, width, height]`` boxes.  The
image backend may repaint the supplied seam, but it never owns the clean native
content core or pixels outside the recorded repair footprint.  The compositor
enforces those limits even when an image model ignores its mask.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Mapping, Sequence

import cv2
import numpy as np
from PIL import Image


SCHEMA = "adaptive-seam-rescue/4.0"
COMPOSITION_SCHEMA = "adaptive-seam-composite/4.0"


class SeamRescueError(ValueError):
    """A rejected preparation/composite, with a saved diagnostic receipt."""

    def __init__(self, message, receipt=None):
        super().__init__(message)
        self.receipt = receipt


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path, payload):
    Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _read_rgb(path):
    with Image.open(path) as source:
        return np.asarray(source.convert("RGB"), dtype=np.uint8).copy()


def _save_image(path, pixels, mode=None):
    image = Image.fromarray(pixels) if mode is None else Image.fromarray(pixels, mode=mode)
    image.save(path, format="PNG")
    return str(Path(path).resolve())


def _box(record, width, height, index=0):
    if isinstance(record, Mapping):
        raw = record.get("box")
        identity = str(record.get("component_id", record.get("id", f"target_{index}")))
    else:
        raw, identity = record, f"target_{index}"
    if raw is None or len(raw) != 4:
        raise SeamRescueError(f"{identity}: expected a full-resolution [x,y,width,height] box.")
    if not all(math.isfinite(float(value)) for value in raw):
        raise SeamRescueError(f"{identity}: box contains a non-finite coordinate.")
    x, y, w, h = map(float, raw)
    if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > width + 1e-6 or y + h > height + 1e-6:
        raise SeamRescueError(f"{identity}: box is empty or outside the original artwork canvas.")
    # Round outward; fractional Chromium geometry must never lose an ink pixel.
    left, top = int(math.floor(x)), int(math.floor(y))
    right, bottom = int(math.ceil(x + w)), int(math.ceil(y + h))
    return identity, (left, top, right - left, bottom - top)


def _expanded_box(box, padding, width, height):
    x, y, w, h = box
    left, top = max(0, x - padding), max(0, y - padding)
    right, bottom = min(width, x + w + padding), min(height, y + h + padding)
    return int(left), int(top), int(right - left), int(bottom - top)


def _rectangle(shape, box):
    result = np.zeros(shape, dtype=np.uint8)
    x, y, w, h = box
    result[y:y + h, x:x + w] = 255
    return result


def _palette_color(palette):
    if not isinstance(palette, Mapping):
        raise SeamRescueError("A theme paper/reading-surface palette is required for a deterministic fallback.")
    nested = palette.get("palette", palette)
    if not isinstance(nested, Mapping):
        nested = palette
    for key in ("card_hex", "reading_surface_hex", "paper_hex", "card_color", "paper_color"):
        value = nested.get(key, palette.get(key))
        if isinstance(value, str) and len(value) == 7 and value.startswith("#"):
            try:
                return np.array([int(value[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float32), key
            except ValueError:
                pass
    raise SeamRescueError("The art-direction palette has no valid paper/reading-surface RGB hex color.")


def _paper_sample(image, reading_boxes, palette):
    """Choose a neutral low-detail paper tile, never a dark smooth scene patch.

    Candidate tiles come from supplied reading surfaces.  If there is no suitable
    reading tile, a full-page search may find the same paper, with the same strict
    color and scene-edge gates.  A palette fallback is explicit in the receipt.
    """
    target, palette_key = _palette_color(palette)
    height, width = image.shape[:2]
    tile_size = min(48, width, height)
    if tile_size < 8:
        raise SeamRescueError("The artwork is too small for a meaningful paper sample.")
    rgb = image.astype(np.float32)
    luma = cv2.cvtColor(rgb / 255.0, cv2.COLOR_RGB2GRAY)
    smooth = cv2.GaussianBlur(luma, (0, 0), 1.4)
    dx = cv2.Sobel(smooth, cv2.CV_32F, 1, 0, ksize=3) / 8.0
    dy = cv2.Sobel(smooth, cv2.CV_32F, 0, 1, ksize=3) / 8.0
    edge = np.hypot(dx, dy)
    candidates, examined, rejected = [], 0, {}
    seen = set()

    def consider(left, top, origin):
        nonlocal examined
        if (left, top) in seen:
            return
        seen.add((left, top)); examined += 1
        tile = rgb[top:top + tile_size, left:left + tile_size]
        light = smooth[top:top + tile_size, left:left + tile_size]
        gradient = edge[top:top + tile_size, left:left + tile_size]
        median = np.median(tile.reshape(-1, 3), axis=0)
        distance = float(np.linalg.norm(median - target))
        spread = float(np.percentile(light, 95) - np.percentile(light, 5))
        variance = float(np.var(light))
        edge_fraction = float(np.mean(gradient > .018))
        # Brightness is an additional safety gate, not a substitute for contrast
        # validation, which happens independently after native composition.
        reason = None
        if float(np.median(light)) < .72:
            reason = "dark_scene"
        elif distance > 42:
            reason = "not_theme_paper"
        elif spread > .055 or variance > .00036 or edge_fraction > .012:
            reason = "scene_edges_or_wash_variation"
        if reason:
            rejected[reason] = rejected.get(reason, 0) + 1
            return
        # A clean reading zone is preferred to equally quiet incidental scenery.
        score = variance * 600 + edge_fraction * 3 + distance / 255 + (0 if origin == "reading_zone" else .12)
        candidates.append((score, left, top, origin, median, variance, spread, edge_fraction, distance))

    def scan(box, origin, step):
        x, y, w, h = box
        if w < tile_size or h < tile_size:
            return
        xs = list(range(x, x + w - tile_size + 1, step))
        ys = list(range(y, y + h - tile_size + 1, step))
        xs.append(x + w - tile_size); ys.append(y + h - tile_size)
        for top in sorted(set(ys)):
            for left in sorted(set(xs)):
                consider(left, top, origin)

    for box in reading_boxes:
        scan(box, "reading_zone", max(16, tile_size // 2))
    if not candidates:
        scan((0, 0, width, height), "page_paper", max(24, tile_size))
    audit = dict(palette_fallback_key=palette_key, palette_rgb=target.astype(int).tolist(),
                 candidate_tiles_examined=examined, accepted_candidate_tiles=len(candidates),
                 rejected_candidate_tiles=rejected,
                 thresholds=dict(minimum_smoothed_luminance=.72, maximum_theme_rgb_distance=42,
                                 maximum_smoothed_luminance_variance=.00036,
                                 maximum_luminance_p95_p05=.055, maximum_scene_edge_fraction=.012))
    if candidates:
        winner = min(candidates, key=lambda row: (row[0], row[2], row[1]))
        _, left, top, origin, median, variance, spread, edges, distance = winner
        tile = rgb[top:top + tile_size, left:left + tile_size].copy()
        # Retain only subtle high-frequency paper grain.  No scene geometry or
        # slow dark wash from the source sample is propagated into the new card.
        grain = tile - cv2.GaussianBlur(tile, (0, 0), 1.2)
        grain -= np.mean(grain, axis=(0, 1), keepdims=True)
        grain = np.clip(grain, -2.5, 2.5)
        audit.update(method="same_painting_low_variance_paper", sample_origin=origin,
                     sample_box=[left, top, tile_size, tile_size], sampled_rgb=np.rint(median).astype(int).tolist(),
                     smoothed_luminance_variance=variance, luminance_p95_p05=spread,
                     scene_edge_fraction=edges, theme_rgb_distance=distance,
                     sampled_grain_rms=float(np.sqrt(np.mean(grain ** 2))))
        base = median
    else:
        grain = np.zeros((tile_size, tile_size, 3), dtype=np.float32)
        base = target
        audit.update(method="art_direction_palette_fallback", sample_origin=None, sample_box=None,
                     sampled_rgb=np.rint(base).astype(int).tolist(), sampled_grain_rms=0.,
                     fallback_reason="No candidate passed both paper-color and low-detail gates.")
    return base, grain, audit


def _paper_texture(shape, base, grain, source_hash):
    height, width = shape
    tiled = np.tile(grain, (math.ceil(height / grain.shape[0]), math.ceil(width / grain.shape[1]), 1))[:height, :width]
    # A fixed source-derived seed makes repeated CPU runs byte-reproducible.
    rng = np.random.default_rng(int(source_hash[:16], 16))
    noise = rng.normal(0, .38, (height, width, 1)).astype(np.float32)
    return np.rint(np.clip(base[None, None, :] + tiled + noise, 0, 255)).astype(np.uint8)


def _clean_light_surface(image, box, palette):
    """Observe a proposed neighbor; geometry alone cannot certify paper."""
    x,y,w,h=box;rgb=image[y:y+h,x:x+w].astype(np.float32)
    luma=cv2.cvtColor(rgb/255.,cv2.COLOR_RGB2GRAY)
    smooth=cv2.GaussianBlur(luma,(0,0),1.15)
    gradient=np.hypot(cv2.Sobel(smooth,cv2.CV_32F,1,0)/8.,cv2.Sobel(smooth,cv2.CV_32F,0,1)/8.)
    target,_=_palette_color(palette);median=np.median(rgb.reshape(-1,3),axis=0)
    metrics=dict(median_luminance=float(np.median(smooth)),light_fraction=float(np.mean(smooth>=.65)),
        smoothed_luminance_std=float(np.std(smooth)),luminance_p95_p05=float(np.percentile(smooth,95)-np.percentile(smooth,5)),
        scene_edge_fraction=float(np.mean(gradient>.025)),theme_rgb_distance=float(np.linalg.norm(median-target)),
        sampled_rgb=np.rint(median).astype(int).tolist())
    passed=(metrics['median_luminance']>=.72 and metrics['light_fraction']>=.95 and
        metrics['smoothed_luminance_std']<=.05 and metrics['luminance_p95_p05']<=.16 and
        metrics['scene_edge_fraction']<=.02 and metrics['theme_rgb_distance']<=64)
    return dict(passed=bool(passed),**metrics,method='same-painting smoothed light-paper observation; no contrast rule relaxed')


def _join_band(proposal, depth, width, height):
    x,y,w,h=proposal['corridor_box'];direction=proposal['direction']
    if direction in ('above','below'):
        y0=max(0,y-depth);y1=min(height,y+h+depth);return [x,y0,w,y1-y0]
    if direction in ('left','right'):
        x0=max(0,x-depth);x1=min(width,x+w+depth);return [x0,y,x1-x0,h]
    return [x,y,w,h]


def _paint_bridge_texture(paper, original, proposal, bridge_pixels):
    """Match the unchanged neighboring paper without modifying its pixels."""
    x,y,w,h=proposal['corridor_box'];a,b,c,d=proposal['passing_surface_box'];direction=proposal['direction']
    if w<=0 or h<=0 or direction=='overlap':return
    endpoint=original[b:b+d,a:a+c].astype(np.float32)
    # The source card is already certified quiet. Its lightly smoothed edge
    # color anchors the gap's far end; sampled paper grain remains visible.
    endpoint=cv2.GaussianBlur(endpoint,(0,0),1.2)
    block=paper[y:y+h,x:x+w].astype(np.float32)
    base=np.median(block.reshape(-1,3),axis=0)
    if direction in ('below','above'):
        start=max(0,x-a);line=endpoint[0 if direction=='below' else -1,start:start+w]
        fraction=(np.arange(h,dtype=np.float32)+1)/(h+1)
        if direction=='above':fraction=1-fraction
        offset=(line-base)[None,:,:]*fraction[:,None,None]
    else:
        start=max(0,y-b);line=endpoint[start:start+h,0 if direction=='right' else -1]
        fraction=(np.arange(w,dtype=np.float32)+1)/(w+1)
        if direction=='left':fraction=1-fraction
        offset=(line-base)[:,None,:]*fraction[None,:,None]
    corrected=np.rint(np.clip(block+offset,0,255)).astype(np.uint8)
    active=bridge_pixels[y:y+h,x:x+w]
    block=paper[y:y+h,x:x+w];block[active]=corrected[active]


def prepare_rescue(original_art, unresolved, passing, output, palette, ocr_targets=None,
                   *, seed_padding=20, core_padding=8, ring_inward=18,
                   ring_outward=65, feather_sigma=2., passing_padding=8,
                   bridge_gap_pixels=45, api_inner_feather_pixels=12.):
    """Pre-seed paper and build an outward seam mask without any model call.

    ``unresolved`` and ``passing`` contain dictionaries with ``component_id`` and
    ``box``.  OCR repair boxes use the same coordinate convention, but need no
    component ID.  Padding is in pixels at the ORIGINAL artwork resolution.

    Peripheral padding/rings are clipped against passing regions.  If a target's
    required inner core overlaps a passing region, preparation is rejected and
    recorded rather than silently erasing content or weakening the protection.
    """
    output = Path(output).resolve(); output.mkdir(parents=True, exist_ok=True)
    original_art = Path(original_art).resolve()
    receipt_path = output / "seam_preparation.json"
    receipt = dict(schema=SCHEMA, status="preparing", original_artwork_path=str(original_art),
                   receipt_path=str(receipt_path), box_convention="xywh_full_resolution",
                   contains_native_content=False, api_calls=0, permits_export=False)
    try:
        if seed_padding < core_padding or min(core_padding, ring_inward, ring_outward, passing_padding) < 0 or feather_sigma < 0:
            raise SeamRescueError("Seam padding/ring parameters must be non-negative and seed padding must contain the protected core.")
        if not math.isfinite(float(bridge_gap_pixels)) or bridge_gap_pixels<0:
            raise SeamRescueError('Paper gap threshold must be finite and non-negative.')
        if (not math.isfinite(float(api_inner_feather_pixels)) or api_inner_feather_pixels<=0
                or api_inner_feather_pixels>seed_padding-core_padding):
            raise SeamRescueError('API inner feather must be positive and fit inside seed-to-core padding.')
        original = _read_rgb(original_art)
        height, width = original.shape[:2]
        shape = (height, width)
        source_hash = _sha256(original_art)
        receipt.update(original_artwork_sha256=source_hash, canvas_size=[width, height],
                       parameters=dict(seed_padding=seed_padding, core_padding=core_padding,
                                       ring_inward=ring_inward, ring_outward=ring_outward,
                                       feather_sigma=feather_sigma, passing_padding=passing_padding,
                                       bridge_gap_pixels=float(bridge_gap_pixels),api_inner_feather_pixels=float(api_inner_feather_pixels)))
        passing_mask = np.zeros(shape, dtype=np.uint8)
        passing_rows, reading_boxes = [], []
        for index, record in enumerate(passing):
            identity, box = _box(record, width, height, index)
            protected = _expanded_box(box, passing_padding, width, height)
            passing_mask |= _rectangle(shape, protected)
            surface_record=dict(component_id=identity,box=record.get('surface_box',box))
            _,surface=_box(surface_record,width,height,index)
            passing_rows.append(dict(component_id=identity, box=list(box), protected_box=list(protected),
                surface_box=list(surface),surface_polarity=record.get('surface_polarity')))
            reading_boxes.append(box)
        targets = []
        for kind, records in (("unresolved_component", unresolved), ("ocr_text", ocr_targets or [])):
            for index, record in enumerate(records):
                identity, box = _box(record, width, height, index)
                # OCR and native repair targets share the configured seed
                # padding and protected core. Characters are removed by clean
                # paper, not entrusted to model text suppression.
                pad = seed_padding
                targets.append(dict(component_id=identity, target_kind=kind, box=list(box),
                                    seed_box=list(_expanded_box(box, pad, width, height)),
                                    core_box=list(_expanded_box(box, core_padding, width, height))))
        if not targets:
            raise SeamRescueError("A seam rescue requires at least one unresolved or OCR target.")
        seed_mask, core_mask, ring_mask = [np.zeros(shape, dtype=np.uint8) for _ in range(3)]
        for target in targets:
            seed = _rectangle(shape, target["seed_box"])
            core = _rectangle(shape, target["core_box"])
            collision = (core > 0) & (passing_mask > 0)
            if collision.any():
                target["core_overlap_with_passing_pixels"] = int(collision.sum())
                receipt.update(targets=targets, passing_regions=passing_rows)
                raise SeamRescueError(f"{target['component_id']}: protected repair core overlaps a passing region ({int(collision.sum())} pixels).")
            clipped = (seed > 0) & (passing_mask > 0)
            seed[passing_mask > 0] = 0
            seed_mask |= seed; core_mask |= core
            target.update(seed_padding_clipped_by_passing_pixels=int(clipped.sum()),
                          seeded_pixels=int(np.count_nonzero(seed)), protected_core_pixels=int(np.count_nonzero(core)))
        # Compute one pixel-union perimeter, including only individually
        # observed neighboring paper cards and shared-span gap corridors.
        # Never construct an enclosing rectangle across multiple blocks.
        original_seed_union=seed_mask.copy()
        footprint=cv2.dilate(original_seed_union,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*ring_outward+1,2*ring_outward+1))) if ring_outward else original_seed_union.copy()
        paper_union=seed_mask.copy();bridge_mask=np.zeros(shape,np.uint8);join_mask=np.zeros(shape,np.uint8)
        from target_planner import narrow_paper_gap_candidates
        proposed=narrow_paper_gap_candidates([dict(component_id=row['component_id'],box=row['box']) for row in targets],
            passing_rows,width,height,seed_padding=seed_padding,maximum_gap=bridge_gap_pixels)
        bridges=[];rejected_bridges=[]
        for proposal in proposed:
            observation=_clean_light_surface(original,proposal['passing_surface_box'],palette)
            if not observation['passed']:
                rejected_bridges.append(dict(**proposal,paper_observation=observation,reason='neighbor_not_clean_light_paper'));continue
            x,y,w,h=proposal['corridor_box']
            gap=np.zeros(shape,np.uint8)
            if w>0 and h>0 and proposal['direction']!='overlap':gap[y:y+h,x:x+w]=255
            gap[(passing_mask>0)|(original_seed_union>0)]=0
            gap[footprint==0]=0
            bridge_mask|=gap
            paper_union|=_rectangle(shape,proposal['passing_surface_box'])
            paper_union|=_rectangle(shape, next(row['protected_box'] for row in passing_rows if row['component_id']==proposal['passing_component_id']))
            paper_union|=gap
            band=_join_band(proposal,ring_inward,width,height)
            if band[2]>0 and band[3]>0:join_mask|=_rectangle(shape,band)
            bridges.append(dict(**proposal,paper_observation=observation,new_gap_pixels=int(np.count_nonzero(gap)),
                internal_join_band=band,neighbor_native_pixels_preserved=True))
        seed_mask|=bridge_mask
        paper_union|=seed_mask
        # Keep the outer four pixels of a stepped/curved union perimeter
        # available to the model; suppress only interior material joins.
        inner_union=cv2.erode(paper_union,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(9,9)),borderType=cv2.BORDER_CONSTANT,borderValue=0)
        join_mask[(inner_union==0)|(passing_mask>0)]=0
        core_mask|=join_mask & seed_mask
        inward=cv2.erode(paper_union,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*ring_inward+1,2*ring_inward+1)),borderType=cv2.BORDER_CONSTANT,borderValue=0) if ring_inward else paper_union.copy()
        outward=cv2.dilate(paper_union,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*ring_outward+1,2*ring_outward+1))) if ring_outward else paper_union.copy()
        ring_mask=cv2.subtract(outward,inward)
        if feather_sigma:ring_mask=cv2.GaussianBlur(ring_mask,(0,0),feather_sigma)
        ring_mask[(footprint==0)|(outward==0)|(join_mask>0)]=0
        protected_union=(core_mask>0)|(passing_mask>0)
        before_inner_feather=ring_mask.copy()
        distance=cv2.distanceTransform((~protected_union).astype(np.uint8),cv2.DIST_L2,5)
        position=np.clip(distance/api_inner_feather_pixels,0.,1.)
        ring_mask=np.minimum(ring_mask,np.rint(ring_mask.astype(np.float32)*position*position*(3.-2.*position)).astype(np.uint8))
        ring_mask[protected_union]=0
        seed_mask[passing_mask > 0] = 0
        allowed = ((seed_mask > 0) | (ring_mask > 0)).astype(np.uint8) * 255
        if np.any(allowed[passing_mask > 0]):
            raise SeamRescueError("Internal error: passing-region ownership was violated.")
        # Include target boxes as sampling candidates only after passing surfaces
        # so that an already clean title strip can supply paper when no other
        # native group passed.  The same color/detail gates still apply.
        reading_boxes.extend(tuple(row["box"]) for row in targets if row["target_kind"] == "unresolved_component")
        base, grain, sampling = _paper_sample(original, reading_boxes, palette)
        paper = _paper_texture(shape, base, grain, source_hash)
        for bridge in bridges:_paint_bridge_texture(paper,original,bridge,bridge_mask>0)
        seeded = original.copy(); seeded[seed_mask > 0] = paper[seed_mask > 0]
        # White RGB is immaterial to the API: alpha=0 means editable.  The opaque
        # original+8 core is thus exactly protected, including feather boundaries.
        api_mask = np.full((height, width, 4), 255, dtype=np.uint8)
        api_mask[..., 3] = 255 - ring_mask
        debug = seeded.copy().astype(np.float32)
        debug[ring_mask > 0] = debug[ring_mask > 0] * .58 + np.array([228, 90, 57], dtype=np.float32) * .42
        debug[core_mask > 0] = debug[core_mask > 0] * .75 + np.array([55, 155, 105], dtype=np.float32) * .25
        images = dict(seeded_artwork_path=("seeded_artwork.png", seeded),
                      paper_texture_path=("sampled_paper_texture.png", paper),
                      edit_mask_path=("edit_mask.png", ring_mask),
                      api_mask_path=("api_mask.png", api_mask),
                      seed_mask_path=("seed_mask.png", seed_mask),
                      core_mask_path=("protected_core_mask.png", core_mask),
                      bridge_mask_path=("bridge_mask.png",bridge_mask),
                      internal_seam_mask_path=("internal_seam_mask.png",join_mask),
                      paper_union_mask_path=("paper_union_mask.png",paper_union),
                      original_repair_footprint_path=("original_repair_footprint.png",footprint),
                      passing_mask_path=("passing_regions_mask.png", passing_mask),
                      allowed_union_path=("allowed_repair_union.png", allowed),
                      debug_guide_path=("seam_debug_guide.png", np.rint(np.clip(debug, 0, 255)).astype(np.uint8)))
        hashes = {}
        for key, (filename, pixels) in images.items():
            if (output / filename).resolve() == original_art:
                raise SeamRescueError("A preparation output would overwrite the original painting.")
            path = _save_image(output / filename, pixels)
            receipt[key] = path; hashes[key] = _sha256(path)
        receipt.update(status="prepared", targets=targets, passing_regions=passing_rows,
                       bridges=bridges,rejected_bridges=rejected_bridges,
                       gap_bridging=dict(maximum_gap_pixels=float(bridge_gap_pixels),accepted_bridge_count=len(bridges),
                           bridge_pixels=int(np.count_nonzero(bridge_mask)),internal_join_pixels=int(np.count_nonzero(join_mask)),
                           internal_join_editable_pixels=int(np.count_nonzero(ring_mask[join_mask>0])),
                           edit_pixels_beyond_original_target_footprint=int(np.count_nonzero((ring_mask>0)&(footprint==0))),
                           method='individual shared-span corridors and clean-paper pixel union; no enclosing envelope',
                           paper_color_grain='same-painting sample with local neighbor-edge color matching'),
                       mask_parameters=dict(api_inner_feather_pixels=float(api_inner_feather_pixels),
                           api_inner_feather_method='outward Euclidean-distance smoothstep',
                           additional_post_composite_inner_feather=False,
                           inner_feather_attenuated_pixels=int(np.count_nonzero(ring_mask<before_inner_feather))),
                       paper_sampling=sampling, artifact_sha256=hashes,
                       mask_semantics=dict(edit_mask="255=editable seam; 0=protected; partial values feather only the seam",
                                           api_mask="RGBA alpha 0=editable; alpha 255=protected",
                                           core_mask="255=always restore seeded paper after image edit",
                                           seed_mask="255=preseed ownership; passing regions excluded",
                                           allowed_union="all pixels that the final seam composite is allowed to change"),
                       protection_geometry="pixel union of individually padded boxes; no rectangular envelope or line/glyph holes",
                       mask_statistics=dict(seed_pixels=int(np.count_nonzero(seed_mask)),
                                            core_pixels=int(np.count_nonzero(core_mask)),
                                            editable_seam_pixels=int(np.count_nonzero(ring_mask)),
                                            fully_editable_seam_pixels=int(np.count_nonzero(ring_mask == 255)),
                                            allowed_union_pixels=int(np.count_nonzero(allowed)),
                                            passing_protected_pixels=int(np.count_nonzero(passing_mask)),
                                            core_editable_pixels=int(np.count_nonzero(ring_mask[core_mask > 0])),
                                            passing_editable_pixels=int(np.count_nonzero(ring_mask[passing_mask > 0]))),
                       guarantee="Final native reflow, browser geometry, OCR, and independent pixel/WCAG checks remain mandatory.")
        _write_json(receipt_path, receipt)
        return receipt
    except Exception as error:
        receipt.update(status="rejected", error=str(error), error_type=type(error).__name__)
        _write_json(receipt_path, receipt)
        if isinstance(error, SeamRescueError):
            error.receipt = receipt
            raise
        raise SeamRescueError(str(error), receipt) from error


def compose_rescue(original_art, seeded, model_candidate, preparation, out,
                   *, inner_feather_pixels=12.):
    """Enforce seam-only ownership at full resolution after a masked image edit.

    A backend must reproject its model result onto the original canvas BEFORE
    calling this function.  This function never resizes the original, seeded
    surface, or mask, and it rejects mismatched or tampered preparation artifacts.
    New preparations use the already-feathered API mask directly. Legacy
    preparations retain their original post-composition attenuation, so cached
    historical artwork remains reproducible without changing its API inputs.
    """
    if isinstance(preparation, (str, Path)):
        preparation = json.loads(Path(preparation).read_text(encoding="utf-8"))
    preparation = dict(preparation)
    out = Path(out).resolve()
    if out.suffix.lower() != ".png":
        out.mkdir(parents=True, exist_ok=True); out = out / "seam_rescued_artwork.png"
    else:
        out.parent.mkdir(parents=True, exist_ok=True)
    report_path = out.with_suffix(".composition.json")
    alpha_path = out.with_name(out.stem + "_effective_composite_alpha.png")
    receipt = dict(schema=COMPOSITION_SCHEMA, status="composing", output_path=str(out), receipt_path=str(report_path),
                   permits_export=False, contains_native_content=False,
                   preparation_receipt_path=preparation.get("receipt_path"))
    try:
        if out in {Path(path).resolve() for path in (original_art, seeded, model_candidate)}:
            raise SeamRescueError("The composed output must not overwrite an input painting or model candidate.")
        if preparation.get("status") != "prepared":
            raise SeamRescueError("Only a successfully prepared seam receipt can be composed.")
        available_ramp = preparation["parameters"]["seed_padding"] - preparation["parameters"]["core_padding"]
        if (not math.isfinite(float(inner_feather_pixels)) or inner_feather_pixels <= 0
                or inner_feather_pixels > available_ramp):
            raise SeamRescueError("The outward composite feather must fit inside the seed-to-core padding and be positive.")
        if _sha256(original_art) != preparation["original_artwork_sha256"]:
            raise SeamRescueError("The original painting differs from the preparation receipt.")
        expected_hashes = preparation["artifact_sha256"]
        if _sha256(seeded) != expected_hashes["seeded_artwork_path"]:
            raise SeamRescueError("The seeded painting differs from the preparation receipt.")
        original, seeded_pixels, candidate = [_read_rgb(path) for path in (original_art, seeded, model_candidate)]
        if seeded_pixels.shape != original.shape or candidate.shape != original.shape:
            raise SeamRescueError("The seeded/model candidate canvas must match the original full resolution; backend reprojection is required.")
        masks = {}
        for key in ("edit_mask_path", "seed_mask_path", "core_mask_path", "passing_mask_path", "allowed_union_path"):
            path = preparation[key]
            if _sha256(path) != expected_hashes[key]:
                raise SeamRescueError(f"Preparation artifact changed: {key}.")
            with Image.open(path) as image:
                mask = np.asarray(image.convert("L"), dtype=np.uint8).copy()
            if mask.shape != original.shape[:2]:
                raise SeamRescueError(f"Preparation mask has the wrong full-resolution shape: {key}.")
            masks[key] = mask
        for key in ('bridge_mask_path','internal_seam_mask_path','paper_union_mask_path','original_repair_footprint_path'):
            if key in preparation:
                if _sha256(preparation[key])!=expected_hashes[key]:raise SeamRescueError('Preparation artifact changed: '+key+'.')
                with Image.open(preparation[key]) as image:mask=np.asarray(image.convert('L'),dtype=np.uint8).copy()
                if mask.shape!=original.shape[:2]:raise SeamRescueError('Bridge mask has the wrong full-resolution shape: '+key)
                masks[key]=mask
        ring = masks["edit_mask_path"]
        seed = masks["seed_mask_path"] > 0
        core = masks["core_mask_path"] > 0
        passing = masks["passing_mask_path"] > 0
        allowed = masks["allowed_union_path"] > 0
        if np.any(ring[core]) or np.any(ring[passing]) or np.any(seed[passing]):
            raise SeamRescueError("Preparation mask attempts to edit protected core/passing ownership.")
        base = original.copy(); base[seed] = seeded_pixels[seed]
        def outward_ramp(protected):
            distance = cv2.distanceTransform((~protected).astype(np.uint8), cv2.DIST_L2, 5)
            position = np.clip(distance / inner_feather_pixels, 0., 1.)
            return position * position * (3. - 2. * position)
        # The blur in the immutable API mask was applied before zeroing its
        # protected cores. Re-feather that inner handoff by attenuation only:
        # no pixel can become editable if the original API mask protected it.
        api_feathered=preparation.get('parameters',{}).get('api_inner_feather_pixels') is not None
        effective=(ring.copy() if api_feathered else
                   np.minimum(ring,np.rint(ring.astype(np.float32)*outward_ramp(core)*outward_ramp(passing)).astype(np.uint8)))
        effective[core | passing | ~allowed] = 0
        bridge_proof={}
        if 'bridge_mask_path' in masks:
            bridge=masks['bridge_mask_path']>0;internal=masks['internal_seam_mask_path']>0
            footprint=masks['original_repair_footprint_path']>0
            bridge_proof=dict(bridge_pixels=int(np.count_nonzero(bridge)),
                bridge_pixels_outside_seed=int(np.count_nonzero(bridge&~seed)),
                internal_join_editable_pixels=int(np.count_nonzero(effective[internal])),
                edit_pixels_beyond_original_target_footprint=int(np.count_nonzero((effective>0)&~footprint)))
            if any(bridge_proof[key] for key in bridge_proof if key!='bridge_pixels'):
                raise SeamRescueError('Bridged-paper ownership/internal-seam constraints failed.')
        alpha = effective.astype(np.float32)[..., None] / 255.0
        result = np.rint(base.astype(np.float32) * (1 - alpha) + candidate.astype(np.float32) * alpha).astype(np.uint8)
        # Deterministic restoration is mandatory, independent of model behavior.
        result[core] = seeded_pixels[core]
        result[passing] = original[passing]
        result[~allowed] = original[~allowed]
        changed = np.any(result != original, axis=2)
        proof = dict(original_canvas_size=[original.shape[1], original.shape[0]],
                     output_canvas_size=[result.shape[1], result.shape[0]],
                     original_resolution_preserved=True,
                     pixels_outside_repair_union=int(np.count_nonzero(~allowed)),
                     changed_pixels_outside_repair_union=int(np.count_nonzero(changed & ~allowed)),
                     passing_region_pixels=int(np.count_nonzero(passing)),
                     changed_passing_region_pixels=int(np.count_nonzero(changed & passing)),
                     protected_core_pixels=int(np.count_nonzero(core)),
                     core_pixels_different_from_preseed=int(np.count_nonzero(np.any(result != seeded_pixels, axis=2) & core)),
                     protected_seam_pixels=int(np.count_nonzero(ring == 0)),
                     effective_alpha_exceeds_immutable_mask_pixels=int(np.count_nonzero(effective > ring)),
                     effective_edit_pixels_outside_original_edit_support=int(np.count_nonzero((effective > 0) & (ring == 0))),
                     effective_core_editable_pixels=int(np.count_nonzero(effective[core])),
                     effective_passing_editable_pixels=int(np.count_nonzero(effective[passing])),
                     inner_feathered_seam_pixels=int(np.count_nonzero(effective < ring)),
                     changed_pixels_inside_union=int(np.count_nonzero(changed & allowed)),
                     changed_fraction_of_canvas=float(np.mean(changed)))
        proof["passed"] = (proof["changed_pixels_outside_repair_union"] == 0
                           and proof["changed_passing_region_pixels"] == 0
                           and proof["core_pixels_different_from_preseed"] == 0
                           and proof["effective_alpha_exceeds_immutable_mask_pixels"] == 0
                           and proof["effective_edit_pixels_outside_original_edit_support"] == 0
                           and proof["effective_core_editable_pixels"] == 0
                           and proof["effective_passing_editable_pixels"] == 0)
        if not proof["passed"]:
            raise SeamRescueError("Full-resolution seam ownership proof failed.")
        _save_image(out, result)
        _save_image(alpha_path, effective)
        receipt.update(status="composed_artwork_only", original_artwork_path=str(Path(original_art).resolve()),
                       original_artwork_sha256=_sha256(original_art),
                       seeded_artwork_path=str(Path(seeded).resolve()), seeded_artwork_sha256=_sha256(seeded),
                       model_candidate_path=str(Path(model_candidate).resolve()), model_candidate_sha256=_sha256(model_candidate),
                       output_sha256=_sha256(out), identity_proof=proof,
                       effective_composite_alpha_path=str(alpha_path),
                       effective_composite_alpha_sha256=_sha256(alpha_path),
                       gap_bridging_proof=bridge_proof,
                       composition_parameters=dict(method=('direct immutable API ring alpha; internal paper joins excluded' if api_feathered else 'legacy outward smoothstep attenuation of immutable seam alpha'),
                                                   inner_feather_pixels=0. if api_feathered else float(inner_feather_pixels),
                                                   api_inner_feather_pixels=preparation.get('parameters',{}).get('api_inner_feather_pixels'),
                                                   post_composite_inner_feather_applied=not api_feathered,
                                                   feather_from_protected_core=True, feather_from_passing_regions=True,
                                                   feather_direction="outward only; no protected core shrink",
                                                   api_preparation_modified=False,
                                                   effective_alpha_never_exceeds_immutable_edit_mask=True,
                                                   alpha_png_is_exact_compositing_alpha=True),
                       guarantee="Artwork ownership passed; this is not an export approval. Reflow, browser geometry, OCR and independent contrast validation must still pass.")
        _write_json(report_path, receipt)
        return receipt
    except Exception as error:
        receipt.update(status="rejected", error=str(error), error_type=type(error).__name__)
        _write_json(report_path, receipt)
        if isinstance(error, SeamRescueError):
            error.receipt = receipt
            raise
        raise SeamRescueError(str(error), receipt) from error
