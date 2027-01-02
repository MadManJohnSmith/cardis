#!/usr/bin/env python3
"""Build the dyn-1006 CSV and the Result table of its note (issue #1895).

* docs/evidence/data/dyn-1006-edge-rule.csv
* the table between the markers under Result in
  docs/evidence/2027-01-02-dyn-1006-edge-rule.md

Run::

    python scripts/triage/build_dyn1006_edge_rule.py          # write both
    python scripts/triage/build_dyn1006_edge_rule.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn1006_edge_rule.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-1006-edge-rule.md"
CSV = ROOT / "docs/evidence/data/dyn-1006-edge-rule.csv"
BEGIN = "<!-- dyn-1006:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-1006:result-table:end -->"


PARTS = ROOT / "docs/evidence/data/dyn-1006-edge-rule-parts.csv"
FIELDS = ("measure", "parts")
#: ``MAX_EDGE_FACE_DIST_MM`` of ``exact_step_validate.py``.
LIMIT = 1e-3 + 1e-9


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def build() -> list[dict[str, str]]:
    """Counts over the Dev parts that were exact_ok before the rule."""
    parts = _rows(PARTS)
    for part in parts:
        over = float(part["max_edge_face_dist_mm"]) > LIMIT
        if over != (part["after"] == "validation_failed"):
            raise SystemExit(f"{part['sha12']}: verdict does not follow from the distance")
        if part["runner_status"] not in ("not-run", part["after"]):
            raise SystemExit(f"{part['sha12']}: the runner gives another verdict")
    out = [p for p in parts if p["after"] == "validation_failed"]
    published = [p for p in parts if p["published"] == "yes"]
    counts = {
        "exact_ok before the rule": len(parts),
        "exact_ok with the rule": len(parts) - len(out),
        "taken out by the rule": len(out),
        "of them where the two surfaces are too far apart in the file": sum(
            p["group"] == "surfaces-apart" for p in out
        ),
        "of them where the facet corners hold the edge": sum(
            p["group"] == "facet-corner" for p in out
        ),
        "in the published dyn-980 count": len(published),
        "of the published ones, taken out by the rule": sum(
            p["published"] == "yes" for p in out
        ),
        "over 0.0009 mm that still pass": sum(
            float(p["max_edge_face_dist_mm"]) > 9e-4 for p in parts if p["after"] == "exact_ok"
        ),
        "run again with the rule by the official runner": sum(
            p["runner_status"] != "not-run" for p in parts
        ),
    }
    return [{"measure": name, "parts": str(count)} for name, count in counts.items()]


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
            print(f"dyn-1006: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-1006: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-1006: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
