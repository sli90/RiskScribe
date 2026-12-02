"""Bounded masked seam edits through the unchanged official imagegen CLI.

This module never generates a replacement page or exports an infographic. Its
candidate must pass the deterministic seam composite and native validations.
The model mask is prompt-guided; exact preservation is owned by the compositor.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import numpy as np
from PIL import Image, ImageOps

try:
    from ..generalized_template_fit.image_backend import image_size
except ImportError:
    _GENERALIZED = Path(__file__).resolve().parent.parent / "generalized_template_fit"
    if str(_GENERALIZED) not in sys.path:
        sys.path.insert(0, str(_GENERALIZED))
    from image_backend import image_size

MODEL = "gpt-image-2"
OFFICIAL_CLI = Path(__file__).resolve().parents[3] / "tools/image_gen.py"
WORKSPACE = Path(__file__).resolve().parents[3]
MAX_SEMANTIC_EDITS = 1


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _write(path, value):
    path = Path(path)
    temp = path.with_name(path.name + ".writing")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False,
                               allow_nan=False) + "\n", encoding="utf-8")
    os.replace(temp, path)


def _redact(text):
    text = str(text)
    for name in ("OPENAI_API_KEY", "OPENAI_ADMIN_KEY", "HF_TOKEN"):
        secret = os.getenv(name)
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return re.sub(r"(?:sk[-_]|hf_)[A-Za-z0-9_-]{8,}", "[REDACTED]", text)


def _safe_error(error):
    return _redact(error)[:6000]


def build_seam_prompt(art_direction):
    """Use an existing grounded theme, without another LLM or factual rewrite.

    Palette and scene prose are reference data. Source text, numbers, SVG, and
    per-case manual placement instructions are never introduced into the edit.
    """
    if not isinstance(art_direction, dict):
        raise ValueError("Existing structured art direction is required.")
    topic = str(art_direction.get("topic", "")).strip()
    scene = str(art_direction.get("hero_scene", art_direction.get("scene_prompt", ""))).strip()
    if not topic and not scene:
        raise ValueError("Art direction must contain a grounded topic or scene.")
    palette = art_direction.get("palette", {})
    if not isinstance(palette, dict):
        palette = {}
    colors = {key: value for key, value in palette.items()
              if key in ("paper_hex", "reading_surface_hex", "card_hex", "accent_hex")
              and isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value)}
    reference = json.dumps(dict(topic=topic[:240], scene=scene[:600], palette=colors), ensure_ascii=False)
    return (
        "Use case: compositing\n"
        "Asset type: surgical watercolor parchment seam integration\n"
        "Input image: the existing illustrated page with clean parchment already pre-seeded.\n"
        "Primary request: edit ONLY the mask's transparent seam rings. Turn the abrupt "
        "pre-seeded edges into organic deckle-edged watercolor paper that continues the "
        "surrounding painted scene and its existing paper grain. Keep the parchment "
        "interiors calm, clean and low-detail. Match the existing pigments and lighting. "
        "Joined parchment regions and their narrow paper bridges are one continuous "
        "material surface. Do not draw internal dividing seams, dark slits, borders "
        "or separate cards across those connected paper interiors. Integrate only "
        "their exposed outer perimeter where paper meets painted scenery. Keep "
        "the existing paper hue and grain through the protected reading cores. "
        "Preserve each existing distinctive object and figure. Never introduce "
        "a second copy, reflection, extension or repeated version of an existing "
        "object, including notebooks or books, when continuing an editable seam. "
        "Continue the existing plain paper, terrain or foliage instead. "
        "Very delicate thematic foliage or painted edges may occur only in the outer seam.\n"
        "Constraints: retain every protected region, existing composition, figures and "
        "scene outside the editable seams. Do not add objects inside reading cores; "
        "no UI boxes, hard rectangular borders, halos, fog, cut-off figures, text, letters, "
        "numbers, pseudo-writing, axes, graphs or chart marks anywhere. Do not reproduce "
        "the reference prose. This is an edge edit, not a new page.\n"
        "Grounded visual reference data: " + reference + "\n"
    )


def _validate_inputs(seeded, mask, native_size):
    if not isinstance(native_size, (tuple, list)) or len(native_size) != 2:
        raise ValueError("A native width and height are required.")
    size = image_size(*native_size)  # Also validates positive integral dimensions.
    for path in (seeded, mask):
        if not path.is_file() or path.suffix.lower() != ".png":
            raise ValueError("The seeded painting and alpha mask must both be PNG files.")
        if path.stat().st_size >= 50 * 1024 * 1024:
            raise ValueError("Each edit input must be smaller than 50 MiB.")
    with Image.open(seeded) as image:
        if image.format != "PNG" or image.size != tuple(native_size):
            raise ValueError("The seeded PNG must retain the exact native canvas.")
        if image.convert("RGBA").getchannel("A").getextrema() != (255, 255):
            raise ValueError("The seeded painting must be opaque.")
    with Image.open(mask) as image:
        if image.format != "PNG" or image.size != tuple(native_size) or "A" not in image.getbands():
            raise ValueError("The API PNG mask must have an alpha channel and match the seeded canvas.")
        alpha = np.asarray(image.getchannel("A"), dtype=np.uint8)
    if not np.any(alpha == 0):
        raise ValueError("The mask has no fully transparent editable seam pixels.")
    if not np.any(alpha == 255):
        raise ValueError("A full-page editable mask is forbidden; protected pixels must remain opaque.")
    return size, dict(
        mask_semantics="alpha 0 = editable seam; alpha 255 = protected; intermediate alpha = feather",
        fully_editable_pixels=int(np.count_nonzero(alpha == 0)),
        protected_pixels=int(np.count_nonzero(alpha == 255)),
        feather_pixels=int(np.count_nonzero((alpha > 0) & (alpha < 255))),
        editable_support_fraction=float(np.mean(alpha < 255)),
    )


def generate_masked_seam(folder, seeded, api_mask, prompt_path, native_size, *,
                         allow_paid=False, attempt=1, cli_path=None, runner=None,
                         timeout=600, maximum_semantic_edits=MAX_SEMANTIC_EDITS):
    """Prepare or invoke one auditable masked edit; never repeat uncertain calls.

    ``allow_paid=False`` writes a reviewable immutable request without contacting
    the API. ``runner`` exists only for subprocess-compatible offline tests.
    Completed output can be reused only after every request and output hash
    matches. A started/failed invocation requires external reconciliation, never
    an automatic retry. The official SDK's transport retries are disclosed.
    """
    if (isinstance(attempt, bool) or attempt != 1 or
            isinstance(maximum_semantic_edits, bool) or maximum_semantic_edits != 1):
        raise ValueError("This policy permits exactly one semantic seam edit per case.")
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
        raise ValueError("A positive bounded CLI timeout is required.")
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    seeded = Path(seeded).resolve()
    mask = Path(api_mask).resolve()
    prompt = Path(prompt_path).resolve()
    cli = Path(cli_path or OFFICIAL_CLI).resolve()
    if not cli.is_file():
        raise ValueError("The installed official imagegen CLI is unavailable; no fallback is allowed.")
    if runner is None and cli != OFFICIAL_CLI.resolve():
        raise ValueError("Live edits must use the installed, unmodified official imagegen CLI.")
    if not prompt.is_file() or not prompt.read_text(encoding="utf-8").strip():
        raise ValueError("A nonempty seam-edit prompt file is required.")
    size, mask_stats = _validate_inputs(seeded, mask, native_size)
    requested = tuple(map(int, size.split("x")))
    raw = folder / f"model_seam_attempt_{attempt:02d}.png"
    candidate = folder / f"seam_candidate_attempt_{attempt:02d}.png"
    log = folder / f"seam_edit_attempt_{attempt:02d}.log"
    request_path = folder / f"seam_edit_request_attempt_{attempt:02d}.json"
    ledger_path = folder / "seam_edit_calls.json"
    lock_path = folder / ".seam_edit_invocation.lock"
    command = [sys.executable, str(cli), "edit", "--model", MODEL,
               "--image", str(seeded), "--mask", str(mask),
               "--prompt-file", str(prompt), "--size", size,
               "--quality", "high", "--background", "opaque", "--output-format", "png",
               "--n", "1", "--no-augment", "--out", str(raw)]
    request = dict(
        schema="adaptive-masked-seam-request-v1", model_requested=MODEL, operation="edit",
        command=command, official_cli_path=str(cli), official_cli_sha256=_sha(cli),
        seeded_image_path=str(seeded), seeded_image_sha256=_sha(seeded),
        api_mask_path=str(mask), api_mask_sha256=_sha(mask),
        prompt_path=str(prompt), prompt_sha256=_sha(prompt),
        requested_size=list(requested), native_canvas=list(native_size), semantic_attempt=attempt,
        image_input_count=1, style_reference_supplied=False, mask_supplied=True,
        preseeded_parchment_input=True, full_page_regeneration=False,
        application_invocations_per_attempt=1, maximum_semantic_image_jobs=1,
        wrapper_retry_count=0, official_cli_sdk_default_max_retries=2,
        transport_HTTP_request_count_not_claimed=True,
        downstream_hard_mask_composite_required=True,
        model_mask_boundaries_are_prompt_guided=True, **mask_stats)
    fingerprint = hashlib.sha256(_canonical(request)).hexdigest()
    ledger = _read(ledger_path) if ledger_path.exists() else []
    if not isinstance(ledger, list) or any(not isinstance(row, dict) for row in ledger):
        raise ValueError("The preserved seam-edit ledger must be a list of records.")
    if len(ledger) > 1 or any(row.get("semantic_attempt") != 1 for row in ledger):
        raise ValueError("The seam-edit ledger exceeds the one-edit policy.")
    if request_path.exists() and _read(request_path) != request:
        raise ValueError("Prepared seam-edit inputs changed; prior request and outputs are preserved.")
    if ledger:
        row = ledger[0]
        if row.get("request_fingerprint") != fingerprint:
            raise ValueError("Seam-edit inputs changed; prior paid outputs are preserved.")
        if row.get("status") != "completed":
            raise ValueError("This seam edit was already attempted; automatic duplicate invocation is disabled.")
        if (not raw.is_file() or not candidate.is_file() or
                _sha(raw) != row.get("raw_artwork_sha256") or
                _sha(candidate) != row.get("artwork_sha256")):
            raise ValueError("Completed seam-edit artifacts changed or are incomplete.")
        return row
    if lock_path.exists():
        raise ValueError("An existing seam-edit invocation lock requires reconciliation; no duplicate call was made.")
    if raw.exists() or candidate.exists() or log.exists():
        raise ValueError("Existing seam-edit artifacts are preserved; no duplicate call was made.")
    if not request_path.exists():
        _write(request_path, request)
    if not allow_paid:
        return dict(status="request_prepared_no_paid_call", request_fingerprint=fingerprint, **request)
    if runner is None:
        from dotenv import load_dotenv
        load_dotenv(WORKSPACE / ".env", override=False)
        if not os.getenv("OPENAI_API_KEY"):
            raise RuntimeError("OPENAI_API_KEY is unavailable; no seam-edit call was sent.")
    # Cross-process exclusion also covers a crash before ledger creation.
    try:
        descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as error:
        raise ValueError("Another seam invocation holds the lock; no duplicate call was made.") from error
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(dict(request_fingerprint=fingerprint, pid=os.getpid(),
                       created_at=datetime.now(timezone.utc).isoformat()), stream)
    # Re-check after acquiring the lock. A second process may have checked the
    # initially empty ledger, paused, then resumed after the first completed.
    try:
        if ledger_path.exists() or raw.exists() or candidate.exists() or log.exists():
            raise ValueError("A seam job appeared while acquiring the lock; resume from its ledger without another call.")
        if _read(request_path) != request:
            raise ValueError("The prepared seam request changed while acquiring the lock.")
    except BaseException:
        lock_path.unlink(missing_ok=True)
        raise
    row = dict(status="started", request_fingerprint=fingerprint, **request)
    ledger.append(row)
    started = time.monotonic()
    try:
        _write(ledger_path, ledger)  # Durable attempted state exists before any network invocation.
        with log.open("x", encoding="utf-8") as stream:
            result = (runner or subprocess.run)(command, stdout=stream, stderr=subprocess.STDOUT, timeout=timeout)
        row["returncode"] = result.returncode
        if result.returncode != 0 or not raw.is_file():
            raise RuntimeError("Official masked-edit CLI failed; its log and attempted job are retained.")
        for path, key in ((cli, "official_cli_sha256"), (seeded, "seeded_image_sha256"),
                          (mask, "api_mask_sha256"), (prompt, "prompt_sha256")):
            if _sha(path) != request[key]:
                raise ValueError("A seam-edit input or official CLI changed during the invocation.")
        with Image.open(raw) as image:
            if image.format != "PNG" or image.size != requested:
                raise ValueError("Raw seam output differs from the requested PNG dimensions; it is retained.")
            if image.convert("RGBA").getchannel("A").getextrema() != (255, 255):
                raise ValueError("Raw seam output is not opaque; no local alpha repair is permitted.")
            ImageOps.fit(image.convert("RGB"), tuple(native_size),
                         method=Image.Resampling.LANCZOS, centering=(.5, .5)).save(candidate)
        native_ratio = native_size[0] / native_size[1]
        raw_ratio = requested[0] / requested[1]
        row.update(
            status="completed", raw_artwork_path=str(raw), artwork_path=str(candidate),
            seam_candidate_path=str(candidate), raw_artwork_sha256=_sha(raw), artwork_sha256=_sha(candidate),
            output_mode="RGB", output_is_validated_infographic=False,
            sizing="Uniform LANCZOS center-cover from nearest legal aspect; no fill or unequal-axis scaling.",
            relative_aspect_error=abs(raw_ratio / native_ratio - 1),
            retained_model_image_area_fraction=min(raw_ratio / native_ratio, native_ratio / raw_ratio),
            output_model_metadata_available=False,
            model_verification="Explicit gpt-image-2 edit command with immutable official CLI and mask; returned model metadata is unavailable.")
    except BaseException as error:
        row.update(status="failed", exception_class=type(error).__name__, safe_error_message=_safe_error(error))
        raise
    finally:
        if log.exists():
            log.write_text(_redact(log.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
            row["cli_log_sha256"] = _sha(log)
        row["elapsed_seconds"] = round(time.monotonic() - started, 2)
        _write(ledger_path, ledger)
        lock_path.unlink(missing_ok=True)
    return row
