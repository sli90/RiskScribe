"""Canonical file-based entry point for one complete ClearVis job."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .final_runner import (
    DEFAULT_PHASE4_DECORATION_MODEL,
    run_final_pipeline,
)
from .paths import OUTPUTS_DIR, portable_path
from .pipeline.contracts import StageResult
from .pipeline.step_manifest import (
    execute_stage,
    initialize_step_manifest,
)
from .phase3_narrative_llm import DEFAULT_NARRATIVE_MODEL
from .phase4_google_maps import DEFAULT_MAP_PROVIDER
from .phase4_image_generation import DEFAULT_IMAGE_MODEL
from .phase5_background_media_review import (
    DEFAULT_CLAUDE_VISUAL_MODEL,
    DEFAULT_GEMINI_SEMANTIC_MODEL,
    DEFAULT_OPENAI_REVISION_MODEL,
)
from .runtime_preflight import (
    build_runtime_preflight,
    require_runtime,
    sha256_file,
)


INPUT_SCHEMA_VERSION = "1.0"
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
REVIEW_MODES = {
    "none",
    "checks-only",
    "review-only",
    "review-and-revise",
}
LAYOUT_SELECTION_MODES = {
    "phase3_variant",
    "content_compatible",
    "atom_compatible",
}
AESTHETIC_POLICIES = {"off", "report", "enforce"}
MAP_PROVIDERS = {"google_static", "coordinate_inset"}

DEFAULT_OPTIONS: dict[str, Any] = {
    "use_llm_step1": False,
    "require_gazetteer": True,
    "use_llm_narrative": True,
    "allow_narrative_fallback": False,
    "retrieve_data": True,
    "retrieval_limit": 50,
    "chart_subtype_choice": None,
    "layout_selection_mode": "phase3_variant",
    "layout_document_choice": None,
    "layout_candidate_limit": 3,
    "aesthetic_policy": "report",
    "map_provider": DEFAULT_MAP_PROVIDER,
    "review_mode": "review-and-revise",
    "max_review_rounds": 2,
}
DEFAULT_MODELS: dict[str, Any] = {
    "step1": None,
    "narrative": DEFAULT_NARRATIVE_MODEL,
    "decoration": DEFAULT_PHASE4_DECORATION_MODEL,
    "image": DEFAULT_IMAGE_MODEL,
    "semantic_reviewer": DEFAULT_GEMINI_SEMANTIC_MODEL,
    "visual_reviewer": DEFAULT_CLAUDE_VISUAL_MODEL,
    "revision": DEFAULT_OPENAI_REVISION_MODEL,
}


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _require_bool(payload: dict[str, Any], key: str) -> None:
    if not isinstance(payload[key], bool):
        raise ValueError(f"options.{key} must be true or false.")


def normalize_job_input(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("The input file must contain one JSON object.")
    allowed_top_level = {
        "schema_version",
        "request_id",
        "requirement",
        "options",
        "models",
    }
    unknown_top_level = sorted(set(payload) - allowed_top_level)
    if unknown_top_level:
        raise ValueError(
            "Unknown input fields: " + ", ".join(unknown_top_level)
        )

    schema_version = str(
        payload.get("schema_version") or INPUT_SCHEMA_VERSION
    ).strip()
    if schema_version != INPUT_SCHEMA_VERSION:
        raise ValueError(
            f"schema_version must be {INPUT_SCHEMA_VERSION!r}."
        )

    request_id = str(payload.get("request_id") or "").strip()
    if not REQUEST_ID_PATTERN.fullmatch(request_id):
        raise ValueError(
            "request_id must contain 1-64 letters, digits, underscores, or "
            "hyphens and must start with a letter or digit."
        )

    requirement = str(payload.get("requirement") or "").strip()
    if len(requirement) < 8:
        raise ValueError(
            "requirement must be a non-empty natural-language request."
        )

    raw_options = payload.get("options") or {}
    if not isinstance(raw_options, dict):
        raise ValueError("options must be a JSON object.")
    unknown_options = sorted(set(raw_options) - set(DEFAULT_OPTIONS))
    if unknown_options:
        raise ValueError(
            "Unknown options: " + ", ".join(unknown_options)
        )
    options = {**DEFAULT_OPTIONS, **raw_options}

    for key in (
        "use_llm_step1",
        "require_gazetteer",
        "use_llm_narrative",
        "allow_narrative_fallback",
        "retrieve_data",
    ):
        _require_bool(options, key)
    if options["review_mode"] not in REVIEW_MODES:
        raise ValueError(
            "options.review_mode must be one of "
            + ", ".join(sorted(REVIEW_MODES))
            + "."
        )
    if options["layout_selection_mode"] not in LAYOUT_SELECTION_MODES:
        raise ValueError(
            "options.layout_selection_mode must be one of "
            + ", ".join(sorted(LAYOUT_SELECTION_MODES))
            + "."
        )
    if options["aesthetic_policy"] not in AESTHETIC_POLICIES:
        raise ValueError(
            "options.aesthetic_policy must be one of "
            + ", ".join(sorted(AESTHETIC_POLICIES))
            + "."
        )
    if options["map_provider"] not in MAP_PROVIDERS:
        raise ValueError(
            "options.map_provider must be google_static or coordinate_inset."
        )
    for key in (
        "retrieval_limit",
        "layout_candidate_limit",
        "max_review_rounds",
    ):
        if isinstance(options[key], bool) or not isinstance(options[key], int):
            raise ValueError(f"options.{key} must be an integer.")
    if options["retrieval_limit"] < 1:
        raise ValueError("options.retrieval_limit must be positive.")
    if options["layout_candidate_limit"] < 1:
        raise ValueError("options.layout_candidate_limit must be positive.")
    if options["max_review_rounds"] not in {1, 2}:
        raise ValueError("options.max_review_rounds must be 1 or 2.")
    if (
        options["layout_document_choice"]
        and options["layout_selection_mode"] == "phase3_variant"
    ):
        raise ValueError(
            "options.layout_document_choice requires content_compatible or "
            "atom_compatible layout selection."
        )

    raw_models = payload.get("models") or {}
    if not isinstance(raw_models, dict):
        raise ValueError("models must be a JSON object.")
    unknown_models = sorted(set(raw_models) - set(DEFAULT_MODELS))
    if unknown_models:
        raise ValueError(
            "Unknown model fields: " + ", ".join(unknown_models)
        )
    models = {**DEFAULT_MODELS, **raw_models}
    for key, value in models.items():
        if value is not None and not str(value).strip():
            raise ValueError(f"models.{key} must be null or a model name.")
        if value is not None:
            models[key] = str(value).strip()

    return {
        "schema_version": INPUT_SCHEMA_VERSION,
        "request_id": request_id,
        "requirement": requirement,
        "options": options,
        "models": models,
    }


def load_job_input(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise ValueError(f"Input file was not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Input file is not valid JSON: {exc}") from exc
    return normalize_job_input(payload)


def _default_output_dir(request_id: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return OUTPUTS_DIR / f"{request_id}_{stamp}"


def run_job(
    input_path: Path,
    *,
    output_dir: Path | None = None,
    skip_preflight: bool = False,
) -> dict[str, Any]:
    normalized = load_job_input(input_path.resolve())
    output_dir = (
        output_dir.resolve()
        if output_dir
        else _default_output_dir(normalized["request_id"]).resolve()
    )
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError(
            f"Output directory is not empty: {output_dir}. "
            "Use a new directory so phase artifacts cannot be mixed."
        )
    output_dir.mkdir(parents=True, exist_ok=True)

    normalized_input_path = output_dir / "job_input.json"
    _write_json(normalized_input_path, normalized)
    input_hash = sha256_file(normalized_input_path)
    options = normalized["options"]
    models = normalized["models"]

    preflight = build_runtime_preflight(
        review_mode=options["review_mode"],
        retrieve_data=options["retrieve_data"],
    )
    _write_json(output_dir / "runtime_preflight.json", preflight)
    initialize_step_manifest(
        output_dir,
        request=normalized["requirement"],
    )

    def complete_preflight_stage() -> StageResult:
        if skip_preflight:
            return StageResult(
                result_status="skipped",
                execution_status="skipped",
                artifacts={
                    "normalized_input": portable_path(normalized_input_path),
                    "runtime_preflight": portable_path(
                        output_dir / "runtime_preflight.json"
                    ),
                },
                details={
                    "reason": "explicit test or diagnostic override",
                    "normalized_input_sha256": input_hash,
                },
            )
        require_runtime(preflight)
        return StageResult(
            result_status=str(preflight.get("status") or "ready"),
            artifacts={
                "normalized_input": portable_path(normalized_input_path),
                "runtime_preflight": portable_path(
                    output_dir / "runtime_preflight.json"
                ),
            },
            details={
                "ready": bool(preflight.get("ready")),
                "retrieve_data": options["retrieve_data"],
                "review_mode": options["review_mode"],
                "normalized_input_sha256": input_hash,
            },
        )

    execute_stage(
        output_dir,
        step_id="00",
        paper_reference="Runtime boundary",
        name="Job input and preflight",
        description=(
            "Normalize and hash the user job, then verify dependencies, "
            "credentials, Docker data, and required table counts."
        ),
        inputs=[input_path.name],
        operation=complete_preflight_stage,
    )

    started_at = _utc_now()
    provenance = {
        "schema_version": "1.0",
        "status": "running",
        "started_at": started_at,
        "source_input": input_path.name,
        "normalized_input": portable_path(normalized_input_path),
        "normalized_input_sha256": input_hash,
        "request_id": normalized["request_id"],
        "job_manifest": portable_path(output_dir / "job_manifest.json"),
        "options": options,
        "models": models,
        "runtime_preflight": portable_path(
            output_dir / "runtime_preflight.json"
        ),
        "step_execution_manifest": portable_path(
            output_dir / "pipeline_steps.json"
        ),
    }
    provenance_path = output_dir / "job_manifest.json"
    _write_json(provenance_path, provenance)

    try:
        pipeline_result = run_final_pipeline(
            normalized["requirement"],
            output_dir=output_dir,
            use_llm_step1=options["use_llm_step1"],
            step1_model=models["step1"],
            require_gazetteer=options["require_gazetteer"],
            use_llm_narrative=options["use_llm_narrative"],
            narrative_model=models["narrative"],
            allow_narrative_fallback=options["allow_narrative_fallback"],
            retrieve_data=options["retrieve_data"],
            retrieval_limit=options["retrieval_limit"],
            chart_subtype_choice=options["chart_subtype_choice"],
            layout_selection_mode=options["layout_selection_mode"],
            layout_document_choice=options["layout_document_choice"],
            layout_candidate_limit=options["layout_candidate_limit"],
            aesthetic_policy=options["aesthetic_policy"],
            decoration_model=models["decoration"],
            image_model=models["image"],
            map_provider=options["map_provider"],
            review_mode=options["review_mode"],
            semantic_model=models["semantic_reviewer"],
            visual_model=models["visual_reviewer"],
            revision_model=models["revision"],
            max_review_rounds=options["max_review_rounds"],
        )
    except Exception as exc:
        provenance.update(
            {
                "status": "failed",
                "completed_at": _utc_now(),
                "error": {
                    "type": type(exc).__name__,
                    "message": str(exc),
                },
            }
        )
        _write_json(provenance_path, provenance)
        raise

    selection = pipeline_result.get("selection") or {}
    provenance.update(
        {
            "status": pipeline_result.get("status"),
            "completed_at": _utc_now(),
            "fact_packet_sha256": selection.get("fact_packet_sha256"),
            "pipeline_manifest": portable_path(
                output_dir / "final_pipeline_run.json"
            ),
            "result_directory": pipeline_result.get("artifacts", {}).get(
                "result"
            ),
            "published_result": pipeline_result.get("published_result"),
        }
    )
    _write_json(provenance_path, provenance)
    return provenance


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run one canonical ClearVis JSON input through retrieval, "
            "selection, rendering, and multi-agent review."
        )
    )
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument(
        "--skip-preflight",
        action="store_true",
        help="Intended only for unit tests and controlled diagnostics.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    manifest = run_job(
        args.input,
        output_dir=args.output_dir,
        skip_preflight=args.skip_preflight,
    )
    print(
        json.dumps(
            {
                "status": manifest.get("status"),
                "request_id": manifest.get("request_id"),
                "job_manifest": manifest.get("job_manifest"),
                "result_directory": manifest.get("result_directory"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
