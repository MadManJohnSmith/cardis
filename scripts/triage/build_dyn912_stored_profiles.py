#!/usr/bin/env python3
"""Stored B-spline curves, revolutions and extrusions over Dev (dyn-912, #1232).

``--measure CORPUS_ROOT`` runs :mod:`catpart.brep.stored_profiles` on every Dev
part of the manifest that is there with its own sha256, and writes, in
``docs/evidence/data``:

* ``dyn-912-stored-profiles-files.csv``: per part, store and class, the records
  and how many keep the law;
* ``dyn-912-stored-profiles-checks.csv``: per part, store and check, how many
  cases hold, and how many hold for the control;
* ``dyn-912-stored-profiles-distinct.csv``: how many cases of each check are
  distinct, because many parts are copies or versions of others;
* ``dyn-912-stored-profiles-records.csv``: the first one, summed over the parts;
* ``dyn-912-stored-profiles-claims.csv``: the claims, for ``fitness/l3.py``.

It writes the tables of the note too.  ``--check`` needs no corpus: it makes
the last two and the tables again from the first three files and compares.

The checks use a record other than the one under test:

* **range**: a surface names a part of its profile curve by segment and
  offset.  It has to be the range that the curve record itself gives.
* **edge**: an edge has one p-curve on each of its two surfaces.  Both have to
  give the same 3D points, at the two ends and in the middle.  The edges
  between two surfaces of the same class count apart, because there one reader
  reads both.
* **meridian**: the profile of a revolution lies in one plane with the axis.
* **curve range**: the parameter records of the edges on a curve have to give
  the ends of its range.
* **curve point**: a point of a curve, at a vertex or at an edge of a surface
  that it sweeps, has to be the point that another curve gives there.
* **mesh**: a surface that a curve sweeps has vertices of the mesh on it.
* **reference**: in a run without ids, the profile that a surface names has to
  be a curve, and an edge has to name two vertices and two parameter records.

An ellipse p-curve can hold a longer range than its edge, so an edge with one
is not compared.  A profile on a surface other than a plane is not evaluated.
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
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.brep import spline_geometry  # noqa: E402
from catpart.brep import stored_profiles as sp  # noqa: E402
from catpart.geometry import e5_planar  # noqa: E402

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-912-stored-profiles.md"
DATA = ROOT / "docs/evidence/data"
FILES = DATA / "dyn-912-stored-profiles-files.csv"
CHECKS = DATA / "dyn-912-stored-profiles-checks.csv"
RECORDS = DATA / "dyn-912-stored-profiles-records.csv"
DISTINCT = DATA / "dyn-912-stored-profiles-distinct.csv"
CLAIMS = DATA / "dyn-912-stored-profiles-claims.csv"
MARKS = {
    name: (
        f"<!-- dyn-912:{name}:begin (written by the builder from the CSV; do not edit) -->",
        f"<!-- dyn-912:{name}:end -->",
    )
    for name in ("records-table", "claims-table")
}

FILE_FIELDS = ("sha12", "store", "class", "records", "valid")
RECORD_FIELDS = ("class", "store", "parts", "records", "valid")
DISTINCT_FIELDS = ("check", "kind", "distinct")
CHECK_FIELDS = ("sha12", "store", "check", "kind", "cases", "hold", "hold_1e6", "control_hold")
CLAIM_FIELDS = (
    "claim",
    "construct",
    "statement",
    "scope",
    "observations",
    "passes",
    "distinct",
    "rate",
    "label",
    "parts",
    "control",
    "control_cases",
    "control_passes",
    "not_compared",
    "note",
)

POINT_TOL = 1e-3  # surface_fit.TOL_MM, unchanged
EXACT_TOL = 1e-6  # the dyn-140 seam tolerance, unchanged
RANGE_TOL = 1e-9  # relative to the parameter
SAMPLES = 1024  # points of a profile against the mesh
MESH_VERTICES = 10  # a surface with fewer mesh vertices has no support

WRAPPER, LINE, ELLIPSE, HERMITE_2D, BSPLINE_2D = 0xC0, 0x96, 0x98, 0xA0, 0xAA
PLANE, CYLINDER, PARAMETERS, VERTEX_USE = 0xC8, 0xC9, 0x0E, 0x0D
SHORT_EDGE, SHORT_VERTEX = -0x5E, -0x5D
CURVES_3D = (sp.BSPLINE, sp.HERMITE)
SWEEPS = (sp.EXTRUSION, sp.REVOLUTION)
#: Class of a framed record -> its E5 twin.  Another class gets a minus sign.
TWINS = sp.FRAMED_CLASSES | {
    0x05: VERTEX_USE,
    0x06: PARAMETERS,
    0x18: LINE,
    0x1A: ELLIPSE,
    0x20: HERMITE_2D,
    0x21: BSPLINE_2D,
    0x24: WRAPPER,
    0x27: PLANE,
    0x28: CYLINDER,
}
FRAMED_OF = {twin: kind for kind, twin in sp.FRAMED_CLASSES.items()}
#: What a surface without ids can name as its profile: a curve record (0x23,
#: 0x24 or 0x25) or a p-curve itself.
CURVE_CLASSES = {WRAPPER, -0x23, -0x25, LINE, ELLIPSE, HERMITE_2D, BSPLINE_2D}
NAMES = {
    sp.BSPLINE: "B-spline curve",
    sp.HERMITE: "Hermite curve",
    sp.REVOLUTION: "revolution",
    sp.EXTRUSION: "extrusion",
}


class Store:
    """The records of the E5 store or of one framed run, under E5 classes."""

    def __init__(self, kind: str, records: dict[int, tuple[int, bytes]], order=()):
        self.kind = kind
        self.records = records
        self.order = order
        self.memo: dict = {}

    def kind_of(self, record_id: int) -> int | None:
        return self.records.get(record_id, (None,))[0]

    def references(self, record_id: int, many: bool = False) -> tuple[list[int], bytes] | None:
        """The ids that a record names, and the bytes after them.

        In a run without ids only a class with a free number of references
        (``many``) starts with their count.
        """
        _kind, payload = self.records[record_id]
        short = self.kind == "framed, no ids"
        if short and not many:
            step = sp.read_step(payload, 0)
            return step and ([record_id - step[0]], payload[step[1] :])
        if payload[:1] < b"\x80":
            return None
        ids, offset = [], 1
        for _ in range(payload[0] - 0x80):
            token = sp.read_step(payload, offset) if short else sp._id_token(payload, offset)
            if token is None:
                return None
            ids.append(record_id - token[0] if short else token[0])
            offset = token[1]
        return ids, payload[offset:]


def store_name(has_ids: bool) -> str:
    return "framed, ids" if has_ids else "framed, no ids"


def stores(data) -> list[Store]:
    out = []
    if records := e5_planar._record_index(data):
        out.append(Store("E5", records))
    for run in sp.framed_runs(data):
        records = {
            frame.record_id: (TWINS.get(frame.record_class, -frame.record_class), frame.payload)
            for frame in run
        }
        out.append(Store(store_name(run[0].has_ids), records, run))
    return out


# --- the records that are not under test ------------------------------------


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def plus(point, *terms):
    return tuple(point[i] + sum(k * d[i] for k, d in terms) for i in range(3))


def frame(store: Store, record_id: int):
    """Origin, U, V and the bytes after them, of a plane or a cylinder.

    One byte after the origin can say which of the six numbers of U and V are
    zero and left out.
    """
    body = store.records[record_id][1]
    if store.kind != "framed, no ids":
        body = body[1:]
    if len(body) in (120, 128, 136):
        values = struct.unpack_from("<9d", body)
        origin, u_axis, v_axis, rest = values[:3], values[3:6], values[6:], body[72:]
    elif len(body) > 24:
        reader = sp._Reader(body, False)
        try:
            origin = reader.floats(3)
            (absent,) = reader.raw("B")
            axes = [0.0 if absent >> bit & 1 else reader.floats(1)[0] for bit in range(6)]
        except ValueError:
            return None
        u_axis, v_axis, rest = axes[:3], axes[3:], body[reader.offset :]
    else:
        return None
    if abs(dot(u_axis, u_axis) - 1.0) > 1e-9 or abs(dot(v_axis, v_axis) - 1.0) > 1e-9:
        return None
    return None if abs(dot(u_axis, v_axis)) > 1e-9 else (origin, u_axis, v_axis, rest)


def flat_curve(store: Store, record_id: int, wrong: str = ""):
    """Surface id, ``t -> (u, v)``, range, knots and base knot of a p-curve.

    ``wrong`` = "turn" adds the turn of an ellipse to its angle, as
    ``e5_planar._ellipse98_points`` does.
    """
    reader = {
        LINE: read_line,
        ELLIPSE: read_ellipse,
        HERMITE_2D: read_hermite_2d,
        BSPLINE_2D: read_bspline_2d,
    }.get(store.kind_of(record_id))
    parts = reader and store.references(record_id)
    if not parts or len(parts[0]) != 1:
        return None
    try:
        found = reader(store, parts[1], wrong == "turn")
    except (ValueError, struct.error):
        return None
    return found and (parts[0][0], *found)


def read_line(store: Store, body: bytes, _phase: bool):
    if store.kind == "E5":
        if len(body) == 64:
            u, v, _limit, du, dv, low, high, _one = struct.unpack("<8d", body)
        else:
            u, v, du, dv, low, high = struct.unpack("<6d", body)
    else:
        wide = len(body) % 8 == 2
        kind = int.from_bytes(body[:2], "little") if wide else body[0] >> 2
        numbers = body[2 if wide else 1 :]
        if kind == 0:
            u, v, du, dv, low, high = struct.unpack("<6d", numbers)
        else:
            fixed, low, high = struct.unpack("<3d", numbers)
            if kind not in (1, 2):
                return None
            u, v, du, dv = (fixed, 0.0, 0.0, 1.0) if kind == 1 else (0.0, fixed, 1.0, 0.0)
    return (lambda t: (u + du * t, v + dv * t)), (low, high), None, 0


def read_ellipse(_store: Store, body: bytes, phase: bool):
    """Centre, semi-axes, the turn of the axes and the range."""
    reader = sp._Reader(body, len(body) % 8 != 0)
    centre_u, centre_v = reader.floats(2)
    if reader.integers(2) != (1, 1):
        return None
    a, b, turn, low, high, one = reader.floats(6)
    if one != 1.0 or a <= 0.0 or b <= 0.0:
        return None
    scale = math.hypot(a, b)

    def at(t):
        if phase:
            angle = turn + t / scale
            return centre_u + a * math.cos(angle), centre_v + b * math.sin(angle)
        x, y = a * math.cos(t / scale), b * math.sin(t / scale)
        cos, sin = math.cos(turn), math.sin(turn)
        return centre_u + x * cos - y * sin, centre_v + x * sin + y * cos

    return at, (low, high), None, 0


def _head(reader, short: bool):
    """Degree, knots, multiplicities and base knot, with or without the third."""
    if not short:
        degree, _zero, _flag, count, base = reader.integers(5)
        knots = sp._knots(reader, count)
        multiplicities = reader.integers(count)
        sp._need(multiplicities[0] == multiplicities[-1] == degree + 1)
        return degree, knots, multiplicities, base
    degree, count = reader.integers(2)
    base = 0
    if reader.compact:
        reader.want(b"\x0c")
    elif reader.raw("B") == (0,):
        (base,) = reader.raw("I")
    knots = sp._knots(reader, count)
    sp._need(degree == 5 or count == 2)
    return degree, knots, (degree + 1, *[3] * (count - 2), degree + 1), base


def _any_code(body: bytes, read):
    for compact, short in ((False, False), (True, False), (False, True), (True, True)):
        reader = sp._Reader(body, compact)
        try:
            found = read(reader, short)
            reader.end()
            return found
        except (ValueError, struct.error):
            continue
    return None


def _spline_2d(degree, knots, multiplicities, poles, used, base):
    params = {
        "degree": degree,
        "control_points": poles,
        "knots": knots,
        "multiplicities": multiplicities,
    }
    return (lambda t: spline_geometry.curve_evaluate_2d(params, t)), used, knots, base


def read_hermite_2d(_store: Store, body: bytes, _phase: bool):
    def read(reader, short):
        degree, knots, multiplicities, _base = _head(reader, short)
        if short and not reader.compact:
            reader.want(b"\x01")
        count, base = reader.integers(2, "H")
        sp._need(degree == 5 and count == len(knots) > base + 1)
        values = [reader.floats(count) for _ in range(4)]
        sp._need(reader.integers(1, "H") == (1,))
        values += [reader.floats(count) for _ in range(2)]
        used = reader.floats(2)
        if reader.compact:
            reader.want(b"\x07")
        elif short:
            reader.want(b"\xfe\xff")
        poles = sp._hermite_poles(knots, *(list(zip(*values[i : i + 2])) for i in (0, 2, 4)))
        return _spline_2d(5, knots, multiplicities, poles, used, base)

    return _any_code(body, read)


def read_bspline_2d(_store: Store, body: bytes, _phase: bool):
    def read(reader, short):
        reader.want(b"\x01" if reader.compact else b"\x00\x00")
        degree, knots, multiplicities, base = _head(reader, short)
        if short:
            reader.want(b"\x01")
        flat = reader.floats(2 * (sum(multiplicities) - degree - 1))
        segments = reader.integers(2, "H")
        start, end, _number, _zero = reader.floats(4)
        if reader.compact:
            reader.want(b"\x00\x07")
        elif short:
            # Two marks: 0, or 1 and a number.  A zero ends them.
            for _ in range(2):
                if reader.raw("B") == (0,):
                    break
                reader.raw("H")
            reader.want(b"\xfe\xff")
        else:
            reader.want(b"\x00")
        used = sp.ProfileRange(start, end, *segments).on_knots(knots, base)
        sp._need(used is not None)
        poles = tuple(zip(flat[::2], flat[1::2]))
        return _spline_2d(degree, knots, multiplicities, poles, used, base)

    return _any_code(body, read)


# --- 3D points --------------------------------------------------------------


def space_curve(store: Store, record_id: int, wrong: str = "", depth: int = 0):
    """``t -> point``, range, knots, base knot and class of a 3D curve.

    Only a stored 3D curve, or a p-curve on a plane, in one curve record or
    in none.  ``wrong`` = "poles" reads the poles one number later, and "turn"
    is the one of :func:`flat_curve`.
    """
    key = ("curve", record_id, wrong)
    if key not in store.memo:
        store.memo[key] = _space_curve(store, record_id, wrong, depth)
    return store.memo[key]


def _space_curve(store: Store, record_id: int, wrong: str, depth: int):
    kind = store.kind_of(record_id)
    if kind == WRAPPER and depth == 0:
        parts = store.references(record_id, many=True)
        if parts and len(parts[0]) == 1:
            return space_curve(store, parts[0][0], wrong, 1)
        return None
    if kind in CURVES_3D:
        payload = store.records[record_id][1]
        if store.kind != "framed, no ids":
            payload = payload[1:]
        curve = sp._CURVES[kind](payload)
        if curve is None:
            return None
        if wrong == "poles":
            flat = [value for pole in curve.poles for value in pole]
            flat = flat[1:] + flat[:1]
            poles = tuple(zip(flat[::3], flat[1::3], flat[2::3]))
            curve = sp.dataclasses.replace(curve, poles=poles)
        return curve.evaluate, curve.used, curve.knots, curve.base, kind
    flat = flat_curve(store, record_id, wrong)
    if flat is None or store.kind_of(flat[0]) != PLANE:
        return None
    plane = surface(store, flat[0])
    return plane and ((lambda t: plane(*flat[1](t))), *flat[2:], kind)


def surface(store: Store, record_id: int, wrong: str = ""):
    """``(u, v) -> point`` of a plane, a cylinder, an extrusion or a revolution."""
    key = ("surface", record_id, wrong)
    if key not in store.memo:
        store.memo[key] = _surface(store, record_id, wrong)
    return store.memo[key]


def swept(store: Store, record_id: int):
    """The law of an extrusion or a revolution, and the id of its profile."""
    parts = store.references(record_id)
    if not parts or len(parts[0]) != 1:
        return None
    item = sp._SURFACES[store.kind_of(record_id)](parts[1])
    return item and (item, parts[0][0])


def _surface(store: Store, record_id: int, wrong: str):
    kind = store.kind_of(record_id)
    if kind in (PLANE, CYLINDER):
        parts = frame(store, record_id)
        if parts is None:
            return None
        origin, u_axis, v_axis, rest = parts
        if kind == PLANE:
            return lambda u, v: plus(origin, (u, u_axis), (v, v_axis))
        if len(rest) < 8 or not (radius := struct.unpack_from("<d", rest)[0]) > 0.0:
            return None
        axis = cross(u_axis, v_axis)
        return lambda u, v: plus(
            origin,
            (radius * math.cos(u / radius), u_axis),
            (radius * math.sin(u / radius), v_axis),
            (v, axis),
        )
    if kind not in SWEEPS or (law := swept(store, record_id)) is None:
        return None
    item, profile_id = law
    profile = space_curve(store, profile_id, "" if wrong == "axis" else wrong)
    if profile is None:
        return None
    if wrong == "axis":
        item = turned(item)
    return lambda u, v: item.point(profile[0](u), v)


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def turned(item):
    """The control of a surface: x, y, z of the direction, or U, V, W, moved by one."""
    if isinstance(item, sp.StoredExtrusion):
        x, y, z = item.direction
        return sp.dataclasses.replace(item, direction=(y, z, x))
    return sp.dataclasses.replace(item, u_axis=item.v_axis, v_axis=item.axis, axis=item.u_axis)


# --- the checks -------------------------------------------------------------


class Tally(collections.Counter):
    """(store, check, kind) -> cases, hold, hold within 1e-6, control holds.

    ``seen`` has a hash of what each case is about, by check and kind: many
    parts are copies or versions of others.
    """

    def __init__(self) -> None:
        super().__init__()
        self.seen: set[tuple[str, str, str]] = set()

    def see(self, check: str, kind: str, what) -> None:
        self.seen.add((check, kind, hashlib.sha256(repr(what).encode()).hexdigest()[:16]))

    def add(self, key, hold: bool, exact: bool, control: bool, what=None) -> None:
        if what is not None:
            self.see(*key[1:], what)
        self[key, "cases"] += 1
        self[key, "hold"] += hold
        self[key, "hold_1e6"] += exact
        self[key, "control_hold"] += control

    def distance(self, key, distance: float, control: float, points) -> None:
        what = [[round(value, 6) + 0.0 for value in point] for point in points]
        self.add(key, distance <= POINT_TOL, distance <= EXACT_TOL, control <= POINT_TOL, what)


def same_range(a, b) -> bool:
    slack = RANGE_TOL * max(1.0, *map(abs, b))
    return a is not None and all(abs(x - y) <= slack for x, y in zip(a, b))


def check_surfaces(store: Store, tally: Tally) -> None:
    for record_id, (kind, _payload) in store.records.items():
        if kind not in SWEEPS or (law := swept(store, record_id)) is None:
            continue
        item, profile_id = law
        if (profile := space_curve(store, profile_id)) is None:
            continue
        evaluate, used, knots, base, _kind = profile
        plain = (item.range.start, item.range.end)
        stated = item.range.on_knots(knots, base) if knots else plain
        hold = same_range(stated, used)
        control = same_range(plain, used)
        tally.add((store.kind, "range", NAMES[kind]), hold, hold, control, (item, used))
        if kind == sp.REVOLUTION:
            points = [evaluate(used[0] + (used[1] - used[0]) * i / 64) for i in range(65)]
            middle = tuple(
                (a + b) * math.sqrt(0.5) for a, b in zip(item.u_axis, item.v_axis)
            )
            off = [plane_with_line(points, item.origin, axis) for axis in (item.axis, middle)]
            tally.add(
                (store.kind, "meridian", NAMES[kind]),
                off[0] <= EXACT_TOL,
                off[0] <= EXACT_TOL,
                off[1] <= EXACT_TOL,
                (item, used),
            )


def plane_with_line(points, origin, axis) -> float:
    """How far the points are from one plane through a line."""
    across = []
    for point in points:
        offset = tuple(p - o for p, o in zip(point, origin))
        height = dot(offset, axis)
        across.append(tuple(c - height * a for c, a in zip(offset, axis)))
    far = max(across, key=lambda c: dot(c, c))
    size = math.sqrt(dot(far, far))
    if size == 0.0:
        return 0.0
    normal = cross(axis, tuple(c / size for c in far))
    return max(abs(dot(c, normal)) for c in across)


def check_edges(store: Store, tally: Tally) -> None:
    """The two p-curves of an edge between a swept surface and another one."""
    for record_id, (kind, _payload) in store.records.items():
        if kind != WRAPPER:
            continue
        parts = store.references(record_id, many=True)
        if not parts or len(parts[0]) != 2:
            continue
        forms = [
            flat_curve(store, form) if store.kind_of(form) != ELLIPSE else None
            for form in parts[0]
        ]
        if None in forms or forms[0][0] == forms[1][0]:
            continue
        done = set()
        for mine, other, form in ((*forms, parts[0][0]), (*forms[::-1], parts[0][1])):
            swept_kind = store.kind_of(mine[0])
            if swept_kind not in SWEEPS or store.kind_of(form) != LINE or swept_kind in done:
                continue
            uv = [mine[1](t) for t in ends_and_middle(mine[2])]
            # Along a profile the direction of an extrusion can cancel out.
            if swept_kind == sp.EXTRUSION and uv[0][0] != uv[2][0]:
                continue
            here, there = surface(store, mine[0]), surface(store, other[0])
            if here is None or there is None:
                continue
            done.add(swept_kind)
            goal = [there(*other[1](t)) for t in ends_and_middle(other[2])]

            def worst(evaluate):
                return max(math.dist(evaluate(*p), q) for p, q in zip(uv, goal))

            distance = worst(here)
            control = worst(surface(store, mine[0], "axis"))
            twin = store.kind_of(other[0]) == swept_kind
            name = "edge, same class" if twin else "edge"
            tally.distance((store.kind, name, NAMES[swept_kind]), distance, control, goal)
            profile = space_curve(store, swept(store, mine[0])[1])
            if profile[4] in CURVES_3D:
                shifted = worst(surface(store, mine[0], "poles"))
                tally.distance(
                    (store.kind, "curve point, edge", NAMES[profile[4]]), distance, shifted, goal
                )
            if profile[4] == ELLIPSE:
                other_way = worst(surface(store, mine[0], "turn"))
                if abs(other_way - distance) > EXACT_TOL:
                    key = (store.kind, "ellipse", NAMES[swept_kind])
                    tally.distance(key, distance, other_way, goal)


def ends_and_middle(used):
    low, high = used
    return low, (low + high) / 2.0, high


def parameter_entries(store: Store, record_id: int) -> list[tuple[int, float, int]]:
    """Curve or p-curve id, offset and segment, for each entry of a parameter record."""
    parts = store.references(record_id, many=True)
    if not parts or not parts[0]:
        return []
    ids, tail = parts
    count = len(ids)
    # The count is there as one byte or as four, or it is left out.
    starts = [size for size in (4, 1) if int.from_bytes(tail[:size], "little") == count]
    if tail[:1] == bytes((0x80 + count,)):
        starts.append(1)
    for start in (*starts, 0):
        for compact in (False, True):
            reader = sp._Reader(tail, compact)
            reader.offset = start
            try:
                entries = [(i, *reader.floats(1), *reader.integers(1)) for i in ids]
            except ValueError:
                continue
            if len(tail) - reader.offset in (0, 3) and all(1 <= e[2] <= 1024 for e in entries):
                return entries
    return []


def vertex_point(store: Store, entry, wrong: str = ""):
    """The point of one entry, by a stored 3D curve or a p-curve on a known surface."""
    form, value, segment = entry
    if store.kind_of(form) in CURVES_3D:
        curve = space_curve(store, form, wrong)
        if curve is None:
            return None
        evaluate, _used, knots, base, _kind = curve
    else:
        flat = flat_curve(store, form) if store.kind_of(form) != ELLIPSE else None
        under = flat and surface(store, flat[0])
        if not under:
            return None
        evaluate, knots, base = (lambda t: under(*flat[1](t))), flat[3], flat[4]
    if knots:
        index = base + segment - 1
        if not 0 <= index < len(knots):
            return None
        value += knots[index]
    return evaluate(value)


def check_curves(store: Store, tally: Tally) -> None:
    for record_id, (kind, _payload) in store.records.items():
        if kind == PARAMETERS:
            for form, value, segment in parameter_entries(store, record_id):
                if store.kind_of(form) not in CURVES_3D:
                    continue
                if (curve := space_curve(store, form)) is None:
                    continue
                _evaluate, used, knots, base, curve_kind = curve
                index = base + segment - 1
                stated = knots[index] + value if 0 <= index < len(knots) else math.inf
                slack = RANGE_TOL * max(1.0, abs(knots[-1]))
                hold = min(abs(stated - end) for end in used) <= slack
                control = min(abs(value - end) for end in used) <= slack
                key = (store.kind, "curve range", NAMES[curve_kind])
                tally.add(key, hold, hold, control, (knots, stated))
        if kind != VERTEX_USE or not (parts := store.references(record_id, many=True)):
            continue
        entries = [
            entry
            for use in parts[0]
            if store.kind_of(use) == PARAMETERS
            for entry in parameter_entries(store, use)
        ]
        for entry in entries:
            curve_kind = store.kind_of(entry[0])
            if curve_kind not in CURVES_3D or (point := vertex_point(store, entry)) is None:
                continue
            # A copy of the curve would agree with itself.
            others = [
                vertex_point(store, other)
                for other in entries
                if store.records.get(other[0]) != store.records[entry[0]]
            ]
            others = [other for other in others if other is not None]
            if others:
                shifted = vertex_point(store, entry, "poles")
                tally.distance(
                    (store.kind, "curve point, vertex", NAMES[curve_kind]),
                    min(math.dist(point, other) for other in others),
                    min(math.dist(shifted, other) for other in others),
                    [point],
                )


def check_mesh(store: Store, tally: Tally, data) -> None:
    """Mesh vertices on a surface that a stored 3D curve sweeps."""
    wanted = []
    for record_id, (kind, _payload) in store.records.items():
        if kind in SWEEPS and (law := swept(store, record_id)) is not None:
            profile = space_curve(store, law[1])
            if profile is not None and profile[4] in CURVES_3D:
                wanted.append((*law, profile[1], profile[4]))
    if not wanted:
        return
    from catpart.geometry.export import export_mesh_with_faces

    try:
        vertices = set(map(tuple, export_mesh_with_faces(data)[1]))
    except Exception:  # noqa: BLE001 - a part with no mesh says nothing here
        return
    for item, profile_id, (low, high), curve_kind in wanted:
        counts = []
        for wrong in ("", "poles"):
            evaluate = space_curve(store, profile_id, wrong)[0]
            curve = [evaluate(low + (high - low) * i / SAMPLES) for i in range(SAMPLES + 1)]
            counts.append(vertices_on(item, curve, vertices))
        hold = counts[0] >= MESH_VERTICES
        tally.add(
            (store.kind, "mesh", NAMES[curve_kind]),
            hold,
            hold,
            counts[1] >= MESH_VERTICES,
            (item, curve[0], curve[-1]),
        )


def vertices_on(item, curve, vertices) -> int:
    """How many vertices are within 1e-3 mm of the unbounded swept surface.

    Seen along the direction of an extrusion, or as height and radius about
    the axis of a revolution, the surface is one line: the polyline of its
    profile.
    """
    if isinstance(item, sp.StoredExtrusion):
        axis = item.direction
        least = min(range(3), key=lambda i: abs(axis[i]))
        across = cross(axis, tuple(float(i == least) for i in range(3)))
        size = math.sqrt(dot(across, across))
        first = tuple(value / size for value in across)
        second = cross(axis, first)

        def flat(point):
            return dot(point, first), dot(point, second)
    else:

        def flat(point):
            offset = tuple(p - o for p, o in zip(point, item.origin))
            height = dot(offset, item.axis)
            return height, math.sqrt(max(dot(offset, offset) - height * height, 0.0))

    line = [flat(point) for point in curve]
    box = [(min(p[k] for p in line) - POINT_TOL, max(p[k] for p in line) + POINT_TOL) for k in (0, 1)]
    count = 0
    for vertex in vertices:
        x, y = flat(vertex)
        if not (box[0][0] <= x <= box[0][1] and box[1][0] <= y <= box[1][1]):
            continue
        for (ax, ay), (bx, by) in zip(line, line[1:]):
            dx, dy = bx - ax, by - ay
            square = dx * dx + dy * dy
            t = ((x - ax) * dx + (y - ay) * dy) / square if square else 0.0
            t = min(max(t, 0.0), 1.0)
            if math.hypot(x - ax - t * dx, y - ay - t * dy) <= POINT_TOL:
                count += 1
                break
    return count


def check_references(store: Store, tally: Tally) -> None:
    """Runs without ids: a step in ids, against the same step in records."""
    if store.kind != "framed, no ids":
        return
    kinds = [TWINS.get(frame.record_class, -frame.record_class) for frame in store.order]
    # The curve of an edge is its first reference in some runs and not in others.
    first = [
        store.kind_of(record.record_id - step[0])
        for record, kind in zip(store.order, kinds)
        if kind == SHORT_EDGE and (step := sp.read_step(record.payload, 0))
    ]
    curve_first = 2 * sum(kind in CURVE_CLASSES for kind in first) > len(first)
    for position, record in enumerate(store.order):
        kind = kinds[position]
        if kind in SWEEPS:
            wanted, name = (CURVE_CLASSES,), "profile"
        elif kind == SHORT_EDGE:
            wanted, name = ({SHORT_VERTEX},) * 2 + ({PARAMETERS},) * 2, "edge"
            wanted = (CURVE_CLASSES,) * curve_first + wanted
        else:
            continue
        steps, offset = [], 0
        for _ in wanted:
            step = sp.read_step(record.payload, offset)
            if step is None:
                break
            steps.append(step[0])
            offset = step[1]
        if len(steps) < len(wanted):
            continue
        for step, classes in zip(steps, wanted):
            found = store.kind_of(record.record_id - step)
            if found is None:
                tally[(store.kind, "reference, not in the run", name), "cases"] += 1
                continue
            back = position - step
            control = 0 <= back < len(kinds) and kinds[back] in classes
            tally.add((store.kind, "reference", name), found in classes, found in classes, control)


def check_other_classes(store: Store, tally: Tally) -> None:
    """Records of other classes that the surface readers take, by any reference."""
    for record_id, (kind, payload) in store.records.items():
        if kind in SWEEPS or not 73 <= len(payload) <= 190:
            continue
        parts = store.references(record_id)
        if not parts:
            continue
        for name, reader in sp._SURFACES.items():
            taken = reader(parts[1]) is not None
            tally.add((store.kind, "other class", NAMES[name]), taken, taken, taken)


def measure_part(job: tuple[str, Path]):
    sha256, path = job
    if not path.is_file():
        return sha256[:12], None, None, None
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        return sha256[:12], None, None, None
    records: collections.Counter = collections.Counter()
    tally = Tally()
    for store in stores(data):
        # A short run can be an accident: its records count only when valid.
        accident = store.kind != "E5" and len(store.order) < sp.MIN_RUN
        kinds = collections.Counter(
            [TWINS.get(frame.record_class, 0) for frame in store.order]
            or [kind for kind, _payload in store.records.values()]
        )
        if not accident:
            for kind in NAMES:
                records[store.kind, kind, "records"] += kinds[kind]
            check_references(store, tally)
        if not any(kinds[kind] for kind in NAMES):
            continue
        check_surfaces(store, tally)
        check_edges(store, tally)
        check_curves(store, tally)
        check_mesh(store, tally, data)
        check_other_classes(store, tally)
    for profile in sp.stored_profiles(data):
        kind = "E5" if profile.run == 0 else store_name(profile.has_ids)
        records[kind, profile.record_class, "valid"] += 1
        tally.see("layout", NAMES[profile.record_class], profile.item)
    return sha256[:12], records, collections.Counter(tally), tally.seen


# --- the files --------------------------------------------------------------


def measure(corpus: Path, jobs: int) -> None:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        parts = [
            (row["sha256"], corpus / row["local_path"])
            for row in csv.DictReader(handle)
            if row["split"] == "dev" and row["kind"] == "part"
        ]
    parts.sort(key=lambda job: -job[1].stat().st_size if job[1].is_file() else 0)
    files, checks, read, seen = [], [], 0, set()
    with Pool(jobs) as pool:
        for sha12, records, tally, found in pool.imap_unordered(measure_part, parts):
            if records is None:
                continue
            read += 1
            seen |= found
            for store, kind in sorted({key[:2] for key, count in records.items() if count}):
                counts = [records[store, kind, name] for name in ("records", "valid")]
                files.append(dict(zip(FILE_FIELDS, map(str, (sha12, store, NAMES[kind], *counts)))))
            for key in sorted({key for key, _name in tally}):
                store, check, kind = key
                counts = [tally[key, name] for name in CHECK_FIELDS[4:]]
                checks.append(dict(zip(CHECK_FIELDS, map(str, (sha12, store, check, kind, *counts)))))
    files.sort(key=lambda row: [row[name] for name in FILE_FIELDS[:3]])
    checks.sort(key=lambda row: [row[name] for name in CHECK_FIELDS[:4]])
    FILES.write_text(render_csv(FILE_FIELDS, files), encoding="utf-8")
    CHECKS.write_text(render_csv(CHECK_FIELDS, checks), encoding="utf-8")
    distinct = collections.Counter((check, kind) for check, kind, _hash in seen)
    counted = [
        dict(zip(DISTINCT_FIELDS, (*key, str(count)))) for key, count in sorted(distinct.items())
    ]
    DISTINCT.write_text(render_csv(DISTINCT_FIELDS, counted), encoding="utf-8")
    rows = claims(files, checks, len(parts), read, distinct)
    CLAIMS.write_text(render_csv(CLAIM_FIELDS, rows), encoding="utf-8")
    print(f"dyn-912: read {read} of {len(parts)} Dev parts")


def label(passes: int, observations: int, distinct: int | None = None) -> str:
    """ADR-0009: a law is confirmed at 0.98 or more on 30 cases or more.

    Copies are not more evidence, so 30 of the cases have to be distinct.
    """
    if observations == 0:
        return "unknown"
    if passes == 0:
        return "negative"
    cases = observations if distinct is None else distinct
    return "confirmed" if cases >= 30 and passes >= 0.98 * observations else "candidate"


#: id, construct, classes, check, statement, control, note.
CHECK_CLAIMS = (
    (
        "crv06_range",
        "CRV-06",
        (sp.BSPLINE, sp.HERMITE),
        "curve range",
        "entries of the parameter records on a stored curve that give an end of its used range",
        "the offset without its segment",
        "relative 1e-9",
    ),
    (
        "crv06_vertex",
        "CRV-06",
        (sp.BSPLINE, sp.HERMITE),
        "curve point, vertex",
        "ends of a stored curve at a vertex where another curve gives the same point (1e-3 mm)",
        "the poles read one number later",
        "tests the first and the last pole",
    ),
    (
        "crv06_edge",
        "CRV-06",
        (sp.BSPLINE, sp.HERMITE),
        "curve point, edge",
        "edges of a surface swept by a stored curve that lie on their other surface (1e-3 mm)",
        "the poles read one number later",
        "tests one point of the curve for each edge",
    ),
    (
        "crv06_mesh",
        "CRV-06",
        (sp.BSPLINE, sp.HERMITE),
        "mesh",
        f"surfaces swept by a stored curve with {MESH_VERTICES} vertices or more of the mesh on them (1e-3 mm)",
        "the poles read one number later",
        "a surface that no face uses has none",
    ),
    (
        "srf06_range",
        "SRF-06",
        (sp.REVOLUTION,),
        "range",
        "revolutions whose profile range, by segment and offset, is the used range of the curve record",
        "the offset without its segment",
        "relative 1e-9",
    ),
    (
        "srf06_meridian",
        "SRF-06",
        (sp.REVOLUTION,),
        "meridian",
        "revolutions whose profile lies in one plane with the axis (1e-6 mm)",
        "the line between U and V as the axis",
        "",
    ),
    (
        "srf06_edge",
        "SRF-06",
        (sp.REVOLUTION,),
        "edge",
        "edges of a revolution with the same points on their other surface, of another class (1e-3 mm)",
        "the axes U, V, W read as V, W, U",
        "both ends and the middle of each edge",
    ),
    (
        "srf06_edge_same_class",
        "SRF-06",
        (sp.REVOLUTION,),
        "edge, same class",
        "edges of a revolution with the same points on their other surface, one more revolution (1e-3 mm)",
        "the axes U, V, W read as V, W, U",
        "both ends and the middle of each edge",
    ),
    (
        "srf07_range",
        "SRF-07",
        (sp.EXTRUSION,),
        "range",
        "extrusions whose profile range, by segment and offset, is the used range of the curve record",
        "the offset without its segment",
        "relative 1e-9",
    ),
    (
        "srf07_edge",
        "SRF-07",
        (sp.EXTRUSION,),
        "edge",
        "edges along the direction of an extrusion with the same points on their other surface, of another class (1e-3 mm)",
        "the direction x, y, z read as y, z, x",
        "both ends and the middle of each edge",
    ),
    (
        "srf07_edge_same_class",
        "SRF-07",
        (sp.EXTRUSION,),
        "edge, same class",
        "edges along the direction of an extrusion with the same points on their other surface, one more extrusion (1e-3 mm)",
        "the direction x, y, z read as y, z, x",
        "both ends and the middle of each edge",
    ),
)
CONSTRUCTS = (
    ("crv06", "CRV-06", (sp.BSPLINE, sp.HERMITE)),
    ("srf06", "SRF-06", (sp.REVOLUTION,)),
    ("srf07", "SRF-07", (sp.EXTRUSION,)),
)


def claims(files, checks, dev: int, read: int, distinct) -> list[dict[str, str]]:
    """``distinct`` has the distinct cases of each (check, class)."""
    out = []

    def claim(name, construct, statement, observations, passes, parts, about=(), **more):
        cases = sum(distinct.get(key, 0) for key in about) if about else None
        row = dict.fromkeys(CLAIM_FIELDS, "") | {
            "claim": f"DYN912_{name}",
            "construct": construct,
            "statement": statement,
            "scope": more.pop("scope", "dev parts read"),
            "observations": str(observations),
            "passes": str(passes),
            "rate": f"{passes / observations:.6f}" if observations else "",
            "label": more.pop("label", label(passes, observations, cases)),
            "distinct": "" if cases is None else str(cases),
            "parts": str(parts),
        }
        out.append(row | {key: str(value) for key, value in more.items()})

    claim(
        "files_read",
        "",
        "Dev parts of the manifest that are there with their own sha256",
        dev,
        read,
        read,
        scope="dev parts",
        label="fact",
        note="the public file of the others changed or went away",
    )
    for name, construct, kinds in CONSTRUCTS:
        for kind in kinds:
            rows = [row for row in files if row["class"] == NAMES[kind]]
            total, valid = (sum(int(row[f]) for row in rows) for f in ("records", "valid"))
            others = [r for r in checks if (r["check"], r["kind"]) == ("other class", NAMES[kind])]
            more = {}
            if others:
                tried, taken = (sum(int(row[f]) for row in others) for f in ("cases", "hold"))
                more = {
                    "control": "records of other classes, of 73 to 190 bytes",
                    "control_cases": tried,
                    "control_passes": taken,
                }
            suffix = {sp.BSPLINE: "_bspline", sp.HERMITE: "_hermite"}.get(kind, "")
            claim(
                f"{name}_layout{suffix}",
                construct,
                f"{NAMES[kind]} records (E5 0x{kind:02x}, framed 0x{FRAMED_OF[kind]:02x}) that keep the whole law",
                total,
                valid,
                len({row["sha12"] for row in rows if row["valid"] != "0"}),
                [("layout", NAMES[kind])],
                **more,
            )
    for name, construct, kinds, check, statement, control, note in CHECK_CLAIMS:
        rows = [
            row
            for row in checks
            if row["check"] == check and row["kind"] in [NAMES[kind] for kind in kinds]
        ]
        cases, hold, exact, wrong = (
            sum(int(row[field]) for row in rows) for field in CHECK_FIELDS[4:]
        )
        if len(kinds) > 1:
            split = [
                f"{NAMES[kind]}: {sum(int(r['hold']) for r in rows if r['kind'] == NAMES[kind])}"
                f" of {sum(int(r['cases']) for r in rows if r['kind'] == NAMES[kind])}"
                for kind in kinds
            ]
            note = "; ".join([note, *split])
        if "1e-3 mm" in statement and check != "mesh":
            note = "; ".join([note, f"within 1e-6 mm: {exact}"])
        claim(
            name,
            construct,
            statement,
            cases,
            hold,
            len({row["sha12"] for row in rows}),
            [(check, NAMES[kind]) for kind in kinds],
            control=control,
            control_cases=cases,
            control_passes=wrong,
            note=note,
        )
    rows = [row for row in checks if row["check"] == "ellipse"]
    cases, hold, exact, wrong = (sum(int(row[field]) for row in rows) for field in CHECK_FIELDS[4:])
    claim(
        "ellipse_turn",
        "",
        "edges along an extrusion of an ellipse with the same points on their other surface (1e-3 mm), with its start angle as a turn of the axes",
        cases,
        hold,
        len({row["sha12"] for row in rows}),
        [("ellipse", NAMES[sp.EXTRUSION])],
        control="the start angle added to the angle, as in e5_planar._ellipse98_points",
        control_cases=cases,
        control_passes=wrong,
        note=f"only edges where the two readings differ; within 1e-6 mm: {exact}",
    )
    for kind, statement in (
        ("profile", "surfaces of a run without ids whose profile reference, as a step back in ids, names a curve"),
        ("edge", "references of an edge (0x5e) in such a run that name its vertex, parameter record or curve, each in its place"),
    ):
        rows = [row for row in checks if (row["check"], row["kind"]) == ("reference", kind)]
        lost = [r for r in checks if r["check"] == "reference, not in the run" and r["kind"] == kind]
        cases, hold, _exact, wrong = (
            sum(int(row[field]) for row in rows) for field in CHECK_FIELDS[4:]
        )
        claim(
            f"step_reference_{kind}",
            "",
            statement,
            cases,
            hold,
            len({row["sha12"] for row in rows}),
            control="the same step, counted in records",
            control_cases=cases,
            control_passes=wrong,
            not_compared=sum(int(row["cases"]) for row in lost),
            note="not compared: the id is not in the run",
        )
    for name, construct, kinds in CONSTRUCTS:
        have = {
            row["sha12"]
            for row in files
            if row["class"] in [NAMES[kind] for kind in kinds] and row["valid"] != "0"
        }
        claim(
            f"{name}_presence",
            construct,
            f"Dev parts with a valid record of {' or '.join(NAMES[kind] for kind in kinds)}",
            read,
            len(have),
            len(have),
            label="fact",
            note="a presence, so the 0.98 bar is not for it",
        )
    return out


def render_csv(fields, rows) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def read_csv(path: Path, fields) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
    if tuple(reader.fieldnames or ()) != fields:
        raise SystemExit(f"dyn-912: {path.name} has other columns")
    return rows


def claims_again() -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    files, checks = read_csv(FILES, FILE_FIELDS), read_csv(CHECKS, CHECK_FIELDS)
    old = read_csv(CLAIMS, CLAIM_FIELDS)
    if not old:
        raise SystemExit("dyn-912: no claims")
    first = old[0]
    if first["claim"] != "DYN912_files_read":
        raise SystemExit("dyn-912: the first claim is not the parts read")
    distinct = {
        (row["check"], row["kind"]): int(row["distinct"])
        for row in read_csv(DISTINCT, DISTINCT_FIELDS)
    }
    dev, read = int(first["observations"]), int(first["passes"])
    return files, old, claims(files, checks, dev, read, distinct)


def summed(files) -> list[dict[str, str]]:
    out = []
    for kind in NAMES.values():
        for store in ("E5", store_name(True), store_name(False)):
            some = [row for row in files if (row["class"], row["store"]) == (kind, store)]
            counts = [sum(int(row[name]) for row in some) for name in ("records", "valid")]
            out.append(dict(zip(RECORD_FIELDS, map(str, (kind, store, len(some), *counts)))))
    return out


def tables(files, rows) -> dict[str, str]:
    lines = ["| record | store | parts | records | keep the law |", "|---|---|---:|---:|---:|"]
    lines += ["| " + " | ".join(row.values()) + " |" for row in summed(files)]
    claim_lines = [
        "| claim | parts | cases | distinct | hold | rate | label | control | control cases | control holds |",
        "|---|---:|---:|---:|---:|---:|---|---|---:|---:|",
    ]
    fields = ("claim", "parts", "observations", "distinct", "passes", "rate", "label")
    fields += ("control", "control_cases", "control_passes")
    for row in rows:
        claim_lines.append("| " + " | ".join(row[field] for field in fields) + " |")
    return {"records-table": "\n".join(lines), "claims-table": "\n".join(claim_lines)}


def splice(note: str, parts: dict[str, str]) -> str:
    """The note with each table between its two marks."""
    for name, table in parts.items():
        begin, end = MARKS[name]
        head, mark, rest = note.partition(begin + "\n")
        _old, mark_end, tail = rest.partition(end)
        if not mark or not mark_end:
            raise SystemExit(f"{NOTE.name}: the marks of {name} are not there")
        note = head + mark + table + "\n" + end + tail
    return note


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--measure", metavar="CORPUS_ROOT", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--check", action="store_true", help="compare, and write nothing")
    args = parser.parse_args(argv)
    if args.measure:
        measure(args.measure, args.jobs)
    files, old, rows = claims_again()
    note = NOTE.read_text(encoding="utf-8")
    new = splice(note, tables(files, rows))
    if args.check:
        bad = [row for row in files if int(row["valid"]) > int(row["records"])]
        if rows != old or new != note or bad or read_csv(RECORDS, RECORD_FIELDS) != summed(files):
            print("dyn-912: the claims or the tables are not the ones of the CSV files")
            return 1
        print(f"dyn-912: {len(rows)} claims and the tables match")
        return 0
    CLAIMS.write_text(render_csv(CLAIM_FIELDS, rows), encoding="utf-8")
    RECORDS.write_text(render_csv(RECORD_FIELDS, summed(files)), encoding="utf-8")
    NOTE.write_text(new, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
