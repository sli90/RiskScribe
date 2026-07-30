from __future__ import annotations

import csv
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class FrozenArtifactTests(unittest.TestCase):
    def test_layoutbank_configuration(self) -> None:
        config = json.loads(
            (ROOT / "configs" / "layoutbank.json").read_text(encoding="utf-8")
        )
        self.assertEqual(config["usable_documents"], 410)
        self.assertEqual(config["level1"]["selected_k"], 4)
        self.assertEqual(config["level1"]["bootstrap_runs"], 100)
        self.assertEqual(config["level2"]["candidate_k"], [2, 3])

    def test_corpus_manifest_counts(self) -> None:
        with (ROOT / "data" / "corpus_manifest.csv").open(
            newline="",
            encoding="utf-8-sig",
        ) as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 419)
        usable = [row for row in rows if row["usable"].lower() == "true"]
        self.assertEqual(len(usable), 410)
        self.assertEqual(sum(row["split"] == "train" for row in usable), 328)
        self.assertEqual(sum(row["split"] == "test" for row in usable), 82)

    def test_chart30_compact_records(self) -> None:
        records = ROOT / "data" / "run_records" / "chart30"
        summary = json.loads(
            (records / "summary.json").read_text(encoding="utf-8")
        )
        self.assertEqual(summary["counts"]["attempted"], 30)
        self.assertEqual(summary["counts"]["pipeline_completed"], 30)
        self.assertEqual(summary["counts"]["review_approved"], 26)
        case_dirs = [
            path for path in (records / "cases").iterdir() if path.is_dir()
        ]
        self.assertEqual(len(case_dirs), 30)

    def test_review_configuration(self) -> None:
        config = json.loads(
            (ROOT / "configs" / "review.json").read_text(encoding="utf-8")
        )
        self.assertEqual(config["max_review_rounds"], 2)
        self.assertEqual(set(config["metrics"]), {
            "immutable_safety",
            "semantic_accuracy",
            "visual_readability",
            "layout_efficiency",
            "aesthetic_integration",
        })
        self.assertTrue(
            all(value["threshold"] == 0 for value in config["metrics"].values())
        )


if __name__ == "__main__":
    unittest.main()
