#!/usr/bin/env python
"""Verify immutable-registry hashes and optional SVG metadata embeddings."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd

from _common import DEFAULT_RECORDS, case_directories, get_path, read_json


SVG_HASH_PATTERN = re.compile(
    r'"immutable_registry_sha256"\s*:\s*"([0-9a-f]{64})"',
    re.IGNORECASE,
)


def sha256_json(value: Any) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Check immutable registry hashes. If SVG files are available in "
            "each case directory, also verify their embedded registry hash."
        )
    )
    parser.add_argument("--records-dir", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "outputs"
        / "evaluation"
        / "fidelity",
    )
    parser.add_argument(
        "--require-svg",
        action="store_true",
        help="Fail cases whose full SVG artifact is not available.",
    )
    return parser


def find_svg(case_dir: Path) -> Path | None:
    direct = case_dir / "infographic.svg"
    if direct.is_file():
        return direct
    matches = sorted(case_dir.glob("**/infographic.svg"))
    return matches[-1] if matches else None


def main() -> None:
    args = build_parser().parse_args()
    rows: list[dict[str, Any]] = []
    for case_dir in case_directories(args.records_dir.resolve()):
        registry = read_json(case_dir / "immutable_registry.json")
        render = read_json(case_dir / "render_manifest.json")
        review_path = case_dir / "review_manifest.json"
        review = read_json(review_path) if review_path.exists() else {}
        computed = sha256_json(registry)
        manifest_hash = str(
            get_path(render, "immutable", "registry_sha256", default="")
        )
        lock_checks = [
            bool(value)
            for round_record in review.get("rounds", [])
            for value in (
                round_record.get("immutable_lock_validation", {})
                .get("checks", {})
                .values()
            )
        ]
        svg = find_svg(case_dir)
        embedded_hash = ""
        svg_status = "not_bundled"
        if svg is not None:
            match = SVG_HASH_PATTERN.search(
                svg.read_text(encoding="utf-8", errors="replace")
            )
            embedded_hash = match.group(1).lower() if match else ""
            svg_status = (
                "pass" if embedded_hash == computed else "missing_or_mismatch"
            )
        registry_pass = computed == manifest_hash
        locks_pass = all(lock_checks) if lock_checks else True
        overall = (
            registry_pass
            and locks_pass
            and (svg_status == "pass" if args.require_svg else svg_status != "missing_or_mismatch")
        )
        rows.append(
            {
                "case_id": case_dir.name,
                "status": "pass" if overall else "fail",
                "registry_hash_match": registry_pass,
                "review_lock_checks_pass": locks_pass,
                "review_lock_check_count": len(lock_checks),
                "svg_check": svg_status,
                "computed_registry_sha256": computed,
                "manifest_registry_sha256": manifest_hash,
                "svg_registry_sha256": embedded_hash,
            }
        )
    frame = pd.DataFrame(rows)
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    frame.to_csv(output_dir / "fidelity_by_case.csv", index=False)
    summary = {
        "schema": "riskscribe_fidelity_evaluation_v1",
        "case_count": len(frame),
        "passed": int(frame["status"].eq("pass").sum()),
        "failed": int(frame["status"].eq("fail").sum()),
        "svg_verified": int(frame["svg_check"].eq("pass").sum()),
        "svg_not_bundled": int(frame["svg_check"].eq("not_bundled").sum()),
        "require_svg": bool(args.require_svg),
    }
    (output_dir / "fidelity_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2))
    if summary["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
