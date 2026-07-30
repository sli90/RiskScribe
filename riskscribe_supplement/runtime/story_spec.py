#!/usr/bin/env python
"""Public entry point for retrieval, fact locking, and story specification."""

from __future__ import annotations

import sys
from pathlib import Path


SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from clearvis.phase3_step2_story_spec import main  # noqa: E402


if __name__ == "__main__":
    main()
