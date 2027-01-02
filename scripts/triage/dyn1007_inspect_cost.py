#!/usr/bin/env python3
"""Measure time and peak memory of inspect on the local Dev files (dyn-1007).

Needs the corpus, the release ``fidelity-cli`` and ``node``; writes
``docs/evidence/data/dyn-1007-runs.csv``.  Each measurement is one fresh
process, timed by wall clock, peak RSS from ``wait4``.

    python scripts/triage/dyn1007_inspect_cost.py --cli port/target/release/fidelity-cli
"""

from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/evidence/data/dyn-1007-runs.csv"
FIELDS = ("sha256", "size_bytes", "surface", "seconds", "peak_mb", "exit")
WASM = (
    "import fs from 'fs';"
    "const m=await import(process.argv[1]+'/port.js');"
    "m.initSync({module:fs.readFileSync(process.argv[1]+'/port_bg.wasm')});"
    "m.decode_inspect(fs.readFileSync(process.argv[2]));"
)
MAP = (
    "import sys;from catpart.byte_map import map_document_bytes;"
    "map_document_bytes(open(sys.argv[1],'rb').read())"
)


def run(cmd: list[str]) -> tuple[float, int, int]:
    start = time.monotonic()
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _, status, usage = os.wait4(proc.pid, 0)
    return (
        time.monotonic() - start,
        usage.ru_maxrss // 1024,
        os.waitstatus_to_exitcode(status),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, help="release fidelity-cli")
    parser.add_argument(
        "--top", type=int, default=8, help="largest files for every surface"
    )
    args = parser.parse_args()
    with (ROOT / "manifests/corpus-manifest.csv").open(newline="") as fh:
        parts = [
            r
            for r in csv.DictReader(fh)
            if r["split"] == "dev" and (ROOT / r["local_path"]).is_file()
        ]
    parts.sort(key=lambda r: (-int(r["size_bytes"]), r["sha256"]))
    rows = []
    for index, part in enumerate(parts):
        path = str(ROOT / part["local_path"])
        commands = {"python": [sys.executable, "-m", "catpart", "inspect", path]}
        if index < args.top:
            commands["native"] = [args.cli, "inspect", path]
            commands["wasm"] = [
                "node",
                "--input-type=module",
                "-e",
                WASM,
                str(ROOT / "port/pkg"),
                path,
            ]
            commands["byte-map"] = [sys.executable, "-c", MAP, path]
        for surface, cmd in commands.items():
            seconds, peak, code = run(cmd)
            rows.append(
                {
                    "sha256": part["sha256"],
                    "size_bytes": part["size_bytes"],
                    "surface": surface,
                    "seconds": f"{seconds:.3f}",
                    "peak_mb": peak,
                    "exit": code,
                }
            )
    with OUT.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
