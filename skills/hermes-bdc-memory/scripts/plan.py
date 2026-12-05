#!/usr/bin/env python3
"""Standalone entry point for ``plan`` (dry run).

Runs from a repository checkout, with or without the package installed:

    python3 skills/hermes-bdc-memory/scripts/plan.py --no-diff

Prints what apply would change and the approval digest. Writes nothing except
an optional ``--output`` file the caller explicitly asked for.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bdc_memory.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(["plan", *sys.argv[1:]]))
