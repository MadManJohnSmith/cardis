#!/usr/bin/env python3
"""Time the exact emitter before and after the B-spline projection changes (N-461, #872).

Three samples: the five parts of dyn-143, the Dev parts that ended in the 300 s
timeout in dyn-882, and the 50 parts of ``speed-timing-50.csv``.

One process measures one part with the source of one tree, so two trees never
share a module or a cache::

    python scripts/triage/n461_bspline_projection_speed.py --jobs 2 > jobs.txt
    xargs -P 8 -L 1 python scripts/triage/n461_bspline_projection_speed.py \\
        --corpus-root DIR --base BASE_TREE --head HEAD_TREE --measure < jobs.txt > rows.csv
    python scripts/triage/n461_bspline_projection_speed.py \\
        --build docs/evidence/data/dyn-893-n461-timing-rows.csv
    python scripts/triage/n461_bspline_projection_speed.py --check    # no corpus

``--build`` keeps the median CPU time of the repeats and writes the CSV and the
table of the note.  ``--check`` compares the table with the CSV.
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
OUT = DATA / "dyn-893-n461-bspline-projection-speed.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-893-n-461-bspline-projection-speed.md"
BEGIN = "<!-- dyn-893:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-893:result-table:end -->"

DYN143 = ("086a4effaab7", "13bb5c0c4961", "34aebc45ad63", "41e4f9c9cd83", "4d1b6c35efc8")
SAMPLES = ("dyn-143", "timeouts", "speed-timing-50")
ARMS = ("base", "head")
CAP_S = 300
#: Refused parts that write a STEP file at head.  The commits between the two
#: trees also hold rules that give new answers, not only faster code.
REFUSED_BEFORE = {
    "1a81ce1bc194": "edge-spline-exceeded",
    "42f48ec172b3": "corner-refit-shift-exceeded",
    "b03ad04a6ec3": "edge-spline-exceeded",
}
FIELDS = (
    "sample",
    "sha12",
    *(f"{arm}_{field}" for field in ("cpu_s", "result", "step_sha12") for arm in ARMS),
)


def _rows(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def sample_parts() -> dict[str, str]:
    """sha12 -> sample; a part of two samples keeps the first one."""
    parts = dict.fromkeys(DYN143, SAMPLES[0])
    for row in _rows(DATA / "dyn-882-n429-parts.csv"):
        if row["after_cause"] == "timeout":
            parts.setdefault(row["sha12"], SAMPLES[1])
    for row in _rows(DATA / "ab-samples/speed-timing-50.csv"):
        parts.setdefault(row["sha256"][:12], SAMPLES[2])
    return parts


class _Timeout(BaseException):
    pass


def _stop(_signum, _frame):
    raise _Timeout


def measure(tree: Path, corpus_root: Path, arm: str, sha12: str) -> list[str]:
    sys.path[:0] = [str(tree / "src"), str(tree / "scripts/triage")]
    import exact_step_emitter

    if not Path(exact_step_emitter.__file__).is_relative_to(tree):
        raise SystemExit(f"{exact_step_emitter.__file__} is not in {tree}")
    (row,) = (
        r
        for r in _rows(ROOT / "manifests/corpus-manifest.csv")
        if r["sha256"].startswith(sha12) and r["split"] == "dev"
    )
    path = corpus_root / row["local_path"]
    if not path.is_file():
        raise SystemExit(f"{sha12} is not under {corpus_root}")
    step = ""
    signal.signal(signal.SIGALRM, _stop)
    signal.alarm(CAP_S)
    start = time.process_time()
    try:
        export = exact_step_emitter.emit_exact_step(path)[0]
        result, step = export.refusal or "step", export.step_text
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
    for sha12, sample in sample_parts().items():
        row = {"sample": sample, "sha12": sha12}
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


def table(rows: list[dict]) -> str:
    lines = [
        "| Sample | Parts | Timeouts before | Timeouts after | CPU s before | CPU s after"
        " | Same result | Other result |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for sample in SAMPLES:
        part = [row for row in rows if row["sample"] == sample]
        same = sum(
            row["base_result"] == row["head_result"]
            and row["base_step_sha12"] == row["head_step_sha12"]
            for row in part
        )
        cells = [
            len(part),
            *(sum(row[f"{arm}_result"] == "timeout" for row in part) for arm in ARMS),
            *(
                f"{sum(float(row[f'{arm}_cpu_s']) for row in part):.0f}"
                f" [derived: sum of {arm}_cpu_s]"
                for arm in ARMS
            ),
            same,
            f"{len(part) - same} [derived: {len(part)} - {same}]",
        ]
        lines.append(f"| `{sample}` | " + " | ".join(map(str, cells)) + " |")
    return "\n".join(lines)


def check(rows: list[dict]) -> list[str]:
    """Only a timeout, or a named refusal that became a STEP file, may change."""
    problems = []
    if {row["sha12"]: row["sample"] for row in rows} != sample_parts():
        problems.append("the CSV does not hold the parts of the three samples")
    for row in rows:
        before = (row["base_result"], row["base_step_sha12"])
        after = (row["head_result"], row["head_step_sha12"])
        gained = before[0] == REFUSED_BEFORE.get(row["sha12"]) and after[0] == "step"
        if before != after and row["base_result"] != "timeout" and not gained:
            problems.append(f"{row['sha12']}: {before} became {after}")
    return problems


def _splice(text: str, body: str) -> str:
    head, rest = text.split(BEGIN)
    return f"{head}{BEGIN}\n{body}\n{END}{rest.split(END)[1]}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--head", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--jobs", type=int, metavar="REPEATS")
    mode.add_argument("--measure", nargs=2, metavar=("ARM", "SHA12"))
    mode.add_argument("--build", type=Path, metavar="ROWS")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()

    if args.jobs:
        for sha12, sample in sample_parts().items():
            for _ in range(args.jobs if sample == SAMPLES[2] else 1):
                for arm in ARMS:
                    print(arm, sha12)
        return 0
    if args.measure:
        arm, sha12 = args.measure
        tree = {"base": args.base, "head": args.head}[arm].resolve()
        csv.writer(sys.stdout, lineterminator="\n").writerow(
            measure(tree, args.corpus_root, arm, sha12)
        )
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
    problems = check(rows)
    note = NOTE.read_text(encoding="utf-8")
    if _splice(note, table(rows)) != note:
        problems.append("the table of the note is not the one of the CSV")
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print(f"dyn-893: ok, {len(rows)} parts")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
