#!/usr/bin/env python3
"""Build the dyn-858 CSV and the Result table of its note (issue #1119).

One row per Dev part with a ``CATSurfacicRep`` record: the face records that
the part declares and that ``catpart.geometry.face_gp`` reads, and the size,
open edges and signed volume of the mesh. The table between the markers of
docs/evidence/2026-12-21-dyn-858-face-gp-law.md is a copy of
docs/evidence/data/dyn-858-face-gp-law.csv.

Run::

    build_dyn858_face_gp_law.py --corpus-root DIR  # read the parts, write both
    build_dyn858_face_gp_law.py --check            # the table is the CSV; no corpus
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry import face_gp  # noqa: E402

NOTE = ROOT / "docs/evidence/2026-12-21-dyn-858-face-gp-law.md"
CSV = ROOT / "docs/evidence/data/dyn-858-face-gp-law.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
BEGIN = "<!-- dyn-858:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-858:result-table:end -->"
FIELDS = (
    "sha12",
    "path",
    "declared_faces",
    "read_faces",
    "points",
    "triangles",
    "open_edges",
    "open_edges_welded",
    "volume",
)


def _volume(verts, tris) -> float:
    total = 0.0
    for a, b, c in tris:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = verts[a], verts[b], verts[c]
        total += ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx)
    return total / 6.0


def _open_edges(tris) -> int:
    uses = Counter(
        frozenset(edge) for a, b, c in tris for edge in ((a, b), (b, c), (c, a))
    )
    return sum(1 for count in uses.values() if count == 1)


def scan(corpus_root: Path) -> list[dict[str, str]]:
    rows = []
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        parts = [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["kind"] == "part"]
    for part in parts:
        data = (corpus_root / part["local_path"]).read_bytes()
        if b"CATSurfacicRep" not in data:
            continue
        found = face_gp.scan_part(data)
        verts = found.vertices if found else ()
        tris = found.triangles if found else ()
        values = (
            part["sha256"][:12],
            part["path"],
            found.declared_faces if found else 0,
            found.sub_records if found else 0,
            len(verts),
            len(tris),
            _open_edges(tris),
            _open_edges([[verts[v] for v in tri] for tri in tris]),
            f"{_volume(verts, tris):.6f}",
        )
        rows.append(dict(zip(FIELDS, map(str, values), strict=True)))
    return sorted(rows, key=lambda row: row["sha12"])


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def splice(note: str, rows: list[dict[str, str]]) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    lines = ["| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    lines += ["| " + " | ".join(row[f] for f in FIELDS) + " |" for row in rows]
    head, begin, rest = note.partition(BEGIN + "\n")
    _, end, tail = rest.partition(END)
    if not begin or not end:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return head + BEGIN + "\n" + "\n".join(lines) + "\n" + END + tail


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--corpus-root", type=Path, help="read the parts and write both files")
    mode.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args()
    if args.check:
        with CSV.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        note = NOTE.read_text(encoding="utf-8")
        if splice(note, rows) != note:
            print("dyn-858: FAIL, the table of the note is not the CSV", file=sys.stderr)
            return 1
        print(f"dyn-858: ok, {len(rows)} row(s)")
        return 0
    rows = scan(args.corpus_root)
    CSV.write_text(render_csv(rows), encoding="utf-8")
    NOTE.write_text(splice(NOTE.read_text(encoding="utf-8"), rows), encoding="utf-8")
    print(f"dyn-858: wrote {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
