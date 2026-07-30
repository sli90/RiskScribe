#!/usr/bin/env python
"""Validate immutable ownership and deterministic render gates for one run."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


REQUIRED_QUALITY_GATES = (
    "atom_integrity_preserved",
    "no_text_truncation",
    "text_within_surface_safe_area",
    "layout_overlap_free",
    "chart_internal_fit_passed",
    "visual_encodings_explained",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def selected_dir(run_dir: Path) -> Path:
    selected = run_dir / "phase5" / "selected"
    return selected if selected.exists() else run_dir / "phase4"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", type=Path)
    args = parser.parse_args()
    phase4 = args.run_dir / "phase4"
    selected = selected_dir(args.run_dir)
    initial_registry = phase4 / "immutable_registry.json"
    selected_registry = selected / "immutable_registry.json"
    manifest_path = selected / "render_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    quality = manifest.get("quality_checks") or {}
    checks = {
        "immutable_registry_equal": (
            initial_registry.exists()
            and selected_registry.exists()
            and sha256(initial_registry) == sha256(selected_registry)
        ),
        **{
            name: quality.get(name) is True
            for name in REQUIRED_QUALITY_GATES
        },
    }
    result = {
        "status": "pass" if all(checks.values()) else "fail",
        "checks": checks,
    }
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["status"] == "pass" else 1)


if __name__ == "__main__":
    main()
