#!/usr/bin/env python3
"""Census of the B-rep in the length-framed records of ``CATPrtCont`` (dyn-902, #1203).

``--measure CORPUS_ROOT`` reads the Dev parts of the manifest that are there
and writes, in ``docs/evidence/data``:

* ``dyn-902-framed-brep-parts.csv``: one row per part with framed records;
* ``dyn-902-framed-brep-laws.csv``: one row per law, with a control.

``--ab FILE`` copies the L2 status of today into the first one, from a CSV of
``ab_run.py``.  Without options it writes the tables of the note, and
``--check`` compares them.
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import itertools
import math
import signal
import struct
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]

import probe_bulk_stream as bulk  # noqa: E402
from build_issue813_last_two_parts import _framed_references  # noqa: E402

from catpart.geometry import e5_planar, grid  # noqa: E402

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-902-framed-brep-census.md"
PARTS = ROOT / "docs/evidence/data/dyn-902-framed-brep-parts.csv"
LAWS = ROOT / "docs/evidence/data/dyn-902-framed-brep-laws.csv"
MARKS = {
    name: (
        f"<!-- dyn-902:{name}:begin (written by the builder from the CSV; do not edit) -->",
        f"<!-- dyn-902:{name}:end -->",
    )
    for name in ("parts-table", "laws-table")
}

FACE, LOOP, EDGE, VERTEX = 0x5F, 0x62, 0x5E, 0x5D
PLANE, CYLINDER = 0x27, 0x28
LINE_FORM, PARAMETERS = 0x18, 0x06
#: What a face can lie on, by class.
SURFACES = {
    0x27: "plane",
    0x28: "cylinder",
    0x29: "cone",
    0x2A: "sphere",
    0x2B: "torus",
    0x2C: "extrusion",
    0x2E: "wrapped_nurbs",
    0x30: "offset",
    0x34: "nurbs",
    0x37: "fillet",
    0x3B: "chamfer",
}
PART_FIELDS = (
    "sha12",
    "form",
    "records",
    "tokens",
    "faces",
    "reference_faces",
    "loops",
    "edges",
    "vertices",
    "references",
    "named_references",
    *(f"faces_on_{name}" for name in SURFACES.values()),
    "faces_on_other",
    *(f"{name}_records" for name in SURFACES.values()),
    "l2",
)
LAW_FIELDS = ("law", "parts", "cases", "hold", "control", "control_cases", "control_hold")
TOL_MM = 1e-6
PART_LIMIT_S = 120

Point = tuple[float, float, float]
Records = dict[int, tuple[int, bytes]]


def framed(data) -> list[tuple[int, int, bytes]]:
    """Token, class and payload of every framed record of ``CATPrtCont``."""
    return [
        (
            int.from_bytes(data[frame.payload - frame.width : frame.payload], "little"),
            frame.cls,
            bytes(data[frame.payload : frame.end]),
        )
        for start, end in grid.regions(data)
        for cluster in bulk.clusters(data, start, end)
        for frame in bulk.walk(data, cluster.start, cluster.end)[0]
    ]


def split(payload: bytes) -> tuple[list[int], bytes] | None:
    """The reference list of a record, and the bytes after it."""
    refs = _framed_references(payload)
    if refs is None:
        return None
    offset = 1
    for _ in refs:
        tag = payload[offset]
        offset += 1 + (0 if tag >= 0x80 else (tag & 0x38).bit_count())
    return refs, payload[offset:]


def parameters(payload: bytes) -> dict[int, float]:
    """Form id -> value: after the ids, a count, then a number and a mark for each.

    The mark is one byte, or four as in E5.
    """
    parts = split(payload)
    if parts is None:
        return {}
    refs, tail = parts
    if not refs or tail[:1] != bytes((0x80 + len(refs),)):
        return {}
    step, left = divmod(len(tail) - 1, len(refs))
    if left or step not in (9, 12):
        return {}
    return {
        ref: struct.unpack_from("<d", tail, 1 + step * index)[0]
        for index, ref in enumerate(refs)
    }


def line_uv(tail: bytes, value: float, one_kind: bool = False) -> tuple[float, float] | None:
    """The (u, v) of a ``0x18`` line form at a parameter.

    Kind 0: u0, v0, du, dv and the two limits.  Kind 1: u, and v is the
    parameter.  Kind 2: v, and u is the parameter.  A kind is one byte,
    ``4 * kind + 1``, or a number of two bytes.  ``one_kind`` reads kind 2 as
    kind 1, and is the control.
    """
    kind, numbers = line_kind(tail)
    if kind == 0 and len(numbers) == 48:
        u, v, du, dv = struct.unpack_from("<4d", numbers)
        return u + du * value, v + dv * value
    if kind in (1, 2) and len(numbers) == 24:
        fixed = struct.unpack_from("<d", numbers)[0]
        return (fixed, value) if kind == 1 or one_kind else (value, fixed)
    return None


def line_kind(tail: bytes) -> tuple[int | None, bytes]:
    if len(tail) % 8 == 1 and tail[0] & 3 == 1:
        return tail[0] >> 2, tail[1:]
    if len(tail) % 8 == 2:
        return int.from_bytes(tail[:2], "little"), tail[2:]
    return None, b""


def vertex_points(
    records: Records, one_kind: bool = False
) -> tuple[dict[int, list[Point]], set[int]]:
    """For each vertex, one point per edge and line form that gives one.

    The second value is the vertices with a point from a form of kind 1 or 2.
    """
    points = collections.defaultdict(list)
    short = set()
    for record_class, payload in records.values():
        if record_class != EDGE or (parts := split(payload)) is None:
            continue
        if len(parts[0]) != 5:
            continue
        _curve, *ends, start, stop = parts[0]
        for vertex, key in zip(ends, (start, stop)):
            if records.get(key, (0,))[0] != PARAMETERS:
                continue
            for form, value in parameters(records[key][1]).items():
                if records.get(form, (0,))[0] != LINE_FORM:
                    continue
                refs, tail = split(records[form][1])
                surface = records.get(refs[0])
                uv = line_uv(tail, value, one_kind)
                if surface is None or uv is None:
                    continue
                point = None
                if surface[0] == PLANE:
                    point = e5_planar._plane_point(surface[1], *uv)
                elif surface[0] == CYLINDER:
                    basis = e5_planar._cylinder_basis(surface[1])
                    point = basis and e5_planar._cylinder_point(basis, *uv)
                if point:
                    points[vertex].append(point)
                    if line_kind(tail)[0] != 0:
                        short.add(vertex)
    return points, short


def reference_faces(records: Records) -> int:
    """Faces with a corner 1 km or more away: the three planes of a new part."""
    points, _short = vertex_points(records)
    count = 0
    for kind, payload in records.values():
        if kind != FACE or (face := split(payload)) is None:
            continue
        edges = [
            edge
            for loop in face[0][1:]
            for edge in (split(records.get(loop, (0, b""))[1]) or ([], b""))[0]
            if records.get(edge, (0,))[0] == EDGE
        ]
        corners = [
            point
            for edge in edges
            for vertex in (split(records[edge][1]) or ([], b""))[0][1:3]
            for point in points.get(vertex, ())
        ]
        count += any(max(map(abs, point)) >= 1e6 for point in corners)
    return count


def spread(points: list[Point]) -> float:
    return max(math.dist(a, b) for a, b in itertools.combinations(points, 2))


def laws(data, records: Records) -> dict[str, tuple[int, int, int, int]]:
    """Law -> cases, how many hold, control cases, how many of those hold."""
    out: dict[str, tuple[int, int, int, int]] = {}
    points, short = vertex_points(records)
    misread, _short = vertex_points(records, one_kind=True)
    shared = [vertex for vertex in short if len(points[vertex]) > 1]
    out["the edges of a vertex end at one point"] = (
        len(shared),
        sum(spread(points[vertex]) <= TOL_MM for vertex in shared),
        len(shared),
        sum(spread(misread[vertex]) <= TOL_MM for vertex in shared),
    )

    from catpart.geometry.export import export_mesh_with_faces

    try:
        mesh = {tuple(p) for p in export_mesh_with_faces(data)[1]}
    except Exception:  # noqa: BLE001 - a part with no mesh has no control
        mesh = set()
    found = [some[0] for some in points.values()]
    if mesh and found:
        cells = {tuple(round(value, 2) for value in point) for point in mesh}

        def near(shift: float) -> int:
            steps = (-0.01, 0.0, 0.01)
            return sum(
                any(
                    tuple(round(p[i] + shift + step[i], 2) for i in range(3)) in cells
                    for step in itertools.product(steps, repeat=3)
                )
                for p in found
            )

        out["the vertex is a vertex of the mesh"] = (len(found), near(0.0), len(found), near(0.5))
    return out


def measure_part(job: tuple[str, Path]) -> tuple[dict[str, str], dict] | None:
    sha12, path = job

    def stop(*_args: object) -> None:
        raise TimeoutError

    signal.signal(signal.SIGALRM, stop)
    signal.alarm(PART_LIMIT_S)
    try:
        return _measure(sha12, path.read_bytes())
    except TimeoutError:
        return dict.fromkeys(PART_FIELDS, "") | {"sha12": sha12, "form": "timeout"}, {}
    finally:
        signal.alarm(0)


def _measure(sha12: str, data: bytes) -> tuple[dict[str, str], dict] | None:
    frames = framed(data)
    if not frames:
        return None
    records = {token: (kind, payload) for token, kind, payload in frames}
    kinds = collections.Counter(kind for _token, kind, _payload in frames)
    row = dict.fromkeys(PART_FIELDS, "0") | {"sha12": sha12, "l2": ""}
    row |= {"records": str(len(frames)), "tokens": str(len(records))}
    row |= {f"{name}_records": str(kinds[kind]) for kind, name in SURFACES.items()}
    for name, kind in (("faces", FACE), ("loops", LOOP), ("edges", EDGE), ("vertices", VERTEX)):
        row[name] = str(kinds[kind])
    # With ids, no token repeats. Without them, the token is one short number.
    row["form"] = "ids" if len(frames) == len(records) else "no ids"
    if not kinds[FACE]:
        row["form"] = "no faces"
    if row["form"] != "ids":
        return row, {}
    total = named = 0
    surfaces = collections.Counter()
    for kind, payload in records.values():
        if kind not in (FACE, LOOP, EDGE, VERTEX) or (parts := split(payload)) is None:
            continue
        total += len(parts[0])
        named += sum(ref in records for ref in parts[0])
        if kind == FACE and parts[0][0] in records:
            surfaces[SURFACES.get(records[parts[0][0]][0], "other")] += 1
    row |= {"references": str(total), "named_references": str(named)}
    row |= {f"faces_on_{name}": str(count) for name, count in surfaces.items()}
    row["reference_faces"] = str(reference_faces(records))
    return row, laws(data, records)


def measure(corpus: Path) -> None:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        jobs = [
            (row["sha256"][:12], corpus / row["local_path"])
            for row in csv.DictReader(fh)
            if row["split"] == "dev" and row["local_path"].lower().endswith(".catpart")
        ]
    jobs = [job for job in jobs if job[1].is_file()]
    rows, counts = [], collections.defaultdict(list)
    with Pool() as pool:
        for result in pool.imap_unordered(measure_part, jobs):
            if result is not None:
                rows.append(result[0])
                for law, numbers in result[1].items():
                    counts[law].append(numbers)
    rows.sort(key=lambda row: row["sha12"])
    PARTS.write_text(render_csv(PART_FIELDS, rows), encoding="utf-8")
    table = []
    for law, numbers in sorted(counts.items()):
        cases, hold, control, control_hold = (sum(column) for column in zip(*numbers))
        table.append(
            {
                "law": law,
                "parts": str(sum(n[0] > 0 for n in numbers)),
                "cases": str(cases),
                "hold": str(hold),
                "control": CONTROLS[law],
                "control_cases": str(control),
                "control_hold": str(control_hold),
            }
        )
    LAWS.write_text(render_csv(LAW_FIELDS, table), encoding="utf-8")
    print(f"dyn-902: read {len(jobs)} parts, {len(rows)} with framed records")


SUMS = ("records", "faces", "reference_faces", "edges")
CONTROLS = {
    "the edges of a vertex end at one point": "kind 2 of the line forms read as kind 1",
    "the vertex is a vertex of the mesh": "the vertices moved by 0.5 mm on each axis",
}


def add_ab(path: Path) -> None:
    with path.open(newline="", encoding="utf-8") as fh:
        status = {
            row["sha256"][:12]: row["head_status"]
            for row in csv.DictReader(fh)
            if row["level"] == "l2"
        }
    rows = _read(PARTS, PART_FIELDS)
    for row in rows:
        row["l2"] = status.get(row["sha12"], "")
    PARTS.write_text(render_csv(PART_FIELDS, rows), encoding="utf-8")


def _read(path: Path, fields: tuple[str, ...]) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
    if tuple(reader.fieldnames or ()) != fields:
        raise SystemExit(f"dyn-902: {path.name} has other columns")
    return rows


def render_csv(fields: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def tables() -> dict[str, str]:
    rows = _read(PARTS, PART_FIELDS)
    lines = [
        "| form | parts | fail L2 | records | faces | of them, reference planes | edges |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for form in ("ids", "no ids", "no faces", "timeout"):
        some = [row for row in rows if row["form"] == form]
        if some:
            sums = [sum(int(row[name] or 0) for row in some) for name in SUMS]
            if form != "ids":
                sums[2] = "not read"
            fails = sum(row["l2"] not in ("pass", "") for row in some)
            lines.append(f"| {form} | {len(some)} | {fails} | " + " | ".join(map(str, sums)) + " |")
    whole = [row for row in rows if row["form"] == "ids"]
    lines += ["", "| surface | faces, form with ids | records, all forms | parts, all forms |"]
    lines += ["|---|---:|---:|---:|"]
    for name in SURFACES.values():
        faces = sum(int(row[f"faces_on_{name}"]) for row in whole)
        count = [int(row[f"{name}_records"] or 0) for row in rows]
        lines.append(f"| {name} | {faces} | {sum(count)} | {sum(n > 0 for n in count)} |")
    lines.append(f"| other | {sum(int(row['faces_on_other']) for row in whole)} | | |")
    law_lines = ["| " + " | ".join(LAW_FIELDS) + " |", "|---|---:|---:|---:|---|---:|---:|"]
    law_lines += ["| " + " | ".join(r[f] for f in LAW_FIELDS) + " |" for r in _read(LAWS, LAW_FIELDS)]
    return {"parts-table": "\n".join(lines), "laws-table": "\n".join(law_lines)}


def splice(note: str) -> str:
    """The note with each table between its two marks."""
    for name, table in tables().items():
        begin, end = MARKS[name]
        head, sep, rest = note.partition(begin + "\n")
        _, sep2, tail = rest.partition(end)
        if not sep or not sep2:
            raise SystemExit(f"{NOTE.relative_to(ROOT)}: the marks of {name} are not there")
        note = f"{head}{begin}\n{table}\n{end}{tail}"
    return note


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--measure", type=Path, metavar="CORPUS_ROOT", help="read the parts")
    parser.add_argument("--ab", type=Path, metavar="FILE", help="add the L2 status")
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.measure:
        measure(args.measure)
    if args.ab:
        add_ab(args.ab)
    if (args.measure or args.ab) and not NOTE.exists():
        return 0
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note)
    if args.check:
        if note != want:
            print("dyn-902: FAIL, a table of the note is out of date", file=sys.stderr)
            return 1
        print("dyn-902: ok")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-902: wrote the tables of {NOTE.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
