#!/usr/bin/env python3
"""Build the dyn-920 CSVs and the Result table of its note (#1236).

``--from-run DIR`` writes ``docs/evidence/data/dyn-920-parts.csv`` from the
raw runs: ``DIR/last-check``, ``DIR/edges`` and ``DIR/exact`` hold the JSONL
files of ``exact_step_corpus_run.py`` after the change.  The run before it is
the official one, ``dyn890-dev-parts.csv``.

Outputs: ``docs/evidence/data/dyn-920-wire-direction.csv`` and the table
between the markers under Result in the note.

Run::

    python scripts/triage/build_dyn920_wire_direction.py --from-run DIR
    python scripts/triage/build_dyn920_wire_direction.py          # write both outputs
    python scripts/triage/build_dyn920_wire_direction.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-920-wire-direction.md"
PARTS = DATA / "dyn-920-parts.csv"
CSV = DATA / "dyn-920-wire-direction.csv"
OFFICIAL = DATA / "dyn890-dev-parts.csv"
BEGIN = "<!-- dyn-920:result-table:begin (written by the builder from the CSVs; do not edit) -->"
END = "<!-- dyn-920:result-table:end -->"
SAMPLES = {
    "last-check": "STEP written, last check failed",
    "edges": "edge-spline-exceeded",
    "exact": "exact in dyn-890",
}
FIELDS = ("sha12", "sample", "before_status", "before_cause", "after_status", "after_cause", "change")


def _read(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _text(fields: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _cause(status: str, text: str) -> str:
    return "" if status == "exact_ok" else text.split(":", 1)[0]


def _change(before: str, after: str) -> str:
    if before == after:
        return "same"
    if after == "exact_ok":
        return "gained"
    return "lost" if before == "exact_ok" else "changed"


def from_run(run: Path) -> None:
    official = {r["sha256"][:12]: r for r in _read(OFFICIAL)}
    parts = []
    for name, sample in SAMPLES.items():
        after = {}
        for path in sorted((run / name).glob("p*.jsonl")):
            for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
                after[row["part_id"][:12]] = (row["status"], _cause(row["status"], row["refusal"] or ""))
        for sha, (status, cause) in sorted(after.items()):
            if cause == "export-failed":
                continue  # the public file changed, so this machine does not have the part
            old = official[sha]
            was = _cause(old["status"], old["refusal"] or old["primary_cause"])
            values = (sha, sample, old["status"], was, status, cause, _change(old["status"], status))
            parts.append(dict(zip(FIELDS, values)))
    PARTS.write_text(_text(FIELDS, parts), encoding="utf-8")


def build() -> list[dict[str, str]]:
    parts = _read(PARTS)
    out = []
    for sample in SAMPLES.values():
        rows = [p for p in parts if p["sample"] == sample]
        out += [
            (f"parts, {sample}", len(rows)),
            (f"exact_ok before, {sample}", sum(p["before_status"] == "exact_ok" for p in rows)),
            (f"exact_ok after, {sample}", sum(p["after_status"] == "exact_ok" for p in rows)),
        ]
    return [{"key": key, "value": str(value)} for key, value in out]


def note_text(note: str, rows: list[dict[str, str]]) -> str:
    table = "\n".join(["| key | value |", "|---|---|"] + [f"| {r['key']} | {r['value']} |" for r in rows])
    head, rest = note.split(BEGIN, 1)
    return f"{head}{BEGIN}\n{table}\n{END}{rest.split(END, 1)[1]}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the dyn-920 CSVs and note table")
    parser.add_argument("--from-run", type=Path, help="directory with the raw runs")
    parser.add_argument("--check", action="store_true", help="compare with the committed files, write nothing")
    args = parser.parse_args(argv)
    if args.from_run:
        from_run(args.from_run)
    rows = build()
    want = {CSV: _text(("key", "value"), rows), NOTE: note_text(NOTE.read_text(encoding="utf-8"), rows)}
    if args.check:
        stale = [p.name for p, text in want.items() if not p.exists() or p.read_text(encoding="utf-8") != text]
        print(f"dyn-920: {'stale: ' + ', '.join(stale) if stale else f'ok, {len(rows)} row(s)'}")
        return 1 if stale else 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-920: wrote {CSV.name} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
