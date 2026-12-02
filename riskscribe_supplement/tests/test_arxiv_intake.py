"""Input constraints and end-to-end plan replay, without paid provider calls."""
import copy
import json
from pathlib import Path

import pytest

from clearvis.arxiv.evidence import resolve_evidence
from clearvis.arxiv.intake import IntakeError, compile_plan, requested_counts, canvas_for
from clearvis.arxiv.service import generate
from clearvis.arxiv.workflow import validate_manifest

ROOT = Path(__file__).resolve().parents[2]


def example():
    return json.loads((ROOT / "examples/arxiv/co2_request.json").read_text())


def test_requirement_plan_runs_to_verified_reference_svg(tmp_path):
    payload = example()
    result = generate(payload, tmp_path / "first")
    assert result["status"] == "completed", result
    assert result["layout"]["branch"] == "reference"
    assert result["layout"]["search"]["reference_search_complete"] is True
    assert result["layout"]["search"]["evaluated_grammar_count"] == 0
    for key in ("svg", "manifest", "handoff", "ledger", "chart_selection", "measurement", "retrieval", "selection"):
        assert (tmp_path / "first" / result["artifacts"][key]).is_file()
    second = generate(payload, tmp_path / "second")
    assert second["status"] == "completed"
    assert result["svg_sha256"] == second["svg_sha256"]
    assert result["layout"]["layout_sha256"] == second["layout"]["layout_sha256"]


def test_model_intake_is_bound_to_source_tables(tmp_path):
    payload = example()
    plan = payload.pop("plan")
    calls = []
    def completion(messages, *, model):
        calls.append(messages)
        return {"plan": plan, "model": "test-double", "response_id": "offline-test"}
    result = generate(payload, tmp_path / "run", completion=completion)
    assert result["status"] == "completed", result
    assert len(calls) == 1
    assert result["intake"]["mode"] == "llm"
    manifest = json.loads((tmp_path / "run" / result["artifacts"]["manifest"]).read_text())
    annual = next(item for item in manifest["content"] if item["id"] == "annual")
    evidence = resolve_evidence(payload["request"])
    assert annual["table"]["rows"] == evidence["tables"][0]["rows"]
    assert len(annual["table"]["rows"]) == 25
    assert validate_manifest(manifest)["passed"]


@pytest.mark.parametrize("prompt,expected", [
    ("two bar charts and three text boxes", {"charts": 2, "texts": 3}),
    ("one line chart and five short paragraphs", {"charts": 1, "texts": 5}),
    ("at most five text boxes", {}),
    ("up to one chart and two paragraphs", {"charts": 1, "texts": 2}),
])
def test_explicit_counts_and_bounds(prompt, expected):
    assert requested_counts(prompt) == expected


def test_count_bound_is_enforced_against_actual_plan():
    payload = example()
    request = payload["request"].replace("three text boxes", "at most two text boxes")
    with pytest.raises(IntakeError, match="permits"):
        compile_plan(request, payload["plan"], resolve_evidence(request))


def test_no_model_written_data_or_facts():
    payload = example()
    evidence = resolve_evidence(payload["request"])
    plan = copy.deepcopy(payload["plan"])
    plan["items"][1]["table"] = {"rows": [{"year": 2000, "value": 900}]}
    with pytest.raises(IntakeError, match="model-written"):
        compile_plan(payload["request"], plan, evidence)
    plan = copy.deepcopy(payload["plan"])
    plan["items"][2]["text"] = "Concentration increased by 999 ppm."
    with pytest.raises(IntakeError, match="unbound"):
        compile_plan(payload["request"], plan, evidence)


def test_exact_public_source_title_is_preserved_without_exempting_numeric_claims():
    request = "Explain global temperature anomalies over time."
    evidence = resolve_evidence(request)
    table = next(t for t in evidence["tables"] if t["id"] == "nasa_global_annual")
    title = table["source"]["title"]
    citation = f"NASA Goddard Institute for Space Studies, {title}, annual series."
    plan = {
        "title": "How global temperatures have changed",
        "style_name": "Short reference brief",
        "communication_goal": "Explain the annual temperature anomaly series.",
        "items": [
            {"id": "context", "kind": "text", "role": "context", "title": "Data source",
             "text": citation, "purpose": "Identify the dataset."},
            {"id": "annual", "kind": "chart", "title": "Annual global temperature anomalies",
             "table_id": table["id"], "x": "year", "y": "value", "task": "trend",
             "basis": "Compare annual observations in time order.", "purpose": "Show annual changes."},
            {"id": "action", "kind": "text", "role": "action", "title": "Read the trend",
             "text": "The highest displayed anomaly was {{peak}} degrees Celsius.",
             "purpose": "Put the annual observations in context."},
        ],
        "facts": [{"id": "peak", "format_spec": ".2f",
                   "derivation": {"op": "max", "chart_id": "annual", "field": "value"}}],
        "reading_sequence": ["context", "annual", "action"],
    }
    manifest = compile_plan(request, plan, evidence)
    assert manifest["content"][0]["text"] == citation
    assert validate_manifest(manifest)["passed"]

    for invalid in (citation.replace("v4", "v5"), citation + " The anomaly reached 999 degrees."):
        plan["items"][0]["text"] = invalid
        with pytest.raises(IntakeError, match="unbound numeric claim"):
            compile_plan(request, plan, evidence)

    plan["items"][0]["text"] = citation
    table["source"]["provenance"] = "user_supplied"
    with pytest.raises(IntakeError, match="unbound numeric claim"):
        compile_plan(request, plan, evidence)


def test_incomplete_period_means_do_not_drop_or_fill_rows():
    payload = example()
    evidence = resolve_evidence(payload["request"])
    evidence["tables"][0]["rows"].pop()
    with pytest.raises(IntakeError, match="every supplied year"):
        compile_plan(payload["request"], payload["plan"], evidence)


def test_period_mean_trend_has_locally_verified_chronological_order(tmp_path):
    payload = example()
    payload["plan"]["items"][3]["task"] = "trend"
    result = generate(payload, tmp_path / "run")
    assert result["status"] == "completed", result
    manifest = json.loads((tmp_path / "run" / result["artifacts"]["manifest"]).read_text())
    chart = next(item for item in manifest["content"] if item["id"] == "periods")
    assert chart["field_semantics"]["period"]["order"] == ["2000-2004", "2005-2009", "2010-2014", "2015-2019", "2020-2024"]


def test_no_stale_output_substitution(tmp_path):
    out = tmp_path / "existing"
    out.mkdir()
    (out / "infographic.svg").write_text("previous result")
    result = generate(example(), out)
    assert result["status"] == "validation_failed"
    assert result["artifacts"] == {}
    assert (out / "infographic.svg").read_text() == "previous result"


def test_unknown_evidence_stops_before_model(tmp_path):
    def forbidden_call(*args, **kwargs):
        pytest.fail("Missing evidence must stop before any provider call")
    result = generate({"request": "Compare local wildfire forecasts for next week."}, tmp_path / "run", completion=forbidden_call)
    assert result["status"] == "needs_data"
    assert "svg" not in result["artifacts"]


def test_fixed_canvas_and_explicit_orientation():
    assert canvas_for("A landscape infographic", "portrait")["width"] == 1600
    assert canvas_for("Use 1200 x 1600", "landscape")["height"] == 1600
    with pytest.raises(IntakeError):
        canvas_for("Use 800 x 800 pixels", "portrait")
