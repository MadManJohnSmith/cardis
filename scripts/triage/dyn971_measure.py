#!/usr/bin/env python3
"""Measure which Dev parts still pass the 300 s exact-STEP emitter cap (dyn-971).

Run from the repo root, with OCCT importable in this interpreter and Dev files
under ``corpus/``::

    python scripts/triage/dyn971_measure.py sweep   --work DIR  # emitter only, 300 s
    python scripts/triage/dyn971_measure.py long    --work DIR  # official runner, 1800 s
    python scripts/triage/dyn971_measure.py collect --work DIR  # writes the runs CSV

The parts are the dyn-939 rows that were not ``exact_ok``.  ``long`` reruns the
rows that passed 300 s, with a thread that samples the main thread's stack
every 0.5 s.  Both steps run three parts at a time on cores 0, 1 and 2.
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "docs/evidence/data/dyn939-dev-parts.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
RUNS = ROOT / "docs/evidence/data/dyn-971-timeout-runs.csv"
CAP_S = 300
LONG_CAP_S = 1800
STAGES = (
    ("resplit_pct", "surface_fit.py:_adaptive_resplit_unfitted"),
    ("decoded_match_pct", "surface_fit.py:match_decoded_bspline_group"),
    ("spline_nearest_pct", "spline_geometry.py:surface_nearest"),
)
FIELDS = (
    "sha12", "dyn939_status", "sweep_wall_s", "over_300_s", "sweep_outcome",
    "long_wall_s", "long_status", "long_detail", "samples",
    *(name for name, _ in STAGES), "top_self",
)


def _parts() -> list[tuple[dict[str, str], dict[str, str]]]:
    manifest = {r["sha256"]: r for r in csv.DictReader(MANIFEST.open(newline=""))}
    return [
        (r, manifest[r["sha256"]])
        for r in csv.DictReader(BASE.open(newline=""))
        if r["status"] != "exact_ok" and (ROOT / manifest[r["sha256"]]["local_path"]).is_file()
    ]


def _pool(items, work) -> None:
    todo: queue.Queue = queue.Queue()
    for item in items:
        todo.put(item)

    def loop(core: int) -> None:
        while True:
            try:
                item = todo.get_nowait()
            except queue.Empty:
                return
            work(item, core)

    threads = [threading.Thread(target=loop, args=(c,)) for c in (0, 1, 2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def _env(**extra: str) -> dict[str, str]:
    path = os.pathsep.join(str(ROOT / p) for p in ("src", "scripts/triage"))
    return dict(os.environ, PYTHONPATH=path, OMP_NUM_THREADS="1", **extra)


def sweep(out: Path) -> None:
    lock = threading.Lock()
    sink = out / "sweep.jsonl"
    done = {json.loads(l)["sha256"] for l in sink.open()} if sink.exists() else set()

    def work(item, core: int) -> None:
        sha, local = item[0]["sha256"], item[1]["local_path"]
        stp = out / f"{sha[:12]}.stp"
        cmd = ["taskset", "-c", str(core), sys.executable, "scripts/triage/exact_step_emitter.py",
               "--part", local, "--out-stp", str(stp), "--json"]
        start, timeout = time.time(), False
        try:
            p = subprocess.run(cmd, cwd=ROOT, env=_env(), capture_output=True, text=True, timeout=CAP_S)
            outcome = {0: "step written", 1: "refused"}.get(p.returncode, f"rc {p.returncode}")
        except subprocess.TimeoutExpired:
            timeout, outcome = True, "timeout"
        stp.unlink(missing_ok=True)
        rec = dict(sha256=sha, wall=round(time.time() - start, 1), timeout=timeout, outcome=outcome)
        with lock, sink.open("a") as f:
            f.write(json.dumps(rec) + "\n")

    _pool([i for i in _parts() if i[0]["sha256"] not in done], work)


SAMPLER = '''\
import collections, json, os, sys, threading, time
import exact_step_emitter as em

def emit(path):
    main, stop, t0 = threading.get_ident(), threading.Event(), time.time()
    self_, incl = collections.Counter(), collections.Counter()
    key = lambda f: f"{os.path.basename(f.f_code.co_filename)}:{f.f_code.co_name}"
    def dump():
        json.dump({"elapsed": time.time() - t0, "n": sum(self_.values()), "self": self_.most_common(25),
                   "incl": incl.most_common(60)}, open(os.environ["SAMP_OUT"], "w"))
    def run():
        k = 0
        while not stop.wait(0.5):
            f = sys._current_frames().get(main); k += 1
            if f is None:
                continue
            self_[key(f)] += 1
            seen = set()
            while f is not None:
                seen.add(key(f)); f = f.f_back
            incl.update(seen)
            if k % 40 == 0:
                dump()
    th = threading.Thread(target=run, daemon=True); th.start()
    try:
        return em.emit_exact_step(path)
    finally:
        stop.set(); th.join(); dump()

if hasattr(em.emit_exact_step, "stored_solid_fallback"):
    emit.stored_solid_fallback = em.emit_exact_step.stored_solid_fallback
'''


def long(out: Path) -> None:
    (out / "long").mkdir(exist_ok=True)
    (out / "dyn971_sampler.py").write_text(SAMPLER)
    slow = {r["sha256"] for r in map(json.loads, (out / "sweep.jsonl").open()) if r["timeout"]}

    def work(item, core: int) -> None:
        row = item[1]
        h = row["sha256"][:12]
        one = out / "long" / f"{h}.csv"
        with one.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(row))
            w.writeheader()
            w.writerow(row)
        env = _env(SAMP_OUT=str(out / "long" / f"{h}.samp.json"))
        env["PYTHONPATH"] = str(out) + os.pathsep + env["PYTHONPATH"]
        start = time.time()
        subprocess.run(
            ["taskset", "-c", str(core), sys.executable, "scripts/triage/exact_step_corpus_run.py",
             "--manifest", str(one), "--corpus-root", str(ROOT), "--split", "dev",
             "--out-jsonl", str(out / "long" / f"{h}.jsonl"), "--emitter", "dyn971_sampler:emit",
             "--part-timeout-s", str(LONG_CAP_S), "--occ-python", sys.executable],
            cwd=ROOT, env=env, capture_output=True, text=True, check=False)
        (out / "long" / f"{h}.wall").write_text(f"{time.time() - start:.1f}")

    parts = sorted((i for i in _parts() if i[0]["sha256"] in slow), key=lambda i: int(i[1]["size_bytes"]))
    _pool(parts, work)


def collect(out: Path) -> None:
    sweeps = {r["sha256"]: r for r in map(json.loads, (out / "sweep.jsonl").open())}
    rows = []
    for base, man in _parts():
        sha = base["sha256"]
        s = sweeps[sha]
        row = dict.fromkeys(FIELDS, "")
        row.update(sha12=sha[:12], dyn939_status=base["status"], sweep_wall_s=s["wall"],
                   over_300_s="yes" if s["timeout"] else "no",
                   sweep_outcome=s["outcome"])
        run = out / "long" / f"{sha[:12]}.jsonl"
        if s["timeout"] and run.exists():
            r = json.loads(run.read_text().splitlines()[-1])
            samp = json.loads((out / "long" / f"{sha[:12]}.samp.json").read_text())
            incl = collections.Counter(dict(samp["incl"]))
            wall = out / "long" / f"{sha[:12]}.wall"
            row.update(
                long_wall_s=wall.read_text() if wall.exists() else round(samp.get("elapsed", 0), 1),
                long_status=r["status"], long_detail=" ".join(str(r.get("refusal") or "").split())[:160],
                samples=samp["n"], top_self=samp["self"][0][0],
                **{name: round(100 * incl[key] / samp["n"]) for name, key in STAGES})
        rows.append(row)
    rows.sort(key=lambda r: r["sha12"])
    with RUNS.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("sweep", "long", "collect"))
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    {"sweep": sweep, "long": long, "collect": collect}[args.step](args.work.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
