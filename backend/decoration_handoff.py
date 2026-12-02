"""Open a completed arXiv run as a read-only decoration input."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree


@dataclass(frozen=True)
class VerifiedHandoff:
    run_dir: Path
    source_svg: Path
    layout_path: Path
    manifest_path: Path
    source_sha256: str
    layout: dict
    manifest: dict
    handoff: dict
    fingerprints: dict[Path, str]

    def check_unchanged(self) -> None:
        for path, expected in self.fingerprints.items():
            relative = path.relative_to(self.run_dir).as_posix()
            if _sha256(_artifact(self.run_dir, relative).read_bytes()) != expected:
                raise ValueError(f"Verified run artifact changed during decoration: {relative}")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_sha256(value: dict) -> str:
    payload = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return _sha256(payload.encode("utf-8"))


def _artifact(run_dir: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative:
        raise ValueError("The verified run must use relative artifact paths.")
    relative_path = PurePosixPath(relative)
    if relative_path.is_absolute() or ".." in relative_path.parts:
        raise ValueError("A verification artifact path leaves the run directory.")
    path = run_dir.joinpath(*relative_path.parts)
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Missing verification artifact or symbolic path: {relative}")
    return path


def _object(value: object, label: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object for {label}.")
    return value


def _read_object(data: bytes, label: str) -> dict:
    return _object(json.loads(data), label)


def validate_handoff(run_dir: Path) -> VerifiedHandoff:
    """Validate the ready handoff and bind its original content and geometry."""
    run_dir = Path(run_dir).resolve()
    result_path = _artifact(run_dir, "result.json")
    result_bytes = result_path.read_bytes()
    result = _read_object(result_bytes, "result.json")
    if result.get("status") != "completed":
        raise ValueError("Decoration requires a completed informative run.")

    artifacts = _object(result.get("artifacts"), "result artifacts")
    keys = ("svg", "resolved_manifest", "layout", "verification", "decoration_handoff", "reproduction")
    paths = {key: _artifact(run_dir, artifacts.get(key)) for key in keys}
    if len(set(paths.values()) | {result_path}) != len(keys) + 1:
        raise ValueError("Verification artifacts must be distinct files.")
    data = {key: path.read_bytes() for key, path in paths.items()}
    hashes = {key: _sha256(value) for key, value in data.items()}
    verification = _read_object(data["verification"], "verification")
    svg_check = _object(verification.get("svg"), "SVG verification")
    required_checks = ("metadata_hash_valid", "all_required_items_present_once", "visible_text_preserved",
                       "serialized_scene_matches_measured_geometry", "scope_and_sources_preserved_in_metadata")
    if (result.get("verification") != verification or verification.get("passed") is not True
            or any(svg_check.get(key) is not True for key in required_checks)):
        raise ValueError("Decoration requires passing layout and SVG verification.")

    handoff = _read_object(data["decoration_handoff"], "decoration handoff")
    if (handoff.get("schema_version") != "1.0" or handoff.get("status") != "ready"
            or handoff.get("foreground_geometry_locked") is not True or handoff.get("content_locked") is not True):
        raise ValueError("Decoration requires a ready handoff with locked foreground geometry and content.")
    for field, key in (("informative_svg", "svg"), ("manifest", "resolved_manifest"), ("layout", "layout")):
        if handoff.get(field) != artifacts[key]:
            raise ValueError(f"Handoff and result disagree on the {field} artifact.")

    reproduction = _read_object(data["reproduction"], "reproduction")
    recorded = _object(reproduction.get("artifact_sha256"), "reproduction artifact hashes")
    for key in keys[:-1]:
        if recorded.get(key) != hashes[key]:
            raise ValueError(f"Verified run artifact hash mismatch: {key}.")

    svg = data["svg"].decode("utf-8")
    # On Windows the workflow's text writer may emit CRLF. Reproduction binds
    # the disk bytes, while the handoff hashes the original renderer string.
    source_sha256 = _sha256(svg.replace("\r\n", "\n").encode("utf-8"))
    if any(record.get("svg_sha256") != source_sha256 for record in (handoff, result, reproduction)):
        raise ValueError("The original SVG does not match the recorded handoff hash.")

    manifest = _read_object(data["resolved_manifest"], "resolved manifest")
    layout = _read_object(data["layout"], "layout")
    content_sha256 = _canonical_sha256(manifest)
    layout_sha256 = _canonical_sha256({key: value for key, value in layout.items() if key != "layout_sha256"})
    if (any(record.get("content_sha256") != content_sha256 for record in (handoff, layout, result))
            or reproduction.get("resolved_manifest_sha256") != content_sha256
            or any(record.get("layout_sha256") != layout_sha256 for record in (handoff, layout, reproduction))
            or result.get("layout") != layout):
        raise ValueError("The resolved content or layout does not match the recorded handoff.")
    if (handoff.get("canvas") != manifest.get("canvas") or handoff.get("boxes") != layout.get("boxes")
            or manifest.get("case_id") != layout.get("case_id") or manifest.get("case_id") != result.get("case_id")
            or any(handoff.get(key) != layout.get(key) or result.get(key) != layout.get(key)
                   for key in ("reference_id", "template_id"))):
        raise ValueError("The handoff does not match the verified canvas, boxes, or reference identity.")

    if "<!DOCTYPE" in svg or "<!ENTITY" in svg:
        raise ValueError("The informative SVG must be self-contained.")
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError as exc:
        raise ValueError("The informative SVG is not well-formed XML.") from exc
    ns = "{http://www.w3.org/2000/svg}"
    canvas = _object(manifest.get("canvas"), "canvas")
    dimensions = [str(canvas.get(key)) for key in ("width", "height")]
    if (root.tag != ns + "svg" or [root.get("width"), root.get("height")] != dimensions
            or root.get("viewBox", "").split() != ["0", "0", *dimensions]):
        raise ValueError("The SVG canvas differs from the verified manifest.")
    nodes = [node for node in root.findall(ns + "metadata") if node.get("id") == "riskscribe-manifest"]
    if len(nodes) != 1 or json.loads(nodes[0].text or "null") != {
        "manifest": manifest, "layout": layout, "content_hash": content_sha256,
    }:
        raise ValueError("The SVG's embedded content or layout differs from the verified handoff.")
    ids = [node.get("data-content-id") for node in root.iter() if node.get("data-content-id") is not None]
    boxes = _object(layout.get("boxes"), "foreground boxes")
    if len(ids) != len(boxes) or set(ids) != set(boxes):
        raise ValueError("The verified foreground boxes do not match the SVG groups.")

    fingerprints = {result_path: _sha256(result_bytes), **{paths[key]: hashes[key] for key in keys}}
    if "png" in artifacts:
        preview = _artifact(run_dir, artifacts["png"])
        fingerprints[preview] = _sha256(preview.read_bytes())
        if recorded.get("png") != fingerprints[preview]:
            raise ValueError("The informative preview hash differs from its verified record.")
    return VerifiedHandoff(run_dir, paths["svg"], paths["layout"], paths["resolved_manifest"],
                           source_sha256, layout, manifest, handoff, fingerprints)
