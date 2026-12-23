#!/usr/bin/env python3
"""Build the dyn-905 CSV and the Result table of its note (issue #1217).

``dyn-905-facet-repair.csv`` has one row per Dev part where the writer finds
faces made of facets on a curved surface that the file stores: the exact STEP
result, the faces and the surfaces with facets and after the repair, and the
faces with a surface that is not in the file, by the census of dyn-901.

The two runs are ``exact_step_corpus_run.py`` with the emitters
``exact_step_emitter:emit_exact_step_no_facet_repair`` and the default one; the
note has the commands. Run::

    build_dyn905_facet_repair.py --build BEFORE.jsonl AFTER.jsonl CENSUS_BEFORE CENSUS_AFTER
    build_dyn905_facet_repair.py --check     # the table is the CSV; no corpus
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-905-facet-repair.md"
DATA = ROOT / "docs/evidence/data/dyn-905-facet-repair.csv"
BEGIN = "<!-- dyn-905:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-905:result-table:end -->"

SURFACES = {
    "PLANE": "planes",
    "CYLINDRICAL_SURFACE": "cylinders",
    "CONICAL_SURFACE": "cones",
    "SPHERICAL_SURFACE": "spheres",
    "TOROIDAL_SURFACE": "tori",
}
MEASURED = ("result", "faces", *SURFACES.values(), "false_faces")
FIELDS = ("sha12", "path", *(f"{name}_{when}" for name in MEASURED for when in ("before", "after")))


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _measure(row: dict, census: dict[str, dict]) -> dict[str, str]:
    result = row["status"]
    if result != "exact_ok":
        result = str(row["refusal"] or result).partition(":")[0]
    values = {"result": result, "faces": row["n_faces"]}
    for entity, name in SURFACES.items():
        values[name] = row["by_surface"].get(entity, 0)
    faces = census.get(row["part_id"][:12], {}).get("faces")
    values["false_faces"] = (
        "" if faces is None else sum(face["verdict"] == "false" for face in faces)
    )
    return {name: str(value) for name, value in values.items()}


def part_rows(runs: list[Path], censuses: list[Path]) -> list[dict[str, str]]:
    sides = []
    for run, census in zip(runs, censuses, strict=True):
        faces = {row["sha12"]: row for row in _lines(census)}
        sides.append({row["rel_path"]: (row, _measure(row, faces)) for row in _lines(run)})
    before, after = sides
    if before.keys() != after.keys():
        raise SystemExit("dyn-905: the two runs do not have the same parts")
    rows = []
    for rel, (row, old) in before.items():
        new = after[rel][1]
        out = {"sha12": row["part_id"][:12], "path": rel}
        for name in MEASURED:
            out[f"{name}_before"], out[f"{name}_after"] = old[name], new[name]
        rows.append(out)
    return sorted(rows, key=lambda row: row["sha12"])


def summary(rows: list[dict[str, str]]) -> str:
    def total(field: str) -> list[int]:
        return [sum(int(row[f"{field}_{when}"] or 0) for row in rows) for when in ("before", "after")]

    def parts(test) -> list[int]:
        return [sum(test(row, when) for row in rows) for when in ("before", "after")]

    def has_false(row, when: str) -> bool:
        return int(row[f"false_faces_{when}"] or 0) > 0

    lines = [
        ("parts", [len(rows)] * 2),
        ("exact STEP", parts(lambda row, when: row[f"result_{when}"] == "exact_ok")),
        ("parts with a false face", parts(has_false)),
        ("false faces", total("false_faces")),
        ("faces", total("faces")),
        *((name, total(name)) for name in SURFACES.values()),
    ]
    head = ["| | facets | repaired |", "|---|---:|---:|"]
    return "\n".join([*head, *(f"| {name} | {a} | {b} |" for name, (a, b) in lines)])


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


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
    mode.add_argument("--build", type=Path, nargs=4, help="write the CSV and the table")
    mode.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.build:
        DATA.write_text(render_csv(part_rows(args.build[:2], args.build[2:])), encoding="utf-8")
    with DATA.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, summary(rows))
    if args.check:
        if want != note:
            print("dyn-905: FAIL, the table of the note is not the CSV", file=sys.stderr)
            return 1
        print(f"dyn-905: ok, {len(rows)} row(s)")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-905: {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
