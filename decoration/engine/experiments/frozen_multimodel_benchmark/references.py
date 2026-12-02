"""Copy verified cached original-layout PNGs into a run's reference-only area.

Current and historical canonical SVG hashes must agree. Cached PNG bytes must
match the historical frozen preview and its original-canvas dimensions. No SVG
is rendered, and no input packet, artwork, job, or frozen artifact is changed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

from PIL import Image


HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
DEFAULT = PIPELINE / "outputs/full_pipeline_gpt_claude_20261128_v1"
DEFAULT_CACHE = PIPELINE / "outputs/background_model_comparison_20261128_v1"


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _key(path: Path | str) -> str:
    return str(Path(path).resolve()).casefold()


def _write_new_or_identical(path: Path, value: dict) -> None:
    if path.exists():
        if _read(path) != value:
            raise ValueError("Existing reference provenance differs; refusing replacement: " + str(path))
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def build(output: str | Path = DEFAULT, *, cache: str | Path = DEFAULT_CACHE) -> dict:
    root, cache = Path(output).resolve(), Path(cache).resolve()
    config = _read(root / "experiment.json")
    if config.get("schema") != "riskscribe.full_gpt_claude.v1" or config.get("cases") != [f"case_{number:02d}" for number in range(1, 21)]:
        raise ValueError("Use the isolated twenty-case full-pipeline comparison.")
    cached_config = _read(cache / "experiment.json")
    canonical_run = Path(cached_config["sources"]["prepared_run"]).resolve()
    layout_run = Path(cached_config["sources"]["frozen_direction_and_layout_run"]).resolve()
    if any(root == source or root.is_relative_to(source) for source in (cache, canonical_run, layout_run)):
        raise ValueError("References must never be written inside an earlier run.")
    frozen = {_key(path): digest for path, digest in _read(cache / "frozen_input_hashes.json").items()}
    receipts = []
    copied = reused = 0
    # Validate the complete cohort before copying any reference image.
    for case in config["cases"]:
        info_path = root / "inputs" / case / "case_info.json"
        info = _read(info_path)
        if info.get("case_id") != case:
            raise ValueError("Prepared input belongs to a different case: " + case)
        current_svg = Path(info["original_source_svg"]).resolve()
        expected_svg = info["original_source_svg_sha256"]
        historical_svg = canonical_run / "cases" / case / "prepared/inputs/infographic.svg"
        current_hash, historical_hash = _sha(current_svg), _sha(historical_svg)
        if current_hash != expected_svg or historical_hash != expected_svg or frozen.get(_key(historical_svg)) != expected_svg:
            raise ValueError("Current and frozen historical canonical SVG hashes do not match: " + case)
        source_png = cache / "inputs" / case / "original_layout.png"
        cached_info = _read(source_png.parent / "case.json")
        if cached_info.get("case_id") != case or _key(cached_info["original_layout_path"]) != _key(source_png):
            raise ValueError("Cached preview metadata belongs to a different image: " + case)
        historical_png = layout_run / "cases" / case / "original_layout.png"
        historical_report_path = historical_png.parent / "report.json"
        historical_report = _read(historical_report_path)
        if historical_report.get("case_id") != case or historical_report.get("source_svg_sha256") != expected_svg:
            raise ValueError("Historical preview has no matching canonical SVG binding: " + case)
        png_hash = _sha(source_png)
        if png_hash != _sha(historical_png) or png_hash != frozen.get(_key(historical_png)):
            raise ValueError("Cached PNG differs from the frozen original preview: " + case)
        with Image.open(source_png) as image:
            dimensions = list(image.size)
            if image.format != "PNG":
                raise ValueError("Cached original preview is not PNG: " + case)
        if dimensions != historical_report.get("original_canvas"):
            raise ValueError("Cached PNG does not match the historical original canvas: " + case)
        destination = root / "references" / case / "original_layout.png"
        receipt = {"schema": "riskscribe.full_pipeline.original_reference.v1", "case_id": case,
                   "original_layout_path": str(destination), "original_layout_png_sha256": png_hash,
                   "original_canvas": dimensions, "canonical_svg_sha256": expected_svg,
                   "current_original_source_svg": str(current_svg), "current_case_info_sha256": _sha(info_path),
                   "historical_source_svg": str(historical_svg), "historical_source_svg_sha256": historical_hash,
                   "cached_original_png": str(source_png), "cached_original_png_sha256": png_hash,
                   "frozen_original_png": str(historical_png), "frozen_original_png_sha256": png_hash,
                   "canonical_binding_report": str(historical_report_path), "canonical_binding_report_sha256": _sha(historical_report_path),
                   "frozen_source_hashes_verified": True, "canonical_source_matches_current_input": True,
                   "png_bytes_copied_without_rendering": True, "reference_only_not_model_input": True,
                   "model_calls": 0, "input_packets_modified": False}
        receipts.append(receipt)
    for receipt in receipts:
        destination = Path(receipt["original_layout_path"])
        if destination.exists():
            if _sha(destination) != receipt["original_layout_png_sha256"]:
                raise ValueError("Existing reference PNG changed; refusing replacement: " + str(destination))
            reused += 1
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(receipt["cached_original_png"], destination)
            if _sha(destination) != receipt["original_layout_png_sha256"]:
                raise ValueError("Reference PNG copy verification failed: " + str(destination))
            copied += 1
        receipt_path = destination.parent / "reference_receipt.json"
        _write_new_or_identical(receipt_path, receipt)
    manifest = {"schema": "riskscribe.full_pipeline.original_references.v1", "case_count": len(receipts),
                "source_preview_cache": str(cache), "canonical_hashes_and_frozen_pngs_verified": True,
                "reference_only_not_model_input": True, "svg_render_calls": 0, "model_calls": 0,
                "input_packets_modified": False, "prior_artifacts_modified": False, "cases": receipts}
    _write_new_or_identical(root / "references" / "manifest.json", manifest)
    return {"status": "verified", "references": len(receipts), "copied_this_invocation": copied,
            "reused_this_invocation": reused, "manifest": str(root / "references" / "manifest.json"),
            "all_canonical_bindings_and_png_hashes_verified": True, "model_calls": 0, "svg_renders": 0,
            "input_packets_modified": False, "prior_artifacts_modified": False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(DEFAULT))
    parser.add_argument("--cache", default=str(DEFAULT_CACHE))
    args = parser.parse_args()
    print(json.dumps(build(args.output, cache=args.cache)), flush=True)


if __name__ == "__main__":
    main()
