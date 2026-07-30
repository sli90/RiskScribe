"""Official end-to-end ClearVis runner through Phase 5 review."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from .paths import OUTPUTS_DIR
from .pipeline.orchestrator import (
    MODULAR_PIPELINE_VERSION,
    run_modular_pipeline,
)
from .phase3_narrative_llm import DEFAULT_NARRATIVE_MODEL
from .phase4_google_maps import DEFAULT_MAP_PROVIDER
from .phase4_image_generation import DEFAULT_IMAGE_MODEL
from .phase5_background_media_review import (
    DEFAULT_CLAUDE_VISUAL_MODEL,
    DEFAULT_GEMINI_SEMANTIC_MODEL,
    DEFAULT_OPENAI_REVISION_MODEL,
)


DEFAULT_PHASE4_DECORATION_MODEL = "gpt-5.6-sol"
FINAL_PIPELINE_VERSION = MODULAR_PIPELINE_VERSION
ReviewMode = Literal[
    "none",
    "checks-only",
    "review-only",
    "review-and-revise",
]


def _default_output_dir() -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return OUTPUTS_DIR / f"final_pipeline_{stamp}"


def run_final_pipeline(
    request: str,
    *,
    output_dir: Path,
    use_llm_step1: bool = False,
    step1_model: str | None = None,
    require_gazetteer: bool = True,
    use_llm_narrative: bool = True,
    narrative_model: str = DEFAULT_NARRATIVE_MODEL,
    allow_narrative_fallback: bool = False,
    retrieve_data: bool = True,
    retrieval_limit: int = 50,
    retrieval_override: dict[str, Any] | None = None,
    chart_subtype_choice: str | None = None,
    layout_selection_mode: str = "phase3_variant",
    layout_document_choice: str | None = None,
    layout_candidate_limit: int = 3,
    aesthetic_policy: str = "report",
    decoration_model: str = DEFAULT_PHASE4_DECORATION_MODEL,
    image_model: str = DEFAULT_IMAGE_MODEL,
    map_provider: str = DEFAULT_MAP_PROVIDER,
    review_mode: ReviewMode = "review-only",
    semantic_model: str = DEFAULT_GEMINI_SEMANTIC_MODEL,
    visual_model: str = DEFAULT_CLAUDE_VISUAL_MODEL,
    revision_model: str = DEFAULT_OPENAI_REVISION_MODEL,
    max_review_rounds: int = 2,
    aesthetic_batch_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compatibility wrapper around the separated production orchestrator."""

    return run_modular_pipeline(
        request,
        output_dir=output_dir,
        use_llm_step1=use_llm_step1,
        step1_model=step1_model,
        require_gazetteer=require_gazetteer,
        use_llm_narrative=use_llm_narrative,
        narrative_model=narrative_model,
        allow_narrative_fallback=allow_narrative_fallback,
        retrieve_data=retrieve_data,
        retrieval_limit=max(1, retrieval_limit),
        retrieval_override=retrieval_override,
        chart_subtype_choice=chart_subtype_choice,
        layout_selection_mode=layout_selection_mode,
        layout_document_choice=layout_document_choice,
        layout_candidate_limit=layout_candidate_limit,
        aesthetic_policy=aesthetic_policy,
        decoration_model=decoration_model,
        image_model=image_model,
        map_provider=map_provider,
        review_mode=review_mode,
        semantic_model=semantic_model,
        visual_model=visual_model,
        revision_model=revision_model,
        max_review_rounds=max_review_rounds,
        aesthetic_batch_context=aesthetic_batch_context,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run the official ClearVis pipeline from a user requirement through "
            "background-media-aware rendering and optional Phase 5 review."
        )
    )
    parser.add_argument("request")
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--use-llm-step1", action="store_true")
    parser.add_argument("--step1-model", default=None)
    parser.add_argument("--no-gazetteer", action="store_true")
    parser.add_argument("--no-llm-narrative", action="store_true")
    parser.add_argument("--narrative-model", default=DEFAULT_NARRATIVE_MODEL)
    parser.add_argument("--allow-narrative-fallback", action="store_true")
    parser.add_argument("--no-retrieve-data", action="store_true")
    parser.add_argument("--retrieval-limit", type=int, default=50)
    parser.add_argument(
        "--chart-subtype",
        default=None,
        help="Choose one subtype from the selector's eligible recommendations.",
    )
    parser.add_argument(
        "--layout-selection-mode",
        choices=("phase3_variant", "content_compatible", "atom_compatible"),
        default="phase3_variant",
    )
    parser.add_argument(
        "--layout-document",
        default=None,
        help=(
            "Choose a specific preflight-passing LayoutBank document from "
            "content-compatible or atom-compatible candidates."
        ),
    )
    parser.add_argument(
        "--layout-candidate-limit",
        type=int,
        default=3,
        help="Number of preflight-passing layout options to retain.",
    )
    parser.add_argument(
        "--aesthetic-policy",
        choices=("off", "report", "enforce"),
        default="report",
    )
    parser.add_argument(
        "--map-provider",
        choices=tuple(sorted({DEFAULT_MAP_PROVIDER, "coordinate_inset"})),
        default=DEFAULT_MAP_PROVIDER,
    )
    parser.add_argument(
        "--review-mode",
        choices=("none", "checks-only", "review-only", "review-and-revise"),
        default="review-only",
    )
    parser.add_argument(
        "--decoration-model",
        default=DEFAULT_PHASE4_DECORATION_MODEL,
    )
    parser.add_argument("--image-model", default=DEFAULT_IMAGE_MODEL)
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
        "--max-review-rounds",
        type=int,
        choices=(1, 2),
        default=2,
    )
    parser.add_argument(
        "--tonal-mode",
        choices=("auto", "light", "dark", "mixed"),
        default="auto",
        help=(
            "Mutable presentation regime. Dark and mixed retain light text "
            "on contrast-compatible dark factual surfaces."
        ),
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    manifest = run_final_pipeline(
        args.request,
        output_dir=args.output_dir or _default_output_dir(),
        use_llm_step1=args.use_llm_step1,
        step1_model=args.step1_model,
        require_gazetteer=not args.no_gazetteer,
        use_llm_narrative=not args.no_llm_narrative,
        narrative_model=args.narrative_model,
        allow_narrative_fallback=args.allow_narrative_fallback,
        retrieve_data=not args.no_retrieve_data,
        retrieval_limit=args.retrieval_limit,
        chart_subtype_choice=args.chart_subtype,
        layout_selection_mode=args.layout_selection_mode,
        layout_document_choice=args.layout_document,
        layout_candidate_limit=max(1, args.layout_candidate_limit),
        aesthetic_policy=args.aesthetic_policy,
        decoration_model=args.decoration_model,
        image_model=args.image_model,
        map_provider=args.map_provider,
        review_mode=args.review_mode,
        semantic_model=args.semantic_model,
        visual_model=args.visual_model,
        revision_model=args.revision_model,
        max_review_rounds=args.max_review_rounds,
        aesthetic_batch_context={"tonal_mode": args.tonal_mode},
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
