#!/usr/bin/env python3
"""Build the dyn-883 CSVs and the Result table of its note (issue #1141).

``dyn-883-seebody-face-chain.csv`` has one row per Dev part with a compact
see-body node: the faces that its nodes declare and that
``catpart.geometry.seebody_gp`` reads, and the triangles and open edges of the
mesh (equal points joined). The ``old_`` columns are the same figures for the
reader before #1141 (``legacy_seebody_gp``); ``old_lost`` counts its triangles
that the new mesh does not have. ``exported`` says if the mesh of the part comes
from this route.

``dyn-883-exact.csv`` has the exact STEP result, before and after, of each part
whose export changed: two runs of ``exact_step_corpus_run.py``.

Run::

    build_dyn883_seebody_face_chain.py --corpus-root DIR  # read the parts
    build_dyn883_seebody_face_chain.py --exact BEFORE.jsonl AFTER.jsonl
    build_dyn883_seebody_face_chain.py --check            # the table is the CSVs; no corpus
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]

NOTE = ROOT / "docs/evidence/2026-12-22-dyn-883-seebody-face-chain.md"
CSV = ROOT / "docs/evidence/data/dyn-883-seebody-face-chain.csv"
EXACT = ROOT / "docs/evidence/data/dyn-883-exact.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
BEGIN = "<!-- dyn-883:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-883:result-table:end -->"

FIELDS = (
    "sha12",
    "path",
    "exported",
    "nodes",
    "declared_faces",
    "read_faces",
    "mesh_faces",
    "triangles",
    "open_edges",
    "old_mesh_faces",
    "old_triangles",
    "old_open_edges",
    "old_lost",
)
EXACT_FIELDS = ("sha12", "path", "before", "after")


def _mesh(scan) -> tuple[int, int, int, Counter]:
    """Faces, triangles, open edges and the triangles by their points."""
    if scan is None:
        return 0, 0, 0, Counter()
    triangles = [tuple(scan.vertices[v] for v in tri) for tri in scan.triangles]
    uses = Counter(
        frozenset(edge) for a, b, c in triangles for edge in ((a, b), (b, c), (c, a))
    )
    open_edges = sum(count == 1 for count in uses.values())
    places = Counter(tuple(sorted(tri)) for tri in triangles)
    return scan.records_accepted, len(triangles), open_edges, places


def scan_corpus(corpus_root: Path) -> list[dict[str, str]]:
    import legacy_seebody_gp
    from catpart.geometry import ExportError, seebody_gp
    from catpart.geometry.export import _export_data

    rows = []
    missing = 0
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        parts = [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["kind"] == "part"]
    for part in parts:
        path = corpus_root / part["local_path"]
        if not path.is_file():
            missing += 1
            continue
        data = path.read_bytes()
        found, old = seebody_gp.scan_part(data), legacy_seebody_gp.scan_part(data)
        if found is None and old is None:
            continue
        try:
            exported = "seebody_gp" in _export_data(data)[0]
        except ExportError:
            exported = False
        faces, triangles, open_edges, places = _mesh(found)
        old_faces, old_triangles, old_open_edges, old_places = _mesh(old)
        values = (
            part["sha256"][:12],
            part["path"],
            "yes" if exported else "no",
            found.nodes if found else 0,
            found.records_total if found else 0,
            found.records_exact_close if found else 0,
            faces,
            triangles,
            open_edges,
            old_faces,
            old_triangles,
            old_open_edges,
            (old_places - places).total(),
        )
        rows.append(dict(zip(FIELDS, map(str, values), strict=True)))
    print(f"dyn-883: {len(parts) - missing} of {len(parts)} Dev parts read, {missing} missing")
    return sorted(rows, key=lambda row: row["sha12"])


def exact_rows(before: Path, after: Path) -> list[dict[str, str]]:
    def outcome(row) -> str:
        return row["status"] if row["status"] == "exact_ok" else (row["refusal"] or row["status"])

    def load(path: Path) -> dict[str, dict]:
        lines = path.read_text(encoding="utf-8").splitlines()
        return {row["part_id"]: row for row in map(json.loads, lines)}

    old, new = load(before), load(after)
    if old.keys() != new.keys():
        raise SystemExit("dyn-883: the two runs do not have the same parts")
    return [
        {
            "sha12": part[:12],
            "path": new[part]["rel_path"],
            "before": outcome(old[part]),
            "after": outcome(new[part]),
        }
        for part in sorted(new)
    ]


def summary(rows: list[dict[str, str]], exact: list[dict[str, str]]) -> str:
    def total(field: str, among=rows) -> int:
        return sum(int(row[field]) for row in among)

    route = [row for row in rows if row["exported"] == "yes"]

    def closed(field: str) -> int:
        return sum(row[field] == "0" and row["triangles"] != "0" for row in route)

    had_mesh = [row for row in route if row["old_triangles"] != "0"]
    lines = [
        ("parts with a node", len(rows), ""),
        ("nodes", total("nodes"), ""),
        ("faces declared", total("declared_faces"), ""),
        ("faces read", total("read_faces"), ""),
        ("faces in the mesh", total("mesh_faces"), total("old_mesh_faces")),
        ("triangles", total("triangles"), total("old_triangles")),
        ("parts exported by this route", len(route), len(had_mesh)),
        (
            "of those, parts with no open edge",
            closed("open_edges"),
            sum(row["old_open_edges"] == "0" for row in had_mesh),
        ),
        (
            f"exact STEP, of the {len(exact)} parts whose export changed",
            sum(row["after"] == "exact_ok" for row in exact),
            sum(row["before"] == "exact_ok" for row in exact),
        ),
    ]
    out = ["| | new reader | old reader |", "|---|---|---|"]
    return "\n".join(out + [f"| {name} | {new} | {old} |" for name, new, old in lines])


def render_csv(rows: list[dict[str, str]], fields) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def read_csv(path: Path) -> list[dict[str, str]]:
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
    mode.add_argument("--corpus-root", type=Path, help="read the parts and write the CSV")
    mode.add_argument("--exact", type=Path, nargs=2, help="write the exact CSV from two runs")
    mode.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.corpus_root:
        CSV.write_text(render_csv(scan_corpus(args.corpus_root), FIELDS), encoding="utf-8")
    if args.exact:
        EXACT.write_text(render_csv(exact_rows(*args.exact), EXACT_FIELDS), encoding="utf-8")
    rows, exact = read_csv(CSV), read_csv(EXACT)
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, summary(rows, exact))
    if args.check:
        if want != note:
            print("dyn-883: FAIL, the table of the note is not the CSVs", file=sys.stderr)
            return 1
        print(f"dyn-883: ok, {len(rows)} + {len(exact)} row(s)")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-883: {len(rows)} + {len(exact)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
