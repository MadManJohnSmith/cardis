#!/usr/bin/env python3
"""One-command shadow A/B of two commits on a committed sample (N-940, #952).

Run::

    python scripts/agents/ab_run.py --base <sha> --head <sha> --sample <name> \\
        [--level l2|exact|both] [--runner vm|local] [--corpus-root DIR]
    python scripts/agents/ab_run.py --check            # samples match their sources
    python scripts/agents/ab_run.py --build-samples    # (re)write the sample CSVs

The run checks out ``--base`` and ``--head`` in two temporary git worktrees
(``<workdir>/catpart-ab-base`` and ``catpart-ab-head``), runs every part of
the sample on each side with ``scripts/agents/ab_side.py`` (R-EXPORT for
``l2``, R-EXACT through ``exact_step_corpus_run.py`` for ``exact``) and writes
``ab-<base7>-<head7>-<sample>.csv`` in ``--out-dir`` (default
``.runtime/ab/``), one row per part and level::

    sha256, base_status, head_status, change, level, base_detail, head_detail

``change`` is ``same`` (status and detail equal), ``lost`` (base passed the
level, head does not), ``gained`` (the reverse), ``changed`` (anything else
that differs) or ``missing`` (the part's file was absent on a side).  A pass
is ``pass`` for ``l2`` (the L2 gate) and ``exact_ok`` for ``exact``.  The exit
code is 1 on any loss, 2 on a usage or preflight error, a missing part or a
side that did not run (a part with no result, or every part in ``error``),
0 otherwise; the counts are printed as JSON.

``--runner vm`` (the default, ``AGENTS.md`` "Build VM") runs each side with
``cloud-build run`` from that side's worktree, so the VM syncs that commit's
files; ``ab_side.py`` and the sample manifest travel as untracked files in
``ab-run-input/``, and the corpus is the VM's ``~/dev/catpart-corpus``.
``--runner local`` runs both sides on this host against ``--corpus-root``,
after checking every sample file's size and SHA-256 against the manifest.

Samples are committed CSVs (``sha256,local_path``) in
``docs/evidence/data/ab-samples/``, built from committed files only:

* ``dyn126-regression-200``: the 200 ``regression_exact_ok`` rows of
  ``docs/evidence/data/dyn-126-sample-parts.csv``;
* ``dyn126-ncs-100``: its 100 ``cohort_no_closed_shell`` rows;
* ``speed-timing-50``: the first 50 Dev parts in path order, the prefix
  ``catpart.fitness.speed.collect_files`` takes with ``--limit 50``,
  restricted to the Dev rows of the manifest;
* ``all-dev``: every Dev part, for a full-population A/B (1,381 rows).

Every sample row must be a Dev part of ``manifests/corpus-manifest.csv``
(read with the N-401 wrapper's ``read_dev_manifest``, which refuses held-out
and unsafe paths).  ``--check`` rebuilds the samples and fails on any drift.
A run is only meaningful if the export is deterministic; that is what the
determinism canary (``tests/test_determinism_canary.py``) checks, and a
HEAD-vs-HEAD run must show 0 gained and 0 lost.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

from run_exact_step_n401_dev import (  # noqa: E402
    PreflightError,
    read_dev_manifest,
    verify_payloads,
)

SIDE_SCRIPT = ROOT / "scripts" / "agents" / "ab_side.py"
SAMPLES_DIR = Path("docs/evidence/data/ab-samples")
DYN126_CSV = Path("docs/evidence/data/dyn-126-sample-parts.csv")
SAMPLE_COLUMNS = ["sha256", "local_path"]
MANIFEST_COLUMNS = ["sha256", "kind", "split", "local_path", "size_bytes"]
OUT_COLUMNS = [
    "sha256", "base_status", "head_status", "change", "level", "base_detail", "head_detail",
]
LEVELS = {"l2": ("l2",), "exact": ("exact",), "both": ("l2", "exact")}
PASS = {"l2": "pass", "exact": "exact_ok"}
CHANGES = ("same", "gained", "lost", "changed", "missing")
ROW_PREFIX = "AB-ROW "
INPUT_DIR = "ab-run-input"
VM_CORPUS = "$HOME/dev/catpart-corpus"
VM_JOBS = 24
SPEED_SAMPLE_SIZE = 50


class ABError(RuntimeError):
    """A usage or preflight failure (exit 2)."""


# --- samples ----------------------------------------------------------------


def _dyn126(population: str):
    def build(root: Path, dev: list[dict[str, str]]) -> list[dict[str, str]]:
        with (root / DYN126_CSV).open(newline="", encoding="utf-8") as handle:
            rows = [r for r in csv.DictReader(handle) if r["population"] == population]
        return [{"sha256": r["sha256"], "local_path": r["rel_path"]} for r in rows]
    return build


def _speed_prefix(root: Path, dev: list[dict[str, str]]) -> list[dict[str, str]]:
    # collect_files sorts Path objects; keep that order, Dev rows only.
    ordered = sorted(dev, key=lambda r: Path(r["local_path"]))[:SPEED_SAMPLE_SIZE]
    return [{"sha256": r["sha256"], "local_path": r["local_path"]} for r in ordered]


def _all_dev(root: Path, dev: list[dict[str, str]]) -> list[dict[str, str]]:
    return [{"sha256": r["sha256"], "local_path": r["local_path"]} for r in dev]


SAMPLES = {
    "dyn126-regression-200": (_dyn126("regression_exact_ok"), 200),
    "dyn126-ncs-100": (_dyn126("cohort_no_closed_shell"), 100),
    "speed-timing-50": (_speed_prefix, SPEED_SAMPLE_SIZE),
    # The whole Dev split: full-population A/Bs (e.g. an L2 no-loss gate).
    "all-dev": (_all_dev, 1381),
}


def dev_manifest(root: Path = ROOT) -> list[dict[str, str]]:
    try:
        return read_dev_manifest(root / "manifests" / "corpus-manifest.csv")
    except PreflightError as exc:
        raise ABError(str(exc)) from exc


def build_sample(name: str, root: Path, dev: list[dict[str, str]]) -> list[dict[str, str]]:
    build, size = SAMPLES[name]
    rows = build(root, dev)
    if len(rows) != size or len({r["sha256"] for r in rows}) != size:
        raise ABError(f"sample {name}: expected {size} distinct parts, built {len(rows)}")
    return rows


def sample_text(rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=SAMPLE_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def load_sample(name: str, root: Path = ROOT) -> list[dict[str, str]]:
    path = root / SAMPLES_DIR / f"{name}.csv"
    if name not in SAMPLES or not path.is_file():
        raise ABError(f"unknown sample {name!r}; committed: {sorted(SAMPLES)}")
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def manifest_rows(sample: list[dict[str, str]], dev: list[dict[str, str]]) -> list[dict[str, str]]:
    """The sample's manifest rows; every part must be a Dev part, same path."""
    by_sha = {r["sha256"]: r for r in dev}
    out = []
    for row in sample:
        found = by_sha.get(row["sha256"])
        if found is None or found["local_path"] != row["local_path"]:
            raise ABError(f"not a Dev part of the manifest: {row['sha256']} {row['local_path']}")
        out.append({column: found[column] for column in MANIFEST_COLUMNS})
    return out


def check_samples(root: Path = ROOT) -> list[str]:
    dev = dev_manifest(root)
    problems = []
    for name in SAMPLES:
        path = root / SAMPLES_DIR / f"{name}.csv"
        expected = sample_text(build_sample(name, root, dev))
        if not path.is_file():
            problems.append(f"{path.relative_to(root)}: missing")
        elif path.read_text(encoding="utf-8") != expected:
            problems.append(f"{path.relative_to(root)}: differs from its source")
        else:
            manifest_rows(load_sample(name, root), dev)
    return problems


def write_samples(root: Path = ROOT) -> None:
    dev = dev_manifest(root)
    (root / SAMPLES_DIR).mkdir(parents=True, exist_ok=True)
    for name in SAMPLES:
        text = sample_text(build_sample(name, root, dev))
        (root / SAMPLES_DIR / f"{name}.csv").write_text(text, encoding="utf-8")


# --- sides ------------------------------------------------------------------


@dataclass(frozen=True)
class SideConfig:
    levels: tuple[str, ...]
    runner: str = "local"
    corpus_root: Path | None = None
    jobs: int = os.cpu_count() or 1
    part_timeout_s: float = 300.0
    validator_timeout_s: float | None = None
    occ_python: str | None = None


def write_manifest(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=MANIFEST_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def parse_rows(stdout: str) -> dict[tuple[str, str], dict[str, str]]:
    rows = {}
    for line in stdout.splitlines():
        if line.startswith(ROW_PREFIX):
            row = json.loads(line[len(ROW_PREFIX):])
            rows[(row["sha256"], row["level"])] = row
    return rows


def _side_args(cfg: SideConfig, manifest: str, corpus: str, checkout: str, jobs: int) -> list[str]:
    args = ["run"]
    for level in cfg.levels:
        args += ["--level", level]
    args += [
        "--sample-manifest", manifest,
        "--corpus-root", corpus,
        "--checkout", checkout,
        "--jobs", str(jobs),
        "--part-timeout-s", f"{cfg.part_timeout_s:g}",
    ]
    if cfg.validator_timeout_s is not None:
        args += ["--validator-timeout-s", f"{cfg.validator_timeout_s:g}"]
    if cfg.occ_python:
        args += ["--occ-python", cfg.occ_python]
    return args


def run_side_local(checkout: Path, rows: list[dict[str, str]], cfg: SideConfig) -> str:
    if cfg.corpus_root is None:
        raise ABError("--runner local needs --corpus-root")
    checkout = Path(os.path.abspath(checkout))
    with tempfile.TemporaryDirectory(prefix="ab-side-") as tmp:
        manifest = Path(tmp) / "sample-manifest.csv"
        write_manifest(manifest, rows)
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(
            [str(checkout / "src"), str(checkout / "scripts" / "triage")]
        )
        cmd = [sys.executable, str(SIDE_SCRIPT)] + _side_args(
            cfg, str(manifest), str(Path(cfg.corpus_root).resolve()), str(checkout), cfg.jobs
        )
        proc = subprocess.run(cmd, cwd=checkout, env=env, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise ABError(f"side {checkout.name} failed ({proc.returncode}): {proc.stderr[-2000:]}")
    return proc.stdout


def vm_command(cfg: SideConfig) -> str:
    """The shell command ``cloud-build run`` executes in the side's checkout."""
    marker = "\0corpus"
    side = _side_args(cfg, f"{INPUT_DIR}/sample-manifest.csv", marker, ".", cfg.jobs)
    quoted = " ".join(f'"{VM_CORPUS}"' if a == marker else shlex.quote(a) for a in side)
    return (
        "set -e; test -x .venv/bin/python || uv venv -q -p 3.14 .venv; "
        "PYTHONPATH=src:scripts/triage .venv/bin/python "
        f"{INPUT_DIR}/ab_side.py {quoted}"
    )


def run_side_vm(checkout: Path, rows: list[dict[str, str]], cfg: SideConfig) -> str:
    if shutil.which("cloud-build") is None:
        raise ABError("cloud-build is not on PATH; use --runner local --corpus-root DIR")
    write_manifest(checkout / INPUT_DIR / "sample-manifest.csv", rows)
    shutil.copy2(SIDE_SCRIPT, checkout / INPUT_DIR / "ab_side.py")
    # The VM folder is named after the checkout, and every run calls it
    # catpart-ab-base/head: without the workdir two runs share one folder.
    name = f"{checkout.parent.name}-{checkout.name}"
    proc = subprocess.run(
        ["cloud-build", "run", "--name", name, "--", vm_command(cfg)],
        cwd=checkout, capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise ABError(f"cloud-build run failed ({proc.returncode}): {proc.stderr[-2000:]}")
    return proc.stdout


def run_side(checkout: Path, rows: list[dict[str, str]], cfg: SideConfig) -> dict:
    runner = run_side_local if cfg.runner == "local" else run_side_vm
    return parse_rows(runner(checkout, rows, cfg))


# --- comparison -------------------------------------------------------------


def classify(level: str, base: dict[str, str], head: dict[str, str]) -> str:
    if "missing" in (base["status"], head["status"]):
        return "missing"
    if (base["status"], base["detail"]) == (head["status"], head["detail"]):
        return "same"
    base_ok, head_ok = base["status"] == PASS[level], head["status"] == PASS[level]
    if base_ok and not head_ok:
        return "lost"
    if head_ok and not base_ok:
        return "gained"
    return "changed"


def compare(rows, levels, base_rows, head_rows) -> list[dict[str, str]]:
    absent = {"status": "error", "detail": "no-row"}
    out = []
    for level in levels:
        for row in rows:
            key = (row["sha256"], level)
            base, head = base_rows.get(key, absent), head_rows.get(key, absent)
            out.append({
                "sha256": row["sha256"],
                "base_status": base["status"],
                "head_status": head["status"],
                "change": classify(level, base, head),
                "level": level,
                "base_detail": base["detail"],
                "head_detail": head["detail"],
            })
    return out


def summarize(results: list[dict[str, str]]) -> dict[str, dict[str, int]]:
    summary = {}
    for level in dict.fromkeys(r["level"] for r in results):
        counts = Counter(r["change"] for r in results if r["level"] == level)
        summary[level] = {change: counts.get(change, 0) for change in CHANGES}
    return summary


def write_results(path: Path, results: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUT_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)


def exit_code(summary: dict[str, dict[str, int]]) -> int:
    if any(counts["lost"] for counts in summary.values()):
        return 1
    if any(counts["missing"] for counts in summary.values()):
        return 2
    return 0


def check_side(name: str, rows, levels, side_rows) -> None:
    """Refuse a side that did not run: a part with no result, or only errors.

    Both sides failing the same way would otherwise compare as ``same``.
    """
    for level in levels:
        got = [side_rows.get((row["sha256"], level)) for row in rows]
        ran = [g for g in got if g is None or g["status"] != "missing"]
        no_result = sum(1 for g in ran if g is None or g["detail"] == "no-row")
        if no_result:
            raise ABError(f"{name} side: no {level} result for {no_result} part(s)")
        if ran and all(g["status"] == "error" for g in ran):
            raise ABError(f"{name} side: every {level} part ended in error: {ran[0]['detail']}")


def run_ab(base_checkout: Path, head_checkout: Path, rows, cfg: SideConfig) -> list[dict[str, str]]:
    """Run both checkouts on ``rows`` (manifest rows) and compare them."""
    base_rows = run_side(base_checkout, rows, cfg)
    check_side("base", rows, cfg.levels, base_rows)
    head_rows = run_side(head_checkout, rows, cfg)
    check_side("head", rows, cfg.levels, head_rows)
    return compare(rows, cfg.levels, base_rows, head_rows)


# --- git --------------------------------------------------------------------


def _git(*args: str, cwd: Path = ROOT) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise ABError(f"git {' '.join(args)}: {proc.stderr.strip()}")
    return proc.stdout.strip()


def resolve_commit(ref: str, repo: Path = ROOT) -> str:
    return _git("rev-parse", "--verify", f"{ref}^{{commit}}", cwd=repo)


def add_worktree(repo: Path, sha: str, path: Path) -> None:
    _git("worktree", "add", "--detach", str(path), sha, cwd=repo)


def remove_worktree(repo: Path, path: Path) -> None:
    subprocess.run(
        ["git", "worktree", "remove", "--force", str(path)],
        cwd=repo, capture_output=True, check=False,
    )


# --- CLI --------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Shadow A/B of two commits on a committed sample (N-940).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--check", action="store_true", help="samples match their sources")
    parser.add_argument("--build-samples", action="store_true", help="write the sample CSVs")
    parser.add_argument("--base", help="base commit")
    parser.add_argument("--head", help="head commit")
    parser.add_argument("--sample", choices=sorted(SAMPLES), help="committed sample name")
    parser.add_argument("--level", choices=sorted(LEVELS), default="l2")
    parser.add_argument("--runner", choices=["vm", "local"], default="vm")
    parser.add_argument("--corpus-root", type=Path, help="corpus root (--runner local)")
    parser.add_argument("--jobs", type=int, default=None,
                        help=f"parallel parts/shards per side (vm: {VM_JOBS}, local: CPUs)")
    parser.add_argument("--part-timeout-s", type=float, default=300.0)
    parser.add_argument(
        "--validator-timeout-s",
        type=float,
        default=None,
        help="per-part OCCT validator worker timeout in seconds (default: runner default 60s)",
    )
    parser.add_argument("--occ-python", help="OCCT interpreter for --level exact")
    parser.add_argument("--out-dir", type=Path, default=ROOT / ".runtime" / "ab")
    parser.add_argument("--workdir", type=Path, help="where the worktrees go (default: a temp dir)")
    parser.add_argument("--keep", action="store_true", help="keep the worktrees")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.check:
            problems = check_samples()
            for problem in problems:
                print(problem)
            print(f"ab_run --check: {len(SAMPLES)} samples, {len(problems)} problem(s)")
            return 1 if problems else 0
        if args.build_samples:
            write_samples()
            return 0
        if not (args.base and args.head and args.sample):
            parser.error("--base, --head and --sample are required for a run")
        return _run(args)
    except ABError as exc:
        print(f"ab_run: {exc}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace) -> int:
    base, head = resolve_commit(args.base), resolve_commit(args.head)
    dev = dev_manifest()
    rows = manifest_rows(load_sample(args.sample), dev)
    jobs = args.jobs or (VM_JOBS if args.runner == "vm" else os.cpu_count() or 1)
    cfg = SideConfig(
        levels=LEVELS[args.level],
        runner=args.runner,
        corpus_root=args.corpus_root,
        jobs=jobs,
        part_timeout_s=args.part_timeout_s,
        validator_timeout_s=args.validator_timeout_s,
        occ_python=args.occ_python,
    )
    if args.runner == "local":
        if args.corpus_root is None:
            raise ABError("--runner local needs --corpus-root")
        missing = []
        for row in rows:
            try:
                verify_payloads(args.corpus_root, [row])
            except PreflightError as exc:
                missing.append(str(exc))
        if missing:
            raise ABError(f"{len(missing)} sample file(s) unusable:\n" + "\n".join(missing[:20]))
    workdir = Path(args.workdir or tempfile.mkdtemp(prefix="ab-run-")).resolve()
    sides = {"base": workdir / "catpart-ab-base", "head": workdir / "catpart-ab-head"}
    try:
        add_worktree(ROOT, base, sides["base"])
        add_worktree(ROOT, head, sides["head"])
        results = run_ab(sides["base"], sides["head"], rows, cfg)
    finally:
        if not args.keep:
            for path in sides.values():
                remove_worktree(ROOT, path)
            if args.workdir is None:
                shutil.rmtree(workdir, ignore_errors=True)
    out = args.out_dir / f"ab-{base[:7]}-{head[:7]}-{args.sample}.csv"
    write_results(out, results)
    summary = summarize(results)
    print(json.dumps({"base": base, "head": head, "sample": args.sample,
                      "parts": len(rows), "csv": str(out), "changes": summary}, indent=2))
    return exit_code(summary)


if __name__ == "__main__":
    raise SystemExit(main())
