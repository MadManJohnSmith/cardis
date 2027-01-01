#!/usr/bin/env python3
"""Build the dyn-955 CSV and the Result table of its note (issue #872).

One row of the raw file is one process: one part, with the source of one
tree.  The build compares each change with its own parent:

* docs/evidence/data/dyn-955-n461-per-design-speed.csv
* the table between the markers under Result in
  docs/evidence/2027-01-01-dyn-955-n461-per-design-speed.md

Measure (a worktree per commit under TREES, detached)::

    python scripts/triage/build_dyn955_n461_per_design_speed.py --jobs 2 > jobs.txt
    xargs -P 2 -L 1 python scripts/triage/build_dyn955_n461_per_design_speed.py \
        --trees TREES --corpus-root DIR --measure < jobs.txt > raw.csv

Then commit raw.csv as docs/evidence/data/dyn-955-n461-per-design-speed-rows.csv.

Run::

    python scripts/triage/build_dyn955_n461_per_design_speed.py          # write both
    python scripts/triage/build_dyn955_n461_per_design_speed.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn955_n461_per_design_speed.py
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import signal
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-955-n461-per-design-speed.md"
CSV = ROOT / "docs/evidence/data/dyn-955-n461-per-design-speed.csv"
BEGIN = "<!-- dyn-955:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-955:result-table:end -->"

RAW = ROOT / "docs/evidence/data/dyn-955-n461-per-design-speed-rows.csv"
CAP_S = 300
TIMING, SLOW = "speed-timing-50", "dyn-143"
DYN143 = (
    "086a4effaab7",
    "13bb5c0c4961",
    "34aebc45ad63",
    "41e4f9c9cd83",
    "4d1b6c35efc8",
)

#: (design, commit, parent).  The perf commits of #872 on main, oldest first.
#: 81772258 is a fix that changes answers and is not in the list.
CHANGES = (
    ("scan each surface once", "15ebaee4", "e27f415f"),
    ("project each vertex once", "f3e83b71", "15ebaee4"),
    ("remember patch projections", "17c9832a", "f3e83b71"),
    ("write out the cubic patch sum", "97063280", "9030ff19"),
    ("split a spline segment early", "e69c3f4d", "57a4058b"),
    ("proof that no quadric fits", "d281856e", "6296475e"),
    ("exact derivatives", "964e1e6c", "d281856e"),
    ("B-spline jets", "7f5dd99f", "ea9cd6f5"),
)
#: dyn-893 timed out on all five slow parts before the first change of this list
#: and after the fifth, so the slow parts run only from the sixth change on.
SLOW_FROM = 5

FIELDS = (
    "design",
    "commit",
    "sample",
    "parts",
    "timeouts_before",
    "timeouts_after",
    "cpu_s_before",
    "cpu_s_after",
    "same_result",
    "other_result",
)


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def timing_parts(corpus_root: Path) -> dict[str, Path]:
    """sha12 -> file of each Dev part of the sample that matches the manifest."""
    manifest = {r["sha256"]: r for r in _rows(ROOT / "manifests/corpus-manifest.csv")}
    wanted = [
        r["sha256"]
        for r in _rows(ROOT / "docs/evidence/data/ab-samples/speed-timing-50.csv")
    ]
    wanted += [s for s in manifest if s[:12] in DYN143]
    found = {}
    for digest in wanted:
        entry = manifest[digest]
        path = corpus_root / entry["local_path"]
        if (
            entry["split"] == "dev"
            and path.is_file()
            and hashlib.sha256(path.read_bytes()).hexdigest() == digest
        ):
            found[digest[:12]] = path
    return found


def jobs(corpus_root: Path, repeats: int) -> list[tuple[str, str]]:
    parts = timing_parts(corpus_root)
    trees = dict.fromkeys(c for _, after, before in CHANGES for c in (before, after))
    out = [
        (tree, sha)
        for _ in range(repeats)
        for sha in parts
        if sha not in DYN143
        for tree in trees
    ]
    slow = dict.fromkeys(
        c for _, after, before in CHANGES[SLOW_FROM:] for c in (before, after)
    )
    return out + [(tree, sha) for sha in DYN143 if sha in parts for tree in slow]


class _Timeout(BaseException):
    pass


def _stop(_signum, _frame):
    raise _Timeout


def measure(trees: Path, corpus_root: Path, tree: str, sha12: str) -> list[str]:
    root = (trees / tree).resolve()
    sys.path[:0] = [str(root / "src"), str(root / "scripts/triage")]
    import catpart
    import exact_step_emitter

    for module in (catpart, exact_step_emitter):
        if not Path(module.__file__).is_relative_to(root):
            raise SystemExit(f"{module.__file__} is not in {root}")
    path = timing_parts(corpus_root)[sha12]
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
    return [tree, sha12, f"{seconds:.3f}", result, digest]


def build() -> list[dict[str, str]]:
    seen: dict[tuple[str, str], list[tuple[float, str, str]]] = {}
    for r in _rows(RAW):
        seen.setdefault((r["commit"], r["sha12"]), []).append(
            (float(r["cpu_s"]), r["result"], r["step_sha12"])
        )

    def one(tree: str, sha: str) -> tuple[float, str, str]:
        runs = seen[tree, sha]
        if len({run[1:] for run in runs}) != 1:
            raise SystemExit(f"{tree} {sha}: the repeats differ")
        return (statistics.median(run[0] for run in runs), *runs[0][1:])

    out = []
    for design, after, before in CHANGES:
        for sample in (TIMING, SLOW):
            parts = sorted(
                sha
                for tree, sha in seen
                if tree == after and (sha in DYN143) == (sample == SLOW)
            )
            if not parts:
                continue
            old = [one(before, sha) for sha in parts]
            new = [one(after, sha) for sha in parts]
            same = sum(a[1:] == b[1:] for a, b in zip(old, new))
            out.append(
                {
                    "design": design,
                    "commit": after,
                    "sample": sample,
                    "parts": str(len(parts)),
                    "timeouts_before": str(sum(a[1] == "timeout" for a in old)),
                    "timeouts_after": str(sum(b[1] == "timeout" for b in new)),
                    "cpu_s_before": f"{sum(a[0] for a in old):.1f}",
                    "cpu_s_after": f"{sum(b[0] for b in new):.1f}",
                    "same_result": str(same),
                    "other_result": str(len(parts) - same),
                }
            )
    return out


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    lines += ["| " + " | ".join(cell(row[f]) for f in FIELDS) + " |" for row in rows]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument("--jobs", type=int, metavar="REPEATS")
    parser.add_argument("--measure", nargs=2, metavar=("COMMIT", "SHA12"))
    parser.add_argument("--trees", type=Path)
    parser.add_argument("--corpus-root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    if args.jobs:
        for job in jobs(args.corpus_root, args.jobs):
            print(*job)
        return 0
    if args.measure:
        row = measure(args.trees, args.corpus_root, *args.measure)
        csv.writer(sys.stdout, lineterminator="\n").writerow(row)
        return 0
    rows = build()
    want = {
        CSV: render_csv(rows),
        NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows)),
    }
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(
                f"dyn-955: FAIL, out of date (rerun without --check): {', '.join(stale)}",
                file=sys.stderr,
            )
            return 1
        print(f"dyn-955: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(
        f"dyn-955: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
