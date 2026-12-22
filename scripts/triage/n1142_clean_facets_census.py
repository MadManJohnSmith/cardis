#!/usr/bin/env python3
"""What the clean facet route reads, before and after #1142.

One row per Dev part that exports through this route. "Before" is the same
code without the two readings of #1142: the records with a 5- or 6-byte
header, and the vertex order that the facet node stores. A triangle is "on
plane" when its normal agrees with the one its record stores.

    python scripts/triage/n1142_clean_facets_census.py --corpus-root <corpus>
    python scripts/triage/n1142_clean_facets_census.py --check

``--check`` needs no corpus. It refuses a row with an unread record and a
``complete`` quality, a triangle off its plane, more open edges than before, or
an order that no stored list gives.
"""

from __future__ import annotations

import argparse
import csv
import multiprocessing
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry import ExportError, composite, export, facets  # noqa: E402

OUT = ROOT / "docs/evidence/data/n1142-clean-facets-census.csv"
SIDES = ("triangles", "open_edges", "on_plane", "off_plane", "quality")
FIELDS = (
    "sha12", "path", "short_records", "long_records", "unread_records", "vertex_order",
    *(f"{name}_{side}" for name in SIDES for side in ("before", "after")),
)


def planes(pool, order, scan) -> tuple[int, int]:
    """Triangles whose normal agrees, and does not, with that of their record."""
    on = off = 0
    for record in (*scan.records, *scan.extended):
        if record.normal is None:
            continue
        single = facets.FacetScan(0, (), 0, {}, extended=(record,))
        if record in scan.records:
            single = facets.FacetScan(0, (record,), 0, {})
        for a, b, c in facets.decode_soup(pool, order, single).triangles:
            cross = facets._cross(
                facets._sub(pool[b], pool[a]), facets._sub(pool[c], pool[a])
            )
            length = sum(v * v for v in cross) ** 0.5 * sum(v * v for v in record.normal) ** 0.5
            agree = sum(p * q for p, q in zip(cross, record.normal)) > 0.999 * length
            on, off = on + agree, off + (not agree)
    return on, off


def side(data) -> dict | None:
    """One export, or None when it does not take the clean facet route."""
    calls, sorted_pools = [], []

    def soup(*args):
        calls.append(args[:3])
        return decode(*args)

    def rank(pool):
        sorted_pools.append(pool)
        return by_xyz(pool)

    decode, by_xyz = facets._decode_soup, facets.lex_rank_map
    with (
        mock.patch.object(facets, "_decode_soup", soup),
        mock.patch.object(facets, "lex_rank_map", rank),
    ):
        try:
            summary, _, triangles = export._export_data(data)
        except ExportError:
            return None
    if not calls or "composite" in summary or not summary["facet_record_count"]:
        return None
    pool, order, scan = calls[-1]
    on, off = planes(pool, order, scan)
    return {
        "scan": scan,
        # "sorted": no stored list has the points of the pool.
        "order": "sorted"
        if any(seen is pool for seen in sorted_pools)
        else "xyz"
        if order == by_xyz(pool)
        else "other",
        "triangles": len(triangles),
        "open_edges": summary["mesh"]["boundary_edge_count"],
        "on_plane": on,
        "off_plane": off,
        "quality": summary["quality"]["status"],
    }


def measure(job: tuple[str, str, Path]) -> dict | None:
    sha12, rel_path, path = job
    data = path.read_bytes()
    after = side(data)
    if after is None:
        return None
    with (
        mock.patch.object(composite, "parse_extended_facet_records", lambda *a, **k: ([], 0)),
        mock.patch.object(composite, "unread_headers", lambda *a: 0),
        mock.patch.object(facets, "reference_order", lambda d, lo, hi, p: facets.lex_rank_map(p)),
    ):
        before = side(data)
    scan = after["scan"]
    row = {
        "sha12": sha12,
        "path": rel_path,
        "short_records": len(scan.records),
        "long_records": len(scan.extended),
        "unread_records": scan.unresolved_candidates,
        "vertex_order": after["order"],
    }
    for name in SIDES:
        row |= {f"{name}_before": before[name], f"{name}_after": after[name]}
    return row


def check() -> list[str]:
    bad = []
    with OUT.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        if row["unread_records"] != "0" and row["quality_after"] == "complete":
            bad.append(f"{row['sha12']}: complete with an unread record")
        if row["off_plane_after"] != "0":
            bad.append(f"{row['sha12']}: a triangle is off its plane")
        if row["vertex_order"] == "sorted":
            bad.append(f"{row['sha12']}: no stored vertex list")
        if int(row["open_edges_after"]) > int(row["open_edges_before"]):
            bad.append(f"{row['sha12']}: more open edges than before")
    print(f"n1142_clean_facets_census: {len(rows)} parts, {len(bad)} findings")
    return bad


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--corpus-root", type=Path)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if not args.check:
        if args.corpus_root is None:
            ap.error("--corpus-root is needed without --check")
        with (ROOT / "manifests/corpus-manifest.csv").open(newline="", encoding="utf-8") as fh:
            jobs = [
                (r["sha256"][:12], r["local_path"], args.corpus_root / r["local_path"])
                for r in csv.DictReader(fh)
                if r["split"] == "dev" and r["kind"] == "part"
            ]
        with multiprocessing.Pool() as pool:
            rows = [row for row in pool.imap(measure, sorted(jobs)) if row]
        with OUT.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    bad = check()
    print("\n".join(bad), end="\n" if bad else "")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
