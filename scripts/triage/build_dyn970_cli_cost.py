#!/usr/bin/env python3
"""Build the dyn-970 CSV and the Result table of its note (issue #798).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-970-cli-cost.csv
* the table between the markers under Result in
  docs/evidence/2027-01-01-dyn-970-cli-cost.md

Run::

    python scripts/triage/build_dyn970_cli_cost.py          # write both
    python scripts/triage/build_dyn970_cli_cost.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn970_cli_cost.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-970-cli-cost.md"
CSV = ROOT / "docs/evidence/data/dyn-970-cli-cost.csv"
BEGIN = "<!-- dyn-970:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-970:result-table:end -->"

DATA = ROOT / "docs/evidence/data"
FIELDS = ("command", "parts", "cpu_s_before", "cpu_s_after", "rss_mb_before", "rss_mb_after",
          "outputs_differ")


def _runs(arm: str) -> list[list[dict[str, str]]]:
    out = []
    for suffix in ("", "-2"):
        with open(DATA / f"dyn-970-{arm}{suffix}.csv", newline="") as fh:
            out.append(list(csv.DictReader(fh)))
    return out


def build() -> list[dict[str, str]]:
    """One row per command over the 12 largest parts, two runs per arm.

    ``cpu_s_*`` is the sum over the parts, averaged over the two runs;
    ``rss_mb_*`` is the highest peak; ``outputs_differ`` counts rows whose exit
    code or output hash is not the one of the first base run.
    """
    before, after = _runs("before"), _runs("after")
    rows = []
    for command in ("properties", "render", "diff"):
        def pick(run):
            return [r for r in run if r["command"] == command]

        base = {r["sha256"]: (r["rc"], r["output_sha16"]) for r in pick(before[0])}
        row = {"command": command, "parts": str(len(base))}
        for arm, runs in (("before", before), ("after", after)):
            total = sum(float(r["cpu_s"]) for run in runs for r in pick(run))
            row[f"cpu_s_{arm}"] = f"{total / len(runs):.1f}"
            row[f"rss_mb_{arm}"] = str(max(int(r["rss_mb"]) for run in runs for r in pick(run)))
        row["outputs_differ"] = str(sum(
            base[r["sha256"]] != (r["rc"], r["output_sha16"])
            for run in before + after for r in pick(run)
        ))
        rows.append(row)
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
    want = {CSV: render_csv(rows), NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-970: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-970: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-970: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
