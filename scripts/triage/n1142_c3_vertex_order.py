#!/usr/bin/env python3
"""N-1142 C3 probe: does any axis order reproduce the stored normals? (#1142)

The C3 audit claim was that ``lex_rank_map`` sorts the pool by (x, y, z) while
the ``04 04 fd ff`` list node orders it differently (z first).  This script
tests that hypothesis directly on the two parts the audit named: for the
identity order, the committed (x, y, z) order and all 48 signed axis
permutations, it maps every short facet record's references through that
order and counts the emitted triangles whose geometric normal agrees with
the record's stored normal.

    python scripts/triage/n1142_c3_vertex_order.py \
        --corpus-root /home/alan/dev/catpart-corpus \
        --out docs/evidence/data/n1142-c3-vertex-order.csv

A hypothesis "order X explains the part" would show ``disagree = 0`` for
some order.  The committed CSV is the measured answer; the code is not
changed from it.
"""

from __future__ import annotations

import argparse
import csv
import itertools
import math
import mmap
from pathlib import Path

import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry import facets, pool, store  # noqa: E402

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
OUT = ROOT / "docs" / "evidence" / "data" / "n1142-c3-vertex-order.csv"
PARTS = ("b9b887db0d51", "6888b9868df8")
FIELDS = (
    "sha256",
    "sha12",
    "order",
    "axis_order",
    "signs",
    "triangles_with_normal",
    "agree",
    "disagree",
)


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _unit(vector):
    norm = math.sqrt(sum(value * value for value in vector))
    return tuple(value / norm for value in vector) if norm > 1e-12 else None


def _score(pool_points, lex, records) -> tuple[int, int]:
    agree = disagree = 0
    for record in records:
        if record.normal is None:
            continue
        for refs in facets.record_loops(record):
            points = [lex[ref] for ref in refs]
            for t in range(len(points) - 2):
                tri = (points[t], points[t + 1], points[t + 2])
                a, b, c = (pool_points[i] for i in tri)
                normal = _unit(_cross(_sub(b, a), _sub(c, a)))
                if normal is None:
                    continue
                dot = sum(normal[i] * record.normal[i] for i in range(3))
                if dot > 0:
                    agree += 1
                else:
                    disagree += 1
    return agree, disagree


def measure(sha: str, corpus_root: Path) -> list[dict[str, str]]:
    row = next(
        r for r in csv.DictReader(MANIFEST.open(encoding="utf-8"))
        if r["sha256"].startswith(sha)
    )
    path = corpus_root / row["local_path"]
    with path.open("rb") as handle:
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            d8 = int.from_bytes(data[8:12], "big")
            blocks = store.valid_blocks(data)
            span = None
            for block, name in blocks:
                if name != "CATStdCont":
                    continue
                try:
                    span = store.locate_store(data, block, blocks, d8)
                except Exception:  # noqa: BLE001 - try the next block
                    continue
                if span is not None:
                    break
            if span is None:
                raise SystemExit(f"{sha}: no CATStdCont store")
            groups, kinds = pool.scan_pool_groups(data, span.body_lo, span.body_hi)
            flat = [vertex for group in groups for vertex in group.vertices]
            if pool.has_composite_space(kinds):
                raise SystemExit(f"{sha}: composite store, not the clean route")
            scan = facets.scan_facets(data, span.body_lo, span.body_hi, clean_store=True)
        finally:
            data.close()
    rows = []
    orders: list[tuple[str, tuple[int, ...], tuple[int, ...]]] = [
        ("walk", (0, 1, 2), (1, 1, 1)),
        ("xyz", (0, 1, 2), (1, 1, 1)),
    ]
    for axis in itertools.permutations(range(3)):
        for signs in itertools.product((1, -1), repeat=3):
            orders.append((f"perm{axis}{signs}", axis, signs))
    seen = set()
    for name, axis, signs in orders:
        key = (axis, signs)
        if name == "walk":
            key = ("walk",)
        elif name == "xyz":
            key = ((0, 1, 2), (1, 1, 1))
        if key in seen:
            continue
        seen.add(key)
        lex = (
            list(range(len(flat)))
            if name == "walk"
            else sorted(
                range(len(flat)),
                key=lambda i: tuple(
                    signs[k] * flat[i][axis[k]] for k in range(3)
                ),
            )
        )
        agree, disagree = _score(flat, lex, scan.records)
        rows.append(
            {
                "sha256": row["sha256"],
                "sha12": sha,
                "order": name,
                "axis_order": "".join(str(a) for a in axis),
                "signs": "".join("+" if sign > 0 else "-" for sign in signs),
                "triangles_with_normal": str(agree + disagree),
                "agree": str(agree),
                "disagree": str(disagree),
            }
        )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path, default=Path("/home/alan/dev/catpart-corpus"))
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    rows = []
    for sha in PARTS:
        rows.extend(measure(sha, args.corpus_root))
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} rows to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
