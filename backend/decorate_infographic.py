#!/usr/bin/env python
"""Final decoration step: polish run_dir/infographic.svg with an OpenAI image model.

In-process port of the mentor's reference script (~/Downloads/decorate_infographic.py) —
same model, prompt, quality, size, and SVG rasterization width, but no docker exec.

    python backend/decorate_infographic.py <run_dir>

Writes <run_dir>/infographic.png (rasterized) and <run_dir>/decorated.png (final).
Exits non-zero with a one-line stderr message on failure.
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUPPLEMENT = ROOT / "riskscribe_supplement"
sys.path.insert(0, str(SUPPLEMENT / "src"))

MODEL = "gpt-image-2.5-sunburst"
SVG_RENDER_WIDTH = 2048

PROMPT = """Act as an expert scientific illustrator and graphic designer. Please redesign the uploaded diagram to make it publication-ready.
Key Guidelines:
Maintain Exact Data: Keep all statistics, charts, values, and text completely unchanged.
Refine Visual Aesthetics: Soften the rigid, overly engineering-heavy look. Replace sharp box corners with subtle rounded edges, optimize spacing, and use a modern, professional color scheme."""


def decorate(run_dir: Path) -> Path:
    import cairosvg
    from clearvis.data_retriever import load_env_file
    from openai import OpenAI

    svg_path = run_dir / "infographic.svg"
    if not svg_path.exists():
        sys.exit(f"No infographic.svg found in {run_dir}")

    png_path = run_dir / "infographic.png"
    cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), output_width=SVG_RENDER_WIDTH)

    load_env_file()  # OPENAI_API_KEY from riskscribe_supplement/.env, same as the runner
    import os
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        sys.exit("OPENAI_API_KEY not found in the environment")

    client = OpenAI(api_key=api_key)
    with png_path.open("rb") as image_file:
        result = client.images.edit(
            model=MODEL,
            image=image_file,
            prompt=PROMPT,
            quality="max",
            size="auto",
        )

    out_path = run_dir / "decorated.png"
    item = result.data[0]
    if getattr(item, "b64_json", None):
        out_path.write_bytes(base64.b64decode(item.b64_json))
    elif getattr(item, "url", None):
        import urllib.request
        urllib.request.urlretrieve(item.url, out_path)
    else:
        sys.exit(f"Unexpected API response: {result}")
    return out_path


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: decorate_infographic.py <run_dir>")
    try:
        out_path = decorate(Path(sys.argv[1]))
    except Exception as exc:  # noqa: BLE001 - single-line failure for the caller
        sys.exit(f"decoration failed: {exc}")
    print(out_path)


if __name__ == "__main__":
    main()
