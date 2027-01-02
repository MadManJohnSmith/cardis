#!/usr/bin/env python3
"""Build the dyn-1012 CSV and the Result table of its note (issue #798).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-1012-name-scan-speed.csv
* the table between the markers under Result in
  docs/evidence/2027-01-02-dyn-1012-name-scan-speed.md

Run::

    python scripts/triage/build_dyn1012_name_scan_speed.py          # write both
    python scripts/triage/build_dyn1012_name_scan_speed.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn1012_name_scan_speed.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-1012-name-scan-speed.md"
CSV = ROOT / "docs/evidence/data/dyn-1012-name-scan-speed.csv"
BEGIN = "<!-- dyn-1012:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-1012:result-table:end -->"

RUNS = ROOT / "docs/evidence/data/dyn-1012-runs.csv"
IDENTITY = ROOT / "docs/evidence/data/dyn-1012-identity.csv"
FIELDS = (
    "check",
    "parts",
    "base_cpu_s",
    "head_cpu_s",
    "base_max_peak_mb",
    "head_max_peak_mb",
    "different_outputs",
)


def build() -> list[dict[str, str]]:
    """One row per command from the runs CSV, and one for the scan digests."""
    with RUNS.open(newline="") as fh:
        runs = list(csv.DictReader(fh))
    rows = []
    for command in ("byte_map", "diff", "describe"):
        mine = [r for r in runs if r["command"] == command]
        rows.append(
            {
                "check": command,
                "parts": str(len(mine)),
                "base_cpu_s": f"{sum(float(r['base_cpu_s']) for r in mine):.2f}",
                "head_cpu_s": f"{sum(float(r['head_cpu_s']) for r in mine):.2f}",
                "base_max_peak_mb": str(max(int(r["base_peak_mb"]) for r in mine)),
                "head_max_peak_mb": str(max(int(r["head_peak_mb"]) for r in mine)),
                "different_outputs": str(
                    sum(r["output_identical"] != "yes" for r in mine)
                ),
            }
        )
    with IDENTITY.open(newline="") as fh:
        digests = list(csv.DictReader(fh))
    rows.append(
        {
            "check": "scan digests",
            "parts": str(len(digests)),
            "base_cpu_s": "",
            "head_cpu_s": "",
            "base_max_peak_mb": "",
            "head_max_peak_mb": "",
            "different_outputs": str(
                sum(r["base_digest"] != r["head_digest"] for r in digests)
            ),
        }
    )
    return rows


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
                f"dyn-1012: FAIL, out of date (rerun without --check): {', '.join(stale)}",
                file=sys.stderr,
            )
            return 1
        print(f"dyn-1012: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(
        f"dyn-1012: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
