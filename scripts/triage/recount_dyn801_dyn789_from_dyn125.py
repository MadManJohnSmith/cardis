#!/usr/bin/env python3
"""dyn-801: independent recount of dyn-789's 26 checks from dyn-125.

The observed value of every check is recomputed here from the committed
dyn-125 development CSVs (``dyn-125-dev-parts.csv`` and
``dyn-125-dev-summary.csv``). The dyn-789 checks CSV passed with
``--dyn789-csv`` is the audit target only: it supplies check ids,
categories, descriptions and the published ``expected`` strings. No
dyn-789 aggregate (nor any aggregate from dyn-753, dyn-745 or the
earlier links of the chain) is imported or reused during the recount.
While dyn-789 is unmerged, materialize its CSV with ``git show
origin/fleet/dyn-789-dyn753-recount:``
``docs/evidence/data/dyn-789-dyn753-recount-checks.csv``.

Only CSV arithmetic is done: no corpus, STEP, runtime JSONL or
held-out v2 data is read.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DATA = REPO_ROOT / "docs" / "evidence" / "data"
PARTS_DEFAULT = EVIDENCE_DATA / "dyn-125-dev-parts.csv"
SUMMARY_DEFAULT = EVIDENCE_DATA / "dyn-125-dev-summary.csv"
OUT_DEFAULT = EVIDENCE_DATA / "dyn-801-dyn789-recount-checks.csv"

CSV_FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
SURFACE_FIELDS = (
    "n_cylinders",
    "n_cones",
    "n_spheres",
    "n_tori",
    "n_other_surfaces",
)
HEADLINE_ROWS = (
    "all_dev_parts",
    "census_closed_shell_population",
    "pilot_planar_ceiling_slice",
)
BAND_CHECK_IDS = {
    "planar_only": "C018",
    "planar_cyl": "C019",
    "unfit_with_bspline_bytes": "C020",
    "unfit_other": "C021",
    "no_closed_shell": "C022",
}
PLANE_TOLERANCE = 1e-6
CHORD_FLOOR = 1e-4
CAVEAT_THRESHOLD = 0.1
WIDE_THRESHOLD = 1.0
VERTEX_LIMIT_MM = 1e-3


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def positive_float(row: dict[str, str], field: str) -> float | None:
    """Parse a finite positive float, or return None when unusable."""
    raw = (row.get(field) or "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return value


def curved_surfaces(row: dict[str, str]) -> int:
    return sum(int((row.get(field) or "0").strip() or 0) for field in SURFACE_FIELDS)


def tally(parts: list[dict[str, str]], summary: list[dict[str, str]]) -> dict[str, str]:
    """Recompute every check from dyn-125 rows alone."""
    exact_rows = [row for row in parts if row.get("status") == "exact_ok"]

    registered: list[tuple[dict[str, str], float]] = []
    unparseable = 0
    for row in exact_rows:
        tolerance = positive_float(row, "volume_tol_rel")
        if tolerance is None:
            unparseable += 1
        else:
            registered.append((row, tolerance))

    tolerances = [tolerance for _, tolerance in registered]
    highest = max(tolerances)
    planar = [(row, tol) for row, tol in registered if curved_surfaces(row) == 0]
    curved = [(row, tol) for row, tol in registered if curved_surfaces(row) > 0]
    caveated = [(row, tol) for row, tol in registered if tol > CAVEAT_THRESHOLD]

    exact_by_band = Counter(row["census_band"] for row in exact_rows)
    caveated_by_band = Counter(row["census_band"] for row, _ in caveated)
    bands = {row["census_band"] for row in parts}
    summary_index = {row["row"]: row for row in summary}
    all_dev = summary_index["all_dev_parts"]

    values: dict[str, object] = {
        "C001": len(parts),
        "C002": len({row["sha256"] for row in parts}),
        "C003": len(exact_rows),
        "C004": int(all_dev["denominator"]),
        "C005": int(all_dev["exact_ok"]),
        "C006": unparseable,
        "C007": len(registered),
        "C008": len(caveated),
        "C009": f"{highest:.6f}",
        "C010": sum(1 for tol in tolerances if tol > WIDE_THRESHOLD),
        "C011": len(planar),
        "C012": sorted({tol for _, tol in planar}),
        "C013": len(curved),
        "C014": min(tol for _, tol in curved),
        "C015": sum(1 for _, tol in curved if tol < CHORD_FLOOR),
        "C016": sum(
            1 for row, tol in registered if float(row["rel_volume_err"]) <= tol
        ),
        "C017": sum(
            1
            for row, _ in registered
            if float(row["max_vertex_dist_mm"]) <= VERTEX_LIMIT_MM
        ),
        "C023": sum(1 for band in bands if f"band_{band}" in summary_index)
        + sum(1 for label in HEADLINE_ROWS if label in summary_index),
        "C024": sum(exact_by_band[band] for band in bands),
        "C025": sum(caveated_by_band[band] for band in bands),
        "C026": highest,
    }
    for band, check_id in BAND_CHECK_IDS.items():
        values[check_id] = caveated_by_band[band]

    return {
        key: value if isinstance(value, str) else repr(value)
        for key, value in values.items()
    }


def audit(
    target_rows: list[dict[str, str]], observed: dict[str, str]
) -> tuple[list[dict[str, str]], list[str]]:
    target_ids = [row["check_id"] for row in target_rows]
    if sorted(target_ids) != sorted(observed):
        raise ValueError(
            f"dyn-789 check ids {target_ids} do not cover recount {sorted(observed)}"
        )

    written: list[dict[str, str]] = []
    discrepancies: list[str] = []
    for target in target_rows:
        check_id = target["check_id"]
        value = observed[check_id]
        if value == target["expected"] == target["observed"]:
            result = "MATCH"
        else:
            result = "MISMATCH"
            discrepancies.append(check_id)
        written.append(
            {
                "check_id": check_id,
                "category": target["category"],
                "description": target["description"],
                "expected": target["expected"],
                "observed": value,
                "result": result,
            }
        )
    return written, discrepancies


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS_DEFAULT)
    parser.add_argument("--summary", type=Path, default=SUMMARY_DEFAULT)
    parser.add_argument("--dyn789-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=OUT_DEFAULT)
    args = parser.parse_args()

    observed = tally(read_rows(args.parts), read_rows(args.summary))
    written, discrepancies = audit(read_rows(args.dyn789_csv), observed)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(written)

    print(
        f"dyn-789 recount (dyn-801): {len(written)} checks, "
        f"{len(written) - len(discrepancies)} MATCH, {len(discrepancies)} mismatches"
    )
    print(f"output: {args.out}")
    for check_id in discrepancies:
        entry = next(row for row in written if row["check_id"] == check_id)
        print(
            f"MISMATCH {check_id}: expected={entry['expected']} "
            f"observed={entry['observed']}"
        )
    return 1 if discrepancies else 0


if __name__ == "__main__":
    sys.exit(main())
