#!/usr/bin/env python3
"""Count the clean stores that the stage-15 dedup solves (dyn-895, issue #1196).

``--measure`` exports the 10,000 cases of the N-612 fuzz
(``tests/test_fixture_fuzz.py``) and writes one row per fixture variant whose
store takes the clean route to
``docs/evidence/data/dyn-895-clean-store-dedup.csv``.  The cases are
synthetic, so no corpus is needed.  A change of the fixture list or of the
exporter changes the draw, so the CSV belongs to the commit named in the note
and ``--check`` does not measure again: it checks the arithmetic of the rows
and that the table of the note is what they give.

Run::

    python scripts/triage/build_dyn895_clean_store_dedup.py --measure
    python scripts/triage/build_dyn895_clean_store_dedup.py          # the table of the note
    python scripts/triage/build_dyn895_clean_store_dedup.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-895-clean-store-dedup.md"
CSV = ROOT / "docs/evidence/data/dyn-895-clean-store-dedup.csv"
BEGIN = "<!-- dyn-895:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-895:result-table:end -->"
CASES = 10_000
SHARDS = 100

COUNTS = (
    "exports",
    "not_manifold_before",
    "solved",
    "declined",
    "no_repeated_facet",
    "not_manifold_after",
)
FIELDS = ("variant", *COUNTS)


def _shard(first: int) -> collections.Counter:
    for path in (ROOT / "src", ROOT, ROOT / "tests"):
        sys.path.insert(0, str(path))
    from catpart.geometry.errors import ExportError
    from catpart.geometry.export import WARN_DEDUP, WARN_DEDUP_DECLINED, _export_data
    from catpart.geometry.mesh import mesh_stats
    from test_fixture_fuzz import fuzz_case

    count: collections.Counter = collections.Counter()
    for case in range(first, CASES, SHARDS):
        variant, _operators, data = fuzz_case(case)
        try:
            summary, _points, triangles = _export_data(data)
        except ExportError:
            continue
        if not triangles or "composite" in summary or "facet_record_count" not in summary:
            continue
        classes = {warning["class"] for warning in summary["warnings"]}
        solved = WARN_DEDUP in classes
        after = not mesh_stats(list(triangles)).manifold
        count[variant, "exports"] += 1
        count[variant, "solved"] += solved
        count[variant, "not_manifold_before"] += solved or after
        count[variant, "not_manifold_after"] += after
        count[variant, "declined"] += WARN_DEDUP_DECLINED in classes
        count[variant, "no_repeated_facet"] += after and WARN_DEDUP_DECLINED not in classes
    return count


def measure() -> None:
    total: collections.Counter = collections.Counter()
    with ProcessPoolExecutor() as pool:
        for part in pool.map(_shard, range(SHARDS)):
            total.update(part)
    rows = [
        {"variant": variant, **{name: str(total[variant, name]) for name in COUNTS}}
        for variant in sorted({key[0] for key in total})
    ]
    CSV.write_text(render_csv(rows), encoding="utf-8")


def build() -> list[dict[str, str]]:
    """The rows of the CSV plus their sum, after a check of their arithmetic."""
    with CSV.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if not rows or tuple(rows[0]) != FIELDS:
        raise SystemExit(f"dyn-895: {CSV.name} has other columns")
    for row in rows:
        n = {name: int(row[name]) for name in COUNTS}
        if (
            n["not_manifold_before"] != n["solved"] + n["not_manifold_after"]
            or n["not_manifold_after"] != n["declined"] + n["no_repeated_facet"]
            or n["not_manifold_before"] > n["exports"]
        ):
            raise SystemExit(f"dyn-895: the counts of {row['variant']} do not add up")
    total = {name: str(sum(int(row[name]) for row in rows)) for name in COUNTS}
    return [*rows, {"variant": "**all**", **total}]


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    lines = [
        "| " + " | ".join(name.replace("_", " ") for name in FIELDS) + " |",
        "|---|" + "---:|" * len(COUNTS),
    ]
    lines += ["| " + " | ".join(row[name] for name in FIELDS) + " |" for row in rows]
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
    parser.add_argument("--measure", action="store_true", help="export the fuzz cases again")
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.measure:
        measure()
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, render_table(build()))
    if args.check:
        if note != want:
            print("dyn-895: FAIL, the table of the note is out of date", file=sys.stderr)
            return 1
        print("dyn-895: ok")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-895: wrote the table of {NOTE.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
