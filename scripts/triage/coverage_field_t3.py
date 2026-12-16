#!/usr/bin/env python3
"""dyn-823: does the reported L2 coverage field (#78) see the T3 gain?

The T3 relaxed families (#61) added +22,578 triangles / +176,185.3 mm2
over 115 carrier parts with 0 manifold regressions, and the L2 rate did
not move.  This script measures the 115 carriers (Dev rows only) twice
through the fitness runner's own per-part seam, ``_measure_l2`` then
``_l2_coverage`` exactly as ``run_fitness`` calls them:

- ``base``    -- ``composite.RELAXED_SHORT_MARKERS = ()`` (T3 off, the
  ``measure_relaxed_delta.py`` patch);
- ``shipped`` -- the shipped markers.

It writes one row per carrier and prints the per-arm split aggregate
(:func:`catpart.fitness.coverage.split_block`) and the paired delta.
The question is whether the field rises while every L2 verdict stays
the same.  It is a local two-arm Dev measurement, not a fitness row:
fitness rows come only from the owner's run (ADR-0003).

Usage::

    python scripts/triage/coverage_field_t3.py --corpus-root /path/to/root
    python scripts/triage/coverage_field_t3.py --check   # corpus-free

``--corpus-root`` is the directory the manifest's ``local_path`` values
resolve against.  ``--check`` re-derives every claim from the committed
CSV and compares it with the committed claims CSV.
"""

from __future__ import annotations

import argparse
import csv
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.fitness.coverage import paired_delta, split_block  # noqa: E402

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
ROSTER = ROOT / "docs" / "evidence" / "data" / "relaxed-facets-delta.csv"
OUT = ROOT / "docs" / "evidence" / "data" / "dyn-823-coverage-field-t3.csv"
CLAIMS = ROOT / "docs" / "evidence" / "data" / "dyn-823-coverage-field-t3-claims.csv"

ARMS = ("base", "shipped")
PER_ARM = (
    "l2_status",
    "l2_reason",
    "area_mm2",
    "bbox_diag_mm",
    "area_density",
    "used_vertex_fraction",
)
FIELDS = ["sha16", "path"] + [f"{arm}_{name}" for arm in ARMS for name in PER_ARM]
CLAIM_FIELDS = ["claim", "value"]


def roster() -> list[dict[str, str]]:
    """The 115 T3 carriers joined to the manifest, Dev rows only."""
    manifest = {
        row["sha256"][:16]: row for row in csv.DictReader(MANIFEST.open(newline="", encoding="utf-8"))
    }
    rows = []
    for row in csv.DictReader(ROSTER.open(newline="", encoding="utf-8")):
        entry = manifest.get(row["sha16"])
        if entry is None or entry["split"] != "dev":
            continue
        rows.append({"sha16": row["sha16"], "path": entry["path"], "local_path": entry["local_path"]})
    return sorted(rows, key=lambda r: r["sha16"])


def measure(corpus_root: Path) -> list[dict]:
    from catpart.fitness.runner import _l2_coverage, _measure_l2
    from catpart.geometry import composite

    shipped_markers = composite.RELAXED_SHORT_MARKERS
    out = []
    with tempfile.TemporaryDirectory(prefix="dyn823-") as scratch:
        for index, carrier in enumerate(roster()):
            path = corpus_root / carrier["local_path"]
            if not path.is_file():
                raise SystemExit(f"missing Dev carrier on disk: {carrier['local_path']}")
            row = {"sha16": carrier["sha16"], "path": carrier["path"]}
            for arm in ARMS:
                ply_path = Path(scratch) / f"{carrier['sha16']}-{arm}.ply"
                composite.RELAXED_SHORT_MARKERS = () if arm == "base" else shipped_markers
                try:
                    l2 = _measure_l2(path, ply_path)
                finally:
                    composite.RELAXED_SHORT_MARKERS = shipped_markers
                coverage = _l2_coverage(l2, ply_path) or {}
                ply_path.unlink(missing_ok=True)
                row[f"{arm}_l2_status"] = l2["status"]
                row[f"{arm}_l2_reason"] = l2["failed_check"] or l2["error_class"] or ""
                for name in PER_ARM[2:]:
                    value = coverage.get(name)
                    row[f"{arm}_{name}"] = "" if value is None else f"{value:.6f}"
            out.append(row)
            print(f"{index + 1:>3} {row['sha16']} {row['base_l2_status']}->{row['shipped_l2_status']}", file=sys.stderr)
    return out


def as_records(rows: list[dict], arm: str) -> list[dict]:
    """The CSV rows as report ``files`` records for one arm."""
    records = []
    for row in rows:
        coverage = None
        if row[f"{arm}_area_mm2"] != "":
            coverage = {
                name: (float(row[f"{arm}_{name}"]) if row[f"{arm}_{name}"] != "" else None)
                for name in PER_ARM[2:]
            }
        records.append(
            {"sha256": row["sha16"], "l2": {"status": row[f"{arm}_l2_status"], "coverage": coverage}}
        )
    return records


def claims(rows: list[dict]) -> list[dict]:
    base, shipped = as_records(rows, "base"), as_records(rows, "shipped")
    base_block = split_block([r["l2"] for r in base])
    shipped_block = split_block([r["l2"] for r in shipped])
    delta = paired_delta(base, shipped)
    values = {
        "dev_carriers": len(rows),
        "l2_verdict_changes": sum(
            1
            for r in rows
            if (r["base_l2_status"], r["base_l2_reason"]) != (r["shipped_l2_status"], r["shipped_l2_reason"])
        ),
        "base_l2_pass": sum(1 for r in rows if r["base_l2_status"] == "pass"),
        "shipped_l2_pass": sum(1 for r in rows if r["shipped_l2_status"] == "pass"),
        "base_area_density_sum": base_block["area_density_sum"],
        "shipped_area_density_sum": shipped_block["area_density_sum"],
        "base_area_mm2_sum": base_block["area_mm2_sum"],
        "shipped_area_mm2_sum": shipped_block["area_mm2_sum"],
        "base_area_density_median": base_block["area_density_median"],
        "shipped_area_density_median": shipped_block["area_density_median"],
        "paired_parts": delta["paired_parts"],
        "paired_gained": delta["gained"],
        "paired_lost": delta["lost"],
        "paired_area_density_delta": delta["area_density_delta"],
        "paired_area_mm2_delta": delta["area_mm2_delta"],
    }
    return [{"claim": key, "value": "" if v is None else str(v)} for key, v in values.items()]


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--corpus-root", type=Path)
    group.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    if args.check:
        derived = claims(read_csv(OUT))
        committed = read_csv(CLAIMS)
        if derived != committed:
            for want, got in zip(committed, derived):
                if want != got:
                    print(f"dyn-823 check: {want} != {got}")
            print("dyn-823 check: FAIL")
            return 1
        print(f"dyn-823 check: OK ({len(committed)} claims from {OUT.name})")
        return 0

    rows = measure(args.corpus_root)
    write_csv(OUT, FIELDS, rows)
    result = claims(rows)
    write_csv(CLAIMS, CLAIM_FIELDS, result)
    for item in result:
        print(f"{item['claim']:<30} {item['value']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
