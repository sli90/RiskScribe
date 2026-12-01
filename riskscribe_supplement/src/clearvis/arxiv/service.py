"""Public requirement-to-SVG boundary, with explicit evidence and fitting failure."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .evidence import resolve_evidence
from .intake import IntakeError, prepare_manifest
from .workflow import ARTIFACT_FILES, run_manifest


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def generate(payload: dict, output_dir: Path, *, completion=None) -> dict:
    """Generate in a fresh directory. A failed request never serves a prior SVG."""
    out = Path(output_dir)
    if out.exists() and any(out.iterdir()):
        return {"status": "validation_failed", "code": "output_not_empty",
                "message": "Choose an empty output directory for this request.", "artifacts": {}}
    out.mkdir(parents=True, exist_ok=True)
    try:
        if not isinstance(payload, dict):
            raise IntakeError("Input must be a JSON object.")
        allowed = {"request", "orientation", "tables", "plan", "manifest", "model", "make_preview"}
        if set(payload) - allowed:
            raise IntakeError("Unsupported request fields: " + ", ".join(sorted(set(payload)-allowed)))
        manifest = payload.get("manifest")
        if manifest is None:
            request = payload.get("request")
            if not isinstance(request, str) or not request.strip() or len(request) > 20000:
                raise IntakeError("Enter a requirement of at most 20,000 characters.")
            supplied = payload.get("tables")
            if supplied is not None and not isinstance(supplied, list):
                raise IntakeError("Optional tables must be a JSON array.")
            evidence = resolve_evidence(request, supplied_tables=supplied)
            _write(out / "intake" / "evidence.json", evidence)
            if evidence.get("status") != "ready":
                result = {"status": "needs_data", "code": "missing_evidence",
                          "message": evidence.get("message") or next(iter(evidence.get("evidence_notes", [])), "The available evidence does not cover this requirement. Supply the missing source tables."),
                          "evidence_notes": evidence.get("evidence_notes", []),
                          "artifacts": {"evidence": "intake/evidence.json"}}
                return _failure(out, result)
            manifest, record = prepare_manifest(request, evidence, out, orientation=payload.get("orientation", "portrait"),
                plan=payload.get("plan"), model=payload.get("model"), completion=completion)
        else:
            if payload.get("plan") is not None or payload.get("tables") is not None:
                raise IntakeError("Manifest replay cannot also replace tables or supply a new story plan.")
            if not isinstance(manifest, dict):
                raise IntakeError("A replay manifest must be a JSON object.")
            if payload.get("request") and payload["request"] != manifest.get("requirement"):
                raise IntakeError("A saved manifest cannot be reused for a different requirement.")
            record = {"mode": "manifest_replay", "llm_called": False}
        result = run_manifest(manifest, out, make_preview=payload.get("make_preview", True))
        result["intake"] = record
        artifacts = result.setdefault("artifacts", {})
        for key, relative in {"intake_plan": "intake/plan.json", "evidence": "intake/evidence.json",
                              "intake_record": "intake/record.json", "intake_attempts": "intake/attempts.json"}.items():
            if (out / relative).is_file():
                artifacts[key] = relative
        result.setdefault("message", "Verified informative SVG is ready." if result.get("status") == "completed"
                          else result.get("failure", {}).get("message", "No verified SVG was produced. Inspect the validation and fitting reports."))
        if result.get("failure"):
            result["error_code"] = result["failure"]["code"]
        if result.get("status") == "completed":
            result["summary"] = {
                "title": manifest["title"], "canvas": manifest["canvas"],
                "content_counts": manifest["story_design"]["declared_counts"],
                "selected_reference": result["reference_id"], "selected_template": result["template_id"],
                "structural_category": result["layout"]["reference_organization"],
                "body_font_size": result["layout"]["body_font_size"],
                "reference_search_complete": result["layout"]["search"]["reference_search_complete"],
                "chart_and_layout_content_locked": True, "grammar_fallback_used": False,
                "decoration_executed": False,
            }
            result["checks"] = {"layout_passed": result["verification"]["passed"],
                                "svg_scene_matches_measurements": result["verification"]["svg"]["serialized_scene_matches_measured_geometry"],
                                "svg_preserves_text": result["verification"]["svg"]["visible_text_preserved"],
                                "svg_items_present_once": result["verification"]["svg"]["all_required_items_present_once"]}
        _write(out / "result.json", result)
        return result
    except IntakeError as exc:
        return _failure(out, {"status": exc.status, "code": exc.code, "message": str(exc), "artifacts": {}})
    except (ValueError, TypeError, KeyError) as exc:
        return _failure(out, {"status": "validation_failed", "code": "invalid_content",
                             "message": str(exc), "artifacts": {}})
    except Exception as exc:
        # Do not return provider credentials, local paths, or a traceback to the UI.
        return _failure(out, {"status": "error", "code": "generation_error",
                             "message": f"Generation could not finish ({type(exc).__name__}). Check the server configuration and installed dependencies.",
                             "artifacts": {}})


def _failure(out: Path, result: dict) -> dict:
    for key in ("svg", "png", "decoration_handoff"):
        path = out / ARTIFACT_FILES[key]
        if path.is_file() or path.is_symlink():
            path.unlink()
    ledger = {"status": result["status"], "completed_stages": [], "failed_stage": "content_manifest",
              "rule_fallback_enabled": False, "decoration_enabled": False,
              "message": result["message"]}
    _write(out / "intake_failure.json", ledger)
    result.setdefault("artifacts", {})["ledger"] = "intake_failure.json"
    for key, relative in {"evidence": "intake/evidence.json", "intake_attempts": "intake/attempts.json"}.items():
        if (out / relative).is_file():
            result["artifacts"][key] = relative
    _write(out / "result.json", result)
    return result
