#!/usr/bin/env python3
"""dyn-1005: run ``cardis assembly --json`` on every local Dev product.

One process per product and resolution mode.  Prints one JSON line per run:
sha12, size, mode, exit code, CPU seconds, peak RSS in MB, output digest and
length.  Usage: ``dyn1005_assembly_cost.py SRC_DIR`` (the ``src`` to measure).
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

ONE = """
import contextlib, hashlib, io, json, resource, sys, time
from catpart.assembly.cli import main
out, err = io.StringIO(), io.StringIO()
start = time.process_time()
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
    rc = main([sys.argv[1], "--json", *sys.argv[2:]])
digest = hashlib.sha256((out.getvalue() + err.getvalue()).encode()).hexdigest()[:12]
rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
print(json.dumps([rc, round(time.process_time() - start, 3), rss, digest, len(out.getvalue())]))
"""


def main(src: str) -> int:
    with open(ROOT / "manifests/corpus-manifest.csv", newline="") as fh:
        rows = [
            r for r in csv.DictReader(fh)
            if r["split"] == "dev" and r["kind"] == "product" and (ROOT / r["local_path"]).is_file()
        ]
    env = {**os.environ, "PYTHONPATH": src}
    for row in sorted(rows, key=lambda r: r["sha256"]):
        for mode, extra in (("normalised", []), ("identity", ["--resolution", "identity"])):
            run = subprocess.run(
                [sys.executable, "-c", ONE, str(ROOT / row["local_path"]), *extra],
                capture_output=True, text=True, timeout=900, env=env, check=True,
            )
            result = json.loads(run.stdout.strip().splitlines()[-1])
            line = [row["sha256"][:12], int(row["size_bytes"]), mode, *result]
            print(json.dumps(line), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
