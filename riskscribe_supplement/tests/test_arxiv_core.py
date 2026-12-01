"""Integrity, no-fit behavior and byte reproducibility of the arXiv renderer."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from clearvis.arxiv.layout.chart_selection import canonical_hash
from clearvis.arxiv.workflow import load_templates, run_manifest, validate_manifest


FIXTURE = Path(__file__).parent / "fixtures" / "arxiv_case_01.json"


def freeze(manifest):
    manifest.pop("content_manifest_sha256", None)
    manifest["content_manifest_sha256"] = canonical_hash(manifest)
    return manifest


class ArxivCoreTest(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads(FIXTURE.read_text())
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)

    def test_full_reference_search_reproduces_layout_and_svg(self):
        first = run_manifest(self.manifest, self.output / "first")
        second = run_manifest(deepcopy(self.manifest), self.output / "second")
        self.assertEqual(first["status"], "completed")
        self.assertEqual(first["reference_id"], "GOV-207")
        self.assertEqual(first["status"], second["status"])
        self.assertTrue(first["layout"]["search"]["reference_search_complete"])
        self.assertEqual(first["layout"]["search"]["evaluated_grammar_count"], 0)
        self.assertFalse(first["decoration_executed"])
        for key in ("manifest", "resolved_manifest", "measurement", "retrieval", "layout", "svg", "handoff", "reproduction"):
            self.assertEqual((self.output / "first" / first["artifacts"][key]).read_bytes(),
                             (self.output / "second" / second["artifacts"][key]).read_bytes(), key)
        handoff = json.loads((self.output / "first" / first["artifacts"]["handoff"]).read_text())
        self.assertTrue(handoff["foreground_geometry_locked"])
        self.assertTrue(first["verification"]["svg"]["serialized_scene_matches_measured_geometry"])

    def test_no_fit_has_report_and_removes_stale_deliverables(self):
        for filename in ("infographic.svg", "infographic.png", "decoration_handoff.json"):
            (self.output / filename).write_text("stale success")
        with patch("clearvis.arxiv.workflow.load_templates", return_value=[]):
            result = run_manifest(self.manifest, self.output)
        self.assertEqual(result["status"], "no_feasible_layout")
        self.assertEqual(result["failure"]["code"], "NO_VERIFIED_LAYOUTBANK_FIT")
        self.assertNotIn("svg", result["artifacts"])
        self.assertFalse((self.output / "infographic.svg").exists())
        self.assertFalse((self.output / "decoration_handoff.json").exists())
        self.assertTrue((self.output / "failure.json").exists())

    def test_tampered_text_and_table_are_rejected(self):
        self.manifest["title"] += " changed"
        result = run_manifest(self.manifest, self.output)
        self.assertEqual(result["status"], "validation_failed")
        self.assertIn("hash mismatch", result["failure"]["message"])
        self.manifest = json.loads(FIXTURE.read_text())
        chart = next(i for i in self.manifest["content"] if i["kind"] == "chart")
        chart["table_sha256"] = "0" * 64
        freeze(self.manifest)
        result = run_manifest(self.manifest, self.output)
        self.assertEqual(result["status"], "validation_failed")
        self.assertIn("table hash mismatch", result["failure"]["message"])

    def test_unsupported_chart_intent_is_explicit(self):
        chart = next(i for i in self.manifest["content"] if i["kind"] == "chart")
        chart["chart_constraints"] = {"allowed_types": ["donut"], "basis": "Explicit user constraint"}
        freeze(self.manifest)
        result = run_manifest(self.manifest, self.output)
        self.assertEqual(result["status"], "unsupported_chart")
        self.assertNotIn("svg", result["artifacts"])
        self.assertEqual(result["failure"]["stage"], "chart_selection")

    def test_unknown_source_and_conflicting_role_are_rejected(self):
        self.manifest["content"][0]["source_ids"] = ["missing-source"]
        freeze(self.manifest)
        with self.assertRaisesRegex(ValueError, "Unknown source"):
            validate_manifest(self.manifest)
        self.manifest = json.loads(FIXTURE.read_text())
        self.manifest["story_roles"]["context"].append("title")
        freeze(self.manifest)
        with self.assertRaisesRegex(ValueError, "exactly one story role"):
            validate_manifest(self.manifest)

    def test_user_supplied_source_urns_are_honest_receipts(self):
        for source in self.manifest["sources"]:
            source["url"] = "urn:riskscribe:user-supplied:" + source["source_id"]
        freeze(self.manifest)
        self.assertTrue(validate_manifest(self.manifest)["passed"])

    def test_unsupported_canvas_never_renders(self):
        self.manifest["canvas"]["width"] = 2000
        freeze(self.manifest)
        result = run_manifest(self.manifest, self.output)
        self.assertEqual(result["status"], "validation_failed")
        self.assertEqual(result["failure"]["code"], "MANIFEST_SCHEMA_VIOLATION")
        self.assertFalse((self.output / "infographic.svg").exists())

    def test_arbitrary_content_ids_cannot_inject_svg_attributes(self):
        from xml.etree import ElementTree
        injected_id = 'chart1" onclick="alert(1)'

        def rename(value):
            if isinstance(value, dict):
                return {injected_id if key == "chart1" else key: rename(child)
                        for key, child in value.items()}
            if isinstance(value, list):
                return [rename(child) for child in value]
            return injected_id if value == "chart1" else value

        manifest = freeze(rename(self.manifest))
        result = run_manifest(manifest, self.output)
        self.assertEqual(result["status"], "completed")
        svg = ElementTree.parse(self.output / result["artifacts"]["svg"])
        self.assertTrue(any(node.attrib.get("data-content-id") == injected_id for node in svg.iter()))
        self.assertFalse(any("onclick" in node.attrib for node in svg.iter()))

    def test_optional_png_preserves_declared_canvas_dimensions(self):
        import importlib.util
        import shutil
        import struct
        if not shutil.which("rsvg-convert") and importlib.util.find_spec("cairosvg") is None:
            self.skipTest("No optional PNG renderer installed")
        result = run_manifest(self.manifest, self.output, make_preview=True)
        self.assertEqual(result["status"], "completed")
        if result["preview"]["status"] == "unavailable":
            self.skipTest(result["preview"]["reason"])
        data = (self.output / result["artifacts"]["png"]).read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height),
                         (self.manifest["canvas"]["width"], self.manifest["canvas"]["height"]))

    def test_frozen_bank_is_complete_and_geometry_only(self):
        templates = load_templates()
        self.assertEqual(len(templates), 1519)
        self.assertEqual(len({t["reference_id"] for t in templates}), 1510)
        self.assertEqual(len({t["organization"] for t in templates}), 5)


if __name__ == "__main__":
    unittest.main()
