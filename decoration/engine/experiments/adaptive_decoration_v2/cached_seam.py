"""Read-only, geometry-bound reuse of a prior revision's single masked edit.

No image or review model is invoked here. A prior attempted/uncertain image call
is never treated as permission for another call, including when geometry changed.
All returned artifact paths still point to their immutable original locations.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import shutil

from PIL import Image


class CachedSeamError(ValueError):
    """Prior call evidence cannot safely authorize reuse or another image job."""


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _require(value, message):
    if not value:
        raise CachedSeamError(message)


def _hash_file(path, expected, files, label):
    path = Path(path).resolve()
    _require(isinstance(expected, str) and path.is_file() and _sha(path) == expected,
             "Cached seam artifact changed or is missing: " + label)
    files[str(path)] = expected


def _record(path, files):
    path = Path(path).resolve()
    _require(path.is_file(), "Cached seam evidence is missing: " + path.name)
    files[str(path)] = _sha(path)
    return _read(path)


def _geometry(rows, label):
    result = {}
    _require(isinstance(rows, list), "Missing cached/current " + label + " list.")
    for row in rows:
        _require(isinstance(row, dict), "Malformed " + label + " row.")
        identity = row.get("component_id")
        box = row.get("box")
        _require(isinstance(identity, str) and identity and identity not in result,
                 "Missing or duplicate " + label + " identity.")
        _require(isinstance(box, (list, tuple)) and len(box) == 4 and
                 all(not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) for v in box)
                 and min(box[2:]) > 0, "Invalid " + label + " box.")
        result[identity] = list(box)
    return result


def _prior_reviews(folder, files):
    """Count attempted semantic reviews honestly, including uncertain failures."""
    reviews = []
    review_folder = folder / "seam_rescue/visual_review"
    attempt_path = review_folder / "visual_review_attempt.json"
    receipt_path = review_folder / "visual_review_receipt.json"
    if not attempt_path.exists():
        _require(not receipt_path.exists() and not (review_folder / "visual_review_response.json").exists(),
                 "Prior review response/receipt has no attempted-call provenance.")
        return reviews
    attempt = _record(attempt_path, files)
    _require(attempt.get("model_requested") == "gpt-5.4-2026-03-05" and
             attempt.get("maximum_semantic_review_calls") == 1,
             "Prior visual-review model/budget evidence differs.")
    request_path = review_folder / "visual_review_request.json"
    request = _record(request_path, files)
    _require(attempt.get("request_fingerprint") == _digest(request), "Prior visual-review request fingerprint differs.")
    row = dict(model_requested=attempt["model_requested"], status=attempt.get("status"),
               attempted_semantic_calls=1, request_path=str(request_path.resolve()),
               attempt_path=str(attempt_path.resolve()), request_fingerprint=attempt["request_fingerprint"])
    response_path = review_folder / "visual_review_response.json"
    if response_path.exists():
        _hash_file(response_path, attempt.get("response_sha256"), files, "prior visual-review response")
    if receipt_path.exists():
        receipt = _record(receipt_path, files)
        _require(receipt.get("status") == "completed" and receipt.get("paid_calls") == 1 and
                 receipt.get("model_requested") == receipt.get("model_returned") == attempt["model_requested"] and
                 receipt.get("request_fingerprint") == attempt["request_fingerprint"],
                 "Prior completed visual-review receipt differs.")
        for path, key in ((request_path, "request_sha256"), (response_path, "response_sha256"),
                          (review_folder / "visual_review_result.json", "result_sha256")):
            _hash_file(path, receipt.get(key), files, key)
        row.update(passed=receipt.get("passed"), receipt_path=str(receipt_path.resolve()),
                   response_id=receipt.get("response_id"))
    reviews.append(row)
    return reviews


def require_current_rescue_mask(preparation, composition):
    """Reject failed legacy rescues before their painted pixels can be reused.

    Historical paid-call receipts may still be read for accounting. They cannot
    supply a new rescued background unless their API mask already includes the
    bridge-aware outer seam and their compositor adds no second inner feather.
    Previously approved final exports have a separate immutable import path.
    """
    mask=preparation.get('mask_parameters',{});blend=composition.get('composition_parameters',{})
    required={'bridge_mask_path','internal_seam_mask_path','paper_union_mask_path','original_repair_footprint_path'}
    _require(preparation.get('schema')=='adaptive-seam-rescue/4.0' and required<=set(preparation) and
             required<=set(preparation.get('artifact_sha256',{})) and isinstance(preparation.get('gap_bridging'),dict),
             'Stale rescue mask: failed pre-bridge artwork must be rebuilt with the current outer seam.')
    _require(mask.get('api_inner_feather_pixels')==12 and mask.get('additional_post_composite_inner_feather') is False and
             blend.get('api_inner_feather_pixels')==12 and blend.get('inner_feather_pixels')==0 and
             blend.get('post_composite_inner_feather_applied') is False and
             composition.get('identity_proof',{}).get('inner_feathered_seam_pixels')==0,
             'Stale rescue mask: failed inner-feathered artwork must be rebuilt, never reused.')
    return True


def reuse_cached_seam(cache_root, case_id, original_art, plan, *, output=None, require_current_mask=False, _lineage=None):
    """Return exact prior preparation/edit receipts, or None if never invoked.

    A ``None`` result proves only absence of call evidence in this supplied cache;
    the controller must also enforce its current run's one-image-job ledger. An
    existing attempted image call with unusable output or mismatching targets
    raises instead of allowing another edit. Review calls are counted separately
    per revision and prior failures do not masquerade as visual approval.
    """
    cache_root = Path(cache_root).resolve()
    _require(cache_root.is_dir(), "The declared seam-cache run does not exist.")
    lineage = set(_lineage or ())
    _require(str(cache_root) not in lineage and len(lineage) < 16,
             "Cyclic or excessively deep cached seam reuse lineage.")
    lineage.add(str(cache_root))
    _require(isinstance(case_id, str) and case_id and Path(case_id).name == case_id
             and case_id not in (".", ".."), "Invalid cache case identity.")
    folder = (cache_root / "cases" / case_id).resolve()
    _require(folder.is_relative_to(cache_root / "cases"), "Cache case path leaves the supplied run.")
    edit_folder = folder / "seam_rescue/edit"
    ledger_path = edit_folder / "seam_edit_calls.json"
    reuse_path = folder / "seam_rescue/cached_seam_reuse.json"
    uncertain = (edit_folder / ".seam_edit_invocation.lock").exists()
    if not ledger_path.exists():
        orphaned = list(edit_folder.glob("model_seam_attempt_*.png")) + list(edit_folder.glob("seam_candidate_attempt_*.png"))
        _require(not uncertain and not orphaned and not reuse_path.exists(),
                 "Prior seam call may have run without a ledger; another image invocation is forbidden.")
        return None
    files = {}
    ledger = _record(ledger_path, files)
    _require(not uncertain, "Prior seam invocation is still active or uncertain; another image call is forbidden.")
    _require(isinstance(ledger, list) and len(ledger) == 1,
             "Prior seam ledger must contain exactly one semantic image call.")
    edited = ledger[0]
    _require(isinstance(edited, dict) and edited.get("status") == "completed",
             "Prior seam call was attempted without a completed output; another image call is forbidden.")
    _require(edited.get("model_requested") == "gpt-image-2" and edited.get("semantic_attempt") == 1
             and edited.get("maximum_semantic_image_jobs") == 1 and edited.get("mask_supplied") is True
             and edited.get("full_page_regeneration") is False,
             "Prior seam edit violates the requested model/mask/single-job policy.")
    request_path = edit_folder / "seam_edit_request_attempt_01.json"
    request = _record(request_path, files)
    _require(edited.get("request_fingerprint") == _digest(request) and
             all(edited.get(key) == value for key, value in request.items()),
             "Prior seam request/ledger fingerprint differs.")
    raw_names = {p.name for p in edit_folder.glob("model_seam_attempt_*.png")}
    _require({p.name for p in edit_folder.glob("seam_edit_request_attempt_*.json")} == {request_path.name} and
             (raw_names == {"model_seam_attempt_01.png"} or (not raw_names and reuse_path.exists())),
             "Additional semantic seam attempts exist in the supplied cache.")
    for path_key, hash_key in (("official_cli_path", "official_cli_sha256"), ("seeded_image_path", "seeded_image_sha256"),
                               ("api_mask_path", "api_mask_sha256"), ("prompt_path", "prompt_sha256"),
                               ("raw_artwork_path", "raw_artwork_sha256"), ("artwork_path", "artwork_sha256")):
        _hash_file(edited[path_key], edited.get(hash_key), files, path_key)
    log_path = edit_folder / "seam_edit_attempt_01.log"
    _hash_file(log_path, edited.get("cli_log_sha256"), files, "official CLI log")
    old_plan = _record(folder / "rescue_plan.json", files)
    old_request = _record(folder / "run_request.json", files)
    preparation = _record(folder / "seam_preparation.json", files)
    _require(preparation.get("status") == "prepared", "Prior seam preparation is incomplete.")
    if require_current_mask:
        composition = _record(folder / "seam_rescue/composite_receipt.json", files)
        require_current_rescue_mask(preparation, composition)
    _require(isinstance(plan, dict) and plan.get("status") == old_plan.get("status") == "planned",
             "A complete current and prior rescue plan is required.")
    for key in ("unresolved", "passing", "ocr_targets"):
        _require(_geometry(plan.get(key, []), "current " + key) == _geometry(old_plan.get(key, []), "prior " + key),
                 "Current " + key + " ownership differs from the cached edit; another image invocation is forbidden.")
    old_source = old_request.get("source_svg_sha256")
    _require(isinstance(old_source, str) and plan.get("proof", {}).get("source_svg_sha256") ==
             old_plan.get("proof", {}).get("source_svg_sha256") == old_source,
             "Cached edit belongs to a different canonical SVG.")
    _require(plan.get("source_attempt") == old_plan.get("source_attempt"), "Cached edit belongs to a different painting attempt.")
    original_art = Path(original_art).resolve()
    original_hash = _sha(original_art)
    _require(original_hash == preparation.get("original_artwork_sha256") and original_hash in old_request.get("paintings", []),
             "Selected painting differs from the exact cached seam source.")
    _hash_file(preparation["original_artwork_path"], original_hash, files, "original painting")
    native_targets = [row for row in preparation.get("targets", []) if row.get("target_kind") == "unresolved_component"]
    ocr_targets = [row for row in preparation.get("targets", []) if row.get("target_kind") == "ocr_text"]
    _require(_geometry(native_targets, "preparation native targets") == _geometry(plan.get("unresolved", []), "current repairs") and
             _geometry(ocr_targets, "preparation OCR targets") == _geometry(plan.get("ocr_targets", []), "current OCR") and
             _geometry(preparation.get("passing_regions", []), "preparation passing") == _geometry(plan.get("passing", []), "current passing"),
             "Cached preparation geometry differs from the verified current ownership plan.")
    artifact_hashes = preparation.get("artifact_sha256", {})
    required = {"seeded_artwork_path", "edit_mask_path", "api_mask_path", "seed_mask_path", "core_mask_path", "passing_mask_path", "allowed_union_path"}
    _require(required <= set(artifact_hashes), "Cached preparation omits required mask/seed hashes.")
    for key, expected in artifact_hashes.items():
        _hash_file(preparation[key], expected, files, key)
    _require(artifact_hashes["seeded_artwork_path"] == edited["seeded_image_sha256"] and
             artifact_hashes["api_mask_path"] == edited["api_mask_sha256"],
             "Cached edit did not use the returned seed/mask preparation.")
    with Image.open(original_art) as image:
        native_size = list(image.size)
    _require(edited.get("native_canvas") == preparation.get("canvas_size") == native_size,
             "Cached native canvas differs from the selected painting.")
    for key in ("seeded_image_path", "api_mask_path", "artwork_path"):
        with Image.open(edited[key]) as image:
            _require(list(image.size) == native_size, "Cached native edit artifact has a different canvas: " + key)
    with Image.open(edited["raw_artwork_path"]) as image:
        _require(list(image.size) == edited.get("requested_size"), "Cached raw model dimensions differ from the immutable request.")
    inherited_reviews = []
    source_lineage = []
    if reuse_path.exists():
        previous_reuse = _record(reuse_path, files)
        previous_provenance = previous_reuse.get("provenance", {})
        previous_files = previous_provenance.get("source_files", {})
        _require(isinstance(previous_files, dict) and bool(previous_files),
                 "Copied seam ledger has no hashed original reuse lineage.")
        for path, expected in previous_files.items():
            _hash_file(path, expected, files, "reuse lineage " + Path(path).name)
        previous_root = previous_provenance.get("source_run")
        _require(isinstance(previous_root, str) and previous_root,
                 "Copied seam ledger does not identify its original source run.")
        inherited = reuse_cached_seam(previous_root, case_id, original_art, plan,
                                      require_current_mask=require_current_mask, _lineage=lineage)
        _require(inherited is not None, "Copied seam ledger does not lead to a completed original edit.")
        _require(previous_reuse.get("preparation") == preparation == inherited["preparation"] and
                 previous_reuse.get("edited") == edited == inherited["edited"],
                 "Copied seam preparation/edit differs from the immutable original invocation.")
        _require(previous_provenance.get("original_request_fingerprint") == edited["request_fingerprint"] and
                 previous_reuse.get("total_masked_image_edits") == previous_provenance.get("total_masked_image_edits") == 1,
                 "Copied seam lineage exceeds or loses the single-image-call identity.")
        inherited_reviews = inherited["prior_visual_review_evidence"]
        stored_reviews = previous_provenance.get("prior_visual_reviews")
        _require(isinstance(stored_reviews, list) and stored_reviews == inherited_reviews and
                 previous_reuse.get("prior_visual_reviews") == len(stored_reviews),
                 "Copied seam lineage's prior review evidence/count differs.")
        for path, expected in inherited["provenance"]["source_files"].items():
            _hash_file(path, expected, files, "recursive reuse lineage " + Path(path).name)
        source_lineage = inherited["provenance"].get("source_lineage", [str(Path(previous_root).resolve())])
    elif not raw_names:
        raise CachedSeamError("A copied edit with no local raw model output requires verified reuse lineage.")
    reviews_by_fingerprint = {}
    for review in inherited_reviews + _prior_reviews(folder, files):
        fingerprint = review.get("request_fingerprint")
        _require(isinstance(fingerprint, str) and fingerprint, "Prior review is missing its request fingerprint.")
        if fingerprint in reviews_by_fingerprint:
            _require(reviews_by_fingerprint[fingerprint] == review,
                     "Duplicate review request fingerprint has contradictory provenance.")
        else:
            reviews_by_fingerprint[fingerprint] = review
    prior_reviews = list(reviews_by_fingerprint.values())
    if str(cache_root) not in source_lineage:
        source_lineage = [*source_lineage, str(cache_root)]
    provenance = dict(schema="adaptive-cached-seam-reuse-v1", source_run=str(cache_root), case_id=case_id,
        original_artwork_sha256=original_hash, source_svg_sha256=old_source,
        source_attempt=old_plan["source_attempt"], original_request_path=str(request_path.resolve()),
        original_ledger_path=str(ledger_path.resolve()), original_request_fingerprint=edited["request_fingerprint"],
        source_files=files, plan_ownership_geometry_equal=True, original_artifact_paths_preserved=True,
        source_lineage=source_lineage, review_request_fingerprints=list(reviews_by_fingerprint),
        reused_masked_edits=1, new_masked_image_edits=0, total_masked_image_edits=1,
        maximum_masked_image_edits_total_per_case=1, prior_visual_review_calls=len(prior_reviews),
        prior_visual_reviews=prior_reviews, api_calls=0, no_prior_visual_approval_inferred=True)
    result = dict(preparation=deepcopy(preparation), edited=deepcopy(edited), provenance=provenance,
                  reused_masked_edits=1, new_masked_image_edits=0, total_masked_image_edits=1,
                  prior_visual_review_calls=len(prior_reviews), prior_visual_reviews=len(prior_reviews),
                  prior_visual_review_evidence=prior_reviews)
    if output is not None:
        target = Path(output).resolve()
        if target.suffix.lower() != ".json":
            target = target / "cached_seam_reuse.json"
        _require(not target.is_relative_to(cache_root), "Never write a reuse receipt into the frozen cache run.")
        target.parent.mkdir(parents=True, exist_ok=True)
        # Copy exact provenance bytes, not rewritten commands or relocated paths.
        # The raw/candidate and preparation artifact paths continue to identify
        # the paid invocation's original files and are re-hashed on every resume.
        for source in (ledger_path, request_path, log_path):
            destination = target.parent / "edit" / source.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                _require(_sha(destination) == _sha(source), "Copied cached edit evidence changed: " + source.name)
            else:
                shutil.copyfile(source, destination)
            _require(_sha(destination) == files[str(source.resolve())], "Cached edit evidence changed while copying.")
        if target.exists():
            _require(_read(target) == result, "Saved cached-seam reuse inputs or provenance changed.")
        else:
            temporary = target.with_name(target.name + ".writing")
            temporary.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
            os.replace(temporary, target)
    return result
