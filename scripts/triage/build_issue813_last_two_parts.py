#!/usr/bin/env python3
"""Measure the last two parts of #813 (dyn-896, issue #1197).

``--measure FILE`` measures one of the two parts, or a later public copy of
the second one, and replaces its rows in
``docs/evidence/data/dyn-896-last-two-parts.csv``.  The part is known by the
content: a file with a torus face gives the rows of ``NewScrew``, a file with
length-framed records in ``CATPrtCont`` gives those of
``cachete_soporte_mirror``.  Only these two files are read, both Dev.

Run::

    python scripts/triage/build_issue813_last_two_parts.py --measure FILE [FILE]
    python scripts/triage/build_issue813_last_two_parts.py          # the table of the note
    python scripts/triage/build_issue813_last_two_parts.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import math
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-896-last-two-parts-of-813.md"
CSV = ROOT / "docs/evidence/data/dyn-896-last-two-parts.csv"
BEGIN = "<!-- dyn-896:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-896:result-table:end -->"
FIELDS = ("part", "sha12", "measure", "value")
SCREW, MIRROR = "NewScrew", "cachete_soporte_mirror"

#: Record classes of the length-framed stream. The names come from what each
#: record refers to, and the two surfaces from their E5 twins.
FACE, LOOP, EDGE, VERTEX = 0x5F, 0x62, 0x5E, 0x5D
FRAME_PLANE, FRAME_CYLINDER = 0x27, 0x28


def _paths() -> None:
    for path in (ROOT / "src", ROOT / "scripts" / "triage"):
        sys.path.insert(0, str(path))


def _framed_references(payload: bytes) -> list[int] | None:
    """The reference list of a framed record, or None when it does not parse.

    A tag of 0x80 or more is the id itself.  Else its bits 0x08, 0x10 and 0x20
    say which of the three low bytes of the id follow; the others are zero.
    ``e5_planar._reference_token`` reads five of the seven forms, and not
    0x20 and 0x28.
    """
    if not payload or payload[0] < 0x80:
        return None
    refs = []
    offset = 1
    for _ in range(payload[0] - 0x80):
        if offset >= len(payload):
            return None
        tag = payload[offset]
        offset += 1
        if tag >= 0x80:
            refs.append(tag - 0x80)
            continue
        shifts = [shift for bit, shift in ((8, 0), (16, 8), (32, 16)) if tag & bit]
        if tag & ~0x38 or not shifts or offset + len(shifts) > len(payload):
            return None
        refs.append(
            sum(payload[offset + i] << shift for i, shift in enumerate(shifts))
        )
        offset += len(shifts)
    return refs


def _display_points(points: list[float], body) -> set[tuple[float, float, float]]:
    """The file's own display points that are inside the box of the body.

    The run is a list of floats with a mark between groups, so every offset
    is tried; a wrong offset falls out of the box or off the surface.
    """
    box = [
        (min(p[axis] for p in body.vertices), max(p[axis] for p in body.vertices))
        for axis in range(3)
    ]
    triples = (tuple(points[i : i + 3]) for i in range(len(points) - 2))
    return {
        point
        for point in triples
        if all(lo - 1e-3 <= value <= hi + 1e-3 for value, (lo, hi) in zip(point, box))
    }


def measure_screw(data: bytes) -> dict[str, str]:
    from catpart.fitness.runner import _score_export
    from catpart.geometry import build_export, e5_planar

    records = e5_planar._record_index(data)
    body = e5_planar.decode(data)
    assert records and body
    surface_of = {
        face: e5_planar._references(records[face][1])[0][0] for face in body.face_ids
    }
    (surface_id,) = {
        surface
        for surface in surface_of.values()
        if records[surface][0] == e5_planar.TORUS
    }
    basis = e5_planar._torus_basis(records[surface_id][1])
    with tempfile.TemporaryDirectory() as folder:
        part = Path(folder) / "part.CATPart"
        part.write_bytes(data)
        summary = build_export(part, Path(folder) / "part.ply")
    _origin, _u, _v, _w, major, minor = basis
    rim = min(
        abs(e5_planar._torus_profile(basis, body.vertices[index])[1])
        for triangle, face in zip(body.triangles, body.triangle_face_ids)
        if surface_of[face] == surface_id
        for index in triangle
    )
    far = [
        abs(math.hypot(radial - major, height) - minor)
        for radial, height in (
            e5_planar._torus_profile(basis, point)
            for point in _display_points(summary["no_surface_display"]["points"], body)
        )
        if height < 0.0 and abs(height) > rim + 1e-3
    ]
    status = _score_export(summary)
    return {
        "faces of the body": str(len(body.face_ids)),
        "faces on the torus": str(list(surface_of.values()).count(surface_id)),
        "vertices": str(len(body.vertices)),
        "triangles": str(len(body.triangles)),
        "closed and manifold": str(
            summary["mesh"]["closed"] and summary["mesh"]["manifold"]
        ).lower(),
        "L2": status["status"],
        "display points on the head": str(len(far)),
        "farthest of them from the torus (mm)": f"{max(far):.1e}",
    }


def measure_mirror(data: bytes) -> dict[str, str]:
    import probe_bulk_stream as bulk

    from catpart.geometry import e5_planar, grid

    records: dict[int, tuple[int, bytes]] = {}
    region_bytes = collections.Counter()
    frames = collections.Counter()
    for name in ("CATPrtCont", "CGMGeom"):
        for lo, hi in grid.regions(data, name):
            region_bytes[name] += hi - lo
            for cluster in bulk.clusters(data, lo, hi):
                for frame in bulk.walk(data, cluster.start, cluster.end)[0]:
                    frames[name] += 1
                    if name == "CATPrtCont":
                        # The token after the length is the id of the record.
                        token = data[frame.payload - frame.width : frame.payload]
                        records[int.from_bytes(token, "little")] = (
                            frame.cls,
                            bytes(data[frame.payload : frame.end]),
                        )
    classes = collections.Counter(record_class for record_class, _ in records.values())
    references = resolved = whole = unread = 0
    surfaces = collections.Counter()
    for record_class, payload in records.values():
        if record_class not in (FACE, LOOP, EDGE, VERTEX):
            continue
        refs = _framed_references(payload)
        if refs is None:
            unread += 1
            continue
        known = [ref in records for ref in refs]
        references += len(known)
        resolved += sum(known)
        if record_class == FACE and all(known):
            kinds = [records[ref][0] for ref in refs]
            whole += kinds[1:] != [] and set(kinds[1:]) == {LOOP}
            surfaces[kinds[0]] += 1
    planes = [
        payload for kind, payload in records.values() if kind == FRAME_PLANE
    ]
    cylinders = [
        payload for kind, payload in records.values() if kind == FRAME_CYLINDER
    ]
    return {
        "bytes": str(len(data)),
        "bytes of CGMGeom": str(region_bytes["CGMGeom"]),
        "framed records in CGMGeom": str(frames["CGMGeom"]),
        "bytes of CATPrtCont": str(region_bytes["CATPrtCont"]),
        "framed records in CATPrtCont": str(frames["CATPrtCont"]),
        "different record ids": str(len(records)),
        "faces": str(classes[FACE]),
        "faces with one surface and its loops": str(whole),
        "loops": str(classes[LOOP]),
        "edges": str(classes[EDGE]),
        "vertices": str(classes[VERTEX]),
        "reference lists of these four classes that do not parse": str(unread),
        "references of these four classes": str(references),
        "references that name a record": str(resolved),
        "faces on a plane": str(surfaces[FRAME_PLANE]),
        "faces on a cylinder": str(surfaces[FRAME_CYLINDER]),
        "faces on another surface": str(
            sum(surfaces.values()) - surfaces[FRAME_PLANE] - surfaces[FRAME_CYLINDER]
        ),
        "plane records that the E5 plane law reads": (
            f"{sum(e5_planar._plane_basis(p) is not None for p in planes)}/{len(planes)}"
        ),
        "cylinder records that the E5 cylinder law reads": (
            f"{sum(e5_planar._cylinder_basis(p) is not None for p in cylinders)}"
            f"/{len(cylinders)}"
        ),
    }


def measure(paths: list[Path]) -> None:
    _paths()
    from catpart.geometry import e5_planar

    rows = _read() if CSV.exists() else []
    for path in paths:
        data = path.read_bytes()
        part = SCREW if e5_planar.decode(data) is not None else MIRROR
        values = (measure_screw if part == SCREW else measure_mirror)(data)
        sha12 = hashlib.sha256(data).hexdigest()[:12]
        rows = [row for row in rows if (row["part"], row["sha12"]) != (part, sha12)]
        rows += [
            {"part": part, "sha12": sha12, "measure": name, "value": value}
            for name, value in values.items()
        ]
    rows.sort(key=lambda row: (row["part"], row["sha12"]))
    CSV.write_text(render_csv(rows), encoding="utf-8")


def _read() -> list[dict[str, str]]:
    with CSV.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
    if tuple(reader.fieldnames or ()) != FIELDS:
        raise SystemExit(f"dyn-896: {CSV.name} has other columns")
    return rows


def build() -> list[dict[str, str]]:
    """The rows of the CSV, after the checks that the verdicts rest on."""
    rows = _read()
    by_file: dict[tuple[str, str], dict[str, str]] = {}
    for row in rows:
        by_file.setdefault((row["part"], row["sha12"]), {})[row["measure"]] = row["value"]
    if {part for part, _sha12 in by_file} != {SCREW, MIRROR}:
        raise SystemExit("dyn-896: the CSV needs both parts")
    for (part, sha12), value in by_file.items():
        if part == SCREW:
            holds = value["L2"] == "pass" and value["closed and manifold"] == "true"
        else:
            holds = (
                int(value["faces"]) > 0
                and value["framed records in CGMGeom"] == "0"
                and value["framed records in CATPrtCont"] == value["different record ids"]
            )
        if not holds:
            raise SystemExit(f"dyn-896: the rows of {part} {sha12} do not hold its verdict")
    return rows


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    lines = ["| " + " | ".join(FIELDS) + " |", "|---|---|---|---:|"]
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
    parser.add_argument("--measure", nargs="+", type=Path, metavar="FILE", help="read the parts")
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.measure:
        measure(args.measure)
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, render_table(build()))
    if args.check:
        if note != want:
            print("dyn-896: FAIL, the table of the note is out of date", file=sys.stderr)
            return 1
        print("dyn-896: ok")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-896: wrote the table of {NOTE.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
