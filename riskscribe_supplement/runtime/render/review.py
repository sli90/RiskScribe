#!/usr/bin/env python
"""Public entry point for deterministic and multi-agent review gates."""

from __future__ import annotations

import sys
from pathlib import Path


SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from clearvis.phase5_background_media_review import main  # noqa: E402


if __name__ == "__main__":
    main()
