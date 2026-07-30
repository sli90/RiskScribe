"""Shared contracts used by independently executable pipeline stages."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class StageResult:
    """One stage result plus the artifacts needed by later stages."""

    result_status: str
    artifacts: dict[str, str] = field(default_factory=dict)
    value: Any = None
    details: dict[str, Any] = field(default_factory=dict)
    execution_status: str = "completed"


@dataclass(frozen=True)
class PipelineOptions:
    """Normalized controls for one production run."""

    use_llm_step1: bool = False
    require_gazetteer: bool = True
    use_llm_narrative: bool = True
    allow_narrative_fallback: bool = False
    retrieve_data: bool = True
    retrieval_limit: int = 50
    chart_subtype_choice: str | None = None
    layout_selection_mode: str = "phase3_variant"
    layout_document_choice: str | None = None
    layout_candidate_limit: int = 3
    aesthetic_policy: str = "report"
    map_provider: str = "google_static"
    review_mode: str = "review-and-revise"
    max_review_rounds: int = 2


@dataclass(frozen=True)
class PipelineModels:
    """Model identifiers recorded for one production run."""

    step1: str | None
    narrative: str
    decoration: str
    image: str
    semantic_reviewer: str
    visual_reviewer: str
    revision: str
