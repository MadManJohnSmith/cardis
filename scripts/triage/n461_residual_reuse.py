#!/usr/bin/env python3
"""Time the reuse of the current residuals in the numeric Jacobian (#872).

The fits with no exact derivatives go through ``_numeric_jacobian_generic``,
which evaluates the residuals at ``params`` again although the solver already
has them.  The ``reuse`` arm passes them in.  The change is not in ``src/``:
``--patch`` writes it into a copy of the tree::

    git worktree add /tmp/reuse HEAD
    python scripts/triage/n461_residual_reuse.py --patch /tmp/reuse
    python scripts/triage/n461_residual_reuse.py --corpus-root DIR --jobs 2 > jobs.txt
    xargs -P 3 -L 1 python scripts/triage/n461_residual_reuse.py \
        --corpus-root DIR --base . --reuse /tmp/reuse --measure < jobs.txt > rows.csv
    python scripts/triage/n461_residual_reuse.py --build rows.csv
    python scripts/triage/n461_residual_reuse.py --check    # no corpus

The sample is the Dev parts of ``speed-timing-50.csv`` that ``--corpus-root``
holds with the digest of the manifest.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import signal
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
OUT = DATA / "dyn-946-residual-reuse.csv"
NOTE = ROOT / "docs/evidence/2026-12-31-dyn-946-residual-reuse.md"
BEGIN = "<!-- dyn-946:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-946:result-table:end -->"
ARMS = ("base", "reuse")
CAP_S = 300
FIELDS = ("sha12",) + tuple(
    f"{arm}_{name}" for arm in ARMS for name in ("cpu_s", "result", "step_sha12")
)
EDITS = (
    (
        "    steps: list[float],\n) -> tuple[list[list[float]], list[float]] | None:\n"
        '    """Central-difference Jacobian of a scalar residual vector."""\n\n'
        "    base = residual_fn(params)\n",
        "    steps: list[float],\n    base: list[float] | None = None,\n"
        ") -> tuple[list[list[float]], list[float]] | None:\n"
        '    """Central-difference Jacobian of a scalar residual vector."""\n\n'
        "    if base is None:\n        base = residual_fn(params)\n",
    ),
    (
        "_numeric_jacobian_generic(residual_fn, params, steps)\n",
        "_numeric_jacobian_generic(residual_fn, params, steps, residuals)\n",
    ),
)


def _rows(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def patch(tree: Path) -> None:
    path = tree / "src/catpart/brep/surface_fit.py"
    text = path.read_text(encoding="utf-8")
    for old, new in EDITS:
        if text.count(old) != 1:
            raise SystemExit(f"{path}: the code to change is not there once")
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")


def parts(corpus_root: Path) -> dict[str, Path]:
    """sha12 -> file, for the Dev parts of the sample that match the manifest."""
    manifest = {r["sha256"]: r for r in _rows(ROOT / "manifests/corpus-manifest.csv")}
    found = {}
    for row in _rows(DATA / "ab-samples/speed-timing-50.csv"):
        entry = manifest[row["sha256"]]
        path = corpus_root / entry["local_path"]
        if (
            entry["split"] == "dev"
            and path.is_file()
            and hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"]
        ):
            found[row["sha256"][:12]] = path
    return found


class _Timeout(BaseException):
    pass


def _stop(_signum, _frame):
    raise _Timeout


def measure(tree: Path, path: Path, arm: str, sha12: str) -> list[str]:
    sys.path[:0] = [str(tree / "src"), str(tree / "scripts/triage")]
    import exact_step_emitter

    if not Path(exact_step_emitter.__file__).is_relative_to(tree):
        raise SystemExit(f"{exact_step_emitter.__file__} is not in {tree}")
    step = ""
    signal.signal(signal.SIGALRM, _stop)
    signal.alarm(CAP_S)
    start = time.process_time()
    try:
        export = exact_step_emitter.emit_exact_step(path)[0]
        result, step = "refusal" if export.refusal else "step", export.step_text
    except _Timeout:
        result = "timeout"
    except Exception as error:  # noqa: BLE001 - one bad part must not stop the run
        result = f"error:{type(error).__name__}"
    seconds = time.process_time() - start
    signal.alarm(0)
    digest = hashlib.sha256(step.encode()).hexdigest()[:12] if step else ""
    return [arm, sha12, f"{seconds:.3f}", result, digest]


def build(raw: Path) -> list[dict]:
    seen = collections.defaultdict(list)
    with raw.open(newline="", encoding="utf-8") as handle:
        for arm, sha12, seconds, result, digest in csv.reader(handle):
            seen[sha12, arm].append((float(seconds), result, digest))
    rows = []
    for sha12 in sorted({key[0] for key in seen}):
        row = {"sha12": sha12}
        for arm in ARMS:
            runs = seen[sha12, arm]
            answers = {run[1:] for run in runs}
            if len(answers) != 1:
                raise SystemExit(f"{sha12} {arm}: {len(answers)} different results")
            ((result, digest),) = answers
            row[f"{arm}_cpu_s"] = f"{statistics.median(run[0] for run in runs):.2f}"
            row[f"{arm}_result"], row[f"{arm}_step_sha12"] = result, digest
        rows.append(row)
    return rows


def _same(row: dict) -> bool:
    return all(row[f"base_{n}"] == row[f"reuse_{n}"] for n in ("result", "step_sha12"))


def table(rows: list[dict]) -> str:
    same = sum(map(_same, rows))
    totals = [
        f"{sum(float(r[f'{arm}_cpu_s']) for r in rows):.1f} [derived: sum of {arm}_cpu_s]"
        for arm in ARMS
    ]
    return "\n".join(
        (
            "| Parts | CPU s base | CPU s reuse | Same result | Other result |",
            "|---:|---:|---:|---:|---:|",
            f"| {len(rows)} | {totals[0]} | {totals[1]} | {same} |"
            f" {len(rows) - same} [derived: {len(rows)} - {same}] |",
        )
    )


def _splice(text: str, body: str) -> str:
    head, rest = text.split(BEGIN)
    return f"{head}{BEGIN}\n{body}\n{END}{rest.split(END)[1]}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--reuse", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--patch", type=Path, metavar="TREE")
    mode.add_argument("--jobs", type=int, metavar="REPEATS")
    mode.add_argument("--measure", nargs=2, metavar=("ARM", "SHA12"))
    mode.add_argument("--build", type=Path, metavar="ROWS")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()

    if args.patch:
        patch(args.patch)
        return 0
    if args.jobs:
        for sha12 in parts(args.corpus_root):
            for _ in range(args.jobs):
                for arm in ARMS:
                    print(arm, sha12)
        return 0
    if args.measure:
        arm, sha12 = args.measure
        tree = {"base": args.base, "reuse": args.reuse}[arm].resolve()
        row = measure(tree, parts(args.corpus_root)[sha12], arm, sha12)
        csv.writer(sys.stdout, lineterminator="\n").writerow(row)
        return 0
    if args.build:
        rows = build(args.build)
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        OUT.write_text(buffer.getvalue(), encoding="utf-8")
        NOTE.write_text(_splice(NOTE.read_text(encoding="utf-8"), table(rows)), encoding="utf-8")
    rows = _rows(OUT)
    problems = [f"{r['sha12']}: the two arms differ" for r in rows if not _same(r)]
    note = NOTE.read_text(encoding="utf-8")
    if _splice(note, table(rows)) != note:
        problems.append("the table of the note is not the one of the CSV")
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print(f"dyn-946: ok, {len(rows)} parts")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
