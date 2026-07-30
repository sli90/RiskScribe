"""Shared readers for frozen evaluation run records."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RECORDS = ROOT / "data" / "run_records" / "chart30"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def case_directories(records_dir: Path) -> Iterator[Path]:
    cases = records_dir / "cases"
    if not cases.is_dir():
        raise FileNotFoundError(f"Missing case directory: {cases}")
    yield from sorted(path for path in cases.iterdir() if path.is_dir())


def get_path(value: Any, *keys: str, default: Any = None) -> Any:
    current = value
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
    return current


def write_markdown_table(
    rows: list[dict[str, Any]],
    columns: list[str],
) -> str:
    def display(value: Any) -> str:
        if isinstance(value, float):
            return f"{value:.4f}"
        if value is None:
            return ""
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    lines.extend(
        "| " + " | ".join(display(row.get(column)) for column in columns) + " |"
        for row in rows
    )
    return "\n".join(lines)
