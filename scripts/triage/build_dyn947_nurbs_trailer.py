#!/usr/bin/env python3
"""dyn-947: what follows the poles of a packed B-spline surface (#1175).

``--build PART...`` writes two CSVs from the named Dev parts: how many framed
class-0x34 records of each part end in each trailer, and, for every face on a
surface whose trailer is longer than 141 bytes, how far from that surface are
(a) points of its edges taken from the *neighbouring* surfaces and (b) the
vertices of the mesh group that lies on it.  ``--check`` compares the totals in
the committed note with the CSVs and opens no part.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import math
import sys
from pathlib import Path

from catpart.brep import framed_solid as fs
from catpart.brep import stored_solid as ss
from catpart.brep.stored_topology import EDGE, FACE
from catpart.geometry.export import export_mesh_with_faces
from catpart.stream_pieces import in_one_piece

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-947-nurbs-trailer.md"
TRAILERS = ROOT / "docs/evidence/data/dyn-947-nurbs-trailers.csv"
FACES = ROOT / "docs/evidence/data/dyn-947-nurbs-trailer-faces.csv"
TRAILER_FIELDS = ["sha12", "bytes", "form", "records"]
FACE_FIELDS = [
    "sha12",
    "face",
    "neighbour_points",
    "max_point_mm",
    "mesh_vertices",
    "max_mesh_mm",
]
#: A mesh group belongs to a surface when its sampled vertices are this near.
ON_SURFACE_MM = 0.01


def records_after_poles(data: bytes):
    """``(tail, by_id, bytes after the poles)`` of each framed packed surface."""
    for run in fs._runs(data):
        tokens = [token for token, *_rest in run]
        by_id = len(set(tokens)) == len(tokens)
        places = tokens if by_id else fs._places(data, run)
        if places is None:
            continue
        for place, (_token, record_class, start, end) in zip(places, run, strict=True):
            if record_class != 0x34:
                continue
            payload = bytes(data[start:end])
            named = fs.references(payload) if by_id else fs._references(0x34, payload, place)
            if named is None:
                continue
            tail = payload[named[1] :]
            lanes, at = [], 0
            for _ in range(2):
                lane = fs._lane(tail, at, by_id)
                if lane is None:
                    break
                lanes.append(lane)
                at = lane[4]
            if len(lanes) != 2 or tail[at : at + 1] not in (b"\x01", b"\x05"):
                continue
            size = 24 if tail[at] == 1 else 32
            for degree, _knots, counts, _base, _end in lanes:
                size *= sum(counts) - degree - 1
            yield tail, by_id, len(tail) - at - 1 - size


def form(trailer: bytes) -> str:
    """The hex of the three flags and of the numbers and options, or ``other``."""
    if trailer[:1] == b"\x05" and trailer[68:71] in (b"\1\1\1", b"\5\5\1"):
        return f"{trailer[68:71].hex()}-{trailer[135:].hex()}"
    return "other"


def nearest(surface, point, grid) -> float:
    """The distance from ``point``: the best of a grid, then Gauss-Newton."""
    (us, vs, samples) = grid
    best, u, v = min((math.dist(point, q), u, v) for u, v, q in samples)
    for _ in range(30):
        u0, u1 = max(us[0], u - 1e-6), min(us[1], u + 1e-6)
        v0, v1 = max(vs[0], v - 1e-6), min(vs[1], v + 1e-6)
        a = [(x - y) / (u1 - u0) for x, y in zip(surface.point(u1, v), surface.point(u0, v))]
        b = [(x - y) / (v1 - v0) for x, y in zip(surface.point(u, v1), surface.point(u, v0))]
        r = [x - y for x, y in zip(point, surface.point(u, v))]
        aa, ab, bb, ar, br = (math.sumprod(x, y) for x, y in ((a, a), (a, b), (b, b), (a, r), (b, r)))
        det = aa * bb - ab * ab
        if abs(det) < 1e-18:
            break
        nu = min(us[1], max(us[0], u + (bb * ar - ab * br) / det))
        nv = min(vs[1], max(vs[0], v + (aa * br - ab * ar) / det))
        distance = math.dist(point, surface.point(nu, nv))
        if not distance < best:
            break
        u, v, best = nu, nv, distance
    return best


def neighbour_points(store: ss.Store, loops, surface_id: int) -> list:
    """Seven points of each edge of a face, from every form on another surface."""
    points = []
    for loop_id in loops:
        for edge, _sense in store.topology.loop(loop_id) or []:
            try:
                curve = store.ends(edge)[0]
                ends = [store._parameters(i) for i in store.topology.parts(edge, EDGE)[0][3:]]
                for index, form_id in enumerate(store.forms(curve)):
                    keys = (form_id, curve) if index == 0 else (form_id,)
                    low, high = (next((e[k] for k in keys if k in e), None) for e in ends)
                    if low is None or high is None:
                        continue
                    on = store.form(form_id)
                    if on.surface_id == surface_id:
                        continue
                    other = store.surface(on.surface_id)
                    first, last = on.parameter(*low), on.parameter(*high)
                    points += [
                        other.point(*on.uv(first + (last - first) * k / 6)) for k in range(7)
                    ]
            except ss.Unread:
                continue
    return points


def read_part(path: Path) -> tuple[list[dict], list[dict]]:
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()[:12]
    data = in_one_piece(raw)
    counts: collections.Counter = collections.Counter()
    longer = set()
    for tail, by_id, after in records_after_poles(data):
        if not 141 <= after <= 143:
            continue
        counts[after, form(tail[-after:])] += 1
        if after > 141 and (found := fs._spline_surface(0, tail, by_id)) is not None:
            longer.add(b"\x80" + found)
    trailers = [
        {"sha12": sha, "bytes": after, "form": kind, "records": n}
        for (after, kind), n in sorted(counts.items())
    ]
    faces: list[dict] = []
    if not longer:
        return trailers, faces
    store = ss.Store(fs.read_framed_records(data))
    ids = {
        i
        for i, (c, p) in store._e5.items()
        if c == ss.NURBS & 0xFF and any(p.endswith(k[1:]) for k in longer)
    }
    _summary, vertices, _triangles, groups = export_mesh_with_faces(data)
    for face_id in sorted(store._e5):
        parts = store.topology.parts(face_id, FACE)
        if not parts or not parts[0] or parts[0][0] not in ids:
            continue
        surface = store.surface(parts[0][0])
        us = surface.frame["u_knots"][0], surface.frame["u_knots"][-1]
        vs = surface.frame["v_knots"][0], surface.frame["v_knots"][-1]
        samples = []
        for i in range(61):
            for j in range(61):
                u = us[0] + (us[1] - us[0]) * i / 60
                v = vs[0] + (vs[1] - vs[0]) * j / 60
                samples.append((u, v, surface.point(u, v)))
        grid = us, vs, samples
        points = neighbour_points(store, parts[0][1:], parts[0][0])
        low = [min(q[k] for *_uv, q in samples) - ON_SURFACE_MM for k in range(3)]
        high = [max(q[k] for *_uv, q in samples) + ON_SURFACE_MM for k in range(3)]
        count, worst = 0, ""
        for group in groups:
            used = [vertices[i] for i in sorted({i for t in group.triangles for i in t})]
            if len(used) <= count or not all(
                low[k] <= p[k] <= high[k] for p in used for k in range(3)
            ):
                continue
            some = used[:: max(1, len(used) // 12)]
            if max(nearest(surface, p, grid) for p in some) > ON_SURFACE_MM:
                continue
            count = len(used)
            checked = used[:: max(1, len(used) // 200)]
            worst = f"{max(nearest(surface, p, grid) for p in checked):.2e}"
        faces.append(
            {
                "sha12": sha,
                "face": face_id,
                "neighbour_points": len(points),
                "max_point_mm": f"{max(nearest(surface, p, grid) for p in points):.2e}"
                if points
                else "",
                "mesh_vertices": count,
                "max_mesh_mm": worst,
            }
        )
    return trailers, faces


def write(path: Path, fields: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def table() -> str:
    """The totals that the note quotes, from the committed CSVs."""
    trailers = list(csv.DictReader(TRAILERS.open(encoding="utf-8")))
    faces = list(csv.DictReader(FACES.open(encoding="utf-8")))
    totals: collections.Counter = collections.Counter()
    parts: collections.defaultdict = collections.defaultdict(set)
    for row in trailers:
        key = row["bytes"], row["form"]
        totals[key] += int(row["records"])
        parts[key].add(row["sha12"])
    lines = ["| Bytes | Form | Records | Parts |", "|---:|---|---:|---:|"]
    lines += [f"| {b} | `{f}` | {n} | {len(parts[b, f])} |" for (b, f), n in sorted(totals.items())]
    lines += [
        "",
        "| Part | Faces | Neighbour points | Max, mm | Faces with mesh | Max, mm |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for sha in sorted({row["sha12"] for row in faces}):
        own = [row for row in faces if row["sha12"] == sha]
        meshed = [row for row in own if int(row["mesh_vertices"])]
        point = max(float(row["max_point_mm"]) for row in own if row["max_point_mm"])
        mesh = max((float(row["max_mesh_mm"]) for row in meshed), default=None)
        lines.append(
            f"| `{sha}` | {len(own)} | {sum(int(r['neighbour_points']) for r in own)} "
            f"| {point:.1e} | {len(meshed)} | {'none' if mesh is None else f'{mesh:.1e}'} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", nargs="+", type=Path, metavar="PART")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--table", action="store_true")
    args = parser.parse_args(argv)
    if args.build:
        trailers, faces = {}, {}
        for path in args.build:
            part_trailers, part_faces = read_part(path)
            trailers |= {(r["sha12"], r["bytes"], r["form"]): r for r in part_trailers}
            faces |= {(r["sha12"], r["face"]): r for r in part_faces}
            print(path.name, len(part_trailers), len(part_faces), flush=True)
        write(TRAILERS, TRAILER_FIELDS, [trailers[k] for k in sorted(trailers)])
        write(FACES, FACE_FIELDS, [faces[k] for k in sorted(faces)])
        return 0
    if args.table:
        print(table())
        return 0
    note = NOTE.read_text(encoding="utf-8")
    if any(part not in note for part in table().split("\n\n")):
        print("dyn-947: the note does not have the totals of the CSVs", file=sys.stderr)
        return 1
    print("dyn-947: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
