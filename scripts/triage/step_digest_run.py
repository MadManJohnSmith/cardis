#!/usr/bin/env python3
"""Emit every part of a manifest with one checkout's emitter; log STEP digests.

Appends ``{"sha256", "refusal", "sha16", "seconds"}`` per part to ``--out``,
where ``sha16`` is the first 16 hex digits of the SHA-256 of the STEP text
(empty when the part is refused).  Run it once with ``--checkout`` set to a
base checkout and once to the branch, over the same manifest: equal digests
mean the branch cannot change that part's validation result.  Resumes: a
part already in ``--out`` is skipped.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import signal
import sys
import time
from pathlib import Path


class _PartTimeout(Exception):
    pass


def _alarm(*_args: object) -> None:
    raise _PartTimeout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout-s", type=int, default=300)
    args = parser.parse_args(argv)

    checkout = args.checkout.resolve()
    sys.path[:0] = [str(checkout / "src"), str(checkout / "scripts" / "triage")]
    import exact_step_emitter  # noqa: PLC0415

    done: set[str] = set()
    if args.out.exists():
        done = {json.loads(line)["sha256"] for line in args.out.open(encoding="utf-8")}
    signal.signal(signal.SIGALRM, _alarm)
    with args.out.open("a", encoding="utf-8") as sink:
        for row in csv.DictReader(args.manifest.open(encoding="utf-8")):
            if row["sha256"] in done:
                continue
            started = time.monotonic()
            signal.alarm(args.timeout_s)
            try:
                export = exact_step_emitter.emit_exact_step(args.corpus_root / row["local_path"])[0]
                text = export.step_text or ""
                refusal = export.refusal or ""
                sha16 = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16] if text else ""
            except _PartTimeout:
                refusal, sha16 = "timeout", ""
            except Exception as error:  # noqa: BLE001 - a crash is a result here
                refusal, sha16 = f"error:{type(error).__name__}", ""
            finally:
                signal.alarm(0)
            record = {
                "sha256": row["sha256"],
                "refusal": refusal,
                "sha16": sha16,
                "seconds": round(time.monotonic() - started, 1),
            }
            sink.write(json.dumps(record) + "\n")
            sink.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
