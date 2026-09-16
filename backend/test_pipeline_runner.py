from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import patch

try:
    from backend import pipeline_runner
except ModuleNotFoundError:  # workspace-root discovery in the parent platform repo
    from riskscribe.backend import pipeline_runner


def phase2_payload(*, retrieval_status: str, target_status: str, records=None) -> dict:
    return {
        "retrieval_plan": [
            {
                "target_id": "precipitation_prediction",
                "label": "Forecast precipitation",
            }
        ],
        "data_retrieval": {
            "status": retrieval_status,
            "targets": {
                "precipitation_prediction": {
                    "status": target_status,
                    "target_id": "precipitation_prediction",
                    "records": [] if records is None else records,
                }
            },
        },
    }


class DataAvailabilityClassifierTests(unittest.TestCase):
    def test_supported_target_with_records_is_available(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"date": "2026-09-15", "precipitation_in": 1.2}],
        )

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("available", result["status"])
        self.assertEqual([], result["missing_targets"])

    def test_explicit_missing_secondary_source_blocks_multi_source_request(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"event_count": 2}],
        )
        phase2["retrieval_plan"][0].update(
            {
                "target_id": "flood_history",
                "label": "Flood History",
                "priority": 1,
                "trigger_words": ["flood", "flood history"],
            }
        )
        phase2["data_retrieval"]["targets"] = {
            "flood_history": {
                "status": "ok",
                "records": [{"event_count": 2}],
            },
            "critical_infrastructure": {
                "status": "not_available",
                "records": [],
            },
        }
        phase2["retrieval_plan"].append(
            {
                "target_id": "critical_infrastructure",
                "label": "Critical Infrastructure",
                "priority": 2,
                "trigger_words": ["critical infrastructure"],
            }
        )

        result = pipeline_runner.classify_data_availability(
            phase2,
            request="Combine flood history and critical infrastructure for Marshall County.",
        )

        self.assertEqual("missing", result["status"])
        self.assertEqual("critical_infrastructure", result["missing_targets"][0]["id"])

    def test_svi_theme_scope_does_not_apply_to_other_required_sources(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"date": "2022-01-01", "precipitation_in": 2.1}],
        )
        phase2["retrieval_plan"][0].update(
            {
                "target_id": "precipitation_history",
                "label": "Precipitation History",
                "priority": 1,
                "trigger_words": ["precipitation"],
                "retrieval_kind": "historical_observation",
            }
        )
        phase2["retrieval_plan"].append(
            {
                "target_id": "social_vulnerability_historical",
                "label": "Social Vulnerability (Historical)",
                "priority": 2,
                "trigger_words": ["social vulnerability"],
                "retrieval_kind": "historical_social_index",
            }
        )
        phase2["data_retrieval"]["targets"] = {
            "precipitation_history": {
                "status": "ok",
                "records": [{"date": "2022-01-01", "precipitation_in": 2.1}],
            },
            "social_vulnerability_historical": {
                "status": "ok",
                "records": [
                    {
                        "release_year": 2022,
                        "theme": "Socioeconomic Status",
                        "percentile": 0.7,
                    }
                ],
            },
        }
        phase2["content_scope"] = {
            "requested_themes": ["Socioeconomic Status"],
        }

        result = pipeline_runner.classify_data_availability(
            phase2,
            request="Combine 2022 precipitation and social vulnerability for Dallas County.",
        )

        self.assertEqual("available", result["status"])
        self.assertEqual([], result["missing_targets"])

    def test_unsupported_target_is_confirmed_missing(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="no_target_data",
            target_status="not_available",
        )

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("missing", result["status"])
        self.assertEqual(
            [
                {
                    "id": "precipitation_prediction",
                    "label": "Forecast precipitation",
                    "reason": "This data is not available in the configured database.",
                }
            ],
            result["missing_targets"],
        )

    def test_successful_query_with_no_rows_is_confirmed_missing(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[],
        )

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("missing", result["status"])
        self.assertIn("No records", result["missing_targets"][0]["reason"])

    def test_zero_flood_events_is_valid_data_not_missing_coverage(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[],
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "historical_event_record"

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("available", result["status"])
        self.assertEqual([], result["missing_targets"])

    def test_time_scope_without_matching_records_is_confirmed_missing(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="unavailable",
            records=[],
        )
        phase2["data_retrieval"]["targets"]["precipitation_prediction"]["summary"] = {
            "unavailable_reason": "No retrieved records match the requested time scope."
        }

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("missing", result["status"])
        self.assertIn("time scope", result["missing_targets"][0]["reason"])

    def test_no_records_status_is_confirmed_missing(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="no_records",
            records=[],
        )
        phase2["data_retrieval"]["targets"]["precipitation_prediction"]["message"] = (
            "No row matched the county name."
        )

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("missing", result["status"])
        self.assertIn("county", result["missing_targets"][0]["reason"])

    def test_partial_requested_year_range_is_missing(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"date": "2025-01-01", "precipitation_in": 1.2}],
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "historical_observation"
        phase2["selection_scope"] = {
            "requested_time_context": {"years": [2024, 2025]},
        }

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("missing", result["status"])
        self.assertIn("2024", result["missing_targets"][0]["reason"])

    def test_incomplete_monthly_year_is_missing(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"date": "2024-01-01", "year": 2024, "month": 1}],
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "historical_observation"
        phase2["selection_scope"] = {
            "requested_time_context": {"years": [2024]},
        }

        result = pipeline_runner.classify_data_availability(
            phase2,
            request="Show monthly precipitation totals for 2024.",
        )

        self.assertEqual("missing", result["status"])
        self.assertIn("11 requested month", result["missing_targets"][0]["reason"])

    def test_complete_monthly_category_records_are_available(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"category": f"2025-{month:02d}"} for month in range(1, 13)],
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "historical_observation"
        phase2["selection_scope"] = {
            "requested_time_context": {"years": [2025]},
        }

        result = pipeline_runner.classify_data_availability(
            phase2,
            request="Show monthly precipitation totals for 2025.",
        )

        self.assertEqual("available", result["status"])

    def test_current_year_monthly_request_does_not_require_future_months(self) -> None:
        today = date.today()
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[
                {"date": f"{today.year}-{month:02d}-01"}
                for month in range(1, today.month + 1)
            ],
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "historical_observation"
        phase2["selection_scope"] = {
            "requested_time_context": {"years": [today.year]},
        }

        result = pipeline_runner.classify_data_availability(
            phase2,
            request=f"Show monthly precipitation totals for {today.year}.",
        )

        self.assertEqual("available", result["status"])

    def test_named_month_request_only_requires_that_month(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"date": "2024-01-01"}],
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "historical_observation"
        phase2["selection_scope"] = {
            "requested_time_context": {"years": [2024]},
        }

        result = pipeline_runner.classify_data_availability(
            phase2,
            request="Show the monthly precipitation total for January 2024.",
        )

        self.assertEqual("available", result["status"])

    def test_monthly_completeness_is_checked_per_series(self) -> None:
        records = [
            {"category": f"2024-{month:02d}", "series": "Mobile"}
            for month in range(1, 13)
        ] + [
            {"category": f"2024-{month:02d}", "series": "Baldwin"}
            for month in range(1, 12)
        ]
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=records,
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "historical_observation"
        phase2["selection_scope"] = {
            "requested_time_context": {"years": [2024]},
        }

        result = pipeline_runner.classify_data_availability(
            phase2,
            request="Compare monthly precipitation for Mobile and Baldwin in 2024.",
        )

        self.assertEqual("missing", result["status"])
        self.assertIn("Baldwin", result["missing_targets"][0]["reason"])
        self.assertIn("2024-12", result["missing_targets"][0]["reason"])

    def test_wholly_absent_requested_county_series_is_missing(self) -> None:
        records = [
            {"category": f"2024-{month:02d}", "series": "Mobile"}
            for month in range(1, 13)
        ]
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=records,
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "historical_observation"
        phase2["selection_scope"] = {
            "requested_time_context": {"years": [2024]},
        }
        phase2["data_retrieval"]["targets"]["precipitation_prediction"][
            "resolved_counties"
        ] = [
            {"county": "Mobile", "state_abbr": "AL"},
            {"county": "Baldwin", "state_abbr": "AL"},
        ]

        result = pipeline_runner.classify_data_availability(
            phase2,
            request="Compare monthly precipitation for Mobile and Baldwin in 2024.",
        )

        self.assertEqual("missing", result["status"])
        self.assertIn("Baldwin", result["missing_targets"][0]["reason"])

    def test_named_month_range_requires_intervening_months(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"category": "2024-01"}, {"category": "2024-03"}],
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "historical_observation"
        phase2["selection_scope"] = {
            "requested_time_context": {"years": [2024]},
        }

        result = pipeline_runner.classify_data_availability(
            phase2,
            request="Show monthly precipitation from January through March 2024.",
        )

        self.assertEqual("missing", result["status"])
        self.assertIn("2024-02", result["missing_targets"][0]["reason"])

    def test_cross_year_named_month_range_uses_contiguous_periods(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[
                {"category": "2024-11"},
                {"category": "2024-12"},
                {"category": "2025-01"},
                {"category": "2025-02"},
            ],
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "historical_observation"
        phase2["selection_scope"] = {
            "requested_time_context": {"years": [2024, 2025]},
        }

        result = pipeline_runner.classify_data_availability(
            phase2,
            request=(
                "Show monthly precipitation from November 2024 through February 2025."
            ),
        )

        self.assertEqual("available", result["status"])

    def test_undated_records_cannot_answer_explicit_historical_year(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"category": "Forest", "percent_area": 32.6}],
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "categorical_distribution"
        phase2["selection_scope"] = {
            "requested_time_context": {"years": [1990]},
        }

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("missing", result["status"])
        self.assertIn("no year information", result["missing_targets"][0]["reason"])

    def test_partial_requested_theme_coverage_is_missing(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"theme": "Socioeconomic Status", "percentile": 0.7}],
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "historical_social_index"
        phase2["content_scope"] = {
            "requested_themes": ["Socioeconomic Status", "Household Characteristics"],
        }

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("missing", result["status"])
        self.assertIn("household characteristics", result["missing_targets"][0]["reason"])

    def test_historical_fallback_cannot_answer_current_sensor_request(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"observation_period": "2023", "stage_ft": 3.2}],
        )
        phase2["retrieval_plan"][0]["retrieval_kind"] = "current_sensor_status"
        target = phase2["data_retrieval"]["targets"]["precipitation_prediction"]
        target["semantic_quality"] = {"current_claim_allowed": False}

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("missing", result["status"])
        self.assertIn("historical fallback", result["missing_targets"][0]["reason"])

    def test_unresolved_location_in_multi_county_request_is_missing(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"date": "2025-01-01", "precipitation_in": 1.2}],
        )
        phase2["entities"] = {
            "locations": [
                {"name": "Mobile County", "raw": "Mobile County, Alabama"},
                {"name": "Imaginary County", "raw": "Imaginary County, Alabama"},
            ]
        }
        phase2["data_retrieval"]["resolved_counties"] = [
            {"county": "Mobile", "state_abbr": "AL"}
        ]

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("missing", result["status"])
        self.assertEqual("requested_locations", result["missing_targets"][-1]["id"])
        self.assertIn("Imaginary", result["missing_targets"][-1]["reason"])

    def test_target_level_county_resolution_metadata_is_supported(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"date": "2025-01-01", "precipitation_in": 1.2}],
        )
        phase2["entities"] = {
            "locations": [
                {"name": "Baldwin County", "raw": "Baldwin County, Alabama"},
                {"name": "Madison County", "raw": "Madison County, Alabama"},
            ]
        }
        phase2["data_retrieval"]["targets"]["precipitation_prediction"][
            "resolved_counties"
        ] = [
            {"county": "Baldwin", "state_abbr": "AL"},
            {"county": "Madison", "state_abbr": "AL"},
        ]

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("available", result["status"])

    def test_multi_county_target_with_only_first_county_records_is_missing(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"category": "Forest", "percent_area": 32.6}],
        )
        phase2["retrieval_plan"][0].update(
            {
                "target_id": "land_cover_distribution",
                "label": "Land Cover Distribution",
                "retrieval_kind": "categorical_distribution",
            }
        )
        target = phase2["data_retrieval"]["targets"].pop(
            "precipitation_prediction"
        )
        target["resolved_county"] = {
            "county": "Mobile",
            "state_abbr": "AL",
        }
        phase2["data_retrieval"]["targets"]["land_cover_distribution"] = target
        phase2["entities"] = {
            "locations": [
                {
                    "type": "county",
                    "name": "Mobile County",
                    "raw": "Mobile County, Alabama",
                },
                {
                    "type": "county",
                    "name": "Baldwin County",
                    "raw": "Baldwin County, Alabama",
                },
            ]
        }
        # Both counties resolve, but this target queried only the first one.
        phase2["data_retrieval"]["resolved_counties"] = [
            {"county": "Mobile", "state_abbr": "AL"},
            {"county": "Baldwin", "state_abbr": "AL"},
        ]

        result = pipeline_runner.classify_data_availability(
            phase2,
            request="Compare land cover in Mobile and Baldwin counties.",
        )

        self.assertEqual("missing", result["status"])
        self.assertEqual("land_cover_distribution", result["missing_targets"][0]["id"])
        self.assertIn("Baldwin County", result["missing_targets"][0]["reason"])

    def test_partial_connection_failure_does_not_claim_location_data_is_missing(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="partial",
            target_status="ok",
            records=[{"stage_ft": 4.2}],
        )
        phase2["entities"] = {
            "locations": [
                {"name": "Mobile County", "raw": "Mobile County, Alabama"},
                {"name": "Baldwin County", "raw": "Baldwin County, Alabama"},
            ]
        }
        phase2["data_retrieval"]["connection"] = {
            "status": "connection_error",
        }
        phase2["data_retrieval"]["targets"]["precipitation_prediction"][
            "resolved_counties"
        ] = [{"county": "Mobile", "state_abbr": "AL"}]

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("available", result["status"])

    def test_missing_supporting_target_does_not_block_available_primary_data(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="ok",
            target_status="ok",
            records=[{"stage_ft": 4.2}],
        )
        phase2["retrieval_plan"][0]["priority"] = 1
        phase2["retrieval_plan"].append(
            {
                "target_id": "flood_inundation_noaa",
                "label": "Flood inundation",
                "priority": 2,
            }
        )
        phase2["data_retrieval"]["targets"]["flood_inundation_noaa"] = {
            "status": "not_available",
            "records": [],
        }

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("available", result["status"])
        self.assertEqual([], result["missing_targets"])

    def test_connection_error_is_not_misclassified_as_missing_data(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="connection_error",
            target_status="connection_error",
        )

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("available", result["status"])
        self.assertEqual([], result["missing_targets"])
        self.assertIn("failed temporarily", result["message"])

    def test_connection_error_with_requested_themes_is_not_missing_data(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="connection_error",
            target_status="connection_error",
        )
        phase2["content_scope"] = {
            "requested_themes": ["Socioeconomic Status"],
        }

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("available", result["status"])
        self.assertEqual([], result["missing_targets"])

    def test_not_requested_preserves_offline_scaffold_runs(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="not_requested",
            target_status="not_available",
        )

        result = pipeline_runner.classify_data_availability(phase2)

        self.assertEqual("available", result["status"])
        self.assertEqual([], result["missing_targets"])


class RetrievalLimitTests(unittest.TestCase):
    def test_explicit_historical_year_fetches_a_broad_snapshot(self) -> None:
        step1 = {"record": {"communication_intent": {}}}

        result = pipeline_runner.retrieval_limit_for_request(
            step1,
            "Show monthly precipitation totals for Mobile County in 1990.",
        )

        self.assertEqual(
            pipeline_runner.EXPLICIT_TIME_SCOPE_RETRIEVAL_LIMIT,
            result,
        )

    def test_request_without_explicit_year_keeps_the_normal_limit(self) -> None:
        step1 = {"record": {"communication_intent": {}}}

        result = pipeline_runner.retrieval_limit_for_request(
            step1,
            "Show recent precipitation for Mobile County.",
        )

        self.assertEqual(50, result)

class PipelineEarlyStopTests(unittest.TestCase):
    def test_missing_data_stops_before_story_and_layout_generation(self) -> None:
        phase2 = phase2_payload(
            retrieval_status="no_target_data",
            target_status="not_available",
        )
        prepared = {"retrieval_payload": phase2}
        step1 = {"record": {"communication_intent": {}}}

        with (
            patch.object(pipeline_runner, "build_phase3_step1", return_value=step1),
            patch.object(pipeline_runner, "prepare_phase2_retrieval", return_value=prepared),
            patch.object(pipeline_runner, "build_phase3_step2") as build_story,
            patch.object(pipeline_runner, "build_phase3_step3") as build_framework,
        ):
            result = pipeline_runner.run(
                "Forecast precipitation in Baldwin County, Alabama",
                chart=None,
                framework=None,
                variant=None,
                retrieve=True,
            )

        self.assertEqual("data_missing", result["status"])
        self.assertEqual("missing", result["data_availability"]["status"])
        self.assertNotIn("step2", result)
        build_story.assert_not_called()
        build_framework.assert_not_called()


if __name__ == "__main__":
    unittest.main()
