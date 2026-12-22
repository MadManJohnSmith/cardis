#!/usr/bin/env python3
"""Build the dyn-891 CSV and the Result table of its note (issue #1143).

``dyn-891-trimmed-mesh-first.csv`` has one row per Dev part that the change can
reach, with the L2 result, the route, the mesh and the display points before
(``base_``) and after (``head_``). The input is two runs of
``n263_route_census.py``, one per checkout.

Run::

    build_dyn891_trimmed_mesh_first.py --census BASE.csv HEAD.csv
    build_dyn891_trimmed_mesh_first.py --check   # the table is the CSV; no corpus
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-891-trimmed-mesh-first.md"
CSV = ROOT / "docs/evidence/data/dyn-891-trimmed-mesh-first.csv"
BEGIN = "<!-- dyn-891:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-891:result-table:end -->"

# CSV column -> census column, each once with ``base_`` and once with ``head_``.
MEASURES = {
    "status": "status",
    "failed_check": "failed_check",
    "route": "route",
    "untrimmed_surfaces": "surface_untrimmed",
    "triangles": "triangles",
    "open_edges": "boundary_edges",
    "display_points": "display_points",
    "bagrep_arrays": "bagrep_arrays",
    "display_sources": "display_sources",
}
SWITCH = "surface-to-seebody"
FIELDS = ("sha12", "path", "route_change", *(f"{arm}_{name}" for name in MEASURES for arm in ("base", "head")))


def cell(value: str) -> str:
    """The census value; a list of coordinates becomes its number of points."""
    if not value.startswith("["):
        return value
    return str(len(json.loads(value)) // 3)


def join(base: Path, head: Path) -> list[dict[str, str]]:
    old, new = ({row["sha256"]: row for row in read_csv(path)} for path in (base, head))
    if old.keys() != new.keys():
        raise SystemExit("dyn-891: the two runs do not have the same parts")
    rows = []
    for sha in sorted(new):
        row = {"sha12": sha[:12], "path": new[sha]["local_path"].removeprefix("corpus/")}
        for name, column in MEASURES.items():
            row[f"base_{name}"] = cell(old[sha][column])
            row[f"head_{name}"] = cell(new[sha][column])
        routes = (row["base_route"], row["head_route"])
        row["route_change"] = SWITCH if routes == ("surface", "seebody") else ""
        rows.append(row)
    return rows


def summary(rows: list[dict[str, str]]) -> str:
    def count(arm: str, name: str, value: str, among=rows) -> int:
        return sum(row[f"{arm}_{name}"] == value for row in among)

    def total(arm: str, name: str, among=rows) -> int:
        return sum(int(row[f"{arm}_{name}"] or 0) for row in among)

    switched = [row for row in rows if row["route_change"] == SWITCH]
    arms = ("base", "head")
    lines = [
        ("parts that pass L2", [count(arm, "status", "pass") for arm in arms]),
        ("parts whose mesh is untrimmed surface patches", [sum(row[f"{arm}_untrimmed_surfaces"] not in ("", "0") for row in rows) for arm in arms]),
        (f"open edges of the {len(switched)} parts that change route", [total(arm, "open_edges", switched) for arm in arms]),
        ("of those parts, closed meshes", [count(arm, "open_edges", "0", switched) for arm in arms]),
        ("bag-rep arrays read as points", [total(arm, "bagrep_arrays") for arm in arms]),
        ("parts whose points come from f32 runs", [count(arm, "display_sources", "store-f32-points") for arm in arms]),
        ("points in the display sidecar", [total(arm, "display_points") for arm in arms]),
    ]
    out = [f"| {len(rows)} Dev parts | before | after |", "|---|---:|---:|"]
    return "\n".join(out + [f"| {name} | {old} | {new} |" for name, (old, new) in lines])


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def read_csv(path: Path) -> list[dict[str, str]]:
    csv.field_size_limit(sys.maxsize)  # a census cell can hold a long list of numbers
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    head, begin, rest = note.partition(BEGIN + "\n")
    _, end, tail = rest.partition(END)
    if not begin or not end:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--census", type=Path, nargs=2, help="write the CSV from two census runs")
    mode.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.census:
        CSV.write_text(render_csv(join(*args.census)), encoding="utf-8")
    rows = read_csv(CSV)
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, summary(rows))
    if args.check:
        if want != note:
            print("dyn-891: FAIL, the table of the note is not the CSV", file=sys.stderr)
            return 1
        print(f"dyn-891: ok, {len(rows)} row(s)")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-891: {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
