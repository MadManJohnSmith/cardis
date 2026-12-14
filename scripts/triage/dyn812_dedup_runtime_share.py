#!/usr/bin/env python3
"""dyn-812: the runtime share of the stage-15 unordered dedup (N-620, #906, parent #80).

The laws registry says ``_apply_unordered_dedup`` is invoked on 1,064 parts
and changes none (0 drops, 0 declines).  This harness times the fitness
sweep (``python -m catpart.fitness.speed sweep``) on a 100-part Dev sample
with and without that call, in both engines, and writes the raw timings.

Subcommands:

``select --corpus-root DIR``
    Walk the manifest's Dev parts (``split == dev``, ``kind == part``) in
    ascending sha256 order, export each in-process with a counter around
    ``composite._apply_unordered_dedup``, and stop at the 100th part on
    which the dedup is invoked.  Writes ``dyn-812-dedup-sample.csv`` (every
    probed part, ``in_sample`` marks the 100).

``run --corpus-root DIR --rust-with BIN --rust-without BIN [--rounds N]``
    Five arms, run as separate ``speed sweep`` processes over the sample:
    ``py-with``, ``py-without`` and ``py-timed`` (engine ``python``; the
    toggle is a monkeypatch in the child, ``src/`` is not edited;
    ``py-timed`` wraps the call with ``perf_counter`` to get its direct
    cost), ``rust-with`` and ``rust-without`` (engine ``fast``, i.e. Python
    L1 + the port's ``fidelity-cli`` L2; the two binaries are a normal
    release build and one built with the call commented out, see the
    note).  Round ``r`` runs the arms in an order rotated by ``r``, so with
    5 rounds every arm takes every slot once.  Writes
    ``dyn-812-dedup-runs.csv`` (one row per sweep) and
    ``dyn-812-dedup-parts.csv`` (one row per sweep and part).

no subcommand / ``--check``
    Rebuild ``dyn-812-dedup-summary.csv`` and the note's result table from
    the two committed raw CSVs and check the sample against the manifest
    (Dev only, sha256 order, 100 parts).  Timings are not re-measured:
    a sweep's seconds are not reproducible byte for byte, so the gate
    checks the arithmetic from the committed raw rows, as the dyn-40
    emitter-timeout CSVs are checked.  Corpus-free.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
NOTE = ROOT / "docs" / "evidence" / "2026-12-14-dyn-812-dedup-runtime-share.md"
SAMPLE = DATA / "dyn-812-dedup-sample.csv"
RUNS = DATA / "dyn-812-dedup-runs.csv"
PARTS = DATA / "dyn-812-dedup-parts.csv"
SUMMARY = DATA / "dyn-812-dedup-summary.csv"
BEGIN = "<!-- dyn-812:result-table:begin (written by the harness from the CSVs; do not edit) -->"
END = "<!-- dyn-812:result-table:end -->"

SAMPLE_SIZE = 100
ARMS = ("py-with", "py-without", "py-timed", "rust-with", "rust-without")
ARM_ENGINE = {"py-with": "python", "py-without": "python", "py-timed": "python",
              "rust-with": "fast", "rust-without": "fast"}
SAMPLE_COLUMNS = ("probe_order", "sha256", "dedup_calls", "dedup_dropped", "dedup_declined", "export", "in_sample")
RUN_COLUMNS = (
    "round", "slot", "arm", "engine", "files", "wall_seconds", "l1_seconds", "l2_seconds",
    "dedup_seconds", "outputs_digest", "load1_before", "load1_after", "cpu_count", "commit",
)
PART_COLUMNS = ("round", "arm", "sha12", "l1_ms", "l2_ms", "dedup_ms", "dedup_calls")
SUMMARY_COLUMNS = (
    "arm", "engine", "rounds", "files",
    "total_wall_s_median", "total_wall_s_min", "total_wall_s_max",
    "wall_ms_per_part_median", "wall_ms_per_part_min", "wall_ms_per_part_max",
    "l2_ms_per_part_median", "l2_ms_per_part_min", "l2_ms_per_part_max",
    "dedup_ms_per_part_median", "dedup_ms_per_part_min", "dedup_ms_per_part_max",
    "part_l2_sum_s", "part_l2_sum_excl_heaviest_s", "part_l2_median_ms",
)


def _dev_parts() -> list[dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["kind"] == "part"]
    return sorted(rows, key=lambda r: r["sha256"])


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _write(path: Path, columns, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_render(columns, rows), encoding="utf-8")


def _render(columns, rows) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c, "") for c in columns})
    return buf.getvalue()


# --- select ----------------------------------------------------------------


def select(corpus_root: Path) -> int:
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.geometry import composite
    from catpart.geometry.errors import ExportError
    from catpart.geometry.export import _export_data

    calls = [0]
    original = composite._apply_unordered_dedup

    def counted(*args, **kwargs):
        calls[0] += 1
        return original(*args, **kwargs)

    composite._apply_unordered_dedup = counted
    rows: list[dict[str, str]] = []
    taken = 0
    for order, part in enumerate(_dev_parts(), start=1):
        calls[0] = 0
        dropped = declined = 0
        try:
            summary, _v, _t = _export_data((corpus_root / part["local_path"]).read_bytes())
            comp = summary.get("composite") or {}
            dropped = int(comp.get("unordered_dedup_dropped") or 0)
            declined = int(comp.get("unordered_dedup_declined") or 0)
            outcome = "ok"
        except ExportError as exc:
            outcome = exc.error_class
        invoked = calls[0] > 0
        taken += invoked
        rows.append({
            "probe_order": order, "sha256": part["sha256"], "dedup_calls": calls[0],
            "dedup_dropped": dropped, "dedup_declined": declined, "export": outcome,
            "in_sample": "yes" if invoked else "no",
        })
        if taken == SAMPLE_SIZE:
            break
    _write(SAMPLE, SAMPLE_COLUMNS, rows)
    print(f"dyn-812: probed {len(rows)} Dev parts, {taken} in the sample -> {SAMPLE.relative_to(ROOT)}")
    return 0


# --- run -------------------------------------------------------------------


def _arm_child(arm: str, timing_out: Path | None, speed_args: list[str]) -> int:
    """One sweep process: install the arm's toggle, then ``speed.main``."""
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.fitness import runner, speed
    from catpart.geometry import composite

    original = composite._apply_unordered_dedup
    if arm == "py-without":
        composite._apply_unordered_dedup = lambda triangles, info, points=None, space_offsets=(): triangles
    per_file: dict[str, list[float]] = {}
    if arm == "py-timed":
        current = [""]

        def timed(*args, **kwargs):
            t0 = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                per_file.setdefault(current[0], []).append(time.perf_counter() - t0)

        composite._apply_unordered_dedup = timed
        measure = runner._measure_l2

        def measure_marked(file_path, out_path):
            current[0] = Path(file_path).name
            return measure(file_path, out_path)

        runner._measure_l2 = measure_marked  # speed.engine_seams imports it at call time
    status = speed.main(speed_args)
    if timing_out is not None:
        timing_out.write_text(json.dumps(per_file), encoding="utf-8")
    return status


def _outputs_digest(sweep_csv: Path) -> str:
    from catpart.fitness.speed import COMPARE_FIELDS

    h = hashlib.sha256()
    for row in sorted(_read(sweep_csv), key=lambda r: r["sha256"]):
        h.update(json.dumps([row["sha256"]] + [row[f] for f in COMPARE_FIELDS]).encode())
    return h.hexdigest()[:16]


def run(corpus_root: Path, rust_with: Path, rust_without: Path, rounds: int) -> int:
    sys.path.insert(0, str(ROOT / "src"))
    sample = [r for r in _read(SAMPLE) if r["in_sample"] == "yes"]
    paths = {r["sha256"]: r["local_path"] for r in _dev_parts()}
    commit = subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], cwd=ROOT,
                            capture_output=True, text=True).stdout.strip()
    work = Path(tempfile.mkdtemp(prefix="dyn812-"))
    root = work / "sample"
    root.mkdir()
    for r in sample:  # sha12 names: the sweep's path sort is the sha256 order
        src = corpus_root / paths[r["sha256"]]
        (root / f"{r['sha256'][:12]}.CATPart").symlink_to(src)
        src.read_bytes()  # warm the page cache before round 1
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    run_rows: list[dict] = []
    part_rows: list[dict] = []
    for rnd in range(1, rounds + 1):
        order = ARMS[(rnd - 1) % len(ARMS):] + ARMS[:(rnd - 1) % len(ARMS)]
        for slot, arm in enumerate(order, start=1):
            tag = f"r{rnd}-{arm}"
            sweep_csv, timing = work / f"{tag}.csv", work / f"{tag}.timing.json"
            speed_args = ["sweep", "--root", str(root), "--engine", ARM_ENGINE[arm],
                          "--csv", str(sweep_csv), "--cache", str(work / f"{tag}.cache.jsonl")]
            arm_env = dict(env)
            if arm.startswith("rust"):
                arm_env["CATPART_PORT_BIN"] = str(rust_with if arm == "rust-with" else rust_without)
            load_before = os.getloadavg()[0]
            proc = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), "_arm", arm, str(timing), "--", *speed_args],
                env=arm_env, capture_output=True, text=True,
            )
            load_after = os.getloadavg()[0]
            if proc.returncode != 0:
                sys.stderr.write(proc.stderr)
                raise SystemExit(f"dyn-812: arm {tag} failed")
            summary = json.loads(proc.stdout)
            per_file = json.loads(timing.read_text()) if arm == "py-timed" else {}
            dedup_total = sum(sum(v) for v in per_file.values())
            run_rows.append({
                "round": rnd, "slot": slot, "arm": arm, "engine": ARM_ENGINE[arm],
                "files": summary["files"], "wall_seconds": f"{summary['wall_seconds']:.3f}",
                "l1_seconds": f"{summary['l1_seconds']:.3f}", "l2_seconds": f"{summary['l2_seconds']:.3f}",
                "dedup_seconds": f"{dedup_total:.6f}" if arm == "py-timed" else "",
                "outputs_digest": _outputs_digest(sweep_csv),
                "load1_before": f"{load_before:.2f}", "load1_after": f"{load_after:.2f}",
                "cpu_count": os.cpu_count(), "commit": commit,
            })
            for row in _read(sweep_csv):
                name = Path(row["path"]).name
                calls = per_file.get(name, [])
                part_rows.append({
                    "round": rnd, "arm": arm, "sha12": name[:12],
                    "l1_ms": f"{float(row['l1_seconds']) * 1000:.3f}",
                    "l2_ms": f"{float(row['l2_seconds']) * 1000:.3f}",
                    "dedup_ms": f"{sum(calls) * 1000:.3f}" if arm == "py-timed" else "",
                    "dedup_calls": len(calls) if arm == "py-timed" else "",
                })
            print(f"dyn-812: {tag} wall {summary['wall_seconds']:.2f} s load {load_before:.2f}->{load_after:.2f}",
                  flush=True)
            _write(RUNS, RUN_COLUMNS, run_rows)
            _write(PARTS, PART_COLUMNS, part_rows)
    print(f"dyn-812: machine {platform.processor() or platform.machine()}, {os.cpu_count()} CPUs; scratch {work}")
    return build(check=False)


# --- summary / check -------------------------------------------------------


def _spread(values: list[float]) -> tuple[float, float, float]:
    return statistics.median(values), min(values), max(values)


def _part_medians(parts: list[dict[str, str]], arm: str, field: str = "l2_ms") -> dict[str, float]:
    """Per part, the median over rounds of one arm's ``field``."""
    vals: dict[str, list[float]] = {}
    for p in parts:
        if p["arm"] == arm:
            vals.setdefault(p["sha12"], []).append(float(p[field]))
    return {k: statistics.median(v) for k, v in vals.items()}


def _round_sum(parts: list[dict[str, str]], arm: str, rnd: str, skip: str, field: str = "l2_ms") -> float:
    """One sweep's total ``field`` in ms over every part but ``skip``."""
    return sum(float(p[field]) for p in parts if p["arm"] == arm and p["round"] == rnd and p["sha12"] != skip)


def heaviest_part(parts: list[dict[str, str]]) -> str:
    """The part with the largest median L2 in ``py-with`` (it dominates every total)."""
    med = _part_medians(parts, "py-with")
    return max(med, key=lambda k: (med[k], k))


def summarize(runs: list[dict[str, str]], parts: list[dict[str, str]]) -> list[dict]:
    heavy = heaviest_part(parts)
    out = []
    for arm in ARMS:
        rows = [r for r in runs if r["arm"] == arm]
        files = {int(r["files"]) for r in rows}
        if len(files) != 1:
            raise SystemExit(f"dyn-812: arm {arm} has file counts {sorted(files)}")
        n = files.pop()
        wall = [float(r["wall_seconds"]) for r in rows]
        l2 = [float(r["l2_seconds"]) for r in rows]
        row = {"arm": arm, "engine": ARM_ENGINE[arm], "rounds": len(rows), "files": n}
        for key, vals, scale in (("total_wall_s", wall, 1.0), ("wall_ms_per_part", wall, 1000.0 / n),
                                 ("l2_ms_per_part", l2, 1000.0 / n)):
            med, lo, hi = _spread([v * scale for v in vals])
            row[f"{key}_median"], row[f"{key}_min"], row[f"{key}_max"] = f"{med:.3f}", f"{lo:.3f}", f"{hi:.3f}"
        if arm == "py-timed":
            med, lo, hi = _spread([float(r["dedup_seconds"]) * 1000.0 / n for r in rows])
            row["dedup_ms_per_part_median"] = f"{med:.4f}"
            row["dedup_ms_per_part_min"] = f"{lo:.4f}"
            row["dedup_ms_per_part_max"] = f"{hi:.4f}"
        pm = _part_medians(parts, arm)
        row["part_l2_sum_s"] = f"{sum(pm.values()) / 1000:.3f}"
        row["part_l2_sum_excl_heaviest_s"] = f"{sum(v for k, v in pm.items() if k != heavy) / 1000:.3f}"
        row["part_l2_median_ms"] = f"{statistics.median(pm.values()):.3f}"
        out.append(row)
    return out


def _mmm(row: dict, key: str, fmt: str = ".2f") -> str:
    return (f"{float(row[key + '_median']):{fmt}} "
            f"({float(row[key + '_min']):{fmt}}-{float(row[key + '_max']):{fmt}})")


def render_table(summary: list[dict], runs: list[dict[str, str]], parts: list[dict[str, str]]) -> str:
    by = {r["arm"]: r for r in summary}
    heavy = heaviest_part(parts)
    n = int(summary[0]["files"])
    lines = [
        "Per sweep (from the runs CSV; median over rounds, min-max in brackets):",
        "",
        "| arm | engine | rounds | total wall s | wall ms/part | L2 ms/part |",
        "|---|---|---:|---|---|---|",
    ]
    for r in summary:
        lines.append(
            f"| `{r['arm']}` | `{r['engine']}` | {r['rounds']} | {_mmm(r, 'total_wall_s')} "
            f"| {_mmm(r, 'wall_ms_per_part')} | {_mmm(r, 'l2_ms_per_part')} |"
        )
    lines += [
        "",
        f"Per part (from the parts CSV; each part's L2 is its median over rounds; `{heavy}` is the heaviest part):",
        "",
        f"| arm | sum of part L2 s | sum without `{heavy}` s | median part L2 ms |",
        "|---|---:|---:|---:|",
    ]
    for r in summary:
        lines.append(
            f"| `{r['arm']}` | {float(r['part_l2_sum_s']):.2f} | {float(r['part_l2_sum_excl_heaviest_s']):.2f} "
            f"| {float(r['part_l2_median_ms']):.2f} |"
        )
    lines += [
        "",
        "With minus without:",
        "",
        "| engine | median wall ms/part | sum of part L2, ms/part | same without the heaviest part, ms/part "
        "| per round, paired, without the heaviest part: median (min-max) ms/part |",
        "|---|---:|---:|---:|---|",
    ]
    for engine, w_arm, wo_arm in (("python", "py-with", "py-without"), ("fast (Rust L2)", "rust-with", "rust-without")):
        w, wo = by[w_arm], by[wo_arm]
        dw = float(w["wall_ms_per_part_median"]) - float(wo["wall_ms_per_part_median"])
        ds = (float(w["part_l2_sum_s"]) - float(wo["part_l2_sum_s"])) * 1000 / n
        dx = (float(w["part_l2_sum_excl_heaviest_s"]) - float(wo["part_l2_sum_excl_heaviest_s"])) * 1000 / (n - 1)
        paired = [
            (_round_sum(parts, w_arm, rnd, heavy) - _round_sum(parts, wo_arm, rnd, heavy)) / (n - 1)
            for rnd in sorted({p["round"] for p in parts})
        ]
        lines.append(
            f"| {engine} | {dw:+.2f} ({100 * dw / float(w['wall_ms_per_part_median']):+.1f}%) "
            f"| {ds:+.2f} ({100 * ds * n / 1000 / float(w['part_l2_sum_s']):+.1f}%) "
            f"| {dx:+.2f} ({100 * dx * (n - 1) / 1000 / float(w['part_l2_sum_excl_heaviest_s']):+.1f}%) "
            f"| {statistics.median(paired):+.2f} ({min(paired):+.2f} to {max(paired):+.2f}) |"
        )
    timed = by["py-timed"]
    dedup = _part_medians(parts, "py-timed", "dedup_ms")
    l2 = _part_medians(parts, "py-timed")
    shares = sorted(100 * dedup[k] / l2[k] for k in dedup if l2[k] > 0)
    top = max(dedup, key=lambda k: (dedup[k], k))
    top_share = max(dedup, key=lambda k: (dedup[k] / l2[k] if l2[k] else 0, k))
    excl_rounds = [
        _round_sum(parts, "py-timed", rnd, heavy, "dedup_ms") / (n - 1) for rnd in sorted({p["round"] for p in parts})
    ]
    total_share = 100 * sum(dedup.values()) / sum(l2.values())
    excl_share = 100 * sum(v for k, v in dedup.items() if k != heavy) / sum(v for k, v in l2.items() if k != heavy)
    lines += [
        "",
        "Direct cost inside the call (`py-timed`, `perf_counter` around each call):",
        "",
        "| measure | value |",
        "|---|---:|",
        f"| dedup ms/part over the {n} parts, median over rounds (min-max) | {_mmm(timed, 'dedup_ms_per_part', '.3f')} |",
        f"| dedup share of L2, sum over parts | {total_share:.2f}% |",
        f"| same without `{heavy}` | {excl_share:.2f}% |",
        f"| dedup ms/part without `{heavy}`, per round: median (min-max) "
        f"| {statistics.median(excl_rounds):.3f} ({min(excl_rounds):.3f}-{max(excl_rounds):.3f}) |",
        f"| per-part dedup ms: median / max (`{top}`) | {statistics.median(dedup.values()):.3f} / {dedup[top]:.3f} |",
        f"| per-part share of that part's L2: median / p90 / max (`{top_share}`) "
        f"| {statistics.median(shares):.2f}% / {shares[int(0.9 * (len(shares) - 1))]:.2f}% / {shares[-1]:.2f}% |",
        f"| calls per part (min-max) | {min(int(p['dedup_calls']) for p in parts if p['arm'] == 'py-timed')}-"
        f"{max(int(p['dedup_calls']) for p in parts if p['arm'] == 'py-timed')} |",
    ]
    digests: dict[str, set[str]] = {}
    for r in runs:
        digests.setdefault(r["arm"], set()).add(r["outputs_digest"])
    distinct = sorted(set().union(*digests.values()))
    lines += [
        "",
        f"Outputs: the classification and L2 fields of every sweep hash to {len(distinct)} distinct digest(s) "
        f"over {len(runs)} sweeps ({', '.join(f'`{d}`' for d in distinct)}).",
    ]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def check_sample() -> list[str]:
    problems = []
    dev = _dev_parts()
    rows = _read(SAMPLE)
    if [r["sha256"] for r in rows] != [r["sha256"] for r in dev[: len(rows)]]:
        problems.append("sample is not the sha256-ordered Dev prefix of the manifest")
    if [int(r["probe_order"]) for r in rows] != list(range(1, len(rows) + 1)):
        problems.append("probe_order is not 1..N")
    taken = [r for r in rows if r["in_sample"] == "yes"]
    if len(taken) != SAMPLE_SIZE or rows[-1]["in_sample"] != "yes":
        problems.append(f"sample has {len(taken)} parts (want {SAMPLE_SIZE}, ending on one)")
    if any((int(r["dedup_calls"]) > 0) != (r["in_sample"] == "yes") for r in rows):
        problems.append("in_sample disagrees with dedup_calls")
    want = sorted(r["sha256"][:12] for r in taken)
    for arm in ARMS:
        for rnd in sorted({p["round"] for p in _read(PARTS)}):
            got = sorted(p["sha12"] for p in _read(PARTS) if p["arm"] == arm and p["round"] == rnd)
            if got != want:
                problems.append(f"parts CSV round {rnd} arm {arm} is not the sample")
    return problems


def build(check: bool) -> int:
    runs, parts = _read(RUNS), _read(PARTS)
    problems = check_sample()
    summary = summarize(runs, parts)
    want = {SUMMARY: _render(SUMMARY_COLUMNS, summary),
            NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(summary, runs, parts))}
    if check:
        problems += [f"{p.relative_to(ROOT)} out of date (rerun without --check)"
                     for p, text in want.items() if not p.is_file() or p.read_text(encoding="utf-8") != text]
        if problems:
            print("dyn-812: FAIL: " + "; ".join(problems), file=sys.stderr)
            return 1
        print(f"dyn-812: ok, {len(runs)} sweep(s), {len(parts)} part row(s)")
        return 0
    if problems:
        print("dyn-812: FAIL: " + "; ".join(problems), file=sys.stderr)
        return 1
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-812: wrote {SUMMARY.relative_to(ROOT)} and the note's table")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["_arm"]:
        arm, timing = argv[1], argv[2]
        return _arm_child(arm, Path(timing) if arm == "py-timed" else None, argv[4:])
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", nargs="?", choices=("select", "run"))
    parser.add_argument("--check", action="store_true", help="compare the derived files, write nothing")
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--rust-with", type=Path)
    parser.add_argument("--rust-without", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args(argv)
    if args.command == "select":
        if args.corpus_root is None:
            parser.error("select needs --corpus-root")
        return select(args.corpus_root)
    if args.command == "run":
        if None in (args.corpus_root, args.rust_with, args.rust_without):
            parser.error("run needs --corpus-root, --rust-with and --rust-without")
        return run(args.corpus_root, args.rust_with, args.rust_without, args.rounds)
    return build(check=args.check)


if __name__ == "__main__":
    sys.exit(main())
