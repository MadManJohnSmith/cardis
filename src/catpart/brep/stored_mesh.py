"""The triangles of a solid that a store describes, from its own records.

:mod:`catpart.geometry.e5_planar` has one way to cut each kind of face, and it
gives no mesh when one face is of another kind.  Here every face is cut the same
way, on the surface, the edges and the senses that
:class:`catpart.brep.stored_solid.Store` reads:

* each edge of the store is one chain of points on its curve, and the two faces
  that meet there use the same points, so the shell closes by construction;
* each face is cut in the (u, v) plane of its own surface, by a Delaunay
  triangulation that keeps its loops;
* a curved face gets more points inside, on the surface, until the normal turns
  little along each side of a triangle.

Nothing is fitted or welded, and one record that does not read means no mesh.

Evidence: docs/evidence/2027-01-01-dyn-949-stored-solid-mesh.md.
"""

from __future__ import annotations

import collections
import dataclasses
import fractions
import functools
import math
from collections.abc import Callable, Iterable, Sequence

from catpart.brep import framed_sweeps, stored_solid
from catpart.brep.stored_solid import VERTEX_TOL_MM, Edge, Store, Surface, Unread, _need
from catpart.brep.stored_topology import EDGE, FACE, LOOP, Records, Shell, Topology
from catpart.geometry import e5_planar, mesh

Point2 = tuple[float, float]
Point3 = tuple[float, float, float]
Triangle = tuple[int, int, int]
#: A corner (``v``, vertex, 0), a point of an edge (``e``, edge, index) or a
#: point inside a face (``f``, face, index).
Key = tuple[str, int, int]

#: The chord of an arc of 15 degrees, the step of ``e5_planar``, is as far from
#: the arc as this part of its length.
_SAG = math.tan(e5_planar._ARC_STEP_RAD / 4.0) / 2.0
#: The normal turns less than this along a side inside a face.
_TURN = math.cos(1.5 * e5_planar._ARC_STEP_RAD)
#: A side closer than this to its surface is not cut again, in mm.
_FLAT_MM = 1e-3
#: How many times the edges of a face that does not cut are made finer.
_FINER = 4
#: From here on, the two ends of an arc do not give its plane.
_WIDEST_ARC = math.radians(179.0)
_MAX_ROUNDS = 60


# -- a Delaunay triangulation that keeps some sides ----------------------------


def _side(a: Point2, b: Point2, c: Point2) -> float:
    """Above zero when ``c`` is on the left of ``a -> b``.  The sign is exact."""
    left = (b[0] - a[0]) * (c[1] - a[1])
    right = (b[1] - a[1]) * (c[0] - a[0])
    found = left - right
    if abs(found) > 1e-15 * (abs(left) + abs(right)):
        return found
    (ax, ay), (bx, by), (cx, cy) = (tuple(map(fractions.Fraction, p)) for p in (a, b, c))
    exact = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    return (exact > 0) - (exact < 0)


def _in_circle(a: Point2, b: Point2, c: Point2, d: Point2) -> bool:
    """Whether ``d`` is inside the circle of ``a, b, c``, in exact numbers if close."""

    def value(ax, ay, bx, by, cx, cy):
        aa, bb, cc = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
        parts = (
            *(aa * bx * cy, -aa * by * cx),
            *(bb * cx * ay, -bb * cy * ax),
            *(cc * ax * by, -cc * ay * bx),
        )
        return sum(parts), sum(map(abs, parts))

    found, size = value(*(p[i] - d[i] for p in (a, b, c) for i in (0, 1)))
    if abs(found) > 1e-14 * size:
        return found > 0.0
    f = fractions.Fraction
    return value(*(f(p[i]) - f(d[i]) for p in (a, b, c) for i in (0, 1)))[0] > 0


class _Plane:
    """Triangles in the plane, counterclockwise.  ``apex[a, b]`` is the corner left of a -> b."""

    def __init__(self, points: Sequence[Point2]) -> None:
        low = [min(p[i] for p in points) for i in (0, 1)]
        high = [max(p[i] for p in points) for i in (0, 1)]
        size = 64.0 * (max(high[0] - low[0], high[1] - low[1]) or 1.0)
        x, y = (low[0] + high[0]) / 2.0, (low[1] + high[1]) / 2.0
        #: The first three points are a triangle around all the others.
        self.points: list[Point2] = [
            (x - size, y - size),
            (x + size, y - size),
            (x, y + size),
        ]
        self.apex: dict[tuple[int, int], int] = {}
        self.fixed: collections.Counter[tuple[int, int]] = collections.Counter()
        self._last = (0, 1)
        self._add(0, 1, 2)

    def _add(self, a: int, b: int, c: int) -> None:
        self.apex[a, b], self.apex[b, c], self.apex[c, a] = c, a, b
        self._last = (a, b)

    def _drop(self, a: int, b: int, c: int) -> None:
        del self.apex[a, b], self.apex[b, c], self.apex[c, a]

    def is_fixed(self, a: int, b: int) -> bool:
        return (min(a, b), max(a, b)) in self.fixed

    def _around(self, point: Point2) -> tuple[int, int, int]:
        """A triangle that has the point inside or on its border."""
        a, b = self._last if self._last in self.apex else next(iter(self.apex))
        for _ in range(4 * len(self.apex) + 8):
            c = self.apex[a, b]
            for start, end in ((a, b), (b, c), (c, a)):
                if _side(self.points[start], self.points[end], point) < 0:
                    _need((end, start) in self.apex, "mesh-point-outside")
                    a, b = end, start
                    break
            else:
                return a, b, c
        raise Unread("mesh-walk")

    def insert(self, point: Point2) -> int | None:
        """The index of a new point, or None when it is on a fixed side or a corner."""
        a, b, c = self._around(point)
        if any(self.points[i] == point for i in (a, b, c)):
            return None
        index = len(self.points)
        for start, end, other in ((a, b, c), (b, c, a), (c, a, b)):
            if _side(self.points[start], self.points[end], point) != 0:
                continue
            if self.is_fixed(start, end) or (end, start) not in self.apex:
                return None
            far = self.apex[end, start]
            self.points.append(point)
            self._drop(start, end, other)
            self._drop(end, start, far)
            ring = [(start, far), (far, end), (end, other), (other, start)]
            break
        else:
            self.points.append(point)
            self._drop(a, b, c)
            ring = [(a, b), (b, c), (c, a)]
        for start, end in ring:
            self._add(start, end, index)
        self._relax(ring)
        return index

    def beside_a_fixed_side(self, point: Point2) -> bool:
        """Whether a fixed side is seen from a point at an angle over 150 degrees.

        No side can be cut there so well that it is flatter than the fixed one,
        and the next points would only come closer and closer to it.
        """
        x, y = point
        for a, b in self.fixed:
            (ax, ay), (bx, by) = self.points[a], self.points[b]
            ax, ay, bx, by = ax - x, ay - y, bx - x, by - y
            dot = ax * bx + ay * by
            if dot < 0.0 and 4.0 * dot * dot > 3.0 * (ax * ax + ay * ay) * (bx * bx + by * by):
                return True
        return False

    def _relax(self, sides: Iterable[tuple[int, int]]) -> None:
        """Turn sides until no free one has a closer point across."""
        waiting = list(sides)
        while waiting:
            a, b = waiting.pop()
            if (a, b) not in self.apex or (b, a) not in self.apex or self.is_fixed(a, b):
                continue
            c, d = self.apex[a, b], self.apex[b, a]
            if _in_circle(*(self.points[i] for i in (a, b, c, d))) and self._crosses(a, b, c, d):
                self._flip(a, b, c, d)
                waiting += [(a, d), (d, b), (b, c), (c, a)]

    def _crosses(self, a: int, b: int, c: int, d: int) -> bool:
        """Whether the diagonal c-d can take the place of a-b."""
        p = self.points
        return _side(p[d], p[c], p[a]) * _side(p[d], p[c], p[b]) < 0

    def _flip(self, a: int, b: int, c: int, d: int) -> None:
        self._drop(a, b, c)
        self._drop(b, a, d)
        self._add(a, d, c)
        self._add(d, b, c)

    def fix(self, a: int, b: int) -> None:
        """Make a-b a side.  A point or a fixed side in its way is a refusal."""
        p = self.points
        crossing: collections.deque[tuple[int, int]] = collections.deque()
        if (a, b) not in self.apex and (b, a) not in self.apex:
            # Turn around a until the triangle that a -> b leaves through.
            c = next(end for start, end in self.apex if start == a)
            first = c
            while True:
                d = self.apex[a, c]
                left, right = _side(p[a], p[b], p[d]), _side(p[a], p[b], p[c])
                if left > 0 > right and _side(p[c], p[d], p[b]) < 0:
                    break
                c = d
                _need(c != first, "mesh-side")
            while True:
                _need(not self.is_fixed(c, d), "mesh-sides-cross")
                crossing.append((c, d))
                far = self.apex[d, c]
                if far == b:
                    break
                where = _side(p[a], p[b], p[far])
                _need(where != 0, "mesh-point-on-side")
                c, d = (c, far) if where > 0 else (far, d)
        made: list[tuple[int, int]] = []
        for _ in range(16 * len(crossing) ** 2 + 16):
            if not crossing:
                break
            c, d = crossing.popleft()
            e, f = self.apex[c, d], self.apex[d, c]
            if not self._crosses(c, d, e, f) or _side(p[e], p[f], p[c]) == 0:
                crossing.append((c, d))
                continue
            self._flip(c, d, e, f)
            if {e, f} != {a, b} and _side(p[a], p[b], p[e]) * _side(p[a], p[b], p[f]) < 0:
                crossing.append((f, e))
            else:
                made.append((f, e))
        _need(not crossing, "mesh-side")
        self.fixed[min(a, b), max(a, b)] += 1
        self._relax(made)

    def inside(self) -> list[Triangle]:
        """The triangles that an odd number of sides of the loops goes around."""
        around = [(0, 1, False)]
        seen: set[tuple[int, int]] = set()
        found: list[Triangle] = []
        while around:
            a, b, within = around.pop()
            if (a, b) in seen or (a, b) not in self.apex:
                continue
            c = self.apex[a, b]
            seen.update(((a, b), (b, c), (c, a)))
            if within:
                found.append((a, b, c))
            for start, end in ((a, b), (b, c), (c, a)):
                sides = self.fixed.get((min(start, end), max(start, end)), 0)
                around.append((end, start, within ^ bool(sides & 1)))
        return found


# -- the store ------------------------------------------------------------------


class _Arcs(Store):
    """A store that also reads the arcs that are too wide for a B-spline."""

    def _surface(self, record_id: int, depth: int = 0) -> Surface:
        kind, payload = self._record(record_id)
        try:
            return super()._surface(record_id, depth)
        except Unread:
            found = _wide_fillet(payload) if kind == stored_solid.FILLET else None
            if found is None:
                raise
            return found


def _wide_fillet(payload: bytes) -> Surface | None:
    """A rolling-ball fillet by its arcs; v is a share of the angle."""
    for body in (payload, payload[1:]):
        sweep = framed_sweeps._read(framed_sweeps._FILLET, body, _WIDEST_ARC)
        if isinstance(sweep, framed_sweeps.Fillet):
            break
    else:
        return None
    limits = stored_solid.sweep_section(stored_solid.FILLET, body)
    if limits is None or not limits[0] < limits[1]:
        return None
    low, high = limits
    arcs = functools.lru_cache(maxsize=64)(lambda u: [jet[0] for jet in sweep.at(u, range(10))])

    def point(u: float, v: float) -> Point3:
        numbers = arcs(min(max(u, sweep.knots[0]), sweep.knots[-1]))
        first, second, centre = (numbers[i : i + 3] for i in (0, 3, 6))
        angle = numbers[9]
        turned = min(max((v - low) / (high - low), 0.0), 1.0) * angle
        if math.sin(angle) <= 0.0:
            return tuple(first)
        one, two = math.sin(angle - turned) / math.sin(angle), math.sin(turned) / math.sin(angle)
        return tuple(c + one * (a - c) + two * (b - c) for a, b, c in zip(first, second, centre))

    return Surface(stored_solid.FILLET, point, {})


def _flat(edge: Edge, low: float, high: float, ends: tuple[Point3, Point3], sag: float) -> bool:
    """Whether the curve stays close to the chord between two parameters."""
    length = math.dist(*ends)
    return all(
        _off(edge.point(low + (high - low) * share), *ends) <= max(sag * length, 1e-9)
        for share in (0.25, 0.5, 0.75)
    )


#: Moves of one :func:`_lowest` search; the Dev part that uses it needs under 170.
_MAX_MOVES = 2000


def _lowest(value: Callable[[float], float], start: float, step: float) -> float:
    """The lowest place of a distance that is close to a first guess."""
    best, smallest = (value(start), start), 1e-9 * step
    # A damaged file can put the place far from the guess: stop after a fixed number of moves.
    for _ in range(_MAX_MOVES):
        if not (best[0] > 1e-7 and step > smallest):
            break
        near = min((value(t), t) for t in (best[1] - step, best[1] + step))
        if near[0] < best[0]:
            best = near
        else:
            step /= 2.0
    return best[1]


def _off(point: Point3, start: Point3, end: Point3) -> float:
    """From a point to the line between two others."""
    along = tuple(b - a for a, b in zip(start, end))
    offset = tuple(b - a for a, b in zip(start, point))
    size = sum(x * x for x in along)
    share = min(max(sum(x * y for x, y in zip(along, offset)) / size, 0.0), 1.0) if size else 0.0
    return math.dist(offset, tuple(share * x for x in along))


def _first_there(value: Callable[[float], float], far: float, near: float) -> float:
    """From ``near`` to ``far``, where a distance is already the one of ``far``."""
    enough = value(far) + 1e-7
    for _ in range(60):
        middle = (far + near) / 2.0
        if value(middle) <= enough:
            far = middle
        else:
            near = middle
    return far


def _local(surface: Surface, point: Point3) -> Point3:
    offset = tuple(p - o for p, o in zip(point, surface.frame[0]))
    return tuple(stored_solid._dot(offset, axis) for axis in surface.frame[1:4])


def _on_plane(surface: Surface, point: Point3) -> Point2:
    return _local(surface, point)[:2]


def _on_cylinder(surface: Surface, point: Point3) -> Point2:
    x, y, z = _local(surface, point)
    return math.atan2(y, x) * surface.scales[0], z


def _on_sphere(surface: Surface, point: Point3) -> Point2 | None:
    x, y, z = _local(surface, point)
    if math.hypot(x, y) <= 1e-3 * surface.frame[4]:
        return None
    return math.atan2(y, x) * surface.scales[0], math.atan2(z, math.hypot(x, y)) * surface.scales[1]


def _on_torus(surface: Surface, point: Point3) -> Point2 | None:
    x, y, z = _local(surface, point)
    major, minor = surface.frame[4:]
    if major <= minor:
        return None
    tube = math.atan2(z, math.hypot(x, y) - major)
    return math.atan2(y, x) * surface.scales[0], tube * surface.scales[1]


#: The surfaces where a point gives (u, v) with no search.
_CLOSED_FORM = {
    stored_solid.PLANE: _on_plane,
    stored_solid.CYLINDER: _on_cylinder,
    stored_solid.SPHERE: _on_sphere,
    stored_solid.TORUS: _on_torus,
}


@dataclasses.dataclass(frozen=True)
class _Chain:
    """An edge: the keys of its points, the points, and their parameters."""

    keys: tuple[Key, ...]
    parameters: tuple[float, ...]


class _Shell:
    """One closed shell and the points that its faces share."""

    def __init__(self, store: Store, shell: Shell) -> None:
        self.store = store
        self.shell = shell
        self.points: dict[Key, Point3] = {}
        self.finer: collections.Counter[int] = collections.Counter()
        self.chains: dict[int, _Chain] = {}
        self._place_vertices()

    def _place_vertices(self) -> None:
        """Each vertex goes to the middle of the ends of its edges."""
        found: dict[int, list[Point3]] = collections.defaultdict(list)
        for edge_id in self.shell.edges:
            edge = self.store.edge(edge_id)
            for vertex, point in zip((edge.start, edge.end), edge.ends):
                _need(all(map(math.isfinite, point)), "edge-not-finite")
                found[vertex].append(point)
        for vertex, points in found.items():
            middle = tuple(math.fsum(p[i] for p in points) / len(points) for i in range(3))
            _need(all(math.dist(middle, p) <= VERTEX_TOL_MM for p in points), "vertex-apart")
            self.add(("v", vertex, 0), middle)

    def add(self, key: Key, point: Point3) -> None:
        if len(self.points) >= e5_planar.MAX_MID_POINTS:
            raise Unread("too-many-points")
        self.points[key] = point

    def chain(self, edge_id: int) -> _Chain:
        """The points of an edge, the same ones for both of its faces."""
        if edge_id in self.chains:
            return self.chains[edge_id]
        edge = self.store.edge(edge_id)
        sag = _SAG / 2.0 ** self.finer[edge_id]
        done = [edge.t_start]
        waiting = [edge.t_end]
        while waiting:
            low, high = done[-1], waiting[-1]
            if _flat(edge, low, high, (edge.point(low), edge.point(high)), sag):
                done.append(waiting.pop())
                continue
            _need(len(done) + len(waiting) < e5_planar.MAX_FACE_VERTICES, "mesh-edge-too-long")
            middle = (low + high) / 2.0
            _need(min(low, high) < middle < max(low, high), "mesh-edge")
            waiting.append(middle)
        keys: list[Key] = [("v", edge.start, 0)]
        for index, t in enumerate(done[1:-1]):
            keys.append(("e", edge_id, index))
            self.add(keys[-1], edge.point(t))
        keys.append(("v", edge.end, 0))
        self.chains[edge_id] = _Chain(tuple(keys), tuple(done))
        return self.chains[edge_id]

    def make_finer(self, edge_ids: Iterable[int]) -> None:
        for edge_id in edge_ids:
            self.finer[edge_id] += 1
            self.chains.pop(edge_id, None)


class _Cut:
    """One face of a shell, in the plane of its surface."""

    def __init__(self, shell: _Shell, face_id: int) -> None:
        self.shell = shell
        self.face_id = face_id
        ids = shell.store.topology.parts(face_id, FACE)[0]
        self.surface = shell.store.surface(ids[0])
        self.loops = ids[1:]
        self.edge_ids = {
            edge for loop in self.loops for edge, _sense in shell.store.topology.loop(loop)
        }
        #: Sides that another face has too, so they need a point of their own.
        self.split: set[frozenset[Key]] = set()

    # The loops in (u, v) ----------------------------------------------------

    def _on_face(
        self,
        loop_id: int,
        place: int,
        edge_id: int,
        corners: tuple[Point3, Point3],
        look: bool,
    ) -> Callable[[float], Point2] | None:
        """The form of an edge on this face, by the share of the edge that is behind.

        None when the store does not say where the edge ends on this form.  With
        ``look``, such an end is the place of the form that is closest to the corner.
        """
        store = self.shell.store
        named = store.topology.parts(loop_id, LOOP)[0][2 * place]
        at_ends = [store._parameters(i) for i in store.topology.parts(edge_id, EDGE)[0][3:]]
        curve = store.ends(edge_id)[0]
        try:
            form, first = store.form(named), store.form(store.forms(curve)[0])
        except Unread:
            return None

        def gap(t: float, corner: Point3) -> float:
            return math.dist(self._at(form.uv(t)), corner)

        ends: list[tuple[float, bool]] = []
        for at_end, corner in zip(at_ends, corners):
            # An end can give the curve alone, whose parameter is the one of the
            # first form.  Most of the other forms have the same one.
            if named in at_end:
                t, own = form.parameter(*at_end[named]), True
            elif curve in at_end:
                t, own = first.parameter(*at_end[curve]), False
            else:
                return None
            if gap(t, corner) > VERTEX_TOL_MM:
                if not look:
                    return None
                edge = store.edge(edge_id)
                step = abs(edge.t_end - edge.t_start) / 32.0
                near = min((t + step * i for i in range(-128, 129)), key=lambda t: gap(t, corner))
                t, own = _lowest(lambda t: gap(t, corner), near, step), False
                if gap(t, corner) > VERTEX_TOL_MM:
                    return None
            ends.append((t, own))
        (low, low_own), (high, high_own) = ends
        if low == high:
            return None
        if math.dist(*corners) > 4.0 * VERTEX_TOL_MM:
            # A swept surface stays at its border for a parameter past the end.
            low, high = (
                low if low_own else _first_there(lambda t: gap(t, corners[0]), low, high),
                high if high_own else _first_there(lambda t: gap(t, corners[1]), high, low),
            )
        return lambda share: form.uv(low + (high - low) * share)

    def _uv(self, loop_id: int, place: int, edge_id: int) -> list[Point2]:
        """The (u, v) of each point of an edge."""
        chain = self.shell.chain(edge_id)
        points = [self.shell.points[key] for key in chain.keys]
        first, last = chain.parameters[0], chain.parameters[-1]
        shares = [(t - first) / (last - first) for t in chain.parameters]
        corners = points[0], points[-1]
        form = self._on_face(loop_id, place, edge_id, corners, False)
        if form is None:
            found = self._feet(points)
            if found is not None:
                return found
            form = self._on_face(loop_id, place, edge_id, corners, True)
            _need(form is not None, "edge-without-form")
        found = [form(shares[0])]
        for share, point in zip(shares[1:-1], points[1:-1]):
            # The two forms of an edge can go at another speed.
            found.append(form(self._share(form, share, point)))
        found.append(form(shares[-1]))
        for uv, point in zip(found, points):
            _need(math.dist(self._at(uv), point) <= VERTEX_TOL_MM, "edge-off-its-face")
        return found

    def _share(self, form: Callable[[float], Point2], share: float, point: Point3) -> float:
        """Where the form is closest to a point, from a first guess."""

        def gap(s: float) -> float:
            return math.dist(self._at(form(min(max(s, 0.0), 1.0))), point)

        return min(max(_lowest(gap, share, 1.0 / 16.0), 0.0), 1.0)

    def _feet(self, points: Sequence[Point3]) -> list[Point2] | None:
        """The (u, v) of a chain of points of a plane or a round surface away from a pole."""
        surface = self.surface
        if surface.kind not in _CLOSED_FORM:
            return None
        found: list[Point2] = []
        for point in points:
            uv = _CLOSED_FORM[surface.kind](surface, point)
            if uv is None:
                return None
            if found:
                uv = tuple(
                    x + 2.0 * math.pi * scale * round((last - x) / (2.0 * math.pi * scale))
                    if scale
                    else x
                    for x, last, scale in zip(uv, found[-1], surface.scales)
                )
            _need(math.dist(self._at(uv), point) <= VERTEX_TOL_MM, "edge-off-its-face")
            found.append(uv)
        return found

    def _loop(self, loop_id: int) -> tuple[list[Key], list[Point2]]:
        uses = self.shell.store.topology.loop(loop_id)
        sides = []
        for place, (edge_id, sense) in enumerate(uses):
            keys, uv = list(self.shell.chain(edge_id).keys), self._uv(loop_id, place, edge_id)
            sides.append((keys, uv) if sense == 1 else (keys[::-1], uv[::-1]))
        if any(a[0][-1] != b[0][0] for a, b in zip(sides, sides[1:] + sides[:1])):
            sides.reverse()
        _need(
            all(a[0][-1] == b[0][0] for a, b in zip(sides, sides[1:] + sides[:1])),
            "loop-not-in-order",
        )
        turns = [2.0 * math.pi * scale if scale else None for scale in self.surface.scales]
        keys, points = [], []
        for side_keys, uv in sides:
            if points:
                # An angle goes on from where the last side left it.
                moves = [
                    turn * round((points[-1][i] - uv[0][i]) / turn) if turn else 0.0
                    for i, turn in enumerate(turns)
                ]
                uv = [(u + moves[0], v + moves[1]) for u, v in uv]
                if math.dist(self._at(points[-1]), self._at(uv[0])) <= 2.0 * VERTEX_TOL_MM and (
                    math.dist(points[-1], uv[0]) <= self._near(uv[0])
                ):
                    side_keys, uv = side_keys[1:], uv[1:]
            keys += side_keys
            points += uv
        if len(points) > 1 and math.dist(points[0], points[-1]) <= self._near(points[0]):
            keys.pop()
            points.pop()
        elif any(
            turn and abs(points[0][i] - points[-1][i]) > 0.5 * turn for i, turn in enumerate(turns)
        ):
            raise Unread("loop-around-a-surface")
        return keys, points

    def _at(self, uv: Point2) -> Point3:
        return self.surface.point(*uv)

    def _near(self, uv: Point2) -> float:
        """How far two (u, v) of one vertex can be from each other."""
        scale = min(self._speeds(uv))
        return 2.0 * VERTEX_TOL_MM / scale if scale > 1e-3 else 0.0

    def _steps(self, uv: Point2) -> tuple[Point3, Point3]:
        """The two derivatives of the surface, by differences."""
        found = []
        for axis in (0, 1):
            size = 1e-5 * max(1.0, abs(uv[axis]))
            ahead, back = ([*uv], [*uv])
            ahead[axis] += size
            back[axis] -= size
            a, b = self._at(tuple(back)), self._at(tuple(ahead))
            found.append(tuple((y - x) / (2.0 * size) for x, y in zip(a, b)))
        return found[0], found[1]

    def _speeds(self, uv: Point2) -> tuple[float, float]:
        along, across = self._steps(uv)
        return math.hypot(*along), math.hypot(*across)

    def _normal(self, uv: Point2) -> Point3 | None:
        normal = stored_solid._cross(*self._steps(uv))
        size = math.hypot(*normal)
        return tuple(x / size for x in normal) if size > 1e-9 else None

    # The triangles -------------------------------------------------------------

    def triangles(self) -> list[tuple[Key, Key, Key]]:
        flat = self.surface.kind == stored_solid.PLANE
        loops = []
        for loop_id in self.loops:
            keys, uv = self._loop(loop_id)
            if flat:
                # The corners moved to the middle of their edges, so ask the points.
                uv = [_on_plane(self.surface, self.shell.points[key]) for key in keys]
            loops.append((keys, uv))
        every = [uv for _keys, loop in loops for uv in loop]
        _need(len(every) <= e5_planar.MAX_FACE_VERTICES, "mesh-face-too-long")
        # A length in the plane is about the one on the surface.
        speeds = [self._speeds(uv) for uv in every] if not flat else [(1.0, 1.0)]
        scale = [max(math.fsum(s[i] for s in speeds) / len(speeds), 1e-6) for i in (0, 1)]
        plane = _Plane([(u * scale[0], v * scale[1]) for u, v in every])
        keys_of: dict[int, Key] = {}
        places: dict[Point2, int] = {}
        for keys, loop in loops:
            indices = []
            for key, (u, v) in zip(keys, loop):
                place = u * scale[0], v * scale[1]
                if place not in places:
                    index = plane.insert(place)
                    _need(index is not None, "mesh-point")
                    places[place] = index
                    keys_of[index] = key
                _need(keys_of[places[place]] == key, "mesh-two-points-in-one")
                indices.append(places[place])
            for a, b in zip(indices, indices[1:] + indices[:1]):
                if a != b:
                    plane.fix(a, b)
        self._fill(plane, keys_of, scale, flat)
        found = [tuple(keys_of[i] for i in triangle) for triangle in plane.inside()]
        # At a pole, two places of the plane are one point.
        return [triangle for triangle in found if len(set(triangle)) == 3]

    def _fill(self, plane: _Plane, keys_of: dict[int, Key], scale, flat: bool) -> None:
        """More points inside, until the triangles follow the surface."""
        points = self.shell.points
        normal = functools.cache(self._normal)
        good: set[tuple[int, int]] = set()

        def uv(index: int) -> Point2:
            return plane.points[index][0] / scale[0], plane.points[index][1] / scale[1]

        for _round in range(_MAX_ROUNDS):
            sides = {
                (min(a, b), max(a, b))
                for t in plane.inside()
                for a, b in zip(t, (t[1], t[2], t[0]))
            }
            added = False
            for a, b in sorted(sides - good):
                if plane.is_fixed(a, b) or (a, b) not in plane.apex and (b, a) not in plane.apex:
                    continue
                twice = frozenset((keys_of[a], keys_of[b])) in self.split
                start, end = uv(a), uv(b)
                if not twice and (
                    flat
                    or self._follows(start, end, points[keys_of[a]], points[keys_of[b]], normal)
                ):
                    good.add((a, b))
                    continue
                middle = tuple((x + y) / 2.0 for x, y in zip(plane.points[a], plane.points[b]))
                index = None if plane.beside_a_fixed_side(middle) else plane.insert(middle)
                if index is None:
                    good.add((a, b))
                    continue
                keys_of[index] = key = ("f", self.face_id, index)
                self.shell.add(key, self._at(uv(index)))
                _need(len(keys_of) <= e5_planar.MAX_FACE_VERTICES * 8, "mesh-face-too-large")
                added = True
            if not added:
                return
        raise Unread("mesh-face-not-smooth")

    def _follows(self, start: Point2, end: Point2, first: Point3, last: Point3, normal) -> bool:
        """Whether the straight side between two points is close to the surface."""
        middles = [
            tuple(a + (b - a) * share for a, b in zip(start, end)) for share in (0.25, 0.5, 0.75)
        ]
        gap = max(_off(self._at(uv), first, last) for uv in middles)
        if gap <= _FLAT_MM:
            return True
        across = [n for n in map(normal, (start, middles[1], end)) if n is not None]
        return gap <= _SAG * math.dist(first, last) and all(
            stored_solid._dot(a, b) >= _TURN for a in across for b in across
        )


def _mesh_of(store: Store, shell: Shell) -> tuple[list[Point3], list[list[Triangle]]]:
    """The points of a shell and the triangles of each of its faces."""
    made = _Shell(store, shell)
    faces = [_Cut(made, face_id) for face_id, _sense in shell.faces]
    users: dict[int, set[int]] = collections.defaultdict(set)
    for index, face in enumerate(faces):
        for edge_id in face.edge_ids:
            users[edge_id].add(index)
    cut: dict[int, list[tuple[Key, Key, Key]]] = {}
    waiting = set(range(len(faces)))
    for _round in range(_MAX_ROUNDS):
        while waiting:
            index = min(waiting)
            face = faces[index]
            try:
                cut[index] = face.triangles()
                waiting.discard(index)
            except Unread as reason:
                # Two chains can cross where their curves are close.  Finer ones may not.
                if not str(reason).startswith("mesh-"):
                    raise
                if any(made.finer[edge_id] >= _FINER for edge_id in face.edge_ids):
                    raise Unread(f"{reason} on face {face.face_id}") from reason
                made.make_finer(face.edge_ids)
                waiting |= {other for edge_id in face.edge_ids for other in users[edge_id]}
        # Two faces can join the same two points by a side inside each of them.
        sides: dict[frozenset[Key], list[int]] = collections.defaultdict(list)
        for index, triangles in cut.items():
            for t in triangles:
                for a, b in zip(t, (t[1], t[2], t[0])):
                    sides[frozenset((a, b))].append(index)
        for side, owners in sides.items():
            if len(owners) > 2:
                for index in set(owners):
                    if owners.count(index) == 2:
                        faces[index].split.add(side)
                        waiting.add(index)
        if not waiting:
            break
    _need(not waiting, "mesh-side-of-four-faces")
    used = sorted({key for triangles in cut.values() for t in triangles for key in t})
    number = {key: index for index, key in enumerate(used)}
    return [made.points[key] for key in used], [
        [tuple(number[key] for key in t) for t in cut[index]] for index in range(len(faces))
    ]


def _largest(topology: Topology) -> Shell | None:
    """The one shell of the solid with the most faces, or None when that is not one."""
    found: dict[int, Shell] = {}
    for body in topology.bodies():
        if len(body.lumps) != len(body.lump_ids):
            continue
        shells = [shell for lump in body.lumps for cell in lump.cells for shell in cell.shells]
        if len(shells) != 1:
            return None
        found[shells[0].record_id] = shells[0]
    most = max((len(shell.faces) for shell in found.values()), default=0)
    largest = [shell for shell in found.values() if len(shell.faces) == most]
    return largest[0] if len(largest) == 1 else None


def decode(records: Records) -> e5_planar.PlanarBodyMesh | None:
    """A mesh of the one solid of a store, or None.

    ``records`` have the whole class of each record, as
    :func:`catpart.brep.stored_topology.read_records` and
    :func:`catpart.brep.framed_solid.read_framed_records` give them.
    """
    try:
        return _decode(records)
    except TimeoutError:
        raise
    except Exception:  # noqa: BLE001 - a bad record means no mesh, like ``framed_solid_step``
        return None


def _decode(records: Records) -> e5_planar.PlanarBodyMesh | None:
    store = _Arcs(records)
    shell = _largest(store.topology)
    if (
        shell is None
        or len(shell.faces) > e5_planar.MAX_FACES
        or len(shell.edges) > e5_planar.MAX_EDGES
    ):
        return None
    vertices, faces = _mesh_of(store, shell)
    _need(
        all(
            math.isfinite(x) and abs(x) <= e5_planar.MAX_MODEL_COORDINATE
            for p in vertices
            for x in p
        ),
        "mesh-not-finite",
    )
    triangles = e5_planar._orient_shell(faces)
    _need(triangles is not None, "mesh-not-oriented")
    stats = mesh.mesh_stats(triangles)
    _need(stats.closed and stats.manifold and stats.oriented, "mesh-not-closed")
    _need(e5_planar._one_triangle_component(triangles), "mesh-in-parts")
    _need(all(mesh.triangle_area(t, vertices) > 0.0 for t in triangles), "mesh-no-area")
    volume = mesh.signed_volume(vertices, triangles, precise=True)
    _need(math.isfinite(volume) and volume != 0.0, "mesh-no-volume")
    if volume < 0.0:
        triangles = [(a, c, b) for a, b, c in triangles]
    face_ids = tuple(face_id for face_id, _sense in shell.faces)
    return e5_planar.PlanarBodyMesh(
        body_id=shell.record_id,
        face_ids=face_ids,
        vertices=tuple(vertices),
        triangles=tuple(triangles),
        triangle_face_ids=tuple(
            face_id for face_id, found in zip(face_ids, faces, strict=True) for _ in found
        ),
        planar_faces_convex=False,
    )
