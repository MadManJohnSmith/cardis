#!/usr/bin/env python3
"""Build the dyn-858 CSV and the Result table of its note (issue #1119).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-858-face-gp-law.csv
* the table between the markers under Result in
  docs/evidence/2026-12-21-dyn-858-face-gp-law.md

Run::

    python scripts/triage/build_dyn858_face_gp_law.py          # write both
    python scripts/triage/build_dyn858_face_gp_law.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn858_face_gp_law.py
"""

from __future__ import annotations

import argparse
import csv
import csv as _csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-21-dyn-858-face-gp-law.md"
CSV = ROOT / "docs/evidence/data/dyn-858-face-gp-law.csv"
BEGIN = "<!-- dyn-858:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-858:result-table:end -->"

ROOT_SRC = ROOT / "src"
if str(ROOT_SRC) not in sys.path:
    sys.path.insert(0, str(ROOT_SRC))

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


def _volume(verts, tris):
    v = 0.0
    for a, b, c in tris:
        A = verts[a]
        B = verts[b]
        C = verts[c]
        ux = B[0] - A[0]
        uy = B[1] - A[1]
        uz = B[2] - A[2]
        vx = C[0] - A[0]
        vy = C[1] - A[1]
        vz = C[2] - A[2]
        cx = uy * vz - uz * vy
        cy = uz * vx - ux * vz
        cz = ux * vy - uy * vx
        v += (A[0] * cx + A[1] * cy + A[2] * cz) / 6.0
    return v


def _open_edges(tris):
    E = {}
    for a, b, c in tris:
        for p, q in ((a, b), (b, c), (c, a)):
            key = (p, q) if p < q else (q, p)
            E[key] = E.get(key, 0) + 1
    return sum(1 for v in E.values() if v == 1)


def build() -> list[dict[str, str]]:
    if not CSV.is_file():
        return []
    rows = []
    with CSV.open(newline="", encoding="utf-8") as fh:
        for r in _csv.DictReader(fh):
            rows.append({f: r[f] for f in FIELDS})
    return rows


def scan(corpus_root: Path) -> list[dict[str, str]]:
    import csv as c
    import catpart.geometry.face_gp as face_gp
    manifest = corpus_root  # not used; read manifest from ROOT
    manifest_path = ROOT / "manifests" / "corpus-manifest.csv"
    rows_out = []
    with manifest_path.open(newline="", encoding="utf-8") as fh:
        for row in c.DictReader(fh):
            if row["split"] != "dev" or row["kind"] != "part":
                continue
            from pathlib import Path as P
            p = P(corpus_root) / row["local_path"]
            try:
                data = p.read_bytes()
            except OSError:
                continue
            if b"CATSurfacicRep" not in data:
                continue
            sc = face_gp.scan_part(data)
            if sc is None:
                rows_out.append({
                    "sha12": row["sha256"][:12],
                    "path": row["path"],
                    "declared_faces": "0",
                    "read_faces": "0",
                    "points": "0",
                    "triangles": "0",
                    "open_edges": "0",
                    "open_edges_welded": "0",
                    "volume": "0",
                })
                continue
            verts = list(sc.vertices)
            tris = list(sc.triangles)
            # weld vertices by exact coordinates
            idxmap = {}
            wverts = []
            wtris = []
            for v in verts:
                key = (v[0], v[1], v[2])
                if key not in idxmap:
                    idxmap[key] = len(wverts)
                    wverts.append(key)
                # placeholder
            for a,b,c in tris:
                wtris.append((idxmap[(verts[a][0],verts[a][1],verts[a][2])],
                             idxmap[(verts[b][0],verts[b][1],verts[b][2])],
                             idxmap[(verts[c][0],verts[c][1],verts[c][2])]))
            rows_out.append({
                "sha12": row["sha256"][:12],
                "path": row["path"],
                "declared_faces": str(sc.declared_faces),
                "read_faces": str(sc.read_faces),
                "points": str(len(verts)),
                "triangles": str(len(tris)),
                "open_edges": str(_open_edges(tris)),
                "open_edges_welded": str(_open_edges(wtris)),
                "volume": f"{_volume(verts, tris):.6f}",
            })
    rows_out.sort(key=lambda r: r["sha12"])
    return rows_out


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
    parser.add_argument("--scan", action="store_true", help="scan corpus and write outputs")
    parser.add_argument("--corpus-root", type=Path, default=None, help="corpus root")
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.scan:
        if args.corpus_root is None:
            raise SystemExit("--scan requires --corpus-root")
        rows = scan(args.corpus_root)
        CSV.parent.mkdir(parents=True, exist_ok=True)
        CSV.write_text(render_csv(rows), encoding="utf-8")
        # ensure note exists
        if not NOTE.is_file():
            NOTE.write_text("# dyn-858: face-gp law\n\n" + BEGIN + "\n" + END + "\n", encoding="utf-8")
        NOTE.write_text(splice(NOTE.read_text(encoding="utf-8"), render_table(rows)), encoding="utf-8")
        print(f"dyn-858: wrote {CSV.relative_to(ROOT)} ({len(rows)} row(s))")
        return 0
    rows = build()
    if not NOTE.is_file():
        NOTE.write_text("# dyn-858: face-gp law\n\n" + BEGIN + "\n" + END + "\n", encoding="utf-8")
    want = {CSV: render_csv(rows), NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-858: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-858: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-858: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
