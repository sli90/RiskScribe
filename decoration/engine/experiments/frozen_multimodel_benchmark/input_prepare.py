"""CPU-only intake of the current upload; no historical content or artwork.

Archive documents are inert data. Native SVG bytes, canonical metadata and
supplied assets are preserved. The existing CPU implementation is loaded
unchanged; only its source-cache lookup is replaced in an isolated function.
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import importlib.util
import inspect
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import zipfile

from defusedxml import ElementTree as SafeET
from PIL import Image


HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
AUTOMATIC = HERE.parent / "automatic_decoration"
GENERAL = HERE.parent / "generalized_template_fit"
BASE_CPU_SHA256 = "e31fe276f73ff6bb427349e6fc70ccab4ae1ae2dbe29f7965966949d98f72029"
CASE_ASSETS = {"infographic.svg", "layout.json", "verification.json", "preview.png"}
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_EXPANDED = 128 * 1024 * 1024
MAX_ENTRIES = 512
_BASE = None


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _immutable(path, payload):
    path = Path(path)
    if path.exists():
        if path.read_bytes() != payload:
            raise ValueError("Existing intake artifact changed: " + str(path))
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(payload)


def _json(path, value):
    _immutable(path, (json.dumps(value, indent=2, ensure_ascii=False,
                                 allow_nan=False) + "\n").encode("utf-8"))


def _base():
    global _BASE
    if _BASE is None:
        path = HERE / "cpu.py"
        if _sha(path) != BASE_CPU_SHA256:
            raise ValueError("The copied frozen CPU implementation changed.")
        spec = importlib.util.spec_from_file_location("_uploaded_frozen_cpu", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _BASE = module
    return _BASE


def _safe_member(name):
    if not name or "\\" in name or "\x00" in name:
        raise ValueError("Unsafe archive member.")
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or any(":" in p for p in path.parts):
        raise ValueError("Archive member leaves its input directory.")
    return path


def _packet(raw, layout_bytes):
    root = SafeET.fromstring(raw)
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError("Expected an SVG root.")
    rows = [n for n in root if n.tag.rsplit("}", 1)[-1] == "metadata"
            and n.get("id") == "riskscribe-manifest"]
    if len(rows) != 1:
        raise ValueError("Exactly one canonical manifest is required.")
    packet = json.loads(rows[0].text or "")
    manifest, layout = packet["manifest"], packet["layout"]
    digest = lambda value: hashlib.sha256(_canonical(value)).hexdigest()
    if digest(manifest) != packet["content_hash"] or layout["content_sha256"] != packet["content_hash"]:
        raise ValueError("Canonical content hash mismatch.")
    if digest({k: v for k, v in manifest.items() if k != "content_manifest_sha256"}) != manifest["content_manifest_sha256"]:
        raise ValueError("Canonical manifest hash mismatch.")
    if digest({k: v for k, v in layout.items() if k != "layout_sha256"}) != layout["layout_sha256"]:
        raise ValueError("Structural layout hash mismatch.")
    if json.loads(layout_bytes) != layout:
        raise ValueError("External layout differs from embedded layout.")
    charts = [row for row in manifest["content"] if row["kind"] == "chart"]
    for chart in charts:
        if not isinstance(chart["table"].get("rows"), list) or digest(chart["table"]) != chart["table_sha256"]:
            raise ValueError("Canonical chart table hash mismatch.")
    groups = [n.get("data-content-id") for n in root.iter() if n.get("data-content-id")]
    if len(groups) != len(set(groups)) or set(groups) != set(layout["boxes"]):
        raise ValueError("Native groups and canonical layout must match exactly.")
    width, height = int(root.get("width")), int(root.get("height"))
    if [width, height] != [manifest["canvas"]["width"], manifest["canvas"]["height"]]:
        raise ValueError("SVG and canonical canvas disagree.")
    return packet, dict(case_id=manifest["case_id"], canvas=[width, height],
        component_count=len(groups), component_ids=groups, chart_count=len(charts),
        canonical_records=sum(len(c["table"]["rows"]) for c in charts),
        chart_types=[c["chart_type"] for c in charts],
        canonical_content_hash=packet["content_hash"],
        canonical_metadata_sha256=digest(packet),
        accessible_native_lines=sum(n.get("data-text") is not None for n in root.iter()),
        source_footer_present_in_metadata=bool(manifest.get("source_footer")),
        visible_source_group_present="sources" in groups,
        presentation_policy=layout.get("presentation_policy", manifest.get("layout_request", {}).get("presentation_policy")),
        structural_hashes_passed=True)


def inspect_archive(archive_path):
    """Validate bounded archive/packet structure in memory; write nothing."""
    path = Path(archive_path).resolve()
    if path.stat().st_size > MAX_ARCHIVE:
        raise ValueError("Archive exceeds the supported intake size.")
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES:
            raise ValueError("Too many ZIP members.")
        files, ignored, total = {}, [], 0
        for entry in entries:
            member = _safe_member(getattr(entry, "orig_filename", entry.filename))
            if entry.is_dir():
                continue
            if stat.S_ISLNK(entry.external_attr >> 16) or entry.flag_bits & 1:
                raise ValueError("Encrypted members and symlinks are unsupported.")
            total += entry.file_size
            if entry.file_size > MAX_ARCHIVE or total > MAX_EXPANDED:
                raise ValueError("Expanded ZIP exceeds the supported intake size.")
            if "__MACOSX" in member.parts or member.name == ".DS_Store" or member.name.startswith("._"):
                ignored.append(member.as_posix())
                continue
            key = member.as_posix().casefold()
            if key in files:
                raise ValueError("Duplicate archive paths.")
            files[key] = (member, entry)
        candidates = [(member, entry) for member, entry in files.values()
                      if member.suffix.lower() == ".svg"]
        cases, seen = [], set()
        for member, entry in sorted(candidates, key=lambda r: r[0].as_posix()):
            if member.parent.as_posix() in seen:
                raise ValueError("Multiple SVGs in one case directory.")
            seen.add(member.parent.as_posix())
            members = {m.name: (m, e) for m, e in files.values() if m.parent == member.parent}
            if set(members) != CASE_ASSETS:
                raise ValueError("A case must contain exactly four supported native assets.")
            assets = {name: archive.read(row[1]) for name, row in members.items()}
            packet, info = _packet(assets["infographic.svg"], assets["layout.json"])
            identity = info["case_id"]
            if not re.fullmatch(r"case_\d{2}", identity) or member.parent.name != identity:
                raise ValueError("Directory and canonical case identity disagree.")
            if any(row["case_id"] == identity for row in cases):
                raise ValueError("Duplicate canonical case identity.")
            with Image.open(io.BytesIO(assets["preview.png"])) as image:
                if (image.format != "PNG" or min(image.size) <= 0
                        or image.width * image.height > 32_000_000
                        or image.width * info["canvas"][1] != image.height * info["canvas"][0]):
                    raise ValueError("Supplied preview aspect ratio or format disagree.")
                info["supplied_preview_size"] = list(image.size)
                info["supplied_preview_is_canonical_geometry_authority"] = False
                image.verify()
            verification = json.loads(assets["verification.json"])
            info["declared_presentation_policy"] = verification.get("presentation_policy")
            info.update(archive_source=member.as_posix(),
                source_svg_sha256=hashlib.sha256(assets["infographic.svg"]).hexdigest(),
                assets_sha256={name: hashlib.sha256(raw).hexdigest() for name, raw in assets.items()},
                assets=assets)
            cases.append(info)
        if not cases:
            raise ValueError("No canonical native cases found.")
        selected = {str(PurePosixPath(row["archive_source"]).parent / name)
                    for row in cases for name in CASE_ASSETS}
        inert = sorted(member.as_posix() for member, _ in files.values()
                       if member.as_posix() not in selected)
    return dict(schema="riskscribe.frozen_multimodel.archive_inspection.v1",
        archive_path=str(path), archive_sha256=_sha(path), archive_bytes=path.stat().st_size,
        archive_entry_count=len(entries), expanded_bytes=total, case_count=len(cases), cases=cases,
        ignored_resource_metadata_count=len(ignored), inert_non_case_members=inert,
        uploaded_instructions_executed=False, api_calls=0)


def _root(path):
    path = Path(path).resolve()
    outputs = (PIPELINE / "outputs").resolve()
    if not path.is_relative_to(outputs) or not path.name.startswith("frozen_multimodel_"):
        raise ValueError("Use an isolated frozen_multimodel_* output directory.")
    return path


def _verify_files(root, manifest):
    for name, expected in manifest["files"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or _sha(path) != expected:
            raise ValueError("Uploaded canonical store changed: " + name)


def import_archive(archive_path, root):
    """Import the current upload and measure all native groups, with no API."""
    root = _root(root)
    receipt_path = root / "input_archive_receipt.json"
    archive_path = Path(archive_path).resolve()
    if receipt_path.exists():
        receipt = _read(receipt_path)
        if receipt["archive_sha256"] != _sha(archive_path):
            raise ValueError("This run belongs to a different uploaded archive.")
        source = root / "source_packets"
        manifest = _read(source / "source_manifest.json")
        if _sha(source / "source_manifest.json") != receipt["source_manifest_sha256"]:
            raise ValueError("Uploaded source manifest changed.")
        _verify_files(source, manifest)
        return receipt
    inspection = inspect_archive(archive_path)
    expected = {f"case_{i:02d}" for i in range(1, 21)}
    if {row["case_id"] for row in inspection["cases"]} != expected:
        raise ValueError("This comparison requires exactly the uploaded twenty cases.")
    base = _base(); native = base.modules()["native"]
    store = root / "source_packets"
    for row in inspection["cases"]:
        folder = store / "cases" / row["case_id"]
        packet_path = folder / "input_packet.zip"
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as packet:
            for name, payload in sorted(row["assets"].items()):
                entry = zipfile.ZipInfo(row["case_id"] + "/" + name, date_time=(1980, 1, 1, 0, 0, 0))
                entry.compress_type = zipfile.ZIP_DEFLATED
                packet.writestr(entry, payload)
        _immutable(packet_path, buffer.getvalue())
        # Avoid any unrelated module named art_direction; build_context is CPU.
        search = list(sys.path); prior = sys.modules.pop("art_direction", None)
        try:
            sys.path.insert(0, str(GENERAL))
            native.prepare(packet_path, folder / "prepared")
        finally:
            sys.path[:] = search
            sys.modules.pop("art_direction", None)
            if prior is not None:
                sys.modules["art_direction"] = prior
        prepared = folder / "prepared"
        if _sha(prepared / "inputs/infographic.svg") != row["source_svg_sha256"]:
            raise ValueError("Preparation rewrote canonical SVG bytes.")
        # Only _working_packet's geometry bridge reads this placeholder. Its
        # captured expected groups precede palette styling; no model theme is
        # fabricated. Each provider binds a fresh theme before any artwork.
        geometry_direction = folder / "geometry_only_direction.json"
        _json(geometry_direction, dict(schema="riskscribe.geometry_only_direction.v1",
            palette={}, geometry_preparation_only=True, model_art_direction_generated=False,
            not_an_artwork_brief=True, canonical_authority="current uploaded SVG only", api_calls=0))
        row.pop("assets")
        row.update(prepared_dir=str(prepared), source_svg=str(prepared / "inputs/infographic.svg"),
            input_path=str(packet_path), input_sha256=_sha(packet_path), source_case=str(folder),
            art_direction_path=str(geometry_direction), art_direction_sha256=_sha(geometry_direction),
            fresh_original_preview_path=str(prepared / "blueprint/layout_blueprint.png"),
            fresh_original_preview_sha256=_sha(prepared / "blueprint/layout_blueprint.png"),
            source_geometry_audit_path=str(prepared / "source_geometry_audit.json"),
            source_bytes_rewritten=False, old_artwork_reused=False, deleted_visible_labels_restored=False)
        _json(folder / "source_receipt.json", row)
    files = {p.relative_to(store).as_posix(): _sha(p) for p in sorted(store.rglob("*")) if p.is_file()}
    manifest = dict(schema="riskscribe.frozen_multimodel.uploaded_sources.v1",
        archive_path=str(archive_path), archive_sha256=inspection["archive_sha256"],
        case_count=len(inspection["cases"]), cases=inspection["cases"], files=files,
        canonical_authority="current uploaded SVG metadata and native outlined groups only",
        old_sources_or_artwork_reused=False, model_api_calls=0)
    _json(store / "source_manifest.json", manifest)
    receipt = {k: v for k, v in inspection.items() if k != "cases"}
    receipt.update(schema="riskscribe.frozen_multimodel.archive_import.v1",
        source_run=str(store), source_manifest=str(store / "source_manifest.json"),
        source_manifest_sha256=_sha(store / "source_manifest.json"),
        cases=[{k: v for k, v in row.items() if k not in {"assets"}} for row in inspection["cases"]],
        all_native_geometry_prepared=True, old_sources_or_artwork_reused=False,
        visible_presentation_comes_only_from_new_svg=True, source_bytes_rewritten=False,
        chart_count=sum(row["chart_count"] for row in inspection["cases"]),
        canonical_records=sum(row["canonical_records"] for row in inspection["cases"]))
    _json(receipt_path, receipt)
    return receipt


def uploaded_source_cache(source_run, case_id):
    source = Path(source_run).resolve()
    manifest = _read(source / "source_manifest.json")
    if manifest.get("schema") != "riskscribe.frozen_multimodel.uploaded_sources.v1":
        raise ValueError("Expected a current-upload source store, not historical cached paintings.")
    matching = [row for row in manifest["cases"] if row["case_id"] == case_id]
    if len(matching) != 1:
        raise ValueError("Unknown or duplicate uploaded case.")
    row = matching[0]
    for key, hash_key in (("source_svg", "source_svg_sha256"), ("input_path", "input_sha256"),
                          ("art_direction_path", "art_direction_sha256")):
        path = Path(row[key]).resolve()
        if not path.is_relative_to(source) or _sha(path) != row[hash_key]:
            raise ValueError("Uploaded source binding changed: " + key)
    return {**deepcopy(row), "artworks": [], "baseline_status": "new_uploaded_canonical_packet_prepared",
            "original_generation_only": False, "new_full_page_generations": 0,
            "source_run": str(source), "source_archive_sha256": manifest["archive_sha256"]}


def prepare_case(case_id, outdir, source_run):
    source, outdir = Path(source_run).resolve(), Path(outdir).resolve()
    if not outdir.is_relative_to(source.parent) or outdir.is_relative_to(source):
        raise ValueError("Prepared case output must be separate from this run's immutable source store.")
    base = _base()
    original = inspect.getsource(base.prepare_case)
    anchor = "original = common.source_cache(SOURCE_RUN, case_id)"
    if original.count(anchor) != 1:
        raise ValueError("Frozen CPU preparation hook changed.")
    scope = {**base.__dict__, "SOURCE_RUN": source, "uploaded_source_cache": uploaded_source_cache}
    exec(compile(original.replace(anchor, "original = uploaded_source_cache(SOURCE_RUN, case_id)"),
                 str(HERE / "cpu.py") + "::uploaded_source_only", "exec"), scope)
    info = scope["prepare_case"](case_id, outdir)
    authority = uploaded_source_cache(source, case_id)
    if info["original_source_svg_sha256"] != authority["source_svg_sha256"]:
        raise ValueError("Prepared info does not bind the uploaded SVG.")
    provenance = dict(schema="riskscribe.frozen_multimodel.input_prepare_adapter.v1",
        adapter_path=str(Path(__file__).resolve()), adapter_sha256=_sha(__file__),
        base_cpu_path=str(HERE / "cpu.py"), base_cpu_sha256=BASE_CPU_SHA256,
        scoped_change="Replace historical source-cache lookup with current uploaded canonical store only",
        source_run=str(source), source_archive_sha256=authority["source_archive_sha256"],
        source_svg_sha256=authority["source_svg_sha256"], old_content_reused=False,
        removed_visible_labels_restored=False, geometry_fitting_validation_policy_unchanged=True,
        api_calls=0)
    _json(outdir / "input_preparation_provenance.json", provenance)
    return info


def build_references(root):
    """Publish previews freshly CPU-rendered from the exact uploaded SVGs."""
    root = _root(root); imported = _read(root / "input_archive_receipt.json")
    receipts = []
    for row in imported["cases"]:
        identity = row["case_id"]
        info_path = root / "inputs" / identity / "case_info.json"
        info = _read(info_path)
        if info["original_source_svg_sha256"] != row["source_svg_sha256"] or _sha(info["original_source_svg"]) != row["source_svg_sha256"]:
            raise ValueError("Shared prepared info and uploaded SVG differ.")
        source = Path(row["fresh_original_preview_path"])
        if _sha(source) != row["fresh_original_preview_sha256"]:
            raise ValueError("Freshly rendered native preview changed.")
        with Image.open(source) as image:
            if list(image.size) != row["canvas"]:
                raise ValueError("Fresh native preview dimensions disagree.")
        destination = root / "references" / identity / "original_layout.png"
        _immutable(destination, source.read_bytes())
        receipt = dict(schema="riskscribe.frozen_multimodel.original_reference.v1", case_id=identity,
            original_layout_path=str(destination), original_layout_png_sha256=_sha(destination),
            original_canvas=row["canvas"], canonical_svg_sha256=row["source_svg_sha256"],
            current_original_source_svg=info["original_source_svg"], current_case_info_sha256=_sha(info_path),
            source_archive_sha256=imported["archive_sha256"],
            canonical_source_matches_current_input=True, fresh_render_from_current_svg=True,
            fresh_render_source_png=str(source), source_geometry_audit_path=row["source_geometry_audit_path"],
            reference_only_not_model_input=True, historical_preview_reused=False,
            input_packets_modified=False, model_calls=0)
        _json(destination.parent / "reference_receipt.json", receipt)
        receipts.append(receipt)
    manifest = dict(schema="riskscribe.frozen_multimodel.original_references.v1",
        case_count=len(receipts), cases=receipts, model_calls=0,
        source_archive_sha256=imported["archive_sha256"],
        fresh_render_from_current_svg=True, historical_preview_reused=False,
        canonical_authority="current upload only", reference_only_not_model_input=True)
    _json(root / "references" / "manifest.json", manifest)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("inspect", "import", "prepare", "references"))
    parser.add_argument("--archive"); parser.add_argument("--output")
    parser.add_argument("--case-id"); parser.add_argument("--outdir"); parser.add_argument("--source-run")
    args = parser.parse_args()
    if args.command == "inspect":
        value = inspect_archive(args.archive)
        for row in value["cases"]:
            row.pop("assets")
    elif args.command == "import":
        value = import_archive(args.archive, args.output)
    elif args.command == "references":
        value = build_references(args.output)
    else:
        value = prepare_case(args.case_id, args.outdir, args.source_run)
    print(json.dumps(value, ensure_ascii=False, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
