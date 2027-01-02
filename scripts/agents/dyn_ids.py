#!/usr/bin/env python3
"""`dyn-` id registry, allocator and uniqueness check (N-933, #949).

Every evidence note under ``docs/evidence/`` carries a task id ``dyn-<n>``:
in its file name (``2026-12-12-dyn-149-full-s1.md``) or, for the early notes,
first in its title (``# Corner-refit root cause and fix (dyn-18, ...)``).
``docs/evidence/dyn-ids.csv`` records one row per note:

* ``id``        -- the number ``n``;
* ``family``    -- notes that share an id on purpose share a family (the
  phases of one task, ``dyn-131``; the shards of one audit, ``dyn-149``).
  A note that is alone gets its own stem, e.g. ``dyn-773-dyn748-recount``
  (prefixed with ``dyn-<n>-`` when the id is only in the title);
* ``note``      -- the note's repo-relative path;
* ``issue``     -- the GitHub issue, when the note names one (empty in the
  backfill: file names carry none);
* ``date``      -- the date prefix of the file name (empty when it has none);
* ``collision`` -- ``historical`` for an id that two unrelated tasks took
  before this registry existed (``dyn-130``).  Such notes keep their names.

Rules of ``--check``:

1. every row names an existing note, once, and the row's id is that note's id;
2. a note that is alone on its id passes whether or not it has a row, so
   notes merged by agents that do not know the registry do not break it;
3. when two or more notes share an id, every one of them needs a row and all
   rows need the same family, unless every row says ``historical``.  A new
   note that reuses an id therefore fails until it takes a fresh id or is
   added to the id's family on purpose;
4. ``historical`` is only for the collisions that predate this registry
   (``HISTORICAL_IDS``, notes dated before ``REGISTRY_DATE``): it cannot be
   used to pass a new one.

``--next`` prints the next free id: one more than the highest id named by
any path of the working tree (notes, data, scripts, tests), any evidence-note
title, the CSV, the tree of ``origin/main`` after a fetch, the branch names on
``origin`` (in-flight ``fleet/dyn-<n>-...`` work) and the paths changed by
commits on those branches that are not in ``main`` (branches whose name has
no id).  It never fills a gap: a gap may be an id whose branch is not pushed
yet.  An id reserved only in a board comment is not seen.  Two agents that ask
at the same instant can still get the same number; the second one to merge
then fails ``--check`` (rule 3) and renames its note before merging.

Run::

    python scripts/agents/dyn_ids.py --check            # the gate
    python scripts/agents/dyn_ids.py --next [--offline] # next free id
    python scripts/agents/dyn_ids.py --update           # add rows for new notes

``--update`` appends a row (family = the note's stem) for every note that has
none and leaves existing rows alone; it never makes a reuse pass rule 3.
``--offline`` skips the fetch and ``git ls-remote`` (riskier: it cannot see
work merged or pushed since the last fetch).
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = Path("docs/evidence")
CSV_PATH = EVIDENCE / "dyn-ids.csv"
COLUMNS = ["id", "family", "note", "issue", "date", "collision"]
HISTORICAL = "historical"
HISTORICAL_IDS = frozenset({130})
REGISTRY_DATE = "2026-12-13"

_NAME_ID = re.compile(r"(?<![A-Za-z0-9])dyn-(\d+)(?!\d)")
_TITLE_ID = re.compile(r"(?<![\w-])dyn-(\d+)\b")
_ANY_ID = re.compile(r"dyn-?(\d+)(?!\d)")
_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})-")


@dataclass(frozen=True)
class Row:
    id: int
    family: str
    note: str
    issue: str = ""
    date: str = ""
    collision: str = ""


# --- notes ----------------------------------------------------------------


def _title(text: str) -> str:
    return next((ln for ln in text.splitlines() if ln.startswith("# ")), "")


def note_id(name: str, text: str) -> int | None:
    """The note's dyn id: first in its file name, else first in its title."""
    m = _NAME_ID.search(name) or _TITLE_ID.search(_title(text))
    return int(m.group(1)) if m else None


def stem(note: str) -> str:
    """``docs/evidence/2026-12-12-dyn-149-full-s1.md`` -> ``dyn-149-full-s1``."""
    return _DATE.sub("", Path(note).stem)


def scan_notes(root: Path = ROOT) -> dict[str, int]:
    """Repo-relative path -> dyn id, for every top-level note that has one."""
    out: dict[str, int] = {}
    for p in sorted((root / EVIDENCE).glob("*.md")):
        n = note_id(p.name, p.read_text(encoding="utf-8", errors="replace"))
        if n is not None:
            out[(EVIDENCE / p.name).as_posix()] = n
    return out


def new_row(note: str, n: int) -> Row:
    m = _DATE.match(Path(note).name)
    family = stem(note) if _NAME_ID.search(Path(note).name) else f"dyn-{n}-{stem(note)}"
    return Row(id=n, family=family, note=note, date=m.group(1) if m else "")


# --- the CSV --------------------------------------------------------------


def load(root: Path = ROOT) -> list[Row]:
    path = root / CSV_PATH
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames != COLUMNS:
            raise SystemExit(f"dyn_ids: {CSV_PATH} header must be {','.join(COLUMNS)}")
        return [Row(**{**r, "id": int(r["id"])}) for r in reader]


def dump(rows: list[Row]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    for r in sorted(rows, key=lambda r: (r.id, r.note)):
        w.writerow([r.id, r.family, r.note, r.issue, r.date, r.collision])
    return buf.getvalue()


def update(root: Path = ROOT) -> list[str]:
    """Append a row for every note without one; return the notes added."""
    rows = load(root)
    known = {r.note for r in rows}
    added = [(note, n) for note, n in scan_notes(root).items() if note not in known]
    if added:
        rows += [new_row(note, n) for note, n in added]
        (root / CSV_PATH).write_text(dump(rows), encoding="utf-8")
    return [note for note, _ in added]


# --- the check ------------------------------------------------------------


def check(root: Path = ROOT) -> list[str]:
    """Return one message per violation (empty when the registry is clean)."""
    notes = scan_notes(root)
    rows = load(root)
    errors: list[str] = []
    by_note: dict[str, Row] = {}
    for r in rows:
        if r.note in by_note:
            errors.append(f"{r.note}: listed twice in {CSV_PATH}")
        by_note[r.note] = r
        if r.collision not in ("", HISTORICAL):
            errors.append(f"{r.note}: collision must be empty or {HISTORICAL!r}, not {r.collision!r}")
        if r.collision == HISTORICAL:
            date = _DATE.match(Path(r.note).name)
            if r.id not in HISTORICAL_IDS or not date or date.group(1) >= REGISTRY_DATE:
                errors.append(
                    f"{r.note}: {HISTORICAL!r} is only for collisions older than the registry; "
                    "take a fresh id or join the id's family"
                )
        if not r.family:
            errors.append(f"{r.note}: empty family")
        if r.note not in notes:
            errors.append(f"{r.note}: listed in {CSV_PATH} but no such dyn note exists")
        elif notes[r.note] != r.id:
            errors.append(f"{r.note}: listed as dyn-{r.id} but the note is dyn-{notes[r.note]}")

    by_id: dict[int, list[str]] = defaultdict(list)
    for note, n in notes.items():
        by_id[n].append(note)
    for n, group in sorted(by_id.items()):
        if len(group) < 2:
            continue
        unlisted = [note for note in group if note not in by_note]
        listed = [by_note[note] for note in group if note in by_note]
        hint = (
            f"take the next free id (python scripts/agents/dyn_ids.py --next), or, if it "
            f"belongs to an existing family of dyn-{n} on purpose, add its row to {CSV_PATH}"
        )
        for note in unlisted:
            others = ", ".join(sorted(set(group) - {note}))
            errors.append(f"{note}: reuses dyn-{n} (already {others}); {hint}")
        if unlisted:
            continue
        families = sorted({r.family for r in listed})
        marks = {r.collision for r in listed}
        if marks == {HISTORICAL}:
            continue
        if HISTORICAL in marks:
            errors.append(f"dyn-{n}: mark every row of the id {HISTORICAL!r}, or none")
        elif len(families) > 1:
            errors.append(f"dyn-{n}: notes in different families {families}; {hint}")
    return errors


# --- the allocator --------------------------------------------------------


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=False
    )


def ids_in(names: list[str]) -> set[int]:
    return {int(m) for name in names for m in _ANY_ID.findall(name)}


def _titled_ids_at(root: Path, ref: str) -> set[int]:
    proc = _git(root, "grep", "-h", "-m1", "-E", "^# ", ref, "--", f"{EVIDENCE.as_posix()}/*.md")
    return {int(m.group(1)) for ln in proc.stdout.splitlines() if (m := _TITLE_ID.search(ln))}


def used_ids(root: Path = ROOT, *, offline: bool = False, remote: str = "origin") -> set[int]:
    """Every dyn id the allocator must not hand out again."""
    used = set(scan_notes(root).values()) | {r.id for r in load(root)}
    local = _git(root, "ls-files", "-co", "--exclude-standard")
    if local.returncode == 0:
        used |= ids_in(local.stdout.splitlines())
    else:
        used |= ids_in([p.relative_to(root).as_posix() for p in root.rglob("*dyn*")])
    if offline:
        return used
    fetch = _git(root, "fetch", "-q", remote, "main")
    heads = _git(root, "ls-remote", "--heads", remote)
    if fetch.returncode != 0 or heads.returncode != 0:
        err = (fetch.stderr or heads.stderr).strip()
        raise SystemExit(
            f"dyn_ids: cannot read {remote} ({err}); rerun with --offline to allocate "
            "from the local tree only"
        )
    refs = [ln.split("\t", 1) for ln in heads.stdout.splitlines()]
    used |= ids_in([name for _, name in refs])
    used |= ids_in(_unmerged_paths(root, remote, refs))
    tree = _git(root, "ls-tree", "-r", "--name-only", f"{remote}/main")
    if tree.returncode == 0:
        used |= ids_in(tree.stdout.splitlines()) | _titled_ids_at(root, f"{remote}/main")
    return used


def _unmerged_paths(root: Path, remote: str, refs: list[list[str]]) -> list[str]:
    """Paths touched by commits on ``remote`` branches that are not in its main."""
    if not refs:
        return []
    # --refmap= fetches the objects without moving any local ref.
    fetch = _git(root, "fetch", "-q", "--no-tags", "--refmap=", remote, *(name for _, name in refs))
    log = _git(
        root, "log", "--format=", "--name-only", "--no-renames",
        *(sha for sha, _ in refs), "--not", f"{remote}/main", "--",
    )
    if fetch.returncode != 0 or log.returncode != 0:
        err = (fetch.stderr or log.stderr).strip()
        raise SystemExit(
            f"dyn_ids: cannot read the branches of {remote} ({err}); rerun with --offline "
            "to allocate from the local tree only"
        )
    return log.stdout.splitlines()


def next_free_id(root: Path = ROOT, *, offline: bool = False, remote: str = "origin") -> int:
    """One more than the highest id in use; see the module docstring."""
    return max(used_ids(root, offline=offline, remote=remote), default=0) + 1


# --- CLI ------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="fail on a dyn id reused outside its family")
    mode.add_argument("--next", action="store_true", help="print the next free dyn id")
    mode.add_argument("--update", action="store_true", help="add rows for notes not yet in the CSV")
    p.add_argument("--offline", action="store_true", help="with --next: no fetch, no ls-remote")
    p.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = p.parse_args(argv)
    root = args.root.resolve()

    if args.next:
        print(next_free_id(root, offline=args.offline))
        return 0
    if args.update:
        added = update(root)
        print(f"dyn_ids: {len(added)} row(s) added to {CSV_PATH}")
        for note in added:
            print(f"  {note}")
        return 0
    errors = check(root)
    notes = scan_notes(root)
    unlisted = len(set(notes) - {r.note for r in load(root)})
    if errors:
        print(f"dyn_ids: FAIL, {len(errors)} problem(s):", file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        return 1
    print(
        f"dyn_ids: ok, {len(notes)} notes, {len(set(notes.values()))} ids"
        + (f" ({unlisted} note(s) with a fresh id not yet in the CSV; --update adds them)" if unlisted else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
