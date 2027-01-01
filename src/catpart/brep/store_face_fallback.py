"""Store-circle seeds for face groups the fit ladder left unfitted (N-428).

dyn-127 showed that more Levenberg-Marquardt iterations do not close the
``near-miss`` face groups: their residual is a property of the seed, not
of the budget.  A part's decoded store circles (``33 37`` / ``33 33``
records, :func:`catpart.brep.curve_index.extract_store_curves`) carry a
different seed: two coaxial circles fix a cylinder or a cone exactly.

:func:`fit_unfitted_from_store` runs after the production ladder and only
on groups it left without a surface, so a group the ladder already
fitted is never touched.  For each such group it tries, in order:

1. an **exact** cylinder or cone from a coaxial circle pair
   (:func:`catpart.brep.curve_index.infer_coaxial_pairs`) that reproduces
   every vertex of the group within ``tol_mm``;
2. the production cylinder and cone fitters again, with the axes of the
   best store pairs added as seeds and the store circles offered as
   circle records (which lets the cylinder fitter promote a coaxial pair
   to the exact decoded parameters).

The acceptance gate is the caller's unchanged ``tol_mm``; nothing here
relaxes a tolerance.  The OCCT validator stays the final gate.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Sequence
from typing import Any

from catpart.brep import surface_fit as sf
from catpart.brep.curve_index import IndexedCircle, infer_coaxial_pairs
from catpart.brep.exact_types import FaceSurface

#: Store pairs whose axes are offered to the fitters as extra seeds.
SEED_TOP = 8
#: Vertices used to rank the pairs before the full per-vertex check.
RANK_POINTS = 8
#: Bound on the pair table, cylinders and cones together.
MAX_PAIRS = 20_000

Point3 = tuple[float, float, float]


def _radial(
    point: Sequence[float], origin: Point3, axis: Point3
) -> tuple[float, float]:
    dx = point[0] - origin[0]
    dy = point[1] - origin[1]
    dz = point[2] - origin[2]
    h = dx * axis[0] + dy * axis[1] + dz * axis[2]
    return h, math.sqrt(max(0.0, dx * dx + dy * dy + dz * dz - h * h))


def cylinder_residual(
    points, origin: Point3, axis: Point3, radius: float, bound: float = math.inf
) -> float:
    """Largest ``| |radial| - radius |`` over ``points``.

    The scan stops at the first point past ``bound``, and then returns a value
    above ``bound`` that need not be the largest.
    """
    ox, oy, oz = origin
    ax, ay, az = axis
    sqrt = math.sqrt
    worst = 0.0
    for point in points:
        dx = point[0] - ox
        dy = point[1] - oy
        dz = point[2] - oz
        h = dx * ax + dy * ay + dz * az
        squared = dx * dx + dy * dy + dz * dz - h * h
        off = abs((sqrt(squared) if squared > 0.0 else 0.0) - radius)
        if off > worst:
            worst = off
            if worst > bound:
                break
    return worst


def cone_residual(
    points,
    origin: Point3,
    axis: Point3,
    radius: float,
    semi_angle: float,
    bound: float = math.inf,
) -> float:
    """Largest perpendicular distance to the cone ``r(h) = radius + h tan(a)``.

    ``bound`` works as in :func:`cylinder_residual`.
    """
    tan_a = math.tan(semi_angle)
    cos_a = math.cos(semi_angle)
    ox, oy, oz = origin
    ax, ay, az = axis
    sqrt = math.sqrt
    worst = 0.0
    for point in points:
        dx = point[0] - ox
        dy = point[1] - oy
        dz = point[2] - oz
        h = dx * ax + dy * ay + dz * az
        squared = dx * dx + dy * dy + dz * dz - h * h
        r = sqrt(squared) if squared > 0.0 else 0.0
        off = abs((r - (radius + h * tan_a)) * cos_a)
        if off > worst:
            worst = off
            if worst > bound:
                break
    return worst


def _rank_subset(points: list[Point3]) -> list[Point3]:
    if len(points) <= RANK_POINTS:
        return points
    step = len(points) / RANK_POINTS
    return [points[int(i * step)] for i in range(RANK_POINTS)]


def _rms_cylinder(points, origin, axis, radius) -> float:
    total = 0.0
    for point in points:
        _h, r = _radial(point, origin, axis)
        total += (r - radius) ** 2
    return math.sqrt(total / len(points))


def _rms_cone(points, origin, axis, radius, semi_angle) -> float:
    tan_a = math.tan(semi_angle)
    cos_a = math.cos(semi_angle)
    total = 0.0
    for point in points:
        h, r = _radial(point, origin, axis)
        total += ((r - (radius + h * tan_a)) * cos_a) ** 2
    return math.sqrt(total / len(points))


def _outward(origin: Point3, axis: Point3, semi_angle: float):
    sin_a = math.sin(semi_angle)
    cos_a = math.cos(semi_angle)

    def normal_at(point: Point3) -> Point3 | None:
        h, r = _radial(point, origin, axis)
        if r <= 0.0:
            return None
        radial = tuple((point[i] - origin[i] - h * axis[i]) / r for i in range(3))
        return tuple(radial[i] * cos_a - axis[i] * sin_a for i in range(3))

    return normal_at


def _exact_surface(
    points: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    cylinders: Sequence[Any],
    cones: Sequence[Any],
    tol_mm: float,
) -> tuple[FaceSurface | None, list[Point3]]:
    """The best exact pair surface within ``tol_mm``, and the ranked seed axes."""
    subset = _rank_subset(points)
    ranked: list[tuple[float, int, str, Any]] = []
    # A pair is of use when it is one of the ``SEED_TOP`` closest (an axis seed)
    # or within ``tol_mm`` (a candidate), so its scan can stop past both.
    closest: list[float] = []  # max-heap, negated, of the SEED_TOP residuals
    bound = math.inf

    def rank(residual: float, order: int, kind: str, seed: Any) -> float:
        if residual > bound:
            return bound
        ranked.append((residual, order, kind, seed))
        if len(closest) < SEED_TOP:
            heapq.heappush(closest, -residual)
        elif residual < -closest[0]:
            heapq.heapreplace(closest, -residual)
        return max(tol_mm, -closest[0]) if len(closest) == SEED_TOP else math.inf

    for order, seed in enumerate(cylinders):
        residual = cylinder_residual(
            subset, seed.origin, seed.axis, seed.radius, bound
        )
        bound = rank(residual, order, "cyl", seed)
    for order, seed in enumerate(cones, len(cylinders)):
        residual = cone_residual(
            subset, seed.origin, seed.axis, seed.radius, seed.semi_angle, bound
        )
        bound = rank(residual, order, "cone", seed)
    ranked.sort(key=lambda item: (item[0], item[1]))
    axes = [item[3].axis for item in ranked[:SEED_TOP]]
    best: tuple[float, int, str, Any] | None = None
    for residual, order, kind, seed in ranked:
        if residual > tol_mm:
            break
        limit = tol_mm if best is None else min(tol_mm, best[0])
        if kind == "cyl":
            full = cylinder_residual(
                points, seed.origin, seed.axis, seed.radius, limit
            )
        else:
            full = cone_residual(
                points, seed.origin, seed.axis, seed.radius, seed.semi_angle, limit
            )
        if full <= tol_mm and (best is None or (full, order) < (best[0], best[1])):
            best = (full, order, kind, seed)
    if best is None:
        return None, axes
    full, _order, kind, seed = best
    if kind == "cyl":
        surface = FaceSurface(
            entity="CYLINDRICAL_SURFACE",
            params={"origin": seed.origin, "axis": seed.axis, "radius": seed.radius},
            same_sense=sf._joint_axis_score(
                triangles, _outward(seed.origin, seed.axis, 0.0)
            ),
            provenance="decoded",
            rms_mm=_rms_cylinder(points, seed.origin, seed.axis, seed.radius),
            max_mm=full,
            curve_confirmed=True,
        )
    else:
        surface = FaceSurface(
            entity="CONICAL_SURFACE",
            params={
                "origin": seed.origin,
                "axis": seed.axis,
                "radius": seed.radius,
                "semi_angle": seed.semi_angle,
            },
            same_sense=sf._joint_axis_score(
                triangles, _outward(seed.origin, seed.axis, seed.semi_angle)
            ),
            provenance="decoded",
            rms_mm=_rms_cone(
                points, seed.origin, seed.axis, seed.radius, seed.semi_angle
            ),
            max_mm=full,
            curve_confirmed=True,
        )
    return surface, axes


def fit_unfitted_from_store(
    vertices: Sequence[Sequence[float]],
    groups: Sequence[Any],
    fitted: dict[Any, FaceSurface | None],
    circles: Sequence[IndexedCircle],
    *,
    tol_mm: float,
    known: dict[Any, Any] | None = None,
) -> tuple[dict[Any, FaceSurface | None], dict[str, int]]:
    """Fill unfitted groups from store-circle seeds; fitted groups are kept.

    A caller that runs one part more than once gives the same ``known`` dict
    each time, with the same ``circles`` and ``tol_mm``: what a group took, or
    that it took nothing, is then worked out once for each set of seeds.

    Returns the new ``fitted`` mapping (a copy) and counters:
    ``unfitted`` groups seen, ``exact_pair`` and ``seeded_fit`` groups
    filled.
    """
    stats = {"unfitted": 0, "exact_pair": 0, "seeded_fit": 0}
    out = dict(fitted)
    missing = [
        index
        for index, group in enumerate(groups)
        if out.get((group.face_id, group.component_id)) is None
    ]
    stats["unfitted"] = len(missing)
    if not missing or len(circles) < 2:
        return out, stats
    known = {} if known is None else known
    if "pairs" not in known:
        known["pairs"] = infer_coaxial_pairs(circles, max_seeds=MAX_PAIRS)
    cylinders, cones = known["pairs"]
    if not cylinders and not cones:
        return out, stats
    groups = list(groups)
    adjacency = sf._group_adjacency(groups)
    side = [out.get((group.face_id, group.component_id)) for group in groups]
    circle_records = tuple({"center": c.center, "radius": c.radius} for c in circles)
    for index in missing:
        group = groups[index]
        triangles, _refs = sf._group_triangles(vertices, group)
        points = sf._unique_points(triangles)
        if len(points) < 3:
            continue
        # The place of the corners too: a closed shell can have moved them.
        face = (group.triangles, tuple(triangles))
        if face not in known:
            known[face] = _exact_surface(points, triangles, cylinders, cones, tol_mm)
        surface, axes = known[face]
        if surface is not None:
            out[(group.face_id, group.component_id)] = surface
            stats["exact_pair"] += 1
            continue
        seeds = list(sf._neighbor_axes(adjacency.get(index, set()), side)) + axes
        seeded = (*face, tuple(seeds))
        if seeded not in known:
            surface = sf.fit_cylinder_group(
                vertices,
                group,
                neighbor_axes=seeds,
                circles=circle_records,
                tol_mm=tol_mm,
                expand_neighbor_crosses=False,
            )
            if surface is None:
                surface = sf.fit_cone_group(
                    vertices,
                    group,
                    neighbor_axes=seeds,
                    tol_mm=tol_mm,
                    expand_neighbor_crosses=False,
                )
            known[seeded] = surface
        surface = known[seeded]
        if surface is not None:
            out[(group.face_id, group.component_id)] = surface
            stats["seeded_fit"] += 1
    return out, stats
