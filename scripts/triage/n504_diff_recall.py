#!/usr/bin/env python3
"""Run the product diff on the known parameter changes of N-504 (#81).

``n504-parameter-changes.csv`` has 18 revision pairs of public parts with one
located parameter change each.  This runs ``catpart.diff.diff_versions`` on each
pair and counts what it reports::

    python scripts/triage/n504_diff_recall.py measure    # fetches the files, writes the CSV
    python scripts/triage/n504_diff_recall.py --check    # the CSV against the known changes

The files are read in memory and are not stored.  The blob id of each one is
compared with the held-out v2 list before the download, and its sha256 after it.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]

import n504_public_pairs as public  # noqa: E402
import n806_public_search as n806  # noqa: E402

from catpart.diff import diff_versions, summarize  # noqa: E402

OUT = public.DATA / "n504-diff-recall.csv"
KEY = (*public.KEY[:4], "parameter", "value_a", "value_b")
COLUMNS = (
    *KEY, "reported", "in_summary", "other_changed", "other_added", "other_removed",
    "view_changed", "features", "bbox_extent_delta", "bbox_min_delta", "explained_bytes",
)

Row = dict[str, str]


def _read(path: Path) -> list[Row]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _names(entries: list[dict]) -> str:
    return " ".join(sorted(entry["name"] for entry in entries))


def _axes(values: list[float] | None) -> str:
    return "" if values is None else " ".join(f"{value:.3f}" for value in values)


def row(known: Row, a: bytes, b: bytes) -> dict[str, object]:
    """What the diff of ``a`` and ``b`` says about the known change, and what else."""
    diff = diff_versions(a, b)
    parameters = diff["parameters"]
    hits = [
        entry
        for entry in parameters["changed"]
        if entry["name"] == known["parameter"]
        and (entry["old"], entry["new"]) == (float(known["value_a"]), float(known["value_b"]))
    ]
    design = {
        key: [e for e in parameters[key] if not e["saved_view"] and e not in hits]
        for key in ("changed", "added", "removed")
    }
    text = f"{known['parameter']} {float(known['value_a']):.6g} -> {float(known['value_b']):.6g}"
    features = diff["features"]
    box = diff["geometry"]["bbox_delta"] or {}
    return {
        **{key: known[key] for key in KEY},
        "reported": "yes" if len(hits) == 1 else "no",
        "in_summary": "yes" if text in summarize(diff) else "no",
        **{f"other_{key}": _names(entries) for key, entries in design.items()},
        "view_changed": sum(entry["saved_view"] for entry in parameters["changed"]),
        "features": " ".join(
            [f"+{e['name']}" for e in features["added"]]
            + [f"-{e['name']}" for e in features["removed"]]
            + [f"{e['old_name']}>{e['new_name']}" for e in features["renamed"]]
        ),
        "bbox_extent_delta": _axes(box.get("extent")),
        "bbox_min_delta": _axes(box.get("min")),
        "explained_bytes": diff["file"]["explained_bytes"],
    }


def measure(job: tuple[Row, Row, set[str]]) -> dict[str, object]:
    known, pair, held_files = job
    files = []
    for side in "ab":
        data = public.fetch(known["repo"], known[f"commit_{side}"], known["path"], held_files)
        if isinstance(data, str):
            raise SystemExit(f"{known['path']} {known[f'commit_{side}'][:12]}: {data}")
        if hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() != pair[f"blob_{side}"]:
            raise SystemExit(f"{known['path']} {known[f'commit_{side}'][:12]}: another file")
        files.append(data)
    return row(known, *files)


def check() -> int:
    """The CSV has each known change once, and the diff reports every one."""
    rows = _read(OUT)
    problems = []
    known = [[change[key] for key in KEY] for change in _read(public.CHANGES)]
    if [[r[key] for key in KEY] for r in rows] != known:
        problems.append("the rows are not the known changes")
    found = sum(r["reported"] == "yes" for r in rows)
    shown = sum(r["in_summary"] == "yes" for r in rows)
    if min(found, shown) < len(rows):
        problems.append("a known change is missing from the diff or its summary")
    others = {
        key: sum(len(r[f"other_{key}"].split()) for r in rows)
        for key in ("changed", "added", "removed")
    }
    view = sum(int(r["view_changed"]) for r in rows)
    pairs = sum(r["view_changed"] != "0" for r in rows)
    print("\n".join(problems) or "ok", end=": ")
    print(
        f"{found} of {len(rows)} known changes reported, {shown} in the summary; "
        f"{view} camera values changed in {pairs} pairs; other parameters: "
        + ", ".join(f"{count} {key}" for key, count in others.items())
    )
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", nargs="?", choices=("measure",))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.check:
        return check()
    if args.command is None:
        parser.error("give --check or measure")
    pairs = {tuple(pair[key] for key in KEY[:4]): pair for pair in _read(public.PAIRS)}
    jobs = [(change, pairs[tuple(change[key] for key in KEY[:4])]) for change in _read(public.CHANGES)]
    held_blobs = n806.column(n806.HELD_OUT, "blob_sha")
    if any(pair[blob] in held_blobs for _, pair in jobs for blob in ("blob_a", "blob_b")):
        raise SystemExit("a held-out blob is in the pairs")
    held_files = n806.column(n806.HELD_OUT, "sha256")
    with ProcessPoolExecutor() as pool:
        rows = list(pool.map(measure, [(change, pair, held_files) for change, pair in jobs]))
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return check()


if __name__ == "__main__":
    sys.exit(main())
