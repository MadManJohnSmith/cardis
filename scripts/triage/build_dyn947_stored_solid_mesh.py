#!/usr/bin/env python3
"""Build the dyn-947 CSV and the Result table of its note (issue #810).

``--measure`` reads the one part of the note.  The other modes keep its rows
from the CSV.  Outputs:

* docs/evidence/data/dyn-947-stored-solid-mesh.csv
* the table between the markers in
  docs/evidence/2027-01-01-dyn-947-stored-solid-mesh.md

Run::

    python scripts/triage/build_dyn947_stored_solid_mesh.py          # write the table
    python scripts/triage/build_dyn947_stored_solid_mesh.py --check  # compare, write nothing
    python scripts/triage/build_dyn947_stored_solid_mesh.py --measure cachete_soporte_mirror.CATPart
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import struct
import sys
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.brep import framed_solid, stored_mesh, stored_topology  # noqa: E402
from catpart.brep import stored_solid as ss  # noqa: E402
from catpart.geometry import e5_planar, framed_brep, mesh  # noqa: E402
from catpart.stream_pieces import in_one_piece  # noqa: E402

NOTE = ROOT / "docs/evidence/2027-01-01-dyn-947-stored-solid-mesh.md"
CSV = ROOT / "docs/evidence/data/dyn-947-stored-solid-mesh.csv"
BEGIN = "<!-- dyn-947:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-947:result-table:end -->"
FIELDS = ("measure", "value")
#: Two ends of an edge closer than this are one place, in mm.
SAME_MM = 1e-5


def _moved_ends(store: ss.Store, shell: stored_topology.Shell) -> Iterator[tuple[float, float]]:
    """For each end of an edge on a moved surface, how far its other form is.

    The second number is the control: the same move with rows for columns.
    """
    for edge_id in shell.edges:
        curve = store.ends(edge_id)[0]
        for record in store.topology.parts(edge_id, stored_topology.EDGE)[0][3:]:
            values, places = store._parameters(record), {}
            for form_id in store.forms(curve):
                if form_id in values:
                    form = store.form(form_id)
                    places[form.surface_id] = form.uv(form.parameter(*values[form_id]))
            moved = [i for i in places if store._record(i)[0] == ss.MOVED]
            others = [i for i in places if i not in moved]
            if not moved or not others:
                continue
            there = store.surface(others[0]).point(*places[others[0]])
            payload = store._record(moved[0])[1]
            named, offset = stored_topology.references(payload)
            move = struct.unpack("<12d", payload[offset:])
            turned = struct.pack("<12d", *(move[3 * j + i] for i in range(3) for j in range(3)), *move[9:])
            base = store.surface(named[0])
            yield tuple(
                math.dist(ss._moved(base, m).point(*places[moved[0]]), there)
                for m in (payload[offset:], turned)
            )


def _senses(records, shell) -> int:
    """How many faces have the hand that the file gives them, the same for all."""
    made = stored_mesh._Shell(stored_mesh._Arcs(records), shell)
    body = stored_mesh.decode(records)
    found = {1: 0, -1: 0}
    final: dict[int, list] = {}
    for triangle, face_id in zip(body.triangles, body.triangle_face_ids):
        final.setdefault(face_id, []).append([body.vertices[i] for i in triangle])
    for face_id, sense in shell.faces:
        cut = stored_mesh._Cut(made, face_id).triangles()
        own = [[made.points[key] for key in triangle] for triangle in cut]
        hands = [
            [
                math.fsum(ss._cross(ss._along(b, (-1.0, a)), ss._along(c, (-1.0, a)))[i] for a, b, c in side)
                for i in range(3)
            ]
            for side in (own, final[face_id])
        ]
        found[sense * (1 if ss._dot(*hands) > 0.0 else -1)] += 1
    return max(found.values())


def measure(path: Path) -> list[dict[str, str]]:
    data = in_one_piece(path.read_bytes())
    records = framed_solid.read_framed_records(data)
    store = stored_mesh._Arcs(records)
    shell = stored_mesh._largest(store.topology)
    adapted = framed_brep.adapt_records(records)
    body = stored_mesh.decode(records)
    stats = mesh.mesh_stats(body.triangles)
    wide = 0
    for face_id, _sense in shell.faces:
        try:
            ss.Store(records).surface(store.topology.parts(face_id, stored_topology.FACE)[0][0])
        except ss.Unread:
            wide += 1
    with (
        mock.patch.object(stored_mesh, "_SAG", stored_mesh._SAG / 2.0),
        mock.patch.object(stored_mesh, "_TURN", math.cos(0.75 * e5_planar._ARC_STEP_RAD)),
        mock.patch.object(stored_mesh, "_FLAT_MM", stored_mesh._FLAT_MM / 4.0),
    ):
        finer = stored_mesh.decode(records)
    ends = list(_moved_ends(store, shell))
    rows = {
        "faces of the largest body": len(shell.faces),
        "of them, faces that e5_planar reads": sum(
            e5_planar._decode_face(face_id, adapted) is not None for face_id, _ in shell.faces
        ),
        "of them, faces on a moved surface (0x3d)": sum(
            store._record(store.topology.parts(i, stored_topology.FACE)[0][0])[0] == ss.MOVED
            for i, _ in shell.faces
        ),
        "of them, faces on an arc too wide for the STEP writer": wide,
        "edge ends with a place on a moved surface and on another one": len(ends),
        "of them, ends in one place": sum(a <= SAME_MM for a, _b in ends),
        "farthest of them (mm)": f"{max(a for a, _b in ends):.1e}",
        "control, rows for columns: ends in one place": sum(b <= SAME_MM for _a, b in ends),
        "vertices": len(body.vertices),
        "triangles": len(body.triangles),
        "closed, manifold and oriented": str(stats.closed and stats.manifold and stats.oriented).lower(),
        "faces with the hand of the file": _senses(records, shell),
        "volume (mm3)": f"{_volume(body):.1f}",
        "volume with steps of half the angle (mm3)": f"{_volume(finer):.1f}",
    }
    return [{"measure": key, "value": str(value)} for key, value in rows.items()]


def _volume(body: e5_planar.PlanarBodyMesh) -> float:
    return mesh.signed_volume(body.vertices, body.triangles, precise=True)


def render_csv(rows: list[dict[str, str]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    lines = ["| measure | value |", "|---|---:|"]
    return "\n".join(lines + [f"| {row['measure']} | {row['value']} |" for row in rows])


def splice(note: str, table: str) -> str:
    before, rest = note.split(BEGIN, 1)
    return f"{before}{BEGIN}\n{table}\n{END}{rest.split(END, 1)[1]}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--measure", type=Path, metavar="PART")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.measure:
        rows = measure(args.measure)
    else:
        with CSV.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
    note = NOTE.read_text(encoding="utf-8")
    new = {CSV: render_csv(rows), NOTE: splice(note, render_table(rows))}
    stale = [
        path for path, text in new.items() if not path.exists() or path.read_text("utf-8") != text
    ]
    if args.check:
        for path in stale:
            print(f"stale: {path.relative_to(ROOT)}")
        return 1 if stale else 0
    for path in stale:
        path.write_text(new[path], encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
