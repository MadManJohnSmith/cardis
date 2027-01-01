#!/usr/bin/env python3
"""Build the dyn-971 CSV and the Result table of its note (issue #871).

Reads the committed per-part runs CSV and classes each part that passed the
300 s emitter cap.

    python scripts/triage/build_dyn971_timeout_reasons.py          # write both
    python scripts/triage/build_dyn971_timeout_reasons.py --check  # compare only
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "docs/evidence/data/dyn-971-timeout-runs.csv"
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-971-timeout-reasons.md"
CSV = ROOT / "docs/evidence/data/dyn-971-timeout-reasons.csv"
BEGIN = "<!-- dyn-971:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-971:result-table:end -->"
FIELDS = ("sha12", "time_goes_to", "share_pct", "default_cap_s", "raised_cap_s", "finishes_within_1800s", "wall_s", "verdict")


def build() -> list[dict[str, str]]:
    rows = []
    with RUNS.open(newline="") as f:
        for r in csv.DictReader(f):
            if r["over_300_s"] != "yes":
                continue
            if int(r["resplit_pct"]) >= 50:
                where, share = "decoded-guided resplit (spline projection)", r["resplit_pct"]
            elif r["top_self"].startswith("stored_solid.py:"):
                where, share = "stored-solid face distance", ""
            else:
                where, share = "spline projection, several stages", r["spline_nearest_pct"]
            done = not r["long_detail"].startswith("timeout:")
            verdict = r["long_detail"].split(" (")[0] if done else "none: still running at 1800 s"
            rows.append(dict(sha12=r["sha12"], time_goes_to=where, share_pct=share,
                             default_cap_s="300", raised_cap_s="1800",
                             finishes_within_1800s="yes" if done else "no",
                             wall_s=r["long_wall_s"], verdict=verdict))
    return rows


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    lines = ["| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    lines += ["| " + " | ".join(row[f].replace("|", "\\|") for f in FIELDS) + " |" for row in rows]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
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
    note = NOTE.read_text(encoding="utf-8")
    outputs = {CSV: render_csv(rows), NOTE: splice(note, render_table(rows))}
    if args.check:
        stale = [p.name for p, t in outputs.items() if not p.exists() or p.read_text(encoding="utf-8") != t]
        if stale:
            print(f"dyn-971: FAIL, out of date: {', '.join(stale)}", file=sys.stderr)
            return 1
    else:
        for path, text in outputs.items():
            path.write_text(text, encoding="utf-8")
    print(f"dyn-971: ok, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
