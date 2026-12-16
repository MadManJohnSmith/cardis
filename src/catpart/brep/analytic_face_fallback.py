"""Decoded analytic surfaces for face groups the fit ladder left unfitted.

The fit ladder (:mod:`catpart.brep.surface_fit`) recognises quadrics from
the tessellation; :func:`fit_unfitted_from_records` offers the part's own
analytic face records (:mod:`catpart.brep.analytic_records`, ported from
cadmpeg-codec-catia) to the groups it could not fit, after the N-428
store-circle fallback.  A group that already has a surface is never
touched, so a part that was exact before keeps its output.

A record is accepted for a group only when the decoded surface
reproduces EVERY unique vertex of the group within the caller's
unchanged ``tol_mm`` — the same gate the fitters use.  Records are first
ranked on a small vertex subset and on their stored face box, then the
best survivors are measured on all vertices.  The OCCT validator stays
the final gate.

Cones are stored with their apex as origin (radius 0); the claimed
``CONICAL_SURFACE`` is re-based on the group, at the mean axial height
of its vertices, so its reference radius is that of the face.
"""

from __future__ import annotations

import math
from typing import Any, Sequence

from catpart.brep import surface_fit as sf
from catpart.brep.analytic_records import AnalyticRecord
from catpart.brep.exact_types import FaceSurface

__all__ = ["fit_unfitted_from_records", "record_residuals"]

#: Vertices used to rank the records before the full per-vertex check.
RANK_POINTS = 8
#: Full checks per group, best ranked first.
FULL_CHECKS = 8
#: The stored face box is grown by this much (mm) and by
#: :data:`BOX_PAD_REL` of its size before a group must sit inside it.
BOX_PAD_MM = 0.05
BOX_PAD_REL = 0.01

Point3 = tuple[float, float, float]


def _radial(point, origin, axis) -> tuple[float, float]:
    dx = point[0] - origin[0]
    dy = point[1] - origin[1]
    dz = point[2] - origin[2]
    h = dx * axis[0] + dy * axis[1] + dz * axis[2]
    return h, math.sqrt(max(0.0, dx * dx + dy * dy + dz * dz - h * h))


def record_residuals(record: AnalyticRecord, points) -> list[float]:
    """Signed distance of each point to the record's surface (mm)."""
    p = record.params
    out: list[float] = []
    if record.entity == "CYLINDRICAL_SURFACE":
        for point in points:
            _h, r = _radial(point, p["origin"], p["axis"])
            out.append(r - p["radius"])
    elif record.entity == "CONICAL_SURFACE":
        sin_a = math.sin(p["semi_angle"])
        cos_a = math.cos(p["semi_angle"])
        for point in points:
            h, r = _radial(point, p["origin"], p["axis"])
            # Distance to the half-line generator; the opposite nappe
            # (h < 0 side of the apex) is measured to the apex.
            along = h * cos_a + r * sin_a
            if along < 0.0:
                out.append(math.hypot(h, r))
            else:
                out.append(r * cos_a - h * sin_a)
    elif record.entity == "SPHERICAL_SURFACE":
        c = p["center"]
        for point in points:
            out.append(math.dist(point, c) - p["radius"])
    elif record.entity == "TOROIDAL_SURFACE":
        for point in points:
            h, r = _radial(point, p["origin"], p["axis"])
            out.append(math.hypot(r - p["major_radius"], h) - p["minor_radius"])
    else:  # pragma: no cover - AnalyticRecord validates its entity
        raise ValueError(f"unsupported record entity {record.entity!r}")
    return out


def _max_abs(values: Sequence[float]) -> float:
    return max((abs(value) for value in values), default=0.0)


def _rank_subset(points: list[Point3]) -> list[Point3]:
    if len(points) <= RANK_POINTS:
        return points
    step = len(points) / RANK_POINTS
    return [points[int(i * step)] for i in range(RANK_POINTS)]


def _inside_box(points: list[Point3], record: AnalyticRecord) -> bool:
    for axis in range(3):
        center = record.aabb_center[axis]
        half = record.aabb_half[axis]
        pad = BOX_PAD_MM + BOX_PAD_REL * half
        low = center - half - pad
        high = center + half + pad
        for point in points:
            if not low <= point[axis] <= high:
                return False
    return True


def _outward(record: AnalyticRecord):
    p = record.params
    if record.entity == "SPHERICAL_SURFACE":
        center = p["center"]

        def sphere_normal(point):
            return sf._unit(sf._sub(point, center), eps=1e-12)

        return sphere_normal
    origin = p["origin"]
    axis = p["axis"]
    if record.entity == "TOROIDAL_SURFACE":
        major = p["major_radius"]

        def torus_normal(point):
            h, r = _radial(point, origin, axis)
            if r <= 0.0:
                return None
            radial = tuple((point[i] - origin[i] - h * axis[i]) / r for i in range(3))
            tube = tuple(origin[i] + major * radial[i] for i in range(3))
            return sf._unit(sf._sub(point, tube), eps=1e-12)

        return torus_normal
    semi = p.get("semi_angle", 0.0)
    sin_a = math.sin(semi)
    cos_a = math.cos(semi)

    def axial_normal(point):
        h, r = _radial(point, origin, axis)
        if r <= 0.0:
            return None
        radial = tuple((point[i] - origin[i] - h * axis[i]) / r for i in range(3))
        return tuple(radial[i] * cos_a - axis[i] * sin_a for i in range(3))

    return axial_normal


def _claim(
    record: AnalyticRecord,
    points: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    residuals: list[float],
) -> FaceSurface | None:
    params = dict(record.params)
    if record.entity == "CONICAL_SURFACE":
        apex = params["origin"]
        axis = params["axis"]
        heights = [_radial(point, apex, axis)[0] for point in points]
        h0 = sum(heights) / len(heights)
        if not h0 > 0.0:
            return None
        params["origin"] = tuple(apex[i] + h0 * axis[i] for i in range(3))
        params["radius"] = h0 * math.tan(params["semi_angle"])
    rms = math.sqrt(sum(value * value for value in residuals) / len(residuals))
    try:
        return FaceSurface(
            entity=record.entity,
            params=params,
            same_sense=sf._joint_axis_score(triangles, _outward(record)),
            provenance="decoded",
            rms_mm=rms,
            max_mm=_max_abs(residuals),
        )
    except ValueError:
        return None


def _best_record(
    points: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    records: Sequence[AnalyticRecord],
    tol_mm: float,
) -> tuple[FaceSurface | None, AnalyticRecord | None]:
    subset = _rank_subset(points)
    ranked: list[tuple[float, int]] = []
    for order, record in enumerate(records):
        if not _inside_box(subset, record):
            continue
        worst = _max_abs(record_residuals(record, subset))
        if worst <= tol_mm:
            ranked.append((worst, order))
    ranked.sort()
    best: tuple[float, int, list[float]] | None = None
    for _worst, order in ranked[:FULL_CHECKS]:
        residuals = record_residuals(records[order], points)
        full = _max_abs(residuals)
        if full <= tol_mm and (best is None or (full, order) < (best[0], best[1])):
            best = (full, order, residuals)
    if best is None:
        return None, None
    record = records[best[1]]
    return _claim(record, points, triangles, best[2]), record


def fit_unfitted_from_records(
    vertices: Sequence[Sequence[float]],
    groups: Sequence[Any],
    fitted: dict[Any, FaceSurface | None],
    records: Sequence[AnalyticRecord],
    *,
    tol_mm: float,
) -> tuple[dict[Any, FaceSurface | None], dict[str, int]]:
    """Fill unfitted groups from decoded analytic records.

    Returns the new ``fitted`` mapping (a copy) and counters:
    ``unfitted`` groups seen, ``records`` offered, ``filled`` groups and
    ``filled_<entity>`` per surface kind, plus ``sense_disagrees`` for
    claims whose mesh winding disagrees with the stored face sense
    (reported only; the winding decides).
    """
    stats: dict[str, int] = {
        "unfitted": 0,
        "records": len(records),
        "filled": 0,
        "sense_disagrees": 0,
    }
    out = dict(fitted)
    missing = [
        group
        for group in groups
        if out.get((group.face_id, group.component_id)) is None
    ]
    stats["unfitted"] = len(missing)
    if not missing or not records:
        return out, stats
    for group in missing:
        triangles, _refs = sf._group_triangles(vertices, group)
        points = sf._unique_points(triangles)
        if len(points) < 3:
            continue
        surface, record = _best_record(points, triangles, records, tol_mm)
        if surface is None or record is None:
            continue
        out[(group.face_id, group.component_id)] = surface
        stats["filled"] += 1
        key = "filled_" + record.entity.split("_")[0].lower()
        stats[key] = stats.get(key, 0) + 1
        if surface.same_sense != record.forward:
            stats["sense_disagrees"] += 1
    return out, stats


def upgrade_fitted_from_records(
    vertices: Sequence[Sequence[float]],
    groups: Sequence[Any],
    fitted: dict[Any, FaceSurface | None],
    records: Sequence[AnalyticRecord],
    *,
    tol_mm: float,
) -> tuple[dict[Any, FaceSurface | None], dict[str, int]]:
    """Replace fitted curved surfaces by the part's own analytic records.

    A fitted cylinder, cone, sphere or torus is a least-squares guess
    from the face's mesh vertices; on a narrow strip that guess is
    underdetermined (a torus strip fits a cylinder to zero residual).
    When a decoded record of the part lies on the same vertices inside
    the same gate, the record is the surface CATIA stored, so it is used
    instead.  Planes, decoded and B-spline surfaces are kept.

    The caller only uses this as a retry after the renderer refused the
    fitted surfaces, so parts that already emit never change.
    """
    stats: dict[str, int] = {"candidates": 0, "upgraded": 0}
    out = dict(fitted)
    if not records:
        return out, stats
    for group in groups:
        key = (group.face_id, group.component_id)
        surface = out.get(key)
        if (
            surface is None
            or surface.provenance != "fitted"
            or surface.entity not in _CURVED
        ):
            continue
        stats["candidates"] += 1
        triangles, _refs = sf._group_triangles(vertices, group)
        points = sf._unique_points(triangles)
        if len(points) < 3:
            continue
        claim, record = _best_record(points, triangles, records, tol_mm)
        if claim is None or record is None:
            continue
        out[key] = claim
        stats["upgraded"] += 1
        name = "upgraded_" + record.entity.split("_")[0].lower()
        stats[name] = stats.get(name, 0) + 1
    return out, stats


_CURVED = frozenset(
    {
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
    }
)
