#!/usr/bin/env python3
"""The kind-2 seam table of the N-250 family over the dyn-276 seam set.

Reads the 652 kind-2 rows of `docs/evidence/data/dyn-276-f1-kind23-seams.csv`
and joins them with the per-seam torus measurement of
`docs/evidence/data/n251-torus-kind2-seams.csv` on (sha256, face_id,
edge_id).  One row per seam with the measurement's outcome, classified:

- `exact`: a residual within the ADR-0007 limit (the measurement's exact=1);
- `not-exact`: an evaluable seam whose residual is outside it;
- `not-evaluable`: no residual (no independent truth, or the own form does
  not parse).

    python3 scripts/triage/n250_kind2_seam_table.py
    python3 scripts/triage/n250_kind2_seam_table.py --check
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DYN276 = ROOT / "docs/evidence/data/dyn-276-f1-kind23-seams.csv"
N251 = ROOT / "docs/evidence/data/n251-torus-kind2-seams.csv"
OUT = ROOT / "docs/evidence/data/n250-f1-kind2-seam-table.csv"

COLUMNS = (
    "sha12",
    "face_id",
    "edge_id",
    "torus_id",
    "own_form",
    "own_params",
    "mode",
    "truth",
    "residual",
    "limit",
    "exact",
    "classification",
    "blocker",
    "truth_gap",
    "vertex_spread",
)


def build() -> list[dict[str, str]]:
    with DYN276.open(newline="", encoding="utf-8") as handle:
        seams = [row for row in csv.DictReader(handle) if row["kind"] == "2"]
    with N251.open(newline="", encoding="utf-8") as handle:
        measured = {
            (row["sha256"], row["face_id"], row["edge_id"]): row
            for row in csv.DictReader(handle)
        }
    rows: list[dict[str, str]] = []
    for seam in seams:
        key = (seam["sha256"], seam["face_id"], seam["edge_id"])
        measurement = measured.get(key)
        if measurement is None:
            classification = "not-evaluable"
            measurement = {}
        elif measurement["exact"] == "1":
            classification = "exact"
        elif measurement["residual"]:
            classification = "not-exact"
        else:
            classification = "not-evaluable"
        rows.append(
            {
                "sha12": seam["sha256"][:12],
                "face_id": seam["face_id"],
                "edge_id": seam["edge_id"],
                "torus_id": measurement.get("torus_id", ""),
                "own_form": measurement.get("own_form", ""),
                "own_params": measurement.get("own_params", ""),
                "mode": measurement.get("mode", ""),
                "truth": measurement.get("truth", ""),
                "residual": measurement.get("residual", ""),
                "limit": measurement.get("limit", ""),
                "exact": measurement.get("exact", ""),
                "classification": classification,
                "blocker": measurement.get("blocker", seam.get("blocker", "")),
                "truth_gap": measurement.get("truth_gap", ""),
                "vertex_spread": measurement.get("vertex_spread", ""),
            }
        )
    rows.sort(key=lambda row: (row["sha12"], int(row["face_id"]), int(row["edge_id"])))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    rows = build()
    if args.check:
        with args.out.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if tuple(reader.fieldnames or ()) != COLUMNS:
                raise SystemExit("header mismatch")
            if list(reader) != rows:
                raise SystemExit("committed CSV differs from the rebuild")
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["classification"]] = counts.get(row["classification"], 0) + 1
    print(f"seams={len(rows)} " + " ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    evaluable = [float(row["residual"]) for row in rows if row["residual"]]
    if evaluable:
        print(f"max_residual={max(evaluable):.6g}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
