from __future__ import annotations

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from clearvis.phase3_step5_scaffold_binding import content_payload  # noqa: E402


class ScaffoldChartPayloadTests(unittest.TestCase):
    def test_chart_evidence_summary_does_not_replace_encoding_contract(self) -> None:
        payload = content_payload(
            {
                "block_type": "chart",
                "content": "Evidence summary for readers",
                "chart_subtype": "Horizontal Bar",
                "source_targets": ["social_vulnerability_historical"],
                "chart_title": "Historical social vulnerability",
            }
        )

        self.assertIsInstance(payload, dict)
        self.assertEqual(payload["chart_subtype"], "Horizontal Bar")
        self.assertEqual(
            payload["source_targets"],
            ["social_vulnerability_historical"],
        )
        self.assertEqual(payload["evidence_summary"], "Evidence summary for readers")

    def test_narrative_content_keeps_existing_string_payload(self) -> None:
        self.assertEqual(
            content_payload({"block_type": "paragraph", "content": "Public copy"}),
            "Public copy",
        )


if __name__ == "__main__":
    unittest.main()
