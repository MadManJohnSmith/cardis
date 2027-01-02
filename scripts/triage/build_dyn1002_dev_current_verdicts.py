#!/usr/bin/env python3
"""Build the dyn-1002 CSV and the Result table of its note (issue #836).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-1002-dev-current-verdicts.csv
* the table between the markers under Result in
  docs/evidence/2027-01-02-dyn-1002-dev-current-verdicts.md

Run::

    python scripts/triage/build_dyn1002_dev_current_verdicts.py          # write both
    python scripts/triage/build_dyn1002_dev_current_verdicts.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn1002_dev_current_verdicts.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-1002-dev-current-verdicts.md"
CSV = ROOT / "docs/evidence/data/dyn-1002-dev-current-verdicts.csv"
BEGIN = "<!-- dyn-1002:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-1002:result-table:end -->"

DATA = ROOT / "docs/evidence/data"
RUNS = DATA / "dyn-1002-runs.csv"
OCCT = DATA / "dyn-1002-occt-check.csv"
OLDER = (DATA / "dyn-971-timeout-reasons.csv", DATA / "dyn-986-four-parts.csv")
FIELDS = ("key", "value")


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def _verdict(row: dict[str, str]) -> str:
    status, refusal = row["status"], row["refusal"]
    if status == "exact_ok":
        if row["emitter_cap_s"] != "300":
            return (
                "exact in a solo rerun, emit 286 s, after a timeout in the loaded run"
            )
        return (
            "exact"
            if row["validator_cap_s"] == "60"
            else "exact only with the validator cap lifted"
        )
    if status == "not-run":
        return "not run: file not available"
    if status == "error":
        return "emitter over 300 s"
    if status == "emitter_refused":
        return "refused: " + refusal
    head = refusal.split(":")[0]
    if head == "worker":
        return "validator gave no verdict at 1500 s"
    return head + " failed"


def build() -> list[dict[str, str]]:
    """One row per count: final verdict per part (the longest validator run wins)."""
    final: dict[str, dict[str, str]] = {}
    in_cap: dict[str, dict[str, str]] = {}
    for r in _rows(RUNS):
        final[r["sha12"]] = r
        if r["emitter_cap_s"] == "300" and r["validator_cap_s"] == "60":
            in_cap[r["sha12"]] = r
    counts: dict[str, int] = {"parts": len(final)}
    for r in final.values():
        key = "verdict: " + _verdict(r)
        counts[key] = counts.get(key, 0) + 1
    exact = {k for k, r in in_cap.items() if r["status"] == "exact_ok"}
    counts["exact within the official caps"] = len(exact)
    findings = _rows(OCCT)
    beyond = {
        r["sha12"]
        for r in findings
        if r["finding"] == "SelfIntersect" and r["shapes"] != "VERTEX+VERTEX"
    }
    counts[
        "exact within the caps with an OCCT self-intersection finding beyond vertex/vertex"
    ] = len(exact & beyond)
    slow = {k for k, r in in_cap.items() if r["status"] == "error"}
    older: dict[str, str] = {}
    for path in OLDER:
        for r in _rows(path):
            older[r["sha12"]] = r.get("verdict") or r.get("status", "")
    for k in slow:
        text = older.get(k, "no record")
        if text.startswith("none"):
            continue
        name = (
            "over 300 s, verdict with the cap raised in dyn-971 or dyn-986: "
            + text.split(":")[0]
        )
        counts[name] = counts.get(name, 0) + 1
    return [{"key": k, "value": str(v)} for k, v in sorted(counts.items())]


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
    args = parser.parse_args(argv)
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
                f"dyn-1002: FAIL, out of date (rerun without --check): {', '.join(stale)}",
                file=sys.stderr,
            )
            return 1
        print(f"dyn-1002: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(
        f"dyn-1002: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
