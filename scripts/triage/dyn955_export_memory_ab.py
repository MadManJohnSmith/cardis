#!/usr/bin/env python3
"""Peak memory of ``catpart-export`` per Dev part, base tree against head tree.

    python scripts/triage/dyn955_export_memory_ab.py BASE_TREE HEAD_TREE OUT.csv

Each part is exported once by each tree's ``src``, in a fresh process, into the
same output path.  A row holds the peak RSS of both (``ru_maxrss``, which
counts the mapped input pages too) and whether the exit code, the summary JSON,
the error line and the PLY bytes are identical.  Run it from a tree that has
``corpus/``; Dev parts only.  ``DYN955_JOBS`` parts run at once (default 1).
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CHILD = """
import resource, subprocess, sys
code = "import sys; from catpart.cli import main_export as m; sys.exit(m(sys.argv[1:]))"
p = subprocess.run([sys.executable, "-c", code, *sys.argv[1:]], capture_output=True)
import hashlib, json, pathlib
out = pathlib.Path(sys.argv[3])
mesh = hashlib.sha256(out.read_bytes()).hexdigest() if out.exists() else ""
digest = hashlib.sha256(p.stdout + b"|" + p.stderr).hexdigest()
rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
print(json.dumps([rss, p.returncode, digest, mesh]))
"""


def run(tree: Path, part: str, out: Path) -> list:
    out.unlink(missing_ok=True)
    env = dict(os.environ, PYTHONPATH=str(tree / "src"))
    done = subprocess.run(
        [sys.executable, "-c", CHILD, part, "-o", str(out)],
        capture_output=True,
        env=env,
        timeout=1800,
        check=True,
    )
    return json.loads(done.stdout)


def measure(base: Path, head: Path, row: dict) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "mesh.ply"
        a = run(base, row["local_path"], out)
        b = run(head, row["local_path"], out)
    return {
        "sha12": row["sha256"][:12],
        "size_bytes": row["size_bytes"],
        "exit": a[1],
        "base_rss_kb": a[0],
        "head_rss_kb": b[0],
        "identical": int(a[1:] == b[1:]),
    }


def main() -> int:
    base, head, target = (Path(arg).resolve() for arg in sys.argv[1:4])
    with open("manifests/corpus-manifest.csv", newline="") as fh:
        rows = [
            r
            for r in csv.DictReader(fh)
            if r["split"] == "dev" and r["kind"] == "part" and os.path.exists(r["local_path"])
        ]
    rows.sort(key=lambda r: r["sha256"])
    jobs = int(os.environ.get("DYN955_JOBS", "1"))
    with ThreadPoolExecutor(jobs) as pool:
        results = list(pool.map(lambda r: measure(base, head, r), rows))
    with open(target, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=results[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    print(len(results), "parts,", sum(not r["identical"] for r in results), "differ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
