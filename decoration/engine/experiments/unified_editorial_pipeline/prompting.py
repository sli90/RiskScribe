"""Compile one grounded editorial brief and a CPU plan into an image prompt.

The blueprint and numeric geometry are instructions about blank reading space,
never visual content. This module performs no inference or filesystem writes.
"""
from __future__ import annotations

import json

MEDIA = {
    'atmospheric_watercolor': (
        'Atmospheric Watercolor & Soft Wash',
        'Luminous translucent atmospheric washes, restrained natural pigment pooling, soft organic edges, and visible fine cold-press grain.'),
    'matte_editorial_gouache': (
        'Matte Contemporary Editorial Gouache',
        'Confident matte hand-painted color planes, tactile dry-brush edges, subtle opaque pigment, and fine archival paper tooth.'),
    'natural_history_ink_wash': (
        'Natural-History Botanical / Scientific Ink & Pigment Wash',
        'Delicate observational ink linework with restrained pigment wash and fine scientific-print mark making; physical scenery rather than diagrams.'),
    'editorial_lithograph_risograph': (
        'Fine-Grain Editorial Lithograph / Soft Risograph Print',
        'Tactile fine ink grain, subtle layered pigment overprints, softly imperfect hand-made registration, and calm editorial color fields.'),
}


def _clean(value):
    return ' '.join(str(value or '').split())


def _box(value):
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    return [round(float(number), 2) for number in value]


def build_prompt(cache, plan, direction):
    """Return a generalized artwork-only prompt for exactly one full-page job.

    ``cache`` provides provenance to the caller; no case identifier, source
    wording, or measured data is copied into the generated painting prompt.
    All semantic art subjects come from the already grounded direction brief.
    """
    medium = direction['editorial_medium']
    label, technique = MEDIA[medium]
    style = _clean(direction.get('art_style')) or technique
    palette = direction['palette']
    mode = plan['stage_mode']
    side = plan.get('scene_side')
    if mode == 'top_hero_bleed':
        placement = (
            'Allocate the principal panoramic scene across the upper scenic stage. '
            'Where the title occupies this stage, leave a broad calm open sky, mist, or light atmospheric paper wash under its entire protected footprint. '
            'Keep all people, branches, rooflines, horizons, and detailed objects outside that protected title. '
            'Let the scene dissolve organically downward into the continuous data paper.')
    elif mode == 'bottom_anchor_bleed':
        placement = (
            'Allocate the principal full-width panoramic scene across the lower scenic stage. '
            'Keep the upper data spread on continuous tinted paper, with low-contrast peripheral echoes. '
            'Let the upper edge of the scene dissolve upward through sparse atmosphere and organic pigment into the data paper.')
    elif mode == 'side_bleed' and side in ('left', 'right'):
        placement = (
            f'Allocate the principal full-height scenic illustration in the added {side} stage. '
            'Retain an uninterrupted vertical scenic composition rather than squeezing a panorama into a strip. '
            'Let its inner edge dissolve sideways into the continuous data paper, respecting all protected reading footprints.')
    else:
        raise ValueError('The CPU plan must specify top_hero_bleed, bottom_anchor_bleed, or side_bleed with a valid side.')

    geometry = dict(canvas_pixels=[int(plan['width']), int(plan['height'])],
                    scenic_stage_box=_box(plan['scenic_box']),
                    protected_halo_pixels=28, additional_scene_fade_pixels=36,
                    native_reading_footprints=[dict(
                        native_bounds=_box(row.get('box', row.get('new_box'))),
                        protected_halo_bounds=_box(row.get('quiet_box')),
                        scene_exclusion_bounds=_box(row.get('scene_exclusion_box')),
                        open_sky_reading=bool(row.get('in_scenic_sky', False)))
                        for row in plan['components']],
                    perimeter_echo_zones=[_box(box) for box in plan.get('echo_zones', [])])
    subjects = [_clean(row.get('description')) for row in direction.get('subjects', []) if _clean(row.get('description'))]
    prohibitions = [_clean(value) for value in direction.get('prohibited_claims', []) if _clean(value)]
    scene_colors = ', '.join(_clean(value) for value in palette.get('scene_colors', []))
    return f'''Create a finished, opaque artwork-only editorial infographic page in {label}.
Chosen technique: {style}. {technique}
Make one coherent illustrated print spread, with a generous scenic stage and calm native reading regions. The selected medium must remain visually distinct and consistent across the whole sheet.

IMAGE 1 IS A STRUCTURAL BLUEPRINT ONLY
Use Image 1 to understand approximate allocation and reading anchors. Its colored footprints are semantic reservations, never objects, cards, frames, borders, dividers, labels, or a palette to trace. If any source letters, numbers, chart marks, axes, legends, or labels are visible, NEVER reproduce them. Native exact SVG words, glyphs, numbers, and charts will be inserted later by code. This image must contain artwork and paper only.

GROUNDED ART DIRECTION
Topic: {_clean(direction.get('topic'))}.
Principal scene: {_clean(direction.get('hero_scene'))}
Physical subjects: {'; '.join(subjects) or 'Only the physical scenery described in the grounded principal scene.'}
Quiet perimeter echoes: {_clean(direction.get('perimeter_echoes'))}
Visual connections: {_clean(direction.get('visual_connections'))}
Do not illustrate or imply unsupported claims: {'; '.join(prohibitions) or 'No invented local conditions, landmarks, facilities, causes, outcomes, comparisons, or measurements.'}
Use natural editorial scenery, never data-shaped props, counted symbols, ranked figures, fake gauges, calendars, maps with labels, scientific diagrams, or illustrative charts. Do not turn quoted source facts into painted text or visual quantities.

PALETTE AND CONTINUOUS PAPER
Paper family: {_clean(direction.get('paper_family'))}. Main paper tint: {palette['paper_hex']}. Calm reading wash tint: {palette['reading_surface_hex']}.
Pigment-matched accent: {palette['accent_hex']}. Deep editorial ink reference: {palette['ink_hex']}. Scene pigments: {scene_colors}.
Color relationships: {_clean(palette.get('color_relationships'))}
Across all reading zones, use subtly tinted archival paper with relative luminance approximately 0.88–0.94 and visible fine paper grain. Avoid a clinical blank center. NEVER pure white (#FFFFFF) anywhere in the artwork. The entire page, including the data area, must share a continuous tactile paper material. A reading wash is a quiet part of that same sheet, never a pasted-on card, sticker, opaque cover-up box, or foggy whitening halo. Keep paper variation subtle enough for later dark native ink to read clearly.

SCENIC PLACEMENT AND EDGE INTEGRATION
{placement}
Paint rich detail principally inside the allocated scenic stage. In the rest of the page, use only delicate, low-contrast thematic brushwork and pigment echoes within actual unused margin/corner pockets. Let motifs weave naturally toward quiet reading regions without crossing their protected halos. Never create a straight horizontal or vertical transition, hard divider, boxed scenic banner, digital UI panel, rigid rectangle, or repeated card grid. Use sparse atmosphere and soft organic pigment dissolution instead.

EXACT READING SAFETY
Every native text/chart footprint includes ALL outer chart labels, multiline text, tiny source lines, and footers. Keep its full native bounds plus an exact 28px halo clean, low-detail, low-variance tinted paper. Preserve each footprint separately as a pixel union; never envelope several components in one large blank rectangle. Internal illustration pockets remain available only where they lie outside every protected footprint.
Starting OUTSIDE each protected 28px halo, reserve an additional 36px soft-fade buffer before scene details. Within that buffer, dissolve scenic pigment gradually toward the paper. No tree, person, branch, roof, horizon line, dark object, dense texture, or hard edge may enter a protected footprint or its soft-fade buffer. A title in the top stage must sit over open light atmosphere across its entire halo. Tiny labels and sources receive exactly the same protection as headlines and charts.
Inside every reading footprint: ZERO letters, ZERO numbers, ZERO symbols, ZERO fake axes or graphs, ZERO dark clutter. Throughout the whole image: ZERO text, ZERO numbers, ZERO letters, ZERO chart/data marks, and ZERO drawn UI boxes. Do not paint a surrogate infographic. Do not amputate people or objects at a reading boundary; place complete subjects inside the scenic stage or let them leave the physical page naturally.

CPU GEOMETRY METADATA — NEVER DRAW OR PRINT THESE VALUES
Coordinates are [x, y, width, height] in final canvas pixels. They only identify quiet reservations and the scenic allocation; the final art has no visible guide rectangles or geometric frames.
{json.dumps(geometry, ensure_ascii=False, separators=(',', ':'))}

Return one opaque artwork-only page matching the blueprint aspect ratio and dimensions. Keep every native reading reservation clean while maintaining a cohesive illustrated editorial sheet.
'''
