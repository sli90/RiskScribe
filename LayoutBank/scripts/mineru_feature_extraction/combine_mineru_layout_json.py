#!/usr/bin/env python
"""Combine MinerU layout-only JSON outputs into one clustering-friendly file.

Default input:
    mineru_layout_only_outputs/**/**_layout.json

Default output:
    mineru_layout_only_combined.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Combine MinerU layout JSON files into one structured JSON file."
    )
    parser.add_argument(
        "--input-dir",
        default="mineru_layout_only_outputs",
        help="Folder containing MinerU layout-only output folders.",
    )
    parser.add_argument(
        "--output",
        default="mineru_layout_only_combined.json",
        help="Combined JSON output path.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def as_number(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_bbox(bbox: Any) -> list[float] | None:
    if isinstance(bbox, str):
        parts = bbox.replace(",", " ").split()
    elif isinstance(bbox, (list, tuple)):
        parts = bbox
    else:
        return None

    if len(parts) != 4:
        return None

    nums = [as_number(part) for part in parts]
    if any(num is None for num in nums):
        return None
    return [float(num) for num in nums]  # type: ignore[arg-type]


def bbox_features(bbox: Any, page_info: dict[str, Any] | None) -> dict[str, Any]:
    xyxy = normalize_bbox(bbox)
    if xyxy is None:
        return {
            "bbox": bbox,
            "bbox_xywh": None,
            "bbox_norm_xyxy": None,
            "area": None,
        }

    x1, y1, x2, y2 = xyxy
    width = max(0.0, x2 - x1)
    height = max(0.0, y2 - y1)
    area = width * height

    page_width = as_number((page_info or {}).get("width"))
    page_height = as_number((page_info or {}).get("height"))
    if page_width and page_height:
        bbox_norm = [x1 / page_width, y1 / page_height, x2 / page_width, y2 / page_height]
    else:
        bbox_norm = None

    return {
        "bbox": xyxy,
        "bbox_xywh": [x1, y1, width, height],
        "bbox_norm_xyxy": bbox_norm,
        "area": area,
    }


def extract_pages(raw: Any) -> list[dict[str, Any]]:
    """Return pages as dictionaries with page_index, page_info, and layout_dets."""
    if isinstance(raw, dict):
        if isinstance(raw.get("pages"), list):
            pages = []
            for i, page in enumerate(raw["pages"]):
                if not isinstance(page, dict):
                    pages.append({"page_index": i, "page_info": None, "layout_dets": []})
                    continue
                pages.append(
                    {
                        "page_index": page.get("page_index", i),
                        "page_info": page.get("page_info"),
                        "layout_dets": page.get("layout_dets", []),
                    }
                )
            return pages

        if isinstance(raw.get("layout_dets"), list):
            page_info = raw.get("page_info")
            page_index = 0
            if isinstance(page_info, dict) and page_info.get("page_no") is not None:
                page_index = page_info["page_no"]
            return [
                {
                    "page_index": page_index,
                    "page_info": page_info,
                    "layout_dets": raw.get("layout_dets", []),
                }
            ]

        return [{"page_index": 0, "page_info": raw.get("page_info"), "layout_dets": []}]

    if isinstance(raw, list):
        pages = []
        flat_dets = []
        for i, item in enumerate(raw):
            if isinstance(item, dict) and isinstance(item.get("layout_dets"), list):
                pages.append(
                    {
                        "page_index": item.get("page_index", i),
                        "page_info": item.get("page_info"),
                        "layout_dets": item.get("layout_dets", []),
                    }
                )
            elif isinstance(item, dict) and ("bbox" in item or "poly" in item):
                flat_dets.append(item)
        if pages:
            return pages
        return [{"page_index": 0, "page_info": None, "layout_dets": flat_dets}]

    return [{"page_index": 0, "page_info": None, "layout_dets": []}]


def find_related_file(doc_dir: Path, suffix: str) -> str | None:
    matches = sorted(doc_dir.glob(f"*{suffix}"))
    if not matches:
        return None
    return str(matches[0])


def main() -> None:
    args = parse_args()
    input_dir = Path(args.input_dir)
    output_path = Path(args.output)

    if not input_dir.exists():
        raise SystemExit(f"Input folder not found: {input_dir}")

    json_files = sorted(input_dir.rglob("*_layout.json"))
    if not json_files:
        json_files = sorted(input_dir.rglob("*.json"))
    if not json_files:
        raise SystemExit(f"No JSON files found under: {input_dir}")

    documents: list[dict[str, Any]] = []
    detections: list[dict[str, Any]] = []

    for json_path in json_files:
        raw = load_json(json_path)
        doc_dir = json_path.parent
        document_id = doc_dir.name
        rel_json = str(json_path.relative_to(input_dir))

        pages = extract_pages(raw)
        doc_record = {
            "document_id": document_id,
            "source_json": rel_json,
            "origin_pdf": find_related_file(doc_dir, "_origin.pdf"),
            "layout_pdf": find_related_file(doc_dir, "_layout.pdf"),
            "pages": pages,
        }
        documents.append(doc_record)

        for page in pages:
            page_index = page.get("page_index", 0)
            page_info = page.get("page_info")
            if not isinstance(page_info, dict):
                page_info = None
            layout_dets = page.get("layout_dets") or []
            if not isinstance(layout_dets, list):
                continue

            for det_index, det in enumerate(layout_dets):
                if not isinstance(det, dict):
                    continue
                features = bbox_features(det.get("bbox") or det.get("poly"), page_info)
                detections.append(
                    {
                        "document_id": document_id,
                        "source_json": rel_json,
                        "page_index": page_index,
                        "page_info": page_info,
                        "det_index": det.get("index", det_index),
                        "label": det.get("label") or det.get("type") or det.get("category"),
                        "cls_id": det.get("cls_id") or det.get("category_id"),
                        "score": det.get("score"),
                        **features,
                        "raw": det,
                    }
                )

    combined = {
        "schema": "mineru_layout_combined_v1",
        "input_dir": str(input_dir),
        "document_count": len(documents),
        "detection_count": len(detections),
        "documents": documents,
        "detections": detections,
    }

    output_path.write_text(json.dumps(combined, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {output_path}")
    print(f"Documents: {len(documents)}")
    print(f"Detections: {len(detections)}")


if __name__ == "__main__":
    main()
