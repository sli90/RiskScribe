#!/usr/bin/env python
"""Validate and replay a frozen RiskScribe reference example."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Verify a bundled RiskScribe input/output pair and copy its exact "
            "frozen PNG and SVG to a replay directory."
        )
    )
    parser.add_argument(
        "input",
        type=Path,
        help="Reference input.json stored beside output_data.json.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help=(
            "Replay destination. Defaults to "
            "outputs/references/<example_id>."
        ),
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    input_path = args.input.resolve()
    reference_dir = input_path.parent
    output_data_path = reference_dir / "output_data.json"

    if not input_path.is_file():
        raise SystemExit(f"Reference input does not exist: {input_path}")
    if not output_data_path.is_file():
        raise SystemExit(
            f"Reference output metadata does not exist: {output_data_path}"
        )

    input_data = load_json(input_path)
    output_data = load_json(output_data_path)
    example_id = str(output_data.get("example_id") or "").strip()
    if not example_id:
        raise SystemExit("output_data.json does not define example_id.")
    if input_data.get("example_id") != example_id:
        raise SystemExit(
            "Input and output metadata use different example identifiers."
        )
    if output_data.get("input") != input_path.name:
        raise SystemExit(
            "output_data.json does not reference the supplied input file."
        )

    expected_hashes = output_data.get("artifact_sha256") or {}
    if not expected_hashes:
        raise SystemExit("output_data.json does not contain artifact hashes.")

    verified: dict[str, str] = {}
    for relative_name, expected_hash in expected_hashes.items():
        artifact_path = (reference_dir / relative_name).resolve()
        if not artifact_path.is_file():
            raise SystemExit(f"Reference artifact is missing: {artifact_path}")
        actual_hash = sha256_file(artifact_path)
        if actual_hash != expected_hash:
            raise SystemExit(
                f"Reference artifact hash mismatch: {relative_name}"
            )
        verified[relative_name] = actual_hash

    output_dir = (
        args.output_dir
        or ROOT / "outputs" / "references" / example_id
    ).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    copied: dict[str, str] = {}
    for artifact_key in ("png", "svg"):
        relative_name = output_data["artifacts"][artifact_key]
        source = reference_dir / relative_name
        destination = output_dir / source.name
        shutil.copy2(source, destination)
        copied[artifact_key] = str(destination)

    manifest = {
        "schema": "riskscribe_frozen_reference_replay_v1",
        "status": "replayed",
        "example_id": example_id,
        "input": str(input_path),
        "source_output_data": str(output_data_path),
        "copied_outputs": copied,
        "verified_artifact_sha256": verified,
        "generation_performed": False,
        "note": (
            "This command validates and replays the exact frozen RiskScribe "
            "reference. It does not call an image model or rerun the pipeline."
        ),
    }
    manifest_path = output_dir / "replay_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"Replayed exact reference PNG: {copied['png']}")
    print(f"Replayed exact reference SVG: {copied['svg']}")
    print(f"Replay manifest: {manifest_path}")


if __name__ == "__main__":
    main()
