#!/usr/bin/env python3
"""Check the N-401 full-Dev exact STEP CSVs (issue #837).

The N-401 family reuses the dyn-125 checks (``check_exact_step_dyn125_
csvs.py``) on the N-401 files, so every aggregate is re-derived from the
parts CSV and the committed inputs:

1. the parts are exactly the 1,381 manifest dev parts in manifest order,
   with the documented cause priority, face counts, wave-5 join and
   census populations; every Rule 3 row carries its applied tolerance;
2. taxonomy, summary, volume strata and the wave-5 delta equal the
   recomputation over the parts (the delta's current-run columns are named
   ``n401_*``);
3. ``n401-vs-dyn125.csv`` equals the recomputation from the N-401 parts and
   the committed dyn-125 parts;
4. ``n401-solo-rerun.csv`` lists exactly the sharded rows that timed out or
   lost their validator worker, each keyed to its Dev index, and its
   sharded cells equal the parts CSV;
5. the run config is a fresh instrumented run (dyn-125 rules), and its
   ``shard_segments`` tile the Dev indexes [0, 1381) once.

One shape is exempt from "Rule 3 row has no persisted applied tolerance":
a ``validation_failed`` row whose refusal starts ``worker:`` and that has
no Rule 3 operand.  The OCCT worker died after Rule 1, the runner wrote
``rule3_ok`` false by default, and no tolerance was ever applied.

``--summary`` prints the figures the evidence note quotes.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from collections import Counter
from pathlib import Path

TRIAGE = Path(__file__).resolve().parent


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TRIAGE / filename)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


base = _load("check_exact_step_dyn125_csvs_for_n401", "check_exact_step_dyn125_csvs.py")
builder = _load("build_exact_step_n401_csvs_for_check", "build_exact_step_n401_csvs.py")

DATA = base.DATA
PARTS = builder.OUT_PARTS
TAXONOMY = builder.OUT_TAXONOMY
SUMMARY = builder.OUT_SUMMARY
DELTA = builder.OUT_DELTA
VOLUME_STRATA = builder.OUT_VOLUME_STRATA
VS_DYN125 = builder.OUT_VS_DYN125
SOLO = builder.OUT_SOLO
RUN_CONFIG = DATA / "n401-run-config.csv"
DYN125_PARTS = builder.DYN125_PARTS
EXPECTED_PARTS = 1381
NO_TOLERANCE = "Rule 3 row has no persisted applied tolerance"
SEGMENT = re.compile(r"^(\d+)-(\d+)@([A-Za-z0-9_-]+)$")
DELTA_HEADER = tuple(builder.DELTA_RENAME.get(name, name) for name in base.DELTA_HEADER)


def worker_lost(row: dict[str, str]) -> bool:
    return (
        row["status"] == "validation_failed"
        and row["refusal"].startswith("worker:")
        and row["rule1_ok"] == "1"
        and row["rule3_ok"] == "0"
        and not row["rel_volume_err"]
        and not row["max_vertex_dist_mm"]
        and not row["volume_tol_rel"]
    )


def check_parts(parts: list[dict[str, str]], manifest_path: Path = base.MANIFEST) -> list[str]:
    _bh, baseline = base.read_rows(base.BASELINE)
    failures = base.check_parts(
        parts,
        base.census_populations(base.CENSUS_CEILING),
        base.manifest_dev_parts(manifest_path),
        {row["sha256"]: row for row in baseline},
        tolerance_required=True,
    )
    exempt = {f"{row['sha256']}: {NO_TOLERANCE}" for row in parts if worker_lost(row)}
    return [failure for failure in failures if failure not in exempt]


def delta_rows(parts: list[dict[str, str]]) -> list[dict[str, str]]:
    return [
        {builder.DELTA_RENAME.get(k, k): v for k, v in row.items()}
        for row in base.delta_from_parts(parts)
    ]


def solo_expected_ids(parts: list[dict[str, str]]) -> list[tuple[str, str]]:
    return [
        (str(index), row["sha256"])
        for index, row in enumerate(parts)
        if builder.is_solo_candidate(row)
    ]


def check_solo(parts: list[dict[str, str]], path: Path = SOLO) -> list[str]:
    if not path.exists():
        return [f"solo: missing {path.name}"]
    header, rows = base.read_rows(path)
    failures: list[str] = []
    if header != builder.SOLO_HEADER:
        failures.append("solo: header drift")
    if [(r["dev_index"], r["sha256"]) for r in rows] != solo_expected_ids(parts):
        failures.append("solo: rows are not exactly the sharded timeout/worker rows in Dev order")
        return failures
    for row in rows:
        part = parts[int(row["dev_index"])]
        if (row["sharded_status"], row["sharded_primary_cause"]) != (part["status"], part["primary_cause"]):
            failures.append(f"solo: {row['sha256']} sharded cells differ from the parts CSV")
        if row["solo_status"] not in base.STATUSES:
            failures.append(f"solo: {row['sha256']} unknown solo status")
        same = (row["solo_status"], row["solo_primary_cause"]) == (part["status"], part["primary_cause"])
        if row["reproduced"] != ("1" if same else "0"):
            failures.append(f"solo: {row['sha256']} reproduced flag is wrong")
    return failures


def check_segments(values: dict[str, str]) -> list[str]:
    raw = values.get("shard_segments", "")
    spans = []
    for item in filter(None, (s.strip() for s in raw.split(";"))):
        match = SEGMENT.match(item)
        if not match:
            return [f"run-config: bad shard segment {item!r}"]
        spans.append((int(match.group(1)), int(match.group(2))))
    spans.sort()
    if not spans or spans[0][0] != 0 or spans[-1][1] != EXPECTED_PARTS:
        return ["run-config: shard_segments must start at 0 and end at 1381"]
    if any(lo >= hi for lo, hi in spans) or any(a[1] != b[0] for a, b in zip(spans, spans[1:])):
        return ["run-config: shard_segments must tile [0, 1381) once, in half-open ranges"]
    return []


def check_all(manifest_path: Path = base.MANIFEST) -> list[str]:
    if not PARTS.exists():
        return [f"parts: missing {PARTS.name}"]
    header, parts = base.read_rows(PARTS)
    failures: list[str] = []
    if header != base.PARTS_HEADER:
        failures.append("parts: header drift")
    failures += check_parts(parts, manifest_path)
    failures += base._check_family("taxonomy", TAXONOMY, base.TAXONOMY_HEADER, base.taxonomy_from_parts(parts))
    failures += base._check_family("summary", SUMMARY, base.SUMMARY_HEADER, base.summary_from_parts(parts))
    failures += base._check_family("delta", DELTA, DELTA_HEADER, delta_rows(parts))
    failures += base._check_family(
        "volume-strata", VOLUME_STRATA, base.VOLUME_STRATA_HEADER, base.volume_strata_from_parts(parts)
    )
    _h, dyn125 = base.read_rows(DYN125_PARTS)
    failures += base._check_family(
        "vs-dyn125", VS_DYN125, builder.VS_DYN125_HEADER, builder.vs_dyn125_rows(parts, dyn125)
    )
    failures += check_solo(parts)
    failures += base.check_run_config(path=RUN_CONFIG, parts_path=PARTS, manifest_path=manifest_path)
    values = base.run_config_values(RUN_CONFIG)
    if base.run_mode(values) != "fresh_instrumented":
        failures.append("run-config: N-401 is a fresh instrumented run")
    failures += check_segments(values)
    _sh, solo = base.read_rows(SOLO) if SOLO.exists() else ((), [])
    if values.get("solo_rerun_rows") != str(len(solo)):
        failures.append("run-config: solo_rerun_rows != solo rows")
    return failures


def print_summary() -> int:
    _h, parts = base.read_rows(PARTS)
    by_name = {row["row"]: row for row in base.summary_from_parts(parts)}
    for name in (
        "all_dev_parts",
        "census_closed_shell_population",
        "pilot_planar_ceiling_slice",
        "band_planar_only",
        "band_planar_cyl",
        "band_unfit_with_bspline_bytes",
        "band_unfit_other",
        "band_no_closed_shell_decoded_ok",
    ):
        row = by_name[name]
        print(f"{name}: {row['exact_ok']}/{row['attempted']} ({row['pct']}%)")
    _h, dyn125 = base.read_rows(DYN125_PARTS)
    vs = builder.vs_dyn125_rows(parts, dyn125)
    old = sum(1 for row in dyn125 if row["status"] == "exact_ok")
    new = sum(1 for row in parts if row["status"] == "exact_ok")
    print(f"vs dyn-125: {old} -> {new} exact_ok (net {new - old:+d})")
    for name, count in sorted(Counter(row["movement"] for row in vs).items()):
        print(f"movement {name}: {count}")
    for row in base.taxonomy_from_parts(parts):
        print(f"taxonomy {row['status']} {row['primary_cause']}: {row['count']}")
    _h, solo = base.read_rows(SOLO)
    print(f"solo re-run: {sum(r['reproduced'] == '1' for r in solo)}/{len(solo)} reproduced")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    if args.summary:
        return print_summary()
    failures = check_all()
    for failure in failures:
        print(f"FAIL {failure}")
    if failures:
        return 1
    _h, parts = base.read_rows(PARTS)
    exact = sum(1 for row in parts if row["status"] == "exact_ok")
    print(f"n401 CSVs ok: {exact}/{len(parts)} exact_ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
