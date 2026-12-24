#!/usr/bin/env python3
"""Build the dyn-936 full-Dev exact STEP CSVs (#1286) from the runner JSONL.

Same tables as N-401, built by the N-401 builder with dyn-936 paths. The
per-part movement table compares with dyn-930, the previous official run.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

TRIAGE = Path(__file__).resolve().parent


def load_n401(name: str = "build_exact_step_n401_csvs_for_dyn936"):
    spec = importlib.util.spec_from_file_location(name, TRIAGE / "build_exact_step_n401_csvs.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)

    data = module.DATA
    module.OUT_PARTS = data / "dyn936-dev-parts.csv"
    module.OUT_TAXONOMY = data / "dyn936-dev-taxonomy.csv"
    module.OUT_SUMMARY = data / "dyn936-dev-summary.csv"
    module.OUT_DELTA = data / "dyn936-vs-wave5.csv"
    module.OUT_VOLUME_STRATA = data / "dyn936-volume-strata.csv"
    module.OUT_VS_DYN125 = data / "dyn936-vs-dyn930.csv"
    module.OUT_SOLO = data / "dyn936-solo-rerun.csv"
    module.DYN125_PARTS = data / "dyn930-dev-parts.csv"
    module.DELTA_RENAME = {"dyn125_status": "dyn936_status", "dyn125_primary_cause": "dyn936_primary_cause"}
    module.VS_DYN125_HEADER = (
        "sha256",
        "census_band",
        "pilot_slice",
        "dyn930_status",
        "dyn930_primary_cause",
        "dyn936_status",
        "dyn936_primary_cause",
        "movement",
        "cause_changed",
        "local_path",
    )

    def vs_previous(new, previous):
        old = {row["sha256"]: row for row in previous}
        out = []
        for row in new:
            prior = old[row["sha256"]]
            out.append(
                {
                    "sha256": row["sha256"],
                    "census_band": row["census_band"],
                    "pilot_slice": row["pilot_slice"],
                    "dyn930_status": prior["status"],
                    "dyn930_primary_cause": prior["primary_cause"],
                    "dyn936_status": row["status"],
                    "dyn936_primary_cause": row["primary_cause"],
                    "movement": module.movement(prior["status"], row["status"]),
                    "cause_changed": "1" if prior["primary_cause"] != row["primary_cause"] else "0",
                    "local_path": row["local_path"],
                }
            )
        return out

    module.vs_dyn125_rows = vs_previous
    return module


if __name__ == "__main__":
    raise SystemExit(load_n401().main())
