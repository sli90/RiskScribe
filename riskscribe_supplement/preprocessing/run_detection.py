#!/usr/bin/env python
"""Run MinerU layout detection over an infographic corpus."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Convert infographic images or PDFs into MinerU typed layout "
            "blocks. MinerU is installed separately with requirements-mineru.txt."
        )
    )
    parser.add_argument("input", type=Path, help="Input image, PDF, or directory.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "outputs" / "preprocessing" / "mineru",
    )
    parser.add_argument(
        "--method",
        choices=("auto", "txt", "ocr"),
        default="ocr",
        help="MinerU parsing method.",
    )
    parser.add_argument("--backend", default="pipeline")
    parser.add_argument(
        "--formula",
        choices=("true", "false"),
        default="false",
    )
    parser.add_argument(
        "--table",
        choices=("true", "false"),
        default="true",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print and record the command without invoking MinerU.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    input_path = args.input.resolve()
    output_dir = args.output_dir.resolve()
    if not input_path.exists():
        raise FileNotFoundError(input_path)

    executable = shutil.which("mineru")
    if executable is None and not args.dry_run:
        raise RuntimeError(
            "MinerU was not found. Install requirements-mineru.txt in a "
            "separate environment or use --dry-run to inspect the command."
        )
    command = [
        executable or "mineru",
        "-p",
        str(input_path),
        "-o",
        str(output_dir),
        "-m",
        args.method,
        "-b",
        args.backend,
        "-f",
        args.formula,
        "-t",
        args.table,
    ]
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema": "riskscribe_detection_run_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "input": str(input_path),
        "output_dir": str(output_dir),
        "command": command,
        "dry_run": bool(args.dry_run),
    }
    (output_dir / "detection_run.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )
    if args.dry_run:
        print(subprocess.list2cmdline(command))
        return
    subprocess.run(command, check=True)
    print(f"Wrote MinerU outputs to {output_dir}")


if __name__ == "__main__":
    main()
