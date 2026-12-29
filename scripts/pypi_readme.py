#!/usr/bin/env python3
"""Rewrite README.md's relative links as absolute GitHub links, for PyPI.

The README keeps relative links so it reads well on GitHub and the site's
tests can pin them (docs/results.md). PyPI renders the same file without the
repository around it, so the release workflow runs this on its checkout
just before building: links become github.com/<repo>/blob/<ref>/<path> and
images raw.githubusercontent.com/<repo>/<ref>/<path>. Never committed.

Usage: python scripts/pypi_readme.py [--ref REF] [README.md]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO = "MadManJohnSmith/cardis"
_LINK = re.compile(r"\]\(([^)\s]+)\)")
_IMAGE = re.compile(r"\.(gif|png|jpe?g|svg|webp)$", re.IGNORECASE)


def absolutize(text: str, repo: str = REPO, ref: str = "main") -> str:
    if not ref:
        raise ValueError("ref must be non-empty")

    def fix(m: re.Match) -> str:
        target = m.group(1)
        if re.match(r"^(https?:|#|mailto:)", target):
            return m.group(0)
        if _IMAGE.search(target.split("#", 1)[0]):
            return f"](https://raw.githubusercontent.com/{repo}/{ref}/{target})"
        return f"](https://github.com/{repo}/blob/{ref}/{target})"

    return _LINK.sub(fix, text)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Rewrite README.md relative links as absolute GitHub links for PyPI."
    )
    parser.add_argument(
        "--ref",
        default="main",
        help="Git ref (tag, branch, or commit SHA) to pin links to (default: main).",
    )
    parser.add_argument(
        "path",
        nargs="?",
        default="README.md",
        help="Path to the README file to rewrite in place (default: README.md).",
    )
    args = parser.parse_args(argv[1:])
    path = Path(args.path)
    path.write_text(
        absolutize(path.read_text(encoding="utf-8"), ref=args.ref),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
