"""``python -m catpart``: unified CARDIS CLI runner."""

from __future__ import annotations

import sys

from catpart.cli import main

if __name__ == "__main__":
    sys.exit(main())
