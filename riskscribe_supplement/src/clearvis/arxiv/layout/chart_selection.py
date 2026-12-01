"""Deterministic chart-family selection from declared semantics and exact data.

This four-family prototype does not infer analytical intent from field names,
chart titles, chart-name words in prose, or a previous chart_type. Intent and
field semantics are explicit upstream inputs. A quoted chart constraint may
restrict eligible families separately. No rows are sorted, dropped or imputed.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import hashlib
import json
import math
from typing import NoReturn

SELECTOR_VERSION = "deterministic-chart-selection-v1"
CHART_TYPES = ("bar", "line", "scatter", "donut")
TASK_ORDER = {
    "trend": ("line", "bar"),
    "compare_values": ("bar", "line"),
    "relationship": ("scatter",),
    "part_to_whole": ("donut", "bar"),
    "deviation": ("bar", "line"),
}


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


class ChartSelectionError(ValueError):
    def __init__(self, code, message, **details):
        self.code, self.details = code, details
        super().__init__(message)

    def as_dict(self):
        return {"status": "REJECTED", "code": self.code, "message": str(self),
                "details": self.details, "selector_version": SELECTOR_VERSION}


def _fail(code, message, item_id=None, **details) -> NoReturn:
    raise ChartSelectionError(code, message, item_id=item_id, **details)


def _keys(obj, required, allowed, label, item_id):
    if not isinstance(obj, dict):
        _fail("INVALID_OBJECT", f"{label} must be an object", item_id)
    missing, unknown = set(required) - set(obj), set(obj) - set(allowed)
    if missing or unknown:
        _fail("INVALID_FIELDS", f"{label} has missing or unknown fields", item_id,
              missing=sorted(missing), unknown=sorted(unknown), field=label)


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except (OverflowError, TypeError):
        return False


def _validate_chart(item):
    iid = item.get("id")
    if "chart_type" in item or "chart_selection" in item:
        _fail("PRESELECTED_CHART_FORBIDDEN", "Raw requests must not contain a selected chart type", iid)
    intent, semantics = item.get("analytical_intent"), item.get("field_semantics")
    _keys(intent, {"task", "basis"}, {"task", "basis", "denominator", "complete_partition", "expected_total"}, "analytical_intent", iid)
    task = intent["task"]
    if not isinstance(task, str) or task not in TASK_ORDER or not _nonempty(intent["basis"]):
        _fail("UNKNOWN_OR_AMBIGUOUS_INTENT", "Declare one supported analytical task and its basis", iid)
    _keys(item.get("table"), {"columns", "rows"}, {"columns", "rows"}, "table", iid)
    columns, rows = item["table"]["columns"], item["table"]["rows"]
    if not isinstance(columns, list) or len(columns) < 2 or not isinstance(rows, list) or not rows:
        _fail("EMPTY_OR_INVALID_TABLE", "At least two columns and one exact data row are required", iid)
    names, ctypes = [], {}
    for column in columns:
        _keys(column, {"name", "type", "unit"}, {"name", "type", "unit"}, "column", iid)
        name = column["name"]
        if not _nonempty(name) or name in names or not isinstance(column["type"], str) or column["type"] not in {"number", "string"} or not isinstance(column["unit"], str):
            _fail("INVALID_COLUMN", "Column names must be unique and types must be number/string", iid)
        names.append(name)
        ctypes[name] = column["type"]
    _keys(semantics, names, names, "field_semantics", iid)
    for name in names:
        spec = semantics[name]
        _keys(spec, {"semantic_type"}, {"semantic_type", "order"}, f"field_semantics.{name}", iid)
        st = spec["semantic_type"]
        if not isinstance(st, str) or st not in {"quantitative", "temporal", "nominal", "ordinal"}:
            _fail("UNKNOWN_SEMANTIC_TYPE", "Unsupported field semantic_type", iid, field=name)
        if st == "quantitative" and ctypes[name] != "number":
            _fail("SEMANTIC_TYPE_MISMATCH", "Quantitative fields require numeric data", iid, field=name)
        if "order" in spec:
            order = spec["order"]
            if st not in {"temporal", "ordinal"} or not isinstance(order, list) or not order:
                _fail("INVALID_EXPLICIT_ORDER", "Only ordered fields accept a nonempty value order", iid, field=name)
            if any(isinstance(v, (dict, list, bool)) or v is None for v in order) or len(set(order)) != len(order):
                _fail("INVALID_EXPLICIT_ORDER", "Order values must be unique scalar labels", iid, field=name)
            if any(not (isinstance(v, str) or _number(v)) for v in order):
                _fail("INVALID_EXPLICIT_ORDER", "Order values must be finite numbers or strings", iid, field=name)
        if st == "ordinal" and "order" not in spec:
            _fail("ORDER_REQUIRED", "Ordinal fields require an explicit value order", iid, field=name)
        if st == "temporal" and ctypes[name] == "string" and "order" not in spec:
            _fail("ORDER_REQUIRED", "String time labels require an explicit chronological order", iid, field=name)
    for index, row in enumerate(rows):
        _keys(row, names, names, f"row[{index}]", iid)
        for name in names:
            value = row[name]
            if value is None:
                _fail("MISSING_VALUE", "Null values are not imputed", iid, row=index, field=name)
            if ctypes[name] == "number" and not _number(value):
                _fail("NONFINITE_OR_NONNUMERIC_VALUE", "Numeric cells must be finite and cannot be booleans", iid, row=index, field=name)
            if ctypes[name] == "string" and not _nonempty(value):
                _fail("INVALID_LABEL", "String cells must be nonempty strings", iid, row=index, field=name)
            if "order" in semantics[name] and value not in semantics[name]["order"]:
                _fail("UNDECLARED_ORDER_VALUE", "A data value is absent from the declared order", iid, row=index, field=name)
    enc = item.get("encoding")
    _keys(enc, {"x", "y"}, {"x", "y", "series", "orientation"}, "encoding", iid)
    bound = [enc[k] for k in ("x", "y", "series") if k in enc]
    if any(not isinstance(name, str) or name not in names for name in bound) or len(set(bound)) != len(bound):
        _fail("UNKNOWN_OR_DUPLICATE_ENCODING_FIELD", "Encoding fields must name distinct declared columns", iid)
    if "orientation" in enc and enc["orientation"] != "horizontal":
        _fail("UNSUPPORTED_ORIENTATION", "Only the horizontal bar orientation is implemented", iid)
    x, y, series = enc["x"], enc["y"], enc.get("series")
    if semantics[y]["semantic_type"] != "quantitative":
        _fail("QUANTITATIVE_Y_REQUIRED", "The value axis must be an explicitly quantitative field", iid)
    if series and semantics[series]["semantic_type"] != "nominal":
        _fail("NOMINAL_SERIES_REQUIRED", "Series groups must be explicitly nominal", iid)
    if "table_sha256" not in item or item["table_sha256"] != canonical_hash(item["table"]):
        _fail("TABLE_HASH_MISMATCH", "The exact table must match its declared checksum", iid)
    constraints = item.get("chart_constraints")
    allowed = list(CHART_TYPES)
    if constraints is not None:
        _keys(constraints, {"allowed_types", "basis"}, {"allowed_types", "basis"}, "chart_constraints", iid)
        allowed = constraints["allowed_types"]
        if (not isinstance(allowed, list) or not allowed or any(t not in CHART_TYPES for t in allowed)
                or len(set(allowed)) != len(allowed) or not _nonempty(constraints["basis"])):
            _fail("INVALID_CHART_CONSTRAINT", "Allowed families must be a unique supported list with an explicit basis", iid)
    ys = [row[y] for row in rows]
    try:
        y_total = math.fsum(ys)
        numeric_spans = [max(row[name] for row in rows) - min(row[name] for row in rows)
                         for name in names if ctypes[name] == "number"]
        if not math.isfinite(y_total) or not all(_number(span) for span in numeric_spans):
            raise OverflowError("Numeric sums or spans exceed finite rendering range")
    except OverflowError as exc:
        _fail("NUMERIC_RANGE_UNSUPPORTED", "Finite cells exceed supported finite aggregate/axis range", iid, reason=str(exc))
    if task == "part_to_whole":
        if not _nonempty(intent.get("denominator")) or intent.get("complete_partition") is not True:
            _fail("UNDECLARED_COMMON_WHOLE", "Declare one denominator and mutually exclusive, exhaustive parts", iid)
        if series or any(value < 0 for value in ys) or y_total <= 0:
            _fail("INVALID_PARTITION_VALUES", "A partition requires one series of nonnegative values with positive total", iid)
        if "expected_total" in intent:
            total = intent["expected_total"]
            if not _number(total) or total <= 0 or not math.isclose(y_total, total, rel_tol=1e-8, abs_tol=1e-6):
                _fail("PARTITION_TOTAL_MISMATCH", "The supplied parts do not sum to their declared total", iid)
    elif any(key in intent for key in ("denominator", "complete_partition", "expected_total")):
        _fail("PARTITION_METADATA_WITH_OTHER_TASK", "Partition declarations belong only to part_to_whole requests", iid)
    groups = defaultdict(list)
    for row in rows:
        groups[row[series] if series else "single"].append(row)
    ordered_x = semantics[x]["semantic_type"] in {"temporal", "ordinal"}
    if "order" in semantics[x]:
        order_map = {value: j for j, value in enumerate(semantics[x]["order"])}
        position = lambda row: order_map[row[x]]
    else:
        position = lambda row: row[x]
    sequences = [[position(row) for row in group] for group in groups.values()]
    unique_x = all(len({row[x] for row in group}) == len(group) for group in groups.values())
    monotonic = ordered_x and all(all(a < b for a, b in zip(seq, seq[1:])) for seq in sequences)
    return {"task": task, "allowed_types": allowed, "constrained": constraints is not None or "orientation" in enc,
            "horizontal_orientation_requested": "orientation" in enc,
            "row_count": len(rows), "series_count": len(groups), "unique_x_per_series": unique_x,
            "ordered_x": ordered_x, "strictly_increasing_x_per_series": monotonic,
            "minimum_rows_per_series": min(len(group) for group in groups.values()),
            "x_semantic_type": semantics[x]["semantic_type"], "y_semantic_type": semantics[y]["semantic_type"],
            "category_count": len({row[x] for row in rows}), "has_series_encoding": series is not None,
            "nonnegative_y": all(value >= 0 for value in ys), "positive_y_total": y_total > 0}


def select_chart(item):
    """Return a transparent decision; leave the input chart request untouched."""
    evidence = _validate_chart(item)
    task, candidates = evidence["task"], []
    for family in CHART_TYPES:
        reasons = []
        if family != "bar" and evidence["horizontal_orientation_requested"]:
            reasons.append("horizontal_orientation_is_supported_only_for_bars")
        if family not in evidence["allowed_types"]:
            reasons.append("excluded_by_explicit_chart_constraint")
        if family not in TASK_ORDER[task]:
            reasons.append("family_not_supported_for_declared_task")
        if family == "line":
            if not evidence["ordered_x"]:
                reasons.append("line_requires_declared_ordered_dimension")
            if not evidence["unique_x_per_series"]:
                reasons.append("duplicate_x_within_series")
            if not evidence["strictly_increasing_x_per_series"]:
                reasons.append("raw_rows_not_in_strict_chronological_or_declared_order")
            if evidence["minimum_rows_per_series"] < 2:
                reasons.append("line_requires_at_least_two_points_per_series")
        elif family == "bar":
            if evidence["has_series_encoding"]:
                reasons.append("grouped_or_stacked_bars_not_implemented")
            if not evidence["unique_x_per_series"]:
                reasons.append("bar_labels_must_be_unique")
            if task == "trend" and not evidence["strictly_increasing_x_per_series"]:
                reasons.append("trend_requires_preserved_order")
        elif family == "scatter":
            if evidence["x_semantic_type"] != "quantitative":
                reasons.append("scatter_requires_two_quantitative_measures_not_identifiers_or_time")
            if evidence["minimum_rows_per_series"] < 2:
                reasons.append("relationship_requires_at_least_two_points_per_series")
        elif family == "donut":
            if task != "part_to_whole":
                reasons.append("donut_requires_explicit_complete_common_whole")
            if evidence["has_series_encoding"]:
                reasons.append("donut_requires_one_series")
            if evidence["category_count"] > 6:
                reasons.append("donut_supports_at_most_six_parts_use_bar_alternative")
            if not evidence["unique_x_per_series"]:
                reasons.append("partition_labels_must_be_unique")
            if not evidence["nonnegative_y"] or not evidence["positive_y_total"]:
                reasons.append("donut_requires_nonnegative_positive_total")
        if family in {"line", "scatter"} and evidence["series_count"] > 6:
            reasons.append("at_most_six_distinguishable_series_supported")
        score = TASK_ORDER[task].index(family) if family in TASK_ORDER[task] else None
        candidates.append({"chart_type": family, "eligible": not reasons,
                           "preference_rank": score, "rejection_reasons": reasons})
    eligible = [c for c in candidates if c["eligible"]]
    if not eligible:
        _fail("NO_ELIGIBLE_CHART", "No implemented chart family satisfies the declared task, data, and constraints",
              item.get("id"), evidence=evidence, candidates=candidates)
    best = min(eligible, key=lambda c: (c["preference_rank"], CHART_TYPES.index(c["chart_type"])))
    return {"item_id": item["id"], "selected_type": best["chart_type"],
            "selection_reason": f"First eligible family for declared {task} task in frozen preference order.",
            "intent": deepcopy(item["analytical_intent"]), "evidence": evidence,
            "constraint": deepcopy(item.get("chart_constraints")), "candidates": candidates,
            "table_sha256": item["table_sha256"], "rows_changed": False,
            "tie_break": "preference_rank, then frozen family order bar/line/scatter/donut"}


def select_case(manifest):
    """Return (resolved_manifest, report), or a structured selection exception."""
    if not isinstance(manifest, dict) or "chart_selection" in manifest:
        _fail("RAW_MANIFEST_REQUIRED", "Expected one unresolved manifest without selection provenance")
    try:
        input_hash = canonical_hash(manifest)
    except (TypeError, ValueError) as exc:
        _fail("NONFINITE_OR_NONJSON_INPUT", "Manifest must be finite JSON data", reason=str(exc))
    unlocked = {k: v for k, v in manifest.items() if k != "content_manifest_sha256"}
    if canonical_hash(unlocked) != manifest.get("content_manifest_sha256"):
        _fail("MANIFEST_HASH_MISMATCH", "Raw content changed without explicit re-freezing")
    items = manifest.get("content")
    if not isinstance(items, list) or not items or any(not isinstance(i, dict) for i in items):
        _fail("INVALID_CONTENT", "Content must be a nonempty array of objects")
    ids = [i.get("id") for i in items]
    if any(not _nonempty(iid) for iid in ids) or len(set(ids)) != len(ids):
        _fail("INVALID_CONTENT_IDS", "Content IDs must be unique nonempty strings")
    if any(i.get("kind") not in {"chart", "text"} for i in items):
        _fail("UNKNOWN_CONTENT_KIND", "Only chart and text body requests are supported")
    decisions = [select_chart(item) for item in items if item["kind"] == "chart"]
    if not decisions:
        _fail("NO_CHART_REQUESTS", "This chart selection stage requires at least one chart request")
    report = {"schema_version": "1.0", "selector_version": SELECTOR_VERSION,
              "case_id": manifest.get("case_id"), "status": "SELECTED",
              "input_manifest_sha256": input_hash, "decisions": decisions,
              "decision_counts": {"total": len(decisions),
                                  "constrained": sum(d["evidence"]["constrained"] for d in decisions),
                                  "unconstrained": sum(not d["evidence"]["constrained"] for d in decisions)},
              "scope": "Deterministic eligibility and declared intent preferences, not learned optimality or semantic fact checking."}
    resolved = deepcopy(manifest)
    by_id = {d["item_id"]: d for d in decisions}
    for item in resolved["content"]:
        if item["kind"] != "chart":
            continue
        d = by_id[item["id"]]
        item["chart_type"] = d["selected_type"]
        item["chart_selection"] = {"version": SELECTOR_VERSION, "selected_type": d["selected_type"],
                                   "table_sha256": item["table_sha256"],
                                   "intent_task": item["analytical_intent"]["task"],
                                   "selection_reason": d["selection_reason"]}
    resolved["chart_selection"] = {"version": SELECTOR_VERSION, "input_manifest_sha256": input_hash,
                                   "raw_content_manifest_sha256": manifest["content_manifest_sha256"],
                                   "decision_report_sha256": canonical_hash(report)}
    resolved.pop("content_manifest_sha256", None)
    resolved["content_manifest_sha256"] = canonical_hash(resolved)
    return resolved, report
