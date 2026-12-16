#!/usr/bin/env python3
"""Check the N-428 store-seed face fallback CSVs (issue #854).

Re-derives every figure the evidence note quotes from the committed CSVs:

1. ``n428-store-seed-faces.csv`` holds one row per dyn-127 near-miss group
   in the band ``METRIC_GATE_MM < max_2000_80_mm <= 2 * METRIC_GATE_MM``,
   and ``crosses_gate`` agrees with ``best_mm``;
2. ``ab-n428-parts.csv`` is exactly the N-401 Dev parts whose primary cause
   is ``unfitted-faces`` plus the face-cohort parts, in N-401 order, and
   every ``outcome`` follows from its before and after columns;
3. no part loses ``exact_ok``;
4. ``n428-identity.csv`` is exactly the N-401 ``exact_ok`` parts and every
   STEP digest is unchanged.

``--summary`` prints the headline figures.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
METRIC_GATE_MM = 1e-3
BAND_FACTOR = 2


def _rows(name: str) -> list[dict]:
    return list(csv.DictReader((DATA / name).open(encoding="utf-8")))


def _float(text: str) -> float | None:
    return float(text) if text else None


def _outcome(row: dict) -> str:
    before, after = row["before_status"], row["after_status"]
    if before != "exact_ok" and after == "exact_ok":
        return "gained_exact"
    if before == "exact_ok" and after != "exact_ok":
        return "lost_exact"
    if row["before_cause"] != row["after_cause"]:
        return "moved_cause"
    return "unchanged"


def check() -> tuple[list[str], dict]:
    errors: list[str] = []
    n401 = _rows("n401-dev-parts.csv")
    faces = _rows("n428-store-seed-faces.csv")
    parts = _rows("ab-n428-parts.csv")
    identity = _rows("n428-identity.csv")

    for row in faces:
        tag = f"{row['part_id'][:12]} face {row['face_id']}"
        band = float(row["dyn127_max_mm"])
        if not METRIC_GATE_MM < band <= BAND_FACTOR * METRIC_GATE_MM:
            errors.append(f"{tag} dyn127_max_mm {band} is outside the band")
        best = _float(row["best_mm"])
        crosses = "yes" if best is not None and best <= METRIC_GATE_MM else "no"
        if row["group_found"] == "yes" and row["crosses_gate"] not in {crosses, ""}:
            errors.append(f"{tag} crosses_gate disagrees with best_mm")
    face_parts = {row["part_id"] for row in faces}

    expected = [
        r["sha256"]
        for r in n401
        if r["primary_cause"] == "unfitted-faces" or r["sha256"] in face_parts
    ]
    if [r["sha256"] for r in parts] != expected:
        errors.append(
            "parts are not the N-401 unfitted-faces and face-cohort parts in order"
        )
    for row in parts:
        if row["outcome"] != _outcome(row):
            errors.append(f"{row['sha256'][:12]} outcome is {row['outcome']!r}")
    lost = [r["sha256"][:12] for r in parts if r["outcome"] == "lost_exact"]
    if lost:
        errors.append(f"parts lost exact_ok: {lost[:5]}")

    exact = sorted(r["sha256"] for r in n401 if r["status"] == "exact_ok")
    if sorted(r["sha256"] for r in identity) != exact:
        errors.append("identity rows are not the N-401 exact_ok parts")
    changed = [
        r["sha256"][:12]
        for r in identity
        if r["same"] != "true" or r["before_sha16"] != r["after_sha16"]
    ]
    if changed:
        errors.append(f"STEP changed on exact_ok parts: {changed[:5]}")

    crossing = [r for r in faces if r["crosses_gate"] == "yes"]
    outcomes = Counter(r["outcome"] for r in parts)
    seeds = Counter(r["seed_kind"] for r in faces)
    summary = {
        "band_groups": len(faces),
        "band_parts": len(face_parts),
        "groups_found": sum(r["group_found"] == "yes" for r in faces),
        "seed_coaxial_cylinder_pair": seeds.get("coaxial-cylinder-pair", 0),
        "seed_coaxial_cone_pair": seeds.get("coaxial-cone-pair", 0),
        "seed_none": seeds.get("none", 0),
        "groups_crossing_gate": len(crossing),
        "parts_with_crossing_group": len({r["part_id"] for r in crossing}),
        "parts": len(parts),
        "gained_exact": outcomes.get("gained_exact", 0),
        "moved_cause": outcomes.get("moved_cause", 0),
        "unchanged": outcomes.get("unchanged", 0),
        "lost_exact": outcomes.get("lost_exact", 0),
        "gained_outside_face_cohort": sum(
            r["outcome"] == "gained_exact" and r["in_face_cohort"] == "false"
            for r in parts
        ),
        "after_timeouts": sum(r["after_cause"] == "timeout" for r in parts),
        "before_reruns": sum(r["before_source"] == "rerun" for r in parts),
        "exact_parts_checked": len(identity),
        "exact_parts_changed": len(changed),
    }
    return errors, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    errors, summary = check()
    for error in errors:
        print(f"FAIL {error}", file=sys.stderr)
    if args.summary:
        for key, value in summary.items():
            print(f"{key}={value}")
    if not errors:
        print("n428 csvs OK")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
