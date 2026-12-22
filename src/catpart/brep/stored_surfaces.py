"""The exact surfaces that the file stores, as a second try for exact STEP (#1202).

The E5 records of a part hold the planes, cylinders, cones, spheres and tori
of the model (:mod:`catpart.geometry.e5_planar`).  The fit ladder of
:mod:`catpart.brep.surface_fit` never sees them: it finds each surface again
from the vertices of the mesh, and a face with few vertices can fit a surface
that is not the one of the model.

:func:`refine_with_stored_surfaces` puts a stored surface on each curved face
that lies on one, and gives the rest to the ladder.  The emitter calls it only
after the ladder's own result was refused, so a part that is good today never
takes this path.  A stored surface has to pass every vertex of the face within
the caller's unchanged ``tol_mm``; the OCCT validator stays the final gate.
"""

from __future__ import annotations

import dataclasses
import math
import struct
from collections.abc import Callable, Sequence
from typing import Any

from catpart.brep import surface_fit as sf
from catpart.brep.exact_types import FaceGroup, FaceSurface
from catpart.geometry import e5_planar

Point3 = tuple[float, float, float]

#: The class of a sphere record, which the mesh reader does not use.
SPHERE = 0xCB


@dataclasses.dataclass(frozen=True)
class StoredSurface:
    """One curved surface record, in the parameters of its STEP entity."""

    entity: str
    origin: Point3
    axis: Point3
    params: dict[str, Any]

    def _place(self, point: Sequence[float]) -> tuple[float, float, list[float]]:
        """Height along the axis, distance to it, and the vector from it."""
        offset = [point[i] - self.origin[i] for i in range(3)]
        height = sum(offset[i] * self.axis[i] for i in range(3))
        across = [offset[i] - height * self.axis[i] for i in range(3)]
        return height, math.sqrt(sum(value * value for value in across)), across

    def distance(self, point: Sequence[float]) -> float:
        """Distance from a point to the unbounded surface."""
        height, radial, _across = self._place(point)
        if self.entity == "CYLINDRICAL_SURFACE":
            return abs(radial - self.params["radius"])
        if self.entity == "SPHERICAL_SURFACE":
            return abs(math.hypot(radial, height) - self.params["radius"])
        if self.entity == "CONICAL_SURFACE":
            angle = self.params["semi_angle"]
            wall = self.params["radius"] + height * math.tan(angle)
            return abs(radial - wall) * math.cos(angle)
        tube = math.hypot(radial - self.params["major_radius"], height)
        return abs(tube - self.params["minor_radius"])

    def normal(self, point: Sequence[float]) -> Point3 | None:
        """The outward unit normal at a point, or None on the axis."""
        height, radial, across = self._place(point)
        if self.entity == "SPHERICAL_SURFACE":
            length = math.hypot(radial, height)
            if length <= 0.0:
                return None
            return tuple(  # type: ignore[return-value]
                (point[i] - self.origin[i]) / length for i in range(3)
            )
        if radial <= 0.0:
            return None
        if self.entity == "CYLINDRICAL_SURFACE":
            out, along = 1.0, 0.0
        elif self.entity == "CONICAL_SURFACE":
            angle = self.params["semi_angle"]
            out, along = math.cos(angle), -math.sin(angle)
        else:
            out, along = radial - self.params["major_radius"], height
            length = math.hypot(out, along)
            if length <= 0.0:
                return None
            out, along = out / length, along / length
        return tuple(  # type: ignore[return-value]
            out * across[i] / radial + along * self.axis[i] for i in range(3)
        )


def _cross(a: Point3, b: Point3) -> Point3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _cone_frame(payload: bytes) -> tuple[Point3, Point3, float, float] | None:
    """Origin, axis, radius there and semi-angle of a class-0xca cone.

    ``e5_planar._cone_basis`` is for the mesh, so it also asks for limits that
    repeat and for a radius over zero.  The limits say where the face ends,
    not where the cone is: a trimmed cone has two pairs of them that differ
    by the start of the angle, and a cone from its apex has radius zero.

    The stored angle is the one between the wall and the plane across the
    axis, so STEP's semi-angle is the rest of the right angle.  At 45 degrees
    both are the same.
    """
    if len(payload) != 185 or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<23d", payload, 1)
    origin, u_axis, v_axis, axis = (values[i : i + 3] for i in (0, 3, 6, 9))
    semi_angle, radius = values[12:14]
    if (
        not all(math.isfinite(value) for value in values)
        or not 0.0 < semi_angle < math.pi / 2.0
        or radius < 0.0
        or abs(sum(value * value for value in u_axis) - 1.0) > 1e-9
        or abs(sum(value * value for value in v_axis) - 1.0) > 1e-9
        or any(abs(a - b) > 1e-9 for a, b in zip(_cross(u_axis, v_axis), axis))
    ):
        return None
    semi_angle = math.pi / 2.0 - semi_angle
    if radius < 1e-9:
        # STEP wants a radius: 1 mm along the axis, the cone is the same.
        origin = tuple(origin[i] + axis[i] for i in range(3))
        radius += math.tan(semi_angle)
    return origin, axis, radius, semi_angle


def _sphere(payload: bytes) -> tuple[Point3, float] | None:
    """Centre and radius of a class-0xcb sphere (law of dyn-888, #822).

    145 or 153 bytes: the centre, three axes scaled by the radius, and the
    radius. The other words are limits and are not used.
    """
    if len(payload) not in (145, 153) or payload[0] != 0x80:
        return None
    values = struct.unpack_from(f"<{(len(payload) - 1) // 8}d", payload, 1)
    radius = values[12]
    if not all(math.isfinite(value) for value in values) or radius <= 0.0:
        return None
    if any(
        abs(math.hypot(*values[start : start + 3]) / radius - 1.0) > 1e-9
        for start in (3, 6, 9)
    ):
        return None
    return values[:3], radius


def read_stored_surfaces(data) -> tuple[StoredSurface, ...]:
    """The cylinders, cones, spheres and ring tori of the part's E5 records."""
    found: list[StoredSurface] = []
    for record_class, payload in (e5_planar._record_index(data) or {}).values():
        if record_class == e5_planar.CYLINDER:
            cylinder = e5_planar._cylinder_basis(payload)
            if cylinder is None:
                continue
            entity = "CYLINDRICAL_SURFACE"
            origin, axis = cylinder[0], _cross(cylinder[1], cylinder[2])
            params = {"radius": cylinder[3]}
        elif record_class == e5_planar.CONE:
            cone = _cone_frame(payload)
            if cone is None:
                continue
            entity = "CONICAL_SURFACE"
            origin, axis, radius, semi_angle = cone
            params = {"radius": radius, "semi_angle": semi_angle}
        elif record_class == SPHERE:
            sphere = _sphere(payload)
            if sphere is None:
                continue
            entity = "SPHERICAL_SURFACE"
            origin, axis = sphere[0], (0.0, 0.0, 1.0)
            params = {"radius": sphere[1]}
        elif record_class == e5_planar.TORUS:
            torus = e5_planar._torus_basis(payload)
            # The writer takes ring tori only (``torus-spindle-degenerate``).
            if torus is None or torus[4] <= torus[5]:
                continue
            entity = "TOROIDAL_SURFACE"
            origin, axis = torus[0], torus[3]
            params = {"major_radius": torus[4], "minor_radius": torus[5]}
        else:
            continue
        if entity == "SPHERICAL_SURFACE":
            params["center"] = origin
        else:
            params |= {"origin": origin, "axis": axis}
        surface = StoredSurface(entity, origin, axis, params)
        if surface not in found:
            found.append(surface)
    return tuple(found)


def match_stored_surface(
    vertices: Sequence[Sequence[float]],
    group: FaceGroup,
    stored: Sequence[StoredSurface],
    *,
    tol_mm: float,
) -> FaceSurface | None:
    """The stored surface closest to every vertex of the group, within ``tol_mm``."""
    triangles, _refs = sf._group_triangles(vertices, group)
    points = sf._unique_points(triangles)
    if not points or sf.fit_plane_group(vertices, group, tol_mm=tol_mm) is not None:
        return None
    best: tuple[float, FaceSurface] | None = None
    for surface in stored:
        limit = tol_mm if best is None else best[0]
        distances = []
        for point in points:
            distance = surface.distance(point)
            if not distance <= limit:
                break
            distances.append(distance)
        if len(distances) < len(points):
            continue
        if best is not None and max(distances) >= best[0]:
            continue
        found = FaceSurface(
            entity=surface.entity,
            params=dict(surface.params),
            same_sense=sf._joint_axis_score(triangles, surface.normal),
            provenance="decoded",
            rms_mm=math.sqrt(sum(d * d for d in distances) / len(distances)),
            max_mm=max(distances),
            curve_confirmed=True,
        )
        best = (max(distances), found)
    return None if best is None else best[1]


def refine_with_stored_surfaces(
    vertices: Sequence[Sequence[float]],
    groups: Sequence[FaceGroup],
    stored: Sequence[StoredSurface],
    refine: Callable[..., tuple[tuple[FaceGroup, ...], dict[Any, FaceSurface | None]]],
    *,
    tol_mm: float,
    **options: Any,
) -> tuple[tuple[FaceGroup, ...], dict[Any, FaceSurface | None], int]:
    """``refine`` on the groups with no stored surface, plus those that have one.

    The third value is how many groups took a stored surface; with none the
    first two are the ones of ``refine``.
    """
    if not stored:
        return *refine(vertices, groups, tol_mm=tol_mm, **options), 0
    exact = {
        (group.face_id, group.component_id): surface
        for group in groups
        if (surface := match_stored_surface(vertices, group, stored, tol_mm=tol_mm))
        is not None
    }
    rest = tuple(
        group for group in groups if (group.face_id, group.component_id) not in exact
    )
    refined, fitted = refine(vertices, rest, tol_mm=tol_mm, **options)
    if exact.keys() & fitted.keys():
        # A split of the ladder took the id of a kept group: leave it all to it.
        refined, fitted = refine(vertices, tuple(groups), tol_mm=tol_mm, **options)
        return refined, fitted, 0
    kept = tuple(
        group for group in groups if (group.face_id, group.component_id) in exact
    )
    return (*refined, *kept), {**fitted, **exact}, len(exact)
