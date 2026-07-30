"""Shared baseline utilities."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]


def load_nearest_env() -> None:
    for directory in [ROOT, *ROOT.parents]:
        path = directory / ".env"
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))
        return


def load_payload(path: Path) -> dict[str, Any]:
    raw_payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_payload, dict):
        raise ValueError("Baseline input must be a JSON object.")
    requirement = str(raw_payload.get("requirement") or "").strip()
    if not requirement:
        raise ValueError("Baseline input must include a non-empty `requirement`.")
    factual_content = raw_payload.get("factual_content")
    if not isinstance(factual_content, dict):
        raise ValueError(
            "Baseline input must include a `factual_content` object. "
            "Use a frozen factual fixture; baseline runners do not retrieve data."
        )
    records = factual_content.get("records")
    if not isinstance(records, list) or not records:
        raise ValueError(
            "Baseline `factual_content` must include a non-empty `records` list."
        )

    # Pipeline controls are deliberately excluded from the model prompt so
    # values such as retrieval limits cannot be mistaken for infographic facts.
    return {
        "requirement": requirement,
        "factual_content": factual_content,
    }


def load_config() -> dict[str, Any]:
    return json.loads(
        (ROOT / "configs" / "baselines.json").read_text(encoding="utf-8")
    )
