#!/usr/bin/env python3
"""Check the dyn-939 full-Dev exact STEP CSVs (#1309).

The checks are the N-401 ones (`check_exact_step_n401_csvs.py`) on the
dyn-939 files; the movement table compares with dyn-938. ``--summary`` prints
the figures the evidence note quotes.
"""

from __future__ import annotations

import argparse
import importlib.util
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


n401 = _load("check_exact_step_n401_csvs_for_dyn939", "check_exact_step_n401_csvs.py")
builder = _load("build_exact_step_dyn939_csvs_for_check", "build_exact_step_dyn939_csvs.py").load_n401()
base = n401.base

n401.builder = builder
n401.PARTS = builder.OUT_PARTS
n401.TAXONOMY = builder.OUT_TAXONOMY
n401.SUMMARY = builder.OUT_SUMMARY
n401.DELTA = builder.OUT_DELTA
n401.VOLUME_STRATA = builder.OUT_VOLUME_STRATA
n401.VS_DYN125 = builder.OUT_VS_DYN125
n401.SOLO = builder.OUT_SOLO
n401.RUN_CONFIG = base.DATA / "dyn939-run-config.csv"
n401.DYN125_PARTS = builder.DYN125_PARTS
n401.DELTA_HEADER = tuple(builder.DELTA_RENAME.get(name, name) for name in base.DELTA_HEADER)
n401.check_solo.__defaults__ = (builder.OUT_SOLO,)


def print_summary() -> int:
    _h, parts = base.read_rows(n401.PARTS)
    for row in base.summary_from_parts(parts):
        print(f"{row['row']}: {row['exact_ok']}/{row['attempted']} ({row['pct']}%)")
    _h, previous = base.read_rows(n401.DYN125_PARTS)
    vs = builder.vs_dyn125_rows(parts, previous)
    old = sum(1 for row in previous if row["status"] == "exact_ok")
    new = sum(1 for row in parts if row["status"] == "exact_ok")
    print(f"vs dyn-938: {old} -> {new} exact_ok (net {new - old:+d})")
    for name, count in sorted(Counter(row["movement"] for row in vs).items()):
        print(f"movement {name}: {count}")
    for row in base.taxonomy_from_parts(parts):
        print(f"taxonomy {row['status']} {row['primary_cause']}: {row['count']}")
    _h, solo = base.read_rows(n401.SOLO)
    print(f"solo re-run: {sum(r['reproduced'] == '1' for r in solo)}/{len(solo)} reproduced")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true")
    if parser.parse_args(argv).summary:
        return print_summary()
    failures = n401.check_all()
    for failure in failures:
        print(f"FAIL {failure}")
    if failures:
        return 1
    _h, parts = base.read_rows(n401.PARTS)
    exact = sum(1 for row in parts if row["status"] == "exact_ok")
    print(f"dyn-939 CSVs ok: {exact}/{len(parts)} exact_ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
