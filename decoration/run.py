"""Single entry point for the isolated RiskScribe decoration pipeline."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

from app.cli import main

if __name__ == '__main__':
    raise SystemExit(main())
