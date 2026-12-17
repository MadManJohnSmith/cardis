#!/usr/bin/env python3
"""Emit one part with and without a store-curve fallback (N-448, N-428).

Appends ``{"part", "before": [sha16, refusal], "after": [...], "same"}``
to ``--out``, where ``sha16`` is the first 16 hex digits of the SHA-256
of the STEP text.  Used on every N-401 ``exact_ok`` Dev part: equal STEP
text means the fallback cannot change that part's validation result.
``--before-arm`` names the emitter function of the "before" arm: the
default ``emit_exact_step_no_store_curves`` is the N-448 arm and
``emit_exact_step_no_store_faces`` the N-428 one.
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
    parser.add_argument(
        "--before-arm",
        choices=(
            "emit_exact_step_no_store_curves",
            "emit_exact_step_no_store_faces",
            "emit_exact_step_sense_blind_cylinders",
            "emit_exact_step_bspline_loops_by_point_normal",
            "emit_exact_step_direction_bound_chain_split",
            "emit_exact_step_refuse_interior_cone_apex",
            "emit_exact_step_refuse_closed_sphere",
            "emit_exact_step_fixed_bspline_nearest_scan",
            "emit_exact_step_no_analytic_records",
            "emit_exact_step_before_cadmpeg_port",
        ),
        default="emit_exact_step_no_store_curves",
    )
    args = parser.parse_args(argv)

    def alarm(*_args):
        raise TimeoutError(f"part exceeded {args.timeout_s} s")

    signal.signal(signal.SIGALRM, alarm)
    signal.alarm(args.timeout_s)
    try:
        after = _digest(exact_step_emitter.emit_exact_step(args.part)[0])
        before_arm = getattr(exact_step_emitter, args.before_arm)
        before = _digest(before_arm(args.part)[0])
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
