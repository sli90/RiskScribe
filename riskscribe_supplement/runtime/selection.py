#!/usr/bin/env python
"""Run deterministic Level 1 framework and Level 2 variant selection."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from clearvis.phase3_step3_framework_match import (  # noqa: E402
    build_phase3_step3,
)
from clearvis.phase3_step4_variant_match import build_phase3_step4  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Select the framework and variant for a Step 2 story spec."
    )
    parser.add_argument("--step2-json", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    return parser


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    args = build_parser().parse_args()
    step2 = json.loads(args.step2_json.read_text(encoding="utf-8"))
    step3 = build_phase3_step3(step2_payload=step2)
    step4 = build_phase3_step4(step3_payload=step3)
    write_json(args.output_dir / "step3_framework_match.json", step3)
    write_json(args.output_dir / "step4_variant_match.json", step4)
    print(
        json.dumps(
            {
                "framework": step3.get("selected_framework"),
                "variant": step4.get("selected_variant"),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
