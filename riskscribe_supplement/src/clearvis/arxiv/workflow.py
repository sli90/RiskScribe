"""Offline, reference-only execution of a frozen RiskScribe content manifest.

Requirement intake is a separate adapter. This module never contacts an LLM,
reads credentials, changes evidence, or invokes decoration.
"""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import gzip
import hashlib
import json
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from .layout.chart_selection import ChartSelectionError, canonical_hash, select_case
from .layout.engine import CONFIG, Planner, layout_policy, rank_references, solve_case, verify_layout
from .layout.render import item_plan, render_svg, validate_item, verify_svg
from .layout.templates import SUPPORTED_ORGANIZATIONS, validate_template
from .story_contract import validate_story_manifest


RESOURCES = Path(__file__).resolve().parent / "resources"
WORKFLOW_VERSION = "riskscribe-arxiv-reference-only-v1"
BANK_SHA256 = "d5a9c9b978c578dd21036340f8c75682a1a4d224c1977884b9b4de10d6507d29"
ARTIFACT_FILES = {
    "manifest": "manifest.json",
    "resolved_manifest": "resolved_manifest.json",
    "manifest_validation": "manifest_validation.json",
    "chart_selection": "chart_selection.json",
    "reference_bank": "reference_bank.json",
    "measurement": "measurement.json",
    "retrieval": "retrieval.json",
    "layout": "layout.json",
    "fitted_measurements": "fitted_measurements.json",
    "verification": "verification.json",
    "candidate_trace": "candidate_trace.json",
    "category_comparison": "category_comparison.json",
    "selected_reference": "selected_reference.json",
    "source_snapshot": "source_snapshot.json",
    "svg": "infographic.svg",
    "png": "infographic.png",
    "decoration_handoff": "decoration_handoff.json",
    "reproduction": "reproduction.json",
    "failure": "failure.json",
    "progress": "progress.json",
    "result": "result.json",
}


def _read_resource(name: str) -> Any:
    return json.loads((RESOURCES / name).read_text(encoding="utf-8"))


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False,
                               allow_nan=False) + "\n", encoding="utf-8")


@lru_cache(maxsize=1)
def load_templates() -> list[dict]:
    """Load the complete frozen bank; check both byte integrity and tree contracts."""
    raw = gzip.decompress((RESOURCES / "reference_templates.json.gz").read_bytes())
    if hashlib.sha256(raw).hexdigest() != BANK_SHA256:
        raise ValueError("Bundled reference bank SHA256 mismatch")
    templates = json.loads(raw)
    if len(templates) != 1519 or len({t["id"] for t in templates}) != len(templates):
        raise ValueError("Bundled reference bank is incomplete or has duplicate template IDs")
    for template in templates:
        validate_template(template)
    return templates


def validate_raw_manifest(manifest: dict) -> dict:
    """Validate schema, content locks, story claims, and source identity links."""
    # Reject NaN, infinity, non-JSON objects and mixed/non-string dictionary keys
    # before persisting anything claimed to be a canonical frozen input.
    canonical_hash(manifest)
    Draft202012Validator(_read_resource("manifest.schema.json")).validate(manifest)
    unlocked = {key: value for key, value in manifest.items() if key != "content_manifest_sha256"}
    if canonical_hash(unlocked) != manifest["content_manifest_sha256"]:
        raise ValueError("Content manifest hash mismatch; explicitly freeze changed inputs")
    minimum = manifest["typography"]["minimum_body_font"]
    if minimum < 20 or min(manifest["typography"]["body_font_sizes"]) < minimum:
        raise ValueError("Body font options must preserve the readable minimum of 20 units")
    item_ids = {item["id"] for item in manifest["content"]}
    owners = [item_id for bindings in manifest["story_roles"].values() for item_id in bindings]
    if len(owners) != len(set(owners)) or set(owners) != item_ids | {"title", "sources"}:
        raise ValueError("Every item, title and sources must belong to exactly one story role")
    if "title" not in manifest["story_roles"]["hook_situation"] or "sources" not in manifest["story_roles"]["source"]:
        raise ValueError("Title and source metadata must retain their hook and source roles")
    for item in manifest["content"]:
        if item["id"] not in manifest["story_roles"][item["role"]]:
            raise ValueError(f"Story role ownership differs from item role for {item['id']}")
    source_ids = [source["source_id"] for source in manifest["sources"]]
    if any(not sid.strip() for sid in source_ids) or len(source_ids) != len(set(source_ids)):
        raise ValueError("Source IDs must be nonempty and unique")
    for item in manifest["content"]:
        if not set(item["source_ids"]) <= set(source_ids):
            raise ValueError(f"Unknown source ID for content item {item['id']}")
        if item["kind"] == "chart" and canonical_hash(item["table"]) != item["table_sha256"]:
            raise ValueError(f"Chart table hash mismatch for {item['id']}")
    reference_ids = [entry["id"] for entry in _read_resource("storytelling_references.json")["references"]]
    story = validate_story_manifest(manifest, reference_ids)
    return {"passed": True, "content_manifest_sha256": manifest["content_manifest_sha256"],
            "story": story, "source_ids": source_ids,
            "source_verification": "Supplied source receipts and table integrity checked; upstream source truth is not independently certified."}


def validate_manifest(manifest: dict) -> dict:
    """Public intake validation; raises a schema or content error."""
    return validate_raw_manifest(manifest)


def measure_content(manifest: dict) -> tuple[dict, Planner]:
    """Probe exact content independently of templates, using the final SVG renderer."""
    planner = Planner(manifest)
    widths = sorted({340, int(planner.width), *[
        math.floor((planner.width - (n - 1) * planner.gap) / n / 2) * 2
        for n in (2, 3, 4)]})
    profiles = []
    for item in manifest["content"]:
        for width in widths:
            for font in manifest["typography"]["body_font_sizes"]:
                for scale in CONFIG["chart_scales"] if item["kind"] == "chart" else [1.0]:
                    profile = {"item_id": item["id"], "kind": item["kind"], "width": width,
                               "body_font": font, "chart_scale": scale}
                    try:
                        plan = item_plan(item, width, font, scale)
                        errors = validate_item(plan)
                        profile.update(height=plan["height"], errors=errors,
                                       status="REJECTED_PROFILE" if errors else "VALID_PROFILE",
                                       text_line_count=len(plan["runs"]),
                                       chart_mark_count=len(plan.get("chart_marks", [])))
                    except ValueError as exc:
                        profile.update(status="REJECTED_PROFILE", errors=[str(exc)])
                    profiles.append(profile)
    return ({"case_id": manifest["case_id"], "canvas": manifest["canvas"],
             "content_sha256": canonical_hash(manifest),
             "header_height": planner.head["height"], "footer_height": planner.foot["height"],
             "presentation_policy": CONFIG["presentation_policy"],
             "body": {"x": planner.margin, "y": planner.y, "width": planner.width, "height": planner.height},
             "profiles": profiles,
             "note": "Probe widths are inspectable evidence; every candidate width is remeasured during fitting."}, planner)


def run_manifest(manifest: dict, output_dir: Path, *, make_preview: bool = False) -> dict:
    """Validate, lock charts, measure, retrieve, fit and render one frozen story.

    Returned artifact paths are relative to output_dir. Failures persist a report
    and progress ledger, with no SVG or decoration handoff. Reusing a run directory
    replaces only this workflow's named artifacts, preventing stale success files.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    for filename in ARTIFACT_FILES.values():
        path = output_dir / filename
        if path.is_file() or path.is_symlink():
            path.unlink()
    artifacts: dict[str, str] = {}
    events: list[dict] = []
    current_stage = "manifest_validation"
    case_id = manifest.get("case_id") if isinstance(manifest, dict) else None

    def save(key: str, value: Any) -> None:
        _write_json(output_dir / ARTIFACT_FILES[key], value)
        artifacts[key] = ARTIFACT_FILES[key]

    def progress(stage: str, status: str = "completed", **details: Any) -> None:
        events.append({"sequence": len(events) + 1, "stage": stage, "status": status, **details})
        save("progress", {"workflow_version": WORKFLOW_VERSION, "case_id": case_id, "events": events})

    def finish(status: str, **details: Any) -> dict:
        result = {"workflow_version": WORKFLOW_VERSION, "case_id": case_id, "status": status,
                  "reference_only": True, "decoration_executed": False,
                  "artifacts": dict(artifacts), **details}
        for alias, key in (("handoff", "decoration_handoff"), ("ledger", "progress"), ("selection", "layout")):
            if key in artifacts:
                result["artifacts"][alias] = artifacts[key]
        result["artifacts"]["result"] = ARTIFACT_FILES["result"]
        save("result", result)
        return result

    def fail(status: str, code: str, message: str, **details: Any) -> dict:
        failure = {"status": status, "stage": current_stage, "code": code,
                   "message": message, "details": details,
                   "svg_generated": False, "reference_only": True}
        # A late verification failure must not leave an unverified deliverable.
        for key in ("svg", "png", "decoration_handoff"):
            path = output_dir / ARTIFACT_FILES[key]
            if path.exists():
                path.unlink()
            artifacts.pop(key, None)
        save("failure", failure)
        progress(current_stage, "failed", code=code)
        return finish(status, failure=failure)

    try:
        progress(current_stage, "running")
        validation = validate_raw_manifest(manifest)
        frozen = deepcopy(manifest)
        save("manifest", frozen)
        save("manifest_validation", validation)
        save("source_snapshot", {"sources": frozen["sources"],
                                 "tables": {item["id"]: {"table": item["table"],
                                            "table_sha256": item["table_sha256"],
                                            "source_ids": item["source_ids"],
                                            "transformations": item["transformations"]}
                                            for item in frozen["content"] if item["kind"] == "chart"}})
        progress(current_stage)

        current_stage = "chart_selection"
        progress(current_stage, "running")
        resolved, decisions = select_case(frozen)
        Draft202012Validator(_read_resource("resolved_manifest.schema.json")).validate(resolved)
        save("resolved_manifest", resolved)
        save("chart_selection", decisions)
        progress(current_stage, selected_chart_count=len(decisions["decisions"]))

        current_stage = "reference_bank"
        progress(current_stage, "running")
        templates = load_templates()
        save("reference_bank", {"template_file_sha256": BANK_SHA256, "template_count": len(templates),
                                "organizations": list(SUPPORTED_ORGANIZATIONS),
                                "compiler_provenance": _read_resource("reference_templates.audit.json")})
        progress(current_stage, template_count=len(templates))

        current_stage = "content_measurement"
        progress(current_stage, "running")
        measurements, planner = measure_content(resolved)
        save("measurement", measurements)
        progress(current_stage, profile_count=len(measurements["profiles"]))

        current_stage = "reference_retrieval"
        progress(current_stage, "running")
        if measurements["content_sha256"] != canonical_hash(resolved):
            raise ValueError("Measured content hash does not match chart-locked content")
        ranked = rank_references(resolved, templates, planner)
        ranking = [{"rank": index + 1, "score": score, "template_id": tid,
                    "reference_id": template["reference_id"], "organization": template["organization"],
                    "macro_slot_count": len(template["slots"])}
                   for index, (score, tid, template) in enumerate(ranked)]
        retrieval = {"content_sha256": canonical_hash(resolved), "template_file_sha256": BANK_SHA256,
                     "total_compatible": len(ranking), "ranking": ranking,
                     "selection_policy": layout_policy(resolved),
                     "ranking_note": "Preliminary order only; every compatible reference is evaluated."}
        save("retrieval", retrieval)
        progress(current_stage, compatible_count=len(ranking))

        current_stage = "feasibility_optimization"
        progress(current_stage, "running")
        solved = solve_case(resolved, templates, reference_ranking=ranking)
        for key, field in (("layout", "layout"), ("verification", "verification"),
                           ("candidate_trace", "trace"), ("category_comparison", "category_comparison")):
            save(key, solved[field])
        layout = solved["layout"]
        if layout["status"] != "FEASIBLE" or not solved["verification"]["passed"]:
            return fail("no_feasible_layout", "NO_VERIFIED_LAYOUTBANK_FIT",
                        "No verified reference layout fits the locked content on the declared canvas.",
                        search=layout["search"], verification=solved["verification"])
        if layout["branch"] != "reference" or not layout["search"]["reference_search_complete"]:
            raise ValueError("A complete verified reference search is required before rendering")
        save("fitted_measurements", solved["plans"])
        selected = next(template for template in templates if template["id"] == layout["template_id"])
        save("selected_reference", selected)
        progress(current_stage, template_id=layout["template_id"], reference_id=layout["reference_id"])

        current_stage = "informative_svg"
        progress(current_stage, "running")
        verification = verify_layout(resolved, layout, solved["plans"])
        if not verification["passed"]:
            raise ValueError("Final layout verification failed")
        svg = render_svg(resolved, layout, solved["plans"])
        verification["svg"] = verify_svg(svg, resolved, layout)
        save("verification", verification)
        (output_dir / ARTIFACT_FILES["svg"]).write_text(svg, encoding="utf-8")
        artifacts["svg"] = ARTIFACT_FILES["svg"]
        svg_hash = hashlib.sha256(svg.encode("utf-8")).hexdigest()
        preview = {"requested": make_preview, "status": "not_requested"}
        if make_preview:
            try:
                rasterizer = shutil.which("rsvg-convert")
                if rasterizer:
                    subprocess.run([rasterizer, "-w", str(resolved["canvas"]["width"]), "-o",
                                    str(output_dir / ARTIFACT_FILES["png"]),
                                    str(output_dir / ARTIFACT_FILES["svg"])],
                                   check=True, capture_output=True, timeout=30)
                else:
                    import cairosvg
                    cairosvg.svg2png(bytestring=svg.encode("utf-8"),
                                    write_to=str(output_dir / ARTIFACT_FILES["png"]),
                                    output_width=resolved["canvas"]["width"], output_height=resolved["canvas"]["height"])
                artifacts["png"] = ARTIFACT_FILES["png"]
                preview["status"] = "created"
            except (ImportError, OSError, ValueError, subprocess.SubprocessError) as exc:
                (output_dir / ARTIFACT_FILES["png"]).unlink(missing_ok=True)
                preview.update(status="unavailable", reason=str(exc))
        progress(current_stage, svg_sha256=svg_hash)

        current_stage = "decoration_handoff"
        save("decoration_handoff", {"schema_version": "1.0", "status": "ready", "decoration_executed": False,
                                   "informative_svg": ARTIFACT_FILES["svg"], "svg_sha256": svg_hash,
                                   "manifest": ARTIFACT_FILES["resolved_manifest"],
                                   "content_sha256": canonical_hash(resolved),
                                   "layout": ARTIFACT_FILES["layout"], "layout_sha256": layout["layout_sha256"],
                                   "reference_id": layout["reference_id"], "template_id": layout["template_id"],
                                   "foreground_geometry_locked": True, "content_locked": True,
                                   "canvas": resolved["canvas"], "boxes": layout["boxes"],
                                   "required_policy": "Preserve all foreground text, chart marks, data, labels, geometry and provenance."})
        progress(current_stage)
        hashes = {key: hashlib.sha256((output_dir / path).read_bytes()).hexdigest()
                  for key, path in sorted(artifacts.items()) if key not in {"progress", "result", "reproduction"}}
        save("reproduction", {"workflow_version": WORKFLOW_VERSION, "reference_bank_sha256": BANK_SHA256,
                              "input_manifest_sha256": canonical_hash(frozen),
                              "resolved_manifest_sha256": canonical_hash(resolved),
                              "layout_sha256": layout["layout_sha256"], "svg_sha256": svg_hash,
                              "artifact_sha256": hashes,
                              "policy": "Finite deterministic search; no timestamps or random seeds influence SVG/layout artifacts."})
        return finish("completed", manifest={"case_id": case_id, "title": resolved["title"],
                      "content_sha256": canonical_hash(resolved)}, layout=layout,
                      verification=verification, preview=preview,
                      reference_id=layout["reference_id"], template_id=layout["template_id"],
                      content_sha256=canonical_hash(resolved), svg_sha256=svg_hash)
    except ChartSelectionError as exc:
        return fail("unsupported_chart", exc.code, str(exc), selector=exc.as_dict())
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        return fail("validation_failed", "INVALID_MANIFEST_OR_RENDER_CONTRACT", str(exc))
    except Exception as exc:
        # jsonschema.ValidationError is intentionally caught separately from
        # programmer/runtime errors, which should retain their traceback.
        from jsonschema.exceptions import ValidationError
        if isinstance(exc, ValidationError):
            return fail("validation_failed", "MANIFEST_SCHEMA_VIOLATION", exc.message,
                        path=list(exc.absolute_path))
        raise
