"""Stage-2-only native placement enrichment inside observed quiet surfaces.

The frozen Stage-1 fitter is left byte-identical. This isolated function copy
adds positions for existing, complete native variants before its original
solver/Chromium validation. Fonts, wording, marks and acceptance thresholds are
unchanged; every translated crop repeats the native pixel contrast check.
"""
from copy import deepcopy
import hashlib
import inspect
from pathlib import Path

import numpy as np
import adaptive_native as native

SCHEMA = "riskscribe.stage2_native_placement_enrichment.v1"


def enrich_candidates(source, candidate_sets, background, *, limit=96):
    output = {}; audit = {}
    for component in source.components:
        originals = candidate_sets.get(component.id, [])
        if not originals:
            continue
        surfaces = sorted({tuple(row["surface_box"]) for row in originals})
        variants = {}
        for row in originals:
            key = (row["svg"], row["scale"], tuple(row["ink_box"]))
            if key not in variants or row["score"] < variants[key]["score"]:
                variants[key] = row
        existing = {(tuple(row["box"]), row["svg"]) for row in originals}
        added = []; attempted = 0
        for row in variants.values():
            _, _, w, h = row["box"]
            text, _, _ = native._local_svg(source, component, native._text_only(row["original_group"]), row["ink_box"], row["scale"])
            alpha = np.array(native.e.raster(text, w, h).getchannel("A"))
            ix, iy, _, _ = row["ink_box"]
            for sx, sy, sw, sh in surfaces:
                if w > sw or h > sh:
                    continue
                positions = {(sx, sy), (sx + sw - w, sy), (sx, sy + sh - h),
                             (sx + sw - w, sy + sh - h),
                             (round(min(max(ix - 2, sx), sx + sw - w)),
                              round(min(max(iy - 2, sy), sy + sh - h)))}
                for x, y in sorted(positions):
                    x, y = int(x), int(y)
                    if (tuple([x, y, w, h]), row["svg"]) in existing:
                        continue
                    attempted += 1
                    crop = background[y:y+h, x:x+w]
                    if crop.shape[:2] != (h, w):
                        continue
                    normal = row["ink_blend_mode"] == "normal"
                    if component.role == "media" and not np.any(alpha):
                        ink, check = row["ink"], row["text_contrast"]
                    else:
                        ink, check = native._safe_ink(crop, alpha, row["ink"], 4.5,
                                                      normal=normal, light_text=normal and component.role == "kpi")
                        if ink is None:
                            continue
                    styled = deepcopy(row["original_group"])
                    for node in styled.iter():
                        if node.get("data-text") is not None:
                            node.set("fill", ink)
                        if component.chart and component.chart.get("native_reflow_kind") == "horizontal-bar" and native.e.tag(node) == "line" and node.get("stroke"):
                            node.set("stroke", ink)
                    marks = []
                    if component.chart and component.chart.get("native_reflow_kind") == "horizontal-bar" and not row["native_reflow"].get("frozen_native_chart"):
                        bars = [node for node in styled if native.e.tag(node) == "rect"]
                        if len(bars) != len(component.chart["records"]):
                            raise ValueError("Stage-2 native bar count differs from canonical records.")
                        for index, node in enumerate(bars):
                            only = native.e.el("g", dict(styled.attrib)); only.append(deepcopy(node))
                            bar, _, _ = native._local_svg(source, component, only, row["ink_box"], row["scale"])
                            bar_alpha = np.array(native.e.raster(bar, w, h).getchannel("A"))
                            pigment, mark_check = native._safe_ink(crop, bar_alpha, node.get("fill"), 3.3, 230)
                            if pigment is None:
                                break
                            node.set("fill", pigment); node.set("data-record-index", str(index))
                            marks.append(dict(record_index=index, ink=pigment, contrast=mark_check))
                        if len(marks) != len(bars):
                            continue
                    local, _, _ = native._local_svg(source, component, styled, row["ink_box"], row["scale"])
                    old_x, old_y, _, _ = row["box"]
                    old_cost = ((old_x-(ix-2))/source.width)**2 + ((old_y-(iy-2))/source.height)**2
                    new_cost = ((x-(ix-2))/source.width)**2 + ((y-(iy-2))/source.height)**2
                    option = dict(row, box=[x,y,w,h], surface_box=[sx,sy,sw,sh],
                                  ink=ink, text_contrast=check, mark_contrast=marks,
                                  original_group=styled, svg=native.e.raw(local).decode(),
                                  score=row["score"]-old_cost+new_cost,
                                  stage2_observed_surface_translation=True)
                    added.append(option)
                    existing.add((tuple(option["box"]), row["svg"]))
        added.sort(key=lambda row: (row["score"], row["box"]))
        output[component.id] = originals + added[:limit]
        audit[component.id] = dict(original_candidates=len(originals), attempted_translations=attempted,
                                   contrast_verified_translations=len(added), retained_translations=min(limit,len(added)))
    return output, audit


def fit_artwork(artwork, output_dir, fit_dir, relaxation=0., policy=None, *, allow_relaxation=False):
    """Run the unchanged native fitter with one Stage-2 candidate hook."""
    original_source = inspect.getsource(native.fit_artwork)
    anchor = "    save(fit/'candidate_geometry.json',"
    if original_source.count(anchor) != 1:
        raise ValueError("The frozen native fitter no longer matches the Stage-2 hook contract.")
    observation = {}
    def hook(source, candidate_sets, background):
        enriched, audit = enrich_candidates(source, candidate_sets, background)
        observation.update(components=audit)
        return enriched
    injected = original_source.replace(anchor, "    candidate_sets = stage2_candidate_hook(source,candidate_sets,background)\n" + anchor)
    scope = dict(native.fit_artwork.__globals__, stage2_candidate_hook=hook)
    exec(compile(injected, str(Path(__file__).resolve())+":isolated_native_fitter", "exec"), scope)
    try:
        return scope["fit_artwork"](artwork, output_dir, fit_dir, relaxation, policy=policy, allow_relaxation=allow_relaxation)
    finally:
        folder = Path(fit_dir)
        if folder.is_dir():
            native.save(folder/"stage2_placement_enrichment.json", dict(
                schema=SCHEMA, api_calls=0, frozen_stage1_function_sha256=hashlib.sha256(original_source.encode()).hexdigest(),
                isolated_hook_count=1, font_floor_relaxation=relaxation,
                artwork_path=str(Path(artwork).resolve()),
                artwork_sha256=hashlib.sha256(Path(artwork).read_bytes()).hexdigest(),
                contrast_ratio_text=4.5, contrast_ratio_marks=3.3, contrast_fraction=.99,
                original_stage1_module_modified=False, **observation))
