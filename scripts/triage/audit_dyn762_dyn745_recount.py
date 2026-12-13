#!/usr/bin/env python3
"""dyn-762: independent recount of dyn-745's 26 checks against dyn-125.

All recomputed values come solely from the committed dyn-125
development CSVs (``dyn-125-dev-parts.csv`` and
``dyn-125-dev-summary.csv``) and are calculated before the audit
target is read. The CSV passed via ``--dyn745-csv`` (defaulting to
``dyn-745-dyn737-recount-checks.csv``, already merged on the base
branch) supplies only check ids, categories, descriptions, and the
published ``expected``/``observed`` strings to audit against; no
aggregate from dyn-745 or earlier recounts feeds any derivation.
No corpus, STEP, runtime JSONL, or held-out v2 data is read.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "docs" / "evidence" / "data"
PARTS_CSV = DATA_DIR / "dyn-125-dev-parts.csv"
SUMMARY_CSV = DATA_DIR / "dyn-125-dev-summary.csv"
TARGET_CSV = DATA_DIR / "dyn-745-dyn737-recount-checks.csv"
OUT_CSV = DATA_DIR / "dyn-762-dyn745-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CURVED_FIELDS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
HEADLINE_ROWS = (
    "all_dev_parts",
    "census_closed_shell_population",
    "pilot_planar_ceiling_slice",
)
FLAGGED_BY_BAND = (
    ("C018", "planar_only"),
    ("C019", "planar_cyl"),
    ("C020", "unfit_with_bspline_bytes"),
    ("C021", "unfit_other"),
    ("C022", "no_closed_shell"),
)


def load(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def parse_tolerance(raw: str) -> float | None:
    try:
        value = float((raw or "").strip())
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def is_curved(row: dict[str, str]) -> bool:
    for field in CURVED_FIELDS:
        text = (row[field] or "").strip()
        if text and int(text) > 0:
            return True
    return False


def recompute(
    parts: list[dict[str, str]], summary: list[dict[str, str]]
) -> dict[str, str]:
    summary_by_row = {entry["row"]: entry for entry in summary}
    headline = summary_by_row["all_dev_parts"]

    exact = [row for row in parts if row["status"] == "exact_ok"]
    registered: list[tuple[dict[str, str], float]] = []
    for row in exact:
        tol = parse_tolerance(row["volume_tol_rel"])
        if tol is not None:
            registered.append((row, tol))
    unregistered = len(exact) - len(registered)

    tolerances = [tol for _, tol in registered]
    top = max(tolerances)
    planar = [(row, tol) for row, tol in registered if not is_curved(row)]
    curved = [(row, tol) for row, tol in registered if is_curved(row)]
    flagged = [(row, tol) for row, tol in registered if tol > 0.1]

    bands = sorted({row["census_band"] for row in parts})
    exact_per_band = Counter(row["census_band"] for row in exact)
    flagged_per_band = Counter(row["census_band"] for row, _ in flagged)
    band_rows = (set(HEADLINE_ROWS) | {f"band_{band}" for band in bands}) & set(
        summary_by_row
    )

    values = {
        "C001": str(len(parts)),
        "C002": str(len({row["sha256"] for row in parts})),
        "C003": str(len(exact)),
        "C004": headline["denominator"],
        "C005": headline["exact_ok"],
        "C006": str(unregistered),
        "C007": str(len(registered)),
        "C008": str(len(flagged)),
        "C009": f"{top:.6f}",
        "C010": str(sum(1 for tol in tolerances if tol > 1.0)),
        "C011": str(len(planar)),
        "C012": str(sorted({tol for _, tol in planar})),
        "C013": str(len(curved)),
        "C014": str(min(tol for _, tol in curved)),
        "C015": str(sum(1 for _, tol in curved if tol < 1e-4)),
        "C016": str(
            sum(1 for row, tol in registered if float(row["rel_volume_err"]) <= tol)
        ),
        "C017": str(
            sum(1 for row, _ in registered if float(row["max_vertex_dist_mm"]) <= 1e-3)
        ),
        "C023": str(len(band_rows)),
        "C024": str(sum(exact_per_band[band] for band in bands)),
        "C025": str(sum(flagged_per_band[band] for band in bands)),
        "C026": repr(top),
    }
    for check_id, band in FLAGGED_BY_BAND:
        values[check_id] = str(flagged_per_band[band])
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS_CSV)
    parser.add_argument("--summary", type=Path, default=SUMMARY_CSV)
    parser.add_argument("--dyn745-csv", type=Path, default=TARGET_CSV)
    parser.add_argument("--out", type=Path, default=OUT_CSV)
    args = parser.parse_args()

    computed = recompute(load(args.parts), load(args.summary))
    target = load(args.dyn745_csv)
    target_ids = [row["check_id"] for row in target]
    if len(target_ids) != len(computed) or set(target_ids) != set(computed):
        raise ValueError(
            f"dyn-745 check ids {target_ids} do not match recomputed {sorted(computed)}"
        )

    out_rows: list[dict[str, str]] = []
    mismatched: list[str] = []
    for row in target:
        observed = computed[row["check_id"]]
        agrees = observed == row["expected"] == row["observed"]
        if not agrees:
            mismatched.append(row["check_id"])
        out_rows.append(
            {
                "check_id": row["check_id"],
                "category": row["category"],
                "description": row["description"],
                "expected": row["expected"],
                "observed": observed,
                "result": "MATCH" if agrees else "MISMATCH",
            }
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(out_rows)

    matches = len(out_rows) - len(mismatched)
    print(
        f"dyn-745 recount (dyn-762): {len(out_rows)} checks, {matches} MATCH, {len(mismatched)} mismatches"
    )
    print(f"output: {args.out}")
    for check_id in mismatched:
        entry = next(item for item in out_rows if item["check_id"] == check_id)
        print(
            f"MISMATCH {check_id}: expected={entry['expected']} observed={entry['observed']}"
        )
    return 1 if mismatched else 0


if __name__ == "__main__":
    sys.exit(main())
