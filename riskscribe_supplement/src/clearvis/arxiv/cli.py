"""Command line entry point for requirement intake and deterministic SVG export."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .service import generate


def load_project_environment() -> None:
    """Read only this checkout's opt-in .env, without echoing or copying secrets."""
    source_root = Path(__file__).resolve().parents[4]
    root = source_root if (source_root / "backend" / "arxiv_runner.py").is_file() else Path.cwd()
    for path in (root / ".env", root / "riskscribe_supplement" / ".env"):
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].strip()
            key, sep, value = line.partition("=")
            if sep and key in {"OPENAI_API_KEY", "RISKSCRIBE_INTAKE_MODEL"}:
                value = value.strip().strip("\"'")
                if value:
                    os.environ.setdefault(key, value)


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Turn a requirement and real evidence into a verified, undecorated SVG.")
    parser.add_argument("--request", help="A few sentences describing the desired infographic.")
    parser.add_argument("--output-dir", required=True, type=Path, help="A new or empty run directory.")
    parser.add_argument("--orientation", choices=("portrait", "landscape"), default=None)
    parser.add_argument("--tables", type=Path, help="Optional JSON array of source tables, or an object with a tables array.")
    parser.add_argument("--plan", type=Path, help="Replay a saved story plan without calling an LLM.")
    parser.add_argument("--manifest", type=Path, help="Replay a saved content manifest without calling an LLM.")
    parser.add_argument("--input-file", type=Path, help="Read the request JSON from a file instead of stdin.")
    parser.add_argument("--model", help="Override RISKSCRIBE_INTAKE_MODEL for this request.")
    parser.add_argument("--no-preview", action="store_true", help="Skip optional PNG rasterization.")
    return parser


def generate_from_args(args: argparse.Namespace) -> dict:
    try:
        if args.input_file:
            payload = json.loads(args.input_file.read_text(encoding="utf-8"))
        elif args.request is not None or args.manifest is not None:
            payload = {}
        else:
            raw = sys.stdin.read(10_000_001)
            if len(raw) > 10_000_000:
                raise ValueError("Input JSON exceeds the ten megabyte limit.")
            payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("Input must be a JSON object.")
        for key in ("request", "orientation", "model"):
            value = getattr(args, key)
            if value is not None:
                payload[key] = value
        for key in ("tables", "plan", "manifest"):
            path = getattr(args, key)
            if path:
                value = json.loads(path.read_text(encoding="utf-8"))
                payload[key] = value.get("tables", value) if key == "tables" and isinstance(value, dict) else value
        if args.no_preview:
            payload["make_preview"] = False
        load_project_environment()
        result = generate(payload, args.output_dir)
    except (OSError, ValueError) as exc:
        result = {"status": "validation_failed", "code": "invalid_request_json", "message": str(exc), "artifacts": {}}
    return result


def main(argv: list[str] | None = None) -> int:
    result = generate_from_args(create_parser().parse_args(argv))
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result.get("status") == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
