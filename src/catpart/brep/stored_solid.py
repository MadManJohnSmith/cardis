"""A STEP file made from the solid that the E5 store describes, with no mesh.

:mod:`catpart.brep.exact_solid` starts from the triangles: it fits a surface to
each face and finds each edge as the place where two surfaces meet.  When a
file keeps the whole solid (:mod:`catpart.brep.stored_topology`), none of that
is needed, because the records say it:

* a face (``0x200``) names its surface and its loops;
* a loop (``0x209``) names its edges, in order and with their sense;
* an edge (``0x1ff``) names its curve, its two vertices, and one parameter
  record (``0x0e``) for each end;
* a curve (``0x1bf``, ``0x1c0``, ``0x1c1``) names one form for each face that
  meets there.  A form is a curve in the (u, v) plane of one surface.  The
  parameter of the curve is the one of its first form.

So a point of an edge is ``surface(form(t))``, and no search takes part.

:func:`stored_solid_step` is all or nothing.  One face, edge or surface that
does not read, and there is no text.  The mesh only says which of the bodies
of the store is the part that the file shows, and the validator compares the
two afterwards.

Evidence: docs/evidence/2026-12-23-dyn-933-stored-solids.md.
"""

from __future__ import annotations

import bisect
import collections
import dataclasses
import functools
import itertools
import math
import struct
import types
from collections.abc import Callable, Iterator, Mapping, Sequence

from catpart.brep import exact_solid, framed_sweeps, spline_geometry
from catpart.brep.exact_types import ExactStepExport, FaceGroup, FaceSurface
from catpart.brep.step_entities import StepEntityArena
from catpart.brep.stored_profiles import (
    StoredCurve,
    _hermite_poles,
    read_bspline,
    read_extrusion,
    read_hermite,
    read_revolution,
)
from catpart.brep.stored_topology import (
    EDGE,
    FACE,
    Lump,
    Records,
    Topology,
    read_records,
    references,
)
from catpart.geometry import e5_planar
from catpart.geometry.mesh import signed_volume

Point3 = tuple[float, float, float]
Point2 = tuple[float, float]

PARAMETER = 0x0E
CURVES = (0xBF, 0xC0, 0xC1)
LINE_FORM, ARC_FORM, ELLIPSE_FORM, SPLINE_FORM = 0x96, 0x97, 0x98, 0xA0
BSPLINE_FORM = 0xAA
PLANE, CYLINDER, CONE, SPHERE, TORUS = 0xC8, 0xC9, 0xCA, 0xCB, 0xCC
EXTRUSION, REVOLUTION, NURBS = 0xD2, 0xD3, 0xE7
OFFSET = 0xD7
FILLET, RULED = 0xD8, 0xF3
#: A surface that says how it was made: the first record it names is the surface
#: itself, and the others are where it came from.  A copy (0xd4), an offset
#: (0xd6), a rolling-ball fillet (0xf1), and two kinds of chamfer.
MADE_SURFACES = (0xD4, 0xD6, 0xF1, 0xF2, 0xF4)

#: How far a written edge may be from the stored one, in mm.
CURVE_TOL_MM = 1e-5
#: How far the ends of the edges of one vertex may be from each other, in mm.
VERTEX_TOL_MM = 5e-2
#: How far a corner of a shown body may be from a vertex of the mesh, in mm.
CORNER_TOL_MM = 2e-2
#: How far a vertex of the mesh may be from its face in the metric (Rule 3).
RULE_3_MM = 1e-3
#: Two points closer than this are one, in mm.
SAME_POINT_MM = 1e-4
#: Edge ends closer than this to their middle leave the vertex at the middle.
ROUNDED_END_MM = 1e-7
#: How many triangles of a patch are measured.
PATCH_SAMPLES = 16
#: A gap of this part of its triangle is searched for again from the start.
PATCH_DOUBT = 0.02
#: How many vertices of the mesh have to be on one of the bodies.
MESH_SAMPLES = 1000
#: A parameter that moves less than this does not move, in mm of arc.
STILL_MM = 1e-7
MAX_SEGMENTS = 2048


class Unread(ValueError):
    """A record that is missing or does not keep its law; the text names it."""


def _need(condition: bool, reason: str) -> None:
    if not condition:
        raise Unread(reason)


def _cross(a: Point3, b: Point3) -> Point3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _along(origin: Point3, *steps: tuple[float, Point3]) -> Point3:
    return tuple(origin[i] + sum(step * axis[i] for step, axis in steps) for i in range(3))


@dataclasses.dataclass(frozen=True)
class Surface:
    """A surface with the parameters of its record."""

    kind: int
    point: Callable[[float, float], Point3] = dataclasses.field(repr=False)
    #: Origin, U, V, W, then the numbers of the class; or the B-spline.
    frame: tuple | dict = dataclasses.field(repr=False)
    #: How many units of the first and the second parameter are one radian.
    scales: tuple[float | None, float | None] = (None, None)
    #: The written surface has its normal on the other side.
    flipped: bool = False
    #: The B-spline to write in place of the frame.
    patch: dict | None = dataclasses.field(repr=False, default=None)
    #: The parameters of the B-spline at a stored (u, v), when they differ.
    written: Callable[[float, float], Point2] | None = dataclasses.field(repr=False, default=None)


@dataclasses.dataclass(frozen=True)
class Form:
    """A curve in the (u, v) plane of one surface."""

    kind: int
    surface_id: int
    uv: Callable[[float], Point2] = dataclasses.field(repr=False)
    #: The knots, and the index of the one that starts segment 1.
    knots: tuple[float, ...]
    numbers: tuple = dataclasses.field(repr=False, default=())
    base: int = 0

    def parameter(self, offset: float, segment: int) -> float:
        """The parameter that is this far into a segment, counted from 1.

        A segment before the first one counts down from 0.
        """
        index = self.base + segment - 1
        _need(0 <= index < len(self.knots), "parameter-segment")
        return self.knots[index] + offset


@dataclasses.dataclass(frozen=True)
class Edge:
    record_id: int
    start: int
    end: int
    form: Form
    surface: Surface
    t_start: float
    t_end: float

    def point(self, t: float) -> Point3:
        return self.surface.point(*self.form.uv(t))

    @property
    def ends(self) -> tuple[Point3, Point3]:
        return self.point(self.t_start), self.point(self.t_end)


def _plane(payload: bytes) -> Surface | None:
    """A plane: origin, two axes and their limits.

    A byte after the origin says which of the six components of the axes are
    zero, one bit for each, and the record leaves those out.  An early form has
    no such byte and all the components.
    """
    if not payload or payload[0] != 0x80 or len(payload) < 90:
        return None
    origin = struct.unpack_from("<3d", payload, 1)
    if len(payload) == 121:
        axes = struct.unpack_from("<6d", payload, 25)
    else:
        zeros = payload[25]
        stored = [i for i in range(6) if not zeros >> i & 1]
        if zeros >> 6 or len(payload) != 74 + 8 * len(stored):
            return None
        values = struct.unpack_from(f"<{len(stored) + 2}d", payload, 26)
        if values[-2:] != (1.0, 1.0):
            return None
        axes = [0.0] * 6
        for index, value in zip(stored, values):
            axes[index] = value
    u_axis, v_axis = tuple(axes[:3]), tuple(axes[3:])
    if (
        not all(map(math.isfinite, (*origin, *axes)))
        or abs(_dot(u_axis, u_axis) - 1.0) > 1e-9
        or abs(_dot(v_axis, v_axis) - 1.0) > 1e-9
        or abs(_dot(u_axis, v_axis)) > 1e-9
    ):
        return None
    return Surface(
        PLANE,
        lambda u, v: _along(origin, (u, u_axis), (v, v_axis)),
        (origin, u_axis, v_axis, _cross(u_axis, v_axis)),
    )


def _orthonormal(*axes: Point3) -> bool:
    return all(abs(_dot(a, a) - 1.0) <= 1e-9 for a in axes) and all(
        abs(_dot(a, b)) <= 1e-9 for a, b in itertools.combinations(axes, 2)
    )


def _cylinder(payload: bytes) -> Surface | None:
    """A cylinder: origin, U, V, radius, four limits, and what u is in arc length."""
    if len(payload) not in (129, 137) or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<16d", payload, 1)
    origin, u_axis, v_axis = values[:3], values[3:6], values[6:9]
    radius, turn = values[9], values[14]
    if (
        not all(map(math.isfinite, values))
        or not _orthonormal(u_axis, v_axis)
        or min(radius, turn) <= 0.0
        or values[15] != 1.0
    ):
        return None
    w_axis = _cross(u_axis, v_axis)
    scale = radius / turn

    def point(u: float, v: float) -> Point3:
        x, y = radius * math.cos(u / scale), radius * math.sin(u / scale)
        return _along(origin, (x, u_axis), (y, v_axis), (v, w_axis))

    return Surface(
        CYLINDER, point, (origin, u_axis, v_axis, w_axis, radius), (scale, None)
    )


def _cone(payload: bytes) -> Surface | None:
    """A cone: origin, U, V, W, wall angle, radius at the origin, limits, scale.

    The radius is 0 when the origin is the tip.  The cone of a chamfer can have
    a left-handed frame, and then its normal looks to the axis.
    """
    if len(payload) != 185 or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<23d", payload, 1)
    origin, u_axis, v_axis, w_axis = (values[i : i + 3] for i in (0, 3, 6, 9))
    wall, radius, _low, _high, _v_low, v_high, scale = values[12:19]
    if (
        not all(map(math.isfinite, values))
        or not _orthonormal(u_axis, v_axis, w_axis)
        or not 0.0 < wall < math.pi / 2.0
        or radius < -1e-9
        or scale <= 0.0
        or values[19:21] != (1.0, 0.0)
    ):
        return None
    out, up = math.cos(wall), math.sin(wall)

    def point(u: float, v: float) -> Point3:
        ring = radius + v * out
        x, y = ring * math.cos(u / scale), ring * math.sin(u / scale)
        return _along(origin, (x, u_axis), (y, v_axis), (v * up, w_axis))

    # A written cone needs a radius, so its origin leaves the tip.
    away = v_high if 0.0 < v_high < 1e5 and radius < 1e-3 else 0.0
    frame = (_along(origin, (away * up, w_axis)), u_axis, v_axis, w_axis)
    return Surface(
        CONE,
        point,
        (*frame, wall, radius + away * out),
        (scale, None),
        _dot(_cross(u_axis, v_axis), w_axis) < 0.0,
    )


def _sphere(payload: bytes) -> Surface | None:
    basis = e5_planar._sphere_basis(payload)
    if basis is None:
        return None
    return Surface(
        SPHERE,
        lambda u, v: e5_planar._sphere_point(basis, u, v),
        basis,
        (basis[4], basis[4]),
    )


def _torus(payload: bytes) -> Surface | None:
    """A torus: origin, U, V, W, two radii, limits, and what u and v are in arc length.

    The torus of a chamfer can have a left-handed frame, as its cone can.
    """
    if len(payload) != 201 or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<25d", payload, 1)
    origin, u_axis, v_axis, w_axis = (values[i : i + 3] for i in (0, 3, 6, 9))
    major, minor = values[12:14]
    # An offset of a torus keeps the arc lengths of the first one.
    scales = values[22:24]
    if (
        not all(map(math.isfinite, values))
        or not _orthonormal(u_axis, v_axis, w_axis)
        or min(major, minor, *scales) <= 0.0
    ):
        return None
    turn, tube = values[14:16], values[18:20]
    return _torus_surface(origin, u_axis, v_axis, w_axis, major, minor, scales, turn, tube)


def _torus_surface(
    origin: Point3,
    u_axis: Point3,
    v_axis: Point3,
    w_axis: Point3,
    major: float,
    minor: float,
    scales: tuple[float, float],
    turn: tuple[float, float],
    tube: tuple[float, float],
) -> Surface | None:
    """The torus of these radii; ``turn`` and ``tube`` are its limits in radians."""
    patch = None
    if minor >= major:
        # The tube crosses its axis, and STEP has no entity for one side of
        # it.  The limits of the record keep to that side.
        if not (0.0 < turn[1] - turn[0] <= 2.0 * math.pi * (1.0 + 1e-7)) or not (
            0.0 < tube[1] - tube[0] < 2.0 * math.pi
        ):
            return None
        knots, arc = _turns(*tube)
        profile = {
            "degree": 2,
            "control_points": [
                _along(origin, (major + minor * x, u_axis), (minor * y, w_axis))
                for x, y, _w in arc
            ],
            "knots": knots,
            "multiplicities": [3, *[2] * (len(knots) - 2), 3],
            "weights": [w for _x, _y, w in arc],
        }
        patch = _revolved(profile, origin, u_axis, v_axis, w_axis, turn)

    def point(u: float, v: float) -> Point3:
        angle, around = u / scales[0], v / scales[1]
        ring = major + minor * math.cos(around)
        x, y = ring * math.cos(angle), ring * math.sin(angle)
        return _along(origin, (x, u_axis), (y, v_axis), (minor * math.sin(around), w_axis))

    left_handed = _dot(_cross(u_axis, v_axis), w_axis) < 0.0
    return Surface(
        TORUS,
        point,
        (origin, u_axis, v_axis, w_axis, major, minor),
        scales,
        left_handed != (patch is not None),
        patch,
    )


def _spline_surface(params: dict) -> Surface:
    u_low, u_high = params["u_knots"][0], params["u_knots"][-1]
    v_low, v_high = params["v_knots"][0], params["v_knots"][-1]

    # The module keeps four patches between calls, and a solid has hundreds.
    kept = spline_geometry._Patch(params)

    def point(u: float, v: float) -> Point3:
        row, column = min(max(u, u_low), u_high), min(max(v, v_low), v_high)
        return kept.combine(kept.u_row(row), kept.v_row(column))

    return Surface(NURBS, point, params)


def _stored_sweep(
    kind: int, payload: bytes
) -> tuple[framed_sweeps.Fillet | framed_sweeps.Ruled, tuple[float, float]] | None:
    """A sweep, and its second parameter at the two ends of its section."""
    for body in (payload, payload[1:]):
        found = framed_sweeps._read(framed_sweeps._E5_TWINS[kind], body)
        if found is None and kind == FILLET:
            found = framed_sweeps.open_fillet(body)
        if found is not None:
            knots, start = framed_sweeps._head(body)
            columns = 10 if kind == FILLET else 6
            end = struct.unpack_from("<5d", body, start + 24 * columns * len(knots))
            return found, (0.0, end[4]) if kind == FILLET else end[2:4]
    return None


def swept_limits(kind: int, payload: bytes) -> tuple[float, ...] | None:
    """The limits of both parameters of a fillet or a ruled surface."""
    found = _stored_sweep(kind, payload)
    return found and (found[0].knots[0], found[0].knots[-1], *found[1])


def _swept(kind: int, payload: bytes) -> Surface | None:
    """A fillet or a ruled surface, as the B-spline that it is.

    The first parameter is the one of the sweep.  The second one goes across the
    section, and on a fillet it is a share of the angle.  The written arc has
    another speed, so a point of the surface needs that share.
    """
    found = _stored_sweep(kind, payload)
    if found is None:
        return None
    sweep, (first, last) = found
    if not first < last:
        return None
    given = sweep.params
    params = {
        "u_degree": given["v_degree"],
        "v_degree": given["u_degree"],
        "control_points": tuple(zip(*given["control_points"])),
        "u_knots": given["v_knots"],
        "u_multiplicities": given["v_multiplicities"],
        "v_knots": (first, last),
        "v_multiplicities": given["u_multiplicities"],
    }
    if given["weights"]:
        params["weights"] = tuple(zip(*given["weights"]))
    written = _spline_surface(params)
    if kind == RULED:
        return written

    def there(u: float, v: float) -> Point2:
        share = min(max((v - first) / (last - first), 0.0), 1.0)
        if 0.0 < share < 1.0:
            half = 0.5 * sweep.at(u, range(9, 10))[0][0]
            if half > 0.0:
                before, after = math.sin(share * half), math.sin((1.0 - share) * half)
                share = before / (before + after)
        return u, first + share * (last - first)

    return dataclasses.replace(
        written, point=lambda u, v: written.point(*there(u, v)), written=there
    )


def _nurbs(payload: bytes) -> Surface | None:
    """A B-spline surface: two lanes of knots, then the poles.

    The first lane is the first parameter of the forms on the surface, and its
    poles are the ones that change slowest.
    """
    lanes = []
    offset = 1
    for _ in range(2):
        if offset + 20 > len(payload):
            return None
        degree, _a, _b, count, _q = struct.unpack_from("<5I", payload, offset)
        offset += 20
        if not 1 <= degree <= 15 or count < 2 or offset + 12 * count > len(payload):
            return None
        knots = struct.unpack_from(f"<{count}d", payload, offset)
        multiplicities = struct.unpack_from(f"<{count}I", payload, offset + 8 * count)
        offset += 12 * count
        if any(not a < b for a, b in itertools.pairwise(knots)) or 0 in multiplicities:
            return None
        lanes.append((degree, knots, multiplicities, sum(multiplicities) - degree - 1))
    marker = payload[offset : offset + 2]
    offset += 2
    (u_degree, u_knots, u_mults, rows), (v_degree, v_knots, v_mults, columns) = lanes
    size = rows * columns
    rational = marker == b"\x01\x00"
    if min(rows, columns) < 2 or (not rational and marker != b"\x00\x00"):
        return None
    if offset + (32 if rational else 24) * size > len(payload):
        return None
    numbers = struct.unpack_from(f"<{3 * size}d", payload, offset)
    params = {
        "u_degree": u_degree,
        "v_degree": v_degree,
        "control_points": tuple(
            tuple(
                tuple(numbers[3 * (row * columns + i) : 3 * (row * columns + i) + 3])
                for i in range(columns)
            )
            for row in range(rows)
        ),
        "u_multiplicities": u_mults,
        "v_multiplicities": v_mults,
        "u_knots": u_knots,
        "v_knots": v_knots,
    }
    if not all(map(math.isfinite, numbers)):
        return None
    if rational:
        weights = struct.unpack_from(f"<{size}d", payload, offset + 24 * size)
        if not all(math.isfinite(w) and w > 0.0 for w in weights):
            return None
        params["weights"] = tuple(
            tuple(weights[row * columns : (row + 1) * columns]) for row in range(rows)
        )
    return _spline_surface(params)


#: Maximum approximation error allowed when materializing an offset NURBS patch.
_OFFSET_NURBS_TOL_MM = 1e-4
_OFFSET_NURBS_MAX_GRID = 25


def _bspline_basis_row(knots: Sequence[float], degree: int, count: int, t: float) -> list[float]:
    """Evaluate all ``count`` B-spline basis functions of ``degree`` at ``t``."""
    row = [0.0] * count
    if t <= knots[degree]:
        row[0] = 1.0
        return row
    if t >= knots[count]:
        row[count - 1] = 1.0
        return row
    span = bisect.bisect_right(knots, t, degree, count) - 1
    basis = [1.0]
    for p in range(1, degree + 1):
        next_basis = [0.0] * (p + 1)
        for r in range(p):
            left_den = knots[span + r + 1] - knots[span + r + 1 - p]
            if left_den != 0.0:
                term = basis[r] / left_den
                next_basis[r] += (knots[span + r + 1] - t) * term
                next_basis[r + 1] += (t - knots[span + r + 1 - p]) * term
        basis = next_basis
    for r, value in enumerate(basis):
        row[span - degree + r] = value
    return row


def _averaged_knots(params: Sequence[float], degree: int) -> tuple[float, ...]:
    """Clamped knot vector from parameter values (Piegl & Tiller Eq. 9.8)."""
    count = len(params)
    interior = [
        sum(params[j : j + degree]) / degree for j in range(1, count - degree)
    ]
    return (params[0],) * (degree + 1) + tuple(interior) + (params[-1],) * (degree + 1)


def _solve_dense(matrix: list[list[float]], rhs: list[list[float]]) -> list[list[float]] | None:
    """Solve ``matrix * X = rhs`` with partial pivoting; returns ``None`` if singular."""
    n = len(matrix)
    m = len(rhs[0])
    a = [list(row) for row in matrix]
    b = [list(row) for row in rhs]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) <= 1e-14:
            return None
        if pivot != col:
            a[col], a[pivot] = a[pivot], a[col]
            b[col], b[pivot] = b[pivot], b[col]
        diag = a[col][col]
        for row in range(col + 1, n):
            factor = a[row][col] / diag
            if factor == 0.0:
                continue
            for k in range(col + 1, n):
                a[row][k] -= factor * a[col][k]
            for k in range(m):
                b[row][k] -= factor * b[col][k]
    out = [[0.0] * m for _ in range(n)]
    for row in range(n - 1, -1, -1):
        diag = a[row][row]
        for k in range(m):
            total = b[row][k] - sum(a[row][c] * out[c][k] for c in range(row + 1, n))
            out[row][k] = total / diag
    return out


def _surface_unit_normal(
    surface: Surface,
    u: float,
    v: float,
    u_dom: tuple[float, float],
    v_dom: tuple[float, float],
) -> Point3 | None:
    """Unit normal of ``surface`` at ``(u, v)`` via finite differences."""
    u_low, u_high = u_dom
    v_low, v_high = v_dom
    du = max((u_high - u_low) * 1e-5, 1e-9)
    dv = max((v_high - v_low) * 1e-5, 1e-9)
    if u - du >= u_low and u + du <= u_high:
        pu0, pu1 = surface.point(u - du, v), surface.point(u + du, v)
        dp_du = tuple((b - a) / (2.0 * du) for a, b in zip(pu0, pu1))
    elif u + du <= u_high:
        pu0, pu1 = surface.point(u, v), surface.point(u + du, v)
        dp_du = tuple((b - a) / du for a, b in zip(pu0, pu1))
    else:
        pu0, pu1 = surface.point(u - du, v), surface.point(u, v)
        dp_du = tuple((b - a) / du for a, b in zip(pu0, pu1))
    if v - dv >= v_low and v + dv <= v_high:
        pv0, pv1 = surface.point(u, v - dv), surface.point(u, v + dv)
        dp_dv = tuple((b - a) / (2.0 * dv) for a, b in zip(pv0, pv1))
    elif v + dv <= v_high:
        pv0, pv1 = surface.point(u, v), surface.point(u, v + dv)
        dp_dv = tuple((b - a) / dv for a, b in zip(pv0, pv1))
    else:
        pv0, pv1 = surface.point(u, v - dv), surface.point(u, v)
        dp_dv = tuple((b - a) / dv for a, b in zip(pv0, pv1))
    normal = _cross(dp_du, dp_dv)
    length = math.sqrt(_dot(normal, normal))
    if not math.isfinite(length) or length <= 1e-12:
        return None
    sign = -1.0 if surface.flipped else 1.0
    return tuple(sign * component / length for component in normal)


def _offset_nurbs(base: Surface, distance: float) -> Surface | None:
    """Materialize an offset of a NURBS/patched surface as a verified B-spline."""
    patch = base.patch or base.frame
    if not isinstance(patch, dict):
        return None
    # In the units of ``base.point``: the patch of a revolution has radians
    # where the record has an arc length.
    u_knots_raw, v_knots_raw = (
        [float(k) * (scale or 1.0) for k in patch[key]]
        for key, scale in zip(("u_knots", "v_knots"), base.scales)
    )
    u_dom = (float(u_knots_raw[0]), float(u_knots_raw[-1]))
    v_dom = (float(v_knots_raw[0]), float(v_knots_raw[-1]))
    if not (u_dom[0] < u_dom[1] and v_dom[0] < v_dom[1]):
        return None

    def offset_point(u: float, v: float) -> Point3 | None:
        normal = _surface_unit_normal(base, u, v, u_dom, v_dom)
        if normal is None:
            return None
        origin = base.point(u, v)
        shifted = _along(origin, (distance, normal))
        return shifted if all(map(math.isfinite, shifted)) else None

    u_base = sorted({float(k) for k in u_knots_raw})
    v_base = sorted({float(k) for k in v_knots_raw})
    for subdivisions in (1, 2, 4):
        u_params = _refine_params(u_base, max(subdivisions, 4 if len(u_base) == 2 else subdivisions))
        v_params = _refine_params(v_base, max(subdivisions, 4 if len(v_base) == 2 else subdivisions))
        if len(u_params) > _OFFSET_NURBS_MAX_GRID or len(v_params) > _OFFSET_NURBS_MAX_GRID:
            break
        u_deg = min(3, len(u_params) - 1)
        v_deg = min(3, len(v_params) - 1)
        grid: list[list[Point3]] = []
        ok = True
        for u in u_params:
            row: list[Point3] = []
            for v in v_params:
                pt = offset_point(u, v)
                if pt is None:
                    ok = False
                    break
                row.append(pt)
            if not ok:
                break
            grid.append(row)
        if not ok:
            return None
        u_full = _averaged_knots(u_params, u_deg)
        v_full = _averaged_knots(v_params, v_deg)
        a_u = [_bspline_basis_row(u_full, u_deg, len(u_params), u) for u in u_params]
        a_v = [_bspline_basis_row(v_full, v_deg, len(v_params), v) for v in v_params]
        rhs_u = [
            [grid[i][j][axis] for j in range(len(v_params)) for axis in range(3)]
            for i in range(len(u_params))
        ]
        intermediate = _solve_dense(a_u, rhs_u)
        if intermediate is None:
            continue
        rhs_v = [
            [intermediate[i][3 * j + axis] for i in range(len(u_params)) for axis in range(3)]
            for j in range(len(v_params))
        ]
        solved = _solve_dense(a_v, rhs_v)
        if solved is None:
            continue
        poles = tuple(
            tuple(
                (solved[j][3 * i], solved[j][3 * i + 1], solved[j][3 * i + 2])
                for j in range(len(v_params))
            )
            for i in range(len(u_params))
        )
        u_unique = sorted(set(u_full))
        v_unique = sorted(set(v_full))
        params = {
            "u_degree": u_deg,
            "v_degree": v_deg,
            "control_points": poles,
            "u_knots": tuple(u_unique),
            "u_multiplicities": tuple(u_full.count(k) for k in u_unique),
            "v_knots": tuple(v_unique),
            "v_multiplicities": tuple(v_full.count(k) for k in v_unique),
        }
        candidate = _spline_surface(params)
        worst = 0.0
        for i in range(len(u_params) - 1):
            um = 0.5 * (u_params[i] + u_params[i + 1])
            for j in range(len(v_params) - 1):
                vm = 0.5 * (v_params[j] + v_params[j + 1])
                expected = offset_point(um, vm)
                if expected is None:
                    return None
                worst = max(worst, math.dist(candidate.point(um, vm), expected))
                if worst > _OFFSET_NURBS_TOL_MM:
                    break
            if worst > _OFFSET_NURBS_TOL_MM:
                break
        if worst <= _OFFSET_NURBS_TOL_MM:
            return candidate
    return None


def _refine_params(knots: Sequence[float], subdivisions: int) -> list[float]:
    """Subdivide each span of ``knots`` into ``subdivisions`` equal steps."""
    params = [knots[0]]
    for a, b in zip(knots, knots[1:]):
        for step in range(1, subdivisions + 1):
            params.append(a + (b - a) * step / subdivisions)
    return params


def _offset_surface(base: Surface, distance: float) -> Surface | None:
    """Evaluate an offset of ``base`` by signed ``distance`` mm along its normal."""
    if not math.isfinite(distance):
        return None
    if distance == 0.0:
        return base
    sign = -1.0 if base.flipped else 1.0
    signed_distance = sign * distance
    if base.kind == PLANE:
        origin, u_axis, v_axis, w_axis = base.frame
        shifted = _along(origin, (signed_distance, w_axis))
        return Surface(
            PLANE,
            lambda u, v: _along(shifted, (u, u_axis), (v, v_axis)),
            (shifted, u_axis, v_axis, w_axis),
            base.scales,
            base.flipped,
        )
    if base.kind == CYLINDER:
        origin, u_axis, v_axis, w_axis, radius = base.frame
        new_radius = radius + signed_distance
        if new_radius <= 1e-9:
            return None
        scale = base.scales[0]

        def cyl_point(u: float, v: float) -> Point3:
            x, y = new_radius * math.cos(u / scale), new_radius * math.sin(u / scale)
            return _along(origin, (x, u_axis), (y, v_axis), (v, w_axis))

        return Surface(
            CYLINDER,
            cyl_point,
            (origin, u_axis, v_axis, w_axis, new_radius),
            base.scales,
            base.flipped,
        )
    if base.kind == SPHERE:
        origin, u_axis, v_axis, w_axis, radius = base.frame
        new_radius = radius + signed_distance
        if new_radius <= 1e-9:
            return None
        scale_u, scale_v = base.scales

        def sphere_point(u: float, v: float) -> Point3:
            lon, lat = u / scale_u, v / scale_v
            cos_lat = math.cos(lat)
            return _along(
                origin,
                (new_radius * cos_lat * math.cos(lon), u_axis),
                (new_radius * cos_lat * math.sin(lon), v_axis),
                (new_radius * math.sin(lat), w_axis),
            )

        return Surface(
            SPHERE,
            sphere_point,
            (origin, u_axis, v_axis, w_axis, new_radius),
            base.scales,
            base.flipped,
        )
    if base.kind == CONE:
        origin, u_axis, v_axis, w_axis, wall, radius = base.frame
        out, up = math.cos(wall), math.sin(wall)
        new_origin = _along(origin, (-signed_distance * out, w_axis))
        new_radius = radius + signed_distance * up
        if new_radius < -1e-9:
            return None
        scale = base.scales[0]

        def cone_point(u: float, v: float) -> Point3:
            # From ``base.point``, not from ``base.frame``: the frame of a cone
            # stored from its tip is moved along the axis, and v is not.
            x, y = up * math.cos(u / scale), up * math.sin(u / scale)
            return _along(
                base.point(u, v),
                (signed_distance * x, u_axis),
                (signed_distance * y, v_axis),
                (-signed_distance * out, w_axis),
            )

        return Surface(
            CONE,
            cone_point,
            (new_origin, u_axis, v_axis, w_axis, wall, max(0.0, new_radius)),
            base.scales,
            base.flipped,
        )
    if base.kind == TORUS and base.patch is not None:
        # A torus that crosses its axis stays a torus when it is offset.  Its
        # patch has the tube along u and the turn along v, not the order of
        # ``base.point``, and ``base.flipped`` is the side of the patch, so the
        # side of the record comes from the frame.
        origin, u_axis, v_axis, w_axis, major, minor = base.frame
        left_handed = _dot(_cross(u_axis, v_axis), w_axis) < 0.0
        new_minor = minor + (-distance if left_handed else distance)
        if new_minor <= 1e-9:
            return None
        tube, turn = (
            (knots[0], knots[-1])
            for knots in (base.patch["u_knots"], base.patch["v_knots"])
        )
        return _torus_surface(
            origin, u_axis, v_axis, w_axis, major, new_minor, base.scales, turn, tube
        )
    if base.kind == TORUS:
        origin, u_axis, v_axis, w_axis, major, minor = base.frame
        new_minor = minor + signed_distance
        if new_minor <= 1e-9 or new_minor >= major:
            return None
        scale_u, scale_v = base.scales

        def torus_point(u: float, v: float) -> Point3:
            angle, around = u / scale_u, v / scale_v
            ring = major + new_minor * math.cos(around)
            x, y = ring * math.cos(angle), ring * math.sin(angle)
            return _along(
                origin, (x, u_axis), (y, v_axis), (new_minor * math.sin(around), w_axis)
            )

        return Surface(
            TORUS,
            torus_point,
            (origin, u_axis, v_axis, w_axis, major, new_minor),
            base.scales,
            base.flipped,
        )
    return _offset_nurbs(base, distance)


def _line_form(rest: bytes, surface_id: int) -> Form | None:
    if len(rest) == 64:
        u, v, unset, du, dv, _start, _end, one = struct.unpack("<8d", rest)
        if unset > -1e250 or one != 1.0:
            return None
    elif len(rest) == 48:
        u, v, du, dv, _start, _end = struct.unpack("<6d", rest)
    else:
        return None
    if not all(map(math.isfinite, (u, v, du, dv))):
        return None
    return Form(
        LINE_FORM, surface_id, lambda t: (u + du * t, v + dv * t), (0.0,), (u, v, du, dv)
    )


def _spline_form(rest: bytes, surface_id: int) -> Form | None:
    """A quintic with its values and two derivatives at each knot."""
    if len(rest) < 42:
        return None
    degree, zero, other, count, base = struct.unpack_from("<4Ii", rest, 0)
    if (degree, zero, other) != (5, 0, 0) or count < 2 or len(rest) != 42 + 60 * count:
        return None
    knots = struct.unpack_from(f"<{count}d", rest, 20)
    marks = struct.unpack_from(f"<{count}IHh", rest, 20 + 8 * count)
    if marks != (6, *[3] * (count - 2), 6, count, base):
        return None
    values = struct.unpack_from(f"<{4 * count}d", rest, 24 + 12 * count)
    if rest[24 + 44 * count : 26 + 44 * count] != b"\x01\0":
        return None
    seconds = struct.unpack_from(f"<{2 * count}d", rest, 26 + 44 * count)
    if not all(map(math.isfinite, (*knots, *values, *seconds))) or any(
        not a < b for a, b in itertools.pairwise(knots)
    ):
        return None
    us, vs, dus, dvs = (values[i * count : (i + 1) * count] for i in range(4))
    ddus, ddvs = seconds[:count], seconds[count:]
    lanes = [
        [
            e5_planar._quintic_coeffs(
                p[i], p[i + 1], d[i], d[i + 1], dd[i], dd[i + 1], knots[i + 1] - knots[i]
            )
            for i in range(len(knots) - 1)
        ]
        for p, d, dd in ((us, dus, ddus), (vs, dvs, ddvs))
    ]

    def uv(t: float) -> Point2:
        i = min(max(bisect.bisect_right(knots, t) - 1, 0), len(knots) - 2)
        x = (t - knots[i]) / (knots[i + 1] - knots[i])
        out = []
        for lane in lanes:
            value = 0.0
            for coefficient in reversed(lane[i]):
                value = value * x + coefficient
            out.append(value)
        return out[0], out[1]

    return Form(
        SPLINE_FORM,
        surface_id,
        uv,
        knots,
        (list(zip(dus, dvs)), list(zip(ddus, ddvs))),
        base,
    )


def _bspline_form(rest: bytes, surface_id: int) -> Form | None:
    """A B-spline with its poles in the (u, v) plane."""
    if len(rest) < 22 or rest[:2] != b"\0\0":
        return None
    degree, _a, _b, count, base = struct.unpack_from("<4Ii", rest, 2)
    offset = 22
    if not 1 <= degree <= 15 or count < 2 or offset + 12 * count > len(rest):
        return None
    knots = struct.unpack_from(f"<{count}d", rest, offset)
    multiplicities = struct.unpack_from(f"<{count}I", rest, offset + 8 * count)
    offset += 12 * count
    size = sum(multiplicities) - degree - 1
    if any(not a < b for a, b in itertools.pairwise(knots)) or 0 in multiplicities:
        return None
    if size <= degree or len(rest) != offset + 16 * size + 37:
        return None
    numbers = struct.unpack_from(f"<{2 * size}d", rest, offset)
    if not all(map(math.isfinite, numbers)):
        return None
    curve = {
        "degree": degree,
        "control_points": tuple(zip(numbers[::2], numbers[1::2])),
        "knots": knots,
        "multiplicities": multiplicities,
    }
    low, high = knots[0], knots[-1]
    return Form(
        BSPLINE_FORM,
        surface_id,
        lambda t: spline_geometry.curve_evaluate_2d(curve, min(max(t, low), high)),
        knots,
        (curve,),
        base,
    )


def _arc_form(rest: bytes, surface_id: int) -> Form | None:
    if len(rest) not in (56, 64):
        return None
    u, v = struct.unpack_from("<2d", rest, 0)
    radius, start, end, one = struct.unpack_from("<4d", rest, 24)
    if (
        struct.unpack_from("<2I", rest, 16) != (1, 1)
        or not all(map(math.isfinite, (u, v, radius, start, end)))
        or radius <= 0.0
        or abs(one - 1.0) > 1e-9
    ):
        return None
    return Form(
        ARC_FORM,
        surface_id,
        lambda t: (u + radius * math.cos(t / radius), v + radius * math.sin(t / radius)),
        (0.0,),
        (u, v, radius, start, end),
    )


def _ellipse_form(rest: bytes, surface_id: int) -> Form | None:
    if len(rest) not in (72, 80) or struct.unpack_from("<2I", rest, 16) != (1, 1):
        return None
    u, v = struct.unpack_from("<2d", rest, 0)
    first, second, tilt, start, end, one = struct.unpack_from("<6d", rest, 24)
    if (
        not all(map(math.isfinite, (u, v, first, second, tilt, start, end)))
        or min(first, second) <= 0.0
        or abs(one - 1.0) > 1e-9
    ):
        return None
    scale = math.hypot(first, second)
    ellipse = (u, v, first, second, tilt, scale, start, end)
    return Form(
        ELLIPSE_FORM,
        surface_id,
        lambda t: e5_planar._ellipse98_uv(ellipse, t),
        (0.0,),
        ellipse,
    )


#: Each class of form, the simplest first.
_FORMS = {
    LINE_FORM: _line_form,
    ARC_FORM: _arc_form,
    ELLIPSE_FORM: _ellipse_form,
    SPLINE_FORM: _spline_form,
    BSPLINE_FORM: _bspline_form,
}


class Store:
    """The geometry of one store, each record read once."""

    def __init__(self, records: Records) -> None:
        self.records = records
        self.topology = Topology(records)
        self._e5 = {i: (c & 0xFF, payload) for i, (c, payload) in records.items()}
        self.surface = functools.cache(self._surface)
        self.form = functools.cache(self._form)
        self.edge = functools.cache(self._edge)
        self.ends = functools.cache(self._ends)

    def _record(self, record_id: int) -> tuple[int, bytes]:
        return self._e5.get(record_id, (-1, b""))

    def _surface(self, record_id: int, depth: int = 0) -> Surface:
        kind, payload = self._record(record_id)
        read = {
            PLANE: _plane,
            CYLINDER: _cylinder,
            CONE: _cone,
            SPHERE: _sphere,
            TORUS: _torus,
            NURBS: _nurbs,
            FILLET: functools.partial(_swept, FILLET),
            RULED: functools.partial(_swept, RULED),
        }.get(kind)
        found = None
        if read is not None:
            found = read(payload)
        elif kind in MADE_SURFACES and depth < 4:
            named = references(payload)
            if named is not None and named[0]:
                found = self._surface(named[0][0], depth + 1)
        elif kind == OFFSET and depth < 4:
            found = self._offset(payload, depth + 1)
        elif kind in (EXTRUSION, REVOLUTION):
            found = self._sweep(kind, payload)
        _need(found is not None, f"surface-0x{kind & 0xFF:02x}")
        return found

    def _offset(self, payload: bytes, depth: int) -> Surface | None:
        named = references(payload)
        if named is None or len(named[0]) != 1:
            return None
        tail = payload[named[1] :]
        if len(tail) in (9, 41) and tail[0] in (0, 1):
            tail = tail[1:]
        if len(tail) not in (8, 40):
            return None
        distance = struct.unpack_from("<d", tail, 0)[0]
        if not math.isfinite(distance):
            return None
        base = self._surface(named[0][0], depth)
        return _offset_surface(base, distance)

    def _profile(self, record_id: int) -> tuple[Callable[[float], Point3], tuple[float, ...], dict]:
        """A profile: its point at a parameter, its knots, and its B-spline."""
        kind, payload = self._record(record_id)
        if kind in (0x78, 0x82):
            curve = (read_hermite if kind == 0x78 else read_bspline)(payload[1:])
            _need(curve is not None, "profile")
            return curve.evaluate, curve.knots, _curve_params(curve)
        forms = self.forms(record_id)
        _need(bool(forms), "profile")
        if forms[0] != record_id:
            return self._profile(forms[0])
        form = self.form(record_id)
        surface = self.surface(form.surface_id)
        if form.kind == LINE_FORM and surface.kind == NURBS:
            curve = _line_of_poles(form, surface)
            low, high = curve["knots"][0], curve["knots"][-1]
            for step in range(1, 8):
                t = low + (high - low) * step / 8.0
                there = _rational_point(curve, curve["control_points"], curve["weights"], t)
                _need(math.dist(surface.point(*form.uv(t)), there) <= CURVE_TOL_MM, "profile")
            return (lambda t: surface.point(*form.uv(t))), tuple(curve["knots"]), curve
        _need(surface.kind == PLANE, "profile")
        return (lambda t: surface.point(*form.uv(t))), form.knots, _plane_curve(form, surface)

    def _sweep(self, kind: int, payload: bytes) -> Surface | None:
        named = references(payload)
        if named is None or len(named[0]) != 1:
            return None
        sweep = (read_extrusion if kind == EXTRUSION else read_revolution)(payload[named[1] :])
        if sweep is None:
            return None
        profile, _knots, curve = self._profile(named[0][0])
        if kind == EXTRUSION:
            return Surface(
                EXTRUSION,
                lambda u, v: sweep.point(profile(u), v),
                _extruded(curve, sweep.direction, sweep.v_min, sweep.v_max),
            )
        return Surface(
            REVOLUTION,
            lambda u, v: sweep.point(profile(u), v),
            _revolved(
                curve, sweep.origin, sweep.u_axis, sweep.v_axis, sweep.axis, sweep.angles
            ),
            (None, sweep.scale),
        )

    def _form(self, record_id: int) -> Form:
        kind, payload = self._record(record_id)
        named = references(payload) if payload else None
        found = None
        if named is not None and len(named[0]) == 1 and kind in _FORMS:
            found = _FORMS[kind](payload[named[1] :], named[0][0])
        _need(found is not None, f"form-0x{kind & 0xFF:02x}")
        return found

    def forms(self, curve_id: int) -> list[int]:
        """The forms of a curve in order; the first one has its parameter."""
        found: list[int] = []
        waiting = [(curve_id, 0)]
        while waiting:
            record_id, depth = waiting.pop()
            kind, payload = self._record(record_id)
            if kind not in CURVES:
                found.append(record_id)
                continue
            named = references(payload)
            _need(named is not None and depth < 8, "curve")
            waiting.extend((i, depth + 1) for i in reversed(named[0]))
            _need(len(waiting) + len(found) < 4096, "curve")
        return found

    def _parameters(self, record_id: int) -> dict[int, tuple[float, int]]:
        """What an end of an edge is on each curve: an offset in a segment."""
        kind, payload = self._record(record_id)
        named = references(payload) if kind == PARAMETER else None
        _need(named is not None, "parameter")
        ids, offset = named
        rest = payload[offset:]
        count = len(ids)
        if len(rest) == 4 + 12 * count and rest[:4] == struct.pack("<I", count):
            start = 4
        else:
            _need(rest[:1] == bytes((0x80 + count,)) if count < 0x80 else False, "parameter")
            _need(rest[1 + 12 * count :] in (b"", b"\0\0\0"), "parameter")
            start = 1
        found: dict[int, tuple[float, int]] = {}
        for index, record in enumerate(ids):
            value = struct.unpack_from("<di", rest, start + 12 * index)
            _need(math.isfinite(value[0]), "parameter")
            found.setdefault(record, value)
        return found

    def _ends(self, edge_id: int) -> tuple[int, int, int]:
        """The curve and the two vertices of an edge."""
        edge = self.topology.parts(edge_id, EDGE)
        _need(edge is not None and len(edge[0]) == 5, "edge")
        return edge[0][:3]

    def _edge(self, edge_id: int) -> Edge:
        """An edge on the simplest of its forms that has both ends."""
        curve_id, start, end = self.ends(edge_id)
        at_start, at_end = map(self._parameters, self.topology.parts(edge_id, EDGE)[0][3:])
        choices = []
        first_reason = None
        for index, form_id in enumerate(self.forms(curve_id)):
            keys = (form_id, curve_id) if index == 0 else (form_id,)
            low = next((at_start[key] for key in keys if key in at_start), None)
            high = next((at_end[key] for key in keys if key in at_end), None)
            if low is None or high is None:
                continue
            try:
                form = self.form(form_id)
                surface = self.surface(form.surface_id)
                values = [form.parameter(*low), form.parameter(*high)]
            except Unread as reason:
                first_reason = first_reason or reason
                continue
            _need(values[0] != values[1], "edge-of-no-length")
            choices.append(Edge(edge_id, start, end, form, surface, *values))
        if not choices:
            raise first_reason or Unread("edge-without-form")
        order = list(_FORMS)
        best = min(
            choices, key=lambda e: (order.index(e.form.kind), e.surface.kind == NURBS)
        )
        for other in choices:
            for mine, its in zip(best.ends, other.ends):
                _need(math.dist(mine, its) <= VERTEX_TOL_MM, "edge-forms-apart")
        return best


# -- sweeps as B-splines ------------------------------------------------------


def _curve_params(curve: StoredCurve) -> dict:
    return {
        "degree": curve.degree,
        "control_points": curve.poles,
        "knots": curve.knots,
        "multiplicities": curve.multiplicities,
        "weights": [1.0] * len(curve.poles),
    }


def _turns(start: float, end: float) -> tuple[list[float], list[tuple[float, float, float]]]:
    """An arc in quarters at most: its knots, and (cos, sin, weight) of each pole.

    A pole with a weight below 1 stands outside the circle, so its cosine and
    its sine are divided by the weight.
    """
    count = max(1, math.ceil((end - start) / (math.pi / 2.0) - 1e-9))
    half = (end - start) / count / 2.0
    poles = []
    for index in range(2 * count + 1):
        angle = start + index * half
        weight = math.cos(half) if index % 2 else 1.0
        poles.append((math.cos(angle) / weight, math.sin(angle) / weight, weight))
    return [start + 2.0 * half * index for index in range(count + 1)], poles


def _weight(curve: dict, weights: Sequence[float], t: float) -> float:
    flat = [(w, 0.0, 0.0) for w in weights]
    return spline_geometry.curve_evaluate({**curve, "control_points": flat}, t)[0]


def _rational_point(curve: dict, poles: Sequence, weights: Sequence[float], t: float) -> Point3:
    heavy = [tuple(w * x for x in pole) for pole, w in zip(poles, weights)]
    size = _weight(curve, weights, t)
    point = spline_geometry.curve_evaluate({**curve, "control_points": heavy}, t)
    return tuple(x / size for x in point)


def _line_of_poles(form: Form, surface: Surface) -> dict:
    """The curve of a B-spline surface where one parameter stays, as a B-spline."""
    start, stop, du, dv = form.numbers
    _need((du, dv) in ((0.0, 1.0), (1.0, 0.0)), "profile")
    params = surface.frame
    still, moves = ("u", "v") if du == 0.0 else ("v", "u")
    at, shift = (start, stop) if du == 0.0 else (stop, start)
    low, high = params[f"{still}_knots"][0], params[f"{still}_knots"][-1]
    _need(low <= at <= high, "profile")
    poles, weights = params["control_points"], params.get("weights")
    weights = weights or [[1.0] * len(row) for row in poles]
    if still == "u":
        poles, weights = list(zip(*poles)), list(zip(*weights))
    across = {name: params[f"{still}_{name}"] for name in ("degree", "knots", "multiplicities")}
    points = [_rational_point(across, row, sizes, at) for row, sizes in zip(poles, weights)]
    sizes = [_weight(across, row, at) for row in weights]
    return {
        "degree": params[f"{moves}_degree"],
        "control_points": points,
        "knots": [knot - shift for knot in params[f"{moves}_knots"]],
        "multiplicities": list(params[f"{moves}_multiplicities"]),
        "weights": sizes,
    }


def _plane_curve(form: Form, plane: Surface) -> dict:
    """A form on a plane as an exact B-spline in space."""
    if form.kind == SPLINE_FORM:
        points = [plane.point(*form.uv(t)) for t in form.knots]
        first, second = form.numbers
        zero = plane.point(0.0, 0.0)
        in_space = [
            [tuple(p - o for p, o in zip(plane.point(*uv), zero)) for uv in lane]
            for lane in (first, second)
        ]
        poles = _hermite_poles(form.knots, points, *in_space)
        count = len(form.knots)
        return {
            "degree": 5,
            "control_points": poles,
            "knots": form.knots,
            "multiplicities": (6, *[3] * (count - 2), 6),
            "weights": [1.0] * len(poles),
        }
    if form.kind == BSPLINE_FORM:
        (curve,) = form.numbers
        poles = [plane.point(*uv) for uv in curve["control_points"]]
        return {**curve, "control_points": poles, "weights": [1.0] * len(poles)}
    if form.kind == ARC_FORM:
        u, v, radius, start, end = form.numbers
        first = second = scale = radius
        tilt = 0.0
    else:
        _need(form.kind == ELLIPSE_FORM, "profile")
        u, v, first, second, tilt, scale, start, end = form.numbers
    _need(0.0 < (end - start) / scale <= 2.0 * math.pi * (1.0 + 1e-6), "profile")
    knots, poles = _turns(start / scale, end / scale)
    cos, sin = math.cos(tilt), math.sin(tilt)
    return {
        "degree": 2,
        "control_points": [
            plane.point(
                u + first * x * cos - second * y * sin, v + first * x * sin + second * y * cos
            )
            for x, y, _w in poles
        ],
        "knots": knots,
        "multiplicities": [3, *[2] * (len(knots) - 2), 3],
        "weights": [w for _x, _y, w in poles],
    }


def _grid(u: tuple, v: tuple, poles: list, weights: list) -> dict:
    params = {
        "u_degree": u[0],
        "v_degree": v[0],
        "control_points": tuple(map(tuple, poles)),
        "u_multiplicities": tuple(u[1]),
        "v_multiplicities": tuple(v[1]),
        "u_knots": tuple(u[2]),
        "v_knots": tuple(v[2]),
    }
    if any(w != 1.0 for row in weights for w in row):
        params["weights"] = tuple(map(tuple, weights))
    return params


def _extruded(curve: dict, direction: Point3, low: float, high: float) -> dict:
    """The profile along u, and the direction along v."""
    return _grid(
        (curve["degree"], curve["multiplicities"], curve["knots"]),
        (1, (2, 2), (low, high)),
        [[_along(p, (v, direction)) for v in (low, high)] for p in curve["control_points"]],
        [[w, w] for w in curve["weights"]],
    )


def _revolved(
    curve: dict,
    origin: Point3,
    u_axis: Point3,
    v_axis: Point3,
    axis: Point3,
    angles: tuple[float, float],
) -> dict:
    """The profile along u, and the angle along v."""
    knots, turns = _turns(*angles)
    rows, weights = [], []
    for pole, pole_weight in zip(curve["control_points"], curve["weights"], strict=True):
        offset = tuple(p - o for p, o in zip(pole, origin))
        x, y, height = (_dot(offset, a) for a in (u_axis, v_axis, axis))
        rows.append(
            [
                _along(
                    origin,
                    (x * cos - y * sin, u_axis),
                    (x * sin + y * cos, v_axis),
                    (height, axis),
                )
                for cos, sin, _weight in turns
            ]
        )
        weights.append([pole_weight * weight for _cos, _sin, weight in turns])
    return _grid(
        (curve["degree"], curve["multiplicities"], curve["knots"]),
        (2, [3, *[2] * (len(knots) - 2), 3], knots),
        rows,
        weights,
    )


# -- the curve of an edge ----------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Circle:
    centre: Point3
    #: The edge turns to the left about this axis.
    axis: Point3
    towards: Point3
    radius: float


def _circle(edge: Edge) -> Circle | None:
    """The circle of an edge, when its form and its surface say that it is one."""
    form, surface = edge.form, edge.surface
    ahead = edge.t_end > edge.t_start
    if form.kind == ARC_FORM and surface.kind == PLANE:
        u, v, radius = form.numbers[:3]
        centre, axis = surface.point(u, v), surface.frame[3]
    elif form.kind == LINE_FORM and surface.kind in (CYLINDER, CONE, SPHERE, TORUS):
        u, _v, du, dv = form.numbers
        origin, u_axis, v_axis, w_axis = surface.frame[:4]
        span = abs(edge.t_end - edge.t_start)
        if abs(dv) * span <= STILL_MM < abs(du) * span:
            ahead = ahead == ((du > 0.0) != surface.flipped)
            start = edge.point(edge.t_start)
            height = _dot(tuple(p - o for p, o in zip(start, origin)), w_axis)
            centre, axis = _along(origin, (height, w_axis)), w_axis
            radius = math.dist(start, centre)
        elif abs(du) * span <= STILL_MM < abs(dv) * span and surface.kind in (SPHERE, TORUS):
            ahead = ahead == (dv > 0.0)
            angle = u / surface.scales[0]
            outward = _along((0.0, 0.0, 0.0), (math.cos(angle), u_axis), (math.sin(angle), v_axis))
            major = surface.frame[4] if surface.kind == TORUS else 0.0
            centre, axis = _along(origin, (major, outward)), _cross(outward, w_axis)
            radius = surface.frame[-1]
        else:
            return None
    else:
        return None
    if radius <= 1e-9:
        return None
    if not ahead:
        axis = tuple(-x for x in axis)
    start = edge.point(edge.t_start)
    return Circle(centre, axis, tuple(p - c for p, c in zip(start, centre)), radius)


def _circle_distance(circle: Circle, point: Point3) -> float:
    """Distance from ``point`` to the analytic circle locus, in mm."""
    offset = tuple(p - c for p, c in zip(point, circle.centre))
    height = _dot(offset, circle.axis)
    across = math.sqrt(max(0.0, _dot(offset, offset) - height * height))
    return math.hypot(height, across - circle.radius)


def _flat_crossing(first: Circle, other: Circle | Point3, near: Point3) -> Point3 | None:
    """Where ``first`` crosses ``other`` in its own plane, the one nearest ``near``.

    ``other`` is a circle, or a second point of a line through ``near``.
    ``None`` when the two are not in one plane, touch, or are the same circle.
    """
    axis = first.axis

    def flat(point: Point3) -> bool:
        return abs(_dot(axis, tuple(p - c for p, c in zip(point, first.centre)))) <= CURVE_TOL_MM

    if not flat(near):
        return None
    if isinstance(other, Circle):
        if math.dist(_cross(axis, other.axis), (0.0, 0.0, 0.0)) > 1e-9 or not flat(other.centre):
            return None
        between = tuple(b - a for a, b in zip(first.centre, other.centre))
        apart = math.sqrt(_dot(between, between))
        if apart <= CURVE_TOL_MM:
            return None
        along = tuple(x / apart for x in between)
        at = (first.radius**2 - other.radius**2 + apart**2) / (2.0 * apart)
        foot = _along(first.centre, (at, along))
        across = _cross(axis, along)
        half = first.radius**2 - at**2
    else:
        line = tuple(b - a for a, b in zip(near, other))
        length = math.sqrt(_dot(line, line))
        if length <= CURVE_TOL_MM or not flat(other):
            return None
        across = tuple(x / length for x in line)
        to_centre = tuple(c - a for a, c in zip(near, first.centre))
        foot = _along(near, (_dot(to_centre, across), across))
        half = first.radius**2 - math.dist(foot, first.centre) ** 2
    # Curves that touch have no crossing that rounding leaves in place.
    if half <= (1e-2 * first.radius) ** 2:
        return None
    half = math.sqrt(half)
    return min((_along(foot, (side * half, across)) for side in (-1.0, 1.0)), key=lambda p: math.dist(p, near))


def _corner(middle: Point3, ends: Sequence[tuple[Edge, int]]) -> Point3:
    """The vertex of edges whose stored ends disagree by their rounding.

    Two arcs of one face that cross at a slant do so away from the middle of
    their ends, and OCCT reads a wire that crosses itself.  The crossing is
    taken only when it is no further from the middle than the ends are, and
    when it does not contradict another crossing at the same vertex.
    """
    spread = max(math.dist(middle, edge.ends[side]) for edge, side in ends)
    if spread <= ROUNDED_END_MM:
        return middle
    circles, lines = [], []
    for edge, side in ends:
        if _straight(edge):
            lines.append(edge.ends[1 - side])
        elif (circle := _circle(edge)) is not None:
            circles.append(circle)
    found = []
    for index, first in enumerate(circles):
        for other in (*circles[index + 1 :], *lines):
            point = _flat_crossing(first, other, middle)
            if point is not None and math.dist(point, middle) <= 4.0 * spread:
                found.append(point)
    if not found or any(math.dist(found[0], p) > CURVE_TOL_MM for p in found[1:]):
        return middle
    return found[0]


def _straight(edge: Edge) -> bool:
    if edge.form.kind == LINE_FORM and edge.surface.kind == PLANE:
        return True
    start, end = edge.ends
    length = math.dist(start, end)
    if length <= 1e-9:
        return False
    along = tuple((b - a) / length for a, b in zip(start, end))
    for step in range(1, 16):
        point = edge.point(edge.t_start + (edge.t_end - edge.t_start) * step / 16)
        offset = tuple(p - a for p, a in zip(point, start))
        if math.dist(offset, tuple(_dot(offset, along) * x for x in along)) > 1e-7:
            return False
    return True


def _derivative(edge: Edge, t: float) -> Point3:
    """The derivative inside the edge, by differences."""
    low, high = sorted((edge.t_start, edge.t_end))
    step = (high - low) * 1e-4
    if t - step < low or t + step > high:
        step = step if t - step < low else -step
        a, b, c = (edge.point(t + k * step) for k in range(3))
        return tuple((-3.0 * x + 4.0 * y - z) / (2.0 * step) for x, y, z in zip(a, b, c))
    a, b = edge.point(t - step), edge.point(t + step)
    return tuple((y - x) / (2.0 * step) for x, y in zip(a, b))


def _fitted_curve(
    edge: Edge,
    start: Point3,
    end: Point3,
    *,
    blend: bool = True,
) -> dict:
    """A cubic B-spline along the edge, as close as ``CURVE_TOL_MM``."""
    low, high = sorted((edge.t_start, edge.t_end))
    inside = {*edge.form.knots}
    if edge.form.kind == LINE_FORM and edge.surface.kind == NURBS:
        # The curve can bend where it goes over a knot of its patch.
        u, v, du, dv = edge.form.numbers
        for start_at, speed, name in ((u, du, "u_knots"), (v, dv, "v_knots")):
            if speed != 0.0:
                inside |= {(knot - start_at) / speed for knot in edge.surface.frame[name]}
    room = (high - low) * 1e-6
    cuts = [low, *sorted(k for k in inside if low + room < k < high - room), high]
    if edge.t_end < edge.t_start:
        cuts.reverse()
    nodes = [(cuts[0], edge.point(cuts[0]), _derivative(edge, cuts[0]))]
    waiting = [(t, edge.point(t), _derivative(edge, t)) for t in reversed(cuts[1:])]
    while waiting:
        t0, p0, d0 = nodes[-1]
        t1, p1, d1 = waiting[-1]
        h = t1 - t0
        worst = 0.0
        for x in (0.25, 0.5, 0.75):
            a, b = (1.0 + 2.0 * x) * (1.0 - x) ** 2, x * (1.0 - x) ** 2
            c, d = x * x * (3.0 - 2.0 * x), x * x * (x - 1.0)
            cubic = tuple(a * p0[i] + b * h * d0[i] + c * p1[i] + d * h * d1[i] for i in range(3))
            worst = max(worst, math.dist(cubic, edge.point(t0 + x * h)))
        if worst <= CURVE_TOL_MM or abs(h) <= room:
            nodes.append(waiting.pop())
        else:
            middle = t0 + h / 2.0
            waiting.append((middle, edge.point(middle), _derivative(edge, middle)))
        _need(len(nodes) + len(waiting) <= MAX_SEGMENTS, "edge-with-too-many-segments")
    # Smoothly blend any corner-projection endpoint shift along the curve so the
    # written cubic starts at ``start`` and ends at ``end`` without a tangent hook,
    # then verify the final blended curve stays on ``edge.surface``.
    t_first, t_last = nodes[0][0], nodes[-1][0]
    span = t_last - t_first
    delta_start = tuple(s - p for s, p in zip(start, nodes[0][1]))
    delta_end = tuple(e - p for e, p in zip(end, nodes[-1][1]))
    if blend and (any(delta_start) or any(delta_end)) and abs(span) > 0.0:
        slope = tuple((b - a) / span for a, b in zip(delta_start, delta_end))
        nodes = [
            (
                t,
                tuple(
                    x + (1.0 - (t - t_first) / span) * a + ((t - t_first) / span) * b
                    for x, a, b in zip(p, delta_start, delta_end)
                ),
                tuple(v + s for v, s in zip(d, slope)),
            )
            for t, p, d in nodes
        ]
        if max(math.hypot(*delta_start), math.hypot(*delta_end)) > CURVE_TOL_MM:
            edge_surface = _face_surface(edge.surface, True)
            end_gap = max(
                _surface_gap(edge_surface, start),
                _surface_gap(edge_surface, end),
            )
            _need(end_gap <= RULE_3_MM, "edge-off-surface")
            seg_count = len(nodes) - 1
            stride = max(1, seg_count // 16) if edge.surface.kind == NURBS else 1
            sampled_segments = sorted(
                {0, seg_count - 1, *range(0, seg_count, stride)}
            )
            for idx in sampled_segments:
                t0, p0, d0 = nodes[idx]
                t1, p1, d1 = nodes[idx + 1]
                h = t1 - t0
                for x in (0.25, 0.5, 0.75):
                    a, b = (1.0 + 2.0 * x) * (1.0 - x) ** 2, x * (1.0 - x) ** 2
                    c, d = x * x * (3.0 - 2.0 * x), x * x * (x - 1.0)
                    cubic = tuple(
                        a * p0[i] + b * h * d0[i] + c * p1[i] + d * h * d1[i]
                        for i in range(3)
                    )
                    _need(
                        _surface_gap(edge_surface, cubic) <= RULE_3_MM,
                        "edge-off-surface",
                    )
    # The parameter of the written curve is close to its length.
    length = sum(math.dist(a[1], b[1]) for a, b in itertools.pairwise(nodes))
    _need(length > 1e-9, "edge-of-no-length")
    scale = length / (nodes[-1][0] - nodes[0][0])
    poles = [start]
    for _index, ((t0, p0, d0), (t1, p1, d1)) in enumerate(itertools.pairwise(nodes)):
        h = (t1 - t0) / 3.0
        poles.append(_along(p0, (h, d0)))
        poles.append(_along(p1, (-h, d1)))
    poles.append(end)
    knots = [(t - nodes[0][0]) * scale for t, _p, _d in nodes]
    _need(all(a < b for a, b in itertools.pairwise(knots)), "edge-of-no-length")
    return {
        "degree": 3,
        "control_points": poles,
        "knots": knots,
        "multiplicities": [4, *([2] * (len(knots) - 2)), 4],
    }


def _patch_line(
    edge: Edge,
    start_point: Point3 | None = None,
    end_point: Point3 | None = None,
) -> tuple[dict, bool] | None:
    """An edge that is a parameter line of its patch: the exact curve, and its way.

    The curve is the row of poles that the patch has at that parameter, cut to
    the edge.  When projected corner endpoints ``start_point`` and ``end_point``
    are given, the curve is accepted only if its ends match them within
    ``CURVE_TOL_MM``, and the clamped end poles are snapped to the projected
    corners.
    """
    if edge.form.kind != LINE_FORM or edge.surface.kind != NURBS:
        return None
    patch = edge.surface.frame
    u, v, du, dv = edge.form.numbers
    grid = patch["control_points"]
    weights = patch.get("weights") or [[1.0] * len(row) for row in grid]
    if dv == 0.0 and du != 0.0:
        fixed, free, value, start, speed = "v", "u", v, u, du
        grid, weights = tuple(zip(*grid)), tuple(zip(*weights))
    elif du == 0.0 and dv != 0.0:
        fixed, free, value, start, speed = "u", "v", u, v, dv
    else:
        return None
    order = patch[f"{free}_degree"] + 1
    ends = patch[f"{free}_multiplicities"]
    if ends[0] != order or ends[-1] != order:
        return None
    first, last = patch[f"{fixed}_knots"][0], patch[f"{fixed}_knots"][-1]
    row, basis, _value = spline_geometry.basis_row(
        patch[f"{fixed}_knots"],
        patch[f"{fixed}_multiplicities"],
        patch[f"{fixed}_degree"],
        min(max(value, first), last),
    )
    homogeneous = [
        [
            sum(
                part * weights[row + i][j] * (grid[row + i][j][axis] if axis < 3 else 1.0)
                for i, part in enumerate(basis)
            )
            for axis in range(4)
        ]
        for j in range(len(grid[0]))
    ]
    knots = patch[f"{free}_knots"]
    room = 1e-9 * (knots[-1] - knots[0])
    low, high = sorted(start + speed * t for t in (edge.t_start, edge.t_end))
    if edge.surface.written is not None:
        if fixed == "u":
            low, high = (edge.surface.written(value, x)[1] for x in (low, high))
        elif value not in (first, last):
            return None
    low, high = (
        min(knots, key=lambda k: abs(k - x)) if min(abs(k - x) for k in knots) <= room else x
        for x in (low, high)
    )
    if not knots[0] <= low < high <= knots[-1]:
        return None
    line = {"degree": order - 1, "knots": spline_geometry.expand_knots(knots, ends)}
    scaled, clamped = exact_solid._trimmed_line(
        {**line, "control_points": [tuple(p[:3]) for p in homogeneous]}, low, high
    )
    heavy, _ = exact_solid._trimmed_line(
        {**line, "control_points": [(p[3], 0.0, 0.0) for p in homogeneous]}, low, high
    )
    heavy = [w for w, _y, _z in heavy]
    inner = sorted(set(clamped))
    curve = {
        "degree": order - 1,
        "control_points": [tuple(x / w for x in p) for p, w in zip(scaled, heavy, strict=True)],
        "knots": inner,
        "multiplicities": [clamped.count(knot) for knot in inner],
    }
    if max(heavy) - min(heavy) > 1e-12 * max(heavy):
        curve["weights"] = heavy
    forward = speed * (edge.t_end - edge.t_start) > 0.0
    if start_point is not None and end_point is not None:
        c_start, c_end = (start_point, end_point) if forward else (end_point, start_point)
        poles = curve["control_points"]
        if max(math.dist(poles[0], c_start), math.dist(poles[-1], c_end)) > CURVE_TOL_MM:
            return None
        poles[0] = c_start
        poles[-1] = c_end
    return curve, forward


# -- the text ----------------------------------------------------------------


def _surface_gap(surface: FaceSurface, point: Point3) -> float:
    """Unsigned geometric distance from ``point`` to ``surface`` without normals."""
    params = surface.params
    if surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
        return spline_geometry.surface_nearest(
            params, point, span_seeds=True, descend=True
        )[3]
    if surface.entity == "PLANE":
        origin, normal = params["origin"], params["normal"]
        return abs(_dot(tuple(p - o for p, o in zip(point, origin)), normal))
    if surface.entity == "SPHERICAL_SURFACE":
        return abs(math.dist(point, params["center"]) - float(params["radius"]))
    origin, axis = params["origin"], params["axis"]
    offset = tuple(p - o for p, o in zip(point, origin))
    height = _dot(offset, axis)
    across = math.sqrt(max(0.0, _dot(offset, offset) - height * height))
    if surface.entity == "CYLINDRICAL_SURFACE":
        return abs(across - float(params["radius"]))
    if surface.entity == "TOROIDAL_SURFACE":
        return abs(
            math.hypot(across - float(params["major_radius"]), height)
            - float(params["minor_radius"])
        )
    semi = float(params["semi_angle"])
    return abs((across - float(params["radius"])) * math.cos(semi) - height * math.sin(semi))


def _is_spindle_torus(surface: FaceSurface) -> bool:
    """True when ``surface`` is a horn/spindle torus refused by ``exact_solid._torus_equation``."""
    if surface.entity != "TOROIDAL_SURFACE":
        return False
    major = float(surface.params.get("major_radius", float("nan")))
    minor = float(surface.params.get("minor_radius", float("nan")))
    return (
        not math.isfinite(major)
        or not math.isfinite(minor)
        or major <= minor * (1.0 + exact_solid.TORUS_MIN_RING_MARGIN)
    )


def _project_corner(
    surfaces: Sequence[FaceSurface], seed: Point3
) -> Point3:
    """Project ``seed`` onto the exact intersection of ``surfaces`` under ADR-0007.

    Enforces the fixed ``2e-3`` mm displacement budget from
    :mod:`catpart.brep.exact_solid`.  For full-rank (``rank >= 3``) corners,
    floors the residual gate at ``RULE_3_MM`` (``1e-3`` mm) because decoded
    store surfaces carry ``max_mm = 0.0`` while CATIA B-rep faces may
    legitimately disagree by up to ``RULE_3_MM`` (e.g. a ``1e-4`` mm face
    mismatch 100 mm from the origin).  For underdetermined (``rank < 3``)
    corners (such as near-tangent cylinder-plane contacts), requires the
    strict ADR-0007 fit-aware residual limit without the ``RULE_3_MM`` floor
    so tangential drift up to ~0.06 mm is not silently accepted.  Fails closed
    with a named ``corner-refit-*`` refusal when a corner cannot be reconciled.
    """
    if not surfaces:
        return seed
    shift_limit = exact_solid._corner_shift_limit()
    strict_residual_limit = exact_solid._corner_residual_limit(surfaces, seed)
    residual_limit = max(strict_residual_limit, RULE_3_MM)
    spindle_tori = tuple(s for s in surfaces if _is_spindle_torus(s))
    solvable = tuple(s for s in surfaces if not _is_spindle_torus(s)) if spindle_tori else surfaces
    refusal: str | None = None
    point = seed
    solved: exact_solid._CornerSolve | None = None
    if solvable:
        solved = exact_solid._solve_tangent_corner(
            exact_solid._solve_corner(solvable, seed),
            solvable,
            seed,
            shift_limit,
            residual_limit,
        )
        effective_residual_limit = (
            residual_limit if solved.rank >= 3 else strict_residual_limit
        )
        point, refusal, _action = exact_solid._accept_corner_refit(
            solved, seed, shift_limit, effective_residual_limit
        )
        if refusal is None and spindle_tori:
            if not all(
                _surface_gap(torus, point) <= effective_residual_limit
                for torus in spindle_tori
            ):
                refusal = "corner-refit-residual-exceeded"
    else:
        refusal = "corner-refit-non-finite"
    if refusal is not None:
        # Singular parameterizations (cone apex, collapsed NURBS patch corner,
        # horn/spindle torus) or non-descending B-spline nearest searches can
        # fail gradient evaluation even when ``seed`` already lies on every
        # incident surface.
        if (solved is None or solved.failure is not None) and all(
            _surface_gap(surface, seed) <= strict_residual_limit for surface in surfaces
        ):
            return seed
        raise Unread(refusal)
    _need(all(map(math.isfinite, point)), "corner-refit-non-finite")
    return point


class _Writer:
    def __init__(self, store: Store, name: str) -> None:
        self.store = store
        self.arena = StepEntityArena(name)
        #: A corner is a vertex of the store and a number, see ``place_vertices``.
        self.points: dict[tuple[int, int], Point3] = {}
        #: Corners kept at ``seed`` under the ADR-0007 stored-solid fallback.
        self.fallback_corners: set[tuple[int, int]] = set()
        self.fallback_max_gap_mm: float = 0.0
        #: The corner at the start and at the end of an edge.
        self.ends: dict[int, tuple[tuple[int, int], tuple[int, int]]] = {}
        self._steps: collections.Counter = collections.Counter()
        self._edges: dict[int, int] = {}
        self._surfaces: dict[int, int] = {}
        self.faces: list[FaceSurface] = []
        self.shells = 0

    def _group_surfaces(
        self,
        group_edges: Sequence[int],
        edge_surfaces: Mapping[int, Sequence[int]] | None,
        seed: Point3 | None = None,
    ) -> tuple[FaceSurface, ...]:
        """Collect unique incident stored surfaces for one vertex group."""
        seen: set[int] = set()
        found: list[FaceSurface] = []

        def add_surface(surface_id: int) -> bool:
            if surface_id in seen:
                return True
            try:
                surface = self.store.surface(surface_id)
            except Unread:
                return False
            seen.add(surface_id)
            found.append(_face_surface(surface, True))
            return True

        for edge_id in group_edges:
            curve_id = self.store.ends(edge_id)[0]
            lump_sids = (
                set(edge_surfaces.get(edge_id, ())) if edge_surfaces is not None else set()
            )
            form_surfaces: list[int] = []
            extra_forms: list[int] = []
            for form_id in self.store.forms(curve_id):
                try:
                    form = self.store.form(form_id)
                except Unread:
                    continue
                if not lump_sids or form.surface_id in lump_sids:
                    if add_surface(form.surface_id) and form.surface_id not in form_surfaces:
                        form_surfaces.append(form.surface_id)
                elif form.surface_id not in extra_forms:
                    extra_forms.append(form.surface_id)
            if len(form_surfaces) < 2 and seed is not None:
                for surface_id in extra_forms:
                    try:
                        surface = self.store.surface(surface_id)
                    except Unread:
                        continue
                    if _surface_gap(_face_surface(surface, True), seed) <= RULE_3_MM:
                        if add_surface(surface_id) and surface_id not in form_surfaces:
                            form_surfaces.append(surface_id)
            if len(form_surfaces) < 2 and edge_surfaces is not None:
                for surface_id in edge_surfaces.get(edge_id, ()):
                    add_surface(surface_id)
        return tuple(found)

    def place_vertices(
        self,
        edge_ids: set[int],
        loops: Sequence[Sequence[int]],
        edge_surfaces: Mapping[int, Sequence[int]] | None = None,
    ) -> None:
        """Project each vertex group onto the exact intersection of its incident surfaces.

        The store joins two corners that are a micrometre apart, and leaves
        out the edge between them.  A side of a letter one micrometre high then
        has two edges only, from the same vertex to the same vertex.  There the
        corners go apart again.
        """
        found: dict[int, list[tuple[int, int, Point3]]] = collections.defaultdict(list)
        for edge_id in edge_ids:
            edge = self.store.edge(edge_id)
            for side, (vertex, point) in enumerate(zip((edge.start, edge.end), edge.ends)):
                _need(all(map(math.isfinite, point)), "edge-not-finite")
                found[vertex].append((edge_id, side, point))
        apart: dict[int, list[tuple[Point3, Point3]]] = collections.defaultdict(list)
        for loop in loops:
            for vertex, *pair in _thin(*map(self.store.edge, loop)) if len(loop) == 2 else ():
                apart[vertex].append(tuple(pair))
        placed: dict[tuple[int, int], tuple[int, int]] = {}
        for vertex, ends in found.items():
            for number, group in enumerate(
                _groups([point for _e, _s, point in ends], apart.get(vertex, ()))
            ):
                points = [ends[i][2] for i in group]
                middle = tuple(sum(p[i] for p in points) / len(points) for i in range(3))
                _need(all(math.dist(middle, p) <= VERTEX_TOL_MM for p in points), "vertex-apart")
                seed = _corner(middle, [(self.store.edge(ends[i][0]), ends[i][1]) for i in group])
                group_edges = [ends[i][0] for i in group]
                surfaces = self._group_surfaces(group_edges, edge_surfaces, seed)
                try:
                    projected = _project_corner(surfaces, seed)
                except Unread:
                    projected = None
                    if len(points) > 1 and surfaces:
                        best_end = min(
                            points, key=lambda p: max(_surface_gap(s, p) for s in surfaces)
                        )
                        try:
                            projected = _project_corner(surfaces, best_end)
                        except Unread:
                            projected = None
                    if projected is None:
                        # CATIA V4/V5 stored B-reps can carry a 1e-3..5e-2 mm
                        # vertex tolerance on migrated or NURBS/torus corners
                        # whose mesh still passes Rule 3 (ADR-0007 addendum).
                        # Keep ``seed`` as an unresolved fallback corner when
                        # every incident surface is within VERTEX_TOL_MM.
                        if surfaces:
                            gaps = [_surface_gap(s, seed) for s in surfaces]
                            if all(gap <= VERTEX_TOL_MM for gap in gaps):
                                projected = seed
                                self.fallback_corners.add((vertex, number))
                                self.fallback_max_gap_mm = max(
                                    self.fallback_max_gap_mm, max(gaps)
                                )
                        if projected is None:
                            raise
                self.points[vertex, number] = projected
                placed.update({ends[i][:2]: (vertex, number) for i in group})
        for edge_id in edge_ids:
            self.ends[edge_id] = placed[edge_id, 0], placed[edge_id, 1]

    def step(self, start: tuple[int, int], end: tuple[int, int]) -> int:
        """The edge between two corners that are one vertex in the store."""
        _need(start[0] == end[0], "loop-not-in-order")
        self._steps[start, end] += 1
        a, b = self.points[min(start, end)], self.points[max(start, end)]
        line = self.arena.line(a, tuple(y - x for x, y in zip(a, b)))
        return self.arena.oriented_edge(self.arena.edge_curve(a, b, line), start < end)

    def edge(self, edge_id: int) -> int:
        if edge_id not in self._edges:
            self._edges[edge_id] = self._write_edge(self.store.edge(edge_id))
        return self._edges[edge_id]

    def _write_edge(self, edge: Edge) -> int:
        arena = self.arena
        start_corner, end_corner = self.ends[edge.record_id]
        start, end = self.points[start_corner], self.points[end_corner]
        has_fallback = (
            start_corner in self.fallback_corners or end_corner in self.fallback_corners
        )
        circle = _circle(edge)
        circle_tol = VERTEX_TOL_MM if has_fallback else CURVE_TOL_MM
        if _straight(edge):
            _need(math.dist(start, end) > 1e-7, "edge-of-no-length")
            curve = arena.line(start, tuple(b - a for a, b in zip(start, end)))
        elif (
            circle is not None
            and max(_circle_distance(circle, start), _circle_distance(circle, end))
            <= circle_tol
        ):
            curve = arena.circle(circle.centre, circle.axis, circle.radius, circle.towards)
        elif (
            line := _patch_line(
                edge, None if has_fallback else start, None if has_fallback else end
            )
        ) is not None:
            curve, forward = line
            return arena.edge_curve(
                start, end, arena.b_spline_curve_with_knots(**curve), forward
            )
        else:
            curve = arena.b_spline_curve_with_knots(
                **_fitted_curve(edge, start, end, blend=not has_fallback)
            )
        return arena.edge_curve(start, end, curve)

    def surface(self, record_id: int) -> int:
        if record_id not in self._surfaces:
            self._surfaces[record_id] = self._write_surface(self.store.surface(record_id))
        return self._surfaces[record_id]

    def _write_surface(self, surface: Surface) -> int:
        arena, frame = self.arena, surface.patch or surface.frame
        if isinstance(frame, dict):
            return arena.b_spline_surface_with_knots(frame)
        origin, u_axis, _v_axis, w_axis, *numbers = frame
        if surface.kind == PLANE:
            return arena.plane(origin, w_axis, u_axis)
        if surface.kind == CYLINDER:
            return arena.cylindrical_surface(origin, w_axis, numbers[0], u_axis)
        if surface.kind == SPHERE:
            return arena.spherical_surface(origin, numbers[0], w_axis, u_axis)
        if surface.kind == TORUS:
            return arena.toroidal_surface(origin, w_axis, *numbers, u_axis)
        wall, radius = numbers
        return arena.conical_surface(origin, w_axis, radius, math.pi / 2.0 - wall, u_axis)

    def face(self, face_id: int, sense: int) -> int:
        """One face with its outside on the hand of ``sense``."""
        ids, tail = self.store.topology.parts(face_id, FACE)
        own = struct.unpack_from("<h", tail)[0]
        surface = self.surface(ids[0])
        bounds = []
        for loop_id in ids[1:]:
            uses = [
                (edge, use * own * sense, self.store.ends(edge)[1:])
                for edge, use in self.store.topology.loop(loop_id)
            ]
            chain = [ends if use == 1 else ends[::-1] for _edge, use, ends in uses]
            if any(a[1] != b[0] for a, b in zip(chain, chain[1:] + chain[:1])):
                uses.reverse()
                chain.reverse()
            _need(
                all(a[1] == b[0] for a, b in zip(chain, chain[1:] + chain[:1])),
                "loop-not-in-order",
            )
            steps = []
            for (edge, use, _ends), (after, after_use, _) in zip(uses, uses[1:] + uses[:1]):
                steps.append(self.arena.oriented_edge(self.edge(edge), use == 1))
                corners = self.ends[edge][use == 1], self.ends[after][after_use != 1]
                if corners[0] != corners[1]:
                    steps.append(self.step(*corners))
            loop = self.arena.edge_loop(steps)
            bounds.append(
                self.arena.face_bound(loop) if bounds else self.arena.face_outer_bound(loop)
            )
        read = self.store.surface(ids[0])
        same = (own * sense == 1) != read.flipped
        self.faces.append(_face_surface(read, same))
        return self.arena.advanced_face(len(self.faces), "decoded", bounds, surface, same)

    def lump(self, lump: Lump) -> None:
        """A solid for each cell.  The wall of a cavity is written from inside it."""
        for cell in lump.cells:
            shells = [
                self.arena.closed_shell(
                    self.face(face, sense * shell.side) for face, sense in shell.faces
                )
                for shell in cell.shells
            ]
            self.shells += len(shells)
            _need(
                all(n == 1 == self._steps[b, a] for (a, b), n in list(self._steps.items())),
                "step-of-one-face",
            )
            if len(shells) == 1:
                self.arena.manifold_solid_brep(shells[0])
            else:
                self.arena.brep_with_voids(shells[0], shells[1:])


def _thin(first: Edge, second: Edge) -> list[tuple[int, Point3, Point3]]:
    """The vertices of edges side by side where the two end apart, with both ends.

    Two straight edges can leave one corner together and end apart, a sliver
    that comes to a point.  With one vertex at each end they are one line.
    """
    if {first.start, first.end} != {second.start, second.end} or first.start == first.end:
        return []
    ends = second.ends if first.start == second.start else second.ends[::-1]
    pairs = list(zip((first.start, first.end), first.ends, ends))
    if not all(math.dist(a, b) <= VERTEX_TOL_MM for _vertex, a, b in pairs):
        return []
    apart = [pair for pair in pairs if math.dist(*pair[1:]) > SAME_POINT_MM]
    if len(apart) < 2 and not (_straight(first) and _straight(second)):
        return []
    return apart


def _groups(
    points: Sequence[Point3], pairs: Sequence[tuple[Point3, Point3]]
) -> list[list[int]]:
    """The points of a vertex, or those around each corner of its widest pair."""
    # A short edge of the outline can be left out at the same vertex.  Its two
    # corners stay one, because no face has the edge between them.
    corners = max(pairs, key=lambda pair: math.dist(*pair)) if pairs else points[:1]
    groups: list[list[int]] = [[] for _corner in corners]
    for index, point in enumerate(points):
        closest = min(range(len(corners)), key=lambda i: math.dist(point, corners[i]))
        groups[closest].append(index)
    return [group for group in groups if group]


# -- which bodies the file shows ----------------------------------------------


class _Near:
    """Points in a grid, to find the ones close to another point."""

    def __init__(self, points: Sequence[Sequence[float]], size: float) -> None:
        self.size = size
        self.cells: dict[tuple[int, ...], list] = collections.defaultdict(list)
        self.add(points)

    def add(self, points: Sequence[Sequence[float]]) -> None:
        for point in points:
            self.cells[self._cell(point)].append(point)

    def _cell(self, point: Sequence[float]) -> tuple[int, ...]:
        return tuple(math.floor(x / self.size) for x in point)

    def has(self, point: Sequence[float]) -> bool:
        a, b, c = self._cell(point)
        return any(
            math.dist(point, other) <= self.size
            for i in (a - 1, a, a + 1)
            for j in (b - 1, b, b + 1)
            for k in (c - 1, c, c + 1)
            for other in self.cells.get((i, j, k), ())
        )


def _lump_faces(lump: Lump) -> set[int]:
    return {face for cell in lump.cells for shell in cell.shells for face, _s in shell.faces}


def _lump_edges(lump: Lump) -> set[int]:
    return {edge for cell in lump.cells for shell in cell.shells for edge in shell.edges}


def _loops(store: Store, lumps: Sequence[Lump]) -> list[list[int]]:
    """The edges of each loop of these lumps."""
    return [
        [edge for edge, _sense in store.topology.loop(loop)]
        for lump in lumps
        for face in sorted(_lump_faces(lump))
        for loop in store.topology.parts(face, FACE)[0][1:]
    ]


def _edge_surfaces(store: Store, lumps: Sequence[Lump]) -> dict[int, tuple[int, ...]]:
    """Surface record IDs of the faces in ``lumps`` incident to each edge."""
    incident: dict[int, list[int]] = collections.defaultdict(list)
    for lump in lumps:
        for face in sorted(_lump_faces(lump)):
            ids = store.topology.parts(face, FACE)[0]
            surface_id = ids[0]
            for loop in ids[1:]:
                for edge_id, _sense in store.topology.loop(loop):
                    if surface_id not in incident[edge_id]:
                        incident[edge_id].append(surface_id)
    return {edge_id: tuple(surface_ids) for edge_id, surface_ids in incident.items()}


class _FaceBox:
    """A face with the box where its points can be."""

    def __init__(self, store: Store, face_id: int) -> None:
        ids = store.topology.parts(face_id, FACE)[0]
        self.surface = store.surface(ids[0])
        points = []
        for loop_id in ids[1:]:
            for edge_id, _sense in store.topology.loop(loop_id):
                edge = store.edge(edge_id)
                span = edge.t_end - edge.t_start
                points += [edge.point(edge.t_start + span * step / 4) for step in range(5)]
        low = [min(p[i] for p in points) for i in range(3)]
        high = [max(p[i] for p in points) for i in range(3)]
        # A face can go past these points: an arc between them, a tube, a ball.
        room = math.dist(low, high)
        frame = self.surface.frame
        if self.surface.kind in (SPHERE, TORUS):
            reach = sum(frame[4:])
            low, high = ([o + side * reach for o in frame[0]] for side in (-1, 1))
            room = 0.0
        elif isinstance(frame, dict):
            poles = [p for row in frame["control_points"] for p in row]
            low = [max(low[i] - room, min(p[i] for p in poles)) for i in range(3)]
            high = [min(high[i] + room, max(p[i] for p in poles)) for i in range(3)]
            room = 0.0
        self.low = [x - room - CORNER_TOL_MM for x in low]
        self.high = [x + room + CORNER_TOL_MM for x in high]

    def distance(self, point: Sequence[float]) -> float:
        if all(a <= x <= b for a, x, b in zip(self.low, point, self.high)):
            return _distance(self.surface, point)
        return math.inf

    def gap(self, point: Sequence[float]) -> float:
        """The distance, also for a patch, where it is a search."""
        found = self.distance(point)
        if found < math.inf and isinstance(self.surface.frame, dict):
            return spline_geometry.surface_nearest(
                self.surface.frame, point, span_seeds=True, descend=True
            )[3]
        return found


def _distance(surface: Surface, point: Sequence[float]) -> float:
    """From a point to the whole surface."""
    frame = surface.frame
    if isinstance(frame, dict):
        # The search is slow, and its box is enough to miss a body.
        return 0.0
    offset = tuple(p - o for p, o in zip(point, frame[0]))
    height = _dot(offset, frame[3])
    if surface.kind == PLANE:
        return abs(height)
    across = math.sqrt(max(0.0, _dot(offset, offset) - height * height))
    if surface.kind == CYLINDER:
        return abs(across - frame[4])
    if surface.kind == SPHERE:
        return abs(math.hypot(across, height) - frame[4])
    if surface.kind == TORUS:
        return abs(math.hypot(across - frame[4], height) - frame[5])
    wall, radius = frame[4:]
    return abs((across - radius) * math.sin(wall) - height * math.cos(wall))


def _shown_bodies(store: Store, vertices: Sequence[Sequence[float]]) -> list[tuple[Lump, ...]]:
    """The bodies that make the mesh, the largest first.

    The store keeps the versions of a model too.  A body is in the mesh when
    each of its corners is a vertex there.  It is taken when it has no face of
    a larger one, and it brings a corner or explains a vertex that they do not.
    When some vertex has no body, the mesh shows something that is not read
    here, and the solids would not be the whole part.
    """
    mesh = _Near(vertices, CORNER_TOL_MM)
    step = max(1, len(vertices) // MESH_SAMPLES)
    left = {tuple(map(float, vertex)): math.inf for vertex in vertices[::step]}
    bodies = sorted(
        (b for b in store.topology.bodies() if b.lumps and len(b.lumps) == len(b.lump_ids)),
        key=lambda b: (-sum(len(_lump_faces(lump)) for lump in b.lumps), -b.record_id),
    )
    shown: list[tuple[Lump, ...]] = []
    taken: set[int] = set()
    known = _Near((), SAME_POINT_MM)
    reason: Unread | None = None
    for body in bodies:
        faces = set().union(*map(_lump_faces, body.lumps))
        if faces & taken:
            continue
        try:
            corners = _corners(store, set().union(*map(_lump_edges, body.lumps)))
            if not all(map(mesh.has, corners)):
                continue
            boxes = [_FaceBox(store, face) for face in sorted(faces)]
        except Unread as unread:
            reason = reason or unread
            continue
        found = {
            point: distance
            for point, before in left.items()
            if before > SAME_POINT_MM
            and (distance := min(box.distance(point) for box in boxes)) < before
        }
        if all(map(known.has, corners)) and min(found.values(), default=1.0) > SAME_POINT_MM:
            continue
        shown.append(body.lumps)
        taken |= faces
        left.update(found)
        known.add(corners)
    if not shown or any(distance > RULE_3_MM for distance in left.values()):
        raise reason or Unread("mesh-with-no-body")
    return shown


def _corners(store: Store, edge_ids: set[int]) -> list[Point3]:
    found: dict[int, Point3] = {}
    for edge_id in edge_ids:
        edge = store.edge(edge_id)
        for vertex, point in zip((edge.start, edge.end), edge.ends):
            found.setdefault(vertex, point)
    return list(found.values())


def _face_surface(surface: Surface, same_sense: bool) -> FaceSurface:
    frame = surface.patch or surface.frame
    if isinstance(frame, dict):
        entity, params = "B_SPLINE_SURFACE_WITH_KNOTS", frame
    else:
        origin, _u_axis, _v_axis, axis, *numbers = frame
        entity, params = {
            PLANE: ("PLANE", {"origin": origin, "normal": axis}),
            CYLINDER: ("CYLINDRICAL_SURFACE", {"origin": origin, "axis": axis}),
            CONE: ("CONICAL_SURFACE", {"origin": origin, "axis": axis}),
            SPHERE: ("SPHERICAL_SURFACE", {"center": origin}),
            TORUS: ("TOROIDAL_SURFACE", {"origin": origin, "axis": axis}),
        }[surface.kind]
        if surface.kind in (CYLINDER, SPHERE):
            params["radius"] = numbers[0]
        elif surface.kind == TORUS:
            params["major_radius"], params["minor_radius"] = numbers
        elif surface.kind == CONE:
            params["semi_angle"], params["radius"] = math.pi / 2.0 - numbers[0], numbers[1]
    return FaceSurface(entity, params, same_sense, "decoded", 0.0, 0.0)


def _box_of(boxes: Sequence[_FaceBox], used: Sequence[Point3]) -> _FaceBox | None:
    """The first box that all these points are on, unless another is closer."""
    # Every n-th vertex can be on the same rim, so these only go first.
    sample = used[:: max(1, len(used) // 24)]
    found, best = None, RULE_3_MM
    for box in boxes:
        patch = isinstance(box.surface.frame, dict)
        if patch and found is not None and best <= RULE_3_MM:
            break
        worst = 0.0
        for point in itertools.chain(sample, used):
            worst = max(worst, box.distance(point))
            if worst > best:
                break
        if patch and worst <= best:
            worst = max(map(box.gap, sample[:: max(1, len(sample) // 4)]))
        if worst <= best and (found is None or worst < best - SAME_POINT_MM):
            found, best = box, worst
    return found


def _on_faces(
    boxes: Sequence[_FaceBox],
    points: Sequence[Point3],
    triangles: Sequence[tuple[int, int, int]],
) -> Iterator[tuple[_FaceBox | None, Sequence[tuple[int, int, int]]]]:
    """The triangles of a face of the mesh, with the stored face that has them.

    A few faces of a mesh take some triangles of their neighbour.  There each
    triangle finds its own face, and one that is on two of them gets None.
    """
    box = _box_of(boxes, [points[i] for i in sorted({i for t in triangles for i in t})])
    if box is not None:
        yield box, triangles
        return
    apart: dict[int, tuple[_FaceBox | None, list[tuple[int, int, int]]]] = {}
    for triangle in triangles:
        box = _box_of(boxes, [points[i] for i in triangle])
        if box is None:
            near = all(
                any(
                    box.gap(points[i])
                    <= (
                        CORNER_TOL_MM
                        if isinstance(box.surface.frame, dict)
                        else RULE_3_MM
                    )
                    for box in boxes
                )
                for i in triangle
            )
            _need(near, "mesh-face-on-no-stored-face")
        apart.setdefault(id(box), (box, []))[1].append(triangle)
    yield from apart.values()


def _middles(corners: Sequence[Point3]) -> list[Point3]:
    """The middle of a triangle and of its sides."""
    a, b, c = corners
    groups = ((a, b, c), (a, b), (b, c), (c, a))
    return [tuple(sum(p[i] for p in group) / len(group) for i in range(3)) for group in groups]


def _area(corners: Sequence[Point3]) -> float:
    a, b, c = corners
    return 0.5 * exact_solid._norm(_cross(exact_solid._sub(b, a), exact_solid._sub(c, a)))


def _loose_gap(
    boxes: Sequence[_FaceBox],
    points: Sequence[Point3],
    triangles: Sequence[tuple[int, int, int]],
) -> float:
    """Area times gap, for triangles that go from one stored face to another."""
    total = 0.0
    for triangle in triangles:
        corners = [points[i] for i in triangle]
        gaps = [min(box.gap(middle) for box in boxes) for middle in _middles(corners)]
        total += _area(corners) * max(gaps)
    return total


def _patch_gap(
    params: dict, points: Sequence[Point3], triangles: Sequence[tuple[int, int, int]]
) -> float:
    """Area times gap, for triangles with their corners on a patch.

    The gap of a triangle is the distance to the patch from its middle or from
    the middle of a side, the largest one.  A long list is sampled.
    """
    patch = spline_geometry._patch(params)
    step = max(1, len(triangles) // PATCH_SAMPLES)
    total = measured = sampled = 0.0
    place = None
    for index, corners in enumerate(triangles):
        a, b, c = triangle = [points[i] for i in corners]
        area = _area(triangle)
        total += area
        if index % step or area == 0.0:
            continue
        size = max(math.dist(a, b), math.dist(b, c), math.dist(c, a))
        worst = 0.0
        for middle in _middles(triangle):
            found = None
            if place is not None:
                # The place of the last triangle is a good start for the next.
                found = spline_geometry._surface_nearest_once(patch, middle, *place)
            if found is None or found[2] > PATCH_DOUBT * size:
                # A search that stops short makes the gap, and with it the volume
                # tolerance of Rule 3, too large.
                u, v, _point, gap = spline_geometry.surface_nearest(
                    params, middle, span_seeds=True, descend=True
                )
                found = (u, v, gap) if found is None or gap < found[2] else found
            place = found[:2]
            worst = max(worst, found[2])
        sampled += area
        measured += area * worst
    return total * measured / sampled if sampled else 0.0


def _volume_tolerance(
    store: Store,
    bodies: Sequence[Sequence[Lump]],
    vertices: Sequence[Sequence[float]],
    groups: Sequence[FaceGroup],
) -> float:
    """The volume that the triangles can miss, by the rule of the other writer.

    Each face of the mesh goes to the stored face that its vertices are on,
    and :func:`exact_solid._chord_volume_tolerance` does the rest.  A patch has
    no radius to say how far a chord is from it, so there the gap is measured.
    """
    boxes = [
        _FaceBox(store, face) for lumps in bodies for lump in lumps for face in _lump_faces(lump)
    ]
    # The rim of a cap is on the tube beside it too, so a plane goes first, and
    # another face has to be better.  The patches go last, because the distance
    # to them is a search.
    boxes.sort(key=lambda box: (isinstance(box.surface.frame, dict), box.surface.kind != PLANE))
    points = [tuple(map(float, vertex)) for vertex in vertices]
    faces, surfaces = [], {}
    missed = 0.0
    for group in groups:
        for box, triangles in _on_faces(boxes, points, group.triangles):
            if box is None:
                missed += _loose_gap(boxes, points, triangles)
                continue
            surface = _face_surface(box.surface, True)
            if surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
                missed += _patch_gap(surface.params, points, triangles)
                continue
            index = len(faces)
            surfaces[index] = surface
            faces.append(types.SimpleNamespace(face_id=index, triangles=triangles))
    volume = signed_volume(
        points, [triangle for group in groups for triangle in group.triangles]
    )
    shell = types.SimpleNamespace(faces=faces, signed_volume=volume)
    solid = types.SimpleNamespace(outer=shell, voids=())
    known = exact_solid._chord_volume_tolerance([solid], points, surfaces)
    if missed == 0.0 or volume <= 0.0:
        return known
    # At its floor, the first number says nothing about the other faces.
    return max(1e-4, (known if known > 1e-4 else 0.0) + 2.0 * missed / volume)


def stored_solid_step(
    data,
    vertices: Sequence[Sequence[float]],
    groups: Sequence[FaceGroup],
    name: str = "catpart_exact_solid",
    records: Records | None = None,
) -> ExactStepExport:
    """The solids of the store that make this mesh, or a refusal that says why.

    ``records`` takes the place of the E5 store of ``data``, which can then be None.
    """
    try:
        if records is None:
            records = read_records(data)
        _need(bool(records), "no-store")
        store = Store(records)
        bodies = _shown_bodies(store, vertices)
        tolerance = _volume_tolerance(store, bodies, vertices, groups)
        writer = _Writer(store, name)
        for lumps in bodies:
            writer.place_vertices(
                set().union(*map(_lump_edges, lumps)),
                _loops(store, lumps),
                _edge_surfaces(store, lumps),
            )
            for lump in lumps:
                writer.lump(lump)
        metadata: dict[str, object] = {"stored_solids": len(writer.arena._solid_refs)}
        if writer.fallback_corners:
            metadata["corner_refit_fallbacks"] = len(writer.fallback_corners)
            metadata["corner_refit_fallback_max_gap_mm"] = writer.fallback_max_gap_mm
        return ExactStepExport(
            step_text=writer.arena.render(),
            faces=tuple(writer.faces),
            shell_count=writer.shells,
            chord_vol_tol_rel=tolerance,
            metadata=metadata,
        )
    except TimeoutError:
        # The limit of the runner for one part.
        raise
    except Exception as reason:  # noqa: BLE001 - a bad record is a refusal
        text = str(reason) if isinstance(reason, Unread) else f"{type(reason).__name__}: {reason}"
        return ExactStepExport(step_text="", refusal=f"stored-solid: {text}")
