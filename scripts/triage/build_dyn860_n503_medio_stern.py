#!/usr/bin/env python3
"""Build the dyn-860 CSV and the Result table of its note (issue #884).

Reads the committed inputs of the MD-Medio-Stern failure-class census:

* docs/evidence/data/n503-medio-stern-classes.csv (class table, from the
  #882 product join)
* docs/evidence/data/n503-medio-stern-sample.csv (current-emitter sample)
* docs/evidence/data/dyn-144-unpaired-per-step.csv (the STEP's oracle and
  unmatched face counts)

and writes

* docs/evidence/data/dyn-860-n503-medio-stern.csv
* the table between the markers under Result in
  docs/evidence/2026-12-21-dyn-860-n503-medio-stern.md

Run::

    python scripts/triage/build_dyn860_n503_medio_stern.py
    python scripts/triage/build_dyn860_n503_medio_stern.py --check
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-21-dyn-860-n503-medio-stern.md"
CSV = ROOT / "docs/evidence/data/dyn-860-n503-medio-stern.csv"
DATA = ROOT / "docs/evidence/data"
CLASSES = DATA / "n503-medio-stern-classes.csv"
SAMPLE = DATA / "n503-medio-stern-sample.csv"
UNPAIRED = DATA / "dyn-144-unpaired-per-step.csv"
STEP = "MD-Medio-Stern"
BEGIN = "<!-- dyn-860:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-860:result-table:end -->"

FIELDS = ("section", "metric", "value")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def build() -> list[dict[str, str]]:
    classes = read_csv(CLASSES)
    sample = read_csv(SAMPLE) if SAMPLE.is_file() else []
    unpaired = next(
        row for row in read_csv(UNPAIRED) if row["step_file"] == STEP
    )
    rows: list[dict[str, str]] = []

    def add(section: str, metric: str, value: object) -> None:
        rows.append({"section": section, "metric": metric, "value": str(value)})

    oracle_faces = int(unpaired["oracle_faces"])
    unmatched = int(unpaired["faces_unmatched"])
    add("step", "oracle_faces", oracle_faces)
    add("step", "unmatched_faces", unmatched)
    add("step", "matched_faces", oracle_faces - unmatched)
    add("step", "products", sum(int(row["products"]) for row in classes))
    for row in classes:
        label = row["failure_class"]
        add("class", f"products|{label}", row["products"])
        add("class", f"stems|{label}", row["stems"])
        add("class", f"oracle_faces|{label}", row["oracle_faces"])
        add(
            "class",
            f"share_of_step|{label}",
            f"{float(row['share_of_step']):.9g}",
        )
        add("class", f"root_causes|{label}", row["root_cause_classes"] or "none")
    main = max(classes, key=lambda row: int(row["oracle_faces"]))
    main_faces = int(main["oracle_faces"])
    add("main_class", "name", main["failure_class"])
    add("main_class", "oracle_faces", main_faces)
    add("main_class", "share_of_unmatched", f"{main_faces / unmatched:.9g}")
    add("ceiling", "faces_gained", main_faces)
    add("ceiling", "matched_total", oracle_faces - unmatched + main_faces)
    add(
        "ceiling",
        "face_share_pct",
        f"{100.0 * (oracle_faces - unmatched + main_faces) / oracle_faces:.9g}",
    )
    add(
        "ceiling",
        "faces_needed_for_50pct",
        int(oracle_faces * 0.5) + 1 - (oracle_faces - unmatched),
    )
    statuses = Counter(row["status"] for row in sample)
    add("sample", "parts_run", len(sample))
    for status, count in sorted(statuses.items()):
        add("sample", f"status|{status}", count)
    refusals = Counter(
        row["refusal"] for row in sample if row["status"] == "refused"
    )
    for refusal, count in sorted(refusals.items()):
        add("sample", f"refusal|{refusal}", count)
    add(
        "sample",
        "oracle_faces_sampled",
        sum(int(row["oracle_faces"] or 0) for row in sample),
    )
    for status in ("emitted", "refused"):
        add(
            "sample",
            f"oracle_faces_{status}_stems",
            sum(
                int(row["oracle_faces"] or 0)
                for row in sample
                if row["status"] == status
            ),
        )
    refused_faces = sum(
        int(row["oracle_faces"] or 0)
        for row in sample
        if row["status"] == "refused"
    )
    add("ceiling", "faces_gained_remeasured", refused_faces)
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
            print(f"dyn-860: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-860: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-860: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
