"""Render and review an existing immutable Phase 3 content bundle."""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .final_runner import DEFAULT_PHASE4_DECORATION_MODEL
from .paths import portable_path
from .phase4_design_plate import BACKGROUND_ONLY_DESIGN_PLATE_PROFILE
from .phase4_google_maps import DEFAULT_MAP_PROVIDER
from .phase4_renderer import render_phase4_from_files
from .phase5_background_media_review import (
    DEFAULT_CLAUDE_VISUAL_MODEL,
    DEFAULT_GEMINI_SEMANTIC_MODEL,
    DEFAULT_OPENAI_REVISION_MODEL,
    run_background_media_review,
)
from .phase5_multi_agent_revision import render_png


SOURCE_FILES = (
    "step1_entities.json",
    "step2_story_spec.json",
    "step3_framework_match.json",
    "step4_variant_match.json",
    "step45_visual_roles.json",
    "step5_scaffold_binding.json",
)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _stage_inputs(source_dir: Path, inputs_dir: Path) -> None:
    inputs_dir.mkdir(parents=True, exist_ok=True)
    for name in SOURCE_FILES:
        source = source_dir / name
        if not source.exists():
            raise FileNotFoundError(f"Content bundle is missing {name}: {source_dir}")
        shutil.copy2(source, inputs_dir / name)


def _required_roles(step45_path: Path) -> set[str]:
    payload = json.loads(step45_path.read_text(encoding="utf-8"))
    return {
        str(item.get("role"))
        for item in payload.get("required_visual_roles") or []
        if isinstance(item, dict) and item.get("role")
    }


def run_content_case(
    source_case_dir: Path,
    output_dir: Path,
    *,
    review_mode: str = "review-only",
    decoration_model: str = DEFAULT_PHASE4_DECORATION_MODEL,
    semantic_model: str = DEFAULT_GEMINI_SEMANTIC_MODEL,
    visual_model: str = DEFAULT_CLAUDE_VISUAL_MODEL,
    revision_model: str = DEFAULT_OPENAI_REVISION_MODEL,
    map_provider: str = DEFAULT_MAP_PROVIDER,
) -> dict[str, Any]:
    source_case_dir = source_case_dir.resolve()
    output_dir = output_dir.resolve()
    inputs_dir = output_dir / "inputs"
    draft_dir = output_dir / "draft"
    review_dir = output_dir / "review"
    _stage_inputs(source_case_dir, inputs_dir)

    roles = _required_roles(inputs_dir / "step45_visual_roles.json")
    preserve_source_image_slot = not bool(roles & {"chart", "map"})
    render_manifest = render_phase4_from_files(
        step5_path=inputs_dir / "step5_scaffold_binding.json",
        step2_path=inputs_dir / "step2_story_spec.json",
        output_dir=draft_dir,
        layout_policy="tolerant",
        tolerance=0.12,
        decoration_model=decoration_model,
        map_provider=map_provider,
        creative_layout=True,
        controlled_layout=True,
        vector_scene=False,
        layered_vector_scene=False,
        integrated_editorial_scene=False,
        compact_prompts=True,
        preserve_source_image_slot=preserve_source_image_slot,
        aesthetic_policy="report",
        design_plate_profile=BACKGROUND_ONLY_DESIGN_PLATE_PROFILE,
        design_plate_max_attempts=3,
        compact_canvas=True,
    )
    png_path = draft_dir / "infographic.png"
    render_png(draft_dir / "infographic.svg", png_path)
    render_manifest.setdefault("outputs", {})["png"] = portable_path(png_path)
    _write_json(draft_dir / "render_manifest.json", render_manifest)

    review_manifest = run_background_media_review(
        phase3_case_dir=inputs_dir,
        initial_render_dir=draft_dir,
        output_dir=review_dir,
        mode=review_mode,
        semantic_model=semantic_model,
        visual_model=visual_model,
        revision_model=revision_model,
        max_attempts=1,
        max_rounds=2,
        max_design_plate_attempts=1,
        include_minor_repairs=False,
        reuse_reviews=True,
    )
    step1 = json.loads(
        (inputs_dir / "step1_entities.json").read_text(encoding="utf-8")
    )
    result = {
        "pipeline": "clearvis_content_only_render_and_review",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": review_manifest.get("status"),
        "request": step1.get("raw_request"),
        "source_case": source_case_dir.name,
        "configuration": {
            "phase4_profile": BACKGROUND_ONLY_DESIGN_PLATE_PROFILE,
            "decoration_model": decoration_model,
            "semantic_model": semantic_model,
            "visual_model": visual_model,
            "revision_model": revision_model,
            "review_mode": review_mode,
        },
        "render": render_manifest,
        "review": review_manifest,
        "outputs": {
            "infographic_svg": portable_path(draft_dir / "infographic.svg"),
            "infographic_png": portable_path(png_path),
            "review": portable_path(review_dir),
            "selected": portable_path(review_dir / "selected"),
        },
    }
    _write_json(output_dir / "content_test_manifest.json", result)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Render and review an existing immutable Phase 3 content bundle."
    )
    parser.add_argument("source_case_dir", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--review-mode",
        choices=("checks-only", "review-only", "review-and-revise"),
        default="review-only",
    )
    parser.add_argument(
        "--decoration-model",
        default=DEFAULT_PHASE4_DECORATION_MODEL,
    )
    parser.add_argument(
        "--semantic-model",
        default=DEFAULT_GEMINI_SEMANTIC_MODEL,
    )
    parser.add_argument(
        "--visual-model",
        default=DEFAULT_CLAUDE_VISUAL_MODEL,
    )
    parser.add_argument(
        "--revision-model",
        default=DEFAULT_OPENAI_REVISION_MODEL,
    )
    parser.add_argument(
        "--map-provider",
        choices=tuple(sorted({DEFAULT_MAP_PROVIDER, "coordinate_inset"})),
        default=DEFAULT_MAP_PROVIDER,
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    result = run_content_case(
        args.source_case_dir,
        args.output_dir,
        review_mode=args.review_mode,
        decoration_model=args.decoration_model,
        semantic_model=args.semantic_model,
        visual_model=args.visual_model,
        revision_model=args.revision_model,
        map_provider=args.map_provider,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
