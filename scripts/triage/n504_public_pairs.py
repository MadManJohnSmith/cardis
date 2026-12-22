#!/usr/bin/env python3
"""Measure the public revision pairs outside the corpus (N-504, #885).

The pairs are the changes of one ``.CATPart`` path in the repositories that
``n806_public_search.py list`` found.  A repository with a held-out v2 blob is
left out whole, and so is one in the reserve of N-806::

    python scripts/triage/n504_public_pairs.py measure --work DIR   # writes both CSVs
    python scripts/triage/n504_public_pairs.py --check              # the CSVs against each other

``n504-public-pairs.csv`` has one row per pair with the measures of
``n504_revision_pairs.py``.  ``n504-parameter-changes.csv`` has one row per design
parameter that changes: the offset of the value in each file, and the extents of
the exported mesh as a second reading.  The files are read in memory and are not
stored.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]

import n504_revision_pairs as n504  # noqa: E402
import n806_public_search as n806  # noqa: E402
from harvest_git_revisions import is_catia  # noqa: E402

from catpart.geometry.errors import ExportError  # noqa: E402
from catpart.geometry.export import export_mesh_with_faces  # noqa: E402
from catpart.parametric.spec_tree import KIND_PARAMETER, find_value, scan_spec_tree  # noqa: E402

DATA = ROOT / "docs" / "evidence" / "data"
PAIRS = DATA / "n504-public-pairs.csv"
CHANGES = DATA / "n504-parameter-changes.csv"
KEY = ("repo", "path", "commit_a", "commit_b", "date_b", "blob_a", "blob_b")
PAIR_COLUMNS = (*KEY, "size_a", "size_b", *n504.COLUMNS[len(n504.KEY):])
CHANGE_COLUMNS = (
    *KEY[:4], "parameter", "value_a", "value_b", "offset_a", "offset_b",
    "copies_a", "copies_b", "extents_a", "extents_b",
)

Row = dict[str, object]


def pairs(listing: list[Row], held_out: set[str], reserved: set[str]) -> list[Row]:
    """Each change of one part once, without reserved repositories or held-out copies."""
    out, seen = [], set()
    for repo in listing:
        history = repo.get("rev") or []
        blobs = {blob for _, blob in repo.get("parts") or []}
        if (blobs | {blob for pair in history for blob in pair[4:6]}) & held_out:
            continue
        if repo["repo"] in reserved:
            continue
        for commit, parent, date, path, blob_a, blob_b in history:
            if (blob_a, blob_b) in seen or (blob_b, blob_a) in seen:
                continue
            seen.add((blob_a, blob_b))
            values = (repo["repo"], path, parent, commit, date, blob_a, blob_b)
            out.append(dict(zip(KEY, values)))
    return out


def _get(repo: object, commit: object, path: object) -> bytes | str:
    """The part at one commit, or the reason why there is none."""
    limit = n504.MAX_BYTES
    quoted = urllib.parse.quote(str(path))
    for base in ("https://raw.githubusercontent.com", "https://media.githubusercontent.com/media"):
        try:
            with urllib.request.urlopen(f"{base}/{repo}/{commit}/{quoted}", timeout=60) as reply:
                data = reply.read(limit + 1)
        except (urllib.error.URLError, OSError):
            continue
        if len(data) > limit:
            return "too-large"
        if is_catia(data):
            return data
        if not data.startswith(b"version https://git-lfs"):
            return "not-catia"
    return "not-public"


def extents(data: bytes) -> str:
    """``x0:x1 y0:y1 z0:z1`` in mm of the exported mesh, or its error class."""
    try:
        _, vertices, _, _ = export_mesh_with_faces(data)
    except ExportError as exc:
        return exc.error_class
    return " ".join(f"{min(axis):.3f}:{max(axis):.3f}" for axis in zip(*vertices))


def locate(data: bytes, name: str) -> tuple[float, int, int] | None:
    """``(value, offset, copies)`` of a parameter that the file has once."""
    items = [i for i in scan_spec_tree(data).items if i.kind == KIND_PARAMETER and i.name == name]
    if len(items) != 1:
        return None
    offset = find_value(data, items[0].offset + len(name))[0] + 1
    return items[0].value, offset, data.count(data[offset : offset + 8])


def measure(pair: Row) -> tuple[Row, list[Row]]:
    files = []
    for side in ("commit_b", "commit_a"):
        data = _get(pair["repo"], pair[side], pair["path"])
        if isinstance(data, str):
            return {**pair, "status": data}, []
        files.insert(0, data)
    a, b = files
    row = {
        **pair,
        "size_a": len(a),
        "size_b": len(b),
    }
    if a == b:
        return {**row, "status": "same-content"}, []
    changes = []
    for name in sorted(n504.changed(n504.parameters(a), n504.parameters(b))):
        sites = locate(a, name), locate(b, name)
        if None in sites:
            continue
        (value_a, offset_a, copies_a), (value_b, offset_b, copies_b) = sites
        changes.append({
            **{key: pair[key] for key in KEY[:4]},
            "parameter": name,
            "value_a": value_a, "value_b": value_b,
            "offset_a": offset_a, "offset_b": offset_b,
            "copies_a": copies_a, "copies_b": copies_b,
            "extents_a": extents(a), "extents_b": extents(b),
        })
    return {**row, **n504.compare(a, b)}, changes


def _write(path: Path, columns: tuple[str, ...], rows: list[Row]) -> None:
    rows = sorted(rows, key=lambda r: [str(r[k]) for k in KEY[:4]])
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, columns, restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} rows to {path.relative_to(ROOT)}")


def check() -> int:
    """Flags follow the counts, and each change belongs to a pair that reports it."""
    with PAIRS.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    with CHANGES.open(newline="", encoding="utf-8") as fh:
        changes = list(csv.DictReader(fh))
    problems = n504.wrong_flags(rows)
    held_out = n806.column(n806.HELD_OUT, "blob_sha")
    if any(row[blob] in held_out for row in rows for blob in ("blob_a", "blob_b")):
        problems.append("a held-out blob is in the pairs")
    reported = {tuple(row[k] for k in KEY[:4]): row["parameters_changed"] for row in rows}
    for row in changes:
        if reported.get(tuple(row[k] for k in KEY[:4]), "") in ("", "0"):
            problems.append(f"{row['path']} {row['commit_b'][:12]}: a change without its pair")
    print("\n".join(problems) or f"ok: {len(rows)} pairs, {len(changes)} parameter changes")
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", nargs="?", choices=("measure",))
    parser.add_argument("--work", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.check:
        return check()
    if args.command is None or args.work is None:
        parser.error("give --check, or measure and --work")
    held_out = n806.column(n806.HELD_OUT, "blob_sha")
    jobs = pairs(n806.read_listing(args.work), held_out, n806.column(n806.RESERVE, "repo"))
    with ProcessPoolExecutor(2 * (os.cpu_count() or 1)) as pool:
        results = list(pool.map(measure, jobs))
    _write(PAIRS, PAIR_COLUMNS, [row for row, _ in results])
    _write(CHANGES, CHANGE_COLUMNS, [change for _, changes in results for change in changes])
    return 0


if __name__ == "__main__":
    sys.exit(main())
