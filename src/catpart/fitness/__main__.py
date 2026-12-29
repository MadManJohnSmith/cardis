"""``python -m catpart.fitness`` maintainer entry point."""

from __future__ import annotations

import sys

from catpart.cli import main_fitness

if __name__ == "__main__":
    sys.exit(main_fitness())
