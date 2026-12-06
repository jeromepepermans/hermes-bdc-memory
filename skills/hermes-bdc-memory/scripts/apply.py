#!/usr/bin/env python3
"""Standalone entry point for ``apply`` (idempotent install).

Runs from a repository checkout, with or without the package installed:

    python3 skills/hermes-bdc-memory/scripts/apply.py --config <file>

Creates only what is missing or approved, backs up before every update, and never
starts a service without ``--start-services --approve <digest>``.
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
    sys.exit(main(["apply", *sys.argv[1:]]))
