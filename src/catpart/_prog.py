"""The name a console script was started with, for its help and errors.

Each tool is installed twice: as ``cardis-<tool>`` (the CARDIS name) and
as ``catpart-<tool>`` (the name it was published with first). The help
text and error lines show whichever name the user typed.

This module also provides shared stdlib-only helpers for ``--version``
and legacy ``catpart-*`` deprecation notes.
"""

from __future__ import annotations

import argparse
from importlib.metadata import PackageNotFoundError, version as _dist_version
import os
import sys


def _started_name() -> str:
    started = os.path.basename(sys.argv[0] if sys.argv else "")
    if started.endswith((".exe", ".py")):
        started = started.rsplit(".", 1)[0]
    return started


def prog_name(default: str) -> str:
    """``default`` (a ``catpart-<tool>`` name), or its ``cardis-<tool>``
    twin when the process was started under that name."""
    started = _started_name()
    tool = default.split("-", 1)[1]
    return started if started in (default, "cardis-" + tool) else default


def get_version() -> str:
    """Return the installed ``cardis`` package version from metadata."""
    try:
        return _dist_version("cardis")
    except PackageNotFoundError:
        return "0.0.0+unknown"


def add_version_argument(parser: argparse.ArgumentParser) -> None:
    """Attach a standard ``--version`` option to ``parser``."""
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {get_version()}",
    )


def emit_deprecation_if_legacy(subcommand: str) -> None:
    """Emit a deprecation note to stderr when invoked as a ``catpart-*`` alias."""
    started = _started_name()
    if started.startswith("catpart-"):
        print(
            f"{started}: note: deprecated alias; use 'cardis {subcommand}' instead.",
            file=sys.stderr,
        )
