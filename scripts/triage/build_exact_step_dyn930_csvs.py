#!/usr/bin/env python3
"""Build the dyn-930 full-Dev exact STEP CSVs (#1267) from the runner JSONL.

Same tables as N-401, built by the N-401 builder with dyn-930 paths. The
per-part movement table compares with dyn-890, the previous official run.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

TRIAGE = Path(__file__).resolve().parent


def load_n401(name: str = "build_exact_step_n401_csvs_for_dyn930"):
    spec = importlib.util.spec_from_file_location(name, TRIAGE / "build_exact_step_n401_csvs.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)

    data = module.DATA
    module.OUT_PARTS = data / "dyn930-dev-parts.csv"
    module.OUT_TAXONOMY = data / "dyn930-dev-taxonomy.csv"
    module.OUT_SUMMARY = data / "dyn930-dev-summary.csv"
    module.OUT_DELTA = data / "dyn930-vs-wave5.csv"
    module.OUT_VOLUME_STRATA = data / "dyn930-volume-strata.csv"
    module.OUT_VS_DYN125 = data / "dyn930-vs-dyn890.csv"
    module.OUT_SOLO = data / "dyn930-solo-rerun.csv"
    module.DYN125_PARTS = data / "dyn890-dev-parts.csv"
    module.DELTA_RENAME = {"dyn125_status": "dyn930_status", "dyn125_primary_cause": "dyn930_primary_cause"}
    module.VS_DYN125_HEADER = (
        "sha256",
        "census_band",
        "pilot_slice",
        "dyn890_status",
        "dyn890_primary_cause",
        "dyn930_status",
        "dyn930_primary_cause",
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
                    "dyn890_status": prior["status"],
                    "dyn890_primary_cause": prior["primary_cause"],
                    "dyn930_status": row["status"],
                    "dyn930_primary_cause": row["primary_cause"],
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
