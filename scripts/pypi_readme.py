#!/usr/bin/env python3
"""Rewrite README.md's relative links as absolute GitHub links, for PyPI.

The README keeps relative links so it reads well on GitHub and the site's
tests can pin them (docs/results.md). PyPI renders the same file without the
repository around it, so the release workflow runs this on its checkout
just before building: links become github.com/<repo>/blob/main/<path> and
images raw.githubusercontent.com/<repo>/main/<path>. Never committed.

Usage: python scripts/pypi_readme.py [README.md]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = "MadManJohnSmith/cardis"
_LINK = re.compile(r"\]\(([^)\s]+)\)")
_IMAGE = re.compile(r"\.(gif|png|jpe?g|svg|webp)$", re.IGNORECASE)


def absolutize(text: str, repo: str = REPO) -> str:
    def fix(m: re.Match) -> str:
        target = m.group(1)
        if re.match(r"^(https?:|#|mailto:)", target):
            return m.group(0)
        if _IMAGE.search(target.split("#", 1)[0]):
            return f"](https://raw.githubusercontent.com/{repo}/main/{target})"
        return f"](https://github.com/{repo}/blob/main/{target})"

    return _LINK.sub(fix, text)


def main(argv: list[str]) -> int:
    path = Path(argv[1] if len(argv) > 1 else "README.md")
    path.write_text(absolutize(path.read_text(encoding="utf-8")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
