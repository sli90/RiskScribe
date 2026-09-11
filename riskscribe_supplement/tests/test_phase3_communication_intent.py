from __future__ import annotations

import sys
import unittest
from copy import deepcopy
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from clearvis.phase3_fact_packet import validate_fact_packet  # noqa: E402
from clearvis.phase4_charts import format_kpi_display_value  # noqa: E402
from clearvis.phase3_narrative_llm import (  # noqa: E402
    NarrativeVerificationError,
    validate_narrative_plan,
)
from clearvis.phase3_step1_entities import build_phase3_step1  # noqa: E402
from clearvis.phase3_step2_story_spec import (  # noqa: E402
    build_phase3_step2,
    source_footer_block,
)


RAIN_REQUIREMENT = (
    "Generate a public-facing infographic illustrating monthly rainfall totals "
    "for Jefferson County, Alabama, in 2024. Highlight overall multi-year trends "
    "alongside any unusually wet or dry months critical for emergency management "
    "awareness. Include actionable safety guidelines advising the public on what "
    "precautions to take during extreme wet and dry conditions."
)

SVI_REQUIREMENT = (
    "Summarize the CDC 2022 Social Vulnerability Index (SVI) indicators for Dallas "
    "County, Alabama, focusing on the Socioeconomic Status, Household "
    "Characteristics, and Housing Type & Transportation themes. Highlight key "
    "insights relevant to local emergency planners in a clear, public-friendly "
    "manner to help residents better understand their community's social and "
    "economic landscape."
)


def _rainfall_target() -> dict:
    records = []
    for year in range(2020, 2026):
        for month in range(1, 13):
            value = 2.0 + month / 10.0 + (year - 2020) * 0.05
            if year == 2024 and month == 9:
                value += 3.0
            if year == 2024 and month == 10:
                value -= 1.5
            records.append(
                {
                    "fips_county_code": "01073",
                    "county": "Jefferson",
                    "state_abbr": "AL",
                    "series": "Jefferson",
                    "date": f"{year}-{month:02d}-01",
                    "year": year,
                    "month": month,
                    "precipitation_in": round(value, 2),
                }
            )
    return {
        "status": "ok",
        "target_id": "precipitation_history",
        "records": records,
        "source": {
            "type": "postgres",
            "table": "flai.tblmonthlyprecipitation",
        },
        "summary": {"record_count": len(records)},
    }


def _svi_target() -> dict:
    values = [
        ("Socioeconomic Status", None, 0.8636),
        ("Socioeconomic Status", "Housing Cost Burden", 0.9242),
        ("Household Characteristics", None, 0.8182),
        ("Household Characteristics", "Aged 17 & Younger", 0.8939),
        ("Housing Type & Transportation", None, 0.5909),
        ("Housing Type & Transportation", "No Vehicle", 1.0),
        ("Racial & Ethnic Minority Status", None, 0.9242),
        (
            "Racial & Ethnic Minority Status",
            "Minority (all except white, non-Hispanic)",
            0.9242,
        ),
    ]
    records = [
        {
            "fips_county_code": "01047",
            "county": "Dallas",
            "state_abbr": "AL",
            "release_year": 2022,
            "theme": theme,
            "indicator": indicator,
            "percentile": percentile,
        }
        for theme, indicator, percentile in values
    ]
    return {
        "status": "ok",
        "target_id": "social_vulnerability_historical",
        "records": records,
        "source": {"type": "postgres", "table": "flai.tblsvi2022"},
        "summary": {"record_count": len(records)},
    }


def _override(target_id: str, target: dict, county: str) -> dict:
    return {
        "entities": {
            "locations": [
                {
                    "type": "county",
                    "name": county,
                    "state": "Alabama",
                    "state_abbr": "AL",
                }
            ]
        },
        "data_retrieval": {
            "status": "ok",
            "targets": {target_id: deepcopy(target)},
        },
        "provenance": {"replay": True, "immutable_base": True},
    }


def _run(requirement: str, target_id: str, target: dict, county: str) -> dict:
    step1 = build_phase3_step1(
        requirement,
        use_llm=False,
        require_gazetteer=False,
    )
    return build_phase3_step2(
        step1_payload=step1,
        use_llm_narrative=False,
        retrieve_data=False,
        retrieval_override=_override(target_id, target, county),
    )


class Phase3CommunicationIntentTests(unittest.TestCase):
    def test_svi_status_phrase_does_not_route_as_live_status(self) -> None:
        payload = build_phase3_step1(
            SVI_REQUIREMENT,
            use_llm=True,
            require_gazetteer=False,
            llm_payload_override={
                "topic": "social vulnerability",
                "location": "Dallas County, Alabama",
                "request_type": "status_update",
                "communication_intent": {
                    "audiences": ["emergency_planners"],
                },
            },
        )
        self.assertEqual(payload["record"]["request_type"], "risk_brief")
        target_ids = {
            item["target_id"] for item in payload["supporting_data_targets"]
        }
        self.assertEqual(target_ids, {"social_vulnerability_historical"})

    def test_rainfall_intent_drives_locked_context_and_guidance(self) -> None:
        result = _run(
            RAIN_REQUIREMENT,
            "precipitation_history",
            _rainfall_target(),
            "Jefferson",
        )
        intent = result["step1_record"]["communication_intent"]
        self.assertEqual(
            intent["guidance_topics"],
            ["extreme_wet_conditions", "extreme_dry_conditions"],
        )
        selected = result["retrieval"]["payload"]["data_retrieval"][
            "targets"
        ]["precipitation_history"]["records"]
        self.assertEqual(len(selected), 12)
        self.assertTrue(all(row["year"] == 2024 for row in selected))
        recommendations = result["retrieval"]["payload"]["chart_selection"][
            "recommended_subtypes"
        ]
        self.assertEqual(recommendations[0]["subtype"], "Line Graph")
        facts = {fact["fact_id"]: fact for fact in result["fact_packet"]["facts"]}
        self.assertIn("rainfall.multi_year_trend", facts)
        self.assertIn("rainfall.wet_dry_departures", facts)
        roles = {role["role"]: role for role in result["story_spec"]["roles"]}
        evidence = roles["evidence"]["blocks"][0]
        self.assertIn("Line Graph based on 12 retrieved records", evidence["content"])
        self.assertIn("Jan 2024 to Dec 2024", evidence["content"])
        self.assertIn("Precipitation total over selected period", evidence["content"])
        self.assertEqual(
            evidence["evidence_summary_policy"],
            "fact_packet_class_a_only_v1",
        )
        context_ids = {
            fact_id
            for block in roles["context"]["blocks"]
            for fact_id in block.get("fact_ids") or []
        }
        self.assertIn("rainfall.multi_year_trend", context_ids)
        self.assertIn("rainfall.wet_dry_departures", context_ids)
        action = roles["action"]["blocks"][0]
        self.assertEqual(action["template_id"], "TPL-RAIN-10")
        self.assertNotIn("Each value is paired", " ".join(action["items"]))
        self.assertEqual(
            roles["source"]["blocks"][0]["content"],
            "Sources: FEMA Ready.gov, NOAA/NWS",
        )
        validate_fact_packet(result["fact_packet"])

    def test_rainfall_trend_excludes_incomplete_calendar_years(self) -> None:
        target = _rainfall_target()
        target["records"] = [
            row
            for row in target["records"]
            if row["year"] != 2020 or row["month"] >= 11
        ]
        target["summary"]["record_count"] = len(target["records"])
        result = _run(
            RAIN_REQUIREMENT,
            "precipitation_history",
            target,
            "Jefferson",
        )
        facts = {fact["fact_id"]: fact for fact in result["fact_packet"]["facts"]}
        trend = facts["rainfall.multi_year_trend"]
        years = [item["year"] for item in trend["value"]["annual_totals"]]
        self.assertEqual(years, [2021, 2022, 2023, 2024, 2025])
        self.assertNotIn("from 2020", trend["display"])

    def test_svi_intent_filters_themes_and_drives_planning_content(self) -> None:
        result = _run(
            SVI_REQUIREMENT,
            "social_vulnerability_historical",
            _svi_target(),
            "Dallas",
        )
        self.assertEqual(result["step1_record"]["request_type"], "risk_brief")
        target = result["retrieval"]["payload"]["data_retrieval"]["targets"][
            "social_vulnerability_historical"
        ]
        self.assertEqual(len(target["records"]), 6)
        self.assertEqual(
            {row["theme"] for row in target["records"]},
            {
                "Socioeconomic Status",
                "Household Characteristics",
                "Housing Type & Transportation",
            },
        )
        self.assertTrue(target["content_scope"]["retained_records_are_unmodified"])
        facts = {fact["fact_id"]: fact for fact in result["fact_packet"]["facts"]}
        self.assertIn("svi.requested_theme_percentiles", facts)
        self.assertIn("svi.requested_theme_highlights", facts)
        roles = {role["role"]: role for role in result["story_spec"]["roles"]}
        evidence = roles["evidence"]["blocks"][0]
        self.assertIn("based on 6 retrieved records", evidence["content"])
        self.assertIn("Annual record for 2022", evidence["content"])
        self.assertNotIn(" %", evidence["content"])
        self.assertEqual(
            roles["action"]["blocks"][0]["template_id"],
            "TPL-SVI-02",
        )
        self.assertEqual(
            result["story_spec"]["intent_coverage"]["context_fact_ids"],
            [
                "svi.requested_theme_percentiles",
                "svi.requested_theme_highlights",
            ],
        )
        kpi = next(
            block
            for block in roles["hook_situation"]["blocks"]
            if block["block_type"] == "kpi"
        )
        self.assertIn("No Vehicle", kpi["content"]["label"])
        context_text = " ".join(
            str(block.get("content") or "")
            for block in roles["context"]["blocks"]
        )
        self.assertNotIn("requested", context_text.casefold())
        self.assertNotIn("%", context_text)
        self.assertEqual(
            roles["source"]["blocks"][0]["content"],
            "Sources: CDC/ATSDR SVI",
        )
        validate_fact_packet(result["fact_packet"])

    def test_percentile_kpi_uses_rank_not_share_notation(self) -> None:
        value, unit = format_kpi_display_value(
            100.0,
            "%",
            "No Vehicle percentile rank",
        )
        self.assertEqual(value, "100th percentile")
        self.assertEqual(unit, "percentile")

    def test_public_copy_rejects_pipeline_language(self) -> None:
        result = _run(
            SVI_REQUIREMENT,
            "social_vulnerability_historical",
            _svi_target(),
            "Dallas",
        )
        plan = deepcopy(result["narrative_contract"]["plan"])
        plan["context_blocks"][1]["text"] = (
            "Within the requested themes, Housing Cost Burden 92.42, "
            "Aged 17 & Younger 89.39, and No Vehicle 100."
        )
        with self.assertRaisesRegex(
            NarrativeVerificationError,
            "public_copy_uses_pipeline_language:requested",
        ):
            validate_narrative_plan(plan, result["fact_packet"])

    def test_source_footer_hides_database_table_names(self) -> None:
        retrieval_payload = {
            "data_retrieval": {
                "targets": {
                    "social_vulnerability_historical": {
                        "status": "ok",
                        "records": [{"percentile": 0.86}],
                        "source": {
                            "type": "postgres",
                            "table": "flai.tblsvi",
                        },
                    }
                }
            }
        }
        footer = source_footer_block(
            retrieval_payload,
            [{"source_labels": ["CDC/ATSDR SVI"]}],
        )

        self.assertIsNotNone(footer)
        self.assertEqual(footer["content"], "Sources: CDC/ATSDR SVI")
        self.assertNotIn("flai.", footer["content"])
        self.assertEqual(footer["source_tables"], ["flai.tblsvi"])

    def test_table_only_source_uses_public_safe_fallback(self) -> None:
        retrieval_payload = {
            "data_retrieval": {
                "targets": {
                    "land_cover_distribution": {
                        "status": "ok",
                        "records": [{"category": "Forest"}],
                        "source": {
                            "type": "postgres",
                            "table": "flai.tbllandcover",
                        },
                    }
                }
            }
        }
        footer = source_footer_block(retrieval_payload, [])

        self.assertIsNotNone(footer)
        self.assertEqual(footer["content"], "Sources: RiskScribe data snapshot")
        self.assertNotIn("flai.", footer["content"])
        self.assertEqual(footer["source_tables"], ["flai.tbllandcover"])


if __name__ == "__main__":
    unittest.main()
