#!/usr/bin/env python3
"""Peak memory and time of export on Dev parts: native Rust, WASM, Python (dyn-969).

    python scripts/triage/dyn969_measure.py <fidelity-cli> <corpus-root> <out.csv>

Native Rust runs on every fetched Dev part; WASM and Python on the parts with
the highest native peak. Each run is its own process. Peaks are in bytes:
max RSS for native and Python, linear memory for WASM.
"""

import csv
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOP = 8
FIELDS = ("sha12", "size_bytes", "build", "peak_bytes", "seconds", "ok")
CHILD = (
    "import resource,subprocess,sys,time\n"
    "t=time.time()\n"
    "rc=subprocess.run(sys.argv[1:],capture_output=True).returncode\n"
    "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss*1024,time.time()-t,rc)"
)


def run(command: list[str]) -> tuple[int, str, int]:
    out = subprocess.run(
        [sys.executable, "-c", CHILD, *command],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return int(out[0]), f"{float(out[1]):.2f}", int(out[2] == "0")


def main(cli: str, corpus: str, out: str) -> None:
    with (ROOT / "manifests/corpus-manifest.csv").open(newline="") as handle:
        parts = [
            r
            for r in csv.DictReader(handle)
            if r["split"] == "dev" and r["kind"] == "part"
        ]
    rows, native = [], []
    ply = os.path.join(tempfile.mkdtemp(), "out.ply")
    for part in parts:
        path = Path(corpus) / part["local_path"].removeprefix("corpus/")
        if not path.is_file():
            continue
        row = (part["sha256"][:12], path.stat().st_size)
        peak, seconds, ok = run([cli, "export", str(path), ply])
        rows.append((*row, "native", peak, seconds, ok))
        native.append((peak, row, path))
    for _, row, path in sorted(native, reverse=True)[:TOP]:
        wasm = subprocess.run(
            [
                "node",
                str(ROOT / "scripts/triage/dyn969_wasm_export_memory.mjs"),
                str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        got = json.loads(wasm)
        rows.append(
            (*row, "wasm", got["wasm_bytes"], f"{got['seconds']:.2f}", int(got["ok"]))
        )
        code = "from catpart.cli import main_export; main_export()"
        peak, seconds, ok = run([sys.executable, "-c", code, str(path), "-o", ply])
        rows.append((*row, "python", peak, seconds, ok))
    with open(out, "w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(rows)


if __name__ == "__main__":
    main(*sys.argv[1:4])
