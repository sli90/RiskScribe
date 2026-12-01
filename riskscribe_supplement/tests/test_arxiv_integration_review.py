"""Regression cases found by an independent review of the intake boundary."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from clearvis.arxiv.evidence import resolve_evidence
from clearvis.arxiv.intake import IntakeError, _sources, compile_plan, prepare_manifest, requested_counts
from clearvis.arxiv.workflow import validate_manifest


REQUEST = "Create 1 chart and 2 text boxes using the supplied data."


def evidence_and_plan():
    evidence = resolve_evidence(REQUEST, supplied_tables=[{
        "id": "observations", "columns": [
            {"name": "category", "type": "string", "unit": ""},
            {"name": "value", "type": "number", "unit": "people"}],
        "rows": [{"category": "A", "value": 10}, {"category": "B", "value": 20}],
        "source": {"id": "survey", "title": "Provided survey", "retrieved_at": "2026-11-30"},
    }])
    plan = {"title": "Compare supplied observations", "style_name": "Evidence and interpretation",
            "communication_goal": "Explain the observed difference",
            "items": [
                {"id": "context", "kind": "text", "role": "context", "title": "Study scope",
                 "text": "The chart retains the supplied observations.", "purpose": "Explain the source scope"},
                {"id": "chart1", "kind": "chart", "title": "Values by category", "table_id": "observations",
                 "x": "category", "y": "value", "task": "compare_values", "basis": "Compare the provided categories",
                 "purpose": "Present the evidence"},
                {"id": "action", "kind": "text", "role": "action", "title": "Reading the result",
                 "text": "The maximum is {{maximum}} people.", "purpose": "Interpret the observed maximum"}],
            "facts": [{"id": "maximum", "format_spec": "d",
                       "derivation": {"op": "max", "chart_id": "chart1", "field": "value"}}],
            "reading_sequence": ["context", "chart1", "action"]}
    return evidence, plan


class IntakeReviewTest(unittest.TestCase):
    def test_chart_titles_cannot_introduce_unbound_numeric_claims(self):
        evidence, plan = evidence_and_plan()
        plan["items"][1]["title"] = "Flood risk rose 900 percent"
        with self.assertRaises(IntakeError):
            compile_plan(REQUEST, plan, evidence)

    def test_count_with_chart_family_modifier_is_enforced(self):
        self.assertEqual(requested_counts("Create two bar charts and three text boxes."),
                         {"charts": 2, "texts": 3})

    def test_selected_geographies_are_not_an_implicit_complete_partition(self):
        evidence, plan = evidence_and_plan()
        plan["items"][1].update(task="part_to_whole", denominator="state population", complete_partition=True)
        with self.assertRaises(IntakeError):
            compile_plan("Show population shares among selected counties with 1 chart and 2 text boxes.", plan, evidence)

    def test_conflicting_source_receipts_are_not_silently_overwritten(self):
        evidence, _ = evidence_and_plan()
        second = deepcopy(evidence["tables"][0])
        second["id"] = "other_observations"
        second["source"]["url"] = "https://example.org/other-survey"
        second["source"]["snapshot_sha256"] = "a" * 64
        evidence["tables"].append(second)
        with self.assertRaises((IntakeError, ValueError)):
            _sources(evidence)

    def test_saved_source_file_matches_its_declared_hash(self):
        import hashlib
        evidence, plan = evidence_and_plan()
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            manifest, _ = prepare_manifest(REQUEST, evidence, out, plan=plan)
            for source in manifest["sources"]:
                raw_file = out / source["raw_file"]
                self.assertTrue(raw_file.is_file())
                self.assertEqual(hashlib.sha256(raw_file.read_bytes()).hexdigest(), source["sha256"])

    def test_service_failure_removes_partial_deliverables(self):
        from unittest.mock import patch
        from clearvis.arxiv.service import generate

        def interrupted_render(manifest, output_dir, **kwargs):
            (output_dir / "infographic.svg").write_text("<svg/>")
            (output_dir / "decoration_handoff.json").write_text("{}")
            raise RuntimeError("Injected interruption after partial write")

        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "run"
            with patch("clearvis.arxiv.service.run_manifest", side_effect=interrupted_render):
                result = generate({"manifest": {"requirement": "test"}}, out)
            self.assertNotEqual(result["status"], "completed")
            self.assertFalse((out / "infographic.svg").exists())
            self.assertFalse((out / "decoration_handoff.json").exists())

    def test_schema_validation_error_receives_one_correction(self):
        evidence, valid = evidence_and_plan()
        invalid = deepcopy(valid)
        invalid["facts"][0]["derivation"]["unsupported"] = True
        attempts = []

        def completion(messages, *, model):
            attempts.append(messages)
            return {"plan": invalid if len(attempts) == 1 else valid}

        with tempfile.TemporaryDirectory() as directory:
            manifest, record = prepare_manifest(REQUEST, evidence, Path(directory), completion=completion)
        self.assertEqual(len(attempts), 2)
        self.assertTrue(validate_manifest(manifest)["passed"])
        self.assertEqual(record["attempts"], 2)


if __name__ == "__main__":
    unittest.main()
