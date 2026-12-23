#!/usr/bin/env python3
"""The Dev parts that fail L2, by cause, and what faces their files hold (dyn-910).

``--scan`` reads the 27 parts that looked possible, the control parts and
``PalmDown5motors2``, and writes ``dyn-910-l2-parts-left.csv``.  The rows of
the parts that other notes cover come from committed CSVs.

Run::

    python scripts/triage/build_dyn910_l2_parts_left.py --scan --corpus-root DIR
    python scripts/triage/build_dyn910_l2_parts_left.py          # the tables of the note
    python scripts/triage/build_dyn910_l2_parts_left.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import math
import struct
import sys
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]

import probe_bulk_stream as bulk  # noqa: E402
from build_issue813_last_two_parts import _framed_references  # noqa: E402

from catpart import stream_pieces  # noqa: E402
from catpart.geometry import composite, e5_planar, early_brep, export  # noqa: E402

NOTE = ROOT / "docs/evidence/2026-12-23-dyn-910-l2-parts-left.md"
DATA = ROOT / "docs/evidence/data"
CSV = DATA / "dyn-910-l2-parts-left.csv"
L2 = DATA / "ab-ec05e84-66f829c-all-dev.csv"
DYN825 = DATA / "dyn-825-reference-plane-no-bounded-face.csv"
DYN129 = DATA / "dyn-129-census.csv"
DYN151 = DATA / "dyn-151-store-probes.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
FIELDS = (
    "sha12", "name", "group", "form", "faces", "reference_planes",
    "axis_system_planes", "other_faces", "verdict", "note",
)  # fmt: skip

G_PLANES = "only reference planes (dyn-825)"
G_NOT_CATIA = "not a CATIA file"
G_OWNER = "no geometry found (#810)"
G_HERE = "looked at again here"
G_PALM = "one degenerate facet (PalmDown5motors2)"
G_CONTROL = "control, passes L2"
FIXED = {
    "89fad3db7102": ("torus caps (#1201)", "has a fix", "NewScrew, read by the torus cap of dyn-896"),
    "8497f19a04c4": ("framed B-rep (#1203)", "open", "its faces are in framed records that no route reads (dyn-896)"),
    "03212512bd13": ("fillets (#1237)", "has a fix", "read by the fillet laws of dyn-909"),
}  # fmt: skip
PALM = "bad44bdf52f5"
#: Parts with solids, two or more for each form of the face test.
CONTROLS = (
    "002e03ea0325", "7defbc3a9392", "221df959a653",  # E5
    "026d67260073", "06df2565c259", "118170412e86",  # framed, relative references
    "0dbe12085caa", "2f59686f3623",  # framed, with ids
    "084841b3a206", "c807a7adb074", "2e1684b0e046",  # early chain
)  # fmt: skip
#: What else the file holds, from the names in it.  The faces are measured.
HOLDS = {
    "01bd888df54c": "the planes of a grid; the plate is not made yet",
    "3b9452edecb4": "the planes of a grid; the plate is not made yet",
    "05fe6c233d50": "two extrusion records that no face names, for a combined curve",
    "1cb43c32e512": "axis systems and points",
    "258b2f1b47a8": "points and lines of a wireframe",
    "8b4ff4016014": "points and lines of a wireframe",
    "94c525cd7c08": "an axis system, a plane and the lines of a sketch",
    "550e4e2673be": "points, short lines and more planes that no face names",
    "7bd0eeed0006": "three offset planes and their intersection lines",
    "540d2d33d9e9": "two points, a line, an offset plane and an axis system",
    "67b37d06c40d": "an empty set with one line",
    "d6aa6e71a25e": "one spline with its points and planes",
    "b859a61d1ab6": "nothing else",
    "ed72c188c83a": "nothing else",
}
for _sha in ("4e8feabe34c9", "65564a9bbcaf", "853788c3cb1f", "9fa8cb5a11b7", "be3ff6914600", "e1cef8ab71c5"):
    HOLDS[_sha] = "the sketch of a steel section, with no face on it"
for _sha in ("17aee4b024b1", "61765d51d3d7", "e7bc62593f30", "e87d1693be70"):
    HOLDS[_sha] = "axis systems, planes and lines of a catalog pipe, with no body"
for _sha in ("989d1329852d", "b1f88de57714", "3590d6f9f029"):
    HOLDS[_sha] = "axis systems, planes and lines of a catalog weld, with no body"

FACE, LOOP, LINE_FORM = 0x5F, 0x62, 0x18
FRAMED_PLANE, E5_LINE_FORM, EARLY_FACE = 0x27, 0x96, 0x200
#: Half the side of an axis-system plane, and of a reference plane (mm).
AXIS_LIMIT, REFERENCE_LIMIT = 1e5, 1e6
#: One face: whether it lies on a plane, and the farthest number of each edge.
Face = tuple[bool, list[float | None]]


def _farthest(payload: bytes, start: int = 0) -> float | None:
    """The largest number of a p-curve; its numbers are at the end of it."""
    count = (len(payload) - start) // 8
    values = struct.unpack(f"<{count}d", payload[len(payload) - 8 * count :])
    return max((abs(v) for v in values if math.isfinite(v) and abs(v) < 1e15), default=None)


def _kind(face: Face) -> str:
    """``reference``, ``axis`` or ``other``: how far *every* edge of a plane is.

    An edge with no readable number says nothing, but one edge must have one.
    """
    on_plane, edges = face
    known = [value for value in edges if value is not None]
    if not on_plane or len(edges) != 4 or not known or min(known) < AXIS_LIMIT * (1 - 1e-9):
        return "other"
    return "reference" if min(known) >= REFERENCE_LIMIT * (1 - 1e-9) else "axis"


def _e5_faces(records: dict[int, tuple[int, bytes]]) -> Iterator[Face]:
    for record_class, payload in records.values():
        if record_class != 0:
            continue
        refs = e5_planar._references(payload)
        if refs is None or len(refs[0]) < 2 or any(ref not in records for ref in refs[0]):
            yield False, []  # a face that does not read is no negative
            continue
        edges: list[float | None] = []
        for loop in refs[0][1:]:
            loop_refs = e5_planar._references(records[loop][1])
            for form in loop_refs[0][: len(loop_refs[0]) // 2 * 2 : 2] if loop_refs else ():
                form_class, form_payload = records.get(form, (0, b""))
                form_refs = e5_planar._references(form_payload) if form_payload else None
                # A curve that is no line belongs to no reference plane.
                line = form_class == E5_LINE_FORM and form_refs is not None
                edges.append(_farthest(form_payload, form_refs[1]) if line else 0.0)
        yield records[refs[0][0]][0] == e5_planar.PLANE, edges


def _early_faces(data: bytes, chain: list[tuple[int, int, int, int]]) -> Iterator[Face]:
    """The faces of an early chain, also when ``early_brep`` refuses the chain."""
    records = {
        record_id: (record_class, early_brep._split(data[offset + 16 : end]))
        for offset, record_id, record_class, end in chain
    }
    for record_class, body in records.values():
        if record_class != EARLY_FACE:
            continue
        if body is None or len(body[0]) < 2:
            yield False, []
            continue
        surface, *loops = body[0]
        edges: list[float | None] = []
        for loop in loops:
            _class, loop_body = records.get(loop, (0, None))
            for form in loop_body[0][: len(loop_body[0]) // 2 * 2 : 2] if loop_body else ():
                form_class, form_body = records.get(form, (0, None))
                line = form_class == E5_LINE_FORM and form_body is not None
                edges.append(_farthest(form_body[1]) if line else 0.0)
        yield records.get(surface, (0,))[0] == e5_planar.PLANE, edges


def _size(first: int) -> int:
    """The bytes of a relative id: 04 and 08 are back by the next one or two."""
    return {4: 2, 8: 3}.get(first, 1)


def _step(raw: bytes) -> int | None:
    """A relative id: bits 0 and 1 say back (01) or forward (11, one more)."""
    if raw[0] & 3 == 1:
        return raw[0] >> 2
    if raw[0] & 3 == 3:
        return -(raw[0] >> 2) - 1
    size = _size(raw[0])
    if size == 1 or len(raw) < size:
        return None
    return int.from_bytes(raw[1:size], "little")


def _relative_references(payload: bytes, record_id: int) -> list[int] | None:
    """The references of a framed record in the form without ids."""
    if not payload or payload[0] < 0x80:
        return None
    refs, offset = [], 1
    for _ in range(payload[0] - 0x80):
        step = _step(payload[offset : offset + 3]) if offset < len(payload) else None
        if step is None:
            return None
        refs.append(record_id - step)
        offset += _size(payload[offset])
    return refs


def _framed_faces(data: bytes) -> tuple[str, list[Face]]:
    """The faces of the length-framed records, and which of their two forms it is.

    With ids, the token of a record is its id.  Without them the token says
    how far the id is from the one before, and so do the references.
    """
    out: list[Face] = []
    forms = set()
    for run in bulk.clusters(data, 0, len(data)):
        frames = bulk.walk(data, run.start, run.end)[0]
        tokens = [bytes(data[frame.payload - frame.width : frame.payload]) for frame in frames]
        steps = [_step(token) if len(token) == _size(token[0]) else None for token in tokens]
        with_ids = 2 * steps.count(None) > len(steps)
        records: dict[int, tuple[int, bytes]] = {}
        record_id = 0
        for frame, token, step in zip(frames, tokens, steps, strict=True):
            record_id = int.from_bytes(token, "little") if with_ids else record_id + (step or 0)
            records[record_id] = frame.cls, bytes(data[frame.payload : frame.end])

        def references(ref: int, records=records, with_ids=with_ids) -> list[int]:
            payload = records[ref][1]
            refs = _framed_references(payload) if with_ids else _relative_references(payload, ref)
            return refs or []

        for face, (record_class, _payload) in records.items():
            if record_class != FACE:
                continue
            surface, *loops = references(face) or [-1]
            edges: list[float | None] = []
            for loop in loops:
                refs = references(loop) if records.get(loop, (0,))[0] == LOOP else []
                for form in refs[: len(refs) // 2 * 2 : 2]:
                    form_class, payload = records.get(form, (0, b""))
                    edges.append(_farthest(payload) if form_class == LINE_FORM else 0.0)
            out.append((records.get(surface, (0,))[0] == FRAMED_PLANE, edges))
            forms.add("framed, with ids" if with_ids else "framed, no ids")
    return " and ".join(sorted(forms)), out


def measure_faces(path: str) -> dict[str, str]:
    data = stream_pieces.in_one_piece(Path(path).read_bytes())
    # All three forms are looked for, so that a part with two would show both.
    found = {
        "E5": list(_e5_faces(e5_planar._record_index(data) or {})),
        "early chain": list(_early_faces(data, early_brep._longest_chain(data))),
    }
    framed, framed_faces = _framed_faces(data)
    found[framed] = framed_faces
    form = " and ".join(name for name, faces in found.items() if faces)
    faces = [face for faces in found.values() for face in faces]
    counts = collections.Counter(_kind(face) for face in faces)
    return {
        "form": form,
        "faces": str(len(faces)),
        "reference_planes": str(counts["reference"]),
        "axis_system_planes": str(counts["axis"]),
        "other_faces": str(counts["other"]),
    }


def measure_palm(path: str) -> dict[str, str]:
    """Why ``PalmDown5motors2`` fails, from the reader and from the bytes."""
    data = Path(path).read_bytes()
    seen: dict[tuple[int, tuple[int, ...]], list] = {}
    triangulate = composite._triangulate

    def spy(elements, records, *args, **kwargs):
        for offset, marker, _normal, counts, refs, _width in records:
            start = 0
            for count in counts:
                loop = tuple(refs[start : start + count])
                start += count
                if len(set(loop)) < len(loop):
                    points = [elements[ref][1] for ref in sorted(set(loop))]
                    seen[offset, loop] = [marker, len(counts), points]
        return triangulate(elements, records, *args, **kwargs)

    composite._triangulate = spy
    try:
        summary, vertices, triangles, _groups = export.export_mesh_with_faces(data)
    finally:
        composite._triangulate = triangulate
    ((offset, loop), (marker, loops, ends)), = seen.items()
    header = struct.unpack_from("<BBBBI", data, offset)
    assert header == (1, marker, loops, 0xFF, 3 * loops)
    end = offset + 20 + 2 * header[4]
    assert data[end] == 1 and data[end + 3] == 0xFF  # the next record starts there
    edge = {tuple(point) for point in ends}
    uses = sum(len(edge & {tuple(vertices[i]) for i in t}) == 2 for t in triangles)
    zero = 0
    for a, b, c in (tuple(vertices[i] for i in triangle) for triangle in triangles):
        u, v = ([p[i] - a[i] for i in range(3)] for p in (b, c))
        zero += all(u[i - 2] * v[i - 1] == u[i - 1] * v[i - 2] for i in range(3))
    mesh = summary["mesh"]
    return {
        "form": "composite store",
        "faces": "", "reference_planes": "", "axis_system_planes": "", "other_faces": "",
        "note": (
            f"triangles {len(triangles)}; of zero area {zero}; manifold {str(mesh['manifold']).lower()}; "
            f"open edges {mesh['boundary_edge_count']}; counted as degenerate "
            f"{summary['degenerate_triangle_count']}: loop {loop[0]} {loop[1]} {loop[2]} of the record "
            f"0x{marker:02x} of {loops} triangles at byte {offset}; other triangles on its edge {uses}"
        ),
    }  # fmt: skip


def _worker(job: tuple[str, str]) -> dict[str, str]:
    kind, path = job
    return (measure_palm if kind == "palm" else measure_faces)(path)


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def frame() -> dict[str, dict[str, str]]:
    """The failing parts, each with its group, from committed CSVs."""
    failing = {row["sha256"][:12] for row in _rows(L2) if row["head_status"] != "pass"}
    planes = {row["sha256"][:12]: row for row in _rows(DYN825) if row["outcome"] == "documented-negative"}
    stubs = {row["sha256"][:12] for row in _rows(DYN129) if row["disposition"] == "stub"}
    owner = {row["sha256"][:12] for row in _rows(DYN151) if row["verdict"] == "probado-sin-geometria"}
    out: dict[str, dict[str, str]] = {}
    for sha in sorted(failing):
        row = dict.fromkeys(FIELDS, "")
        if sha in FIXED:
            row["group"], row["verdict"], row["note"] = FIXED[sha]
        elif sha == PALM:
            row["group"], row["verdict"] = G_PALM, "waits for the owner"
        elif sha in planes:
            source = planes[sha]
            row["group"], row["verdict"], row["form"] = G_PLANES, "negative", "E5"
            row["faces"], row["reference_planes"] = source["faces"], source["faces_unbounded"]
            row["other_faces"] = str(int(source["faces"]) - int(source["faces_unbounded"]))
        elif sha in stubs:
            row["group"], row["verdict"], row["form"] = G_NOT_CATIA, "negative", "none"
        elif sha in owner:
            row["group"], row["verdict"] = G_OWNER, "waits for the owner"
            if sha == "5983e0b638d3":
                row["note"] = "gets a mesh from the laws of dyn-909, which were written for another part"
        else:
            row["group"], row["verdict"], row["note"] = G_HERE, "negative", HOLDS[sha]
        out[sha] = row
    return out


def scan(corpus_root: Path, jobs: int) -> None:
    rows = frame()
    for sha in CONTROLS:
        rows[sha] = dict.fromkeys(FIELDS, "") | {"group": G_CONTROL, "verdict": "has bounded faces"}
    manifest = {row["sha256"][:12]: row for row in _rows(MANIFEST) if row["split"] == "dev"}
    work = {}
    for sha, row in rows.items():
        entry = manifest[sha]
        row["sha12"], row["name"] = sha, entry["path"].rsplit("/", 1)[-1]
        if row["group"] in (G_HERE, G_CONTROL, G_PALM, G_NOT_CATIA):
            path = corpus_root / entry["local_path"]
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise SystemExit(f"dyn-910: {path} is not the file of the manifest")
            if row["group"] == G_NOT_CATIA:
                assert not data.startswith(b"V5_CFV2")
                web = data.lstrip()[:15].lower() == b"<!doctype html>"
                row["note"] = "a web page saved under this name" if web else "a short text file"
            else:
                work[sha] = ("palm" if sha == PALM else "faces", str(path))
    with ProcessPoolExecutor(jobs) as pool:
        for sha, result in zip(work, pool.map(_worker, work.values()), strict=True):
            rows[sha] |= result
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(sorted(rows.values(), key=lambda row: (row["group"] == G_CONTROL, row["group"], row["sha12"])))
    CSV.write_text(buf.getvalue(), encoding="utf-8")


def build() -> list[dict[str, str]]:
    """The rows of the CSV, after the checks that the verdicts rest on."""
    rows = _rows(CSV)
    if tuple(rows[0]) != FIELDS:
        raise SystemExit("dyn-910: the CSV has other columns")
    want = frame()
    left = [row for row in rows if row["group"] != G_CONTROL]
    if {row["sha12"]: row["group"] for row in left} != {sha: row["group"] for sha, row in want.items()}:
        raise SystemExit("dyn-910: the CSV does not have the parts that fail L2")
    for row in rows:
        if row["verdict"] == "negative" and row["group"] != G_NOT_CATIA:
            planes = int(row["reference_planes"]) + int(row["axis_system_planes"] or 0)
            if row["other_faces"] != "0" or planes != int(row["faces"]) or planes < 3:
                raise SystemExit(f"dyn-910: {row['sha12']} is no negative")
    for form in {row["form"] for row in left if row["group"] == G_HERE}:
        control = [row for row in rows if row["group"] == G_CONTROL and row["form"] == form]
        if len(control) < 2 or any(int(row["other_faces"]) == 0 for row in control):
            raise SystemExit(f"dyn-910: the control of the form {form} finds no bounded face")
    return rows


def _table(fields: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    lines = ["| " + " | ".join(fields) + " |", "|" + "---|" * len(fields)]
    lines += ["| " + " | ".join(row[name] for name in fields) + " |" for row in rows]
    return "\n".join(lines)


def tables() -> dict[str, str]:
    rows = build()
    counts = collections.Counter(
        (row["group"], row["verdict"]) for row in rows if row["group"] != G_CONTROL
    )
    groups = [
        {"group": group, "verdict": verdict, "parts": str(count)}
        for (group, verdict), count in counts.most_common()
    ]
    groups.append({"group": "**all**", "verdict": "", "parts": str(sum(counts.values()))})
    faces = FIELDS[:2] + FIELDS[3:8]
    return {
        "groups": _table(("group", "verdict", "parts"), groups),
        "faces": _table((*faces, "note"), [row for row in rows if row["group"] == G_HERE]),
        "control": _table(faces, [row for row in rows if row["group"] == G_CONTROL]),
        "palm": _table(("sha12", "name", "note"), [row for row in rows if row["group"] == G_PALM]),
    }


def splice(note: str) -> str:
    for name, table in tables().items():
        begin = f"<!-- dyn-910:{name}:begin (written by the builder from the CSV; do not edit) -->"
        end = f"<!-- dyn-910:{name}:end -->"
        head, found, rest = note.partition(begin + "\n")
        _old, closed, tail = rest.partition(end)
        if not found or not closed:
            raise SystemExit(f"dyn-910: the markers of the table {name} are not in the note")
        note = f"{head}{begin}\n{table}\n{end}{tail}"
    return note


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scan", action="store_true", help="read the corpus")
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.scan:
        if args.corpus_root is None:
            parser.error("--scan needs --corpus-root")
        scan(args.corpus_root, args.jobs)
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note)
    if args.check:
        if note != want:
            print("dyn-910: FAIL, a table of the note is out of date", file=sys.stderr)
            return 1
        print("dyn-910: ok")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
