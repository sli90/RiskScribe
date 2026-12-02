"""Google Maps Static assets for immutable spatial bindings."""

from __future__ import annotations

import hashlib
import math
import os
import struct
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from time import perf_counter, sleep
from typing import Any, Callable

try:
    from .phase4_contract import sha256_json
    from .phase4_decoration_llm import load_nearest_env
except ImportError:
    from phase4_contract import sha256_json
    from phase4_decoration_llm import load_nearest_env


GOOGLE_MAPS_STATIC_URL = "https://maps.googleapis.com/maps/api/staticmap"
GOOGLE_MAPS_API_ENV = "GOOGLE_API"
DEFAULT_MAP_PROVIDER = "google_static"
MAX_MARKER_GROUPS = 6
MAX_REQUEST_URL_LENGTH = 15_000
MAP_TITLE_HEIGHT = 66.0
MAP_PAD_LEFT = 49.0
MAP_PAD_RIGHT = 14.0
MAP_PAD_BOTTOM = 31.0
MAP_VIEWPORT_PAD_X = 34.0
MAP_VIEWPORT_PAD_TOP = 34.0
MAP_VIEWPORT_PAD_BOTTOM = 48.0
MAP_CLUSTER_RADIUS_PX = 32.0
MAP_HEXBIN_RADIUS_PX = 25.0
MAP_HEAT_RADIUS_PX = 30.0
DENSE_MAP_MIN_RECORDS = 20
MAP_MAX_ZOOM = 16
MAP_SINGLE_POINT_ZOOM = 13


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _png_dimensions(value: bytes) -> tuple[int, int]:
    if len(value) < 24 or value[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Google Maps Static did not return a valid PNG.")
    return struct.unpack(">II", value[16:24])


def _hex(value: Any, fallback: str) -> str:
    text = str(value or fallback).strip().lstrip("#")
    if len(text) != 6 or any(character not in "0123456789abcdefABCDEF" for character in text):
        return fallback.lstrip("#")
    return text.upper()


def _blend(first: str, second: str, ratio: float) -> str:
    a = _hex(first, "F3F5F4")
    b = _hex(second, "275D69")
    channels = []
    for offset in (0, 2, 4):
        start = int(a[offset : offset + 2], 16)
        end = int(b[offset : offset + 2], 16)
        channels.append(round(start * (1.0 - ratio) + end * ratio))
    return "".join(f"{channel:02X}" for channel in channels)


def _coordinate(row: dict[str, Any]) -> tuple[float, float] | None:
    latitude = row.get("latitude", row.get("lat", row.get("centroid_latitude")))
    longitude = row.get("longitude", row.get("lon", row.get("centroid_longitude")))
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def category_spec(target_id: str, rows: list[dict[str, Any]]) -> dict[str, str]:
    candidates = (
        ("asset_type", "Facility type", "facility", "Unspecified facility"),
        ("event_type", "Event type", "event", "Unspecified event"),
        ("category", "Category", "location", "Unspecified category"),
        ("type", "Type", "location", "Unspecified type"),
    )
    available = {str(key) for row in rows for key in row}
    for field, label, noun, missing in candidates:
        if field in available:
            return {
                "field": field,
                "label": label,
                "item_noun": noun,
                "missing_label": missing,
            }
    if target_id == "critical_infrastructure":
        return {
            "field": "asset_type",
            "label": "Facility type",
            "item_noun": "facility",
            "missing_label": "Unspecified facility",
        }
    return {
        "field": "category",
        "label": "Category",
        "item_noun": "location",
        "missing_label": "Mapped location",
    }


def _marker_groups(
    rows: list[dict[str, Any]],
    *,
    category: dict[str, str],
    chart_colors: list[str],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    field = category["field"]
    missing = category["missing_label"]
    counts = Counter(str(row.get(field) or missing) for row in rows)
    ranked = sorted(counts, key=lambda label: (-counts[label], label))
    exact_labels = ranked[:MAX_MARKER_GROUPS]
    if len(ranked) > MAX_MARKER_GROUPS:
        exact_labels = ranked[: MAX_MARKER_GROUPS - 1]
        display_labels = [*exact_labels, "Other"]
    else:
        display_labels = exact_labels
    colors = [_hex(color, "275D69") for color in chart_colors] or ["275D69"]
    category_to_group = {
        label: label if label in exact_labels else "Other" for label in ranked
    }
    groups = []
    for index, label in enumerate(display_labels):
        source_labels = [
            source
            for source, display in category_to_group.items()
            if display == label
        ]
        groups.append(
            {
                "label": label,
                "color": f"#{colors[index % len(colors)]}",
                "record_count": sum(counts[source] for source in source_labels),
                "source_categories": source_labels,
            }
        )
    return groups, category_to_group


def _request_size(width: float, height: float) -> tuple[int, int] | None:
    if width < 180 or height < 120:
        return None
    scale = min(1.0, 640.0 / width, 640.0 / height)
    return max(180, round(width * scale)), max(120, round(height * scale))


def _mercator_xy(latitude: float, longitude: float) -> tuple[float, float]:
    sin_latitude = max(
        -0.9999,
        min(0.9999, math.sin(math.radians(max(-85.05112878, min(85.05112878, latitude))))),
    )
    return (
        (longitude + 180.0) / 360.0,
        0.5
        - math.log((1.0 + sin_latitude) / (1.0 - sin_latitude))
        / (4.0 * math.pi),
    )


def _latitude_from_mercator_y(value: float) -> float:
    return math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * value))))


def _wrapped_x_extent(values: list[float]) -> tuple[float, float]:
    """Return the smallest unwrapped longitude interval containing all values."""

    if len(values) <= 1:
        only = values[0] if values else 0.5
        return only, only
    ordered = sorted(value % 1.0 for value in values)
    gaps = [
        (ordered[(index + 1) % len(ordered)] - ordered[index]) % 1.0
        for index in range(len(ordered))
    ]
    largest_gap_index = max(range(len(gaps)), key=lambda index: gaps[index])
    start = ordered[(largest_gap_index + 1) % len(ordered)]
    unwrapped = [value if value >= start else value + 1.0 for value in ordered]
    return min(unwrapped), max(unwrapped)


def _map_viewport(
    coordinates: list[tuple[float, float]],
    *,
    width: int,
    height: int,
) -> dict[str, Any]:
    projected = [_mercator_xy(latitude, longitude) for latitude, longitude in coordinates]
    x_min, x_max = _wrapped_x_extent([point[0] for point in projected])
    y_min = min(point[1] for point in projected)
    y_max = max(point[1] for point in projected)
    x_span = x_max - x_min
    y_span = y_max - y_min
    usable_width = max(1.0, width - 2.0 * MAP_VIEWPORT_PAD_X)
    usable_height = max(
        1.0,
        height - MAP_VIEWPORT_PAD_TOP - MAP_VIEWPORT_PAD_BOTTOM,
    )
    if len({coordinate for coordinate in coordinates}) == 1:
        zoom = MAP_SINGLE_POINT_ZOOM
    else:
        x_zoom = (
            math.log2(usable_width / (256.0 * x_span))
            if x_span > 0
            else MAP_MAX_ZOOM
        )
        y_zoom = (
            math.log2(usable_height / (256.0 * y_span))
            if y_span > 0
            else MAP_MAX_ZOOM
        )
        zoom = max(0, min(MAP_MAX_ZOOM, math.floor(min(x_zoom, y_zoom))))
    world_size = 256.0 * (2**zoom)
    center_x_unwrapped = (x_min + x_max) / 2.0
    data_center_y = (y_min + y_max) / 2.0
    target_center_y = MAP_VIEWPORT_PAD_TOP + usable_height / 2.0
    center_y = data_center_y - (target_center_y - height / 2.0) / world_size
    center_latitude = round(_latitude_from_mercator_y(center_y), 7)
    center_longitude = round((center_x_unwrapped % 1.0) * 360.0 - 180.0, 7)
    center_x, rounded_center_y = _mercator_xy(center_latitude, center_longitude)
    return {
        "center_latitude": center_latitude,
        "center_longitude": center_longitude,
        "center_x": center_x,
        "center_y": rounded_center_y,
        "zoom": zoom,
        "logical_width": width,
        "logical_height": height,
        "padding_px": {
            "left": MAP_VIEWPORT_PAD_X,
            "right": MAP_VIEWPORT_PAD_X,
            "top": MAP_VIEWPORT_PAD_TOP,
            "bottom": MAP_VIEWPORT_PAD_BOTTOM,
        },
    }


def _project_to_viewport(
    latitude: float,
    longitude: float,
    viewport: dict[str, Any],
) -> tuple[float, float]:
    x, y = _mercator_xy(latitude, longitude)
    center_x = float(viewport["center_x"])
    wrapped_delta_x = ((x - center_x + 0.5) % 1.0) - 0.5
    world_size = 256.0 * (2 ** int(viewport["zoom"]))
    return (
        float(viewport["logical_width"]) / 2.0 + wrapped_delta_x * world_size,
        float(viewport["logical_height"]) / 2.0
        + (y - float(viewport["center_y"])) * world_size,
    )


def _cluster_coordinates(
    coordinate_payload: list[dict[str, Any]],
    *,
    viewport: dict[str, Any],
    groups: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Create deterministic compact screen-space clusters without changing records."""

    colors = {str(group["label"]): str(group["color"]) for group in groups}
    points = []
    for item in coordinate_payload:
        x, y = _project_to_viewport(
            float(item["latitude"]),
            float(item["longitude"]),
            viewport,
        )
        points.append({**item, "x": x, "y": y})
    points.sort(
        key=lambda item: (
            round(float(item["x"]), 6),
            round(float(item["y"]), 6),
            str(item["display_group"]),
            int(item["source_index"]),
        )
    )
    clusters: list[dict[str, Any]] = []
    for point in points:
        candidates = []
        for index, cluster in enumerate(clusters):
            distance = math.hypot(
                float(point["x"]) - float(cluster["x"]),
                float(point["y"]) - float(cluster["y"]),
            )
            if distance <= MAP_CLUSTER_RADIUS_PX:
                candidates.append((distance, index))
        if candidates:
            _, selected_index = min(candidates)
            cluster = clusters[selected_index]
            cluster["members"].append(point)
            count = len(cluster["members"])
            cluster["x"] += (float(point["x"]) - float(cluster["x"])) / count
            cluster["y"] += (float(point["y"]) - float(cluster["y"])) / count
        else:
            clusters.append(
                {
                    "x": float(point["x"]),
                    "y": float(point["y"]),
                    "members": [point],
                }
            )

    result = []
    width = float(viewport["logical_width"])
    height = float(viewport["logical_height"])
    for index, cluster in enumerate(clusters, start=1):
        members = cluster["members"]
        category_counts = Counter(str(item["display_group"]) for item in members)
        category_segments = [
            {
                "label": label,
                "color": colors.get(label, "#275D69"),
                "record_count": category_counts[label],
            }
            for label in sorted(category_counts, key=lambda label: (-category_counts[label], label))
        ]
        member_payload = [
            {
                "source_index": int(item["source_index"]),
                "latitude": item["latitude"],
                "longitude": item["longitude"],
                "category": item["category"],
            }
            for item in sorted(members, key=lambda item: int(item["source_index"]))
        ]
        result.append(
            {
                "cluster_id": f"cluster_{index:03d}",
                "record_count": len(members),
                "x_fraction": round(float(cluster["x"]) / width, 8),
                "y_fraction": round(float(cluster["y"]) / height, 8),
                "centroid_latitude": round(
                    sum(float(item["latitude"]) for item in members) / len(members),
                    7,
                ),
                "centroid_longitude": round(
                    sum(float(item["longitude"]) for item in members) / len(members),
                    7,
                ),
                "category_segments": category_segments,
                "member_coordinate_sha256": sha256_json(member_payload),
                "source_record_indices": [item["source_index"] for item in member_payload],
            }
        )
    return result


def _round_axial_hex(q_value: float, r_value: float) -> tuple[int, int]:
    cube_x = q_value
    cube_z = r_value
    cube_y = -cube_x - cube_z
    rounded_x = round(cube_x)
    rounded_y = round(cube_y)
    rounded_z = round(cube_z)
    x_difference = abs(rounded_x - cube_x)
    y_difference = abs(rounded_y - cube_y)
    z_difference = abs(rounded_z - cube_z)
    if x_difference > y_difference and x_difference > z_difference:
        rounded_x = -rounded_y - rounded_z
    elif y_difference > z_difference:
        rounded_y = -rounded_x - rounded_z
    else:
        rounded_z = -rounded_x - rounded_y
    return int(rounded_x), int(rounded_z)


def _hexbin_coordinates(
    coordinate_payload: list[dict[str, Any]],
    *,
    viewport: dict[str, Any],
    groups: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Aggregate dense records into a fixed pointy-top screen-space hex grid."""

    colors = {str(group["label"]): str(group["color"]) for group in groups}
    bins: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for item in coordinate_payload:
        x, y = _project_to_viewport(
            float(item["latitude"]),
            float(item["longitude"]),
            viewport,
        )
        q_value = (
            math.sqrt(3.0) / 3.0 * x - y / 3.0
        ) / MAP_HEXBIN_RADIUS_PX
        r_value = (2.0 * y / 3.0) / MAP_HEXBIN_RADIUS_PX
        axial = _round_axial_hex(q_value, r_value)
        bins.setdefault(axial, []).append(item)

    width = float(viewport["logical_width"])
    height = float(viewport["logical_height"])
    result = []
    for index, ((q_value, r_value), members) in enumerate(
        sorted(bins.items(), key=lambda item: (item[0][1], item[0][0])),
        start=1,
    ):
        center_x = MAP_HEXBIN_RADIUS_PX * math.sqrt(3.0) * (
            q_value + r_value / 2.0
        )
        center_y = MAP_HEXBIN_RADIUS_PX * 1.5 * r_value
        category_counts = Counter(str(item["display_group"]) for item in members)
        category_segments = [
            {
                "label": label,
                "color": colors.get(label, "#275D69"),
                "record_count": category_counts[label],
            }
            for label in sorted(category_counts, key=lambda label: (-category_counts[label], label))
        ]
        member_payload = [
            {
                "source_index": int(item["source_index"]),
                "latitude": item["latitude"],
                "longitude": item["longitude"],
                "category": item["category"],
            }
            for item in sorted(members, key=lambda item: int(item["source_index"]))
        ]
        result.append(
            {
                "hexbin_id": f"hexbin_{index:03d}",
                "axial_q": q_value,
                "axial_r": r_value,
                "record_count": len(members),
                "x_fraction": round(center_x / width, 8),
                "y_fraction": round(center_y / height, 8),
                "radius_x_fraction": round(MAP_HEXBIN_RADIUS_PX / width, 8),
                "radius_y_fraction": round(MAP_HEXBIN_RADIUS_PX / height, 8),
                "centroid_latitude": round(
                    sum(float(item["latitude"]) for item in members) / len(members),
                    7,
                ),
                "centroid_longitude": round(
                    sum(float(item["longitude"]) for item in members) / len(members),
                    7,
                ),
                "category_segments": category_segments,
                "member_coordinate_sha256": sha256_json(member_payload),
                "source_record_indices": [item["source_index"] for item in member_payload],
            }
        )
    return result


def _heat_kernel_points(
    coordinate_payload: list[dict[str, Any]],
    *,
    viewport: dict[str, Any],
    groups: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Project locked records into weighted kernels for a translucent density surface."""

    colors = {str(group["label"]): str(group["color"]) for group in groups}
    grouped: dict[tuple[float, float, str], list[dict[str, Any]]] = {}
    for item in coordinate_payload:
        key = (
            float(item["latitude"]),
            float(item["longitude"]),
            str(item["display_group"]),
        )
        grouped.setdefault(key, []).append(item)
    width = float(viewport["logical_width"])
    height = float(viewport["logical_height"])
    projected = []
    for (latitude, longitude, display_group), members in grouped.items():
        x, y = _project_to_viewport(latitude, longitude, viewport)
        member_payload = [
            {
                "source_index": int(item["source_index"]),
                "latitude": item["latitude"],
                "longitude": item["longitude"],
                "category": item["category"],
            }
            for item in sorted(members, key=lambda item: int(item["source_index"]))
        ]
        projected.append(
            {
                "x": x,
                "y": y,
                "weight": len(members),
                "display_group": display_group,
                "color": colors.get(display_group, "#275D69"),
                "member_coordinate_sha256": sha256_json(member_payload),
                "source_record_indices": [item["source_index"] for item in member_payload],
            }
        )
    result = []
    for index, item in enumerate(
        sorted(
            projected,
            key=lambda item: (
                round(float(item["y"]), 6),
                round(float(item["x"]), 6),
                str(item["display_group"]),
            ),
        ),
        start=1,
    ):
        result.append(
            {
                "kernel_id": f"kernel_{index:03d}",
                "weight": int(item["weight"]),
                "x_fraction": round(float(item["x"]) / width, 8),
                "y_fraction": round(float(item["y"]) / height, 8),
                "radius_x_fraction": round(MAP_HEAT_RADIUS_PX / width, 8),
                "radius_y_fraction": round(MAP_HEAT_RADIUS_PX / height, 8),
                "display_group": item["display_group"],
                "color": item["color"],
                "member_coordinate_sha256": item["member_coordinate_sha256"],
                "source_record_indices": item["source_record_indices"],
            }
        )
    return result


def map_plot_size(region_width: float, region_height: float) -> tuple[float, float]:
    """Return the renderer-owned basemap area inside a map binding."""

    return (
        max(20.0, region_width - MAP_PAD_LEFT - MAP_PAD_RIGHT),
        max(20.0, region_height - MAP_TITLE_HEIGHT - MAP_PAD_BOTTOM),
    )


def _style_parameters(palette: dict[str, Any]) -> list[str]:
    plot = _hex(palette.get("plot"), "F3F5F4")
    surface = _hex(palette.get("surface"), "FFFFFF")
    muted = _hex(palette.get("muted"), "59666C")
    grid = _hex(palette.get("grid"), "CBD4D5")
    primary = _hex(palette.get("primary"), "275D69")
    water = _blend(plot, primary, 0.18)
    return [
        f"feature:all|element:geometry|color:0x{plot}",
        f"feature:all|element:labels.text.fill|color:0x{muted}",
        f"feature:all|element:labels.text.stroke|color:0x{surface}",
        f"feature:administrative|element:geometry.stroke|color:0x{grid}",
        f"feature:road|element:geometry|color:0x{surface}",
        f"feature:road|element:geometry.stroke|color:0x{grid}",
        f"feature:water|element:geometry|color:0x{water}",
        "feature:poi|visibility:off",
        "feature:transit|visibility:off",
    ]


def _target_for_binding(
    binding: dict[str, Any],
    data_context: dict[str, Any],
) -> tuple[str, dict[str, Any], list[dict[str, Any]]] | None:
    payload = binding.get("content_payload") or {}
    target_ids = []
    if isinstance(payload, dict):
        target_ids.extend(str(item) for item in payload.get("source_targets") or [] if item)
    source = binding.get("source")
    if isinstance(source, str) and source:
        target_ids.append(source)
    elif isinstance(source, list):
        target_ids.extend(str(item) for item in source if item)
    targets = data_context.get("targets") or {}
    for target_id in dict.fromkeys(target_ids):
        target = targets.get(target_id) or {}
        rows = [
            row
            for row in target.get("records") or []
            if isinstance(row, dict) and _coordinate(row) is not None
        ]
        if rows:
            return target_id, target, rows
    return None


def generate_static_map_asset(
    *,
    binding: dict[str, Any],
    data_context: dict[str, Any],
    render_width: float,
    render_height: float,
    decoration_plan: dict[str, Any],
    api_key: str,
    opener: Callable[..., Any] | None = None,
    timeout_seconds: float = 30.0,
    max_attempts: int = 2,
) -> dict[str, Any]:
    binding_id = str(binding.get("binding_id") or "")
    base_contract: dict[str, Any] = {
        "provider": "google_maps_static_api",
        "provider_endpoint": GOOGLE_MAPS_STATIC_URL,
        "binding_id": binding_id,
        "status": "failed_fallback",
        "api_key_env": GOOGLE_MAPS_API_ENV,
        "api_key_in_artifact": False,
        "coordinates_authority": "immutable_retrieved_records",
        "style_authority": "phase4_llm_decoration_palette",
        "attribution_preserved_when_generated": True,
        "image_crop_allowed": False,
        "fallback": "coordinate_spatial_inset",
    }
    selected = _target_for_binding(binding, data_context)
    if not selected:
        base_contract["reason"] = "no_spatial_records_for_map_binding"
        return {"contract": base_contract, "image_bytes": None}
    target_id, _target, rows = selected
    requested_size = _request_size(render_width, render_height)
    if requested_size is None:
        base_contract.update(
            {
                "target_id": target_id,
                "reason": "map_region_too_small_for_attributed_static_map",
            }
        )
        return {"contract": base_contract, "image_bytes": None}

    palette = decoration_plan.get("palette") or {}
    chart_colors = list(palette.get("chart_colors") or [])
    category = category_spec(target_id, rows)
    groups, category_to_group = _marker_groups(
        rows,
        category=category,
        chart_colors=chart_colors,
    )
    coordinate_payload = []
    for source_index, row in enumerate(rows):
        coordinate = _coordinate(row)
        if coordinate is None:
            continue
        raw_category = str(row.get(category["field"]) or category["missing_label"])
        display_group = category_to_group.get(raw_category, "Other")
        coordinate_payload.append(
            {
                "source_index": source_index,
                "latitude": round(coordinate[0], 7),
                "longitude": round(coordinate[1], 7),
                "category": raw_category,
                "display_group": display_group,
            }
        )

    viewport = _map_viewport(
        [
            (float(item["latitude"]), float(item["longitude"]))
            for item in coordinate_payload
        ],
        width=requested_size[0],
        height=requested_size[1],
    )
    if len(coordinate_payload) >= DENSE_MAP_MIN_RECORDS:
        heat_points = _heat_kernel_points(
            coordinate_payload,
            viewport=viewport,
            groups=groups,
        )
        overlay_contract = {
            "overlay_mode": "screen_space_kernel_density",
            "overlay_mark_count": len(heat_points),
            "aggregation_threshold_record_count": DENSE_MAP_MIN_RECORDS,
            "aggregation_algorithm": "isotropic_radial_kernels_in_projected_screen_space",
            "heat_kernel_count": len(heat_points),
            "weighted_record_count": sum(
                int(point["weight"]) for point in heat_points
            ),
            "maximum_kernel_weight": max(
                (int(point["weight"]) for point in heat_points),
                default=0,
            ),
            "heat_kernel_radius_px": MAP_HEAT_RADIUS_PX,
            "heat_kernel_shape": "radial_linear_falloff",
            "heat_points": heat_points,
        }
    else:
        clusters = _cluster_coordinates(
            coordinate_payload,
            viewport=viewport,
            groups=groups,
        )
        overlay_contract = {
            "overlay_mode": "screen_space_proximity_clusters",
            "overlay_mark_count": len(clusters),
            "aggregation_threshold_record_count": DENSE_MAP_MIN_RECORDS,
            "aggregation_algorithm": "deterministic_nearest_centroid_in_projected_screen_space",
            "cluster_count": len(clusters),
            "clustered_record_count": sum(
                int(cluster["record_count"]) for cluster in clusters
            ),
            "cluster_radius_px": MAP_CLUSTER_RADIUS_PX,
            "clusters": clusters,
        }

    parameters: list[tuple[str, str]] = [
        ("size", f"{requested_size[0]}x{requested_size[1]}"),
        ("scale", "2"),
        ("format", "png"),
        ("maptype", "roadmap"),
        ("language", "en"),
        ("region", "us"),
        (
            "center",
            f"{viewport['center_latitude']:.7f},{viewport['center_longitude']:.7f}",
        ),
        ("zoom", str(viewport["zoom"])),
    ]
    for style in _style_parameters(palette):
        parameters.append(("style", style))
    public_query = urllib.parse.urlencode(parameters, doseq=True)
    request_url = f"{GOOGLE_MAPS_STATIC_URL}?{public_query}&key={urllib.parse.quote(api_key)}"
    base_contract.update(
        {
            "target_id": target_id,
            "record_count": len(rows),
            "source_coordinate_count": len(coordinate_payload),
            "marker_count": 0,
            "provider_marker_count": 0,
            **overlay_contract,
            "unique_coordinate_count": len(
                {(item["latitude"], item["longitude"]) for item in coordinate_payload}
            ),
            "coordinate_sha256": sha256_json(coordinate_payload),
            "category_field": category["field"],
            "category_label": category["label"],
            "item_noun": category["item_noun"],
            "marker_groups": groups,
            "category_groups": groups,
            "source_coordinates_sent_as_provider_markers": False,
            "overlay_coordinates_authority": "derived_from_immutable_retrieved_records",
            "viewport": {
                key: value
                for key, value in viewport.items()
                if key not in {"center_x", "center_y"}
            },
            "projection": "web_mercator_equirectangular_pixel_projection_at_fixed_zoom",
            "requested_size": {
                "width": requested_size[0],
                "height": requested_size[1],
                "scale": 2,
            },
            "request_parameters_sha256": hashlib.sha256(
                public_query.encode("utf-8")
            ).hexdigest(),
            "request_query_length_without_key": len(public_query),
        }
    )
    if len(request_url) > MAX_REQUEST_URL_LENGTH:
        base_contract["reason"] = "google_static_request_exceeds_safe_url_length"
        return {"contract": base_contract, "image_bytes": None}

    open_request = opener or urllib.request.urlopen
    started = perf_counter()
    last_error: Exception | None = None
    for attempt in range(1, max(1, max_attempts) + 1):
        try:
            response = open_request(request_url, timeout=timeout_seconds)
            try:
                image_bytes = response.read()
                headers = getattr(response, "headers", None)
                content_type = (
                    headers.get_content_type()
                    if headers is not None and hasattr(headers, "get_content_type")
                    else "image/png"
                )
                warning = headers.get("X-Staticmap-API-Warning") if headers else None
            finally:
                close = getattr(response, "close", None)
                if callable(close):
                    close()
            if content_type != "image/png":
                raise ValueError(f"unexpected content type: {content_type}")
            actual_width, actual_height = _png_dimensions(image_bytes)
            base_contract.update(
                {
                    "status": "generated",
                    "attempt_count": attempt,
                    "generation_elapsed_seconds": round(perf_counter() - started, 3),
                    "actual_size": {
                        "width": actual_width,
                        "height": actual_height,
                    },
                    "mime_type": "image/png",
                    "image_sha256": _sha256_bytes(image_bytes),
                    "image_byte_count": len(image_bytes),
                    "attribution_rendered_by_provider": True,
                    "provider_warning": warning,
                }
            )
            base_contract.pop("reason", None)
            return {"contract": base_contract, "image_bytes": image_bytes}
        except Exception as exc:
            last_error = exc
            if attempt < max(1, max_attempts):
                sleep(float(attempt))
                continue
            break
    base_contract.update(
        {
            "reason": "google_maps_static_request_failed",
            "attempt_count": max(1, max_attempts),
            "generation_elapsed_seconds": round(perf_counter() - started, 3),
            "error_type": type(last_error).__name__ if last_error else "UnknownError",
            "error": (
                str(last_error).replace(api_key, "[REDACTED]")[:300]
                if last_error
                else "Unknown map provider error"
            ),
        }
    )
    return {"contract": base_contract, "image_bytes": None}


def generate_google_map_assets(
    *,
    step5_payload: dict[str, Any],
    data_context: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
    provider: str = DEFAULT_MAP_PROVIDER,
    api_key: str | None = None,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    bindings = [
        binding
        for binding in step5_payload.get("content_bindings") or []
        if binding.get("block_type") == "map"
        and binding.get("status") == "bound"
    ]
    base_contract: dict[str, Any] = {
        "provider": provider,
        "status": "not_required" if not bindings else "pending",
        "requested_binding_count": len(bindings),
        "generated_binding_count": 0,
        "fallback_binding_count": 0,
        "coordinates_authority": "immutable_retrieved_records",
        "selected_layout_document_unchanged": True,
        "native_canvas_unchanged": True,
        "contracts": {},
    }
    if not bindings:
        return {"contract": base_contract, "assets": {}}
    if provider == "coordinate_inset":
        base_contract.update(
            {
                "status": "disabled_fallback",
                "fallback_binding_count": len(bindings),
                "reason": "coordinate_inset_provider_selected",
            }
        )
        return {"contract": base_contract, "assets": {}}
    if provider != DEFAULT_MAP_PROVIDER:
        raise ValueError(f"Unsupported Phase 4 map provider: {provider}")

    if api_key is None:
        load_nearest_env(Path(__file__).resolve().parent)
        api_key = os.getenv(GOOGLE_MAPS_API_ENV)
    if not api_key:
        base_contract.update(
            {
                "status": "failed_fallback",
                "fallback_binding_count": len(bindings),
                "reason": "google_maps_api_key_unavailable",
            }
        )
        return {"contract": base_contract, "assets": {}}

    design_space = canvas["design_coordinate_space"]
    design_canvas_width = float(design_space["width"])
    design_canvas_height = float(design_space["height"])
    assets: dict[str, Any] = {}
    contracts: dict[str, Any] = {}
    for binding in bindings:
        binding_id = str(binding.get("binding_id"))
        box = (layout.get("boxes") or {}).get(binding_id) or {}
        region_width = float(box.get("width") or 0) * design_canvas_width
        region_height = float(box.get("height") or 0) * design_canvas_height
        plot_width, plot_height = map_plot_size(region_width, region_height)
        result = generate_static_map_asset(
            binding=binding,
            data_context=data_context,
            render_width=plot_width,
            render_height=plot_height,
            decoration_plan=decoration_contract.get("plan") or {},
            api_key=api_key,
            opener=opener,
        )
        result["contract"]["render_region_design_space"] = {
            "width": round(region_width, 3),
            "height": round(region_height, 3),
            "plot_width": round(plot_width, 3),
            "plot_height": round(plot_height, 3),
        }
        assets[binding_id] = result
        contracts[binding_id] = result["contract"]
    generated_count = sum(
        contract.get("status") == "generated" for contract in contracts.values()
    )
    fallback_count = len(bindings) - generated_count
    base_contract.update(
        {
            "status": (
                "generated"
                if generated_count == len(bindings)
                else "partial_fallback"
                if generated_count
                else "failed_fallback"
            ),
            "generated_binding_count": generated_count,
            "fallback_binding_count": fallback_count,
            "contracts": contracts,
        }
    )
    return {"contract": base_contract, "assets": assets}
