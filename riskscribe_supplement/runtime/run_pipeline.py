#!/usr/bin/env python
"""Run the complete configured RiskScribe/ClearVis pipeline."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from clearvis.final_runner import run_final_pipeline  # noqa: E402
from clearvis.runtime_input import (  # noqa: E402
    load_json,
    load_retrieval_override,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Create an input entry from a user requirement and run the "
            "complete fact-locked pipeline through agentic review."
        )
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("requirement", nargs="?")
    source.add_argument(
        "--input",
        type=Path,
        help="JSON containing `requirement` and optional UI selections.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=ROOT / "configs" / "runtime.json",
    )
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--chart-subtype")
    parser.add_argument("--layout-document")
    parser.add_argument(
        "--tonal-mode",
        choices=("auto", "light", "dark", "mixed"),
    )
    parser.add_argument(
        "--review-mode",
        choices=("none", "checks-only", "review-only", "review-and-revise"),
    )
    parser.add_argument("--no-retrieve-data", action="store_true")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    config = load_json(args.config)
    input_entry = load_json(args.input) if args.input else {}
    retrieval_override = load_retrieval_override(
        input_entry,
        input_path=args.input,
        default_base_dir=ROOT,
    )
    input_options = input_entry.get("options") or {}
    input_models = input_entry.get("models") or {}

    def option(name: str, default: Any) -> Any:
        return input_options.get(name, input_entry.get(name, default))

    def model(name: str, default: Any) -> Any:
        return input_models.get(name, default)

    requirement = str(
        args.requirement
        or input_entry.get("requirement")
        or input_entry.get("request")
        or ""
    ).strip()
    if not requirement:
        raise ValueError("The input entry must contain a non-empty requirement.")

    intent = config["intent"]
    retrieval = config["retrieval"]
    narrative = config["narrative"]
    selection = config["selection"]
    render = config["render"]
    review = config["review"]
    output_dir = args.output_dir or (
        ROOT
        / "outputs"
        / f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    )
    tonal_mode = (
        args.tonal_mode
        or option("tonal_mode", None)
        or render["tonal_mode"]
    )
    chart_subtype = (
        args.chart_subtype
        or option("chart_subtype", None)
        or option("chart_subtype_choice", None)
    )
    layout_document = (
        args.layout_document
        or option("layout_document", None)
        or option("layout_document_choice", None)
    )

    manifest = run_final_pipeline(
        requirement,
        output_dir=output_dir,
        use_llm_step1=bool(
            option("use_llm_step1", intent["use_llm_step1"])
        ),
        step1_model=model("step1", None),
        require_gazetteer=bool(
            option("require_gazetteer", intent["require_gazetteer"])
        ),
        use_llm_narrative=bool(
            option("use_llm_narrative", narrative["enabled"])
        ),
        narrative_model=str(model("narrative", narrative["model"])),
        allow_narrative_fallback=bool(
            option(
                "allow_narrative_fallback",
                narrative["allow_fact_safe_fallback"],
            )
        ),
        retrieve_data=(
            bool(option("retrieve_data", retrieval["enabled"]))
            and not args.no_retrieve_data
            and retrieval_override is None
        ),
        retrieval_limit=int(option("retrieval_limit", retrieval["limit"])),
        retrieval_override=retrieval_override,
        chart_subtype_choice=chart_subtype,
        layout_selection_mode=str(
            option(
                "layout_selection_mode",
                selection["layout_selection_mode"],
            )
        ),
        layout_document_choice=layout_document,
        layout_candidate_limit=int(
            option(
                "layout_candidate_limit",
                selection["layout_candidate_limit"],
            )
        ),
        aesthetic_policy=str(
            option("aesthetic_policy", render["aesthetic_policy"])
        ),
        decoration_model=str(
            model("decoration", render["decoration_model"])
        ),
        image_model=str(model("image", render["image_model"])),
        map_provider=str(option("map_provider", render["map_provider"])),
        review_mode=str(
            args.review_mode or option("review_mode", review["mode"])
        ),
        semantic_model=str(
            model("semantic", review["semantic_model"])
        ),
        visual_model=str(model("visual", review["visual_model"])),
        revision_model=str(
            model("revision", review["revision_model"])
        ),
        max_review_rounds=int(
            option("max_review_rounds", review["max_review_rounds"])
        ),
        aesthetic_batch_context={
            **(input_entry.get("aesthetic_batch_context") or {}),
            "tonal_mode": tonal_mode,
        },
    )
    print(
        json.dumps(
            {
                "status": manifest.get("status"),
                "output_dir": str(output_dir.resolve()),
                "final_result": (
                    manifest.get("published_result")
                    or manifest.get("final_result")
                ),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
