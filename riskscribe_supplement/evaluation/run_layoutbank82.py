#!/usr/bin/env python
"""Run the 82 layout-identity cases through the production pipeline."""

from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from clearvis.layoutbank82_runner import main  # noqa: E402


if __name__ == "__main__":
    main()
