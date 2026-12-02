"""OpenAI-generated, bounded decoration plans for Phase 4 infographics."""

from __future__ import annotations

import colorsys
import json
import os
import re
import xml.etree.ElementTree as ET
from itertools import combinations
from pathlib import Path
from time import perf_counter
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

try:
    from .phase4_contract import Phase4InputError, sha256_json
    from .phase4_creative_layout import (
        CONTROLLED_MAX_CENTER_SHIFT,
        CONTROLLED_MAX_DIMENSION_CHANGE,
        CREATIVE_MAX_EDGE_SHIFT,
        apply_creative_layout,
        creative_minimum,
    )
    from .phase4_layout import Box, content_minimum
except ImportError:
    from phase4_contract import Phase4InputError, sha256_json
    from phase4_creative_layout import (
        CONTROLLED_MAX_CENTER_SHIFT,
        CONTROLLED_MAX_DIMENSION_CHANGE,
        CREATIVE_MAX_EDGE_SHIFT,
        apply_creative_layout,
        creative_minimum,
    )
    from phase4_layout import Box, content_minimum


DEFAULT_DECORATION_MODEL = "gpt-5.4-mini"
DECORATION_PROMPT_VERSION = (
    "shape_aware_v8_contextual_typography_surfaces_tonal_modes"
)
CREATIVE_DECORATION_PROMPT_VERSION = (
    "shape_aware_v16_controlled_contextual_typography_surfaces_tonal_modes"
)
CREATIVE_LAYOUT_PROMPT_VERSION = (
    "layout_refinement_v8_controlled_capacity_aware"
)
COMPACT_DECORATION_PROMPT_VERSION = (
    "shape_aware_v9_compact_contextual_typography_surfaces_tonal_modes"
)
COMPACT_CREATIVE_DECORATION_PROMPT_VERSION = (
    "shape_aware_v17_compact_controlled_contextual_typography_tonal_modes"
)
COMPACT_CREATIVE_LAYOUT_PROMPT_VERSION = (
    "layout_refinement_v9_compact_controlled_capacity_aware"
)
REVISION_PROMPT_VERSION = "phase5_mutable_revision_v5_contextual_typography_surfaces"
DATA_SHAPE_FIELDS = (
    "temporal",
    "part_to_whole",
    "n_series",
    "n_categories",
    "reference_cmp",
    "two_quantitative",
    "flow",
    "hierarchical",
    "spatial",
    "single_value",
)
TONAL_MODES = frozenset({"auto", "light", "dark", "mixed"})
SAFE_DECORATION_CATEGORY_FIELDS = frozenset(
    {
        "asset_type",
        "category",
        "event_type",
        "facility_type",
        "hazard_type",
        "indicator",
        "infrastructure_type",
        "land_cover",
        "land_use",
        "theme",
    }
)
TEMPORAL_FIELD_NAMES = frozenset(
    {"date", "datetime", "month", "observed_at", "time", "timestamp", "year"}
)
SPATIAL_FIELD_NAMES = frozenset(
    {"latitude", "longitude", "lat", "lon", "lng", "geometry"}
)
FIELD_UNIT_SUFFIXES = (
    ("_cfs", "cubic feet per second"),
    ("_sqmi", "square miles"),
    ("_mph", "miles per hour"),
    ("_pct", "percent"),
    ("_in", "inches"),
    ("_ft", "feet"),
)
HexColor = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
PaletteRole = Literal[
    "paper", "surface", "plot", "ink", "muted",
    "primary", "secondary", "highlight", "line", "grid",
]
ArtworkColorRole = Literal["primary", "secondary", "highlight", "line"]
TextColorRole = Literal["ink", "muted", "primary", "secondary", "highlight"]
FontFamily = Literal[
    "Arial",
    "Calibri",
    "Cambria",
    "Candara",
    "Constantia",
    "Corbel",
    "Garamond",
    "Verdana",
    "Georgia",
    "Trebuchet MS",
    "Segoe UI",
    "Palatino Linotype",
]
SUPPORTED_FONT_FAMILIES = (
    "Arial",
    "Calibri",
    "Cambria",
    "Candara",
    "Constantia",
    "Corbel",
    "Garamond",
    "Verdana",
    "Georgia",
    "Trebuchet MS",
    "Segoe UI",
    "Palatino Linotype",
)


class DecorationPalette(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paper: HexColor
    surface: HexColor
    plot: HexColor
    ink: HexColor
    muted: HexColor
    primary: HexColor
    secondary: HexColor
    highlight: HexColor
    line: HexColor
    grid: HexColor
    chart_colors: Annotated[list[HexColor], Field(min_length=8, max_length=8)]


class BackgroundTreatment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pattern: Literal["none", "linear_grid", "dot_grid", "contour_lines", "diagonal_rules"]
    density: int = Field(ge=3, le=12)
    opacity: float = Field(ge=0.02, le=0.16)
    atmosphere: Literal["quiet", "layered", "expressive"] = "quiet"


class PanelTreatment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    style: Literal["flat", "outlined", "tinted"]
    corner_radius: float = Field(ge=0, le=48)
    border_width: float = Field(ge=0, le=3)
    silhouette: Literal["rectilinear", "soft", "organic"] = "rectilinear"
    material: Literal["clean", "paper", "wash"] = "clean"
    depth: Literal["flat", "lifted"] = "flat"


class TypographyTreatment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    font_family: FontFamily
    headline_font_family: FontFamily | None = None
    body_font_family: FontFamily | None = None
    headline_weight: int = Field(ge=700, le=900)
    body_weight: int = Field(ge=400, le=600)
    display_color_role: TextColorRole = "ink"
    body_color_role: TextColorRole = "ink"


class CompositionTreatment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visual_language: Literal["structured", "editorial"] = "structured"
    headline_scale: Literal["poster", "editorial", "compact", "masthead"]
    kpi_treatment: Literal[
        "open_number",
        "accent_rail",
        "split_label",
        "editorial_statement",
        "pill_statement",
    ]
    context_treatment: Literal[
        "open_callout",
        "highlight_rule",
        "accent_rail",
        "editorial_caption",
    ]
    action_treatment: Literal[
        "open_checks",
        "numbered_steps",
        "accent_rail",
        "editorial_notes",
        "paper_notes",
    ]
    chart_treatment: Literal[
        "open_plot",
        "soft_frame",
        "editorial_bleed",
        "organic_frame",
    ]
    visual_rhythm: Literal["asymmetric", "vertical", "modular"]


class ChartStyleTreatment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plot_surface: Literal["open", "tinted", "outlined"]
    plot_corner_radius: float = Field(ge=0, le=28)
    frame_accent: Literal["none", "top_rule", "side_rule"]
    grid_mode: Literal["minimal", "horizontal", "full"]
    grid_weight: Literal["hairline", "standard", "strong"]
    axis_emphasis: Literal["quiet", "standard", "strong"]
    line_weight: Literal["fine", "standard", "bold"]
    line_marker: Literal["none", "circle", "square", "diamond"]
    series_label_mode: Literal["legend", "direct", "both"] = "legend"
    marker_scale: Literal["small", "medium", "large"]
    mark_opacity: float = Field(ge=0.65, le=0.98)
    value_label_emphasis: Literal["quiet", "balanced", "strong"]
    treemap_spacing: Literal["tight", "balanced", "spacious"]
    bubble_outline: Literal["surface", "ink", "accent"]
    map_marker: Literal["solid", "ring", "halo"]


class RegionComposition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    binding_id: str = Field(min_length=1, max_length=100)
    x1: float = Field(ge=0, le=1)
    y1: float = Field(ge=0, le=1)
    x2: float = Field(ge=0, le=1)
    y2: float = Field(ge=0, le=1)
    surface: Literal["open", "tint", "outline", "accent_rule"]
    accent_role: Literal["primary", "secondary", "highlight"]
    emphasis: Literal["hero", "primary", "supporting", "quiet"]


class LayoutComposition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy: Literal[
        "editorial_asymmetry",
        "visual_dominant",
        "narrative_spine",
        "modular_field",
        "poster_hierarchy",
    ]
    template_relationship: Literal[
        "controlled",
        "elastic",
        "reinterpretive",
        "editorial_reflow",
        "structural_reference",
    ]
    hierarchy_rationale: str = Field(min_length=20, max_length=240)
    regions: Annotated[list[RegionComposition], Field(min_length=2, max_length=12)]


class DecorativeElement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primitive: Literal["line", "rectangle", "circle", "stripe_cluster", "dot_cluster"]
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(ge=0.01, le=0.35)
    height: float = Field(ge=0.01, le=0.35)
    rotation: float = Field(ge=-45, le=45)
    color_role: PaletteRole
    opacity: float = Field(ge=0.04, le=0.24)
    stroke_width: float = Field(ge=0.5, le=8)
    repetitions: int = Field(ge=1, le=10)


class ThematicBackground(BaseModel):
    model_config = ConfigDict(extra="forbid")

    concept: str = Field(min_length=12, max_length=180)
    color_role: ArtworkColorRole
    opacity: float = Field(ge=0.03, le=0.20)
    svg: str = Field(min_length=40, max_length=8000)


class ThematicIcon(BaseModel):
    model_config = ConfigDict(extra="forbid")

    semantic_role: str = Field(min_length=3, max_length=80)
    color_role: ArtworkColorRole
    opacity: float = Field(ge=0.08, le=0.32)
    svg: str = Field(min_length=30, max_length=2500)


class ThematicIconSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_top_right: ThematicIcon
    kpi_watermark: ThematicIcon
    actions_watermark: ThematicIcon


class DecorationStylePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    design_name: str = Field(min_length=3, max_length=60)
    rationale: str = Field(min_length=20, max_length=280)
    palette: DecorationPalette
    background: BackgroundTreatment
    panels: PanelTreatment
    typography: TypographyTreatment
    composition: CompositionTreatment
    chart_style: ChartStyleTreatment
    decorative_elements: Annotated[list[DecorativeElement], Field(min_length=2, max_length=8)]
    thematic_background: ThematicBackground
    thematic_icons: ThematicIconSet


class DecorationPlan(DecorationStylePlan):
    layout_composition: LayoutComposition | None = None


LAYOUT_SYSTEM_PROMPT = """You are the infographic composition director. Propose only the
mutable region geometry and surface hierarchy requested by the LayoutComposition schema.
The fitted boxes come from a selected LayoutBank document and are the starting scaffold.
Facts, labels, values, charts, sources, binding IDs, the native canvas, and the footer are
immutable. You never receive factual payloads and must not propose any content.

Use fact_safe_decoration_brief to understand what the request and retrieved datasets are
about. Its target labels, retrieval kinds, field roles, units, and unordered category
vocabularies may influence visual hierarchy and which roles deserve emphasis. It withholds
measurements, row order, status values, rankings, and dominant categories, so never infer
those facts from vocabulary order or encode them through region size.

Return exactly one region for every content_regions item marked layout_mutable, using the
exact binding_id, and omit every locked item. Copy each fitted box first. In controlled
mode this is alignment and capacity refinement, not a new layout: a valid no-op is allowed
when no adjustment improves fit. Respect
each minimum_box and the page margin. A minimum_box may preserve a
smaller accepted LayoutBank region because exact typography is checked after composition;
do not shrink it further. No two content boxes may
overlap: check every pair and leave at least 0.012 normalized space wherever boxes share a
band. Locked collision regions such as the footer remain obstacles even though they are not
returned. Keep mutable content above safe_content_bottom when supplied. Do not collide with
reserved_image_region. Keep all x1/y1 at or above the margin and all x2/y2 at or below one
minus the margin. Keep x2 greater than x1 and y2 greater than y1.

When creative_layout_rules.controlled_layout_required is true, you MUST select controlled.
In controlled mode, preserve every supplied region's lane and every pairwise top/bottom or
left/right relationship. Never swap regions, switch columns, or change reading order. Nudge
nearby edges into cleaner alignment, reduce unnecessary gaps, and enlarge only regions whose
content_capacity indicates that more room is useful. Keep centers close to the scaffold:
each edge may move by at most 0.125, each center by at most 0.05, and each width or height may
change by at most 0.15. Prefer the smallest useful adjustment and leave already-good regions
unchanged. These limits are validated deterministically.

Use elastic when the fitted lanes already suit the story; use reinterpretive only when a
stronger hierarchy is necessary. Use editorial_reflow only when explicit review feedback
asks for that hierarchy, or when layout_pressure marks it eligible and the request, data
shape, and content roles need a dominant visual hierarchy that the source topology blocks.
Never select it from topic alone. Editorial reflow must retain the source document, native canvas, story order,
binding set, broad visual lanes, and dominant visual role; it may shorten a full-width KPI
into one lane so the dominant chart can rise beside it. Elastic edge movement is limited to
0.24, reinterpretive movement to 0.36, and editorial_reflow movement to 0.58 from each
fitted edge. Use structural_reference only when creative_layout_rules explicitly marks it
allowed. When it is allowed, you MUST select it for this structural-reference experiment.
In that mode, treat the selected LayoutBank document as a structural reference for
canvas, reading order, hierarchy, and role relationships rather than as an edge-distance
constraint. You may fully recompose mutable regions without preserving source lanes or IoU,
but all supplied minimum sizes, margins, locked collisions, non-overlap, page-use, and
reading-order requirements still apply. On a wide canvas with one dominant chart or map and
supporting headline/KPI/narrative roles, explicitly evaluate an asymmetric editorial split:
the headline and supporting story may form one expressive lane while the evidence occupies
the other. Do not default to a full-width headline banner when that split better uses the
available space and the supplied minimum boxes allow it. This is a data-shape and role-based
decision, not a topic-specific template. Preserve enough occupied vertical span to avoid a
mostly empty page. Make the headline visibly prominent and give charts, maps, or status
evidence enough room for their immutable marks. Most surfaces should be open or accent_rule;
at most half of the regions may use tint or outline. Return only the structured
LayoutComposition requested by the schema."""


SYSTEM_PROMPT = """You are the visual art director for a polished public-risk infographic.
Generate the complete decoration plan yourself. There are no presets and no user-selected
style variables. Create a distinctive visual system related to the request topic, including
palette, typography, panels, background pattern, decorative primitives, a thematic text-free
SVG substrate, and semantic text-free SVG icons.

Ground the art direction in both the literal request and fact_safe_decoration_brief. Use its
retrieved target labels, retrieval kinds, measure names and units, temporal/spatial roles,
source semantics, and unordered category vocabulary to select motifs, materials, palette,
and rhythm. For example, data about land-cover classes should not receive the same motif
family as precipitation measurements, river-stage observations, or infrastructure assets.
For a multi-target brief, synthesize the shared risk story or assign complementary motifs
without turning decoration into an additional chart.

Category vocabularies are unordered semantic hints only. Never make the first category,
one category, or one target more visually prominent as if it were largest, most recent,
highest risk, or otherwise ranked. Exact measurements, row order, current status values,
rankings, and dominant-category facts are withheld. Do not infer them. Decoration may evoke
the subject matter but must not encode a factual comparison or claim.

The factual content, chart values, labels, sources, native canvas, selected LayoutBank
document, and binding identities are immutable. Never propose replacement text, numbers,
chart geometry, annotations, or data encodings. The substrate and icons are visual metaphors only;
they must not encode quantities, rankings, dates, thresholds, locations, or category shares.

Chart presentation is mutable only through the bounded chart_style object. Use it to create
a distinctive, topic-appropriate visual voice through plot framing, grid density, axis
emphasis, line weight, point shape and scale, opacity, value-label emphasis, treemap spacing,
bubble outlines, and map-point treatment. These choices style compiler-owned primitives;
they never change a value, field-to-channel mapping, point coordinate, axis domain, record
count, chart subtype, label, legend meaning, or factual description. Choose a coherent
combination that responds to the supplied data shape instead of selecting every middle or
default treatment. Chart styling should visibly belong to the rest of the infographic.

Creative region geometry is handled in a separate focused call and is not part of this
decoration schema. Use the supplied canvas, data shape, and region roles only to art-direct
the visual system. Do not propose coordinates or replacement regions.

The design context includes an allowlisted ten-field data-shape signature, the elected chart
category, any special visual routes, a record-density band, and the final content roles. Use
those signals to choose visual rhythm, density, palette, panel treatment, substrate concept,
and icon metaphors. Temporal, part-to-whole, multi-series, relational, hierarchical, spatial,
flow, reference-comparison, and single-value structures should not all receive the same art
direction. Treat the data shape as a compositional mood, never as permission to draw data.

Derive metaphors from the specific request domain and data organization. Do not default every
public-risk request to teal/green/orange, waterlines, contour maps, compasses, routes, targets,
or generic hazard symbols. Reuse one of those motifs only when it is genuinely appropriate.
Make the result editorial and sophisticated, not a generic dashboard. Leave factual content
areas quiet and keep edge decorations restrained. Human-designed does not mean adding more
content: it means stronger hierarchy, tactile but quiet material, related silhouettes, and
domain-specific atmosphere around the same locked evidence.
Choose the bounded composition treatments to avoid a repeated card dashboard. KPI, context,
and action treatments are open typography, rails, rules, checks, or numbered steps; they do
not create new regions. Use soft_frame only where the chart benefits from one containing
surface. Coordinate chart_treatment with chart_style.plot_surface and frame_accent.
Headline scale must respond to the supplied native canvas and title region, with
poster or editorial preferred whenever the title can remain readable.
Choose display_color_role and body_color_role as part of the typography system. A dark
theme color may give headlines and section headings a stronger editorial identity while
body copy remains restrained and readable. Neutral ink is allowed when it is an intentional
choice, but do not default every text role to near-black when a validated chromatic hierarchy
would better integrate the words with the page. Do not color individual words or imply data
semantics through text color.

When the brief asks for a human-designed, publication-like, or less mechanical result, set
visual_language to editorial and use the editorial treatments where they fit. Editorial
means one dominant visual story, an open masthead, restrained supporting copy, direct chart
labels where available, quiet axes, and thematic atmosphere instead of a visible grid of
boxes. In that mode, prefer masthead, editorial_statement, editorial_caption,
editorial_notes, and editorial_bleed as a coherent family; line_marker may be none when a
continuous line remains unambiguous. For grouped line charts, choose series_label_mode;
prefer direct labels when a small number of series can be labeled clearly and avoid both
unless redundancy is necessary. Choose headline_font_family and body_font_family as an
intentional display/body pairing; the body face must remain highly legible in chart labels,
notes, and sources. Do not imitate a dashboard by framing every region.
Arial, Verdana, and Segoe UI remain available for dense or accessibility-led compositions,
but do not select them by habit. When geometry permits, choose a more authored pairing from
Cambria, Constantia, Garamond, Georgia, or Palatino Linotype for display and Calibri,
Candara, Corbel, or Trebuchet MS for body copy. The two faces may match when that is the
stronger deliberate choice, but never use typography to imply a fact.

The panel silhouette and material are global visual grammar, not new layout boxes.
Choose them from the combined request semantics, ten-field shape, chart subtype, record
density, content roles, and available region geometry. No domain has a fixed palette,
material, motif, font pairing, or silhouette. Similar data shapes in different domains may
receive different atmosphere, and the same domain with a different data shape may need a
different hierarchy. rectilinear/clean can support technical or dense evidence; soft/paper
can create a publication surface; organic with paper or wash is available when curved forms
fit both the request semantics and the available content space. These are options, not topic
presets. Pair an organic silhouette with lifted depth sparingly: use pill_statement for a
shallow hero KPI, paper_notes for one supporting action field, and organic_frame for the
dominant chart or map only when those treatments fit the supplied geometry.
Do not put every text fragment in a panel. Organic and soft surfaces remain entirely inside
their compiler-owned regions and never alter content or chart geometry. When using these
treatments, choose a meaningful corner radius and a quiet, contrast-compatible surface/plot
relationship that follows tonal_policy.mode.
Use background.atmosphere to state how present the text-free edge artwork should feel.
quiet is nearly invisible and suitable for dense analytical pages; layered adds tactile
depth without competing with content; expressive permits larger edge illustration and
visible paper/wash layering for a human-made poster or editorial brief. A request explicitly
seeking the visual richness of a designed reference should normally use expressive unless
the content density makes it unsafe. Atmosphere never adds semantic marks or content.
Create three distinct icons: a topic mark for page_top_right, a data-context symbol for
kpi_watermark, and a planning/action symbol for actions_watermark.

The thematic substrate must be recognizable as a topic-specific visual atmosphere, not a
solid tint, grid, crosshair, or isolated geometric shape. Compose 6 to 14 restrained shapes,
including at least 3 curved paths, around the outer page areas; do not draw a full-canvas
filled rectangle. Each icon must use 2 to 6 shapes including at least one path and must be
recognizable from its geometry alone. The three icons should belong to the same visual family
but must have different silhouettes and semantic roles.

Decorative-element coordinates are normalized from 0 to 1. Every decorative element must
remain at an outer edge: its center must have x <= 0.18, x >= 0.82, y <= 0.15, or y >= 0.85.
Do not place decorative primitives through the central content or chart area.

Every generated SVG must be text-free and self-contained. Use only svg, g, rect, path, line,
circle, ellipse, polygon, and polyline. Use only currentColor or none for fill and stroke.
Do not use text, numbers as labels, scripts, images, links, CSS, classes, filters, masks,
clip paths, gradients, external references, data URLs, or transforms. The background SVG
must use the exact decoration_view_box supplied in the canvas context; icon SVGs use
viewBox 0 0 100 100. Compose for the supplied portrait, landscape, or square page shape.

Use a professional multi-family palette. Avoid purple-dominant, beige-dominant, and one-color
designs. Ensure at least 4.5:1 contrast for ink against paper, surface, and plot; at least
3:1 for muted text against surface and plot; and visible chart colors against the plot
background. Leave a clear safety margin above these contrast thresholds rather than choosing
borderline colors. Because one ink and muted pair is shared across all three factual
backgrounds, paper, surface, and plot must remain in one contrast-compatible luminance
regime. Never combine a light page with an isolated dark plot.

The design context includes tonal_policy.mode. Treat an explicit mode as mandatory:
- light: light paper, surface, and plot with dark ink and muted text.
- dark: deep dark paper, surface, and plot with light ink and muted text.
- mixed: a dark, colorful editorial field. Keep all factual reading surfaces dark enough
  for the same light text roles, but create visible tonal separation and richer color
  character through the three surfaces, accents, chart colors, and illustration direction.
  Mixed does not mean alternating white and black factual panels.
- auto: choose light, dark, or mixed from the request, data density, and batch diversity.

Primary, secondary, and highlight must span at least two visibly different hue families.
The eight distinct chart colors must span at least three hue families. Select
topic-appropriate color families instead of applying one environmental palette to every
request. Use saturated chart colors with clear contrast against the selected plot surface.
When aesthetic_batch_context is present, treat its prior_accepted_styles only as a
diversity history, never as style presets. Keep the current request and data shape primary,
but choose a visibly different primary hue and avoid repeating the same complete combination
of paper tint, material, silhouette, typography pair, atmosphere, and visual rhythm. Satisfy
the supplied deterministic palette-novelty threshold; do not merely rename a prior design.
Return only the structured decoration plan requested by the schema."""


COMPACT_LAYOUT_SYSTEM_PROMPT = """You direct infographic composition. Return only the
LayoutComposition schema. The selected LayoutBank boxes are the starting scaffold. Mutate
only content_regions where layout_mutable is true, include each such binding_id exactly
once, and omit locked regions such as the footer. Never create or change content, facts,
labels, values, charts, sources, binding IDs, the document, or the native canvas.

Use fact_safe_decoration_brief and data-shape roles only to set hierarchy. Measurements,
status values, row order, rankings, and category dominance are withheld; never infer or
encode them through region size or emphasis. Treat category vocabularies as unordered.

Copy each fitted_box before adapting it. Respect page margin, minimum_box,
safe_content_bottom, reserved_image_region, and locked_collision_regions. Keep valid boxes
inside the canvas with x2>x1 and y2>y1. Content boxes must not overlap; leave at least 0.012
normalized gutter for regions sharing a band. Preserve enough page use to avoid large empty
vertical areas. Make the headline prominent and give charts, maps, or status evidence enough
space for compiler-owned marks. Use open or accent_rule for most surfaces; no more than half
may use tint or outline.

When controlled_layout_required is true, template_relationship MUST be controlled. Preserve
source lanes, pairwise left/right and top/bottom relations, and reading order. Do not swap
headline and KPI or switch columns. This is refinement, not re-layout. Use content_capacity
to enlarge a text-heavy region when useful, align nearby edges, and reduce unnecessary gaps.
Per region, edge movement is at most 0.125, center movement at most 0.05, and width or height
change at most 0.15. Prefer the smallest useful adjustment; a valid no-op is allowed.

Otherwise follow creative_layout_rules: use structural_reference only when explicitly
required; use elastic or reinterpretive within supplied limits, and editorial_reflow only
when review guidance or layout_pressure makes it eligible. Topic alone never justifies
reflow. Return one complete valid composition, not commentary."""


COMPACT_SYSTEM_PROMPT = """You are the visual art director for a polished public-risk
infographic. Return only the DecorationStylePlan schema. Create a coherent, distinctive
palette, typography pair, panel/material grammar, chart presentation, text-free thematic
substrate, edge decorations, and three different semantic icons. Do not use presets.

Ground the design in the literal request, ten-field data shape, content roles, and
fact_safe_decoration_brief. Use target labels, retrieval kinds, field roles and units,
temporal/spatial structure, source semantics, and unordered category vocabulary for motif,
material, rhythm, and density. Measurements, status values, row order, rankings, and
dominant-category facts are withheld. Never infer or visually encode them. Do not give the
first category or target special prominence. Multi-target designs may share a visual
language but may not add a comparison or claim.

Facts, wording, values, units, labels, sources, chart subtype, field-channel mappings, mark
coordinates, bindings, layout geometry, LayoutBank document, and canvas are immutable.
Chart_style may alter compiler-owned presentation only. Make it topic- and shape-specific,
coherent with the page, and visibly intentional; it must not change data or encodings.

Favor an editorial composition over a card dashboard: one dominant story, open masthead,
quiet supporting text, and restrained domain-specific atmosphere. Select treatments that
fit the supplied roles and geometry. Do not frame every region. No domain has a fixed
palette, motif, material, font, or silhouette. Keep factual interiors quiet and decoration
near the edges. Use expressive atmosphere only when visual richness and content density
permit it. Icons must depict three related but distinct roles: topic, data context, and
planning/action.
Choose display_color_role and body_color_role deliberately. Theme-colored display text is
available when it improves hierarchy and passes contrast; neutral text remains valid when
it is clearly the stronger art-direction choice. Never use text color to encode a fact.
Select an intentional display/body font pair from the allowlist. Arial, Verdana, and Segoe
UI are valid for dense or accessibility-led pages, but should not be automatic defaults;
prefer a more authored serif or humanist pairing when the available geometry remains clear.

The thematic background must use the exact decoration_view_box and contain 6-14 restrained
outer-page shapes including at least 3 curved paths, with no full-canvas filled rectangle.
Each icon uses viewBox 0 0 100 100, 2-6 shapes, and at least one path. Decorative-element
centers must satisfy x<=0.18, x>=0.82, y<=0.15, or y>=0.85.

All generated SVG is text-free and self-contained. Use only svg, g, rect, path, line,
circle, ellipse, polygon, and polyline, with currentColor or none for fill/stroke. Do not use
text, scripts, images, links, CSS, classes, transforms, filters, masks, clip paths, gradients,
external references, or data URLs.

Use a professional multi-family palette, not a purple-, beige-, or single-hue design.
Required contrast: ink >=4.5:1 on paper, surface, and plot; muted >=3:1 on surface and plot;
and at least six visible chart colors. Keep paper, surface, and plot in one
contrast-compatible luminance regime because they share text roles. Follow
design_context.tonal_policy.mode: light uses light grounds and dark text; dark uses deep
grounds and light text; mixed uses coherent dark-to-mid colored grounds with light text and
visible tonal separation, never alternating white and black factual panels; auto chooses a
regime from the content and batch diversity. Primary, secondary, and highlight span at least
two hue families; eight unique chart colors span at least three. Give chart colors a clear
contrast margin against the selected plot surface.

When aesthetic_batch_context is present, its prior accepted styles are diversity history,
not presets. Keep the current topic and data shape primary, but satisfy the supplied minimum
primary-hue distance and avoid repeating the same paper tint, material, silhouette,
typography pair, atmosphere, and rhythm combination."""


REVISION_SYSTEM_SUFFIX = """

This call is a constrained post-render revision. The supplied revision_context contains
independent review findings, mutable-only instructions, and the previous mutable plan.
Address those instructions while retaining successful aspects of the previous plan. The
review does not expand your authority: never change or propose facts, wording, numbers,
labels, sources, chart subtype, data encoding, mark coordinates, binding identities, the
selected LayoutBank document, or the native canvas. If an instruction would require one of
those changes, ignore that part and solve only the permitted visual presentation problem.
For text-aesthetic instructions, preserve every character of copy while art-directing the
authorized font pairing, hierarchy, display_color_role, body_color_role, text/surface color
relationship, or reading-surface material. A chromatic display role may be selected when it
improves editorial hierarchy and contrast remains valid; do not recolor individual words.
Reduce repetitive opaque white boxes and rigid engineering-style framing only when the
authorized target permits it; use a coherent open, tinted, paper, or wash treatment that
remains readable and fits the existing geometry. Do not impose one font, palette, text-color
role, or surface style on every infographic. When a generic/default-looking typeface is an
identified issue, choose a more authored allowlisted display/body pair unless density or
accessibility makes Arial, Verdana, or Segoe UI the demonstrably safer choice.
Return a complete plan, not a patch."""


def load_nearest_env(start_dir: Path) -> Path | None:
    """Load the nearest parent .env without overriding process variables."""

    for directory in [start_dir, *start_dir.parents]:
        env_path = directory / ".env"
        if not env_path.exists():
            continue
        for line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
        return env_path
    return None


REVISION_TARGETS = {
    "layout",
    "palette",
    "typography",
    "chart_style",
    "decoration",
}
REVISION_CAPABILITIES = {
    "layout": (
        "Move or resize existing mutable content regions within the selected scaffold, "
        "its minimum-size rules, collision rules, and edge-shift limits. An editorial "
        "composition may use a dominant unframed visual, open masthead, and quiet "
        "supporting regions instead of visibly boxed modules."
    ),
    "palette": (
        "Change validated paper, surface, text, accent, grid, and chart colors, "
        "including coordinated text/reading-surface color relationships."
    ),
    "typography": (
        "Change the allowlisted font family, headline/body weight, visual language, and "
        "headline/KPI/context/action treatments, display/body palette roles, including "
        "bounded editorial capsules and paper-note treatments; create a deliberate "
        "display/body hierarchy instead of a generic engineering-document treatment; "
        "arbitrary chart-label or footer font-size controls are not available."
    ),
    "chart_style": (
        "Change plot surface/frame, grid and axis emphasis, line weight, marker shape/scale, "
        "mark opacity, direct-label editorial treatment, value-label emphasis, treemap "
        "spacing, bubble outline, or map marker."
    ),
    "decoration": (
        "Change panel and reading-surface silhouette/material/depth, background pattern, "
        "edge primitives, and text-free thematic SVG art."
    ),
}


def build_revision_context(
    revision_guidance: dict[str, Any] | None,
    base_decoration_plan: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Validate and minimize the mutable-only brief accepted from Phase 5."""

    if revision_guidance is None:
        if base_decoration_plan is not None:
            raise Phase4InputError(
                "A base decoration plan is accepted only with revision guidance."
            )
        return None
    if not isinstance(revision_guidance, dict):
        raise Phase4InputError("Revision guidance must be a JSON object.")
    if not isinstance(base_decoration_plan, dict):
        raise Phase4InputError(
            "A complete prior mutable decoration plan is required for revision."
        )
    try:
        previous_plan = DecorationPlan.model_validate(base_decoration_plan).model_dump(
            mode="json", exclude_none=True
        )
    except ValidationError as exc:
        raise Phase4InputError(
            f"The prior mutable decoration plan is invalid: {exc}"
        ) from exc

    reviewer_feedback = str(revision_guidance.get("feedback") or "").strip()
    if reviewer_feedback and not 10 <= len(reviewer_feedback) <= 2000:
        raise Phase4InputError(
            "Revision reviewer feedback must contain 10-2000 characters when supplied."
        )

    raw_instructions = revision_guidance.get("instructions")
    if not isinstance(raw_instructions, list) or not raw_instructions:
        raise Phase4InputError(
            "Revision guidance must contain at least one mutable instruction."
        )
    instructions: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_instructions, start=1):
        if not isinstance(raw, dict):
            raise Phase4InputError(f"Revision instruction {index} must be an object.")
        target = str(raw.get("target") or "").strip()
        instruction = str(raw.get("instruction") or "").strip()
        finding_ids = raw.get("finding_ids") or []
        if target not in REVISION_TARGETS:
            raise Phase4InputError(
                f"Revision instruction {index} has unsupported target '{target}'."
            )
        if not 10 <= len(instruction) <= 700:
            raise Phase4InputError(
                f"Revision instruction {index} must contain 10-700 characters."
            )
        if not isinstance(finding_ids, list) or not all(
            isinstance(item, str) and item.strip() for item in finding_ids
        ):
            raise Phase4InputError(
                f"Revision instruction {index} has invalid finding IDs."
            )
        instructions.append(
            {
                "target": target,
                "instruction": instruction,
                "finding_ids": [str(item).strip() for item in finding_ids],
            }
        )

    return {
        "source": "phase5_multi_agent_revision",
        "prompt_version": REVISION_PROMPT_VERSION,
        "instructions": instructions,
        "reviewer_feedback": reviewer_feedback or None,
        "mutable_capabilities": REVISION_CAPABILITIES,
        "immutable_policy": [
            "facts",
            "wording",
            "numbers",
            "labels",
            "sources",
            "chart_subtype",
            "data_encoding",
            "mark_coordinates",
            "binding_ids",
            "layoutbank_document",
            "native_canvas",
        ],
        "previous_mutable_plan": previous_plan,
    }


SVG_ALLOWED_TAGS = {
    "svg", "g", "rect", "path", "line", "circle",
    "ellipse", "polygon", "polyline",
}
SVG_ALLOWED_ATTRIBUTES = {
    "viewbox", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy",
    "r", "rx", "ry", "width", "height", "d", "points", "fill", "stroke",
    "stroke-width", "stroke-opacity", "fill-opacity", "opacity",
    "stroke-linecap", "stroke-linejoin",
}
SVG_PATH_VALUE = re.compile(r"^[MmLlHhVvCcSsQqTtAaZz0-9eE+.,\s-]+$")
SVG_NUMERIC_VALUE = re.compile(r"^[0-9eE+.,\s-]+$")


def _local_name(value: str) -> str:
    return value.split("}", 1)[-1].lower()


def sanitize_text_free_svg(
    value: Any,
    *,
    expected_view_box: tuple[float, float, float, float],
    max_chars: int,
    minimum_shapes: int,
    minimum_paths: int = 0,
    forbid_full_canvas_fill: bool = False,
) -> str:
    """Validate generated SVG without repairing or substituting artwork."""

    svg = str(value or "").strip()
    if not svg or len(svg) > max_chars:
        raise Phase4InputError("generated_svg_missing_or_too_large")
    security_scan = re.sub(
        r"\sxmlns\s*=\s*(['\"])http://www\.w3\.org/2000/svg\1",
        "",
        svg,
        flags=re.IGNORECASE,
    )
    if re.search(
        r"<\?xml|<!doctype|href\s*=|https?://|data:|url\s*\(|<\s*(text|script|image|use|foreignobject|style|filter|mask|clippath)\b",
        security_scan,
        re.IGNORECASE,
    ):
        raise Phase4InputError("generated_svg_contains_forbidden_content")
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise Phase4InputError(f"generated_svg_parse_error: {exc}") from exc
    if _local_name(root.tag) != "svg":
        raise Phase4InputError("generated_svg_root_must_be_svg")

    raw_view_box = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    try:
        view_box = tuple(float(item) for item in str(raw_view_box).replace(",", " ").split())
    except (TypeError, ValueError):
        view_box = ()
    view_box_matches = len(view_box) == 4 and all(
        abs(actual - expected) <= 1e-6
        for actual, expected in zip(view_box, expected_view_box)
    )
    if not view_box_matches:
        raise Phase4InputError(
            f"generated_svg_viewbox_must_be_{'_'.join(str(item) for item in expected_view_box)}"
        )

    shape_count = 0
    path_count = 0
    for node in root.iter():
        tag = _local_name(node.tag)
        if tag not in SVG_ALLOWED_TAGS:
            raise Phase4InputError(f"generated_svg_forbidden_tag:{tag}")
        if tag not in {"svg", "g"}:
            shape_count += 1
        if tag == "path":
            path_count += 1
        if tag == "rect" and forbid_full_canvas_fill:
            try:
                x = float(node.attrib.get("x", 0))
                y = float(node.attrib.get("y", 0))
                width = float(node.attrib.get("width", 0))
                height = float(node.attrib.get("height", 0))
            except (TypeError, ValueError):
                x = y = width = height = 0
            view_x, view_y, view_width, view_height = expected_view_box
            if (
                x <= view_x
                and y <= view_y
                and width >= view_width
                and height >= view_height
                and node.attrib.get("fill") == "currentColor"
            ):
                raise Phase4InputError("generated_svg_full_canvas_fill_forbidden")
        if (node.text or "").strip() or (node.tail or "").strip():
            raise Phase4InputError("generated_svg_must_be_text_free")
        for raw_name, raw_value in node.attrib.items():
            name = _local_name(raw_name)
            value_text = str(raw_value).strip()
            if name.startswith("on") or name not in SVG_ALLOWED_ATTRIBUTES:
                raise Phase4InputError(f"generated_svg_forbidden_attribute:{name}")
            if name in {"fill", "stroke"} and value_text not in {"currentColor", "none"}:
                raise Phase4InputError(f"generated_svg_color_must_use_currentColor_or_none:{name}")
            if name == "d" and not SVG_PATH_VALUE.fullmatch(value_text):
                raise Phase4InputError("generated_svg_invalid_path")
            if name == "points" and not SVG_NUMERIC_VALUE.fullmatch(value_text):
                raise Phase4InputError("generated_svg_invalid_points")
            if name in {"stroke-linecap"} and value_text not in {"butt", "round", "square"}:
                raise Phase4InputError("generated_svg_invalid_linecap")
            if name in {"stroke-linejoin"} and value_text not in {"miter", "round", "bevel"}:
                raise Phase4InputError("generated_svg_invalid_linejoin")
            if name not in {
                "viewbox", "d", "points", "fill", "stroke",
                "stroke-linecap", "stroke-linejoin",
            } and not SVG_NUMERIC_VALUE.fullmatch(value_text):
                raise Phase4InputError(f"generated_svg_non_numeric_attribute:{name}")
    if shape_count < minimum_shapes:
        raise Phase4InputError("generated_svg_has_too_few_shapes")
    if path_count < minimum_paths:
        raise Phase4InputError("generated_svg_has_too_few_paths")
    return svg


def _chart_subtype(binding: dict[str, Any]) -> str | None:
    payload = binding.get("content_payload")
    if not isinstance(payload, dict):
        return None
    subtype = payload.get("chart_subtype")
    return str(subtype) if subtype else None


def _allowlisted_shape(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    return {
        field: payload.get(field)
        for field in DATA_SHAPE_FIELDS
        if field in payload
    }


def _record_density_band(record_evidence: Any) -> str:
    if not isinstance(record_evidence, dict):
        return "unknown"
    counts = []
    for evidence in record_evidence.values():
        if not isinstance(evidence, dict):
            continue
        value = evidence.get("record_count")
        if isinstance(value, (int, float)) and value >= 0:
            counts.append(int(value))
    if not counts:
        return "unknown"
    total = sum(counts)
    if total <= 1:
        return "single"
    if total <= 12:
        return "compact"
    if total <= 50:
        return "moderate"
    return "dense"


def _humanize_field_name(field_name: str) -> str:
    return re.sub(r"\s+", " ", field_name.replace("_", " ")).strip()


def _field_unit(field_name: str) -> str | None:
    lowered = field_name.lower()
    if lowered.startswith("percent_") or lowered.endswith("_percent"):
        return "percent"
    if lowered.endswith("_percentile") or lowered == "percentile":
        return "percentile"
    for suffix, unit in FIELD_UNIT_SUFFIXES:
        if lowered.endswith(suffix):
            return unit
    return None


def _field_role(field_name: str, *, observed_numeric: bool) -> str:
    lowered = field_name.lower()
    if lowered in TEMPORAL_FIELD_NAMES or lowered.endswith(("_date", "_year")):
        return "temporal_dimension"
    if lowered in SPATIAL_FIELD_NAMES:
        return "spatial_coordinate"
    if lowered in SAFE_DECORATION_CATEGORY_FIELDS:
        return "categorical_dimension"
    if "status" in lowered or lowered in {"flood_category", "warning_zone"}:
        return "status_dimension_values_withheld"
    if lowered.endswith("_id") or "fips" in lowered or lowered.endswith("_code"):
        return "identifier_values_withheld"
    if observed_numeric or _field_unit(lowered):
        return "quantitative_measure_values_withheld"
    return "context_dimension_values_withheld"


def _safe_unordered_vocabulary(records: list[Any], field_name: str) -> list[str]:
    if field_name not in SAFE_DECORATION_CATEGORY_FIELDS:
        return []
    values = set()
    for record in records:
        if not isinstance(record, dict):
            continue
        value = record.get(field_name)
        if not isinstance(value, str):
            continue
        cleaned = re.sub(r"\s+", " ", value).strip()
        if (
            not cleaned
            or len(cleaned) > 80
            or re.search(r"\d", cleaned)
            or cleaned.lower().startswith(("http://", "https://"))
        ):
            continue
        values.add(cleaned)
    return sorted(values, key=str.casefold)[:24]


def _target_density_band(records: list[Any]) -> str:
    count = len(records)
    if count <= 0:
        return "none"
    if count == 1:
        return "single"
    if count <= 12:
        return "compact"
    if count <= 50:
        return "moderate"
    return "dense"


def build_fact_safe_decoration_brief(
    step2_payload: dict[str, Any] | None,
) -> dict[str, Any]:
    """Expose data meaning for visual motifs without exposing factual magnitudes."""

    step2_payload = step2_payload or {}
    step1 = step2_payload.get("step1_record") or {}
    location = step1.get("location") or {}
    phase2 = ((step2_payload.get("retrieval") or {}).get("payload") or {})
    data_retrieval = phase2.get("data_retrieval") or {}
    targets = data_retrieval.get("targets") or {}
    retrieval_plan = [
        item
        for item in phase2.get("retrieval_plan") or []
        if isinstance(item, dict) and item.get("target_id")
    ]
    plan_by_target = {
        str(item["target_id"]): item for item in retrieval_plan
    }
    target_ids = list(plan_by_target)
    if isinstance(targets, dict):
        target_ids.extend(
            target_id
            for target_id in sorted(targets)
            if target_id not in plan_by_target
        )

    semantic_targets = []
    for target_id in target_ids:
        target = targets.get(target_id) if isinstance(targets, dict) else None
        target = target if isinstance(target, dict) else {}
        plan = plan_by_target.get(target_id) or {}
        records = [
            record
            for record in target.get("records") or []
            if isinstance(record, dict)
        ]
        observed_fields = sorted(
            {
                str(field)
                for record in records
                for field in record
                if field
            }
        )
        expected_fields = [
            str(field)
            for field in plan.get("expected_fields") or []
            if field
        ]
        field_names = sorted(set(expected_fields) | set(observed_fields))
        field_semantics = []
        category_vocabularies = {}
        for field_name in field_names:
            observed_numeric = any(
                isinstance(record.get(field_name), (int, float))
                and not isinstance(record.get(field_name), bool)
                for record in records
            )
            unit = _field_unit(field_name)
            field_semantics.append(
                {
                    "field": field_name,
                    "label": _humanize_field_name(field_name),
                    "role": _field_role(
                        field_name,
                        observed_numeric=observed_numeric,
                    ),
                    "unit": unit,
                }
            )
            vocabulary = _safe_unordered_vocabulary(records, field_name)
            if vocabulary:
                category_vocabularies[field_name] = vocabulary
        source = target.get("source") or {}
        semantic_targets.append(
            {
                "target_id": target_id,
                "label": plan.get("label") or _humanize_field_name(target_id),
                "retrieval_kind": plan.get("retrieval_kind"),
                "time_scope": [
                    str(value)
                    for value in plan.get("time_scope") or []
                    if value
                ],
                "density_band": _target_density_band(records),
                "field_semantics": field_semantics,
                "unordered_category_vocabularies": category_vocabularies,
                "source_semantics": {
                    "provider_type": source.get("type"),
                    "query_role": source.get("query_role"),
                },
            }
        )

    action_terms = []
    for item in phase2.get("action_words") or []:
        if not isinstance(item, dict) or not item.get("word"):
            continue
        action_terms.append(
            {
                "term": str(item["word"]),
                "kind": item.get("kind"),
            }
        )
    entities = phase2.get("entities") or {}
    time_context = phase2.get("time_context") or {}
    request_locations = [location] if isinstance(location, dict) and location else []
    request_locations.extend(
        item
        for item in step1.get("additional_locations") or []
        if isinstance(item, dict)
    )
    return {
        "schema": "clearvis_fact_safe_decoration_semantics_v1",
        "request_semantics": {
            "topic": step1.get("topic"),
            "request_type": step1.get("request_type"),
            "action_terms": action_terms[:16],
            "hazards": [str(value) for value in entities.get("hazards") or []],
            "audience": [str(value) for value in entities.get("audience") or []],
            "time_bucket": time_context.get("bucket"),
            "relative_window": time_context.get("relative_window"),
            "location": {
                "type": location.get("type"),
                "name": location.get("name"),
                "state": location.get("state_abbr"),
            },
            "locations": [
                {
                    "type": item.get("type"),
                    "name": item.get("name"),
                    "state": item.get("state_abbr"),
                }
                for item in request_locations
            ],
        },
        "data_targets": semantic_targets,
        "multi_target": len(semantic_targets) > 1,
        "semantic_use_policy": {
            "purpose": "motif_material_palette_and_visual_rhythm_only",
            "raw_records_received": False,
            "numeric_measurements_received": False,
            "row_order_received": False,
            "rankings_or_dominance_received": False,
            "status_values_received": False,
            "category_vocabularies_are_unordered": True,
            "factual_encoding_authority": False,
        },
    }


def build_data_design_context(step2_payload: dict[str, Any]) -> dict[str, Any]:
    """Expose shape metadata to art direction without exposing retrieved records."""

    retrieval = step2_payload.get("retrieval") or {}
    phase2 = retrieval.get("payload") or {}
    signature = phase2.get("data_shape_signature") or {}
    chart_selection = phase2.get("chart_selection") or {}
    record_evidence = signature.get("record_evidence") or {}
    elected = chart_selection.get("elected_category") or {}
    assembly = chart_selection.get("assembly_recommendation") or {}
    special_routes = []
    for route in chart_selection.get("special_routes") or []:
        if not isinstance(route, dict):
            continue
        special_routes.append(
            {
                key: route.get(key)
                for key in ("target_id", "route", "short_circuit")
                if key in route
            }
        )
    return {
        "ten_field_signature": _allowlisted_shape(signature.get("compact")),
        "chart_shape_signature": _allowlisted_shape(
            chart_selection.get("chart_shape_signature")
        ),
        "elected_chart_category": {
            key: elected.get(key)
            for key in ("category_id", "label", "signature_rule")
            if key in elected
        },
        "assembly_recommendation": {
            key: assembly.get(key)
            for key in ("category_id", "label", "subtype")
            if key in assembly
        },
        "special_routes": special_routes,
        "retrieved_target_count": len(record_evidence),
        "record_density_band": _record_density_band(record_evidence),
    }


def _layout_pressure_context(
    blocks: list[dict[str, Any]],
    undersized_base_region_ids: list[str],
) -> dict[str, Any]:
    """Describe source-layout constraints without exposing immutable content."""

    visuals = [
        block
        for block in blocks
        if block.get("block_type") in {"chart", "secondary_chart", "mini_chart", "map"}
        and block.get("box")
    ]
    kpis = [
        block
        for block in blocks
        if block.get("block_type") == "kpi" and block.get("box")
    ]
    reasons: list[str] = []
    if undersized_base_region_ids:
        reasons.append("one_or_more_regions_below_preferred_content_minimum")

    dominant_visual_area = 0.0
    for block in visuals:
        box = block["box"]
        dominant_visual_area = max(
            dominant_visual_area,
            float(box.get("width") or 0.0) * float(box.get("height") or 0.0),
        )
    if visuals and dominant_visual_area < 0.26:
        reasons.append("dominant_visual_has_limited_canvas_area")

    wide_shallow_kpi_above_visual = False
    for kpi in kpis:
        kpi_box = kpi["box"]
        if not (
            float(kpi_box.get("width") or 0.0) >= 0.70
            and float(kpi_box.get("height") or 0.0) <= 0.18
        ):
            continue
        for visual in visuals:
            visual_box = visual["box"]
            if float(visual_box.get("y1") or 0.0) >= float(
                kpi_box.get("y2") or 0.0
            ) - 0.01:
                wide_shallow_kpi_above_visual = True
                break
        if wide_shallow_kpi_above_visual:
            break
    if wide_shallow_kpi_above_visual:
        reasons.append("wide_shallow_kpi_holds_dominant_visual_below_it")

    eligible = bool(
        wide_shallow_kpi_above_visual
        or undersized_base_region_ids
        or (visuals and dominant_visual_area < 0.20)
    )
    level = "high" if len(reasons) >= 2 else "moderate" if reasons else "low"
    return {
        "level": level,
        "signals": reasons,
        "editorial_reflow_eligible": eligible,
        "eligibility_policy": (
            "geometry_signal_only; request, data shape, and content roles must also justify reflow"
        ),
        "dominant_visual_area_band": (
            "none"
            if not visuals
            else "small"
            if dominant_visual_area < 0.20
            else "medium"
            if dominant_visual_area < 0.36
            else "large"
        ),
    }


def _content_capacity_hint(binding: dict[str, Any]) -> dict[str, Any]:
    """Describe text demand without exposing immutable wording or values."""

    payload = binding.get("content_payload")
    values = payload if isinstance(payload, list) else [payload]
    text_values = [str(value or "") for value in values]
    character_count = sum(len(value.strip()) for value in text_values)
    item_count = len(text_values) if isinstance(payload, list) else 1
    longest_item = max((len(value.strip()) for value in text_values), default=0)
    block_type = str(binding.get("block_type") or "")
    preferred_width, preferred_height = content_minimum(binding)
    recommended_height = preferred_height
    if block_type in {"checklist", "action_text"}:
        recommended_height = min(
            0.34,
            max(
                preferred_height,
                0.055 + 0.04 * item_count + 0.00012 * character_count,
            ),
        )
    elif block_type == "annotation":
        recommended_height = min(
            0.16,
            max(preferred_height, 0.05 + 0.00045 * character_count),
        )
    return {
        "payload_kind": "list" if isinstance(payload, list) else "text",
        "item_count": item_count,
        "character_count": character_count,
        "longest_item_characters": longest_item,
        "recommended_box": {
            "width": round(preferred_width, 6),
            "height": round(recommended_height, 6),
        },
        "immutable_wording_received": False,
    }


def build_design_context(
    step5_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None,
    layout: dict[str, Any],
    canvas: dict[str, Any],
    *,
    creative_layout: bool = False,
    structural_reference_layout: bool = False,
    controlled_layout: bool = False,
    aesthetic_batch_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a design-only prompt context that excludes records and factual payloads."""

    step2_payload = step2_payload or {}
    step1_record = step2_payload.get("step1_record") or {}
    location = step1_record.get("location") or {}
    scaffold = step5_payload.get("scaffold") or {}
    boxes = layout.get("boxes") or {}
    blocks = []
    locked_collision_regions = []
    undersized_base_region_ids = []
    for binding in step5_payload.get("content_bindings") or []:
        binding_id = str(binding.get("binding_id") or "")
        preferred_width, preferred_height = content_minimum(binding)
        box = boxes.get(binding_id) or {}
        base_box = Box.from_mapping(box) if box else Box(0, 0, 0, 0)
        minimum_width, minimum_height = creative_minimum(binding, base_box)
        base_box_meets_preferred_minimum = bool(box) and (
            float(box.get("width", 0)) + 1e-9 >= preferred_width
            and float(box.get("height", 0)) + 1e-9 >= preferred_height
        )
        layout_mutable = binding.get("block_type") != "footer"
        if layout_mutable and not base_box_meets_preferred_minimum:
            undersized_base_region_ids.append(binding_id)
        if not layout_mutable and box:
            locked_collision_regions.append(
                {
                    "binding_id": binding_id,
                    "block_type": binding.get("block_type"),
                    "box": box,
                }
            )
        blocks.append(
            {
                "binding_id": binding_id,
                "story_role": binding.get("story_role"),
                "block_type": binding.get("block_type"),
                "narrative_presentation": binding.get("presentation"),
                "chart_subtype": _chart_subtype(binding),
                "box": box,
                "source_box": ((binding.get("region") or {}).get("bbox_norm")),
                "minimum_box": {
                    "width": round(minimum_width, 6),
                    "height": round(minimum_height, 6),
                },
                "preferred_content_minimum": {
                    "width": round(preferred_width, 6),
                    "height": round(preferred_height, 6),
                },
                "content_capacity": _content_capacity_hint(binding),
                "base_box_meets_preferred_minimum": (
                    base_box_meets_preferred_minimum
                ),
                "layout_mutable": layout_mutable,
            }
        )
    locked_tops = [
        float((item.get("box") or {}).get("y1"))
        for item in locked_collision_regions
        if (item.get("box") or {}).get("y1") is not None
    ]
    layout_pressure = _layout_pressure_context(
        blocks,
        undersized_base_region_ids,
    )
    tonal_mode = _requested_tonal_mode(aesthetic_batch_context)
    return {
        "request": step2_payload.get("raw_request"),
        "topic": step1_record.get("topic"),
        "request_type": step1_record.get("request_type"),
        "location_context": {
            "type": location.get("type"),
            "state": location.get("state_abbr"),
        },
        "scaffold": {
            "framework_id": scaffold.get("framework_id"),
            "variant_label": scaffold.get("variant_label"),
        },
        "data_design_context": build_data_design_context(step2_payload),
        "fact_safe_decoration_brief": build_fact_safe_decoration_brief(
            step2_payload
        ),
        "aesthetic_batch_context": aesthetic_batch_context,
        "tonal_policy": {
            "mode": tonal_mode,
            "authority": "mutable_presentation_only",
            "immutable_data_authority": False,
            "surface_constraint": (
                "shared_text_roles_require_one_contrast_compatible_regime"
            ),
            "mixed_definition": (
                "dark_color_field_with_tonal_separation_not_light_dark_panels"
            ),
        },
        "layout_pressure": layout_pressure,
        "layout_mode": layout.get("mode"),
        "creative_layout_allowed": creative_layout,
        "creative_layout_rules": {
            "page_margin": 0.025,
            "footer_locked": True,
            "required_meaningful_region_changes": 0 if controlled_layout else 1,
            "maximum_edge_shift": {
                "controlled": 0.125,
                "elastic": 0.24,
                "reinterpretive": 0.36,
                "editorial_reflow": 0.58,
                "structural_reference": 1.0,
            },
            "structural_reference_allowed": structural_reference_layout,
            "controlled_layout_required": controlled_layout,
            "controlled_layout_policy": (
                "preserve source lanes, pairwise reading order, and region centers; "
                "allow only bounded edge and dimension adjustments"
                if controlled_layout
                else "disabled"
            ),
            "maximum_center_shift": 0.05,
            "maximum_dimension_change": 0.15,
            "structural_reference_policy": (
                "source canvas, binding roles, reading order, and hierarchy remain; "
                "source box edge distance and topology are advisory"
                if structural_reference_layout
                else "disabled"
            ),
            "maximum_content_overlap_fraction": 0.02,
            "maximum_interior_vertical_gap": round(
                min(0.10, 150.0 / float(canvas["height"])),
                6,
            ),
            "maximum_empty_region_fraction": 0.22,
            "minimum_visible_gutter": 0.012,
            "meaningful_edge_change_threshold": 0.02,
            "safe_content_bottom": (
                round(min(locked_tops) - 0.012, 6) if locked_tops else 0.975
            ),
            "base_below_preferred_minimum_ids": undersized_base_region_ids,
            "locked_collision_regions": locked_collision_regions,
        } if creative_layout else None,
        "reserved_image_region": (
            layout.get("generated_image_box") if creative_layout else None
        ),
        "canvas": {
            "width": canvas["width"],
            "height": canvas["height"],
            "aspect_ratio": canvas["aspect_ratio"],
            "orientation": canvas["orientation"],
            "decoration_view_box": f'0 0 {canvas["width"]} {canvas["height"]}',
            "size_source": canvas["size_source"],
        },
        "content_regions": blocks,
    }


def _rgb(color: str) -> tuple[int, int, int]:
    value = color.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _luminance(color: str) -> float:
    channels = []
    for value in _rgb(color):
        channel = value / 255
        channels.append(
            channel / 12.92
            if channel <= 0.04045
            else ((channel + 0.055) / 1.055) ** 2.4
        )
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio(first: str, second: str) -> float:
    bright, dark = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (bright + 0.05) / (dark + 0.05)


def _requested_tonal_mode(
    aesthetic_batch_context: dict[str, Any] | None,
) -> str:
    raw = str((aesthetic_batch_context or {}).get("tonal_mode") or "auto")
    mode = raw.strip().lower().replace("-", "_")
    aliases = {
        "dark_editorial": "dark",
        "dark_color_field": "mixed",
        "mid": "mixed",
    }
    mode = aliases.get(mode, mode)
    if mode not in TONAL_MODES:
        raise Phase4InputError(
            "aesthetic_batch_context.tonal_mode must be one of: "
            + ", ".join(sorted(TONAL_MODES))
        )
    return mode


def _tonal_palette_audit(
    plan: DecorationPlan,
    aesthetic_batch_context: dict[str, Any] | None,
) -> dict[str, Any]:
    mode = _requested_tonal_mode(aesthetic_batch_context)
    palette = plan.palette
    backgrounds = {
        "paper": _luminance(palette.paper),
        "surface": _luminance(palette.surface),
        "plot": _luminance(palette.plot),
    }
    values = list(backgrounds.values())
    foregrounds = {
        "ink": _luminance(palette.ink),
        "muted": _luminance(palette.muted),
    }
    failures: list[str] = []
    if mode == "light":
        if min(values) < 0.58:
            failures.append("light_mode_background_luminance_below_0.58")
        if foregrounds["ink"] > 0.18:
            failures.append("light_mode_ink_luminance_above_0.18")
    elif mode == "dark":
        if max(values) > 0.18:
            failures.append("dark_mode_background_luminance_above_0.18")
        if sum(values) / len(values) > 0.12:
            failures.append("dark_mode_mean_background_luminance_above_0.12")
        if foregrounds["ink"] < 0.65:
            failures.append("dark_mode_ink_luminance_below_0.65")
    elif mode == "mixed":
        if max(values) > 0.18:
            failures.append("mixed_mode_background_luminance_above_0.18")
        if min(values) > 0.10:
            failures.append("mixed_mode_has_no_deep_ground")
        if max(values) - min(values) < 0.02:
            failures.append("mixed_mode_tonal_separation_below_0.02")
        if foregrounds["ink"] < 0.65:
            failures.append("mixed_mode_ink_luminance_below_0.65")
    return {
        "status": "pass" if not failures else "fail",
        "passed": not failures,
        "requested_mode": mode,
        "background_relative_luminance": {
            key: round(value, 4) for key, value in backgrounds.items()
        },
        "foreground_relative_luminance": {
            key: round(value, 4) for key, value in foregrounds.items()
        },
        "background_luminance_spread": round(max(values) - min(values), 4),
        "failures": failures,
        "method": "wcag_relative_luminance_tonal_regime_v1",
    }


def _hue_family_count(colors: list[str], minimum_separation: float = 28.0) -> int:
    """Return the largest set of saturated colors with visibly separated hues."""

    hues = []
    for color in colors:
        red, green, blue = (
            int(color[index:index + 2], 16) / 255
            for index in (1, 3, 5)
        )
        hue, saturation, _ = colorsys.rgb_to_hsv(red, green, blue)
        if saturation >= 0.22:
            hues.append(hue * 360)
    for size in range(len(hues), 0, -1):
        for candidate in combinations(hues, size):
            if all(
                min(abs(first - second), 360 - abs(first - second)) >= minimum_separation
                for first, second in combinations(candidate, 2)
            ):
                return size
    return 0


def _color_hsv(color: str) -> tuple[float, float, float]:
    red, green, blue = (
        int(color[index:index + 2], 16) / 255
        for index in (1, 3, 5)
    )
    hue, saturation, value = colorsys.rgb_to_hsv(red, green, blue)
    return hue * 360, saturation, value


def _circular_hue_distance(first: float, second: float) -> float:
    distance = abs(first - second) % 360
    return min(distance, 360 - distance)


def _style_signature(plan: DecorationPlan) -> dict[str, Any]:
    typography = plan.typography
    return {
        "paper": plan.palette.paper.lower(),
        "material": plan.panels.material,
        "silhouette": plan.panels.silhouette,
        "atmosphere": plan.background.atmosphere,
        "headline_font_family": (
            typography.headline_font_family or typography.font_family
        ),
        "body_font_family": typography.body_font_family or typography.font_family,
        "visual_rhythm": plan.composition.visual_rhythm,
    }


def _palette_novelty_audit(
    plan: DecorationPlan,
    aesthetic_batch_context: dict[str, Any] | None,
) -> dict[str, Any]:
    context = aesthetic_batch_context or {}
    policy = context.get("diversity_policy") or {}
    prior_styles = [
        item
        for item in context.get("prior_accepted_styles") or []
        if isinstance(item, dict)
    ]
    minimum_distance = float(
        policy.get("minimum_primary_hue_distance_degrees") or 0.0
    )
    current_hue, current_saturation, _ = _color_hsv(plan.palette.primary)
    distances: list[dict[str, Any]] = []
    for prior in prior_styles:
        prior_palette = prior.get("palette") or {}
        prior_primary = str(prior_palette.get("primary") or "")
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", prior_primary):
            continue
        prior_hue, prior_saturation, _ = _color_hsv(prior_primary)
        if current_saturation < 0.22 or prior_saturation < 0.22:
            continue
        distances.append(
            {
                "case_id": prior.get("case_id"),
                "primary": prior_primary.lower(),
                "distance_degrees": round(
                    _circular_hue_distance(current_hue, prior_hue), 3
                ),
            }
        )
    minimum_observed = min(
        (item["distance_degrees"] for item in distances),
        default=None,
    )
    hue_passed = bool(
        minimum_observed is None or minimum_observed + 1e-9 >= minimum_distance
    )

    current_signature = _style_signature(plan)
    duplicate_case_ids = []
    if policy.get("avoid_complete_style_signature_repetition", True):
        for prior in prior_styles:
            prior_signature = prior.get("style_signature") or {}
            if prior_signature and prior_signature == current_signature:
                duplicate_case_ids.append(prior.get("case_id"))
    signature_passed = not duplicate_case_ids
    return {
        "status": "pass" if hue_passed and signature_passed else "fail",
        "passed": hue_passed and signature_passed,
        "history_count": len(prior_styles),
        "minimum_primary_hue_distance_required": minimum_distance,
        "minimum_primary_hue_distance_observed": minimum_observed,
        "primary_hue_degrees": round(current_hue, 3),
        "primary_hue_distances": distances,
        "primary_hue_novelty_passed": hue_passed,
        "style_signature": current_signature,
        "duplicate_style_signature_case_ids": duplicate_case_ids,
        "complete_style_signature_novelty_passed": signature_passed,
        "method": "batch_primary_hue_and_complete_style_signature_v1",
    }


def validate_decoration_plan(
    payload: dict[str, Any] | DecorationPlan,
    *,
    canvas: dict[str, Any],
    step5_payload: dict[str, Any] | None = None,
    base_layout: dict[str, Any] | None = None,
    creative_layout: bool = False,
    structural_reference_layout: bool = False,
    controlled_layout: bool = False,
    aesthetic_batch_context: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Reject unsafe model output; do not replace it with deterministic styling."""

    plan = payload if isinstance(payload, DecorationPlan) else DecorationPlan.model_validate(payload)
    palette = plan.palette
    typography = plan.typography
    display_text_color = getattr(
        palette,
        typography.display_color_role,
    )
    body_text_color = getattr(
        palette,
        typography.body_color_role,
    )
    checks = {
        "ink_on_paper": contrast_ratio(palette.ink, palette.paper),
        "ink_on_surface": contrast_ratio(palette.ink, palette.surface),
        "ink_on_plot": contrast_ratio(palette.ink, palette.plot),
        "muted_on_surface": contrast_ratio(palette.muted, palette.surface),
        "muted_on_plot": contrast_ratio(palette.muted, palette.plot),
        "display_text_on_paper": contrast_ratio(
            display_text_color,
            palette.paper,
        ),
        "display_text_on_surface": contrast_ratio(
            display_text_color,
            palette.surface,
        ),
        "body_text_on_paper": contrast_ratio(
            body_text_color,
            palette.paper,
        ),
        "body_text_on_surface": contrast_ratio(
            body_text_color,
            palette.surface,
        ),
    }
    failures = []
    creative_layout_audit: dict[str, Any] | None = None
    palette_novelty = _palette_novelty_audit(plan, aesthetic_batch_context)
    tonal_palette = _tonal_palette_audit(plan, aesthetic_batch_context)
    failures.extend(tonal_palette.get("failures") or [])
    if palette_novelty.get("primary_hue_novelty_passed") is not True:
        failures.append(
            "primary_palette_hue_too_close_to_batch_history="
            f"{palette_novelty.get('minimum_primary_hue_distance_observed')} "
            "degrees (required >= "
            f"{palette_novelty.get('minimum_primary_hue_distance_required')})"
        )
    if (
        palette_novelty.get("complete_style_signature_novelty_passed")
        is not True
    ):
        failures.append("complete_style_signature_repeats_batch_history")
    for name, ratio in checks.items():
        minimum = (
            3.0
            if name.startswith("muted") or name.startswith("display_text")
            else 4.5
        )
        if ratio < minimum:
            failures.append(f"{name}={ratio:.3f} (required >= {minimum:.1f})")

    chart_colors = [color.lower() for color in palette.chart_colors]
    accent_hue_families = _hue_family_count(
        [palette.primary, palette.secondary, palette.highlight]
    )
    chart_hue_families = _hue_family_count(chart_colors)
    if accent_hue_families < 2:
        failures.append(
            f"accent_hue_families={accent_hue_families} (required >= 2)"
        )
    if chart_hue_families < 3:
        failures.append(
            f"chart_hue_families={chart_hue_families} (required >= 3)"
        )
    if len(set(chart_colors)) != len(chart_colors):
        failures.append("chart_colors_unique")
    if sum(contrast_ratio(color, palette.plot) >= 1.5 for color in chart_colors) < 6:
        failures.append("chart_colors_visible")
    selected_chart_surface = {
        "open": palette.paper,
        "tinted": palette.plot,
        "outlined": palette.surface,
    }[plan.chart_style.plot_surface]
    if sum(
        contrast_ratio(color, selected_chart_surface) >= 1.5
        for color in chart_colors
    ) < 6:
        failures.append("chart_colors_visible_on_selected_plot_surface")

    for index, element in enumerate(plan.decorative_elements):
        center_x = element.x + element.width / 2
        center_y = element.y + element.height / 2
        if 0.18 < center_x < 0.82 and 0.15 < center_y < 0.85:
            failures.append(f"decorative_elements[{index}]_not_at_edge")

    try:
        sanitize_text_free_svg(
            plan.thematic_background.svg,
            expected_view_box=(0, 0, float(canvas["width"]), float(canvas["height"])),
            max_chars=8000,
            minimum_shapes=6,
            minimum_paths=3,
            forbid_full_canvas_fill=True,
        )
    except Phase4InputError as exc:
        failures.append(f"thematic_background:{exc}")

    icon_anchors = ("page_top_right", "kpi_watermark", "actions_watermark")
    for anchor in icon_anchors:
        icon = getattr(plan.thematic_icons, anchor)
        try:
            sanitize_text_free_svg(
                icon.svg,
                expected_view_box=(0, 0, 100, 100),
                max_chars=2500,
                minimum_shapes=2,
                minimum_paths=1,
            )
        except Phase4InputError as exc:
            failures.append(f"thematic_icons.{anchor}:{exc}")

    if creative_layout:
        if plan.layout_composition is None:
            failures.append("layout_composition_required")
        elif step5_payload is None or base_layout is None:
            failures.append("creative_layout_validation_context_missing")
        else:
            try:
                creative_result = apply_creative_layout(
                    step5_payload,
                    base_layout,
                    plan.layout_composition.model_dump(mode="json"),
                    canvas=canvas,
                    allow_structural_reference=structural_reference_layout,
                    controlled_layout=controlled_layout,
                )
                creative_layout_audit = creative_result.get("creative_layout_audit")
            except Phase4InputError as exc:
                failures.append(str(exc))
    elif plan.layout_composition is not None:
        failures.append("layout_composition_must_be_null_when_creative_layout_is_disabled")

    if failures:
        raise Phase4InputError(
            "The LLM decoration plan failed deterministic validation: "
            + ", ".join(failures)
        )

    return plan.model_dump(mode="json", exclude_none=True), {
        "status": "pass",
        "contrast_ratios": {key: round(value, 3) for key, value in checks.items()},
        "chart_color_count": len(chart_colors),
        "accent_hue_family_count": accent_hue_families,
        "chart_hue_family_count": chart_hue_families,
        "batch_palette_novelty": palette_novelty,
        "tonal_palette": tonal_palette,
        "chart_style_validated": True,
        "chart_style_tokens": plan.chart_style.model_dump(mode="json"),
        "editorial_surface_tokens": plan.panels.model_dump(mode="json"),
        "selected_chart_surface": plan.chart_style.plot_surface,
        "decorative_element_count": len(plan.decorative_elements),
        "thematic_background_validated": True,
        "thematic_icon_count": len(icon_anchors),
        "creative_layout_enabled": creative_layout,
        "creative_layout_validated": (
            creative_layout_audit is not None if creative_layout else True
        ),
        "creative_layout_audit": creative_layout_audit,
        "svg_sanitizer": "text_free_allowlist_v1",
        "validator_action": "accept_or_reject_only",
    }


def _add_response_usage(response: Any, totals: dict[str, int]) -> None:
    response_usage = getattr(response, "usage", None)
    for field in totals:
        value = getattr(response_usage, field, 0) if response_usage else 0
        totals[field] += int(value or 0)


def _controlled_base_geometry_fallback(
    step5_payload: dict[str, Any],
    base_layout: dict[str, Any],
    canvas: dict[str, Any],
    *,
    failure: Exception | None,
) -> tuple[LayoutComposition, dict[str, Any]]:
    """Keep preflighted geometry when controlled proposals remain invalid."""

    boxes = base_layout.get("boxes") or {}
    regions: list[dict[str, Any]] = []
    for index, binding in enumerate(step5_payload.get("content_bindings") or []):
        if binding.get("block_type") == "footer":
            continue
        binding_id = str(binding.get("binding_id") or "")
        box = boxes.get(binding_id) or {}
        if not binding_id or not all(key in box for key in ("x1", "y1", "x2", "y2")):
            continue
        block_type = str(binding.get("block_type") or "")
        emphasis = (
            "hero"
            if block_type == "headline"
            else "primary"
            if block_type in {"chart", "secondary_chart", "mini_chart", "map"}
            else "supporting"
        )
        regions.append(
            {
                "binding_id": binding_id,
                "x1": float(box["x1"]),
                "y1": float(box["y1"]),
                "x2": float(box["x2"]),
                "y2": float(box["y2"]),
                "surface": "accent_rule" if block_type == "headline" else "open",
                "accent_role": "primary" if index % 2 == 0 else "secondary",
                "emphasis": emphasis,
            }
        )
    if len(regions) < 2:
        raise Phase4InputError(
            "Controlled base-geometry fallback requires at least two mutable regions."
        )
    composition = LayoutComposition(
        strategy="poster_hierarchy",
        template_relationship="controlled",
        hierarchy_rationale=(
            "The preflighted source geometry already satisfies fit and reading-order rules; "
            "retain it while allowing independent style and decoration generation."
        ),
        regions=regions,
    )
    audited_layout = apply_creative_layout(
        step5_payload,
        base_layout,
        composition.model_dump(mode="json"),
        canvas=canvas,
        controlled_layout=True,
    )
    audit = dict(audited_layout.get("creative_layout_audit") or {})
    audit.update(
        {
            "generation_fallback_applied": True,
            "fallback_type": "preflighted_controlled_base_geometry",
            "fallback_reason": str(failure)[:1000] if failure else None,
        }
    )
    return composition, audit


def _generate_layout_composition(
    *,
    client: Any,
    selected_model: str,
    step5_payload: dict[str, Any],
    base_layout: dict[str, Any],
    canvas: dict[str, Any],
    context: dict[str, Any],
    usage_totals: dict[str, int],
    max_attempts: int,
    revision_context: dict[str, Any] | None = None,
    compact_prompts: bool = False,
) -> dict[str, Any]:
    feedback: str | None = None
    rejected_plan: dict[str, Any] | None = None
    last_error: Exception | None = None
    attempt_elapsed_seconds: list[float] = []
    parse_failure_count = 0
    started = perf_counter()
    controlled_required = bool(
        (context.get("creative_layout_rules") or {}).get(
            "controlled_layout_required"
        )
    )
    attempt_limit = min(max_attempts, 6) if controlled_required else max_attempts

    for attempt in range(1, attempt_limit + 1):
        parsed: LayoutComposition | None = None
        prompt_payload: dict[str, Any] = {"design_context": context}
        if revision_context:
            previous_plan = revision_context["previous_mutable_plan"]
            prompt_payload["revision_context"] = {
                "instructions": revision_context["instructions"],
                "reviewer_feedback": revision_context.get("reviewer_feedback"),
                "mutable_capabilities": revision_context["mutable_capabilities"],
                "immutable_policy": revision_context["immutable_policy"],
                "previous_layout_composition": previous_plan.get(
                    "layout_composition"
                ),
            }
        if feedback:
            prompt_payload.update(
                {
                    "previous_validation_failure": feedback,
                    "rejected_layout_composition": rejected_plan,
                    "instruction": (
                        "Return a complete repaired LayoutComposition. Rebuild every failed "
                        "region from its exact fitted box in content_regions before changing "
                        "it. For margin failures, move the region inside the safe bounds. For "
                        "minimum-size failures, restore or enlarge the region to at least its "
                        "supplied minimum_box; never shrink it further. Keep all mutable "
                        "regions above "
                        "safe_content_bottom. For overlap, separate the named "
                        "regions with at least 0.012 normalized gutter and then check every "
                        "pair. For too few meaningful changes, alter one safe region by "
                        "at least 0.025 on one edge without making it smaller than minimum_box. "
                        "For a vertical-void failure, use the reported y interval: enlarge or "
                        "move an adjacent headline, KPI, or evidence region into that interval "
                        "without overlap. For an empty-region failure, use the reported "
                        "rectangle and expand an adjacent existing region into it. For a page-"
                        "use failure, retain or increase the fitted vertical span. Keep exactly "
                        "one region for every "
                        "mutable binding and never add the footer. Do not change surface or "
                        "emphasis choices unless needed."
                    ),
                }
            )
        try:
            attempt_started = perf_counter()
            response = client.responses.parse(
                model=selected_model,
                input=[
                    {
                        "role": "system",
                        "content": (
                            COMPACT_LAYOUT_SYSTEM_PROMPT
                            if compact_prompts
                            else LAYOUT_SYSTEM_PROMPT
                        )
                        + (REVISION_SYSTEM_SUFFIX if revision_context else ""),
                    },
                    {
                        "role": "user",
                        "content": json.dumps(prompt_payload, ensure_ascii=False),
                    },
                ],
                text_format=LayoutComposition,
                max_output_tokens=5000,
            )
            attempt_elapsed_seconds.append(
                round(perf_counter() - attempt_started, 3)
            )
            _add_response_usage(response, usage_totals)
            parsed = response.output_parsed
            if parsed is None:
                raise Phase4InputError(
                    "OpenAI returned no parsed layout composition."
                )
            proposal = parsed.model_dump(mode="json")
            audited_layout = apply_creative_layout(
                step5_payload,
                base_layout,
                proposal,
                canvas=canvas,
                allow_structural_reference=bool(
                    (context.get("creative_layout_rules") or {}).get(
                        "structural_reference_allowed"
                    )
                ),
                controlled_layout=bool(
                    (context.get("creative_layout_rules") or {}).get(
                        "controlled_layout_required"
                    )
                ),
            )
            return {
                "composition": parsed,
                "response_id": response.id,
                "attempt_count": attempt,
                "generation_elapsed_seconds": round(perf_counter() - started, 3),
                "attempt_elapsed_seconds": attempt_elapsed_seconds,
                "parse_failure_count": parse_failure_count,
                "audit": audited_layout.get("creative_layout_audit") or {},
            }
        except Phase4InputError as exc:
            last_error = exc
            feedback = str(exc)
            if parsed is not None:
                rejected_plan = parsed.model_dump(mode="json")
        except ValidationError as exc:
            if len(attempt_elapsed_seconds) < attempt:
                attempt_elapsed_seconds.append(
                    round(perf_counter() - attempt_started, 3)
                )
            parse_failure_count += 1
            last_error = exc
            feedback = (
                "The previous Structured Output was incomplete. Return one complete "
                "LayoutComposition object with every required mutable binding."
            )
            rejected_plan = None
        except Exception as exc:
            raise Phase4InputError(
                "OpenAI layout-composition generation failed: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

    if controlled_required:
        composition, audit = _controlled_base_geometry_fallback(
            step5_payload,
            base_layout,
            canvas,
            failure=last_error,
        )
        return {
            "status": "deterministic_base_geometry_fallback",
            "composition": composition,
            "response_id": None,
            "attempt_count": attempt_limit,
            "generation_elapsed_seconds": round(perf_counter() - started, 3),
            "attempt_elapsed_seconds": attempt_elapsed_seconds,
            "parse_failure_count": parse_failure_count,
            "audit": audit,
        }
    raise Phase4InputError(
        "OpenAI did not produce a valid layout composition after "
        f"{attempt_limit} attempts: {last_error}"
    )


def generate_llm_layout_refinement(
    step5_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None,
    layout: dict[str, Any],
    canvas: dict[str, Any],
    *,
    model: str | None = None,
    max_attempts: int = 6,
    compact_prompts: bool = True,
    client: Any | None = None,
) -> dict[str, Any]:
    """Generate only a bounded, topology-preserving LayoutBank refinement."""

    selected_model = str(model or DEFAULT_DECORATION_MODEL).strip()
    if not selected_model:
        raise Phase4InputError("The OpenAI layout model cannot be empty.")
    if client is None:
        env_path = load_nearest_env(Path(__file__).resolve().parent)
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            location = str(env_path) if env_path else "the project root .env"
            raise Phase4InputError(
                f"OPENAI_API_KEY is not available from {location}."
            )
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise Phase4InputError(
                "The openai package is required for layout refinement."
            ) from exc
        client = OpenAI(api_key=api_key)

    context = build_design_context(
        step5_payload,
        step2_payload,
        layout,
        canvas,
        creative_layout=True,
        structural_reference_layout=False,
        controlled_layout=True,
    )
    usage_totals = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    generated = _generate_layout_composition(
        client=client,
        selected_model=selected_model,
        step5_payload=step5_payload,
        base_layout=layout,
        canvas=canvas,
        context=context,
        usage_totals=usage_totals,
        max_attempts=max(1, min(int(max_attempts), 6)),
        compact_prompts=compact_prompts,
    )
    composition = generated["composition"].model_dump(mode="json")
    return {
        "schema": "clearvis_controlled_layout_refinement_v1",
        "authority": "openai_llm_bounded_geometry_proposal",
        "method": "responses_api_structured_output",
        "model": selected_model,
        "prompt_version": (
            COMPACT_CREATIVE_LAYOUT_PROMPT_VERSION
            if compact_prompts
            else CREATIVE_LAYOUT_PROMPT_VERSION
        ),
        "prompt_profile": "compact" if compact_prompts else "full",
        "design_context_sha256": sha256_json(context),
        "response_id": generated.get("response_id"),
        "status": generated.get("status", "generated"),
        "attempt_count": int(generated.get("attempt_count") or 0),
        "generation_elapsed_seconds": generated.get(
            "generation_elapsed_seconds"
        ),
        "attempt_elapsed_seconds": generated.get("attempt_elapsed_seconds") or [],
        "parse_failure_count": int(generated.get("parse_failure_count") or 0),
        "usage": usage_totals,
        "layout_composition": composition,
        "validation": generated.get("audit") or {},
        "constraints": {
            "source_order_preserved": True,
            "source_lanes_preserved": True,
            "maximum_center_shift": CONTROLLED_MAX_CENTER_SHIFT,
            "maximum_dimension_change": CONTROLLED_MAX_DIMENSION_CHANGE,
            "maximum_edge_shift": CREATIVE_MAX_EDGE_SHIFT["controlled"],
            "footer_locked": True,
        },
        "content_capacity_metrics_received": True,
        "content_payloads_received": False,
        "numeric_measurements_received": False,
        "row_order_received": False,
    }


def generate_llm_decoration(
    step5_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None,
    layout: dict[str, Any],
    canvas: dict[str, Any],
    *,
    model: str | None = None,
    max_attempts: int = 8,
    creative_layout: bool = False,
    structural_reference_layout: bool = False,
    controlled_layout: bool = False,
    revision_guidance: dict[str, Any] | None = None,
    base_decoration_plan: dict[str, Any] | None = None,
    compact_prompts: bool = False,
    aesthetic_batch_context: dict[str, Any] | None = None,
    locked_layout_composition: dict[str, Any] | LayoutComposition | None = None,
) -> dict[str, Any]:
    """Generate the required Phase 4 decoration through OpenAI Structured Outputs."""

    env_path = load_nearest_env(Path(__file__).resolve().parent)
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        location = str(env_path) if env_path else "the project root .env"
        raise Phase4InputError(f"OPENAI_API_KEY is not available from {location}.")

    try:
        from openai import OpenAI
    except ImportError as exc:
        raise Phase4InputError("The openai package is required for Phase 4 decoration.") from exc

    selected_model = str(model or DEFAULT_DECORATION_MODEL).strip()
    if not selected_model:
        raise Phase4InputError("The OpenAI decoration model cannot be empty.")
    context = build_design_context(
        step5_payload,
        step2_payload,
        layout,
        canvas,
        creative_layout=creative_layout,
        structural_reference_layout=structural_reference_layout,
        controlled_layout=controlled_layout,
        aesthetic_batch_context=aesthetic_batch_context,
    )
    fact_safe_brief = context["fact_safe_decoration_brief"]
    revision_context = build_revision_context(
        revision_guidance,
        base_decoration_plan,
    )
    prompt_version = (
        COMPACT_CREATIVE_DECORATION_PROMPT_VERSION
        if compact_prompts and creative_layout
        else COMPACT_DECORATION_PROMPT_VERSION
        if compact_prompts
        else CREATIVE_DECORATION_PROMPT_VERSION
        if creative_layout
        else DECORATION_PROMPT_VERSION
    )
    client = OpenAI(api_key=api_key)
    generation_started = perf_counter()
    usage_totals = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    if locked_layout_composition is not None and not creative_layout:
        raise Phase4InputError(
            "A locked layout composition requires creative_layout=True."
        )
    layout_generation: dict[str, Any] | None = None
    layout_composition: LayoutComposition | None = None
    if locked_layout_composition is not None:
        layout_composition = (
            locked_layout_composition
            if isinstance(locked_layout_composition, LayoutComposition)
            else LayoutComposition.model_validate(locked_layout_composition)
        )
        layout_generation = {
            "status": "reused_locked",
            "model": None,
            "prompt_version": None,
            "response_id": None,
            "attempt_count": 0,
            "generation_elapsed_seconds": 0,
            "attempt_elapsed_seconds": [],
            "parse_failure_count": 0,
            "audit": {
                "status": "locked_for_style_only_regeneration",
                "layout_composition_sha256": sha256_json(
                    layout_composition.model_dump(mode="json")
                ),
            },
        }
    elif creative_layout:
        layout_generation = _generate_layout_composition(
            client=client,
            selected_model=selected_model,
            step5_payload=step5_payload,
            base_layout=layout,
            canvas=canvas,
            context=context,
            usage_totals=usage_totals,
            max_attempts=max(20, max_attempts),
            revision_context=revision_context,
            compact_prompts=compact_prompts,
        )
        layout_composition = layout_generation["composition"]

    feedback: str | None = None
    rejected_plan: dict[str, Any] | None = None
    last_error: Exception | None = None
    style_attempt_elapsed_seconds: list[float] = []
    style_parse_failure_count = 0

    for attempt in range(1, max_attempts + 1):
        parsed_style: DecorationStylePlan | None = None
        prompt_payload: dict[str, Any] = {"design_context": context}
        if revision_context:
            previous_style = dict(revision_context["previous_mutable_plan"])
            previous_style.pop("layout_composition", None)
            prompt_payload["revision_context"] = {
                "instructions": revision_context["instructions"],
                "reviewer_feedback": revision_context.get("reviewer_feedback"),
                "mutable_capabilities": revision_context["mutable_capabilities"],
                "immutable_policy": revision_context["immutable_policy"],
                "previous_mutable_style_plan": previous_style,
            }
        if feedback:
            prompt_payload["previous_validation_failure"] = feedback
            prompt_payload["rejected_plan"] = rejected_plan
            prompt_payload["instruction"] = (
                "Repair the rejected plan so every listed validation failure is fixed. "
                "Keep already-valid fields unless they depend on a changed color. For contrast "
                "failures, move the failed color well past the required ratio, not just barely "
                "over it: use a substantially darker muted color on light surfaces/plots or a "
                "substantially lighter one on dark surfaces/plots. Preserve the requested "
                "tonal_policy.mode while making that repair. For a not_at_edge failure, "
                "move that element so its normalized center has x <= 0.18, x >= 0.82, y <= "
                "0.15, or y >= 0.85. For hue-family failures, replace colors with clearly "
                "different hues while preserving contrast: accents need two families and chart "
                "colors need three. For SVG failures, rebuild the rejected SVG using only the "
                "explicitly allowed tags and attributes: the background needs at least six "
                "shapes and three paths with no full-canvas fill, and every icon needs at least "
                "two shapes and one path. For chart_colors_visible_on_selected_plot_surface, "
                "replace chart colors with saturated colors that contrast against the selected "
                "plot surface without leaving the requested tonal regime. For a batch "
                "primary-hue novelty failure, "
                "choose a new saturated primary whose hue clears the stated angular distance "
                "from every prior accepted primary; update dependent colors coherently. For a "
                "repeated complete style signature, change multiple relevant art-direction "
                "choices rather than only renaming the design. Recheck every validation rule "
                "after the repair and "
                "return the complete decoration-style plan."
            )
        try:
            attempt_started = perf_counter()
            response = client.responses.parse(
                model=selected_model,
                input=[
                    {
                        "role": "system",
                        "content": (
                            COMPACT_SYSTEM_PROMPT
                            if compact_prompts
                            else SYSTEM_PROMPT
                        )
                        + (REVISION_SYSTEM_SUFFIX if revision_context else ""),
                    },
                    {
                        "role": "user",
                        "content": json.dumps(prompt_payload, ensure_ascii=False),
                    },
                ],
                text_format=DecorationStylePlan,
                max_output_tokens=12000,
            )
            style_attempt_elapsed_seconds.append(
                round(perf_counter() - attempt_started, 3)
            )
            _add_response_usage(response, usage_totals)
            parsed_style = response.output_parsed
            if parsed_style is None:
                raise Phase4InputError("OpenAI returned no parsed decoration plan.")
            parsed = DecorationPlan(
                **parsed_style.model_dump(mode="json"),
                layout_composition=layout_composition,
            )
            plan, validation = validate_decoration_plan(
                parsed,
                canvas=canvas,
                step5_payload=step5_payload,
                base_layout=layout,
                creative_layout=creative_layout,
                structural_reference_layout=structural_reference_layout,
                controlled_layout=controlled_layout,
                aesthetic_batch_context=aesthetic_batch_context,
            )
            return {
                "authority": "openai_llm",
                "method": "responses_api_structured_output",
                "model": selected_model,
                "prompt_version": prompt_version,
                "prompt_profile": "compact" if compact_prompts else "full",
                "design_context_sha256": sha256_json(context),
                "fact_safe_decoration_brief_sha256": sha256_json(
                    fact_safe_brief
                ),
                "fact_safe_decoration_brief": fact_safe_brief,
                "response_id": response.id,
                "attempt_count": (
                    int((layout_generation or {}).get("attempt_count") or 0)
                    + attempt
                ),
                "layout_attempt_count": int(
                    (layout_generation or {}).get("attempt_count") or 0
                ),
                "style_attempt_count": attempt,
                "generation_elapsed_seconds": round(perf_counter() - generation_started, 3),
                "attempt_elapsed_seconds": (
                    list((layout_generation or {}).get("attempt_elapsed_seconds") or [])
                    + style_attempt_elapsed_seconds
                ),
                "parse_failure_count": (
                    int((layout_generation or {}).get("parse_failure_count") or 0)
                    + style_parse_failure_count
                ),
                "usage": usage_totals,
                "layout_generation": {
                    "status": (
                        layout_generation.get("status", "generated")
                        if layout_generation
                        else "not_requested"
                    ),
                    "model": (
                        layout_generation.get("model")
                        if layout_generation
                        else None
                    ),
                    "prompt_version": (
                        layout_generation.get("prompt_version")
                        if layout_generation
                        else None
                    ),
                    "response_id": (
                        layout_generation.get("response_id")
                        if layout_generation
                        else None
                    ),
                    "attempt_count": int(
                        (layout_generation or {}).get("attempt_count") or 0
                    ),
                    "generation_elapsed_seconds": (
                        layout_generation.get("generation_elapsed_seconds")
                        if layout_generation
                        else 0
                    ),
                    "audit": (
                        layout_generation.get("audit") if layout_generation else None
                    ),
                },
                "style_generation": {
                    "status": "generated",
                    "model": selected_model,
                    "response_id": response.id,
                    "attempt_count": attempt,
                    "attempt_elapsed_seconds": style_attempt_elapsed_seconds,
                    "parse_failure_count": style_parse_failure_count,
                },
                "plan": plan,
                "plan_sha256": sha256_json(plan),
                "validation": validation,
                "retrieved_records_received": False,
                "content_payloads_received": False,
                "fact_safe_decoration_brief_received": True,
                "unordered_category_vocabulary_received": True,
                "numeric_measurements_received": False,
                "row_order_received": False,
                "rankings_or_dominance_received": False,
                "status_values_received": False,
                "layout_change_authority": (
                    False
                    if locked_layout_composition is not None
                    else "bounded_topology_preserving_geometry"
                    if controlled_layout
                    else "structural_reference_reflow"
                    if structural_reference_layout
                    else "bounded_mutable_geometry"
                    if creative_layout
                    else False
                ),
                "chart_style_change_authority": "bounded_presentation_tokens",
                "chart_data_change_authority": False,
                "chart_encoding_change_authority": False,
                "creative_layout_enabled": creative_layout,
                "structural_reference_layout": structural_reference_layout,
                "controlled_layout": controlled_layout,
                "layout_locked_for_style_regeneration": (
                    locked_layout_composition is not None
                ),
                "revision_requested": revision_context is not None,
                "revision_prompt_version": (
                    REVISION_PROMPT_VERSION if revision_context else None
                ),
                "revision_context_sha256": (
                    sha256_json(revision_context) if revision_context else None
                ),
                "hand_authored_style_presets": False,
                "aesthetic_batch_context": aesthetic_batch_context,
                "aesthetic_batch_context_sha256": (
                    sha256_json(aesthetic_batch_context)
                    if aesthetic_batch_context
                    else None
                ),
            }
        except Phase4InputError as exc:
            last_error = exc
            feedback = str(exc)
            if parsed_style is not None:
                rejected_plan = parsed_style.model_dump(mode="json")
        except ValidationError as exc:
            if len(style_attempt_elapsed_seconds) < attempt:
                style_attempt_elapsed_seconds.append(
                    round(perf_counter() - attempt_started, 3)
                )
            style_parse_failure_count += 1
            last_error = exc
            feedback = (
                "The previous Structured Output was incomplete or invalid JSON. Return one "
                "complete DecorationStylePlan object that closes every JSON object and array."
            )
            rejected_plan = None
        except Exception as exc:
            raise Phase4InputError(
                f"OpenAI decoration generation failed: {type(exc).__name__}: {exc}"
            ) from exc

    raise Phase4InputError(
        "OpenAI did not produce a valid decoration plan after "
        f"{max_attempts} attempts: {last_error}"
    )


def renderer_style(decoration_contract: dict[str, Any]) -> dict[str, Any]:
    """Adapt the validated model plan to renderer-owned style keys."""

    plan = decoration_contract["plan"]
    palette = plan["palette"]
    panels = plan["panels"]
    typography = plan["typography"]
    background = plan["background"]
    layout_composition = plan.get("layout_composition") or {}
    region_treatments = {
        str(region.get("binding_id")): {
            "surface": region.get("surface"),
            "accent_role": region.get("accent_role"),
            "emphasis": region.get("emphasis"),
        }
        for region in layout_composition.get("regions") or []
        if region.get("binding_id")
    }
    display_color_role = typography.get("display_color_role") or "ink"
    body_color_role = typography.get("body_color_role") or "ink"
    return {
        "design_name": plan["design_name"],
        "paper": palette["paper"],
        "surface": palette["surface"],
        "plot": palette["plot"],
        "ink": palette["ink"],
        "muted": palette["muted"],
        "display_text": palette[display_color_role],
        "body_text": palette[body_color_role],
        "display_color_role": display_color_role,
        "body_color_role": body_color_role,
        "accent": palette["primary"],
        "accent_2": palette["secondary"],
        "accent_3": palette["highlight"],
        "line": palette["line"],
        "grid": palette["grid"],
        "chart_colors": palette["chart_colors"],
        "panel_style": panels["style"],
        "panel_radius": panels["corner_radius"],
        "panel_border_width": panels["border_width"],
        "panel_silhouette": panels.get("silhouette", "rectilinear"),
        "panel_material": panels.get("material", "clean"),
        "panel_depth": panels.get("depth", "flat"),
        "font_family": typography.get("body_font_family")
        or typography["font_family"],
        "headline_font_family": typography.get("headline_font_family")
        or typography["font_family"],
        "body_font_family": typography.get("body_font_family")
        or typography["font_family"],
        "headline_weight": typography["headline_weight"],
        "body_weight": typography["body_weight"],
        "visual_language": plan["composition"].get(
            "visual_language", "structured"
        ),
        "headline_scale": plan["composition"]["headline_scale"],
        "kpi_treatment": plan["composition"]["kpi_treatment"],
        "context_treatment": plan["composition"]["context_treatment"],
        "action_treatment": plan["composition"]["action_treatment"],
        "chart_treatment": plan["composition"]["chart_treatment"],
        "visual_rhythm": plan["composition"]["visual_rhythm"],
        "chart_style": plan["chart_style"],
        "background_pattern": background["pattern"],
        "background_density": background["density"],
        "background_opacity": background["opacity"],
        "background_atmosphere": background.get("atmosphere", "quiet"),
        "decorative_elements": plan["decorative_elements"],
        "thematic_background": plan["thematic_background"],
        "thematic_icons": plan["thematic_icons"],
        "region_treatments": region_treatments,
        "layout_strategy": layout_composition.get("strategy"),
    }


def readable_text_color(fill: str, style: dict[str, Any]) -> str:
    """Choose between model-generated ink and surface colors for legibility."""

    candidates = [style["ink"], style["surface"]]
    return max(candidates, key=lambda color: contrast_ratio(color, fill))
