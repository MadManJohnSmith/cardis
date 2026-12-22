#!/usr/bin/env python3
"""Preflight and launch the dyn-890 full-Dev exact-STEP run (#1184).

The N-401 wrapper pins the sources of `main` 6a3a364, so it refuses to run at
later commits. This is that wrapper, unchanged in method and settings, with the
source hashes of `main` 4b950a4f and its own run directory.
"""

from __future__ import annotations

from pathlib import Path

import run_exact_step_n401_dev as base

base.EXPECTED_SOURCE_HASHES = {
    "scripts/triage/exact_step_corpus_run.py": "dd6fb833d88156aa78bf0ed8be243ec8ffdd940ebec577d103a76abbfa683990",
    "scripts/triage/exact_step_emitter.py": "1bcd2bf649939a2ee61577841c4209fc7d9e82f3411d0e8b028d62530f65c77e",
    "scripts/triage/exact_step_validate.py": "829bd4b8a156fdeb2e594afcc1b0138598f6567c129f159fe68021a7eefee118",
    "src/catpart/brep/exact_types.py": "31095fa0e90218577beaa2a3b2e33291a9e7b27b242181dcbc740b487c7a97bc",
}
base.DEFAULT_RUN_DIR = Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn887-dev"

if __name__ == "__main__":
    try:
        raise SystemExit(base.main())
    except base.PreflightError as exc:
        print(f"dyn-890 preflight refused: {exc}")
        raise SystemExit(2) from exc
