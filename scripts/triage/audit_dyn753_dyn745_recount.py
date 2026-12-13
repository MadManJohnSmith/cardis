#!/usr/bin/env python3
"""dyn-753: independent recount of dyn-745's 26 checks against dyn-125.

Every observed value is recomputed only from the committed dyn-125
development CSVs (``dyn-125-dev-parts.csv`` and
``dyn-125-dev-summary.csv``). The CSV passed via ``--dyn745-csv`` is
the audit target only: it supplies check ids, categories,
descriptions, and the published expected/observed strings. No
aggregate from dyn-745 (or dyn-737 and earlier recounts) feeds any
derivation. While dyn-745 is unmerged, materialize its CSV with
``git show`` from ``origin/fleet/dyn-745-dyn737-recount:``
``docs/evidence/data/dyn-745-dyn737-recount-checks.csv``.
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
OUT_CSV = DATA_DIR / "dyn-753-dyn745-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CURVED_FIELDS = ("n_cylinders", "n_cones", "n_spheres", "n_tori", "n_other_surfaces")
HEADLINE_ROWS = (
    "all_dev_parts",
    "census_closed_shell_population",
    "pilot_planar_ceiling_slice",
)
FLAGGED_CHECKS = {
    "planar_only": "C018",
    "planar_cyl": "C019",
    "unfit_with_bspline_bytes": "C020",
    "unfit_other": "C021",
    "no_closed_shell": "C022",
}


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def parse_tolerance(raw: str) -> float | None:
    try:
        value = float((raw or "").strip())
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def count_at(row: dict[str, str], field: str) -> int:
    text = (row[field] or "").strip()
    return int(text) if text else 0


def has_curved_surface(row: dict[str, str]) -> bool:
    return any(count_at(row, field) > 0 for field in CURVED_FIELDS)


def recompute(
    parts: list[dict[str, str]], summary: list[dict[str, str]]
) -> dict[str, str]:
    by_label = {entry["row"]: entry for entry in summary}
    headline = by_label["all_dev_parts"]

    exact_rows = [row for row in parts if row["status"] == "exact_ok"]
    registered: list[tuple[dict[str, str], float]] = []
    unregistered = 0
    for row in exact_rows:
        tol = parse_tolerance(row["volume_tol_rel"])
        if tol is None:
            unregistered += 1
        else:
            registered.append((row, tol))

    tols = [tol for _, tol in registered]
    top_tol = max(tols)
    flat = [(r, t) for r, t in registered if not has_curved_surface(r)]
    curved = [(r, t) for r, t in registered if has_curved_surface(r)]
    over_flag = [(r, t) for r, t in registered if t > 0.1]

    distinct_bands = sorted({row["census_band"] for row in parts})
    exact_by_band = Counter(row["census_band"] for row in exact_rows)
    over_by_band = Counter(row["census_band"] for row, _ in over_flag)
    counted_rows = (set(HEADLINE_ROWS) | {f"band_{b}" for b in distinct_bands}) & set(
        by_label
    )

    values = {
        "C001": str(len(parts)),
        "C002": str(len({row["sha256"] for row in parts})),
        "C003": str(len(exact_rows)),
        "C004": headline["denominator"],
        "C005": headline["exact_ok"],
        "C006": str(unregistered),
        "C007": str(len(registered)),
        "C008": str(len(over_flag)),
        "C009": f"{top_tol:.6f}",
        "C010": str(sum(1 for tol in tols if tol > 1.0)),
        "C011": str(len(flat)),
        "C012": str(sorted({tol for _, tol in flat})),
        "C013": str(len(curved)),
        "C014": str(min(tol for _, tol in curved)),
        "C015": str(sum(1 for _, tol in curved if tol < 1e-4)),
        "C016": str(
            sum(1 for row, tol in registered if float(row["rel_volume_err"]) <= tol)
        ),
        "C017": str(
            sum(1 for row, _ in registered if float(row["max_vertex_dist_mm"]) <= 1e-3)
        ),
        "C023": str(len(counted_rows)),
        "C024": str(sum(exact_by_band[band] for band in distinct_bands)),
        "C025": str(sum(over_by_band[band] for band in distinct_bands)),
        "C026": repr(top_tol),
    }
    for band, check_id in FLAGGED_CHECKS.items():
        values[check_id] = str(over_by_band[band])
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", type=Path, default=PARTS_CSV)
    parser.add_argument("--summary", type=Path, default=SUMMARY_CSV)
    parser.add_argument("--dyn745-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=OUT_CSV)
    args = parser.parse_args()

    computed = recompute(read_rows(args.parts), read_rows(args.summary))
    target = read_rows(args.dyn745_csv)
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

    print(
        f"dyn-745 recount (dyn-753): {len(out_rows)} checks, "
        f"{len(out_rows) - len(mismatched)} MATCH, {len(mismatched)} mismatches"
    )
    print(f"output: {args.out}")
    for check_id in mismatched:
        entry = next(item for item in out_rows if item["check_id"] == check_id)
        print(
            f"MISMATCH {check_id}: expected={entry['expected']} "
            f"observed={entry['observed']}"
        )
    return 1 if mismatched else 0


if __name__ == "__main__":
    sys.exit(main())
