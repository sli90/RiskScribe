#!/usr/bin/env python
"""Run the direct image-generation end-to-end baseline."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from _common import ROOT, load_config, load_nearest_env, load_payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate one infographic directly with the image model baseline."
    )
    parser.add_argument("input", type=Path, help="Requirement and factual content JSON.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "outputs" / "baselines" / "image_gen",
    )
    parser.add_argument("--model")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    load_nearest_env()
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is required.")
    from openai import OpenAI

    payload = load_payload(args.input.resolve())
    settings = load_config()["image_generation"]
    model = args.model or settings["model"]
    prompt = (
        "Create a finished, publication-quality infographic from the following "
        "requirement and supplied factual content. Preserve every statistical "
        "value exactly. Do not invent numbers, sources, dates, or thresholds. "
        "Make all text legible and integrate charts and imagery into a coherent "
        "editorial composition.\n\nINPUT JSON:\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    client = OpenAI(api_key=api_key, max_retries=2, timeout=300.0)
    response = client.images.generate(
        model=model,
        prompt=prompt,
        size=settings["size"],
        quality=settings["quality"],
        output_format="png",
        background="opaque",
        moderation="auto",
        n=1,
    )
    images = response.data or []
    encoded = images[0].b64_json if images else None
    if not encoded:
        raise RuntimeError("The image model returned no base64 PNG.")
    image = base64.b64decode(encoded, validate=True)
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "infographic.png").write_bytes(image)
    manifest = {
        "schema": "riskscribe_image_generation_baseline_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": model,
        "input": args.input.resolve().name,
        "input_sha256": hashlib.sha256(
            args.input.resolve().read_bytes()
        ).hexdigest(),
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "image_sha256": hashlib.sha256(image).hexdigest(),
        "request_id": getattr(response, "_request_id", None),
        "revised_prompt": getattr(images[0], "revised_prompt", None),
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
