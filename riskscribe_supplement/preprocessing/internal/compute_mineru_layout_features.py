#!/usr/bin/env python
"""Compute layout features from combined MinerU layout detections.

Input:
    mineru_layout_only_combined.json from combine_mineru_layout_json.py

Outputs:
    mineru_layout_features.json
    mineru_layout_document_features.csv
    mineru_layout_block_positions.csv
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


CELL_ORDER_2X3 = [
    "top_left",
    "top_right",
    "middle_left",
    "middle_right",
    "bottom_left",
    "bottom_right",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compute MinerU layout summary and position features."
    )
    parser.add_argument(
        "--input",
        default="mineru_layout_only_combined.json",
        help="Combined MinerU layout JSON.",
    )
    parser.add_argument(
        "--output-json",
        default="mineru_layout_features.json",
        help="Feature JSON output path.",
    )
    parser.add_argument(
        "--document-csv",
        default="mineru_layout_document_features.csv",
        help="Document-level CSV output path.",
    )
    parser.add_argument(
        "--block-csv",
        default="mineru_layout_block_positions.csv",
        help="Block-level CSV output path.",
    )
    parser.add_argument(
        "--min-area-fraction",
        type=float,
        default=0.0,
        help="Optional filter: ignore blocks smaller than this normalized area.",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=None,
        help="Optional filter: ignore blocks with score below this value.",
    )
    parser.add_argument(
        "--exclude-types",
        default="ocr_text",
        help=(
            "Comma-separated block labels to exclude. Default excludes OCR line-level "
            "text so features use major layout blocks."
        ),
    )
    parser.add_argument(
        "--include-types",
        default=None,
        help="Optional comma-separated allow-list of block labels to keep.",
    )
    return parser.parse_args()


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def normalize_bbox(det: dict[str, Any]) -> list[float] | None:
    """Return normalized [x1, y1, x2, y2] in [0, 1]."""
    bbox_norm = det.get("bbox_norm_xyxy")
    if isinstance(bbox_norm, list) and len(bbox_norm) == 4:
        try:
            x1, y1, x2, y2 = [float(v) for v in bbox_norm]
            return [clamp01(x1), clamp01(y1), clamp01(x2), clamp01(y2)]
        except (TypeError, ValueError):
            pass

    bbox = det.get("bbox")
    page_info = det.get("page_info") or {}
    width = page_info.get("width")
    height = page_info.get("height")
    if not isinstance(bbox, list) or len(bbox) != 4 or not width or not height:
        return None

    try:
        x1, y1, x2, y2 = [float(v) for v in bbox]
        width = float(width)
        height = float(height)
    except (TypeError, ValueError):
        return None

    if width <= 0 or height <= 0:
        return None
    return [clamp01(x1 / width), clamp01(y1 / height), clamp01(x2 / width), clamp01(y2 / height)]


def bbox_area(rect: list[float]) -> float:
    x1, y1, x2, y2 = rect
    return max(0.0, x2 - x1) * max(0.0, y2 - y1)


def bbox_center(rect: list[float]) -> list[float]:
    x1, y1, x2, y2 = rect
    return [(x1 + x2) / 2.0, (y1 + y2) / 2.0]


def rect_union_area(rects: list[list[float]]) -> float:
    """Exact union area for axis-aligned rectangles in normalized coordinates."""
    valid_rects = [r for r in rects if bbox_area(r) > 0]
    if not valid_rects:
        return 0.0

    xs = sorted({coord for r in valid_rects for coord in (r[0], r[2])})
    ys = sorted({coord for r in valid_rects for coord in (r[1], r[3])})
    area = 0.0

    for xi in range(len(xs) - 1):
        x_left, x_right = xs[xi], xs[xi + 1]
        if x_right <= x_left:
            continue
        x_mid = (x_left + x_right) / 2.0
        for yi in range(len(ys) - 1):
            y_top, y_bottom = ys[yi], ys[yi + 1]
            if y_bottom <= y_top:
                continue
            y_mid = (y_top + y_bottom) / 2.0
            if any(r[0] <= x_mid <= r[2] and r[1] <= y_mid <= r[3] for r in valid_rects):
                area += (x_right - x_left) * (y_bottom - y_top)
    return area


def cell_name(row: int, col: int) -> str:
    return CELL_ORDER_2X3[row * 2 + col]


def primary_cell(rect: list[float]) -> str:
    cx, cy = bbox_center(rect)
    col = min(1, int(cx * 2))
    row = min(2, int(cy * 3))
    return cell_name(row, col)


def coverage_cells(rect: list[float]) -> tuple[list[str], list[int]]:
    x1, y1, x2, y2 = rect
    cells: list[str] = []
    vector: list[int] = []
    for row in range(3):
        cell_y1 = row / 3.0
        cell_y2 = (row + 1) / 3.0
        for col in range(2):
            cell_x1 = col / 2.0
            cell_x2 = (col + 1) / 2.0
            overlaps = min(x2, cell_x2) > max(x1, cell_x1) and min(y2, cell_y2) > max(y1, cell_y1)
            vector.append(1 if overlaps else 0)
            if overlaps:
                cells.append(cell_name(row, col))
    return cells, vector


def block_label(det: dict[str, Any]) -> str:
    return str(det.get("label") or det.get("type") or det.get("category") or "unknown")


def passes_filters(det: dict[str, Any], area_fraction: float, min_area: float, min_score: float | None) -> bool:
    if area_fraction < min_area:
        return False
    if min_score is not None:
        score = det.get("score")
        try:
            if score is None or float(score) < min_score:
                return False
        except (TypeError, ValueError):
            return False
    return True


def count_by_type(blocks: list[dict[str, Any]]) -> dict[str, int]:
    return dict(Counter(block["type"] for block in blocks))


def area_sum_by_type(blocks: list[dict[str, Any]]) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for block in blocks:
        totals[block["type"]] += block["area_fraction"]
    return dict(totals)


def area_union_by_type(blocks: list[dict[str, Any]]) -> dict[str, float]:
    grouped: dict[str, list[list[float]]] = defaultdict(list)
    for block in blocks:
        grouped[block["type"]].append(block["bbox_norm_xyxy"])
    return {label: rect_union_area(rects) for label, rects in grouped.items()}


def dominant_type(area_by_type: dict[str, float]) -> str | None:
    if not area_by_type:
        return None
    return max(area_by_type.items(), key=lambda item: item[1])[0]


def page_aspect_ratio(blocks: list[dict[str, Any]]) -> float | None:
    for block in blocks:
        page_info = block.get("page_info") or {}
        width = page_info.get("width")
        height = page_info.get("height")
        try:
            width = float(width)
            height = float(height)
        except (TypeError, ValueError):
            continue
        if height > 0:
            return width / height
    return None


def write_document_csv(path: Path, rows: list[dict[str, Any]], labels: list[str]) -> None:
    fieldnames = [
        "document_id",
        "page_count",
        "major_block_count",
        "dominant_type_by_area",
        "dominant_type_by_count",
        "page_aspect_ratio_first",
    ]
    for label in labels:
        fieldnames.append(f"count_{label}")
    for label in labels:
        fieldnames.append(f"area_fraction_sum_{label}")
    for label in labels:
        fieldnames.append(f"area_fraction_union_{label}")

    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in fieldnames})


def write_block_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fieldnames = [
        "document_id",
        "page_index",
        "block_index",
        "type",
        "score",
        "x1_norm",
        "y1_norm",
        "x2_norm",
        "y2_norm",
        "cx_norm",
        "cy_norm",
        "area_fraction",
        "primary_cell",
        "coverage_cells",
        "coverage_vector_2x3",
    ]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in fieldnames})


def main() -> None:
    args = parse_args()
    input_path = Path(args.input)
    data = json.loads(input_path.read_text(encoding="utf-8"))
    detections = data.get("detections", [])
    if not isinstance(detections, list):
        raise SystemExit("Input JSON does not contain a detections list.")

    exclude_types = {item.strip() for item in args.exclude_types.split(",") if item.strip()}
    include_types = None
    if args.include_types:
        include_types = {item.strip() for item in args.include_types.split(",") if item.strip()}

    block_rows: list[dict[str, Any]] = []
    for idx, det in enumerate(detections):
        if not isinstance(det, dict):
            continue
        label = block_label(det)
        if include_types is not None and label not in include_types:
            continue
        if label in exclude_types:
            continue
        rect = normalize_bbox(det)
        if rect is None:
            continue
        area_fraction = bbox_area(rect)
        if not passes_filters(det, area_fraction, args.min_area_fraction, args.min_score):
            continue
        cx, cy = bbox_center(rect)
        cells, vector = coverage_cells(rect)
        block_rows.append(
            {
                "document_id": det.get("document_id"),
                "page_index": det.get("page_index", 0),
                "block_index": det.get("det_index", idx),
                "type": label,
                "score": det.get("score"),
                "bbox_norm_xyxy": rect,
                "x1_norm": rect[0],
                "y1_norm": rect[1],
                "x2_norm": rect[2],
                "y2_norm": rect[3],
                "cx_norm": cx,
                "cy_norm": cy,
                "area_fraction": area_fraction,
                "primary_cell": primary_cell(rect),
                "coverage_cells": cells,
                "coverage_vector_2x3": vector,
                "page_info": det.get("page_info"),
                "raw": det.get("raw", det),
            }
        )

    blocks_by_doc: dict[str, list[dict[str, Any]]] = defaultdict(list)
    blocks_by_page: dict[tuple[str, Any], list[dict[str, Any]]] = defaultdict(list)
    for block in block_rows:
        document_id = str(block["document_id"])
        blocks_by_doc[document_id].append(block)
        blocks_by_page[(document_id, block["page_index"])].append(block)

    page_features: list[dict[str, Any]] = []
    for (document_id, page_index), blocks in sorted(blocks_by_page.items()):
        counts = count_by_type(blocks)
        area_sum = area_sum_by_type(blocks)
        area_union = area_union_by_type(blocks)
        page_features.append(
            {
                "document_id": document_id,
                "page_index": page_index,
                "major_block_count": len(blocks),
                "count_by_type": counts,
                "area_fraction_sum_by_type": area_sum,
                "area_fraction_union_by_type": area_union,
                "dominant_type_by_area": dominant_type(area_union),
                "dominant_type_by_count": dominant_type({k: float(v) for k, v in counts.items()}),
                "page_aspect_ratio": page_aspect_ratio(blocks),
            }
        )

    all_labels = sorted({block["type"] for block in block_rows})
    document_features: list[dict[str, Any]] = []
    for document_id, blocks in sorted(blocks_by_doc.items()):
        page_count = len({block["page_index"] for block in blocks})
        counts = count_by_type(blocks)
        area_sum = area_sum_by_type(blocks)
        area_union = area_union_by_type(blocks)
        dominant_area = dominant_type(area_union)
        dominant_count = dominant_type({k: float(v) for k, v in counts.items()})
        row: dict[str, Any] = {
            "document_id": document_id,
            "page_count": page_count,
            "major_block_count": len(blocks),
            "count_by_type": counts,
            "area_fraction_sum_by_type": area_sum,
            "area_fraction_union_by_type": area_union,
            "dominant_type_by_area": dominant_area,
            "dominant_type_by_count": dominant_count,
            "page_aspect_ratio_first": page_aspect_ratio(blocks),
        }
        for label in all_labels:
            row[f"count_{label}"] = counts.get(label, 0)
            row[f"area_fraction_sum_{label}"] = area_sum.get(label, 0.0)
            row[f"area_fraction_union_{label}"] = area_union.get(label, 0.0)
        document_features.append(row)

    output = {
        "schema": "mineru_layout_features_v1",
        "input": str(input_path),
        "normalization": {
            "coordinate_rule": "x_norm = x / page_width; y_norm = y / page_height",
            "area_rule": "area_fraction = (x2_norm - x1_norm) * (y2_norm - y1_norm)",
            "grid": {
                "columns": 2,
                "rows": 3,
                "cell_order": CELL_ORDER_2X3,
                "primary_cell_rule": "assign by normalized bbox center point",
                "coverage_rule": "coverage_vector_2x3 marks every grid cell overlapped by the normalized bbox",
            },
        },
        "filters": {
            "min_area_fraction": args.min_area_fraction,
            "min_score": args.min_score,
            "exclude_types": sorted(exclude_types),
            "include_types": sorted(include_types) if include_types is not None else None,
        },
        "document_features": document_features,
        "page_features": page_features,
        "block_features": block_rows,
    }

    output_json = Path(args.output_json)
    document_csv = Path(args.document_csv)
    block_csv = Path(args.block_csv)
    output_json.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    write_document_csv(document_csv, document_features, all_labels)
    write_block_csv(block_csv, block_rows)

    print(f"Wrote {output_json}")
    print(f"Wrote {document_csv}")
    print(f"Wrote {block_csv}")
    print(f"Documents: {len(document_features)}")
    print(f"Blocks: {len(block_rows)}")
    print(f"Types: {', '.join(all_labels)}")


if __name__ == "__main__":
    main()
