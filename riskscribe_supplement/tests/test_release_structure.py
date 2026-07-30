from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ReleaseStructureTests(unittest.TestCase):
    def test_public_entry_points_exist(self) -> None:
        expected = [
            "REVIEWER_QUICK_START.md",
            "preprocessing/run_detection.py",
            "preprocessing/extract_features.py",
            "preprocessing/build_ltsim_matrix.py",
            "discovery/consensus_clustering.py",
            "discovery/stability.py",
            "discovery/coverage.py",
            "discovery/level2_variants.py",
            "discovery/build_layoutbank_catalog.py",
            "runtime/run_pipeline.py",
            "baselines/run_image_gen.py",
            "baselines/run_code_interpreter.py",
            "evaluation/fidelity_check.py",
            "evaluation/layout_validity.py",
            "evaluation/story_completeness.py",
            "evaluation/element_coverage.py",
            "evaluation/referenced_judge.py",
            "evaluation/sign_test.py",
            "evaluation/make_tables.py",
        ]
        missing = [path for path in expected if not (ROOT / path).is_file()]
        self.assertEqual(missing, [])

    def test_experimental_reviewer_is_not_released(self) -> None:
        self.assertFalse(
            (ROOT / "src" / "clearvis" / "experimental_multiagent").exists()
        )

    def test_no_raw_corpus_assets_are_bundled(self) -> None:
        raw_dir = ROOT / "data" / "raw"
        files = [
            path
            for path in raw_dir.rglob("*")
            if path.is_file() and path.name != "README.md"
        ]
        self.assertEqual(files, [])


if __name__ == "__main__":
    unittest.main()
