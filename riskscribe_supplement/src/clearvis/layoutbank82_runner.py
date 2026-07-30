"""Run the 82 filename-matched LayoutBank cases with immutable OCR content.

This runner is intentionally separate from the normal data-retrieval pipeline.
The benchmark inputs describe existing infographics, so their exact OCR blocks
are the source of truth. The input filename selects the corresponding held-out
LayoutBank document; the selected document is never substituted.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import shutil
import subprocess
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from .paths import LAYOUTBANK_DATA_DIR, OUTPUTS_DIR, REPOSITORY_ROOT, portable_path
from .phase3_step2_story_spec import compile_target_profile, compute_layoutbank_stats
from .phase3_step45_visual_role_tagger import build_phase3_step45
from .phase3_step5_scaffold_binding import build_phase3_step5
from .phase4_contract import sha256_file, sha256_json
from .phase4_decoration_llm import load_nearest_env
from .phase4_design_plate import BACKGROUND_ONLY_DESIGN_PLATE_PROFILE
from .phase4_image_generation import DEFAULT_IMAGE_MODEL
from .phase4_layout_preflight import audit_bound_layout
from .phase4_renderer import render_phase4_from_files
from .phase5_background_media_review import (
    DEFAULT_CLAUDE_VISUAL_MODEL,
    DEFAULT_GEMINI_SEMANTIC_MODEL,
    DEFAULT_OPENAI_REVISION_MODEL,
    run_background_media_review,
)
from .phase5_multi_agent_revision import render_png, visible_svg_text


DEFAULT_INPUT_DIR = (
    REPOSITORY_ROOT / "data" / "cases" / "layoutbank82" / "requirements"
)
DEFAULT_LAYOUTBANK_ROOT = REPOSITORY_ROOT / "data" / "raw" / "layoutbank_assets"
DEFAULT_OUTPUT_DIR = OUTPUTS_DIR / "new_82_multiagent"
DEFAULT_CONTENT_MODEL = "gpt-5.6-sol"
DEFAULT_DECORATION_MODEL = "gpt-5.6-sol"
RUNNER_VERSION = "1.1.1"
CONTENT_PROMPT_VERSION = "layoutbank82_exact_ocr_selection_v2"
TERMINAL_STATUSES = {
    "approved",
    "revised_approved",
    "revised_upstream_required",
    "revision_exhausted",
    "upstream_required",
    "human_review_required",
    "needs_human",
    "checks_failed",
    "checks_passed",
    "phase4_compaction_required",
    "mutable_revision_recommended",
    "revision_incomplete",
    "rendered",
}
WHITESPACE_REASON_PREFIXES = (
    "largest interior vertical gap ",
    "largest empty interior rectangle occupies ",
    "non-footer content uses only ",
)
NUMBER_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])(?:[$€£]\s*)?\d[\d,.]*"
    r"(?:\s?(?:%|\+|[KMBkmb](?![A-Za-z])|million\b|billion\b|mph\b|"
    r"mi\b|miles?\b|years?\b|days?\b|hours?\b|hrs?\b|minutes?\b|"
    r"mins?\b|inches?\b|in\b|feet\b|ft\b|cm\b|mm\b))?",
    re.I,
)
URL_PATTERN = re.compile(r"(?:https?://|www\.|\.gov\b|\.org\b|\.com\b)", re.I)
SOURCE_PATTERN = re.compile(
    r"\b(?:source|sources|fema|noaa|cdc|weather\.gov|ready\.gov|copyright)\b",
    re.I,
)
STATISTICAL_REQUIREMENT_TERMS = {
    "amount",
    "amounts",
    "claim",
    "claims",
    "cost",
    "costs",
    "count",
    "counts",
    "damage",
    "damages",
    "mile",
    "miles",
    "number",
    "numbers",
    "percent",
    "percentage",
    "prevalence",
    "rate",
    "rates",
    "reach",
    "statistic",
    "statistics",
    "total",
    "totals",
    "value",
    "values",
}
CONTENT_STOPWORDS = {
    "about",
    "after",
    "also",
    "and",
    "are",
    "before",
    "between",
    "could",
    "each",
    "for",
    "from",
    "have",
    "including",
    "into",
    "major",
    "more",
    "other",
    "over",
    "should",
    "that",
    "the",
    "their",
    "these",
    "this",
    "through",
    "under",
    "using",
    "what",
    "when",
    "where",
    "which",
    "while",
    "with",
}
REQUIREMENT_ASPECTS = (
    (
        "claims",
        {"claim", "claims", "damage", "damages"},
        {"claim", "claims"},
    ),
    (
        "mapping",
        {"map", "mapped", "mapping", "maps"},
        {"hazard", "map", "mapped", "mapping", "maps"},
    ),
    (
        "mitigation",
        {"mitigation", "mitigate"},
        {"mitigation", "mitigate", "reduce", "reduces", "reduced"},
    ),
    (
        "reach",
        {"nationwide", "reach", "regions", "communities", "policyholders"},
        {
            "communities",
            "nation",
            "nationwide",
            "policyholders",
            "region",
            "regions",
        },
    ),
    (
        "future",
        {"future", "goal", "goals", "priorities", "priority"},
        {"future", "goal", "goals", "priorities", "priority"},
    ),
    (
        "history",
        {"history", "milestone", "milestones", "timeline"},
        {"history", "launch", "launched", "milestone", "milestones", "timeline"},
    ),
    (
        "prepare",
        {"preparar", "preparation", "prepare", "preparing"},
        {"descongele", "preparar", "preparation", "prepare"},
    ),
    (
        "pack",
        {"empacar", "pack", "packing"},
        {"empaque", "empacar", "hielera", "pack", "packing"},
    ),
    (
        "clean",
        {"clean", "cleaning", "limpiar", "limpieza"},
        {
            "clean",
            "cleaning",
            "desinfectante",
            "desinfectar",
            "limpiar",
            "limpieza",
            "limpio",
            "profunda",
        },
    ),
    (
        "personal_hygiene",
        {"higiene", "hygiene"},
        {"higiene", "jabon", "lavate", "manos"},
    ),
    (
        "cook",
        {"cocinar", "cook", "cooking"},
        {"cocinar", "cocine", "cook", "cooking", "temperatura"},
    ),
    (
        "timing",
        {"controlar", "time", "timing", "tiempo"},
        {"horas", "time", "timing", "tiempo", "zona"},
    ),
    (
        "coverage",
        {"cover", "coverage", "covered", "covers", "policies", "policy"},
        {"cover", "coverage", "covered", "covers", "policies", "policy"},
    ),
    (
        "exclusions",
        {"exclude", "excluded", "excludes", "exclusion", "exclusions"},
        {"exclude", "excluded", "excludes", "exclusion", "not"},
    ),
    (
        "market_trends",
        {"market", "markets", "trend", "trends"},
        {"landscape", "market", "markets", "premium", "rates", "residents"},
    ),
    (
        "barriers",
        {"barrier", "barriers", "gap"},
        {"deductibles", "gap", "premiums", "unaffordable", "unattainable"},
    ),
    (
        "stages",
        {"stage", "stages"},
        {"analysis", "data", "discuss", "mapping", "plan", "stage", "stages"},
    ),
    (
        "community_actions",
        {"action", "actions", "community", "responsibilities", "responsibility"},
        {"action", "actions", "community", "local", "responsibilities", "roles"},
    ),
    (
        "residual_risk",
        {"reduce", "residual"},
        {"mitigate", "reduce", "reduction", "residual", "risk"},
    ),
    (
        "teenage_childbearing",
        {"childbearing", "teenage"},
        {"birth", "births", "childbearing", "females", "teenage"},
    ),
    (
        "tobacco",
        {"tobacco"},
        {"cigarettes", "smoking", "tobacco"},
    ),
    (
        "suicide",
        {"suicide"},
        {"suicide"},
    ),
    (
        "obesity",
        {"obesity"},
        {"bmi", "obesity", "prevalence"},
    ),
    (
        "prevalence",
        {"prevalence"},
        {"estimated", "prevalence", "report"},
    ),
    (
        "risk",
        {"risk", "risks"},
        {"greatest", "injury", "risk", "risks"},
    ),
    (
        "causes",
        {"cause", "causes"},
        {
            "cancer",
            "cause",
            "causes",
            "gastroesophageal",
            "growths",
            "heartburn",
            "infections",
            "misuse",
            "neurological",
            "overuse",
            "psychological",
            "reflux",
            "respiratory",
            "stress",
            "trauma",
        },
    ),
    (
        "warning_signs",
        {"sign", "signs", "warning", "warnings"},
        {
            "clearing",
            "deeper",
            "effort",
            "high",
            "hoarse",
            "lost",
            "notes",
            "raspy",
            "raw",
            "strained",
            "throat",
            "talk",
        },
    ),
    (
        "research",
        {"research"},
        {"nidcd", "research", "researchers"},
    ),
    (
        "care_guidance",
        {"care", "care-seeking", "guidance", "protect", "protection"},
        {
            "avoid",
            "care",
            "consider",
            "pathologist",
            "protect",
            "protection",
            "provider",
            "rest",
            "therapy",
            "treat",
            "water",
            "wisely",
        },
    ),
    (
        "voice_protection",
        {"protect", "protection", "voice-protection"},
        {"avoid", "protect", "rest", "water", "wisely"},
    ),
    (
        "care_seeking",
        {"care-seeking"},
        {"consider", "pathologist", "provider", "therapy", "treat"},
    ),
    (
        "protective_equipment",
        {"equipment", "protective"},
        {"boots", "equipment", "gloves", "goggles", "protective", "respirator"},
    ),
    (
        "electrical_safety",
        {"electricidad", "electrical", "electricity", "electrocution"},
        {
            "cables",
            "electricidad",
            "electrical",
            "electricity",
            "electrodomesticos",
            "electrocution",
            "shock",
        },
    ),
    (
        "generator_safety",
        {"generator", "generators"},
        {"generator", "generators"},
    ),
    (
        "inspector_cooperation",
        {"cooperate", "cooperation", "inspector", "inspectors"},
        {"cooperate", "cooperation", "inspector", "inspectors"},
    ),
    (
        "vulnerable_people",
        {"asistencia", "vulnerable", "vulnerables"},
        {
            "discapacidad",
            "enfermedad",
            "mayores",
            "personas",
            "vulnerable",
            "vulnerables",
        },
    ),
    (
        "safe_water",
        {"agua"},
        {
            "agua",
            "bebida",
            "potable",
            "segura",
            "seguros",
            "water",
        },
    ),
    (
        "safe_food",
        {"alimentos"},
        {"alimentos", "bebidas", "comida", "desecha", "desechar", "desecho"},
    ),
    (
        "movement_safety",
        {"desplazamiento", "desplazarte"},
        {"anegadas", "bajate", "botas", "calzado", "zona", "zonas"},
    ),
    (
        "food_assessment",
        {"assess", "contaminated", "discard"},
        {"assess", "contaminated", "discard", "suspect"},
    ),
    (
        "audience_communication",
        {"customers", "inform", "staff"},
        {"customers", "inform", "staff"},
    ),
    (
        "home_setting",
        {"home"},
        {"home", "kitchen"},
    ),
    (
        "lunch_setting",
        {"lunch"},
        {"cafeteria", "lunch"},
    ),
    (
        "restaurant_setting",
        {"restaurant", "restaurants"},
        {"restaurant", "restaurants"},
    ),
    (
        "supermarket_setting",
        {"supermarket", "supermarkets"},
        {"supermarket", "supermarkets"},
    ),
    (
        "storm_definition",
        {"defined", "definition"},
        {"defines", "gusts", "hail", "tornado"},
    ),
    (
        "thunderstorm_hazards",
        {"flooding", "lightning"},
        {"flooding", "lightning"},
    ),
)
WRITE_LOCK = threading.Lock()


class ContentGroup(BaseModel):
    """A group of exact OCR blocks selected without rewriting."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["title", "key_text", "key_stat", "supporting", "source"]
    priority: Literal["core", "supporting"]
    reading_orders: list[int] = Field(min_length=1, max_length=4)
    reason: str = Field(min_length=8, max_length=240)


class ContentSelection(BaseModel):
    """Structured LLM output containing IDs only, never replacement copy."""

    model_config = ConfigDict(extra="forbid")

    groups: list[ContentGroup] = Field(min_length=2, max_length=8)
    visual_emphasis: Literal["figure", "text"]
    theme_keywords: list[str] = Field(min_length=3, max_length=6)


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return payload


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _write_csv(
    path: Path,
    rows: list[dict[str, Any]],
    fields: list[str],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _normalized_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _comparison_text(value: Any) -> str:
    text = _normalized_text(value).casefold()
    return re.sub(r"\s+([,.:;!?%])", r"\1", text)


def _tokens(value: Any) -> set[str]:
    return {
        token.casefold()
        for token in re.findall(r"[A-Za-z][A-Za-z-]{2,}", str(value or ""))
        if token.casefold() not in CONTENT_STOPWORDS
    }


def _numbers(value: Any) -> list[str]:
    return [
        re.sub(r"\s+", "", item)
        for item in NUMBER_PATTERN.findall(_normalized_text(value))
        if any(char.isdigit() for char in item)
    ]


def _is_incidental_number_text(value: Any) -> bool:
    text = _normalized_text(value)
    return bool(
        re.fullmatch(r"(?:page|region)\s+\d{1,3}", text, re.I)
        or re.fullmatch(r"\d{1,2}\.?", text)
    )


def _is_identifier_text(value: Any) -> bool:
    compact = re.sub(r"\s+", "", _normalized_text(value))
    return bool(
        re.fullmatch(r"[A-Za-z]{0,6}\d{4,}[-_/][A-Za-z0-9-]+", compact)
        or re.fullmatch(r"\d{5,}-?[A-Za-z]{0,4}", compact)
        or re.fullmatch(r"[A-Za-z]{1,6}-\d{4,}[A-Za-z0-9-]*", compact)
    )


def _is_statistical_text(value: Any) -> bool:
    text = _normalized_text(value)
    numbers = _numbers(text)
    if (
        not numbers
        or _is_identifier_text(text)
        or _is_incidental_number_text(text)
        or URL_PATTERN.search(text)
    ):
        return False
    if len(numbers) == 1 and re.fullmatch(r"(?:19|20)\d{2}", numbers[0]):
        return False
    return True


def _is_source_text(value: Any) -> bool:
    text = _normalized_text(value)
    if not text:
        return False
    if URL_PATTERN.search(text):
        return True
    if re.search(
        r"\b(?:doi:|et al\.|lancet|laryngoscope|disabil health j)\b",
        text,
        re.I,
    ):
        return True
    if re.match(r"^(?:source|sources|copyright)\b", text, re.I):
        return True
    return bool(
        len(text) <= 80
        and len(_tokens(text)) <= 6
        and SOURCE_PATTERN.search(text)
    )


def _is_repeated_logo_text(
    value: Any,
    lookup: dict[int, str],
) -> bool:
    text = _normalized_text(value)
    if not text or len(text) > 90 or text != text.upper():
        return False
    normalized = _comparison_text(text)
    return sum(_comparison_text(item) == normalized for item in lookup.values()) > 1


def _requires_statistical_content(mapping: dict[str, Any]) -> bool:
    requirement = _normalized_text(mapping.get("requirement"))
    return bool(
        any(char.isdigit() for char in requirement)
        or _tokens(requirement) & STATISTICAL_REQUIREMENT_TERMS
    )


def _selection_capacity(
    mapping: dict[str, Any],
    base_capacity: int,
) -> int:
    requirement = _normalized_text(mapping.get("requirement"))
    if re.search(
        r"\b(?:each|every|all)(?:\s+\w+){0,2}\s+"
        r"(?:level|levels|category|categories)\b",
        requirement,
        re.I,
    ):
        return max(base_capacity, 1100)
    requirement_tokens = _tokens(requirement)
    active_aspect_count = sum(
        bool(requirement_tokens & triggers)
        for _, triggers, _ in REQUIREMENT_ASPECTS
        if triggers
    )
    if active_aspect_count >= 5:
        return max(base_capacity, 900)
    return base_capacity


def _safe_theme_keywords(
    selection: ContentSelection,
    mapping: dict[str, Any],
) -> list[str]:
    keywords: list[str] = []

    def add(value: Any) -> None:
        text = _normalized_text(value).strip(" ,.;:")
        if (
            3 <= len(text) <= 48
            and "\n" not in text
            and text.casefold() not in {item.casefold() for item in keywords}
        ):
            keywords.append(text)

    for keyword in selection.theme_keywords:
        add(keyword)
    requirement_tokens = _tokens(mapping["requirement"])
    for name, triggers, _ in REQUIREMENT_ASPECTS:
        if requirement_tokens & triggers:
            add(name)
    for token in re.findall(
        r"[A-Za-z][A-Za-z-]{2,}",
        mapping["requirement"],
    ):
        if token.casefold() not in CONTENT_STOPWORDS:
            add(token)
    for fallback in ("public information", "editorial", "clear communication"):
        add(fallback)
    return keywords[:6]


def _asset_stem(name: str) -> str:
    return Path(name).stem.casefold()


def _response_usage(response: Any) -> dict[str, Any] | None:
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    if hasattr(usage, "model_dump"):
        return usage.model_dump(mode="json")
    return {
        key: value
        for key, value in vars(usage).items()
        if not key.startswith("_")
    }


def build_case_mappings(
    input_dir: Path,
    layoutbank_root: Path,
    catalog_path: Path,
) -> list[dict[str, Any]]:
    """Map the 82 JSON stems one-to-one to test LayoutBank documents."""

    inputs = sorted(input_dir.glob("*.json"), key=lambda path: path.name.casefold())
    test_rows = [
        row for row in _read_csv(catalog_path) if str(row.get("split")) == "test"
    ]
    by_stem: dict[str, list[dict[str, str]]] = {}
    for row in test_rows:
        by_stem.setdefault(_asset_stem(str(row.get("name") or "")), []).append(row)

    mappings: list[dict[str, Any]] = []
    for index, input_path in enumerate(inputs, start=1):
        payload = _read_json(input_path)
        matches = by_stem.get(input_path.stem.casefold()) or []
        if len(matches) != 1:
            raise ValueError(
                f"Expected one test layout for {input_path.name}; found {len(matches)}"
            )
        row = matches[0]
        source_name = str(payload.get("source_file") or "")
        if source_name != str(row.get("name") or ""):
            raise ValueError(
                f"{input_path.name} source_file does not match catalog asset "
                f"{row.get('name')}"
            )
        blocks = payload.get("text_blocks") or []
        orders = [int(block.get("reading_order")) for block in blocks]
        if not blocks or len(set(orders)) != len(orders):
            raise ValueError(f"{input_path.name} has invalid OCR reading orders")
        if any(not _normalized_text(block.get("text")) for block in blocks):
            raise ValueError(f"{input_path.name} contains an empty OCR block")
        full_text = str(payload.get("full_text") or "")
        if any(str(block.get("text") or "") not in full_text for block in blocks):
            raise ValueError(
                f"{input_path.name} full_text does not contain every OCR block"
            )
        original_path = layoutbank_root / str(row.get("asset_relative_path") or "")
        if not original_path.exists():
            raise FileNotFoundError(original_path)
        mappings.append(
            {
                "case_id": f"case_{index:03d}",
                "stem": input_path.stem,
                "input_path": input_path,
                "input_sha256": sha256_file(input_path),
                "source_payload": payload,
                "requirement": _normalized_text(payload.get("requirement")),
                "source_file": source_name,
                "original_path": original_path,
                "document_id": str(row["document_id"]),
                "framework_id": str(row["framework_id"]),
                "variant_id_within_framework": str(
                    row["variant_id_within_framework"]
                ),
                "variant_label": row.get("variant_label"),
                "framework_variant": row.get("framework_variant"),
            }
        )

    if len(inputs) != 82 or len(test_rows) != 82 or len(mappings) != 82:
        raise ValueError(
            "The benchmark requires exactly 82 JSON inputs and 82 test layouts "
            f"(inputs={len(inputs)}, test_layouts={len(test_rows)}, "
            f"mappings={len(mappings)})"
        )
    if len({mapping["document_id"] for mapping in mappings}) != 82:
        raise ValueError("Filename mapping is not one-to-one")
    return mappings


def _derived_region_row(
    source_row: dict[str, str],
    *,
    block_index: int,
    region_type: str,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> dict[str, str]:
    row = dict(source_row)
    width = max(0.0, x2 - x1)
    height = max(0.0, y2 - y1)
    row.update(
        {
            "block_index": str(block_index),
            "type": region_type,
            "score": "1.0",
            "x1_norm": f"{x1:.9f}",
            "y1_norm": f"{y1:.9f}",
            "x2_norm": f"{x2:.9f}",
            "y2_norm": f"{y2:.9f}",
            "cx_norm": f"{(x1 + x2) / 2.0:.9f}",
            "cy_norm": f"{(y1 + y2) / 2.0:.9f}",
            "area_fraction": f"{width * height:.9f}",
            "primary_cell": "",
            "coverage_cells": "",
            "coverage_vector_2x3": "",
        }
    )
    return row


def write_page_zero_block_catalog(
    source: Path,
    destination: Path,
    *,
    required_document_ids: set[str],
) -> tuple[Path, list[dict[str, Any]]]:
    """Create a page-0 view and repair extractor-only text-region omissions.

    A source visual container is not moved. When MinerU extracted fewer than two
    text regions, one or two reading regions are derived inside that container.
    The derivation is recorded and is used only for filename-matched documents
    in this benchmark.
    """

    rows = _read_csv(source)
    page_zero = [row for row in rows if int(float(row.get("page_index") or 0)) == 0]
    if not page_zero:
        raise ValueError("The LayoutBank block catalog has no page-0 rows")
    text_types = {
        "text",
        "paragraph_title",
        "doc_title",
        "figure_title",
        "aside_text",
        "number",
        "display_formula",
        "footer",
        "vision_footnote",
    }
    by_document: dict[str, list[dict[str, str]]] = {}
    for row in page_zero:
        by_document.setdefault(str(row.get("document_id") or ""), []).append(row)
    derivations: list[dict[str, Any]] = []
    added: list[dict[str, str]] = []
    for document_id in sorted(required_document_ids):
        document_rows = by_document.get(document_id) or []
        text_rows = [
            row
            for row in document_rows
            if str(row.get("type") or "").casefold() in text_types
        ]
        if len(text_rows) >= 2 or not document_rows:
            continue
        container = max(
            document_rows,
            key=lambda row: float(row.get("area_fraction") or 0.0),
        )
        cx1 = float(container.get("x1_norm") or 0.0)
        cy1 = float(container.get("y1_norm") or 0.0)
        cx2 = float(container.get("x2_norm") or 1.0)
        cy2 = float(container.get("y2_norm") or 1.0)
        width = max(0.05, cx2 - cx1)
        height = max(0.05, cy2 - cy1)
        next_index = (
            max(int(float(row.get("block_index") or 0)) for row in document_rows)
            + 1000
        )
        derived_rows: list[dict[str, str]] = []
        if not text_rows:
            derived_rows.append(
                _derived_region_row(
                    container,
                    block_index=next_index,
                    region_type="doc_title",
                    x1=cx1 + 0.06 * width,
                    y1=cy1 + 0.05 * height,
                    x2=cx2 - 0.06 * width,
                    y2=cy1 + 0.22 * height,
                )
            )
            next_index += 1
            body_x1 = cx1 + 0.06 * width
            body_y1 = cy1 + 0.27 * height
        else:
            body_x1 = cx1 + 0.54 * width
            body_y1 = cy1 + 0.08 * height
        derived_rows.append(
            _derived_region_row(
                container,
                block_index=next_index,
                region_type="text",
                x1=body_x1,
                y1=body_y1,
                x2=cx2 - 0.06 * width,
                y2=cy2 - 0.07 * height,
            )
        )
        added.extend(derived_rows)
        derivations.append(
            {
                "document_id": document_id,
                "method": (
                    "source_visual_container_internal_reading_regions_v1"
                ),
                "reason": (
                    "MinerU extracted fewer than two usable text regions from "
                    "the filename-matched source page."
                ),
                "source_container": {
                    "block_index": int(float(container.get("block_index") or 0)),
                    "type": container.get("type"),
                    "bbox_norm": {
                        "x1": cx1,
                        "y1": cy1,
                        "x2": cx2,
                        "y2": cy2,
                    },
                },
                "derived_regions": [
                    {
                        "block_index": int(row["block_index"]),
                        "type": row["type"],
                        "bbox_norm": {
                            "x1": float(row["x1_norm"]),
                            "y1": float(row["y1_norm"]),
                            "x2": float(row["x2_norm"]),
                            "y2": float(row["y2_norm"]),
                        },
                    }
                    for row in derived_rows
                ],
                "selected_document_changed": False,
                "canvas_changed": False,
                "source_region_order_changed": False,
            }
        )
    page_zero.extend(added)
    page_zero.sort(
        key=lambda row: (
            str(row.get("document_id") or ""),
            int(float(row.get("block_index") or 0)),
        )
    )
    _write_csv(destination, page_zero, list(page_zero[0]))
    return destination, derivations


def _block_lookup(payload: dict[str, Any]) -> dict[int, str]:
    return {
        int(block["reading_order"]): _normalized_text(block.get("text"))
        for block in payload.get("text_blocks") or []
    }


def _group_text(group: dict[str, Any], lookup: dict[int, str]) -> str:
    return " ".join(lookup[order] for order in group["reading_orders"])


def _group_display_segments(
    group: dict[str, Any],
    payload: dict[str, Any],
) -> list[str]:
    if len(group["reading_orders"]) != 1:
        lookup = _block_lookup(payload)
        parts = [lookup[order] for order in group["reading_orders"]]
        if (
            2 <= len(parts) <= 6
            and all(len(part) >= 12 for part in parts)
            and all(len(part.split()) >= 3 for part in parts)
        ):
            return parts
        return [_group_text(group, lookup)]
    order = group["reading_orders"][0]
    block = next(
        (
            item
            for item in payload.get("text_blocks") or []
            if int(item["reading_order"]) == order
        ),
        None,
    )
    if not block:
        return [_group_text(group, _block_lookup(payload))]
    lines = [
        _normalized_text(line)
        for line in str(block.get("text") or "").splitlines()
        if _normalized_text(line)
    ]
    if (
        2 <= len(lines) <= 6
        and all(10 <= len(line) <= 120 for line in lines)
        and all(
            next((char for char in line if char.isalpha()), "").isupper()
            for line in lines
        )
    ):
        return lines
    return [_group_text(group, _block_lookup(payload))]


def _selection_payload(
    mapping: dict[str, Any],
    *,
    max_total_chars: int,
) -> dict[str, Any]:
    payload = mapping["source_payload"]
    blocks = [
        {
            "reading_order": int(block["reading_order"]),
            "text": _normalized_text(block.get("text")),
            "contains_statistical_value": _is_statistical_text(
                block.get("text")
            ),
        }
        for block in payload.get("text_blocks") or []
    ]
    eligible_non_source = sum(
        not _is_source_text(block["text"]) for block in blocks
    )
    minimum_core_non_title = 1 if eligible_non_source <= 2 else 2
    return {
        "requirement": mapping["requirement"],
        "source_file": mapping["source_file"],
        "ocr_blocks": blocks,
        "selection_contract": {
            "return_reading_order_ids_only": True,
            "copy_rewriting_allowed": False,
            "exactly_one_title_group": True,
            "core_non_title_group_range": [minimum_core_non_title, 7],
            "supporting_group_range": [0, 2],
            "source_group_range": [0, 1],
            "maximum_ids_per_group": 4,
            "maximum_total_selected_characters": max_total_chars,
            "key_statistics_policy": (
                "When the original contains statistics central to the requirement, "
                "select the most important values together with their adjacent labels "
                "as key_stat core groups. When the requirement names quantitative "
                "aspects such as claims, reach, mapping, or totals, represent each "
                "requested aspect that has an OCR block when capacity allows. Do not "
                "try to retain every table cell."
            ),
            "instruction_policy": (
                "For safety or guidance infographics, select the main actionable or "
                "warning blocks as core key_text groups."
            ),
            "noise_policy": (
                "Do not select navigation, duplicate OCR, standalone logos, or legal "
                "boilerplate. Select a source only when it is useful attribution."
            ),
        },
    }


def _validate_selection(
    selection: ContentSelection,
    mapping: dict[str, Any],
    *,
    max_total_chars: int,
) -> list[str]:
    lookup = _block_lookup(mapping["source_payload"])
    groups = [group.model_dump(mode="json") for group in selection.groups]
    errors: list[str] = []
    titles = [group for group in groups if group["role"] == "title"]
    if len(titles) != 1:
        errors.append("exactly one title group is required")
    core_non_title = [
        group
        for group in groups
        if group["role"] != "title" and group["priority"] == "core"
    ]
    eligible_non_source = sum(
        not _is_source_text(text) for text in lookup.values()
    )
    minimum_core_non_title = 1 if eligible_non_source <= 2 else 2
    if not minimum_core_non_title <= len(core_non_title) <= 7:
        errors.append(
            f"{minimum_core_non_title} to seven core non-title groups are required"
        )
    used: list[int] = []
    for group in groups:
        for order in group["reading_orders"]:
            if order not in lookup:
                errors.append(f"unknown reading_order {order}")
            used.append(order)
        if group["role"] == "source" and group["priority"] != "supporting":
            errors.append("source groups must be supporting")
    if len(used) != len(set(used)):
        errors.append("reading_order IDs cannot be reused")
    total_chars = sum(
        len(_group_text(group, lookup))
        for group in groups
        if all(order in lookup for order in group["reading_orders"])
    )
    if total_chars > max_total_chars:
        errors.append(
            f"selected text uses {total_chars} characters; maximum is {max_total_chars}"
        )
    numeric_source = any(
        _is_statistical_text(block.get("text"))
        and not _is_source_text(block.get("text"))
        for block in mapping["source_payload"].get("text_blocks") or []
    )
    selected_statistic = any(
        _is_statistical_text(_group_text(group, lookup))
        for group in groups
        if all(order in lookup for order in group["reading_orders"])
    )
    if (
        numeric_source
        and _requires_statistical_content(mapping)
        and not selected_statistic
    ):
        errors.append(
            "a quantitative requirement requires at least one retained statistic"
        )
    return errors


def _compact_selection_to_capacity(
    selection: ContentSelection,
    mapping: dict[str, Any],
    *,
    max_total_chars: int,
) -> tuple[ContentSelection, dict[str, Any] | None]:
    """Prune only OCR-ID groups when model output exceeds layout capacity."""

    lookup = _block_lookup(mapping["source_payload"])
    original_groups = [
        group.model_dump(mode="json") for group in selection.groups
    ]
    original_chars = sum(
        len(_group_text(group, lookup)) for group in original_groups
    )
    requirement_tokens = _tokens(mapping["requirement"])
    aspect_definitions = list(REQUIREMENT_ASPECTS)
    multi_level_requirement = bool(
        re.search(
            r"\b(?:each|every|all)(?:\s+\w+){0,2}\s+"
            r"(?:level|levels|category|categories)\b",
            mapping["requirement"],
            re.I,
        )
    )
    if multi_level_requirement:
        level_terms = (
            ("level_none", {"label"}),
            ("level_marginal", {"marginal", "mrgl"}),
            ("level_slight", {"slgt", "slight"}),
            ("level_enhanced", {"enhanced", "enh"}),
            ("level_moderate", {"moderate", "mdt"}),
            ("level_high", {"high"}),
        )
        source_tokens = set().union(*[_tokens(text) for text in lookup.values()])
        for name, content_terms in level_terms:
            if source_tokens & content_terms:
                aspect_definitions.append((name, set(), content_terms))
    active_aspects = {
        name
        for name, triggers, _ in aspect_definitions
        if requirement_tokens & triggers
    }
    active_aspects.update(
        name
        for name, triggers, _ in aspect_definitions
        if not triggers
    )
    if multi_level_requirement:
        active_aspects.discard("risk")
    selected_texts = [
        _group_text(group, lookup)
        for group in original_groups
        if group["role"] != "source"
    ]

    def selected_text_covers(
        name: str,
        content_terms: set[str],
        text: str,
    ) -> bool:
        term_hits = _tokens(text) & content_terms
        if not term_hits:
            return False
        if (
            name == "claims"
            and _requires_statistical_content(mapping)
            and not _is_statistical_text(text)
        ):
            return False
        if name == "causes" and (
            len(term_hits) < 2 or len(text) < 30
        ):
            return False
        if name == "warning_signs" and len(term_hits) < 2:
            return False
        if name == "care_guidance" and not (
            _tokens(text)
            & {
                "avoid",
                "care",
                "consider",
                "pathologist",
                "protect",
                "protection",
                "provider",
                "rest",
                "treat",
                "water",
                "wisely",
            }
        ):
            return False
        if name == "care_seeking" and not (
            _tokens(text) & {"consider", "pathologist", "provider", "treat"}
        ):
            return False
        if name == "audience_communication" and not (
            "tip" in _tokens(text)
            and _tokens(text) & {"customers", "inform", "staff"}
        ):
            return False
        if name == "storm_definition" and len(term_hits) < 2:
            return False
        if name.startswith("level_"):
            if name == "level_none":
                return bool(
                    term_hits
                    and {"expected", "storms"} <= _tokens(text)
                )
            occurrence_terms = {"expected", "likely", "possible"}
            detail_terms = {
                "duration",
                "intense",
                "intensity",
                "long-lived",
                "persistent",
                "short-lived",
            }
            text_tokens = _tokens(text)
            return bool(
                term_hits
                and text_tokens & occurrence_terms
                and text_tokens & detail_terms
            )
        return True

    uncovered_aspects = {
        name
        for name, _, content_terms in aspect_definitions
        if name in active_aspects
        and not any(
            selected_text_covers(name, content_terms, text)
            for text in selected_texts
        )
    }
    refinement_needed = bool(uncovered_aspects) or any(
        (
            "?" in _group_text(group, lookup)
            or (
                len(_group_text(group, lookup)) <= 50
                and _group_text(group, lookup)
                == _group_text(group, lookup).upper()
            )
            or (
                _is_statistical_text(_group_text(group, lookup))
                and len(_group_text(group, lookup).split()) <= 3
            )
        )
        for group in original_groups
        if group["role"] not in {"title", "source"}
    )
    if (
        original_chars <= max_total_chars
        and not refinement_needed
        and not multi_level_requirement
    ):
        return selection, None

    title = next(
        (group for group in original_groups if group["role"] == "title"),
        None,
    )
    if not title:
        return selection, None
    if len(_group_text(title, lookup)) > max_total_chars:
        return selection, None

    candidates: dict[tuple[int, ...], dict[str, Any]] = {}
    sources: list[dict[str, Any]] = []
    for group in original_groups:
        if group is title:
            continue
        if group["role"] == "source":
            sources.append(group)
            continue
        variants = [group["reading_orders"]]
        if len(group["reading_orders"]) > 1:
            variants.extend([[order] for order in group["reading_orders"]])
        for orders in variants:
            key = tuple(orders)
            text = " ".join(lookup[order] for order in orders)
            if _is_source_text(text):
                sources.append(
                    {
                        **group,
                        "role": "source",
                        "priority": "supporting",
                        "reading_orders": list(orders),
                        "reason": (
                            "Deterministic capacity compaction classified this "
                            "exact OCR citation as source material."
                        ),
                    }
                )
                continue
            if (
                not text
                or _is_repeated_logo_text(text, lookup)
                or _is_incidental_number_text(text)
            ):
                continue
            candidate = {
                **group,
                "role": (
                    "key_stat"
                    if _is_statistical_text(text)
                    else "key_text"
                ),
                "reading_orders": list(orders),
                "priority": "core",
                "reason": (
                    "Deterministic capacity compaction retained this exact OCR "
                    "selection without rewriting it."
                ),
                "_text": text,
                "_tokens": _tokens(text),
                "_numeric": _is_statistical_text(text),
                "_heading_only": (
                    len(text) <= 50
                    and text == text.upper()
                    and not _is_statistical_text(text)
                ),
                "_semantic_statement": (
                    len(text.split()) >= 8
                    and any(mark in text for mark in (".", "!", ";"))
                    and "?" not in text
                ),
                "_question": "?" in text,
            }
            current = candidates.get(key)
            if current is None or len(text) < len(current["_text"]):
                candidates[key] = candidate

    active_content_terms = set().union(
        *[
            content_terms
            for name, _, content_terms in aspect_definitions
            if name in active_aspects
        ]
    ) if active_aspects else set()
    for order, text in lookup.items():
        key = (order,)
        if _is_source_text(text):
            if not any(
                source["reading_orders"] == [order]
                for source in sources
            ):
                sources.append(
                    {
                        "role": "source",
                        "priority": "supporting",
                        "reading_orders": [order],
                        "reason": (
                            "Deterministic capacity compaction retained this "
                            "exact original citation."
                        ),
                    }
                )
            continue
        if (
            key in candidates
            or order in title["reading_orders"]
            or _is_repeated_logo_text(text, lookup)
            or _is_incidental_number_text(text)
            or not 3 <= len(text) <= min(320, max_total_chars)
        ):
            continue
        text_tokens = _tokens(text)
        if not (
            text_tokens & requirement_tokens
            or text_tokens & active_content_terms
            or (
                _requires_statistical_content(mapping)
                and _is_statistical_text(text)
            )
        ):
            continue
        candidates[key] = {
            "role": "key_stat" if _is_statistical_text(text) else "key_text",
            "priority": "core",
            "reading_orders": [order],
            "reason": (
                "Deterministic capacity compaction supplemented the model's "
                "oversized groups with one exact OCR block."
            ),
            "_text": text,
            "_tokens": text_tokens,
            "_numeric": _is_statistical_text(text),
            "_heading_only": (
                len(text) <= 50
                and text == text.upper()
                and not _is_statistical_text(text)
            ),
            "_semantic_statement": (
                len(text.split()) >= 8
                and any(mark in text for mark in (".", "!", ";"))
                and "?" not in text
            ),
            "_question": "?" in text,
        }

    ordered = sorted(lookup)
    for start in range(len(ordered)):
        for size in range(2, 5):
            window = ordered[start : start + size]
            if len(window) != size:
                continue
            key = tuple(window)
            if (
                key in candidates
                or set(title["reading_orders"]) & set(window)
            ):
                continue
            texts = [lookup[order] for order in window]
            if any(_is_source_text(text) for text in texts):
                continue
            if any(_is_incidental_number_text(text) for text in texts):
                continue
            if multi_level_requirement:
                level_label_terms = {
                    "enh",
                    "enhanced",
                    "high",
                    "label",
                    "marginal",
                    "mdt",
                    "moderate",
                    "mrgl",
                    "slgt",
                    "slight",
                }
                if any(
                    _tokens(text) & level_label_terms
                    for text in texts[1:]
                ):
                    continue
            first_is_heading = (
                len(texts[0]) <= 60
                and texts[0] == texts[0].upper()
                and not _is_statistical_text(texts[0])
            )
            if (
                not first_is_heading
                and any(
                    len(text) <= 60
                    and text == text.upper()
                    and not _is_statistical_text(text)
                    for text in texts[1:]
                )
            ):
                continue
            text = " ".join(texts)
            if (
                not 3 <= len(text) <= min(320, max_total_chars)
                or _is_repeated_logo_text(text, lookup)
            ):
                continue
            text_tokens = _tokens(text)
            if not (
                text_tokens & requirement_tokens
                or text_tokens & active_content_terms
                or (
                    _requires_statistical_content(mapping)
                    and _is_statistical_text(text)
                )
            ):
                continue
            candidates[key] = {
                "role": (
                    "key_stat" if _is_statistical_text(text) else "key_text"
                ),
                "priority": "core",
                "reading_orders": window,
                "reason": (
                    "Deterministic capacity compaction retained a contiguous "
                    "exact-OCR heading-and-detail window."
                ),
                "_text": text,
                "_tokens": text_tokens,
                "_numeric": _is_statistical_text(text),
                "_heading_only": False,
                "_semantic_statement": (
                    len(text.split()) >= 8
                    and any(mark in text for mark in (".", "!", ";"))
                    and "?" not in text
                ),
                "_question": "?" in text,
            }

    selected = [title]
    selected_orders = set(title["reading_orders"])
    selected_chars = len(_group_text(title, lookup))
    covered_aspects: set[str] = set()
    available = list(candidates.values())

    def covers_aspect(
        candidate: dict[str, Any],
        name: str,
        content_terms: set[str],
    ) -> bool:
        term_hits = candidate["_tokens"] & content_terms
        if not term_hits:
            return False
        if (
            name == "claims"
            and _requires_statistical_content(mapping)
            and not candidate["_numeric"]
        ):
            return False
        if name == "causes" and (
            len(term_hits) < 2 or len(candidate["_text"]) < 30
        ):
            return False
        if name == "warning_signs" and len(term_hits) < 2:
            return False
        if name == "care_guidance" and not (
            candidate["_tokens"]
            & {
                "avoid",
                "care",
                "consider",
                "pathologist",
                "protect",
                "protection",
                "provider",
                "rest",
                "treat",
                "water",
                "wisely",
            }
        ):
            return False
        if name == "care_seeking" and not (
            candidate["_tokens"]
            & {"consider", "pathologist", "provider", "treat"}
        ):
            return False
        if name == "audience_communication" and not (
            "tip" in candidate["_tokens"]
            and candidate["_tokens"] & {"customers", "inform", "staff"}
        ):
            return False
        if name == "storm_definition" and len(term_hits) < 2:
            return False
        if name.startswith("level_"):
            if name == "level_none":
                return bool(
                    term_hits
                    and {"expected", "storms"} <= candidate["_tokens"]
                )
            occurrence_terms = {"expected", "likely", "possible"}
            detail_terms = {
                "duration",
                "intense",
                "intensity",
                "long-lived",
                "persistent",
                "short-lived",
            }
            return bool(
                term_hits
                and candidate["_tokens"] & occurrence_terms
                and candidate["_tokens"] & detail_terms
            )
        return True

    while available and len(selected) - 1 < 7:
        if (
            active_aspects
            and active_aspects <= covered_aspects
            and len(selected) - 1 >= 2
        ):
            break
        fitting = [
            candidate
            for candidate in available
            if not selected_orders & set(candidate["reading_orders"])
            and selected_chars + len(candidate["_text"]) <= max_total_chars
        ]
        if not fitting:
            break

        def score(candidate: dict[str, Any]) -> float:
            new_aspects = {
                name
                for name, _, content_terms in aspect_definitions
                if name in active_aspects
                and name not in covered_aspects
                and covers_aspect(candidate, name, content_terms)
            }
            overlap = len(candidate["_tokens"] & requirement_tokens)
            numeric_bonus = (
                9.0
                if candidate["_numeric"]
                and _requires_statistical_content(mapping)
                else 0.0
            )
            role_bonus = 5.0 if candidate["role"] == "key_stat" else 0.0
            context_bonus = min(
                max(0, len(candidate["reading_orders"]) - 1),
                2,
            ) * 2.0
            heading_penalty = 8.0 if candidate["_heading_only"] else 0.0
            statement_bonus = 28.0 if candidate["_semantic_statement"] else 0.0
            question_penalty = 10.0 if candidate["_question"] else 0.0
            base = (
                len(new_aspects) * 60.0
                + overlap * 7.0
                + numeric_bonus
                + role_bonus
                + context_bonus
                + statement_bonus
                + 2.0
                - heading_penalty
                - question_penalty
            )
            return base / (1.0 + len(candidate["_text"]) / 180.0)

        chosen = max(fitting, key=score)
        selected.append(
            {
                key: value
                for key, value in chosen.items()
                if not key.startswith("_")
            }
        )
        selected_orders.update(chosen["reading_orders"])
        selected_chars += len(chosen["_text"])
        for name, _, content_terms in aspect_definitions:
            if covers_aspect(chosen, name, content_terms):
                covered_aspects.add(name)
        available.remove(chosen)

    eligible_non_source = sum(
        not _is_source_text(text) for text in lookup.values()
    )
    minimum_core_non_title = 1 if eligible_non_source <= 2 else 2
    if (
        len(selected) - 1 < minimum_core_non_title
        and not (
            len(selected) > 1
            and active_aspects
            and active_aspects <= covered_aspects
        )
    ):
        return selection, None

    for source in sources:
        source_text = _group_text(source, lookup)
        if (
            len(selected) < 8
            and not selected_orders & set(source["reading_orders"])
            and selected_chars + len(source_text) <= max_total_chars
        ):
            selected.append(source)
            selected_chars += len(source_text)
            break
    selected.sort(
        key=lambda group: (
            0
            if group["role"] == "title"
            else 2
            if group["role"] == "source"
            else 1,
            min(group["reading_orders"]),
        )
    )

    compacted = ContentSelection.model_validate(
        {
            "groups": selected,
            "visual_emphasis": selection.visual_emphasis,
            "theme_keywords": selection.theme_keywords,
        }
    )
    return compacted, {
        "applied": True,
        "method": "exact_ocr_group_pruning_and_splitting",
        "original_character_count": original_chars,
        "compacted_character_count": selected_chars,
        "original_group_count": len(original_groups),
        "compacted_group_count": len(selected),
        "active_requirement_aspects": sorted(active_aspects),
        "covered_requirement_aspects": sorted(covered_aspects),
        "copy_rewriting_allowed": False,
    }


def select_content_with_llm(
    mapping: dict[str, Any],
    *,
    model: str,
    max_total_chars: int = 700,
    max_attempts: int = 2,
) -> dict[str, Any]:
    """Ask the model to select exact OCR IDs; the model cannot author copy."""

    max_total_chars = _selection_capacity(mapping, max_total_chars)
    load_nearest_env(REPOSITORY_ROOT)
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is unavailable")
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("The openai package is required") from exc

    client = OpenAI(api_key=api_key, timeout=180.0, max_retries=2)
    request_payload = _selection_payload(
        mapping,
        max_total_chars=max_total_chars,
    )
    feedback: list[str] = []
    total_usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    for attempt in range(1, max_attempts + 1):
        if feedback:
            request_payload["previous_validation_errors"] = feedback
        response = client.responses.parse(
            model=model,
            input=[
                {
                    "role": "system",
                    "content": (
                        "Select the essential content of an existing infographic. "
                        "Return OCR reading_order IDs only. Never write, paraphrase, "
                        "correct, summarize, or invent visible copy. Preserve the key "
                        "message and the most important statistics that answer the "
                        "requirement while staying within the supplied capacity."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(request_payload, ensure_ascii=False),
                },
            ],
            text_format=ContentSelection,
            max_output_tokens=5000,
            reasoning={"effort": "none"},
        )
        usage = _response_usage(response) or {}
        for key in total_usage:
            total_usage[key] += int(usage.get(key) or 0)
        selection = response.output_parsed
        if selection is None:
            feedback = ["model returned no parsed selection"]
            continue
        selection = selection.model_copy(
            update={
                "theme_keywords": _safe_theme_keywords(selection, mapping)
            }
        )
        selection, capacity_compaction = _compact_selection_to_capacity(
            selection,
            mapping,
            max_total_chars=max_total_chars,
        )
        feedback = _validate_selection(
            selection,
            mapping,
            max_total_chars=max_total_chars,
        )
        if feedback:
            continue
        groups = [
            group.model_dump(mode="json") for group in selection.groups
        ]
        return {
            "schema": "clearvis_layoutbank82_content_selection_v1",
            "generated_at": now_utc(),
            "authority": "openai_exact_ocr_block_selector",
            "model": model,
            "prompt_version": CONTENT_PROMPT_VERSION,
            "response_id": getattr(response, "id", None),
            "attempt_count": attempt,
            "usage": total_usage,
            "capacity_compaction": capacity_compaction,
            "copy_rewriting_allowed": False,
            "groups": groups,
            "visual_emphasis": selection.visual_emphasis,
            "theme_keywords": selection.theme_keywords,
            "validation": {
                "status": "pass",
                "errors": [],
                "selected_character_count": sum(
                    len(_group_text(group, _block_lookup(mapping["source_payload"])))
                    for group in groups
                ),
            },
        }
    raise RuntimeError(
        "Could not obtain a valid exact-OCR content selection: "
        + "; ".join(feedback)
    )


def deterministic_content_selection(
    mapping: dict[str, Any],
    *,
    max_total_chars: int = 700,
) -> dict[str, Any]:
    """Provide a local fallback that still selects exact OCR blocks only."""

    lookup = _block_lookup(mapping["source_payload"])
    requirement_tokens = _tokens(mapping["requirement"])
    orders = sorted(lookup)
    title_order = orders[0]
    source_orders = [
        order
        for order in orders
        if _is_source_text(lookup[order])
    ]
    excluded = {title_order}
    candidates: list[tuple[float, str, list[int]]] = []
    for order in orders:
        if order in excluded or order in source_orders:
            continue
        text = lookup[order]
        if not 3 <= len(text) <= min(320, max_total_chars):
            continue
        overlap = len(_tokens(text) & requirement_tokens)
        numeric = _is_statistical_text(text)
        role = "key_stat" if numeric else "key_text"
        group = [order]
        if numeric and len(text.split()) <= 4:
            neighbors = [
                candidate
                for candidate in (order - 1, order + 1)
                if candidate in lookup
                and candidate not in excluded
                and candidate not in source_orders
                and not _numbers(lookup[candidate])
                and len(lookup[candidate]) <= 120
            ]
            if neighbors:
                neighbor = max(
                    neighbors,
                    key=lambda item: len(_tokens(lookup[item]) & requirement_tokens),
                )
                group = sorted([order, neighbor])
        score = overlap * 4.0 + (3.0 if numeric else 0.0) - order * 0.002
        candidates.append((score, role, group))
    candidates.sort(reverse=True, key=lambda item: item[0])

    groups: list[dict[str, Any]] = [
        {
            "role": "title",
            "priority": "core",
            "reading_orders": [title_order],
            "reason": "First OCR block is the deterministic title fallback.",
        }
    ]
    used = {title_order}
    selected_chars = len(lookup[title_order])
    numeric_candidate = next(
        (
            (role, group_orders)
            for _, role, group_orders in candidates
            if role == "key_stat"
            and selected_chars
            + len(" ".join(lookup[order] for order in group_orders))
            <= max_total_chars
        ),
        None,
    ) if _requires_statistical_content(mapping) else None
    if numeric_candidate:
        role, group_orders = numeric_candidate
        text = " ".join(lookup[order] for order in group_orders)
        groups.append(
            {
                "role": role,
                "priority": "core",
                "reading_orders": group_orders,
                "reason": (
                    "Deterministic fallback reserves the most relevant exact "
                    "OCR statistic before selecting supporting messages."
                ),
            }
        )
        used.update(group_orders)
        selected_chars += len(text)
    for _, role, group_orders in candidates:
        core_non_title_count = sum(
            group["role"] != "title" and group["priority"] == "core"
            for group in groups
        )
        if core_non_title_count >= 4:
            break
        if used & set(group_orders):
            continue
        text = " ".join(lookup[order] for order in group_orders)
        if selected_chars + len(text) > max_total_chars:
            continue
        groups.append(
            {
                "role": role,
                "priority": "core" if len(groups) <= 4 else "supporting",
                "reading_orders": group_orders,
                "reason": (
                    "Deterministic relevance and numeric-content ranking selected "
                    "this exact OCR group."
                ),
            }
        )
        used.update(group_orders)
        selected_chars += len(text)
    if (
        _requires_statistical_content(mapping)
        and not any(
            _is_statistical_text(_group_text(group, lookup))
            for group in groups
        )
    ):
        for _, role, group_orders in candidates:
            if role != "key_stat" or used & set(group_orders):
                continue
            replacement_index = next(
                (
                    index
                    for index in range(len(groups) - 1, 0, -1)
                    if groups[index]["role"] != "key_stat"
                ),
                None,
            )
            if replacement_index is None:
                continue
            replacement_text = " ".join(
                lookup[order] for order in group_orders
            )
            previous = groups[replacement_index]
            previous_text = " ".join(
                lookup[order] for order in previous["reading_orders"]
            )
            projected_chars = (
                selected_chars - len(previous_text) + len(replacement_text)
            )
            if projected_chars > max_total_chars:
                continue
            used.difference_update(previous["reading_orders"])
            groups[replacement_index] = {
                "role": role,
                "priority": "core",
                "reading_orders": group_orders,
                "reason": "Numeric fallback guarantees one retained key statistic.",
            }
            used.update(group_orders)
            selected_chars = projected_chars
            break
    eligible_non_source = sum(
        not _is_source_text(text) for text in lookup.values()
    )
    minimum_core_non_title = 1 if eligible_non_source <= 2 else 2
    while len(
        [
            group
            for group in groups
            if group["role"] != "title" and group["priority"] == "core"
        ]
    ) < minimum_core_non_title:
        for order in orders:
            if order in used or order in source_orders:
                continue
            groups.append(
                {
                    "role": "key_text",
                    "priority": "core",
                    "reading_orders": [order],
                    "reason": "Reading-order fallback supplies required key text.",
                }
            )
            used.add(order)
            break
        else:
            break
    if source_orders:
        source_order = source_orders[-1]
        source_text = lookup[source_order]
        if (
            source_order not in used
            and len(groups) < 8
            and selected_chars + len(source_text) <= max_total_chars
        ):
            groups.append(
                {
                    "role": "source",
                    "priority": "supporting",
                    "reading_orders": [source_order],
                    "reason": "Explicit source or URL retained from the original.",
                }
            )
            selected_chars += len(source_text)
    result = {
        "schema": "clearvis_layoutbank82_content_selection_v1",
        "generated_at": now_utc(),
        "authority": "deterministic_exact_ocr_fallback",
        "model": None,
        "prompt_version": None,
        "copy_rewriting_allowed": False,
        "groups": groups,
        "visual_emphasis": "figure",
        "theme_keywords": list(requirement_tokens)[:6] or ["public", "information", "safety"],
        "validation": {
            "status": "pass",
            "errors": [],
            "selected_character_count": sum(
                len(_group_text(group, lookup)) for group in groups
            ),
        },
    }
    validated = ContentSelection.model_validate(
        {
            "groups": groups,
            "visual_emphasis": result["visual_emphasis"],
            "theme_keywords": result["theme_keywords"],
        }
    )
    errors = _validate_selection(
        validated,
        mapping,
        max_total_chars=max_total_chars,
    )
    if errors:
        raise RuntimeError(
            "Deterministic exact-OCR fallback is invalid: " + "; ".join(errors)
        )
    return result


def build_content_lock(
    mapping: dict[str, Any],
    selection: dict[str, Any],
) -> dict[str, Any]:
    lookup = _block_lookup(mapping["source_payload"])
    selected_orders = {
        order
        for group in selection["groups"]
        for order in group["reading_orders"]
    }
    source_blocks = [
        {
            "reading_order": int(block["reading_order"]),
            "text": str(block.get("text") or ""),
            "normalized_text": _normalized_text(block.get("text")),
            "numeric_tokens": _numbers(block.get("text")),
            "selected": int(block["reading_order"]) in selected_orders,
        }
        for block in mapping["source_payload"].get("text_blocks") or []
    ]
    groups = []
    for index, group in enumerate(selection["groups"], start=1):
        normalized = _group_text(group, lookup)
        groups.append(
            {
                "group_id": f"ocr_group_{index:02d}",
                **group,
                "normalized_text": normalized,
                "display_segments": _group_display_segments(
                    group,
                    mapping["source_payload"],
                ),
                "numeric_tokens": _numbers(normalized),
                "immutable": True,
                "source_sha256": sha256_json(
                    [
                        {
                            "reading_order": order,
                            "text": lookup[order],
                        }
                        for order in group["reading_orders"]
                    ]
                ),
            }
        )
    return {
        "schema": "clearvis_layoutbank82_immutable_content_lock_v1",
        "generated_at": now_utc(),
        "source_file": mapping["source_file"],
        "source_input_sha256": mapping["input_sha256"],
        "requirement": mapping["requirement"],
        "copy_rewriting_allowed": False,
        "all_source_blocks": source_blocks,
        "selected_groups": groups,
        "core_group_ids": [
            group["group_id"]
            for group in groups
            if group["priority"] == "core"
        ],
        "key_stat_group_ids": [
            group["group_id"] for group in groups if group["role"] == "key_stat"
        ],
        "selected_numeric_tokens": sorted(
            {
                token
                for group in groups
                for token in group["numeric_tokens"]
            }
        ),
        "lock_sha256": sha256_json(groups),
    }


def _story_block(
    block_id: str,
    block_type: str,
    *,
    content: str | None = None,
    items: list[str] | None = None,
    group_ids: list[str],
    presentation: str,
) -> dict[str, Any]:
    block: dict[str, Any] = {
        "block_id": block_id,
        "block_type": block_type,
        "status": "bound",
        "source": "new_82_requirements_original_ocr",
        "provenance_class": "ORIGINAL_OCR",
        "fact_ids": [f"original.{group_id}" for group_id in group_ids],
        "claim_tags": ["original_text", "immutable", "exact_ocr_selection"],
        "presentation": presentation,
        "narrative_authority": "original_infographic_ocr",
    }
    if items is not None:
        block["items"] = items
    else:
        block["content"] = content
    return block


def _active_groups(
    content_lock: dict[str, Any],
    profile: str,
) -> list[dict[str, Any]]:
    groups = list(content_lock["selected_groups"])
    if profile in {"core_three_block", "core_two_block"}:
        groups = [
            group
            for group in groups
            if group["priority"] == "core" or group["role"] == "title"
        ]
    return groups


def build_step2_payload(
    mapping: dict[str, Any],
    content_lock: dict[str, Any],
    *,
    profile: str,
    features_path: Path,
) -> dict[str, Any]:
    groups = _active_groups(content_lock, profile)
    title = next(group for group in groups if group["role"] == "title")
    body = [
        group
        for group in groups
        if group["role"] not in {"title", "source"}
    ]
    if not body:
        raise ValueError("Content lock has no body groups")

    if profile in {"balanced_three_block", "core_three_block"} and len(body) >= 2:
        summary_groups = [body[0]]
        detail_groups = body[1:]
        context_blocks = [
            _story_block(
                "original_context",
                "annotation",
                content=summary_groups[0]["normalized_text"],
                group_ids=[summary_groups[0]["group_id"]],
                presentation="deck",
            )
        ]
    else:
        detail_groups = body
        context_blocks = []

    roles: list[dict[str, Any]] = [
        {
            "role_id": 1,
            "role": "hook_situation",
            "communicative_job": "retain the original main title",
            "optional": False,
            "blocks": [
                _story_block(
                    "original_title",
                    "headline",
                    content=title["normalized_text"],
                    group_ids=[title["group_id"]],
                    presentation="masthead",
                )
            ],
        }
    ]
    if context_blocks:
        roles.append(
            {
                "role_id": 2,
                "role": "context",
                "communicative_job": "retain one original key statement",
                "optional": False,
                "blocks": context_blocks,
            }
        )
    split_detail_blocks = bool(
        re.search(
            r"\b(?:each|every|all)(?:\s+\w+){0,2}\s+"
            r"(?:level|levels|category|categories)\b",
            mapping["requirement"],
            re.I,
        )
    )
    if split_detail_blocks:
        action_blocks = []
        for index, group in enumerate(detail_groups, start=1):
            normalized = group["normalized_text"]
            is_storm_definition = (
                "defines a severe thunderstorm" in normalized.casefold()
            )
            if is_storm_definition:
                action_blocks.append(
                    _story_block(
                        "original_definition",
                        "footer",
                        content=normalized,
                        group_ids=[group["group_id"]],
                        presentation="source_note",
                    )
                )
            else:
                action_blocks.append(
                    _story_block(
                        f"original_key_content_{index:02d}",
                        "checklist",
                        items=(
                            group.get("display_segments")
                            or [normalized]
                        ),
                        group_ids=[group["group_id"]],
                        presentation="editorial_notes",
                    )
                )
    else:
        action_blocks = [
            _story_block(
                "original_key_content",
                "checklist",
                items=[
                    segment
                    for group in detail_groups
                    for segment in (
                        group.get("display_segments")
                        or [group["normalized_text"]]
                    )
                ],
                group_ids=[group["group_id"] for group in detail_groups],
                presentation="editorial_notes",
            )
        ]
    roles.append(
        {
            "role_id": 4,
            "role": "action",
            "communicative_job": (
                "retain the original key text and statistical statements"
            ),
            "optional": False,
            "blocks": action_blocks,
        }
    )
    story_spec = {
        "schema": "clearvis_layoutbank82_original_content_story_v1",
        "roles": roles,
        "time_context": {"status": "from_original_content_when_present"},
        "visual_emphasis": (
            mapping.get("content_selection", {}).get("visual_emphasis") or "figure"
        ),
    }
    target_profile = compile_target_profile(
        story_spec,
        compute_layoutbank_stats(features_path),
    )
    active_ids = {
        group["group_id"]
        for group in [title, *body]
    }
    facts = [
        {
            "fact_id": f"original.{group['group_id']}",
            "statement": group["normalized_text"],
            "source": mapping["source_file"],
            "reading_orders": group["reading_orders"],
            "role": group["role"],
            "priority": group["priority"],
            "numeric_tokens": group["numeric_tokens"],
            "required_for_draft": group["group_id"] in active_ids,
            "provenance_class": "ORIGINAL_OCR",
        }
        for group in content_lock["selected_groups"]
        if group["group_id"] in active_ids
    ]
    fact_packet_unsigned = {
        "schema": "clearvis_layoutbank82_original_fact_packet_v1",
        "facts": facts,
        "requested_time_context": None,
        "effective_time_context": None,
        "freshness_gate": {"status": "not_applicable_existing_infographic"},
        "forbidden_claims": [
            "Do not add, alter, round, or omit selected statistical values.",
            "Do not paraphrase selected original text.",
        ],
    }
    fact_packet = {
        **fact_packet_unsigned,
        "packet_sha256": sha256_json(fact_packet_unsigned),
    }
    step2 = {
        "pipeline": "clearvis_layoutbank82_original_content_handoff",
        "version": RUNNER_VERSION,
        "generated_at": now_utc(),
        "status": "story_spec_ready",
        "raw_request": mapping["requirement"],
        "step1_record": {
            "topic": mapping["requirement"],
            "location": None,
            "request_type": "existing_infographic_reconstruction",
        },
        "retrieval": {
            "method": "supplied_original_ocr_content",
            "requested": False,
            "override_used": True,
            "payload": {
                "pipeline": "layoutbank82_supplied_original_content",
                "user_requirement": mapping["requirement"],
                "time_context": {"bucket": "from_original_when_present"},
                "entities": {
                    "hazards": [],
                    "audience": ["original_infographic_audience"],
                    "locations": [],
                },
                "data_shape_signature": {
                    "compact": {},
                    "record_evidence": {},
                },
                "chart_selection": {},
                "data_retrieval": {
                    "status": "not_requested_supplied_original_content"
                },
            },
        },
        "fact_packet": fact_packet,
        "narrative_contract": None,
        "story_spec": story_spec,
        "target_profile": target_profile,
        "completeness_audit": {
            "status": "pass",
            "scope": "selected_key_original_content",
            "selected_group_ids": sorted(active_ids),
            "copy_rewriting_allowed": False,
        },
        "handoff": {
            "next": "filename-matched LayoutBank scaffold binding",
            "copy_locked_before_render": True,
            "multi_agent_checker_used": False,
        },
        "provenance": {
            "source_file": mapping["source_file"],
            "source_input_sha256": mapping["input_sha256"],
            "content_lock_sha256": content_lock["lock_sha256"],
            "original_ocr_used_for_generation": True,
            "original_pixels_used_for_generation": False,
            "filename_selects_exact_layout": True,
            "content_profile": profile,
        },
    }
    return step2


def build_step4_payload(mapping: dict[str, Any]) -> dict[str, Any]:
    selected_variant = {
        "framework_id": mapping["framework_id"],
        "variant_id_within_framework": mapping["variant_id_within_framework"],
        "variant_label": mapping["variant_label"],
        "framework_variant": mapping["framework_variant"],
        "selection_authority": "filename_matched_test_catalog",
    }
    return {
        "pipeline": "clearvis_layoutbank_filename_matched_layout_transfer",
        "version": RUNNER_VERSION,
        "generated_at": now_utc(),
        "status": "variant_matched",
        "method": "filename_matched_test_scaffold_transfer",
        "selected_layout_document_id": mapping["document_id"],
        "selected_framework": {
            "framework_id": mapping["framework_id"],
            "selection_authority": "filename_matched_test_catalog",
        },
        "selected_variant": selected_variant,
        "variant_rankings": [selected_variant],
        "notes": [
            "The JSON stem, equivalent to the former TXT stem, selects this exact layout.",
            "Original OCR supplies immutable content; original pixels are not model input.",
        ],
        "handoff": {
            "next": "bind exact filename-matched test scaffold",
            "scaffold_key": {
                "framework_id": mapping["framework_id"],
                "variant_id_within_framework": mapping[
                    "variant_id_within_framework"
                ],
                "variant_label": mapping["variant_label"],
            },
        },
    }


def _only_whitespace_reasons(reasons: list[str]) -> bool:
    return bool(reasons) and all(
        reason.startswith(WHITESPACE_REASON_PREFIXES) for reason in reasons
    )


def prepare_case_inputs(
    mapping: dict[str, Any],
    content_lock: dict[str, Any],
    case_dir: Path,
    *,
    assignments_path: Path,
    features_path: Path,
    block_positions_path: Path,
    canvas_path: Path,
) -> dict[str, Any]:
    """Fit the locked content to the exact layout without layout substitution."""

    attempts: list[dict[str, Any]] = []
    profiles = (
        "balanced_three_block",
        "full_two_block",
        "core_three_block",
        "core_two_block",
    )
    step4 = build_step4_payload(mapping)
    for profile in profiles:
        try:
            step2 = build_step2_payload(
                mapping,
                content_lock,
                profile=profile,
                features_path=features_path,
            )
            step45 = build_phase3_step45(
                step4_payload=step4,
                step2_payload=step2,
                level2_assignments_path=assignments_path,
                block_positions_path=block_positions_path,
                ranking_limit=0,
                selected_document_id=mapping["document_id"],
            )
            step5 = build_phase3_step5(
                step2_payload=step2,
                step4_payload=step4,
                step45_payload=step45,
                block_positions_path=block_positions_path,
            )
            if step5.get("status") != "scaffold_bound":
                attempts.append(
                    {
                        "profile": profile,
                        "status": "fail",
                        "reasons": [
                            "Step 5 did not bind every required story block"
                        ],
                    }
                )
                continue
            for binding in step5.get("content_bindings") or []:
                block_id = str(binding.get("block_id") or "")
                if (
                    block_id == "original_key_content"
                    or block_id.startswith("original_key_content_")
                    or block_id == "original_definition"
                ):
                    binding["hide_role_heading"] = True
                    binding["role_heading_policy"] = (
                        "suppressed_for_original_factual_or_instructional_list"
                    )
            audit, _ = audit_bound_layout(
                step5,
                layout_policy="tolerant",
                tolerance=0.12,
                canvas_catalog_path=canvas_path,
                block_positions_path=block_positions_path,
                include_image_slot=True,
                preserve_source_image_slot=True,
                aesthetic_policy="report",
            )
            reasons = list(audit.get("blocking_reasons") or [])
            accepted = audit.get("status") == "pass" or _only_whitespace_reasons(
                reasons
            )
            attempts.append(
                {
                    "profile": profile,
                    "status": "pass" if accepted else "fail",
                    "technical_audit_status": audit.get("status"),
                    "whitespace_accepted_by_background_profile": (
                        audit.get("status") != "pass"
                        and _only_whitespace_reasons(reasons)
                    ),
                    "reasons": reasons,
                    "typography_overflow_binding_ids": audit.get(
                        "typography_overflow_binding_ids"
                    )
                    or [],
                }
            )
            if not accepted:
                continue
            inputs_dir = case_dir / "inputs"
            inputs_dir.mkdir(parents=True, exist_ok=True)
            _write_json(inputs_dir / "step2_story_spec.json", step2)
            _write_json(inputs_dir / "step4_matched_layout_route.json", step4)
            _write_json(inputs_dir / "step45_matched_layout.json", step45)
            _write_json(inputs_dir / "step5_scaffold_binding.json", step5)
            fit = {
                "schema": "clearvis_layoutbank82_exact_layout_fit_v1",
                "generated_at": now_utc(),
                "status": "pass",
                "selected_profile": profile,
                "selected_document_id": (
                    (step5.get("scaffold") or {}).get("document_id")
                ),
                "filename_matched_document_id": mapping["document_id"],
                "exact_document_preserved": (
                    (step5.get("scaffold") or {}).get("document_id")
                    == mapping["document_id"]
                ),
                "attempts": attempts,
                "selected_audit": audit,
            }
            _write_json(inputs_dir / "exact_layout_fit.json", fit)
            return {
                "step2": step2,
                "step4": step4,
                "step45": step45,
                "step5": step5,
                "fit": fit,
            }
        except Exception as exc:
            attempts.append(
                {
                    "profile": profile,
                    "status": "fail",
                    "reasons": [f"{type(exc).__name__}: {exc}"],
                }
            )
    raise RuntimeError(
        "Exact layout could not fit the selected core content: "
        + " | ".join(
            f"{attempt['profile']}: {'; '.join(attempt['reasons'])}"
            for attempt in attempts
        )
    )


def _active_lock_for_step2(
    content_lock: dict[str, Any],
    step2: dict[str, Any],
) -> list[dict[str, Any]]:
    active = set(
        (step2.get("completeness_audit") or {}).get("selected_group_ids") or []
    )
    return [
        group
        for group in content_lock["selected_groups"]
        if group["group_id"] in active
    ]


def audit_retained_content(
    *,
    content_lock: dict[str, Any],
    step2: dict[str, Any],
    svg_path: Path,
    expected_document_id: str,
    render_manifest: dict[str, Any],
) -> dict[str, Any]:
    visible = " ".join(visible_svg_text(svg_path))
    normalized_visible = _comparison_text(visible)
    active_groups = _active_lock_for_step2(content_lock, step2)
    group_checks = []
    for group in active_groups:
        expected = _comparison_text(group["normalized_text"])
        tokens = [
            token
            for token in re.findall(r"[\w$%+.,-]+", expected)
            if token
        ]
        token_coverage = (
            sum(token in normalized_visible for token in tokens) / len(tokens)
            if tokens
            else 1.0
        )
        exact_normalized_present = expected in normalized_visible
        group_checks.append(
            {
                "group_id": group["group_id"],
                "role": group["role"],
                "priority": group["priority"],
                "expected_text": group["normalized_text"],
                "exact_normalized_text_present": exact_normalized_present,
                "token_coverage": round(token_coverage, 6),
                "passed": exact_normalized_present or token_coverage >= 0.98,
            }
        )
    expected_numbers = sorted(
        {
            token
            for group in active_groups
            for token in group.get("numeric_tokens") or []
        }
    )
    visible_compact = re.sub(r"\s+", "", _normalized_text(visible)).casefold()
    numeric_checks = [
        {
            "token": token,
            "present": token.casefold() in visible_compact,
        }
        for token in expected_numbers
    ]
    layout_document_id = (render_manifest.get("layout_audit") or {}).get(
        "source_document_id"
    )
    all_core_groups_present = all(
        check["passed"]
        for check in group_checks
        if check["priority"] == "core"
    )
    all_key_statistics_present = all(check["present"] for check in numeric_checks)
    exact_layout_preserved = layout_document_id == expected_document_id
    status = (
        "pass"
        if all_core_groups_present
        and all_key_statistics_present
        and exact_layout_preserved
        else "fail"
    )
    return {
        "schema": "clearvis_layoutbank82_content_retention_audit_v1",
        "generated_at": now_utc(),
        "status": status,
        "source_content_lock_sha256": content_lock["lock_sha256"],
        "active_group_count": len(active_groups),
        "core_group_count": sum(
            group["priority"] == "core" for group in active_groups
        ),
        "key_stat_group_count": sum(
            group["role"] == "key_stat" for group in active_groups
        ),
        "all_core_groups_present": all_core_groups_present,
        "all_selected_numeric_tokens_present": all_key_statistics_present,
        "expected_numeric_tokens": expected_numbers,
        "numeric_checks": numeric_checks,
        "group_checks": group_checks,
        "expected_layout_document_id": expected_document_id,
        "rendered_layout_document_id": layout_document_id,
        "exact_filename_matched_layout_preserved": exact_layout_preserved,
        "visible_text_sha256": sha256_json(visible_svg_text(svg_path)),
    }


def _create_original_preview(source: Path, destination: Path) -> bool:
    destination.parent.mkdir(parents=True, exist_ok=True)
    suffix = source.suffix.casefold()
    try:
        if suffix == ".pdf":
            executable = shutil.which("pdftoppm")
            if not executable:
                return False
            prefix = destination.with_suffix("")
            subprocess.run(
                [
                    executable,
                    "-f",
                    "1",
                    "-singlefile",
                    "-png",
                    "-scale-to",
                    "1200",
                    str(source),
                    str(prefix),
                ],
                check=True,
                capture_output=True,
                timeout=90,
            )
            generated = prefix.with_suffix(".png")
            if generated != destination:
                generated.replace(destination)
            return destination.exists()
        with Image.open(source) as image:
            converted = image.convert("RGB")
            converted.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
            converted.save(destination, format="PNG", optimize=True)
        return True
    except Exception:
        return False


def _case_result_summary(case_manifest: dict[str, Any]) -> dict[str, Any]:
    review = case_manifest.get("review") or {}
    final = (review.get("final_decision") or {}).get("decision") or {}
    retention = case_manifest.get("content_retention") or {}
    return {
        "case_id": case_manifest.get("case_id"),
        "stem": case_manifest.get("stem"),
        "source_file": case_manifest.get("source_file"),
        "request": case_manifest.get("request"),
        "document_id": case_manifest.get("document_id"),
        "status": case_manifest.get("status"),
        "render_status": (case_manifest.get("render") or {}).get("status"),
        "review_status": review.get("status"),
        "decision_status": final.get("status"),
        "retention_status": retention.get("status"),
        "core_content_retained": retention.get("all_core_groups_present"),
        "statistics_retained": retention.get(
            "all_selected_numeric_tokens_present"
        ),
        "exact_layout_preserved": retention.get(
            "exact_filename_matched_layout_preserved"
        ),
        "selected_profile": (
            (case_manifest.get("layout_fit") or {}).get("selected_profile")
        ),
        "revision_rounds": (
            ((review.get("cost_control") or {}).get("actual_calls") or {}).get(
                "openai_revision_rounds"
            )
        ),
        "error": (case_manifest.get("error") or {}).get("message"),
    }


def _render_case(
    mapping: dict[str, Any],
    *,
    output_dir: Path,
    assignments_path: Path,
    features_path: Path,
    block_positions_path: Path,
    canvas_path: Path,
    content_model: str,
    decoration_model: str,
    image_model: str,
    semantic_model: str,
    visual_model: str,
    revision_model: str,
    review_mode: str,
    llm_content_selection: bool,
    force: bool,
) -> dict[str, Any]:
    case_dir = output_dir / "cases" / mapping["stem"]
    manifest_path = case_dir / "case_manifest.json"
    if manifest_path.exists() and not force:
        existing = _read_json(manifest_path)
        if (
            existing.get("status") in TERMINAL_STATUSES
            and existing.get("source_input_sha256") == mapping["input_sha256"]
        ):
            return existing
    if case_dir.exists() and force:
        shutil.rmtree(case_dir)
    case_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(mapping["input_path"], case_dir / "source_input.json")

    stage = "content_selection"
    try:
        if llm_content_selection:
            try:
                selection = select_content_with_llm(
                    mapping,
                    model=content_model,
                )
            except Exception as exc:
                selection = deterministic_content_selection(mapping)
                selection["llm_fallback_reason"] = (
                    f"{type(exc).__name__}: {str(exc)[:600]}"
                )
        else:
            selection = deterministic_content_selection(mapping)
        mapping = {**mapping, "content_selection": selection}
        _write_json(case_dir / "content_selection.json", selection)
        content_lock = build_content_lock(mapping, selection)
        _write_json(case_dir / "immutable_content_lock.json", content_lock)

        stage = "exact_layout_binding"
        prepared = prepare_case_inputs(
            mapping,
            content_lock,
            case_dir,
            assignments_path=assignments_path,
            features_path=features_path,
            block_positions_path=block_positions_path,
            canvas_path=canvas_path,
        )

        stage = "phase4_render"
        draft_dir = case_dir / "draft"
        render_manifest = render_phase4_from_files(
            step5_path=case_dir / "inputs" / "step5_scaffold_binding.json",
            step2_path=case_dir / "inputs" / "step2_story_spec.json",
            output_dir=draft_dir,
            layout_policy="tolerant",
            tolerance=0.12,
            decoration_model=decoration_model,
            image_model=image_model,
            creative_layout=True,
            controlled_layout=True,
            vector_scene=False,
            layered_vector_scene=False,
            integrated_editorial_scene=False,
            compact_prompts=True,
            preserve_source_image_slot=True,
            aesthetic_policy="report",
            design_plate_profile=BACKGROUND_ONLY_DESIGN_PLATE_PROFILE,
            design_plate_max_attempts=3,
            compact_canvas=True,
        )
        render_png(draft_dir / "infographic.svg", draft_dir / "infographic.png")
        render_manifest.setdefault("outputs", {})["png"] = portable_path(
            draft_dir / "infographic.png"
        )
        _write_json(draft_dir / "render_manifest.json", render_manifest)

        stage = "draft_content_retention"
        draft_retention = audit_retained_content(
            content_lock=content_lock,
            step2=prepared["step2"],
            svg_path=draft_dir / "infographic.svg",
            expected_document_id=mapping["document_id"],
            render_manifest=render_manifest,
        )
        _write_json(case_dir / "draft_content_retention_audit.json", draft_retention)
        if draft_retention["status"] != "pass":
            raise RuntimeError(
                "Draft failed immutable original-content retention audit"
            )

        stage = "phase5_multiagent_review"
        review = run_background_media_review(
            phase3_case_dir=case_dir / "inputs",
            initial_render_dir=draft_dir,
            output_dir=case_dir / "review",
            mode=review_mode,
            semantic_model=semantic_model,
            visual_model=visual_model,
            revision_model=revision_model,
            max_attempts=1,
            max_rounds=2,
            max_design_plate_attempts=1,
            include_minor_repairs=False,
            promote_text_aesthetic_repairs=True,
            reuse_reviews=True,
        )

        selected_dir = case_dir / "review" / "selected"
        selected_manifest_path = selected_dir / "render_manifest.json"
        selected_svg = selected_dir / "infographic.svg"
        if not selected_manifest_path.exists() or not selected_svg.exists():
            selected_dir = draft_dir
            selected_manifest_path = draft_dir / "render_manifest.json"
            selected_svg = draft_dir / "infographic.svg"
        selected_manifest = _read_json(selected_manifest_path)
        stage = "selected_content_retention"
        selected_retention = audit_retained_content(
            content_lock=content_lock,
            step2=prepared["step2"],
            svg_path=selected_svg,
            expected_document_id=mapping["document_id"],
            render_manifest=selected_manifest,
        )
        _write_json(case_dir / "content_retention_audit.json", selected_retention)

        reference_dir = case_dir / "reference"
        reference_dir.mkdir(parents=True, exist_ok=True)
        reference_copy = reference_dir / mapping["source_file"]
        shutil.copy2(mapping["original_path"], reference_copy)
        preview_created = _create_original_preview(
            mapping["original_path"],
            reference_dir / "original_preview.png",
        )

        review_status = str(review.get("status") or "review_complete")
        status = review_status
        if selected_retention["status"] != "pass":
            status = "failed"
        case_manifest = {
            "pipeline": "clearvis_layoutbank82_multiagent",
            "version": RUNNER_VERSION,
            "generated_at": now_utc(),
            "case_id": mapping["case_id"],
            "stem": mapping["stem"],
            "status": status,
            "request": mapping["requirement"],
            "source_file": mapping["source_file"],
            "source_input_sha256": mapping["input_sha256"],
            "document_id": mapping["document_id"],
            "configuration": {
                "content_model": content_model if llm_content_selection else None,
                "decoration_model": decoration_model,
                "image_model": image_model,
                "semantic_model": semantic_model,
                "visual_model": visual_model,
                "revision_model": revision_model,
                "review_mode": review_mode,
                "phase4_profile": BACKGROUND_ONLY_DESIGN_PLATE_PROFILE,
            },
            "content_selection": selection,
            "content_lock": {
                "sha256": content_lock["lock_sha256"],
                "core_group_ids": content_lock["core_group_ids"],
                "key_stat_group_ids": content_lock["key_stat_group_ids"],
            },
            "layout_fit": prepared["fit"],
            "render": render_manifest,
            "review": review,
            "content_retention": selected_retention,
            "reference": {
                "original": portable_path(reference_copy),
                "preview_created": preview_created,
                "original_pixels_used_for_generation": False,
            },
            "outputs": {
                "draft": portable_path(draft_dir),
                "review": portable_path(case_dir / "review"),
                "selected": portable_path(selected_dir),
                "retention_audit": portable_path(
                    case_dir / "content_retention_audit.json"
                ),
            },
        }
        _write_json(manifest_path, case_manifest)
        return case_manifest
    except Exception as exc:
        failure = {
            "pipeline": "clearvis_layoutbank82_multiagent",
            "version": RUNNER_VERSION,
            "generated_at": now_utc(),
            "case_id": mapping["case_id"],
            "stem": mapping["stem"],
            "status": "failed",
            "request": mapping["requirement"],
            "source_file": mapping["source_file"],
            "source_input_sha256": mapping["input_sha256"],
            "document_id": mapping["document_id"],
            "failed_stage": stage,
            "error": {
                "type": type(exc).__name__,
                "message": str(exc),
            },
        }
        _write_json(manifest_path, failure)
        return failure


def _batch_markdown(summary: dict[str, Any]) -> str:
    status_counts: dict[str, int] = {}
    for case in summary["cases"]:
        status = str(case.get("status") or "unknown")
        status_counts[status] = status_counts.get(status, 0) + 1
    lines = [
        "# New 82 Requirements: Multi-Agent Results",
        "",
        "Each JSON filename selects the LayoutBank test document with the same stem. "
        "Selected OCR blocks are immutable before rendering, and original pixels are "
        "copied only after generation for human comparison.",
        "",
        "## Outcome",
        "",
        f"- Attempted: **{summary['attempted_count']}**",
        f"- Completed rendering: **{summary['rendered_count']}**",
        f"- Multi-agent reviews completed: **{summary['reviewed_count']}**",
        f"- Approved: **{summary['approved_count']}**",
        f"- Upstream revision required: **{summary['upstream_required_count']}**",
        f"- Other reviewed outcomes: **{summary['other_reviewed_count']}**",
        f"- Failures: **{summary['failed_count']}**",
        f"- Exact filename-matched layouts preserved: **{summary['exact_layout_count']}/{summary['attempted_count']}**",
        f"- Core textual content retained: **{summary['core_content_retained_count']}/{summary['attempted_count']}**",
        f"- Selected statistical values retained: **{summary['statistics_retained_count']}/{summary['attempted_count']}**",
        "",
        "Open [GALLERY.html](GALLERY.html) for the visual results and reviewer status.",
        "",
        "## Review interpretation",
        "",
        f"- `approved` or `revised_approved`: **{summary['approved_count']}** cases passed review.",
        f"- `revision_incomplete`: **{status_counts.get('revision_incomplete', 0)}** cases retain valid content and layout, but a bounded visual repair did not clear every aesthetic finding.",
        f"- `phase4_compaction_required`: **{status_counts.get('phase4_compaction_required', 0)}** cases passed semantic checks but the exact source canvas remains too tall or underfilled for the locked content.",
        f"- `needs_human`: **{status_counts.get('needs_human', 0)}** case requires a human visual decision.",
        f"- `upstream_required`: **{status_counts.get('upstream_required', 0)}** case (`flood-camping-2023`) preserves the supplied OCR phrase `sweep a car way`; changing it would violate the immutable-source contract.",
        "",
        "None of these reviewed outcomes lost selected text, changed a selected "
        "statistical value, or substituted a different LayoutBank document.",
        "",
        "## Cases",
        "",
        "| Case | Status | Layout | Text | Statistics |",
        "|---|---|---:|---:|---:|",
    ]
    for case in summary["cases"]:
        lines.append(
            "| {stem} | {status} | {layout} | {text} | {stats} |".format(
                stem=case["stem"].replace("|", "\\|"),
                status=str(case.get("status") or ""),
                layout="yes" if case.get("exact_layout_preserved") else "no",
                text="yes" if case.get("core_content_retained") else "no",
                stats="yes" if case.get("statistics_retained") else "no",
            )
        )
    return "\n".join(lines) + "\n"


def _gallery_html(summary: dict[str, Any]) -> str:
    cards = []
    for case in summary["cases"]:
        stem = str(case["stem"])
        case_root = f"cases/{stem}"
        generated = f"{case_root}/review/selected/infographic.png"
        if not (Path(summary["_output_dir"]) / generated).exists():
            generated = f"{case_root}/draft/infographic.png"
        original = f"{case_root}/reference/original_preview.png"
        error = html.escape(str(case.get("error") or ""))
        cards.append(
            f"""
<article class="case">
  <header>
    <h2>{html.escape(stem)}</h2>
    <span class="status">{html.escape(str(case.get("status") or ""))}</span>
  </header>
  <p>{html.escape(str(case.get("request") or ""))}</p>
  <div class="comparison">
    <figure><figcaption>Original</figcaption><img loading="lazy" src="{html.escape(original)}" alt="Original {html.escape(stem)}"></figure>
    <figure><figcaption>Generated</figcaption><img loading="lazy" src="{html.escape(generated)}" alt="Generated {html.escape(stem)}"></figure>
  </div>
  <p class="checks">Exact layout: {case.get('exact_layout_preserved')} | Core text: {case.get('core_content_retained')} | Statistics: {case.get('statistics_retained')}</p>
  {f'<p class="error">{error}</p>' if error else ''}
  <nav><a href="{case_root}/review/REVIEW_SUMMARY.md">Review</a><a href="{case_root}/content_retention_audit.json">Retention audit</a><a href="{case_root}/case_manifest.json">Manifest</a></nav>
</article>"""
        )
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ClearVis New 82 Multi-Agent Results</title>
<style>
body{margin:0;background:#eef1f2;color:#182126;font-family:Arial,sans-serif}header.top{padding:24px 4vw;background:#fff;border-bottom:1px solid #ccd4d8}main{padding:24px 4vw;display:grid;gap:24px}.case{background:#fff;border:1px solid #ccd4d8;padding:18px}.case header{display:flex;justify-content:space-between;gap:16px;align-items:start}.case h2{margin:0;font-size:20px}.status{font-weight:700;color:#075d4c}.comparison{display:grid;grid-template-columns:1fr 1fr;gap:16px}.comparison figure{margin:0;min-width:0}.comparison img{display:block;width:100%;height:auto;max-height:720px;object-fit:contain;background:#f7f7f4;border:1px solid #d5dbde}.comparison figcaption{font-weight:700;margin:0 0 8px}.checks{font-size:14px}.error{color:#9f2518}nav{display:flex;gap:16px;flex-wrap:wrap}a{color:#075d4c}@media(max-width:760px){.comparison{grid-template-columns:1fr}}
</style></head><body><header class="top"><h1>New 82 Requirements: Multi-Agent Results</h1><p>Filename-matched layouts with immutable original OCR content.</p></header><main>""" + "\n".join(cards) + "</main></body></html>\n"


def write_batch_reports(
    output_dir: Path,
    results: list[dict[str, Any]],
    *,
    expected_count: int = 82,
) -> dict[str, Any]:
    cases = sorted(
        [_case_result_summary(result) for result in results],
        key=lambda item: str(item.get("stem") or "").casefold(),
    )
    reviewed = [case for case in cases if case.get("review_status")]
    summary = {
        "pipeline": "clearvis_layoutbank82_multiagent_batch",
        "version": RUNNER_VERSION,
        "generated_at": now_utc(),
        "status": (
            "complete" if len(cases) == expected_count else "in_progress"
        ),
        "expected_count": expected_count,
        "attempted_count": len(cases),
        "rendered_count": sum(bool(case.get("render_status")) for case in cases),
        "reviewed_count": len(reviewed),
        "approved_count": sum(
            case.get("status") in {"approved", "revised_approved"}
            for case in cases
        ),
        "upstream_required_count": sum(
            case.get("status")
            in {"upstream_required", "revised_upstream_required"}
            for case in cases
        ),
        "other_reviewed_count": sum(
            bool(case.get("review_status"))
            and case.get("status")
            not in {
                "approved",
                "revised_approved",
                "upstream_required",
                "revised_upstream_required",
            }
            for case in cases
        ),
        "failed_count": sum(case.get("status") == "failed" for case in cases),
        "exact_layout_count": sum(
            case.get("exact_layout_preserved") is True for case in cases
        ),
        "core_content_retained_count": sum(
            case.get("core_content_retained") is True for case in cases
        ),
        "statistics_retained_count": sum(
            case.get("statistics_retained") is True for case in cases
        ),
        "cases": cases,
        "_output_dir": str(output_dir.resolve()),
    }
    public_summary = {key: value for key, value in summary.items() if key != "_output_dir"}
    _write_json(output_dir / "batch_manifest.json", public_summary)
    if cases:
        _write_csv(output_dir / "case_summary.csv", cases, list(cases[0]))
    (output_dir / "README.md").write_text(
        _batch_markdown(public_summary),
        encoding="utf-8",
    )
    (output_dir / "GALLERY.html").write_text(
        _gallery_html(summary),
        encoding="utf-8",
    )
    return public_summary


def audit_inputs_and_layouts(
    *,
    mappings: list[dict[str, Any]],
    output_dir: Path,
    assignments_path: Path,
    features_path: Path,
    block_positions_path: Path,
    canvas_path: Path,
) -> dict[str, Any]:
    """Run the exact-layout/content-profile preflight without model calls."""

    audit_root = output_dir / "_offline_audit"
    rows: list[dict[str, Any]] = []
    for mapping in mappings:
        selection = deterministic_content_selection(mapping)
        content_lock = build_content_lock(mapping, selection)
        case_dir = audit_root / mapping["stem"]
        try:
            prepared = prepare_case_inputs(
                {**mapping, "content_selection": selection},
                content_lock,
                case_dir,
                assignments_path=assignments_path,
                features_path=features_path,
                block_positions_path=block_positions_path,
                canvas_path=canvas_path,
            )
            row = {
                "stem": mapping["stem"],
                "document_id": mapping["document_id"],
                "status": "pass",
                "selected_profile": prepared["fit"]["selected_profile"],
                "reason": "",
            }
        except Exception as exc:
            row = {
                "stem": mapping["stem"],
                "document_id": mapping["document_id"],
                "status": "fail",
                "selected_profile": "",
                "reason": f"{type(exc).__name__}: {exc}",
            }
        rows.append(row)
    shutil.rmtree(audit_root, ignore_errors=True)
    report = {
        "schema": "clearvis_layoutbank82_offline_preflight_v1",
        "generated_at": now_utc(),
        "case_count": len(rows),
        "pass_count": sum(row["status"] == "pass" for row in rows),
        "fail_count": sum(row["status"] == "fail" for row in rows),
        "cases": rows,
    }
    _write_json(output_dir / "offline_preflight.json", report)
    _write_csv(output_dir / "offline_preflight.csv", rows, list(rows[0]))
    return report


def run_batch(
    *,
    input_dir: Path,
    layoutbank_root: Path,
    output_dir: Path,
    content_model: str = DEFAULT_CONTENT_MODEL,
    decoration_model: str = DEFAULT_DECORATION_MODEL,
    image_model: str = DEFAULT_IMAGE_MODEL,
    semantic_model: str = DEFAULT_GEMINI_SEMANTIC_MODEL,
    visual_model: str = DEFAULT_CLAUDE_VISUAL_MODEL,
    revision_model: str = DEFAULT_OPENAI_REVISION_MODEL,
    review_mode: str = "review-and-revise",
    workers: int = 1,
    selected_stems: list[str] | None = None,
    llm_content_selection: bool = True,
    audit_only: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    catalog_path = LAYOUTBANK_DATA_DIR / "layoutbank_catalog.csv"
    assignments_path = LAYOUTBANK_DATA_DIR / "level2_assignments.csv"
    features_path = LAYOUTBANK_DATA_DIR / "mineru_layout_document_features_410.csv"
    source_blocks = (
        LAYOUTBANK_DATA_DIR / "mineru_layout_block_positions_410.csv"
    )
    canvas_path = LAYOUTBANK_DATA_DIR / "layout_canvas_sizes.csv"
    mappings = build_case_mappings(input_dir, layoutbank_root, catalog_path)
    page_zero_blocks, layout_derivations = write_page_zero_block_catalog(
        source_blocks,
        output_dir / "_resources" / "page0_layout_blocks.csv",
        required_document_ids={mapping["document_id"] for mapping in mappings},
    )
    _write_json(
        output_dir / "_resources" / "derived_layout_regions.json",
        {
            "schema": "clearvis_layoutbank82_derived_layout_regions_v1",
            "generated_at": now_utc(),
            "derivation_count": len(layout_derivations),
            "policy": (
                "Derive reading regions only inside an existing source visual "
                "container when the extractor produced fewer than two text regions."
            ),
            "derivations": layout_derivations,
        },
    )
    mapping_rows = [
        {
            "case_id": item["case_id"],
            "stem": item["stem"],
            "source_file": item["source_file"],
            "document_id": item["document_id"],
            "framework_id": item["framework_id"],
            "variant_id_within_framework": item[
                "variant_id_within_framework"
            ],
            "input_sha256": item["input_sha256"],
        }
        for item in mappings
    ]
    _write_json(
        output_dir / "filename_layout_mapping.json",
        {"case_count": len(mapping_rows), "cases": mapping_rows},
    )
    _write_csv(
        output_dir / "filename_layout_mapping.csv",
        mapping_rows,
        list(mapping_rows[0]),
    )
    preflight = audit_inputs_and_layouts(
        mappings=mappings,
        output_dir=output_dir,
        assignments_path=assignments_path,
        features_path=features_path,
        block_positions_path=page_zero_blocks,
        canvas_path=canvas_path,
    )
    if audit_only:
        return preflight
    if preflight["fail_count"]:
        raise RuntimeError(
            f"Offline preflight failed for {preflight['fail_count']} of 82 cases"
        )
    if selected_stems:
        requested = {stem.casefold() for stem in selected_stems}
        mappings = [
            mapping
            for mapping in mappings
            if mapping["stem"].casefold() in requested
        ]
        missing = requested - {mapping["stem"].casefold() for mapping in mappings}
        if missing:
            raise ValueError("Unknown case stems: " + ", ".join(sorted(missing)))

    expected_count = len(mappings)
    results: list[dict[str, Any]] = []
    completed = 0

    def execute(mapping: dict[str, Any]) -> dict[str, Any]:
        return _render_case(
            mapping,
            output_dir=output_dir,
            assignments_path=assignments_path,
            features_path=features_path,
            block_positions_path=page_zero_blocks,
            canvas_path=canvas_path,
            content_model=content_model,
            decoration_model=decoration_model,
            image_model=image_model,
            semantic_model=semantic_model,
            visual_model=visual_model,
            revision_model=revision_model,
            review_mode=review_mode,
            llm_content_selection=llm_content_selection,
            force=force,
        )

    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        futures = {executor.submit(execute, mapping): mapping for mapping in mappings}
        for future in as_completed(futures):
            mapping = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                result = {
                    "case_id": mapping["case_id"],
                    "stem": mapping["stem"],
                    "status": "failed",
                    "source_file": mapping["source_file"],
                    "request": mapping["requirement"],
                    "document_id": mapping["document_id"],
                    "source_input_sha256": mapping["input_sha256"],
                    "error": {
                        "type": type(exc).__name__,
                        "message": str(exc),
                    },
                }
            results.append(result)
            completed += 1
            with WRITE_LOCK:
                summary = write_batch_reports(
                    output_dir,
                    results,
                    expected_count=expected_count,
                )
                print(
                    f"[{completed:02d}/{len(mappings):02d}] "
                    f"{mapping['stem']}: {result.get('status')} "
                    f"(failed={summary['failed_count']})",
                    flush=True,
                )
    return write_batch_reports(
        output_dir,
        results,
        expected_count=expected_count,
    )


def build_parser() -> argparse.ArgumentParser:
    load_nearest_env(REPOSITORY_ROOT)
    configured_layoutbank_root = os.environ.get(
        "CLEARVIS_LAYOUTBANK_ROOT", ""
    ).strip()
    layoutbank_root = (
        Path(configured_layoutbank_root).expanduser()
        if configured_layoutbank_root
        else DEFAULT_LAYOUTBANK_ROOT
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT_DIR)
    parser.add_argument(
        "--layoutbank-root",
        type=Path,
        default=layoutbank_root,
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--content-model", default=DEFAULT_CONTENT_MODEL)
    parser.add_argument("--decoration-model", default=DEFAULT_DECORATION_MODEL)
    parser.add_argument("--image-model", default=DEFAULT_IMAGE_MODEL)
    parser.add_argument("--semantic-model", default=DEFAULT_GEMINI_SEMANTIC_MODEL)
    parser.add_argument("--visual-model", default=DEFAULT_CLAUDE_VISUAL_MODEL)
    parser.add_argument("--revision-model", default=DEFAULT_OPENAI_REVISION_MODEL)
    parser.add_argument(
        "--review-mode",
        choices=("checks-only", "review-only", "review-and-revise"),
        default="review-and-revise",
    )
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--case", action="append", dest="case_stems")
    parser.add_argument("--no-llm-content-selection", action="store_true")
    parser.add_argument("--audit-only", action="store_true")
    parser.add_argument("--force", action="store_true")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    summary = run_batch(
        input_dir=args.input_dir.resolve(),
        layoutbank_root=args.layoutbank_root.resolve(),
        output_dir=args.output_dir.resolve(),
        content_model=args.content_model,
        decoration_model=args.decoration_model,
        image_model=args.image_model,
        semantic_model=args.semantic_model,
        visual_model=args.visual_model,
        revision_model=args.revision_model,
        review_mode=args.review_mode,
        workers=args.workers,
        selected_stems=args.case_stems,
        llm_content_selection=not args.no_llm_content_selection,
        audit_only=args.audit_only,
        force=args.force,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
