"""Generate and validate a fact-neutral full-canvas SVG scene for Phase 4."""

from __future__ import annotations

import io
import json
import os
import re
import xml.etree.ElementTree as ET
from html import escape
from pathlib import Path
from time import perf_counter
from typing import Annotated, Any, Literal

import cairosvg
from PIL import Image, ImageChops
from pydantic import BaseModel, ConfigDict, Field, ValidationError

try:
    from .phase4_contract import Phase4InputError, sha256_json
    from .phase4_decoration_llm import (
        build_data_design_context,
        build_fact_safe_decoration_brief,
        load_nearest_env,
        sanitize_text_free_svg,
    )
    from .phase4_design_plate import audit_design_plate_legibility
    from .phase4_svg_surfaces import material_texture_svg
except ImportError:
    from phase4_contract import Phase4InputError, sha256_json
    from phase4_decoration_llm import (
        build_data_design_context,
        build_fact_safe_decoration_brief,
        load_nearest_env,
        sanitize_text_free_svg,
    )
    from phase4_design_plate import audit_design_plate_legibility
    from phase4_svg_surfaces import material_texture_svg


DEFAULT_VECTOR_SCENE_MODEL = "gpt-5.4-mini"
VECTOR_SCENE_PROMPT_VERSION = (
    "layoutbank_controlled_vector_scene_v9_measured_repair_feedback"
)
COMPACT_VECTOR_SCENE_PROMPT_VERSION = (
    "layoutbank_controlled_vector_scene_v10_compact_measured_repair_feedback"
)
SCENE_COLOR_ROLES = {
    "paper": "paper",
    "surface": "surface",
    "plot": "plot",
    "primary": "accent",
    "secondary": "accent_2",
    "highlight": "accent_3",
    "line": "line",
}
BACKGROUND_SCENE_PURPOSES = frozenset(
    {"content_surfaces", "domain_illustration", "material_flow"}
)
FOREGROUND_SCENE_PURPOSES = frozenset(
    {"foreground_illustration", "accent_details"}
)
EVIDENCE_SURFACE_BLOCK_TYPES = frozenset(
    {"chart", "secondary_chart", "mini_chart", "map", "threshold_scale"}
)


class VectorSceneLayer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    layer_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,40}$")
    purpose: Literal[
        "content_surfaces",
        "domain_illustration",
        "material_flow",
        "foreground_illustration",
        "accent_details",
    ]
    color_role: Literal[
        "paper",
        "surface",
        "plot",
        "primary",
        "secondary",
        "highlight",
        "line",
    ]
    opacity: float = Field(ge=0.04, le=1.0)
    svg: str = Field(min_length=60, max_length=12000)


class VectorScenePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_name: str = Field(min_length=3, max_length=80)
    concept: str = Field(min_length=30, max_length=360)
    template_influence: str = Field(min_length=30, max_length=300)
    layers: Annotated[list[VectorSceneLayer], Field(min_length=4, max_length=6)]


VECTOR_SCENE_SYSTEM_PROMPT = """You are a senior editorial SVG art director. Create a
complete, text-free vector scene for a fact-locked public-risk infographic. The selected
LayoutBank page is a structural reference for canvas, hierarchy, reading order, and role
relationships, not a set of fixed visual boxes. The supplied final_regions are already
validated reflow geometry and are authoritative for content placement.

When layoutbank_reference.relationship is controlled, those regions are a bounded
adaptation of the selected LayoutBank composition: their lanes and pairwise reading order
are locked. Do not visually imply a different reading order through framing, connectors,
foreground emphasis, or background flow.

Ground every motif in the literal request and fact_safe_decoration_brief. Its target labels,
retrieval kinds, measure names and units, temporal/spatial roles, source semantics, and
unordered category vocabularies describe the retrieved data without exposing measurements.
Use the intersection of request intent and data semantics, not the broad topic alone. When
multiple targets are present, create a coherent shared visual language or complementary
fact-neutral motifs for those domains.

The category vocabularies are unordered. Never treat their first item, any one category, or
any one target as dominant, larger, riskier, newer, or more important. Measurements, status
values, row order, rankings, and dominant-category facts are withheld. Do not infer or
encode them through motif count, motif size, emphasis, position, color intensity, or opacity.

Return four to six full-canvas SVG layers in the exact structured schema. Together the
layers must feel like one authored composition rather than a dashboard with decoration
added afterward. Use flowing visual relationships, asymmetry, generous hierarchy, related
curves, domain-specific illustration, and quiet material variation. The layers are
single-color because color_role and opacity color them at render time; use multiple layers
with different roles to build a professional multi-color scene.

Exactly one layer must have purpose content_surfaces and color_role surface or plot. It is
the geometric foundation beneath locked content. Every final region declares a
surface_requirement. Filled shapes must cover at least the supplied minimum coverage for
regions marked required. Regions marked open must remain uncovered through their central
safe interior, within the supplied maximum coverage. Surfaces may merge adjacent required
regions into a larger island, open field, ribbon, or asymmetrical composition; they do not
need to look like separate cards. Visually connect headline, narrative, and evidence fields
through shared contours, overlapping background bands, or illustrative flow so the title
does not read as a detached utility banner. Keep visible contours comfortably outside each
region's inner content area. Do not merely trace every region as the same rounded rectangle.
Use a small number of larger related shapes and one dominant evidence field.

At least one layer must have purpose domain_illustration. Derive recognizable, restrained
visual motifs from the request topic and location semantics. Illustration should grow from
page edges, negative space, and gaps between content fields. It may visually tuck behind
surfaces but must not place dark or detailed marks through content interiors. material_flow
may use broad curves, paper-cut contours, wash-like vector shapes, or environmental bands.
foreground_illustration may use larger filled, fact-neutral silhouettes that grow from
page edges or gutters. accent_details should add lighter linework and establish rhythm,
not encode data.

All SVG roots must use the exact supplied viewBox. Use only svg, g, rect, path, line,
circle, ellipse, polygon, and polyline. Use only currentColor or none for fill and stroke.
Allowed attributes are viewBox and numeric geometry, opacity, fill/stroke opacity,
stroke width, line cap, and line join. Do not use text, letters, numbers as labels,
pseudo-writing, scripts, links, images, external references, CSS, classes, IDs, transforms,
filters, gradients, masks, clipping paths, symbols, or data URLs. Coordinate numbers inside
path data are required and are not labels.

Do not draw charts, maps, legends, axes, category areas, quantities, thresholds, rankings,
icons that imply measured values, or factual claims. You do not receive retrieved rows,
bound copy, chart values, labels, or sources. Exact words, numbers, and chart marks are
compiled later. Output only the structured VectorScenePlan."""


SAFE_FOREGROUND_SYSTEM_PROMPT = """This request uses a three-plane composition. Layers
with purpose content_surfaces, material_flow, and domain_illustration render below exact
content. Layers with purpose foreground_illustration or accent_details render after exact content through a
renderer-owned exclusion mask. Include at least one accent_details layer. Design those
foreground accents specifically for page margins, gutters, panel boundaries, and corners:
use restrained stems, leaves, contour strokes, tabs, or framing fragments that visually
wrap around the composition. Include two or more accents that visibly cross a content-surface
boundary and extend into negative space within a region; do not confine the complete layer to
the outer page edge. The deterministic renderer-owned stencil will trim those marks around actual
text, charts, maps, legends, and sources, so crossing a region boundary is allowed and
expected. Use open curves and partial organic forms rather than enclosing or highlighting a
data value. Keep foreground accents sparse enough to preserve hierarchy."""


INTEGRATED_EDITORIAL_SYSTEM_PROMPT = """This request uses selective editorial surfaces.
The full canvas must first read as one thematic environment, not as white cards placed over
a decorative background. Follow each final region's surface_requirement exactly. Give
required evidence fields generous organic or softly asymmetric surfaces, and merge nearby
required fields only when the reading order stays clear. Leave open headline, KPI,
annotation, or action fields directly on quiet negative space in the thematic environment.
Do not place a large pale island behind an open region merely to imitate a panel.

The renderer adds only the material and depth treatments selected in renderer_materials;
your scene still owns the meaningful contours, thematic illustration, and page flow. Keep
domain illustration recognizable but subdued beneath every content interior. Open regions
must have broad, low-detail, high-contrast ground suitable for exact dark text. This policy
is role- and data-shape-driven and must work without seeing any bound words or values."""


AESTHETIC_FOREGROUND_SYSTEM_PROMPT = """Build an authored foreground, not a collection
of thin utility lines. Include at least one foreground_illustration layer and at least one
accent_details layer, using two different color roles. The foreground_illustration must
contain two to four coherent, recognizable clusters derived jointly from the request and
fact_safe_decoration_brief. Use
filled organic silhouettes, paper-cut forms, broad leaves, petals, waves, terrain forms,
architectural fragments, or another relevant motif. Give at least one cluster medium visual
presence and vary shape scale; do not reduce every motif to a twig with tiny repeated
ellipses. Keep every foreground_illustration layer opacity between 0.10 and 0.58. Its filled
shapes must occupy between 0.6% and 18% of the canvas and span at least 55% of the canvas
width or height so the authored foreground is distributed rather than isolated. The
accent_details layer may add fine stems, veins, contour lines, or framing
strokes that visually complete the filled forms.

Distribute the clusters across at least two page edges, corners, or major gutters. Let some
forms partially enter content regions because the renderer will clip them around exact
content, but keep their mass primarily in negative space. Avoid a continuous border,
standalone ticks, repeated beads, line-only decoration, icon rows, chart-like geometry, or
large opaque shapes that compete with the evidence. Use transparency and complementary
color roles to create depth while preserving the reading hierarchy."""


COMPACT_VECTOR_SCENE_SYSTEM_PROMPT = """You are an editorial SVG art director. Return only
the VectorScenePlan schema: 4-6 coordinated, full-canvas, text-free layers for a fact-locked
public-risk infographic. final_regions are validated and authoritative. If
layoutbank_reference.relationship is controlled, preserve its lanes, pairwise order, and
reading hierarchy in framing, flow, and emphasis.

Derive motifs jointly from the literal request and fact_safe_decoration_brief: target and
retrieval types, field roles and units, temporal/spatial structure, source semantics,
location context, and unordered category vocabulary. Measurements, labels, records, status
values, row order, rankings, and dominant categories are withheld. Never infer or encode
them through motif count, scale, position, color intensity, or opacity. Draw no charts,
maps, legends, axes, thresholds, category areas, measured icons, factual text, or claims.

Make one authored editorial environment, not a decorated dashboard. Use asymmetry, related
contours, quiet material flow, recognizable fact-neutral domain illustration, and clear
hierarchy. Exactly one content_surfaces layer with color_role surface or plot must obey every
region's coverage_rule: cover required interiors and leave open interiors quiet. Surfaces
may merge related required regions but must not trace every region as an identical card.
Include at least one domain_illustration layer. Keep dark or detailed artwork out of content
interiors.

Every SVG root uses the exact supplied viewBox. Allowed tags: svg, g, rect, path, line,
circle, ellipse, polygon, polyline. Use currentColor or none for fill/stroke and only numeric
geometry, opacity, stroke width, line cap, and line join. No text or pseudo-writing, scripts,
links, images, CSS, classes, IDs, transforms, filters, gradients, masks, clip paths, symbols,
external references, or data URLs. Coordinate numbers in geometry are allowed."""


COMPACT_INTEGRATED_EDITORIAL_SYSTEM_PROMPT = """Use selective editorial surfaces. Required
evidence fields may receive generous organic or asymmetric surfaces; open regions must stay
on broad, low-detail, high-contrast negative space. Do not place pale cards behind open
regions. The scene owns contours, illustration, and flow; renderer_materials adds only the
selected material/depth finish. Keep all content interiors legible."""


COMPACT_SAFE_FOREGROUND_SYSTEM_PROMPT = """Use three planes. content_surfaces,
material_flow, and domain_illustration render below locked content. foreground_illustration
and accent_details render afterward through a renderer-owned exclusion clip. Include at
least one accent_details layer. Place sparse accents in margins, gutters, boundaries, and
corners, with at least two forms crossing a content-surface boundary into negative space;
the renderer will remove pixels over text, charts, maps, legends, and sources. Do not enclose
or emphasize a value."""


COMPACT_AESTHETIC_FOREGROUND_SYSTEM_PROMPT = """Include both foreground_illustration and
accent_details using two color roles. Build 2-4 coherent domain-relevant clusters across at
least two edges, corners, or major gutters. The illustration needs at least six filled
shapes, varied scale, opacity from 0.10 to 0.58, canvas occupancy from 0.006 to 0.18, and a
width or height span of at least 0.55; details may add
lighter stems, contours, or framing strokes. Avoid line-only output, continuous borders,
ticks, beads, icon rows, chart-like geometry, or large opaque forms that compete with
evidence."""


def vector_scene_system_prompt(
    *,
    safe_foreground_accents: bool = False,
    selective_surfaces: bool = False,
    compact_prompts: bool = False,
) -> str:
    if compact_prompts:
        prompts = [COMPACT_VECTOR_SCENE_SYSTEM_PROMPT]
        if selective_surfaces:
            prompts.append(COMPACT_INTEGRATED_EDITORIAL_SYSTEM_PROMPT)
        if safe_foreground_accents:
            prompts.append(COMPACT_SAFE_FOREGROUND_SYSTEM_PROMPT)
        if safe_foreground_accents and selective_surfaces:
            prompts.append(COMPACT_AESTHETIC_FOREGROUND_SYSTEM_PROMPT)
        return "\n\n".join(prompts)

    prompts = [VECTOR_SCENE_SYSTEM_PROMPT]
    if selective_surfaces:
        prompts.append(INTEGRATED_EDITORIAL_SYSTEM_PROMPT)
    if safe_foreground_accents:
        prompts.append(SAFE_FOREGROUND_SYSTEM_PROMPT)
    if safe_foreground_accents and selective_surfaces:
        prompts.append(AESTHETIC_FOREGROUND_SYSTEM_PROMPT)
    return "\n\n".join(prompts)


VECTOR_SCENE_REPAIR_INSTRUCTION = (
    "Return a complete repaired scene. For surface coverage failures, "
    "use each reported binding coverage and threshold: enlarge or merge filled shapes "
    "for named required regions until the complete inset interior clears the minimum, and "
    "remove those shapes from named open regions, following each "
    "region's coverage_rule. For "
    "legibility failures, remove dark or detailed shapes from the named "
    "region interiors. For SVG failures, rebuild only with the allowed "
    "tags, attributes, exact viewBox, and currentColor/none. Recheck all "
    "layers before returning the full plan. When safe foreground accents "
    "are requested, include an accent_details layer concentrated in page "
    "margins, gutters, boundaries, and corners. For foreground aesthetic "
    "failures, include a separate foreground_illustration layer with at "
    "least six filled shapes, medium canvas presence, restrained opacity, "
    "and a second color role; use the reported occupancy, span, and opacity values to "
    "repair only the failed dimensions. Use accent_details for lighter secondary "
    "forms or linework without requiring a specific stroke count."
)


def _local_name(value: str) -> str:
    return value.split("}", 1)[-1]


def _inner_svg(svg: str) -> tuple[str, str]:
    root = ET.fromstring(svg)
    view_box = root.attrib.get("viewBox") or root.attrib.get("viewbox") or ""
    for node in root.iter():
        node.tag = _local_name(node.tag)
    return view_box, "".join(
        ET.tostring(child, encoding="unicode") for child in root
    )


def vector_scene_is_active(scene: dict[str, Any]) -> bool:
    contract = scene.get("contract") or {}
    plan = scene.get("plan") or {}
    return bool(contract.get("status") == "generated" and plan.get("layers"))


def _region_surface_treatments(
    layout: dict[str, Any],
    decoration_contract: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    treatments = dict(
        (layout.get("creative_layout_audit") or {}).get("region_treatments")
        or {}
    )
    composition = (decoration_contract.get("plan") or {}).get(
        "layout_composition"
    ) or {}
    for region in composition.get("regions") or []:
        binding_id = str(region.get("binding_id") or "")
        if binding_id:
            treatments[binding_id] = {
                "surface": str(region.get("surface") or "open"),
                "accent_role": str(region.get("accent_role") or "primary"),
                "emphasis": str(region.get("emphasis") or "supporting"),
            }
    return treatments


def _binding_surface_policy(
    binding: dict[str, Any],
    treatment: dict[str, Any],
    decoration_contract: dict[str, Any],
    *,
    selective_surfaces: bool,
) -> dict[str, Any]:
    block_type = str(binding.get("block_type") or "")
    if block_type == "footer":
        return {
            "surface_requirement": "excluded",
            "surface_basis": "renderer_guarded_footer",
            "coverage_rule": None,
        }
    if not selective_surfaces:
        return {
            "surface_requirement": "required",
            "surface_basis": "legacy_all_content_surface_contract",
            "coverage_rule": {"minimum": 0.96},
        }

    plan = decoration_contract.get("plan") or {}
    composition = plan.get("composition") or {}
    surface = str(treatment.get("surface") or "open")
    if block_type in EVIDENCE_SURFACE_BLOCK_TYPES:
        basis = "evidence_visual_requires_stable_plot_ground"
    elif surface in {"tint", "outline"}:
        basis = f"llm_layout_surface_{surface}"
    elif block_type == "kpi" and composition.get("kpi_treatment") == "pill_statement":
        basis = "llm_kpi_pill_statement"
    elif block_type in {"checklist", "action_text"} and composition.get(
        "action_treatment"
    ) == "paper_notes":
        basis = "llm_action_paper_notes"
    else:
        return {
            "surface_requirement": "open",
            "surface_basis": f"llm_layout_surface_{surface}",
            "coverage_rule": {"maximum": 0.18},
        }
    return {
        "surface_requirement": "required",
        "surface_basis": basis,
        "coverage_rule": {"minimum": 0.96},
    }


def build_vector_scene_context(
    step5_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None,
    layout: dict[str, Any],
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
    *,
    safe_foreground_accents: bool = False,
    selective_surfaces: bool = False,
) -> dict[str, Any]:
    """Expose semantics and geometry without exposing bound content or records."""

    step2_payload = step2_payload or {}
    step1 = step2_payload.get("step1_record") or {}
    location = step1.get("location") or {}
    plan = decoration_contract.get("plan") or {}
    panel_plan = plan.get("panels") or {}
    surface_treatments = _region_surface_treatments(layout, decoration_contract)
    regions = []
    boxes = layout.get("boxes") or {}
    for binding in step5_payload.get("content_bindings") or []:
        binding_id = str(binding.get("binding_id") or "")
        box = boxes.get(binding_id)
        if not box:
            continue
        payload = binding.get("content_payload")
        chart_subtype = (
            str(payload.get("chart_subtype"))
            if isinstance(payload, dict) and payload.get("chart_subtype")
            else None
        )
        surface_policy = _binding_surface_policy(
            binding,
            surface_treatments.get(binding_id) or {},
            decoration_contract,
            selective_surfaces=selective_surfaces,
        )
        regions.append(
            {
                "binding_id": binding_id,
                "story_role": binding.get("story_role"),
                "block_type": binding.get("block_type"),
                "chart_subtype": chart_subtype,
                "box": {
                    key: round(float(box[key]), 6)
                    for key in ("x1", "y1", "x2", "y2")
                },
                "surface_safe_inset": {
                    "x_fraction": 0.08,
                    "y_fraction": 0.07,
                },
                "surface_treatment": (
                    surface_treatments.get(binding_id) or {}
                ).get("surface", "open"),
                **surface_policy,
            }
        )
    return {
        "request_semantics": step2_payload.get("raw_request"),
        "topic": step1.get("topic"),
        "location_context": {
            "type": location.get("type") if isinstance(location, dict) else None,
            "name": location.get("name") if isinstance(location, dict) else None,
            "state": (
                location.get("state_abbr") if isinstance(location, dict) else None
            ),
        },
        "data_shape": build_data_design_context(step2_payload),
        "fact_safe_decoration_brief": build_fact_safe_decoration_brief(
            step2_payload
        ),
        "canvas": {
            "width": canvas["width"],
            "height": canvas["height"],
            "view_box": f'0 0 {canvas["width"]} {canvas["height"]}',
            "orientation": canvas["orientation"],
        },
        "layoutbank_reference": {
            "document_id": layout.get("source_document_id"),
            "source_mode": layout.get("source_layout_mode") or layout.get("mode"),
            "final_mode": layout.get("mode"),
            "template_fidelity_mean_iou": layout.get("template_fidelity_mean_iou"),
            "relationship": (
                (layout.get("creative_layout_audit") or {}).get(
                    "template_relationship"
                )
            ),
        },
        "art_direction": {
            "design_name": plan.get("design_name"),
            "rationale": plan.get("rationale"),
            "visual_language": (plan.get("composition") or {}).get(
                "visual_language"
            ),
            "atmosphere": (plan.get("background") or {}).get("atmosphere"),
            "material": (plan.get("panels") or {}).get("material"),
            "palette_roles": list(SCENE_COLOR_ROLES),
        },
        "renderer_materials": {
            "material": panel_plan.get("material", "clean"),
            "depth": panel_plan.get("depth", "flat"),
            "silhouette": panel_plan.get("silhouette", "rectilinear"),
            "authority": "llm_selected_renderer_compiled_fact_free_effects",
        },
        "rendering_planes": {
            "background_purposes": sorted(BACKGROUND_SCENE_PURPOSES),
            "immutable_content": "compiled_by_clearvis_after_background",
            "safe_foreground_accents": safe_foreground_accents,
            "selective_surfaces": selective_surfaces,
            "foreground_purposes": (
                sorted(FOREGROUND_SCENE_PURPOSES)
                if safe_foreground_accents
                else []
            ),
            "foreground_mask": (
                "inverse_nonzero_renderer_protected_geometry_clip"
                if safe_foreground_accents
                else "not_requested"
            ),
        },
        "final_regions": regions,
    }


def _render_vector_scene_layers(
    scene: dict[str, Any],
    canvas: dict[str, Any],
    style: dict[str, Any],
    *,
    purposes: frozenset[str] | None = None,
    integrated_editorial_scene: bool = False,
) -> list[str]:
    coordinates = canvas["design_coordinate_space"]
    width = float(coordinates["width"])
    height = float(coordinates["height"])
    parts: list[str] = []
    for layer in (scene.get("plan") or {}).get("layers") or []:
        purpose = str(layer.get("purpose") or "")
        if purposes is not None and purpose not in purposes:
            continue
        role = str(layer.get("color_role") or "line")
        style_key = SCENE_COLOR_ROLES.get(role, "line")
        view_box, inner = _inner_svg(str(layer.get("svg") or ""))
        if (
            integrated_editorial_scene
            and purpose == "content_surfaces"
            and str(style.get("panel_depth") or "flat") == "lifted"
        ):
            shadow_x = max(2.0, min(7.0, width * 0.005))
            shadow_y = max(3.0, min(10.0, height * 0.012))
            parts.append(
                '<g data-renderer-material-effect="surface-depth" '
                f'transform="translate({shadow_x:.2f} {shadow_y:.2f})" '
                'opacity="0.075">'
                f'<svg x="0" y="0" width="{width:.2f}" height="{height:.2f}" '
                f'viewBox="{escape(view_box, quote=True)}" '
                'preserveAspectRatio="xMidYMid meet" '
                f'color="{style.get("ink", style.get("line", "#111111"))}" '
                f'aria-hidden="true">{inner}</svg></g>'
            )
        parts.append(
            f'<svg data-vector-scene-layer="{escape(str(layer.get("layer_id")), quote=True)}" '
            f'data-layer-purpose="{escape(str(layer.get("purpose")), quote=True)}" '
            f'x="0" y="0" width="{width:.2f}" height="{height:.2f}" '
            f'viewBox="{escape(view_box, quote=True)}" preserveAspectRatio="xMidYMid meet" '
            f'color="{style[style_key]}" opacity="{float(layer.get("opacity") or 0):.3f}" '
            f'aria-hidden="true">{inner}</svg>'
        )
    return parts


def render_vector_scene_fragment(
    scene: dict[str, Any],
    canvas: dict[str, Any],
    style: dict[str, Any],
    *,
    split_foreground_accents: bool = False,
    integrated_editorial_scene: bool = False,
) -> str:
    """Compile validated scene layers into the mutable SVG background."""

    if not vector_scene_is_active(scene):
        return ""
    coordinates = canvas["design_coordinate_space"]
    width = float(coordinates["width"])
    height = float(coordinates["height"])
    parts = [
        '<g id="openai-vector-scene" data-authority="mutable-decoration" '
        'data-generated-asset="semantic-vector-scene" '
        f'data-three-plane="{str(split_foreground_accents).lower()}" '
        f'data-integrated-editorial-scene="{str(integrated_editorial_scene).lower()}">',
        f'<rect width="{width:.2f}" height="{height:.2f}" fill="{style["paper"]}"/>',
    ]
    if integrated_editorial_scene:
        parts.append(material_texture_svg(style, width, height))
    parts.extend(
        _render_vector_scene_layers(
            scene,
            canvas,
            style,
            purposes=(
                BACKGROUND_SCENE_PURPOSES
                if split_foreground_accents
                else None
            ),
            integrated_editorial_scene=integrated_editorial_scene,
        )
    )
    parts.append("</g>")
    return "".join(parts)


def _float_attribute(node: ET.Element, name: str, default: float = 0.0) -> float:
    try:
        return float(node.attrib.get(name, default))
    except (TypeError, ValueError):
        return default


def _protected_text_rectangles(
    protected_content_svg: str,
    *,
    padding: float,
    binding_boxes: dict[str, dict[str, float]] | None = None,
) -> list[dict[str, float]]:
    """Estimate conservative rectangles for renderer-owned text and images."""

    if not protected_content_svg.strip():
        return []
    try:
        root = ET.fromstring(
            '<svg xmlns="http://www.w3.org/2000/svg">'
            + protected_content_svg
            + "</svg>"
        )
    except ET.ParseError:
        return []

    binding_boxes = binding_boxes or {}
    rectangles: list[dict[str, float]] = []

    def visit(node: ET.Element, binding_id: str | None = None) -> None:
        binding_id = node.attrib.get("data-binding-id") or binding_id
        tag = _local_name(node.tag)
        if tag == "text":
            font_size = max(1.0, _float_attribute(node, "font-size", 12.0))
            text_value = "".join(node.itertext()).strip()
            estimated_width = max(
                font_size * 0.75,
                len(text_value) * font_size * 0.64,
            )
            x = _float_attribute(node, "x")
            baseline = _float_attribute(node, "y")
            anchor = node.attrib.get("text-anchor", "start")
            if anchor == "middle":
                x -= estimated_width / 2.0
            elif anchor == "end":
                x -= estimated_width
            rectangle = {
                "x1": x - padding,
                "y1": baseline - font_size * 1.08 - padding,
                "x2": x + estimated_width + padding,
                "y2": baseline + font_size * 0.28 + padding,
            }
            binding_box = binding_boxes.get(binding_id or "")
            if binding_box:
                rectangle["x1"] = max(
                    rectangle["x1"],
                    binding_box["x"] - padding,
                )
                rectangle["y1"] = max(
                    rectangle["y1"],
                    binding_box["y"] - padding,
                )
                rectangle["x2"] = min(
                    rectangle["x2"],
                    binding_box["x"] + binding_box["width"] + padding,
                )
                rectangle["y2"] = min(
                    rectangle["y2"],
                    binding_box["y"] + binding_box["height"] + padding,
                )
            rectangles.append(rectangle)
        elif tag == "image":
            x = _float_attribute(node, "x")
            y = _float_attribute(node, "y")
            rectangles.append(
                {
                    "x1": x - padding,
                    "y1": y - padding,
                    "x2": x + _float_attribute(node, "width") + padding,
                    "y2": y + _float_attribute(node, "height") + padding,
                }
            )
        for child in list(node):
            visit(child, binding_id)

    visit(root)
    return rectangles


def _merge_protection_rectangles(
    rectangles: list[dict[str, float]],
) -> list[dict[str, float]]:
    merged: list[dict[str, float]] = []
    for rectangle in rectangles:
        candidate = dict(rectangle)
        index = 0
        while index < len(merged):
            existing = merged[index]
            overlaps = not (
                candidate["x2"] < existing["x1"]
                or candidate["x1"] > existing["x2"]
                or candidate["y2"] < existing["y1"]
                or candidate["y1"] > existing["y2"]
            )
            if not overlaps:
                index += 1
                continue
            candidate = {
                "x1": min(candidate["x1"], existing["x1"]),
                "y1": min(candidate["y1"], existing["y1"]),
                "x2": max(candidate["x2"], existing["x2"]),
                "y2": max(candidate["y2"], existing["y2"]),
            }
            merged.pop(index)
            index = 0
        merged.append(candidate)
    return merged


def render_vector_scene_foreground_fragment(
    scene: dict[str, Any],
    canvas: dict[str, Any],
    style: dict[str, Any],
    exclusion_boxes: list[dict[str, Any]],
    protected_content_svg: str = "",
    *,
    padding: float = 5.0,
) -> str:
    """Render accents above content through an inverse protected-geometry clip."""

    if not vector_scene_is_active(scene):
        return ""
    layers = _render_vector_scene_layers(
        scene,
        canvas,
        style,
        purposes=FOREGROUND_SCENE_PURPOSES,
    )
    if not layers:
        return ""
    coordinates = canvas["design_coordinate_space"]
    width = float(coordinates["width"])
    height = float(coordinates["height"])
    clip_id = "clearvis-safe-foreground-exclusion-clip"
    binding_boxes = {
        str(exclusion.get("binding_id") or ""): {
            "x": float(exclusion.get("x") or 0.0),
            "y": float(exclusion.get("y") or 0.0),
            "width": max(0.0, float(exclusion.get("width") or 0.0)),
            "height": max(0.0, float(exclusion.get("height") or 0.0)),
        }
        for exclusion in exclusion_boxes
    }
    protected_rectangles = _protected_text_rectangles(
        protected_content_svg,
        padding=padding,
        binding_boxes=binding_boxes,
    )
    full_region_types = {
        "chart",
        "secondary_chart",
        "mini_chart",
        "map",
        "threshold_scale",
        "generated_image",
    }
    for exclusion in exclusion_boxes:
        if str(exclusion.get("block_type") or "") not in full_region_types:
            continue
        x = float(exclusion.get("x") or 0.0)
        y = float(exclusion.get("y") or 0.0)
        protected_rectangles.append(
            {
                "x1": x - padding,
                "y1": y - padding,
                "x2": x + max(0.0, float(exclusion.get("width") or 0.0)) + padding,
                "y2": y + max(0.0, float(exclusion.get("height") or 0.0)) + padding,
            }
        )
    if not protected_rectangles:
        for exclusion in exclusion_boxes:
            x = float(exclusion.get("x") or 0.0)
            y = float(exclusion.get("y") or 0.0)
            protected_rectangles.append(
                {
                    "x1": x - padding,
                    "y1": y - padding,
                    "x2": x + max(0.0, float(exclusion.get("width") or 0.0)) + padding,
                    "y2": y + max(0.0, float(exclusion.get("height") or 0.0)) + padding,
                }
            )
    clamped = []
    for rectangle in protected_rectangles:
        x1 = max(0.0, min(width, rectangle["x1"]))
        y1 = max(0.0, min(height, rectangle["y1"]))
        x2 = max(0.0, min(width, rectangle["x2"]))
        y2 = max(0.0, min(height, rectangle["y2"]))
        if x2 > x1 and y2 > y1:
            clamped.append({"x1": x1, "y1": y1, "x2": x2, "y2": y2})
    protected_rectangles = _merge_protection_rectangles(clamped)
    clip_path = [f"M 0 0 H {width:.3f} V {height:.3f} H 0 Z"]
    for rectangle in protected_rectangles:
        clip_path.append(
            f'M {rectangle["x1"]:.3f} {rectangle["y1"]:.3f} '
            f'V {rectangle["y2"]:.3f} H {rectangle["x2"]:.3f} '
            f'V {rectangle["y1"]:.3f} H {rectangle["x1"]:.3f} Z'
        )
    parts = [
        '<defs>',
        f'<clipPath id="{clip_id}" clipPathUnits="userSpaceOnUse">',
        '<path data-content-mask-source="renderer-compiled-protected-geometry" '
        'data-clip-rule="inverse-nonzero-reversed-holes" '
        f'd="{" ".join(clip_path)}" fill-rule="nonzero" clip-rule="nonzero"/>',
        '</clipPath>',
    ]
    parts.extend(
        [
            "</defs>",
            '<g id="openai-vector-scene-safe-foreground" '
            'data-authority="mutable-decoration" '
            'data-generated-asset="semantic-vector-scene-foreground" '
            'data-mask-authority="clearvis-renderer" '
            'data-mask-method="inverse-nonzero-protected-geometry-clip" '
            f'data-protected-binding-count="{len(exclusion_boxes)}" '
            f'data-protected-rectangle-count="{len(protected_rectangles)}" '
            f'clip-path="url(#{clip_id})" pointer-events="none">',
            *layers,
            "</g>",
        ]
    )
    return "".join(parts)


def vector_scene_preview_svg(
    plan: dict[str, Any],
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
    *,
    include_purposes: frozenset[str] | None = None,
    integrated_editorial_scene: bool = False,
) -> str:
    style_plan = decoration_contract.get("plan") or {}
    palette = style_plan.get("palette") or {}
    width = int(canvas["width"])
    height = int(canvas["height"])
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="{palette.get("paper") or "#ffffff"}"/>',
    ]
    if integrated_editorial_scene:
        panels = style_plan.get("panels") or {}
        background = style_plan.get("background") or {}
        parts.append(
            material_texture_svg(
                {
                    "panel_material": panels.get("material", "clean"),
                    "background_atmosphere": background.get(
                        "atmosphere", "quiet"
                    ),
                    "accent": palette.get("primary", "#777777"),
                    "accent_2": palette.get("secondary", "#888888"),
                    "accent_3": palette.get("highlight", "#999999"),
                    "line": palette.get("line", "#AAAAAA"),
                },
                width,
                height,
            )
        )
    for layer in plan.get("layers") or []:
        purpose = str(layer.get("purpose") or "")
        if include_purposes is not None and purpose not in include_purposes:
            continue
        role = str(layer.get("color_role") or "line")
        color = str(palette.get(role) or palette.get("line") or "#777777")
        _, inner = _inner_svg(str(layer.get("svg") or ""))
        parts.append(
            f'<g color="{color}" opacity="{float(layer.get("opacity") or 0):.3f}">'
            f"{inner}</g>"
        )
    parts.append("</svg>")
    return "".join(parts)


def _rasterize_svg(svg: str, canvas: dict[str, Any]) -> bytes:
    return cairosvg.svg2png(
        bytestring=svg.encode("utf-8"),
        output_width=int(canvas["width"]),
        output_height=int(canvas["height"]),
    )


def _foreground_aesthetic_audit(
    layers: list[VectorSceneLayer],
    canvas: dict[str, Any],
) -> dict[str, Any]:
    illustration_layers = [
        layer for layer in layers if layer.purpose == "foreground_illustration"
    ]
    accent_layers = [
        layer for layer in layers if layer.purpose == "accent_details"
    ]
    foreground_layers = illustration_layers + accent_layers
    shape_tags = {
        "rect",
        "path",
        "line",
        "circle",
        "ellipse",
        "polygon",
        "polyline",
    }
    total_shape_count = 0
    filled_illustration_shape_count = 0
    stroked_shape_count = 0
    width = int(canvas["width"])
    height = int(canvas["height"])
    illustration_alpha = Image.new("L", (width, height), 0)

    for layer in foreground_layers:
        root = ET.fromstring(layer.svg)
        for node in root.iter():
            tag = _local_name(node.tag)
            if tag not in shape_tags:
                continue
            total_shape_count += 1
            default_fill = "none" if tag in {"line", "polyline"} else "currentColor"
            fill = str(node.attrib.get("fill", default_fill)).strip().lower()
            stroke = str(node.attrib.get("stroke", "none")).strip().lower()
            if layer.purpose == "foreground_illustration" and fill != "none":
                filled_illustration_shape_count += 1
            if stroke != "none":
                stroked_shape_count += 1
        if layer.purpose != "foreground_illustration":
            continue
        for node in root.iter():
            node.tag = _local_name(node.tag)
        root.set("color", "#000000")
        root.set("xmlns", "http://www.w3.org/2000/svg")
        mask_bytes = _rasterize_svg(
            ET.tostring(root, encoding="unicode"),
            canvas,
        )
        with Image.open(io.BytesIO(mask_bytes)) as opened:
            layer_alpha = opened.convert("RGBA").getchannel("A")
        illustration_alpha = ImageChops.lighter(illustration_alpha, layer_alpha)

    alpha_values = list(
        illustration_alpha.get_flattened_data()
        if hasattr(illustration_alpha, "get_flattened_data")
        else illustration_alpha.getdata()
    )
    occupied = sum(value >= 16 for value in alpha_values)
    occupancy = occupied / max(1, width * height)
    thresholded = illustration_alpha.point(lambda value: 255 if value >= 16 else 0)
    bounds = thresholded.getbbox()
    span_width = ((bounds[2] - bounds[0]) / width) if bounds else 0.0
    span_height = ((bounds[3] - bounds[1]) / height) if bounds else 0.0
    distinct_roles = len({layer.color_role for layer in foreground_layers})
    illustration_opacity_passed = bool(illustration_layers) and all(
        0.10 <= layer.opacity <= 0.58 for layer in illustration_layers
    )
    illustration_opacities = [
        round(layer.opacity, 3) for layer in illustration_layers
    ]
    checks = {
        "foreground_illustration_layer_present": len(illustration_layers) >= 1,
        "accent_details_layer_present": len(accent_layers) >= 1,
        "multi_color_role_depth": distinct_roles >= 2,
        "minimum_shape_complexity": total_shape_count >= 12,
        "filled_illustration_shapes": filled_illustration_shape_count >= 6,
        "medium_visual_presence": 0.006 <= occupancy <= 0.18,
        "distributed_page_presence": max(span_width, span_height) >= 0.55,
        "restrained_illustration_opacity": illustration_opacity_passed,
    }
    failed_checks = [name for name, passed in checks.items() if not passed]
    return {
        "status": "pass" if not failed_checks else "fail",
        "passed": not failed_checks,
        "method": "rasterized_layered_foreground_richness_v1",
        "checks": checks,
        "failed_checks": failed_checks,
        "foreground_illustration_layer_count": len(illustration_layers),
        "accent_details_layer_count": len(accent_layers),
        "distinct_color_role_count": distinct_roles,
        "total_shape_count": total_shape_count,
        "filled_illustration_shape_count": filled_illustration_shape_count,
        "stroked_shape_count": stroked_shape_count,
        "illustration_canvas_occupancy": round(occupancy, 4),
        "illustration_span_width": round(span_width, 4),
        "illustration_span_height": round(span_height, 4),
        "illustration_opacities": illustration_opacities,
    }


def _surface_coverage_audit(
    surface_svg: str,
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
    *,
    selective_surfaces: bool = False,
) -> dict[str, Any]:
    root = ET.fromstring(surface_svg)
    for node in root.iter():
        node.tag = _local_name(node.tag)
    root.set("color", "#000000")
    root.set("xmlns", "http://www.w3.org/2000/svg")
    mask_bytes = _rasterize_svg(ET.tostring(root, encoding="unicode"), canvas)
    with Image.open(io.BytesIO(mask_bytes)) as opened:
        alpha = opened.convert("RGBA").getchannel("A")
    bindings = {
        str(binding.get("binding_id")): binding
        for binding in step5_payload.get("content_bindings") or []
    }
    surface_treatments = _region_surface_treatments(layout, decoration_contract)
    width = int(canvas["width"])
    height = int(canvas["height"])
    regions = []
    for binding_id, box in (layout.get("boxes") or {}).items():
        binding = bindings.get(binding_id)
        if not binding:
            continue
        policy = _binding_surface_policy(
            binding,
            surface_treatments.get(binding_id) or {},
            decoration_contract,
            selective_surfaces=selective_surfaces,
        )
        if policy["surface_requirement"] == "excluded":
            continue
        x1 = round(float(box["x1"]) * width)
        y1 = round(float(box["y1"]) * height)
        x2 = round(float(box["x2"]) * width)
        y2 = round(float(box["y2"]) * height)
        inset_x = max(2, round((x2 - x1) * 0.08))
        inset_y = max(2, round((y2 - y1) * 0.07))
        crop = alpha.crop((x1 + inset_x, y1 + inset_y, x2 - inset_x, y2 - inset_y))
        values = list(
            crop.get_flattened_data()
            if hasattr(crop, "get_flattened_data")
            else crop.getdata()
        )
        coverage = sum(value >= 220 for value in values) / max(1, len(values))
        required = policy["surface_requirement"] == "required"
        passed = coverage >= 0.96 if required else coverage <= 0.18
        regions.append(
            {
                "binding_id": binding_id,
                "block_type": binding.get("block_type"),
                "surface_requirement": policy["surface_requirement"],
                "surface_basis": policy["surface_basis"],
                "coverage": round(coverage, 4),
                "required_coverage": 0.96 if required else None,
                "maximum_coverage": None if required else 0.18,
                "passed": passed,
            }
        )
    required_count = sum(
        item["surface_requirement"] == "required" for item in regions
    )
    open_count = sum(item["surface_requirement"] == "open" for item in regions)
    return {
        "status": "pass" if all(item["passed"] for item in regions) else "fail",
        "passed": all(item["passed"] for item in regions),
        "method": (
            "rasterized_selective_surface_alpha_inner_region_v2"
            if selective_surfaces
            else "rasterized_surface_alpha_inner_region_v1"
        ),
        "selective_surfaces": selective_surfaces,
        "required_region_count": required_count,
        "open_region_count": open_count,
        "regions": regions,
    }


def validate_vector_scene_plan(
    payload: dict[str, Any] | VectorScenePlan,
    *,
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
    safe_foreground_accents: bool = False,
    selective_surfaces: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    plan = (
        payload
        if isinstance(payload, VectorScenePlan)
        else VectorScenePlan.model_validate(payload)
    )
    layers = plan.layers
    layer_ids = [layer.layer_id for layer in layers]
    failures: list[str] = []
    if len(set(layer_ids)) != len(layer_ids):
        failures.append("layer_ids_must_be_unique")
    surface_layers = [layer for layer in layers if layer.purpose == "content_surfaces"]
    if len(surface_layers) != 1:
        failures.append("exactly_one_content_surfaces_layer_required")
    elif surface_layers[0].color_role not in {"surface", "plot"}:
        failures.append("content_surfaces_layer_must_use_surface_or_plot")
    if not any(layer.purpose == "domain_illustration" for layer in layers):
        failures.append("domain_illustration_layer_required")
    foreground_layers = [
        layer for layer in layers if layer.purpose in FOREGROUND_SCENE_PURPOSES
    ]
    accent_layers = [
        layer for layer in layers if layer.purpose == "accent_details"
    ]
    foreground_illustration_layers = [
        layer for layer in layers if layer.purpose == "foreground_illustration"
    ]
    if safe_foreground_accents and not accent_layers:
        failures.append("safe_foreground_accent_details_layer_required")
    if (
        safe_foreground_accents
        and selective_surfaces
        and not foreground_illustration_layers
    ):
        failures.append("integrated_foreground_illustration_layer_required")

    expected_view_box = (
        0,
        0,
        float(canvas["width"]),
        float(canvas["height"]),
    )
    for layer in layers:
        try:
            sanitize_text_free_svg(
                layer.svg,
                expected_view_box=expected_view_box,
                max_chars=12000,
                minimum_shapes=2 if layer.purpose == "content_surfaces" else 4,
                minimum_paths=0 if layer.purpose == "content_surfaces" else 2,
                forbid_full_canvas_fill=True,
            )
        except Phase4InputError as exc:
            failures.append(f"{layer.layer_id}:{exc}")

    foreground_aesthetic_audit: dict[str, Any] | None = None
    if safe_foreground_accents and selective_surfaces and not failures:
        foreground_aesthetic_audit = _foreground_aesthetic_audit(layers, canvas)
        if foreground_aesthetic_audit.get("passed") is not True:
            failures.append(
                "foreground_aesthetic_failed:"
                + ",".join(
                    foreground_aesthetic_audit.get("failed_checks") or []
                )
                + " [occupancy="
                + str(
                    foreground_aesthetic_audit.get(
                        "illustration_canvas_occupancy"
                    )
                )
                + ", span_width="
                + str(foreground_aesthetic_audit.get("illustration_span_width"))
                + ", span_height="
                + str(foreground_aesthetic_audit.get("illustration_span_height"))
                + ", opacities="
                + str(foreground_aesthetic_audit.get("illustration_opacities"))
                + "]"
            )

    surface_audit: dict[str, Any] | None = None
    if len(surface_layers) == 1 and not failures:
        surface_audit = _surface_coverage_audit(
            surface_layers[0].svg,
            step5_payload,
            layout,
            canvas,
            decoration_contract,
            selective_surfaces=selective_surfaces,
        )
        if surface_audit.get("passed") is not True:
            failed = [
                (
                    f"{item['binding_id']}="
                    f"{float(item.get('coverage') or 0):.4f}"
                    + (
                        f">={float(item.get('required_coverage')):.2f}"
                        if item.get("required_coverage") is not None
                        else f"<={float(item.get('maximum_coverage')):.2f}"
                    )
                )
                for item in surface_audit.get("regions") or []
                if item.get("passed") is not True
            ]
            failures.append("surface_coverage_failed:" + ",".join(failed))

    plan_dict = plan.model_dump(mode="json")
    preview_svg = vector_scene_preview_svg(
        plan_dict,
        canvas,
        decoration_contract,
        integrated_editorial_scene=selective_surfaces,
    )
    legibility_audit: dict[str, Any] | None = None
    if not failures:
        legibility_preview = (
            vector_scene_preview_svg(
                plan_dict,
                canvas,
                decoration_contract,
                include_purposes=BACKGROUND_SCENE_PURPOSES,
                integrated_editorial_scene=selective_surfaces,
            )
            if safe_foreground_accents
            else preview_svg
        )
        preview_png = _rasterize_svg(legibility_preview, canvas)
        legibility_audit = audit_design_plate_legibility(
            preview_png,
            step5_payload,
            layout,
            canvas,
            decoration_contract,
        )
        if legibility_audit.get("passed") is not True:
            failed = [
                item["binding_id"]
                for item in legibility_audit.get("regions") or []
                if item.get("passed") is not True
            ]
            failures.append("scene_legibility_failed:" + ",".join(failed))

    if failures:
        raise Phase4InputError(
            "vector_scene_invalid: " + "; ".join(failures)
        )
    return plan_dict, {
        "status": "pass",
        "text_free_svg": True,
        "surface_coverage": surface_audit,
        "legibility": legibility_audit,
        "layer_count": len(layers),
        "safe_foreground_accents": safe_foreground_accents,
        "selective_surfaces": selective_surfaces,
        "foreground_accent_layer_count": len(accent_layers),
        "foreground_illustration_layer_count": len(
            foreground_illustration_layers
        ),
        "foreground_aesthetic": foreground_aesthetic_audit,
        "foreground_mask_policy": (
            "inverse_nonzero_renderer_protected_geometry_clip"
            if safe_foreground_accents
            else "not_requested"
        ),
        "validator_action": "accept_or_reject_only",
    }, preview_svg


def _base_contract(
    model: str,
    context: dict[str, Any],
    *,
    safe_foreground_accents: bool = False,
    selective_surfaces: bool = False,
    compact_prompts: bool = False,
) -> dict[str, Any]:
    fact_safe_brief = context["fact_safe_decoration_brief"]
    layout_relationship = (context.get("layoutbank_reference") or {}).get(
        "relationship"
    )
    return {
        "authority": "openai_llm_mutable_vector_scene",
        "method": "responses_api_structured_output",
        "model": model,
        "prompt_version": (
            COMPACT_VECTOR_SCENE_PROMPT_VERSION
            if compact_prompts
            else VECTOR_SCENE_PROMPT_VERSION
        ),
        "prompt_profile": "compact" if compact_prompts else "full",
        "status": "pending",
        "scope": (
            "integrated_editorial_text_free_svg_scene_with_selective_surfaces_and_masked_accents"
            if selective_surfaces and safe_foreground_accents
            else "full_canvas_text_free_svg_scene_with_masked_safe_foreground_accents"
            if safe_foreground_accents
            else "full_canvas_text_free_svg_scene_below_exact_foreground"
        ),
        "design_context_sha256": sha256_json(context),
        "fact_safe_decoration_brief_sha256": sha256_json(
            fact_safe_brief
        ),
        "fact_safe_decoration_brief": fact_safe_brief,
        "retrieved_records_received": False,
        "content_payloads_received": False,
        "immutable_values_received": False,
        "fact_safe_decoration_brief_received": True,
        "unordered_category_vocabulary_received": True,
        "numeric_measurements_received": False,
        "row_order_received": False,
        "rankings_or_dominance_received": False,
        "status_values_received": False,
        "chart_or_map_replacement_authority": False,
        "immutable_content_change_authority": False,
        "layoutbank_role": (
            "controlled_adapted_scaffold"
            if layout_relationship == "controlled"
            else "structural_reference"
        ),
        "layout_relationship": layout_relationship,
        "render_layer": (
            "split_background_and_masked_safe_foreground"
            if safe_foreground_accents
            else "below_all_verified_text_data_marks_legends_and_sources"
        ),
        "safe_foreground_accents": safe_foreground_accents,
        "three_layer_composition": safe_foreground_accents,
        "selective_surfaces": selective_surfaces,
        "renderer_material_authority": (
            "llm_selected_renderer_compiled_fact_free_materials"
            if selective_surfaces
            else "not_requested"
        ),
        "foreground_mask_authority": (
            "clearvis_renderer_protected_geometry_clip"
            if safe_foreground_accents
            else "not_requested"
        ),
        "fallback": "validated_text_model_svg_substrate",
    }


def classify_vector_scene_rejection(reason: str) -> str:
    """Map validator text to a stable foreground/scene failure category."""

    normalized = reason.lower()
    if "legibility" in normalized or "contrast" in normalized:
        return "INSUFFICIENT_TEXT_CONTRAST"
    if "surface_coverage" in normalized:
        return "INSUFFICIENT_SURFACE_COVERAGE"
    if "foreground_aesthetic" in normalized:
        if "opacity" in normalized:
            return "UNSAFE_OPACITY"
        return "INSUFFICIENT_FOREGROUND_PRESENCE"
    if "protected" in normalized or "overlap" in normalized:
        return "OVERLAPS_PROTECTED_CONTENT"
    if "outside" in normalized or "viewbox" in normalized:
        return "OUTSIDE_CANVAS"
    if "opacity" in normalized:
        return "UNSAFE_OPACITY"
    if "unsupported" in normalized or "forbidden" in normalized:
        return "UNSUPPORTED_SVG_CONTENT"
    if "no parsed" in normalized:
        return "MISSING_STRUCTURED_OUTPUT"
    return "INVALID_VECTOR_GEOMETRY"


def generate_vector_scene(
    step5_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None,
    layout: dict[str, Any],
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
    *,
    model: str = DEFAULT_VECTOR_SCENE_MODEL,
    client: Any | None = None,
    max_attempts: int = 5,
    safe_foreground_accents: bool = False,
    selective_surfaces: bool = False,
    compact_prompts: bool = False,
) -> dict[str, Any]:
    context = build_vector_scene_context(
        step5_payload,
        step2_payload,
        layout,
        canvas,
        decoration_contract,
        safe_foreground_accents=safe_foreground_accents,
        selective_surfaces=selective_surfaces,
    )
    selected_model = str(model or DEFAULT_VECTOR_SCENE_MODEL).strip()
    contract = _base_contract(
        selected_model,
        context,
        safe_foreground_accents=safe_foreground_accents,
        selective_surfaces=selective_surfaces,
        compact_prompts=compact_prompts,
    )
    if client is None:
        load_nearest_env(Path(__file__).resolve().parent)
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            contract.update(
                {"status": "failed_fallback", "reason": "openai_api_key_unavailable"}
            )
            return {"contract": contract, "plan": None, "preview_svg": None}
        try:
            from openai import OpenAI
        except ImportError as exc:
            contract.update(
                {
                    "status": "failed_fallback",
                    "reason": "openai_sdk_unavailable",
                    "error_type": type(exc).__name__,
                }
            )
            return {"contract": contract, "plan": None, "preview_svg": None}
        client = OpenAI(api_key=api_key, max_retries=2, timeout=240.0)

    started = perf_counter()
    feedback: str | None = None
    rejected: dict[str, Any] | None = None
    last_error: Exception | None = None
    attempt_times: list[float] = []
    rejection_log: list[dict[str, Any]] = []
    for attempt in range(1, max(1, max_attempts) + 1):
        prompt_payload: dict[str, Any] = {"design_context": context}
        if feedback:
            prompt_payload.update(
                {
                    "previous_validation_failure": feedback,
                    "rejected_scene": rejected,
                    "repair_instruction": VECTOR_SCENE_REPAIR_INSTRUCTION,
                }
            )
        parsed: VectorScenePlan | None = None
        try:
            attempt_started = perf_counter()
            response = client.responses.parse(
                model=selected_model,
                input=[
                    {
                        "role": "system",
                        "content": vector_scene_system_prompt(
                            safe_foreground_accents=safe_foreground_accents,
                            selective_surfaces=selective_surfaces,
                            compact_prompts=compact_prompts,
                        ),
                    },
                    {
                        "role": "user",
                        "content": json.dumps(prompt_payload, ensure_ascii=False),
                    },
                ],
                text_format=VectorScenePlan,
                max_output_tokens=24000,
            )
            attempt_times.append(round(perf_counter() - attempt_started, 3))
            parsed = response.output_parsed
            if parsed is None:
                raise Phase4InputError("OpenAI returned no parsed vector scene.")
            plan, validation, preview_svg = validate_vector_scene_plan(
                parsed,
                step5_payload=step5_payload,
                layout=layout,
                canvas=canvas,
                decoration_contract=decoration_contract,
                safe_foreground_accents=safe_foreground_accents,
                selective_surfaces=selective_surfaces,
            )
            usage = getattr(response, "usage", None)
            contract.update(
                {
                    "status": "generated",
                    "response_id": response.id,
                    "attempt_count": attempt,
                    "attempt_elapsed_seconds": attempt_times,
                    "generation_elapsed_seconds": round(
                        perf_counter() - started,
                        3,
                    ),
                    "plan_sha256": sha256_json(plan),
                    "validation": validation,
                    "rejection_log": rejection_log,
                    "usage": (
                        usage.model_dump(mode="json")
                        if usage is not None and hasattr(usage, "model_dump")
                        else None
                    ),
                }
            )
            return {
                "contract": contract,
                "plan": plan,
                "preview_svg": preview_svg,
            }
        except (Phase4InputError, ValidationError) as exc:
            last_error = exc
            feedback = str(exc)
            rejection_log.append(
                {
                    "attempt": attempt,
                    "category": classify_vector_scene_rejection(feedback),
                    "reason": feedback[:1000],
                }
            )
            rejected = parsed.model_dump(mode="json") if parsed is not None else None
        except Exception as exc:
            last_error = exc
            rejection_log.append(
                {
                    "attempt": attempt,
                    "category": "GENERATION_ERROR",
                    "reason": str(exc)[:1000],
                }
            )
            break

    contract.update(
        {
            "status": "failed_fallback",
            "reason": "openai_vector_scene_generation_failed",
            "attempt_count": len(attempt_times),
            "attempt_elapsed_seconds": attempt_times,
            "generation_elapsed_seconds": round(perf_counter() - started, 3),
            "error_type": type(last_error).__name__ if last_error else "UnknownError",
            "error": str(last_error)[:1000] if last_error else "Unknown error",
            "rejection_log": rejection_log,
        }
    )
    return {"contract": contract, "plan": None, "preview_svg": None}
