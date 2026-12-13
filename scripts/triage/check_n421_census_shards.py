#!/usr/bin/env python3
"""Check the N-421..N-424 unfitted-faces census shard CSVs (issues #847..#850).

1. Each shard's three CSVs pass the dyn-127 census's own ``--check``
   arithmetic (summary recomputes from the group and part rows);
2. shard K's part rows are exactly rows first..last of the list of N-401
   ``unfitted-faces`` parts that dyn-127 did not census, sha256 order;
3. ``n421-coverage.csv`` lists every N-401 ``unfitted-faces`` part once,
   and the dyn-127 census plus the four shards cover all of them.

``--summary`` prints per-shard part outcomes and class counts.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import sys
from argparse import Namespace
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
if str(TRIAGE) not in sys.path:
    sys.path.insert(0, str(TRIAGE))

import build_n421_census_shards as build  # noqa: E402
import diag_unfitted_faces_dyn127 as dyn127  # noqa: E402

DATA = build.DATA


def _rows(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(path.open(encoding="utf-8")))


def check() -> tuple[list[str], list[dict[str, str]]]:
    errors: list[str] = []
    listed = build.uncensused()
    summaries: list[dict[str, str]] = []
    for shard, first, last in build.SHARDS:
        group_csv, part_csv, summary_csv = (
            DATA / name for name in build.shard_names(shard)
        )
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            status = dyn127._check(
                Namespace(
                    out_group_csv=group_csv,
                    out_part_csv=part_csv,
                    out_summary_csv=summary_csv,
                )
            )
        if status:
            errors.append(f"shard {shard}: {stderr.getvalue().strip()}")
        parts = _rows(part_csv)
        expected = [r["sha256"] for r in listed[first - 1 : last]]
        if [r["part_id"] for r in parts] != expected:
            errors.append(
                f"shard {shard}: parts are not rows {first}-{last} of the list"
            )
        groups = _rows(group_csv)
        analysis = Counter(r["analysis"] for r in parts)
        classes = Counter(r["cls"] for r in groups)
        summary = {
            "shard": str(shard),
            "rows": f"{first}-{last}",
            "parts": str(len(parts)),
            "ok": str(analysis.get("ok", 0)),
            "timeout": str(analysis.get("timeout", 0)),
            "error": str(analysis.get("error", 0)),
            "parts_with_unfitted": str(
                sum(int(r["n_unfitted_groups"] or 0) > 0 for r in parts)
            ),
            "groups": str(len(groups)),
            "groups_in_solids": str(sum(r["in_solid"] == "1" for r in groups)),
        }
        for name in dyn127.CLASSES:
            summary[name] = str(classes.get(name, 0))
        summaries.append(summary)

    coverage = _rows(DATA / "n421-coverage.csv")
    unfitted = [
        r["sha256"] for r in _rows(build.N401) if r["primary_cause"] == "unfitted-faces"
    ]
    if [r["sha256"] for r in coverage] != unfitted:
        errors.append("coverage is not the N-401 unfitted-faces parts in N-401 order")
    if coverage != build.coverage():
        errors.append("coverage does not rebuild from the N-401 and dyn-127 CSVs")
    return errors, summaries


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    errors, summaries = check()
    for error in errors:
        print(f"FAIL {error}", file=sys.stderr)
    if args.summary:
        for row in summaries:
            print(" ".join(f"{key}={value}" for key, value in row.items()))
        census = Counter(r["census"] for r in _rows(DATA / "n421-coverage.csv"))
        print(" ".join(f"{key}={value}" for key, value in sorted(census.items())))
    if not errors:
        print("n421 census shard csvs OK")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
