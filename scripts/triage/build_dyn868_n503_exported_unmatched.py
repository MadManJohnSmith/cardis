#!/usr/bin/env python3
"""Build the dyn-868 CSV and the Result table of its note (issue #884).

Reads the committed outputs of the exported-unmatched census:

* docs/evidence/data/n503-exported-unmatched-products.csv (per product)
* docs/evidence/data/n503-exported-unmatched-solids.csv (per oracle solid)

and writes

* docs/evidence/data/dyn-868-n503-exported-unmatched.csv
* the table between the markers under Result in
  docs/evidence/2026-12-21-dyn-868-n503-exported-unmatched.md

Every ceiling is arithmetic over the two CSVs: the count-gate ceiling is
the credited faces of unpaired solids when the face-count gate is ignored
(the matcher is only *reported* without it, never re-run with it), and a
cause is "hopeless" when its nearest same-type miss is more than
``FAR_FACTOR`` band widths away.

Run::

    python scripts/triage/build_dyn868_n503_exported_unmatched.py
    python scripts/triage/build_dyn868_n503_exported_unmatched.py --check
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-21-dyn-868-n503-exported-unmatched.md"
CSV = ROOT / "docs/evidence/data/dyn-868-n503-exported-unmatched.csv"
DATA = ROOT / "docs/evidence/data"
PRODUCTS = DATA / "n503-exported-unmatched-products.csv"
SOLIDS = DATA / "n503-exported-unmatched-solids.csv"
BEGIN = "<!-- dyn-868:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-868:result-table:end -->"

FIELDS = ("section", "metric", "value")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def build() -> list[dict[str, str]]:
    products = read_csv(PRODUCTS)
    solids = read_csv(SOLIDS)
    rows: list[dict[str, str]] = []

    def add(section: str, metric: str, value: object) -> None:
        rows.append({"section": section, "metric": metric, "value": str(value)})

    def total(rows_in: list[dict[str, str]], key: str) -> int:
        return sum(int(row[key] or 0) for row in rows_in)

    add("products", "rows", len(products))
    add("solids", "rows", len(solids))
    for key in (
        "oracle_solids",
        "oracle_faces",
        "our_solids",
        "our_faces",
        "decoded_groups",
        "decoded_triangles",
        "solids_paired",
        "faces_credited_halfcyl",
        "faces_unmatched",
    ):
        add("products", key, total(products, key))
    unpaired = [row for row in solids if row["paired"] != "1"]
    paired = [row for row in solids if row["paired"] == "1"]
    add("solids", "paired", len(paired))
    add("solids", "unpaired", len(unpaired))
    add("solids", "unpaired_oracle_faces", total(unpaired, "oracle_faces"))
    add(
        "solids",
        "unpaired_ungated_credited",
        total(unpaired, "ungated_halfcyl"),
    )
    add("solids", "paired_unmatched", total(products, "faces_unmatched")
        - total(unpaired, "oracle_faces"))
    for column in sorted(
        column
        for column in products[0]
        # The parent of count_gate and zero_face_overlap: see unpaired_oracle_faces.
        if column.startswith("cause_") and column != "cause_solid_not_paired"
    ):
        value = total(products, column)
        if value:
            add("cause", column.removeprefix("cause_"), value)
    for key in ("near_miss_faces", "far_miss_faces", "hopeless_faces"):
        add("nearest_miss", key, total(products, key))
    count_delta: dict[str, int] = {}
    for row in unpaired:
        key = row["count_delta"] or ""
        count_delta[key] = count_delta.get(key, 0) + 1
    for key, count in sorted(count_delta.items()):
        add("count_delta", f"ours_minus_oracle|{key}", count)

    unmatched = total(products, "faces_unmatched")
    ungated = total(unpaired, "ungated_halfcyl")
    add("ceiling", "emitter_fixable", total(products, "near_miss_faces"))
    add("ceiling", "matcher_count_gate", ungated)
    add(
        "ceiling",
        "not_fixable",
        unmatched - ungated - total(products, "near_miss_faces"),
    )
    add(
        "ceiling",
        "no_counterpart",
        total(unpaired, "oracle_faces") - ungated,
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
            print(f"dyn-868: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-868: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-868: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
