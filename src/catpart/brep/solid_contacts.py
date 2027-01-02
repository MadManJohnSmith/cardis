"""Places where the border of a written solid touches or crosses itself (#1853).

A solid built from the facets of a file can have a triangle with no area where a
corner meets the middle of a side, a face with two edges on top of each other, or
two walls whose jagged borders cross.  Rules 1 to 3 pass such a solid, and the
check of OpenCascade that finds it can take more than an hour.

:func:`count_contacts` looks for them in the STEP text, so it reads the solids of
every road in the same way.  It counts the pairs of edges that

* run next to each other for 0.01 mm or more, away from the corners they share; two
  that only leave a corner at a small angle do not count;
* cross on a face that both have, and go more than 0.001 mm to both sides; or
* leave one vertex that the border of a face goes through twice.

It compares two solids of one part, and it is not a rule: two faces that touch away
from every edge, or an edge that lies inside a face, are not found.

Evidence: docs/evidence/2027-01-02-dyn-1010-writer-contacts.md.
"""

from __future__ import annotations

import bisect
import itertools
import math
import re
from collections.abc import Iterator, Sequence

from catpart.brep.spline_geometry import expand_knots

Point3 = tuple[float, float, float]
Box = tuple[float, float, float, float, float, float]

#: How close two edges run, in mm: nearly one, and the precision of the project.
#: Some files have letters that stand 0.001 mm out of their ground, so a run that
#: is only in the second limit says less.
CLOSE_MM, NEAR_MM = 5e-4, 1e-3
#: The shortest run that counts, in mm.
RUN_MM = 1e-2
#: A run counts when it does not get shorter in proportion to the limit, as the
#: run of two curves that leave a corner together does.
STEADY = 0.6
#: Turn of a circle between two points of its polyline, in radians.
TURN = math.pi / 12
#: Points of a pair that is close: even ones, and ones that crowd at both ends.
EVEN, CROWDED = 64, 32
#: Two points on both sides of a crossing are at least as far apart as their
#: distances to it together; this much more is for a curved edge.
FAR = 1.05

_ENTITY = re.compile(r"#(\d+)\s*=\s*([A-Z0-9_]+)\s*\((.*?)\)\s*;", re.DOTALL)
_TOKEN = re.compile(r"'(?:[^']|'')*'|#\d+|\.[A-Z0-9_]+\.|[-+]?[0-9.]+(?:E[-+]?\d+)?|[(),$*]")
_KINDS = {
    "CARTESIAN_POINT", "DIRECTION", "AXIS2_PLACEMENT_3D", "VERTEX_POINT", "LINE", "CIRCLE",
    "ELLIPSE", "B_SPLINE_CURVE_WITH_KNOTS", "EDGE_CURVE", "ORIENTED_EDGE", "EDGE_LOOP",
    "FACE_BOUND", "FACE_OUTER_BOUND", "ADVANCED_FACE", "CLOSED_SHELL",
}  # fmt: skip


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a: Sequence[float], b: Sequence[float]) -> Point3:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _along(a: Sequence[float], way: Sequence[float], s: float) -> Point3:
    return a[0] + s * way[0], a[1] + s * way[1], a[2] + s * way[2]


def _cross(a: Sequence[float], b: Sequence[float]) -> Point3:
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def _unit(a: Sequence[float]) -> Point3:
    length = math.sqrt(_dot(a, a)) or 1.0
    return a[0] / length, a[1] / length, a[2] / length


def _arguments(text: str) -> list:
    """The arguments of an entity; a reference is an integer."""
    stack: list[list] = [[]]
    for token in _TOKEN.findall(text):
        if token == "(":
            stack.append([])
        elif token == ")":
            done = stack.pop()
            stack[-1].append(done)
        elif token[0] == "#":
            stack[-1].append(int(token[1:]))
        elif token[0] in "'.$*" and not token[1:2].isdigit():
            stack[-1].append(token)
        elif token != ",":
            stack[-1].append(float(token))
    return stack[0]


class _Edge:
    """An edge from its first vertex (0) to its second one (1)."""

    def __init__(self, ends: tuple[int, int], start: Point3, end: Point3) -> None:
        self.ends = ends
        self.faces: set[int] = set()
        self._start, self._way = start, _sub(end, start)
        self.stops = [0.0, 1.0]
        self._finish()

    def _finish(self) -> None:
        self.line = [self.at(t) for t in self.stops]
        self.length = sum(itertools.starmap(math.dist, itertools.pairwise(self.line)))

    def at(self, t: float) -> Point3:
        return _along(self._start, self._way, t)

    def sag(self) -> float:
        """How far the edge can be from its polyline."""
        return 0.0

    def foot(self, point: Point3) -> float:
        """The parameter of the closest point."""
        size = _dot(self._way, self._way)
        return min(1.0, max(0.0, _dot(_sub(point, self._start), self._way) / size)) if size else 0.0

    def _search(self, point: Point3) -> float:
        """The same for any curve, from the closest place of its polyline."""
        gaps = [math.dist(point, p) for p in self.line]
        i = gaps.index(min(gaps))
        best = (math.inf, 0.0)
        for j in range(max(0, i - 1), min(i + 1, len(gaps) - 1)):
            a, low = self.line[j], self.stops[j]
            way = _sub(self.line[j + 1], a)
            size = _dot(way, way)
            share = min(1.0, max(0.0, _dot(_sub(point, a), way) / size)) if size else 0.0
            best = min(best, (math.dist(point, _along(a, way, share)), low + share * (self.stops[j + 1] - low)))
        t = best[1]
        for _step in range(6):
            low, high = max(0.0, t - 1e-5), min(1.0, t + 1e-5)
            way = _sub(self.at(high), self.at(low))
            size = _dot(way, way)
            if not size:
                break
            step = _dot(_sub(point, self.at(t)), way) / size * (high - low)
            t, last = min(1.0, max(0.0, t + step)), t
            if abs(t - last) < 1e-10:
                break
        return t


class _Arc(_Edge):
    """A part of a circle or an ellipse."""

    def __init__(self, ends, start, end, frame, radii, forward) -> None:
        self._origin, self._u, self._v = frame
        self._radii = radii
        low, high = self._angle(start), self._angle(end)
        turn = (high - low) % math.tau if forward else -((low - high) % math.tau)
        if ends[0] == ends[1] or abs(turn) < 1e-12:
            turn = math.tau if forward else -math.tau
        self._low, self._turn = low, turn
        count = max(1, math.ceil(abs(turn) / TURN))
        self._steps = count
        self.ends, self.faces = ends, set()
        self.stops = [i / count for i in range(count + 1)]
        self._finish()

    def _angle(self, point: Point3) -> float:
        offset = _sub(point, self._origin)
        return math.atan2(_dot(offset, self._v) / self._radii[1], _dot(offset, self._u) / self._radii[0])

    def at(self, t: float) -> Point3:
        angle = self._low + t * self._turn
        flat = _along(self._origin, self._u, self._radii[0] * math.cos(angle))
        return _along(flat, self._v, self._radii[1] * math.sin(angle))

    def sag(self) -> float:
        return max(self._radii) * (1.0 - math.cos(0.5 * self._turn / self._steps))

    def _inside(self, angle: float) -> float | None:
        t = ((angle - self._low) % math.tau if self._turn > 0 else -((self._low - angle) % math.tau)) / self._turn
        return t if t <= 1.0 else None

    def foot(self, point: Point3) -> float:
        if self._radii[0] != self._radii[1]:
            return self._search(point)
        angle = self._angle(point)
        t = self._inside(angle)
        if t is not None:
            return t
        return 0.0 if math.dist(point, self.line[0]) < math.dist(point, self.line[-1]) else 1.0


class _Spline(_Edge):
    """A B-spline edge, over the whole of its curve."""

    def __init__(self, ends, degree, poles, knots, forward) -> None:
        self._degree, self._poles, self._knots, self._forward = degree, poles, knots, forward
        self._low, self._high = knots[degree], knots[-degree - 1]
        size = self._high - self._low
        spans = sorted({(k - self._low) / size for k in knots[degree : len(knots) - degree]})
        parts = 1 if degree == 1 else 4
        stops = [a + (b - a) * i / parts for a, b in itertools.pairwise(spans) for i in range(parts)] + [1.0]
        self.stops = stops if forward else [1.0 - t for t in reversed(stops)]
        self.ends, self.faces = ends, set()
        self._finish()
        middles = (self.at(0.5 * (a + b)) for a, b in itertools.pairwise(self.stops))
        self._sag = 1.5 * max(
            math.dist(m, _along(a, _sub(b, a), 0.5)) for m, (a, b) in zip(middles, itertools.pairwise(self.line))
        )

    def at(self, t: float) -> Point3:
        degree, knots = self._degree, self._knots
        u = self._low + (self._high - self._low) * (t if self._forward else 1.0 - t)
        span = min(max(bisect.bisect_right(knots, u) - 1, degree), len(knots) - degree - 2)
        points = self._poles[span - degree : span + 1]
        for level in range(1, degree + 1):
            for i in range(degree, level - 1, -1):
                low = knots[span - degree + i]
                size = knots[i + 1 + span - level] - low
                share = (u - low) / size if size else 0.0
                points[i] = _along(points[i - 1], _sub(points[i], points[i - 1]), share)
        return points[degree]

    def sag(self) -> float:
        return self._sag

    def foot(self, point: Point3) -> float:
        return self._search(point)


def _box(points: Sequence[Point3], margin: float) -> Box:
    return tuple(  # type: ignore[return-value]
        [min(p[i] for p in points) - margin for i in range(3)]
        + [max(p[i] for p in points) + margin for i in range(3)]
    )


def _overlap(a: Box, b: Box) -> bool:
    return (
        a[0] <= b[3] and b[0] <= a[3] and a[1] <= b[4] and b[1] <= a[4] and a[2] <= b[5] and b[2] <= a[5]
    )  # fmt: skip


def _pinches(border: list[tuple[_Edge, bool]]) -> Iterator[tuple[_Edge, _Edge]]:
    """The pairs of edges that leave one vertex, in a border that has no seam."""
    if len({id(edge) for edge, _along in border}) < len(border):
        return
    leaving: dict[int, _Edge] = {}
    for edge, along in border:
        vertex = edge.ends[0 if along else 1]
        if vertex in leaving:
            yield leaving[vertex], edge
        leaving[vertex] = edge


def _pairs(boxes: list[tuple[Box, int]]) -> Iterator[tuple[int, int]]:
    """The pairs of owners that have two boxes in touch."""
    live: list[tuple[Box, int]] = []
    seen: set[tuple[int, int]] = set()
    for box, owner in sorted(boxes):
        live = [item for item in live if item[0][3] >= box[0]]
        for rival, rival_owner in live:
            pair = (min(owner, rival_owner), max(owner, rival_owner))
            if pair[0] != pair[1] and pair not in seen and _overlap(box, rival):
                seen.add(pair)
                yield pair
        live.append((box, owner))


def _stations(edge: _Edge) -> list[float]:
    """Parameters that crowd at both ends, where a contact of a few micrometres is."""
    low = min(0.5, 2e-3 / edge.length) if edge.length else 0.5
    crowded = [low * (0.5 / low) ** (i / CROWDED) for i in range(CROWDED)]
    even = {i / EVEN for i in range(EVEN + 1)}
    return sorted(even.union(crowded, (1.0 - t for t in crowded), edge.stops))


def _runs(points: list[Point3], gaps: list[float], limit: float) -> bool:
    """Whether the points stay within the limit for a stretch that is not a corner."""
    limits = (limit, 0.25 * limit, 4.0 * limit)
    lengths = [0.0, 0.0, 0.0]
    for (p, q), (a, b) in zip(itertools.pairwise(points), itertools.pairwise(gaps)):
        low, high = min(a, b), max(a, b)
        if low <= limits[2] and high < math.inf:
            size = math.dist(p, q)
            for i, bound in enumerate(limits):
                if low <= bound:
                    lengths[i] += size if high <= bound else size * (bound - low) / (high - low)
    near, quarter, wide = lengths
    return near >= RUN_MM and (quarter >= STEADY * near or near >= STEADY * wide)


def _contact(a: _Edge, b: _Edge, one_face: bool) -> int:
    """How ``a`` touches ``b``: 2 when they cross or are nearly one, 1 near, 0 not."""
    shared = [a.line[i] for i, end in ((0, a.ends[0]), (-1, a.ends[1])) if end in b.ends]
    points, free = [], []
    sides: list[float] = []  # the greatest distance of each stretch on one side
    last: tuple[Point3, Point3, float] | None = None  # point, offset and gap
    here, skip, widest = (0.0, 0.0, 0.0), 0.0, 0.0
    for station in _stations(a):
        point = a.at(station)
        points.append(point)
        if math.dist(point, here) < skip:  # a distance cannot change faster than that
            free.append(math.inf)
            continue
        t = b.foot(point)
        offset = _sub(point, b.at(t))
        gap = math.sqrt(_dot(offset, offset))
        here, skip, widest = point, gap - 8.0 * NEAR_MM, max(widest, gap)
        inside = 0.0 < t < 1.0
        free.append(gap if inside and all(math.dist(point, s) > NEAR_MM for s in shared) else math.inf)
        if not inside:
            sides, last = [], None
            continue
        if gap < 1e-7 or not one_face:
            continue
        flips = last is not None and _dot(offset, last[1]) < 0.0
        if flips and gap + last[2] <= FAR * math.dist(point, last[0]):
            sides.append(gap)
        elif flips or not sides:
            sides = [gap]
        else:
            sides[-1] = max(sides[-1], gap)
        if len(sides) > 1 and min(sides[-2:]) > NEAR_MM:
            return 2
        last = point, offset, gap
    if len(shared) == 2 and one_face and widest <= CLOSE_MM:
        return 2  # nothing of the face is between them, however short they are
    return 2 if _runs(points, free, CLOSE_MM) else int(_runs(points, free, NEAR_MM))


class _Text:
    """The solids of a STEP text."""

    def __init__(self, text: str) -> None:
        self._raw = {int(m[1]): (m[2], m[3]) for m in _ENTITY.finditer(text) if m[2] in _KINDS}
        self._edges: dict[int, _Edge | None] = {}

    def _get(self, ref: int) -> tuple[str, list]:
        kind, arguments = self._raw[ref]
        return kind, _arguments(arguments)

    def _numbers(self, ref: int) -> Point3:
        return tuple(self._get(ref)[1][1])  # type: ignore[return-value]

    def _frame(self, ref: int) -> tuple[Point3, Point3, Point3]:
        _kind, (_name, origin, axis, side) = self._get(ref)
        up = _unit(self._numbers(axis))
        flat = self._numbers(side)
        flat = _unit(_along(flat, up, -_dot(flat, up)))
        return self._numbers(origin), flat, _cross(up, flat)

    def _edge(self, ref: int) -> _Edge | None:
        if ref not in self._edges:
            _kind, (_name, first, second, curve, sense) = self._get(ref)
            start, end = (self._numbers(self._get(v)[1][1]) for v in (first, second))
            ends, forward = (first, second), sense == ".T."
            kind, arguments = self._get(curve) if curve in self._raw else ("", [])
            edge = None
            if kind == "LINE":
                edge = _Edge(ends, start, end)
            elif kind in ("CIRCLE", "ELLIPSE"):
                frame = self._frame(arguments[1])
                edge = _Arc(ends, start, end, frame, (arguments[2], arguments[-1]), forward)
            elif kind:
                poles = [self._numbers(p) for p in arguments[2]]
                knots = expand_knots(arguments[7], [int(m) for m in arguments[6]])
                edge = _Spline(ends, int(arguments[1]), poles, knots, forward)
            self._edges[ref] = edge
        return self._edges[ref]

    def shells(self) -> Iterator[tuple[list[_Edge], list[list[tuple[_Edge, bool]]]]]:
        """The edges of each shell and the borders of its faces."""
        for ref, (kind, _rest) in self._raw.items():
            if kind != "CLOSED_SHELL":
                continue
            edges: dict[int, _Edge] = {}
            borders = []
            for number, face in enumerate(self._get(ref)[1][1]):
                for bound in self._get(face)[1][1]:
                    loop = self._get(bound)[1][1]
                    sides = []
                    for side in self._get(loop)[1][1] if loop in self._raw else ():
                        _kind, (*_rest, edge_ref, along) = self._get(side)
                        edge = self._edge(edge_ref)
                        if edge is not None:
                            edge.faces.add(number)
                            edges[edge_ref] = edge
                            sides.append((edge, along == ".T."))
                    borders.append(sides)
            yield list(edges.values()), borders


def count_contacts(step_text: str) -> tuple[int, int]:
    """The pairs of edges that cross, pinch or are nearly one, and all that are near.

    Of two solids the one with the smaller answer is the better one.
    """
    found = [kind for _a, _b, kind in contacts(step_text)]
    return found.count(2), len(found)


def contacts(step_text: str) -> Iterator[tuple[_Edge, _Edge, int]]:
    """The pairs of edges that touch, and how: see :func:`_contact`."""
    for edges, borders in _Text(step_text).shells():
        for border in borders:
            yield from ((a, b, 2) for a, b in _pinches(border))
        boxes = []
        for i, edge in enumerate(edges):
            margin = edge.sag() + NEAR_MM
            boxes += [(_box(part, margin), i) for part in itertools.pairwise(edge.line)]
        for i, j in _pairs(boxes):
            a, b = edges[i], edges[j]
            if not _may_meet(a, b):
                continue
            one_face = bool(a.faces & b.faces)
            kind = _contact(a, b, one_face)
            if kind < 2:
                kind = max(kind, _contact(b, a, one_face))
            if kind:
                yield a, b, kind


def _may_meet(a: _Edge, b: _Edge) -> bool:
    """A quick no for two straight edges that leave one corner apart."""
    if type(a) is _Edge and type(b) is _Edge:
        shared = [(i, b.ends.index(end)) for i, end in enumerate(a.ends) if end in b.ends]
        if len(shared) == 1:
            i, j = shared[0]
            ways = [_unit(_sub(e.line[1 - k], e.line[k])) for e, k in ((a, i), (b, j))]
            return _dot(*ways) > 0.9
    return True
