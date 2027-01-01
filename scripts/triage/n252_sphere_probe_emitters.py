#!/usr/bin/env python3
"""Two probe emitters for the sphere question of dyn-888 (N-252, issue #822).

Both are the production emitter plus a log, for ``exact_step_corpus_run.py``::

    N252_LOG=log.jsonl exact_step_corpus_run.py \\
        --emitter n252_sphere_probe_emitters:emit_store_seeds ...

``emit_store_seeds`` offers the analytic surface records of the E5 store
(plane ``0xc8``, cylinder ``0xc9``, cone ``0xca``, sphere ``0xcb``, torus
``0xcc``) to every face group that the production fits leave without a surface.
A record is taken when all the points of the group are within the unchanged
``tol_mm`` of it. The log has the class of the record per group.

``emit_log_spread`` changes nothing. It logs, per sphere fit, if the spread
gate accepts it with ``_sphere_spread`` as it was before dyn-888 and as it is.

Neither is a production route.
"""

from __future__ import annotations

import json
import math
import os
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]

import exact_step_emitter as emitter  # noqa: E402

from catpart.brep import store_face_fallback as store  # noqa: E402
from catpart.brep import surface_fit as sf  # noqa: E402
from catpart.brep.exact_types import FaceSurface  # noqa: E402
from catpart.geometry import e5_planar as e5  # noqa: E402

Record = tuple[str, str, dict[str, object]]

#: The gate of this checkout, before ``emit_log_spread`` wraps it.
_sphere_spread = sf._sphere_spread


def _log(path: Path, **row: object) -> None:
    target = os.environ.get("N252_LOG")
    if target:
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"path": str(path), **row}) + "\n")


# --- the records of the store -------------------------------------------------


def sphere_record(payload: bytes) -> tuple[tuple[float, ...], float] | None:
    """Centre and radius of a ``0xcb`` record, or None.

    145 or 153 bytes: ``0x80``, then the centre, three axes scaled by the
    radius, and the radius as word 12. The other words are not used.
    """
    if len(payload) not in (145, 153) or payload[0] != 0x80:
        return None
    words = struct.unpack_from(f"<{(len(payload) - 1) // 8}d", payload, 1)
    radius = words[12]
    if not all(map(math.isfinite, words)) or radius <= 0.0:
        return None
    if any(abs(math.hypot(*words[k : k + 3]) / radius - 1.0) > 1e-9 for k in (3, 6, 9)):
        return None
    return words[:3], radius


def _surface(record_class: int, payload: bytes) -> Record | None:
    if record_class == 0xCB and (sphere := sphere_record(payload)):
        return "sphere", "SPHERICAL_SURFACE", {"center": sphere[0], "radius": sphere[1]}
    if record_class == e5.CYLINDER and (basis := e5._cylinder_basis(payload)):
        axis = sf._cross(basis[1], basis[2])
        return "cylinder", "CYLINDRICAL_SURFACE", {"origin": basis[0], "axis": axis, "radius": basis[3]}
    if record_class == e5.CONE and (basis := e5._cone_basis(payload)):
        # The stored angle is between the wall and the plane across the axis.
        angle = math.pi / 2.0 - basis[4]
        params = {"origin": basis[0], "axis": basis[3], "radius": basis[5], "semi_angle": angle}
        return "cone", "CONICAL_SURFACE", params
    if record_class == e5.TORUS and (basis := e5._torus_basis(payload)):
        params = {"origin": basis[0], "axis": basis[3], "major_radius": basis[4], "minor_radius": basis[5]}
        return "torus", "TOROIDAL_SURFACE", params
    if record_class == e5.PLANE and (basis := e5._plane_basis(payload)):
        return "plane", "PLANE", {"origin": basis[0], "normal": sf._cross(basis[1], basis[2])}
    return None


def store_surfaces(data: bytes) -> list[Record]:
    records = e5._record_index(data) or {}
    found = (_surface(*record) for record in records.values())
    return [surface for surface in found if surface is not None]


def _distance(kind: str, params: dict):
    """Distance from a point to the surface."""
    if kind == "sphere":
        return lambda p: abs(math.dist(p, params["center"]) - params["radius"])
    if kind == "plane":
        return lambda p: abs(sf._dot(sf._sub(p, params["origin"]), params["normal"]))
    origin, axis = params["origin"], params["axis"]
    if kind == "torus":
        major, minor = params["major_radius"], params["minor_radius"]

        def torus(p):
            height, radial = store._radial(p, origin, axis)
            return abs(math.hypot(radial - major, height) - minor)

        return torus
    if kind == "cylinder":
        return lambda p: store.cylinder_residual([p], origin, axis, params["radius"])
    return lambda p: store.cone_residual([p], origin, axis, params["radius"], params["semi_angle"])


def _same_sense(kind: str, params: dict, triangles) -> bool:
    if kind == "sphere":
        return sf._joint_axis_score(triangles, lambda p: sf._sub(p, params["center"]))
    origin, axis = params["origin"], params["axis"]
    if kind != "torus":
        return sf._joint_axis_score(
            triangles, store._outward(origin, axis, params.get("semi_angle", 0.0))
        )

    def outward(p):
        height, radial = store._radial(p, origin, axis)
        if radial <= 0.0:
            return None
        ring = [(p[i] - origin[i] - height * axis[i]) / radial for i in range(3)]
        return tuple(
            ring[i] * (radial - params["major_radius"]) + axis[i] * height for i in range(3)
        )

    return sf._joint_axis_score(triangles, outward)


def _fill(vertices, groups, fitted, records, tol_mm: float):
    """Give each group without a surface the nearest record within ``tol_mm``."""
    out, classes = dict(fitted), []
    measured = [(kind, entity, params, _distance(kind, params)) for kind, entity, params in records]
    for group in groups:
        key = (group.face_id, group.component_id)
        if out.get(key) is not None:
            continue
        triangles, _refs = sf._group_triangles(vertices, group)
        points = sf._unique_points(triangles)
        best = None
        for kind, entity, params, distance in measured:
            worst = 0.0
            for point in points:
                worst = max(worst, distance(point))
                if worst > tol_mm:
                    break
            if worst <= tol_mm and (best is None or worst < best[0]):
                best = (worst, kind, entity, params)
        classes.append(best[1] if best else "none")
        if best is None:
            continue
        worst, kind, entity, params = best
        sense = True
        if kind == "plane":
            # A plane keeps ``same_sense`` and turns its normal instead.
            area = [sum(axis) for axis in zip(*map(sf._triangle_cross, triangles), strict=True)]
            if sf._dot(area, params["normal"]) < 0.0:
                params = {**params, "normal": tuple(-value for value in params["normal"])}
        else:
            sense = _same_sense(kind, params, triangles)
        out[key] = FaceSurface(
            entity=entity,
            params=params,
            same_sense=sense,
            provenance="decoded",
            rms_mm=worst,
            max_mm=worst,
            curve_confirmed=True,
        )
    return out, classes


def emit_store_seeds(path: Path, **kwargs):
    """The production emitter, with the store records offered after the fits."""
    records = store_surfaces(Path(path).read_bytes())
    classes: list[str] = []
    refine = emitter.refine_face_groups
    fallback = emitter.fit_unfitted_from_store

    def after_fallback(vertices, groups, fitted, circles, *, tol_mm, **options):
        out, stats = fallback(
            vertices, groups, fitted, circles, tol_mm=tol_mm, **options
        )
        out, classes[:] = _fill(vertices, groups, out, records, tol_mm)
        return out, stats

    def after_refine(vertices, groups, *, tol_mm, **options):
        refined, fitted = refine(vertices, groups, tol_mm=tol_mm, **options)
        if not has_circles:
            fitted, classes[:] = _fill(vertices, refined, fitted, records, tol_mm)
        return refined, fitted

    # The emitter skips the store fallback when the part has no store circle.
    emit_groups = emitter._emit_from_groups
    has_circles = False

    def note_circles(*args, **options):
        nonlocal has_circles
        has_circles = bool(options.get("store_circle_index"))
        return emit_groups(*args, **options)

    emitter.refine_face_groups = after_refine
    emitter.fit_unfitted_from_store = after_fallback
    emitter._emit_from_groups = note_circles
    try:
        return emitter.emit_exact_step(path, **kwargs)
    finally:
        emitter.refine_face_groups = refine
        emitter.fit_unfitted_from_store = fallback
        emitter._emit_from_groups = emit_groups
        _log(path, groups=classes)


# --- the spread gate before and after -----------------------------------------


def _legacy_sphere_spread(points, center) -> tuple[int, float]:
    """``surface_fit._sphere_spread`` before dyn-888: half a covariance matrix."""
    covariance = [[0.0, 0.0, 0.0] for _ in range(3)]
    for point in points:
        unit = sf._unit(sf._sub(point, center), eps=0.0)
        if unit is None:
            continue
        for i in range(3):
            for j in range(i, 3):
                covariance[i][j] += unit[i] * unit[j]
    covariance = [[value / len(points) for value in row] for row in covariance]
    angular = [math.sqrt(max(0.0, value)) for value, _axis in sf._jacobi_eigen(covariance)]
    axes = sum(value >= sf.SPHERE_MIN_ANGULAR_SPREAD for value in angular)
    return axes, _sphere_spread(points, center)[1]


def emit_log_spread(path: Path, **kwargs):
    """The production emitter; logs the spread gate of each sphere fit."""
    decisions: list[tuple[int, int]] = []
    fit = sf.fit_sphere_group
    shift = [(0.0, 0.0, 0.0)]

    def accepts(result: tuple[int, float], points) -> int:
        axes, second = result
        return int(
            axes >= sf.SPHERE_MIN_SPREAD_AXES and second >= 0.05 * sf._bbox_diagonal(points)
        )

    def logged_fit(vertices, group, **options):
        triangles, _refs = sf._group_triangles(vertices, group)
        points = sf._unique_points(triangles)
        shift[0] = sf._centroid(points) if points else (0.0, 0.0, 0.0)
        return fit(vertices, group, **options)

    def logged_spread(points, center):
        result = _sphere_spread(points, center)
        # Before dyn-888 the points came in the frame of the part.
        in_part = [sf._add(point, shift[0]) for point in points]
        before = _legacy_sphere_spread(in_part, center)
        decisions.append((accepts(before, points), accepts(result, points)))
        return result

    sf._sphere_spread, sf.fit_sphere_group = logged_spread, logged_fit
    try:
        return emitter.emit_exact_step(path, **kwargs)
    finally:
        sf._sphere_spread, sf.fit_sphere_group = _sphere_spread, fit
        _log(path, spread=decisions)
