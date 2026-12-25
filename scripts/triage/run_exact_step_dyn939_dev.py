#!/usr/bin/env python3
"""Preflight and launch the dyn-939 full-Dev exact-STEP run (#1309).

The N-401 wrapper pins the sources of `main` 6a3a364, so it refuses to run at
later commits. This is that wrapper, unchanged in method and settings, with the
source hashes of `main` b22f1561 and its own run directory.
"""

from __future__ import annotations

from pathlib import Path

import run_exact_step_n401_dev as base

base.EXPECTED_SOURCE_HASHES = {
    "scripts/triage/exact_step_corpus_run.py": "fc9f21584ab125d47e179b4568c2d69b62ad98d775d1b10ee54c4625e68d6843",
    "scripts/triage/exact_step_emitter.py": "017df96fafdb4a647ddd9b9b8d08c203db923793e7367b85548134a307239f4c",
    "scripts/triage/exact_step_validate.py": "829bd4b8a156fdeb2e594afcc1b0138598f6567c129f159fe68021a7eefee118",
    "src/catpart/brep/exact_types.py": "31095fa0e90218577beaa2a3b2e33291a9e7b27b242181dcbc740b487c7a97bc",
}
base.DEFAULT_RUN_DIR = Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn939-dev"

if __name__ == "__main__":
    try:
        raise SystemExit(base.main())
    except base.PreflightError as exc:
        print(f"dyn-939 preflight refused: {exc}")
        raise SystemExit(2) from exc
