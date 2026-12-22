#!/usr/bin/env python3
"""Build the dyn-859 CSV and the Result table of its note (issue #883).

Joins the 2026-12-07 Issue #83 verdict with the N-502 rerun:

* docs/evidence/data/issue83-verdict-per-step.csv (2026-12-07, committed)
* docs/evidence/data/n502-issue83-rerun-per-step.csv (rerun)
* docs/evidence/data/n502-issue83-rerun-matched-faces.csv (rerun pairs + distances)

and writes

* docs/evidence/data/dyn-859-n502-issue83-rerun.csv
* the table between the markers under Result in
  docs/evidence/2026-12-21-dyn-859-n502-issue83-rerun.md

The p95 is the nearest-rank 95th percentile of the per-face surface
distance over every credited oracle face of a STEP (strict pairs and
half-cylinder credits), the same ``compare_surfaces`` distance the
matcher's tolerance band gates.

Run::

    python scripts/triage/build_dyn859_n502_issue83_rerun.py
    python scripts/triage/build_dyn859_n502_issue83_rerun.py --check
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-21-dyn-859-n502-issue83-rerun.md"
CSV = ROOT / "docs/evidence/data/dyn-859-n502-issue83-rerun.csv"
DATA = ROOT / "docs/evidence/data"
OLD = DATA / "issue83-verdict-per-step.csv"
NEW = DATA / "n502-issue83-rerun-per-step.csv"
MATCHED = DATA / "n502-issue83-rerun-matched-faces.csv"
BEGIN = "<!-- dyn-859:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-859:result-table:end -->"

FIELDS = (
    "step_file",
    "oracle_faces",
    "matched_2026_12_07",
    "pct_2026_12_07",
    "matched_rerun",
    "matched_delta",
    "pct_rerun",
    "pct_delta",
    "distance_faces",
    "p95_distance_mm",
    "max_distance_mm",
    "issue83_step_rerun",
)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def p95(values: list[float]) -> float:
    """Nearest-rank 95th percentile (deterministic, no interpolation)."""
    if not values:
        return math.nan
    ordered = sorted(values)
    rank = max(1, math.ceil(0.95 * len(ordered)))
    return ordered[rank - 1]


def build() -> list[dict[str, str]]:
    old = {row["step_file"]: row for row in read_csv(OLD)}
    new = {row["step_file"]: row for row in read_csv(NEW)}
    distances: dict[str, list[float]] = {}
    for row in read_csv(MATCHED):
        value = float(row["distance_mm"])
        if math.isfinite(value):
            distances.setdefault(row["step_file"], []).append(value)
    rows: list[dict[str, str]] = []
    total_old = total_new = total_faces = 0
    total_distances: list[float] = []
    for step in new:
        old_row = old.get(step, {})
        new_row = new[step]
        faces = int(new_row["oracle_faces_total"])
        matched_old = int(old_row.get("faces_matched_halfcyl") or 0)
        matched_new = int(new_row["faces_matched_halfcyl"])
        values = distances.get(step, [])
        total_old += matched_old
        total_new += matched_new
        total_faces += faces
        total_distances.extend(values)
        rows.append(
            {
                "step_file": step,
                "oracle_faces": str(faces),
                "matched_2026_12_07": str(matched_old),
                "pct_2026_12_07": old_row.get("pct_faces_halfcyl", ""),
                "matched_rerun": str(matched_new),
        "matched_delta": str(matched_new - matched_old),
                "pct_rerun": new_row["pct_faces_halfcyl"],
                "pct_delta": f"{100.0 * matched_new / faces - 100.0 * matched_old / faces:.9g}" if faces else "",
                "distance_faces": str(len(values)),
                "p95_distance_mm": f"{p95(values):.9g}" if values else "",
                "max_distance_mm": f"{max(values):.9g}" if values else "",
                "issue83_step_rerun": new_row["issue83_step_halfcyl"],
            }
        )
    rows.append(
        {
            "step_file": "TOTAL",
            "oracle_faces": str(total_faces),
            "matched_2026_12_07": str(total_old),
            "pct_2026_12_07": f"{100.0 * total_old / total_faces:.9g}" if total_faces else "",
            "matched_rerun": str(total_new),
            "matched_delta": str(total_new - total_old),
            "pct_rerun": f"{100.0 * total_new / total_faces:.9g}" if total_faces else "",
            "pct_delta": f"{100.0 * (total_new - total_old) / total_faces:.9g}" if total_faces else "",
            "distance_faces": str(len(total_distances)),
            "p95_distance_mm": f"{p95(total_distances):.9g}" if total_distances else "",
            "max_distance_mm": f"{max(total_distances):.9g}" if total_distances else "",
            "issue83_step_rerun": str(sum(int(row["issue83_step_rerun"]) for row in rows)),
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
            print(f"dyn-859: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-859: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-859: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
