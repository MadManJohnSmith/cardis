#!/usr/bin/env python3
"""Build the dyn-941 CSV and the Result table of its note (issue #838).

Do the Dev parts refused as ``no-closed-shell`` store a solid?  A solid is a
body with a lump in the file's own topology records.  The per-part CSV needs the
corpus (``--measure``); the summary and the note's table come from it alone:

* docs/evidence/data/dyn-941-no-closed-shell-census.csv
* the table between the markers under Result in
  docs/evidence/2026-12-31-dyn-941-no-closed-shell-census.md

Run::

    python scripts/triage/build_dyn941_no_closed_shell_census.py --measure \
        --corpus-root <root> --cohort <list.csv> --control <list.csv>
    python scripts/triage/build_dyn941_no_closed_shell_census.py          # write both
    python scripts/triage/build_dyn941_no_closed_shell_census.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn941_no_closed_shell_census.py
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-31-dyn-941-no-closed-shell-census.md"
CSV = ROOT / "docs/evidence/data/dyn-941-no-closed-shell-census.csv"
BEGIN = "<!-- dyn-941:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-941:result-table:end -->"

PARTS = ROOT / "docs/evidence/data/dyn-941-no-closed-shell-census-parts.csv"
PART_FIELDS = ("sha12", "set", "mesh_vertices", "store", "lumps", "faces")
FIELDS = ("set", "class", "parts")


def classify(mesh_vertices: int, store: str, lumps: int) -> str:
    """What the file holds.  ``unknown`` when no store could be read."""
    if store == "none":
        return "unknown-no-store"
    if lumps:
        return "stored-solid"
    return "surfaces-only" if mesh_vertices else "no-mesh-no-solid"


def build() -> list[dict[str, str]]:
    """Parts per set and class, from the committed per-part CSV."""
    with PARTS.open(newline="", encoding="utf-8") as handle:
        count = collections.Counter(
            (
                row["set"],
                classify(int(row["mesh_vertices"]), row["store"], int(row["lumps"])),
            )
            for row in csv.DictReader(handle)
        )
    return [
        {"set": key[0], "class": key[1], "parts": str(n)}
        for key, n in sorted(count.items())
    ]


def measure_part(path: Path) -> dict[str, object]:
    """The mesh size and the topology counts of one part (needs the corpus)."""
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.brep.framed_solid import read_framed_records
    from catpart.brep.stored_solid import Store, read_records
    from catpart.brep.stored_topology import FACE, LUMP
    from catpart.geometry.export import export_mesh_with_faces
    from catpart.stream_pieces import in_one_piece

    data = in_one_piece(path.read_bytes())
    vertices = export_mesh_with_faces(data)[1]
    found: collections.Counter[int] = collections.Counter()
    stores = []
    for name, read in (("e5", read_records), ("framed", read_framed_records)):
        records = read(data)
        if not records:
            continue
        stores.append(name)
        topology = Store(records).topology
        for record_id, record in records.items():
            for kind in (LUMP, FACE):
                if record[0] == kind and topology.parts(record_id, kind) is not None:
                    found[kind] += 1
    return {
        "mesh_vertices": len(vertices),
        "store": "+".join(stores) or "none",
        "lumps": found[LUMP],
        "faces": found[FACE],
    }


def measure(root: Path, lists: dict[str, Path]) -> None:
    with PARTS.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=PART_FIELDS, lineterminator="\n")
        writer.writeheader()
        for name, path in lists.items():
            with path.open(newline="", encoding="utf-8") as listed:
                for row in sorted(csv.DictReader(listed), key=lambda r: r["sha256"]):
                    part = measure_part(root / row["local_path"])
                    writer.writerow({"sha12": row["sha256"][:12], "set": name, **part})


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
    parser.add_argument(
        "--measure", action="store_true", help="rewrite the per-part CSV first"
    )
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument(
        "--cohort", type=Path, help="CSV with sha256,local_path; Dev only"
    )
    parser.add_argument(
        "--control", type=Path, help="CSV of parts that are exact today"
    )
    args = parser.parse_args(argv)
    if args.measure:
        if args.check or not (args.corpus_root and args.cohort and args.control):
            parser.error(
                "--measure needs --corpus-root, --cohort and --control, and no --check"
            )
        measure(
            args.corpus_root, {"refused": args.cohort, "control-exact": args.control}
        )
    rows = build()
    want = {
        CSV: render_csv(rows),
        NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows)),
    }
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(
                f"dyn-941: FAIL, out of date (rerun without --check): {', '.join(stale)}",
                file=sys.stderr,
            )
            return 1
        print(f"dyn-941: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(
        f"dyn-941: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
