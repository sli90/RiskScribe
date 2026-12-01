"""Evidence checks exercise source values, routing, scope and trust boundaries."""

import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from clearvis.arxiv import evidence


CASES = json.loads((evidence.RESOURCE_DIR / "research_cases.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["case_id"])
def test_all_twenty_research_questions_use_exact_source_bindings(case):
    result = evidence.resolve_evidence(case["question"])
    assert result["status"] == "ready", result["evidence_notes"]
    assert sorted(source["id"] for source in result["sources"]) == sorted(case["source_ids"])
    assert all(table["rows"] for table in result["tables"])
    assert all(source["retrieved_at"] == "2026-11-25" for source in result["sources"])


def test_co2_exact_source_observations_and_uncertainty():
    result = evidence.resolve_evidence("Explain global CO₂ concentration from 2023 to 2024")
    assert result["status"] == "ready"
    table = result["tables"][0]
    assert [row["year"] for row in table["rows"]] == [2023, 2024]
    assert table["rows"][-1] == {"year": 2024, "value": 422.79, "uncertainty": 0.09}
    assert table["columns"][1]["unit"] == "ppm"
    assert table["source"]["url"] == "https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_annmean_gl.csv"
    assert table["source"]["provenance"] == "public_source_snapshot"


def test_nasa_baseline_years_are_not_requested_observation_years():
    result = evidence.resolve_evidence("Global temperature anomalies in 2023-2024 relative to the 1951-1980 baseline")
    assert result["status"] == "ready"
    assert result["tables"][0]["rows"] == [{"year": 2023, "value": 1.17}, {"year": 2024, "value": 1.28}]


def test_monthly_values_are_actual_monthly_observations():
    result = evidence.resolve_evidence("Global monthly and annual temperature anomalies in 2024")
    assert result["status"] == "ready"
    monthly = next(table for table in result["tables"] if table["id"].endswith("monthly"))
    assert len(monthly["rows"]) == 12
    assert [row["month"] for row in monthly["rows"]] == list(range(1, 13))
    assert monthly["rows"][0]["month_name"] == "Jan"
    assert monthly["rows"][0]["value"] == 1.25


def test_country_and_year_selection_preserves_only_requested_observations():
    result = evidence.resolve_evidence("Compare Japan and Nigeria population in 2000 and 2024")
    assert result["status"] == "ready"
    rows = result["tables"][0]["rows"]
    assert len(rows) == 4
    assert {row["country"] for row in rows} == {"Japan", "Nigeria"}
    assert {row["year"] for row in rows} == {2000, 2024}


@pytest.mark.parametrize("prompt", [
    "Compare company revenue in 2024",
    "Show carbon dioxide emissions in 2024",
    "Show global CO2 concentration from 2024 to 2030",
    "Show global nitrous oxide concentration in 1900",
    "Global monthly temperature anomalies in 2026",
    "Show global population in 2024",
    "Compare population in France and Germany in 2024",
    "Show county forest land cover for Mobile County Alabama",
    "Show precipitation in Alabama from 2000 to 2024",
    "Show precipitation in the United States in 2024",
    "Show global temperature in London in 2024",
    "Show rainfall in Nairobi in 2024",
    "Show the latest global CO2 concentration",
    "co2 in nairobi 2024",
    "Global CO2 concentration since 2000",
    "Global CO2 concentration for the past ten years",
    "Forecast global CO2 concentration next decade",
    "Daily global CO2 concentration in 2024",
    "Monthly contiguous-U.S. precipitation in 2024",
])
def test_unmatched_scope_never_silently_uses_an_example(prompt):
    result = evidence.resolve_evidence(prompt)
    assert result["status"] == "needs_data", prompt
    assert result["tables"] == []
    assert result["sources"] == []
    assert result["evidence_notes"]


def test_invalid_one_of_multiple_sources_returns_no_partial_story():
    result = evidence.resolve_evidence("Global CO2 and nitrous oxide concentration in 1980")
    assert result["status"] == "needs_data"
    assert result["tables"] == []
    assert "noaa_n2o" in result["evidence_notes"][0]


def test_explicit_scope_metadata_is_enforced():
    result = evidence.resolve_evidence("Make a chart", source_ids=["wb_population"], years=[2024], geography=["Japan"])
    assert result["status"] == "ready"
    assert len(result["tables"][0]["rows"]) == 1
    result = evidence.resolve_evidence("Global temperature", source_ids=["nasa_global"], geography=["Nairobi"])
    assert result["status"] == "needs_data"
    assert evidence.resolve_evidence("CO2", years=[2024.0])["status"] == "needs_data"


def test_all_raw_snapshots_match_original_download_checksums():
    catalog = json.loads((evidence.RESOURCE_DIR / "source_catalog.json").read_text())
    assert len(catalog) == 8
    for entry in catalog.values():
        assert hashlib.sha256((evidence.RESOURCE_DIR / entry["raw_file"]).read_bytes()).hexdigest() == entry["sha256"]


def test_tampered_snapshot_is_rejected(monkeypatch, tmp_path):
    catalog = json.loads((evidence.RESOURCE_DIR / "source_catalog.json").read_text())
    (tmp_path / "source_catalog.json").write_text(json.dumps(catalog))
    (tmp_path / "noaa_co2.csv").write_text("year,mean,unc\n2024,999,0\n")
    monkeypatch.setattr(evidence, "RESOURCE_DIR", tmp_path)
    result = evidence.resolve_evidence("Global CO2 concentration in 2024")
    assert result["status"] == "needs_data"
    assert "Integrity check" in result["evidence_notes"][0]


def test_supplied_data_retains_values_and_honest_provenance_without_mutation():
    original = [{"id": "counts", "title": "Survey", "rows": [{"category": "A", "value": 17}, {"category": "B", "value": 23}], "source": {"id": "survey", "title": "My survey", "provenance": "public_source_snapshot"}}]
    saved = copy.deepcopy(original)
    result = evidence.resolve_evidence("Make a survey chart", original)
    assert result["status"] == "ready"
    assert result["tables"][0]["rows"] == original[0]["rows"]
    assert result["sources"][0]["provenance"] == "user_supplied"
    assert result["sources"][0]["url"] == "urn:riskscribe:user-supplied:survey"
    assert original == saved


@pytest.mark.parametrize("table", [
    {"rows": []},
    {"rows": [{"label": "invent a measurement"}]},
    {"rows": [{"value": float("nan")}]},
    {"rows": [{"value": float("inf")}]},
    {"rows": [{"value": [1, 2]}]},
    {"rows": [{"value": "99"}], "columns": [{"name": "value", "type": "number"}]},
    {"rows": [{"value": 1}], "source": {"id": []}},
    {"rows": [{"value": 1}], "id": []},
])
def test_invalid_supplied_values_cannot_become_chart_evidence(table):
    assert evidence.resolve_evidence("Chart", [table])["status"] == "needs_data"


def test_catalog_is_small_and_contains_routing_fields():
    catalog = evidence.available_sources()
    assert len(catalog) == 8
    assert all({"id", "title", "scope", "fields", "aliases", "url", "retrieved_at"} <= item.keys() for item in catalog)
    assert all("rows" not in item for item in catalog)


def test_no_network_credential_or_database_discovery(monkeypatch):
    import socket
    import os

    fail = Mock(side_effect=AssertionError("External connection/credential access is forbidden"))
    monkeypatch.setattr(socket, "create_connection", fail)
    monkeypatch.setattr(os, "getenv", fail)
    assert evidence.resolve_evidence("Global methane concentration 2024")["status"] == "ready"
    assert evidence.resolve_evidence("Precipitation in Mobile County", retrieval_plan=[{"target_id": "precipitation_history"}])["status"] == "needs_data"
    fail.assert_not_called()


def test_existing_retrieval_result_can_be_adapted_only_when_explicitly_injected():
    retriever = Mock(return_value={"targets": {"measurements": {"status": "ok", "records": [{"year": 2024, "value": 17}], "source": {"id": "measurement_service", "title": "Configured observations", "url": "https://example.org/observations"}}}})
    plan = [{"target_id": "measurements"}]
    result = evidence.resolve_evidence("Show supplied service observations", retrieval_plan=plan, entities={"locations": []}, retriever=retriever)
    assert result["status"] == "ready"
    assert result["sources"][0]["provenance"] == "configured_connector"
    retriever.assert_called_once_with(plan, {"locations": []}, limit=10000)

def test_all_columns_include_units_including_inferred_supplied_columns():
    result = evidence.resolve_evidence("Chart", [{"rows": [{"label": "A", "value": 17}]}])
    assert result["status"] == "ready"
    assert all(column["unit"] == "" for column in result["tables"][0]["columns"])
    public = evidence.resolve_evidence("Compare Japan population in 2024")
    assert all("unit" in column for column in public["tables"][0]["columns"])


@pytest.mark.parametrize("field,changed", [
    ("url", "https://different.example/data"),
    ("title", "A different observation receipt"),
    ("snapshot_sha256", "b" * 64),
    ("publisher", "A different publisher"),
])
def test_same_source_id_cannot_overwrite_a_conflicting_receipt(field, changed):
    first = {"id": "one", "rows": [{"value": 1}], "source": {
        "id": "original", "title": "Observations",
        "url": "https://example.org/data", "snapshot_sha256": "a" * 64,
    }}
    second = copy.deepcopy(first)
    second["id"] = "two"
    second["source"][field] = changed
    result = evidence.resolve_evidence("Chart", [first, second])
    assert result["status"] == "needs_data"
    assert "Conflicting source receipts" in result["evidence_notes"][0]
    assert result["sources"] == []


def test_multiple_tables_can_share_one_consistent_original_source_receipt():
    source = {"id": "original", "title": "Observations",
              "url": "https://example.org/data", "snapshot_sha256": "a" * 64}
    tables = [{"id": "one", "rows": [{"value": 1}], "source": source},
              {"id": "two", "rows": [{"value": 2}], "source": source}]
    result = evidence.resolve_evidence("Chart", tables)
    assert result["status"] == "ready"
    assert len(result["sources"]) == 1
    assert result["sources"][0]["snapshot_sha256"] == "a" * 64
    assert [table["rows"][0]["value"] for table in result["tables"]] == [1, 2]


@pytest.mark.parametrize("prompt,rows", [
    ("Compare observations in 2024", [{"year": 2020, "value": 1}]),
    ("Compare observations from 2023 to 2024", [{"year": 2024, "value": 1}]),
    ("Compare observations in 2024", [{"year": 2023, "value": 1}, {"year": 2024, "value": 2}]),
    ("Compare population in Japan in 2024", [{"country": "Brazil", "year": 2024, "value": 1}]),
    ("Compare population in Japan in 2024", [{"country": "Japan", "year": 2024, "value": 1}, {"country": "Brazil", "year": 2024, "value": 2}]),
])
def test_supplied_scope_conflicts_fail_without_changing_original_rows(prompt, rows):
    tables = [{"rows": rows}]
    original = copy.deepcopy(tables)
    result = evidence.resolve_evidence(prompt, tables)
    assert result["status"] == "needs_data"
    assert result["tables"] == []
    assert tables == original


def test_matching_supplied_scopes_and_country_aliases_are_ready():
    tables = [{"rows": [{"year": 2024, "country": "United States", "value": 1}]}]
    result = evidence.resolve_evidence("Compare population in the USA in 2024", tables)
    assert result["status"] == "ready", result["evidence_notes"]
    assert result["tables"][0]["rows"] == tables[0]["rows"]


def test_supplied_scope_can_be_verified_with_explicit_metadata():
    tables = [{"rows": [{"category": "A", "value": 1}],
               "scope": {"years": [2024], "geography": ["Japan"]}}]
    result = evidence.resolve_evidence("Compare population in Japan in 2024", tables)
    assert result["status"] == "ready"
    assert not any("could not be verified" in note for note in result["evidence_notes"])


def test_supplied_unknown_scope_has_specific_visible_warning():
    tables = [{"rows": [{"category": "A", "value": 1}]}]
    result = evidence.resolve_evidence("Compare population in Japan in 2024", tables)
    assert result["status"] == "ready"
    assert any("years could not be verified" in note for note in result["evidence_notes"])
    assert any("geography could not be verified" in note for note in result["evidence_notes"])


def test_supplied_year_metadata_cannot_contradict_rows():
    tables = [{"rows": [{"year": 2020, "value": 1}], "scope": {"years": [2024]}}]
    result = evidence.resolve_evidence("Compare observations in 2024", tables)
    assert result["status"] == "needs_data"
    assert "metadata conflicts" in result["evidence_notes"][0]


def test_multiple_supplied_tables_collectively_cover_requested_years():
    tables = [{"id": "first", "rows": [{"year": 2023, "value": 1}]},
              {"id": "second", "rows": [{"year": 2024, "value": 2}]}]
    result = evidence.resolve_evidence("Compare observations between 2023 and 2024", tables)
    assert result["status"] == "ready", result["evidence_notes"]


def test_configured_connector_failure_is_actionable_and_does_not_leak_details():
    connector = Mock(side_effect=RuntimeError("secret connection-string"))
    result = evidence.resolve_evidence("Retrieve", retrieval_plan=[{"target_id": "observations"}], retriever=connector)
    assert result["status"] == "needs_data"
    assert "secret" not in str(result)

@pytest.mark.parametrize("prompt", [
    "Explain global CO2 emissions from 2000 to 2024",
    "Explain global CO2 emissions and atmospheric concentration from 2000 to 2024",
    "Show global CO2 emissions in ppm from 2000 to 2024",
    "Show global CO2 concentration and annual emissions in 2024",
    "Show global methane and nitrous oxide emissions in 2024",
    "Show global absolute temperature from 2000 to 2024",
    "Show global temperature anomalies as absolute temperatures in 2024",
    "Convert global temperature anomalies to absolute temperatures in 2024",
    "Show global temperature anomalies and absolute temperatures in 2024",
    "Show NOAA methane growth rates from 2015 to 2024",
    "Show precipitation in Canada from 2000 to 2024",
    "Show contiguous-US and Canada precipitation in 2024",
])
def test_missing_requested_measure_never_relabels_available_observations(prompt):
    result = evidence.resolve_evidence(prompt)
    assert result["status"] == "needs_data", prompt
    assert result["tables"] == []
    assert result["sources"] == []


@pytest.mark.parametrize("prompt", [
    "Explain global CO2 concentration from 2000 to 2024 and distinguish concentration from annual emissions",
    "Explain why global CO2 concentration differs from annual emissions in 2024",
    "Show global temperature anomalies, not absolute temperatures, in 2024",
    "Show global temperature anomalies in 2024 without treating anomalies as absolute temperatures",
    "Show global N2O concentration in 2024 and explain why this global record cannot identify particular emission sources",
])
def test_measurement_caveats_are_not_mistaken_for_requested_extra_series(prompt):
    assert evidence.resolve_evidence(prompt)["status"] == "ready"


@pytest.mark.parametrize("dash", ["-", "–", "—"])
def test_year_range_punctuation_never_drops_missing_years(dash):
    ready = evidence.resolve_evidence(f"Global CO2 concentration 2023{dash}2024")
    assert ready["status"] == "ready"
    assert ready["tables"][0]["scope"]["years"] == [2023, 2024]
    missing = evidence.resolve_evidence(f"Global CO2 concentration 2024{dash}2030")
    assert missing["status"] == "needs_data"
    assert "2030" in missing["evidence_notes"][0]

def test_ui_sample_without_dates_receives_honest_receipt_and_valid_manifest():
    from datetime import datetime, timezone
    from clearvis.arxiv.intake import compile_plan
    from clearvis.arxiv.workflow import validate_manifest

    prompt = "Show annual observations from 2022 to 2024 using one chart and two text boxes."
    table = {
        "id": "annual", "title": "Annual observations",
        "columns": [{"name": "year", "type": "number", "unit": "year"},
                    {"name": "value", "type": "number", "unit": "mm"}],
        "rows": [{"year": 2022, "value": 120}, {"year": 2023, "value": 145},
                 {"year": 2024, "value": 132}],
        "source": {"title": "My measurements", "publisher": "User supplied"},
    }
    original = copy.deepcopy(table)
    before = datetime.now(timezone.utc).date().isoformat()
    result = evidence.resolve_evidence(prompt, [table])
    after = datetime.now(timezone.utc).date().isoformat()
    assert result["status"] == "ready"
    source = result["sources"][0]
    assert source["retrieved_at"] in {before, after}
    assert source["date_kind"] == "received"
    assert "not an observation date or the original publisher retrieval date" in source["notes"]
    assert table == original

    plan = {
        "title": "Annual observations in context",
        "style_name": "Evidence followed by interpretation",
        "communication_goal": "Present supplied annual measurements with a bounded takeaway.",
        "items": [
            {"id": "context", "kind": "text", "role": "context",
             "title": "Read the measurement unit",
             "text": "The supplied observations use millimetres and calendar years.",
             "purpose": "Define the measured quantity."},
            {"id": "chart", "kind": "chart", "title": "Measurements across years",
             "table_id": "annual", "x": "year", "y": "value", "task": "trend",
             "basis": "The source observations have an ordered calendar-year axis.",
             "purpose": "Show all supplied observations."},
            {"id": "action", "kind": "text", "role": "action",
             "title": "Keep the comparison bounded",
             "text": "The final supplied observation is {{last}} mm. Compare these observations without inferring causes.",
             "purpose": "Give a traceable result and interpretation limit."},
        ],
        "facts": [{"id": "last", "format_spec": "d",
                   "derivation": {"op": "lookup", "chart_id": "chart",
                                  "field": "value", "filter": {"year": 2024}}}],
        "reading_sequence": ["context", "chart", "action"],
        "adjacency_groups": [],
    }
    manifest = compile_plan(prompt, plan, result)
    assert validate_manifest(manifest)["passed"]
    assert manifest["sources"][0]["retrieved_date"] == source["retrieved_at"]
    assert manifest["factual_assertions"][0]["value"] == 132


@pytest.mark.parametrize("field,value", [
    ("retrieved_at", "2026-02-30"),
    ("retrieved_at", "not-a-date"),
    ("retrieved_at", "2026-11-30T25:99:00Z"),
    ("retrieved_at", 20261130),
    ("retrieved_at", ""),
    ("retrieved_date", "2026-13-01"),
])
def test_invalid_explicit_source_date_stops_at_evidence(field, value):
    result = evidence.resolve_evidence("Chart", [{
        "rows": [{"value": 1}], "source": {field: value},
    }])
    assert result["status"] == "needs_data"
    assert result["tables"] == []
    assert "date" in result["evidence_notes"][0].lower()


@pytest.mark.parametrize("field,value", [
    ("retrieved_at", "2024-02-29"),
    ("retrieved_at", "2026-11-25T14:30:00Z"),
    ("retrieved_date", "2026-11-25"),
])
def test_explicit_source_dates_are_preserved(field, value):
    result = evidence.resolve_evidence("Chart", [{
        "rows": [{"value": 1}], "source": {field: value},
    }])
    assert result["status"] == "ready"
    source = result["sources"][0]
    assert source[field] == value
    assert source["retrieved_at"] == value
    assert source.get("date_kind") != "received"


def test_conflicting_explicit_source_dates_are_not_silently_reconciled():
    result = evidence.resolve_evidence("Chart", [{
        "rows": [{"value": 1}],
        "source": {"retrieved_at": "2026-11-25", "retrieved_date": "2026-11-26"},
    }])
    assert result["status"] == "needs_data"
    assert "disagree" in result["evidence_notes"][0]
