from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from clearvis.runtime_input import load_retrieval_override  # noqa: E402


EXAMPLE_DIR = ROOT / "examples" / "mobile_land_cover_reference"
INPUT_PATH = EXAMPLE_DIR / "input.json"


class OfflinePipelineInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.input_entry = json.loads(INPUT_PATH.read_text(encoding="utf-8"))
        cls.override = load_retrieval_override(
            cls.input_entry,
            input_path=INPUT_PATH,
            default_base_dir=ROOT,
        )

    def test_offline_controls_disable_database_dependencies(self) -> None:
        options = self.input_entry["options"]
        self.assertFalse(options["retrieve_data"])
        self.assertFalse(options["require_gazetteer"])
        self.assertEqual(options["review_mode"], "review-and-revise")
        self.assertEqual(options["max_review_rounds"], 2)

    def test_override_resolves_relative_to_input(self) -> None:
        self.assertIsInstance(self.override, dict)
        target = self.override["data_retrieval"]["targets"][
            "land_cover_distribution"
        ]
        self.assertEqual(target["status"], "ok")
        self.assertEqual(len(target["records"]), 8)

    def test_override_matches_the_frozen_snapshot(self) -> None:
        target_records = self.override["data_retrieval"]["targets"][
            "land_cover_distribution"
        ]["records"]
        self.assertEqual(
            target_records,
            self.input_entry["retrieval_snapshot"]["records"],
        )

    def test_reference_chart_and_layout_are_pinned(self) -> None:
        options = self.input_entry["options"]
        self.assertEqual(options["chart_subtype_choice"], "Treemap")
        self.assertEqual(
            options["layout_selection_mode"],
            "atom_compatible",
        )
        self.assertEqual(
            options["layout_document_choice"],
            "010_22-331327-HUS-small-infographic-Hospital-use",
        )


if __name__ == "__main__":
    unittest.main()
