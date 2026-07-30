from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "riskscribe_sign_test",
    ROOT / "evaluation" / "sign_test.py",
)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class SignTestTests(unittest.TestCase):
    def test_balanced_outcome(self) -> None:
        self.assertAlmostEqual(
            MODULE.exact_two_sided_p_value(5, 5, 0.5),
            1.0,
        )

    def test_all_wins(self) -> None:
        self.assertAlmostEqual(
            MODULE.exact_two_sided_p_value(10, 0, 0.5),
            2.0 / 1024.0,
        )

    def test_no_non_ties(self) -> None:
        self.assertEqual(
            MODULE.exact_two_sided_p_value(0, 0, 0.5),
            1.0,
        )


if __name__ == "__main__":
    unittest.main()
