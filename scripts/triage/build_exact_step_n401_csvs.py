#!/usr/bin/env python3
"""Build the N-401 full-Dev exact STEP CSVs (issue #837) from the runner JSONL.

N-401 re-ran the dyn-125 measurement (same runner, emitter, validator,
batch size 25, part timeout 300 s, 8 GiB address-space cap) over all 1,381
``split == "dev" and kind == "part"`` manifest rows at a newer source.  The
per-part columns, taxonomy, summary and volume strata are exactly the
dyn-125 family, built by ``build_exact_step_dyn125_csvs.py`` with N-401
output paths, so the two runs compare cell by cell.

Outputs (committed, ``docs/evidence/data/``):

* ``n401-dev-parts.csv``, ``n401-dev-taxonomy.csv``,
  ``n401-dev-summary.csv``, ``n401-volume-strata.csv`` -- the dyn-125
  headers, unchanged;
* ``n401-vs-wave5.csv`` -- the dyn-125 delta table with its two current-run
  columns named ``n401_status`` / ``n401_primary_cause`` (dyn-125 calls them
  ``dyn125_*``);
* ``n401-vs-dyn125.csv`` -- one row per part: the committed dyn-125 status
  and cause next to the N-401 ones, with the movement label.  Observational:
  many commits separate the two runs, so a movement is not attributed to
  any one of them;
* ``n401-solo-rerun.csv`` -- every part the sharded run recorded as an
  ``error`` (timeout) or a lost validator worker, re-run alone in its own
  process with the same flags (``--rerun-dir`` holds one ``<dev index>/``
  run dir per part).  The headline keeps the sharded rows; this table only
  shows whether each outcome reproduces without neighbours.

Arithmetic and provenance checks live in ``check_exact_step_n401_csvs.py``.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
TRIAGE = Path(__file__).resolve().parent

OUT_PARTS = DATA / "n401-dev-parts.csv"
OUT_TAXONOMY = DATA / "n401-dev-taxonomy.csv"
OUT_SUMMARY = DATA / "n401-dev-summary.csv"
OUT_DELTA = DATA / "n401-vs-wave5.csv"
OUT_VOLUME_STRATA = DATA / "n401-volume-strata.csv"
OUT_VS_DYN125 = DATA / "n401-vs-dyn125.csv"
OUT_SOLO = DATA / "n401-solo-rerun.csv"
DYN125_PARTS = DATA / "dyn-125-dev-parts.csv"

DELTA_RENAME = {"dyn125_status": "n401_status", "dyn125_primary_cause": "n401_primary_cause"}
VS_DYN125_HEADER = (
    "sha256",
    "census_band",
    "pilot_slice",
    "dyn125_status",
    "dyn125_primary_cause",
    "n401_status",
    "n401_primary_cause",
    "movement",
    "cause_changed",
    "local_path",
)
SOLO_HEADER = (
    "dev_index",
    "sha256",
    "sharded_status",
    "sharded_primary_cause",
    "solo_status",
    "solo_primary_cause",
    "solo_emit_ms",
    "solo_validate_ms",
    "reproduced",
)


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TRIAGE / filename)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def read_csv_rows(path: Path) -> tuple[tuple[str, ...], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return tuple(reader.fieldnames or ()), list(reader)


def write_csv(path: Path, header: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def movement(before: str, after: str) -> str:
    if before == "exact_ok":
        return "retained_exact" if after == "exact_ok" else "lost"
    return "gained" if after == "exact_ok" else "still_failing"


def vs_dyn125_rows(n401: list[dict[str, str]], dyn125: list[dict[str, str]]) -> list[dict[str, str]]:
    old = {row["sha256"]: row for row in dyn125}
    out = []
    for row in n401:
        prior = old[row["sha256"]]
        out.append(
            {
                "sha256": row["sha256"],
                "census_band": row["census_band"],
                "pilot_slice": row["pilot_slice"],
                "dyn125_status": prior["status"],
                "dyn125_primary_cause": prior["primary_cause"],
                "n401_status": row["status"],
                "n401_primary_cause": row["primary_cause"],
                "movement": movement(prior["status"], row["status"]),
                "cause_changed": "1" if prior["primary_cause"] != row["primary_cause"] else "0",
                "local_path": row["local_path"],
            }
        )
    return out


def is_solo_candidate(row: dict[str, str]) -> bool:
    """A sharded row the solo re-run covers: a timeout/error or a lost worker."""
    return row["status"] == "error" or row["refusal"].startswith("worker:")


def solo_rows(parts: list[dict[str, str]], rerun_dir: Path, primary_cause) -> list[dict[str, str]]:
    out = []
    for index, row in enumerate(parts):
        if not is_solo_candidate(row):
            continue
        path = rerun_dir / str(index) / "dev-parts.jsonl"
        lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if len(lines) != 1:
            raise SystemExit(f"{path}: expected one row, found {len(lines)}")
        run: dict[str, Any] = json.loads(lines[0])
        if run.get("part_id") != row["sha256"]:
            raise SystemExit(f"{path}: part_id differs from Dev index {index}")
        cause = primary_cause(run)
        out.append(
            {
                "dev_index": str(index),
                "sha256": row["sha256"],
                "sharded_status": row["status"],
                "sharded_primary_cause": row["primary_cause"],
                "solo_status": run["status"],
                "solo_primary_cause": cause,
                "solo_emit_ms": "" if run.get("emit_ms") is None else f"{float(run['emit_ms']):.3f}",
                "solo_validate_ms": "" if run.get("validate_ms") is None else f"{float(run['validate_ms']):.3f}",
                "reproduced": "1" if (run["status"], cause) == (row["status"], row["primary_cause"]) else "0",
            }
        )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", required=True, type=Path)
    parser.add_argument("--rerun-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    base = _load("build_exact_step_dyn125_csvs_for_n401", "build_exact_step_dyn125_csvs.py")
    counts = base.build(
        args.jsonl,
        base.DEFAULT_MANIFEST,
        base.DEFAULT_BASELINE,
        OUT_PARTS,
        OUT_TAXONOMY,
        OUT_SUMMARY,
        OUT_DELTA,
        OUT_VOLUME_STRATA,
    )
    header, delta = read_csv_rows(OUT_DELTA)
    renamed = tuple(DELTA_RENAME.get(name, name) for name in header)
    write_csv(OUT_DELTA, renamed, [{DELTA_RENAME.get(k, k): v for k, v in row.items()} for row in delta])
    _h, parts = read_csv_rows(OUT_PARTS)
    _h, dyn125 = read_csv_rows(DYN125_PARTS)
    vs = vs_dyn125_rows(parts, dyn125)
    write_csv(OUT_VS_DYN125, VS_DYN125_HEADER, vs)
    solo = solo_rows(parts, args.rerun_dir, base.primary_cause)
    write_csv(OUT_SOLO, SOLO_HEADER, solo)
    counts.update(vs_dyn125_rows=len(vs), solo_rows=len(solo))
    print("n401 CSVs: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
