"""``python -m catpart`` entry point for the unified CARDIS CLI."""

from __future__ import annotations

import sys

from catpart.cli import main

if __name__ == "__main__":
    sys.exit(main(prog="python -m catpart"))
