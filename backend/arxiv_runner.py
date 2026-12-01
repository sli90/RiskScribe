#!/usr/bin/env python3
"""Frontend subprocess boundary. stdout contains exactly one result JSON object."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "riskscribe_supplement" / "src"))

from clearvis.arxiv.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
