from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from clearvis.phase4_charts import render_chart  # noqa: E402


def binding(subtype: str) -> dict:
    return {
        "binding_id": "chart_binding",
        "source": "test_target",
        "content_payload": {"chart_subtype": subtype},
    }


DATA_CONTEXT = {
    "targets": {
        "test_target": {
            "records": [{"category": "A", "value": 1}],
        }
    }
}


class Phase4ChartDispatchTests(unittest.TestCase):
    def test_line_graph_is_dispatched_explicitly(self) -> None:
        expected = ("<line-chart />", {"renderer": "line"})
        with patch("clearvis.phase4_charts.render_line", return_value=expected) as renderer:
            actual = render_chart(binding("Line Graph"), DATA_CONTEXT, {}, {})

        self.assertEqual(actual, expected)
        renderer.assert_called_once()

    def test_unknown_subtype_fails_instead_of_becoming_a_line_chart(self) -> None:
        with self.assertRaisesRegex(ValueError, "refusing to silently render"):
            render_chart(binding("Mystery Chart"), DATA_CONTEXT, {}, {})


if __name__ == "__main__":
    unittest.main()
