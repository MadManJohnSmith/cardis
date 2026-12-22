#!/usr/bin/env python3
"""Dev census of faces entering the multi-hole bridging fallback (N-250).

The fallback `_triangulate_loops_visible` is called only when the previous
planar path returned no accepted triangulation, so a part that decoded on
`origin/main` cannot change mesh: every one of its faces took the old path.
This script measures that: it decodes every Dev part present, counts the
fallback calls per part, and joins the committed L2 A/B base status.

    PYTHONPATH=src python3 scripts/triage/n250_bridge_fallback_census.py \
        --corpus-root /path/to/corpus \
        --ab-csv docs/evidence/data/ab-b4e58cd-f829949-all-dev.csv
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from catpart.geometry import e5_planar

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT = ROOT / "docs/evidence/data/n250-bridge-fallback-census.csv"

COLUMNS = ("sha12", "path", "fallback_faces", "decodes", "base_status")


def build(corpus_root: Path, ab_csv: Path | None) -> list[dict[str, str]]:
    base: dict[str, str] = {}
    if ab_csv is not None and ab_csv.is_file():
        with ab_csv.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                base[row["sha256"]] = row["base_status"]
    rows: list[dict[str, str]] = []
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        dev = [row for row in csv.DictReader(handle) if row["split"] == "dev"]
    for entry in dev:
        path = corpus_root / entry["local_path"]
        if not path.is_file():
            continue
        records = e5_planar._record_index(path.read_bytes())
        if records is None:
            continue
        counter = [0]
        original = e5_planar._triangulate_loops_visible

        def counting(polygons, _original=original, _counter=counter):
            _counter[0] += 1
            return _original(polygons)

        e5_planar._triangulate_loops_visible = counting
        try:
            decoded = e5_planar._decode_records(records)
        finally:
            e5_planar._triangulate_loops_visible = original
        if counter[0] == 0:
            continue
        rows.append(
            {
                "sha12": entry["sha256"][:12],
                "path": entry["path"],
                "fallback_faces": str(counter[0]),
                "decodes": "yes" if decoded is not None else "no",
                "base_status": base.get(entry["sha256"], ""),
            }
        )
    rows.sort(key=lambda row: row["sha12"])
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--ab-csv", type=Path)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        with args.out.open(newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            if tuple(next(reader)) != COLUMNS:
                raise SystemExit("header mismatch")
            for line_no, row in enumerate(reader, 2):
                if len(row) != len(COLUMNS):
                    raise SystemExit(f"{args.out}:{line_no}: width {len(row)}")
        return 0
    if args.corpus_root is None:
        raise SystemExit("--corpus-root is required to rebuild")
    rows = build(args.corpus_root, args.ab_csv)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"parts with fallback: {len(rows)}")
    for row in rows:
        print(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
