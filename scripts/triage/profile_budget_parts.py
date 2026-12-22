#!/usr/bin/env python3
"""Per-stage profile of a list of Dev parts with the exact STEP emitter (#870).

Issue #870 (N-455): the fit budget is a deterministic cap, so a part refused
with ``fit-budget-exceeded`` says nothing about where its time goes or what it
would do with a larger cap.  This driver runs one part per fresh child through
:mod:`profile_emitter_timeouts` (the dyn-40 stage-timer profiler), in
parallel, and writes the same long-format stage CSV the dyn-40 evidence uses::

    part_id,selection,profiler,status,refusal,timed_out,timeout_stage,stage,calls,total_ms

It takes a part list in the issue-list shape (one part per line, first field a
sha12 or sha256; a CSV with such a first column works too), resolves each part
in ``manifests/corpus-manifest.csv`` and reads it under ``--corpus-root``.

The budget arm runs with the emitter default.  The shadow arm passes
``--fit-budget`` and a longer ``--part-timeout-s`` to learn which parts would be
``exact_ok`` without the cap.  The default never changes: the override is an
argument, and ``tests/test_profile_budget_parts.py`` pins the driver's list
handling.

Usage (on the build VM, from the repo root)::

    .venv/bin/python scripts/triage/profile_budget_parts.py \
        --list .runtime/lists/n455-budget-cap.txt --jobs 8 \
        --out-csv .runtime/profile/budget-arm.csv --label budget

``--validate --occ-python ~/.local/share/catpart-occ/bin/python`` also runs
the production OCCT metric, so a shadow row can be ``exact_ok`` or
``validation_failed`` rather than only ``emitter_refused``.
"""

from __future__ import annotations

import argparse
import csv
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROFILER = Path(__file__).resolve().parent / "profile_emitter_timeouts.py"
DEFAULT_MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")


def read_part_ids(path: Path) -> list[str]:
    """The sha12/sha256 prefixes of a list file, first field per line, deduped."""
    ids: list[str] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            field = line.strip().split(",")[0].strip()
            if len(field) < 12 or any(c not in "0123456789abcdef" for c in field[:12].lower()):
                continue
            prefix = field[:12].lower()
            if prefix in seen:
                continue
            seen.add(prefix)
            ids.append(prefix)
    return ids


def resolve(manifest: Path, part_ids: list[str]) -> list[dict[str, str]]:
    """Manifest rows for the prefixes, keeping the list's order."""
    by_prefix: dict[str, dict[str, str]] = {}
    with manifest.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            by_prefix.setdefault(row["sha256"][:12], row)
    missing = [part for part in part_ids if part not in by_prefix]
    if missing:
        raise SystemExit(f"not in {manifest}: {missing}")
    return [by_prefix[part] for part in part_ids]


def _run_one(
    row: dict[str, str],
    *,
    work: Path,
    timeout_s: float,
    fit_budget: int | None,
    corpus_root: str,
    validate: bool,
    occ_python: str | None,
) -> Path:
    sha12 = row["sha256"][:12]
    part_dir = work / sha12
    part_dir.mkdir(parents=True, exist_ok=True)
    parts_csv = part_dir / "parts.csv"
    with parts_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["sha256", "local_path"])
        writer.writerow([row["sha256"], row["local_path"]])
    out_jsonl = part_dir / "rows.jsonl"
    command = [
        sys.executable,
        str(PROFILER),
        "run",
        "--parts-csv",
        str(parts_csv),
        "--corpus-root",
        corpus_root,
        "--selection",
        "manual",
        "--part-id",
        sha12,
        "--no-lock",
        "--profiler",
        "stages",
        "--timeout-s",
        str(timeout_s),
        "--out-jsonl",
        str(out_jsonl),
        "--state-dir",
        str(part_dir / "state"),
    ]
    if fit_budget is not None:
        command.extend(["--fit-budget-triangles", str(fit_budget)])
    if validate:
        command.append("--validate")
        if occ_python:
            command.extend(["--occ-python", occ_python])
    log_path = part_dir / "run.log"
    with log_path.open("w", encoding="utf-8") as log:
        subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=False)
    return out_jsonl


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", required=True, help="part list file")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--corpus-root", default=str(DEFAULT_CORPUS_ROOT))
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--part-timeout-s", type=float, default=300.0)
    parser.add_argument(
        "--fit-budget",
        type=int,
        default=None,
        help="forwarded fit-work cap (0 disables; default: emitter default)",
    )
    parser.add_argument("--validate", action="store_true")
    parser.add_argument("--occ-python", default=None)
    parser.add_argument("--label", default="budget")
    parser.add_argument("--out-csv", required=True)
    parser.add_argument("--work-dir", default=None)
    args = parser.parse_args(argv)

    rows = resolve(Path(args.manifest), read_part_ids(Path(args.list)))
    print(f"{len(rows)} parts from {args.list}", flush=True)
    work = Path(args.work_dir or tempfile.mkdtemp(prefix="profile-budget-"))
    work.mkdir(parents=True, exist_ok=True)

    def task(row: dict[str, str]) -> Path:
        return _run_one(
            row,
            work=work,
            timeout_s=args.part_timeout_s,
            fit_budget=args.fit_budget,
            corpus_root=args.corpus_root,
            validate=args.validate,
            occ_python=args.occ_python,
        )

    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        row_files = list(pool.map(task, rows))

    merged = work / "merged.jsonl"
    if merged.exists():
        merged.unlink()
    merge_command = [sys.executable, str(PROFILER), "merge"]
    for row_file in row_files:
        if row_file.is_file():
            # Relabel the profiler's "manual" selection with the arm name.
            merge_command.extend(["--input", f"{row_file}=manual:{args.label}"])
    merge_command.extend(["--out", str(merged)])
    subprocess.run(merge_command, check=True)
    stage_csv = Path(args.out_csv)
    stage_csv.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            sys.executable,
            str(PROFILER),
            "aggregate",
            "--run-jsonl",
            str(merged),
            "--stage-out",
            str(stage_csv),
            "--hotspot-out",
            str(work / "hotspots.csv"),
        ],
        check=True,
    )
    print(f"-> {stage_csv}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
