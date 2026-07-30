"""Resolve the native LayoutBank page canvas used by Phase 4."""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path
from typing import Any

try:
    from .phase4_contract import Phase4InputError, sha256_file
except ImportError:
    from phase4_contract import Phase4InputError, sha256_file


LAYOUTBANK_DATA_DIR = Path(__file__).resolve().parent / "resources" / "layoutbank"
DEFAULT_LAYOUT_CANVAS_CATALOG = LAYOUTBANK_DATA_DIR / "layout_canvas_sizes.csv"
DESIGN_COORDINATE_WIDTH = 1200.0


def _positive_int(value: Any, field: str) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise Phase4InputError(f"Invalid LayoutBank canvas {field}: {value!r}.") from exc
    if parsed <= 0:
        raise Phase4InputError(f"LayoutBank canvas {field} must be positive.")
    return parsed


@lru_cache(maxsize=8)
def _load_canvas_rows(catalog_path: str) -> dict[tuple[str, int], dict[str, str]]:
    path = Path(catalog_path)
    if not path.exists():
        raise Phase4InputError(f"LayoutBank canvas catalog not found: {path}")
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    result: dict[tuple[str, int], dict[str, str]] = {}
    for row in rows:
        document_id = str(row.get("document_id") or "").strip()
        if not document_id:
            continue
        page_index = int(row.get("page_index") or 0)
        key = (document_id, page_index)
        if key in result:
            raise Phase4InputError(
                f"Duplicate LayoutBank canvas row for {document_id} page {page_index}."
            )
        result[key] = row
    return result


def _selected_document_id(step5_payload: dict[str, Any]) -> str:
    scaffold = step5_payload.get("scaffold") or {}
    rendering_plan = step5_payload.get("rendering_plan") or {}
    document_id = scaffold.get("document_id") or rendering_plan.get("document_id")
    if not document_id:
        raise Phase4InputError("Step 5 does not identify a selected LayoutBank document.")
    return str(document_id)


def _selected_page_index(step5_payload: dict[str, Any], document_id: str) -> int:
    page_indexes = {
        int(region.get("page_index") or 0)
        for binding in step5_payload.get("content_bindings") or []
        for region in [binding.get("region") or {}]
        if str(region.get("document_id") or document_id) == document_id
    }
    if len(page_indexes) > 1:
        raise Phase4InputError(
            "Phase 4 requires all selected scaffold bindings to use one LayoutBank page; "
            f"found pages {sorted(page_indexes)} for {document_id}."
        )
    return next(iter(page_indexes), 0)


def resolve_layout_canvas(
    step5_payload: dict[str, Any],
    *,
    catalog_path: Path = DEFAULT_LAYOUT_CANVAS_CATALOG,
) -> dict[str, Any]:
    """Return native output dimensions and a width-normalized design coordinate space."""

    document_id = _selected_document_id(step5_payload)
    page_index = _selected_page_index(step5_payload, document_id)
    resolved_catalog = catalog_path.resolve()
    row = _load_canvas_rows(str(resolved_catalog)).get((document_id, page_index))
    if row is None:
        raise Phase4InputError(
            "No native LayoutBank canvas is available for "
            f"{document_id} page {page_index}; fixed-size fallback is forbidden."
        )

    width = _positive_int(row.get("width"), "width")
    height = _positive_int(row.get("height"), "height")
    aspect_ratio = width / height
    declared_ratio = float(row.get("aspect_ratio") or aspect_ratio)
    if abs(aspect_ratio - declared_ratio) > 1e-9:
        raise Phase4InputError(
            f"LayoutBank canvas aspect mismatch for {document_id} page {page_index}."
        )

    scale_to_native = width / DESIGN_COORDINATE_WIDTH
    coordinate_height = height / scale_to_native
    orientation = "landscape" if width > height else "portrait" if height > width else "square"
    return {
        "width": width,
        "height": height,
        "aspect_ratio": aspect_ratio,
        "orientation": orientation,
        "document_id": document_id,
        "page_index": page_index,
        "size_source": "layoutbank_native_canvas_catalog",
        "catalog": resolved_catalog.name,
        "catalog_sha256": sha256_file(resolved_catalog),
        "design_coordinate_space": {
            "width": DESIGN_COORDINATE_WIDTH,
            "height": coordinate_height,
            "scale_to_native": scale_to_native,
        },
    }

