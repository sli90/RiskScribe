#!/usr/bin/env python
"""Run the code-interpreter end-to-end infographic baseline."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from _common import ROOT, load_config, load_nearest_env, load_payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate one infographic with an LLM code-interpreter baseline."
    )
    parser.add_argument("input", type=Path, help="Requirement and factual content JSON.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "outputs" / "baselines" / "code_interpreter",
    )
    parser.add_argument("--model")
    return parser


def image_urls(response: Any) -> list[str]:
    urls: list[str] = []
    for item in getattr(response, "output", []) or []:
        if getattr(item, "type", "") != "code_interpreter_call":
            continue
        for output in getattr(item, "outputs", []) or []:
            if getattr(output, "type", "") == "image":
                url = getattr(output, "url", "")
                if url:
                    urls.append(str(url))
    return urls


def main() -> None:
    args = build_parser().parse_args()
    load_nearest_env()
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is required.")
    from openai import OpenAI

    payload = load_payload(args.input.resolve())
    settings = load_config()["code_interpreter"]
    model = args.model or settings["model"]
    prompt = (
        "Use Python in the code interpreter to create a polished infographic "
        "as a PNG. Use the requirement and factual content below. Preserve all "
        "statistical values exactly and do not invent facts, dates, sources, or "
        "thresholds. Render clear labels and an appropriate chart. Return the "
        "generated image as a code-interpreter image output.\n\nINPUT JSON:\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    client = OpenAI(api_key=api_key, max_retries=2, timeout=300.0)
    response = client.responses.create(
        model=model,
        input=prompt,
        tools=[
            {
                "type": "code_interpreter",
                "container": {"type": "auto"},
            }
        ],
        tool_choice="required",
        include=["code_interpreter_call.outputs"],
        max_output_tokens=int(settings["max_output_tokens"]),
    )
    urls = image_urls(response)
    if not urls:
        raise RuntimeError("Code interpreter returned no image output.")
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(urls[-1], timeout=120) as remote:
        image = remote.read()
    (output_dir / "infographic.png").write_bytes(image)
    manifest = {
        "schema": "riskscribe_code_interpreter_baseline_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": model,
        "response_id": getattr(response, "id", None),
        "input": args.input.resolve().name,
        "input_sha256": hashlib.sha256(
            args.input.resolve().read_bytes()
        ).hexdigest(),
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "image_sha256": hashlib.sha256(image).hexdigest(),
        "image_output_count": len(urls),
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )
    (output_dir / "response.json").write_text(
        json.dumps(response.model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
