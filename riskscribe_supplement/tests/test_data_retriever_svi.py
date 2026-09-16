from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from clearvis import data_retriever  # noqa: E402


COUNTY = {
    "fips_county_code": "01047",
    "county": "Dallas",
    "state_abbr": "AL",
}


def _svi_row(
    theme: str,
    indicator: str | None,
    percentile: float,
) -> dict[str, object]:
    return {
        "release_year": 2022,
        "theme": theme,
        "indicator": indicator,
        "percentile": percentile,
        "overall_national": 0.8925,
        "overall_state": 0.8485,
    }


class SviRetrievalDeduplicationTests(unittest.TestCase):
    def test_query_deduplicates_logical_rows_before_limit(self) -> None:
        captured: dict[str, object] = {}

        def fake_fetch_all(_conn, query, params=()):
            captured["query"] = query
            captured["params"] = params
            return []

        with (
            patch.object(data_retriever, "table_exists", return_value=True),
            patch.object(data_retriever, "fetch_all", side_effect=fake_fetch_all),
        ):
            payload = data_retriever.retrieve_svi(object(), COUNTY, 50)

        normalized_query = " ".join(str(captured["query"]).lower().split())
        self.assertIn("row_number() over", normalized_query)
        self.assertIn(
            "partition by s.fips_county_code, s.release_year, "
            "s.idsvitheme, s.idsvivariable",
            normalized_query,
        )
        self.assertIn("order by s.idsvirecord desc", normalized_query)
        self.assertLess(
            normalized_query.index("where duplicate_rank = 1"),
            normalized_query.index("limit %s"),
        )
        self.assertEqual(captured["params"], ("01047", 50))
        self.assertEqual(payload["summary"]["record_count"], 0)

    def test_defensive_pass_removes_duplicate_indicator_rows(self) -> None:
        latest = _svi_row(
            "Housing Type & Transportation",
            "Housing Cost Burden",
            0.9242,
        )
        stale_duplicate = _svi_row(
            "Housing Type & Transportation",
            "Housing Cost Burden",
            0.1111,
        )
        no_vehicle = _svi_row(
            "Housing Type & Transportation",
            "No Vehicle",
            1.0,
        )

        with (
            patch.object(data_retriever, "table_exists", return_value=True),
            patch.object(
                data_retriever,
                "fetch_all",
                return_value=[latest, stale_duplicate, no_vehicle],
            ),
        ):
            payload = data_retriever.retrieve_svi(object(), COUNTY, 50)

        self.assertEqual(payload["records"], [latest, no_vehicle])
        self.assertEqual(payload["summary"]["record_count"], 2)

    def test_theme_summary_rows_remain_distinct_across_themes(self) -> None:
        socioeconomic = _svi_row("Socioeconomic Status", None, 0.8636)
        household = _svi_row("Household Characteristics", None, 0.8182)
        housing = _svi_row("Housing Type & Transportation", None, 0.5909)

        observed = data_retriever.deduplicate_svi_rows(
            [socioeconomic, socioeconomic.copy(), household, housing]
        )

        self.assertEqual(observed, [socioeconomic, household, housing])


if __name__ == "__main__":
    unittest.main()
