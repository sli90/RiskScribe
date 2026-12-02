#!/usr/bin/env python3
"""Frontend subprocess boundary. stdout contains exactly one result JSON object."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "riskscribe_supplement" / "src"))

from clearvis.arxiv.cli import create_parser, generate_from_args
from decorate_infographic import default_decoration_package, default_decoration_python


def run_decoration(args):
    package = (args.decoration_package or default_decoration_package()).resolve()
    python = args.decoration_python or default_decoration_python(package)
    command = [str(python.absolute()), "-B", str(ROOT / "backend" / "decorate_infographic.py"),
        str(args.output_dir.resolve()), "--decoration-package", str(package),
        "--model", args.decoration_model,
        "--allow-api-calls" if args.allow_decoration_api_calls else "--prepare-only"]
    if args.decoration_env_file:
        command.extend(["--env-file", str(args.decoration_env_file.resolve())])
    try:
        child = subprocess.run(command, stdout=subprocess.PIPE, encoding="utf-8")
    except OSError as exc:
        return {"status": "failed", "message": f"Could not start the decoration interpreter: {exc}"}
    try:
        result = json.loads(child.stdout)
    except ValueError:
        result = None
    if isinstance(result, dict) and result.get("status") == "failed":
        return result
    if child.returncode == 0 and isinstance(result, dict) and result.get("status") in {
        "prepared", "completed", "completed_with_warnings",
    }:
        return result
    return {"status": "failed", "message": "The decoration process did not return a valid result.",
        "exit_code": child.returncode}


def main(argv=None):
    parser = create_parser()
    parser.add_argument("--decorate", action="store_true", help="Run the verified handoff into the adaptive decorator.")
    parser.add_argument("--decoration-model", choices=("gpt", "claude", "gemini"), default="gpt")
    parser.add_argument("--decoration-python", type=Path, help="Python interpreter that has the decoration dependencies.")
    parser.add_argument("--decoration-package", type=Path, help="Override the bundled decoration package path.")
    parser.add_argument("--decoration-env-file", type=Path, help="Credentials file for the decoration provider.")
    parser.add_argument("--allow-decoration-api-calls", action="store_true",
        help="Generate artwork during decoration. Without this option, decoration prepares the verified blueprint locally.")
    args = parser.parse_args(argv)
    if args.allow_decoration_api_calls and not args.decorate:
        parser.error("--allow-decoration-api-calls requires --decorate")
    result = generate_from_args(args)
    completed = result.get("status") == "completed"
    if completed and args.decorate:
        decoration = run_decoration(args)
        result["decoration"] = decoration
        result["decoration_executed"] = decoration["status"] in {"completed", "completed_with_warnings"}
        completed = decoration["status"] != "failed"
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if completed else 1

if __name__ == "__main__":
    raise SystemExit(main())
