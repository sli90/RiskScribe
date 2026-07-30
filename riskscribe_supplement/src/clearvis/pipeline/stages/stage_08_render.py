"""Stage 08: generate mutable decoration and compile the locked infographic."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from ...paths import portable_path
from ...phase4_design_plate import BACKGROUND_ONLY_DESIGN_PLATE_PROFILE
from ..contracts import StageResult
from ..io import write_json
from ..step_manifest import execute_stage


def _required_visual_roles(step45_path: Path) -> set[str]:
    payload = json.loads(step45_path.read_text(encoding="utf-8"))
    return {
        str(item.get("role"))
        for item in payload.get("required_visual_roles") or []
        if isinstance(item, dict) and item.get("role")
    }


def run_render_stage(
    *,
    output_dir: Path,
    decoration_model: str,
    image_model: str,
    map_provider: str,
    aesthetic_policy: str,
    renderer: Callable[..., dict[str, Any]],
    png_renderer: Callable[[Path, Path], None],
    aesthetic_batch_context: dict[str, Any] | None = None,
) -> StageResult:
    step2_path = output_dir / "step2_story_spec.json"
    step45_path = output_dir / "step45_visual_roles.json"
    step5_path = output_dir / "step5_scaffold_binding.json"

    def operation() -> StageResult:
        if not step5_path.exists():
            return StageResult(
                result_status="selection_incomplete",
                execution_status="skipped",
                details={"reason": "step5_scaffold_binding.json is absent"},
            )

        required_roles = _required_visual_roles(step45_path)
        preserve_source_image_slot = not bool(
            required_roles & {"chart", "map"}
        )
        phase4_dir = output_dir / "phase4"
        payload = renderer(
            step5_path=step5_path,
            step2_path=step2_path,
            output_dir=phase4_dir,
            layout_policy="tolerant",
            tolerance=0.12,
            decoration_model=decoration_model,
            image_model=image_model,
            map_provider=map_provider,
            creative_layout=True,
            controlled_layout=True,
            vector_scene=False,
            layered_vector_scene=False,
            integrated_editorial_scene=False,
            compact_prompts=True,
            preserve_source_image_slot=preserve_source_image_slot,
            aesthetic_batch_context=aesthetic_batch_context,
            aesthetic_policy=aesthetic_policy,
            design_plate_profile=BACKGROUND_ONLY_DESIGN_PLATE_PROFILE,
            design_plate_max_attempts=3,
            compact_canvas=True,
        )
        svg_path = phase4_dir / "infographic.svg"
        png_path = phase4_dir / "infographic.png"
        png_renderer(svg_path, png_path)
        payload.setdefault("outputs", {})["png"] = portable_path(png_path)
        write_json(phase4_dir / "render_manifest.json", payload)
        return StageResult(
            result_status=str(payload.get("status") or "rendered"),
            artifacts={
                "phase4_directory": portable_path(phase4_dir),
                "phase4_svg": portable_path(svg_path),
                "phase4_png": portable_path(png_path),
            },
            value=payload,
            details={
                "design_plate_profile": (
                    BACKGROUND_ONLY_DESIGN_PLATE_PROFILE
                ),
                "preserve_source_image_slot": preserve_source_image_slot,
                "tonal_mode": (
                    (aesthetic_batch_context or {}).get("tonal_mode")
                    or "auto"
                ),
            },
        )

    return execute_stage(
        output_dir,
        step_id="08",
        paper_reference="Phase 4",
        name="Bounded creative rendering",
        description=(
            "Generate mutable background decoration, render charts or maps "
            "deterministically, enforce immutable locks, and compile native-"
            "layout-size SVG and PNG artifacts."
        ),
        inputs=[
            "step2_story_spec.json",
            "step45_visual_roles.json",
            "step5_scaffold_binding.json",
        ],
        operation=operation,
    )
