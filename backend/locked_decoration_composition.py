"""Apply the evaluated native compositor within the arXiv geometry lock."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory


def _scene(node, *, ignore_paint=False):
    attributes = dict(node.attrib)
    if ignore_paint:
        for pigment in ("fill", "stroke", "stop-color"):
            attributes.pop(pigment, None)
        if "style" in attributes:
            declarations = [entry.strip() for entry in attributes["style"].split(";") if entry.strip()]
            retained = [entry for entry in declarations
                        if entry.split(":", 1)[0].strip() not in {"fill", "stroke", "stop-color"}]
            if retained:
                attributes["style"] = ";".join(retained)
            else:
                attributes.pop("style")
    return (
        node.tag, attributes, node.text,
        tuple(_scene(child, ignore_paint=ignore_paint) for child in node),
    )


def _is_arxiv_panel(rect, box, engine):
    """Identify the renderer's explicit backdrop rectangle by its full signature."""
    if engine.tag(rect) != "rect" or set(rect.attrib) != {"width", "height", "rx", "fill", "stroke"}:
        return False
    return (
        rect.get("fill") == "#ffffff"
        and rect.get("stroke") == "#dbe5df"
        and rect.get("rx") == "12"
        and float(rect.get("width")) == float(box[2])
        and float(rect.get("height")) == float(box[3])
    )


def _verify_locked_scene(native, source_svg, final_svg, plan):
    """Verify the exported scene against the original XML geometry and data."""
    engine = native.e
    source = engine.SafeET.fromstring(source_svg.read_bytes())
    decorated = engine.SafeET.fromstring(final_svg.read_bytes())
    canvas_keys = ("width", "height", "viewBox")
    if any(source.get(key) != decorated.get(key) for key in canvas_keys):
        raise ValueError("Decoration changed the verified canvas.")
    for tag in ("metadata", "defs"):
        if [_scene(node) for node in source if engine.tag(node) == tag] != [
            _scene(node) for node in decorated if engine.tag(node) == tag
        ]:
            raise ValueError(f"Decoration changed original SVG {tag}.")

    source_groups = native.frozen.local_groups(source)
    decorated_groups = native.frozen.local_groups(decorated)
    boxes = {item["component_id"]: item["source_box"] for item in plan["components"]}
    if set(source_groups) != set(decorated_groups) or set(source_groups) != set(boxes):
        raise ValueError("Decoration changed the set of verified foreground components.")
    owner = next((node for node in decorated if node.get("id") == "native-verified-content"), None)
    if owner is None or dict(owner.attrib) != {"id": "native-verified-content"} or len(owner) != len(boxes):
        raise ValueError("The decorated foreground is missing its native layer.")
    for wrapper in owner:
        identity = wrapper.get("data-component")
        if (identity not in source_groups or wrapper.get("data-binding-id") != identity
                or wrapper.get("transform") != "translate(0 0)"
                or wrapper.get("style") not in {"mix-blend-mode:multiply", "mix-blend-mode:normal"}
                or set(wrapper.attrib) != {"data-component", "data-binding-id", "transform", "style"}
                or len(wrapper) != 1 or wrapper[0] is not decorated_groups[identity]):
            raise ValueError("A decorated foreground component was moved, scaled or replaced.")

    # The browser exporter expands local glyph references to equivalent paths.
    # Normalize that representation before comparing all drawing instructions.
    expanded_source = deepcopy(source)
    native.frozen._expand_glyph_uses(expanded_source)
    removed_panels = []
    for identity, before in native.frozen.local_groups(expanded_source).items():
        after = _scene(decorated_groups[identity], ignore_paint=True)
        if _scene(before, ignore_paint=True) == after:
            continue
        if len(before) and _is_arxiv_panel(before[0], boxes[identity], engine):
            before.remove(before[0])
            if _scene(before, ignore_paint=True) == after:
                removed_panels.append(identity)
                continue
        raise ValueError(f"Decoration changed verified drawing instructions in {identity!r}.")
    return dict(passed=True, component_count=len(boxes), metadata_preserved=True,
                canvas_preserved=True, foreground_transforms_preserved=True,
                glyph_geometry_preserved=True, chart_geometry_preserved=True,
                removed_decorative_panels=removed_panels)


def _relocate_paths(value, old, new):
    if isinstance(value, str):
        if value == str(old):
            return str(new)
        prefix = str(old) + old.anchor[-1]
        if value.startswith(prefix):
            return str(new / value[len(prefix):])
        return value
    if isinstance(value, list):
        return [_relocate_paths(item, old, new) for item in value]
    if isinstance(value, dict):
        return {_relocate_paths(key, old, new): _relocate_paths(item, old, new)
                for key, item in value.items()}
    return value


def _publish_composition(staging, output, result, check_unchanged):
    """Publish full evidence only after validation and rebind local paths."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".locked-composition-", dir=output.parent) as temporary:
        candidate = Path(temporary) / "validated"
        shutil.copytree(staging, candidate)
        for path in candidate.rglob("*.json"):
            original = json.loads(path.read_text(encoding="utf-8-sig"))
            relocated = _relocate_paths(original, staging, output)
            if relocated != original:
                path.write_text(json.dumps(relocated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if check_unchanged is not None:
            check_unchanged()
        candidate.rename(output)
    return _relocate_paths(result, staging, output)


def compose_locked(r, source_svg: Path, cache: dict, artwork_path: Path,
                   direction: dict, output: Path, *, check_unchanged=None) -> dict:
    """Export a separate original-canvas composition with certified geometry."""
    from PIL import Image

    source_svg, output = Path(source_svg).resolve(), Path(output).resolve()
    source_hash = hashlib.sha256(source_svg.read_bytes()).hexdigest()
    if (output.exists() or source_svg.is_relative_to(output) or cache["source_svg_sha256"] != source_hash
            or hashlib.sha256(Path(cache["source_svg"]).read_bytes()).hexdigest() != source_hash):
        raise ValueError("Composition requires a new output and an exact prepared copy of the verified SVG.")
    modules = r.modules()
    plan = modules["route"].inplace_plan(cache)
    for row in plan["components"]:
        if row["scale"] != 1 or row["translation"] != [0, 0]:
            raise ValueError("The locked foreground plan must keep every component in its original position.")
    canvas = (plan["width"], plan["height"])
    with Image.open(artwork_path) as artwork:
        if artwork.size != canvas or artwork.convert("RGBA").getchannel("A").getextrema() != (255, 255):
            raise ValueError("Artwork must be opaque and match the verified canvas.")

    native = modules["native"]
    # The browser renderer accepts output paths only inside the decorator tree.
    staging_parent = Path(r.HERE).resolve().parents[2] / "outputs"
    staging_parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".locked-arxiv-", dir=staging_parent) as temporary:
        staging = Path(temporary).resolve()
        result = native.compose(cache, plan, artwork_path, staging, direction)
        if result["diagnostics"]["canonical"].get("passed") is not True:
            raise ValueError("The native content preservation audit failed.")
        if result["diagnostics"]["chromium"].get("passed") is not True:
            raise RuntimeError("Chromium could not verify the decorated SVG geometry. Check the local browser setup.")
        result["geometry_lock"] = _verify_locked_scene(native, source_svg, Path(result["final_svg_path"]), plan)
        with Image.open(result["final_png_path"]) as rendered:
            if rendered.size != canvas:
                raise ValueError("The decorated PNG changed the verified canvas.")
        if hashlib.sha256(source_svg.read_bytes()).hexdigest() != source_hash:
            raise ValueError("The original verified SVG changed during decoration.")
        result["original_svg_unchanged"] = True
        return _publish_composition(staging, output, result, check_unchanged)
