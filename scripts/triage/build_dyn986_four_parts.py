#!/usr/bin/env python3
"""Build the dyn-986 CSV and the Result table of its note (issue #871).

Reads the committed runs CSV and keeps one row per part: the run with the
longest validator cap.

    python scripts/triage/build_dyn986_four_parts.py          # write both
    python scripts/triage/build_dyn986_four_parts.py --check  # compare only
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "docs/evidence/data/dyn-986-four-parts-runs.csv"
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-986-four-parts.md"
CSV = ROOT / "docs/evidence/data/dyn-986-four-parts.csv"
BEGIN = "<!-- dyn-986:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-986:result-table:end -->"
FIELDS = ("sha12", "wall_s", "emitter_cap_s", "validator_cap_s", "status", "reason", "emit_s", "validate_s", "n_solids", "n_faces",
          "volume_tol_rel", "metric_emitter_cap_s", "metric_validator_cap_s", "dyn971_cap_s", "time_goes_to", "share_pct")


def build() -> list[dict[str, str]]:
    last: dict[str, dict[str, str]] = {}
    with RUNS.open(newline="") as f:
        for r in csv.DictReader(f):
            if r["sha12"] not in last or int(r["validator_cap_s"]) > int(last[r["sha12"]]["validator_cap_s"]):
                last[r["sha12"]] = r
    rows = []
    for sha, r in sorted(last.items()):
        if int(r["resplit_pct"]) >= 50:
            where, share = "decoded-guided resplit (spline projection)", r["resplit_pct"]
        else:
            where, share = "stored-solid volume tolerance (face boxes and distance)", ""
        reason = r["detail"].split("; stderr")[0] or "none"
        rows.append(dict(sha12=sha, wall_s=r["wall_s"], emitter_cap_s=r["cap_s"],
                         validator_cap_s=r["validator_cap_s"], status=r["status"], reason=reason,
                         time_goes_to=where, share_pct=share,
                         metric_emitter_cap_s="300", metric_validator_cap_s="60", dyn971_cap_s="1800",
                         **{k: r[k] for k in ("emit_s", "validate_s", "n_solids", "n_faces", "volume_tol_rel")}))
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
            print(f"dyn-986: FAIL, out of date: {', '.join(stale)}", file=sys.stderr)
            return 1
    else:
        for path, text in outputs.items():
            path.write_text(text, encoding="utf-8")
    print(f"dyn-986: ok, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
