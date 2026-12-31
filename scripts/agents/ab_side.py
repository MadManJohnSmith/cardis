#!/usr/bin/env python3
"""One side of a shadow A/B run (N-940, #952): run a sample on one checkout.

``scripts/agents/ab_run.py`` starts this script once per side (base, head),
from that side's checkout, with ``PYTHONPATH=<checkout>/src:<checkout>/scripts/triage``
so every import of ``catpart`` and of the exact-STEP triage modules is the
side's own code.  It uses only the standard library itself, because on the
build VM it runs as an untracked copy inside a checkout of an older commit.

For each part of ``--sample-manifest`` (manifest columns ``sha256``, ``kind``,
``split``, ``local_path``, ``size_bytes``) it prints one line to stdout::

    AB-ROW {"sha256": ..., "level": "l2"|"exact", "status": ..., "detail": ...}

The driver parses those lines, so the same output works locally and through
``cloud-build run``.  Levels:

* ``l2``: R-EXPORT.  One child process per part calls the side's
  ``catpart.fitness.runner._measure_l2`` (the ``catpart-export`` seam scored
  by the L2 gate ``_score_export``).  ``status`` is the gate's ``pass`` /
  ``fail`` (``timeout`` / ``error`` when the child did not answer);
  ``detail`` is the failed check or the export's ``error_class``.
* ``exact``: R-EXACT through the side's ``exact_step_corpus_run.py``
  (R-EXACT-SLICE: the persistent OCCT validator, Rules 1-3, the per-part
  timeout), sharded with ``--offset/--limit`` as in
  ``docs/agents/cloud-build.md``.  ``status`` is the runner's row status
  (``exact_ok``, ``emitter_refused``, ``validation_failed``, ``error``);
  ``detail`` its primary cause.

A part whose file is missing or whose SHA-256 differs from the manifest is
reported with status ``missing`` and never run.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import resource
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROW_PREFIX = "AB-ROW "
LEVELS = ("l2", "exact")
EMITTER = "exact_step_emitter:emit_exact_step"
#: Per-shard soft address-space cap, as the cloud-build recipe (``ulimit -Sv``).
SHARD_ADDRESS_SPACE = 8 * 1024 ** 3


def read_sample_manifest(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def present(corpus_root: Path, row: dict[str, str]) -> bool:
    path = corpus_root / row["local_path"]
    return path.is_file() and _sha256(path) == row["sha256"]


def emit(row: dict[str, str]) -> None:
    sys.stdout.write(ROW_PREFIX + json.dumps(row, sort_keys=True) + "\n")
    sys.stdout.flush()


# --- l2 ---------------------------------------------------------------------


def l2_part(part: Path, ply: Path) -> dict[str, str]:
    """The L2 record of one part, from the side's own runner (child process)."""
    from catpart.fitness.runner import _measure_l2

    record = _measure_l2(part, ply)
    detail = record.get("failed_check") or record.get("error_class") or ""
    return {"status": record["status"], "detail": detail}


def _run_l2_child(part: Path, workdir: Path, timeout: float | None) -> dict[str, str]:
    ply = workdir / (part.name + ".ply")
    try:
        proc = subprocess.run(
            [sys.executable, __file__, "l2-part", str(part), str(ply)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "detail": f"l2 exceeded {timeout:g}s"}
    finally:
        ply.unlink(missing_ok=True)
    lines = [line for line in proc.stdout.splitlines() if line.startswith("{")]
    if proc.returncode != 0 or not lines:
        tail = (proc.stderr.strip().splitlines() or ["no output"])[-1]
        return {"status": "error", "detail": tail[:200]}
    return json.loads(lines[-1])


def run_l2(rows, corpus_root: Path, jobs: int, timeout: float | None) -> None:
    with tempfile.TemporaryDirectory(prefix="ab-l2-") as tmp:
        def one(index_row):
            index, row = index_row
            work = Path(tmp) / str(index)
            work.mkdir()
            return row, _run_l2_child(corpus_root / row["local_path"], work, timeout)

        with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            for row, result in pool.map(one, enumerate(rows)):
                emit({"sha256": row["sha256"], "level": "l2", **result})


# --- exact ------------------------------------------------------------------


def _limit_address_space() -> None:  # pragma: no cover - runs in the child
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    soft = SHARD_ADDRESS_SPACE if hard == resource.RLIM_INFINITY else min(SHARD_ADDRESS_SPACE, hard)
    resource.setrlimit(resource.RLIMIT_AS, (soft, hard))


def primary_cause(row: dict) -> str:
    """The side runner's own primary cause when it has one, else the status."""
    try:
        from exact_step_corpus_run import _primary_cause
    except ImportError:
        return str(row.get("refusal") or "")
    return "" if row.get("status") == "exact_ok" else str(_primary_cause(row))


def run_exact(
    rows,
    sample_manifest: Path,
    corpus_root: Path,
    checkout: Path,
    jobs: int,
    part_timeout_s: float,
    occ_python: str | None,
    validator_timeout_s: float = 60.0,
) -> None:
    runner = checkout / "scripts" / "triage" / "exact_step_corpus_run.py"
    runner_supports_vtimeout = (
        runner.is_file()
        and "--validator-timeout-s" in runner.read_text(encoding="utf-8", errors="ignore")
    )
    forward_vtimeout = runner_supports_vtimeout or validator_timeout_s != 60.0
    # Shards run over the manifest the driver wrote, restricted to present parts.
    with tempfile.TemporaryDirectory(prefix="ab-exact-") as tmp:
        manifest = Path(tmp) / "present.csv"
        with sample_manifest.open(newline="", encoding="utf-8") as handle:
            fields = csv.DictReader(handle).fieldnames or []
        with manifest.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        shards = max(1, min(jobs, len(rows)))
        size = -(-len(rows) // shards)
        procs = []
        for index in range(shards):
            if index * size >= len(rows):
                break
            out = Path(tmp) / f"shard-{index}.jsonl"
            cmd = [
                sys.executable, str(runner),
                "--manifest", str(manifest),
                "--corpus-root", str(corpus_root),
                "--split", "dev",
                "--offset", str(index * size),
                "--limit", str(size),
                "--out-jsonl", str(out),
                "--emitter", EMITTER,
                "--part-timeout-s", f"{part_timeout_s:g}",
            ]
            if forward_vtimeout:
                cmd += ["--validator-timeout-s", f"{validator_timeout_s:g}"]
            if occ_python:
                cmd += ["--occ-python", occ_python]
            log_path = Path(tmp) / f"shard-{index}.log"
            with log_path.open("w", encoding="utf-8") as log:
                proc = subprocess.Popen(
                    cmd, cwd=checkout, stdout=log, stderr=subprocess.STDOUT,
                    preexec_fn=_limit_address_space,
                )
            procs.append((out, log_path, proc))
        found: dict[str, dict] = {}
        for out, log_path, proc in procs:
            proc.wait()
            if out.is_file():
                for line in out.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        record = json.loads(line)
                        found[record["part_id"]] = record
            if proc.returncode != 0:
                tail = log_path.read_text(encoding="utf-8").strip()
                sys.stderr.write(f"exact shard exited {proc.returncode}: {tail[-500:]}\n")
        for row in rows:
            record = found.get(row["sha256"])
            if record is None:
                emit({"sha256": row["sha256"], "level": "exact", "status": "error",
                      "detail": "no-row"})
                continue
            emit({"sha256": row["sha256"], "level": "exact",
                  "status": str(record.get("status", "error")),
                  "detail": primary_cause(record)})


# --- CLI --------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["l2-part"]:
        print(json.dumps(l2_part(Path(args[1]), Path(args[2]))))
        return 0
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["run"])
    parser.add_argument("--level", action="append", choices=LEVELS, required=True)
    parser.add_argument("--sample-manifest", type=Path, required=True)
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--checkout", type=Path, default=Path.cwd())
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--part-timeout-s", type=float, default=300.0)
    parser.add_argument("--validator-timeout-s", type=float, default=60.0)
    parser.add_argument("--occ-python", default=None)
    ns = parser.parse_args(args)

    import catpart

    checkout = Path(os.path.abspath(ns.checkout))
    loaded = Path(os.path.abspath(catpart.__file__))
    if checkout not in loaded.parents:
        sys.stderr.write(f"catpart imported from {loaded}, not from {checkout}\n")
        return 2
    rows = read_sample_manifest(ns.sample_manifest)
    corpus_root = ns.corpus_root.expanduser()
    runnable = []
    for row in rows:
        if present(corpus_root, row):
            runnable.append(row)
            continue
        for level in ns.level:
            emit({"sha256": row["sha256"], "level": level, "status": "missing",
                  "detail": row["local_path"]})
    timeout = ns.part_timeout_s or None
    if "l2" in ns.level:
        run_l2(runnable, corpus_root, ns.jobs, timeout)
    if "exact" in ns.level and runnable:
        run_exact(runnable, ns.sample_manifest, corpus_root, checkout, ns.jobs,
                  ns.part_timeout_s, ns.occ_python, ns.validator_timeout_s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
