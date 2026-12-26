"""The name a console script was started with, for its help and errors.

Each tool is installed twice: as ``cardis-<tool>`` (the CARDIS name) and
as ``catpart-<tool>`` (the name it was published with first). The help
text and error lines show whichever name the user typed.
"""

from __future__ import annotations

import os
import sys


def prog_name(default: str) -> str:
    """``default`` (a ``catpart-<tool>`` name), or its ``cardis-<tool>``
    twin when the process was started under that name."""
    if not default.startswith("catpart-"):
        return default
    started = os.path.basename(sys.argv[0] if sys.argv else "")
    if started.endswith((".exe", ".py")):
        started = started.rsplit(".", 1)[0]
    tool = default.split("-", 1)[1]
    return started if started in (default, "cardis-" + tool) else default
