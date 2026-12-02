#!/usr/bin/env python3
"""Run the evaluated artwork and native compositor on a verified arXiv run."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from uuid import uuid4

from decoration_handoff import validate_handoff


ROOT = Path(__file__).resolve().parents[1]
BUNDLED_PACKAGE = ROOT / "decoration"
LEGACY_PACKAGE = ROOT.parent / "RiskScribe_Decoration"
PROFILES = ("gpt", "claude", "gemini")
ROUTES = {"immersive_in_place", "expanded_editorial_spread"}
OUTCOMES = {"native_fit_pass", "seam_rescue_pass", "planned_route_b", "placement_fallback", "execution_fallback"}


def default_decoration_package():
    return BUNDLED_PACKAGE if (BUNDLED_PACKAGE / "run.py").is_file() else LEGACY_PACKAGE


def default_decoration_python(package):
    relative_python = Path(".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    interpreter = package / relative_python
    legacy_interpreter = LEGACY_PACKAGE / relative_python
    if package == BUNDLED_PACKAGE and not interpreter.is_file() and legacy_interpreter.is_file():
        return legacy_interpreter
    return interpreter


def _sha(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _write_report(output, report):
    pending = output / "result.json.writing"
    pending.write_text(json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False) + "\n", encoding="utf-8")
    pending.replace(output / "result.json")


def _worker_file(root, value, digest=None):
    path = Path(value)
    if (not path.is_absolute() or path.resolve() != path or not path.is_relative_to(root)
            or not path.is_file() or (digest is not None and _sha(path) != digest)):
        raise ValueError(f"The decoration worker artifact is missing, unbound, or changed: {path.name}")
    return path


def _recorded_dispatches(worker, model, case):
    """Count physical application dispatches, including a shared spread brief."""
    counts = dict(direction_a=0, direction_b=0, prepared_full_pages=0, spread_generation=0, masked_edit=0, vlm=0)
    job = worker / "jobs" / model / case
    for path in job.rglob("ledger.json"):
        stage = path.relative_to(job).parts[0]
        if stage.startswith("prepared_"):
            counts["prepared_full_pages"] += _read(path)["application_dispatches"]
        elif stage in {"direction", "spread", "seam"}:
            field = {"direction": "direction_a", "spread": "spread_generation", "seam": "masked_edit"}[stage]
            counts[field] += _read(path)["application_dispatches"]
    for path in (job / "seam").rglob("masked_image_calls.json"):
        counts["masked_edit"] += sum(receipt["application_image_calls"] for receipt in _read(path))
    spread = worker / "theme" / model / "api" / "ledger.json"
    if spread.is_file():
        counts["direction_b"] = _read(spread)["application_dispatches"]
    return counts


def _prepare_receipt(worker, snapshot, handoff, report):
    case = report["case_id"]
    source_digest = report["source_file_sha256"]
    protocol = _read(worker / "protocol.json")
    profiles = protocol.get("models", [])
    if (protocol.get("input_files") != [{"path": str(snapshot), "sha256": source_digest}]
            or len(profiles) != 1 or profiles[0].get("id") != report["model"]):
        raise ValueError("The worker protocol does not match the verified SVG and requested profile.")
    preparation = _read(worker / "PREPARATION.json")
    info = _read(worker / "inputs" / case / "case_info.json")
    cache = info["original_cache"]
    prepared = _read(worker / "prepared_inputs" / case / "result.json")
    route = info["route"]
    if (preparation.get("prepared") is not True or preparation.get("cases") != 1
            or preparation.get("model_calls") != 0 or info.get("case_id") != case
            or info.get("input_sha256") != source_digest or info.get("original_source_svg_sha256") != source_digest
            or cache.get("source_svg_sha256") != source_digest
            or cache.get("canonical_content_hash") != handoff.handoff["content_sha256"]
            or prepared.get("native_canvas") != report["canvas"] or route not in ROUTES
            or prepared.get("route", {}).get("route") != route):
        raise ValueError("The worker preparation differs from the verified handoff.")
    _worker_file(worker, cache["source_svg"], source_digest)
    blueprint = _worker_file(worker, prepared["blueprint"], prepared["blueprint_sha256"])
    report.update(profile=profiles[0], initial_route=route, route=route)
    return blueprint


def _final_receipt(worker, handoff, output, report, state):
    case, model = report["case_id"], report["model"]
    job_path = worker / "jobs" / model / case / "job.json"
    job = _read(job_path)
    audit_path = worker / "final_audit.json"
    audit = _read(audit_path)
    records = audit.get("records", [])
    diagnostics = job.get("diagnostics", {})
    outcome = job.get("execution_outcome")
    if (audit.get("passed") is not True or audit.get("source_freeze", {}).get("passed") is not True
            or len(records) != 1 or job.get("terminal") is not True
            or job.get("case_id") != case or job.get("profile_id") != model
            or job.get("source_svg_sha256") != report["source_file_sha256"]
            or job.get("canonical_source_unchanged") is not True or job.get("method_contract_passed") is not True
            or job.get("initial_route") != report["initial_route"] or job.get("route") not in ROUTES
            or outcome not in OUTCOMES or state.get("completed_jobs") != 1
            or state.get("final_audit_passed") is not True or state.get("status") not in {"complete", "complete_with_fallbacks"}):
        raise ValueError("The worker did not finish with an audited job for the verified source.")
    record = records[0]
    if (record.get("case_id") != case or record.get("profile_id") != model or record.get("outcome") != outcome
            or record.get("hashes_exact") is not True or record.get("policy", {}).get("passed") is not True
            or record.get("diagnostics") != diagnostics or record.get("api_calls") != job.get("api_calls")):
        raise ValueError("The worker's final audit does not match its job receipt.")
    warnings = job.get("warnings", [])
    report["worker_artifacts"].update(audit=str(audit_path), job=str(job_path))
    report.update(route=job["route"], execution_outcome=outcome, diagnostics=diagnostics, warnings=warnings,
                  execution_contract=job["execution_contract"])
    if diagnostics.get("canonical", {}).get("passed") is not True:
        raise ValueError("The decorated foreground did not pass canonical content verification. See the worker audit.")
    hashes = job.get("final_hashes", {})
    if set(hashes) != {"png", "svg"} or not all(isinstance(digest, str) and len(digest) == 64 for digest in hashes.values()):
        raise ValueError("The worker did not bind both native exports to exact hashes.")
    files = {kind: _worker_file(worker, job["final"][kind], digest) for kind, digest in hashes.items()}
    files["artwork"] = _worker_file(worker, job["artwork_path"])
    hashes = dict(hashes, artwork=_sha(files["artwork"]))
    publishing = output / ".publishing"
    publishing.mkdir()
    names = {"png": "final_infographic.png", "svg": "final_infographic.svg", "artwork": "artwork.png"}
    for kind, source in files.items():
        target = publishing / names[kind]
        shutil.copyfile(source, target)
        if _sha(target) != hashes[kind]:
            raise ValueError(f"Decoration changed while copying its {kind} export.")
    handoff.check_unchanged()
    publishing.rename(output / "composite")
    report["artifacts"].update({kind: f"composite/{name}" for kind, name in names.items()})
    report["artifact_sha256"].update(hashes)
    diagnostic_warning = any(diagnostics.get(key, {}).get("passed") is not True for key in ("chromium", "wcag"))
    report["status"] = "completed_with_warnings" if warnings or diagnostic_warning or outcome.endswith("fallback") else "completed"


def _adaptive(package, handoff, output, report, *, allow_api_calls, env_file):
    worker_root = package / "outputs"
    if worker_root.resolve() != worker_root:
        raise ValueError("The decoration package must use its own outputs directory.")
    worker_root.mkdir(exist_ok=True)
    worker = worker_root / f"arxiv-{output.name}"
    worker.mkdir()
    report["worker_output_dir"] = str(worker)
    log = worker / "worker.log"
    report["worker_artifacts"] = {"log": str(log)}
    snapshot = worker / "verified_infographic.svg"
    shutil.copyfile(handoff.source_svg, snapshot)
    if _sha(snapshot) != report["source_file_sha256"]:
        raise ValueError("The worker snapshot differs from the verified SVG.")
    handoff.check_unchanged()
    model = report["model"]
    command = [sys.executable, "-B", str(package / "run.py"), "--input", str(snapshot),
               "--output", str(worker), "--models", model, "--allow-api-calls" if allow_api_calls else "--prepare-only"]
    if allow_api_calls:
        command.extend(["--env-file", str(env_file or ROOT / ".env")])
        print(f"Decoration progress gallery: {worker / 'GALLERY.html'}", file=sys.stderr, flush=True)
        print(f"Decoration worker log: {log}", file=sys.stderr, flush=True)
    try:
        with log.open("wb") as handle:
            completed = subprocess.run(command, cwd=package, stdout=handle, stderr=subprocess.STDOUT, check=False)
    finally:
        breakdown = _recorded_dispatches(worker, model, report["case_id"])
        report.update(model_dispatch_breakdown=breakdown, model_dispatches=sum(breakdown.values()))
        handoff.check_unchanged()

    status_path = worker / "BATCH_STATUS.json"
    state = _read(status_path) if status_path.is_file() else {}
    for kind, filename in {"status": "BATCH_STATUS.json", "gallery": "GALLERY.html", "protocol": "protocol.json"}.items():
        if (worker / filename).is_file():
            report["worker_artifacts"][kind] = str(worker / filename)
    if completed.returncode:
        raise ValueError(state.get("error") or f"The decoration worker stopped with exit code {completed.returncode}. See the worker log.")
    if state.get("model_calls_authorized") is not allow_api_calls:
        raise ValueError("The worker did not record the requested API-call policy.")
    blueprint = _prepare_receipt(worker, snapshot, handoff, report)
    local_blueprint = output / "layout_blueprint.png"
    shutil.copyfile(blueprint, local_blueprint)
    if _sha(local_blueprint) != _sha(blueprint):
        raise ValueError("The preparation blueprint changed during copying.")
    report["artifacts"]["blueprint"] = local_blueprint.name
    report["artifact_sha256"]["blueprint"] = _sha(local_blueprint)
    if allow_api_calls:
        _final_receipt(worker, handoff, output, report, state)
    elif state.get("status") == "prepared_no_api_calls" and state.get("api_calls") == report["model_dispatches"] == 0:
        report["status"] = "prepared"
    else:
        raise ValueError("The worker did not complete preparation with zero model dispatches.")


def _load_runtime(package, output):
    if not (package / "app" / "runtime.py").is_file():
        raise ValueError("Use the bundled decoration package or set --decoration-package to its installation folder.")
    sys.path.insert(0, str(package))
    from app.runtime import setup

    # This job has a different input and output contract from the batch runner.
    for key in ("RISKSCRIBE_FROZEN_ROOT", "RISKSCRIBE_EXPECTED_FREEZE_SHA", "RISKSCRIBE_EXPECTED_PREPARED_SHA"):
        os.environ.pop(key, None)
    return setup(package, output)


def _prepare(runner, handoff, output):
    from app import intake

    native = runner.modules()["route"]._frozen_modules()["native"]
    prepared = output / "input"
    native.prepare_packet(handoff.source_svg, prepared, handoff.layout_path)
    source_svg = prepared / "inputs" / "infographic.svg"
    source_sha256 = intake.sha(source_svg)
    if source_sha256 != handoff.fingerprints[handoff.source_svg]:
        raise ValueError("The prepared foreground differs from the verified SVG.")
    cache = {"case_id": handoff.manifest["case_id"], "source_svg": str(source_svg),
             "source_svg_sha256": source_sha256, "prepared_dir": str(prepared),
             "source_case": str(output), "canvas": [handoff.handoff["canvas"][key] for key in ("width", "height")]}
    return cache, prepared / "blueprint" / "layout_blueprint.png"


def _saved_artwork(source, target, canvas):
    from PIL import Image

    with Image.open(source) as image:
        if image.format != "PNG" or image.size != tuple(canvas):
            raise ValueError(f"Saved artwork must be a PNG at the handoff size ({canvas[0]} × {canvas[1]}).")
        if image.convert("RGBA").getchannel("A").getextrema() != (255, 255):
            raise ValueError("Saved artwork must be opaque.")
    shutil.copyfile(source, target)
    return target


def _fixed_replay(package, handoff, output, artwork, report):
    from locked_decoration_composition import compose_locked

    runner = _load_runtime(package, output)
    provider = runner.p()
    try:
        cache, blueprint = _prepare(runner, handoff, output)
        report["artifacts"]["blueprint"] = blueprint.relative_to(output).as_posix()
        report["artifact_sha256"]["blueprint"] = _sha(blueprint)
        picture = _saved_artwork(Path(artwork).resolve(), output / "artwork.png", cache["canvas"])
        report["artifacts"]["artwork"] = picture.relative_to(output).as_posix()
        report["artifact_sha256"]["artwork"] = _sha(picture)
        ocr = runner.modules()["route"]._ocr(cache, {"path": str(picture), "sha256": _sha(picture), "attempt": 1})
        handoff.check_unchanged()
        result = compose_locked(runner, handoff.source_svg, cache, picture, {}, output / "composite",
                                check_unchanged=handoff.check_unchanged)
        diagnostics = result["diagnostics"]
        diagnostics["artwork_text"] = ocr
        report["diagnostics"] = diagnostics
        report["geometry_lock"] = result["geometry_lock"]
        warnings = diagnostics["wcag"].get("passed") is not True or ocr.get("status") != "passed"
        report["status"] = "completed_with_warnings" if warnings else "completed"
        for kind in ("svg", "png"):
            path = Path(result[f"final_{kind}_path"])
            report["artifacts"][kind] = path.relative_to(output).as_posix()
            report["artifact_sha256"][kind] = _sha(path)
    except Exception as exc:
        report.update(status="failed", message=provider.safe_error(exc))


def decorate(run_dir, *, package=None, model="gpt", artwork=None,
             allow_api_calls=False, env_file=None):
    """Write a separate decoration attempt and return its result receipt."""
    if model not in PROFILES:
        raise ValueError(f"Unknown decoration profile: {model}")
    if artwork and allow_api_calls:
        raise ValueError("Choose saved artwork or model generation.")
    handoff = validate_handoff(Path(run_dir))
    case = handoff.manifest["case_id"]
    if not isinstance(case, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}", case):
        raise ValueError("The verified case must have a safe case ID for the decoration worker.")
    package = Path(package).resolve() if package is not None else default_decoration_package().resolve()
    if not (package / "run.py").is_file() or not (package / "app" / "runtime.py").is_file():
        raise ValueError("Use the bundled decoration package or set --decoration-package to its installation folder.")
    env_file = Path(env_file).resolve() if env_file is not None else None
    if allow_api_calls and env_file is not None and not env_file.is_file():
        raise ValueError("The specified credentials file does not exist.")

    parent = handoff.run_dir / "decoration"
    if parent.resolve() != parent or parent.is_symlink():
        raise ValueError("Use a real decoration directory within the verified run.")
    parent.mkdir(exist_ok=True)
    mode = "saved-artwork" if artwork else "adaptive"
    prefix = "saved-artwork" if artwork else model if allow_api_calls else "prepare-only"
    output = parent / f"{prefix}-{uuid4().hex[:12]}"
    output.mkdir()
    report = {"schema": "riskscribe.arxiv_decoration.v2", "status": "preparing", "mode": mode,
              "output_dir": str(output), "source_svg_sha256": handoff.source_sha256,
              "source_file_sha256": handoff.fingerprints[handoff.source_svg],
              "case_id": case, "model": model if not artwork else None, "model_calls_authorized": allow_api_calls,
              "original_foreground_geometry_locked": True, "foreground_geometry_locked": bool(artwork),
              "canvas": [handoff.handoff["canvas"][key] for key in ("width", "height")],
              "artifacts": {}, "artifact_sha256": {}, "model_dispatches": 0}
    try:
        if artwork:
            _fixed_replay(package, handoff, output, artwork, report)
        else:
            _adaptive(package, handoff, output, report, allow_api_calls=allow_api_calls, env_file=env_file)
    except Exception as exc:
        report.update(status="failed", message=str(exc))
    finally:
        _write_report(output, report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path, help="Completed arXiv run directory.")
    parser.add_argument("--decoration-package", type=Path, help="Override the bundled decoration package path.")
    parser.add_argument("--model", choices=PROFILES, default="gpt")
    parser.add_argument("--env-file", type=Path, help="Credentials file for model generation.")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--allow-api-calls", action="store_true", help="Run the full adaptive Route A/B workflow with the selected model.")
    inputs.add_argument("--artwork", type=Path, help="Replay a saved artwork-only PNG at the original size with fixed geometry and zero API calls.")
    inputs.add_argument("--prepare-only", action="store_true", help="Validate the handoff and prepare the adaptive workflow locally (default).")
    args = parser.parse_args(argv)
    try:
        result = decorate(args.run_dir, package=args.decoration_package, model=args.model,
            artwork=args.artwork, allow_api_calls=args.allow_api_calls, env_file=args.env_file)
    except (ValueError, OSError, ImportError) as exc:
        result = {"status": "failed", "artifacts": {}, "message": str(exc)}
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    return 1 if result["status"] == "failed" else 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
