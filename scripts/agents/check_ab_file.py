#!/usr/bin/env python3
"""A/B file guard for metric-touching PRs (N-941, #953).

A PR that changes ``src/catpart/geometry/**``, ``src/catpart/brep/**`` or
``scripts/triage/exact_step_*.py`` must add the result of
``scripts/agents/ab_run.py`` as
``docs/evidence/data/ab-<base7>-<head7>-<sample>.csv``, where ``base7`` is the
PR's merge base and ``head7`` a commit of the PR, with at least one row and no
``lost`` or ``missing`` row. Other ``ab-*.csv`` tables are ignored. The
``owner-approved`` label accepts an exception.

Usage:
    check_ab_file.py --base <target branch or sha> [--head <PR tip>]
                     [--event PATH] [--github-annotations] [--repo PATH]

On a GitHub merge commit that is ``--base HEAD^1 --head HEAD^2``.

Exit 0 when the check passes (or is overridden), 1 when it fails, 2 on a
usage error. Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_protected_paths import blob, changes, git, glob_regex, has_label  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OVERRIDE_LABEL = "owner-approved"
WATCHED = [
    glob_regex(glob)
    for glob in ("src/catpart/geometry/**", "src/catpart/brep/**", "scripts/triage/exact_step_*.py")
]
AB_NAME = re.compile(r"docs/evidence/data/ab-([0-9a-f]{7})-([0-9a-f]{7})-[^/]+\.csv")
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


def findings(base: str, head: str, root: Path) -> list[str]:
    base = git("merge-base", base, head, root=root).decode().strip()
    changed = changes(base, head, root)
    if not any(regex.match(change.path) for change in changed for regex in WATCHED):
        return []
    base7 = base[:7]
    # Only the PR's own commits: base-against-base always shows 0 losses.
    commits = {sha[:7] for sha in git("rev-list", f"{base}..{head}", root=root).decode().split()}
    results = [
        change.path
        for change in changed
        if change.status == "A"
        and (name := AB_NAME.fullmatch(change.path))
        and name.group(1) == base7
        and name.group(2) in commits
    ]
    if not results:
        return [f"metric sources changed, but no ab-{base7}-<PR commit>-<sample>.csv was added"]
    problems = ((path, ab_problem(blob(head, path, root).decode())) for path in results)
    return [f"{path} {problem}" for path, problem in problems if problem]


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", required=True, help="target branch; its merge base with head is used")
    ap.add_argument("--head", default="HEAD", help="tip of the PR branch (default HEAD)")
    ap.add_argument("--event")
    ap.add_argument("--github-annotations", action="store_true")
    ap.add_argument("--repo", type=Path, default=ROOT)
    args = ap.parse_args(list(argv) if argv is not None else None)

    try:
        found = findings(args.base, args.head, args.repo)
        overridden = has_label(args.event, OVERRIDE_LABEL)
    except subprocess.CalledProcessError as exc:
        print(f"error: {exc.stderr.decode().strip()}", file=sys.stderr)
        return 2
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for text in found:
        print(f"::error title=ab-file::{text}" if args.github_annotations else text)
    if found and overridden:
        print(f"the PR has the `{OVERRIDE_LABEL}` label: passing")
    elif not found:
        print("A/B file check passed")
    return 1 if found and not overridden else 0


if __name__ == "__main__":
    sys.exit(main())
