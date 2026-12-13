"""Fail-closed sliver absorption for the exact-solid pipeline (dyn-45).

dyn-31 (``docs/evidence/2026-12-07-none-faces-diagnosis.md``) found that
of 8,305 closed-shell face groups on 254 ``dev`` parts with no fitted
surface family, 2,991 are SLIVERS: tiny faces at the mesh-noise scale
(few points, tiny area, a thin bbox or poor triangle quality).  They are
negligible by area, and handling them alone is the top greedy class of
the diagnosis.  This module turns that finding into a pipeline step that
runs after :func:`catpart.brep.surface_fit.refine_face_groups` and
before the exact-solid writer builds faces:

* only groups WITHOUT a fitted surface are candidates (a fitted sliver
  does not block the build and is left untouched);
* a group is a sliver exactly when the dyn-31 criteria fire on it -- the
  thresholds are the ones in ``scripts/triage/diag_none_faces.py``
  (``SLIVER_MIN_POINTS``, ``SLIVER_AREA_MM2``, ``SLIVER_THINNESS``,
  ``SLIVER_QUALITY``), any-of semantics as in that diagnostic;
* a sliver's neighbour groups are the groups that share a mesh edge,
  with corners welded by coordinate (the CATIA facet export is largely
  non-indexed), the same weld dyn-31 used for its topology counts;
* the sliver is absorbed into the neighbour whose already-fitted surface
  reproduces every sliver vertex within ``tol_mm`` AND whose analytic
  normal agrees with every sliver triangle normal within
  ``normal_tol_deg``.  The neighbour's surface is never refitted or
  moved: no geometry is invented;
* when no neighbour passes, the sliver is left where it is and labelled
  ``sliver-unabsorbable`` -- fail closed, never a guess.

The residual and normal evaluations use :mod:`surface_fit`'s own vector
helpers and the exact surface-parameter conventions of its fitters,
read-only.  ``surface_fit`` exposes no public per-``FaceSurface``
residual helper, so the per-entity formulas below are the same ones the
dyn-31 diagnostic used (and that ``exact_solid`` uses for its corner
refit), evaluated here without touching the fitting module.

Determinism: groups keep their input order; neighbours are visited in
index order; the winner is the smallest ``(max residual, mean residual,
neighbour index)``.  One pass over the input groups, no fixpoint loop,
so the result is a pure function of the input sequences.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping, Sequence

from . import surface_fit
from .exact_types import FaceGroup, FaceSurface

__all__ = [
    "DEFAULT_NORMAL_TOL_DEG",
    "DEFAULT_TOL_MM",
    "LABEL_ABSORBED",
    "LABEL_UNABSORBABLE",
    "SliverAbsorption",
    "SliverLabel",
    "absorb_slivers",
    "sliver_metrics",
    "sliver_reasons",
]

#: Vertex-to-surface distance budget: the same plan-rule-3 1e-3 mm the
#: fitters and the OCCT metric use.
DEFAULT_TOL_MM = 1e-3  # metric-constant: ADR-0006
#: Analytic-normal agreement budget for absorbed triangle normals.
DEFAULT_NORMAL_TOL_DEG = 30.0

#: dyn-31 sliver thresholds (scripts/triage/diag_none_faces.py).  Kept
#: verbatim: this module must diagnose the same population.
SLIVER_MIN_POINTS = 8
SLIVER_AREA_MM2 = 1e-3
SLIVER_THINNESS = 1e-3
SLIVER_QUALITY = 0.02

LABEL_ABSORBED = "sliver-absorbed"
LABEL_UNABSORBABLE = "sliver-unabsorbable"

#: Corner weld used for adjacency, the dyn-31 topology convention.
_WELD_DECIMALS = 9


@dataclasses.dataclass(frozen=True)
class SliverMetrics:
    """The dyn-31 size/degeneracy measurements of one group."""

    n_points: int
    n_triangles: int
    area_mm2: float
    thinness: float
    median_triangle_quality: float
    reasons: tuple[str, ...]

    @property
    def is_sliver(self) -> bool:
        return bool(self.reasons)


@dataclasses.dataclass(frozen=True)
class SliverLabel:
    """One absorption decision for one unfitted sliver group."""

    face_id: object
    component_id: object
    label: str
    reasons: str = ""
    target_face_id: object | None = None
    target_component_id: object | None = None
    max_residual_mm: float | None = None


@dataclasses.dataclass(frozen=True)
class SliverAbsorption:
    """The absorbed group list, its surface map and the per-sliver labels.

    ``groups``/``fitted`` are drop-in replacements for the
    ``refine_face_groups`` return values: absorbed sliver groups are gone
    and their triangles now live in the winning neighbour, whose key and
    fitted surface are unchanged.  ``fitted`` keeps one entry per
    remaining group key.
    """

    groups: tuple[FaceGroup, ...]
    fitted: dict[tuple[object, object], FaceSurface | None]
    labels: tuple[SliverLabel, ...]
    absorbed: int
    refused: int

    @property
    def stats(self) -> dict[str, int]:
        return {
            "sliver_groups": len(self.labels),
            "absorbed": self.absorbed,
            "unabsorbable": self.refused,
        }


# ---------------------------------------------------------------------------
# dyn-31 sliver metrics
# ---------------------------------------------------------------------------


def _triangle_area(triangle: tuple) -> float:
    a, b, c = triangle
    return 0.5 * surface_fit._norm(
        surface_fit._cross(surface_fit._sub(b, a), surface_fit._sub(c, a))
    )


def _triangle_quality(triangle: tuple) -> float:
    """The dyn-31 quality: 4*sqrt(3)*area / sum of squared edge lengths."""
    a, b, c = triangle
    area = _triangle_area(triangle)
    squared = (
        surface_fit._dot(surface_fit._sub(b, a), surface_fit._sub(b, a))
        + surface_fit._dot(surface_fit._sub(c, b), surface_fit._sub(c, b))
        + surface_fit._dot(surface_fit._sub(a, c), surface_fit._sub(a, c))
    )
    if squared <= 0.0:
        return 0.0
    return 4.0 * math.sqrt(3.0) * area / squared


def _median(values: Sequence[float]) -> float:
    return sorted(values)[len(values) // 2] if values else 0.0


def sliver_metrics(vertices: object, group: FaceGroup) -> SliverMetrics:
    """Measure one group with the dyn-31 sliver criteria."""
    triangles, _refs = surface_fit._group_triangles(vertices, group)
    points = surface_fit._unique_points(triangles)
    area = sum(_triangle_area(triangle) for triangle in triangles)
    if points:
        low = [min(point[i] for point in points) for i in range(3)]
        high = [max(point[i] for point in points) for i in range(3)]
        extents = sorted(high[i] - low[i] for i in range(3))
        thinness = extents[0] / extents[2] if extents[2] > 0.0 else 0.0
    else:
        thinness = 0.0
    quality = _median([_triangle_quality(triangle) for triangle in triangles])
    reasons: list[str] = []
    if len(points) < SLIVER_MIN_POINTS:
        reasons.append("few-points")
    if area < SLIVER_AREA_MM2:
        reasons.append("small-area")
    if thinness < SLIVER_THINNESS:
        reasons.append("thin-bbox")
    if quality < SLIVER_QUALITY:
        reasons.append("poor-triangles")
    return SliverMetrics(
        n_points=len(points),
        n_triangles=len(triangles),
        area_mm2=area,
        thinness=thinness,
        median_triangle_quality=quality,
        reasons=tuple(reasons),
    )


def sliver_reasons(vertices: object, group: FaceGroup) -> tuple[str, ...]:
    """The dyn-31 sliver reasons of one group (empty when it is not one)."""
    return sliver_metrics(vertices, group).reasons


# ---------------------------------------------------------------------------
# Welded adjacency (shared mesh edges)
# ---------------------------------------------------------------------------


def _canonical_corner(vertices: object, ref: object) -> tuple[float, float, float]:
    point = surface_fit._position(vertices, ref)
    return (
        round(point[0], _WELD_DECIMALS),
        round(point[1], _WELD_DECIMALS),
        round(point[2], _WELD_DECIMALS),
    )


def _welded_adjacency(
    vertices: object, groups: Sequence[FaceGroup]
) -> dict[int, frozenset[int]]:
    """Neighbour groups by shared mesh edge, corners welded by coordinate."""
    owners: dict[tuple, set[int]] = {}
    for index, group in enumerate(groups):
        _positions, refs = surface_fit._group_triangles(vertices, group)
        for triangle_refs in refs:
            corners = [_canonical_corner(vertices, ref) for ref in triangle_refs]
            for start, end in (
                (corners[0], corners[1]),
                (corners[1], corners[2]),
                (corners[2], corners[0]),
            ):
                edge = (start, end) if start <= end else (end, start)
                owners.setdefault(edge, set()).add(index)
    adjacency: dict[int, set[int]] = {index: set() for index in range(len(groups))}
    for edge_owners in owners.values():
        if len(edge_owners) < 2:
            continue
        ordered = sorted(edge_owners)
        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                adjacency[ordered[i]].add(ordered[j])
                adjacency[ordered[j]].add(ordered[i])
    return {index: frozenset(neighbours) for index, neighbours in adjacency.items()}


# ---------------------------------------------------------------------------
# Residual / normal agreement against one fitted FaceSurface (read-only)
# ---------------------------------------------------------------------------


def _vec(value: object) -> tuple[float, float, float]:
    return surface_fit._point(value)


def _surface_residual(surface: FaceSurface, point: tuple[float, float, float]) -> float | None:
    """Unsigned distance from ``point`` to the fitted surface, or ``None``.

    ``None`` means the surface cannot be evaluated here (a decoded
    B-spline, or a degenerate parameter position): the caller refuses.
    """
    params = surface.params
    entity = surface.entity
    if entity == "PLANE":
        origin = _vec(params["origin"])
        normal = _vec(params["normal"])
        return abs(surface_fit._dot(surface_fit._sub(point, origin), normal))
    if entity == "CYLINDRICAL_SURFACE":
        origin = _vec(params["origin"])
        axis = _vec(params["axis"])
        radius = float(params["radius"])  # type: ignore[arg-type]
        delta = surface_fit._sub(point, origin)
        axial = surface_fit._dot(delta, axis)
        radial = surface_fit._sub(delta, surface_fit._scale(axis, axial))
        return abs(surface_fit._norm(radial) - radius)
    if entity == "CONICAL_SURFACE":
        origin = _vec(params["origin"])
        axis = _vec(params["axis"])
        radius = float(params["radius"])  # type: ignore[arg-type]
        semi = float(params["semi_angle"])  # type: ignore[arg-type]
        cosine = math.cos(semi)
        delta = surface_fit._sub(point, origin)
        axial = surface_fit._dot(delta, axis)
        radial = surface_fit._sub(delta, surface_fit._scale(axis, axial))
        rho = surface_fit._norm(radial)
        return abs(rho - (radius + axial * math.tan(semi))) * cosine
    if entity == "SPHERICAL_SURFACE":
        center = _vec(params["center"])
        radius = float(params["radius"])  # type: ignore[arg-type]
        return abs(surface_fit._norm(surface_fit._sub(point, center)) - radius)
    if entity == "TOROIDAL_SURFACE":
        origin = _vec(params["origin"])
        axis = _vec(params["axis"])
        major = float(params["major_radius"])  # type: ignore[arg-type]
        minor = float(params["minor_radius"])  # type: ignore[arg-type]
        delta = surface_fit._sub(point, origin)
        axial = surface_fit._dot(delta, axis)
        radial = surface_fit._sub(delta, surface_fit._scale(axis, axial))
        rho = surface_fit._norm(radial)
        return abs(math.hypot(rho - major, axial) - minor)
    return None


def _surface_normal(
    surface: FaceSurface, point: tuple[float, float, float]
) -> tuple[float, float, float] | None:
    """Unit analytic normal (gradient of the residual) at ``point``."""
    params = surface.params
    entity = surface.entity
    if entity == "PLANE":
        return surface_fit._unit(_vec(params["normal"]))
    if entity == "CYLINDRICAL_SURFACE":
        origin = _vec(params["origin"])
        axis = _vec(params["axis"])
        delta = surface_fit._sub(point, origin)
        axial = surface_fit._dot(delta, axis)
        radial = surface_fit._sub(delta, surface_fit._scale(axis, axial))
        return surface_fit._unit(radial)
    if entity == "CONICAL_SURFACE":
        origin = _vec(params["origin"])
        axis = _vec(params["axis"])
        semi = float(params["semi_angle"])  # type: ignore[arg-type]
        delta = surface_fit._sub(point, origin)
        axial = surface_fit._dot(delta, axis)
        radial = surface_fit._sub(delta, surface_fit._scale(axis, axial))
        radial_unit = surface_fit._unit(radial)
        if radial_unit is None:
            return None
        cosine = math.cos(semi)
        sine = math.sin(semi)
        return surface_fit._unit(
            surface_fit._sub(
                surface_fit._scale(radial_unit, cosine),
                surface_fit._scale(axis, sine),
            )
        )
    if entity == "SPHERICAL_SURFACE":
        center = _vec(params["center"])
        return surface_fit._unit(surface_fit._sub(point, center))
    if entity == "TOROIDAL_SURFACE":
        origin = _vec(params["origin"])
        axis = _vec(params["axis"])
        major = float(params["major_radius"])  # type: ignore[arg-type]
        delta = surface_fit._sub(point, origin)
        axial = surface_fit._dot(delta, axis)
        radial = surface_fit._sub(delta, surface_fit._scale(axis, axial))
        rho = surface_fit._norm(radial)
        if rho <= 0.0:
            return None
        radial_unit = surface_fit._scale(radial, 1.0 / rho)
        direction = surface_fit._sub(
            surface_fit._scale(radial_unit, rho - major),
            surface_fit._scale(axis, -axial),
        )
        return surface_fit._unit(direction)
    return None


def _surface_agreement(
    vertices: object,
    group: FaceGroup,
    surface: FaceSurface,
    *,
    tol_mm: float,
    normal_tol_deg: float,
) -> tuple[float, float] | None:
    """``(max, mean)`` residuals when the surface agrees, else ``None``.

    Distance: every unique sliver vertex within ``tol_mm``.  Normal:
    every non-degenerate sliver triangle normal within
    ``normal_tol_deg`` of the analytic normal at its centroid.  A group
    whose normals cannot be checked at all is refused.
    """
    triangles, _refs = surface_fit._group_triangles(vertices, group)
    points = surface_fit._unique_points(triangles)
    if not points:
        return None
    residuals: list[float] = []
    for point in points:
        value = _surface_residual(surface, point)
        if value is None or not math.isfinite(value):
            return None
        residuals.append(value)
    maximum = max(residuals)
    if maximum > tol_mm:
        return None
    cosine_limit = math.cos(math.radians(normal_tol_deg))
    checked = 0
    for triangle in triangles:
        cross = surface_fit._cross(
            surface_fit._sub(triangle[1], triangle[0]),
            surface_fit._sub(triangle[2], triangle[0]),
        )
        normal = surface_fit._unit(cross)
        if normal is None:
            continue
        centroid = surface_fit._scale(
            surface_fit._add(
                surface_fit._add(triangle[0], triangle[1]), triangle[2]
            ),
            1.0 / 3.0,
        )
        analytic = _surface_normal(surface, centroid)
        if analytic is None:
            return None
        if surface_fit._dot(normal, analytic) < cosine_limit:
            return None
        checked += 1
    if checked == 0:
        return None
    return maximum, sum(residuals) / len(residuals)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _validate_unique_keys(groups: Sequence[FaceGroup]) -> None:
    seen: set[tuple[object, object]] = set()
    for group in groups:
        key = (group.face_id, group.component_id)
        if key in seen:
            raise ValueError(f"duplicate face group key {key!r}")
        seen.add(key)


def absorb_slivers(
    vertices: object,
    groups: Sequence[FaceGroup],
    fitted: Mapping[tuple[object, object], FaceSurface | None],
    *,
    tol_mm: float = DEFAULT_TOL_MM,
    normal_tol_deg: float = DEFAULT_NORMAL_TOL_DEG,
) -> SliverAbsorption:
    """Absorb unfitted sliver groups into a fitting neighbour, fail-closed.

    ``vertices``/``groups``/``fitted`` are the ``refine_face_groups``
    output.  Returns the rewritten groups, their surface map (absorbed
    keys removed, every surviving surface untouched), one label per
    unfitted sliver, and the absorbed/refused counts.
    """
    if tol_mm <= 0.0:
        raise ValueError(f"tol_mm must be > 0, got {tol_mm!r}")
    if not 0.0 < normal_tol_deg <= 90.0:
        raise ValueError(
            f"normal_tol_deg must be in (0, 90], got {normal_tol_deg!r}"
        )
    ordered = list(groups)
    _validate_unique_keys(ordered)
    working = list(ordered)
    surfaces: dict[tuple[object, object], FaceSurface | None] = {
        (group.face_id, group.component_id): fitted.get(
            (group.face_id, group.component_id)
        )
        for group in ordered
    }
    adjacency = _welded_adjacency(vertices, ordered)

    labels: list[SliverLabel] = []
    absorbed_keys: set[tuple[object, object]] = set()
    absorbed = 0
    refused = 0
    for index, group in enumerate(ordered):
        key = (group.face_id, group.component_id)
        if surfaces.get(key) is not None:
            continue
        metrics = sliver_metrics(vertices, group)
        if not metrics.is_sliver:
            continue
        best: tuple[tuple[float, float, int], int, float] | None = None
        for neighbour in sorted(adjacency.get(index, ())):
            neighbour_key = (
                working[neighbour].face_id,
                working[neighbour].component_id,
            )
            surface = surfaces.get(neighbour_key)
            if surface is None:
                continue
            agreement = _surface_agreement(
                vertices,
                group,
                surface,
                tol_mm=tol_mm,
                normal_tol_deg=normal_tol_deg,
            )
            if agreement is None:
                continue
            maximum, mean = agreement
            rank = (maximum, mean, neighbour)
            if best is None or rank < best[0]:
                best = (rank, neighbour, maximum)
        if best is None:
            labels.append(
                SliverLabel(
                    face_id=group.face_id,
                    component_id=group.component_id,
                    label=LABEL_UNABSORBABLE,
                    reasons="+".join(metrics.reasons),
                )
            )
            refused += 1
            continue
        _rank, neighbour, maximum = best
        target = working[neighbour]
        working[neighbour] = dataclasses.replace(
            target, triangles=tuple(target.triangles) + tuple(group.triangles)
        )
        absorbed_keys.add(key)
        labels.append(
            SliverLabel(
                face_id=group.face_id,
                component_id=group.component_id,
                label=LABEL_ABSORBED,
                reasons="+".join(metrics.reasons),
                target_face_id=target.face_id,
                target_component_id=target.component_id,
                max_residual_mm=maximum,
            )
        )
        absorbed += 1

    result_groups = tuple(
        group
        for group in working
        if (group.face_id, group.component_id) not in absorbed_keys
    )
    result_fitted = {
        key: surface
        for key, surface in surfaces.items()
        if key not in absorbed_keys
    }
    return SliverAbsorption(
        groups=result_groups,
        fitted=result_fitted,
        labels=tuple(labels),
        absorbed=absorbed,
        refused=refused,
    )
