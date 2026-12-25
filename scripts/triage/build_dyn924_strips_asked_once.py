#!/usr/bin/env python3
"""Build the dyn-924 CSV and the Result table of its note (issue #1294).

``dyn-924-strips-asked-once.csv`` has one row for each Dev part that the change can
reach and that the machine has: the exact parts of dyn-938 with a B-spline, and
the refused ones that stop where the change is. A row says how the part ends in
dyn-938, how the writer ends without the change and with it, the processor time
of both, and if the two STEP files are the same, byte by byte. Run::

    build_dyn924_strips_asked_once.py --emit OUT.csv --source-root DIR --corpus-root DIR
    build_dyn924_strips_asked_once.py --build BEFORE.csv AFTER.csv
    build_dyn924_strips_asked_once.py --check     # the table is the CSV; no corpus

``--emit`` goes on where OUT.csv ends. It reads only Dev rows of the official list.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import signal
import sys
import time
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OFFICIAL = ROOT / "docs/evidence/data/dyn938-dev-parts.csv"
NOTE = ROOT / "docs/evidence/2026-12-25-dyn-924-strips-asked-once.md"
DATA = ROOT / "docs/evidence/data/dyn-924-strips-asked-once.csv"
BEGIN = "<!-- dyn-924:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-924:result-table:end -->"
RUN_FIELDS = ("sha12", "official", "writer", "step_sha256", "writer_s")
FIELDS = ("sha12", "official", "before", "after", "before_s", "after_s", "same_file")
REFUSED = ("shell-wire-unclosed", "unsupported-surface")
#: Processor time, so that the other parts that run beside do not count.
LIMIT_S = 300


class _TooLong(BaseException):
    """Not an Exception, so that no handler of the writer can take it."""


def wanted_parts() -> list[tuple[str, str, str]]:
    """``(sha12, end in dyn-938, path)`` of the parts that the change can reach."""
    with OFFICIAL.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    return [
        (row["sha256"][:12], row["primary_cause"], row["local_path"])
        for row in rows
        if row["primary_cause"] in REFUSED
        or (row["status"] == "exact_ok" and int(row["n_other_surfaces"] or 0) > 0)
    ]


def _use_source(root: str) -> None:
    sys.path[:0] = [f"{root}/src", f"{root}/scripts/triage"]


def _emit_one(job: tuple[str, str, str]) -> list[str]:
    part, official, path = job
    from exact_step_emitter import emit_exact_step

    def stop(*_args: object) -> None:
        raise _TooLong

    signal.signal(signal.SIGPROF, stop)
    digest = ""
    start = time.process_time()
    signal.setitimer(signal.ITIMER_PROF, LIMIT_S)
    try:
        emission = emit_exact_step(Path(path))[0]
        result = emission.refusal or "step"
        if emission.step_text:
            digest = hashlib.sha256(emission.step_text.encode()).hexdigest()
    except _TooLong:
        result = "timeout"
    finally:
        signal.setitimer(signal.ITIMER_PROF, 0)
    return [part, official, result, digest, f"{time.process_time() - start:.1f}"]


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return [
            dict(zip(RUN_FIELDS, row, strict=True)) for row in csv.reader(fh) if row
        ]


def emit(out: Path, source: Path, corpus: Path, workers: int) -> None:
    done = {row["sha12"] for row in _read(out)} if out.is_file() else set()
    jobs = [
        (part, official, str(corpus / path))
        for part, official, path in wanted_parts()
        if part not in done and (corpus / path).is_file()
    ]
    with (
        out.open("a", newline="", encoding="utf-8") as fh,
        Pool(
            workers, _use_source, (str(source.resolve()),), maxtasksperchild=20
        ) as pool,
    ):
        writer = csv.writer(fh, lineterminator="\n")
        for row in pool.imap_unordered(_emit_one, jobs):
            writer.writerow(row)
            fh.flush()


def joined(before: Path, after: Path) -> list[dict[str, str]]:
    """One row for each part that both runs have."""
    old = {row["sha12"]: row for row in _read(before)}
    rows = []
    for new in sorted(_read(after), key=lambda row: row["sha12"]):
        was = old.get(new["sha12"])
        if was is None:
            continue
        same = was["step_sha256"] == new["step_sha256"] != ""
        rows.append(
            {
                "sha12": new["sha12"],
                "official": new["official"],
                "before": was["writer"],
                "after": new["writer"],
                "before_s": was["writer_s"],
                "after_s": new["writer_s"],
                "same_file": "yes" if same else "no",
            }
        )
    return rows


def summary(rows: list[dict[str, str]]) -> str:
    lines = [
        "| end in dyn-938 | parts | STEP file without the change | STEP file with it "
        "| same file, byte by byte | seconds without | seconds with |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for official in ("exact_ok", *REFUSED):
        group = [row for row in rows if row["official"] == official]
        before = sum(row["before"] == "step" for row in group)
        after = sum(row["after"] == "step" for row in group)
        same = sum(row["same_file"] == "yes" for row in group)
        times = [
            f"{sum(float(row[name]) for row in group):,.0f} [derived: sum of {name}]"
            for name in ("before_s", "after_s")
        ]
        lines.append(
            f"| `{official}` | {len(group)} | {before} | {after} | {same} "
            f"| {times[0]} | {times[1]} |"
        )
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    head, begin, rest = note.partition(BEGIN + "\n")
    _, end, tail = rest.partition(END)
    if not begin or not end:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--emit", type=Path, metavar="OUT", help="run the writer, add rows"
    )
    mode.add_argument(
        "--build",
        type=Path,
        nargs=2,
        metavar=("BEFORE", "AFTER"),
        help="write the CSV and the table",
    )
    mode.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    if args.emit:
        if args.corpus_root is None:
            parser.error("--emit needs --corpus-root")
        emit(args.emit, args.source_root, args.corpus_root, args.jobs)
        return 0
    if args.build:
        with DATA.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(joined(*args.build))
    with DATA.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, summary(rows))
    if args.check:
        if want != note:
            print(
                "dyn-924: FAIL, the table of the note is not the CSV", file=sys.stderr
            )
            return 1
        print(f"dyn-924: ok, {len(rows)} row(s)")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-924: {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
