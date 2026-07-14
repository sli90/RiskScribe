#!/usr/bin/env python
"""Combine nested MinerU `*_model.json` outputs into one layout JSON.

This is for folders shaped like:

    mineru_outputs/<document_id>/ocr/<document_id>_model.json

The older combiner used the JSON parent folder as `document_id`, which becomes
`ocr` for this layout. This script instead uses the top document folder name.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from combine_mineru_layout_json import bbox_features, extract_pages


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Combine nested MinerU model JSON files.")
    parser.add_argument("--input-dir", default="mineru_outputs", help="Folder containing per-document MinerU folders.")
    parser.add_argument("--output", default="mineru_outputs_combined.json", help="Combined JSON output path.")
    parser.add_argument(
        "--missing-report",
        default="mineru_outputs_missing_model_json.csv",
        help="CSV listing document folders without a *_model.json file.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def document_folder_for_json(input_dir: Path, json_path: Path) -> Path:
    rel = json_path.relative_to(input_dir)
    return input_dir / rel.parts[0]


def first_relative_match(doc_dir: Path, pattern: str, input_dir: Path) -> str | None:
    matches = sorted(doc_dir.rglob(pattern))
    if not matches:
        return None
    return str(matches[0].relative_to(input_dir))


def write_missing_report(path: Path, missing_dirs: list[Path], input_dir: Path) -> None:
    lines = ["document_id,path"]
    for doc_dir in missing_dirs:
        lines.append(f"{doc_dir.name},{doc_dir.relative_to(input_dir)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    args = parse_args()
    input_dir = Path(args.input_dir)
    output_path = Path(args.output)
    missing_report = Path(args.missing_report)

    if not input_dir.exists():
        raise SystemExit(f"Input folder not found: {input_dir}")

    doc_dirs = sorted([path for path in input_dir.iterdir() if path.is_dir()])
    model_files_by_doc: dict[Path, list[Path]] = {
        doc_dir: sorted(doc_dir.rglob("*_model.json")) for doc_dir in doc_dirs
    }
    missing_dirs = [doc_dir for doc_dir, files in model_files_by_doc.items() if not files]
    model_files = [files[0] for files in model_files_by_doc.values() if files]

    documents: list[dict[str, Any]] = []
    detections: list[dict[str, Any]] = []

    for json_path in model_files:
        raw = load_json(json_path)
        doc_dir = document_folder_for_json(input_dir, json_path)
        document_id = doc_dir.name
        rel_json = str(json_path.relative_to(input_dir))

        pages = extract_pages(raw)
        documents.append(
            {
                "document_id": document_id,
                "source_json": rel_json,
                "origin_pdf": first_relative_match(doc_dir, "*_origin.pdf", input_dir),
                "layout_pdf": first_relative_match(doc_dir, "*_layout.pdf", input_dir),
                "origin_image": first_relative_match(doc_dir, "*_origin.jpg", input_dir),
                "layout_image": first_relative_match(doc_dir, "*_layout.jpg", input_dir),
                "pages": pages,
            }
        )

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
        "schema": "mineru_nested_model_combined_v1",
        "input_dir": str(input_dir),
        "document_folder_count": len(doc_dirs),
        "document_count": len(documents),
        "missing_model_json_count": len(missing_dirs),
        "detection_count": len(detections),
        "documents": documents,
        "detections": detections,
    }

    output_path.write_text(json.dumps(combined, indent=2, ensure_ascii=False), encoding="utf-8")
    write_missing_report(missing_report, missing_dirs, input_dir)

    print(f"Wrote {output_path}")
    print(f"Wrote {missing_report}")
    print(f"Document folders: {len(doc_dirs)}")
    print(f"Documents with model JSON: {len(documents)}")
    print(f"Missing model JSON: {len(missing_dirs)}")
    print(f"Detections: {len(detections)}")


if __name__ == "__main__":
    main()
