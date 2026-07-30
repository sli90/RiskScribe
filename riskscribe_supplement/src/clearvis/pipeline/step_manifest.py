"""Auditable execution manifest for the separated pipeline stages."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Callable

from .contracts import StageResult
from .io import read_json, write_json


STEP_MANIFEST_NAME = "pipeline_steps.json"
STEP_MANIFEST_VERSION = "1.0"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _manifest_path(output_dir: Path) -> Path:
    return output_dir / STEP_MANIFEST_NAME


def initialize_step_manifest(
    output_dir: Path,
    *,
    request: str,
    pipeline: str = "clearvis_modular_pipeline",
) -> Path:
    path = _manifest_path(output_dir)
    if path.exists():
        manifest = read_json(path)
        manifest.update(
            {
                "pipeline": pipeline,
                "status": "running",
                "request": request,
                "completed_at": None,
                "final_status": None,
            }
        )
        write_json(path, manifest)
        return path
    write_json(
        path,
        {
            "schema_version": STEP_MANIFEST_VERSION,
            "pipeline": pipeline,
            "status": "running",
            "request": request,
            "started_at": _utc_now(),
            "completed_at": None,
            "final_status": None,
            "steps": [],
        },
    )
    return path


def _load_or_initialize(output_dir: Path) -> dict:
    path = _manifest_path(output_dir)
    if path.exists():
        return read_json(path)
    initialize_step_manifest(output_dir, request="unavailable")
    return read_json(path)


def _upsert_record(manifest: dict, record: dict) -> None:
    steps = manifest.setdefault("steps", [])
    for index, existing in enumerate(steps):
        if existing.get("step_id") == record.get("step_id"):
            steps[index] = record
            break
    else:
        steps.append(record)
    steps.sort(key=lambda item: str(item.get("step_id") or ""))


def execute_stage(
    output_dir: Path,
    *,
    step_id: str,
    paper_reference: str,
    name: str,
    description: str,
    inputs: list[str],
    operation: Callable[[], StageResult],
) -> StageResult:
    """Execute one stage and persist success, skip, or failure evidence."""

    manifest = _load_or_initialize(output_dir)
    started_at = _utc_now()
    started_clock = perf_counter()
    record = {
        "step_id": step_id,
        "paper_reference": paper_reference,
        "name": name,
        "description": description,
        "execution_status": "running",
        "result_status": None,
        "started_at": started_at,
        "completed_at": None,
        "duration_ms": None,
        "inputs": inputs,
        "outputs": {},
        "details": {},
        "error": None,
    }
    _upsert_record(manifest, record)
    write_json(_manifest_path(output_dir), manifest)

    try:
        result = operation()
    except Exception as exc:
        record.update(
            {
                "execution_status": "failed",
                "result_status": "failed",
                "completed_at": _utc_now(),
                "duration_ms": round((perf_counter() - started_clock) * 1000, 3),
                "error": {
                    "type": type(exc).__name__,
                    "message": str(exc),
                },
            }
        )
        manifest["status"] = "failed"
        _upsert_record(manifest, record)
        write_json(_manifest_path(output_dir), manifest)
        raise

    record.update(
        {
            "execution_status": result.execution_status,
            "result_status": result.result_status,
            "completed_at": _utc_now(),
            "duration_ms": round((perf_counter() - started_clock) * 1000, 3),
            "outputs": result.artifacts,
            "details": result.details,
        }
    )
    _upsert_record(manifest, record)
    write_json(_manifest_path(output_dir), manifest)
    return result


def finalize_step_manifest(output_dir: Path, *, final_status: str) -> dict:
    manifest = _load_or_initialize(output_dir)
    manifest.update(
        {
            "status": "completed",
            "final_status": final_status,
            "completed_at": _utc_now(),
        }
    )
    write_json(_manifest_path(output_dir), manifest)
    return manifest
