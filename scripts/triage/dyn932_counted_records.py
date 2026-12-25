"""dyn-932: the facet records by the count of the file against the readers by header (#1275).

``02 0a`` and a count stand before the first facet record of a store, the
records follow one another, and ``X0 04 04 ff`` closes the list. When the bytes
are that many records in one way only, that is what the store holds.

For each Dev part the mesh is exported with and without that reading. Per store
the table says what the count gives:

- ``agree``: the same records that the readers by header took,
- ``corrected``: other records,
- ``no-tiling``: the bytes are not that many records in one way,
- ``no-count``: no count stands before the first record.

A route can try a store with the elements of a node that is not its own, and such
a try can end in ``no-tiling``. So the last answer for each store counts.

Usage::

    python scripts/triage/dyn932_counted_records.py --corpus-root <corpus>
    python scripts/triage/dyn932_counted_records.py --check
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts" / "triage")]

from catpart.geometry import composite, export  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402
from n1186_last_extended_record_census import MANIFEST  # noqa: E402

OUT = ROOT / "docs" / "evidence" / "data" / "dyn-932-counted-records.csv"
STORES = ("agree", "corrected", "no-tiling", "no-count")
ARM = ("l2", "triangles", "open_edges")
FIELDS = (
    "sha256",
    "local_path",
    "status",
    *STORES,
    "records_changed",
    *(f"{arm}_{name}" for arm in ("before", "after") for name in ARM),
)


def _answer(store, lo, hi, taken, element_count) -> tuple[str, int]:
    """What the count of one store gives beside the records ``taken`` by header."""
    first = min(taken)[0]
    answer = "no-count"
    for m in composite.FACET_COUNT_RE.finditer(store, lo, min(first + 2, hi)):
        declared = m[1][0] if m[1] else int.from_bytes(m[2], "little")
        if 7 * declared > hi - m.end():
            continue
        listed = composite._tile_records(store, m.end(), hi, declared, element_count)
        if listed is not None:
            spans = {(r.offset, r.end) for r in listed if r.refs}
            changed = len(spans.symmetric_difference(taken))
            return ("corrected" if changed else "agree"), changed
        answer = "no-tiling"
    return answer, 0


def measure(data, *, rule: bool) -> dict:
    stores: dict = {}
    extended, counted = composite.parse_extended_facet_records, composite._records_counted

    def spy(store, lo, hi, element_count=None, elements=None, shipped_spans=()):
        records, n = extended(store, lo, hi, element_count, elements, shipped_spans)
        taken = {*shipped_spans, *((r.offset, r.end) for r in records)}
        if not rule and taken and element_count is not None:
            stores[lo, hi] = _answer(store, lo, hi, taken, element_count)
        return records, n

    with (
        mock.patch.object(composite, "parse_extended_facet_records", spy),
        mock.patch.object(
            composite, "_records_counted", counted if rule else lambda *_args: None
        ),
    ):
        try:
            _summary, _vertices, triangles, _groups = export.export_mesh_with_faces(data)
        except ExportError as exc:
            return {"l2": f"fail:{exc.error_class}", "stores": stores}
    edges: Counter = Counter()
    for a, b, c in triangles:
        edges.update((min(e), max(e)) for e in ((a, b), (b, c), (c, a)))
    return {
        "l2": "over-used-edges" if any(n > 2 for n in edges.values()) else "manifold",
        "triangles": len(triangles),
        "open_edges": sum(n == 1 for n in edges.values()),
        "stores": stores,
    }


def census_row(job: tuple[str, dict]) -> dict:
    root, part = job
    row = {"sha256": part["sha256"], "local_path": part["local_path"]}
    path = Path(root) / part["local_path"]
    if not path.is_file():
        return {**row, "status": "missing"}
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != part["sha256"]:
        return {**row, "status": "other-bytes"}
    before = measure(data, rule=False)
    changed = sum(n for _answer, n in before["stores"].values())
    after = measure(data, rule=True) if changed else before
    kinds = Counter(answer for answer, _n in before["stores"].values())
    return {
        **row,
        "status": "changed" if any(before.get(k) != after.get(k) for k in ARM) else "same",
        **{name: kinds[name] for name in STORES},
        "records_changed": changed,
        **{f"before_{name}": before.get(name, "") for name in ARM},
        **{f"after_{name}": after.get(name, "") for name in ARM},
    }


def _read(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def check() -> int:
    rows = _read(OUT)
    bad = [
        f"{row['sha256'][:12]}: worse with the count of the file"
        for row in rows
        if row["status"] == "changed"
        and (
            row["after_l2"] != "manifold"
            or int(row["after_triangles"]) < int(row["before_triangles"])
            or int(row["after_open_edges"]) > int(row["before_open_edges"])
        )
    ]
    print(f"{len(rows)} parts: {dict(sorted(Counter(r['status'] for r in rows).items()))}")
    for name in STORES:
        print(f"{name}: {sum(int(row[name] or 0) for row in rows)}")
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
    jobs = [(str(args.corpus_root), part) for part in parts]
    with Pool(args.jobs, maxtasksperchild=40) as pool:
        rows = sorted(pool.imap_unordered(census_row, jobs), key=lambda r: r["sha256"])
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, FIELDS, restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return check()


if __name__ == "__main__":
    raise SystemExit(main())
