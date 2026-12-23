#!/usr/bin/env python3
"""Build the dyn-927 CSV and the Result tables of its note (issue #872).

``dyn-927-fit-proof.csv`` has one row per part and set. The set ``sample`` is
60 Dev parts taken at random, run on ``main`` and with the proof of
``_excludes_implicit``: how each run ends, whether the STEP text is the same
byte by byte, and the processor time. The set ``timeout`` is the parts that
pass 300 s in the joined run of the open pull requests, with the proof on a
tree that has the same pull requests. Run::

    build_dyn927_fit_proof.py --emit PART.CATPart ...   # one row per part
    build_dyn927_fit_proof.py --build BASE.csv HEAD.csv TIMEOUT.csv
    build_dyn927_fit_proof.py --check     # the tables are the CSV; no corpus
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import signal
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-23-dyn-927-fit-proof.md"
DATA = ROOT / "docs/evidence/data/dyn-927-fit-proof.csv"
BEGIN = "<!-- dyn-927:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-927:result-table:end -->"
FIELDS = ("set", "sha12", "before", "after", "same_step", "before_s", "after_s")
LIMIT_S = 300


def emit_rows(paths: list[Path]) -> None:
    """Print ``sha12,result,sha of the STEP text,processor seconds``."""
    from exact_step_emitter import emit_exact_step

    def stop(*_args: object) -> None:
        raise TimeoutError

    signal.signal(signal.SIGALRM, stop)
    for path in paths:
        part = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        signal.alarm(LIMIT_S)
        start = time.process_time()
        try:
            export = emit_exact_step(path)[0]
            result = export.refusal or "step"
            text = hashlib.sha256((export.step_text or "").encode()).hexdigest()[:12]
        except TimeoutError:
            result, text = "timeout", "-"
        signal.alarm(0)
        print(f"{part},{result},{text},{time.process_time() - start:.1f}", flush=True)


def _read(path: Path) -> dict[str, list[str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return {row[0]: row[1:] for row in csv.reader(fh) if row}


def part_rows(base: Path, head: Path, timeout: Path) -> list[dict[str, str]]:
    before, after = _read(base), _read(head)
    if before.keys() != after.keys():
        raise SystemExit("dyn-927: the two runs do not have the same parts")
    rows = [
        {
            "set": "sample",
            "sha12": part,
            "before": before[part][0],
            "after": after[part][0],
            "same_step": str(int(before[part][:2] == after[part][:2])),
            "before_s": before[part][2],
            "after_s": after[part][2],
        }
        for part in sorted(before)
    ]
    rows += [
        {
            "set": "timeout",
            "sha12": part,
            "before": "timeout",
            "after": result,
            "same_step": "",
            "before_s": "",
            "after_s": seconds,
        }
        for part, (result, _text, seconds) in sorted(_read(timeout).items())
    ]
    return rows


def summary(rows: list[dict[str, str]]) -> str:
    sample = [row for row in rows if row["set"] == "sample"]
    slow = [row for row in rows if row["set"] == "timeout"]
    base = sum(float(row["before_s"]) for row in sample)
    head = sum(float(row["after_s"]) for row in sample)
    lines = [
        "| 60 parts at random | |",
        "|---|---:|",
        f"| parts | {len(sample)} |",
        f"| same result, and the same STEP text byte by byte | "
        f"{sum(row['same_step'] == '1' for row in sample)} |",
        f"| processor time on `main` | {base:.0f} s |",
        f"| processor time with the proof | {head:.0f} s |",
        "",
        "| parts that pass 300 s in the joined run | with the proof |",
        "|---|---:|",
        f"| parts | {len(slow)} |",
    ]
    counts = Counter(row["after"] for row in slow)
    lines += [f"| `{name}` | {count} |" for name, count in sorted(counts.items())]
    return "\n".join(lines)


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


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
    mode.add_argument("--emit", type=Path, nargs="+", help="run the writer, print rows")
    mode.add_argument("--build", type=Path, nargs=3, help="write the CSV and the tables")
    mode.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.emit:
        emit_rows(args.emit)
        return 0
    if args.build:
        DATA.write_text(render_csv(part_rows(*args.build)), encoding="utf-8")
    with DATA.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, summary(rows))
    if args.check:
        if want != note:
            print("dyn-927: FAIL, the tables of the note are not the CSV", file=sys.stderr)
            return 1
        print(f"dyn-927: ok, {len(rows)} row(s)")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-927: {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
