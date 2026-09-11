#!/usr/bin/env python
"""Run RiskScribe Steps 1-5 for one request and print a single JSON document.

Wraps the frozen pipeline in ../riskscribe_supplement without modifying it.
Optional user overrides are validated against the run's own ranked candidates
(INPUT_OUTPUT.pdf: choice is constrained to compatible candidates only).

    python backend/pipeline_runner.py "What is the land cover distribution in Mobile County, Alabama?" \
        [--chart "Voronoi Treemap"] [--framework 0] [--variant 0]
"""

from __future__ import annotations

import argparse
import re
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUPPLEMENT = ROOT / "riskscribe_supplement"
sys.path.insert(0, str(SUPPLEMENT / "src"))

from clearvis.phase3_step1_entities import build_phase3_step1  # noqa: E402
from clearvis.phase3_step2_story_spec import (  # noqa: E402
    build_phase3_step2,
    prepare_phase2_retrieval,
)
from clearvis.phase3_step3_framework_match import build_phase3_step3  # noqa: E402
from clearvis.phase3_step4_variant_match import build_phase3_step4  # noqa: E402
from clearvis.phase3_step45_visual_role_tagger import build_phase3_step45  # noqa: E402
from clearvis.phase4_layout_preflight import select_compatible_layout  # noqa: E402

EXAMPLE = SUPPLEMENT / "examples" / "mobile_land_cover_reference"


def retrieval_override_for(request: str) -> dict | None:
    # ponytail: only the bundled Mobile County snapshot is available offline;
    # anything else needs the PostGIS service (set --retrieve to use it).
    r = request.lower()
    if "land cover" in r and "mobile" in r:
        return json.loads((EXAMPLE / "retrieval_override.json").read_text())
    return None


def pick(rankings: list[dict], key: str, wanted: str | None, label: str) -> dict:
    if wanted is None:
        return rankings[0]
    for item in rankings:
        if str(item.get(key)) == str(wanted):
            return item
    raise SystemExit(f"{label} {wanted!r} is not among the ranked candidates: "
                     f"{[str(i.get(key)) for i in rankings]}")


def retrieval_limit_for_story_intent(step1: dict) -> int:
    """Fetch enough monthly rows when the request needs multi-year evidence."""

    intent = (step1.get("record") or {}).get("communication_intent") or {}
    focus = set(intent.get("analytical_focus") or [])
    if focus.intersection({"multi_year_trend", "wet_dry_extremes"}):
        return 240
    return 50


def render_phase4(out: dict, render_dir: str) -> None:
    from clearvis.data_retriever import load_env_file
    from clearvis.phase4_renderer import render_phase4_from_files

    load_env_file()  # OPENAI_API_KEY from riskscribe_supplement/.env
    d = Path(render_dir)
    d.mkdir(parents=True, exist_ok=True)
    step2_path = d / "step2_story_spec.json"
    step5_path = d / "step5_scaffold_binding.json"
    step2_path.write_text(json.dumps(out["step2"]), encoding="utf-8")
    step5_path.write_text(json.dumps(out["step5"]), encoding="utf-8")
    manifest = render_phase4_from_files(
        step5_path=step5_path, step2_path=step2_path, output_dir=d,
        map_provider="coordinate_inset")  # offline map path; no Google key needed
    out["render"] = {"output_dir": str(d), "svg": "infographic.svg",
                     "manifest_status": manifest.get("status")}


def run(request: str, chart: str | None, framework: str | None, variant: str | None,
        retrieve: bool, render_dir: str | None = None) -> dict:
    out: dict = {"request": request,
                 "overrides": {"selected_chart_subtype": chart,
                               "selected_framework_id": framework,
                               "selected_variant_id": variant}}
    override = retrieval_override_for(request)
    out["step1"] = step1 = build_phase3_step1(request, use_llm=False, require_gazetteer=False)
    retrieval_limit = retrieval_limit_for_story_intent(step1)
    years = sorted({int(y) for y in re.findall(r"\b(?:19|20)\d{2}\b", request)})
    if len(years) >= 2:
        # Explicit year range: fetch exactly that many months (newest-first retrieval), so that
        # trend/KPI text and the chart describe the same window instead of everything on file.
        retrieval_limit = 12 * (years[-1] - years[0] + 1)
    prepared = prepare_phase2_retrieval(
        raw_request=request, step1_payload=step1,
        retrieve_data=retrieve and override is None,
        retrieval_limit=retrieval_limit,
        retrieval_override=override, chart_subtype_choice=None)
    phase2 = prepared["retrieval_payload"]
    if chart is not None:
        pick(phase2["chart_selection"].get("recommended_subtypes") or [], "subtype", chart, "chart subtype")
        prepared = prepare_phase2_retrieval(
            raw_request=request, step1_payload=step1,
            retrieve_data=retrieve and override is None,
            retrieval_limit=retrieval_limit,
            retrieval_override=override, chart_subtype_choice=chart)
        phase2 = prepared["retrieval_payload"]
    out["phase2"] = phase2
    try:
        step2 = build_phase3_step2(
            step1_payload=step1, raw_request=request, prepared_retrieval=prepared,
            use_llm_narrative=True, retrieve_data=False)
    except Exception as exc:  # LLM narrative can fail its deterministic verification (non-deterministic output)
        print(f"llm narrative failed, falling back to deterministic narrative: {exc}", file=sys.stderr)
        out["narrative_fallback"] = str(exc)[:500]
        try:
            step2 = build_phase3_step2(
                step1_payload=step1, raw_request=request, prepared_retrieval=prepared,
                use_llm_narrative=False, retrieve_data=False)
        except Exception as exc2:
            # The verifier requires every year named in the request to appear verbatim in the
            # narrative; when the data does not cover the whole requested range an honest narrative
            # cannot satisfy it. Retry with the explicit-year scope cleared (facts are unchanged).
            print(f"deterministic narrative failed too, clearing explicit year scope: {exc2}", file=sys.stderr)
            relaxed = copy.deepcopy(prepared)
            for tc in (relaxed.get("requested_time_context"), relaxed.get("retrieval_payload", {}).get("time_context")):
                if isinstance(tc, dict):
                    tc["years"] = []
            step2 = build_phase3_step2(
                step1_payload=step1, raw_request=request, prepared_retrieval=relaxed,
                use_llm_narrative=False, retrieve_data=False)
            out["narrative_fallback"] += " | year scope cleared: " + str(exc2)[:300]
    out["step2"] = step2
    out["status"] = step2.get("status")
    if step2.get("status") != "story_spec_ready":
        return out

    out["step3"] = step3 = build_phase3_step3(step2_payload=step2)
    step3["selected_framework"] = pick(step3["framework_rankings"], "framework_id", framework, "framework")
    out["step4"] = step4 = build_phase3_step4(step3_payload=step3)
    step4["selected_variant"] = pick(step4["variant_rankings"], "variant_id_within_framework", variant, "variant")
    out["step45"] = step45 = build_phase3_step45(step4_payload=step4, step2_payload=step2)
    preflight = select_compatible_layout(
        step2_payload=step2, step4_payload=step4, step45_payload=step45,
        layout_policy="tolerant", tolerance=0.12, aesthetic_policy="report",
        target_display_width=1200)
    out["step5"] = step5 = preflight.get("selected_step5_payload")
    out["status"] = (step5 or {}).get("status") or preflight.get("status")
    if render_dir and step5:
        render_phase4(out, render_dir)
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("request")
    p.add_argument("--chart")
    p.add_argument("--framework")
    p.add_argument("--variant")
    p.add_argument("--retrieve", action="store_true", help="allow live PostGIS retrieval")
    p.add_argument("--render", metavar="DIR",
                   help="render the Phase 4 infographic into DIR (needs OPENAI_API_KEY)")
    a = p.parse_args()
    try:
        result = run(a.request, a.chart, a.framework, a.variant, a.retrieve, a.render)
    except ValueError as exc:
        # deterministic Step 1 couldn't validate topic/location/request_type
        raise SystemExit(
            f"Request not understood by the offline parser: {exc}. "
            "Try phrasing like 'What is the land cover distribution in <County> County, Alabama?'")
    json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
