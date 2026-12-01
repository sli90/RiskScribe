#!/usr/bin/env python3
"""Compatibility entry point for the reference-only arXiv pipeline.

The old framework/variant selection and decoration runner are no longer invoked.
Use --request or JSON stdin, and --output-dir, as in arxiv_runner.py.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "riskscribe_supplement" / "src"))

from clearvis.arxiv.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
