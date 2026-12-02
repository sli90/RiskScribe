"""Regression checks for the boundary between the informative and decorated exports."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from decoration_handoff import validate_handoff


ROOT = Path(__file__).resolve().parents[1]


class DecorationHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        cls.verified_run = cls.root / "verified"
        result = subprocess.run([
            sys.executable, "-B", str(ROOT / "backend" / "arxiv_runner.py"),
            "--manifest", str(ROOT / "examples" / "arxiv" / "benchmark" / "case_11.json"),
            "--output-dir", str(cls.verified_run), "--no-preview",
        ], capture_output=True, encoding="utf-8", env=dict(os.environ, PYTHONUTF8="1"), timeout=60)
        if result.returncode != 0:
            raise RuntimeError(result.stdout + result.stderr)

    def test_verified_handoff_supplies_locked_geometry(self):
        handoff = validate_handoff(self.verified_run)
        self.assertEqual(handoff.layout["boxes"], handoff.handoff["boxes"])
        self.assertEqual(handoff.source_svg, self.verified_run.resolve() / "infographic.svg")
        handoff.check_unchanged()

    def test_incomplete_run_is_rejected(self):
        run = self.root / "incomplete"
        run.mkdir()
        (run / "result.json").write_text(json.dumps({"status": "needs_data"}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "completed"):
            validate_handoff(run)
        self.assertFalse((run / "decoration").exists())

    def test_changed_svg_is_rejected_before_and_after_preparation(self):
        run = self.root / "tampered"
        shutil.copytree(self.verified_run, run)
        handoff = validate_handoff(run)
        with handoff.source_svg.open("ab") as svg:
            svg.write(b"\n<!-- unexpected edit -->\n")
        with self.assertRaisesRegex(ValueError, "changed during decoration"):
            handoff.check_unchanged()
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            validate_handoff(run)
