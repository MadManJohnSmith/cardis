#!/usr/bin/env python3
"""Emit one part with and without the N-448 store-circle fallback.

Appends ``{"part", "before": [sha16, refusal], "after": [...], "same"}``
to ``--out``, where ``sha16`` is the first 16 hex digits of the SHA-256
of the STEP text.  Used on every N-401 ``exact_ok`` Dev part: equal STEP
text means the fallback cannot change that part's validation result.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import signal
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts" / "triage")]

import exact_step_emitter  # noqa: E402


def _digest(export) -> list:
    text = export.step_text or ""
    return [hashlib.sha256(text.encode("utf-8")).hexdigest()[:16], export.refusal]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("part", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout-s", type=int, default=900)
    args = parser.parse_args(argv)

    def alarm(*_args):
        raise TimeoutError(f"part exceeded {args.timeout_s} s")

    signal.signal(signal.SIGALRM, alarm)
    signal.alarm(args.timeout_s)
    try:
        after = _digest(exact_step_emitter.emit_exact_step(args.part)[0])
        before = _digest(exact_step_emitter.emit_exact_step_no_store_curves(args.part)[0])
        row = {"part": str(args.part), "before": before, "after": after, "same": before == after}
    except BaseException as error:  # noqa: BLE001 - recorded, never fatal
        row = {"part": str(args.part), "error": f"{type(error).__name__}: {error}"[:300]}
    finally:
        signal.alarm(0)
    with args.out.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
