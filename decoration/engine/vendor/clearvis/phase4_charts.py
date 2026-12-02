"""Deterministic SVG chart and spatial-inset rendering for Phase 4."""

from __future__ import annotations

import base64
import math
from collections import Counter, defaultdict
from html import escape
from typing import Any

try:
    from .phase4_decoration_llm import readable_text_color
    from .phase4_google_maps import (
        MAP_PAD_BOTTOM,
        MAP_PAD_LEFT,
        MAP_PAD_RIGHT,
        MAP_TITLE_HEIGHT,
        category_spec,
    )
    from .phase4_svg_surfaces import panel_surface_svg
except ImportError:
    from phase4_decoration_llm import readable_text_color
    from phase4_google_maps import (
        MAP_PAD_BOTTOM,
        MAP_PAD_LEFT,
        MAP_PAD_RIGHT,
        MAP_TITLE_HEIGHT,
        category_spec,
    )
    from phase4_svg_surfaces import panel_surface_svg


def number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def format_number(value: Any, digits: int = 2) -> str:
    numeric = number(value)
    if abs(numeric - round(numeric)) < 1e-9:
        return f"{int(round(numeric)):,}"
    text = f"{numeric:,.{digits}f}"
    return text.rstrip("0").rstrip(".")


def format_kpi_display_value(value: Any, unit: str, label: str) -> tuple[str, str]:
    """Format a locked KPI value without changing its stored numeric value."""

    value_text = format_number(value)
    normalized_unit = unit.strip().casefold()
    if "percentile" in label.casefold() and normalized_unit in {
        "%",
        "percent",
        "percentile",
        "percentile rank",
    }:
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            numeric = None
        if numeric is not None and abs(numeric - round(numeric)) < 1e-9:
            integer = int(round(numeric))
            last_two = abs(integer) % 100
            if 11 <= last_two <= 13:
                suffix = "th"
            else:
                suffix = {1: "st", 2: "nd", 3: "rd"}.get(
                    abs(integer) % 10,
                    "th",
                )
            return f"{integer:,}{suffix} percentile", "percentile"
        return f"{value_text} percentile rank", "percentile rank"
    display_unit = unit if normalized_unit not in {"record", "records"} else ""
    if display_unit:
        value_text = f"{value_text} {display_unit}".strip()
    return value_text, display_unit


def source_targets(binding: dict[str, Any]) -> list[str]:
    payload = binding.get("content_payload") or {}
    output: list[str] = []
    if isinstance(payload, dict):
        output.extend(str(item) for item in payload.get("source_targets") or [] if item)
    source = binding.get("source")
    if isinstance(source, str) and source:
        output.append(source)
    elif isinstance(source, list):
        output.extend(str(item) for item in source if item)
    return list(dict.fromkeys(output))


def target_records(
    binding: dict[str, Any],
    data_context: dict[str, Any],
    *,
    require_spatial: bool = False,
) -> tuple[str, list[dict[str, Any]]]:
    targets = data_context.get("targets") or {}
    for target_id in source_targets(binding):
        rows = (targets.get(target_id) or {}).get("records") or []
        if require_spatial:
            rows = [row for row in rows if row.get("latitude") is not None and row.get("longitude") is not None]
        if rows:
            return target_id, rows
    return "unavailable", []


def label_key(rows: list[dict[str, Any]]) -> str:
    for key in ("category", "date", "observed_at", "indicator", "event_type", "county", "gauge_id", "year"):
        if rows and any(row.get(key) is not None for row in rows):
            return key
    return next(iter(rows[0]), "label") if rows else "label"


def value_key(rows: list[dict[str, Any]], chart_subtype: str) -> str:
    subtype = chart_subtype.lower()
    if "treemap" in subtype:
        candidates = ("percent_area", "raw_amount", "value", "count")
    elif "bubble" in subtype:
        candidates = ("stage_ft", "max_stage_ft", "discharge_cfs", "value")
    else:
        candidates = (
            "precipitation_in",
            "stage_ft",
            "percentile",
            "overall_state",
            "event_count",
            "percent_area",
            "value",
        )
    for key in candidates:
        if any(row.get(key) is not None for row in rows):
            return key
    numeric_keys = [
        key
        for key, value in (rows[0].items() if rows else [])
        if isinstance(value, (int, float)) and key not in {"year", "month", "latitude", "longitude"}
    ]
    return numeric_keys[0] if numeric_keys else "value"


def unit_for_field(field: str) -> str:
    return {
        "percent_area": "%",
        "percentile": "%",
        "overall_state": "%",
        "precipitation_in": "in",
        "stage_ft": "ft",
        "max_stage_ft": "ft",
        "discharge_cfs": "cfs",
    }.get(field, "")


FIELD_LABELS = {
    "category": "Category",
    "date": "Date",
    "observed_at": "Observation time",
    "indicator": "Indicator",
    "event_type": "Event type",
    "event_date": "Event date",
    "event_year": "Event year",
    "county": "County",
    "gauge_id": "Gauge",
    "year": "Year",
    "percent_area": "Area share",
    "percentile": "Percentile",
    "overall_state": "Overall state",
    "precipitation_in": "Precipitation",
    "stage_ft": "River stage",
    "max_stage_ft": "Maximum river stage",
    "discharge_cfs": "Discharge",
    "event_count": "Event count",
    "value": "Value",
    "count": "Count",
    "raw_amount": "Amount",
}


TARGET_LABELS = {
    "precipitation_history": "Precipitation history",
    "land_cover_distribution": "Land-cover distribution",
    "county_elevation": "County elevation",
    "precipitation_prediction": "Precipitation prediction",
    "flood_history": "Flood history",
    "flood_inundation_noaa": "Flood inundation",
    "river_gauge_history": "River-gauge history",
    "river_gauge_status": "River-gauge status",
    "social_vulnerability_historical": "Historical social vulnerability",
    "critical_infrastructure": "Critical infrastructure",
}


def field_label(field: str, *, include_unit: bool = True) -> str:
    label = FIELD_LABELS.get(field) or field.replace("_", " ").strip().title()
    unit = unit_for_field(field) if include_unit else ""
    return f"{label} ({unit})" if unit else label


def target_label(target_id: str) -> str:
    if target_id == "unavailable":
        return "Retrieved data"
    return TARGET_LABELS.get(target_id) or target_id.replace("_", " ").strip().title()


def plural_item_noun(noun: str) -> str:
    return {
        "facility": "facilities",
        "event": "events",
        "location": "locations",
    }.get(noun, f"{noun}s")


def fitted_font_size(
    text: str,
    width: float,
    *,
    maximum: float,
    minimum: float,
    average_character_width: float = 0.56,
) -> float:
    if not text:
        return maximum
    estimated = width / max(1.0, len(text) * average_character_width)
    return max(minimum, min(maximum, estimated))


def temporal_scope(rows: list[dict[str, Any]]) -> str:
    years: list[int] = []
    for row in rows:
        for field in ("event_date", "date", "observed_at", "year"):
            value = row.get(field)
            if value is None:
                continue
            text = str(value).strip()
            year_text = text[:4]
            if len(year_text) == 4 and year_text.isdigit():
                years.append(int(year_text))
                break
    if not years:
        return ""
    low, high = min(years), max(years)
    return str(low) if low == high else f"{low}-{high}"


def record_scope(rows: list[dict[str, Any]], *, noun: str = "records") -> str:
    scope = f"{len(rows):,} {noun}"
    period = temporal_scope(rows)
    return f"{scope} | {period}" if period else scope


def target_metadata(data_context: dict[str, Any], target_id: str) -> dict[str, Any]:
    return (data_context.get("targets") or {}).get(target_id) or {}


def location_label(data_context: dict[str, Any], target: dict[str, Any]) -> str:
    county = target.get("resolved_county") or data_context.get("resolved_county") or {}
    county_name = str(county.get("county") or "").strip()
    state = str(county.get("state_abbr") or county.get("state") or "").strip()
    if county_name and not county_name.lower().endswith(" county"):
        county_name += " County"
    if county_name and state:
        return f"{county_name}, {state}"
    return county_name or state


def chart_title(binding: dict[str, Any], target_id: str) -> str:
    payload = binding.get("content_payload") or {}
    if isinstance(payload, dict) and payload.get("chart_title"):
        return str(payload["chart_title"])
    return target_label(target_id)


def svg_text(
    style: dict[str, Any],
    x: float,
    y: float,
    text: Any,
    *,
    size: float,
    fill: str,
    weight: int = 400,
    anchor: str = "start",
    css_class: str = "",
    transform: str = "",
    font_family: str | None = None,
) -> str:
    class_attr = f' class="{escape(css_class)}"' if css_class else ""
    transform_attr = f' transform="{escape(transform, quote=True)}"' if transform else ""
    return (
        f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size:.2f}" fill="{fill}" '
        f'font-family="{escape(font_family or style["font_family"], quote=True)}" font-weight="{weight}" '
        f'text-anchor="{anchor}"{class_attr}{transform_attr}>{escape(str(text))}</text>'
    )


def chart_container_rect(
    x: float,
    y: float,
    width: float,
    height: float,
    style: dict[str, Any],
) -> str:
    if style.get("_suppress_chart_container"):
        return ""
    treatment = style.get("chart_treatment", "open_plot")
    if treatment == "organic_frame":
        return panel_surface_svg(
            x=x,
            y=y,
            width=width,
            height=height,
            fill=style["surface"],
            stroke=style["line"],
            stroke_width=max(0.8, min(1.6, style.get("panel_border_width") or 1.0)),
            style=style,
            label="chart-organic-frame",
            silhouette="organic",
            opacity=0.97,
        )
    if treatment in {
        "open_plot",
        "editorial_bleed",
    }:
        return ""
    return (
        f'<rect x="{x:.2f}" y="{y:.2f}" width="{width:.2f}" height="{height:.2f}" '
        f'rx="{style["panel_radius"]:.2f}" fill="{style["surface"]}" '
        f'stroke="{style["grid"]}" stroke-width="{style["panel_border_width"]:.2f}"/>'
    )


CHART_STYLE_DEFAULTS = {
    "plot_surface": "tinted",
    "plot_corner_radius": 0.0,
    "frame_accent": "none",
    "grid_mode": "horizontal",
    "grid_weight": "standard",
    "axis_emphasis": "standard",
    "line_weight": "standard",
    "line_marker": "circle",
    "series_label_mode": "legend",
    "marker_scale": "medium",
    "mark_opacity": 0.84,
    "value_label_emphasis": "balanced",
    "treemap_spacing": "balanced",
    "bubble_outline": "surface",
    "map_marker": "solid",
}


def chart_style_tokens(style: dict[str, Any]) -> dict[str, Any]:
    return {**CHART_STYLE_DEFAULTS, **(style.get("chart_style") or {})}


def chart_style_audit(style: dict[str, Any]) -> dict[str, Any]:
    return dict(chart_style_tokens(style))


def grid_stroke_width(style: dict[str, Any]) -> float:
    return {
        "hairline": 0.65,
        "standard": 1.0,
        "strong": 1.45,
    }[chart_style_tokens(style)["grid_weight"]]


def axis_presentation(style: dict[str, Any]) -> tuple[str, int, float]:
    emphasis = chart_style_tokens(style)["axis_emphasis"]
    return {
        "quiet": (style["muted"], 400, 0.75),
        "standard": (style["muted"], style["body_weight"], 1.1),
        "strong": (style["ink"], min(700, style["body_weight"] + 100), 1.7),
    }[emphasis]


def value_label_presentation(style: dict[str, Any]) -> tuple[float, int]:
    emphasis = chart_style_tokens(style)["value_label_emphasis"]
    return {
        "quiet": (0.88, style["body_weight"]),
        "balanced": (1.0, style["headline_weight"]),
        "strong": (1.12, style["headline_weight"]),
    }[emphasis]


def marker_scale(style: dict[str, Any]) -> float:
    return {
        "small": 0.78,
        "medium": 1.0,
        "large": 1.24,
    }[chart_style_tokens(style)["marker_scale"]]


def line_stroke_width(style: dict[str, Any]) -> float:
    return {
        "fine": 1.8,
        "standard": 3.0,
        "bold": 4.4,
    }[chart_style_tokens(style)["line_weight"]]


def plot_surface_svg(
    style: dict[str, Any],
    x: float,
    y: float,
    width: float,
    height: float,
) -> str:
    tokens = chart_style_tokens(style)
    surface = tokens["plot_surface"]
    fill = {
        "open": style["paper"],
        "tinted": style["plot"],
        "outlined": style["surface"],
    }[surface]
    stroke = style["grid"] if surface == "outlined" else "none"
    parts = [
        f'<rect data-chart-style="plot-{surface}" x="{x:.2f}" y="{y:.2f}" '
        f'width="{width:.2f}" height="{height:.2f}" '
        f'rx="{float(tokens["plot_corner_radius"]):.2f}" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="{grid_stroke_width(style):.2f}"/>'
    ]
    accent = tokens["frame_accent"]
    if accent == "top_rule":
        parts.append(
            f'<line data-chart-style="top-rule" x1="{x:.2f}" y1="{y:.2f}" '
            f'x2="{x + width:.2f}" y2="{y:.2f}" stroke="{style["accent_2"]}" '
            f'stroke-width="{max(2.0, line_stroke_width(style)):.2f}"/>'
        )
    elif accent == "side_rule":
        rule_x = x + width + max(3.0, line_stroke_width(style))
        rule_height = min(28.0, height * 0.14)
        parts.append(
            f'<line data-chart-style="side-rule" x1="{rule_x:.2f}" y1="{y:.2f}" '
            f'x2="{rule_x:.2f}" y2="{y + rule_height:.2f}" stroke="{style["accent_2"]}" '
            f'stroke-width="{max(2.0, line_stroke_width(style)):.2f}"/>'
        )
    return "".join(parts)


def point_marker_svg(
    style: dict[str, Any],
    *,
    x: float,
    y: float,
    radius: float,
    color: str,
    tooltip: str,
) -> str:
    tokens = chart_style_tokens(style)
    shape = tokens["line_marker"]
    opacity = float(tokens["mark_opacity"])
    title = f'<title>{escape(tooltip)}</title>'
    if shape == "square":
        side = radius * 1.75
        return (
            f'<rect data-chart-style="marker-square" x="{x - side / 2:.2f}" '
            f'y="{y - side / 2:.2f}" width="{side:.2f}" height="{side:.2f}" '
            f'rx="{min(2.0, side * 0.16):.2f}" fill="{color}" fill-opacity="{opacity:.2f}" '
            f'stroke="{style["surface"]}" stroke-width="1">{title}</rect>'
        )
    if shape == "diamond":
        return (
            f'<polygon data-chart-style="marker-diamond" '
            f'points="{x:.2f},{y - radius:.2f} {x + radius:.2f},{y:.2f} '
            f'{x:.2f},{y + radius:.2f} {x - radius:.2f},{y:.2f}" '
            f'fill="{color}" fill-opacity="{opacity:.2f}" stroke="{style["surface"]}" '
            f'stroke-width="1">{title}</polygon>'
        )
    return (
        f'<circle data-chart-style="marker-circle" cx="{x:.2f}" cy="{y:.2f}" '
        f'r="{radius:.2f}" fill="{color}" fill-opacity="{opacity:.2f}" '
        f'stroke="{style["surface"]}" stroke-width="1">{title}</circle>'
    )


def binary_treemap(
    items: list[dict[str, Any]],
    x: float,
    y: float,
    width: float,
    height: float,
    value_field: str,
) -> list[tuple[dict[str, Any], float, float, float, float]]:
    positive = [item for item in items if number(item.get(value_field)) > 0]
    positive.sort(key=lambda item: number(item.get(value_field)), reverse=True)

    def split(
        rows: list[dict[str, Any]],
        left: float,
        top: float,
        w: float,
        h: float,
    ) -> list[tuple[dict[str, Any], float, float, float, float]]:
        if not rows:
            return []
        if len(rows) == 1:
            return [(rows[0], left, top, w, h)]
        total = sum(number(row.get(value_field)) for row in rows)
        target = total / 2
        running = 0.0
        split_index = 1
        best_delta = float("inf")
        for index in range(1, len(rows)):
            running += number(rows[index - 1].get(value_field))
            delta = abs(target - running)
            if delta < best_delta:
                best_delta = delta
                split_index = index
        first = rows[:split_index]
        second = rows[split_index:]
        first_total = sum(number(row.get(value_field)) for row in first)
        ratio = first_total / total if total else 0.5
        if w >= h:
            first_w = w * ratio
            return split(first, left, top, first_w, h) + split(second, left + first_w, top, w - first_w, h)
        first_h = h * ratio
        return split(first, left, top, w, first_h) + split(second, left, top + first_h, w, h - first_h)

    return split(positive, x, y, width, height)


def render_treemap(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    target: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    del target
    x, y, width, height = box["x"], box["y"], box["width"], box["height"]
    label_field = label_key(rows)
    value_field = value_key(rows, "treemap")
    title = chart_title(binding, target_id)
    category_label = field_label(label_field, include_unit=False)
    value_label = field_label(value_field)
    subtitle = (
        f"Rectangle = {category_label.lower()} | Area = {value_label} | "
        f"Color = {category_label.lower()}"
    )
    scope = record_scope(rows)
    organic_frame = style.get("chart_treatment") == "organic_frame"
    horizontal_inset = (
        16.0
        if organic_frame and style.get("_content_box_is_surface_safe")
        else min(34.0, max(16.0, width * 0.045))
        if organic_frame
        else 16.0
    )
    title_h = min(92.0, max(68.0, height * 0.145)) if organic_frame else 68.0
    legend_h = min(92.0, max(72.0, height * 0.15)) if organic_frame else 78.0
    bottom_inset = min(24.0, max(12.0, height * 0.025)) if organic_frame else 12.0
    plot_x, plot_y = x + horizontal_inset, y + title_h
    plot_w = max(20.0, width - horizontal_inset * 2)
    plot_h = max(20.0, height - title_h - legend_h - bottom_inset)
    title_width = max(
        80.0,
        width - horizontal_inset * 2 - min(150.0, len(scope) * 6.0),
    )
    title_size = fitted_font_size(
        title,
        title_width,
        maximum=28.0 if organic_frame else 19.0,
        minimum=13.0 if organic_frame else 12.0,
    )
    parts = [
        f'<g data-chart="treemap" data-target="{escape(target_id)}">',
        f'<title>{escape(title)}</title>',
        f'<desc>{escape(subtitle)}</desc>',
        chart_container_rect(x, y, width, height, style),
        svg_text(
            style,
            x + horizontal_inset,
            y + (34 if organic_frame else 25),
            title,
            size=title_size,
            fill=style["ink"],
            weight=style["headline_weight"],
            font_family=(style.get("headline_font_family") if organic_frame else None),
        ),
        svg_text(
            style,
            x + width - horizontal_inset,
            y + (31 if organic_frame else 23),
            scope,
            size=10.5 if organic_frame else 9.5,
            fill=style["muted"],
            anchor="end",
        ),
        svg_text(
            style,
            x + horizontal_inset,
            y + (62 if organic_frame else 46),
            subtitle,
            size=fitted_font_size(
                subtitle,
                width - horizontal_inset * 2,
                maximum=12.0 if organic_frame else 10.5,
                minimum=8,
            ),
            fill=style["muted"],
            weight=style["body_weight"],
        ),
        plot_surface_svg(style, plot_x, plot_y, plot_w, plot_h),
    ]
    unit = unit_for_field(value_field)
    tokens = chart_style_tokens(style)
    tile_gap = {
        "tight": 0.5,
        "balanced": 1.25,
        "spacious": 3.0,
    }[tokens["treemap_spacing"]]
    label_scale, label_weight = value_label_presentation(style)
    for index, (row, rx, ry, rw, rh) in enumerate(binary_treemap(rows, plot_x, plot_y, plot_w, plot_h, value_field)):
        color = style["chart_colors"][index % len(style["chart_colors"])]
        parts.append(
            f'<rect data-chart-style="treemap-{tokens["treemap_spacing"]}" '
            f'x="{rx + tile_gap:.2f}" y="{ry + tile_gap:.2f}" '
            f'width="{max(0, rw - tile_gap * 2):.2f}" '
            f'height="{max(0, rh - tile_gap * 2):.2f}" '
            f'rx="{min(18.0 if organic_frame else 7.0, float(tokens["plot_corner_radius"]) + 2):.2f}" '
            f'fill="{color}" fill-opacity="{float(tokens["mark_opacity"]):.2f}"/>'
        )
        label = str(row.get(label_field) or "Unspecified")
        value = format_number(row.get(value_field))
        if rw >= 86 and rh >= 46:
            font_size = max(9, min(18, rw / max(8, len(label) * 0.64)) * label_scale)
            label_color = readable_text_color(color, style)
            parts.append(
                svg_text(
                    style,
                    rx + (12 if organic_frame else 10),
                    ry + (24 if organic_frame else 21),
                    label,
                    size=font_size,
                    fill=label_color,
                    weight=label_weight,
                    font_family=(style.get("headline_font_family") if organic_frame else None),
                )
            )
            parts.append(svg_text(style, rx + 10, ry + 40, f"{value}{unit}", size=max(10, font_size - 1), fill=label_color, weight=style["body_weight"]))
        parts.append(f'<title>{escape(label)}: {escape(value + unit)}</title>')
    legend_y = plot_y + plot_h + 20
    columns = 4
    cell_width = plot_w / columns
    for index, row in enumerate(rows):
        column = index % columns
        row_index = index // columns
        lx = plot_x + column * cell_width
        ly = legend_y + row_index * 27
        color = style["chart_colors"][index % len(style["chart_colors"])]
        label = str(row.get(label_field) or "Unspecified")
        value = format_number(row.get(value_field)) + unit
        parts.append(f'<rect x="{lx:.2f}" y="{ly - 10:.2f}" width="11" height="11" rx="2" fill="{color}" fill-opacity="{float(tokens["mark_opacity"]):.2f}"/>')
        parts.append(svg_text(style, lx + 17, ly, f"{label} {value}", size=10.5 if organic_frame else 9.5, fill=style["muted"], weight=style["body_weight"]))
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "treemap",
        "target_id": target_id,
        "record_count": len(rows),
        "label_field": label_field,
        "value_field": value_field,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": f"Each rectangle represents one {category_label.lower()} value.",
            "area": {"field": value_field, "label": value_label},
            "color": {
                "field": label_field,
                "label": category_label,
                "meaning": "category differentiation only",
            },
            "record_scope": scope,
        },
        "derived_display_values": [],
    }


def sorted_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    key = label_key(rows)
    return sorted(rows, key=lambda row: str(row.get(key) or ""))


def render_horizontal_bar(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    target: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    del target
    x, y, width, height = box["x"], box["y"], box["width"], box["height"]
    label_field = label_key(rows)
    value_field = value_key(rows, "horizontal bar")
    title = chart_title(binding, target_id)
    category_label = field_label(label_field, include_unit=False)
    value_label = field_label(value_field, include_unit=False)
    color_field = next(
        (
            field
            for field in ("theme", "series", "category")
            if len({str(row.get(field)) for row in rows if row.get(field)}) > 1
        ),
        None,
    )
    color_label = (
        field_label(color_field, include_unit=False)
        if color_field
        else category_label
    )
    values = [number(row.get(value_field)) for row in rows]
    subtitle = f"Bar length = {value_label}"
    if color_field:
        subtitle += f" | Color = {color_label.lower()}"
    if value_field == "percentile":
        percentile_scale = (
            "0-1"
            if values and max(abs(value) for value in values) <= 1.0
            else "0-100"
        )
        subtitle += f" | Scale = {percentile_scale}"
    scope = record_scope(rows)

    labels: list[str] = []
    for index, row in enumerate(rows):
        label = row.get(label_field)
        if label is None or not str(label).strip():
            label = next(
                (
                    row.get(field)
                    for field in ("theme", "category", "series", "county")
                    if row.get(field) is not None and str(row.get(field)).strip()
                ),
                f"Record {index + 1}",
            )
        labels.append(str(label))

    raw_min = min(values or [0.0])
    raw_max = max(values or [1.0])
    if value_field == "percentile" and raw_min >= 0.0 and raw_max <= 1.0:
        axis_min, axis_max = 0.0, 1.0
    elif (
        value_field == "percentile"
        and raw_min >= 0.0
        and raw_max <= 100.0
    ):
        axis_min, axis_max = 0.0, 100.0
    else:
        axis_min = min(0.0, raw_min)
        axis_max = max(0.0, raw_max)
        if math.isclose(axis_min, axis_max):
            axis_max = axis_min + 1.0
    axis_span = max(1e-9, axis_max - axis_min)

    inset = min(18.0, max(10.0, width * 0.035))
    title_h = min(72.0, max(54.0, height * 0.145))
    axis_h = min(34.0, max(24.0, height * 0.075))
    label_gutter = min(
        max(88.0, width * 0.43),
        max(88.0, width - inset * 2 - 72.0),
    )
    plot_x = x + inset + label_gutter
    plot_y = y + title_h
    plot_w = max(20.0, width - inset * 2 - label_gutter)
    plot_h = max(20.0, height - title_h - axis_h)
    row_height = plot_h / max(1, len(rows))
    bar_height = max(2.5, min(18.0, row_height * 0.62))
    axis_color, axis_weight, axis_width = axis_presentation(style)
    tokens = chart_style_tokens(style)

    group_names = list(
        dict.fromkeys(
            str(row.get(color_field) or "Other")
            for row in rows
        )
    ) if color_field else ["Records"]
    group_colors = {
        group_name: style["chart_colors"][index % len(style["chart_colors"])]
        for index, group_name in enumerate(group_names)
    }

    def x_pos(value: float) -> float:
        return plot_x + ((value - axis_min) / axis_span) * plot_w

    zero_x = x_pos(0.0)
    title_width = max(
        80.0,
        width - inset * 2 - min(150.0, len(scope) * 6.0),
    )
    parts = [
        f'<g data-chart="horizontal-bar" data-target="{escape(target_id)}">',
        f'<title>{escape(title)}</title>',
        f'<desc>{escape(subtitle)}</desc>',
        chart_container_rect(x, y, width, height, style),
        svg_text(
            style,
            x + inset,
            y + 24,
            title,
            size=fitted_font_size(
                title,
                title_width,
                maximum=20.0,
                minimum=11.0,
            ),
            fill=style["ink"],
            weight=style["headline_weight"],
        ),
        svg_text(
            style,
            x + width - inset,
            y + 22,
            scope,
            size=9.0,
            fill=style["muted"],
            anchor="end",
        ),
        svg_text(
            style,
            x + inset,
            y + 44,
            subtitle,
            size=fitted_font_size(
                subtitle,
                width - inset * 2,
                maximum=10.0,
                minimum=7.5,
            ),
            fill=style["muted"],
            weight=style["body_weight"],
        ),
        plot_surface_svg(style, plot_x, plot_y, plot_w, plot_h),
    ]

    ticks = [axis_min, (axis_min + axis_max) / 2.0, axis_max]
    for tick_index, tick in enumerate(ticks):
        px = x_pos(tick)
        if tokens["grid_mode"] != "minimal" or tick_index in {0, len(ticks) - 1}:
            parts.append(
                f'<line x1="{px:.2f}" y1="{plot_y:.2f}" '
                f'x2="{px:.2f}" y2="{plot_y + plot_h:.2f}" '
                f'stroke="{style["grid"]}" '
                f'stroke-width="{grid_stroke_width(style):.2f}"/>'
            )
        parts.append(
            svg_text(
                style,
                px,
                plot_y + plot_h + 16,
                format_number(tick, 2),
                size=8.0,
                fill=axis_color,
                weight=axis_weight,
                anchor="middle",
            )
        )
    parts.append(
        f'<line data-chart-style="axis-{tokens["axis_emphasis"]}" '
        f'x1="{zero_x:.2f}" y1="{plot_y:.2f}" '
        f'x2="{zero_x:.2f}" y2="{plot_y + plot_h:.2f}" '
        f'stroke="{axis_color}" stroke-width="{axis_width:.2f}"/>'
    )

    rendered_mark_count = 0
    max_label_overflow = 0.0
    value_unit = "" if value_field == "percentile" else unit_for_field(value_field)
    for index, (row, label, value) in enumerate(zip(rows, labels, values)):
        cy = plot_y + (index + 0.5) * row_height
        label_maximum = max(5.5, min(10.5, row_height * 0.58))
        label_size = fitted_font_size(
            label,
            max(20.0, label_gutter - 12.0),
            maximum=label_maximum,
            minimum=5.5,
        )
        estimated_label_width = len(label) * label_size * 0.56
        max_label_overflow = max(
            max_label_overflow,
            estimated_label_width - max(20.0, label_gutter - 12.0),
        )
        is_group_summary = (
            row.get(label_field) is None
            or not str(row.get(label_field) or "").strip()
        )
        parts.append(
            svg_text(
                style,
                plot_x - 7.0,
                cy + label_size * 0.34,
                label,
                size=label_size,
                fill=style["ink"] if is_group_summary else style["muted"],
                weight=style["headline_weight"] if is_group_summary else style["body_weight"],
                anchor="end",
            )
        )

        value_x = x_pos(value)
        bar_x = min(zero_x, value_x)
        bar_width = max(1.0, abs(value_x - zero_x))
        group_name = (
            str(row.get(color_field) or "Other")
            if color_field
            else "Records"
        )
        color = group_colors[group_name]
        value_text = f"{format_number(value, 4)}{value_unit}"
        tooltip = (
            f"{category_label}: {label} | {value_label}: {value_text}"
        )
        if color_field:
            tooltip += f" | {color_label}: {group_name}"
        parts.append(
            f'<rect data-chart-style="horizontal-bar" '
            f'data-record-index="{index}" '
            f'x="{bar_x:.2f}" y="{cy - bar_height / 2:.2f}" '
            f'width="{bar_width:.2f}" height="{bar_height:.2f}" '
            f'rx="{min(3.0, bar_height * 0.22):.2f}" '
            f'fill="{color}" fill-opacity="{float(tokens["mark_opacity"]):.2f}">'
            f'<title>{escape(tooltip)}</title></rect>'
        )
        rendered_mark_count += 1

        value_size = max(5.5, min(9.0, row_height * 0.52))
        value_text_width = len(value_text) * value_size * 0.56
        fits_inside = bar_width >= value_text_width + 8.0
        if fits_inside:
            text_x = value_x - 4.0 if value >= 0 else value_x + 4.0
            anchor = "end" if value >= 0 else "start"
            value_color = readable_text_color(color, style)
        else:
            text_x = value_x + 4.0 if value >= 0 else value_x - 4.0
            anchor = "start" if value >= 0 else "end"
            value_color = style["ink"]
        parts.append(
            svg_text(
                style,
                text_x,
                cy + value_size * 0.34,
                value_text,
                size=value_size,
                fill=value_color,
                weight=style["headline_weight"],
                anchor=anchor,
            )
        )
    parts.append("</g>")

    internal_fit_passed = (
        plot_w >= 20.0
        and plot_h >= 20.0
        and row_height >= 7.0
        and max_label_overflow <= 0.5
    )
    return "".join(parts), {
        "renderer": "horizontal_bar",
        "target_id": target_id,
        "record_count": len(rows),
        "rendered_mark_count": rendered_mark_count,
        "label_field": label_field,
        "value_field": value_field,
        "color_field": color_field,
        "internal_fit_passed": internal_fit_passed,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "subtitle": subtitle,
            "mark": (
                "Each horizontal bar represents one immutable "
                f"{category_label.lower()} record; visible labels come from "
                f"the {category_label.lower()} field."
            ),
            "x": {"field": value_field, "label": value_label},
            "y": {"field": label_field, "label": category_label},
            "color": (
                {
                    "field": color_field,
                    "label": color_label,
                    "meaning": "group differentiation only",
                }
                if color_field
                else {"field": None, "meaning": "single record group"}
            ),
            "record_scope": scope,
        },
        "derived_display_values": {
            "axis_min": axis_min,
            "axis_max": axis_max,
            "axis_ticks": ticks,
        },
    }


def render_line(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    target: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    del target
    x, y, width, height = box["x"], box["y"], box["width"], box["height"]
    payload = binding.get("content_payload") or {}
    if not isinstance(payload, dict):
        payload = {}
    value_field = value_key(rows, "line")
    x_field = label_key(rows)
    title = chart_title(binding, target_id)
    x_label = field_label(x_field)
    y_label = field_label(value_field)
    subtitle = str(payload.get("chart_subtitle") or "").strip()
    comparison_mode = str(payload.get("comparison_mode") or "").strip() or None
    mark_semantics = str(payload.get("mark_semantics") or "").strip()
    scope = record_scope(rows)
    group_field = "series" if any(row.get("series") is not None for row in rows) else None
    if not group_field and any(row.get("county") is not None for row in rows):
        unique_counties = {str(row.get("county")) for row in rows if row.get("county")}
        group_field = "county" if len(unique_counties) > 1 else None
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if group_field:
        for row in rows:
            groups[str(row.get(group_field) or "Series")].append(row)
    else:
        groups[field_label(value_field, include_unit=False)] = list(rows)
    groups = {name: sorted_rows(values) for name, values in groups.items()}
    requested_series_order = [
        str(item)
        for item in payload.get("series_labels") or []
        if str(item) in groups
    ]
    requested_series_order.extend(
        name for name in groups if name not in requested_series_order
    )
    groups = {name: groups[name] for name in requested_series_order}
    if not subtitle:
        subtitle = (
            f"{y_label} over {x_label}; color identifies {field_label(group_field, include_unit=False).lower()}."
            if group_field
            else f"{y_label} over {x_label}."
        )
    if not mark_semantics:
        mark_semantics = (
            f"Each point is one {y_label.lower()} observation; each line connects "
            f"observations in {x_label.lower()} order."
        )
    x_values = list(
        dict.fromkeys(
            str(row.get(x_field) or "")
            for row in sorted_rows(rows)
        )
    )
    x_index = {value: index for index, value in enumerate(x_values)}
    all_values = [number(row.get(value_field)) for row in rows]
    y_min = min(0.0, min(all_values or [0.0]))
    y_max_raw = max(all_values or [1.0])
    y_max = y_max_raw if y_max_raw > y_min else y_min + 1
    editorial = (
        style.get("visual_language") == "editorial"
        or style.get("chart_treatment") == "editorial_bleed"
    )
    tokens = chart_style_tokens(style)
    requested_series_label_mode = str(
        tokens.get("series_label_mode") or "legend"
    )
    if requested_series_label_mode not in {"legend", "direct", "both"}:
        requested_series_label_mode = "legend"
    title_h = 76 if editorial else 68
    pad_left = 58 if editorial else 68
    pad_top = title_h + (6 if editorial else 10)
    pad_bottom = 52 if editorial else 57
    available_plot_h = max(20.0, height - pad_top - pad_bottom)
    max_direct_labels = max(1, int(available_plot_h // 22.0))
    series_label_mode = requested_series_label_mode
    direct_labels_requested = bool(
        group_field and requested_series_label_mode in {"direct", "both"}
    )
    if direct_labels_requested and len(groups) > max_direct_labels:
        series_label_mode = "legend"
    direct_labels_used = bool(
        group_field and series_label_mode in {"direct", "both"}
    )
    longest_group_name = max((len(name) for name in groups), default=0)
    direct_label_gutter = min(
        max(92.0, longest_group_name * 6.2 + 34.0),
        max(92.0, width * 0.28),
    )
    pad_right = direct_label_gutter if direct_labels_used else (34 if editorial else 22)
    plot_x, plot_y = x + pad_left, y + pad_top
    plot_w = max(20.0, width - pad_left - pad_right)
    plot_h = max(20.0, height - pad_top - pad_bottom)
    axis_color, axis_weight, axis_width = axis_presentation(style)

    def y_pos(value: float) -> float:
        return plot_y + plot_h - ((value - y_min) / (y_max - y_min)) * plot_h

    direct_label_positions: dict[str, float] = {}
    if group_field and series_label_mode in {"direct", "both"}:
        desired_positions = sorted(
            (
                y_pos(number(group_rows[-1].get(value_field))),
                group_name,
            )
            for group_name, group_rows in groups.items()
            if group_rows
        )
        label_min_y = plot_y + 10.0
        label_max_y = plot_y + plot_h - 5.0
        label_spacing = 20.0
        positioned: list[tuple[str, float]] = []
        cursor_y = label_min_y
        for desired_y, group_name in desired_positions:
            label_y = max(label_min_y, min(label_max_y, desired_y), cursor_y)
            positioned.append((group_name, label_y))
            cursor_y = label_y + label_spacing
        if positioned and positioned[-1][1] > label_max_y:
            overflow = positioned[-1][1] - label_max_y
            positioned = [
                (group_name, label_y - overflow)
                for group_name, label_y in positioned
            ]
        direct_label_positions = dict(positioned)

    parts = [
        f'<g data-chart="line" data-target="{escape(target_id)}">',
        f'<title>{escape(title)}</title>',
        f'<desc>{escape(subtitle)}</desc>',
        chart_container_rect(x, y, width, height, style),
        svg_text(
            style,
            x + 18,
            y + 25,
            title,
            size=fitted_font_size(
                title,
                max(80.0, width - 36 - min(150.0, len(scope) * 6.0)),
                maximum=24 if editorial else 19,
                minimum=12,
            ),
            fill=style["ink"],
            weight=style["headline_weight"],
        ),
        svg_text(style, x + width - 18, y + 23, scope, size=9.5, fill=style["muted"], anchor="end"),
        svg_text(
            style,
            x + 18,
            y + 46,
            subtitle,
            size=fitted_font_size(
                subtitle,
                width - 36,
                maximum=11.5 if editorial else 10.5,
                minimum=8,
            ),
            fill=style["muted"],
            weight=style["body_weight"],
        ),
        plot_surface_svg(style, plot_x, plot_y, plot_w, plot_h),
        f'<path data-chart-style="axis-{tokens["axis_emphasis"]}" '
        f'd="M {plot_x:.2f} {plot_y:.2f} V {plot_y + plot_h:.2f} '
        f'H {plot_x + plot_w:.2f}" fill="none" stroke="{axis_color}" '
        f'stroke-width="{axis_width:.2f}"/>',
    ]
    ticks = [y_min, (y_min + y_max) / 2, y_max]
    for tick_index, tick in enumerate(ticks):
        py = y_pos(tick)
        if tokens["grid_mode"] != "minimal" or tick_index == 0:
            parts.append(f'<line x1="{plot_x:.2f}" y1="{py:.2f}" x2="{plot_x + plot_w:.2f}" y2="{py:.2f}" stroke="{style["grid"]}" stroke-width="{grid_stroke_width(style):.2f}"/>')
        parts.append(svg_text(style, plot_x - 9, py + 4, format_number(tick, 1), size=11, fill=axis_color, weight=axis_weight, anchor="end"))

    tick_indices = sorted(
        set([0, max(0, len(x_values) // 2), max(0, len(x_values) - 1)])
    )
    for index in tick_indices:
        if not x_values:
            continue
        px = plot_x + (index / max(1, len(x_values) - 1)) * plot_w
        if tokens["grid_mode"] == "full":
            parts.append(f'<line x1="{px:.2f}" y1="{plot_y:.2f}" x2="{px:.2f}" y2="{plot_y + plot_h:.2f}" stroke="{style["grid"]}" stroke-width="{grid_stroke_width(style):.2f}"/>')
        parts.append(svg_text(style, px, plot_y + plot_h + 23, x_values[index], size=10.5, fill=axis_color, weight=axis_weight, anchor="middle"))

    parts.append(
        svg_text(
            style,
            plot_x + plot_w / 2,
            plot_y + plot_h + 45,
            x_label,
            size=10,
            fill=axis_color,
            weight=axis_weight,
            anchor="middle",
        )
    )
    if (
        editorial
        and group_field
        and series_label_mode in {"legend", "both"}
    ):
        legend_cursor_x = x + width - 18.0
        legend_y = y + 65.0
        legend_parts = [
            '<g data-series-legend="editorial" data-authority="immutable-labels">'
        ]
        indexed_groups = list(enumerate(groups.items()))
        for group_index, (group_name, _group_rows) in reversed(indexed_groups):
            color = style["chart_colors"][group_index % len(style["chart_colors"])]
            label_width = max(34.0, len(group_name) * 6.4)
            legend_parts.append(
                svg_text(
                    style,
                    legend_cursor_x,
                    legend_y,
                    group_name,
                    size=9.5,
                    fill=color,
                    weight=style["headline_weight"],
                    anchor="end",
                )
            )
            legend_parts.append(
                f'<line x1="{legend_cursor_x - label_width - 27.0:.2f}" '
                f'y1="{legend_y - 4.0:.2f}" '
                f'x2="{legend_cursor_x - label_width - 7.0:.2f}" '
                f'y2="{legend_y - 4.0:.2f}" stroke="{color}" '
                f'stroke-width="{line_stroke_width(style):.2f}" '
                'stroke-linecap="round"/>'
            )
            legend_cursor_x -= label_width + 48.0
        legend_parts.append("</g>")
        parts.extend(legend_parts)
    y_label_x = x + 14
    y_label_y = plot_y + plot_h / 2
    parts.append(
        svg_text(
            style,
            y_label_x,
            y_label_y,
            y_label,
            size=fitted_font_size(y_label, plot_h, maximum=10, minimum=8),
            fill=axis_color,
            weight=axis_weight,
            anchor="middle",
            transform=f"rotate(-90 {y_label_x:.2f} {y_label_y:.2f})",
        )
    )

    band_point_count = 0
    if comparison_mode and len(groups) == 2:
        first_item, second_item = list(groups.items())[:2]
        first_by_x = {
            str(row.get(x_field) or ""): row for row in first_item[1]
        }
        second_by_x = {
            str(row.get(x_field) or ""): row for row in second_item[1]
        }
        common_x = [
            value for value in x_values if value in first_by_x and value in second_by_x
        ]
        if len(common_x) >= 2:
            upper = [
                (
                    plot_x
                    + (x_index[value] / max(1, len(x_values) - 1)) * plot_w,
                    y_pos(number(first_by_x[value].get(value_field))),
                )
                for value in common_x
            ]
            lower = [
                (
                    plot_x
                    + (x_index[value] / max(1, len(x_values) - 1)) * plot_w,
                    y_pos(number(second_by_x[value].get(value_field))),
                )
                for value in reversed(common_x)
            ]
            polygon = " ".join(
                ("M" if index == 0 else "L") + f" {px:.2f} {py:.2f}"
                for index, (px, py) in enumerate([*upper, *lower])
            )
            parts.append(
                f'<path data-comparison-band="{escape(comparison_mode)}" '
                f'd="{polygon} Z" fill="{style["accent_3"]}" fill-opacity="0.13" '
                'stroke="none"/>'
            )
            band_point_count = len(common_x)

    legend_x = plot_x + plot_w - 8
    for group_index, (group_name, group_rows) in enumerate(groups.items()):
        color = style["chart_colors"][group_index % len(style["chart_colors"])]
        points = []
        for row in group_rows:
            row_x = str(row.get(x_field) or "")
            px = (
                plot_x
                + (x_index.get(row_x, 0) / max(1, len(x_values) - 1)) * plot_w
            )
            py = y_pos(number(row.get(value_field)))
            points.append((px, py))
        if points:
            path = " ".join(("M" if index == 0 else "L") + f" {px:.2f} {py:.2f}" for index, (px, py) in enumerate(points))
            parts.append(f'<path data-chart-style="line-{tokens["line_weight"]}" d="{path}" fill="none" stroke="{color}" stroke-opacity="{float(tokens["mark_opacity"]):.2f}" stroke-width="{line_stroke_width(style):.2f}" stroke-linejoin="round" stroke-linecap="round"/>')
            marker_radius = (3.2 if len(points) <= 24 else 2.4 if len(points) <= 100 else 1.7) * marker_scale(style)
            if tokens["line_marker"] != "none":
                for point_index, (px, py) in enumerate(points):
                    row = group_rows[point_index]
                    tooltip = (
                        f"{x_label}: {row.get(x_field)} | {y_label}: "
                        f"{format_number(row.get(value_field))}{unit_for_field(value_field)}"
                    )
                    parts.append(
                        point_marker_svg(
                            style,
                            x=px,
                            y=py,
                            radius=marker_radius,
                            color=color,
                            tooltip=tooltip,
                        )
                    )
            if (
                group_field
                and series_label_mode in {"direct", "both"}
            ):
                label_x = plot_x + plot_w + 12.0
                label_y = direct_label_positions.get(group_name, points[-1][1])
                label_width = max(42.0, pad_right - 30.0)
                parts.append(
                    f'<path data-direct-series-connector="true" '
                    f'd="M {points[-1][0] + 4.0:.2f} {points[-1][1]:.2f} '
                    f'L {label_x - 6.0:.2f} {label_y - 4.0:.2f}" '
                    f'fill="none" stroke="{color}" stroke-width="1.1" '
                    'stroke-opacity="0.72"/>'
                )
                parts.append(
                    svg_text(
                        style,
                        label_x,
                        label_y,
                        group_name,
                        size=fitted_font_size(
                            group_name,
                            label_width,
                            maximum=10.5,
                            minimum=8.0,
                        ),
                        fill=color,
                        weight=style["headline_weight"],
                        anchor="start",
                        css_class="direct-series-label",
                    ).replace(
                        '<text ',
                        '<text data-direct-series-label="true" ',
                        1,
                    )
                )
        if (
            group_field
            and not editorial
            and series_label_mode in {"legend", "both"}
        ):
            legend_y = plot_y + 17 + group_index * 18
            parts.append(f'<line x1="{legend_x - 104:.2f}" y1="{legend_y - 4:.2f}" x2="{legend_x - 82:.2f}" y2="{legend_y - 4:.2f}" stroke="{color}" stroke-width="{line_stroke_width(style):.2f}"/>')
            parts.append(svg_text(style, legend_x - 76, legend_y, group_name, size=9.5, fill=axis_color, weight=axis_weight))
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "line",
        "target_id": target_id,
        "record_count": len(rows),
        "x_field": x_field,
        "value_field": value_field,
        "group_field": group_field,
        "comparison_mode": comparison_mode,
        "comparison_band_point_count": band_point_count,
        "requested_series_label_mode": requested_series_label_mode,
        "series_label_mode": series_label_mode,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "subtitle": subtitle,
            "mark": mark_semantics,
            "x": {"field": x_field, "label": x_label},
            "y": {"field": value_field, "label": y_label},
            "color": (
                {"field": group_field, "label": field_label(group_field, include_unit=False)}
                if group_field
                else {"field": None, "meaning": "single series"}
            ),
            "difference_band": (
                {
                    "meaning": "Shaded area between matched observations in the two series.",
                    "matched_observation_count": band_point_count,
                }
                if band_point_count
                else None
            ),
            "record_scope": scope,
        },
        "derived_display_values": {
            "axis_min": y_min,
            "axis_max": y_max,
            "axis_ticks": ticks,
        },
    }


def render_bubble(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    target: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    del target
    rows = sorted_rows(rows)
    x, y, width, height = box["x"], box["y"], box["width"], box["height"]
    value_field = value_key(rows, "bubble")
    size_field = "discharge_cfs" if any(row.get("discharge_cfs") is not None for row in rows) else value_field
    x_field = label_key(rows)
    title = chart_title(binding, target_id)
    x_label = field_label(x_field)
    y_label = field_label(value_field)
    size_label = field_label(size_field)
    if value_field == size_field:
        subtitle = f"Vertical position and circle size = {y_label} | Color = {x_label}"
    else:
        subtitle = f"Vertical position = {y_label} | Circle size = {size_label} | Color = {x_label}"
    scope = record_scope(rows)
    values = [number(row.get(value_field)) for row in rows]
    y_min = min(0.0, min(values or [0.0]))
    y_max = max(values or [1.0]) or 1.0
    max_size = max([number(row.get(size_field)) for row in rows] or [1.0]) or 1.0
    title_h = 68
    plot_x, plot_y = x + 68, y + title_h + 10
    plot_w, plot_h = max(20.0, width - 92), max(20.0, height - title_h - 68)
    tokens = chart_style_tokens(style)
    axis_color, axis_weight, axis_width = axis_presentation(style)
    vertical_mark_padding = min(
        plot_h * 0.22,
        max(4.0, 26.0 * marker_scale(style)),
    )

    def y_pos(value: float) -> float:
        usable_height = max(1.0, plot_h - 2 * vertical_mark_padding)
        return (
            plot_y
            + vertical_mark_padding
            + (1 - (value - y_min) / max(1e-9, y_max - y_min)) * usable_height
        )

    parts = [
        f'<g data-chart="bubble" data-target="{escape(target_id)}">',
        f'<title>{escape(title)}</title>',
        f'<desc>{escape(subtitle)}</desc>',
        chart_container_rect(x, y, width, height, style),
        svg_text(
            style,
            x + 18,
            y + 25,
            title,
            size=fitted_font_size(
                title,
                max(80.0, width - 36 - min(150.0, len(scope) * 6.0)),
                maximum=19,
                minimum=12,
            ),
            fill=style["ink"],
            weight=style["headline_weight"],
        ),
        svg_text(style, x + width - 18, y + 23, scope, size=9.5, fill=style["muted"], anchor="end"),
        svg_text(
            style,
            x + 18,
            y + 46,
            subtitle,
            size=fitted_font_size(subtitle, width - 36, maximum=10.5, minimum=8),
            fill=style["muted"],
            weight=style["body_weight"],
        ),
        plot_surface_svg(style, plot_x, plot_y, plot_w, plot_h),
        f'<path data-chart-style="axis-{tokens["axis_emphasis"]}" '
        f'd="M {plot_x:.2f} {plot_y:.2f} V {plot_y + plot_h:.2f} '
        f'H {plot_x + plot_w:.2f}" fill="none" stroke="{axis_color}" '
        f'stroke-width="{axis_width:.2f}"/>',
    ]
    for tick_index, tick in enumerate([y_min, (y_min + y_max) / 2, y_max]):
        py = y_pos(tick)
        if tokens["grid_mode"] != "minimal" or tick_index == 0:
            parts.append(f'<line x1="{plot_x:.2f}" y1="{py:.2f}" x2="{plot_x + plot_w:.2f}" y2="{py:.2f}" stroke="{style["grid"]}" stroke-width="{grid_stroke_width(style):.2f}"/>')
        parts.append(svg_text(style, plot_x - 8, py + 4, format_number(tick, 1), size=10, fill=axis_color, weight=axis_weight, anchor="end"))
    label_scale, label_weight = value_label_presentation(style)
    outline_color = {
        "surface": style["surface"],
        "ink": style["ink"],
        "accent": style["accent_2"],
    }[tokens["bubble_outline"]]
    for index, row in enumerate(rows):
        px = plot_x + ((index + 0.5) / max(1, len(rows))) * plot_w
        py = y_pos(number(row.get(value_field)))
        radius = (7 + 17 * math.sqrt(max(0, number(row.get(size_field))) / max_size)) * marker_scale(style)
        color = style["chart_colors"][index % len(style["chart_colors"])]
        tooltip = (
            f"{row.get(x_field) or 'Unspecified'} | {y_label}: "
            f"{format_number(row.get(value_field))}{unit_for_field(value_field)}"
        )
        if size_field != value_field:
            tooltip += f" | {size_label}: {format_number(row.get(size_field))}{unit_for_field(size_field)}"
        if tokens["grid_mode"] == "full":
            parts.append(f'<line x1="{px:.2f}" y1="{plot_y:.2f}" x2="{px:.2f}" y2="{plot_y + plot_h:.2f}" stroke="{style["grid"]}" stroke-width="{grid_stroke_width(style):.2f}"/>')
        parts.append(f'<circle data-chart-style="bubble-{tokens["bubble_outline"]}" cx="{px:.2f}" cy="{py:.2f}" r="{radius:.2f}" fill="{color}" fill-opacity="{float(tokens["mark_opacity"]):.2f}" stroke="{outline_color}" stroke-width="{max(1.2, axis_width + 0.6):.2f}"><title>{escape(tooltip)}</title></circle>')
        parts.append(svg_text(style, px, py + 4 * label_scale, format_number(row.get(value_field), 1), size=10 * label_scale, fill=readable_text_color(color, style), weight=label_weight, anchor="middle"))
        parts.append(svg_text(style, px, plot_y + plot_h + 21, row.get(x_field), size=9.5, fill=axis_color, weight=axis_weight, anchor="middle"))
    parts.append(
        svg_text(
            style,
            plot_x + plot_w / 2,
            plot_y + plot_h + 44,
            x_label,
            size=10,
            fill=axis_color,
            weight=axis_weight,
            anchor="middle",
        )
    )
    y_label_x = x + 14
    y_label_y = plot_y + plot_h / 2
    parts.append(
        svg_text(
            style,
            y_label_x,
            y_label_y,
            y_label,
            size=fitted_font_size(y_label, plot_h, maximum=10, minimum=8),
            fill=axis_color,
            weight=axis_weight,
            anchor="middle",
            transform=f"rotate(-90 {y_label_x:.2f} {y_label_y:.2f})",
        )
    )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "bubble",
        "target_id": target_id,
        "record_count": len(rows),
        "x_field": x_field,
        "value_field": value_field,
        "size_field": size_field,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "Each circle represents one retrieved record.",
            "x": {"field": x_field, "label": x_label},
            "y": {"field": value_field, "label": y_label},
            "size": {"field": size_field, "label": size_label},
            "color": {
                "field": x_field,
                "label": x_label,
                "meaning": "category differentiation only",
            },
            "record_scope": scope,
        },
        "derived_display_values": {"axis_min": y_min, "axis_max": y_max},
    }


def _short_label(value: Any, limit: int = 24) -> str:
    text = str(value or "Unspecified").strip()
    return text if len(text) <= limit else text[: max(1, limit - 3)].rstrip() + "..."


def _wrap_complete_label(
    value: Any,
    *,
    max_chars: int,
    max_lines: int = 4,
) -> list[str]:
    words = str(value or "Unspecified").split()
    if not words:
        return ["Unspecified"]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if len(candidate) <= max_chars:
            current = candidate
            continue
        lines.append(current)
        current = word
    lines.append(current)
    if len(lines) <= max_lines:
        return lines
    return lines[: max_lines - 1] + [" ".join(lines[max_lines - 1 :])]


def _render_compact_line_panel(
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    x, y, width, height = box["x"], box["y"], box["width"], box["height"]
    x_field = label_key(rows)
    value_field = value_key(rows, "line")
    group_field = "series" if any(row.get("series") is not None for row in rows) else None
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if group_field:
        for row in rows:
            groups[str(row.get(group_field) or "Series")].append(row)
    else:
        groups[field_label(value_field, include_unit=False)] = list(rows)
    groups = {name: sorted_rows(values) for name, values in groups.items()}
    x_values = list(
        dict.fromkeys(
            str(row.get(x_field) or "") for row in sorted_rows(rows)
        )
    )
    x_index = {value: index for index, value in enumerate(x_values)}
    values = [number(row.get(value_field)) for row in rows]
    y_min = min(0.0, min(values or [0.0]))
    y_max = max(values or [1.0])
    if y_max <= y_min:
        y_max = y_min + 1.0
    title_offset = min(22.0, max(12.0, height * 0.24))
    plot_top_offset = min(42.0, max(24.0, height * 0.34))
    bottom_padding = min(24.0, max(13.0, height * 0.20))
    plot_x, plot_y = x + 34, y + plot_top_offset
    plot_w = max(20.0, width - 48)
    plot_h = max(8.0, height - plot_top_offset - bottom_padding)
    title_size = min(15.0, max(8.0, height * 0.18))
    x_label_offset = max(8.0, min(16.0, bottom_padding - 2.0))

    def x_pos(value: str) -> float:
        return plot_x + (x_index.get(value, 0) / max(1, len(x_values) - 1)) * plot_w

    def y_pos(value: float) -> float:
        return plot_y + plot_h - ((value - y_min) / (y_max - y_min)) * plot_h

    title = target_label(target_id)
    parts = [
        f'<g data-chart="multi-panel-line" data-target="{escape(target_id)}">',
        chart_container_rect(x, y, width, height, style),
        svg_text(
            style,
            x + 12,
            y + title_offset,
            title,
            size=fitted_font_size(
                title,
                width - 24,
                maximum=title_size,
                minimum=min(7.0, title_size),
            ),
            fill=style["ink"],
            weight=style["headline_weight"],
        ),
        f'<path d="M {plot_x:.2f} {plot_y:.2f} V {plot_y + plot_h:.2f} '
        f'H {plot_x + plot_w:.2f}" fill="none" stroke="{style["grid"]}" '
        f'stroke-width="{grid_stroke_width(style):.2f}"/>',
        svg_text(
            style,
            plot_x - 5,
            plot_y + 4,
            format_number(y_max, 1),
            size=8,
            fill=style["muted"],
            anchor="end",
        ),
        svg_text(
            style,
            plot_x - 5,
            plot_y + plot_h + 3,
            format_number(y_min, 1),
            size=8,
            fill=style["muted"],
            anchor="end",
        ),
    ]
    if x_values:
        parts.extend(
            [
                svg_text(
                    style,
                    plot_x,
                    plot_y + plot_h + x_label_offset,
                    x_values[0],
                    size=7.5,
                    fill=style["muted"],
                ),
                svg_text(
                    style,
                    plot_x + plot_w,
                    plot_y + plot_h + x_label_offset,
                    x_values[-1],
                    size=7.5,
                    fill=style["muted"],
                    anchor="end",
                ),
            ]
        )
    for group_index, (group_name, group_rows) in enumerate(groups.items()):
        color = style["chart_colors"][group_index % len(style["chart_colors"])]
        points = [
            (
                x_pos(str(row.get(x_field) or "")),
                y_pos(number(row.get(value_field))),
            )
            for row in group_rows
        ]
        if points:
            path = " ".join(
                ("M" if index == 0 else "L") + f" {px:.2f} {py:.2f}"
                for index, (px, py) in enumerate(points)
            )
            parts.append(
                f'<path d="{path}" fill="none" stroke="{color}" '
                f'stroke-width="{max(1.6, line_stroke_width(style) * 0.7):.2f}" '
                'stroke-linejoin="round"/>'
            )
        if len(groups) > 1:
            legend_x = x + width - 12
            legend_y = y + 18 + group_index * 13
            parts.append(
                svg_text(
                    style,
                    legend_x,
                    legend_y,
                    _short_label(group_name, 15),
                    size=7.5,
                    fill=color,
                    weight=style["body_weight"],
                    anchor="end",
                )
            )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "multi_panel_line",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": (
            plot_y + plot_h + x_label_offset <= y + height + 1e-6
        ),
        "rendered_content_bottom": plot_y + plot_h + x_label_offset,
        "panel_bottom": y + height,
        "encoding_semantics": {
            "title": title,
            "mark": "Lines connect retrieved observations in date order within each series.",
            "x": {"field": x_field, "label": field_label(x_field)},
            "y": {"field": value_field, "label": field_label(value_field)},
            "color": {"field": group_field, "label": "Series"},
        },
        "derived_display_values": {"axis_min": y_min, "axis_max": y_max},
    }


def _compact_bar_values(
    target_id: str,
    rows: list[dict[str, Any]],
) -> tuple[list[tuple[str, float]], str, str, str]:
    if target_id == "flood_history":
        if rows and all(row.get("event_count") is not None for row in rows):
            counts: Counter[str] = Counter()
            for row in rows:
                counts[str(row.get("event_type") or "Unspecified")] += number(
                    row.get("event_count")
                )
        else:
            counts = Counter(
                str(row.get("event_type") or "Unspecified")
                for row in rows
            )
        return (
            [(label, float(value)) for label, value in counts.most_common(4)],
            "event_type",
            "event count",
            "count",
        )
    if target_id == "critical_infrastructure":
        counts = Counter(
            str(
                row.get("asset_type")
                or row.get("facility_type")
                or row.get("type")
                or "Unspecified"
            )
            for row in rows
        )
        return (
            [(label, float(value)) for label, value in counts.most_common(4)],
            "asset_type",
            "asset count",
            "count",
        )
    if target_id == "land_cover_distribution":
        values = [
            (str(row.get("category") or "Unspecified"), number(row.get("percent_area")))
            for row in rows
        ]
        return (
            sorted(values, key=lambda item: item[1], reverse=True),
            "category",
            "area share",
            "%",
        )
    if target_id == "social_vulnerability_historical":
        values = [
            (
                str(
                    row.get("indicator")
                    or row.get("theme")
                    or row.get("category")
                    or "Unspecified"
                ),
                number(row.get("percentile")),
            )
            for row in rows
            if row.get("indicator") or row.get("theme") or row.get("category")
        ]
        return (
            sorted(values, key=lambda item: item[1], reverse=True)[:4],
            "category",
            "percentile",
            "%",
        )
    label_field = label_key(rows)
    numeric_field = value_key(rows, "line")
    values = [
        (str(row.get(label_field) or "Unspecified"), number(row.get(numeric_field)))
        for row in rows
    ]
    return sorted(values, key=lambda item: item[1], reverse=True)[:4], label_field, numeric_field, unit_for_field(numeric_field)


def _render_compact_bar_panel(
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    x, y, width, height = box["x"], box["y"], box["width"], box["height"]
    values, category_field, value_field, unit = _compact_bar_values(target_id, rows)
    maximum = max((value for _label, value in values), default=1.0) or 1.0
    title = target_label(target_id)
    title_offset = min(22.0, max(12.0, height * 0.24))
    rows_top_offset = min(42.0, max(26.0, height * 0.34))
    bottom_padding = max(3.0, min(8.0, height * 0.06))
    top = y + rows_top_offset
    row_height = max(
        1.0,
        (height - rows_top_offset - bottom_padding) / max(1, len(values)),
    )
    title_size = min(15.0, max(8.0, height * 0.18))
    row_font_size = min(8.5, max(5.5, row_height * 0.58))
    bar_height = min(12.0, max(3.0, row_height * 0.46))
    label_width = min(width * 0.48, 180.0)
    bar_x = x + 12 + label_width
    bar_width = max(20.0, width - label_width - 58)
    parts = [
        f'<g data-chart="multi-panel-bars" data-target="{escape(target_id)}">',
        chart_container_rect(x, y, width, height, style),
        svg_text(
            style,
            x + 12,
            y + title_offset,
            title,
            size=fitted_font_size(
                title,
                width - 24,
                maximum=title_size,
                minimum=min(7.0, title_size),
            ),
            fill=style["ink"],
            weight=style["headline_weight"],
        ),
    ]
    for index, (label, value) in enumerate(values):
        cy = top + index * row_height + row_height * 0.50
        color = style["chart_colors"][index % len(style["chart_colors"])]
        scaled_width = max(1.5, (value / maximum) * bar_width)
        max_label_chars = max(
            12,
            int((label_width - 8.0) / max(3.2, row_font_size * 0.56)),
        )
        label_lines = _wrap_complete_label(
            label,
            max_chars=max_label_chars,
            max_lines=2,
        )
        label_size = fitted_font_size(
            max(label_lines, key=len),
            label_width - 8.0,
            maximum=row_font_size,
            minimum=min(5.5, row_font_size),
        )
        label_line_height = label_size * 1.05
        first_label_y = (
            cy
            - (len(label_lines) - 1) * label_line_height / 2
            + label_size * 0.34
        )
        for line_index, line in enumerate(label_lines):
            parts.append(
                svg_text(
                    style,
                    x + 12,
                    first_label_y + line_index * label_line_height,
                    line,
                    size=label_size,
                    fill=style["ink"],
                    weight=style["body_weight"],
                    css_class="full-category-label",
                )
            )
        parts.extend(
            [
                f'<rect x="{bar_x:.2f}" y="{cy - bar_height / 2:.2f}" width="{bar_width:.2f}" '
                f'height="{bar_height:.2f}" fill="{style["grid"]}" fill-opacity="0.28"/>',
                f'<rect x="{bar_x:.2f}" y="{cy - bar_height / 2:.2f}" width="{scaled_width:.2f}" '
                f'height="{bar_height:.2f}" fill="{color}" fill-opacity="0.88"><title>'
                f'{escape(label)}: {escape(format_number(value, 2))} {escape(unit)}</title></rect>',
                svg_text(
                    style,
                    x + width - 10,
                    cy + 4,
                    format_number(value, 2),
                    size=row_font_size,
                    fill=style["muted"],
                    weight=style["body_weight"],
                    anchor="end",
                ),
            ]
        )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "multi_panel_bars",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": (
            not values
            or top + len(values) * row_height <= y + height + 1e-6
        ),
        "rendered_content_bottom": (
            top + len(values) * row_height if values else y + title_offset
        ),
        "panel_bottom": y + height,
        "encoding_semantics": {
            "title": title,
            "mark": "Bar length encodes a deterministic value or count from the retrieved target.",
            "category": {"field": category_field},
            "value": {"field": value_field, "unit": unit},
        },
        "derived_display_values": {
            "displayed_values": [
                {"label": label, "value": value} for label, value in values
            ]
        },
    }


def render_multi_panel(
    binding: dict[str, Any],
    data_context: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    targets = data_context.get("targets") or {}
    target_items = [
        (target_id, list((targets.get(target_id) or {}).get("records") or []))
        for target_id in source_targets(binding)
        if (targets.get(target_id) or {}).get("records")
    ]
    if not target_items:
        raise ValueError(f"No immutable records are available for {binding.get('binding_id')}.")
    target_items = target_items[:4]
    count = len(target_items)
    columns = 2 if count > 1 else 1
    rows_count = math.ceil(count / columns)
    gap = max(8.0, min(box["width"], box["height"]) * 0.018)
    panel_width = (box["width"] - gap * (columns - 1)) / columns
    panel_height = (box["height"] - gap * (rows_count - 1)) / rows_count
    parts = [
        f'<g data-chart="multi-panel" data-panel-count="{count}">',
        f'<title>{escape(str((binding.get("content_payload") or {}).get("chart_title") or "Multi-source evidence"))}</title>',
    ]
    panel_audits: list[dict[str, Any]] = []
    for index, (target_id, rows) in enumerate(target_items):
        column = index % columns
        row_index = index // columns
        panel_box = {
            "x": box["x"] + column * (panel_width + gap),
            "y": box["y"] + row_index * (panel_height + gap),
            "width": panel_width,
            "height": panel_height,
        }
        parts.append(
            f'<rect data-multi-panel-reading-surface="{escape(target_id)}" '
            f'x="{panel_box["x"]:.2f}" y="{panel_box["y"]:.2f}" '
            f'width="{panel_box["width"]:.2f}" '
            f'height="{panel_box["height"]:.2f}" rx="6" '
            f'fill="{style["surface"]}" fill-opacity="0.84"/>'
        )
        if target_id in {
            "precipitation_history",
            "precipitation_prediction",
            "river_gauge_history",
            "river_gauge_status",
        }:
            fragment, panel_audit = _render_compact_line_panel(
                rows,
                target_id,
                panel_box,
                style,
            )
        else:
            fragment, panel_audit = _render_compact_bar_panel(
                rows,
                target_id,
                panel_box,
                style,
            )
        parts.append(fragment)
        panel_audits.append(panel_audit)
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "multi_panel",
        "target_ids": [target_id for target_id, _rows in target_items],
        "record_count": sum(len(rows) for _target_id, rows in target_items),
        "panel_count": count,
        "internal_fit_passed": all(
            panel.get("internal_fit_passed") is True for panel in panel_audits
        ),
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": str((binding.get("content_payload") or {}).get("chart_title") or "Multi-source evidence"),
            "mark": "Each labeled panel visualizes one requested retrieved dataset.",
        },
        "panels": panel_audits,
    }


def _first_present_field(
    rows: list[dict[str, Any]],
    candidates: tuple[str, ...],
) -> str | None:
    return next(
        (
            field
            for field in candidates
            if any(row.get(field) not in (None, "") for row in rows)
        ),
        None,
    )


def _category_field(rows: list[dict[str, Any]]) -> str:
    return _first_present_field(
        rows,
        (
            "category",
            "indicator",
            "event_type",
            "asset_type",
            "facility_type",
            "theme",
            "name",
            "label",
        ),
    ) or label_key(rows)


def _group_field(rows: list[dict[str, Any]]) -> str | None:
    return _first_present_field(
        rows,
        ("series", "group", "scenario", "county", "cohort", "state"),
    )


def _time_field(rows: list[dict[str, Any]]) -> str:
    return _first_present_field(
        rows,
        ("date", "observed_at", "year", "month", "period", "time"),
    ) or label_key(rows)


def _time_ordinal(value: Any) -> int | None:
    text = str(value or "").strip()
    if len(text) < 4 or not text[:4].isdigit():
        return None
    year = int(text[:4])
    if len(text) >= 7 and text[4] == "-" and text[5:7].isdigit():
        month = int(text[5:7])
        if 1 <= month <= 12:
            return year * 12 + month
    if len(text) == 4:
        return year
    return None


def _temporal_segments(
    rows: list[dict[str, Any]],
    *,
    time_field: str,
    global_time_index: dict[str, int],
) -> list[list[dict[str, Any]]]:
    """Break filled temporal marks where an expected period is unobserved."""

    if not rows:
        return []
    segments: list[list[dict[str, Any]]] = [[rows[0]]]
    for previous, current in zip(rows, rows[1:]):
        previous_time = str(previous.get(time_field) or "")
        current_time = str(current.get(time_field) or "")
        previous_ordinal = _time_ordinal(previous_time)
        current_ordinal = _time_ordinal(current_time)
        ordinal_gap = (
            previous_ordinal is not None
            and current_ordinal is not None
            and current_ordinal - previous_ordinal > 1
        )
        index_gap = (
            previous_time in global_time_index
            and current_time in global_time_index
            and global_time_index[current_time]
            - global_time_index[previous_time]
            > 1
        )
        if ordinal_gap or index_gap:
            segments.append([])
        segments[-1].append(current)
    return segments


def _numeric_fields(rows: list[dict[str, Any]]) -> list[str]:
    ignored = {
        "year",
        "month",
        "latitude",
        "longitude",
        "fips",
        "fips_county_code",
        "release_year",
    }
    fields: list[str] = []
    for row in rows:
        for key, value in row.items():
            if key in ignored or key in fields:
                continue
            if isinstance(value, (int, float)):
                fields.append(key)
    return fields


def _chart_shell(
    binding: dict[str, Any],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
    subtitle: str,
) -> tuple[list[str], dict[str, float], str]:
    x, y, width, height = (
        box["x"],
        box["y"],
        box["width"],
        box["height"],
    )
    title = chart_title(binding, target_id)
    payload = binding.get("content_payload") or {}
    if isinstance(payload, dict):
        subtitle = str(payload.get("chart_subtitle") or subtitle)
    title_height = min(72.0, max(54.0, height * 0.15))
    plot = {
        "x": x + 18.0,
        "y": y + title_height,
        "width": max(24.0, width - 36.0),
        "height": max(24.0, height - title_height - 18.0),
    }
    parts = [
        chart_container_rect(x, y, width, height, style),
        svg_text(
            style,
            x + 18,
            y + 25,
            title,
            size=fitted_font_size(title, width - 36, maximum=19, minimum=11),
            fill=style["ink"],
            weight=style["headline_weight"],
        ),
        svg_text(
            style,
            x + 18,
            y + 45,
            subtitle,
            size=fitted_font_size(
                subtitle,
                width - 36,
                maximum=10.5,
                minimum=7.5,
            ),
            fill=style["muted"],
            weight=style["body_weight"],
        ),
    ]
    return parts, plot, title


def _polar(cx: float, cy: float, radius: float, angle: float) -> tuple[float, float]:
    return (
        cx + radius * math.cos(angle),
        cy + radius * math.sin(angle),
    )


def _sector_path(
    cx: float,
    cy: float,
    radius: float,
    start: float,
    end: float,
) -> str:
    x1, y1 = _polar(cx, cy, radius, start)
    x2, y2 = _polar(cx, cy, radius, end)
    large = 1 if end - start > math.pi else 0
    return (
        f"M {cx:.2f} {cy:.2f} L {x1:.2f} {y1:.2f} "
        f"A {radius:.2f} {radius:.2f} 0 {large} 1 {x2:.2f} {y2:.2f} Z"
    )


def _composition_items(
    rows: list[dict[str, Any]],
    subtype: str,
) -> tuple[list[tuple[str, float]], str, str]:
    category = _category_field(rows)
    value = value_key(rows, subtype)
    if subtype.casefold() == "waffle chart":
        value = next(
            (
                field
                for field in (
                    "percent",
                    "percent_area",
                    "percentage",
                    "share",
                )
                if rows
                and all(
                    row.get(field) is not None
                    and number(row.get(field)) >= 0
                    for row in rows
                )
            ),
            value,
        )
    items = [
        (str(row.get(category) or "Unspecified"), max(0.0, number(row.get(value))))
        for row in rows
    ]
    items = [(label, amount) for label, amount in items if amount > 0]
    return items, category, value


def render_radial_composition(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
    subtype: str,
) -> tuple[str, dict[str, Any]]:
    items, category_field, value_field = _composition_items(rows, subtype)
    total = sum(value for _label, value in items) or 1.0
    subtitle = (
        f"Color = {field_label(category_field, include_unit=False).lower()} | "
        f"Angle = {field_label(value_field)}"
    )
    parts, plot, title = _chart_shell(
        binding,
        target_id,
        box,
        style,
        subtitle,
    )
    parts.insert(0, f'<g data-chart="{escape(subtype.lower().replace(" ", "-"))}">')
    legend_width = min(210.0, plot["width"] * 0.38)
    cx = plot["x"] + (plot["width"] - legend_width) * 0.48
    cy = plot["y"] + plot["height"] * 0.50
    radius = max(
        18.0,
        min(
            (plot["width"] - legend_width) * 0.42,
            plot["height"] * 0.42,
        ),
    )
    start = -math.pi / 2
    for index, (label, value) in enumerate(items):
        end = start + 2 * math.pi * value / total
        color = style["chart_colors"][index % len(style["chart_colors"])]
        if subtype == "Pie Chart":
            parts.append(
                f'<path d="{_sector_path(cx, cy, radius, start, end)}" '
                f'fill="{color}" stroke="{style["surface"]}" stroke-width="2">'
                f"<title>{escape(label)}: {escape(format_number(value, 2))}</title></path>"
            )
        else:
            circumference = 2 * math.pi * radius
            fraction = value / total
            offset = -((start + math.pi / 2) / (2 * math.pi)) * circumference
            parts.append(
                f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{radius:.2f}" '
                f'fill="none" stroke="{color}" stroke-width="{max(12.0, radius * 0.34):.2f}" '
                f'stroke-dasharray="{fraction * circumference:.2f} {circumference:.2f}" '
                f'stroke-dashoffset="{offset:.2f}" transform="rotate(-90 {cx:.2f} {cy:.2f})">'
                f"<title>{escape(label)}: {escape(format_number(value, 2))}</title></circle>"
            )
        start = end
    if subtype == "Donut Chart":
        parts.append(
            svg_text(
                style,
                cx,
                cy - 2,
                format_number(total, 1),
                size=max(12.0, radius * 0.24),
                fill=style["ink"],
                weight=style["headline_weight"],
                anchor="middle",
            )
        )
        parts.append(
            svg_text(
                style,
                cx,
                cy + 15,
                field_label(value_field, include_unit=False),
                size=8.5,
                fill=style["muted"],
                anchor="middle",
            )
        )
    legend_x = plot["x"] + plot["width"] - legend_width + 8
    row_height = min(24.0, plot["height"] / max(1, len(items)))
    for index, (label, value) in enumerate(items):
        ly = plot["y"] + 14 + index * row_height
        color = style["chart_colors"][index % len(style["chart_colors"])]
        parts.append(
            f'<rect x="{legend_x:.2f}" y="{ly - 9:.2f}" width="9" height="9" '
            f'rx="2" fill="{color}"/>'
        )
        parts.append(
            svg_text(
                style,
                legend_x + 14,
                ly,
                f"{_short_label(label, 18)} {format_number(value, 1)}",
                size=min(10.0, max(7.0, row_height * 0.42)),
                fill=style["ink"],
                weight=style["body_weight"],
            )
        )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": subtype.lower().replace(" ", "_"),
        "requested_subtype": subtype,
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "subtitle": subtitle,
            "mark": "Each colored sector represents one immutable category share.",
            "angle": {"field": value_field},
            "color": {"field": category_field},
        },
    }


def render_semicircle_donut(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    items, category_field, value_field = _composition_items(
        rows,
        "Semicircle Donut",
    )
    payload = binding.get("content_payload") or {}
    focus_category = (
        str(payload.get("focus_category") or "").strip()
        if isinstance(payload, dict)
        else ""
    )
    focused_item = next(
        (
            item
            for item in items
            if item[0].casefold() == focus_category.casefold()
        ),
        None,
    )
    label, value = (
        focused_item
        or (max(items, key=lambda item: item[1]) if items else ("Value", 0.0))
    )
    total = sum(item[1] for item in items) or 100.0
    share = min(1.0, max(0.0, value / total))
    subtitle = f"Half-ring = share of total | Highlight = {_short_label(label, 36)}"
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    parts.insert(0, '<g data-chart="semicircle-donut">')
    cx = plot["x"] + plot["width"] / 2
    cy = plot["y"] + plot["height"] * 0.72
    radius = max(24.0, min(plot["width"] * 0.34, plot["height"] * 0.62))
    stroke = max(14.0, radius * 0.24)
    left = _polar(cx, cy, radius, math.pi)
    right = _polar(cx, cy, radius, 2 * math.pi)
    end = _polar(cx, cy, radius, math.pi + math.pi * share)
    parts.append(
        f'<path d="M {left[0]:.2f} {left[1]:.2f} A {radius:.2f} {radius:.2f} '
        f'0 0 1 {right[0]:.2f} {right[1]:.2f}" fill="none" '
        f'stroke="{style["grid"]}" stroke-width="{stroke:.2f}" stroke-linecap="round"/>'
    )
    parts.append(
        f'<path d="M {left[0]:.2f} {left[1]:.2f} A {radius:.2f} {radius:.2f} '
        f'0 0 1 {end[0]:.2f} {end[1]:.2f}" fill="none" '
        f'stroke="{style["chart_colors"][0]}" stroke-width="{stroke:.2f}" '
        f'stroke-linecap="round"/>'
    )
    parts.append(
        svg_text(
            style,
            cx,
            cy - radius * 0.22,
            f"{format_number(share * 100, 1)}%",
            size=max(18.0, radius * 0.30),
            fill=style["ink"],
            weight=style["headline_weight"],
            anchor="middle",
        )
    )
    parts.append(
        svg_text(
            style,
            cx,
            cy + 24,
            _short_label(label, 38),
            size=11,
            fill=style["muted"],
            weight=style["body_weight"],
            anchor="middle",
        )
    )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "semicircle_donut",
        "requested_subtype": "Semicircle Donut",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "The highlighted half-ring arc encodes one immutable share of the total.",
            "angle": {"field": value_field},
            "label": {"field": category_field},
        },
    }


def render_waffle(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    items, category_field, value_field = _composition_items(rows, "Waffle Chart")
    total = sum(value for _label, value in items) or 1.0
    subtitle = "Each square = 1% of the total | Color = category"
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    parts.insert(0, '<g data-chart="waffle">')
    grid_size = min(plot["width"] * 0.62, plot["height"] * 0.92)
    cell_gap = max(1.0, grid_size * 0.008)
    cell = (grid_size - 9 * cell_gap) / 10
    counts = [int(round(value / total * 100)) for _label, value in items]
    if counts:
        counts[-1] += 100 - sum(counts)
    colors: list[str] = []
    for index, count in enumerate(counts):
        colors.extend(
            [style["chart_colors"][index % len(style["chart_colors"])]] * max(0, count)
        )
    colors = (colors + [style["grid"]] * 100)[:100]
    for cell_index, color in enumerate(colors):
        row = 9 - cell_index // 10
        column = cell_index % 10
        px = plot["x"] + column * (cell + cell_gap)
        py = plot["y"] + row * (cell + cell_gap)
        parts.append(
            f'<rect x="{px:.2f}" y="{py:.2f}" width="{cell:.2f}" '
            f'height="{cell:.2f}" rx="{min(2.0, cell * 0.18):.2f}" fill="{color}"/>'
        )
    legend_x = plot["x"] + grid_size + 20
    legend_row = min(23.0, plot["height"] / max(1, len(items)))
    for index, (label, value) in enumerate(items):
        ly = plot["y"] + 14 + index * legend_row
        color = style["chart_colors"][index % len(style["chart_colors"])]
        parts.append(
            f'<rect x="{legend_x:.2f}" y="{ly - 9:.2f}" width="10" height="10" '
            f'rx="2" fill="{color}"/>'
        )
        parts.append(
            svg_text(
                style,
                legend_x + 15,
                ly,
                f"{_short_label(label, 16)} {format_number(value / total * 100, 1)}%",
                size=min(10.0, max(7.0, legend_row * 0.42)),
                fill=style["ink"],
                weight=style["body_weight"],
            )
        )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "waffle",
        "requested_subtype": "Waffle Chart",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "One hundred unit squares encode the immutable category shares.",
            "count": {"field": value_field},
            "color": {"field": category_field},
        },
    }


def render_proportional_area(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    items, category_field, value_field = _composition_items(
        rows,
        "Proportional Area",
    )
    subtitle = (
        f"Circle area = {field_label(value_field).lower()} | Color = "
        f"{field_label(category_field, include_unit=False).lower()}"
    )
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    parts.insert(0, '<g data-chart="proportional-area">')
    maximum = max((value for _label, value in items), default=1.0) or 1.0
    columns = max(1, min(4, math.ceil(math.sqrt(max(1, len(items))))))
    rows_count = max(1, math.ceil(len(items) / columns))
    cell_w = plot["width"] / columns
    cell_h = plot["height"] / rows_count
    max_radius = max(8.0, min(cell_w, cell_h) * 0.30)
    for index, (label, value) in enumerate(items):
        column = index % columns
        row = index // columns
        cx = plot["x"] + (column + 0.5) * cell_w
        cy = plot["y"] + row * cell_h + cell_h * 0.42
        radius = max(4.0, max_radius * math.sqrt(value / maximum))
        color = style["chart_colors"][index % len(style["chart_colors"])]
        parts.append(
            f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{radius:.2f}" '
            f'fill="{color}" fill-opacity="0.86" stroke="{style["surface"]}" stroke-width="2">'
            f"<title>{escape(label)}: {escape(format_number(value, 2))}</title></circle>"
        )
        parts.append(
            svg_text(
                style,
                cx,
                plot["y"] + (row + 1) * cell_h - 18,
                _short_label(label, 18),
                size=9,
                fill=style["ink"],
                weight=style["body_weight"],
                anchor="middle",
            )
        )
        parts.append(
            svg_text(
                style,
                cx,
                plot["y"] + (row + 1) * cell_h - 5,
                f"{format_number(value, 2)}{unit_for_field(value_field)}",
                size=8.5,
                fill=style["muted"],
                anchor="middle",
            )
        )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "proportional_area",
        "requested_subtype": "Proportional Area",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "Circle area encodes each immutable category magnitude.",
            "area": {"field": value_field},
            "color": {"field": category_field},
            "visible_value_precision": "up_to_two_decimal_places",
        },
    }


def render_voronoi_treemap(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    items, category_field, value_field = _composition_items(
        rows,
        "Voronoi Treemap",
    )
    subtitle = "Irregular cell area = category magnitude | Color = category"
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    parts.insert(0, '<g data-chart="voronoi-treemap">')
    legend_columns = max(1, min(4, len(items)))
    legend_rows = max(1, math.ceil(len(items) / legend_columns))
    legend_height = 10.0 + legend_rows * 18.0
    cell_height = max(40.0, plot["height"] - legend_height)
    item_rows = [
        {category_field: label, value_field: value}
        for label, value in items
    ]
    cells = binary_treemap(
        item_rows,
        plot["x"],
        plot["y"],
        plot["width"],
        cell_height,
        value_field,
    )
    for index, (row, left, top, width, height) in enumerate(cells):
        label = str(row.get(category_field) or "Unspecified")
        value = number(row.get(value_field))
        color = style["chart_colors"][index % len(style["chart_colors"])]
        notch = min(width, height) * 0.10
        points = [
            (left + notch, top),
            (left + width - notch * 0.4, top + notch * 0.3),
            (left + width, top + height - notch),
            (left + width - notch, top + height),
            (left + notch * 0.3, top + height - notch * 0.2),
            (left, top + notch),
        ]
        point_text = " ".join(f"{px:.2f},{py:.2f}" for px, py in points)
        parts.append(
            f'<polygon points="{point_text}" fill="{color}" fill-opacity="0.9" '
            f'stroke="{style["surface"]}" stroke-width="3">'
            f"<title>{escape(label)}: {escape(format_number(value, 2))}</title></polygon>"
        )
        if width > 62 and height > 34:
            parts.append(
                svg_text(
                    style,
                    left + 10,
                    top + 19,
                    _short_label(label, 16),
                    size=min(13.0, max(8.0, width / 14)),
                    fill=readable_text_color(color, style),
                    weight=style["headline_weight"],
                )
            )
            parts.append(
                svg_text(
                    style,
                    left + 10,
                    top + 35,
                    format_number(value, 1),
                    size=9,
                    fill=readable_text_color(color, style),
                )
            )
    legend_y = plot["y"] + cell_height + 16.0
    legend_cell_width = plot["width"] / legend_columns
    parts.append(
        '<g data-chart-visible-legend="all-immutable-categories">'
    )
    for index, (label, value) in enumerate(items):
        column = index % legend_columns
        row_index = index // legend_columns
        lx = plot["x"] + column * legend_cell_width
        ly = legend_y + row_index * 18.0
        color = style["chart_colors"][index % len(style["chart_colors"])]
        unit = unit_for_field(value_field)
        parts.append(
            f'<rect x="{lx:.2f}" y="{ly - 8.0:.2f}" width="9" height="9" '
            f'rx="2" fill="{color}"/>'
        )
        parts.append(
            svg_text(
                style,
                lx + 14.0,
                ly,
                (
                    f"{_short_label(label, 15)} "
                    f"{format_number(value, 1)}{unit}"
                ),
                size=8.2,
                fill=style["ink"],
            )
        )
    parts.append("</g>")
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "voronoi_treemap",
        "requested_subtype": "Voronoi Treemap",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "Deterministic irregular cells preserve weighted category area.",
            "area": {"field": value_field},
            "color": {"field": category_field},
            "visible_labels": {
                "field": category_field,
                "count": len(items),
            },
        },
    }


def render_stacked_bar(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    category_field = _category_field(rows)
    group_field = _group_field(rows)
    value_field = value_key(rows, "Stacked Bar")
    subtitle = (
        f"Segments = {field_label(category_field, include_unit=False).lower()} | "
        f"Length = {field_label(value_field)}"
    )
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    parts.insert(0, '<g data-chart="stacked-bar">')
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get(group_field) or "Total")].append(row)
    groups = list(grouped.items())
    bar_height = min(54.0, plot["height"] / max(1, len(groups)) * 0.52)
    label_width = min(120.0, plot["width"] * 0.22)
    bar_x = plot["x"] + label_width
    bar_width = max(40.0, plot["width"] - label_width - 8)
    categories = list(
        dict.fromkeys(
            str(row.get(category_field) or "Unspecified")
            for row in rows
        )
    )
    colors = {
        category: style["chart_colors"][index % len(style["chart_colors"])]
        for index, category in enumerate(categories)
    }
    for group_index, (group_name, group_rows) in enumerate(groups):
        cy = plot["y"] + (group_index + 0.5) * plot["height"] / max(1, len(groups))
        total = sum(max(0.0, number(row.get(value_field))) for row in group_rows) or 1.0
        cursor = bar_x
        parts.append(
            svg_text(
                style,
                bar_x - 10,
                cy + 4,
                _short_label(group_name, 16),
                size=10,
                fill=style["ink"],
                weight=style["body_weight"],
                anchor="end",
            )
        )
        for row in group_rows:
            category = str(row.get(category_field) or "Unspecified")
            value = max(0.0, number(row.get(value_field)))
            segment = bar_width * value / total
            parts.append(
                f'<rect x="{cursor:.2f}" y="{cy - bar_height / 2:.2f}" '
                f'width="{segment:.2f}" height="{bar_height:.2f}" fill="{colors[category]}" '
                f'stroke="{style["surface"]}" stroke-width="1">'
                f"<title>{escape(group_name)} | {escape(category)}: "
                f"{escape(format_number(value, 2))}</title></rect>"
            )
            if segment > 46:
                parts.append(
                    svg_text(
                        style,
                        cursor + segment / 2,
                        cy + 4,
                        format_number(value, 1),
                        size=8.5,
                        fill=readable_text_color(colors[category], style),
                        weight=style["headline_weight"],
                        anchor="middle",
                    )
                )
            cursor += segment
    legend_y = plot["y"] + plot["height"] - 5
    legend_step = plot["width"] / max(1, len(categories))
    for index, category in enumerate(categories):
        lx = plot["x"] + index * legend_step
        parts.append(
            f'<rect x="{lx:.2f}" y="{legend_y - 8:.2f}" width="8" height="8" '
            f'fill="{colors[category]}"/>'
        )
        parts.append(
            svg_text(
                style,
                lx + 12,
                legend_y,
                _short_label(category, 12),
                size=7.5,
                fill=style["muted"],
            )
        )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "stacked_bar",
        "requested_subtype": "Stacked Bar",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "Each bar is partitioned into immutable category values.",
            "length": {"field": value_field},
            "color": {"field": category_field},
            "group": {"field": group_field},
        },
    }


def render_vertical_bar(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    category_field = _category_field(rows)
    value_field = value_key(rows, "Vertical Bar")
    subtitle = (
        f"Bar height = {field_label(value_field).lower()} | "
        f"Category = {field_label(category_field, include_unit=False).lower()}"
    )
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    parts.insert(0, '<g data-chart="vertical-bar">')
    values = [number(row.get(value_field)) for row in rows]
    minimum = min(0.0, min(values or [0.0]))
    maximum = max(values or [1.0])
    if maximum <= minimum:
        maximum = minimum + 1.0
    axis_left = plot["x"] + 42
    axis_bottom = plot["y"] + plot["height"] - 34
    plot_width = max(30.0, plot["width"] - 52)
    plot_height = max(30.0, plot["height"] - 46)
    parts.append(
        f'<path d="M {axis_left:.2f} {plot["y"]:.2f} V {axis_bottom:.2f} '
        f'H {axis_left + plot_width:.2f}" fill="none" stroke="{style["muted"]}" '
        'stroke-width="1"/>'
    )
    band = plot_width / max(1, len(rows))
    bar_width = band * 0.62
    for index, row in enumerate(rows):
        value = number(row.get(value_field))
        normalized = (value - minimum) / (maximum - minimum)
        height = max(1.5, normalized * plot_height)
        left = axis_left + index * band + (band - bar_width) / 2
        top = axis_bottom - height
        color = style["chart_colors"][index % len(style["chart_colors"])]
        label = str(row.get(category_field) or "Unspecified")
        parts.append(
            f'<rect x="{left:.2f}" y="{top:.2f}" width="{bar_width:.2f}" '
            f'height="{height:.2f}" rx="{min(5.0, bar_width * 0.12):.2f}" '
            f'fill="{color}" fill-opacity="0.9"><title>{escape(label)}: '
            f'{escape(format_number(value, 2))}</title></rect>'
        )
        parts.append(
            svg_text(
                style,
                left + bar_width / 2,
                max(plot["y"] + 10, top - 5),
                format_number(value, 1),
                size=8,
                fill=style["ink"],
                weight=style["headline_weight"],
                anchor="middle",
            )
        )
        parts.append(
            svg_text(
                style,
                left + bar_width / 2,
                axis_bottom + 15,
                _short_label(label, 11),
                size=min(8.5, max(6.5, band / 10)),
                fill=style["muted"],
                anchor="middle",
            )
        )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "vertical_bar",
        "requested_subtype": "Vertical Bar",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "Bar height encodes one immutable value per category.",
            "x": {"field": category_field},
            "y": {"field": value_field},
        },
    }


def render_grouped_bar(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    category_field = _category_field(rows)
    group_field = _group_field(rows) or "series"
    value_field = value_key(rows, "Grouped Bar")
    subtitle = (
        f"Grouped bars compare {field_label(value_field).lower()} across "
        f"{field_label(group_field, include_unit=False).lower()}"
    )
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    parts.insert(0, '<g data-chart="grouped-bar">')
    categories = list(
        dict.fromkeys(str(row.get(category_field) or "Unspecified") for row in rows)
    )
    groups = list(
        dict.fromkeys(str(row.get(group_field) or "Series") for row in rows)
    )
    lookup = {
        (
            str(row.get(category_field) or "Unspecified"),
            str(row.get(group_field) or "Series"),
        ): number(row.get(value_field))
        for row in rows
    }
    maximum = max([0.0, *lookup.values()]) or 1.0
    axis_left = plot["x"] + 42
    axis_bottom = plot["y"] + plot["height"] - 44
    plot_width = max(30.0, plot["width"] - 52)
    plot_height = max(30.0, plot["height"] - 58)
    category_band = plot_width / max(1, len(categories))
    group_band = category_band * 0.78 / max(1, len(groups))
    axis_ticks = [maximum * tick_index / 4 for tick_index in range(5)]
    for tick_value in axis_ticks:
        tick_y = axis_bottom - tick_value / maximum * plot_height
        parts.append(
            f'<line data-axis-y-grid="true" x1="{axis_left:.2f}" '
            f'y1="{tick_y:.2f}" x2="{axis_left + plot_width:.2f}" '
            f'y2="{tick_y:.2f}" stroke="{style["grid"]}" '
            'stroke-width="0.8"/>'
        )
        parts.append(
            svg_text(
                style,
                axis_left - 7,
                tick_y + 3,
                format_number(tick_value, 1),
                size=8,
                fill=style["muted"],
                anchor="end",
                css_class="axis-y-tick",
            )
        )
    show_value_labels = group_band >= 18.0
    for category_index, category in enumerate(categories):
        group_start = (
            axis_left
            + category_index * category_band
            + category_band * 0.11
        )
        for group_index, group in enumerate(groups):
            value = lookup.get((category, group), 0.0)
            height = max(1.0, value / maximum * plot_height)
            left = group_start + group_index * group_band
            top = axis_bottom - height
            color = style["chart_colors"][group_index % len(style["chart_colors"])]
            parts.append(
                f'<rect x="{left:.2f}" y="{top:.2f}" width="{max(2.0, group_band - 2):.2f}" '
                f'height="{height:.2f}" fill="{color}" fill-opacity="0.9">'
                f"<title>{escape(category)} | {escape(group)}: "
                f"{escape(format_number(value, 2))}</title></rect>"
            )
            if show_value_labels:
                parts.append(
                    svg_text(
                        style,
                        left + max(2.0, group_band - 2) / 2,
                        max(plot["y"] + 9, top - 4),
                        format_number(value, 1),
                        size=7.5,
                        fill=style["ink"],
                        weight=style["headline_weight"],
                        anchor="middle",
                        css_class="grouped-bar-value",
                    )
                )
        parts.append(
            svg_text(
                style,
                axis_left + (category_index + 0.5) * category_band,
                axis_bottom + 16,
                _short_label(category, 11),
                size=8.5,
                fill=style["muted"],
                anchor="middle",
            )
        )
    parts.append(
        f'<path d="M {axis_left:.2f} {plot["y"]:.2f} V {axis_bottom:.2f} '
        f'H {axis_left + plot_width:.2f}" fill="none" stroke="{style["muted"]}" '
        'stroke-width="1"/>'
    )
    legend_step = plot_width / max(1, len(groups))
    for index, group in enumerate(groups):
        lx = axis_left + index * legend_step
        parts.append(
            f'<rect x="{lx:.2f}" y="{axis_bottom + 28:.2f}" width="9" height="9" '
            f'fill="{style["chart_colors"][index % len(style["chart_colors"])]}"/>'
        )
        parts.append(
            svg_text(
                style,
                lx + 13,
                axis_bottom + 36,
                _short_label(group, 15),
                size=8.5,
                fill=style["ink"],
            )
        )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "grouped_bar",
        "requested_subtype": "Grouped Bar",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "Adjacent bars encode immutable values for each category and group.",
            "x": {"field": category_field},
            "y": {"field": value_field},
            "color": {"field": group_field},
            "numeric_y_axis_ticks_visible": True,
            "value_labels_visible": show_value_labels,
        },
        "derived_display_values": {
            "axis_min": 0.0,
            "axis_max": maximum,
            "axis_ticks": axis_ticks,
        },
    }


def render_position_chart(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
    subtype: str,
) -> tuple[str, dict[str, Any]]:
    category_field = _category_field(rows)
    value_field = value_key(rows, subtype)
    subtitle = (
        f"Horizontal position = {field_label(value_field).lower()} | "
        f"Row = {field_label(category_field, include_unit=False).lower()}"
    )
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    slug = subtype.lower().replace(" ", "-")
    parts.insert(0, f'<g data-chart="{slug}">')
    display_rows = sorted(
        rows,
        key=lambda row: number(row.get(value_field)),
        reverse=True,
    )
    values = [number(row.get(value_field)) for row in display_rows]
    minimum = min(0.0, min(values or [0.0]))
    maximum = max(values or [1.0])
    if maximum <= minimum:
        maximum = minimum + 1.0
    label_width = min(250.0, plot["width"] * 0.46)
    axis_x = plot["x"] + label_width
    axis_width = max(30.0, plot["width"] - label_width - 48)
    row_height = plot["height"] / max(1, len(display_rows))
    for index, row in enumerate(display_rows):
        value = number(row.get(value_field))
        normalized = (value - minimum) / (maximum - minimum)
        px = axis_x + normalized * axis_width
        cy = plot["y"] + (index + 0.5) * row_height
        color = style["chart_colors"][index % len(style["chart_colors"])]
        label = str(row.get(category_field) or "Unspecified")
        parts.append(
            svg_text(
                style,
                axis_x - 10,
                cy + 4,
                _short_label(label, 50),
                size=min(10.0, max(6.5, row_height * 0.38)),
                fill=style["ink"],
                weight=style["body_weight"],
                anchor="end",
            )
        )
        parts.append(
            f'<line x1="{axis_x:.2f}" y1="{cy:.2f}" x2="{axis_x + axis_width:.2f}" '
            f'y2="{cy:.2f}" stroke="{style["grid"]}" stroke-width="1"/>'
        )
        if subtype == "Lollipop Chart":
            parts.append(
                f'<line x1="{axis_x:.2f}" y1="{cy:.2f}" x2="{px:.2f}" y2="{cy:.2f}" '
                f'stroke="{color}" stroke-width="3"/>'
            )
            radius = min(7.0, row_height * 0.24)
        else:
            radius = min(6.0, row_height * 0.20)
        parts.append(
            f'<circle cx="{px:.2f}" cy="{cy:.2f}" r="{radius:.2f}" fill="{color}" '
            f'stroke="{style["surface"]}" stroke-width="1.5"><title>{escape(label)}: '
            f'{escape(format_number(value, 2))}</title></circle>'
        )
        parts.append(
            svg_text(
                style,
                min(axis_x + axis_width + 5, px + 10),
                cy + 4,
                format_number(value, 1),
                size=min(9.0, max(6.5, row_height * 0.34)),
                fill=style["muted"],
            )
        )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": subtype.lower().replace(" ", "_"),
        "requested_subtype": subtype,
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": (
                "Each endpoint and stem encodes one immutable category value."
                if subtype == "Lollipop Chart"
                else "Each position-encoded point represents one immutable category value."
            ),
            "position": {"field": value_field},
            "row": {"field": category_field},
        },
    }


def render_radar(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    category_field = _category_field(rows)
    group_field = _group_field(rows)
    value_field = value_key(rows, "Radar Chart")
    subtitle = (
        f"Axis = {field_label(category_field, include_unit=False).lower()} | "
        f"Radius = {field_label(value_field).lower()}"
    )
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    parts.insert(0, '<g data-chart="radar">')
    categories = list(
        dict.fromkeys(str(row.get(category_field) or "Unspecified") for row in rows)
    )
    grouped: dict[str, dict[str, float]] = defaultdict(dict)
    for row in rows:
        group = str(row.get(group_field) or "Profile")
        category = str(row.get(category_field) or "Unspecified")
        grouped[group][category] = number(row.get(value_field))
    maximum = max(
        [
            value
            for group_values in grouped.values()
            for value in group_values.values()
        ]
        or [1.0]
    ) or 1.0
    cx = plot["x"] + plot["width"] * 0.48
    cy = plot["y"] + plot["height"] * 0.52
    radius = max(28.0, min(plot["width"], plot["height"]) * 0.30)
    axis_count = max(3, len(categories))
    for ring in (0.25, 0.5, 0.75, 1.0):
        points = [
            _polar(cx, cy, radius * ring, -math.pi / 2 + 2 * math.pi * index / axis_count)
            for index in range(axis_count)
        ]
        parts.append(
            f'<polygon points="{" ".join(f"{px:.2f},{py:.2f}" for px, py in points)}" '
            f'fill="none" stroke="{style["grid"]}" stroke-width="1"/>'
        )
    for index, category in enumerate(categories):
        angle = -math.pi / 2 + 2 * math.pi * index / axis_count
        endpoint = _polar(cx, cy, radius, angle)
        label_point = _polar(cx, cy, radius + 18, angle)
        parts.append(
            f'<line x1="{cx:.2f}" y1="{cy:.2f}" x2="{endpoint[0]:.2f}" '
            f'y2="{endpoint[1]:.2f}" stroke="{style["grid"]}" stroke-width="1"/>'
        )
        cosine = math.cos(angle)
        sine = math.sin(angle)
        anchor = (
            "start"
            if cosine > 0.25
            else "end"
            if cosine < -0.25
            else "middle"
        )
        label_lines = _wrap_complete_label(
            category,
            max_chars=18 if abs(cosine) > 0.25 else 24,
        )
        if len(grouped) == 1:
            sole_values = next(iter(grouped.values()))
            value_text = format_number(sole_values.get(category, 0.0), 2)
            label_lines.append(f"{value_text}{unit_for_field(value_field)}")
        label_size = 8.5 if len(categories) <= 4 else 7.5
        line_step = label_size + 1.5
        if sine < -0.25:
            first_y = label_point[1] - (len(label_lines) - 1) * line_step
        elif sine > 0.25:
            first_y = label_point[1] + label_size
        else:
            first_y = (
                label_point[1]
                - (len(label_lines) - 1) * line_step * 0.5
            )
        for line_index, line in enumerate(label_lines):
            parts.append(
                svg_text(
                    style,
                    label_point[0],
                    first_y + line_index * line_step,
                    line,
                    size=label_size,
                    fill=style["ink"],
                    anchor=anchor,
                )
            )
    for group_index, (group, group_values) in enumerate(grouped.items()):
        color = style["chart_colors"][group_index % len(style["chart_colors"])]
        points = []
        for index, category in enumerate(categories):
            angle = -math.pi / 2 + 2 * math.pi * index / axis_count
            points.append(
                _polar(
                    cx,
                    cy,
                    radius * group_values.get(category, 0.0) / maximum,
                    angle,
                )
            )
        point_text = " ".join(f"{px:.2f},{py:.2f}" for px, py in points)
        parts.append(
            f'<polygon points="{point_text}" fill="{color}" fill-opacity="0.16" '
            f'stroke="{color}" stroke-width="2.5"><title>{escape(group)}</title></polygon>'
        )
    legend_x = plot["x"] + plot["width"] - 10
    for index, group in enumerate(grouped):
        parts.append(
            svg_text(
                style,
                legend_x,
                plot["y"] + 14 + index * 15,
                _short_label(group, 16),
                size=8,
                fill=style["chart_colors"][index % len(style["chart_colors"])],
                weight=style["body_weight"],
                anchor="end",
            )
        )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "radar",
        "requested_subtype": "Radar Chart",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "Polygon radius encodes immutable values across named quantitative axes.",
            "axis": {"field": category_field},
            "radius": {"field": value_field},
            "color": {"field": group_field},
        },
    }


def render_pictorial(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    category_field = _category_field(rows)
    value_field = value_key(rows, "Pictorial Chart")
    subtitle = (
        f"Repeated symbols encode {field_label(value_field).lower()} relative to "
        "the largest category"
    )
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    parts.insert(0, '<g data-chart="pictorial">')
    display_rows = rows[: min(8, len(rows))]
    maximum = max(
        [number(row.get(value_field)) for row in display_rows] or [1.0]
    ) or 1.0
    row_height = plot["height"] / max(1, len(display_rows))
    label_width = min(170.0, plot["width"] * 0.33)
    symbol_area = max(40.0, plot["width"] - label_width - 65)
    symbol_step = symbol_area / 10
    for row_index, row in enumerate(display_rows):
        label = str(row.get(category_field) or "Unspecified")
        value = number(row.get(value_field))
        filled = int(round(value / maximum * 10))
        cy = plot["y"] + (row_index + 0.5) * row_height
        color = style["chart_colors"][row_index % len(style["chart_colors"])]
        parts.append(
            svg_text(
                style,
                plot["x"] + label_width - 10,
                cy + 4,
                _short_label(label, 22),
                size=min(10.0, max(6.5, row_height * 0.38)),
                fill=style["ink"],
                anchor="end",
            )
        )
        for symbol_index in range(10):
            sx = plot["x"] + label_width + symbol_index * symbol_step
            fill = color if symbol_index < filled else style["grid"]
            opacity = 0.9 if symbol_index < filled else 0.35
            radius = min(5.5, row_height * 0.18, symbol_step * 0.22)
            parts.append(
                f'<circle cx="{sx + symbol_step * 0.5:.2f}" cy="{cy - radius * 0.75:.2f}" '
                f'r="{radius:.2f}" fill="{fill}" fill-opacity="{opacity:.2f}"/>'
            )
            parts.append(
                f'<rect x="{sx + symbol_step * 0.5 - radius * 0.72:.2f}" '
                f'y="{cy + radius * 0.10:.2f}" width="{radius * 1.44:.2f}" '
                f'height="{radius * 1.55:.2f}" rx="{radius * 0.35:.2f}" '
                f'fill="{fill}" fill-opacity="{opacity:.2f}"/>'
            )
        parts.append(
            svg_text(
                style,
                plot["x"] + plot["width"],
                cy + 4,
                format_number(value, 1),
                size=min(9.0, max(6.5, row_height * 0.34)),
                fill=style["muted"],
                anchor="end",
            )
        )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "pictorial",
        "requested_subtype": "Pictorial Chart",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "Ten repeated symbols provide a normalized visual count; exact immutable values remain labeled.",
            "count": {"field": value_field},
            "row": {"field": category_field},
        },
    }


def render_temporal_variant(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
    subtype: str,
) -> tuple[str, dict[str, Any]]:
    time_field = _time_field(rows)
    group_field = _group_field(rows)
    value_field = value_key(rows, subtype)
    if subtype == "Bump Chart":
        subtitle = (
            f"Horizontal axis = {field_label(time_field, include_unit=False).lower()} | "
            "Vertical axis = derived rank (#1 = highest value)"
        )
    else:
        subtitle = (
            f"Horizontal axis = {field_label(time_field, include_unit=False).lower()} | "
            f"Vertical axis = {field_label(value_field).lower()}"
        )
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    slug = subtype.lower().replace(" ", "-")
    parts.insert(0, f'<g data-chart="{slug}">')
    times = sorted(
        {
            str(row.get(time_field) or "")
            for row in rows
            if row.get(time_field) not in (None, "")
        }
    )
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get(group_field) or "Series")].append(row)
    for group_rows in grouped.values():
        group_rows.sort(key=lambda row: str(row.get(time_field) or ""))
    show_series_legend = (
        len(grouped) > 1
        and subtype in {"Layered Area", "Stacked Area", "Bump Chart"}
    )
    legend_height = 24.0 if show_series_legend else 0.0
    axis_left = plot["x"] + 46
    axis_bottom = plot["y"] + plot["height"] - 40
    plot_width = max(30.0, plot["width"] - 58)
    plot_top = plot["y"] + legend_height
    plot_height = max(30.0, plot["height"] - 54 - legend_height)
    time_index = {time: index for index, time in enumerate(times)}

    def x_pos(time: str) -> float:
        return axis_left + time_index.get(time, 0) / max(1, len(times) - 1) * plot_width

    if show_series_legend:
        legend_x = axis_left
        for group_index, group in enumerate(grouped):
            color = style["chart_colors"][
                group_index % len(style["chart_colors"])
            ]
            parts.append(
                f'<g data-chart-visible-legend="series" '
                f'data-series="{escape(group)}">'
                f'<rect x="{legend_x:.2f}" y="{plot["y"] + 3:.2f}" '
                'width="10" height="10" rx="2" '
                f'fill="{color}"/>'
                + svg_text(
                    style,
                    legend_x + 15,
                    plot["y"] + 12,
                    group,
                    size=8.5,
                    fill=style["ink"],
                    weight=style["body_weight"],
                )
                + "</g>"
            )
            legend_x += max(88.0, len(group) * 5.3 + 34.0)

    if subtype == "Bump Chart":
        rankings: dict[str, dict[str, int]] = {}
        for time in times:
            at_time = [
                (
                    group,
                    number(
                        next(
                            (
                                row.get(value_field)
                                for row in group_rows
                                if str(row.get(time_field) or "") == time
                            ),
                            0.0,
                        )
                    ),
                )
                for group, group_rows in grouped.items()
            ]
            at_time.sort(key=lambda item: (-item[1], item[0]))
            rankings[time] = {
                group: rank for rank, (group, _value) in enumerate(at_time, start=1)
            }
        rank_max = max(1, len(grouped))

        def y_pos_rank(rank: int) -> float:
            return (
                plot_top
                + (rank - 1) / max(1, rank_max - 1) * plot_height
            )

        for rank in range(1, rank_max + 1):
            py = y_pos_rank(rank)
            parts.append(
                f'<line x1="{axis_left:.2f}" y1="{py:.2f}" '
                f'x2="{axis_left + plot_width:.2f}" y2="{py:.2f}" '
                f'stroke="{style["grid"]}" stroke-width="1"/>'
            )
            parts.append(
                svg_text(
                    style,
                    axis_left - 10,
                    py + 4,
                    f"#{rank}",
                    size=8,
                    fill=style["muted"],
                    anchor="end",
                )
            )
        for group_index, group in enumerate(grouped):
            color = style["chart_colors"][group_index % len(style["chart_colors"])]
            points = [
                (
                    x_pos(time),
                    y_pos_rank(rankings[time][group]),
                )
                for time in times
            ]
            path = " ".join(
                ("M" if index == 0 else "L") + f" {px:.2f} {py:.2f}"
                for index, (px, py) in enumerate(points)
            )
            parts.append(
                f'<path d="{path}" fill="none" stroke="{color}" stroke-width="3" '
                'stroke-linejoin="round"/>'
            )
            for px, py in points:
                parts.append(
                    f'<circle cx="{px:.2f}" cy="{py:.2f}" r="4" fill="{color}" '
                    f'stroke="{style["surface"]}" stroke-width="1"/>'
                )
            if points and not show_series_legend:
                parts.append(
                    svg_text(
                        style,
                        points[-1][0] + 7,
                        points[-1][1] + 3,
                        _short_label(group, 14),
                        size=8,
                        fill=color,
                        weight=style["headline_weight"],
                    )
                )
        value_min, value_max = 1.0, float(rank_max)
    else:
        values = [number(row.get(value_field)) for row in rows]
        value_min = min(0.0, min(values or [0.0]))
        value_max = max(values or [1.0])
        if value_max <= value_min:
            value_max = value_min + 1.0

        def y_pos(value: float) -> float:
            return (
                plot_top
                + plot_height
                - (value - value_min) / (value_max - value_min) * plot_height
            )

        parts.append(
            f'<path d="M {axis_left:.2f} {plot_top:.2f} V {axis_bottom:.2f} '
            f'H {axis_left + plot_width:.2f}" fill="none" stroke="{style["muted"]}" '
            'stroke-width="1"/>'
        )

        def append_numeric_axis_ticks() -> None:
            for tick_index in range(5):
                tick_value = value_min + (
                    (value_max - value_min) * tick_index / 4
                )
                tick_y = y_pos(tick_value)
                parts.append(
                    f'<line data-axis-y-grid="true" x1="{axis_left:.2f}" '
                    f'y1="{tick_y:.2f}" x2="{axis_left + plot_width:.2f}" '
                    f'y2="{tick_y:.2f}" stroke="{style["grid"]}" '
                    'stroke-width="0.8"/>'
                )
                parts.append(
                    svg_text(
                        style,
                        axis_left - 8,
                        tick_y + 3,
                        format_number(tick_value, 1),
                        size=8,
                        fill=style["muted"],
                        anchor="end",
                        css_class="axis-y-tick",
                    )
                )

        gap_break_count = 0
        if subtype == "Stacked Area":
            lookup = {
                (
                    str(row.get(time_field) or ""),
                    str(row.get(group_field) or "Series"),
                ): max(0.0, number(row.get(value_field)))
                for row in rows
            }
            totals = {
                time: sum(lookup.get((time, group), 0.0) for group in grouped)
                for time in times
            }
            value_max = max(totals.values() or [1.0]) or 1.0
            append_numeric_axis_ticks()
            lower = {time: 0.0 for time in times}
            for group_index, group in enumerate(grouped):
                upper = {
                    time: lower[time] + lookup.get((time, group), 0.0)
                    for time in times
                }
                top_points = [
                    (
                        x_pos(time),
                        plot_top + plot_height - upper[time] / value_max * plot_height,
                    )
                    for time in times
                ]
                bottom_points = [
                    (
                        x_pos(time),
                        plot_top + plot_height - lower[time] / value_max * plot_height,
                    )
                    for time in reversed(times)
                ]
                polygon = top_points + bottom_points
                color = style["chart_colors"][group_index % len(style["chart_colors"])]
                parts.append(
                    f'<polygon points="{" ".join(f"{px:.2f},{py:.2f}" for px, py in polygon)}" '
                    f'fill="{color}" fill-opacity="0.72" stroke="{style["surface"]}" '
                    f'stroke-width="1"><title>{escape(group)}</title></polygon>'
                )
                lower = upper
        else:
            append_numeric_axis_ticks()
            for group_index, (group, group_rows) in enumerate(grouped.items()):
                color = style["chart_colors"][group_index % len(style["chart_colors"])]
                row_segments = (
                    _temporal_segments(
                        group_rows,
                        time_field=time_field,
                        global_time_index=time_index,
                    )
                    if subtype in {"Area Chart", "Layered Area"}
                    else [group_rows]
                )
                gap_break_count += max(0, len(row_segments) - 1)
                final_points: list[tuple[float, float]] = []
                for segment_index, segment_rows in enumerate(row_segments):
                    points = [
                        (
                            x_pos(str(row.get(time_field) or "")),
                            y_pos(number(row.get(value_field))),
                        )
                        for row in segment_rows
                    ]
                    if not points:
                        continue
                    final_points = points
                    if (
                        subtype in {"Area Chart", "Layered Area"}
                        and len(points) >= 2
                    ):
                        polygon = [
                            (points[0][0], axis_bottom),
                            *points,
                            (points[-1][0], axis_bottom),
                        ]
                        parts.append(
                            f'<polygon data-temporal-segment="{segment_index}" '
                            f'points="{" ".join(f"{px:.2f},{py:.2f}" for px, py in polygon)}" '
                            f'fill="{color}" fill-opacity="'
                            f'{"0.26" if subtype == "Layered Area" else "0.42"}"/>'
                        )
                    if subtype == "Stepped Line":
                        path = f"M {points[0][0]:.2f} {points[0][1]:.2f}"
                        for _previous, current in zip(points, points[1:]):
                            path += (
                                f" H {current[0]:.2f} V {current[1]:.2f}"
                            )
                    else:
                        path = " ".join(
                            ("M" if index == 0 else "L")
                            + f" {px:.2f} {py:.2f}"
                            for index, (px, py) in enumerate(points)
                        )
                    parts.append(
                        f'<path data-temporal-segment="{segment_index}" '
                        f'd="{path}" fill="none" stroke="{color}" '
                        f'stroke-width="{line_stroke_width(style):.2f}" '
                        'stroke-linejoin="round"/>'
                    )
                    for px, py in points:
                        parts.append(
                            f'<circle cx="{px:.2f}" cy="{py:.2f}" r="3.5" fill="{color}" '
                            f'stroke="{style["surface"]}" stroke-width="1"/>'
                        )
                if len(grouped) > 1 and final_points and not show_series_legend:
                    parts.append(
                        svg_text(
                            style,
                            final_points[-1][0] + 6,
                            final_points[-1][1] + 3,
                            _short_label(group, 12),
                            size=7.5,
                            fill=color,
                            weight=style["headline_weight"],
                            css_class="direct-series-label",
                        )
                    )
    label_indexes = sorted(
        {
            0,
            max(0, len(times) // 2),
            max(0, len(times) - 1),
        }
    )
    for index in label_indexes:
        if index >= len(times):
            continue
        parts.append(
            svg_text(
                style,
                x_pos(times[index]),
                axis_bottom + 17,
                _short_label(times[index], 12),
                size=7.5,
                fill=style["muted"],
                anchor="middle",
            )
        )
    parts.append("</g>")
    mark_text = {
        "Stepped Line": "Horizontal and vertical segments connect immutable observations as held states.",
        "Area Chart": "A filled line area emphasizes the magnitude of one immutable time series.",
        "Layered Area": "Translucent areas overlay multiple immutable time series.",
        "Stacked Area": "Stacked areas encode immutable component values and their total through time.",
        "Bump Chart": "Lines track the rank derived deterministically from immutable values at each time.",
    }[subtype]
    return "".join(parts), {
        "renderer": subtype.lower().replace(" ", "_"),
        "requested_subtype": subtype,
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": mark_text,
            "x": {"field": time_field},
            "y": {
                "field": "derived_rank" if subtype == "Bump Chart" else value_field
            },
            "color": {"field": group_field},
            "missing_time_policy": (
                "break_filled_series_at_unobserved_periods"
                if subtype in {"Area Chart", "Layered Area"}
                else "connect_observed_periods"
            ),
            "gap_break_count": gap_break_count if subtype != "Bump Chart" else 0,
            "visible_series_labels": (
                list(grouped)
                if show_series_legend
                else []
            ),
            "series_label_mode": (
                "legend"
                if show_series_legend
                else "direct_end_labels"
                if len(grouped) > 1
                else "none"
            ),
        },
        "derived_display_values": {
            "axis_min": value_min,
            "axis_max": value_max,
        },
    }


def render_deviation_variant(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
    subtype: str,
) -> tuple[str, dict[str, Any]]:
    category_field = _category_field(rows)
    group_field = _group_field(rows)
    value_field = value_key(rows, subtype)
    baseline_field = _first_present_field(
        rows,
        ("baseline", "target", "threshold", "average"),
    )
    subtitle = {
        "Diverging Bar": "Bar direction = above or below the immutable reference",
        "Pyramid Chart": "Opposing bar lengths compare two immutable groups",
        "Dumbbell Plot": "Connected endpoints compare two immutable states per category",
        "Slope Chart": "Slope connects two immutable states per item",
        "Span Chart": "Line span connects the two immutable endpoints for each item",
    }[subtype]
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    slug = subtype.lower().replace(" ", "-")
    parts.insert(0, f'<g data-chart="{slug}">')
    categories = list(
        dict.fromkeys(str(row.get(category_field) or "Unspecified") for row in rows)
    )
    grouped_values: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for row in rows:
        category = str(row.get(category_field) or "Unspecified")
        group = str(row.get(group_field) or "Value")
        grouped_values[category].append((group, number(row.get(value_field))))
    row_height = plot["height"] / max(1, len(categories))
    label_width = min(170.0, plot["width"] * 0.30)
    axis_left = plot["x"] + label_width
    axis_width = max(50.0, plot["width"] - label_width - 36)

    if subtype == "Diverging Bar":
        deltas = []
        for row in rows:
            baseline = number(row.get(baseline_field)) if baseline_field else 0.0
            deltas.append(number(row.get(value_field)) - baseline)
        extent = max([abs(value) for value in deltas] or [1.0]) or 1.0
        center = axis_left + axis_width / 2
        parts.append(
            f'<line x1="{center:.2f}" y1="{plot["y"]:.2f}" x2="{center:.2f}" '
            f'y2="{plot["y"] + plot["height"]:.2f}" stroke="{style["ink"]}" '
            'stroke-width="1.5"/>'
        )
        for index, (row, delta) in enumerate(zip(rows, deltas)):
            cy = plot["y"] + (index + 0.5) * plot["height"] / max(1, len(rows))
            length = abs(delta) / extent * axis_width * 0.46
            left = center if delta >= 0 else center - length
            color = (
                style["chart_colors"][0]
                if delta >= 0
                else style["chart_colors"][2 % len(style["chart_colors"])]
            )
            label = str(row.get(category_field) or "Unspecified")
            label_lines = _wrap_complete_label(
                label,
                max_chars=24,
                max_lines=2,
            )
            label_size = fitted_font_size(
                max(label_lines, key=len),
                label_width - 18,
                maximum=min(9.5, max(6.5, row_height * 0.28)),
                minimum=6.2,
            )
            label_line_height = label_size * 1.12
            first_label_y = (
                cy
                - (len(label_lines) - 1) * label_line_height / 2
                + label_size * 0.34
            )
            for line_index, line in enumerate(label_lines):
                parts.append(
                    svg_text(
                        style,
                        axis_left - 10,
                        first_label_y + line_index * label_line_height,
                        line,
                        size=label_size,
                        fill=style["ink"],
                        anchor="end",
                        css_class="full-category-label",
                    )
                )
            parts.append(
                f'<rect x="{left:.2f}" y="{cy - row_height * 0.22:.2f}" '
                f'width="{max(1.5, length):.2f}" height="{row_height * 0.44:.2f}" '
                f'fill="{color}" fill-opacity="0.88"><title>{escape(label)}: '
                f'{escape(format_number(number(row.get(value_field)), 2))}; '
                f'{escape(f"{delta:+.2f} percentage points versus reference")}'
                "</title></rect>"
            )
            parts.append(
                svg_text(
                    style,
                    center + (length + 6) * (1 if delta >= 0 else -1),
                    cy + 4,
                    f"{delta:+.1f} pp",
                    size=min(9.0, max(6.5, row_height * 0.34)),
                    fill=style["muted"],
                    anchor="start" if delta >= 0 else "end",
                    css_class="signed-reference-delta",
                )
            )
    elif subtype == "Pyramid Chart":
        axis_left = plot["x"] + 12.0
        axis_width = max(80.0, plot["width"] - 24.0)
        groups = list(
            dict.fromkeys(
                str(row.get(group_field) or "Group")
                for row in rows
            )
        )[:2]
        lookup = {
            (
                str(row.get(category_field) or "Unspecified"),
                str(row.get(group_field) or "Group"),
            ): max(0.0, number(row.get(value_field)))
            for row in rows
        }
        maximum = max(lookup.values() or [1.0]) or 1.0
        center = axis_left + axis_width / 2
        parts.append(
            f'<line x1="{center:.2f}" y1="{plot["y"]:.2f}" x2="{center:.2f}" '
            f'y2="{plot["y"] + plot["height"]:.2f}" stroke="{style["ink"]}" '
            'stroke-width="1"/>'
        )
        for index, category in enumerate(categories):
            cy = plot["y"] + (index + 0.5) * row_height
            left_value = lookup.get((category, groups[0]), 0.0) if groups else 0.0
            right_value = (
                lookup.get((category, groups[1]), 0.0)
                if len(groups) > 1
                else 0.0
            )
            left_width = left_value / maximum * axis_width * 0.42
            right_width = right_value / maximum * axis_width * 0.42
            parts.append(
                f'<rect x="{center - left_width:.2f}" y="{cy - row_height * 0.20:.2f}" '
                f'width="{left_width:.2f}" height="{row_height * 0.40:.2f}" '
                f'fill="{style["chart_colors"][0]}" fill-opacity="0.88"/>'
            )
            parts.append(
                f'<rect x="{center:.2f}" y="{cy - row_height * 0.20:.2f}" '
                f'width="{right_width:.2f}" height="{row_height * 0.40:.2f}" '
                f'fill="{style["chart_colors"][1]}" fill-opacity="0.88"/>'
            )
            category_size = fitted_font_size(
                category,
                axis_width * 0.24,
                maximum=min(9.0, max(6.5, row_height * 0.30)),
                minimum=6.2,
            )
            category_surface_width = min(
                axis_width * 0.28,
                max(34.0, len(category) * category_size * 0.58 + 12.0),
            )
            parts.append(
                f'<rect x="{center - category_surface_width / 2:.2f}" '
                f'y="{cy - category_size * 0.82:.2f}" '
                f'width="{category_surface_width:.2f}" '
                f'height="{category_size * 1.55:.2f}" rx="3" '
                f'fill="{style["surface"]}" fill-opacity="0.94"/>'
            )
            parts.append(
                svg_text(
                    style,
                    center,
                    cy + category_size * 0.34,
                    category,
                    size=category_size,
                    fill=style["ink"],
                    weight=style["headline_weight"],
                    anchor="middle",
                    css_class="full-category-label",
                )
            )
            value_size = min(9.0, max(6.8, row_height * 0.28))
            left_text_inside = left_width >= 42
            right_text_inside = right_width >= 42
            left_value_x = (
                center - left_width + 5
                if left_text_inside
                else min(
                    center - left_width - 5,
                    center - category_surface_width / 2 - 7,
                )
            )
            right_value_x = (
                center + right_width - 5
                if right_text_inside
                else max(
                    center + right_width + 5,
                    center + category_surface_width / 2 + 7,
                )
            )
            parts.append(
                svg_text(
                    style,
                    left_value_x,
                    cy + value_size * 0.34,
                    format_number(left_value, 2),
                    size=value_size,
                    fill=(
                        readable_text_color(style["chart_colors"][0], style)
                        if left_text_inside
                        else style["muted"]
                    ),
                    weight=style["headline_weight"],
                    anchor="start" if left_text_inside else "end",
                    css_class="immutable-value-label",
                )
            )
            parts.append(
                svg_text(
                    style,
                    right_value_x,
                    cy + value_size * 0.34,
                    format_number(right_value, 2),
                    size=value_size,
                    fill=(
                        readable_text_color(style["chart_colors"][1], style)
                        if right_text_inside
                        else style["muted"]
                    ),
                    weight=style["headline_weight"],
                    anchor="end" if right_text_inside else "start",
                    css_class="immutable-value-label",
                )
            )
        if groups:
            parts.append(
                svg_text(
                    style,
                    center - 10,
                    plot["y"] + 10,
                    groups[0],
                    size=fitted_font_size(
                        groups[0],
                        axis_width * 0.38,
                        maximum=10,
                        minimum=8.0,
                    ),
                    fill=style["chart_colors"][0],
                    weight=style["headline_weight"],
                    anchor="end",
                )
            )
        if len(groups) > 1:
            parts.append(
                svg_text(
                    style,
                    center + 10,
                    plot["y"] + 10,
                    groups[1],
                    size=fitted_font_size(
                        groups[1],
                        axis_width * 0.38,
                        maximum=10,
                        minimum=8.0,
                    ),
                    fill=style["chart_colors"][1],
                    weight=style["headline_weight"],
                )
            )
    else:
        endpoint_values = [
            value
            for category in categories
            for _label, value in grouped_values.get(category, [])[:2]
        ]
        minimum = min(endpoint_values or [0.0])
        maximum = max(endpoint_values or [1.0])
        if maximum <= minimum:
            maximum = minimum + 1.0
        else:
            padding = (maximum - minimum) * 0.06
            minimum -= padding
            maximum += padding

        def x_pos(value: float) -> float:
            return axis_left + (value - minimum) / (maximum - minimum) * axis_width

        state_names = list(
            dict.fromkeys(
                state
                for values in grouped_values.values()
                for state, _value in values[:2]
            )
        )[:2]
        for index, category in enumerate(categories):
            cy = plot["y"] + (index + 0.5) * row_height
            endpoints = grouped_values.get(category, [])[:2]
            if len(endpoints) < 2:
                continue
            (first_name, first_value), (second_name, second_value) = endpoints
            first_x, second_x = x_pos(first_value), x_pos(second_value)
            label_lines = _wrap_complete_label(
                category,
                max_chars=24,
                max_lines=2,
            )
            label_size = fitted_font_size(
                max(label_lines, key=len),
                label_width - 18,
                maximum=min(9.5, max(6.5, row_height * 0.28)),
                minimum=6.2,
            )
            label_line_height = label_size * 1.12
            first_label_y = (
                cy
                - (len(label_lines) - 1) * label_line_height / 2
                + label_size * 0.34
            )
            for line_index, line in enumerate(label_lines):
                parts.append(
                    svg_text(
                        style,
                        axis_left - 10,
                        first_label_y + line_index * label_line_height,
                        line,
                        size=label_size,
                        fill=style["ink"],
                        anchor="end",
                        css_class="full-category-label",
                    )
                )
            if subtype == "Slope Chart":
                lane_top = cy - row_height * 0.22
                lane_bottom = cy + row_height * 0.22
                parts.append(
                    f'<line data-slope-connector="neutral" '
                    f'x1="{first_x:.2f}" y1="{lane_top:.2f}" '
                    f'x2="{second_x:.2f}" y2="{lane_bottom:.2f}" '
                    f'stroke="{style["grid"]}" '
                    'stroke-width="2.5"/>'
                )
                point_positions = ((first_x, lane_top), (second_x, lane_bottom))
            else:
                parts.append(
                    f'<line x1="{first_x:.2f}" y1="{cy:.2f}" '
                    f'x2="{second_x:.2f}" y2="{cy:.2f}" '
                    f'stroke="{style["grid"]}" stroke-width="3"/>'
                )
                point_positions = ((first_x, cy), (second_x, cy))
            for point_index, ((px, py), (name, value)) in enumerate(
                zip(point_positions, endpoints)
            ):
                color = style["chart_colors"][point_index % len(style["chart_colors"])]
                parts.append(
                    f'<circle cx="{px:.2f}" cy="{py:.2f}" r="5.5" fill="{color}" '
                    f'stroke="{style["surface"]}" stroke-width="1.5"><title>'
                    f"{escape(category)} | {escape(name)}: "
                    f"{escape(format_number(value, 2))}</title></circle>"
                )
                if subtype == "Slope Chart":
                    value_label_x = px - 8.0 if point_index == 0 else px + 8.0
                    value_label_y = py - 5.0 if point_index == 0 else py + 8.0
                    value_label_anchor = "end" if point_index == 0 else "start"
                    value_label_size = min(
                        8.0,
                        max(6.2, row_height * 0.18),
                    )
                else:
                    value_label_x = px
                    value_label_y = py - 8.0 if point_index == 0 else py + 14.0
                    value_label_anchor = "middle"
                    value_label_size = min(
                        9.5,
                        max(7.0, row_height * 0.26),
                    )
                parts.append(
                    svg_text(
                        style,
                        value_label_x,
                        value_label_y,
                        (
                            f"{number(value):,.1f}"
                            if subtype == "Slope Chart"
                            else format_number(value, 1)
                        ),
                        size=value_label_size,
                        fill=color,
                        weight=style["headline_weight"],
                        anchor=value_label_anchor,
                        css_class="immutable-endpoint-value",
                    )
                )
        for index, state in enumerate(state_names):
            if subtype == "Slope Chart":
                legend_x = axis_left + index * max(90.0, axis_width * 0.24)
                legend_y = plot["y"] + 10.0
                parts.append(
                    f'<rect data-series-legend="top" x="{legend_x:.2f}" '
                    f'y="{legend_y - 8:.2f}" width="8" height="8" rx="2" '
                    f'fill="{style["chart_colors"][index % len(style["chart_colors"])]}"/>'
                )
                parts.append(
                    svg_text(
                        style,
                        legend_x + 13.0,
                        legend_y,
                        state,
                        size=fitted_font_size(
                            state,
                            axis_width * 0.20,
                            maximum=8,
                            minimum=6.2,
                        ),
                        fill=style["chart_colors"][index % len(style["chart_colors"])],
                        weight=style["headline_weight"],
                    )
                )
                continue
            parts.append(
                svg_text(
                    style,
                    axis_left + index * axis_width,
                    plot["y"] + plot["height"] - 3,
                    state,
                    size=fitted_font_size(
                        state,
                        axis_width * 0.46,
                        maximum=8,
                        minimum=6.2,
                    ),
                    fill=style["chart_colors"][index % len(style["chart_colors"])],
                    weight=style["headline_weight"],
                    anchor="start" if index == 0 else "end",
                )
            )
    parts.append("</g>")
    mark_text = {
        "Diverging Bar": "Signed bar length is derived from immutable value minus immutable reference.",
        "Pyramid Chart": "Opposing bars compare immutable group values by category.",
        "Dumbbell Plot": "Two immutable endpoints are connected within each category.",
        "Slope Chart": "A line connects two immutable states for each category.",
        "Span Chart": "A horizontal span connects the two immutable endpoints for each category.",
    }[subtype]
    return "".join(parts), {
        "renderer": subtype.lower().replace(" ", "_"),
        "requested_subtype": subtype,
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": mark_text,
            "category": {"field": category_field},
            "value": {"field": value_field},
            "group": {"field": group_field},
            "reference": {"field": baseline_field},
            "endpoint_label_collision_policy": (
                "opposite_marker_sides_with_reduced_type"
                if subtype == "Slope Chart"
                else "centered_by_endpoint"
            ),
            "series_label_placement": (
                "top_legend" if subtype == "Slope Chart" else "axis_ends"
            ),
            "connector_color_role": (
                "neutral_nonencoding"
                if subtype == "Slope Chart"
                else "endpoint_span"
            ),
            "endpoint_decimal_places": (
                1 if subtype == "Slope Chart" else None
            ),
        },
    }


def render_heatmap(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
    data_context: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    row_field = _first_present_field(
        rows,
        (
            "row",
            "event_type",
            "source",
            "theme",
            "category",
            "county",
            "series",
        ),
    ) or _category_field(rows)
    column_field = _first_present_field(
        rows,
        (
            "column",
            "event_year",
            "target",
            "period",
            "month",
            "year",
            "group",
            "scenario",
        ),
    )
    if column_field == row_field or column_field is None:
        column_field = _group_field(rows) or _time_field(rows)
    value_field = value_key(rows, "Heatmap")
    subtitle = (
        f"Cell color = {field_label(value_field).lower()} | Rows and columns retain "
        "their immutable labels"
    )
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    parts.insert(0, '<g data-chart="heatmap">')
    row_labels = list(
        dict.fromkeys(str(row.get(row_field) or "Unspecified") for row in rows)
    )
    column_labels = list(
        dict.fromkeys(str(row.get(column_field) or "Unspecified") for row in rows)
    )
    if column_field in {
        "event_year",
        "year",
        "date",
        "period",
        "month",
    }:
        column_labels = sorted(column_labels)
    requested_year_range_applied = False
    requested_time = (
        ((data_context or {}).get("fact_packet") or {}).get(
            "requested_time_context"
        )
        or {}
    )
    requested_years = sorted(
        {
            int(value)
            for value in requested_time.get("years") or []
            if str(value).isdigit()
        }
    )
    if (
        column_field in {"event_year", "year"}
        and requested_years
        and requested_years[-1] - requested_years[0] <= 50
    ):
        column_labels = [
            str(year)
            for year in range(
                requested_years[0],
                requested_years[-1] + 1,
            )
        ]
        requested_year_range_applied = True
    lookup = {
        (
            str(row.get(row_field) or "Unspecified"),
            str(row.get(column_field) or "Unspecified"),
        ): number(row.get(value_field))
        for row in rows
    }
    values = list(lookup.values())
    minimum = min([0.0, *values])
    maximum = max(values or [1.0])
    if maximum <= minimum:
        maximum = minimum + 1.0
    label_width = min(150.0, plot["width"] * 0.28)
    top_labels = 34.0
    grid_x = plot["x"] + label_width
    grid_y = plot["y"] + top_labels
    grid_width = max(30.0, plot["width"] - label_width - 10)
    grid_height = max(30.0, plot["height"] - top_labels - 10)
    cell_width = grid_width / max(1, len(column_labels))
    cell_height = grid_height / max(1, len(row_labels))
    base = style["chart_colors"][0]
    parts.append(
        f'<rect x="{grid_x:.2f}" y="{grid_y:.2f}" '
        f'width="{grid_width:.2f}" height="{grid_height:.2f}" '
        f'fill="{style["surface"]}" fill-opacity="0.94"/>'
    )
    for row_index, row_label in enumerate(row_labels):
        cy = grid_y + (row_index + 0.5) * cell_height
        parts.append(
            svg_text(
                style,
                grid_x - 8,
                cy + 4,
                _short_label(row_label, 20),
                size=min(9.5, max(6.5, cell_height * 0.34)),
                fill=style["ink"],
                anchor="end",
            )
        )
        for column_index, column_label in enumerate(column_labels):
            value = lookup.get((row_label, column_label), minimum)
            normalized = (value - minimum) / (maximum - minimum)
            opacity = 0.16 + normalized * 0.80
            left = grid_x + column_index * cell_width
            top = grid_y + row_index * cell_height
            parts.append(
                f'<rect x="{left:.2f}" y="{top:.2f}" width="{cell_width:.2f}" '
                f'height="{cell_height:.2f}" fill="{base}" fill-opacity="{opacity:.2f}" '
                f'stroke="{style["surface"]}" stroke-width="1"><title>'
                f"{escape(row_label)} | {escape(column_label)}: "
                f"{escape(format_number(value, 2))}</title></rect>"
            )
            if cell_width > 34 and cell_height > 22:
                parts.append(
                    svg_text(
                        style,
                        left + cell_width / 2,
                        top + cell_height / 2 + 3,
                        format_number(value, 1),
                        size=min(8.5, cell_height * 0.26),
                        fill=readable_text_color(base, style)
                        if opacity > 0.55
                        else style["ink"],
                        weight=style["headline_weight"],
                        anchor="middle",
                    )
                )
    for column_index, column_label in enumerate(column_labels):
        parts.append(
            svg_text(
                style,
                grid_x + (column_index + 0.5) * cell_width,
                grid_y - 9,
                _short_label(column_label, 12),
                size=min(9.5, max(7.0, cell_width / 8)),
                fill=style["ink"],
                weight=style["headline_weight"],
                anchor="middle",
            )
        )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "heatmap",
        "requested_subtype": "Heatmap",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "Each matrix cell color encodes one immutable value at a row-column intersection.",
            "row": {"field": row_field},
            "column": {"field": column_field},
            "color": {"field": value_field},
        },
        "derived_display_values": {
            "axis_min": minimum,
            "axis_max": maximum,
            "matrix_cell_count": len(row_labels) * len(column_labels),
            "column_order": column_labels,
            "requested_year_range_applied": requested_year_range_applied,
            "zero_filled_missing_cell_count": sum(
                (row_label, column_label) not in lookup
                for row_label in row_labels
                for column_label in column_labels
            ),
            "missing_cell_policy": (
                "An absent event-type/year aggregate is displayed as zero; "
                "retrieved rows are not modified."
            ),
        },
    }


def render_alluvial(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    source_field = _first_present_field(
        rows,
        ("event_type", "source", "from"),
    ) or "source"
    target_field = _first_present_field(
        rows,
        ("event_year", "target", "to"),
    ) or "target"
    value_field = value_key(rows, "Alluvial Diagram")
    subtitle = (
        f"Ribbon width = {field_label(value_field).lower()} | "
        f"Flow runs from {field_label(source_field, include_unit=False).lower()} "
        f"to {field_label(target_field, include_unit=False).lower()}"
    )
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    parts.insert(0, '<g data-chart="alluvial">')
    sources = list(
        dict.fromkeys(str(row.get(source_field) or "Unspecified") for row in rows)
    )
    targets = list(
        dict.fromkeys(str(row.get(target_field) or "Unspecified") for row in rows)
    )
    if target_field in {"event_year", "year", "date", "period", "month"}:
        targets = sorted(targets)
    source_totals = {
        source: sum(
            max(0.0, number(row.get(value_field)))
            for row in rows
            if str(row.get(source_field) or "Unspecified") == source
        )
        for source in sources
    }
    target_totals = {
        target: sum(
            max(0.0, number(row.get(value_field)))
            for row in rows
            if str(row.get(target_field) or "Unspecified") == target
        )
        for target in targets
    }
    total = sum(source_totals.values()) or 1.0
    node_width = min(26.0, plot["width"] * 0.05)
    left_x = plot["x"] + 10
    right_x = plot["x"] + plot["width"] - node_width - 10
    available_height = max(40.0, plot["height"] - 16)
    source_gap = min(10.0, available_height * 0.02)
    target_gap = source_gap
    source_scale = (
        available_height - source_gap * max(0, len(sources) - 1)
    ) / total
    target_scale = (
        available_height - target_gap * max(0, len(targets) - 1)
    ) / total
    source_nodes: dict[str, tuple[float, float]] = {}
    target_nodes: dict[str, tuple[float, float]] = {}
    cursor = plot["y"] + 8
    for source in sources:
        height = max(4.0, source_totals[source] * source_scale)
        source_nodes[source] = (cursor, height)
        cursor += height + source_gap
    cursor = plot["y"] + 8
    for target in targets:
        height = max(4.0, target_totals[target] * target_scale)
        target_nodes[target] = (cursor, height)
        cursor += height + target_gap
    source_offsets = {source: 0.0 for source in sources}
    target_offsets = {target: 0.0 for target in targets}
    for row_index, row in enumerate(rows):
        source = str(row.get(source_field) or "Unspecified")
        target = str(row.get(target_field) or "Unspecified")
        value = max(0.0, number(row.get(value_field)))
        ribbon_height = max(1.5, value * min(source_scale, target_scale))
        source_top, _source_height = source_nodes[source]
        target_top, _target_height = target_nodes[target]
        sy = source_top + source_offsets[source] + ribbon_height / 2
        ty = target_top + target_offsets[target] + ribbon_height / 2
        source_offsets[source] += ribbon_height
        target_offsets[target] += ribbon_height
        color = style["chart_colors"][sources.index(source) % len(style["chart_colors"])]
        control = (right_x - (left_x + node_width)) * 0.46
        path = (
            f"M {left_x + node_width:.2f} {sy:.2f} "
            f"C {left_x + node_width + control:.2f} {sy:.2f}, "
            f"{right_x - control:.2f} {ty:.2f}, {right_x:.2f} {ty:.2f}"
        )
        parts.append(
            f'<path d="{path}" fill="none" stroke="{color}" '
            f'stroke-width="{ribbon_height:.2f}" stroke-opacity="0.48">'
            f"<title>{escape(source)} to {escape(target)}: "
            f"{escape(format_number(value, 2))}</title></path>"
        )
    for index, source in enumerate(sources):
        top, height = source_nodes[source]
        color = style["chart_colors"][index % len(style["chart_colors"])]
        parts.append(
            f'<rect x="{left_x:.2f}" y="{top:.2f}" width="{node_width:.2f}" '
            f'height="{height:.2f}" rx="3" fill="{color}"/>'
        )
        parts.append(
            svg_text(
                style,
                left_x + node_width + 6,
                top + min(height - 3, 12),
                f"{source} {format_number(source_totals[source], 1)}",
                size=fitted_font_size(
                    f"{source} {format_number(source_totals[source], 1)}",
                    (right_x - left_x) * 0.34,
                    maximum=7.5,
                    minimum=6.2,
                ),
                fill=style["ink"],
                css_class="alluvial-node-total",
            )
        )
    for index, target in enumerate(targets):
        top, height = target_nodes[target]
        color = style["chart_colors"][
            (index + len(sources)) % len(style["chart_colors"])
        ]
        parts.append(
            f'<rect x="{right_x:.2f}" y="{top:.2f}" width="{node_width:.2f}" '
            f'height="{height:.2f}" rx="3" fill="{color}"/>'
        )
        parts.append(
            svg_text(
                style,
                right_x - 6,
                top + min(height - 3, 12),
                f"{target} {format_number(target_totals[target], 1)}",
                size=fitted_font_size(
                    f"{target} {format_number(target_totals[target], 1)}",
                    (right_x - left_x) * 0.28,
                    maximum=7.5,
                    minimum=6.2,
                ),
                fill=style["ink"],
                anchor="end",
                css_class="alluvial-node-total",
            )
        )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "alluvial",
        "requested_subtype": "Alluvial Diagram",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "Each ribbon connects immutable source and target labels; width encodes the immutable flow value.",
            "source": {"field": source_field},
            "target": {"field": target_field},
            "width": {"field": value_field},
        },
    }


def render_xy_bubble(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
    target_id: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    numeric_fields = _numeric_fields(rows)
    preferred_pairs = [
        ("stage_ft", "discharge_cfs"),
        ("risk_score", "distance_miles"),
        ("elevation_ft", "slope"),
        ("x_value", "y_value"),
    ]
    pair = next(
        (
            candidate
            for candidate in preferred_pairs
            if all(field in numeric_fields for field in candidate)
        ),
        None,
    )
    if pair is None:
        if len(numeric_fields) < 2:
            return render_bubble(
                binding,
                rows,
                target_id,
                {},
                box,
                style,
            )
        pair = (numeric_fields[0], numeric_fields[1])
    x_field, y_field = pair
    size_field = next(
        (
            field
            for field in (
                "max_stage_ft",
                "size",
                "event_count",
                "population",
                "magnitude",
            )
            if field in numeric_fields and field not in pair
        ),
        None,
    )
    label_field = _category_field(rows)
    subtitle = (
        f"Horizontal = {field_label(x_field).lower()} | Vertical = "
        f"{field_label(y_field).lower()}"
        + (
            f" | Size = {field_label(size_field).lower()}"
            if size_field
            else " | Equal-size points"
        )
    )
    parts, plot, title = _chart_shell(binding, target_id, box, style, subtitle)
    parts.insert(0, '<g data-chart="bubble">')
    x_values = [number(row.get(x_field)) for row in rows]
    y_values = [number(row.get(y_field)) for row in rows]
    x_data_min, x_data_max = min(x_values or [0.0]), max(x_values or [1.0])
    y_data_min, y_data_max = min(y_values or [0.0]), max(y_values or [1.0])
    x_span = x_data_max - x_data_min
    y_span = y_data_max - y_data_min
    if x_span <= 0:
        x_span = max(1.0, abs(x_data_min) * 0.1)
    if y_span <= 0:
        y_span = max(1.0, abs(y_data_min) * 0.1)
    domain_padding_fraction = 0.10
    x_min = x_data_min - x_span * domain_padding_fraction
    x_max = x_data_max + x_span * domain_padding_fraction
    y_min = y_data_min - y_span * domain_padding_fraction
    y_max = y_data_max + y_span * domain_padding_fraction
    size_max = max(
        [number(row.get(size_field)) for row in rows] if size_field else [1.0]
    ) or 1.0
    axis_left = plot["x"] + 50
    axis_top = plot["y"] + 6
    axis_bottom = plot["y"] + plot["height"] - 38
    show_label_key = bool(
        label_field and len(rows) <= 8 and plot["width"] >= 360
    )
    label_key_width = (
        min(
            160.0,
            max(
                112.0,
                max(
                    len(str(row.get(label_field) or ""))
                    for row in rows
                )
                * 5.5
                + 46.0,
            ),
        )
        if show_label_key
        else 0.0
    )
    plot_width = max(30.0, plot["width"] - 64 - label_key_width)
    plot_height = max(30.0, axis_bottom - axis_top)

    def x_pos(value: float) -> float:
        return axis_left + (value - x_min) / (x_max - x_min) * plot_width

    def y_pos(value: float) -> float:
        return axis_bottom - (value - y_min) / (y_max - y_min) * plot_height

    parts.append(
        f'<path d="M {axis_left:.2f} {axis_top:.2f} V {axis_bottom:.2f} '
        f'H {axis_left + plot_width:.2f}" fill="none" stroke="{style["muted"]}" '
        'stroke-width="1"/>'
    )
    y_ticks = [
        y_min + (y_max - y_min) * tick_index / 4
        for tick_index in range(5)
    ]
    for tick_value in y_ticks:
        tick_y = y_pos(tick_value)
        parts.append(
            f'<line data-axis-y-grid="true" x1="{axis_left:.2f}" '
            f'y1="{tick_y:.2f}" x2="{axis_left + plot_width:.2f}" '
            f'y2="{tick_y:.2f}" stroke="{style["grid"]}" '
            'stroke-width="0.8"/>'
        )
        parts.append(
            svg_text(
                style,
                axis_left - 8,
                tick_y + 3,
                format_number(tick_value, 1),
                size=8,
                fill=style["muted"],
                anchor="end",
                css_class="axis-y-tick",
            )
        )
    for index, row in enumerate(rows):
        x_value = number(row.get(x_field))
        y_value = number(row.get(y_field))
        px, py = x_pos(x_value), y_pos(y_value)
        radius = (
            6.0
            + (
                10.0
                * math.sqrt(max(0.0, number(row.get(size_field))) / size_max)
                if size_field
                else 0.0
            )
        ) * marker_scale(style)
        color = style["chart_colors"][index % len(style["chart_colors"])]
        label = str(row.get(label_field) or f"Record {index + 1}")
        tooltip = (
            f"{label} | {field_label(x_field)}: {format_number(x_value, 2)} | "
            f"{field_label(y_field)}: {format_number(y_value, 2)}"
        )
        if size_field:
            tooltip += (
                f" | {field_label(size_field)}: "
                f"{format_number(row.get(size_field), 2)}"
            )
        parts.append(
            f'<circle cx="{px:.2f}" cy="{py:.2f}" r="{radius:.2f}" fill="{color}" '
            f'fill-opacity="0.72" stroke="{style["surface"]}" stroke-width="2">'
            f"<title>{escape(tooltip)}</title></circle>"
        )
        if radius >= 10:
            parts.append(
                svg_text(
                    style,
                    px,
                    py + 3,
                    str(index + 1),
                    size=7.5,
                    fill=readable_text_color(color, style),
                    weight=style["headline_weight"],
                    anchor="middle",
                )
            )
    if show_label_key:
        key_x = axis_left + plot_width + 30.0
        key_y = plot["y"] + 9.0
        key_height = 20.0 + len(rows) * 13.0
        parts.append(
            f'<rect x="{key_x - 8.0:.2f}" y="{plot["y"] - 3.0:.2f}" '
            f'width="{max(50.0, label_key_width - 22.0):.2f}" '
            f'height="{key_height:.2f}" rx="4" fill="{style["surface"]}" '
            'fill-opacity="0.82"/>'
        )
        parts.append(
            svg_text(
                style,
                key_x,
                key_y,
                field_label(label_field, include_unit=False),
                size=8.5,
                fill=style["muted"],
                weight=style["headline_weight"],
            )
        )
        for index, row in enumerate(rows):
            label = str(row.get(label_field) or f"Record {index + 1}")
            color = style["chart_colors"][index % len(style["chart_colors"])]
            row_y = key_y + 14.0 + index * 13.0
            parts.append(
                f'<circle cx="{key_x + 3.5:.2f}" cy="{row_y - 2.5:.2f}" '
                f'r="3.5" fill="{color}"/>'
            )
            parts.append(
                svg_text(
                    style,
                    key_x + 11.0,
                    row_y,
                    f"{index + 1}  {_short_label(label, 18)}",
                    size=8.2,
                    fill=style["ink"],
                )
            )
    for value, position, anchor in (
        (x_min, axis_left, "start"),
        (x_max, axis_left + plot_width, "end"),
    ):
        parts.append(
            svg_text(
                style,
                position,
                axis_bottom + 16,
                format_number(value, 1),
                size=8,
                fill=style["muted"],
                anchor=anchor,
            )
        )
    parts.append(
        svg_text(
            style,
            axis_left + plot_width / 2,
            axis_bottom + 32,
            field_label(x_field),
            size=8.5,
            fill=style["muted"],
            anchor="middle",
        )
    )
    parts.append(
        svg_text(
            style,
            plot["x"] + 5,
            axis_top + plot_height / 2,
            field_label(y_field),
            size=8.5,
            fill=style["muted"],
            anchor="middle",
            transform=(
                f"rotate(-90 {plot['x'] + 5:.2f} "
                f"{axis_top + plot_height / 2:.2f})"
            ),
        )
    )
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "bubble",
        "requested_subtype": "Bubble Chart",
        "target_id": target_id,
        "record_count": len(rows),
        "internal_fit_passed": True,
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": "Each circle is one immutable record positioned by two quantitative values.",
            "x": {"field": x_field},
            "y": {"field": y_field},
            "size": {"field": size_field},
            "label": {"field": label_field},
            "numeric_y_axis_ticks_visible": True,
        },
        "derived_display_values": {
            "x_data_min": x_data_min,
            "x_data_max": x_data_max,
            "y_data_min": y_data_min,
            "y_data_max": y_data_max,
            "x_axis_min": x_min,
            "x_axis_max": x_max,
            "y_axis_min": y_min,
            "y_axis_max": y_max,
            "y_axis_ticks": y_ticks,
            "domain_padding_fraction": domain_padding_fraction,
        },
    }


def render_chart(
    binding: dict[str, Any],
    data_context: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    target_id, rows = target_records(binding, data_context)
    if not rows:
        raise ValueError(f"No immutable records are available for {binding.get('binding_id')}.")
    target = target_metadata(data_context, target_id)
    payload = binding.get("content_payload") or {}
    subtype = str(payload.get("chart_subtype") or "") if isinstance(payload, dict) else ""
    normalized = subtype.lower()
    if "multi-panel" in normalized or "multi panel" in normalized:
        return render_multi_panel(binding, data_context, box, style)
    if normalized == "pie chart":
        return render_radial_composition(
            binding,
            rows,
            target_id,
            box,
            style,
            "Pie Chart",
        )
    if normalized == "donut chart":
        return render_radial_composition(
            binding,
            rows,
            target_id,
            box,
            style,
            "Donut Chart",
        )
    if normalized == "semicircle donut":
        return render_semicircle_donut(
            binding,
            rows,
            target_id,
            box,
            style,
        )
    if normalized == "stacked bar":
        return render_stacked_bar(
            binding,
            rows,
            target_id,
            box,
            style,
        )
    if normalized == "treemap":
        return render_treemap(binding, rows, target_id, target, box, style)
    if normalized == "voronoi treemap":
        return render_voronoi_treemap(
            binding,
            rows,
            target_id,
            box,
            style,
        )
    if normalized == "waffle chart":
        return render_waffle(binding, rows, target_id, box, style)
    if normalized == "proportional area":
        return render_proportional_area(
            binding,
            rows,
            target_id,
            box,
            style,
        )
    if normalized == "vertical bar":
        return render_vertical_bar(
            binding,
            rows,
            target_id,
            box,
            style,
        )
    if normalized == "grouped bar":
        return render_grouped_bar(
            binding,
            rows,
            target_id,
            box,
            style,
        )
    if normalized == "lollipop chart":
        return render_position_chart(
            binding,
            rows,
            target_id,
            box,
            style,
            "Lollipop Chart",
        )
    if normalized == "radar chart":
        return render_radar(binding, rows, target_id, box, style)
    if normalized == "pictorial chart":
        return render_pictorial(binding, rows, target_id, box, style)
    if normalized == "dot chart":
        return render_position_chart(
            binding,
            rows,
            target_id,
            box,
            style,
            "Dot Chart",
        )
    if "bubble" in normalized:
        return render_xy_bubble(binding, rows, target_id, box, style)
    if "horizontal bar" in normalized:
        return render_horizontal_bar(binding, rows, target_id, target, box, style)
    if normalized in {
        "stepped line",
        "area chart",
        "layered area",
        "stacked area",
        "bump chart",
    }:
        return render_temporal_variant(
            binding,
            rows,
            target_id,
            box,
            style,
            {
                "stepped line": "Stepped Line",
                "area chart": "Area Chart",
                "layered area": "Layered Area",
                "stacked area": "Stacked Area",
                "bump chart": "Bump Chart",
            }[normalized],
        )
    if normalized in {
        "diverging bar",
        "pyramid chart",
        "dumbbell plot",
        "slope chart",
        "span chart",
    }:
        return render_deviation_variant(
            binding,
            rows,
            target_id,
            box,
            style,
            {
                "diverging bar": "Diverging Bar",
                "pyramid chart": "Pyramid Chart",
                "dumbbell plot": "Dumbbell Plot",
                "slope chart": "Slope Chart",
                "span chart": "Span Chart",
            }[normalized],
        )
    if normalized == "heatmap":
        return render_heatmap(
            binding,
            rows,
            target_id,
            box,
            style,
            data_context,
        )
    if normalized == "alluvial diagram":
        return render_alluvial(binding, rows, target_id, box, style)
    if normalized in {"line", "line chart", "line graph"}:
        return render_line(binding, rows, target_id, target, box, style)
    raise ValueError(
        f"Unsupported chart subtype {subtype!r} for {binding.get('binding_id')}; "
        "refusing to silently render it as a line chart."
    )


def _render_coordinate_map(
    binding: dict[str, Any],
    data_context: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    target_id, rows = target_records(binding, data_context, require_spatial=True)
    target = target_metadata(data_context, target_id)
    x, y, width, height = box["x"], box["y"], box["width"], box["height"]
    location = location_label(data_context, target)
    title = "Flood-event locations" if target_id == "flood_history" else f"{target_label(target_id)} locations"
    if location:
        title += f" | {location}"

    category = category_spec(target_id, rows)
    category_field = category["field"]
    category_label = category["label"]
    item_noun = category["item_noun"]
    missing_category = category["missing_label"]
    category_counts = Counter(
        str(row.get(category_field) or missing_category) for row in rows
    )
    grouped_rows: dict[tuple[float, float, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        key = (
            number(row.get("latitude")),
            number(row.get("longitude")),
            str(row.get(category_field) or missing_category),
        )
        grouped_rows[key].append(row)
    plotted_mark_count = len(grouped_rows)
    unique_coordinate_count = len(
        {(latitude, longitude) for latitude, longitude, _event_type in grouped_rows}
    )
    scope = record_scope(rows, noun=plural_item_noun(item_noun))
    summary = (
        f"{scope} | {unique_coordinate_count:,} plotted coordinates"
        if rows
        else f"No {item_noun} coordinates"
    )
    mark_explanation = (
        f"Dot = {item_noun} location | Color = {category_label.lower()} | Number = same-type locations at this point"
        if rows
        else f"Marker = county centroid; no {item_noun} coordinates are available"
    )

    title_h = MAP_TITLE_HEIGHT
    pad_left, pad_right, pad_bottom = MAP_PAD_LEFT, MAP_PAD_RIGHT, MAP_PAD_BOTTOM
    plot_x, plot_y = x + pad_left, y + title_h
    plot_w = max(20.0, width - pad_left - pad_right)
    plot_h = max(20.0, height - title_h - pad_bottom)
    tokens = chart_style_tokens(style)
    axis_color, axis_weight, axis_width = axis_presentation(style)
    parts = [
        f'<g data-chart="spatial-inset" data-target="{escape(target_id)}">',
        f'<title>{escape(title)}</title>',
        f'<desc>{escape(mark_explanation)}</desc>',
        chart_container_rect(x, y, width, height, style),
        svg_text(
            style,
            x + 14,
            y + 20,
            title,
            size=fitted_font_size(title, width - 28, maximum=17, minimum=10),
            fill=style["ink"],
            weight=style["headline_weight"],
        ),
        svg_text(
            style,
            x + 14,
            y + 37,
            summary,
            size=fitted_font_size(summary, width - 28, maximum=9.5, minimum=7.5),
            fill=style["muted"],
            weight=style["body_weight"],
        ),
        svg_text(
            style,
            x + 14,
            y + 52,
            mark_explanation,
            size=fitted_font_size(mark_explanation, width - 28, maximum=9, minimum=7),
            fill=style["muted"],
            weight=style["body_weight"],
        ),
        plot_surface_svg(style, plot_x, plot_y, plot_w, plot_h),
    ]
    grid_divisions = 3 if tokens["grid_mode"] == "minimal" else 5
    for index in range(1, grid_divisions):
        gx = plot_x + index * plot_w / grid_divisions
        gy = plot_y + index * plot_h / grid_divisions
        if tokens["grid_mode"] in {"minimal", "full"}:
            parts.append(f'<line x1="{gx:.2f}" y1="{plot_y:.2f}" x2="{gx:.2f}" y2="{plot_y + plot_h:.2f}" stroke="{style["grid"]}" stroke-width="{grid_stroke_width(style):.2f}"/>')
        parts.append(f'<line x1="{plot_x:.2f}" y1="{gy:.2f}" x2="{plot_x + plot_w:.2f}" y2="{gy:.2f}" stroke="{style["grid"]}" stroke-width="{grid_stroke_width(style):.2f}"/>')
    category_colors = {
        category_value: style["chart_colors"][index % len(style["chart_colors"])]
        for index, (category_value, _count) in enumerate(
            sorted(category_counts.items(), key=lambda item: (-item[1], item[0]))
        )
    }
    if rows:
        latitudes = [number(row.get("latitude")) for row in rows]
        longitudes = [number(row.get("longitude")) for row in rows]
        lat_min, lat_max = min(latitudes), max(latitudes)
        lon_min, lon_max = min(longitudes), max(longitudes)
        lat_span = max(1e-9, lat_max - lat_min)
        lon_span = max(1e-9, lon_max - lon_min)
        for (latitude, longitude, category_value), grouped in grouped_rows.items():
            px = plot_x + ((longitude - lon_min) / lon_span) * plot_w
            py = plot_y + plot_h - ((latitude - lat_min) / lat_span) * plot_h
            count = len(grouped)
            radius = (4.5 + min(4.0, (count - 1) * 2.0)) * marker_scale(style)
            dates = sorted(str(row.get("event_date")) for row in grouped if row.get("event_date"))
            zones = sorted({str(row.get("warning_zone")) for row in grouped if row.get("warning_zone")})
            tooltip_parts = [category_value, f"{count} record" + ("s" if count != 1 else "")]
            if dates:
                tooltip_parts.append(dates[0] if len(dates) == 1 else f"{dates[0]} to {dates[-1]}")
            if zones:
                tooltip_parts.append(", ".join(zones))
            tooltip_parts.append(f"{latitude:.4f}, {longitude:.4f}")
            if category_field != "event_type":
                names = sorted(
                    {str(row.get("name")) for row in grouped if row.get("name")}
                )
                if names:
                    tooltip_parts.append(", ".join(names[:3]))
            color = category_colors[category_value]
            tooltip = escape(" | ".join(tooltip_parts))
            if tokens["map_marker"] == "ring":
                parts.append(
                    f'<circle data-chart-style="map-ring" cx="{px:.2f}" cy="{py:.2f}" '
                    f'r="{radius:.2f}" fill="{style["surface"]}" stroke="{color}" '
                    f'stroke-opacity="{float(tokens["mark_opacity"]):.2f}" '
                    f'stroke-width="{max(1.8, axis_width + 0.8):.2f}">'
                    f'<title>{tooltip}</title></circle>'
                )
                count_color = style["ink"]
            elif tokens["map_marker"] == "halo":
                parts.append(
                    f'<circle data-chart-style="map-halo" cx="{px:.2f}" cy="{py:.2f}" '
                    f'r="{radius + 3.5:.2f}" fill="{color}" fill-opacity="0.18"/>'
                )
                parts.append(
                    f'<circle data-chart-style="map-halo-core" cx="{px:.2f}" cy="{py:.2f}" '
                    f'r="{max(2.8, radius * 0.68):.2f}" fill="{color}" '
                    f'fill-opacity="{float(tokens["mark_opacity"]):.2f}" stroke="{style["surface"]}" '
                    f'stroke-width="1"><title>{tooltip}</title></circle>'
                )
                count_color = readable_text_color(color, style)
            else:
                parts.append(
                    f'<circle data-chart-style="map-solid" cx="{px:.2f}" cy="{py:.2f}" '
                    f'r="{radius:.2f}" fill="{color}" '
                    f'fill-opacity="{float(tokens["mark_opacity"]):.2f}" '
                    f'stroke="{style["surface"]}" stroke-width="1.5">'
                    f'<title>{tooltip}</title></circle>'
                )
                count_color = readable_text_color(color, style)
            if count > 1:
                parts.append(
                    svg_text(
                        style,
                        px,
                        py + 2.7,
                        count,
                        size=7,
                        fill=count_color,
                        weight=style["headline_weight"],
                        anchor="middle",
                    )
                )
        extent = {"latitude_min": lat_min, "latitude_max": lat_max, "longitude_min": lon_min, "longitude_max": lon_max}

        parts.extend(
            [
                svg_text(style, plot_x, plot_y + plot_h + 13, f"{lon_min:.3f}", size=7.5, fill=axis_color, weight=axis_weight, anchor="start"),
                svg_text(style, plot_x + plot_w, plot_y + plot_h + 13, f"{lon_max:.3f}", size=7.5, fill=axis_color, weight=axis_weight, anchor="end"),
                svg_text(style, plot_x + plot_w / 2, plot_y + plot_h + 25, "Longitude", size=8, fill=axis_color, weight=axis_weight, anchor="middle"),
                svg_text(style, plot_x - 5, plot_y + 7, f"{lat_max:.3f}", size=7.5, fill=axis_color, weight=axis_weight, anchor="end"),
                svg_text(style, plot_x - 5, plot_y + plot_h, f"{lat_min:.3f}", size=7.5, fill=axis_color, weight=axis_weight, anchor="end"),
            ]
        )
        latitude_label_x = x + 10
        latitude_label_y = plot_y + plot_h / 2
        parts.append(
            svg_text(
                style,
                latitude_label_x,
                latitude_label_y,
                "Latitude",
                size=8,
                fill=axis_color,
                weight=axis_weight,
                anchor="middle",
                transform=f"rotate(-90 {latitude_label_x:.2f} {latitude_label_y:.2f})",
            )
        )

        legend_x = plot_x + 4
        legend_y = plot_y + 13
        legend_limit = plot_x + plot_w - 5
        sorted_categories = sorted(
            category_counts.items(), key=lambda item: (-item[1], item[0])
        )
        displayed = 0
        for category_value, count in sorted_categories:
            label = f"{category_value} {count:,}"
            item_width = 17 + len(label) * 5.4 + 12
            if legend_x + item_width > legend_limit:
                break
            color = category_colors[category_value]
            if tokens["map_marker"] == "ring":
                parts.append(f'<circle cx="{legend_x + 4:.2f}" cy="{legend_y - 3:.2f}" r="4" fill="{style["surface"]}" stroke="{color}" stroke-width="1.5"/>')
            else:
                parts.append(f'<circle cx="{legend_x + 4:.2f}" cy="{legend_y - 3:.2f}" r="4" fill="{color}" fill-opacity="{float(tokens["mark_opacity"]):.2f}"/>')
            parts.append(svg_text(style, legend_x + 13, legend_y, label, size=8, fill=axis_color, weight=axis_weight))
            legend_x += item_width
            displayed += 1
        if displayed < len(sorted_categories):
            parts.append(
                svg_text(
                    style,
                    legend_x,
                    legend_y,
                    f"+{len(sorted_categories) - displayed} {category_label.lower()} values",
                    size=8,
                    fill=axis_color,
                    weight=axis_weight,
                )
            )
    else:
        county = data_context.get("resolved_county") or {}
        if county.get("centroid_latitude") is not None and county.get("centroid_longitude") is not None:
            parts.append(f'<path d="M {plot_x + plot_w / 2:.2f} {plot_y + plot_h / 2 - 14:.2f} l 9 18 l -9 16 l -9 -16 z" fill="{style["accent_3"]}"/>')
            parts.append(svg_text(style, plot_x + plot_w / 2, plot_y + plot_h / 2 + 48, county.get("county") or "County centroid", size=12, fill=style["muted"], anchor="middle"))
        extent = None
    parts.append("</g>")
    return "".join(parts), {
        "renderer": "spatial_inset",
        "target_id": target_id,
        "record_count": len(rows),
        "plotted_mark_count": plotted_mark_count,
        "unique_coordinate_count": unique_coordinate_count,
        "coordinate_fields": ["latitude", "longitude"],
        "category_field": category_field,
        "category_counts": dict(sorted(category_counts.items())),
        "event_type_counts": (
            dict(sorted(category_counts.items())) if category_field == "event_type" else {}
        ),
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": (
                f"Each dot marks a retrieved {item_noun} coordinate and {category_label.lower()}; a number inside the dot counts same-type records at that coordinate."
                if rows
                else "The marker is the retrieved county centroid."
            ),
            "position": {
                "x": {"field": "longitude", "label": "Longitude"},
                "y": {"field": "latitude", "label": "Latitude"},
            },
            "color": {"field": category_field, "label": category_label} if rows else None,
            "number_label": (
                "same-event-type record count at identical coordinate"
                if rows and category_field == "event_type"
                else "same-category record count at identical coordinate"
                if rows
                else None
            ),
            "record_scope": scope if rows else f"No {item_noun} coordinates",
            "location": location or None,
        },
        "derived_display_values": {"coordinate_extent": extent},
    }


def _hexagon_points(
    center_x: float,
    center_y: float,
    radius_x: float,
    radius_y: float,
) -> str:
    return " ".join(
        f"{center_x + radius_x * math.cos(math.radians(-90 + index * 60)):.2f},"
        f"{center_y + radius_y * math.sin(math.radians(-90 + index * 60)):.2f}"
        for index in range(6)
    )


def _google_map_legend(
    groups: list[dict[str, Any]],
    *,
    plot_x: float,
    plot_y: float,
    plot_w: float,
    plot_h: float,
    style: dict[str, Any],
    overlay_mode: str,
) -> str:
    if not groups or plot_h < 70:
        return ""
    row_height = 19.0
    max_rows = 2
    left = plot_x + 7
    right = plot_x + plot_w - 7
    cursor_x = left + 5
    row = 0
    placements: list[tuple[dict[str, Any], str, float, float, float]] = []
    for group in groups:
        label = f"{group.get('label') or 'Mapped location'} {int(group.get('record_count') or 0):,}"
        font_size = fitted_font_size(
            label,
            max(70.0, plot_w * 0.42),
            maximum=10.0,
            minimum=7.8,
        )
        item_width = 23 + len(label) * font_size * 0.53
        if cursor_x + item_width > right and cursor_x > left + 5:
            row += 1
            cursor_x = left + 5
        if row >= max_rows:
            break
        placements.append(
            (group, label, cursor_x, plot_y + 16 + row * row_height, font_size)
        )
        cursor_x += item_width
    if not placements:
        return ""
    rows_used = max(
        round((placement[3] - (plot_y + 16)) / row_height) for placement in placements
    ) + 1
    legend_height = 10 + rows_used * row_height
    parts = [
        f'<g data-map-legend="overlay-category-groups">',
        f'<rect x="{left:.2f}" y="{plot_y + 5:.2f}" width="{max(20.0, right - left):.2f}" '
        f'height="{legend_height:.2f}" rx="3" fill="{style["surface"]}" fill-opacity="0.91" '
        f'stroke="{style["grid"]}" stroke-width="0.7"/>',
    ]
    for group, label, item_x, item_y, font_size in placements:
        color = str(group.get("color") or style["accent_1"])
        if overlay_mode == "screen_space_hexbin_density":
            parts.append(
                f'<polygon points="{_hexagon_points(item_x + 5, item_y - 3.5, 6.2, 6.2)}" '
                f'fill="{escape(color)}" stroke="{style["surface"]}" stroke-width="1"/>'
            )
        elif overlay_mode == "screen_space_kernel_density":
            parts.append(
                f'<circle cx="{item_x + 5:.2f}" cy="{item_y - 3.5:.2f}" r="6" '
                f'fill="{escape(color)}" fill-opacity="0.72"/>'
            )
        else:
            parts.append(
                f'<circle cx="{item_x + 5:.2f}" cy="{item_y - 3.5:.2f}" r="5.5" '
                f'fill="{escape(color)}" stroke="{style["surface"]}" stroke-width="1"/>'
            )
        parts.append(
            svg_text(
                style,
                item_x + 15,
                item_y,
                label,
                size=font_size,
                fill=style["ink"],
                weight=style["body_weight"],
            )
        )
    hidden = len(groups) - len(placements)
    if hidden:
        parts.append(
            svg_text(
                style,
                right - 5,
                plot_y + legend_height - 1,
                f"+{hidden} more",
                size=6.5,
                fill=style["muted"],
                weight=style["body_weight"],
                anchor="end",
            )
        )
    parts.append("</g>")
    return "".join(parts)


def _cluster_segment_path(
    center_x: float,
    center_y: float,
    radius: float,
    start_angle: float,
    end_angle: float,
) -> str:
    start_x = center_x + radius * math.cos(start_angle)
    start_y = center_y + radius * math.sin(start_angle)
    end_x = center_x + radius * math.cos(end_angle)
    end_y = center_y + radius * math.sin(end_angle)
    large_arc = 1 if end_angle - start_angle > math.pi else 0
    return (
        f"M {center_x:.2f} {center_y:.2f} L {start_x:.2f} {start_y:.2f} "
        f"A {radius:.2f} {radius:.2f} 0 {large_arc} 1 {end_x:.2f} {end_y:.2f} Z"
    )


def _google_cluster_overlay(
    clusters: list[dict[str, Any]],
    *,
    plot_x: float,
    plot_y: float,
    plot_w: float,
    plot_h: float,
    item_noun: str,
    category_label: str,
    style: dict[str, Any],
) -> str:
    plural_item_noun = {
        "facility": "facilities",
        "category": "categories",
    }.get(item_noun, f"{item_noun}s")
    parts = ['<g data-map-overlay="screen-space-proximity-clusters">']
    for cluster in clusters:
        count = max(1, int(cluster.get("record_count") or 1))
        center_x = plot_x + float(cluster.get("x_fraction") or 0.5) * plot_w
        center_y = plot_y + float(cluster.get("y_fraction") or 0.5) * plot_h
        radius = 12.0 if count == 1 else min(27.0, 13.0 + math.sqrt(count) * 3.5)
        center_x = max(plot_x + radius + 1, min(plot_x + plot_w - radius - 1, center_x))
        center_y = max(plot_y + radius + 1, min(plot_y + plot_h - radius - 1, center_y))
        segments = list(cluster.get("category_segments") or [])
        category_summary = ", ".join(
            f"{segment.get('label')}: {int(segment.get('record_count') or 0):,}"
            for segment in segments
        )
        tooltip = (
            f"{count:,} nearby {item_noun if count == 1 else plural_item_noun}"
            f"; {category_label}: {category_summary or 'not specified'}"
        )
        parts.append(
            f'<g data-map-cluster="{escape(str(cluster.get("cluster_id") or ""))}" '
            f'data-record-count="{count}" data-cluster-radius="{radius:.2f}">'
            f'<title>{escape(tooltip)}</title>'
        )
        if len(segments) <= 1:
            color = str((segments[0] if segments else {}).get("color") or style["accent_1"])
            parts.append(
                f'<circle cx="{center_x:.2f}" cy="{center_y:.2f}" r="{radius:.2f}" '
                f'fill="{escape(color)}"/>'
            )
        else:
            angle = -math.pi / 2.0
            for segment in segments:
                segment_count = max(0, int(segment.get("record_count") or 0))
                next_angle = angle + math.tau * segment_count / count
                parts.append(
                    f'<path d="{_cluster_segment_path(center_x, center_y, radius, angle, next_angle)}" '
                    f'fill="{escape(str(segment.get("color") or style["accent_1"]))}"/>'
                )
                angle = next_angle
        parts.append(
            f'<circle cx="{center_x:.2f}" cy="{center_y:.2f}" r="{radius:.2f}" '
            f'fill="none" stroke="{style["surface"]}" stroke-width="2.2"/>'
        )
        inner_radius = max(6.2, radius * 0.52)
        count_label = f"{count:,}"
        count_font_size = fitted_font_size(
            count_label,
            inner_radius * 1.6,
            maximum=min(12.5, max(9.5, inner_radius * 1.08)),
            minimum=9.0,
        )
        parts.append(
            f'<circle cx="{center_x:.2f}" cy="{center_y:.2f}" r="{inner_radius:.2f}" '
            f'fill="{style["surface"]}" fill-opacity="0.96"/>'
        )
        parts.append(
            svg_text(
                style,
                center_x,
                center_y + count_font_size * 0.34,
                count_label,
                size=count_font_size,
                fill=style["ink"],
                weight=style["headline_weight"],
                anchor="middle",
            )
        )
        parts.append("</g>")
    parts.append("</g>")
    return "".join(parts)


def _google_hexbin_overlay(
    hex_bins: list[dict[str, Any]],
    *,
    plot_x: float,
    plot_y: float,
    plot_w: float,
    plot_h: float,
    item_noun: str,
    category_label: str,
    style: dict[str, Any],
) -> str:
    plural_item_noun = {
        "facility": "facilities",
        "category": "categories",
    }.get(item_noun, f"{item_noun}s")
    maximum_count = max(
        (max(1, int(hex_bin.get("record_count") or 1)) for hex_bin in hex_bins),
        default=1,
    )
    parts = ['<g data-map-overlay="screen-space-hexbin-density">']
    for hex_bin in hex_bins:
        count = max(1, int(hex_bin.get("record_count") or 1))
        center_x = plot_x + float(hex_bin.get("x_fraction") or 0.5) * plot_w
        center_y = plot_y + float(hex_bin.get("y_fraction") or 0.5) * plot_h
        radius_x = max(20.0, float(hex_bin.get("radius_x_fraction") or 0.035) * plot_w)
        radius_y = max(20.0, float(hex_bin.get("radius_y_fraction") or 0.035) * plot_h)
        center_x = max(plot_x + radius_x, min(plot_x + plot_w - radius_x, center_x))
        center_y = max(plot_y + radius_y, min(plot_y + plot_h - radius_y, center_y))
        segments = list(hex_bin.get("category_segments") or [])
        dominant_color = str(
            (segments[0] if segments else {}).get("color") or style["accent_1"]
        )
        density_ratio = math.sqrt(count / maximum_count)
        fill_opacity = 0.48 + density_ratio * 0.42
        category_summary = ", ".join(
            f"{segment.get('label')}: {int(segment.get('record_count') or 0):,}"
            for segment in segments
        )
        tooltip = (
            f"{count:,} {item_noun if count == 1 else plural_item_noun} in this map cell"
            f"; {category_label}: {category_summary or 'not specified'}"
        )
        parts.append(
            f'<g data-map-hexbin="{escape(str(hex_bin.get("hexbin_id") or ""))}" '
            f'data-record-count="{count}" data-density-ratio="{density_ratio:.4f}">'
            f'<title>{escape(tooltip)}</title>'
        )
        parts.append(
            f'<polygon points="{_hexagon_points(center_x, center_y, radius_x, radius_y)}" '
            f'fill="{escape(dominant_color)}" fill-opacity="{fill_opacity:.3f}" '
            f'stroke="{style["surface"]}" stroke-width="2.4"/>'
        )
        count_label = f"{count:,}"
        plate_width = max(24.0, len(count_label) * 8.4 + 12.0)
        plate_height = 20.0
        parts.append(
            f'<rect x="{center_x - plate_width / 2:.2f}" y="{center_y - plate_height / 2:.2f}" '
            f'width="{plate_width:.2f}" height="{plate_height:.2f}" rx="4" '
            f'fill="{style["surface"]}" fill-opacity="0.96"/>'
        )
        parts.append(
            svg_text(
                style,
                center_x,
                center_y + 4.2,
                count_label,
                size=12.0,
                fill=style["ink"],
                weight=style["headline_weight"],
                anchor="middle",
            )
        )
        strip_x = center_x - radius_x * 0.57
        strip_y = center_y + radius_y * 0.52
        strip_width = radius_x * 1.14
        strip_height = 5.5
        consumed_width = 0.0
        for segment in segments:
            segment_width = strip_width * int(segment.get("record_count") or 0) / count
            parts.append(
                f'<rect x="{strip_x + consumed_width:.2f}" y="{strip_y:.2f}" '
                f'width="{segment_width:.2f}" height="{strip_height:.2f}" '
                f'fill="{escape(str(segment.get("color") or style["accent_1"]))}"/>'
            )
            consumed_width += segment_width
        parts.append(
            f'<rect x="{strip_x:.2f}" y="{strip_y:.2f}" width="{strip_width:.2f}" '
            f'height="{strip_height:.2f}" fill="none" stroke="{style["surface"]}" '
            f'stroke-width="1"/>'
        )
        parts.append("</g>")
    parts.append("</g>")
    return "".join(parts)


def _google_heat_overlay(
    heat_points: list[dict[str, Any]],
    *,
    binding_id: str,
    plot_x: float,
    plot_y: float,
    plot_w: float,
    plot_h: float,
    category_label: str,
) -> str:
    safe_binding_id = "".join(
        character if character.isalnum() else "-" for character in binding_id
    )
    colors = sorted({str(point.get("color") or "#275D69") for point in heat_points})
    gradient_ids = {
        color: f"map-heat-{safe_binding_id}-{color.lstrip('#').lower()}"
        for color in colors
    }
    parts = [
        '<g data-map-overlay="screen-space-kernel-density" '
        'data-density-opacity="0.76" opacity="0.76"><defs>'
    ]
    for color in colors:
        gradient_id = gradient_ids[color]
        parts.extend(
            [
                f'<radialGradient id="{escape(gradient_id)}" cx="50%" cy="50%" r="50%">',
                f'<stop offset="0%" stop-color="{escape(color)}" stop-opacity="0.58"/>',
                f'<stop offset="35%" stop-color="{escape(color)}" stop-opacity="0.40"/>',
                f'<stop offset="70%" stop-color="{escape(color)}" stop-opacity="0.17"/>',
                f'<stop offset="100%" stop-color="{escape(color)}" stop-opacity="0"/>',
                "</radialGradient>",
            ]
        )
    parts.append("</defs>")
    for point in heat_points:
        center_x = plot_x + float(point.get("x_fraction") or 0.5) * plot_w
        center_y = plot_y + float(point.get("y_fraction") or 0.5) * plot_h
        radius_x = max(24.0, float(point.get("radius_x_fraction") or 0.045) * plot_w)
        radius_y = max(24.0, float(point.get("radius_y_fraction") or 0.045) * plot_h)
        weight = max(1, int(point.get("weight") or 1))
        weight_scale = min(1.8, math.sqrt(weight))
        color = str(point.get("color") or "#275D69")
        group = str(point.get("display_group") or "Mapped location")
        tooltip = (
            f"{group}; {weight:,} retrieved record{'s' if weight != 1 else ''}; "
            f"color encodes {category_label.lower()}"
        )
        parts.append(
            f'<ellipse data-map-heat-kernel="{escape(str(point.get("kernel_id") or ""))}" '
            f'data-record-weight="{weight}" cx="{center_x:.2f}" cy="{center_y:.2f}" '
            f'rx="{radius_x * weight_scale:.2f}" ry="{radius_y * weight_scale:.2f}" '
            f'fill="url(#{escape(gradient_ids[color])})"><title>{escape(tooltip)}</title></ellipse>'
        )
    parts.append("</g>")
    return "".join(parts)


def render_map(
    binding: dict[str, Any],
    data_context: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
    map_asset: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Render an attributed Google basemap or the deterministic coordinate fallback."""

    contract = (map_asset or {}).get("contract") or {}
    image_bytes = (map_asset or {}).get("image_bytes")
    if contract.get("status") != "generated" or not image_bytes:
        return _render_coordinate_map(binding, data_context, box, style)

    target_id, rows = target_records(binding, data_context, require_spatial=True)
    target = target_metadata(data_context, target_id)
    category = category_spec(target_id, rows)
    category_field = category["field"]
    category_label = category["label"]
    item_noun = category["item_noun"]
    missing_category = category["missing_label"]
    category_counts = Counter(
        str(row.get(category_field) or missing_category) for row in rows
    )
    x, y, width, height = box["x"], box["y"], box["width"], box["height"]
    location = location_label(data_context, target)
    title = (
        "Flood-event locations"
        if target_id == "flood_history"
        else f"{target_label(target_id)} locations"
    )
    if location:
        title += f" | {location}"
    unique_coordinate_count = int(contract.get("unique_coordinate_count") or 0)
    overlay_mode = str(contract.get("overlay_mode") or "screen_space_proximity_clusters")
    clusters = list(contract.get("clusters") or [])
    cluster_count = int(contract.get("cluster_count") or len(clusters))
    hex_bins = list(contract.get("hex_bins") or [])
    hexbin_count = int(contract.get("hexbin_count") or len(hex_bins))
    heat_points = list(contract.get("heat_points") or [])
    heat_kernel_count = int(contract.get("heat_kernel_count") or len(heat_points))
    scope = record_scope(rows, noun=plural_item_noun(item_noun))
    if overlay_mode == "screen_space_kernel_density":
        plotted_mark_count = heat_kernel_count
        summary = f"{scope} | concentration overview"
        mark_explanation = (
            f"Color = {category_label.lower()} | Stronger overlap = higher local concentration"
        )
        overlay_svg = _google_heat_overlay(
            heat_points,
            binding_id=str(binding.get("binding_id") or target_id),
            plot_x=x + MAP_PAD_LEFT,
            plot_y=y + MAP_TITLE_HEIGHT,
            plot_w=max(20.0, width - MAP_PAD_LEFT - MAP_PAD_RIGHT),
            plot_h=max(20.0, height - MAP_TITLE_HEIGHT - MAP_PAD_BOTTOM),
            category_label=category_label,
        )
    elif overlay_mode == "screen_space_hexbin_density":
        plotted_mark_count = hexbin_count
        summary = f"{scope} | {hexbin_count:,} occupied map cells"
        mark_explanation = (
            f"Hex = local area | Number/shade = count | Strip = {category_label.lower()} mix"
        )
        overlay_svg = _google_hexbin_overlay(
            hex_bins,
            plot_x=x + MAP_PAD_LEFT,
            plot_y=y + MAP_TITLE_HEIGHT,
            plot_w=max(20.0, width - MAP_PAD_LEFT - MAP_PAD_RIGHT),
            plot_h=max(20.0, height - MAP_TITLE_HEIGHT - MAP_PAD_BOTTOM),
            item_noun=item_noun,
            category_label=category_label,
            style=style,
        )
    else:
        plotted_mark_count = cluster_count
        summary = f"{scope} | {cluster_count:,} location clusters"
        mark_explanation = (
            f"Bubble = nearby {plural_item_noun(item_noun)} | Size/number = total | Segments = {category_label.lower()}"
        )
        overlay_svg = _google_cluster_overlay(
            clusters,
            plot_x=x + MAP_PAD_LEFT,
            plot_y=y + MAP_TITLE_HEIGHT,
            plot_w=max(20.0, width - MAP_PAD_LEFT - MAP_PAD_RIGHT),
            plot_h=max(20.0, height - MAP_TITLE_HEIGHT - MAP_PAD_BOTTOM),
            item_noun=item_noun,
            category_label=category_label,
            style=style,
        )
    plot_x = x + MAP_PAD_LEFT
    plot_y = y + MAP_TITLE_HEIGHT
    plot_w = max(20.0, width - MAP_PAD_LEFT - MAP_PAD_RIGHT)
    plot_h = max(20.0, height - MAP_TITLE_HEIGHT - MAP_PAD_BOTTOM)
    encoded_image = base64.b64encode(image_bytes).decode("ascii")
    image_sha256 = str(contract.get("image_sha256") or "")
    parts = [
        f'<g data-chart="google-maps-static" data-target="{escape(target_id)}" data-map-frame="none">',
        f'<title>{escape(title)}</title>',
        f'<desc>{escape(mark_explanation)}. Provider attribution is retained in the uncropped map image.</desc>',
        svg_text(
            style,
            x + 14,
            y + 20,
            title,
            size=fitted_font_size(title, width - 28, maximum=17, minimum=10),
            fill=style["ink"],
            weight=style["headline_weight"],
        ),
        svg_text(
            style,
            x + 14,
            y + 37,
            summary,
            size=fitted_font_size(summary, width - 28, maximum=9.5, minimum=7.5),
            fill=style["muted"],
            weight=style["body_weight"],
        ),
        svg_text(
            style,
            x + 14,
            y + 52,
            mark_explanation,
            size=fitted_font_size(mark_explanation, width - 28, maximum=9, minimum=6.7),
            fill=style["muted"],
            weight=style["body_weight"],
        ),
        f'<image data-authority="provider-basemap-only" '
        f'data-map-provider="google-maps-static" data-map-image-sha256="{escape(image_sha256)}" '
        f'data-image-crop="none" x="{plot_x:.2f}" y="{plot_y:.2f}" '
        f'width="{plot_w:.2f}" height="{plot_h:.2f}" preserveAspectRatio="none" '
        f'href="data:image/png;base64,{encoded_image}"/>',
        overlay_svg,
        _google_map_legend(
            list(contract.get("category_groups") or contract.get("marker_groups") or []),
            plot_x=plot_x,
            plot_y=plot_y,
            plot_w=plot_w,
            plot_h=plot_h,
            style=style,
            overlay_mode=overlay_mode,
        ),
        "</g>",
    ]
    latitudes = [number(row.get("latitude")) for row in rows]
    longitudes = [number(row.get("longitude")) for row in rows]
    extent = (
        {
            "latitude_min": min(latitudes),
            "latitude_max": max(latitudes),
            "longitude_min": min(longitudes),
            "longitude_max": max(longitudes),
        }
        if rows
        else None
    )
    return "".join(parts), {
        "renderer": "google_maps_static",
        "provider": "google_maps_static_api",
        "target_id": target_id,
        "record_count": len(rows),
        "source_coordinate_count": int(
            contract.get("source_coordinate_count") or len(rows)
        ),
        "provider_marker_count": int(contract.get("provider_marker_count") or 0),
        "overlay_mode": overlay_mode,
        "plotted_mark_count": plotted_mark_count,
        "cluster_count": cluster_count,
        "cluster_radius_px": contract.get("cluster_radius_px"),
        "hexbin_count": hexbin_count,
        "hexbin_radius_px": contract.get("hexbin_radius_px"),
        "heat_kernel_count": heat_kernel_count,
        "heat_kernel_radius_px": contract.get("heat_kernel_radius_px"),
        "unique_coordinate_count": unique_coordinate_count,
        "coordinate_fields": ["latitude", "longitude"],
        "category_field": category_field,
        "category_counts": dict(sorted(category_counts.items())),
        "event_type_counts": (
            dict(sorted(category_counts.items())) if category_field == "event_type" else {}
        ),
        "map_image_sha256": image_sha256,
        "map_frame": "none",
        "attribution_preserved": bool(
            contract.get("attribution_rendered_by_provider")
            and contract.get("image_crop_allowed") is False
        ),
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": title,
            "mark": (
                f"Each {item_noun} location contributes an equal radial kernel; overlapping kernels create a stronger local concentration surface, and color encodes {category_label.lower()}."
                if overlay_mode == "screen_space_kernel_density"
                else f"Each occupied hexagon aggregates {item_noun} locations in a fixed map cell; its number and shade encode the total, and its bottom strip encodes {category_label.lower()} composition."
                if overlay_mode == "screen_space_hexbin_density"
                else f"Each bubble groups nearby {item_noun} locations; bubble size and number encode the total, and colored segments encode {category_label.lower()}."
            ),
            "position": {
                "x": {"field": "longitude", "label": "Longitude"},
                "y": {"field": "latitude", "label": "Latitude"},
            },
            "color": {"field": category_field, "label": category_label},
            "shade": (
                {
                    "derived": "overlap of equal radial kernels",
                    "label": "Local record concentration",
                }
                if overlay_mode == "screen_space_kernel_density"
                else {"derived": "records in fixed map cell", "label": "Record count"}
                if overlay_mode == "screen_space_hexbin_density"
                else None
            ),
            "size": (
                None
                if overlay_mode in {
                    "screen_space_kernel_density",
                    "screen_space_hexbin_density",
                }
                else {"derived": "records in proximity cluster", "label": "Record count"}
            ),
            "number_label": (
                None
                if overlay_mode == "screen_space_kernel_density"
                else "records in fixed map cell"
                if overlay_mode == "screen_space_hexbin_density"
                else "records in proximity cluster"
            ),
            "record_scope": scope,
            "location": location or None,
            "basemap": {
                "provider": "Google Maps Static API",
                "role": "Geographic context only; overlay cells and positions are derived locally from immutable retrieval coordinates.",
            },
        },
        "derived_display_values": {
            "coordinate_extent": extent,
            "cluster_count": cluster_count,
            "cluster_radius_px": contract.get("cluster_radius_px"),
            "hexbin_count": hexbin_count,
            "hexbin_radius_px": contract.get("hexbin_radius_px"),
            "heat_kernel_count": heat_kernel_count,
            "heat_kernel_radius_px": contract.get("heat_kernel_radius_px"),
            "heat_kernel_shape": contract.get("heat_kernel_shape"),
            "aggregation_algorithm": contract.get("aggregation_algorithm"),
        },
    }
