"""Allow ``python -m bdc_memory``."""

from __future__ import annotations

import sys

from bdc_memory.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
