"""Lightweight input loading for the public RiskScribe runner."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_retrieval_override(
    input_entry: dict[str, Any],
    *,
    input_path: Path | None,
    default_base_dir: Path,
) -> dict[str, Any] | None:
    inline_override = input_entry.get("retrieval_override")
    if inline_override is not None:
        if not isinstance(inline_override, dict):
            raise ValueError("`retrieval_override` must be a JSON object.")
        return inline_override

    override_file = input_entry.get("retrieval_override_file")
    if not override_file:
        return None
    override_path = Path(str(override_file))
    if not override_path.is_absolute():
        base_dir = (
            input_path.resolve().parent
            if input_path
            else default_base_dir
        )
        override_path = base_dir / override_path
    if not override_path.is_file():
        raise FileNotFoundError(
            f"Retrieval override does not exist: {override_path}"
        )
    return load_json(override_path)
