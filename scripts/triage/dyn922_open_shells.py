#!/usr/bin/env python3
"""The facet records of a store that did not reach the mesh (dyn-922, #1241).

The file says how many facet records a store has. For every ``split=dev``,
``kind=part`` row of the manifest, this script exports the mesh with and
without the three rules of #1241: ``composite._records_declared`` reads the
missing records, ``composite._without_shared_folds`` joins curved faces that
share a sliver, and ``composite._pins_on_plane`` takes a loop with a stored
point off its plane. It also counts, in each store, whether the records that
were read are as many as the file declares.

Writes ``dyn-922-declared-records.csv``, one row per Dev part, and fills the
reason of each part in ``dyn-922-no-closed-shell.csv``, the 122 parts that ended
in ``no-closed-shell`` in the joined run of 2026-12-22 (#1175).

Usage::

    PYTHONPATH=src python3 scripts/triage/dyn922_open_shells.py --corpus-root <root>
    python3 scripts/triage/dyn922_open_shells.py --check

``--check`` needs no corpus. It refuses a part that gets worse, a reason that
does not follow from the columns beside it, and a note with other counts.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts" / "triage")]

import n417_open_component as n417  # noqa: E402
from catpart.geometry import composite, export  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402
from n1186_last_extended_record_census import MANIFEST  # noqa: E402

DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-922-declared-records.csv"
OPEN = DATA / "dyn-922-no-closed-shell.csv"
NOTE = ROOT / "docs" / "evidence" / "2026-12-23-dyn-922-open-shells.md"
ARM = ("l2", "triangles", "open_edges", "stores_whole")
FIELDS = (
    "sha256",
    "local_path",
    "status",
    "stores",
    "stores_with_count",
    "records_added",
    "forms",
    "faces_joined",
    *(f"{arm}_{name}" for arm in ("before", "after") for name in ARM),
)
OPEN_FIELDS = (
    "sha256",
    "local_path",
    "reason",
    "triangles",
    "before_open_edges",
    "after_open_edges",
    "open_components",
    "flat_components",
    "warnings",
)
#: Warnings of the mesh routes that do not read facet records.
OTHER_ROUTES = {
    "bspline-surface-tessellated",
    "seebody-compact-face-gp-meshed",
    "bagrep-face-gp-meshed",
}
LEFT_OUT = {"curve-entry-loops-unexported", "extended-header-geometry-declined"}


def reason(row: dict) -> str:
    """Why the part has no closed shell, from the other columns of its row."""
    warnings = set(row["warnings"].split())
    if row["triangles"] == "":
        return "not-measured"
    if row["triangles"] == "0":
        return "no-surface"
    if row["after_open_edges"] == "0":
        return "closed-now"
    if row["open_components"] == row["flat_components"]:
        return "flat-sheet"
    if warnings & OTHER_ROUTES:
        return "no-facet-record"
    if warnings & LEFT_OUT:
        return "record-left-out"
    return "open-in-file"


def _whole(store, spans, element_count) -> bool | None:
    """Whether the store holds as many records as it declares (None: no count)."""
    spans = sorted(spans)
    if not spans:
        return None
    first = spans[0][0]
    declared = None
    for m in composite.FACET_COUNT_RE.finditer(store, max(first - 7, 0), first + 2):
        if m.end() == first:
            declared = m[1][0] if m[1] else int.from_bytes(m[2], "little")
    if declared is None:
        return None
    count, at = len(spans), first
    for start, end in spans:
        if start > at:
            between = composite._tile_records(store, at, start, None, element_count)
            count += len(between or ())
        at = max(at, end)
    return count == declared


def measure(data, *, rule: bool, shape: bool = False) -> dict:
    """The mesh of one part, and what its stores declare."""
    stores: dict = {}
    added: dict = {}
    joined = ""
    read, declared = composite.parse_extended_facet_records, composite._records_declared
    without_folds, on_plane = composite._without_shared_folds, composite._pins_on_plane

    def spy_folds(*args):
        nonlocal joined
        rest = without_folds(*args) if rule else None
        joined = "yes" if rest is not None else joined
        return rest

    def spy_declared(store, lo, hi, spans, element_count):
        records = declared(store, lo, hi, spans, element_count) if rule else []
        added[lo, hi] = records
        return records

    def spy_pins(*args):
        nonlocal joined
        holds = rule and on_plane(*args)
        joined = "yes" if holds else joined
        return holds

    def spy(store, lo, hi, element_count=None, elements=None, shipped_spans=()):
        records, n = read(store, lo, hi, element_count, elements, shipped_spans)
        spans = [*shipped_spans, *((r.offset, r.end) for r in records)]
        if spans and element_count is not None:
            stores[lo, hi] = _whole(store, spans, element_count)
        return records, n

    with (
        mock.patch.object(composite, "parse_extended_facet_records", spy),
        mock.patch.object(composite, "_records_declared", spy_declared),
        # The reading by the count alone came later (#1275).
        mock.patch.object(composite, "_records_counted", return_value=None),
        mock.patch.object(composite, "_without_shared_folds", spy_folds),
        mock.patch.object(composite, "_pins_on_plane", spy_pins),
    ):
        try:
            summary, vertices, triangles, groups = export.export_mesh_with_faces(data)
        except ExportError as exc:
            return {"l2": f"fail:{exc.error_class}"}
    edges: Counter = Counter()
    for a, b, c in triangles:
        edges.update((min(e), max(e)) for e in ((a, b), (b, c), (c, a)))
    records = [r for found in added.values() for r in found]
    parts = n417.measure(vertices, groups) if shape and triangles else {}
    return {
        "l2": "over-used-edges" if any(n > 2 for n in edges.values()) else "manifold",
        "triangles": len(triangles),
        "open_edges": sum(n == 1 for n in edges.values()),
        "stores": len(stores),
        "stores_with_count": sum(w is not None for w in stores.values()),
        "stores_whole": sum(w is True for w in stores.values()),
        "records_added": len(records),
        "forms": " ".join(
            f"{form}x{n}"
            for form, n in sorted(Counter(f"{r.marker:#04x}/{r.width}" for r in records).items())
        ),
        "faces_joined": joined,
        "warnings": " ".join(sorted({w["class"] for w in summary.get("warnings", [])})),
        "open_components": parts.get("open_components", ""),
        "flat_components": parts.get("flat_components", ""),
        "edges_left": parts.get("boundary_edges_left", ""),
    }


def census_row(job: tuple[str, dict, bool]) -> tuple[dict, dict]:
    root, part, is_open = job
    row = {"sha256": part["sha256"], "local_path": part["local_path"]}
    path = Path(root) / part["local_path"]
    if not path.is_file():
        return {**row, "status": "missing"}, row
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != part["sha256"]:
        return {**row, "status": "other-bytes"}, row
    after = measure(data, rule=True, shape=is_open)
    changed = after.get("records_added") or after.get("faces_joined")
    before = measure(data, rule=False, shape=is_open) if changed else after
    out = {
        **row,
        "status": "changed" if changed else "same",
        **{k: after.get(k, "") for k in FIELDS[3:8]},
        **{f"before_{name}": before.get(name, "") for name in ARM},
        **{f"after_{name}": after.get(name, "") for name in ARM},
    }
    if not is_open:
        return out, row
    return out, {
        **row,
        "triangles": str(after.get("triangles", 0)),
        "before_open_edges": str(before.get("edges_left", "")),
        "after_open_edges": str(after.get("edges_left", "")),
        "open_components": after.get("open_components", ""),
        "flat_components": after.get("flat_components", ""),
        "warnings": after.get("warnings", ""),
    }


def _read(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _write(path: Path, fields, rows) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fields, restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def check() -> int:
    rows, parts = _read(OUT), _read(OPEN)
    bad = []
    for row in rows:
        if row["status"] != "changed":
            continue
        if (
            row["after_l2"] != "manifold"
            or int(row["after_triangles"]) < int(row["before_triangles"])
            or int(row["after_stores_whole"]) < int(row["before_stores_whole"])
        ):
            bad.append(f"{row['sha256'][:12]}: worse with the rules")
    bad += [
        f"{row['sha256'][:12]}: the reason is {reason(row)}"
        for row in parts
        if row["reason"] != reason(row)
    ]
    counts = Counter(row["reason"] for row in parts)
    table = {
        name: int(n)
        for name, n in re.findall(
            r"^\| `([a-z-]+)`[^|]*\| (\d+) \|$", NOTE.read_text(encoding="utf-8"), re.M
        )
    }
    if table != dict(counts):
        bad.append(f"note: {table}, the CSV has {dict(counts)}")
    print(f"{len(rows)} parts: {dict(sorted(Counter(r['status'] for r in rows).items()))}")
    for name in ("stores", "stores_with_count", "before_stores_whole", "after_stores_whole"):
        print(f"{name}: {sum(int(r[name] or 0) for r in rows)}")
    print(f"reasons: {dict(counts.most_common())}")
    print("\n".join(bad), end="\n" if bad else "")
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if args.check:
        return check()
    if args.corpus_root is None:
        parser.error("--corpus-root is needed without --check")
    parts = [r for r in _read(MANIFEST) if r["split"] == "dev" and r["kind"] == "part"]
    parts.sort(key=lambda row: int(row["size_bytes"]))
    is_open = {row["sha256"] for row in _read(OPEN)}
    jobs = [(str(args.corpus_root), part, part["sha256"] in is_open) for part in parts]
    with Pool(args.jobs, maxtasksperchild=40) as pool:
        done = sorted(pool.imap_unordered(census_row, jobs), key=lambda r: r[0]["sha256"])
    _write(OUT, FIELDS, [row for row, _open in done])
    rows = [row for _all, row in done if row["sha256"] in is_open]
    for row in rows:
        row.setdefault("warnings", "")
        row.setdefault("triangles", "")
        row["reason"] = reason(row)
    _write(OPEN, OPEN_FIELDS, rows)
    return check()


if __name__ == "__main__":
    raise SystemExit(main())
