#!/usr/bin/env python3
"""Build the N-421..N-424 unfitted-faces census shard CSVs (issues #847..#850).

The population is the N-401 Dev parts whose primary cause is
``unfitted-faces`` and that the dyn-127 census did not measure: 162
parts, sorted by sha256.  Shard K holds the rows the issues name
(1-41, 42-82, 83-122, 123-162).

Each shard was measured with the dyn-127 census itself
(``diag_unfitted_faces_dyn127.py --parts-csv <the 162 rows> --sample 162
--offset O --limit L``), so its CSVs have the dyn-127 columns and are
built by that module's own row builders.

Inputs: ``--jsonl-dir`` holding ``shard-K.jsonl`` for K = 1..4.

Outputs, in ``--out-dir``:

* ``n421-unfitted-face-census-shard-K.csv``, ``n421-unfitted-parts-shard-K.csv``
  and ``n421-unfitted-census-summary-shard-K.csv`` (dyn-127 shape);
* ``n421-coverage.csv``: every N-401 ``unfitted-faces`` part with the
  census that measured it (``dyn-127`` or ``n421-shard-K``).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
if str(TRIAGE) not in sys.path:
    sys.path.insert(0, str(TRIAGE))

import diag_unfitted_faces_dyn127 as dyn127  # noqa: E402

DATA = ROOT / "docs" / "evidence" / "data"
N401 = DATA / "n401-dev-parts.csv"
DYN127_PARTS = DATA / "dyn-127-unfitted-parts.csv"
SHARDS = ((1, 1, 41), (2, 42, 82), (3, 83, 122), (4, 123, 162))
COVERAGE_FIELDS = ("sha256", "local_path", "census")


def uncensused() -> list[dict[str, str]]:
    """The N-401 unfitted-faces parts dyn-127 did not measure, by sha256."""

    censused = {
        r["part_id"] for r in csv.DictReader(DYN127_PARTS.open(encoding="utf-8"))
    }
    rows = [
        r
        for r in csv.DictReader(N401.open(encoding="utf-8"))
        if r["primary_cause"] == "unfitted-faces" and r["sha256"] not in censused
    ]
    return sorted(rows, key=lambda r: r["sha256"])


def shard_names(shard: int) -> tuple[str, str, str]:
    return (
        f"n421-unfitted-face-census-shard-{shard}.csv",
        f"n421-unfitted-parts-shard-{shard}.csv",
        f"n421-unfitted-census-summary-shard-{shard}.csv",
    )


def coverage() -> list[dict[str, str]]:
    censused = {
        r["part_id"] for r in csv.DictReader(DYN127_PARTS.open(encoding="utf-8"))
    }
    shard_of: dict[str, int] = {}
    rows = uncensused()
    for shard, first, last in SHARDS:
        for row in rows[first - 1 : last]:
            shard_of[row["sha256"]] = shard
    out = []
    for row in csv.DictReader(N401.open(encoding="utf-8")):
        if row["primary_cause"] != "unfitted-faces":
            continue
        sha = row["sha256"]
        census = "dyn-127" if sha in censused else f"n421-shard-{shard_of[sha]}"
        out.append({"sha256": sha, "local_path": row["local_path"], "census": census})
    return out


def build_shard(jsonl: Path, shard: int, out_dir: Path) -> None:
    _, first, last = SHARDS[shard - 1]
    expected = [r["sha256"] for r in uncensused()[first - 1 : last]]
    parts = sorted(dyn127._load_parts(jsonl), key=lambda p: p["part_id"])
    if [p["part_id"] for p in parts] != expected:
        raise SystemExit(f"{jsonl}: parts are not rows {first}-{last} of the list")
    group_rows: list[dict[str, str]] = []
    for part in parts:
        group_rows.extend(dyn127._group_rows(part))
    part_rows = [dyn127._part_row(part) for part in parts]
    summary_rows = dyn127._summary_rows(parts, group_rows)
    for row in summary_rows:
        if row["metric"] == "cohort_parts":
            row["note"] = (
                f"N-421 shard {shard}: rows {first}-{last} of the N-401 "
                "unfitted-faces parts dyn-127 did not census, sha256 order"
            )
    group_csv, part_csv, summary_csv = shard_names(shard)
    dyn127._write_csv(out_dir / group_csv, dyn127.GROUP_COLUMNS, group_rows)
    dyn127._write_csv(out_dir / part_csv, dyn127.PART_COLUMNS, part_rows)
    dyn127._write_csv(out_dir / summary_csv, dyn127.SUMMARY_COLUMNS, summary_rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jsonl-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for shard, _, _ in SHARDS:
        build_shard(args.jsonl_dir / f"shard-{shard}.jsonl", shard, args.out_dir)
    with (args.out_dir / "n421-coverage.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=COVERAGE_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(coverage())
    print(json.dumps({"shards": len(SHARDS), "out_dir": str(args.out_dir)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
