"""Renderer-owned decorative surfaces for fact-locked Phase 4 content."""

from __future__ import annotations

from html import escape
from typing import Any


def surface_safe_box(
    box: dict[str, float],
    *,
    silhouette: str,
    corner_radius: float = 0.0,
    stroke_width: float = 0.0,
    role: str = "text",
) -> tuple[dict[str, float], dict[str, Any]]:
    """Return a conservative rectangular content area inside a panel contour.

    The outer region remains LayoutBank/LLM-owned geometry. This inset is a
    deterministic renderer constraint so text and chart labels never rely on the
    rounded or irregular edge of that region for usable space.
    """

    width = max(0.0, float(box.get("width") or 0.0))
    height = max(0.0, float(box.get("height") or 0.0))
    shape = str(silhouette or "rectilinear")
    border_guard = max(2.0, float(stroke_width or 0.0) + 2.0)

    if shape == "organic":
        x_ratio = 0.055 if role in {"chart", "map"} else 0.07
        y_ratio = 0.035 if role in {"chart", "map"} else 0.045
        inset_x = max(border_guard, width * x_ratio)
        inset_y = max(border_guard, height * y_ratio)
    elif shape == "pill":
        inset_x = max(border_guard, width * 0.045, height * 0.10)
        inset_y = max(border_guard, height * 0.10)
    elif shape == "soft":
        radius_guard = max(0.0, float(corner_radius or 0.0)) * 0.30
        inset_x = max(border_guard, width * 0.025, radius_guard)
        inset_y = max(border_guard, height * 0.025, radius_guard)
    else:
        inset_x = border_guard
        inset_y = border_guard

    # Tiny regions must fail typography validation instead of producing a
    # negative box or silently allowing content across the contour.
    inset_x = min(inset_x, width * 0.24)
    inset_y = min(inset_y, height * 0.24)
    inner = {
        "x": float(box.get("x") or 0.0) + inset_x,
        "y": float(box.get("y") or 0.0) + inset_y,
        "width": max(0.0, width - inset_x * 2),
        "height": max(0.0, height - inset_y * 2),
    }
    audit = {
        "silhouette": shape,
        "role": role,
        "outer_box": {
            "x": round(float(box.get("x") or 0.0), 3),
            "y": round(float(box.get("y") or 0.0), 3),
            "width": round(width, 3),
            "height": round(height, 3),
        },
        "inner_box": {key: round(value, 3) for key, value in inner.items()},
        "inset_x": round(inset_x, 3),
        "inset_y": round(inset_y, 3),
        "method": "deterministic_inner_contour_v1",
    }
    return inner, audit


def _organic_path(
    x: float,
    y: float,
    width: float,
    height: float,
    *,
    variant: int = 0,
) -> str:
    """Build a restrained irregular panel that remains inside its assigned box."""

    variant = variant % 3
    top_left = (0.075, 0.095, 0.085)[variant]
    top_right = (0.91, 0.925, 0.9)[variant]
    right_mid = (0.54, 0.46, 0.58)[variant]
    bottom_right = (0.91, 0.89, 0.92)[variant]
    bottom_left = (0.08, 0.095, 0.07)[variant]
    left_mid = (0.48, 0.57, 0.43)[variant]

    px = lambda value: x + width * value
    py = lambda value: y + height * value
    return (
        f"M {px(top_left):.2f} {py(0.018):.2f} "
        f"C {px(0.30):.2f} {py(0.000):.2f}, {px(0.66):.2f} {py(0.030):.2f}, "
        f"{px(top_right):.2f} {py(0.025):.2f} "
        f"C {px(0.975):.2f} {py(0.035):.2f}, {px(0.992):.2f} {py(0.22):.2f}, "
        f"{px(0.985):.2f} {py(right_mid):.2f} "
        f"C {px(0.995):.2f} {py(0.76):.2f}, {px(0.972):.2f} {py(0.94):.2f}, "
        f"{px(bottom_right):.2f} {py(0.975):.2f} "
        f"C {px(0.67):.2f} {py(0.998):.2f}, {px(0.34):.2f} {py(0.965):.2f}, "
        f"{px(bottom_left):.2f} {py(0.982):.2f} "
        f"C {px(0.018):.2f} {py(0.96):.2f}, {px(0.006):.2f} {py(0.76):.2f}, "
        f"{px(0.015):.2f} {py(left_mid):.2f} "
        f"C {px(0.004):.2f} {py(0.24):.2f}, {px(0.018):.2f} {py(0.055):.2f}, "
        f"{px(top_left):.2f} {py(0.018):.2f} Z"
    )


def panel_surface_svg(
    *,
    x: float,
    y: float,
    width: float,
    height: float,
    fill: str,
    stroke: str,
    stroke_width: float,
    style: dict[str, Any],
    label: str,
    silhouette: str | None = None,
    opacity: float = 1.0,
    force_depth: str | None = None,
) -> str:
    """Render a clean, soft, organic, or pill surface without changing geometry."""

    shape = silhouette or str(style.get("panel_silhouette") or "rectilinear")
    depth = force_depth or str(style.get("panel_depth") or "flat")
    radius = float(style.get("panel_radius") or 0.0)
    safe_width = max(1.0, width)
    safe_height = max(1.0, height)
    variant = sum(ord(character) for character in label) % 3
    escaped_label = escape(label, quote=True)

    def shape_svg(
        sx: float,
        sy: float,
        sw: float,
        sh: float,
        *,
        shape_fill: str,
        shape_stroke: str,
        shape_stroke_width: float,
        shape_opacity: float,
        shadow: bool = False,
    ) -> str:
        common = (
            f'data-surface-shape="{escape(shape, quote=True)}" '
            f'data-surface-label="{escaped_label}" '
            f'data-surface-layer="{"shadow" if shadow else "face"}" '
            f'fill="{shape_fill}" fill-opacity="{shape_opacity:.3f}" '
            f'stroke="{shape_stroke}" stroke-width="{shape_stroke_width:.2f}"'
        )
        if shape == "organic":
            return f'<path {common} d="{_organic_path(sx, sy, sw, sh, variant=variant)}"/>'
        if shape == "pill":
            rx = max(1.0, sh / 2)
        elif shape == "soft":
            rx = max(radius, min(42.0, sw * 0.06, sh * 0.18))
        else:
            rx = max(0.0, radius)
        return (
            f'<rect {common} x="{sx:.2f}" y="{sy:.2f}" width="{sw:.2f}" '
            f'height="{sh:.2f}" rx="{rx:.2f}"/>'
        )

    parts = [
        '<g data-authority="mutable-decoration" '
        f'data-editorial-surface="{escaped_label}">'
    ]
    if depth == "lifted":
        shadow_x = x + min(6.0, safe_width * 0.008)
        shadow_y = y + min(9.0, safe_height * 0.025)
        shadow_w = max(1.0, safe_width - min(8.0, safe_width * 0.012))
        shadow_h = max(1.0, safe_height - min(10.0, safe_height * 0.03))
        parts.append(
            shape_svg(
                shadow_x,
                shadow_y,
                shadow_w,
                shadow_h,
                shape_fill=style.get("ink", "#111111"),
                shape_stroke="none",
                shape_stroke_width=0.0,
                shape_opacity=0.075,
                shadow=True,
            )
        )
    face_w = max(1.0, safe_width - (4.0 if depth == "lifted" else 0.0))
    face_h = max(1.0, safe_height - (7.0 if depth == "lifted" else 0.0))
    parts.append(
        shape_svg(
            x,
            y,
            face_w,
            face_h,
            shape_fill=fill,
            shape_stroke=stroke,
            shape_stroke_width=stroke_width,
            shape_opacity=opacity,
        )
    )
    parts.append("</g>")
    return "".join(parts)


def material_texture_svg(style: dict[str, Any], width: float, height: float) -> str:
    """Render deterministic low-contrast paper grain or watercolor-like washes."""

    material = str(style.get("panel_material") or "clean")
    if material == "clean":
        return ""
    parts = [
        '<g data-authority="mutable-decoration" '
        f'data-surface-material="{escape(material, quote=True)}">'
    ]
    atmosphere = str(style.get("background_atmosphere") or "quiet")
    layered_paper = material == "paper" and atmosphere in {"layered", "expressive"}
    if material == "wash" or layered_paper:
        strength = {
            "quiet": 0.75,
            "layered": 1.0,
            "expressive": 1.35,
        }.get(atmosphere, 1.0)
        base_opacity = (0.055 if material == "wash" else 0.038) * strength
        parts.extend(
            [
                (
                    f'<path d="M 0 {height * 0.79:.2f} C {width * 0.18:.2f} {height * 0.72:.2f}, '
                    f'{width * 0.33:.2f} {height * 0.91:.2f}, {width * 0.55:.2f} {height * 0.84:.2f} '
                    f'C {width * 0.76:.2f} {height * 0.77:.2f}, {width * 0.86:.2f} {height * 0.94:.2f}, '
                    f'{width:.2f} {height * 0.86:.2f} L {width:.2f} {height:.2f} L 0 {height:.2f} Z" '
                    f'fill="{style["accent"]}" fill-opacity="{base_opacity:.3f}"/>'
                ),
                (
                    f'<path d="M {width * 0.82:.2f} 0 C {width * 0.91:.2f} {height * 0.17:.2f}, '
                    f'{width * 0.92:.2f} {height * 0.37:.2f}, {width:.2f} {height * 0.43:.2f} '
                    f'L {width:.2f} 0 Z" fill="{style["accent_2"]}" '
                    f'fill-opacity="{base_opacity * 0.82:.3f}"/>'
                ),
                (
                    f'<path d="M 0 {height * 0.09:.2f} C {width * 0.08:.2f} {height * 0.02:.2f}, '
                    f'{width * 0.13:.2f} {height * 0.16:.2f}, {width * 0.21:.2f} {height * 0.08:.2f}" '
                    f'fill="none" stroke="{style["accent_3"]}" '
                    f'stroke-opacity="{base_opacity * 0.9:.3f}" stroke-width="{max(8.0, width * 0.012):.2f}" '
                    f'stroke-linecap="round"/>'
                ),
            ]
        )
    grain_color = style.get("line", style.get("grid", "#888888"))
    grain_count = 118 if material == "paper" else 76
    for index in range(grain_count):
        gx = ((index * 97 + 31) % 997) / 997 * width
        gy = ((index * 193 + 47) % 991) / 991 * height
        radius = 0.45 + (index % 4) * 0.18
        opacity = 0.018 + (index % 3) * 0.006
        parts.append(
            f'<circle cx="{gx:.2f}" cy="{gy:.2f}" r="{radius:.2f}" '
            f'fill="{grain_color}" fill-opacity="{opacity:.3f}"/>'
        )
    parts.append("</g>")
    return "".join(parts)
