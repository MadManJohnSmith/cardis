"""Edges of a stored solid that lie on both of their faces (#1895).

:mod:`catpart.brep.stored_solid` writes an edge as the curve that the file has on
one of its two faces.  On a tolerant edge the file has one curve for each face and
they part, by some micrometres and up to hundredths of a millimetre, so the edge
is that far from the other face.

Where the two surfaces meet next to the edge, or pass closer to each other than
twice the limit, there is a curve within the limit of both.  :func:`settle` goes
there from a point of the stored edge.  The facets of the file have corners on the
stored edge, and Rule 3 lets each be 0.001 mm from its face, so the edge may not go
further from them.  Where no such curve is, the distance is in the file, and the
edges of that body stay as the file has them.

Evidence: docs/evidence/2027-01-02-dyn-1003-stored-edges.md.
"""

from __future__ import annotations

import copy
import itertools
import math
from collections.abc import Sequence

from catpart.brep import spline_geometry

Point3 = tuple[float, float, float]
Point2 = tuple[float, float]

#: How far an edge may be from the surface of its own face, in mm: the distance
#: of Rule 3, and the rounding of a distance that is equal to it.
EDGE_LIMIT_MM = 1e-3 + 1e-9
#: How far an edge may go to get there, in mm: along the face of a facet corner,
#: because of Rule 3, and where there is no corner.
CORNER_MOVE_MM, MOVE_LIMIT_MM = 1e-3, 1e-2
#: How much of the way to the best place an edge goes, the shortest first.  Two
#: faces that cross need half of it, two that are side by side all of it, and an
#: edge that has places of both kinds something between.
SHARES = (0.5, 0.75, 1.0)
#: Steps of the search.  The number is fixed, so that the settled curve is as
#: smooth as the stored one.
STEPS = 2
#: Below this share the two normals are one direction, and a point between the
#: two surfaces goes to the middle and not along them.
ALIGNED = 5e-2
#: Points of an edge that are measured, and how many when they come near the limit.
SAMPLES, MORE_SAMPLES = 16, 64


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a: Sequence[float], b: Sequence[float]) -> Point3:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _away(offset: Point3) -> tuple[float, Point3]:
    length = math.sqrt(_dot(offset, offset))
    return length, tuple(x / length for x in offset) if length > 0.0 else (0.0, 0.0, 0.0)


class Sheet:
    """The written surface of a face, and the distance of a point to it."""

    def __init__(self, kind: str, frame: tuple | dict) -> None:
        self.kind = kind
        self.frame = frame
        self._patch = spline_geometry._Patch(frame) if isinstance(frame, dict) else None
        #: Points of the patch with their parameters, where the search starts.
        self.seeds: list[tuple[Point3, Point2]] = []
        #: The last foot on a patch with no such points: the next one is close.
        self._last: Point2 | None = None

    def near(self, seeds: list[tuple[Point3, Point2]]) -> Sheet:
        """The same sheet, searched from these points."""
        found = copy.copy(self)
        found.seeds = seeds
        return found

    def offset(self, point: Point3) -> tuple[float, Point3]:
        """The signed distance to the surface, and its direction."""
        if self._patch is not None:
            return self._patch_offset(point)
        origin, _u, _v, axis, *numbers = self.frame
        from_origin = _sub(point, origin)
        height = _dot(from_origin, axis)
        if self.kind == "plane":
            return height, axis
        if self.kind == "sphere":
            length, outward = _away(from_origin)
            return length - numbers[0], outward
        across, outward = _away(_sub(from_origin, tuple(height * x for x in axis)))
        if self.kind == "cylinder":
            return across - numbers[0], outward
        if self.kind == "torus":
            major, minor = numbers
            length, way = _away((across - major, height, 0.0))
            return length - minor, tuple(way[0] * o + way[1] * a for o, a in zip(outward, axis))
        wall, radius = numbers
        sine, cosine = math.sin(wall), math.cos(wall)
        return (
            (across - radius) * sine - height * cosine,
            tuple(sine * o - cosine * a for o, a in zip(outward, axis)),
        )

    def _patch_offset(self, point: Point3) -> tuple[float, Point3]:
        found = (0.0, 0.0, math.inf)
        seed = self._last
        if self.seeds:
            _at, seed = min(self.seeds, key=lambda s: math.dist(s[0], point))
        if seed is not None:
            found = spline_geometry._surface_nearest_once(self._patch, point, *seed)
        if found[2] > EDGE_LIMIT_MM:
            u, v, _foot, distance = spline_geometry.surface_nearest(
                self.frame, point, span_seeds=True, descend=True
            )
            if distance < found[2]:
                found = u, v, distance
        u, v, distance = found
        self._last = u, v
        foot, along_u, along_v = self._patch.jet(u, v)[:3]
        normal = (
            along_u[1] * along_v[2] - along_u[2] * along_v[1],
            along_u[2] * along_v[0] - along_u[0] * along_v[2],
            along_u[0] * along_v[1] - along_u[1] * along_v[0],
        )
        normal = _away(normal)[1]
        offset = _sub(point, foot)
        along = _dot(offset, normal)
        if distance - abs(along) > 1e-3 * distance + 1e-9:
            # Past the border the way back is not along the normal.
            return _away(offset)
        return along, normal


def _pull(point: Point3, sheets: Sequence[Sheet]) -> Point3:
    """One step of least length toward all the sheets at once."""
    found = [sheet.offset(point) for sheet in sheets]
    size = len(found)
    # The normal equations of the move, by Gauss without pivots: the matrix is
    # positive definite, because of ``ALIGNED``.
    rows = [
        [_dot(a[1], b[1]) + (ALIGNED if i == j else 0.0) for j, b in enumerate(found)]
        + [a[0]]
        for i, a in enumerate(found)
    ]
    for i in range(size):
        for j in range(i + 1, size):
            factor = rows[j][i] / rows[i][i]
            rows[j] = [x - factor * y for x, y in zip(rows[j], rows[i])]
    shares = [0.0] * size
    for i in reversed(range(size)):
        rest = sum(rows[i][j] * shares[j] for j in range(i + 1, size))
        shares[i] = (rows[i][size] - rest) / rows[i][i]
    return tuple(
        point[k] - sum(share * way[k] for share, (_d, way) in zip(shares, found))
        for k in range(3)
    )


def settle(point: Point3, sheets: Sequence[Sheet], share: float = 1.0) -> Point3:
    """This share of the way from ``point`` to where it is on every sheet.

    Of sheets that are side by side, that is the middle.
    """
    there = point
    for _ in range(STEPS):
        there = _pull(there, sheets)
    return tuple(a + share * (b - a) for a, b in zip(point, there))


def farthest(point: Point3, sheets: Sequence[Sheet]) -> float:
    return max(abs(sheet.offset(point)[0]) for sheet in sheets)


def _along(edge, count: int) -> list[Point3]:
    span = edge.t_end - edge.t_start
    return [edge.point(edge.t_start + span * i / count) for i in range(count + 1)]


def is_far(edge, sheets: Sequence[Sheet]) -> bool:
    """Whether the stored curve of an edge goes past the limit from a face."""
    for count in (SAMPLES, MORE_SAMPLES):
        worst = max(farthest(point, sheets) for point in _along(edge, count))
        if worst > EDGE_LIMIT_MM:
            return True
        if worst < 0.5 * EDGE_LIMIT_MM:
            return False
    return False


def _on_edge(line: Sequence[Point3], points: Sequence[Point3]) -> list[Point3]:
    """The points that are beside an edge, given as a chain of its own points.

    A point past an end is beside another edge.
    """
    low = [min(p[k] for p in line) - CORNER_MOVE_MM for k in range(3)]
    high = [max(p[k] for p in line) + CORNER_MOVE_MM for k in range(3)]
    found = []
    for point in points:
        if not all(a <= x <= b for a, x, b in zip(low, point, high)):
            continue
        closest = math.inf, 0.0
        for index, (start, end) in enumerate(itertools.pairwise(line)):
            way, off = _sub(end, start), _sub(point, start)
            along = min(max(_dot(off, way) / (_dot(way, way) or 1.0), 0.0), 1.0)
            closest = min(closest, (math.dist(off, tuple(along * x for x in way)), index + along))
        if closest[0] <= CORNER_MOVE_MM and 0.0 < closest[1] < len(line) - 1:
            found.append(point)
    return found


def _left_behind(corner: Point3, sheets: Sequence[Sheet], share: float) -> float:
    """How far a facet corner is from its face once the edge there has moved.

    The corner is on one of the sheets.  The face ends at the edge, so only the
    part of the move along that sheet takes the face away from the corner.
    """
    move = _sub(settle(corner, sheets, share), corner)
    distance, normal = min((sheet.offset(corner) for sheet in sheets), key=lambda f: abs(f[0]))
    across = _dot(move, normal)
    return math.hypot(distance, math.sqrt(max(0.0, _dot(move, move) - across * across)))


def share_for(
    points: Sequence[Point3], sheets: Sequence[Sheet], corners: Sequence[Point3] = ()
) -> float | None:
    """The smallest share of the way that puts all the points within the limit.

    ``corners`` are the facet corners there, which stay where they are.
    """
    for share in SHARES:
        if all(
            math.dist(point, there := settle(point, sheets, share)) <= MOVE_LIMIT_MM
            and farthest(there, sheets) <= EDGE_LIMIT_MM
            for point in points
        ) and all(
            _left_behind(corner, sheets, share) <= CORNER_MOVE_MM for corner in corners
        ):
            return share
    return None


def edge_share(
    edge, sheets: Sequence[Sheet], facet_corners: Sequence[Point3] = ()
) -> float | None:
    """:func:`share_for` along an edge; ``None`` when it has to stay."""
    line = _along(edge, MORE_SAMPLES)
    return share_for(line, sheets, _on_edge(line, facet_corners))
