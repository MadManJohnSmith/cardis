#!/usr/bin/env python3
"""A/B file guard for metric-touching PRs (N-941, #953).

If a PR touches ``src/catpart/geometry/**``, ``src/catpart/brep/**`` or
``scripts/triage/exact_step_*.py``, it must add a
``docs/evidence/data/ab-*.csv`` whose name carries the PR's merge base and
a head commit on the PR branch, with at least one data row, a ``change``
column and no ``lost`` row (0 losses). Otherwise the check fails, unless
the PR carries the ``owner-approved`` label.

Usage:
    check_ab_file.py --base <sha> --head <sha> [--event PATH] [--github-annotations] [--repo PATH]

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
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OVERRIDE_LABEL = "owner-approved"
WATCHED = ("src/catpart/geometry/**", "src/catpart/brep/**", "scripts/triage/exact_step_*.py")


def git(*args: str, root: Path) -> bytes:
    return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.PIPE)


def changed_with_status(base: str, head: str, root: Path) -> list[tuple[str, str]]:
    # --no-renames: moving a watched file away is a delete plus an add, so both ends count.
    out = git("diff", "--name-status", "--no-renames", f"{base}..{head}", root=root).decode("utf-8", "replace")
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            rows.append((parts[0], parts[-1]))
    return rows


def is_watched(path: str) -> bool:
    return any(fnmatch(path, pat) for pat in WATCHED)


def approved(event_path: str | None) -> bool:
    if not event_path:
        return False
    event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    labels = (event.get("pull_request") or {}).get("labels") or []
    return any(label.get("name") == OVERRIDE_LABEL for label in labels)


# ab_run.py also writes "missing", for a part it could not measure: that run failed.
CHANGES = frozenset({"same", "gained", "changed"})


def ab_problems(text: str) -> str | None:
    """Why ``text`` is not a usable A/B result file, or None when it is.

    An empty or header-only file, or one without a ``change`` column, would
    otherwise pass with "0 losses" while proving nothing.
    """
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return "has no data rows"
    if "change" not in (reader.fieldnames or []):
        return "has no 'change' column"
    for line, row in enumerate(rows, 2):
        change = (row.get("change") or "").strip().lower()
        if change == "lost":
            return f"row {line} is 'lost' (0 losses required)"
        if change not in CHANGES:
            return f"row {line} has no valid change value ({change!r})"
    return None


def ab_name_ok(path: str, base7: str, branch_shas: set[str]) -> bool:
    """The file name names the PR's base and a head commit on its branch."""
    match = re.search(r"(?:^|/)ab-([0-9a-f]{7})-([0-9a-f]{7})-", Path(path).name)
    if match is None or match.group(1) != base7:
        return False
    return any(sha.startswith(match.group(2)) for sha in branch_shas)


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="HEAD^1")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--event")
    ap.add_argument("--github-annotations", action="store_true")
    ap.add_argument("--repo", type=Path, default=ROOT)
    args = ap.parse_args(list(argv) if argv is not None else None)
    root = args.repo

    try:
        base = git("rev-parse", "--verify", f"{args.base}^{{commit}}", root=root).decode().strip()
        head = git("rev-parse", "--verify", f"{args.head}^{{commit}}", root=root).decode().strip()
    except subprocess.CalledProcessError as exc:
        print(f"error: {exc.stderr.decode().strip()}", file=sys.stderr)
        return 2

    rows = changed_with_status(base, head, root)
    watched_changed = [p for _st, p in rows if is_watched(p)]
    if not watched_changed:
        print("no watched paths changed: nothing to check")
        return 0

    added_ab = [p for st, p in rows if st.startswith("A") and fnmatch(p, "docs/evidence/data/ab-*.csv")]
    if not added_ab:
        msg = "watched paths changed but no ab-*.csv added"
        print(f"::error title=ab-file::{msg}" if args.github_annotations else msg)
        if approved(args.event):
            print(f"overridden by {OVERRIDE_LABEL} label")
            return 0
        return 1

    base7 = base[:7]
    branch_shas = set(git("rev-list", head, root=root).decode().split())
    ok = True
    for p in added_ab:
        try:
            text = git("show", f"{head}:{p}", root=root).decode("utf-8", "replace")
        except subprocess.CalledProcessError:
            ok = False
            print(f"{p}: cannot read at head")
            continue
        name_ok = ab_name_ok(p, base7, branch_shas)
        problem = ab_problems(text)
        if not name_ok:
            print(f"{p}: filename does not name base {base7} and a head on this branch")
            ok = False
        if problem:
            print(f"{p}: {problem}")
            ok = False
        if name_ok and problem is None:
            print(f"{p}: OK")

    if ok:
        print("A/B file check passed")
        return 0
    if approved(args.event):
        print(f"overridden by {OVERRIDE_LABEL} label")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
