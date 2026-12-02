"""Subprocess contract tests for the replacement requirement-to-SVG runner."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ArxivRunnerTests(unittest.TestCase):
    def invoke(self, script, output, *, payload=None, args=()):
        return subprocess.run(
            [sys.executable, str(ROOT / "backend" / script), "--output-dir", str(output), *args],
            input=json.dumps(payload) if payload is not None else None,
            text=True, capture_output=True, cwd=ROOT, timeout=60,
        )

    def test_saved_plan_exports_verified_reference_svg(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.invoke("arxiv_runner.py", Path(directory) / "run",
                args=("--input-file", str(ROOT / "examples/arxiv/co2_request.json"), "--no-preview"))
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["status"], "completed")
            self.assertTrue(payload["reference_only"])
            self.assertFalse(payload["decoration_executed"])
            self.assertTrue((Path(directory) / "run" / payload["artifacts"]["svg"]).is_file())

    def test_old_entrypoint_no_longer_selects_frameworks_or_decorates(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.invoke("pipeline_runner.py", Path(directory) / "run",
                payload={"request": "Show next week's local flood forecast."})
            self.assertEqual(result.returncode, 1)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["status"], "needs_data")
            self.assertNotIn("svg", payload["artifacts"])

    def test_legacy_framework_override_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.invoke("arxiv_runner.py", Path(directory) / "run",
                payload={"request": "Explain global atmospheric CO2.", "framework": "old_framework"})
            payload = json.loads(result.stdout)
            self.assertEqual(payload["status"], "validation_failed")
            self.assertIn("Unsupported request fields", payload["message"])

    def test_malformed_json_has_machine_readable_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(ROOT / "backend/arxiv_runner.py"), "--output-dir", directory,
                 "--decorate", "--allow-decoration-api-calls"],
                input="{bad", text=True, capture_output=True, cwd=ROOT, timeout=30)
            self.assertEqual(result.returncode, 1)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["code"], "invalid_request_json")
            self.assertEqual(payload["artifacts"], {})
            self.assertNotIn("decoration", payload)

    def test_decoration_failure_keeps_the_verified_informative_run(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "run"
            result = self.invoke("arxiv_runner.py", output, args=(
                "--manifest", str(ROOT / "examples/arxiv/benchmark/case_11.json"), "--no-preview",
                "--decorate", "--decoration-python", str(Path(directory) / "missing-python"),
            ))
            self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["status"], "completed")
            self.assertEqual(payload["decoration"]["status"], "failed")
            self.assertFalse(payload["decoration_executed"])
            stored = json.loads((output / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(stored["status"], "completed")
            self.assertNotIn("decoration", stored)
            self.assertTrue((output / stored["artifacts"]["svg"]).is_file())


if __name__ == "__main__":
    unittest.main()
