"""Exact float64 quadric intersections and truncated-SVD corner refit (dyn-10).

This module is the analytic-geometry core the exact-B-Rep emitter needs
before it can leave the planar world of ``exact_solid.py``:

- :class:`SignedDistanceEval` evaluates the signed distance and the
  normalized gradient of the five analytic STEP surface entities used by
  :mod:`catpart.brep.exact_types` (plane, cylinder, cone, sphere, torus).
- :func:`solve_corner_svd` refits a mesh corner onto its incident
  analytic surfaces with a damped Gauss-Newton iteration whose normal
  equations ``J^T J`` are diagonalized by a cyclic Jacobi rotation and
  truncated at ``rank_tol``.  Rank-deficient configurations (two-face
  edges, nearly parallel planes, antiparallel normals and the G1 tangent
  ``P_cap / P_side / C_fillet`` corner) return the minimum-norm correction
  instead of raising a singular-matrix error.
- :func:`intersect_analytic_pair` returns an exact ``LINE``, ``CIRCLE``
  or ``ELLIPSE`` for the analytic pairs and a cubic clamped
  ``B_SPLINE_CURVE_WITH_KNOTS`` (chord-length parameterization) for the
  general quadric-quadric case.

All computations run in ``float64``.  Intersections are formed relative
to the centroid of the supplied samples (or to the nearest analytic
branch), so subtracting origins near ``|X| = 5000 mm`` never loses the
small quantity being solved for.

The module is intentionally dependency-free beyond the standard library
and :mod:`catpart.brep.exact_types` (the package core is stdlib-only; see
``tests/test_import_hygiene.py``).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from catpart.brep.exact_types import FaceSurface
from catpart.brep.revolution import (
    surface_signed_distance_gradient as _revolution_signed_distance_gradient,
)
from catpart.brep.spline_geometry import (
    surface_derivatives as _spline_surface_derivatives,
    surface_evaluate as _spline_surface_evaluate,
    surface_nearest as _spline_surface_nearest,
)

Point3 = tuple[float, float, float]
ParamDict = dict[str, Any]

_ANALYTIC_ENTITIES = frozenset(
    {
        "PLANE",
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
    }
)
_QUADRIC_ENTITIES = frozenset(
    {
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
    }
)
#: Entities whose signed distance/gradient this module can evaluate.  The
#: two non-quadric families are modelled by the fitter and projected by the
#: emitter; the corner solver must see the same scalar field.
_EVALUABLE_ENTITIES = _ANALYTIC_ENTITIES | {
    "SURFACE_OF_REVOLUTION",
    "B_SPLINE_SURFACE_WITH_KNOTS",
}
_CURVE_ENTITIES = frozenset(
    {"LINE", "CIRCLE", "ELLIPSE", "B_SPLINE_CURVE_WITH_KNOTS"}
)

_PARALLEL_DOT = 1.0 - 1e-6
_COLLINEAR_DOT = 1.0 - 1e-10
_COAXIAL_DISTANCE_MM = 1e-3
_UNIT_SNAP = 1e-6

__all__ = [
    "CornerRefitResult",
    "IntersectionCurve",
    "SignedDistanceEval",
    "evaluate_bspline_curve",
    "intersect_analytic_pair",
    "sample_bspline_curve",
    "signed_distance",
    "solve_corner_svd",
    "unit_gradient",
]


# ---------------------------------------------------------------------------
# Vector helpers
# ---------------------------------------------------------------------------


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Sequence[float], b: Sequence[float]) -> Point3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _sub(a: Sequence[float], b: Sequence[float]) -> Point3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: Sequence[float], b: Sequence[float]) -> Point3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(vector: Sequence[float], factor: float) -> Point3:
    return (vector[0] * factor, vector[1] * factor, vector[2] * factor)


def _norm(vector: Sequence[float]) -> float:
    return math.sqrt(_dot(vector, vector))


def _unit(vector: Sequence[float]) -> Point3 | None:
    length = _norm(vector)
    if length == 0.0 or not math.isfinite(length):
        return None
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _as_point(value: Sequence[float]) -> Point3:
    return (float(value[0]), float(value[1]), float(value[2]))


def _finite_point(point: Sequence[float]) -> bool:
    return all(math.isfinite(float(component)) for component in point)


def _any_unit(axis: Sequence[float]) -> Point3:
    """Some unit vector perpendicular to ``axis`` (deterministic)."""
    unit_axis = _unit(axis)
    if unit_axis is None:
        return (1.0, 0.0, 0.0)
    candidates = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    base = min(candidates, key=lambda candidate: (abs(_dot(candidate, unit_axis)), candidate))
    perpendicular = _unit(_cross(unit_axis, base))
    return perpendicular if perpendicular is not None else (1.0, 0.0, 0.0)


# ---------------------------------------------------------------------------
# Surface parameter access (the exact_types key vocabulary)
# ---------------------------------------------------------------------------


def _params(surface: FaceSurface) -> ParamDict:
    return surface.params


def _surface_origin(surface: FaceSurface) -> Point3:
    params = _params(surface)
    if surface.entity == "SPHERICAL_SURFACE":
        return _as_point(params["center"])
    return _as_point(params["origin"])


def _surface_axis(surface: FaceSurface) -> Point3:
    params = _params(surface)
    if surface.entity == "PLANE":
        vector = params["normal"]
    else:
        vector = params["axis"]
    unit = _unit(_as_point(vector))
    if unit is None:
        raise ValueError(f"{surface.entity}: axis/normal is not a usable direction")
    return unit


def _check_entity(surface: FaceSurface) -> None:
    if surface.entity not in _ANALYTIC_ENTITIES:
        raise ValueError(
            f"surface entity {surface.entity!r} is not an analytic quadric "
            f"({sorted(_ANALYTIC_ENTITIES)})"
        )


def _check_evaluable_entity(surface: FaceSurface) -> None:
    if surface.entity not in _EVALUABLE_ENTITIES:
        raise ValueError(
            f"surface entity {surface.entity!r} has no signed-distance "
            f"evaluator ({sorted(_EVALUABLE_ENTITIES)})"
        )


# ---------------------------------------------------------------------------
# Signed distance and normalized gradient
# ---------------------------------------------------------------------------


def _plane_signed(params: ParamDict, point: Point3) -> float:
    normal = _unit(_as_point(params["normal"]))
    if normal is None:
        raise ValueError("PLANE: normal is not a usable direction")
    return _dot(normal, _sub(point, _as_point(params["origin"])))


def _plane_gradient(params: ParamDict, point: Point3) -> Point3:
    del point
    normal = _unit(_as_point(params["normal"]))
    if normal is None:
        raise ValueError("PLANE: normal is not a usable direction")
    return normal


def _cylinder_signed(params: ParamDict, point: Point3) -> float:
    axis = _unit(_as_point(params["axis"]))
    if axis is None:
        raise ValueError("CYLINDRICAL_SURFACE: axis is not a usable direction")
    radius = float(params["radius"])
    offset = _sub(point, _as_point(params["origin"]))
    axial = _dot(offset, axis)
    radial = _sub(offset, _scale(axis, axial))
    return _norm(radial) - radius


def _cylinder_gradient(params: ParamDict, point: Point3) -> Point3:
    axis = _unit(_as_point(params["axis"]))
    if axis is None:
        raise ValueError("CYLINDRICAL_SURFACE: axis is not a usable direction")
    offset = _sub(point, _as_point(params["origin"]))
    axial = _dot(offset, axis)
    radial = _sub(offset, _scale(axis, axial))
    unit_radial = _unit(radial)
    return unit_radial if unit_radial is not None else _any_unit(axis)


def _cone_signed(params: ParamDict, point: Point3) -> float:
    axis = _unit(_as_point(params["axis"]))
    if axis is None:
        raise ValueError("CONICAL_SURFACE: axis is not a usable direction")
    radius_at_origin = float(params["radius"])
    semi_angle = float(params["semi_angle"])
    tangent = math.tan(semi_angle)
    cosine = math.cos(semi_angle)
    sine = math.sin(semi_angle)
    offset = _sub(point, _as_point(params["origin"]))
    axial = _dot(offset, axis)
    radial = _norm(_sub(offset, _scale(axis, axial)))
    signed_line = radial * cosine - axial * sine - radius_at_origin * cosine
    projection = (radial - radius_at_origin) * sine + axial * cosine
    apex_projection = -radius_at_origin / sine
    if projection >= apex_projection - 1e-12:
        return signed_line
    apex = _sub(_as_point(params["origin"]), _scale(axis, radius_at_origin / tangent))
    distance = _norm(_sub(point, apex))
    if signed_line == 0.0:
        return distance
    return math.copysign(distance, signed_line)


def _cone_gradient(params: ParamDict, point: Point3) -> Point3:
    axis = _unit(_as_point(params["axis"]))
    if axis is None:
        raise ValueError("CONICAL_SURFACE: axis is not a usable direction")
    radius_at_origin = float(params["radius"])
    semi_angle = float(params["semi_angle"])
    tangent = math.tan(semi_angle)
    cosine = math.cos(semi_angle)
    sine = math.sin(semi_angle)
    origin = _as_point(params["origin"])
    offset = _sub(point, origin)
    axial = _dot(offset, axis)
    radial_vector = _sub(offset, _scale(axis, axial))
    radial = _norm(radial_vector)
    projection = (radial - radius_at_origin) * sine + axial * cosine
    apex_projection = -radius_at_origin / sine
    if projection >= apex_projection - 1e-12 and radial > 0.0:
        radial_unit = _scale(radial_vector, 1.0 / radial)
        gradient = _sub(_scale(radial_unit, cosine), _scale(axis, sine))
        unit_gradient = _unit(gradient)
        if unit_gradient is not None:
            return unit_gradient
    apex = _sub(origin, _scale(axis, radius_at_origin / tangent))
    away = _unit(_sub(point, apex))
    if away is not None:
        return away
    return _any_unit(axis)


def _sphere_signed(params: ParamDict, point: Point3) -> float:
    return _norm(_sub(point, _as_point(params["center"]))) - float(params["radius"])


def _sphere_gradient(params: ParamDict, point: Point3) -> Point3:
    center = _as_point(params["center"])
    away = _unit(_sub(point, center))
    return away if away is not None else (0.0, 0.0, 1.0)


def _torus_signed(params: ParamDict, point: Point3) -> float:
    axis = _unit(_as_point(params["axis"]))
    if axis is None:
        raise ValueError("TOROIDAL_SURFACE: axis is not a usable direction")
    origin = _as_point(params["origin"])
    major = float(params["major_radius"])
    minor = float(params["minor_radius"])
    offset = _sub(point, origin)
    axial = _dot(offset, axis)
    radial_vector = _sub(offset, _scale(axis, axial))
    radial_unit = _unit(radial_vector)
    if radial_unit is None:
        radial_unit = _any_unit(axis)
    ring_point = _add(origin, _scale(radial_unit, major))
    return _norm(_sub(point, ring_point)) - minor


def _torus_gradient(params: ParamDict, point: Point3) -> Point3:
    axis = _unit(_as_point(params["axis"]))
    if axis is None:
        raise ValueError("TOROIDAL_SURFACE: axis is not a usable direction")
    origin = _as_point(params["origin"])
    major = float(params["major_radius"])
    offset = _sub(point, origin)
    axial = _dot(offset, axis)
    radial_vector = _sub(offset, _scale(axis, axial))
    radial_unit = _unit(radial_vector)
    if radial_unit is None:
        radial_unit = _any_unit(axis)
    ring_point = _add(origin, _scale(radial_unit, major))
    away = _unit(_sub(point, ring_point))
    if away is not None:
        return away
    return radial_unit


def _revolution_signed(params: ParamDict, point: Point3) -> float:
    return _revolution_signed_distance_gradient(params, point)[0]


def _revolution_gradient(params: ParamDict, point: Point3) -> Point3:
    return _revolution_signed_distance_gradient(params, point)[1]


def _bspline_signed(params: ParamDict, point: Point3) -> float:
    """Signed distance of a fitted/decoded B-spline patch.

    A fitted patch carries a Greville ``frame`` whose coordinates are the
    exact graph parameters; a decoded patch is projected with the shared
    deterministic nearest search.  The sign is measured along the patch
    normal, matching :mod:`catpart.brep.exact_solid`.
    """
    frame = params.get("frame") if params.get("weights") is None else None
    if isinstance(frame, Mapping):
        origin = _as_point(frame["origin"])
        u_dir = _as_point(frame["u_dir"])
        v_dir = _as_point(frame["v_dir"])
        u_span = float(frame["u_span"])
        v_span = float(frame["v_span"])
        u_min = float(frame["u_min"])
        v_min = float(frame["v_min"])
        if u_span == 0.0 or v_span == 0.0:
            raise ValueError("B_SPLINE_SURFACE_WITH_KNOTS: zero frame span")
        delta = _sub(point, origin)
        u = (_dot(delta, u_dir) - u_min) / u_span
        v = (_dot(delta, v_dir) - v_min) / v_span
        sample = _spline_surface_evaluate(params, u, v)
    else:
        u, v, sample, _distance = _spline_surface_nearest(params, point)
    derivative_u, derivative_v = _spline_surface_derivatives(params, u, v)
    gradient = _unit(_cross(derivative_u, derivative_v))
    if gradient is None:
        raise ValueError(
            "B_SPLINE_SURFACE_WITH_KNOTS: singular parameterization"
        )
    return _dot(_sub(point, sample), gradient)


def _bspline_gradient(params: ParamDict, point: Point3) -> Point3:
    frame = params.get("frame") if params.get("weights") is None else None
    if isinstance(frame, Mapping):
        origin = _as_point(frame["origin"])
        u_dir = _as_point(frame["u_dir"])
        v_dir = _as_point(frame["v_dir"])
        u_span = float(frame["u_span"])
        v_span = float(frame["v_span"])
        u_min = float(frame["u_min"])
        v_min = float(frame["v_min"])
        if u_span == 0.0 or v_span == 0.0:
            raise ValueError("B_SPLINE_SURFACE_WITH_KNOTS: zero frame span")
        delta = _sub(point, origin)
        u = (_dot(delta, u_dir) - u_min) / u_span
        v = (_dot(delta, v_dir) - v_min) / v_span
    else:
        u, v, _sample, _distance = _spline_surface_nearest(params, point)
    derivative_u, derivative_v = _spline_surface_derivatives(params, u, v)
    gradient = _unit(_cross(derivative_u, derivative_v))
    if gradient is None:
        raise ValueError(
            "B_SPLINE_SURFACE_WITH_KNOTS: singular parameterization"
        )
    return gradient


_DISTANCE_EVALUATORS = {
    "PLANE": _plane_signed,
    "CYLINDRICAL_SURFACE": _cylinder_signed,
    "CONICAL_SURFACE": _cone_signed,
    "SPHERICAL_SURFACE": _sphere_signed,
    "TOROIDAL_SURFACE": _torus_signed,
    "SURFACE_OF_REVOLUTION": _revolution_signed,
    "B_SPLINE_SURFACE_WITH_KNOTS": _bspline_signed,
}

_GRADIENT_EVALUATORS = {
    "PLANE": _plane_gradient,
    "CYLINDRICAL_SURFACE": _cylinder_gradient,
    "CONICAL_SURFACE": _cone_gradient,
    "SPHERICAL_SURFACE": _sphere_gradient,
    "TOROIDAL_SURFACE": _torus_gradient,
    "SURFACE_OF_REVOLUTION": _revolution_gradient,
    "B_SPLINE_SURFACE_WITH_KNOTS": _bspline_gradient,
}


def signed_distance(surface: FaceSurface, point: Point3) -> float:
    """Signed distance from ``point`` to ``surface`` (mm, positive outward)."""
    _check_evaluable_entity(surface)
    return _DISTANCE_EVALUATORS[surface.entity](surface.params, _as_point(point))


def unit_gradient(surface: FaceSurface, point: Point3) -> Point3:
    """Unit gradient of the signed-distance field at ``point``."""
    _check_evaluable_entity(surface)
    return _GRADIENT_EVALUATORS[surface.entity](surface.params, _as_point(point))


class SignedDistanceEval:
    """Namespace for the analytic and non-quadric signed-distance evaluators."""

    @staticmethod
    def signed_distance(surface: FaceSurface, point: Point3) -> float:
        return signed_distance(surface, point)

    @staticmethod
    def unit_gradient(surface: FaceSurface, point: Point3) -> Point3:
        return unit_gradient(surface, point)


# ---------------------------------------------------------------------------
# Symmetric 3x3 Jacobi eigensolver
# ---------------------------------------------------------------------------


def _jacobi_eigh(matrix: Sequence[Sequence[float]]) -> tuple[list[float], list[Point3]]:
    """Eigenvalues/eigenvectors of a symmetric 3x3 matrix, descending."""
    work = [[float(matrix[i][j]) for j in range(3)] for i in range(3)]
    vectors = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]
    for _ in range(64):
        off = abs(work[0][1]) + abs(work[0][2]) + abs(work[1][2])
        scale = max(abs(work[i][i]) for i in range(3)) + off
        if off == 0.0 or off <= 1e-18 * scale:
            break
        for p, q in ((0, 1), (0, 2), (1, 2)):
            if abs(work[p][q]) <= 1e-18 * scale:
                continue
            theta = (work[q][q] - work[p][p]) / (2.0 * work[p][q])
            if theta == 0.0:
                tangent = 1.0
            else:
                tangent = math.copysign(1.0, theta) / (
                    abs(theta) + math.sqrt(1.0 + theta * theta)
                )
            cosine = 1.0 / math.sqrt(1.0 + tangent * tangent)
            sine = tangent * cosine
            a_pp = work[p][p]
            a_qq = work[q][q]
            a_pq = work[p][q]
            work[p][p] = a_pp - tangent * a_pq
            work[q][q] = a_qq + tangent * a_pq
            work[p][q] = 0.0
            work[q][p] = 0.0
            for r in range(3):
                if r == p or r == q:
                    continue
                a_rp = work[r][p]
                a_rq = work[r][q]
                work[r][p] = cosine * a_rp - sine * a_rq
                work[p][r] = work[r][p]
                work[r][q] = sine * a_rp + cosine * a_rq
                work[q][r] = work[r][q]
            for r in range(3):
                v_rp = vectors[r][p]
                v_rq = vectors[r][q]
                vectors[r][p] = cosine * v_rp - sine * v_rq
                vectors[r][q] = sine * v_rp + cosine * v_rq
    order = sorted(range(3), key=lambda index: work[index][index], reverse=True)
    values = [work[index][index] for index in order]
    directions = [
        (vectors[0][index], vectors[1][index], vectors[2][index]) for index in order
    ]
    return values, directions


# ---------------------------------------------------------------------------
# Corner refit
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CornerRefitResult:
    """Outcome of :func:`solve_corner_svd` (fail-closed when refuted)."""

    point: Point3
    shift_mm: float
    rank: int
    max_surface_residual_mm: float
    converged: bool
    refusal: str | None = None

    def __post_init__(self) -> None:
        if not _finite_point(self.point) or len(self.point) != 3:
            raise ValueError("point: expected three finite components")
        if not math.isfinite(self.shift_mm) or self.shift_mm < 0.0:
            raise ValueError(f"shift_mm: expected >= 0, got {self.shift_mm!r}")
        if self.rank < 0:
            raise ValueError(f"rank: expected >= 0, got {self.rank!r}")
        if (
            not math.isfinite(self.max_surface_residual_mm)
            or self.max_surface_residual_mm < 0.0
        ):
            raise ValueError(
                "max_surface_residual_mm: expected >= 0, "
                f"got {self.max_surface_residual_mm!r}"
            )
        if not isinstance(self.converged, bool):
            raise ValueError("converged: expected bool")
        if self.refusal is not None and (
            not isinstance(self.refusal, str) or not self.refusal
        ):
            raise ValueError("refusal: expected a non-empty str or None")


def _deduplicate_rows(
    rows: Sequence[Point3],
) -> tuple[list[Point3], list[int]]:
    """Drop normals collinear/antiparallel to one already kept."""
    kept: list[Point3] = []
    kept_indices: list[int] = []
    for index, row in enumerate(rows):
        if any(abs(_dot(row, previous)) > _COLLINEAR_DOT for previous in kept):
            continue
        kept.append(row)
        kept_indices.append(index)
    return kept, kept_indices


def _normal_equations(rows: Sequence[Point3]) -> list[list[float]]:
    matrix = [[0.0] * 3 for _ in range(3)]
    for row in rows:
        for i in range(3):
            for j in range(3):
                matrix[i][j] += row[i] * row[j]
    return matrix


def _evaluate_surfaces(
    surfaces: Sequence[FaceSurface], point: Point3
) -> tuple[list[float], list[Point3]] | None:
    values: list[float] = []
    gradients: list[Point3] = []
    for surface in surfaces:
        try:
            value = signed_distance(surface, point)
            gradient = unit_gradient(surface, point)
        except (ArithmeticError, TypeError, ValueError):
            return None
        if not math.isfinite(value) or not _finite_point(gradient):
            return None
        values.append(value)
        gradients.append(gradient)
    return values, gradients


def _max_abs(values: Iterable[float]) -> float:
    return max((abs(value) for value in values), default=0.0)


def _svd_correction(
    rows: Sequence[Point3], values: Sequence[float], rank_tol: float
) -> tuple[Point3, int]:
    """Truncated minimum-norm Gauss-Newton correction and its rank."""
    if not rows:
        return (0.0, 0.0, 0.0), 0
    matrix = _normal_equations(rows)
    eigenvalues, directions = _jacobi_eigh(matrix)
    largest = max(eigenvalues[0], 0.0)
    if largest <= 0.0:
        return (0.0, 0.0, 0.0), 0
    cutoff = rank_tol * rank_tol * largest
    gradient = [0.0, 0.0, 0.0]
    for row, value in zip(rows, values):
        for i in range(3):
            gradient[i] -= row[i] * value
    correction = [0.0, 0.0, 0.0]
    rank = 0
    ridge = 1e-12 * largest
    for eigenvalue, direction in zip(eigenvalues, directions):
        if eigenvalue <= cutoff:
            continue
        rank += 1
        projection = _dot(direction, gradient)
        factor = projection / (eigenvalue + ridge)
        for i in range(3):
            correction[i] += factor * direction[i]
    return (correction[0], correction[1], correction[2]), rank


def _rank_of(rows: Sequence[Point3], rank_tol: float) -> int:
    if not rows:
        return 0
    eigenvalues, _ = _jacobi_eigh(_normal_equations(rows))
    largest = max(eigenvalues[0], 0.0)
    if largest <= 0.0:
        return 0
    cutoff = rank_tol * rank_tol * largest
    return sum(1 for eigenvalue in eigenvalues if eigenvalue > cutoff)


def solve_corner_svd(
    surfaces: Sequence[FaceSurface],
    p0: Point3,
    *,
    max_shift_mm: float = 2e-3,
    rank_tol: float = 1e-2,
    max_iters: int = 12,
    residual_tol_mm: float = 1e-6,
) -> CornerRefitResult:
    """Refit ``p0`` onto the intersection of ``surfaces`` with truncated SVD.

    The correction solves ``J^T J delta = -J^T f`` through a Jacobi
    eigendecomposition of ``J^T J``; modes with
    ``lambda_k <= rank_tol**2 * lambda_1`` are discarded, which makes
    two-face edges, nearly parallel planes, antiparallel normals and G1
    tangent corners return their minimum-norm point instead of a
    singular solve.  The result is fail-closed: ``refusal`` is set when
    the shift, the residual or non-finite arithmetic violates the
    contract.
    """
    if not surfaces:
        raise ValueError("solve_corner_svd: at least one surface is required")
    if not math.isfinite(max_shift_mm) or max_shift_mm < 0.0:
        raise ValueError(f"max_shift_mm: expected >= 0, got {max_shift_mm!r}")
    if not 0.0 < rank_tol < 1.0:
        raise ValueError(f"rank_tol: expected 0 < tol < 1, got {rank_tol!r}")
    if max_iters < 1:
        raise ValueError(f"max_iters: expected >= 1, got {max_iters!r}")
    for surface in surfaces:
        _check_evaluable_entity(surface)
    if not _finite_point(p0):
        raise ValueError("p0: expected three finite components")

    start = _as_point(p0)
    point = start
    converged = False
    refusal: str | None = None
    rank = 0

    for _ in range(max_iters):
        evaluated = _evaluate_surfaces(surfaces, point)
        if evaluated is None:
            refusal = "non-finite"
            break
        values, gradients = evaluated
        rows, indices = _deduplicate_rows(gradients)
        reduced_values = [values[index] for index in indices]
        merit = _max_abs(reduced_values)
        matrix = _normal_equations(rows) if rows else [[0.0] * 3 for _ in range(3)]
        eigenvalues, _directions = _jacobi_eigh(matrix)
        largest = max(eigenvalues[0], 0.0)
        cutoff = rank_tol * rank_tol * largest
        rank = sum(1 for eigenvalue in eigenvalues if eigenvalue > cutoff) if largest > 0 else 0
        correction, _ = _svd_correction(rows, reduced_values, rank_tol)
        step = _norm(correction)

        if merit <= residual_tol_mm and step <= 1e-13:
            converged = True
            break
        if rank == 0:
            if merit <= residual_tol_mm:
                converged = True
            else:
                refusal = "singular-jacobian"
            break

        candidate = _add(point, correction)
        if not _finite_point(candidate):
            refusal = "non-finite"
            break
        trial_step = correction
        accepted: Point3 | None = None
        for _attempt in range(10):
            trial = _add(point, trial_step)
            trial_evaluated = _evaluate_surfaces(surfaces, trial)
            if trial_evaluated is None:
                break
            trial_merit = _max_abs(trial_evaluated[0])
            if trial_merit < merit or trial_merit <= 1e-15:
                accepted = trial
                merit_next = trial_merit
                break
            trial_step = _scale(trial_step, 0.5)
        if accepted is None:
            if merit <= residual_tol_mm:
                converged = True
            break
        point = accepted
        if merit_next <= residual_tol_mm:
            converged = True
            break

    evaluated = _evaluate_surfaces(surfaces, point)
    if evaluated is None:
        refusal = "non-finite"
        max_residual = 1e308
        rank = 0
    else:
        final_values, final_gradients = evaluated
        max_residual = _max_abs(final_values)
        rows, _indices = _deduplicate_rows(final_gradients)
        rank = _rank_of(rows, rank_tol)

    shift = _norm(_sub(point, start))
    if refusal is None:
        if not math.isfinite(shift) or not math.isfinite(max_residual):
            refusal = "non-finite"
        elif shift > max_shift_mm:
            refusal = "shift-exceeded"
        elif max_residual > max(1e-3, residual_tol_mm):
            refusal = "residual-exceeded"
    if refusal is not None:
        converged = False
    return CornerRefitResult(
        point=point,
        shift_mm=shift,
        rank=rank,
        max_surface_residual_mm=max_residual,
        converged=converged,
        refusal=refusal,
    )


# ---------------------------------------------------------------------------
# Intersection records
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class IntersectionCurve:
    """One analytic or cubic-B-spline intersection curve."""

    entity: str
    params: dict[str, Any]
    max_residual_a_mm: float
    max_residual_b_mm: float
    is_tangent: bool = False

    def __post_init__(self) -> None:
        if self.entity not in _CURVE_ENTITIES:
            raise ValueError(
                f"entity {self.entity!r} not in {sorted(_CURVE_ENTITIES)}"
            )
        if not isinstance(self.params, dict):
            raise ValueError("params: expected a dict")
        for label, value in (
            ("max_residual_a_mm", self.max_residual_a_mm),
            ("max_residual_b_mm", self.max_residual_b_mm),
        ):
            if not math.isfinite(value) or value < 0.0:
                raise ValueError(f"{label}: expected >= 0, got {value!r}")
        if not isinstance(self.is_tangent, bool):
            raise ValueError("is_tangent: expected bool")


def _line(origin: Point3, direction: Point3, *, is_tangent: bool = False) -> IntersectionCurve:
    return IntersectionCurve(
        entity="LINE",
        params={"origin": origin, "direction": direction},
        max_residual_a_mm=0.0,
        max_residual_b_mm=0.0,
        is_tangent=is_tangent,
    )


def _circle(
    center: Point3, axis: Point3, radius: float, *, is_tangent: bool = False
) -> IntersectionCurve:
    return IntersectionCurve(
        entity="CIRCLE",
        params={"center": center, "axis": axis, "radius": float(radius)},
        max_residual_a_mm=0.0,
        max_residual_b_mm=0.0,
        is_tangent=is_tangent,
    )


def _ellipse(
    center: Point3,
    axis: Point3,
    major_dir: Point3,
    major_radius: float,
    minor_radius: float,
) -> IntersectionCurve:
    return IntersectionCurve(
        entity="ELLIPSE",
        params={
            "center": center,
            "axis": axis,
            "major_dir": major_dir,
            "major_radius": float(major_radius),
            "minor_radius": float(minor_radius),
        },
        max_residual_a_mm=0.0,
        max_residual_b_mm=0.0,
    )


def _curve_sample_points(
    curve: IntersectionCurve,
    count: int = 16,
    samples: Sequence[Point3] = (),
) -> list[Point3]:
    params = curve.params
    if curve.entity == "LINE":
        origin = _as_point(params["origin"])
        direction = _as_point(params["direction"])
        if samples:
            parameters = sorted(
                _dot(_sub(sample, origin), direction) for sample in samples
            )
            lower = parameters[0]
            upper = parameters[-1]
            if upper - lower <= 1e-12:
                middle = 0.5 * (lower + upper)
                return [origin, _add(origin, _scale(direction, middle))]
            return [
                _add(origin, _scale(direction, lower)),
                _add(origin, _scale(direction, 0.5 * (lower + upper))),
                _add(origin, _scale(direction, upper)),
            ]
        return [
            _add(origin, _scale(direction, -10.0)),
            origin,
            _add(origin, _scale(direction, 10.0)),
        ]
    if curve.entity == "CIRCLE":
        center = _as_point(params["center"])
        axis = _as_point(params["axis"])
        radius = float(params["radius"])
        first = _any_unit(axis)
        second = _cross(axis, first)
        points = []
        for index in range(count):
            angle = 2.0 * math.pi * index / count
            points.append(
                _add(
                    center,
                    _add(
                        _scale(first, radius * math.cos(angle)),
                        _scale(second, radius * math.sin(angle)),
                    ),
                )
            )
        return points
    if curve.entity == "ELLIPSE":
        center = _as_point(params["center"])
        axis = _as_point(params["axis"])
        major_dir = _as_point(params["major_dir"])
        major = float(params["major_radius"])
        minor = float(params["minor_radius"])
        second = _cross(axis, major_dir)
        points = []
        for index in range(count):
            angle = 2.0 * math.pi * index / count
            points.append(
                _add(
                    center,
                    _add(
                        _scale(major_dir, major * math.cos(angle)),
                        _scale(second, minor * math.sin(angle)),
                    ),
                )
            )
        return points
    return sample_bspline_curve(curve.params, samples_per_span=4)


def _analytic_residuals(
    curve: IntersectionCurve,
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    samples: Sequence[Point3] = (),
) -> tuple[float, float]:
    points = _curve_sample_points(curve, samples=samples)
    residual_a = max((abs(signed_distance(surface_a, point)) for point in points), default=0.0)
    residual_b = max((abs(signed_distance(surface_b, point)) for point in points), default=0.0)
    return residual_a, residual_b


def _curve_distance_to_samples(
    curve: IntersectionCurve, samples: Sequence[Point3]
) -> float:
    """Mean distance from the samples to the candidate curve.

    The mean (never the sample centroid) is what selects between the two
    concentric circles of a torus cut or the two symmetric branches of a
    cone: a centroid sits on the common axis, where the smaller circle
    is closer regardless of which branch the mesh chain actually uses.
    """
    if not samples:
        return float("inf")
    if curve.entity == "LINE":
        origin = _as_point(curve.params["origin"])
        direction = _as_point(curve.params["direction"])
        return sum(
            _norm(_cross(_sub(sample, origin), direction)) for sample in samples
        ) / len(samples)
    if curve.entity == "CIRCLE":
        center = _as_point(curve.params["center"])
        axis = _as_point(curve.params["axis"])
        radius = float(curve.params["radius"])
        total = 0.0
        for sample in samples:
            delta = _sub(sample, center)
            axial = _dot(delta, axis)
            radial = _norm(_sub(delta, _scale(axis, axial)))
            total += math.hypot(radial - radius, axial)
        return total / len(samples)
    curve_points = _curve_sample_points(curve, count=64)
    total = 0.0
    for sample in samples:
        total += min(
            (_norm(_sub(sample, point)) for point in curve_points),
            default=float("inf"),
        )
    return total / len(samples)


def _choose_nearest(
    candidates: Sequence[IntersectionCurve], samples: Sequence[Point3]
) -> IntersectionCurve | None:
    if not candidates:
        return None
    if not samples:
        return candidates[0]
    return min(
        candidates,
        key=lambda candidate: _curve_distance_to_samples(candidate, samples),
    )


def _orient_direction(direction: Point3, samples: Sequence[Point3]) -> Point3:
    if len(samples) >= 2:
        spread = _sub(samples[-1], samples[0])
        if _dot(direction, spread) < 0.0:
            return _scale(direction, -1.0)
    return direction


# ---------------------------------------------------------------------------
# Plane / quadric analytic branches
# ---------------------------------------------------------------------------


def _plane_plane(
    surface_a: FaceSurface, surface_b: FaceSurface, samples: Sequence[Point3]
) -> IntersectionCurve | None:
    normal_a = _surface_axis(surface_a)
    normal_b = _surface_axis(surface_b)
    origin_a = _surface_origin(surface_a)
    origin_b = _surface_origin(surface_b)
    direction = _cross(normal_a, normal_b)
    length = _norm(direction)
    if length <= 1e-12:
        return None
    direction = _scale(direction, 1.0 / length)
    if samples:
        anchor = (
            sum(point[0] for point in samples) / len(samples),
            sum(point[1] for point in samples) / len(samples),
            sum(point[2] for point in samples) / len(samples),
        )
    else:
        anchor = _scale(_add(origin_a, origin_b), 0.5)
    rhs_a = _dot(normal_a, _sub(origin_a, anchor))
    rhs_b = _dot(normal_b, _sub(origin_b, anchor))
    cosine = _dot(normal_a, normal_b)
    determinant = 1.0 - cosine * cosine
    if abs(determinant) <= 1e-18:
        return None
    coefficient_a = (rhs_a - cosine * rhs_b) / determinant
    coefficient_b = (rhs_b - cosine * rhs_a) / determinant
    offset = _add(_scale(normal_a, coefficient_a), _scale(normal_b, coefficient_b))
    origin = _add(anchor, offset)
    direction = _orient_direction(direction, samples)
    return _line(origin, direction)


def _plane_cylinder(
    plane: FaceSurface, cylinder: FaceSurface, samples: Sequence[Point3]
) -> IntersectionCurve | None:
    normal = _surface_axis(plane)
    plane_origin = _surface_origin(plane)
    axis = _surface_axis(cylinder)
    cylinder_origin = _surface_origin(cylinder)
    radius = float(cylinder.params["radius"])
    cosine = _dot(normal, axis)

    if abs(cosine) > _PARALLEL_DOT:
        height = _dot(normal, _sub(plane_origin, cylinder_origin)) / cosine
        center = _add(cylinder_origin, _scale(axis, height))
        return _circle(center, normal, radius)

    if abs(cosine) > 1e-3:
        height = _dot(normal, _sub(plane_origin, cylinder_origin)) / cosine
        center = _add(cylinder_origin, _scale(axis, height))
        major_dir = _unit(_sub(axis, _scale(normal, cosine)))
        if major_dir is None:
            return None
        major = radius / abs(cosine)
        return _ellipse(center, normal, major_dir, major, radius)

    # Plane nearly parallel to the axis.
    delta = _dot(normal, _sub(cylinder_origin, plane_origin))
    in_plane = _unit(_cross(normal, axis))
    if in_plane is None:
        return None
    if abs(abs(delta) - radius) <= 5e-3:
        tangent_offset = math.sqrt(max(0.0, radius * radius - delta * delta))
        tangent_point = _add(
            _sub(cylinder_origin, _scale(normal, delta)),
            _scale(in_plane, tangent_offset),
        )
        projection_gap = _dot(normal, _sub(tangent_point, plane_origin))
        projection = _sub(tangent_point, _scale(normal, projection_gap))
        origin = _scale(_add(tangent_point, projection), 0.5)
        return _line(origin, axis, is_tangent=True)
    if abs(delta) >= radius:
        return None
    offset = math.sqrt(max(0.0, radius * radius - delta * delta))
    base = _sub(cylinder_origin, _scale(normal, delta))
    direction = _orient_direction(axis, samples)
    first = _line(_add(base, _scale(in_plane, offset)), direction)
    second = _line(_sub(base, _scale(in_plane, offset)), direction)
    return _choose_nearest([first, second], samples)


def _plane_cone(
    plane: FaceSurface, cone: FaceSurface, samples: Sequence[Point3]
) -> IntersectionCurve | None:
    normal = _surface_axis(plane)
    plane_origin = _surface_origin(plane)
    axis = _surface_axis(cone)
    cone_origin = _surface_origin(cone)
    radius_at_origin = float(cone.params["radius"])
    semi_angle = float(cone.params["semi_angle"])
    cosine = math.cos(semi_angle)
    sine = math.sin(semi_angle)
    tangent = math.tan(semi_angle)
    apex = _sub(cone_origin, _scale(axis, radius_at_origin / tangent))
    plane_normal_dot = _dot(normal, axis)
    in_plane_normal = math.sqrt(max(0.0, 1.0 - plane_normal_dot * plane_normal_dot))
    offset = _dot(normal, _sub(plane_origin, apex))

    if abs(offset) <= 1e-9:
        if in_plane_normal <= 1e-12:
            return None
        radial_normal = _sub(normal, _scale(axis, plane_normal_dot))
        radial_dir = _unit(radial_normal)
        if radial_dir is None:
            return None
        second_dir = _cross(axis, normal)
        second_dir = _unit(second_dir)
        if second_dir is None:
            return None
        value = -plane_normal_dot * cosine / (sine * in_plane_normal)
        if abs(value) > 1.0 + 1e-12:
            return None
        value = max(-1.0, min(1.0, value))
        root = math.sqrt(max(0.0, 1.0 - value * value))
        directions = []
        for sign in (1.0, -1.0):
            radial = _add(_scale(radial_dir, value), _scale(second_dir, sign * root))
            generatrix = _add(_scale(axis, cosine), _scale(radial, sine))
            unit = _unit(generatrix)
            if unit is not None:
                directions.append(unit)
        candidates = [
            _line(apex, _orient_direction(direction, samples), is_tangent=root <= 1e-6)
            for direction in directions
        ]
        return _choose_nearest(candidates, samples)

    if abs(plane_normal_dot) > _PARALLEL_DOT:
        height = offset / plane_normal_dot
        if height < -1e-9:
            return None
        radius = max(0.0, height * tangent)
        center = _add(apex, _scale(axis, height))
        return _circle(center, normal, radius)

    discriminant = plane_normal_dot * plane_normal_dot - sine * sine
    if (
        abs(plane_normal_dot) > sine + 1e-4
        and discriminant > 1e-12
        and offset * plane_normal_dot > 0.0
    ):
        if in_plane_normal <= 1e-12:
            return None
        in_plane_axis = _unit(_sub(axis, _scale(normal, plane_normal_dot)))
        if in_plane_axis is None:
            return None
        center_offset = offset * plane_normal_dot * in_plane_normal / discriminant
        center = _add(
            _add(apex, _scale(normal, offset)), _scale(in_plane_axis, center_offset)
        )
        major = abs(offset) * sine * cosine / discriminant
        minor = abs(offset) * sine / math.sqrt(discriminant)
        major_dir = in_plane_axis
        if major < minor:
            major, minor = minor, major
            alternate = _unit(_cross(normal, in_plane_axis))
            if alternate is not None:
                major_dir = alternate
        return _ellipse(center, normal, major_dir, major, minor)
    return None


def _plane_sphere(
    plane: FaceSurface, sphere: FaceSurface, samples: Sequence[Point3]
) -> IntersectionCurve | None:
    del samples
    normal = _surface_axis(plane)
    plane_origin = _surface_origin(plane)
    center = _surface_origin(sphere)
    radius = float(sphere.params["radius"])
    distance = _dot(normal, _sub(center, plane_origin))
    if abs(distance) > radius + 1e-9:
        return None
    circle_radius = math.sqrt(max(0.0, radius * radius - distance * distance))
    circle_center = _sub(center, _scale(normal, distance))
    return _circle(circle_center, normal, circle_radius)


def _plane_torus(
    plane: FaceSurface, torus: FaceSurface, samples: Sequence[Point3]
) -> IntersectionCurve | None:
    normal = _surface_axis(plane)
    plane_origin = _surface_origin(plane)
    axis = _surface_axis(torus)
    origin = _surface_origin(torus)
    major = float(torus.params["major_radius"])
    minor = float(torus.params["minor_radius"])
    cosine = _dot(normal, axis)

    if abs(cosine) > _PARALLEL_DOT:
        height = _dot(normal, _sub(plane_origin, origin)) / cosine
        if abs(height) > minor + 1e-9:
            return None
        tube = math.sqrt(max(0.0, minor * minor - height * height))
        center = _add(origin, _scale(axis, height))
        radii = [major + tube, major - tube]
        candidates = [
            _circle(center, normal, radius)
            for radius in radii
            if radius > 1e-9
        ]
        return _choose_nearest(candidates, samples)

    distance = _dot(normal, _sub(origin, plane_origin))
    if abs(distance) <= 1e-6:
        in_plane = _unit(_cross(normal, axis))
        if in_plane is None:
            return None
        centers = [
            _add(origin, _scale(in_plane, major)),
            _sub(origin, _scale(in_plane, major)),
        ]
        candidates = [_circle(center, normal, minor) for center in centers]
        return _choose_nearest(candidates, samples)
    return None


def _sphere_sphere(
    surface_a: FaceSurface, surface_b: FaceSurface, samples: Sequence[Point3]
) -> IntersectionCurve | None:
    """The exact circle of two spheres, or ``None``.

    Two distinct non-concentric spheres meet in one circle in the plane
    perpendicular to the centre line.  Coincident/concentric spheres have
    no unique curve (their intersection is a full surface), and a pair
    whose intersection circle degenerates to a tangent point is not an
    edge curve; both return ``None`` so the caller stays fail-closed.
    """
    del samples  # a sphere/sphere circle is unique, no branch to choose
    center_a = _surface_origin(surface_a)
    center_b = _surface_origin(surface_b)
    radius_a = float(surface_a.params["radius"])
    radius_b = float(surface_b.params["radius"])
    if (
        not math.isfinite(radius_a)
        or not math.isfinite(radius_b)
        or radius_a <= 0.0
        or radius_b <= 0.0
    ):
        return None
    offset = _sub(center_b, center_a)
    distance = _norm(offset)
    allowance = max(
        float(surface_a.max_mm or 0.0),
        float(surface_b.max_mm or 0.0),
        _COAXIAL_DISTANCE_MM,
    )
    if distance <= _COAXIAL_DISTANCE_MM:
        # Coincident (or concentric but disjoint): no unique intersection
        # curve.  Do not invent a great circle from a noisy centre line.
        return None
    if distance > radius_a + radius_b + allowance:
        return None
    if distance < abs(radius_a - radius_b) - allowance:
        return None
    axis = _scale(offset, 1.0 / distance)
    along = (
        distance * distance + radius_a * radius_a - radius_b * radius_b
    ) / (2.0 * distance)
    squared = radius_a * radius_a - along * along
    if squared <= 1e-18:
        # Tangency: the intersection is a single point, not an edge.
        return None
    center = _add(center_a, _scale(axis, along))
    return _circle(center, axis, math.sqrt(squared))


# ---------------------------------------------------------------------------
# Coaxial quadric branches
# ---------------------------------------------------------------------------


def _meridian_parameters(
    surface: FaceSurface, origin: Point3, axis: Point3
) -> ParamDict:
    """Translate one quadric into the common ``(h, rho)`` meridian frame."""
    if surface.entity == "CYLINDRICAL_SURFACE":
        return {"kind": "cylinder", "radius": float(surface.params["radius"])}
    if surface.entity == "SPHERICAL_SURFACE":
        center = _surface_origin(surface)
        return {
            "kind": "sphere",
            "center_h": _dot(_sub(center, origin), axis),
            "radius": float(surface.params["radius"]),
        }
    if surface.entity == "CONICAL_SURFACE":
        surface_axis = _surface_axis(surface)
        sign = 1.0 if _dot(surface_axis, axis) >= 0.0 else -1.0
        shift = _dot(_sub(origin, _surface_origin(surface)), axis)
        tangent = math.tan(float(surface.params["semi_angle"]))
        slope = sign * tangent
        intercept = float(surface.params["radius"]) + sign * shift * tangent
        return {"kind": "cone", "slope": slope, "intercept": intercept}
    if surface.entity == "TOROIDAL_SURFACE":
        shift = _dot(_sub(origin, _surface_origin(surface)), axis)
        return {
            "kind": "torus",
            "major": float(surface.params["major_radius"]),
            "minor": float(surface.params["minor_radius"]),
            "origin_h": shift,
        }
    raise ValueError(f"{surface.entity}: not a coaxial quadric")


def _solve_quadratic(a: float, b: float, c: float) -> list[float]:
    if abs(a) <= 1e-18:
        if abs(b) <= 1e-18:
            return []
        return [-c / b]
    discriminant = b * b - 4.0 * a * c
    if discriminant < -1e-12 * max(1.0, b * b, abs(4.0 * a * c)):
        return []
    discriminant = max(0.0, discriminant)
    root = math.sqrt(discriminant)
    return [(-b - root) / (2.0 * a), (-b + root) / (2.0 * a)]


def _meridian_candidates(
    first: ParamDict, second: ParamDict
) -> list[tuple[float, float]]:
    """``(h, rho)`` intersection points of two meridian curves."""
    kinds = {first["kind"], second["kind"]}
    if kinds == {"cylinder"}:
        return []
    if "cylinder" in kinds and "cone" in kinds:
        cylinder, cone = (first, second) if first["kind"] == "cylinder" else (second, first)
        slope = cone["slope"]
        if abs(slope) <= 1e-18:
            return []
        radius = cylinder["radius"]
        height = (radius - cone["intercept"]) / slope
        return [(height, radius)]
    if "cylinder" in kinds and "sphere" in kinds:
        cylinder, sphere = (first, second) if first["kind"] == "cylinder" else (second, first)
        radius = cylinder["radius"]
        remainder = sphere["radius"] ** 2 - radius * radius
        if remainder < -1e-9:
            return []
        root = math.sqrt(max(0.0, remainder))
        return [(sphere["center_h"] - root, radius), (sphere["center_h"] + root, radius)]
    if "cylinder" in kinds and "torus" in kinds:
        cylinder, torus = (first, second) if first["kind"] == "cylinder" else (second, first)
        radius = cylinder["radius"]
        remainder = torus["minor"] ** 2 - (radius - torus["major"]) ** 2
        if remainder < -1e-9:
            return []
        root = math.sqrt(max(0.0, remainder))
        base = -torus["origin_h"]
        return [(base - root, radius), (base + root, radius)]
    if "cone" in kinds and "sphere" in kinds:
        cone, sphere = (first, second) if first["kind"] == "cone" else (second, first)
        slope = cone["slope"]
        intercept = cone["intercept"]
        a = 1.0 + slope * slope
        b = -2.0 * sphere["center_h"] + 2.0 * slope * intercept
        c = sphere["center_h"] ** 2 + intercept * intercept - sphere["radius"] ** 2
        return [
            (height, intercept + slope * height)
            for height in _solve_quadratic(a, b, c)
            if intercept + slope * height >= -1e-9
        ]
    if "cone" in kinds and "torus" in kinds:
        cone, torus = (first, second) if first["kind"] == "cone" else (second, first)
        slope = cone["slope"]
        intercept = cone["intercept"]
        a = slope * slope + 1.0
        b = 2.0 * slope * (intercept - torus["major"]) + 2.0 * torus["origin_h"]
        c = (intercept - torus["major"]) ** 2 + torus["origin_h"] ** 2 - torus["minor"] ** 2
        return [
            (height, intercept + slope * height)
            for height in _solve_quadratic(a, b, c)
            if intercept + slope * height >= -1e-9
        ]
    if "sphere" in kinds and "torus" in kinds:
        sphere, torus = (first, second) if first["kind"] == "sphere" else (second, first)
        major = torus["major"]
        if major <= 1e-18:
            return []
        constant = (
            major * major
            + torus["origin_h"] ** 2
            - torus["minor"] ** 2
            - sphere["center_h"] ** 2
            + sphere["radius"] ** 2
        )
        linear = 2.0 * (torus["origin_h"] + sphere["center_h"])
        # rho = (constant + linear * h) / (2 * major)
        # (h - hc)^2 + rho^2 = Rs^2
        denominator = 2.0 * major
        # rhs(h) = (constant + linear*h) / denominator
        a = 1.0 + (linear / denominator) ** 2
        b = (
            -2.0 * sphere["center_h"]
            + 2.0 * (constant / denominator) * (linear / denominator)
        )
        c = sphere["center_h"] ** 2 + (constant / denominator) ** 2 - sphere["radius"] ** 2
        candidates = []
        for height in _solve_quadratic(a, b, c):
            radius = (constant + linear * height) / denominator
            if radius >= -1e-9:
                candidates.append((height, max(0.0, radius)))
        return candidates
    return []


def _coaxial_frame(
    surface_a: FaceSurface, surface_b: FaceSurface
) -> tuple[Point3, Point3] | None:
    if surface_a.entity == "SPHERICAL_SURFACE" and surface_b.entity == "SPHERICAL_SURFACE":
        return None
    if surface_a.entity == "SPHERICAL_SURFACE":
        axis = _surface_axis(surface_b)
        origin = _surface_origin(surface_b)
        center = _surface_origin(surface_a)
        perpendicular = _sub(center, origin)
        perpendicular = _sub(perpendicular, _scale(axis, _dot(perpendicular, axis)))
        if _norm(perpendicular) > _COAXIAL_DISTANCE_MM:
            return None
        return origin, axis
    if surface_b.entity == "SPHERICAL_SURFACE":
        axis = _surface_axis(surface_a)
        origin = _surface_origin(surface_a)
        center = _surface_origin(surface_b)
        perpendicular = _sub(center, origin)
        perpendicular = _sub(perpendicular, _scale(axis, _dot(perpendicular, axis)))
        if _norm(perpendicular) > _COAXIAL_DISTANCE_MM:
            return None
        return origin, axis
    axis_a = _surface_axis(surface_a)
    axis_b = _surface_axis(surface_b)
    if abs(_dot(axis_a, axis_b)) <= _PARALLEL_DOT:
        return None
    origin_a = _surface_origin(surface_a)
    origin_b = _surface_origin(surface_b)
    perpendicular = _sub(origin_b, origin_a)
    perpendicular = _sub(perpendicular, _scale(axis_a, _dot(perpendicular, axis_a)))
    if _norm(perpendicular) > _COAXIAL_DISTANCE_MM:
        return None
    return origin_a, axis_a


def _coaxial_quadrics(
    surface_a: FaceSurface, surface_b: FaceSurface, samples: Sequence[Point3]
) -> IntersectionCurve | None:
    frame = _coaxial_frame(surface_a, surface_b)
    if frame is None:
        return None
    origin, axis = frame
    first = _meridian_parameters(surface_a, origin, axis)
    second = _meridian_parameters(surface_b, origin, axis)
    candidates: list[IntersectionCurve] = []
    for height, radius in _meridian_candidates(first, second):
        if not math.isfinite(height) or not math.isfinite(radius):
            continue
        if radius <= 1e-9:
            continue
        center = _add(origin, _scale(axis, height))
        candidates.append(_circle(center, axis, radius))
    return _choose_nearest(candidates, samples)


# ---------------------------------------------------------------------------
# Cubic clamped B-spline fallback
# ---------------------------------------------------------------------------


def _project_to_intersection(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    start: Point3,
    *,
    iterations: int = 12,
) -> tuple[Point3, float] | None:
    point = _as_point(start)
    for _ in range(iterations):
        value_a = signed_distance(surface_a, point)
        value_b = signed_distance(surface_b, point)
        gradient_a = unit_gradient(surface_a, point)
        gradient_b = unit_gradient(surface_b, point)
        if not all(
            math.isfinite(value)
            for value in (value_a, value_b)
        ):
            return None
        if not _finite_point(gradient_a) or not _finite_point(gradient_b):
            return None
        aa = _dot(gradient_a, gradient_a)
        ab = _dot(gradient_a, gradient_b)
        bb = _dot(gradient_b, gradient_b)
        determinant = aa * bb - ab * ab
        if determinant <= 1e-16 * max(aa * bb, 1e-30):
            return None
        weight_a = (bb * value_a - ab * value_b) / determinant
        weight_b = (aa * value_b - ab * value_a) / determinant
        correction = _add(
            _scale(gradient_a, -weight_a), _scale(gradient_b, -weight_b)
        )
        point = _add(point, correction)
        if not _finite_point(point):
            return None
        if _norm(correction) <= 1e-13 * (1.0 + _norm(point)):
            break
    residual = max(
        abs(signed_distance(surface_a, point)),
        abs(signed_distance(surface_b, point)),
    )
    if not math.isfinite(residual):
        return None
    return point, residual


def _deduplicate_points(points: Sequence[Point3]) -> list[Point3]:
    cleaned: list[Point3] = []
    for point in points:
        if not _finite_point(point):
            continue
        if cleaned and _norm(_sub(point, cleaned[-1])) <= 1e-12:
            continue
        cleaned.append(point)
    return cleaned


def _refine_points(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    points: Sequence[Point3],
    tolerance: float,
    *,
    max_points: int = 20000,
) -> list[Point3] | None:
    refined: list[Point3] = [points[0]]
    stack: list[tuple[Point3, Point3, int]] = [
        (points[index], points[index + 1], 0) for index in range(len(points) - 1)
    ]
    stack.reverse()
    while stack:
        first, second, depth = stack.pop()
        midpoint = _scale(_add(first, second), 0.5)
        deviation = max(
            abs(signed_distance(surface_a, midpoint)),
            abs(signed_distance(surface_b, midpoint)),
        )
        if deviation <= tolerance:
            refined.append(second)
            continue
        if depth >= 20 or len(refined) >= max_points:
            return None
        projected = _project_to_intersection(surface_a, surface_b, midpoint)
        if projected is None:
            return None
        middle, _residual = projected
        stack.append((middle, second, depth + 1))
        stack.append((first, middle, depth + 1))
    return refined


def _quadratic_derivative(
    left: float,
    middle: float,
    right: float,
    point_left: Point3,
    point_middle: Point3,
    point_right: Point3,
    position: int,
) -> Point3 | None:
    """Derivative of the quadratic through three non-uniform samples."""
    if position == 0:
        denominator_left = (left - middle) * (left - right)
        denominator_middle = (middle - left) * (middle - right)
        denominator_right = (right - left) * (right - middle)
        weights = (
            (2.0 * left - middle - right) / denominator_left,
            (left - right) / denominator_middle,
            (left - middle) / denominator_right,
        )
    elif position == 1:
        denominator_left = (left - middle) * (left - right)
        denominator_middle = (middle - left) * (middle - right)
        denominator_right = (right - left) * (right - middle)
        weights = (
            (middle - right) / denominator_left,
            (2.0 * middle - left - right) / denominator_middle,
            (middle - left) / denominator_right,
        )
    else:
        denominator_left = (left - middle) * (left - right)
        denominator_middle = (middle - left) * (middle - right)
        denominator_right = (right - left) * (right - middle)
        weights = (
            (right - middle) / denominator_left,
            (right - left) / denominator_middle,
            (2.0 * right - left - middle) / denominator_right,
        )
    if any(denominator == 0.0 for denominator in (denominator_left, denominator_middle, denominator_right)):
        return None
    return (
        weights[0] * point_left[0] + weights[1] * point_middle[0] + weights[2] * point_right[0],
        weights[0] * point_left[1] + weights[1] * point_middle[1] + weights[2] * point_right[1],
        weights[0] * point_left[2] + weights[1] * point_middle[2] + weights[2] * point_right[2],
    )


def _bspline_params(points: Sequence[Point3]) -> ParamDict | None:
    if len(points) < 2:
        return None
    lengths = [
        _norm(_sub(points[index + 1], points[index]))
        for index in range(len(points) - 1)
    ]
    total = sum(lengths)
    if total <= 1e-12:
        return None
    parameters = [0.0]
    for length in lengths:
        parameters.append(parameters[-1] + length / total)
    if any(
        parameters[index + 1] <= parameters[index]
        for index in range(len(parameters) - 1)
    ):
        return None
    derivatives: list[Point3] = []
    for index in range(len(points)):
        if index == 0:
            if len(points) < 3:
                vector = _sub(points[1], points[0])
                denominator = parameters[1] - parameters[0]
                derivative = _scale(vector, 1.0 / denominator) if denominator else None
            else:
                derivative = _quadratic_derivative(
                    parameters[0], parameters[1], parameters[2],
                    points[0], points[1], points[2], 0,
                )
        elif index == len(points) - 1:
            if len(points) < 3:
                vector = _sub(points[-1], points[-2])
                denominator = parameters[-1] - parameters[-2]
                derivative = _scale(vector, 1.0 / denominator) if denominator else None
            else:
                derivative = _quadratic_derivative(
                    parameters[-3], parameters[-2], parameters[-1],
                    points[-3], points[-2], points[-1], 2,
                )
        else:
            derivative = _quadratic_derivative(
                parameters[index - 1],
                parameters[index],
                parameters[index + 1],
                points[index - 1],
                points[index],
                points[index + 1],
                1,
            )
        if derivative is None or not _finite_point(derivative):
            return None
        derivatives.append(derivative)
    control_points: list[Point3] = [points[0]]
    for index, length in enumerate(lengths):
        span = length / total
        control_points.append(
            _add(points[index], _scale(derivatives[index], span / 3.0))
        )
        control_points.append(
            _sub(points[index + 1], _scale(derivatives[index + 1], span / 3.0))
        )
        control_points.append(points[index + 1])
    multiplicities = [4] + [3] * (len(points) - 2) + [4]
    return {
        "degree": 3,
        "control_points": control_points,
        "knots": parameters,
        "multiplicities": multiplicities,
    }


def _expand_knots(knots: Sequence[float], multiplicities: Sequence[int]) -> list[float]:
    expanded: list[float] = []
    for knot, multiplicity in zip(knots, multiplicities):
        expanded.extend([float(knot)] * int(multiplicity))
    return expanded


def _find_span(knots: Sequence[float], degree: int, parameter: float) -> int:
    count = len(knots)
    if parameter >= knots[count - degree - 1]:
        return count - degree - 2
    low = degree
    high = count - degree - 1
    middle = (low + high) // 2
    while parameter < knots[middle] or parameter >= knots[middle + 1]:
        if parameter < knots[middle]:
            high = middle
        else:
            low = middle
        middle = (low + high) // 2
    return middle


def _de_boor(
    control_points: Sequence[Point3],
    knots: Sequence[float],
    degree: int,
    parameter: float,
) -> Point3:
    count = len(control_points) - 1
    if parameter <= knots[degree]:
        return control_points[0]
    if parameter >= knots[count + 1]:
        return control_points[count]
    span = _find_span(knots, degree, parameter)
    scratch = [control_points[span - degree + index] for index in range(degree + 1)]
    for level in range(1, degree + 1):
        for index in range(degree, level - 1, -1):
            denominator = (
                knots[span + 1 + index - level] - knots[span - degree + index]
            )
            if denominator == 0.0:
                alpha = 0.0
            else:
                alpha = (parameter - knots[span - degree + index]) / denominator
            scratch[index] = (
                (1.0 - alpha) * scratch[index - 1][0] + alpha * scratch[index][0],
                (1.0 - alpha) * scratch[index - 1][1] + alpha * scratch[index][1],
                (1.0 - alpha) * scratch[index - 1][2] + alpha * scratch[index][2],
            )
    return scratch[degree]


def evaluate_bspline_curve(params: ParamDict, parameter: float) -> Point3:
    """Evaluate a ``B_SPLINE_CURVE_WITH_KNOTS`` parameter dict at ``parameter``."""
    degree = int(params["degree"])
    control_points = [
        _as_point(point) for point in params["control_points"]
    ]
    knots = _expand_knots(params["knots"], params["multiplicities"])
    return _de_boor(control_points, knots, degree, float(parameter))


def sample_bspline_curve(
    params: ParamDict, *, samples_per_span: int = 8
) -> list[Point3]:
    """Dense samples of a ``B_SPLINE_CURVE_WITH_KNOTS`` parameter dict."""
    knots = _expand_knots(params["knots"], params["multiplicities"])
    degree = int(params["degree"])
    count = len(params["control_points"]) - 1
    lower = knots[degree]
    upper = knots[count + 1]
    distinct = sorted(set(params["knots"]))
    points: list[Point3] = [evaluate_bspline_curve(params, lower)]
    for left, right in zip(distinct, distinct[1:]):
        if right <= left:
            continue
        for step in range(1, samples_per_span + 1):
            parameter = left + (right - left) * step / samples_per_span
            points.append(evaluate_bspline_curve(params, parameter))
    if lower != distinct[0]:
        points.insert(0, evaluate_bspline_curve(params, lower))
    if upper != distinct[-1]:
        points.append(evaluate_bspline_curve(params, upper))
    return points


def _bspline_residuals(
    params: ParamDict,
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    *,
    threshold: float,
    samples_per_span: int = 16,
) -> tuple[float, float, list[int]]:
    knots = sorted(set(params["knots"]))
    residual_a = 0.0
    residual_b = 0.0
    bad_spans: list[int] = []
    for index, (left, right) in enumerate(zip(knots, knots[1:])):
        span_a = 0.0
        span_b = 0.0
        for step in range(samples_per_span + 1):
            parameter = left + (right - left) * step / samples_per_span
            point = evaluate_bspline_curve(params, parameter)
            span_a = max(span_a, abs(signed_distance(surface_a, point)))
            span_b = max(span_b, abs(signed_distance(surface_b, point)))
        residual_a = max(residual_a, span_a)
        residual_b = max(residual_b, span_b)
        if max(span_a, span_b) > threshold:
            bad_spans.append(index)
    return residual_a, residual_b, bad_spans


def _bspline_intersection(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    samples: Sequence[Point3],
    tolerance: float,
) -> IntersectionCurve | None:
    if len(samples) < 2:
        return None
    projected: list[Point3] = []
    for sample in samples:
        projected_point = _project_to_intersection(surface_a, surface_b, sample)
        if projected_point is None:
            return None
        projected.append(projected_point[0])
    cleaned = _deduplicate_points(projected)
    if len(cleaned) < 2:
        return None
    refined = _refine_points(surface_a, surface_b, cleaned, 0.5 * tolerance)
    if refined is None or len(refined) < 2:
        return None
    points = refined
    for _attempt in range(4):
        params = _bspline_params(points)
        if params is None:
            return None
        residual_a, residual_b, bad_spans = _bspline_residuals(
            params, surface_a, surface_b, threshold=tolerance
        )
        if max(residual_a, residual_b) <= tolerance:
            return IntersectionCurve(
                entity="B_SPLINE_CURVE_WITH_KNOTS",
                params=params,
                max_residual_a_mm=residual_a,
                max_residual_b_mm=residual_b,
            )
        if not bad_spans:
            return None
        extra: list[Point3] = []
        for index in bad_spans:
            if index + 1 >= len(points):
                continue
            midpoint = _scale(_add(points[index], points[index + 1]), 0.5)
            projected_midpoint = _project_to_intersection(
                surface_a, surface_b, midpoint
            )
            if projected_midpoint is None:
                return None
            extra.append(projected_midpoint[0])
        if not extra:
            return None
        merged: list[Point3] = []
        extra_index = 0
        bad = set(bad_spans)
        for index, point in enumerate(points):
            merged.append(point)
            if index in bad and extra_index < len(extra):
                merged.append(extra[extra_index])
                extra_index += 1
        points = _deduplicate_points(merged)
        if len(points) > 20000:
            return None
    return None


# ---------------------------------------------------------------------------
# Public pair entry point
# ---------------------------------------------------------------------------


def _analytic_candidate(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    samples: Sequence[Point3],
) -> IntersectionCurve | None:
    entity_a = surface_a.entity
    entity_b = surface_b.entity
    if entity_a == "PLANE" and entity_b == "PLANE":
        return _plane_plane(surface_a, surface_b, samples)
    if entity_a == "PLANE" and entity_b == "CYLINDRICAL_SURFACE":
        return _plane_cylinder(surface_a, surface_b, samples)
    if entity_a == "CYLINDRICAL_SURFACE" and entity_b == "PLANE":
        return _plane_cylinder(surface_b, surface_a, samples)
    if entity_a == "PLANE" and entity_b == "CONICAL_SURFACE":
        return _plane_cone(surface_a, surface_b, samples)
    if entity_a == "CONICAL_SURFACE" and entity_b == "PLANE":
        return _plane_cone(surface_b, surface_a, samples)
    if entity_a == "PLANE" and entity_b == "SPHERICAL_SURFACE":
        return _plane_sphere(surface_a, surface_b, samples)
    if entity_a == "SPHERICAL_SURFACE" and entity_b == "PLANE":
        return _plane_sphere(surface_b, surface_a, samples)
    if entity_a == "PLANE" and entity_b == "TOROIDAL_SURFACE":
        return _plane_torus(surface_a, surface_b, samples)
    if entity_a == "TOROIDAL_SURFACE" and entity_b == "PLANE":
        return _plane_torus(surface_b, surface_a, samples)
    if entity_a == "SPHERICAL_SURFACE" and entity_b == "SPHERICAL_SURFACE":
        return _sphere_sphere(surface_a, surface_b, samples)
    if entity_a in _QUADRIC_ENTITIES and entity_b in _QUADRIC_ENTITIES:
        return _coaxial_quadrics(surface_a, surface_b, samples)
    return None


def intersect_analytic_pair(
    surf_a: FaceSurface,
    surf_b: FaceSurface,
    sample_points: Sequence[Point3],
    *,
    tol_mm: float = 1e-3,
    bspline_tol_mm: float = 5e-5,
) -> IntersectionCurve | None:
    """Intersect two analytic surfaces, exactly when a branch allows it.

    ``sample_points`` are ordered points near the wanted branch; they
    select between two symmetric branches (two secant lines, the two
    parallel torus circles, ...) and seed the Newton projection of the
    B-spline fallback.  The result is ``None`` when the surfaces are
    disjoint, the analytic residuals exceed ``tol_mm`` and no B-spline
    within ``bspline_tol_mm`` can be fitted.
    """
    _check_entity(surf_a)
    _check_entity(surf_b)
    if tol_mm <= 0.0 or bspline_tol_mm <= 0.0:
        raise ValueError("tol_mm and bspline_tol_mm must be > 0")
    samples = [_as_point(point) for point in sample_points]
    if any(not _finite_point(point) for point in samples):
        raise ValueError("sample_points: expected finite 3D points")

    candidate = _analytic_candidate(surf_a, surf_b, samples)
    if candidate is not None:
        residual_a, residual_b = _analytic_residuals(candidate, surf_a, surf_b, samples)
        limit = tol_mm
        if candidate.is_tangent:
            limit = max(limit, 5e-3)
        if max(residual_a, residual_b) <= limit:
            return IntersectionCurve(
                entity=candidate.entity,
                params=candidate.params,
                max_residual_a_mm=residual_a,
                max_residual_b_mm=residual_b,
                is_tangent=candidate.is_tangent,
            )

    return _bspline_intersection(surf_a, surf_b, samples, bspline_tol_mm)
