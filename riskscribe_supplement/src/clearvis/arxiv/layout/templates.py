"""Compile conservative, traceable rectangle arrangements from frozen LayoutBank.

This is a NEW RiskScribe adaptation, not a replay of LayoutBank classification.
It reads the accepted body rectangles; positive projection gaps establish nested
rows/columns. Inseparable rectangles become one macro slot. Adjacent subtree
groups may be collapsed to at most eight slots, preserving every source box.
No original text, artwork, semantic grouping, or typography is copied. Slots
have geometric role hints, not confirmed semantic identities or capacities.

Supported subset: separable rectangular body compositions with 3--8 macro
slots from the five supported frozen organizations. Unknown is an abstention.
Illustration-centered sources require a detected central visual matching the
frozen scaffold; that visual remains an independent chart-bound anchor with
source left/right annotation relations. This transfers geometry, not source
artwork, and does not certify a generated illustration/category. The prototype
thresholds below are declared design choices, not empirically validated rules.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from copy import deepcopy
from pathlib import Path

COMPILER_VERSION = "riskscribe_reference_adapter_v2_five_organizations"
SUPPORTED_ORGANIZATIONS = ("regular_columns", "mixed_sections", "text_visual_composition",
                           "repeated_panels_grid", "illustration_centered_composition")
CENTRAL_SCAFFOLD_MIN_IOU = 0.80
MIN_SLOTS = 3
MAX_SLOTS = 8
MIN_GAP_FRACTION = 0.003


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      allow_nan=False, separators=(",", ":"))


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _bounds(boxes):
    return [min(b["bbox"][0] for b in boxes), min(b["bbox"][1] for b in boxes),
            max(b["bbox"][2] for b in boxes), max(b["bbox"][3] for b in boxes)]


def _role(boxes):
    roles = {b["role"] for b in boxes}
    return next(iter(roles)) if len(roles) == 1 else "flex"


def _leaf(boxes, reason):
    return {"kind": "slot", "_boxes": boxes, "_bbox": _bounds(boxes),
            "role": _role(boxes), "grouping_reason": reason}


def _projection_groups(boxes, axis, min_gap):
    ordered = sorted(boxes, key=lambda b: (b["bbox"][axis], b["bbox"][axis + 2],
                                          b["body_box_index"]))
    groups = [[ordered[0]]]
    right = ordered[0]["bbox"][axis + 2]
    gaps = []
    for box in ordered[1:]:
        if box["bbox"][axis] - right >= min_gap:
            gaps.append(box["bbox"][axis] - right)
            groups.append([])
        groups[-1].append(box)
        right = max(right, box["bbox"][axis + 2])
    return groups, gaps


def _slice(boxes, body, root_axis=None):
    if len(boxes) == 1:
        return _leaf(boxes, "one_accepted_body_rectangle")
    bounds = _bounds(boxes)
    options = []
    for axis in (0, 1):
        gap_floor = MIN_GAP_FRACTION * (body[axis + 2] - body[axis])
        groups, gaps = _projection_groups(boxes, axis, gap_floor)
        if len(groups) > 1:
            strength = sum(gaps) / (bounds[axis + 2] - bounds[axis])
            # Root track preference only breaks close geometric choices.
            score = strength + (0.05 if root_axis == axis else 0.0)
            options.append((score, -axis, axis, groups, gaps))
    if not options:
        return _leaf(boxes, "inseparable_projection_group")
    _, _, axis, groups, gaps = max(options, key=lambda x: (x[0], x[1]))
    return {"kind": "hstack" if axis == 0 else "vstack", "_bbox": bounds,
            "_boxes": boxes, "source_gap_spans": gaps,
            "children": [_slice(group, body) for group in groups]}


def _leaves(tree):
    if tree["kind"] == "slot":
        return [tree]
    return [leaf for child in tree["children"] for leaf in _leaves(child)]


def _collapse(tree, body, adaptations, target_slots=MAX_SLOTS, protected_body_indices=()):
    """Merge only adjacent siblings; never invent a cross-gutter arrangement."""
    while len(_leaves(tree)) > target_slots:
        candidates = []
        excess = len(_leaves(tree)) - target_slots

        def visit(node, path):
            if node["kind"] == "slot":
                return
            children = node["children"]
            for i, (left, right) in enumerate(zip(children, children[1:])):
                reduction = len(_leaves(left)) + len(_leaves(right)) - 1
                if reduction > excess:
                    continue
                boxes = left["_boxes"] + right["_boxes"]
                if any(b["body_box_index"] in protected_body_indices for b in boxes):
                    continue
                b = _bounds(boxes)
                area = (b[2] - b[0]) * (b[3] - b[1])
                score = area * (2 if _role(boxes) == "flex" else 1)
                candidates.append((score, reduction, path, i, node, boxes))
            for i, child in enumerate(children):
                visit(child, path + (i,))

        visit(tree, ())
        if not candidates:
            # Binary trees always offer deepest sibling leaves. This guard
            # converts unexpected structure to an explicit rejection.
            raise ValueError("no_adjacent_merge_within_slot_budget")
        _, _, path, i, parent, boxes = min(candidates, key=lambda c: c[:4])
        parent["children"][i:i + 2] = [_leaf(boxes, "adjacent_subtree_merge")]
        adaptations.append({"operation": "merge_adjacent_reference_regions",
                            "tree_path": list(path), "child_offset": i,
                            "body_box_indices": sorted(b["body_box_index"] for b in boxes)})


def _anchor(bounds, body):
    x, y, x2, y2 = bounds
    bx, by, bx2, by2 = body
    return [round((x - bx) / (bx2 - bx), 10), round((y - by) / (by2 - by), 10),
            round((x2 - x) / (bx2 - bx), 10), round((y2 - y) / (by2 - by), 10)]


def _export_tree(node, body, slots):
    anchor = _anchor(node["_bbox"], body)
    if node["kind"] == "slot":
        slot = {"kind": "slot", "slot_id": f"slot_{len(slots) + 1:02d}",
                "role": node["role"], "anchor": anchor,
                "source_bbox_xyxy": node["_bbox"],
                "grouping_reason": node["grouping_reason"],
                "source_boxes": deepcopy(sorted(node["_boxes"], key=lambda b: b["body_box_index"]))}
        slots.append(deepcopy(slot))
        return slot
    axis = 0 if node["kind"] == "hstack" else 1
    spans = [c["_bbox"][axis + 2] - c["_bbox"][axis] for c in node["children"]]
    total = sum(spans)
    return {"kind": node["kind"], "anchor": anchor,
            "weights": [round(v / total, 10) for v in spans],
            "children": [_export_tree(c, body, slots) for c in node["children"]]}


def _iou(a, b):
    intersection = max(0., min(a[2], b[2]) - max(a[0], b[0])) * max(0., min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - intersection
    return intersection / union if union > 0 else 0.


def _central_source_match(record, boxes, tree):
    """Require a detected visual that independently matches frozen v8 scaffold evidence."""
    scaffolds = [g for g in record.get("v8_selected_geometry", [])
                 if g.get("role") == "central_illustration_scaffold"]
    if len(scaffolds) != 1:
        return None, "one_frozen_central_scaffold_required"
    scaffold = scaffolds[0]
    matches = sorted([( _iou(scaffold["bbox_xyxy"], b["bbox"]), b["body_box_index"], b)
                      for b in boxes if b["role"] == "visual"], key=lambda x: (-x[0], x[1]))
    if not matches or matches[0][0] < CENTRAL_SCAFFOLD_MIN_IOU:
        return None, "central_scaffold_has_no_matching_detected_body_visual"
    overlap, index, box = matches[0]
    slot = next(s for s in _leaves(tree) if any(b["body_box_index"] == index for b in s["_boxes"]))
    if len(slot["_boxes"]) != 1:
        return None, "central_visual_not_separable_from_overlapping_annotation_rectangles"
    return {"body_box_index": index, "scaffold": deepcopy(scaffold),
            "source_bbox_xyxy": list(box["bbox"]), "scaffold_visual_iou": overlap}, None


def _central_contract(info, tree, slots):
    """Bind the retained central rectangle to a chart and retain side relationships."""
    center = next(s for s in slots if any(b["body_box_index"] == info["body_box_index"] for b in s["source_boxes"]))
    for leaf in _leaves(tree) + slots:
        if leaf["slot_id"] == center["slot_id"]:
            leaf["required_kind"] = "chart"
            leaf["structural_role"] = "retained_central_visual_anchor"
    c = center["source_bbox_xyxy"]
    relations = []
    for slot in slots:
        if slot["slot_id"] == center["slot_id"]:
            continue
        b = slot["source_bbox_xyxy"]
        if b[2] <= c[0] + 1e-9:
            relation = "left_of"
        elif b[0] >= c[2] - 1e-9:
            relation = "right_of"
        elif b[3] <= c[1] + 1e-9:
            relation = "above"
        elif b[1] >= c[3] - 1e-9:
            relation = "below"
        else:
            continue
        relations.append({"slot_id": slot["slot_id"], "relation": relation,
                          "contains_source_text": any(b["role"] == "text" for b in slot["source_boxes"])})
    supported_sides = {r["relation"] for r in relations if r["contains_source_text"]}
    if not {"left_of", "right_of"} <= supported_sides:
        return None
    return {"central_slot_id": center["slot_id"], "central_body_box_index": info["body_box_index"],
            "source_scaffold": info["scaffold"], "source_visual_bbox_xyxy": info["source_bbox_xyxy"],
            "scaffold_visual_iou": info["scaffold_visual_iou"], "relations": relations,
            "permitted_semantic_edit": "Replace the source central illustration with a supplied chart while retaining its independent anchor and surrounding side relations.",
            "source_artwork_reused": False, "generated_illustration_claimed": False,
            "generated_category_certified": False}


def compile_reference(record, retrieval, descriptor, target_slots=None):
    """Return (template, rejection_reason); perform no semantic certification."""
    organization = record.get("organization_type", "unknown")
    if organization not in SUPPORTED_ORGANIZATIONS:
        return None, "unknown_is_abstention_not_a_supported_structural_category"
    illustration = organization == "illustration_centered_composition"
    if target_slots is not None and (not illustration or target_slots not in range(MIN_SLOTS, MAX_SLOTS+1)):
        return None, "unsupported_target_slot_count"
    index = {}
    for box in retrieval["boxes"]:
        index.setdefault(box.get("block_index"), []).append(box)
    boxes = []
    omissions = []
    for i, box in enumerate(record.get("body_boxes", [])):
        family = box.get("family")
        if family not in {"text", "visual", "data"}:
            omissions.append({"body_box_index": i, "reason": "noncontent_detector_family",
                              "family": family, "block_index": box.get("block_index")})
            continue
        bbox = box.get("bbox_xyxy", [])
        if (len(bbox) != 4 or not all(isinstance(v, (float, int)) and math.isfinite(v) for v in bbox)
                or bbox[2] <= bbox[0] or bbox[3] <= bbox[1]
                or min(bbox) < -1e-7 or max(bbox) > 1 + 1e-7):
            return None, "invalid_source_body_geometry"
        matched = index.get(box.get("block_index"), [])
        boxes.append({"body_box_index": i, "block_index": box.get("block_index"),
                      "element_indices": [b["element_index"] for b in matched],
                      "source_indices": box.get("source_indices", [box.get("block_index")]),
                      "type": box.get("type"), "family": family,
                      "role": "text" if family == "text" else "visual",
                      "bbox": list(bbox), "merged": bool(box.get("merged")),
                      "children": deepcopy(box.get("children", [])),
                      "retrieval_match_status": "matched_block_index" if matched else "analytical_only"})
    if len(boxes) < MIN_SLOTS:
        return None, "fewer_than_three_body_rectangles"
    body = _bounds(boxes)
    preferred_axis = 0 if organization == "regular_columns" and (record.get("track_count") or 0) > 1 else None
    tree = _slice(boxes, body, preferred_axis)
    initial_count = len(_leaves(tree))
    if initial_count < MIN_SLOTS:
        return None, "fewer_than_three_separable_macro_regions"
    adaptations = []
    central_info = None
    if illustration:
        central_info, reason = _central_source_match(record, boxes, tree)
        if central_info is None:
            return None, reason
        if target_slots is not None and initial_count < target_slots:
            return None, "insufficient_separable_regions_for_requested_slot_count"
    try:
        _collapse(tree, body, adaptations, target_slots or MAX_SLOTS,
                  (central_info["body_box_index"],) if central_info else ())
    except ValueError:
        return None, "protected_central_visual_prevents_requested_slot_count"
    slots = []
    exported = _export_tree(tree, body, slots)
    central_contract = _central_contract(central_info, exported, slots) if central_info else None
    if illustration and central_contract is None:
        return None, "central_visual_requires_separable_text_on_both_sides"
    # Source area is a weak geometric prior only, never a measured capacity.
    aspect = descriptor["measurements"].get("page_aspect_ratio")
    if not isinstance(aspect, (float, int)) or not math.isfinite(aspect) or aspect <= 0:
        return None, "invalid_page_aspect_ratio"
    template = {
        "id": (f"{record['audit_id']}__central_visual_n{len(slots)}_v2" if illustration else f"{record['audit_id']}__body_slices_v2"), "reference_id": record["audit_id"],
        "schema": COMPILER_VERSION, "organization": organization,
        "category_source": "frozen structure_records.json organization_type; never relabeled by RiskScribe",
        "central_visual_contract": central_contract,
        "generated_category_certified": False,
        "parent_category": record.get("parent_category"), "aspect_ratio": aspect,
        "source_body_aspect_ratio": aspect * (body[2] - body[0]) / (body[3] - body[1]),
        "source_body_bbox_xyxy": body, "tree": exported, "slots": slots,
        "source_hashes": {key: record.get(key) or retrieval.get(key) for key in
                          ("original_sha256", "analysis_artwork_sha256", "source_sha256", "layout_sha256")},
        "source_document_key": record.get("document_key"), "source_domain": record.get("domain"),
        "source_split": record.get("split"), "source_artwork_path": record.get("analysis_artwork_path"),
        "source_structural_schema": record.get("schema"),
        "structure_evidence": {key: deepcopy(record.get(key)) for key in
                               ("track_count", "section_count", "panel_slot_count", "body_bbox", "sections", "v8_selected_geometry")},
        "source_uncertainty": deepcopy(record.get("uncertainty", [])),
        "source_quality_flags": deepcopy(record.get("quality_flags", [])),
        "source_body_box_count": len(record.get("body_boxes", [])),
        "retained_source_box_count": len(boxes), "omitted_source_boxes": omissions,
        "initial_macro_slot_count": initial_count, "adaptations": adaptations,
        "quality_notes": ["Automatically derived geometry; no manual template certification.",
                          "Text and visual roles are detector-family hints, not semantic identities.",
                          "Source rectangle gaps and spans define topology; content capacity is measured later.",
                          "Mixed/overlapping inseparable source regions become flex slots.",
                          "No source artwork or source text is transferred to the output."]}
    if central_contract:
        template["adaptations"].append({"operation": "central_illustration_to_chart_anchor",
                                        "central_body_box_index": central_contract["central_body_box_index"],
                                        "source_scaffold_visual_iou": central_contract["scaffold_visual_iou"]})
        template["quality_notes"].append("Illustration-centered is the verified source category. RiskScribe transfers central-anchor geometry to a chart; it does not generate an illustration or certify the new image category.")
    validate_template(template)
    return template, None


def validate_template(template):
    """Check source conservation and geometric consistency independently."""
    slots = template["slots"]
    if not MIN_SLOTS <= len(slots) <= MAX_SLOTS:
        raise ValueError("invalid_compiled_slot_count")
    seen = []
    for slot in slots:
        x, y, w, h = slot["anchor"]
        if min(x, y) < -1e-8 or min(w, h) <= 0 or x + w > 1 + 1e-8 or y + h > 1 + 1e-8:
            raise ValueError("invalid_normalized_anchor")
        seen.extend(b["body_box_index"] for b in slot["source_boxes"])
    if len(seen) != template["retained_source_box_count"] or len(set(seen)) != len(seen):
        raise ValueError("source_box_lost_or_duplicated")
    for i, a in enumerate(slots):
        ax, ay, aw, ah = a["anchor"]
        for b in slots[i + 1:]:
            bx, by, bw, bh = b["anchor"]
            if min(ax + aw, bx + bw) - max(ax, bx) > 1e-8 and min(ay + ah, by + bh) - max(ay, by) > 1e-8:
                raise ValueError("compiled_macro_slots_overlap")


def compile_bank(bank_dir, out_path=None):
    """Read frozen artifacts; write a list plus .audit.json beside out_path."""
    bank = Path(bank_dir)
    inputs = {"structure": bank / "structure_records.json",
              "retrieval": bank / "retrieval/retrieval_documents.json",
              "descriptors": bank / "retrieval/descriptive_documents.json",
              "freeze": bank / "method_freeze.json"}
    loaded = {key: json.loads(path.read_text()) for key, path in inputs.items()}
    by_id = {key: {r["audit_id"]: r for r in loaded[key]} for key in ("structure", "retrieval", "descriptors")}
    for key, rows in by_id.items():
        if len(rows) != len(loaded[key]):
            raise ValueError(f"duplicate_audit_id:{key}")
    if not (set(by_id["structure"]) == set(by_id["retrieval"]) == set(by_id["descriptors"])):
        raise ValueError("frozen_artifact_id_sets_differ")
    templates = []
    rejected = []
    variant_rejections = []
    for audit_id in sorted(by_id["structure"]):
        record = by_id["structure"][audit_id]
        targets = range(MIN_SLOTS, MAX_SLOTS+1) if record["organization_type"] == "illustration_centered_composition" else [None]
        accepted = {}
        reasons = []
        for target in targets:
            template, reason = compile_reference(record, by_id["retrieval"][audit_id],
                                                 by_id["descriptors"][audit_id], target)
            if template:
                accepted[template["id"]] = template
            else:
                reasons.append(reason)
                if target is not None:
                    variant_rejections.append({"reference_id": audit_id, "target_slots": target, "reason": reason})
        if accepted:
            templates.extend(accepted[k] for k in sorted(accepted))
        else:
            rejected.append({"reference_id": audit_id, "reason": reasons[0], "all_reasons": sorted(set(reasons))})
    payload = _canonical(templates)
    audit = {"schema": COMPILER_VERSION, "source_bank": str(bank.resolve()),
             "input_sha256": {key: _sha(path) for key, path in inputs.items()},
             "source_count": len(by_id["structure"]), "compiled_count": len(templates),
             "compiled_reference_count": len({t["reference_id"] for t in templates}),
             "supported_organizations": list(SUPPORTED_ORGANIZATIONS),
             "source_organization_counts": dict(sorted(Counter(r["organization_type"] for r in by_id["structure"].values()).items())),
             "reference_organization_counts": {org: len({t["reference_id"] for t in templates if t["organization"] == org}) for org in SUPPORTED_ORGANIZATIONS},
             "slot_counts_by_organization": {org: dict(sorted(Counter(len(t["slots"]) for t in templates if t["organization"] == org).items())) for org in SUPPORTED_ORGANIZATIONS},
             "central_variant_rejections": variant_rejections,
             "rejected_count": len(rejected), "rejections": rejected,
             "rejection_counts": dict(sorted(Counter(r["reason"] for r in rejected).items())),
             "organization_counts": dict(sorted(Counter(t["organization"] for t in templates).items())),
             "slot_counts": dict(sorted(Counter(len(t["slots"]) for t in templates).items())),
             "parameters": {"minimum_slots": MIN_SLOTS, "maximum_slots": MAX_SLOTS,
                            "minimum_gap_fraction_of_body_axis": MIN_GAP_FRACTION,
                            "central_scaffold_minimum_iou": CENTRAL_SCAFFOLD_MIN_IOU},
             "templates_sha256": hashlib.sha256(payload.encode()).hexdigest(),
             "manual_certification": False,
             "claim_scope": "Prototype geometry adapter; capacity and generated quality are unvalidated."}
    if out_path is not None:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload + "\n")
        out.with_suffix(".audit.json").write_text(json.dumps(audit, indent=2, sort_keys=True) + "\n")
    return templates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bank_dir", type=Path)
    parser.add_argument("out_path", type=Path)
    args = parser.parse_args()
    templates = compile_bank(args.bank_dir, args.out_path)
    print(json.dumps({"templates": len(templates), "output": str(args.out_path)}))


if __name__ == "__main__":
    main()
