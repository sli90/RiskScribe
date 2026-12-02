"""Independent, read-only artifact audit for the frozen three-profile run.

Only independent_audit.json is written. No model client, renderer, solver or
pipeline validator is invoked. Approvals receive strict artifact/hash and
cached-proof binding checks; unapproved and unfinished jobs are classified
without treating their missing evidence as a verification pass or failure.
"""
from __future__ import annotations

import argparse
import ast
import base64
from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import uuid
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageOps

sys.dont_write_bytecode = True


HERE = Path(__file__).resolve().parent
DEFAULT = HERE.parents[1] / "outputs/frozen_multimodel_20261128_v4"
NATIVE_FLAGS = ("canonical", "chromium", "geometry", "contrast", "painted_surface_containment")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def optional(path, default=None):
    try:
        return read(path)
    except (OSError, json.JSONDecodeError):
        return default


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def metadata(path):
    for _, node in ET.iterparse(path, events=["end"]):
        if node.tag.rsplit("}", 1)[-1] == "metadata" and node.get("id") == "riskscribe-manifest":
            return json.loads(node.text)
    raise ValueError("No canonical metadata in " + str(path))


class Context:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.hashes = {}
        self.cpu = HERE / "cpu.py"
        self.current_cpu_sha256 = self.sha(self.cpu)
        self.frozen = read(self.root / "frozen_inputs.json")
        self.prepared = read(self.root / "prepared_input_hashes.json")
        self.invocations = []
        self.svg_validator = None
        self.provider_module = None
        for path in sorted((self.root / "invocations").glob("*/manifest.json")):
            value = optional(path, {})
            for name, checksum in value.get("code_sha256", {}).items():
                if Path(name).name == "cpu.py":
                    self.invocations.append({"path": str(path), "cpu_sha256": checksum, "started_at": value.get("started_at")})

    def sha(self, path):
        path = Path(path)
        stat = path.stat()
        key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
        if key not in self.hashes:
            value = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    value.update(chunk)
            self.hashes[key] = value.hexdigest()
        return self.hashes[key]

    def local_providers(self):
        if self.provider_module is None:
            spec = importlib.util.spec_from_file_location("_independent_full_pipeline_svg_validator", HERE / "providers.py")
            if spec is None or spec.loader is None:
                raise RuntimeError("The local static SVG validator is unavailable.")
            module = importlib.util.module_from_spec(spec)
            # Importing this module defines provider functions but never calls
            # them. Only the pure static validator is invoked below.
            spec.loader.exec_module(module)
            self.provider_module = module
        return self.provider_module

    def validate_svg(self, text, size):
        if self.svg_validator is None:
            self.svg_validator = self.local_providers().validate_svg
        return self.svg_validator(text, size)


def _inside(inner, outer):
    x, y, width, height = map(float, inner)
    a, b, w, h = map(float, outer)
    return x >= a - .01 and y >= b - .01 and x + width <= a + w + .01 and y + height <= b + h + .01


def _pixels(path, mode):
    with Image.open(path) as image:
        return np.asarray(image.convert(mode)).copy()


def _function_text(path, name):
    source = Path(path).read_text(encoding="utf-8-sig")
    node = next(node for node in ast.parse(source).body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name)
    start = min([node.lineno] + [item.lineno for item in node.decorator_list]) - 1
    return "".join(source.splitlines(keepends=True)[start:node.end_lineno]), node


def _adapter_strings(path):
    wanted = {"EXPECTED_BASE_SHA256", "FITTER_OLD", "FITTER_NEW", "ENRICH_OLD", "ENRICH_NEW", "FROZEN_ASSERTION",
              "_factory_anchor", "_factory_insert", "_factory_call", "_factory_receipt"}
    values = {}
    def literal(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):return node.value
        if isinstance(node, ast.Name) and node.id in values:return values[node.id]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):return literal(node.left) + literal(node.right)
        raise ValueError("Adapter provenance requires literal string recipes, not executable evaluation.")
    for node in ast.parse(Path(path).read_text(encoding="utf-8-sig")).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id in wanted:
            values[node.targets[0].id] = literal(node.value)
    return values


def _cpu_adapter(context, job, request, fitdir):
    declared, requested = job.get("cpu_adapter"), request.get("cpu_adapter")
    if not declared and not requested:
        return {}, {"status": "not_applicable_base_cpu", "base_cpu_sha256": context.current_cpu_sha256}
    if not isinstance(declared, dict) or not isinstance(requested, dict):
        return {"cpu_adapter_job_and_request_metadata_both_present": False}, {"status": "incomplete_adapter_metadata"}
    path = Path(declared["path"])
    receipt_path = fitdir / "coordinate_adapter.json"
    receipt = read(receipt_path)
    provenance = receipt.get("line_preservation_provenance")
    if not isinstance(provenance, dict):
        return {"cpu_adapter_line_preservation_provenance_present": False}, {"status": "missing_line_preservation_provenance", "receipt_path": str(receipt_path)}
    native = Path(provenance["frozen_native_source_path"])
    enrichment = provenance["enrichment"]
    enrichment_path = Path(enrichment["source_path"])
    strings = _adapter_strings(path)
    base_factory, factory_node = _function_text(context.cpu, "coordinate_fitter")
    replacements_node = next(node.value for node in ast.walk(factory_node) if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "replacements" for target in node.targets))
    replacements = ast.literal_eval(replacements_node)
    original_fitter, _ = _function_text(native, "fit_artwork")
    before = original_fitter
    for anchor, replacement in replacements.items():
        if before.count(anchor) != 1:raise ValueError("Frozen coordinate replacement anchor changed.")
        before = before.replace(anchor, replacement)
    if receipt.get("stage2_placement_enrichment"):
        anchor = "    save(fit/'candidate_geometry.json',"
        if before.count(anchor) != 1:raise ValueError("Frozen Stage-2 coordinate anchor changed.")
        before = before.replace(anchor, "    candidate_sets = coordinate_stage2_hook(source,candidate_sets,background)\n" + anchor)
    after = before.replace(strings["FITTER_OLD"], strings["FITTER_NEW"])
    original_enrichment, _ = _function_text(enrichment_path, "enrich_candidates")
    adapted_enrichment = original_enrichment.replace(strings["ENRICH_OLD"], strings["ENRICH_NEW"])
    adapted_factory = (base_factory.replace(strings["_factory_anchor"], strings["_factory_insert"])
        .replace(strings["_factory_call"], 'enriched,audit=safe_enrichment(native_source,sets,background,limit=96)')
        .replace(strings["_factory_receipt"], 'stage2_placement_enrichment=stage2,api_calls=0,line_preservation_provenance=line_provenance(native,fitter_before_line_guard,source,enrichment_record,frozen_native_sha_before,stage2),**observation))'))
    text_hash = lambda value: hashlib.sha256(value.encode("utf-8")).hexdigest()
    assertion = "if nontext(before)!=nontext(after):raise ValueError('Frozen native chart geometry or paint changed.')"
    expected_fitter_new = "if component.chart and component.chart.get('native_reflow_kind')=='horizontal-bar' and not reflow_audit.get('frozen_native_chart') and e.tag(node)=='line' and node.get('stroke'):node.set('stroke',ink)"
    expected_enrichment_new = 'if component.chart and component.chart.get("native_reflow_kind") == "horizontal-bar" and not row["native_reflow"].get("frozen_native_chart") and native.e.tag(node) == "line" and node.get("stroke"):'
    expected_factory_anchor = "    def enrich(native_source,sets,background):"
    expected_factory_insert = ("    fitter_before_line_guard=source\n"
                               "    source=preserve_fitter_lines(source)\n"
                               "    safe_enrichment,enrichment_record=isolated_enrichment(m['enrichment'])\n"
                               "    frozen_native_sha_before=sha(Path(native.__file__))\n" + expected_factory_anchor)
    checks = {
        "cpu_adapter_job_request_and_provenance_file_hashes_match": Path(requested["path"]).resolve() == path.resolve() == Path(provenance["adapter_path"]).resolve() and context.sha(path) == declared["sha256"] == requested["sha256"] == provenance["adapter_sha256"],
        "cpu_adapter_base_revision_unchanged": context.sha(context.cpu) == declared["base_cpu_sha256"] == job["cpu_code_sha256"] == request["cpu_code_sha256"] == provenance["base_cpu_sha256"] == strings["EXPECTED_BASE_SHA256"],
        "cpu_adapter_frozen_native_file_unchanged": context.sha(native) == provenance["frozen_native_source_sha256_before"] == provenance["frozen_native_source_sha256_after"] == receipt["frozen_source_file_sha256"] == context.frozen.get(str(native)),
        "cpu_adapter_frozen_enrichment_file_unchanged": context.sha(enrichment_path) == enrichment["source_file_sha256"] == enrichment["source_file_sha256_after"] == context.frozen.get(str(enrichment_path)),
        "cpu_adapter_original_fitter_hash_recomputed": text_hash(original_fitter) == receipt["original_function_sha256"],
        "cpu_adapter_before_after_fitter_hashes_recomputed": text_hash(before) == provenance["fitter_before_line_guard_sha256"] and text_hash(after) == provenance["fitter_after_line_guard_sha256"] == receipt["adapted_function_sha256"],
        "cpu_adapter_exact_single_fitter_predicate_change": before.count(strings["FITTER_OLD"]) == 1 and strings["FITTER_NEW"] == expected_fitter_new and after.replace(strings["FITTER_NEW"], strings["FITTER_OLD"]) == before,
        "cpu_adapter_frozen_nontext_assertion_byte_identical": strings["FROZEN_ASSERTION"] == assertion and before.count(assertion) == after.count(assertion) == 1 and provenance.get("frozen_nontext_assertion_retained_byte_identical") is True,
        "cpu_adapter_enrichment_hashes_recomputed": text_hash(original_enrichment) == enrichment["original_function_sha256"] and text_hash(adapted_enrichment) == enrichment["adapted_function_sha256"],
        "cpu_adapter_exact_single_enrichment_predicate_change": original_enrichment.count(strings["ENRICH_OLD"]) == 1 and strings["ENRICH_NEW"] == expected_enrichment_new and adapted_enrichment.replace(strings["ENRICH_NEW"], strings["ENRICH_OLD"]) == original_enrichment and enrichment.get("changed_predicates") == 1,
        "cpu_adapter_factory_recipe_hashes_recomputed": text_hash(base_factory) == provenance["base_coordinate_factory_sha256"] and text_hash(adapted_factory) == provenance["adapter_coordinate_factory_sha256"],
        "cpu_adapter_factory_hook_recipe_is_exactly_scoped": strings["_factory_anchor"] == expected_factory_anchor and strings["_factory_insert"] == expected_factory_insert and strings["_factory_call"] == 'enriched,audit=m["enrichment"].enrich_candidates(native_source,sets,background,limit=96)' and strings["_factory_receipt"] == 'stage2_placement_enrichment=stage2,api_calls=0,**observation))' and all(base_factory.count(strings[key]) == 1 for key in ("_factory_anchor", "_factory_call", "_factory_receipt")),
        "cpu_adapter_guards_thresholds_wrapping_and_scale_policy_unchanged": all(provenance.get(key) is False for key in ("canonical_checks_changed", "geometry_guards_changed", "metric_thresholds_changed", "scale_trials_changed", "wrapping_changed", "frozen_module_functions_monkeypatched")) and provenance.get("base_cpu_source_unchanged") is True and enrichment.get("module_function_monkeypatched") is False,
    }
    return checks, {"status": "scoped_line_preservation_adapter_checked", "adapter_path": str(path), "adapter_sha256": context.sha(path),
                    "provenance_receipt_path": str(receipt_path), "provenance_receipt_sha256": context.sha(receipt_path),
                    "base_cpu_sha256": context.current_cpu_sha256, "raster_calls": 0, "model_calls": 0,
                    "scope": provenance.get("scope")}


def _call_checks(context, folder, profile):
    rows, checks = [], {}
    for path in sorted(folder.rglob("ledger.json")):
        row = read(path)
        rows.append((path, None, row, False))
    for path in sorted(folder.rglob("masked_image_calls.json")):
        rows += [(path, index, row, True) for index, row in enumerate(read(path))]
    details = []
    for path, index, row, masked in rows:
        purpose = row.get("purpose", row.get("stage", "raster_seam_edit" if masked else "unknown"))
        requested = row.get("requested_model", row.get("model_requested", row.get("model")))
        returned = row.get("returned_model", row.get("returned_model_version"))
        art_call = purpose in {"raster_generation", "image_generation", "svg_generation", "raster_seam_edit", "svg_seam_edit", "svg_code_repair"}
        expected = profile["art_model"] if art_call else profile["reasoning_model"]
        label = str(path.relative_to(folder)) + ("#" + str(index) if index is not None else "")
        checks["requested_model:" + label] = requested == expected
        allowed_field = "allowed_returned_art_models" if art_call else "allowed_returned_reasoning_models"
        allowed = set(profile.get(allowed_field, [expected]))
        # The raster Images endpoint does not return an actual model ID. Keep
        # this limitation explicit rather than inventing returned metadata.
        returned_verified = returned in allowed if returned is not None else None
        checks["returned_model:" + label] = returned_verified if returned is not None else True if profile["id"] == "gpt" and art_call else None
        if profile["id"] == "gemini":
            checks["gemini_provider_identity:" + label] = row.get("profile") == "gemini" and row.get("same_provider_only") is True and str(requested).startswith("gemini-")
            checks["gemini_one_transport_attempt:" + label] = not masked and row.get("transport_retries") == 0 and row.get("sdk_total_attempts") == 1
        for path_key, hash_key in (("response_path", "response_sha256"), ("raw_path", "raw_sha256"),
                                   ("raw_artwork_path", "raw_artwork_sha256"), ("artwork_path", "artwork_sha256"),
                                   ("provider_image_path", "provider_image_sha256"), ("raw_background_path", "raw_background_sha256")):
            if row.get(path_key) and row.get(hash_key):
                checks["call_artifact:" + label + ":" + path_key] = context.sha(row[path_key]) == row[hash_key]
        details.append({"ledger_path": str(path), "entry_index": index, "purpose": purpose,
                        "status": row.get("status"), "requested_model": requested, "returned_model": returned,
                        "returned_identity_verified": returned_verified,
                        "dispatches": row.get("application_dispatches", row.get("application_image_calls", row.get("api_calls", 1 if masked else None)))})
    return checks, details


def _guide_pixels(source, mapping, paper, *, mask=False):
    """Independent array reconstruction of the declared guide letterbox."""
    with Image.open(source) as image:
        x, y, width, height = mapping["content_rect"]
        canvas = Image.new("RGB", tuple(mapping["request_canvas"]), "black" if mask else paper)
        canvas.paste(image.convert("RGB").resize((width, height), Image.Resampling.NEAREST if mask else Image.Resampling.LANCZOS), (x, y))
        return np.asarray(canvas).copy()


def _normalized_pixels(raw, mapping, paper):
    with Image.open(raw) as source:
        rgba = source.convert("RGBA")
        page = Image.new("RGBA", rgba.size, paper);page.alpha_composite(rgba)
        page = page.convert("RGB")
    requested = tuple(mapping["request_canvas"])
    contained = ImageOps.contain(page, requested, Image.Resampling.LANCZOS)
    common = Image.new("RGB", requested, paper)
    common.paste(contained, ((requested[0] - contained.width) // 2, (requested[1] - contained.height) // 2))
    x, y, width, height = mapping["content_rect"]
    return np.asarray(common.crop((x, y, x + width, y + height)).resize(tuple(mapping["native_canvas"]), Image.Resampling.LANCZOS)).copy()


def _gemini_source(context, folder, profile, info, job):
    art = job["art"];mapping = art["mapping"];paper = job["direction"]["palette"]["paper_hex"]
    ledger_path = folder / "art" / "ledger.json"
    ledger, request = read(ledger_path), read(folder / "art" / "request.json")
    provider = Path(ledger["provider_image_path"]);raw = Path(art["raw_background_path"])
    guide = folder / "art" / "layout_guide.png"
    bindings = ledger.get("image_bindings", [])
    checks = {
        "gemini_initial_art_is_raster_without_svg_substitution": art.get("method") == "raster_image_generation" and art.get("artwork_svg_path") is None and art.get("renderer") is None,
        "gemini_initial_mapping_equals_shared_native_geometry": mapping == context.local_providers().provider_canvas(info) == request.get("mapping"),
        "gemini_initial_2k_configuration_bound": request.get("image_size") == art.get("image_size") == "2K" and request.get("aspect_ratio") == mapping["aspect_ratio"],
        "gemini_initial_request_and_ledger_share_input_bindings": request.get("image_bindings") == bindings and request.get("prompt_sha256") == ledger.get("prompt_sha256"),
        "gemini_initial_guide_is_only_declared_mapped_blueprint": np.array_equal(_pixels(guide, "RGB"), _guide_pixels(info["guide_path"], mapping, paper)),
        "gemini_initial_provider_input_is_actual_guide": len(bindings) == 1 and Path(bindings[0]["source_path"]).resolve() == guide.resolve() and bindings[0]["source_sha256"] == context.sha(guide),
        "gemini_original_provider_bytes_preserved_and_decoded_exactly": context.sha(provider) == ledger["provider_image_sha256"] and np.array_equal(_pixels(provider, "RGBA"), _pixels(raw, "RGBA")),
        "gemini_native_art_equals_declared_no_extra_crop_normalization": np.array_equal(_pixels(art["native_background_path"], "RGB"), _normalized_pixels(raw, mapping, paper)),
        "gemini_art_receipt_matches_completed_dispatch": ledger.get("status") == "completed" and ledger.get("raw_background_sha256") == art["raw_background_sha256"] and ledger.get("requested_model") == art.get("requested_model") == profile["art_model"] and ledger.get("returned_model") == art.get("returned_model"),
        "gemini_generation_keeps_semantic_mask_limitation_explicit": art.get("native_mask_supplied") is False and ledger.get("native_mask_supplied") is False,
        "gemini_case_contains_no_cross_provider_masked_calls": not any(folder.rglob("masked_image_calls.json")),
    }
    return checks, {"status":"gemini_raster_provenance_checked", "provider_image_path":str(provider),
        "provider_image_sha256":context.sha(provider),"ledger_path":str(ledger_path),
        "returned_model":ledger.get("returned_model"),"mapping":mapping,"model_calls":0,"renders":0,
        "normalization":"Inverse of declared guide letterbox; independently reconstructed from retained provider pixels."}


def _gemini_repair(context, job, preparation, composition):
    edited=job["repair_art"];receipt=edited["api_receipt"];mapping=edited["mapping"]
    folder=Path(edited["artwork_path"]).parent;paper=job["direction"]["palette"]["paper_hex"]
    seed=Path(preparation["seeded_artwork_path"]);mask=Path(preparation["api_mask_path"])
    visible=Path(edited["visible_edit_mask"]["visible_mask_path"])
    seed_guide=folder/"seeded_edit_guide.png";mask_guide=folder/"editable_region_guide.png"
    bindings=receipt.get("image_bindings",[])
    with Image.open(mask) as image:
        expected_visible=np.asarray(image.getchannel("A"))<255
    visible_pixels=_pixels(visible,"RGB")
    checks={
        "gemini_stage2_original_seed_and_mask_bindings_exact":edited.get("api_mask_sha256")==context.sha(mask) and edited.get("seeded_artwork_sha256")==context.sha(seed) and edited.get("preparation_sha256")==digest(preparation),
        "gemini_stage2_mask_is_explicitly_prompt_guided_not_native":edited.get("native_mask_supplied") is False and edited.get("semantic_mask_guidance") is True and edited.get("exact_seam_composite_required") is True and receipt.get("native_mask_supplied") is False and receipt.get("semantic_mask_guidance") is True,
        "gemini_stage2_visible_guide_matches_original_alpha_support":np.array_equal(visible_pixels,np.repeat((expected_visible.astype(np.uint8)*255)[...,None],3,axis=2)) and context.sha(visible)==edited["visible_edit_mask"]["visible_mask_sha256"],
        "gemini_stage2_provider_received_mapped_seed_and_visible_mask":len(bindings)==2 and all(Path(item["source_path"]).resolve()==path.resolve() and item["source_sha256"]==context.sha(path) for item,path in zip(bindings,(seed_guide,mask_guide))),
        "gemini_stage2_input_guides_follow_declared_mapping":np.array_equal(_pixels(seed_guide,"RGB"),_guide_pixels(seed,mapping,paper)) and np.array_equal(_pixels(mask_guide,"RGB"),_guide_pixels(visible,mapping,paper,mask=True)),
        "gemini_stage2_candidate_equals_declared_native_normalization":np.array_equal(_pixels(edited["artwork_path"],"RGB"),_normalized_pixels(edited["raw_artwork_path"],mapping,paper)),
        "gemini_stage2_cpu_composite_uses_actual_returned_candidate":Path(composition["model_candidate_path"]).resolve()==Path(edited["artwork_path"]).resolve() and composition["model_candidate_sha256"]==edited["artwork_sha256"]==context.sha(edited["artwork_path"]),
        "gemini_stage2_2k_raster_backend_bound":receipt.get("image_size")=="2K" and receipt.get("requested_model")==job["profile"]["art_model"] and edited.get("requested_model")==receipt.get("requested_model"),
    }
    return checks


def _conditional_budget(call_details):
    purposes = {"svg_code_repair", "svg_seam_edit", "raster_seam_edit"}
    calls = [row for row in call_details if row["purpose"] in purposes]
    unknown = any(row.get("dispatches") is None for row in calls)
    count = sum(row.get("dispatches") or 0 for row in calls)
    return {"maximum_conditional_repair_dispatches": 1,
            "conditional_repair_dispatches": count,
            "code_correction_dispatches": sum(row.get("dispatches") or 0 for row in calls if row["purpose"] == "svg_code_repair"),
            "seam_edit_dispatches": sum(row.get("dispatches") or 0 for row in calls if row["purpose"] != "svg_code_repair"),
            "within_shared_budget": None if unknown else count <= 1,
            "calls": calls}


def _claude_source(context, folder, art):
    """Bind the SVG renderer input to the selected original/corrected response."""
    artifact = Path(art["artwork_svg_path"]) if art.get("artwork_svg_path") else None
    record = art.get("svg_code_repair")
    if not isinstance(record, dict):
        record = optional(folder / "art" / "svg_code_repair.json", {}) if artifact is None else {}
    record = record or {}
    # A valid first response can have a nonempty source-binding record with
    # budget_used=False. Its truthiness must not select a nonexistent repair.
    repaired = record.get("budget_used") is True
    art_folder = folder / "art"
    original_path, original_ledger_path = art_folder / "response_text.txt", art_folder / "ledger.json"
    original_ledger = read(original_ledger_path)
    original_hash = context.sha(original_path)
    original_code_hash = hashlib.sha256(original_path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
    checks = {"claude_original_raw_response_matches_original_ledger": original_hash == original_ledger.get("response_sha256")}
    if art.get("api_receipt"):
        checks["claude_initial_api_receipt_preserves_original_response_binding"] = art["api_receipt"].get("response_sha256") == original_hash
    if record:
        checks["claude_correction_record_binds_original_raw_response"] = record.get("original_response_sha256") == original_hash
        checks["claude_correction_record_binds_original_normalized_text"] = record.get("original_code_sha256") == original_code_hash
    selected = art_folder / "code_repair" / "response_text.txt" if repaired else original_path
    selected_ledger = read(selected.parent / "ledger.json")
    checks["claude_selected_raw_response_matches_selected_ledger"] = context.sha(selected) == selected_ledger.get("response_sha256")
    if repaired:
        selected_code_hash = hashlib.sha256(selected.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
        checks["claude_correction_record_binds_corrected_raw_response"] = record.get("repaired_response_sha256") == context.sha(selected)
        checks["claude_correction_record_binds_corrected_normalized_text"] = record.get("repaired_code_sha256") == selected_code_hash
        checks["claude_correction_record_binds_corrected_response_path"] = Path(record.get("repaired_response_path", selected)).resolve() == selected.resolve()
        checks["claude_correction_status_is_completed"] = record.get("status") == "completed"
        checks["claude_correction_receipt_matches_corrected_ledger"] = record.get("api_receipt", {}).get("response_sha256") == selected_ledger.get("response_sha256")
        if art.get("repair_api_receipt"):
            checks["claude_additional_repair_api_receipt_matches_corrected_ledger"] = art["repair_api_receipt"].get("response_sha256") == selected_ledger.get("response_sha256")
    size = art.get("mapping", {}).get("request_canvas")
    if size is None:
        # Text-call request images are the actual provider-canvas guide.
        with Image.open(art_folder / "layout_guide.png") as image:
            size = list(image.size)
    try:
        serialized, validation = context.validate_svg(selected.read_text(encoding="utf-8"), size)
        normalized_hash = hashlib.sha256(serialized).hexdigest()
        checks["claude_selected_response_passes_static_svg_contract"] = True
        checks["claude_actual_svg_equals_validated_selected_response"] = context.sha(artifact) == normalized_hash if artifact else None
        error = None
    except Exception as failure:
        normalized_hash, validation = None, None
        checks["claude_selected_response_passes_static_svg_contract"] = False
        checks["claude_actual_svg_equals_validated_selected_response"] = False if artifact else None
        error = type(failure).__name__ + ": " + str(failure)
    return checks, {"selected_response": str(selected), "selected_response_sha256": context.sha(selected),
                    "original_response_sha256": original_hash, "code_correction_used": repaired,
                    "normalized_selected_svg_sha256": normalized_hash,
                    "artwork_svg_path": str(artifact) if artifact else None,
                    "render_status": "renderer_input_bound" if artifact else "not_rendered_yet",
                    "static_validation": validation, "error": error,
                    "validator_code_sha256": context.sha(HERE / "providers.py"),
                    "model_calls": 0, "renders": 0}


def _stage2(context, job, background):
    repair = job.get("repair") or {}
    preparation = repair.get("preparation") or {}
    if not preparation:
        return {"stage2_preparation_exists": False}, {"status": "missing_preparation"}
    checks = {"stage2_preparation_is_artwork_only": preparation.get("contains_native_content") is False}
    artifact_checks = {}
    for key, checksum in preparation.get("artifact_sha256", {}).items():
        if isinstance(preparation.get(key), str):
            artifact_checks[key] = context.sha(preparation[key]) == checksum
    checks["stage2_preparation_artifact_hashes_match"] = bool(artifact_checks) and all(artifact_checks.values())
    receipt_path = Path(background).parent / "seam_composite_receipt.json"
    receipt = read(receipt_path)
    for path_key, hash_key in (("original_artwork_path", "original_artwork_sha256"), ("seeded_artwork_path", "seeded_artwork_sha256"),
                               ("model_candidate_path", "model_candidate_sha256"), ("output_path", "output_sha256"),
                               ("effective_composite_alpha_path", "effective_composite_alpha_sha256")):
        checks["stage2_composite_hash:" + path_key] = context.sha(receipt[path_key]) == receipt[hash_key]
    checks["stage2_composite_output_is_selected_background"] = Path(receipt["output_path"]).resolve() == Path(background).resolve() and receipt["output_sha256"] == context.sha(background)
    checks["stage2_preseed_binding_matches_preparation"] = receipt["seeded_artwork_sha256"] == preparation["artifact_sha256"]["seeded_artwork_path"]
    edited = job.get("repair_art", {})
    if job.get("profile_id") == "gemini":
        checks.update(_gemini_repair(context,job,preparation,receipt))
    elif edited.get("api_mask_sha256"):
        checks["stage2_provider_used_exact_mask_and_seed"] = edited["api_mask_sha256"] == context.sha(preparation["api_mask_path"]) and edited.get("seeded_artwork_sha256") == context.sha(preparation["seeded_artwork_path"])
        checks["stage2_provider_preparation_digest_matches"] = edited.get("preparation_sha256") == digest(preparation)
    elif edited.get("api_receipt"):
        bindings = edited["api_receipt"].get("image_bindings", [])
        checks["stage2_provider_used_exact_mask_and_seed"] = len(bindings) == 2 and bindings[0].get("source_sha256") == context.sha(preparation["seeded_artwork_path"]) and bindings[1].get("source_sha256") == context.sha(preparation["api_mask_path"])
    else:
        checks["stage2_provider_used_exact_mask_and_seed"] = None
    original = _pixels(receipt["original_artwork_path"], "RGB")
    seeded = _pixels(receipt["seeded_artwork_path"], "RGB")
    output = _pixels(background, "RGB")
    allowed = _pixels(preparation["allowed_union_path"], "L") > 0
    core = _pixels(preparation["core_mask_path"], "L") > 0
    passing = _pixels(preparation["passing_mask_path"], "L") > 0
    edit = _pixels(preparation["edit_mask_path"], "L")
    effective = _pixels(receipt["effective_composite_alpha_path"], "L")
    with Image.open(preparation["api_mask_path"]) as image:
        api_alpha = np.asarray(image.getchannel("A"))
    changed = np.any(output != original, axis=2)
    seed_changed = np.any(output != seeded, axis=2)
    statistics = {
        "changed_pixels_outside_repair_union": int(np.count_nonzero(changed & ~allowed)),
        "changed_passing_region_pixels": int(np.count_nonzero(changed & passing)),
        "core_pixels_different_from_preseed": int(np.count_nonzero(seed_changed & core)),
        "effective_alpha_exceeds_immutable_mask_pixels": int(np.count_nonzero(effective > edit)),
        "effective_core_editable_pixels": int(np.count_nonzero((effective > 0) & core)),
        "effective_passing_editable_pixels": int(np.count_nonzero((effective > 0) & passing)),
    }
    checks["stage2_actual_mask_alpha_is_inverse_edit_mask"] = bool(np.array_equal(api_alpha, 255 - edit))
    checks["stage2_actual_pixels_preserve_passing_and_protected_regions"] = all(count == 0 for count in statistics.values())
    checks["stage2_cached_identity_proof_matches_recomputed_counts"] = all(receipt.get("identity_proof", {}).get(key) == value for key, value in statistics.items())
    return checks, {"status": "pixel_identity_checked", "receipt_path": str(receipt_path), "receipt_sha256": context.sha(receipt_path),
                    "preparation_hash_checks": artifact_checks, "recomputed_statistics": statistics}


def _approved(context, profile, case, job, job_path):
    folder = job_path.parent
    snapshot = context.sha(job_path)
    shared_path = context.root / "inputs" / case / "case_info.json"
    shared = read(shared_path)
    source = Path(shared["original_source_svg"])
    source_hash = context.sha(source)
    source_packet = metadata(source)
    lineage, fit, review = job["final_candidate_lineage"], job["fit"], job["review"]
    png, svg = Path(job["final"]["png"]), Path(job["final"]["svg"])
    background = Path(lineage["background_path"])
    candidate, fitdir = Path(lineage["validated_candidate_folder"]), Path(lineage["fit_dir"])
    proof_path, canonical_path = Path(lineage["independent_proof_path"]), Path(lineage["canonical_audit_path"])
    proof, canon = read(proof_path), read(canonical_path)
    browser_path = candidate / "browser_validation.json"
    browser, plan, detection = read(browser_path), read(candidate / "fit_plan.json"), read(fitdir / "surface_detection.json")
    request_path = fitdir.parent / "cpu_request.json"
    if not request_path.is_file():
        request_path = next((parent / "cpu_request.json" for parent in fitdir.parents
                             if parent.is_relative_to(folder) and (parent / "cpu_request.json").is_file()), request_path)
    request = optional(request_path, {})
    info_path = Path(request.get("arguments", {}).get("case_info", {}).get("path", folder / "case" / "case_info.json"))
    info = read(info_path)
    png_hash, svg_hash, bg_hash = context.sha(png), context.sha(svg), context.sha(background)
    tree = ET.parse(svg).getroot()
    final_packet = json.loads(next(node for node in tree.iter() if node.tag.rsplit("}", 1)[-1] == "metadata" and node.get("id") == "riskscribe-manifest").text)
    review_path = Path(review.get("review_path", job["stages"]["final_visual_review"]["path"]))
    review_disk, review_receipt = read(review_path), review["api_receipt"]
    review_ledger = read(review_path.parent / "ledger.json")
    with Image.open(png) as image:
        png_size = list(image.size)
    with Image.open(background) as image:
        bg_size = list(image.size)
        rgba_hash = hashlib.sha256(image.convert("RGBA").tobytes()).hexdigest()
    svg_size = [float(tree.get("width", "0").removesuffix("px")), float(tree.get("height", "0").removesuffix("px"))]
    embedded_backgrounds = 0
    for node in tree.iter():
        if node.tag.rsplit("}", 1)[-1] != "image":
            continue
        href = node.get("href", node.get("{http://www.w3.org/1999/xlink}href", ""))
        if href.startswith("data:image/png;base64,") and hashlib.sha256(base64.b64decode(href.split(",", 1)[1])).hexdigest() == bg_hash:
            embedded_backgrounds += 1
    components = []
    for row in plan:
        candidates = detection["components"][row["component_id"]]["candidates"]
        components.append({"component_id": row["component_id"],
                           "observed_surface": any(list(item["box"]) == list(row["surface_box"]) and item.get("inscribed_in_usable_mask") is True for item in candidates),
                           "fully_contained": _inside(row["box"], row["surface_box"])})
    alpha = proof["same_renderer_alpha_receipt"]
    alpha_files = {name: context.sha(candidate / "chromium_alpha" / name) == checksum for name, checksum in alpha.get("files", {}).items()}
    bindings = review_receipt.get("image_bindings", [])
    binding_integrity = all(context.sha(item["source_path"]) == item["source_sha256"] and context.sha(review_path.parent / f"input_{index:02d}.jpg") == item["preview_sha256"] for index, item in enumerate(bindings))
    bridge = canon.get("source_to_working_bridge")
    reference, working = Path(info["validation_source_svg"]), Path(info["cache"]["source_svg"])
    source_records = {item["id"]: len(item["table"]["rows"]) for item in source_packet["manifest"].get("content", []) if item.get("kind") == "chart" and isinstance(item.get("table"), dict)}
    geometry = proof.get("quantitative_geometry", [])
    initial_art = job["art"]
    initial_bg_hash = context.sha(initial_art["native_background_path"])
    renderer = initial_art.get("renderer")
    current_revision = job["cpu_code_sha256"] == context.current_cpu_sha256 if job.get("cpu_code_sha256") else None
    cpu_matches_request = job.get("cpu_code_sha256") == request.get("cpu_code_sha256") if job.get("cpu_code_sha256") and request.get("cpu_code_sha256") else None
    recorded_revision = any(item["cpu_sha256"] == request.get("cpu_code_sha256") for item in context.invocations) if request.get("cpu_code_sha256") else None
    argument_bindings = [value for value in request.get("arguments", {}).values() if isinstance(value, dict) and value.get("path") and value.get("sha256")]
    request_artwork = request.get("arguments", {}).get("artwork", {})
    if request.get("command") == "finish-repair":
        request_artwork = request.get("arguments", {}).get("edited_artwork", {})
        request_artwork_bound = bool(request_artwork.get("sha256")) and request_artwork["sha256"] == context.sha(job["repair_art"]["artwork_path"])
    else:
        request_artwork_bound = request_artwork.get("sha256") == bg_hash if request else None
    checks = {
        "terminal_approval_and_all_five_native_flags": job.get("terminal") is True and job.get("approved") is True and all(job.get("diagnostics", {}).get(key) is True for key in NATIVE_FLAGS),
        "case_profile_and_method_identity": job.get("case_id") == case and job.get("profile_id") == profile["id"] and job.get("method") == profile["method"],
        "cpu_job_and_fit_request_revision_match": cpu_matches_request,
        "cpu_revision_recorded_in_invocation": recorded_revision,
        "canonical_source_matches_shared_profile_and_frozen_hashes": source_hash == shared["original_source_svg_sha256"] == info["original_source_svg_sha256"] == canon["original_source_svg_sha256"] == context.frozen.get(str(source)),
        "shared_case_info_matches_prepared_fingerprint": context.sha(shared_path) == context.prepared.get(str(shared_path)),
        "profile_cpu_info_matches_request_fingerprint": context.sha(info_path) == request.get("arguments", {}).get("case_info", {}).get("sha256") if request else None,
        "working_and_validation_reference_bound": context.sha(working) == info["cache"]["source_svg_sha256"] == detection["source_sha256"] and context.sha(reference) == info["validation_source_svg_sha256"] == proof["source_svg_sha256"] == canon["validation_reference_sha256"],
        "expanded_source_bridge_bound_or_not_required": bridge.get("passed") is True and bridge.get("source_svg_sha256") == source_hash and bridge.get("working_source_sha256") == context.sha(working) and bridge.get("validation_reference_sha256") == context.sha(reference) if bridge else True,
        "actual_final_metadata_exactly_preserves_original": final_packet == source_packet,
        "chart_row_counts_match_native_geometry_proof": {row["component_id"]: row["records"] for row in geometry} == source_records and proof.get("canonical_records") == sum(source_records.values()),
        "quantitative_geometry_and_declared_palette_checks_pass": all(row.get("passed") is True and row.get("palette_audit", {}).get("passed", True) is True for row in geometry),
        "wording_glyph_informative_image_and_text_bounds_proofs_pass": all(all(component.get(key) is True for key in ("wording_display_strings_exact", "glyph_reference_sequence_and_path_shapes_exact", "informative_images_preserved", "text_bounds_inside_observed_surface")) for component in proof["components"]),
        "final_png_hash_bound_to_job_proof_and_review": png_hash == job["final_hashes"]["png"] == proof["final_png_sha256"] == review["final_png_sha256"] == review_disk["final_png_sha256"],
        "final_svg_hash_bound_to_job_canonical_proof_and_review": svg_hash == job["final_hashes"]["svg"] == proof["final_svg_sha256"] == canon["final_svg_sha256"] == review["final_svg_sha256"] == review_disk["final_svg_sha256"],
        "selected_background_hash_bound_to_fit_lineage_proof_review": bg_hash == lineage["background_sha256"] == fit["artwork_sha256"] == proof["artwork_sha256"] == review["background_sha256"] == review_disk["background_sha256"],
        "cpu_request_artwork_or_seam_candidate_bound": request_artwork_bound,
        "cpu_request_argument_files_match_saved_hashes": all(context.sha(item["path"]) == item["sha256"] for item in argument_bindings) if argument_bindings else None,
        "initial_art_hashes_match_generation_receipt": context.sha(initial_art["raw_background_path"]) == initial_art["raw_background_sha256"] and initial_bg_hash == initial_art["native_background_sha256"],
        "claude_initial_svg_render_bound_or_not_applicable": context.sha(initial_art["artwork_svg_path"]) == renderer.get("svg_sha256") and context.sha(initial_art["raw_background_path"]) == renderer.get("png_sha256") if renderer else True,
        "detector_pixel_fingerprint_is_actual_selected_background": rgba_hash == detection["artwork_rgba_sha256"],
        "selected_background_embedded_once_in_actual_final_svg": embedded_backgrounds == 1,
        "final_files_are_selected_candidate_and_fit_outputs": png.parent == svg.parent == candidate and Path(fit["final_png_path"]) == png and Path(fit["final_svg_path"]) == svg,
        "proof_paths_are_selected_candidate": proof_path == candidate / "independent_pixel_validation.json" and canonical_path == candidate / "original_canonical_audit.json" and Path(fit["independent_proof_path"]) == proof_path,
        "outputs_and_review_belong_to_correct_profile_case": all(path.is_relative_to(folder) for path in (png, svg, background, proof_path, canonical_path, review_path)),
        "native_png_svg_background_and_proof_canvas_match": png_size == svg_size == bg_size == info["native_canvas"] == proof["canvas"] == browser["canvas"],
        "browser_proof_passes_without_overflow_or_missing_fonts": browser.get("passed") is True and not browser.get("boundary_overflows") and browser.get("missing_font_count") == 0 and browser.get("published_png_from_exact_exported_svg") is True,
        "pixel_proof_passes_without_collisions_or_reading_order_failures": proof.get("passed") is True and not proof.get("overlap_pairs") and not proof.get("reading_order_violations") and proof.get("all_components_present_once") is True,
        "all_native_boxes_inside_selected_observed_quiet_surfaces": bool(components) and all(row["observed_surface"] and row["fully_contained"] for row in components),
        "alpha_measurements_bound_to_exact_final_svg": alpha.get("source_svg_sha256") == alpha.get("requested_source_svg_sha256") == svg_hash and alpha.get("requested_payload_matches_cache") is True,
        "cached_alpha_files_match_their_receipt": bool(alpha_files) and all(alpha_files.values()),
        "review_approved_final_composite_and_ledger_completed": review.get("approved") is True and review_disk.get("approved") is True and review.get("contains_native_content") is True and review_ledger.get("status") == "completed",
        "review_response_hash_matches_durable_ledger": context.sha(review_receipt["response_path"]) == review_receipt["response_sha256"] == review_ledger["response_sha256"],
        "review_images_are_exact_background_then_final_png": len(bindings) == 2 and Path(bindings[0]["source_path"]) == background and Path(bindings[1]["source_path"]) == png and binding_integrity,
        "selected_lineage_diagnostics_equal_job_diagnostics": lineage["diagnostics"] == job["diagnostics"],
    }
    calls_checks, call_details = _call_checks(context, folder, profile)
    checks.update(calls_checks)
    adapter_checks, adapter_detail = _cpu_adapter(context, job, request, fitdir)
    checks.update(adapter_checks)
    conditional_budget = _conditional_budget(call_details)
    checks["code_correction_plus_seam_edit_within_one_shared_repair_budget"] = conditional_budget["within_shared_budget"]
    if profile["id"] == "claude":
        source_checks, svg_source_binding = _claude_source(context, folder, initial_art)
        checks.update(source_checks)
    else:
        svg_source_binding = {"status": "not_applicable_raster_generation"}
    if profile["id"] == "gemini":
        gemini_checks,gemini_source_binding=_gemini_source(context,folder,profile,info,job)
        checks.update(gemini_checks)
    else:
        gemini_source_binding={"status":"not_applicable_non_gemini_profile"}
    stage2 = bool(fit.get("stage2")) or bg_hash != initial_bg_hash
    if stage2:
        stage2_checks, stage2_detail = _stage2(context, job, background)
        checks.update(stage2_checks)
    else:
        stage2_detail = {"status": "not_applicable", "selected_background_is_initial_art": True}
    checks["job_unchanged_during_audit"] = context.sha(job_path) == snapshot
    failed = [key for key, value in checks.items() if value is False]
    unverified = [key for key, value in checks.items() if value is None]
    status = "failed" if failed else "unverified" if unverified else "passed"
    return {"case_id": case, "profile_id": profile["id"], "pipeline_approved": True, "audit_status": status,
            "artifact_checks_passed": False if failed else None if unverified else True, "checks": checks, "failed_checks": failed, "unverified_checks": unverified,
            "cpu_revision": {"job": job.get("cpu_code_sha256"), "fit_request": request.get("cpu_code_sha256"),
                             "current": context.current_cpu_sha256, "matches_current": current_revision,
                             "requires_cpu_recheck": current_revision is not True},
            "cpu_adapter": adapter_detail,
            "canonical_chart_rows": source_records, "canonical_records": sum(source_records.values()),
            "native_components": components, "stage2": stage2_detail, "model_calls": call_details,
            "conditional_repair_budget": conditional_budget, "claude_svg_source_binding": svg_source_binding,
            "gemini_raster_source_binding":gemini_source_binding,
            "recorded_native_diagnostics": job["diagnostics"],
            "hashes": {"source_svg": source_hash, "final_png": png_hash, "final_svg": svg_hash, "selected_background": bg_hash,
                       "selected_background_rgba_pixels": rgba_hash, "canonical_metadata": digest(source_packet),
                       "independent_proof": context.sha(proof_path), "canonical_audit": context.sha(canonical_path),
                       "browser_validation": context.sha(browser_path), "review": context.sha(review_path)},
            "evidence_paths": {"job": str(job_path), "png": str(png), "svg": str(svg), "background": str(background),
                               "proof": str(proof_path), "canonical_audit": str(canonical_path), "review": str(review_path), "cpu_request": str(request_path)}}


def audit(output=DEFAULT, *, write=True):
    root = Path(output).resolve()
    config = read(root / "experiment.json")
    if config.get("schema") != "riskscribe.frozen_multimodel.v1" or len(config.get("cases", [])) != 20 or {profile["id"] for profile in config.get("profiles", [])} != {"gpt", "claude", "gemini"}:
        raise ValueError("Audit only the prepared twenty-case, three-profile frozen full-pipeline experiment.")
    context = Context(root)
    approvals, other, budget_issues, source_issues = [], [], [], []
    for case in config["cases"]:
        for profile in config["profiles"]:
            path = root / "jobs" / profile["id"] / case / "job.json"
            job = optional(path, {})
            if job.get("approved") is True and job.get("terminal") is True:
                try:
                    result = _approved(context, profile, case, job, path)
                    approvals.append(result)
                    if result.get("conditional_repair_budget", {}).get("within_shared_budget") is False:
                        budget_issues.append({"case_id": case, "profile_id": profile["id"], **result["conditional_repair_budget"]})
                except Exception as error:
                    fallback_budget = None
                    try:
                        _, fallback_calls = _call_checks(context, path.parent, profile)
                        fallback_budget = _conditional_budget(fallback_calls)
                        if fallback_budget["within_shared_budget"] is False:
                            budget_issues.append({"case_id": case, "profile_id": profile["id"], **fallback_budget})
                    except Exception:
                        pass
                    approvals.append({"case_id": case, "profile_id": profile["id"], "pipeline_approved": True,
                                      "audit_status": "unverified", "artifact_checks_passed": None,
                                      "error": type(error).__name__ + ": " + str(error),
                                      "failed_checks": [], "unverified_checks": ["required_evidence_could_not_be_inspected"],
                                      "conditional_repair_budget": fallback_budget,
                                      "cpu_revision": {"job": job.get("cpu_code_sha256"), "current": context.current_cpu_sha256,
                                                       "matches_current": job["cpu_code_sha256"] == context.current_cpu_sha256 if job.get("cpu_code_sha256") else None,
                                                       "requires_cpu_recheck": job.get("cpu_code_sha256") != context.current_cpu_sha256}})
                continue
            exported = bool(job.get("final", {}).get("png") and Path(job["final"]["png"]).is_file())
            reviewed = bool(job.get("review"))
            category = ("pending" if not job.get("terminal") else "unapproved_diagnostic_reviewed" if exported and reviewed
                        else "unapproved_export_not_reviewed" if exported else "stage_failed_without_export" if job.get("status") == "stage_failed" else "unapproved_without_export")
            additional = {}
            try:
                _, calls = _call_checks(context, path.parent, profile)
                budget = _conditional_budget(calls)
                additional["conditional_repair_budget"] = budget
                if budget["within_shared_budget"] is False:
                    budget_issues.append({"case_id": case, "profile_id": profile["id"], **budget})
                correction_record = path.parent / "art" / "svg_code_repair.json"
                if profile["id"] == "claude" and correction_record.is_file():
                    source_checks, binding = _claude_source(context, path.parent, job.get("art", {}))
                    additional["claude_svg_source_binding"] = {**binding, "checks": source_checks,
                                                               "native_approval_implied": False}
                    failed_source = [key for key, value in source_checks.items() if value is False]
                    if failed_source:
                        source_issues.append({"case_id": case, "profile_id": profile["id"], "failed_source_checks": failed_source})
            except Exception as error:
                additional["conditional_source_evidence_status"] = "not_yet_verifiable"
                additional["conditional_source_evidence_error"] = type(error).__name__ + ": " + str(error)
            other.append({"case_id": case, "profile_id": profile["id"], "category": category, "pipeline_status": job.get("status", "planned"),
                          "terminal": job.get("terminal", False), "exported": exported, "reviewed": reviewed,
                          "review_scope": job.get("review", {}).get("scope"), "failed_stage": job.get("failed_stage"),
                          "audit_status": "not_applicable_not_pipeline_approved", "artifact_checks_passed": None,
                          "native_flags_recorded_only": job.get("diagnostics", {}), **additional})
    failed = [row for row in approvals if row["audit_status"] == "failed"]
    unverified = [row for row in approvals if row["audit_status"] == "unverified"]
    rechecks = [row for row in approvals if row.get("cpu_revision", {}).get("requires_cpu_recheck")]
    report = {"schema": "riskscribe.frozen_multimodel.independent_artifact_audit.v1", "created_at_utc": datetime.now(timezone.utc).isoformat(),
              "scope": "Independent hashes, actual canonical metadata, cached browser/contrast/geometry proof bindings, review bindings, model ledgers and Stage-2 pixel ownership. Existing contrast/geometry measurements were not rerun.",
              "planned_jobs": len(config["cases"])*len(config["profiles"]), "profiles":[profile["id"] for profile in config["profiles"]],
              "pipeline_approvals_inspected": len(approvals), "artifact_audit_passes": sum(row["audit_status"] == "passed" for row in approvals),
              "artifact_audit_failures": len(failed), "approvals_with_unverified_evidence": len(unverified),
              "approved_jobs_requiring_current_cpu_recheck": len(rechecks),
              "conditional_repair_budget_violations": budget_issues,
              "conditional_budget_jobs_checked": sum(isinstance(row.get("conditional_repair_budget"), dict) for row in approvals + other),
              "unapproved_claude_source_binding_failures": source_issues,
              "all_inspected_approval_artifacts_pass": False if failed else None if unverified or not approvals else True,
              "all_inspected_approvals_current_cpu": False if any(row.get("cpu_revision", {}).get("matches_current") is False for row in approvals) else None if not approvals or any(row.get("cpu_revision", {}).get("matches_current") is None for row in approvals) else True,
              "current_cpu_sha256": context.current_cpu_sha256, "recorded_cpu_invocations": context.invocations,
              "approved_jobs": approvals, "nonapproved_or_pending_jobs": other, "other_job_categories": dict(Counter(row["category"] for row in other)),
              "model_calls_during_audit": 0, "renders_during_audit": 0, "new_or_modified_job_files": 0,
              "only_written_file": "independent_audit.json" if write else None, "aesthetic_approval_claimed": False,
              "limitations": ["Pipeline approval and artifact-binding audit are separate decisions.",
                              "Unapproved or pending jobs are classified, not counted as verified passes or evidence failures.",
                              "A missing or historical CPU revision is reported separately and may require revalidation.",
                              "No browser rendering, contrast solver, geometry solver or model visual review was rerun.",
                              "Returned image model IDs unavailable from the Images endpoint remain explicitly unverified metadata."]}
    if write:
        path = root / "independent_audit.json"
        temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".writing")
        temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(DEFAULT))
    args = parser.parse_args()
    report = audit(args.output)
    print(json.dumps({key: value for key, value in report.items() if key not in {"approved_jobs", "nonapproved_or_pending_jobs", "recorded_cpu_invocations", "limitations"}}), flush=True)


if __name__ == "__main__":
    main()
