#!/usr/bin/env python3
"""A/B file guard for metric-touching PRs (N-941, #953).

A PR that changes ``src/catpart/geometry/**``, ``src/catpart/brep/**`` or
``scripts/triage/exact_step_*.py`` must add the result of
``scripts/agents/ab_run.py`` as
``docs/evidence/data/ab-<base7>-<head7>-<sample>.csv``, where ``base7`` is the
PR's merge base and ``head7`` a commit of the PR, with at least one row and no
``lost`` or ``missing`` row. Other ``ab-*.csv`` tables are ignored.

A file named after a committed sample (``docs/evidence/data/ab-samples/``, as
the base has it) must have a row for every part of that sample. A run over
fewer parts takes a name of its own.

A warning, which does not fail the check: a watched file of the PR differs
from the one at ``head7``, so the A/B did not measure the code being merged.

Usage:
    check_ab_file.py --base <target branch or sha> [--head <PR tip>]
                     [--github-annotations] [--repo PATH]

On a GitHub merge commit that is ``--base HEAD^1 --head HEAD^2``.

Exit 0 when the check passes, 1 when it fails, 2 on a usage error. Standard
library only.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_protected_paths import blob, changes, git, glob_regex  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
WATCHED = [
    glob_regex(glob)
    for glob in ("src/catpart/geometry/**", "src/catpart/brep/**", "scripts/triage/exact_step_*.py")
]
AB_NAME = re.compile(r"docs/evidence/data/ab-([0-9a-f]{7})-([0-9a-f]{7})-([^/]+)\.csv")
SAMPLE = "docs/evidence/data/ab-samples/{}.csv"
#: ab_run.py also writes "lost", and "missing" for a part it could not measure.
GOOD_CHANGES = frozenset({"same", "gained", "changed"})


def ab_problem(text: str) -> str | None:
    """Why ``text`` does not prove 0 losses, or None when it does."""
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return "has no data rows"
    if "change" not in (reader.fieldnames or []):
        return "has no 'change' column"
    bad = [f"row {n} is {row['change']!r}" for n, row in enumerate(rows, 2)
           if row["change"] not in GOOD_CHANGES]
    return f"{bad[0]} ({len(bad)} such row(s), 0 allowed)" if bad else None


def sample_parts(base: str, name: str, root: Path) -> set[str]:
    """The parts of committed sample ``name`` at ``base``; empty for another name."""
    try:
        text = blob(base, SAMPLE.format(name), root).decode()
    except subprocess.CalledProcessError:
        return set()
    return {row["sha256"] for row in csv.DictReader(io.StringIO(text))}


def coverage_problem(text: str, parts: set[str]) -> str | None:
    """Why ``text`` is not a run of the whole sample ``parts``, or None."""
    absent = parts - {row.get("sha256") for row in csv.DictReader(io.StringIO(text))}
    if not absent:
        return None
    return (
        f"is named after a sample of {len(parts)} parts but has no row for "
        f"{len(absent)} of them; run them all or give the file another name"
    )


def findings(base: str, head: str, root: Path, warnings: list[str] | None = None) -> list[str]:
    base = git("merge-base", base, head, root=root).decode().strip()
    changed = changes(base, head, root)
    watched = [c.path for c in changed if any(regex.match(c.path) for regex in WATCHED)]
    if not watched:
        return []
    base7 = base[:7]
    # Only the PR's own commits: base-against-base always shows 0 losses.
    commits = {sha[:7] for sha in git("rev-list", f"{base}..{head}", root=root).decode().split()}
    results = [
        (change.path, name)
        for change in changed
        if change.status == "A"
        and (name := AB_NAME.fullmatch(change.path))
        and name.group(1) == base7
        and name.group(2) in commits
    ]
    if not results:
        return [f"metric sources changed, but no ab-{base7}-<PR commit>-<sample>.csv was added"]
    found = []
    stale = []
    for path, name in results:
        text = blob(head, path, root).decode()
        problem = ab_problem(text) or coverage_problem(text, sample_parts(base, name[3], root))
        if problem:
            found.append(f"{path} {problem}")
        since = git("diff", "--name-only", "--no-renames", "-z", name[2], head, root=root)
        stale.append(sorted(set(watched) & set(since.decode().split("\0"))))
    # One A/B file of the final code is enough.
    if warnings is not None and all(stale):
        warnings.append(
            f"metric sources changed after the measured commit: {', '.join(stale[-1])}"
        )
    return found


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", required=True, help="target branch; its merge base with head is used")
    ap.add_argument("--head", default="HEAD", help="tip of the PR branch (default HEAD)")
    ap.add_argument("--github-annotations", action="store_true")
    ap.add_argument("--repo", type=Path, default=ROOT)
    args = ap.parse_args(list(argv) if argv is not None else None)

    warnings: list[str] = []
    try:
        found = findings(args.base, args.head, args.repo, warnings)
    except subprocess.CalledProcessError as exc:
        print(f"error: {exc.stderr.decode().strip()}", file=sys.stderr)
        return 2
    for text in warnings:
        print(f"::warning title=ab-file::{text}" if args.github_annotations else f"warning: {text}")
    for text in found:
        print(f"::error title=ab-file::{text}" if args.github_annotations else text)
    if not found:
        print("A/B file check passed")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
