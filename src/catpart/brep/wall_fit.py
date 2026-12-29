"""Arcs pinned on their shared edges for the thin walls of raised text (#1191).

The text on a chip package is a flat shape pushed up by 0.01 mm.  Its wall is
one stored face per stroke: a strip of triangles between two parallel planes.
The fit ladder splits that strip at the corners of the letter and fits each
piece alone.  Two rows of vertices 0.01 mm apart say almost nothing about the
direction of the axis, so a piece gets a cylinder that leans, or a torus whose
tube is as high as the wall.  Each one is within the tolerance, but two pieces
that touch smoothly then have no stable intersection, and the part is refused
with ``edge-spline-exceeded``.

:func:`refit_walls` uses two facts of the mesh that a fit of one piece cannot
see.  The direction of the wall is the normal of the plane beside it.  And two
neighbours share the vertical edge between them, so both surfaces must contain
that edge.  A strip becomes a chain of cylinders, or planes, about that one
direction, each through its two end edges.  Neighbours then meet in the edge
itself.

Vertices alone do not tell an arc from a polygon: the four corners of a
rectangle are on one circle, with error zero.  So a piece may not run over a
step that looks like a flat (:data:`FLAT_STEP_RAD`).  An arc through three
places has error zero too, whatever the curve is.  The ladder takes that for a
whole stored face, and so does this module.  But a wall that has to be cut is
not one circle.  There an arc needs a fourth place, or it has to stay within the
tolerance of the mesh between the vertices as well.  A coarse freeform wall has
neither, and keeps its refusal.

The gate is the caller's unchanged ``tol_mm`` on every vertex.  A strip that
does not pass keeps the surfaces it had.  The emitter always refits a wall whose
surface is impossible, because that surface is wrong whether the part closes or
not.  It refits the other walls only in a part that it would refuse.
"""

from __future__ import annotations

import dataclasses
import functools
import itertools
import math
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from catpart.brep.exact_types import FaceGroup, FaceSurface

#: Vertices of one rim of a wall, and the two ends of a vertical edge, agree
#: within this.  It only selects candidates: the gate is ``tol_mm``.
RIM_MM = 2e-4
#: Below this share of ``tol_mm`` a piece is straight and becomes a plane.
STRAIGHT_SHARE = 0.05
#: A step between two shared columns that turns more than this, with no vertex
#: of either rim in between, is a flat.  It is the angle at which the ladder
#: splits a face (``refine_face_groups``).
FLAT_STEP_RAD = math.radians(15.0)
#: Three or more equal steps up to this one are a coarse arc and not a polygon,
#: and so are the two equal steps of a whole stored face.
#: The files draw a round corner of 90° with three steps of 30° or two of 45°.
#: For the same reason two flats that turn less than this may be a round corner,
#: and the wall keeps the surfaces it had.
COARSE_STEP_RAD = math.radians(46.0)
#: Steps are equal when they differ by less than this share.
EQUAL_SHARE = 0.15
#: One step this many times longer than the shortest step of its arc is a flat
#: beside a fine curve.  All of them can be on one large circle.  In the corpus
#: the steps of one freeform outline differ by a factor of 2.1 at most.
LONG_STEP = 3.0
#: Halvings of the search interval of :func:`_pinned_arc`.
SEARCH_STEPS = 60
#: No search when its least-squares start is this many times outside the
#: tolerance.  In the walls of the corpus the start is at most 1.6 times worse
#: than the best arc.
HOPELESS = 10.0

#: The search for the fewest pieces with evidence tries every end within this
#: many steps, and only in walls with at most this many columns.  It keeps the
#: work of one wall bounded.
SHORT_STEPS = 8
MAX_COLUMNS = 400

#: Surfaces that no wall with vertical edges can have.
NOT_A_WALL = ("CONICAL_SURFACE", "SPHERICAL_SURFACE", "TOROIDAL_SURFACE")
#: The axis of a cylinder leans when it moves sideways by more than this
#: between the two rims.  The vertices are float32, so a true wall stays far
#: below it.
LEAN_MM = 1e-5

Point2 = tuple[float, float]
Point3 = tuple[float, float, float]
Edge = tuple[int, int]
FaceKey = tuple[Any, Any]


def _sub(a, b) -> Point3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b) -> Point3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _unit(a) -> Point3 | None:
    length = math.sqrt(_dot(a, a))
    if not length > 0.0 or not math.isfinite(length):
        return None
    return (a[0] / length, a[1] / length, a[2] / length)


def _edge(a: int, b: int) -> Edge:
    return (a, b) if a < b else (b, a)


@dataclasses.dataclass(frozen=True)
class _Frame:
    """The plane of the text: its normal, two directions in it, and an origin."""

    normal: Point3
    first: Point3
    second: Point3
    origin: Point3

    @classmethod
    def at(cls, normal: Point3, origin: Point3) -> _Frame:
        helper = (1.0, 0.0, 0.0) if abs(normal[0]) < 0.9 else (0.0, 1.0, 0.0)
        first = _unit(_cross(normal, helper))
        assert first is not None
        return cls(normal, first, _cross(normal, first), origin)

    def flat(self, point) -> Point2:
        delta = _sub(point, self.origin)
        return (_dot(delta, self.first), _dot(delta, self.second))

    def lift(self, point: Point2, height: float) -> Point3:
        return tuple(
            self.origin[i]
            + point[0] * self.first[i]
            + point[1] * self.second[i]
            + height * self.normal[i]
            for i in range(3)
        )  # type: ignore[return-value]


def _turn(before: Point2, corner: Point2, after: Point2) -> float:
    """The angle by which the way through three places bends at the second."""
    first = (corner[0] - before[0], corner[1] - before[1])
    second = (after[0] - corner[0], after[1] - corner[1])
    return abs(
        math.atan2(
            first[0] * second[1] - first[1] * second[0],
            first[0] * second[0] + first[1] * second[1],
        )
    )


def _bulge(half_chord: float, radius: float) -> float:
    """How far a circle leaves the chord between two of its points."""
    if math.isinf(radius):
        return 0.0
    return radius - math.sqrt(radius * radius - half_chord * half_chord)


def _pinned_arc(
    points: Sequence[Point2], start: Point2, end: Point2, tol_mm: float = math.inf
) -> tuple[float, Point2 | None, float] | None:
    """The circle through ``start`` and ``end`` that is nearest to ``points``.

    Returns the largest distance, the centre and the radius.  The centre is
    ``None`` for a straight line.  One angle describes every circle through the
    two ends, the line among them, so the search has one dimension.  It is
    skipped when the start is far outside ``tol_mm``.
    """

    chord = (end[0] - start[0], end[1] - start[1])
    length = math.hypot(*chord)
    if not length > 0.0:
        return None
    along = (chord[0] / length, chord[1] / length)
    across = (-along[1], along[0])
    middle = ((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0)
    half = length / 2.0
    local: list[Point2] = []
    for point in points:
        delta = (point[0] - middle[0], point[1] - middle[1])
        local.append(
            (
                delta[0] * along[0] + delta[1] * along[1],
                delta[0] * across[0] + delta[1] * across[1],
            )
        )

    def worst(angle: float) -> float:
        # The centre is at ``half * cos / sin`` across the chord.  Written
        # without that quotient, the distance is also exact for the line.
        sine, cosine = math.sin(angle), math.cos(angle)
        result = 0.0
        for u, w in local:
            top = sine * (u * u + w * w - half * half) - 2.0 * half * w * cosine
            bottom = math.hypot(u * sine, w * sine - half * cosine) + half
            result = max(result, abs(top) / bottom)
        return result

    # Algebraic start: the direction (sine, cosine) with the smallest square sum.
    aa = ab = bb = 0.0
    for u, w in local:
        a, b = u * u + w * w - half * half, -2.0 * half * w
        aa, ab, bb = aa + a * a, ab + a * b, bb + b * b
    angle = 0.5 * math.atan2(2.0 * ab, aa - bb) + math.pi / 2.0
    # ``atan2`` gives the major axis; the minor one is a quarter turn away, and
    # its first component is the sine.
    angle = math.atan2(math.cos(angle), math.sin(angle))
    step = 0.1
    best = worst(angle)
    for _ in range(SEARCH_STEPS if best <= HOPELESS * tol_mm else 0):
        for candidate in (angle - step, angle + step):
            value = worst(candidate)
            if value < best:
                best, angle = value, candidate
                break
        else:
            step /= 2.0
    sine, cosine = math.sin(angle), math.cos(angle)
    if abs(sine) < 1e-9:
        return best, None, math.inf
    offset = half * cosine / sine
    centre = (middle[0] + offset * across[0], middle[1] + offset * across[1])
    return best, centre, math.hypot(offset, half)


def _rims(points: Sequence[Point3], normal: Point3) -> tuple[float, float] | None:
    """The two heights of a strip, or None when its vertices have others."""

    heights = [_dot(point, normal) for point in points]
    low, high = min(heights), max(heights)
    if high - low <= 2.0 * RIM_MM:
        return None
    if any(min(h - low, high - h) > RIM_MM for h in heights):
        return None
    return low, high


def _strip_order(
    triangles: Sequence[tuple[int, int, int]], is_low, is_vertical
) -> tuple[list[int], list[Edge]] | None:
    """Walk a strip: its triangles in order, and the edges between the rims.

    ``None`` when the triangles are not one strip, or when an open strip does
    not end in a vertical edge.
    """

    crossing: dict[Edge, list[int]] = defaultdict(list)
    for index, triangle in enumerate(triangles):
        edges = [
            _edge(triangle[i], triangle[(i + 1) % 3])
            for i in range(3)
            if is_low(triangle[i]) != is_low(triangle[(i + 1) % 3])
        ]
        if len(edges) != 2:
            return None
        for edge in edges:
            crossing[edge].append(index)
    if any(len(owners) > 2 for owners in crossing.values()):
        return None
    beside: dict[int, list[Edge]] = defaultdict(list)
    for edge, owners in crossing.items():
        for index in owners:
            beside[index].append(edge)
    ends = sorted(edge for edge, owners in crossing.items() if len(owners) == 1)
    if ends:
        if len(ends) != 2 or not all(is_vertical(edge) for edge in ends):
            return None
        start = ends[0]
    else:
        vertical = sorted(edge for edge in crossing if is_vertical(edge))
        if len(vertical) < 2:
            return None
        start = vertical[0]
    order: list[int] = []
    edges = [start]
    index = crossing[start][0]
    while True:
        order.append(index)
        first, second = beside[index]
        edges.append(second if first == edges[-1] else first)
        onward = [other for other in crossing[edges[-1]] if other != index]
        if not onward or edges[-1] == start:
            break
        index = onward[0]
    return (order, edges) if len(order) == len(triangles) else None


def _fit_strip(
    vertices: Sequence[Point3],
    triangles: Sequence[tuple[int, int, int]],
    normal: Point3,
    rims: tuple[float, float],
    tol_mm: float,
) -> list[tuple[tuple[tuple[int, int, int], ...], FaceSurface]] | None:
    """Split a strip into the fewest pinned pieces, longest first."""

    frame = _Frame.at(normal, vertices[triangles[0][0]])
    middle = (rims[0] + rims[1]) / 2.0
    flat: dict[int, Point2] = {
        index: frame.flat(vertices[index])
        for triangle in triangles
        for index in triangle
    }
    walked = _strip_order(
        triangles,
        lambda index: _dot(vertices[index], normal) < middle,
        lambda edge: math.dist(flat[edge[0]], flat[edge[1]]) <= RIM_MM,
    )
    if walked is None:
        return None
    order, edges = walked
    columns = [
        position
        for position, (a, b) in enumerate(edges)
        if math.dist(flat[a], flat[b]) <= RIM_MM
    ]
    closed = edges[0] == edges[-1]

    def place(position: int) -> Point2:
        a, b = (flat[index] for index in edges[position])
        return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)

    def is_whole(at: int, to: int) -> bool:
        return at == 0 and to == len(columns) - 1

    def is_polygon(at: int, to: int, radius: float) -> bool:
        # The corners of a polygon can lie on one circle with error zero.  A
        # curve has rim vertices between two shared columns, small steps, or
        # equal ones.  Where the arc cannot be told from the mesh, both are right.
        steps, bare = [], []
        for step in range(at, to):
            first, last = columns[step], columns[step + 1]
            half = min(math.dist(place(first), place(last)) / 2.0, radius)
            steps.append(2.0 * math.asin(half / radius))
            empty = len({i for edge in edges[first : last + 1] for i in edge}) <= 4
            if empty and _bulge(half, radius) > tol_mm:
                bare.append(steps[-1])
        if not bare:
            return False
        if max(bare) > LONG_STEP * min(steps):
            return True
        if max(bare) <= FLAT_STEP_RAD:
            return False
        equal = max(bare) - min(bare) <= EQUAL_SHARE * max(bare)
        few = len(bare) < 3 and not is_whole(at, to)
        return few or not equal or max(bare) > COARSE_STEP_RAD

    @functools.cache
    def fit(at: int, to: int) -> tuple[list[int], Point2, Point2, tuple] | None:
        first, last = columns[at], columns[to]
        indices = sorted({i for edge in edges[first : last + 1] for i in edge})
        start, end = place(first), place(last)
        arc = _pinned_arc([flat[index] for index in indices], start, end, tol_mm)
        if arc is None or arc[0] > tol_mm:
            return None
        if to - at > 1 and is_polygon(at, to, arc[2]):
            return None
        return indices, start, end, arc

    count = len(columns) - 1

    def reach(at: int) -> int | None:
        """The end of a long piece from ``at``; None when no step fits."""
        # One piece cannot be pinned on one edge, so a loop has two at least.
        farthest = (count + 1) // 2 if closed and at == 0 else count
        if fit(at, farthest) is not None:
            return farthest
        if fit(at, at + 1) is None:
            return None
        # Reach out in growing steps, then halve them: a long freeform wall
        # would ask for one fit per pair of columns otherwise.
        to, step, growing = at + 1, 1, True
        while step:
            if to + step < farthest and fit(at, to + step) is not None:
                to += step
                step = step * 2 if growing else step // 2
            else:
                step //= 2
                growing = False
        return to

    def between(at: int, to: int) -> list[Point2]:
        """At most two places of vertices that are not on the ends."""
        found = [place(columns[at]), place(columns[to])]
        for edge in edges[columns[at] : columns[to] + 1]:
            for index in edge:
                if all(math.dist(flat[index], other) > RIM_MM for other in found):
                    found.append(flat[index])
                    if len(found) == 4:
                        return found[2:]
        return found[2:]

    def stands(at: int, to: int) -> bool:
        """Whether the vertices say more than "some circle passes here"."""
        fitted = fit(at, to)
        if fitted is None:
            return False
        inside = between(at, to)
        if len(inside) != 1 or is_whole(at, to):
            return True
        _indices, start, end, (_worst, _centre, radius) = fitted
        # Three places: a line is evidence, and so is an arc that cannot be told
        # from the mesh anywhere.
        one, other = math.dist(inside[0], start), math.dist(inside[0], end)
        if one * other / (2.0 * radius) <= STRAIGHT_SHARE * tol_mm:
            return True
        return _bulge(min(max(one, other) / 2.0, radius), radius) <= tol_mm

    def corner(before: Point2, middle: Point2, after: Point2) -> bool:
        # Two flats that turn little can be a coarse curve.  They stay when that
        # curve could not be told from them.
        turn = _turn(before, middle, after)
        chord = max(math.dist(before, middle), math.dist(middle, after))
        return turn > COARSE_STEP_RAD or chord * turn / 8.0 <= tol_mm

    def joins(at: int, middle: int, to: int) -> bool:
        if between(at, middle) or between(middle, to):
            return True
        return corner(*(place(columns[step]) for step in (at, middle, to)))

    def holds(cuts: Sequence[int]) -> bool:
        spans = list(itertools.pairwise(cuts))
        if not all(stands(at, to) for at, to in spans):
            return False
        corners = list(zip(cuts, cuts[1:], cuts[2:]))
        if not all(joins(*corner) for corner in corners):
            return False
        if closed and not (between(*spans[-1]) or between(*spans[0])):
            return corner(*(place(columns[step]) for step in (cuts[-2], 0, cuts[1])))
        return True

    cuts = [0]
    while cuts[-1] < count:
        onward = reach(cuts[-1])
        if onward is None:
            return None
        cuts.append(onward)
    if not holds(cuts):
        # The longest pieces first can leave a short rest without evidence.
        # Look for the fewest pieces that all stand.
        if count > MAX_COLUMNS:
            return None
        found: dict[tuple[int, int], list[int]] = {(0, 0): [0]}
        for at in range(count):
            here = [cuts for (end, _), cuts in found.items() if end == at]
            if not here:
                continue
            ends = {
                *range(at + 1, min(at + SHORT_STEPS, count) + 1),
                reach(at) or at + 1,
            }
            if closed and at == 0:
                ends.discard(count)
            for to in sorted(ends):
                if not stands(at, to):
                    continue
                for way in here:
                    if len(way) > 1 and not joins(way[-2], at, to):
                        continue
                    known = found.get((to, at))
                    if known is None or len(way) + 1 < len(known):
                        found[to, at] = [*way, to]
        ways = [way for (end, _), way in found.items() if end == count and holds(way)]
        if not ways:
            return None
        cuts = min(ways, key=len)
    spans = list(itertools.pairwise(cuts))

    pieces = []
    for at, to in spans:
        faces = tuple(triangles[order[i]] for i in range(columns[at], columns[to]))
        surface = _piece_surface(vertices, faces, frame, fit(at, to), tol_mm)
        if surface is None:
            return None
        pieces.append((faces, surface))
    return pieces


def _piece_surface(vertices, faces, frame: _Frame, fit, tol_mm) -> FaceSurface | None:
    indices, start, end, (_worst, centre, radius) = fit
    normal = frame.normal
    outward = (0.0, 0.0, 0.0)
    crosses = []
    for a, b, c in faces:
        cross = _cross(_sub(vertices[b], vertices[a]), _sub(vertices[c], vertices[a]))
        crosses.append(cross)
        outward = (outward[0] + cross[0], outward[1] + cross[1], outward[2] + cross[2])
    points = [vertices[index] for index in indices]
    height = sum(_dot(_sub(p, frame.origin), normal) for p in points) / len(points)
    side = _unit(_cross(_sub(frame.lift(end, 0.0), frame.lift(start, 0.0)), normal))
    if side is None:
        return None
    base = frame.lift(start, height)
    offsets = [_dot(_sub(point, base), side) for point in points]
    if centre is None or max(map(abs, offsets)) <= STRAIGHT_SHARE * tol_mm:
        if _dot(side, outward) < 0.0:
            side = (-side[0], -side[1], -side[2])
        entity, params, same_sense, residuals = (
            "PLANE",
            {"origin": base, "normal": side},
            True,
            offsets,
        )
    else:
        origin = frame.lift(centre, height)

        def radial(point) -> Point3:
            delta = _sub(point, origin)
            along = _dot(delta, normal)
            return tuple(delta[i] - along * normal[i] for i in range(3))  # type: ignore[return-value]

        sense = 0.0
        for (a, b, c), cross in zip(faces, crosses):
            centroid = [
                (vertices[a][i] + vertices[b][i] + vertices[c][i]) / 3.0
                for i in range(3)
            ]
            sense += _dot(cross, radial(centroid))
        residuals = [math.sqrt(_dot(r, r)) - radius for r in map(radial, points)]
        entity, params, same_sense = (
            "CYLINDRICAL_SURFACE",
            {"origin": origin, "axis": normal, "radius": radius},
            sense > 0.0,
        )
    worst = max(map(abs, residuals))
    if worst > tol_mm:
        return None
    return FaceSurface(
        entity=entity,
        params=params,
        same_sense=same_sense,
        provenance="fitted",
        rms_mm=math.sqrt(sum(r * r for r in residuals) / len(residuals)),
        max_mm=worst,
    )


def refit_walls(
    vertices: Sequence[Sequence[float]],
    groups: Sequence[FaceGroup],
    fitted: dict[FaceKey, FaceSurface | None],
    *,
    tol_mm: float,
    all_walls: bool = False,
) -> tuple[tuple[FaceGroup, ...], dict[FaceKey, FaceSurface | None], dict[str, int]]:
    """Replace the surfaces of thin walls with pinned arcs.

    A wall is the union of the touching groups of one stored face whose
    vertices lie on two planes parallel to a flat neighbour.  A group with a
    surface decoded from the file is never the start of a wall; a flat one of
    the same stored face can be a part of it.

    By default only a wall with an impossible surface is refitted: a strip with
    vertical edges cannot be a cone, a sphere or a torus, nor a cylinder that
    leans.  ``all_walls`` also takes the other walls, for instance one with no
    surface at all.
    Returns the new groups, their surfaces, and the counts for the metadata.
    """

    points: list[Point3] = [(float(v[0]), float(v[1]), float(v[2])) for v in vertices]
    groups = list(groups)
    keys: list[FaceKey] = [(group.face_id, group.component_id) for group in groups]
    triangles = [
        [(int(t[0]), int(t[1]), int(t[2])) for t in group.triangles] for group in groups
    ]
    owners: dict[Edge, set[int]] = defaultdict(set)
    for index, group_triangles in enumerate(triangles):
        for a, b, c in group_triangles:
            for edge in (_edge(a, b), _edge(b, c), _edge(c, a)):
                owners[edge].add(index)
    beside: dict[int, set[int]] = defaultdict(set)
    for touching in owners.values():
        for index in touching:
            beside[index] |= touching - {index}

    def surface_of(index: int) -> FaceSurface | None:
        return fitted.get(keys[index])

    def flat(index: int) -> bool:
        surface = surface_of(index)
        return surface is not None and surface.entity == "PLANE"

    def decoded(index: int) -> bool:
        surface = surface_of(index)
        return surface is not None and surface.provenance == "decoded"

    def impossible(index: int, normal: Point3, rims: tuple[float, float]) -> bool:
        surface = surface_of(index)
        if surface is None:
            return False
        if surface.entity != "CYLINDRICAL_SURFACE":
            return surface.entity in NOT_A_WALL
        lean = _cross(_unit(surface.params["axis"]) or normal, normal)
        return math.hypot(*lean) * (rims[1] - rims[0]) > LEAN_MM

    def rims_of(index: int, normal: Point3) -> tuple[float, float] | None:
        used = {i for triangle in triangles[index] for i in triangle}
        return _rims([points[i] for i in used], normal)

    done: set[int] = set()
    replaced: dict[int, list[tuple[FaceGroup, FaceSurface]]] = {}
    next_component = defaultdict(int)
    for group in groups:
        next_component[group.face_id] = max(
            next_component[group.face_id], int(group.component_id) + 1
        )
    for index in range(len(groups)):
        if index in done or flat(index) or decoded(index):
            continue
        for neighbour in sorted(beside[index]):
            if not flat(neighbour):
                continue
            normal = _unit(surface_of(neighbour).params["normal"])  # type: ignore[union-attr]
            rims = rims_of(index, normal) if normal is not None else None
            if rims is None:
                continue
            wall, queue = [index], [index]
            while queue:
                for other in sorted(beside[queue.pop()]):
                    if (
                        other in wall
                        or other in done
                        or groups[other].face_id != groups[index].face_id
                        or (decoded(other) and not flat(other))
                    ):
                        continue
                    other_rims = rims_of(other, normal)
                    if other_rims is None or math.dist(rims, other_rims) > RIM_MM:
                        continue
                    wall.append(other)
                    queue.append(other)
            if not all_walls and not any(
                impossible(member, normal, rims) for member in wall
            ):
                break
            strip = [triangle for member in wall for triangle in triangles[member]]
            pieces = _fit_strip(points, strip, normal, rims, tol_mm)
            if pieces is None:
                continue
            if len(pieces) == 1 and pieces[0][1].entity == "PLANE" and len(wall) == 1:
                if surface_of(index) is None:
                    continue  # the plane fit of the ladder had its say
            new = []
            for faces, surface in pieces:
                component = next_component[groups[index].face_id]
                next_component[groups[index].face_id] += 1
                group = dataclasses.replace(
                    groups[index], component_id=component, triangles=faces
                )
                new.append((group, surface))
            replaced[min(wall)] = new
            done.update(wall)
            break

    out_groups: list[FaceGroup] = []
    out_fitted = dict(fitted)
    for index, group in enumerate(groups):
        if index in done:
            out_fitted.pop(keys[index], None)
        else:
            out_groups.append(group)
        for new_group, surface in replaced.get(index, ()):
            out_groups.append(new_group)
            out_fitted[(new_group.face_id, new_group.component_id)] = surface
    stats = {
        "walls": len(replaced),
        "groups_replaced": len(done),
        "pieces": sum(len(new) for new in replaced.values()),
    }
    return tuple(out_groups), out_fitted, stats
