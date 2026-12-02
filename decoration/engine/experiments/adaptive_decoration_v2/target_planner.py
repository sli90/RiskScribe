"""CPU-only, joint ownership planning before a surgical seam edit.

A native group that fits individually is not necessarily jointly placeable with
the unresolved groups.  This planner preserves the observed native candidates,
uses the original certified source boxes for proposed clean surfaces, and solves
all choices together.  Additional repair targets are explicit and minimized;
they are never inferred by covering one large rectangular page envelope.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import types
from typing import Mapping

import adaptive_native as native


SCHEMA = "adaptive-seam-target-plan/1.0"
SELECTION_SCHEMA = "riskscribe.cached_source_attempt_selection.v1"


def _union_area(boxes):
    """Exact pixel union of individual rectangles, without an enclosing box."""
    edges = sorted({coordinate for x, y, w, h in boxes for coordinate in (x, x + w)})
    total = 0
    for left, right in zip(edges, edges[1:]):
        spans = sorted((y, y + h) for x, y, w, h in boxes if x < right and x + w > left)
        covered = 0; previous = None
        for top, bottom in spans:
            if previous is None:
                start, previous = top, bottom
            elif top > previous:
                covered += previous - start; start, previous = top, bottom
            else:
                previous = max(previous, bottom)
        if previous is not None:
            covered += previous - start
        total += (right - left) * covered
    return int(total)


def select_source_attempt(prepared_dir, candidates, *, font_floor_relaxation=0.15,
                          required_attempt=None, allow_ocr_repair=False):
    """Rank cached diagnostics *before* joint planning can add repair targets.

    Only the exact requested CPU floor and OCR-clean paintings are eligible by
    default. An explicit caller-authorized attempt override may carry OCR boxes
    into repair; it never relabels that painting as OCR-clean. The returned
    candidate is the original dictionary so workflow fields remain intact.
    """
    floor = float(font_floor_relaxation)
    if not math.isfinite(floor) or not 0 <= floor <= 0.15:
        raise ValueError("Source selection requires a finite font floor between 0 and 0.15.")
    if allow_ocr_repair and required_attempt is None:
        raise ValueError("OCR repair requires an explicit caller-authorized attempt override.")
    source, _ = native.load_source(Path(prepared_dir).resolve())
    boxes = {component.id: _xywh(list(component.box), int(source.width), int(source.height))
             for component in source.components}
    audit = dict(schema=SELECTION_SCHEMA, api_calls=0,
                 source_svg_sha256=getattr(source, "digest", None),
                 font_floor_relaxation=floor, selection_stage="before_joint_target_planning",
                 ranking=["raw_unresolved_component_count", "target_pixel_union_area", "attempt"],
                 target_area_basis="pixel_union_of_certified_source_component_boxes_without_padding",
                 ocr_clean_required=not allow_ocr_repair,
                 caller_required_attempt=required_attempt,
                 caller_authorized_ocr_repair=bool(allow_ocr_repair), candidates=[])
    eligible = []; seen = set()
    for candidate in candidates:
        diagnostic = candidate["row"]
        candidate_floor = float(diagnostic["relaxation"])
        if not math.isfinite(candidate_floor):
            raise ValueError("A cached diagnostic has a non-finite font floor.")
        attempt = int(candidate["artwork"]["attempt"])
        if attempt != int(diagnostic["attempt"]):
            raise ValueError("CPU diagnostics and cached painting identify different attempts.")
        unresolved = _unresolved_ids(candidate["unresolved"])
        if set(unresolved) - set(boxes):
            raise ValueError("Source selection contains unresolved IDs absent from the canonical source.")
        ocr = candidate["ocr"]
        if ocr.get("artwork_sha256") and ocr["artwork_sha256"] != candidate["artwork"].get("sha256"):
            raise ValueError("Cached OCR is bound to a different source painting.")
        detections = ocr.get("detections", [])
        clean = ocr.get("status") == "passed" and not detections
        area = _union_area([boxes[identity] for identity in unresolved])
        reasons = []
        if not math.isclose(candidate_floor, floor, rel_tol=0, abs_tol=1e-9):
            reasons.append("not_requested_font_floor")
        if not clean and not (allow_ocr_repair and attempt == required_attempt):
            reasons.append("artwork_not_ocr_clean")
        if required_attempt is not None and attempt != required_attempt:
            reasons.append("not_caller_required_attempt")
        fit = Path(diagnostic["fit_dir"]).resolve()
        geometry = fit / "candidate_geometry.json"
        if not geometry.is_file():
            reasons.append("missing_candidate_geometry")
        row = dict(attempt=attempt, font_floor_relaxation=candidate_floor,
                   raw_unresolved_components=unresolved, raw_unresolved_component_count=len(unresolved),
                   target_pixel_union_area=area, ocr_status=ocr.get("status"),
                   ocr_artwork_sha256=ocr.get("artwork_sha256"),
                   ocr_clean=clean, ocr_detection_count=len(detections), ocr_detections=detections,
                   artwork_path=candidate["artwork"].get("path"),
                   artwork_sha256=candidate["artwork"].get("sha256"), fit_dir=str(fit),
                   candidate_geometry_sha256=_hash(geometry) if geometry.is_file() else None,
                   eligible=not reasons, exclusion_reasons=reasons)
        audit["candidates"].append(row)
        if reasons:
            continue
        if attempt in seen:
            raise ValueError("More than one complete diagnostic exists for the selected attempt and font floor.")
        seen.add(attempt)
        eligible.append(((len(unresolved), area, attempt), candidate, row))
    audit["candidates"].sort(key=lambda row: (row["attempt"], row["font_floor_relaxation"]))
    if not eligible:
        audit.update(status="rejected", reason="no_eligible_cached_attempt_at_requested_floor")
        return None, audit
    _, selected, selected_audit = min(eligible, key=lambda item: item[0])
    audit.update(status="selected", selected_attempt=selected_audit["attempt"],
                 selected_raw_unresolved_components=selected_audit["raw_unresolved_components"],
                 selected_target_pixel_union_area=selected_audit["target_pixel_union_area"],
                 selected_ocr_clean=selected_audit["ocr_clean"],
                 selected_ocr_repair_required=not selected_audit["ocr_clean"],
                 selected_artwork_sha256=selected_audit["artwork_sha256"],
                 selected_candidate_geometry_sha256=selected_audit["candidate_geometry_sha256"])
    return selected, audit


def narrow_paper_gap_candidates(targets, passing, width, height, *, seed_padding=20, maximum_gap=45):
    """Propose individual shared-span corridors, never a bounding envelope.

    This is geometry only. ``seam_rescue`` must independently observe the
    neighboring surface as clean light paper before it accepts any proposal.
    An overlapping seed/card pair also needs an internal-seam suppression even
    though it requires no additional gap pixels.
    """
    if not math.isfinite(float(maximum_gap)) or maximum_gap < 0:
        raise ValueError('The paper gap limit must be finite and non-negative.')
    proposals=[]
    for target in targets:
        identity=target['component_id'];seed=_expand(_xywh(target['box'],width,height),seed_padding,width,height)
        x,y,w,h=seed
        for neighbor in passing:
            if neighbor.get('surface_polarity') in ('dark','unknown'):continue
            surface=_xywh(neighbor.get('surface_box',neighbor['box']),width,height)
            a,b,c,d=surface;overlap_x=min(x+w,a+c)-max(x,a);overlap_y=min(y+h,b+d)-max(y,b)
            relation=None
            if overlap_x>0:
                if y+h<=b:relation=('below',b-y-h,[max(x,a),y+h,overlap_x,b-y-h])
                elif b+d<=y:relation=('above',y-b-d,[max(x,a),b+d,overlap_x,y-b-d])
            if relation is None and overlap_y>0:
                if x+w<=a:relation=('right',a-x-w,[x+w,max(y,b),a-x-w,overlap_y])
                elif a+c<=x:relation=('left',x-a-c,[a+c,max(y,b),x-a-c,overlap_y])
            if relation is None and overlap_x>0 and overlap_y>0:
                relation=('overlap',0,[max(x,a),max(y,b),overlap_x,overlap_y])
            if relation is None or relation[1]>=maximum_gap:continue
            direction,gap,corridor=relation
            proposals.append(dict(target_component_id=identity,passing_component_id=neighbor['component_id'],
                direction=direction,gap_pixels=int(gap),corridor_box=list(map(int,corridor)),
                target_seed_box=seed,passing_surface_box=surface,
                passing_native_box=_xywh(neighbor['box'],width,height),
                geometry_only_requires_paper_observation=True))
    return proposals


def _hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _xywh(value, width, height):
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError("Expected a [x,y,width,height] box.")
    if not all(math.isfinite(float(number)) for number in value):
        raise ValueError("A target/candidate box contains a non-finite coordinate.")
    x, y, w, h = map(float, value)
    if min(w, h) <= 0 or x < 0 or y < 0 or x + w > width + 1e-6 or y + h > height + 1e-6:
        raise ValueError("A target/candidate box is empty or outside the source canvas.")
    left, top = math.floor(x), math.floor(y)
    right, bottom = math.ceil(x + w), math.ceil(y + h)
    return [left, top, right - left, bottom - top]


def _expand(box, padding, width, height):
    x, y, w, h = box
    left, top = max(0, x - padding), max(0, y - padding)
    right, bottom = min(width, x + w + padding), min(height, y + h + padding)
    return [left, top, right - left, bottom - top]


def _inside(box, envelope):
    x, y, w, h = box
    a, b, c, d = envelope
    return x >= a - 1e-6 and y >= b - 1e-6 and x + w <= a + c + 1e-6 and y + h <= b + d + 1e-6


def _intersects(a, b):
    return native._collide(a, b)


def _joint_fit(source, candidate_sets):
    """Reuse the exact native solver while retaining its optimality evidence.

    The native solver's public proof reports feasibility but omits the HiGHS
    termination status. A per-call shallow globals copy captures that result
    without monkey-patching the shared native module or changing its constraints.
    """
    observed = {}
    original_milp = native.milp

    def capture(*args, **kwargs):
        result = original_milp(*args, **kwargs)
        gap = result.get("mip_gap")
        bound = result.get("mip_dual_bound")
        observed.update(termination_status=int(result.status), termination_message=str(result.message),
                        optimal_solution_proven=bool(result.status == 0 and result.success),
                        feasible_incumbent_returned=result.x is not None,
                        mip_gap=float(gap) if gap is not None and math.isfinite(float(gap)) else None,
                        mip_dual_bound=float(bound) if bound is not None and math.isfinite(float(bound)) else None)
        return result

    local_globals = dict(native._global_fit.__globals__)
    local_globals["milp"] = capture
    ownership = {id(row["box"]): row for rows in candidate_sets.values() for row in rows}
    def ownership_collision(first, second):
        a, b = ownership.get(id(first)), ownership.get(id(second))
        if a and b and (a.get("planner_repair") or b.get("planner_repair")):
            first = first if a.get("planner_repair") else a.get("planner_protected_box", first)
            second = second if b.get("planner_repair") else b.get("planner_protected_box", second)
        return native._collide(first, second)
    local_globals["_collide"] = ownership_collision
    solver = types.FunctionType(native._global_fit.__code__, local_globals,
                                native._global_fit.__name__, native._global_fit.__defaults__, native._global_fit.__closure__)
    chosen, proof = solver(source, candidate_sets)
    proof = dict(proof, optimization=observed)
    return chosen, proof


def _unresolved_ids(records):
    result = []
    for row in records:
        identity = row.get("component_id") if isinstance(row, Mapping) else row
        if not isinstance(identity, str) or not identity:
            raise ValueError("Every unresolved entry must identify a native component.")
        if identity not in result:
            result.append(identity)
    return result


def _envelopes(source, plan, fit_dir, policy):
    by_id = {row["component_id"]: row for row in plan}
    observed = fit_dir / "fitting_detection_plan.json"
    if observed.is_file():
        for row in _read(observed):
            if row.get("component_id") in by_id:
                by_id[row["component_id"]] = row
    fraction = float(policy.get("envelope_fraction", 0))
    if not math.isfinite(fraction) or fraction < 0:
        raise ValueError("The adaptation envelope fraction must be finite and non-negative.")
    result = {}
    for component in source.components:
        original = _xywh(list(component.box), source.width, source.height)
        supplied = by_id.get(component.id, {}).get("allowed_envelope")
        if supplied is not None:
            envelope = _xywh(supplied, source.width, source.height)
        else:
            x, y, w, h = original
            left, top = max(0, x - fraction * source.width), max(0, y - fraction * source.height)
            right = min(source.width, x + w + fraction * source.width)
            bottom = min(source.height, y + h + fraction * source.height)
            envelope = [left, top, right - left, bottom - top]
        if not _inside(original, envelope):
            raise ValueError(f"{component.id}: adaptation envelope excludes its certified original source box.")
        result[component.id] = envelope
    return result


def _repair_options(component, source, envelope, translations, minimum_size=None, neighbors=None):
    original = _xywh(list(component.box), source.width, source.height)
    offsets = [(0, 0)]
    if translations:
        offsets += sorted(((dx, dy) for dx in (-64, -32, 0, 32, 64)
                           for dy in (-64, -32, 0, 32, 64) if dx or dy),
                          key=lambda pair: (pair[0] ** 2 + pair[1] ** 2, abs(pair[1]), pair[1], pair[0]))
    placements = [(original[0] + dx, original[1] + dy, original[2], original[3]) for dx,dy in offsets]
    if minimum_size:
        w, h = map(math.ceil, minimum_size)
        if min(w, h) <= 0:
            raise ValueError("A measured minimum native target is empty.")
        xs = {original[0], round(original[0]+(original[2]-w)/2)}
        ys = {original[1], round(original[1]+(original[3]-h)/2)}
        if translations:
            for row in neighbors or []:
                nx,ny,nw,nh = row["planner_native_box"]
                xs.update((nx+nw+16, nx-w-16))
                ys.update((ny+nh+16, ny-h-16))
        placements += [(x,y,w,h) for x in sorted(xs) for y in sorted(ys)]
    result = []
    for x, y, w, h in dict.fromkeys(placements):
        target = [x, y, w, h]
        if target[0] < 0 or target[1] < 0 or target[0] + target[2] > source.width or target[1] + target[3] > source.height:
            continue
        if not _inside(target, envelope):
            continue
        core = _expand(target, 8, source.width, source.height)
        if not _inside(core, envelope):
            continue
        dx,dy = x-original[0],y-original[1]
        movement = (dx / source.width) ** 2 + (dy / source.height) ** 2
        result.append(dict(component_id=component.id, box=core,
                           score=movement, planner_original_score=movement,
                           planner_repair=True, planner_target_box=target,
                           planner_original_box=original, planner_offset=[dx, dy],
                           planner_source=("measured_minimum_complete_native_dimensions" if minimum_size and [w,h] != original[2:] else "certified_native_source_box")))
    return result


def _incompatible_passing_pairs(source, native_options, requested):
    """Explain individually available groups that can never be placed jointly."""
    relations = getattr(source, "layout_relations", native._layout_relations(source.components, {}))
    identities = [component.id for component in source.components if component.id not in requested]
    def conflicts(a, b, use_actual):
        key = "planner_native_box" if use_actual else "planner_protected_box"
        lookup = {a["component_id"]: a[key], b["component_id"]: b[key]}
        if _intersects(a[key], b[key]):
            return True
        for mode, first, second in relations:
            if first in lookup and second in lookup:
                aa, bb = lookup[first], lookup[second]
                if (aa[1] + aa[3] > bb[1]) if mode == "before" else (aa[0] + aa[2] > bb[0]):
                    return True
        return False
    result = []
    for index, first in enumerate(identities):
        for second in identities[index + 1:]:
            pairs = [(a, b) for a in native_options[first] for b in native_options[second]]
            if pairs and all(conflicts(a, b, False) for a, b in pairs):
                result.append(dict(component_ids=[first, second], candidate_pair_count=len(pairs),
                                   infeasible_with_protected_padding=True,
                                   infeasible_even_without_protection_padding=all(conflicts(a, b, True) for a, b in pairs)))
    return result


def plan_rescue(prepared_dir, fit_dir, unresolved_components, policy=None, ocr_targets=None,
                *, allow_additional_repairs=True, compact_targets=False):
    """Find a complete non-overlapping rescue plan, without modifying any input.

    Repair/native ownership uses the +8 protected buffers. Passing native groups
    use their actual boxes for mutual reading order and collision checks; their
    quiet-paper buffers may overlap without native ink colliding.

    Three CPU phases are allowed: original required repair anchors; their bounded
    translations inside measured envelopes; then minimal additional explicit
    repairs.  Rejection is a normal result and grants no permission for an edit.
    """
    prepared_dir, fit_dir = Path(prepared_dir).resolve(), Path(fit_dir).resolve()
    proof = dict(schema=SCHEMA, api_calls=0, source_content_modified=False,
                 prepared_dir=str(prepared_dir), fit_dir=str(fit_dir),
                 padding_contract=dict(repair_core=8, passing_protection=8,
                                       seed_perimeter=20, seed_perimeter_may_be_clipped=True),
                 additional_repair_targets_authorized=bool(allow_additional_repairs),
                 compact_targets_from_measured_floor=bool(compact_targets),
                 solver_phases=[])
    rejected = dict(status="rejected", unresolved=[], passing=[], surface_overrides={}, ocr_targets=[], proof=proof)
    try:
        source, plan = native.load_source(prepared_dir)
        width, height = int(source.width), int(source.height)
        identities = [component.id for component in source.components]
        if len(set(identities)) != len(identities):
            raise ValueError("Native component IDs are not unique.")
        requested = _unresolved_ids(unresolved_components)
        unknown = sorted(set(requested) - set(identities))
        if unknown:
            raise ValueError("Unresolved components do not exist in the canonical source: " + ", ".join(unknown))
        geometry_path = fit_dir / "candidate_geometry.json"
        geometry = _read(geometry_path)
        if not isinstance(geometry, dict) or set(geometry) - set(identities):
            raise ValueError("Candidate geometry does not bind the same canonical native components.")
        policy_value = native._policy(policy)
        envelopes = _envelopes(source, plan, fit_dir, policy_value)
        minimum_sizes = {}
        validation = fit_dir / "validation_report.json"
        if compact_targets and validation.is_file():
            for row in _read(validation).get("failures", []):
                size = row.get("minimum_unwrapped_native_ink_dimensions")
                if row.get("component_id") in requested and size:
                    minimum_sizes[row["component_id"]] = size
        ocr_rows, ocr_cores = [], []
        for index, record in enumerate(ocr_targets or []):
            if not isinstance(record, Mapping):
                raise ValueError("OCR repair targets must be records with full-resolution xywh boxes.")
            box = _xywh(record.get("box"), width, height)
            row = dict(record); row["box"] = box
            row["component_id"] = str(record.get("component_id", f"ocr_{index}"))
            ocr_rows.append(row); ocr_cores.append(_expand(box, 8, width, height))
        native_options, filtered_ocr, filtered_envelope, missing = {}, {}, {}, []
        for component in source.components:
            options, seen, rejected_ocr, rejected_envelope = [], {}, 0, 0
            for index, original_row in enumerate(geometry.get(component.id, [])):
                if original_row.get("component_id", component.id) != component.id:
                    raise ValueError("A candidate geometry record is bound to a different component.")
                actual = _xywh(original_row.get("box"), width, height)
                if not _inside(actual, envelopes[component.id]):
                    rejected_envelope += 1
                    continue
                protected = _expand(actual, 8, width, height)
                if any(_intersects(protected, ocr) for ocr in ocr_cores):
                    rejected_ocr += 1
                    continue
                score = float(original_row.get("score", 0))
                if not math.isfinite(score):
                    raise ValueError("A native candidate has a non-finite objective score.")
                row = dict(component_id=component.id, box=actual, score=score,
                           planner_protected_box=protected,
                           planner_original_score=score, planner_repair=False,
                           planner_native_box=actual,
                           planner_surface_box=original_row.get("surface_box", actual),
                           planner_surface_polarity=('light' if original_row.get('ink_blend_mode')=='multiply' else 'unknown'),
                           planner_candidate_index=index, planner_source="observed_native_candidate")
                key = tuple(actual)
                if key not in seen or score < seen[key]["score"]:
                    seen[key] = row
            options = list(seen.values())
            native_options[component.id] = options
            filtered_ocr[component.id] = rejected_ocr
            filtered_envelope[component.id] = rejected_envelope
            if not options and component.id not in requested:
                missing.append(component.id)
        mandatory = list(dict.fromkeys(requested + missing))
        proof.update(source_canvas=[width, height], source_component_ids=identities,
                     candidate_geometry_path=str(geometry_path), candidate_geometry_sha256=_hash(geometry_path),
                     requested_unresolved_components=requested, inferred_missing_native_candidates=missing,
                     candidates_rejected_for_ocr_overlap=filtered_ocr,
                     candidates_rejected_for_envelope_violation=filtered_envelope,
                     observed_native_candidate_counts={key: len(value) for key, value in native_options.items()},
                     adaptation_envelopes=envelopes,
                     source_svg_sha256=getattr(source, "digest", None))
        if missing and not allow_additional_repairs:
            rejected["reason"] = "requested_only_plan_has_additional_missing_native_candidates"
            proof["joint_safe_plan"] = False
            return rejected
        chosen = None
        neighbor_options = [row for rows in native_options.values() for row in rows]
        for phase, translated, extra_repairs in (("original_required_targets", False, False),
                                                 ("translated_required_targets", True, False),
                                                 ("minimum_additional_repairs", True, True)):
            if extra_repairs and not allow_additional_repairs:
                break
            candidate_sets = {}
            for component in source.components:
                repairs = _repair_options(component, source, envelopes[component.id], translated,
                                          minimum_sizes.get(component.id),neighbor_options)
                if component.id in mandatory:
                    candidate_sets[component.id] = repairs
                else:
                    candidate_sets[component.id] = deepcopy(native_options[component.id])
                    if extra_repairs:
                        candidate_sets[component.id].extend(repairs)
            if any(not options for options in candidate_sets.values()):
                proof["solver_phases"].append(dict(phase=phase, status="no_candidates",
                                                   components=[identity for identity, rows in candidate_sets.items() if not rows]))
                continue
            # Every component has exactly one selected row.  A penalty larger
            # than the entire secondary objective range proves that the last
            # phase minimizes repair count before position/style preferences.
            span = sum(max(row["score"] for row in rows) - min(row["score"] for row in rows)
                       for rows in candidate_sets.values())
            penalty = max(10000., span + 1.)
            for rows in candidate_sets.values():
                for row in rows:
                    if row["planner_repair"]:
                        row["score"] += penalty
            selected, solver_proof = _joint_fit(source, candidate_sets)
            phase_proof = dict(solver_proof)
            phase_proof.update(phase=phase, translated_targets_allowed=translated,
                               additional_repairs_allowed=extra_repairs,
                               repair_count_objective_penalty=penalty,
                               secondary_objective_total_range=span,
                               candidates=sum(map(len, candidate_sets.values())))
            proof["solver_phases"].append(phase_proof)
            if selected is not None:
                chosen = selected
                proof["selected_phase"] = phase
                break
        if chosen is None:
            rejected["reason"] = "no_joint_rescue_plan_preserves_protected_cores_and_source_topology"
            proof["joint_safe_plan"] = False
            proof["incompatible_passing_pairs"] = _incompatible_passing_pairs(source, native_options, mandatory)
            return rejected
        unresolved, passing, overrides = [], [], {}
        for row in chosen:
            identity = row["component_id"]
            if row["planner_repair"]:
                reason = "unresolved_native_fit" if identity in requested else (
                    "no_native_candidate_outside_ocr_core" if identity in missing and filtered_ocr[identity] else (
                        "missing_native_candidate" if identity in missing else "unresolved_global_conflict"))
                target = row["planner_target_box"]
                unresolved.append(dict(component_id=identity, box=target, reason=reason,
                                       original_box=row["planner_original_box"], translation=row["planner_offset"],
                                       target_dimensions_source=row["planner_source"],
                                       protected_core_box=row["box"]))
                overrides[identity] = row["box"]
            else:
                passing.append(dict(component_id=identity, box=row["planner_native_box"],
                                    surface_box=row["planner_surface_box"], score=row["planner_original_score"],
                                    surface_polarity=row['planner_surface_polarity'],
                                    candidate_index=row["planner_candidate_index"], protected_box=row["planner_protected_box"]))
        overlap = [(repair["component_id"], previous["component_id"])
                   for repair in unresolved for previous in passing
                   if _intersects(repair["protected_core_box"], previous["protected_box"])]
        ocr_overlap = [(index, previous["component_id"]) for index, ocr in enumerate(ocr_cores)
                       for previous in passing if _intersects(ocr, previous["protected_box"])]
        if overlap or ocr_overlap:
            raise ValueError("Selected plan violates repair/passing/OCR protected ownership.")
        repair_envelope_checks = {row["component_id"]: _inside(row["protected_core_box"], envelopes[row["component_id"]])
                                  for row in unresolved}
        passing_envelope_checks = {row["component_id"]: _inside(row["box"], envelopes[row["component_id"]])
                                   for row in passing}
        if not all(repair_envelope_checks.values()) or not all(passing_envelope_checks.values()):
            raise ValueError("Selected repair core or passing native box is outside its source adaptation envelope.")
        proof.update(joint_safe_plan=True, all_source_components_selected_exactly_once=True,
                     selected_component_count=len(chosen), repair_component_count=len(unresolved),
                     passing_component_count=len(passing),
                     selected_extra_repair_components=[row["component_id"] for row in unresolved if row["component_id"] not in mandatory],
                     repair_passing_overlap_pairs=overlap, ocr_passing_overlap_pairs=ocr_overlap,
                     selected_protected_boxes={row["component_id"]: row["box"] if row["planner_repair"] else row["planner_protected_box"] for row in chosen},
                     no_passing_native_pixels_covered=True,
                     repair_core_containment_by_component=repair_envelope_checks,
                     passing_native_box_containment_by_component=passing_envelope_checks,
                     every_proposed_surface_override_inside_allowed_envelope=True,
                     minimum_additional_repairs_verified=(not any(row["component_id"] not in mandatory for row in unresolved)
                         or proof["solver_phases"][-1].get("optimization", {}).get("optimal_solution_proven", False)),
                     palette_or_content_changes_proposed=False,
                     guarantee="A CPU geometry plan only. Observe the seeded cores and run native reflow, Chromium geometry, OCR, and independent contrast validation after editing.")
        return dict(status="planned", unresolved=unresolved, passing=passing,
                    narrow_gap_candidates=narrow_paper_gap_candidates(unresolved,passing,width,height),
                    surface_overrides=overrides, ocr_targets=ocr_rows, proof=proof)
    except Exception as error:
        rejected["reason"] = "invalid_or_unplannable_rescue_geometry"
        proof.update(joint_safe_plan=False, error=str(error), error_type=type(error).__name__)
        return rejected
