"""Offline reports for the twenty-case OpenAI/Claude full-pipeline comparison.

Only this experiment's gallery, aggregate diagnostics, contact sheet and share
ZIPs are written. The module does not import model clients, edit artwork, run
native composition, or modify input packets and per-job receipts.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import quote
import uuid
import time
from zipfile import ZIP_STORED, ZipFile

from PIL import Image, ImageDraw, ImageFont, ImageOps


HERE = Path(__file__).resolve().parent
DEFAULT = HERE.parents[1] / "outputs/frozen_multimodel_20261128_v4"
METRICS = ("canonical", "chromium", "geometry", "contrast", "painted_surface_containment")
ALIASES = {
    "canonical": ("canonical", "canonical_passed", "canonical_preservation", "content_preservation"),
    "chromium": ("chromium", "chromium_passed"),
    "geometry": ("geometry", "geometry_passed"),
    "contrast": ("contrast", "contrast_passed", "wcag", "wcag_passed"),
    "painted_surface_containment": ("painted_surface_containment", "painted_surface_containment_passed", "surface_containment"),
}
STAGES = ("art_direction", "art", "fit", "rescue", "review", "validation", "export")
CONTROLLER_STAGES = ("art_direction", "background_generation", "initial_native_fit", "cpu_infrastructure_retry",
                     "stage2_prepare", "stage2_artwork_repair", "stage2_refit_and_validation",
                     "final_visual_review", "conditional_seam_rescue", "diagnostic_export")
INK, MUTED, PAPER = "#243E40", "#566B6E", "#F2F0E9"


def _read(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return default


def _write(path: Path, value: Any) -> None:
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".writing")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    for attempt in range(12):
        try:
            os.replace(temporary,path)
            break
        except PermissionError:
            if attempt==11:raise
            time.sleep(min(.05*(attempt+1),.4))


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_error(value: Any) -> str:
    return re.sub(r"(?:sk[-_]|AIza)[A-Za-z0-9_-]{12,}", "[REDACTED]", str(value))[:1500]


def _path(value: Any, root: Path, folder: Path | None = None) -> Path | None:
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    candidates = [path] if path.is_absolute() else ([folder / path] if folder else []) + [root / path]
    return next((candidate.resolve() for candidate in candidates if candidate.is_file()), None)


def _href(path: Path | str | None, root: Path) -> str:
    if path is None:
        return ""
    path = Path(path)
    try:
        return quote(os.path.relpath(path, root).replace("\\", "/"), safe="/:@")
    except ValueError:
        return path.resolve().as_uri()


def _dict(value: Any, root: Path, folder: Path) -> dict:
    if isinstance(value, dict):
        return value
    path = _path(value, root, folder)
    return _read(path, {}) if path and path.suffix.lower() == ".json" else {}


def _first(objects: list[dict], names: tuple[str, ...] | list[str], default=None):
    for obj in objects:
        for name in names:
            value = obj
            for part in name.split("."):
                value = value.get(part) if isinstance(value, dict) else None
            if value is not None:
                return value
    return default


def _expanded(objects: list[dict], root: Path, folder: Path) -> list[dict]:
    result = [obj for obj in objects if isinstance(obj, dict)]
    for _ in range(2):
        extra = []
        for obj in result:
            for key in ("generation", "receipt", "generation_receipt", "provider_metadata", "metadata", "output", "result"):
                child = _dict(obj.get(key), root, folder)
                if child and child not in result and child not in extra:
                    extra.append(child)
        result += extra
    return result


def _stage(job: dict, names: tuple[str, ...], defaults: tuple[str, ...], root: Path, folder: Path) -> dict:
    for name in names:
        if name in job:
            value = _dict(job[name], root, folder)
            if value:
                return value
            if isinstance(job[name], str) and not _path(job[name], root, folder):
                return {"status": job[name]}
    for name in defaults:
        value = _read(folder / name, {})
        if isinstance(value, dict) and value:
            return value
    return {}


def _boolean(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, dict):
        for key in ("passed", "pass", "ok", "valid", "success"):
            if isinstance(value.get(key), bool):
                return value[key]
        value = value.get("status")
    if isinstance(value, str):
        if value.lower() in {"passed", "pass", "valid", "ok"}:
            return True
        if value.lower() in {"failed", "fail", "invalid"}:
            return False
    return None


def _status(stage: dict) -> str:
    value = stage.get("status", stage.get("state"))
    if value is not None:
        return str(value)
    if isinstance(stage.get("approved"), bool):
        return "approved" if stage["approved"] else "unresolved"
    return "recorded" if stage else "not_started"


def _count(value: dict, *, canonical_ledger: bool = False) -> tuple[int | None, str]:
    for key in ("application_dispatches", "application_image_calls", "api_calls", "dispatches", "count", "api_call_count", "api_calls_attempted", "image_api_calls"):
        if isinstance(value.get(key), int) and not isinstance(value[key], bool):
            return value[key], key
    if isinstance(value.get("request_dispatched"), bool):
        return int(value["request_dispatched"]), "request_dispatched"
    if canonical_ledger and str(value.get("status", "")).lower() not in {"planned", "pending", "not_started", "held", "skipped"}:
        return 1, "one canonical call-ledger record"
    return None, "not recorded"


def _calls(job: dict, stages: dict[str, dict], profile: dict, root: Path, folder: Path) -> tuple[list[dict], bool]:
    # The controller copies api_receipt objects into several job stages. They
    # are provenance echoes, never additional dispatches. Only durable ledger
    # files are counted; resumed invocations see the same file once.
    sources = []
    for path in sorted(folder.rglob("ledger.json")):
        item = _read(path, {})
        sources.append((path, None, item if isinstance(item, dict) else {}, False))
    for path in sorted(folder.rglob("masked_image_calls.json")):
        values = _read(path, [])
        if isinstance(values, list):
            sources += [(path, index, item, True) for index, item in enumerate(values) if isinstance(item, dict)]
    result = []
    for path, index, item, masked in sources:
        kind = str(_first([item], ("purpose", "stage", "kind"), "raster_seam_edit" if masked else "unknown"))
        requested = _first([item], ("requested_model", "model_requested", "model"))
        actual = _first([item], ("returned_model", "returned_model_id", "actual_model", "returned_model_version", "model_version"))
        count, count_source = _count(item, canonical_ledger=masked)
        identity = str(path) + ("#" + str(index) if index is not None else "")
        result.append({"kind": kind, "requested_model": requested, "actual_model": actual,
                       "dispatches": count, "dispatch_count_source": count_source,
                       "status": item.get("status"), "call_id": identity,
                       "ledger_path": str(path), "ledger_entry_index": index})
    receipts_echoed = any(bool(stage.get("api_receipt")) for stage in stages.values())
    complete = all(call["dispatches"] is not None for call in result) and (bool(result) or not receipts_echoed)
    return result, complete


def _size(path: Path | None):
    if path:
        try:
            with Image.open(path) as picture:
                return list(picture.size)
        except (OSError, ValueError):
            pass
    return None


def _load(root: Path) -> tuple[dict, list[dict], list[dict], list[dict]]:
    config = _read(root / "experiment.json", {})
    profiles = config.get("profiles", [])
    if {profile.get("id") for profile in profiles} != {"gpt", "claude", "gemini"} or len(profiles) != 3 or len(config.get("cases", [])) != 20:
        raise ValueError("A prepared twenty-case, three-provider experiment.json is required.")
    references = _read(root / "references" / "manifest.json", {})
    reference_rows = references.get("cases", []) if isinstance(references, dict) else []
    reference_index = {}
    for reference in reference_rows:
        if not isinstance(reference, dict):
            continue
        path = _path(reference.get("original_layout_path"), root)
        if (path and path.is_relative_to(root / "references")
                and reference.get("canonical_source_matches_current_input") is True
                and _sha(path) == reference.get("original_layout_png_sha256")):
            reference_index[reference.get("case_id")] = reference
    cases, records = [], []
    for entry in config["cases"]:
        identity = entry.get("case_id", entry.get("id")) if isinstance(entry, dict) else str(entry)
        packet = _read(root / "inputs" / identity / "case_info.json", {}) or _read(root / "inputs" / identity / "case.json", {})
        case = {**(entry if isinstance(entry, dict) else {}), **packet, "case_id": identity}
        reference = reference_index.get(identity)
        if reference and reference.get("canonical_svg_sha256") == packet.get("original_source_svg_sha256"):
            case["original_layout_path"] = reference["original_layout_path"]
            case["original_reference_verified"] = True
            case["original_reference_receipt_path"] = str(Path(reference["original_layout_path"]).parent / "reference_receipt.json")
        cases.append(case)
        for profile in profiles:
            folder = root / "jobs" / profile["id"] / identity
            job = _read(folder / "job.json", {})
            declared_stages = job.get("stages", {}) if isinstance(job.get("stages"), dict) else {}
            stages = {
                "art_direction": _stage(job, ("art_direction", "direction", "planning"), ("direction/art_direction.json", "art_direction.json", "planning.json"), root, folder),
                "art": _stage(job, ("art", "generation", "art_generation"), ("art/artwork.json", "art/generation.json", "generation.json", "art_generation.json"), root, folder),
                "fit": _stage(job, ("fit", "fitting", "reflow"), ("fit.json", "fit/report.json"), root, folder),
                "rescue": _stage(job, ("rescue", "repair", "seam_rescue"), ("rescue.json", "rescue/report.json"), root, folder),
                "review": _stage(job, ("review", "visual_review"), ("review.json", "review/review.json", "visual_review.json"), root, folder),
                "validation": _stage(job, ("diagnostics", "validation"), ("diagnostics.json", "validation.json"), root, folder),
                "export": _stage(job, ("final", "export", "composition"), ("composition/composition_summary.json",), root, folder),
            }
            art = _expanded([stages["art"]], root, folder)
            final = _expanded([stages["export"]], root, folder)
            raw = _path(_first(art + [job], ("png", "background_png", "raw_background_path", "artwork_png", "artwork_path", "rendered_png", "rendered_png_path", "raw_artwork_path", "art_png", "background_path")), root, folder)
            raw_svg = _path(_first(art + [job], ("svg", "background_svg", "artwork_svg_path", "svg_path", "generated_svg_path", "art_svg")), root, folder)
            png = _path(_first(final + [job], ("png", "final_png_path", "final_png", "final_infographic_png")), root, folder)
            svg = _path(_first(final + [job], ("svg", "final_svg_path", "final_svg", "final_infographic_svg")), root, folder)
            composed_art = _path(_first([stages["fit"], job.get("repair_art", {})] + art, ("artwork_path", "native_background_path", "raw_background_path")), root, folder)
            original = _path(_first([case, job], ("original_layout_path", "original_png_path", "original_layout_png", "original.png", "input.png", "original_png")), root, folder)
            if original is None:
                original = next((candidate for candidate in (root / "inputs" / identity / "original_layout.png", root / "inputs" / identity / "original.png") if candidate.is_file()), None)
            if original and not case.get("original_layout_path"):
                case["original_layout_path"] = str(original)
            diagnostics = {metric: _boolean(_first([stages["validation"], job], ALIASES[metric])) for metric in METRICS}
            calls, complete_counts = _calls(job, stages, profile, root, folder)
            approved_recorded = job.get("approved") if isinstance(job.get("approved"), bool) else None
            diagnostics_complete = all(isinstance(value, bool) for value in diagnostics.values())
            diagnostics_passed = diagnostics_complete and all(diagnostics.values())
            status = str(job.get("status", "planned"))
            active = status.lower() in {"running", "started", "generating", "composing", "fitting", "reviewing", "rescuing", "in_progress", "pending"}
            terminal = job["terminal"] if isinstance(job.get("terminal"), bool) else bool(job) and not active and (isinstance(approved_recorded, bool) or status.lower() in {"completed", "complete", "approved", "unresolved", "unapproved_integration", "stage_failed", "failed", "finished", "exported"})
            review_approved = stages["review"].get("approved")
            approved = approved_recorded is True and terminal and review_approved is True and diagnostics_passed and png is not None and svg is not None
            if approved:
                display = "Approved by pipeline; native diagnostics pass"
            elif png:
                display = "Unapproved diagnostic fallback export" if job.get("diagnostic_export") else "Unapproved export — inspect diagnostics"
            elif terminal or status.lower() in {"failed", "stage_failed", "error", "unresolved", "blocked"}:
                display = "Unresolved — no final export"
            elif job:
                display = status.replace("_", " ").capitalize()
            else:
                display = "Planned"
            error = _first([job, stages["art"], stages["fit"], stages["rescue"], stages["review"]], ("error", "failure_reason", "reason"))
            art_requested = _first(art, ("requested_model", "requested_model_id", "model_id", "model"), profile.get("art_model"))
            art_actual = _first(art, ("returned_model_version", "returned_model", "returned_model_id", "actual_model", "model_version"))
            review = _expanded([stages["review"]], root, folder)
            review_path = _path(_first([declared_stages.get("final_visual_review", {})], ("path",)), root, folder)
            if review_path is None:
                review_path = _path("review.json", root, folder)
            if declared_stages:
                stage_names = [name for name in CONTROLLER_STAGES if name in declared_stages] + [name for name in declared_stages if name not in CONTROLLER_STAGES]
                stage_statuses = {name: _status(declared_stages[name]) for name in stage_names if isinstance(declared_stages[name], dict)}
            else:
                stage_statuses = {name: _status(stage) for name, stage in stages.items()}
            record = {
                "case_id": identity, "profile_id": profile["id"], "profile_label": profile.get("label", profile["id"]),
                "method": profile.get("method"), "status": status, "display_status": display,
                "approved_recorded": approved_recorded, "approved": approved, "terminal": terminal,
                "exported": png is not None, "complete_png_svg_export": png is not None and svg is not None,
                "diagnostics": diagnostics, "diagnostics_complete": diagnostics_complete, "diagnostics_passed": diagnostics_passed,
                "approval_diagnostic_conflict": approved_recorded is True and terminal and not approved,
                "stage_statuses": stage_statuses,
                "review_approved": review_approved,
                "review_summary": stages["review"].get("summary"),
                "review_issues": stages["review"].get("issues", []),
                "review_model_requested": _first(review, ("requested_model", "requested_model_id", "model_id", "model"), profile.get("reasoning_model")),
                "review_model_actual": _first(review, ("returned_model_version", "returned_model", "returned_model_id", "actual_model", "model_version")),
                "art_model_requested": art_requested, "art_model_actual": art_actual,
                "requested_art_size": _first(art, ("mapping.request_canvas", "request_canvas", "requested_size", "requested_resolution", "size")),
                "returned_art_size": _first(art, ("returned_size",), _size(raw)), "final_size": _size(png),
                "api_calls": calls, "call_counts_complete": complete_counts,
                "recorded_api_dispatches": sum(call["dispatches"] or 0 for call in calls),
                "original_layout_path": str(original) if original else None,
                "original_reference_verified": case.get("original_reference_verified", False),
                "raw_art_path": str(raw) if raw else None, "art_svg_path": str(raw_svg) if raw_svg else None,
                "composed_art_path": str(composed_art) if composed_art else None,
                "final_png_path": str(png) if png else None, "final_svg_path": str(svg) if svg else None,
                "job_report_path": str(folder / "job.json") if (folder / "job.json").is_file() else None,
                "review_report_path": str(review_path) if review_path else None,
                "failed_stage": job.get("failed_stage"),
                "repair_called": _first([declared_stages.get("conditional_seam_rescue", {})], ("called",), bool(job.get("repair_art"))),
                "diagnostic_export_only": bool(job.get("diagnostic_export")) and not approved,
                "text_pass_fraction": stages["validation"].get("text_pass_fraction"),
                "quantitative_pass_fraction": stages["validation"].get("quantitative_pass_fraction"),
                "error": _safe_error(error) if error else None,
            }
            record['approval_path']=('stage2_seam_rescue_pass' if record['repair_called'] else 'stage1_native_pass') if approved else ('not_approved' if terminal else 'pending')
            record['svg_code_repair_called']=any(call['kind']=='svg_code_repair' and
                isinstance(call.get('dispatches'),int) and call['dispatches']>0 for call in calls)
            records.append(record)
    return config, profiles, cases, records


def _statistics(rows: list[dict]) -> dict:
    calls = [call for row in rows for call in row["api_calls"]]
    kinds = Counter()
    models = Counter()
    for call in calls:
        kinds[call["kind"]] += call["dispatches"] or 0
        models[(str(call["requested_model"] or "not recorded"), str(call["actual_model"] or "not returned"))] += call["dispatches"] or 0
    return {"planned_cells": len(rows), "jobs_recorded": sum(row["status"] != "planned" for row in rows),
            "terminal_cases": sum(row["terminal"] for row in rows),
            "stage_failures": sum(row["status"] == "stage_failed" for row in rows),
            "raw_backgrounds": sum(row["raw_art_path"] is not None for row in rows),
            "native_png_exports": sum(row["exported"] for row in rows),
            "native_png_svg_exports": sum(row["complete_png_svg_export"] for row in rows),
            "approved": sum(row["approved"] for row in rows),
            "unapproved_exports": sum(row["exported"] and not row["approved"] for row in rows),
            "unresolved_without_export": sum(row["terminal"] and not row["exported"] for row in rows),
            "pending": sum(not row["terminal"] for row in rows),
            "diagnostics_complete": sum(row["diagnostics_complete"] for row in rows),
            "diagnostics_passed": sum(row["diagnostics_passed"] for row in rows),
            "metric_passes": {metric: sum(row["diagnostics"][metric] is True for row in rows) for metric in METRICS},
            "approval_diagnostic_conflicts": sum(row["approval_diagnostic_conflict"] for row in rows),
            "review_approvals": sum(row["review_approved"] is True for row in rows),
            "cases_with_repair": sum(row["repair_called"] is True for row in rows),
            "approval_paths": dict(Counter(row['approval_path'] for row in rows if row['approved'])),
            "cases_with_svg_code_correction": sum(row['svg_code_repair_called'] for row in rows),
            "diagnostic_fallback_exports": sum(row["diagnostic_export_only"] for row in rows),
            "recorded_api_dispatches": sum(row["recorded_api_dispatches"] for row in rows),
            "api_dispatches_by_kind": dict(kinds),
            "model_dispatches": [{"requested_model": key[0], "actual_model": key[1], "dispatches": value} for key, value in sorted(models.items())],
            "call_counts_complete_cells": sum(row["call_counts_complete"] for row in rows),
            "status_counts": dict(Counter(row["display_status"] for row in rows))}


def _badge(label: str, value: bool | None) -> str:
    state = "pass" if value is True else "fail" if value is False else "unmeasured"
    return '<span class="badge ' + state + '">' + html.escape(label) + ": " + state + "</span>"


def _review_badge(row: dict) -> str:
    decision = row.get("review_approved")
    state = "pass" if decision is True else "fail" if decision is False else "unmeasured"
    label = "pass" if decision is True else "fail" if decision is False else "pending"
    if row.get("stage_statuses", {}).get("final_visual_review") == "diagnostic_only":
        label += " (diagnostic only)"
    return '<span class="badge editorial-review ' + state + '">Editorial review: ' + label + '</span>'


def _picture(value: str | None, caption: str, root: Path) -> str:
    if not value:
        return '<figure><div class="placeholder">Not available</div><figcaption>' + html.escape(caption) + '</figcaption></figure>'
    link = html.escape(_href(value, root), quote=True)
    return '<figure><a href="' + link + '" target="_blank" rel="noopener"><img loading="lazy" src="' + link + '" alt="' + html.escape(caption, quote=True) + '"></a><figcaption>' + html.escape(caption) + '</figcaption></figure>'


def _gallery(root: Path, summary: dict, profiles: list[dict], cases: list[dict], records: list[dict]) -> None:
    sections = []
    for case in cases:
        identity = case["case_id"]
        cards = []
        for row in [row for row in records if row["case_id"] == identity]:
            links = []
            for key, label in (("final_svg_path", "Native SVG"), ("art_svg_path", "Artwork SVG source"), ("composed_art_path", "Background used for composition"), ("job_report_path", "Job report"), ("review_report_path", "Review record")):
                if row[key]:
                    links.append('<a href="' + html.escape(_href(row[key], root), quote=True) + '">' + label + '</a>')
            stages = ''.join('<span class="stage">' + html.escape(name.replace('_', ' ')) + ': ' + html.escape(status) + '</span>' for name, status in row["stage_statuses"].items())
            metrics = ''.join(_badge(metric.replace('_', ' '), row["diagnostics"][metric]) for metric in METRICS)
            model_text = 'Art requested: ' + str(row["art_model_requested"] or "not recorded") + ' | returned: ' + str(row["art_model_actual"] or "not returned")
            review_text = 'Review requested: ' + str(row["review_model_requested"] or "not recorded") + ' | returned: ' + str(row["review_model_actual"] or "not returned")
            counts = Counter()
            for call in row["api_calls"]:
                counts[call["kind"]] += call["dispatches"] or 0
            count_text = ', '.join(f'{kind}: {count}' for kind, count in sorted(counts.items())) or 'No call counts recorded'
            if not row["call_counts_complete"]:
                count_text += ' (ledger incomplete; this is not a zero-call claim)'
            call_rows = ''.join('<tr><td>' + html.escape(call['kind']) + '</td><td>' + html.escape(str(call['requested_model'] or 'not recorded')) + '</td><td>' + html.escape(str(call['actual_model'] or 'not returned')) + '</td><td>' + html.escape(str(call['dispatches'] if call['dispatches'] is not None else 'unrecorded')) + '</td><td>' + html.escape(str(call['status'] or 'not recorded')) + '</td></tr>' for call in row['api_calls'])
            call_detail = '<details class="call-ledger"><summary>Call ledger: requested and returned models</summary><table><thead><tr><th>Purpose</th><th>Requested</th><th>Returned</th><th>Calls</th><th>Status</th></tr></thead><tbody>' + call_rows + '</tbody></table></details>' if call_rows else ''
            review_detail = ''
            if row.get('review_summary') or row.get('review_issues'):
                issue_rows = []
                for issue in row.get('review_issues', []):
                    if isinstance(issue, dict):
                        label = str(issue.get('severity', 'observation')) + ': ' + str(_first([issue], ('description', 'detail', 'message', 'summary', 'issue', 'type', 'category'), 'See review record'))
                    else:
                        label = str(issue)
                    issue_rows.append('<li>' + html.escape(label) + '</li>')
                review_detail = '<details><summary>Model reviewer observations</summary><p class="small">' + html.escape(str(row.get('review_summary') or '')) + '</p><ul>' + ''.join(issue_rows) + '</ul></details>'
            diagnostic_note = '<p class="small"><strong>Diagnostic export only:</strong> original-position fallback has not been approved.</p>' if row.get('diagnostic_export_only') else ''
            error = '<details><summary>Failure / unresolved detail</summary><pre>' + html.escape(row["error"]) + '</pre></details>' if row["error"] else ''
            color = 'pass' if row["approved"] else 'fail' if row["terminal"] else 'unmeasured'
            cards.append(f'''<article class="profile-card" data-profile="{html.escape(row['profile_id'], quote=True)}" data-approved="{str(row['approved']).lower()}">
<h3>{html.escape(row['profile_label'])}</h3><p class="method">{html.escape(str(row['method'] or 'method not recorded'))}</p>
<p class="status {color}">{html.escape(row['display_status'])}</p>{diagnostic_note}<div class="images">{_picture(row['raw_art_path'], 'Initial generated artwork', root)}{_picture(row['final_png_path'], 'Final native composite', root)}</div>
<div class="badges">{metrics}{_review_badge(row)}</div><p class="small">{html.escape(model_text)}<br>{html.escape(review_text)}</p>
<p class="small">Requested art size: {html.escape(str(row['requested_art_size'] or 'not recorded'))} | returned/rendered: {html.escape(str(row['returned_art_size'] or 'not recorded'))} | final: {html.escape(str(row['final_size'] or 'not recorded'))}</p>
<p class="small">Recorded API dispatches: {row['recorded_api_dispatches']} ({html.escape(count_text)})</p>{call_detail}<div class="stages">{stages}</div>{review_detail}
<p class="links">{' · '.join(links)}</p>{error}</article>''')
        original = _picture(case.get("original_layout_path"), "Original native layout", root)
        if case.get("original_reference_verified") and _path(case.get("original_reference_receipt_path"), root):
            original += '<p class="small"><a href="' + html.escape(_href(case['original_reference_receipt_path'], root), quote=True) + '">Verified original-preview provenance</a> · freshly rendered from the current uploaded SVG at its native canvas size.</p>'
        sections.append('<section class="case" id="' + html.escape(identity, quote=True) + '"><h2>' + html.escape(identity) + '</h2><details class="original"><summary>Input SVG / original layout</summary>' + original + '</details><div class="comparison">' + ''.join(cards) + '</div></section>')
    profile_stats = ''.join('<li><strong>' + html.escape(profile.get('label', profile['id'])) + '</strong>: ' + str(profile['native_png_exports']) + '/20 PNG exports; ' + str(profile['approved']) + '/20 pipeline approvals; ' + str(profile['recorded_api_dispatches']) + ' recorded dispatches.</li>' for profile in summary['profiles'])
    packages = ''.join('<a href="' + html.escape(_href(value['archive'], root), quote=True) + '">' + html.escape(value['profile_label']) + ' PNG/background package</a> ' for value in summary.get('packages', []) if value.get('archive'))
    document = '''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>OpenAI / Claude full-pipeline comparison</title><style>
*{box-sizing:border-box}body{margin:0;background:#f2f0e9;color:#243e40;font:16px/1.45 system-ui,Segoe UI,sans-serif}main{max-width:1900px;margin:auto;padding:26px}h1{font-size:30px;margin:0 0 10px}h2{margin:0 0 12px}h3{margin:0;font-size:22px}p{margin:9px 0}.notice{padding:16px 20px;background:#fff3dd;border:1px solid #c19d61;border-radius:8px;margin:16px 0}.pipeline{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0}.pipeline span{padding:8px 10px;background:#e2e9e6;border-radius:5px}.case{padding:18px;border:1px solid #d0d8d4;border-radius:9px;background:#fffdf6;margin:25px 0}.comparison{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}.profile-card{padding:14px;background:#faf9f2;border:1px solid #d3ddd8;border-radius:7px;min-width:0}.images{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}figure{margin:0;min-width:0}figure img{width:100%;height:auto;max-height:650px;object-fit:contain;object-position:top;background:#e9e7df}figcaption{text-align:center;font-size:12px;padding:5px}.placeholder{min-height:220px;background:#e5e6de;display:flex;align-items:center;justify-content:center;color:#657472}.status{font-weight:650;padding:8px;border-radius:5px}.pass{background:#dfece0;color:#25593b}.fail{background:#f3dfcf;color:#7a3e22}.unmeasured{background:#e4e8e5;color:#506363}.badges,.stages{display:flex;flex-wrap:wrap;gap:5px}.badge{font-size:12px;padding:4px 7px;border-radius:5px}.stage{font-size:11px;padding:3px 5px;background:#e8ebe5;border-radius:4px}.method,.small{font-size:12px;color:#566b6e;overflow-wrap:anywhere}.links{font-size:13px}.original{margin:8px 0 16px}.original figure{max-width:240px;margin-top:10px}.original img{max-height:320px}.original summary{cursor:pointer}a{color:#245c77}pre{font-size:12px;white-space:pre-wrap;overflow-wrap:anywhere}.controls{padding:10px 0;display:flex;gap:15px;flex-wrap:wrap}.hidden{display:none!important}footer{font-size:12px;color:#566b6e;margin:22px 0}@media(max-width:1100px){.comparison{grid-template-columns:1fr}}@media(max-width:540px){main{padding:12px}.case{padding:11px}.profile-card{padding:9px}.images{gap:5px}h1{font-size:25px}}
</style></head><body><main>'''
    document = document.replace('</style>', '.call-ledger{margin:10px 0;overflow-x:auto}.call-ledger table{width:100%;min-width:600px;table-layout:fixed;border-collapse:collapse;font-size:11px}.call-ledger th,.call-ledger td{padding:5px;border:1px solid #d3ddd8;text-align:left;vertical-align:top;overflow-wrap:anywhere}.call-ledger th:nth-child(2),.call-ledger th:nth-child(3){width:27%}@media(max-width:540px){.call-ledger table{min-width:600px}.call-ledger th:first-child{width:20%}.call-ledger th:nth-child(4){width:6%}}</style>', 1)
    document = document.replace('OpenAI / Claude full-pipeline comparison','GPT / Claude / Gemini frozen full-pipeline comparison')
    document = document.replace('grid-template-columns:repeat(2,minmax(0,1fr));gap:18px','grid-template-columns:repeat(3,minmax(0,1fr));gap:18px')
    document += '<h1>GPT / Claude / Gemini full-pipeline comparison</h1><p>The same 20 revised SVG cases are processed by three complete art-generation, fitting, rescue and review workflows under one frozen code revision.</p>'
    document += '<div class="pipeline" aria-label="Pipeline stages"><span>Input SVG + canonical data</span><span>Art direction / background generation</span><span>CPU native fitting</span><span>Rescue if needed</span><span>Visual review</span><span>Native validation + export</span></div>'
    document += '<div class="notice"><strong>Different generation methods:</strong> OpenAI and Gemini generate raster artwork; Claude writes SVG artwork that Python renders. Each arm uses its own provider for art direction and review. Gemini seam edits are prompt-guided, followed by exact CPU mask enforcement. Requested and returned IDs, dimensions, calls and passive diagnostics appear per case. Review scores are not a cross-model ranking. Unapproved exports and failures remain visible.</div>'
    contact_link = '<a href="CONTACT_SHEET.png">All 60 comparison cells</a> · ' if (root / 'CONTACT_SHEET.png').is_file() else ''
    document += '<ul>' + profile_stats + '</ul><p>' + packages + '</p><p>' + contact_link + '<a href="batch_summary.json">Batch diagnostics</a> · <a href="failure_breakdown.json">Unresolved cases</a> · <a href="TIMING_SUMMARY.json">Timing breakdown</a> · <a href="freeze_manifest.json">Frozen protocol</a></p>'
    document += '<nav class="controls"><label><input type="checkbox" id="only-unresolved"> Show only unapproved cases</label><label><input type="checkbox" id="only-final"> Show only exported cases</label></nav>' + ''.join(sections)
    document += '<footer>Generated ' + html.escape(summary['generated_at_utc']) + '. Reports make zero model calls and do not edit artwork, native content, or per-job records. Missing data remains unmeasured.</footer></main><script>function filter(){document.querySelectorAll(".case").forEach(s=>{let rows=[...s.querySelectorAll(".profile-card")];let unresolved=rows.some(r=>r.dataset.approved!=="true");let exported=rows.some(r=>r.querySelector("figure:nth-child(2) img"));s.classList.toggle("hidden",(document.getElementById("only-unresolved").checked&&!unresolved)||(document.getElementById("only-final").checked&&!exported));});}document.querySelectorAll(".controls input").forEach(x=>x.addEventListener("change",filter));</script></body></html>'
    (root / "GALLERY.html").write_text(document, encoding="utf-8")


def _font(size: int, bold: bool = False):
    for name in ("C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _contact(root: Path, profiles: list[dict], cases: list[dict], records: list[dict]) -> Path:
    width, header, row_h, left, margin, gap = 2500, 155, 630, 110, 24, 22
    col = (width - 2 * margin - left - gap*(len(profiles)-1)) // len(profiles)
    sheet = Image.new("RGB", (width, header + len(cases) * row_h), PAPER)
    draw = ImageDraw.Draw(sheet)
    draw.text((margin, 17), "GPT / Claude / Gemini | 20 cases × 3 complete workflows", font=_font(31, True), fill=INK)
    draw.text((margin, 62), "Raster generation versus SVG code generation + Python rendering; common native diagnostics, no self-score ranking.", font=_font(20), fill=MUTED)
    for number, profile in enumerate(profiles):
        x = margin + left + number * (col + gap)
        draw.text((x + 12, 108), profile.get("label", profile["id"]), font=_font(24, True), fill=INK)
    index = {(row['case_id'], row['profile_id']): row for row in records}
    for number, case in enumerate(cases):
        y = header + number * row_h
        draw.text((margin, y + 16), case['case_id'], font=_font(20, True), fill=INK)
        for column, profile in enumerate(profiles):
            row = index[(case['case_id'], profile['id'])]
            x = margin + left + column * (col + gap)
            draw.rounded_rectangle((x, y, x + col, y + row_h - 16), radius=7, fill="#FFFCF5", outline="#D4DDD7", width=2)
            picture_path = row['final_png_path'] or row['raw_art_path']
            if picture_path:
                with Image.open(picture_path) as source:
                    preview = ImageOps.contain(source.convert('RGB'), (col - 24, 530), Image.Resampling.LANCZOS)
                sheet.paste(preview, (x + (col - preview.width) // 2, y + 12 + (530 - preview.height) // 2))
            else:
                draw.text((x + 20, y + 240), 'No image available', font=_font(24), fill=MUTED)
            label = 'APPROVED' if row['approved'] else 'UNAPPROVED EXPORT' if row['exported'] else 'RAW ART ONLY' if row['raw_art_path'] else row['display_status'].upper()
            draw.text((x + 12, y + 558), label, font=_font(18, True), fill="#25593B" if row['approved'] else "#874A25")
            checks = ' | '.join(metric.split('_')[0] + ': ' + ('pass' if row['diagnostics'][metric] is True else 'FAIL' if row['diagnostics'][metric] is False else '?') for metric in METRICS)
            draw.text((x + 12, y + 586), checks, font=_font(16), fill=MUTED)
    target = root / 'CONTACT_SHEET.png'
    sheet.save(target, optimize=True)
    return target


def _package(root: Path, profile: dict, rows: list[dict]) -> dict:
    if (root / 'DEFER_PACKAGING.json').is_file():
        return {'profile_id': profile['id'], 'profile_label': profile.get('label', profile['id']),
                'status': 'deferred_pending_postpass', 'reason': 'DEFER_PACKAGING.json remains active; final recoveries and audits are pending.'}
    if len(rows) != 20 or not all(row['terminal'] for row in rows):
        return {'profile_id': profile['id'], 'profile_label': profile.get('label', profile['id']), 'status': 'not_ready'}
    paths, availability, missing = {}, {}, []
    for row in rows:
        final = Path(row['final_png_path']) if row.get('final_png_path') else None
        raw = Path(row['raw_art_path']) if row.get('raw_art_path') else None
        final_present, raw_present = bool(final and final.is_file()), bool(raw and raw.is_file())
        availability[row['case_id']] = {'final_png_available': final_present, 'initial_background_available': raw_present}
        if final_present:paths['infographics/' + row['case_id'] + '.png'] = final
        if raw_present:paths['backgrounds/' + row['case_id'] + '.png'] = raw
        if not final_present or not raw_present:missing.append(row['case_id'])
    final_count = sum(value['final_png_available'] for value in availability.values())
    raw_count = sum(value['initial_background_available'] for value in availability.values())
    failure_cases = [row['case_id'] for row in rows if row.get('status') == 'stage_failed']
    has_failures = bool(missing or failure_cases)
    diagnostic_keys = ('case_id', 'status', 'approved_recorded', 'approved', 'approval_path', 'svg_code_repair_called',
                       'diagnostics', 'stage_statuses', 'failed_stage', 'repair_called', 'diagnostic_export_only', 'method',
                       'art_model_requested', 'art_model_actual', 'review_model_requested', 'review_model_actual',
                       'review_approved', 'review_summary', 'review_issues', 'requested_art_size', 'returned_art_size',
                       'final_size', 'api_calls', 'call_counts_complete', 'error')
    diagnostics = [{**{key: row.get(key) for key in diagnostic_keys}, 'artifact_availability': availability[row['case_id']]} for row in rows]
    readme = (profile.get('label', profile['id']) + ' | twenty-case full-pipeline results\n\n'
              f'infographics/: {final_count}/20 available final native PNGs, including unapproved exports.\n'
              f'backgrounds/: {raw_count}/20 available initial background PNGs.\n'
              'diagnostics.json: all 20 cases, approvals, common metrics, approval paths, code-correction flags and recorded calls.\n'
              'missing_case_XX_FAILURE.txt: metadata for a missing image; no substitute image is fabricated.\n\n'
              'Method: ' + str(profile.get('method', 'not recorded')) + '\n'
              'Art model: ' + str(profile.get('art_model', 'not recorded')) + '\n'
              'Reasoning/review model: ' + str(profile.get('reasoning_model', 'not recorded')) + '\n\n'
              f"{sum(row['approved'] for row in rows)}/20 received pipeline approval with complete passing native diagnostics.\n"
              'Unapproved outputs are retained for comparison; read their diagnostics. Native checks\n'
              'and model reviews do not certify artifact-free artwork or aesthetic quality.\n'
              'Generated background lettering or chart-like marks are comparison defects, not\n'
              'verified facts. Model self-review scores are not a cross-model ranking.\n\n'
              'OpenAI/Gemini raster generation and Claude SVG-code generation use different methods;\n'
              'dimensions and returned model IDs are recorded rather than assumed equal.\n'
              'Native SVG exports and any Claude artwork SVG source are downloadable in the gallery.\n'
              'Terminal stage failures are part of the reported outcome; a twenty-case package does\n'
              'not imply twenty generated images or twenty approvals.\n'
              'No code, prompts, credentials or bibliography is included in this PNG package.\n').encode('utf-8')
    metadata = {'README.txt': readme, 'diagnostics.json': (json.dumps(diagnostics, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode('utf-8')}
    for row in rows:
        if row['case_id'] not in missing:continue
        available = availability[row['case_id']]
        note = (f"Case: {row['case_id']}\nProfile: {profile.get('label', profile['id'])}\n"
                f"Terminal status: {row.get('status')}\nPipeline approved: {row.get('approved')}\n"
                f"Final PNG available: {available['final_png_available']}\nInitial background available: {available['initial_background_available']}\n"
                f"Failed stage: {row.get('failed_stage') or 'not recorded'}\n"
                f"Recorded error: {row.get('error') or 'No final image was produced; inspect diagnostics.json.'}\n\n"
                'This is failure metadata, not an image. No replacement or placeholder infographic\n'
                'was generated. The case remains represented in the twenty-case diagnostics.\n')
        metadata['missing_' + row['case_id'] + '_FAILURE.txt'] = note.encode('utf-8')
    expected = {name: _sha(path) for name, path in paths.items()}
    expected.update({name: hashlib.sha256(value).hexdigest() for name, value in metadata.items()})
    archive = root / (profile['id'] + '_20_cases.zip')

    def verify(path):
        with ZipFile(path) as zipped:
            if len(zipped.namelist()) != len(expected) or set(zipped.namelist()) != set(expected):
                raise ValueError('Existing profile archive has different entries; refusing replacement.')
            if any(hashlib.sha256(zipped.read(name)).hexdigest() != digest for name, digest in expected.items()):
                raise ValueError('Profile archive bytes differ; refusing replacement.')

    if archive.exists():
        verify(archive)
        status = 'already_packaged_with_failures' if has_failures else 'already_packaged'
    else:
        temporary = archive.with_suffix('.zip.writing')
        with ZipFile(temporary, 'x', compression=ZIP_STORED, allowZip64=True) as zipped:
            for name, path in paths.items():
                zipped.write(path, name)
            for name, value in metadata.items():
                zipped.writestr(name, value)
        verify(temporary)
        os.replace(temporary, archive)
        status = 'packaged_with_failures' if has_failures else 'packaged'
    return {'profile_id': profile['id'], 'profile_label': profile.get('label', profile['id']), 'status': status,
            'archive': str(archive), 'sha256': _sha(archive), 'bytes': archive.stat().st_size, 'files': len(expected),
            'cases_represented': 20, 'final_png_count': final_count, 'initial_background_count': raw_count,
            'missing_image_cases': missing, 'stage_failure_cases': failure_cases,
            'final_exports_ready_marker_present': (root / 'FINAL_EXPORTS_READY.json').is_file()}


def build(output: str | Path = DEFAULT, *, contact_sheets: bool = True, package: bool = True) -> dict:
    root = Path(output).resolve()
    config, profiles, cases, records = _load(root)
    summary = {'schema': 'riskscribe.frozen_multimodel.batch_summary.v1',
               'generated_at_utc': datetime.now(timezone.utc).isoformat(), 'case_count': len(cases), 'profile_count': len(profiles),
               'totals': _statistics(records), 'profiles': [{**profile, **_statistics([row for row in records if row['profile_id'] == profile['id']])} for profile in profiles],
               'cases': [{'case_id': case['case_id'], 'results': [row for row in records if row['case_id'] == case['case_id']]} for case in cases],
               'method_comparison': 'OpenAI and Gemini raster generation versus Claude SVG code generation rendered by Python; own-provider direction/review, common CPU policy; dimensions recorded per case.',
               'api_call_accounting': 'Only jobs/**/ledger.json and jobs/**/masked_image_calls.json are counted. Nested api_receipt copies and stage summaries never add dispatches.',
               'configured_budgets_per_case': config.get('budgets_per_case'), 'configured_max_stage_dispatches': config.get('max_stage_dispatches'),
               'model_self_review_scores_used_for_ranking': False, 'native_diagnostics_certify_artwork_instruction_compliance': False,
               'reporter_model_calls': 0, 'source_assets_modified': False, 'packages': []}
    if package:
        for profile in profiles:
            try:
                result = _package(root, profile, [row for row in records if row['profile_id'] == profile['id']])
            except (OSError, ValueError) as error:
                result = {'profile_id': profile['id'], 'profile_label': profile.get('label', profile['id']), 'status': 'not_packaged', 'error': _safe_error(error)}
            summary['packages'].append(result)
    failures = {'schema': 'riskscribe.frozen_multimodel.failure_breakdown.v1',
                'unapproved_exports': [row for row in records if row['exported'] and not row['approved']],
                'unresolved_without_export': [row for row in records if row['terminal'] and not row['exported']],
                'diagnostic_failures': [row for row in records if any(value is False for value in row['diagnostics'].values())],
                'unmeasured_diagnostics': [row for row in records if row['exported'] and not row['diagnostics_complete']],
                'approval_diagnostic_conflicts': [row for row in records if row['approval_diagnostic_conflict']],
                'pending': [row for row in records if not row['terminal']]}
    _write(root / 'batch_summary.json', summary)
    _write(root / 'failure_breakdown.json', failures)
    contact = _contact(root, profiles, cases, records) if contact_sheets else None
    _gallery(root, summary, profiles, cases, records)
    return {'output': str(root), 'gallery': str(root / 'GALLERY.html'), 'contact_sheet': str(contact) if contact else None,
            **summary['totals'], 'packages': summary['packages'], 'reporter_model_calls': 0, 'source_assets_modified': False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default=str(DEFAULT))
    parser.add_argument('--no-contact-sheet', action='store_true')
    parser.add_argument('--no-package', action='store_true')
    args = parser.parse_args()
    print(json.dumps(build(args.output, contact_sheets=not args.no_contact_sheet, package=not args.no_package)), flush=True)


if __name__ == '__main__':
    main()
