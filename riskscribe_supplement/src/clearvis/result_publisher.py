"""Publish stable, portable final artifacts from a ClearVis run."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .paths import portable_path
from .runtime_preflight import sha256_file


PUBLISHED_FILES = (
    "infographic.png",
    "infographic.svg",
    "immutable_registry.json",
    "render_manifest.json",
)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _select_source_dir(output_dir: Path) -> tuple[Path | None, str]:
    reviewed = output_dir / "phase5" / "selected"
    if (reviewed / "infographic.svg").exists():
        return reviewed, "phase5_selected"
    phase4 = output_dir / "phase4"
    if (phase4 / "infographic.svg").exists():
        return phase4, "phase4"
    return None, "unavailable"


def publish_final_result(
    output_dir: Path,
    *,
    request: str,
    status: str,
) -> dict[str, Any] | None:
    """Copy the selected artifact to a predictable `result/` directory."""

    source_dir, source_stage = _select_source_dir(output_dir)
    if source_dir is None:
        return None

    result_dir = output_dir / "result"
    result_dir.mkdir(parents=True, exist_ok=True)
    copied: dict[str, str] = {}
    hashes: dict[str, str] = {}
    for filename in PUBLISHED_FILES:
        source = source_dir / filename
        if not source.exists():
            continue
        destination = result_dir / filename
        shutil.copy2(source, destination)
        copied[filename] = portable_path(destination)
        hashes[filename] = sha256_file(destination)

    review_summary = output_dir / "phase5" / "REVIEW_SUMMARY.md"
    if review_summary.exists():
        destination = result_dir / "REVIEW_SUMMARY.md"
        shutil.copy2(review_summary, destination)
        copied["REVIEW_SUMMARY.md"] = portable_path(destination)
        hashes["REVIEW_SUMMARY.md"] = sha256_file(destination)

    manifest = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ),
        "request": request,
        "status": status,
        "selected_source_stage": source_stage,
        "source_directory": portable_path(source_dir),
        "artifacts": copied,
        "sha256": hashes,
    }
    manifest_path = result_dir / "result_manifest.json"
    _write_json(manifest_path, manifest)
    manifest["manifest"] = portable_path(manifest_path)
    return manifest
