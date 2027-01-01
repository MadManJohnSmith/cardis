#!/usr/bin/env python3
"""Run the four parts dyn-971 left without a verdict with a 4 h emitter cap (dyn-986).

Run from the repo root, with OCCT importable in this interpreter and the Dev
files under ``corpus/``::

    python scripts/triage/dyn986_measure.py run     --work DIR  # one core per part
    python scripts/triage/dyn986_measure.py collect --work DIR  # writes the runs CSV

Each part goes through the official runner, with the dyn-971 thread that
samples the main thread's stack every 0.5 s.
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import dyn971_measure as base

ROOT = base.ROOT
RUNS = ROOT / "docs/evidence/data/dyn-986-four-parts-runs.csv"
CAP_S = 14400
PARTS = ("08ab03c16e7c", "13bb5c0c4961", "1f9685813701", "50c37f72816f")
FIELDS = (
    "sha12", "cap_s", "wall_s", "status", "detail", "samples",
    *(name for name, _ in base.STAGES), "face_distance_pct", "top_self",
)


def run(out: Path) -> None:
    (out / "dyn971_sampler.py").write_text(base.SAMPLER)
    rows = [m for m in csv.DictReader(base.MANIFEST.open(newline="")) if m["sha256"][:12] in PARTS]

    def work(row: dict[str, str], core: int) -> None:
        h = row["sha256"][:12]
        one = out / f"{h}.csv"
        with one.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(row))
            w.writeheader()
            w.writerow(row)
        env = base._env(SAMP_OUT=str(out / f"{h}.samp.json"))
        env["PYTHONPATH"] = f"{out}:{env['PYTHONPATH']}"
        start = time.time()
        subprocess.run(
            ["taskset", "-c", str(core), sys.executable, "scripts/triage/exact_step_corpus_run.py",
             "--manifest", str(one), "--corpus-root", str(ROOT), "--split", "dev",
             "--out-jsonl", str(out / f"{h}.jsonl"), "--emitter", "dyn971_sampler:emit",
             "--part-timeout-s", str(CAP_S), "--occ-python", sys.executable],
            cwd=ROOT, env=env, check=False)
        (out / f"{h}.wall").write_text(f"{time.time() - start:.1f}")

    threads = [threading.Thread(target=work, args=(row, core)) for core, row in enumerate(rows)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def collect(out: Path) -> None:
    rows = []
    for h in PARTS:
        r = json.loads((out / f"{h}.jsonl").read_text().splitlines()[-1])
        samp = json.loads((out / f"{h}.samp.json").read_text())
        incl = collections.Counter(dict(samp["incl"]))
        pct = lambda key: round(100 * incl[key] / samp["n"])  # noqa: E731
        rows.append(dict(
            sha12=h, cap_s=CAP_S, wall_s=(out / f"{h}.wall").read_text(), status=r["status"],
            detail=" ".join(str(r.get("refusal") or "").split())[:160], samples=samp["n"],
            **{name: pct(key) for name, key in base.STAGES},
            face_distance_pct=pct("stored_solid.py:distance"), top_self=samp["self"][0][0]))
    with RUNS.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("run", "collect"))
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    {"run": run, "collect": collect}[args.step](args.work.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
