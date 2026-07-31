from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BASELINES = ROOT / "baselines"
if str(BASELINES) not in sys.path:
    sys.path.insert(0, str(BASELINES))

from _common import load_payload  # noqa: E402


class BaselineInputTests(unittest.TestCase):
    def test_frozen_land_cover_values_are_complete(self) -> None:
        payload = load_payload(ROOT / "data" / "cases" / "example_land_cover.json")
        records = payload["factual_content"]["records"]
        observed = {
            item["category"]: item["percent_area"]
            for item in records
        }
        self.assertEqual(
            observed,
            {
                "Forest": 32.63,
                "Wetland": 24.92,
                "Developed": 20.99,
                "Agriculture": 10.74,
                "Grassland": 3.89,
                "Water": 3.19,
                "Shrub": 2.91,
                "Barren": 0.74,
            },
        )

    def test_pipeline_controls_are_not_returned_to_baselines(self) -> None:
        payload = load_payload(ROOT / "data" / "cases" / "example_land_cover.json")
        self.assertEqual(
            set(payload),
            {
                "requirement",
                "factual_content",
            },
        )
        self.assertNotIn("options", payload)
        self.assertNotIn("models", payload)

    def test_reference_example_uses_the_baseline_input_contract(self) -> None:
        payload = load_payload(
            ROOT
            / "examples"
            / "mobile_land_cover_reference"
            / "input.json"
        )
        self.assertEqual(
            payload["requirement"],
            "What is the land cover distribution in Mobile County, Alabama?",
        )
        self.assertEqual(len(payload["factual_content"]["records"]), 8)
        self.assertNotIn("retrieval_snapshot", payload)

    def test_missing_factual_content_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.json"
            path.write_text(
                json.dumps({"requirement": "Show a distribution."}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "factual_content"):
                load_payload(path)


if __name__ == "__main__":
    unittest.main()
