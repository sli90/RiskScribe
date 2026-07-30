#!/usr/bin/env python
"""Export literal prompts and index dynamic prompt builders from source."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "src" / "clearvis"
EXPORT_DIR = Path(__file__).resolve().parent / "exported"


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def source_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def assignment_name(node: ast.Assign | ast.AnnAssign) -> str | None:
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    if len(targets) != 1 or not isinstance(targets[0], ast.Name):
        return None
    return targets[0].id


def scan_module(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    literals: list[dict[str, Any]] = []
    builders: list[dict[str, Any]] = []
    relative = path.relative_to(ROOT).as_posix()
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            name = assignment_name(node)
            value_node = node.value
            if (
                name
                and "PROMPT" in name
                and isinstance(value_node, ast.Constant)
                and isinstance(value_node.value, str)
                and len(value_node.value.strip()) >= 80
            ):
                prompt = value_node.value.strip() + "\n"
                output_name = f"{slug(path.stem)}__{slug(name)}.txt"
                literals.append(
                    {
                        "kind": "literal",
                        "name": name,
                        "source_file": relative,
                        "source_line": node.lineno,
                        "export_file": f"exported/{output_name}",
                        "sha256": source_sha256(prompt),
                        "text": prompt,
                    }
                )
        elif (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and "prompt" in node.name.lower()
        ):
            builders.append(
                {
                    "kind": "dynamic_builder",
                    "name": node.name,
                    "source_file": relative,
                    "source_line": node.lineno,
                    "export_file": None,
                    "sha256": None,
                }
            )
    return literals, builders


def main() -> None:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    for path in sorted(SOURCE_ROOT.rglob("*.py")):
        literals, builders = scan_module(path)
        for record in literals:
            target = Path(__file__).resolve().parent / str(record["export_file"])
            target.write_text(record.pop("text"), encoding="utf-8")
        records.extend(literals)
        records.extend(builders)
    manifest = {
        "schema": "riskscribe_prompt_manifest_v1",
        "source_root": "src/clearvis",
        "literal_prompt_count": sum(
            record["kind"] == "literal" for record in records
        ),
        "dynamic_builder_count": sum(
            record["kind"] == "dynamic_builder" for record in records
        ),
        "records": records,
    }
    manifest_path = Path(__file__).resolve().parent / "prompt_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )
    print(
        f"Exported {manifest['literal_prompt_count']} literal prompts and "
        f"indexed {manifest['dynamic_builder_count']} dynamic builders."
    )


if __name__ == "__main__":
    main()
