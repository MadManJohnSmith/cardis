#!/usr/bin/env python3
"""dyn-789: independent recount of dyn-753's 26 checks against dyn-125.

Every observed value is derived here, from scratch, out of the
committed dyn-125 development CSVs (``dyn-125-dev-parts.csv`` and
``dyn-125-dev-summary.csv``). The CSV given by ``--dyn753-csv`` is
only the audit target: it contributes check ids, categories,
descriptions and the published expected strings. Nothing produced by
dyn-753 (nor by dyn-745, dyn-737 or any earlier link of the chain) is
imported, read for aggregation, or reused while computing.
While dyn-753 is unmerged, materialize its CSV with ``git show
origin/fleet/dyn-753-dyn745-recount:``
``docs/evidence/data/dyn-753-dyn745-recount-checks.csv``.

No corpus, STEP, runtime JSONL or held-out v2 data is read.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "docs" / "evidence" / "data"
PARTS_CSV = DATA_DIR / "dyn-125-dev-parts.csv"
SUMMARY_CSV = DATA_DIR / "dyn-125-dev-summary.csv"
OUT_CSV = DATA_DIR / "dyn-789-dyn753-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
SURFACE_COLUMNS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
BAND_CHECK_IDS = {
    "planar_only": "C018",
    "planar_cyl": "C019",
    "unfit_with_bspline_bytes": "C020",
    "unfit_other": "C021",
    "no_closed_shell": "C022",
}
HEADLINE_LABELS = (
    "all_dev_parts",
    "census_closed_shell_population",
    "pilot_planar_ceiling_slice",
)


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def tolerance_of(row: dict[str, str]) -> float | None:
    raw = (row.get("volume_tol_rel") or "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def surface_total(row: dict[str, str]) -> int:
    total = 0
    for column in SURFACE_COLUMNS:
        raw = (row.get(column) or "").strip()
        total += int(raw) if raw else 0
    return total


def derive(
    parts: list[dict[str, str]], summary: list[dict[str, str]]
) -> dict[str, str]:
    headline = next(entry for entry in summary if entry["row"] == "all_dev_parts")
    exact = [row for row in parts if row["status"] == "exact_ok"]

    with_tol: list[tuple[dict[str, str], float]] = []
    without_tol = 0
    for row in exact:
        tol = tolerance_of(row)
        if tol is None:
            without_tol += 1
        else:
            with_tol.append((row, tol))

    tolerances = [tol for _, tol in with_tol]
    planar = [(row, tol) for row, tol in with_tol if surface_total(row) == 0]
    curved = [(row, tol) for row, tol in with_tol if surface_total(row) > 0]
    flagged = [(row, tol) for row, tol in with_tol if tol > 0.1]
    worst = max(tolerances)

    exact_per_band: dict[str, int] = defaultdict(int)
    flagged_per_band: dict[str, int] = defaultdict(int)
    for row in exact:
        exact_per_band[row["census_band"]] += 1
    for row, _ in flagged:
        flagged_per_band[row["census_band"]] += 1

    bands = {row["census_band"] for row in parts}
    summary_labels = {entry["row"] for entry in summary}
    band_rows = len({f"band_{band}" for band in bands} & summary_labels)
    headline_rows = len(set(HEADLINE_LABELS) & summary_labels)

    derived = {
        "C001": len(parts),
        "C002": len({row["sha256"] for row in parts}),
        "C003": len(exact),
        "C004": int(headline["denominator"]),
        "C005": int(headline["exact_ok"]),
        "C006": without_tol,
        "C007": len(with_tol),
        "C008": len(flagged),
        "C009": f"{worst:.6f}",
        "C010": sum(1 for tol in tolerances if tol > 1.0),
        "C011": len(planar),
        "C012": sorted({tol for _, tol in planar}),
        "C013": len(curved),
        "C014": min(tol for _, tol in curved),
        "C015": sum(1 for _, tol in curved if tol < 1e-4),
        "C016": sum(1 for row, tol in with_tol if float(row["rel_volume_err"]) <= tol),
        "C017": sum(
            1 for row, _ in with_tol if float(row["max_vertex_dist_mm"]) <= 1e-3
        ),
        "C023": band_rows + headline_rows,
        "C024": sum(exact_per_band[band] for band in bands),
        "C025": sum(flagged_per_band[band] for band in bands),
        "C026": worst,
    }
    for band, check_id in BAND_CHECK_IDS.items():
        derived[check_id] = flagged_per_band[band]

    rendered = {
        key: repr(value) if isinstance(value, float) else str(value)
        for key, value in derived.items()
    }
    return rendered


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS_CSV)
    parser.add_argument("--summary", type=Path, default=SUMMARY_CSV)
    parser.add_argument("--dyn753-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=OUT_CSV)
    args = parser.parse_args()

    derived = derive(load_csv(args.parts), load_csv(args.summary))
    target = load_csv(args.dyn753_csv)
    target_ids = [row["check_id"] for row in target]
    if sorted(target_ids) != sorted(derived):
        raise ValueError(
            f"dyn-753 check ids {target_ids} do not cover derived {sorted(derived)}"
        )

    discrepancies: list[str] = []
    checked: list[dict[str, str]] = []
    for row in target:
        observed = derived[row["check_id"]]
        if observed == row["expected"] == row["observed"]:
            verdict = "MATCH"
        else:
            verdict = "MISMATCH"
            discrepancies.append(row["check_id"])
        checked.append(
            {
                "check_id": row["check_id"],
                "category": row["category"],
                "description": row["description"],
                "expected": row["expected"],
                "observed": observed,
                "result": verdict,
            }
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(checked)

    print(
        f"dyn-753 recount (dyn-789): {len(checked)} checks, "
        f"{len(checked) - len(discrepancies)} MATCH, {len(discrepancies)} mismatches"
    )
    print(f"output: {args.out}")
    for check_id in discrepancies:
        entry = next(item for item in checked if item["check_id"] == check_id)
        print(
            f"MISMATCH {check_id}: expected={entry['expected']} "
            f"observed={entry['observed']}"
        )
    return 1 if discrepancies else 0


if __name__ == "__main__":
    sys.exit(main())
