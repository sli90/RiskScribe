#!/usr/bin/env python3
"""Replay the twenty frozen research manifests without network or LLM calls."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "riskscribe_supplement" / "src"))

from clearvis.arxiv.workflow import RESOURCES, run_manifest  # noqa: E402


def _write(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False,
                               allow_nan=False) + "\n", encoding="utf-8")


def verify(output_dir: Path, repeat: int = 2) -> dict:
    """Check source bytes, fixed expected winners/hashes, and repeated results."""
    expected = json.loads((RESOURCES / "benchmark_validation.json").read_text(encoding="utf-8"))
    manifests = ROOT / "examples" / "arxiv" / "benchmark"
    output_dir = Path(output_dir)
    if repeat < 2:
        raise ValueError("At least two runs per case are required to check reproducibility")
    if output_dir.exists() and (not output_dir.is_dir() or any(output_dir.iterdir())):
        raise ValueError("Choose a new or empty benchmark output directory")
    output_dir.mkdir(parents=True, exist_ok=True)
    runtime = {"python": platform.python_version(),
               **{name: version(name) for name in ("fonttools", "jsonschema", "openai")}}
    expected_ids = {row["case_id"] for row in expected["records"]}
    supplied_ids = {path.stem for path in manifests.glob("case_*.json")}
    suite_errors = []
    if len(expected["records"]) != 20 or len(expected_ids) != 20:
        suite_errors.append("Expected report must describe twenty unique cases")
    if supplied_ids != expected_ids:
        suite_errors.append("Bundled benchmark filenames differ from the expected case IDs")
    records = []
    for row in expected["records"]:
        case_id = row["case_id"]
        case_file = manifests / f"{case_id}.json"
        record = {"case_id": case_id, "status": "failed", "errors": [], "runs": []}
        records.append(record)
        try:
            raw = case_file.read_bytes()
            actual_input_hash = hashlib.sha256(raw).hexdigest()
            if actual_input_hash != row["input_sha256"]:
                record["errors"].append("Reviewed manifest bytes differ from the expected input hash")
                continue
            manifest = json.loads(raw)
            record["input_sha256"] = actual_input_hash
            for number in range(1, repeat + 1):
                relative = Path(f"run_{number}") / case_id
                result = run_manifest(manifest, output_dir / relative, make_preview=False)
                run = {"run": number, "output_dir": relative.as_posix(), "status": result["status"]}
                record["runs"].append(run)
                if result["status"] != "completed":
                    record["errors"].append(f"Run {number} failed: {result.get('failure', result['status'])}")
                    continue
                layout = result["layout"]
                run.update(template_id=result["template_id"], reference_id=result["reference_id"],
                           svg_sha256=result["svg_sha256"], layout_sha256=layout["layout_sha256"],
                           reference_search_complete=layout["search"]["reference_search_complete"],
                           evaluated_grammar_count=layout["search"]["evaluated_grammar_count"])
                for field in ("template_id", "reference_id", "svg_sha256", "layout_sha256"):
                    if run[field] != row[field]:
                        record["errors"].append(f"Run {number} {field} differs from the pinned expected result")
                if not run["reference_search_complete"] or run["evaluated_grammar_count"] != 0:
                    record["errors"].append(f"Run {number} did not complete an exclusive reference search")
                if not result["verification"]["svg"]["serialized_scene_matches_measured_geometry"]:
                    record["errors"].append(f"Run {number} SVG scene verification did not pass")
            completed = [run for run in record["runs"] if run["status"] == "completed"]
            if len(completed) == repeat:
                keys = ("template_id", "reference_id", "svg_sha256", "layout_sha256")
                if any(tuple(run[key] for key in keys) != tuple(completed[0][key] for key in keys)
                       for run in completed[1:]):
                    record["errors"].append("Repeated runs do not have identical winners and SVG/layout hashes")
            if not record["errors"]:
                record["status"] = "passed"
        except (OSError, ValueError, KeyError, TypeError) as exc:
            record["errors"].append(f"{type(exc).__name__}: {exc}")
        finally:
            print(f"{case_id}: {record['status']}", file=sys.stderr, flush=True)
    failures = [{"case_id": row["case_id"], "errors": row["errors"]}
                for row in records if row["status"] != "passed"]
    report = {
        "status": "passed" if not failures and not suite_errors else "failed",
        "case_count": len(records), "runs_per_case": repeat,
        "completed_run_count": sum(run["status"] == "completed" for row in records for run in row["runs"]),
        "runtime_versions": runtime, "expected_runtime_versions": expected.get("runtime_versions", {}),
        "reference_bank_sha256": expected["reference_bank_sha256"],
        "winner_counts": dict(sorted(Counter(run["template_id"] for row in records
                              for run in row["runs"][:1] if run["status"] == "completed").items())),
        "suite_errors": suite_errors, "failures": failures, "cases": records,
        "scope": "Exact reviewed development inputs, pinned expected winners, repeated SVG/layout hashes, and reference-only search; no held-out or human evaluation claim.",
    }
    _write(output_dir / "benchmark_report.json", report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path,
                        help="A fresh directory for every run and benchmark_report.json")
    parser.add_argument("--repeat", type=int, default=2,
                        help="Runs per case (minimum 2; default 2)")
    args = parser.parse_args(argv)
    if args.repeat < 2:
        parser.error("--repeat must be at least 2")
    try:
        report = verify(args.output_dir, args.repeat)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "failed", "message": str(exc)}))
        return 1
    compact = {key: report[key] for key in ("status", "case_count", "runs_per_case", "completed_run_count",
               "winner_counts", "failures", "suite_errors", "runtime_versions")}
    compact["report"] = str(args.output_dir / "benchmark_report.json")
    print(json.dumps(compact, sort_keys=True))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
