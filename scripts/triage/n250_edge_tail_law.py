#!/usr/bin/env python3
"""Law-test summary of the 0x29/0x2a edge-use census (N-250, #820).

Reads ``docs/evidence/data/n250-edge-tail-census.csv`` and writes one row per
law and group:

- ``keyed_form`` grouped by p-curve class: a parameter value keyed to a
  0x96/0x97 form against the independent vertex truth;
- ``first_form`` grouped by tail: a curve-keyed value applied to the curve's
  first form (the first-form extrapolation);
- ``duplicate_map``: parameter records whose references repeat, split by
  whether the repeated values agree (``dup-ok``) or not (``dup-conflict``).

Each row counts the endpoint tests and splits them by outcome: ``exact``
(within the ADR-0007 limit), ``vertex_conflict`` (the vertex's own forms
disagree beyond the limit, so the case cannot judge the law) and ``miss``
(outside the limit while the vertex is consistent: a real counterexample).

    python3 scripts/triage/n250_edge_tail_law.py
    python3 scripts/triage/n250_edge_tail_law.py --check
"""

from __future__ import annotations

import argparse
import collections
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CENSUS = ROOT / "docs/evidence/data/n250-edge-tail-census.csv"
OUT = ROOT / "docs/evidence/data/n250-edge-tail-law.csv"

COLUMNS = ("law", "group", "tests", "exact", "vertex_conflict", "miss")


def _form_classes(row: dict[str, str]) -> dict[int, str]:
    classes: dict[int, str] = {}
    for text in row["forms"].split(";"):
        if not text:
            continue
        parts = text.split(":")
        classes[int(parts[0], 16)] = parts[1]
    return classes


def build() -> list[dict[str, str]]:
    with CENSUS.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    counters: dict[tuple[str, str], collections.Counter[str]] = (
        collections.defaultdict(collections.Counter)
    )
    for row in rows:
        classes = _form_classes(row)
        for distance_key, forms_key, spread_key, limit_key in (
            ("start_form_dists", "start_keyed_forms", "truth_spread_v0", "limit_v0"),
            ("end_form_dists", "end_keyed_forms", "truth_spread_v1", "limit_v1"),
        ):
            if not row[limit_key]:
                continue
            forms = [int(text, 16) for text in row[forms_key].split(";") if text]
            distances = [float(text) for text in row[distance_key].split(";") if text]
            if len(forms) != len(distances):
                continue
            spread = float(row[spread_key] or 0.0)
            limit = float(row[limit_key])
            for form, distance in zip(forms, distances, strict=True):
                group = classes.get(form, "other")
                counter = counters[("keyed_form", group)]
                counter["tests"] += 1
                if spread > limit:
                    counter["vertex_conflict"] += 1
                elif distance <= limit:
                    counter["exact"] += 1
                else:
                    counter["miss"] += 1
        for distance_key, spread_key, limit_key in (
            ("start_first_dist", "truth_spread_v0", "limit_v0"),
            ("end_first_dist", "truth_spread_v1", "limit_v1"),
        ):
            if not row[distance_key] or not row[limit_key]:
                continue
            distance = float(row[distance_key])
            spread = float(row[spread_key] or 0.0)
            limit = float(row[limit_key])
            counter = counters[("first_form", row["tail_hex"])]
            counter["tests"] += 1
            if spread > limit:
                counter["vertex_conflict"] += 1
            elif distance <= limit:
                counter["exact"] += 1
            else:
                counter["miss"] += 1
        for note_key in ("start_map_note", "end_map_note"):
            note = row[note_key]
            if not note:
                continue
            counters[("duplicate_map", note)]["records"] += 1
    output: list[dict[str, str]] = []
    for (law, group), counter in sorted(counters.items()):
        if law == "duplicate_map":
            output.append(
                {
                    "law": law,
                    "group": group,
                    "tests": str(counter["records"]),
                    "exact": "",
                    "vertex_conflict": "",
                    "miss": "",
                }
            )
            continue
        output.append(
            {
                "law": law,
                "group": group,
                "tests": str(counter["tests"]),
                "exact": str(counter["exact"]),
                "vertex_conflict": str(counter["vertex_conflict"]),
                "miss": str(counter["miss"]),
            }
        )
    return output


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
    for row in rows:
        print(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
