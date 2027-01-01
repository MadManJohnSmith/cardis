"""The exact surfaces that the file stores, as a second try for exact STEP (#1202).

A part holds the cylinders, cones, spheres and tori of the model in one of two
places: the E5 records (:mod:`catpart.geometry.e5_planar`) or the length-framed
records of ``CATPrtCont`` (``docs/evidence/2026-11-19-bulk-stream.md``), whose
payloads follow the same laws.  The fit ladder of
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
import functools
import inspect
import itertools
import math
import re
import struct
from collections.abc import Callable, Iterator, Sequence
from typing import Any

from catpart.brep import surface_fit as sf
from catpart.brep.exact_types import FaceGroup, FaceSurface
from catpart.brep.spatial_index import (
    DecodedSurfaceCache,
    FitStageCache,
    PartStageCache,
    StoredSurfaceCache,
)
from catpart.brep.spline_geometry import surface_nearest, surface_normal
from catpart.geometry import e5_planar, grid

Point3 = tuple[float, float, float]

#: The class of a sphere record, which the mesh reader does not use.
SPHERE = 0xCB

#: Class of a length-framed record -> its E5 twin and the lengths of the
#: twin's payload.
FRAMED_CLASSES = {
    0x28: (e5_planar.CYLINDER, (129, 137)),
    0x29: (e5_planar.CONE, (185,)),
    0x2A: (SPHERE, (145, 153)),
    0x2B: (e5_planar.TORUS, (201,)),
}
#: Header of a short framed record: the width of its token, a flag, the class
#: and the length.  A match is only a candidate: the law of the class decides.
_FRAMED_HEADER = re.compile(rb"[\xb2-\xb5][\x03\x13\x83][\x28-\x2b]", re.DOTALL)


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

    def foot(self, point: Sequence[float]) -> Point3 | None:
        """The nearest point of the surface, or None on the axis."""
        normal, distance = self.normal(point), self.distance(point)
        if normal is None:
            return None
        return min(
            (
                tuple(point[i] + step * normal[i] for i in range(3))
                for step in (distance, -distance)
            ),
            key=self.distance,
        )  # type: ignore[return-value]


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Point3, b: Point3) -> Point3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _is_normal(axis: Point3, u_axis: Point3, v_axis: Point3) -> bool:
    """True when U and V are across and ``axis`` is ``U x V`` or its opposite.

    A left-handed frame only turns the angle the other way round: the cone
    still opens along the stored axis, and the torus is the same (#1235).
    With U along V the cross is zero, and so could be the axis (#1273).
    """
    if abs(_dot(u_axis, v_axis)) > 1e-9:
        return False
    cross = _cross(u_axis, v_axis)
    return any(
        all(abs(sign * cross[i] - axis[i]) <= 1e-9 for i in range(3))
        for sign in (1.0, -1.0)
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
        or not _is_normal(axis, u_axis, v_axis)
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
    axes = [[value / radius for value in values[i : i + 3]] for i in (3, 6, 9)]
    if any(abs(math.hypot(*axis) - 1.0) > 1e-9 for axis in axes) or any(
        abs(_dot(axes[i], axes[i - 1])) > 1e-9 for i in range(3)
    ):
        return None
    return values[:3], radius


def _cylinder(payload: bytes) -> tuple[Point3, Point3, float] | None:
    """A point of the axis, the axis and the radius of a class-0xc9 cylinder.

    ``e5_planar._cylinder_basis`` is for the mesh, so it also asks for limits
    of one turn at most and for the scale 1.0 of the arc length.  Neither
    moves the cylinder, and some records of 137 bytes end in other numbers.
    """
    if len(payload) not in (129, 137) or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<10d", payload, 1)
    origin, u_axis, v_axis = values[:3], values[3:6], values[6:9]
    radius = values[9]
    if (
        not all(math.isfinite(value) for value in values)
        or radius <= 0.0
        or abs(sum(value * value for value in u_axis) - 1.0) > 1e-9
        or abs(sum(value * value for value in v_axis) - 1.0) > 1e-9
        or abs(sum(u_axis[i] * v_axis[i] for i in range(3))) > 1e-9
    ):
        return None
    return origin, _cross(u_axis, v_axis), radius


def _torus(payload: bytes) -> tuple[Point3, Point3, float, float] | None:
    """Centre, axis and both radii of a class-0xcc torus.

    ``e5_planar._torus_basis`` is for the mesh, where the sense of the frame
    counts.  The torus is the same on both sides of its plane.
    """
    if len(payload) != 201 or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<25d", payload, 1)
    origin, u_axis, v_axis, axis = (values[i : i + 3] for i in (0, 3, 6, 9))
    major, minor = values[12:14]
    if (
        not all(math.isfinite(value) for value in values)
        or major <= 0.0
        or minor <= 0.0
        or abs(sum(value * value for value in u_axis) - 1.0) > 1e-9
        or abs(sum(value * value for value in v_axis) - 1.0) > 1e-9
        or not _is_normal(axis, u_axis, v_axis)
    ):
        return None
    return origin, axis, major, minor


def _compact_cylinder(payload: bytes) -> bytes | None:
    """The E5 payload of a compact framed cylinder, or None.

    Origin, one byte whose bits 0 to 5 say which of the six numbers of the U
    and V axes are zero and left out, the other ones, then the radius and the
    four limits.  One byte ends the record, or one byte and a number.
    """
    if len(payload) < 25 or payload[24] > 0x3F:
        return None
    absent = payload[24]
    count = 6 - absent.bit_count() + 5
    if len(payload) - 25 - 8 * count not in (1, 9):
        return None
    values = iter(struct.unpack_from(f"<{count}d", payload, 25))
    axes = [0.0 if absent >> bit & 1 else next(values) for bit in range(6)]
    origin = struct.unpack_from("<3d", payload)
    return b"\x80" + struct.pack("<16d", *origin, *axes, *values, 1.0, 1.0)


def _framed_records(data) -> Iterator[tuple[int, bytes]]:
    """The framed surface records of ``CATPrtCont``, as E5 class and payload.

    A record has the E5 payload whole, or without its first byte, or it is a
    compact cylinder.
    """
    for start, end in grid.regions(data):
        for match in _FRAMED_HEADER.finditer(data, start, end):
            head = match.start()
            if head + 4 > end:
                break
            begin = head + 4 + data[head] - 0xB1
            payload = bytes(data[begin : begin + data[head + 3]])
            if begin + data[head + 3] > end:
                continue
            record_class, lengths = FRAMED_CLASSES[data[head + 2]]
            if len(payload) in lengths:
                yield record_class, payload
            elif len(payload) + 1 in lengths:
                yield record_class, b"\x80" + payload
            elif record_class == e5_planar.CYLINDER:
                if (cylinder := _compact_cylinder(payload)) is not None:
                    yield record_class, cylinder


def _stored_surface(record_class: int, payload: bytes) -> StoredSurface | None:
    if record_class == e5_planar.CYLINDER:
        cylinder = _cylinder(payload)
        if cylinder is None:
            return None
        entity = "CYLINDRICAL_SURFACE"
        origin, axis, radius = cylinder
        params = {"origin": origin, "axis": axis, "radius": radius}
    elif record_class == e5_planar.CONE:
        cone = _cone_frame(payload)
        if cone is None:
            return None
        entity = "CONICAL_SURFACE"
        origin, axis, radius, angle = cone
        params = {"origin": origin, "axis": axis, "radius": radius, "semi_angle": angle}
    elif record_class == SPHERE:
        sphere = _sphere(payload)
        if sphere is None:
            return None
        entity = "SPHERICAL_SURFACE"
        origin, axis = sphere[0], (0.0, 0.0, 1.0)
        params = {"center": origin, "radius": sphere[1]}
    elif record_class == e5_planar.TORUS:
        torus = _torus(payload)
        # The writer takes ring tori only (``torus-spindle-degenerate``).
        if torus is None or torus[2] <= torus[3]:
            return None
        entity = "TOROIDAL_SURFACE"
        origin, axis = torus[0], torus[1]
        params = {
            "origin": origin,
            "axis": axis,
            "major_radius": torus[2],
            "minor_radius": torus[3],
        }
    else:
        return None
    return StoredSurface(entity, origin, axis, params)


def read_stored_surfaces(data) -> tuple[StoredSurface, ...]:
    """The cylinders, cones, spheres and ring tori that the part stores."""
    records = [*(e5_planar._record_index(data) or {}).values(), *_framed_records(data)]
    found = {
        (surface.entity, *surface.params.values()): surface
        for record in records
        if (surface := _stored_surface(*record)) is not None
    }
    return tuple(found.values())


def _edges_follow(surface: Any, triangles: Sequence[Any], tol_mm: float) -> bool:
    """Whether no mesh edge turns more than :data:`sf.CYL_MAX_EDGE_TURN_DEG`.

    The angles between an edge and the surface at its two ends add up to the
    turn of the surface along the edge.  A facet normal says less: in a sliver
    of a good face it can point anywhere.  Each end can be ``tol_mm`` off the
    surface, and that much of the edge does not count.  At the apex of a cone
    the normal is noise, and one end alone never reaches the limit.
    """
    for triangle in triangles:
        for start, end in ((0, 1), (1, 2), (2, 0)):
            edge = sf._sub(triangle[end], triangle[start])
            length = math.hypot(*edge)
            turn = 0.0
            for corner in (start, end):
                normal = surface.normal(triangle[corner])
                if normal is not None and length > 0.0:
                    rise = abs(_dot(edge, normal)) - 2.0 * tol_mm
                    turn += math.asin(min(max(rise / length, 0.0), 1.0))
            if math.degrees(turn) > sf.CYL_MAX_EDGE_TURN_DEG:
                return False
    return True


def _same_between(
    first: StoredSurface,
    second: StoredSurface,
    triangles: Sequence[Any],
    tol_mm: float,
) -> bool:
    """Whether two surfaces through the vertices agree at the middle of the edges.

    Each one can be ``tol_mm`` from a vertex, so they can be twice that apart.
    """
    for triangle in triangles:
        for i in range(3):
            middle = sf._scale(sf._add(triangle[i], triangle[i - 1]), 0.5)
            foot = first.foot(middle)
            if foot is not None and second.distance(foot) > 2.0 * tol_mm:
                return False
    return True


def _cached_plane(
    vertices: Sequence[Sequence[float]],
    group: FaceGroup,
    tol_mm: float,
    fit_cache: FitStageCache | None,
) -> FaceSurface | None:
    if fit_cache is not None and id(group) in fit_cache.planes:
        return fit_cache.planes[id(group)]
    plane = sf.fit_plane_group(vertices, group, tol_mm=tol_mm)
    if fit_cache is not None:
        fit_cache.keep_group(group)
        fit_cache.planes[id(group)] = plane
    return plane


def match_stored_surface(
    vertices: Sequence[Sequence[float]],
    group: FaceGroup,
    stored: Sequence[StoredSurface],
    *,
    tol_mm: float,
    stored_cache: StoredSurfaceCache | None = None,
    fit_cache: FitStageCache | None = None,
) -> FaceSurface | None:
    """The stored surface closest to every vertex of the group, within ``tol_mm``.

    The vertices alone do not give the surface: a wall with one row of triangles
    has both its rings on a torus too (#1273).  So the edges have to follow the
    surface, and there is no match when two stored quadrics or tori that pass
    the vertices are apart between them.
    """
    group_key = (id(vertices), id(group))
    if stored_cache is not None and group_key in stored_cache.match_cache:
        return stored_cache.match_cache[group_key]

    def _finish(result: FaceSurface | None) -> FaceSurface | None:
        if stored_cache is not None:
            stored_cache.keep_group(group)
            stored_cache.match_cache[group_key] = result
        return result

    triangles, _refs = sf._group_triangles(vertices, group)
    points = sf._unique_points(triangles)
    if not points or _cached_plane(vertices, group, tol_mm, fit_cache) is not None:
        return _finish(None)
    best: tuple[float, FaceSurface] | None = None
    rival: StoredSurface | None = None
    cache = (
        stored_cache
        if stored_cache is not None
        else StoredSurfaceCache(stored, tol_mm)
    )

    def _test_surface(surface: Any) -> tuple[bool, bool]:
        """Evaluate one candidate; returns ``(ambiguous, matched)``."""
        nonlocal best, rival
        distances = []
        for point in points:
            distance = surface.distance(point)
            if not distance <= tol_mm:
                break
            distances.append(distance)
        if len(distances) < len(points):
            return False, False
        if not _edges_follow(surface, triangles, tol_mm):
            return False, False
        if isinstance(surface, StoredSurface):
            if rival is not None and not _same_between(rival, surface, triangles, tol_mm):
                return True, False
            rival = surface
        if best is not None and max(distances) >= best[0]:
            return False, False
        if (cut := getattr(surface, "for_face", None)) is not None:  # #1253
            surface = cut(points)
            if surface is None:
                return False, False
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
        return False, True

    for surface in cache.unbounded_before:
        ambiguous, _ = _test_surface(surface)
        if ambiguous:
            return _finish(None)

    if cache.first_bspline_index < len(cache.stored) and best is None:
        bounded = cache.bounded_candidates(points)
        if not cache.unbounded_after:
            for _idx, surface in bounded:
                if best is not None:
                    break
                ambiguous, _ = _test_surface(surface)
                if ambiguous:
                    return _finish(None)
        else:
            merged = sorted(
                (*bounded, *cache.unbounded_after), key=lambda pair: pair[0]
            )
            last_idx = cache.first_bspline_index - 1
            for idx, surface in merged:
                if best is not None:
                    if surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS" or any(
                        cache.stored[pos].entity == "B_SPLINE_SURFACE_WITH_KNOTS"
                        for pos in range(last_idx + 1, idx)
                    ):
                        break
                last_idx = idx
                ambiguous, _ = _test_surface(surface)
                if ambiguous:
                    return _finish(None)
    return _finish(None if best is None else best[1])


class _Patch:
    """The normals and the nearest points of a B-spline patch beside it."""

    def __init__(
        self,
        params: dict[str, Any],
        positions: dict[Any, tuple[float, float]] | None = None,
    ) -> None:
        self._params = params
        self._positions = positions
        self._normals: dict[Any, Point3 | None] = {}

    def normal(self, point: Any) -> Point3 | None:
        if point not in self._normals:
            if self._positions is not None and point in self._positions:
                u, v = self._positions[point]
            else:
                u, v, _on_patch, _distance = self.nearest(point)
            self._normals[point] = surface_normal(self._params, u, v)
        return self._normals[point]

    def nearest(self, point: Any) -> tuple[float, float, Point3, float]:
        return surface_nearest(self._params, point, span_seeds=True, descend=True)


class TwoPatches(Exception):
    """Two stored patches pass the vertices of a face, apart between them."""


def _stored_patch(
    vertices: Sequence[Sequence[float]],
    group: FaceGroup,
    decoded: Sequence[Any],
    tol_mm: float,
    *,
    match_cache: DecodedSurfaceCache | None = None,
    fit_cache: FitStageCache | None = None,
) -> FaceSurface | None:
    """The stored B-spline patch of a face that is not flat, before any fit (#1238).

    A small face of a thread has four vertices.  A cylinder goes through any four
    points, so the ladder would take a cylinder that is not in the file.  The
    vertices of a flat lid over a trough are on the trough too, so the edges of
    the face have to follow the patch.  And two stored patches can pass the same
    vertices: when they are apart between them, nothing says which one is right,
    and it raises :class:`TwoPatches`.
    """
    if not decoded or _cached_plane(vertices, group, tol_mm, fit_cache) is not None:
        return None
    triangles, _refs = sf._group_triangles(vertices, group)
    points = sf._unique_points(triangles)
    if len(points) < 4:  # three points say nothing, as in the matcher
        return None
    cache = (
        match_cache
        if match_cache is not None
        else DecodedSurfaceCache(decoded, tol_mm)
    )
    cache.keep_group(group)
    group_key = (id(vertices), id(group))
    slack = sf.BSPLINE_BBOX_SLACK * tol_mm
    found: list[tuple[FaceSurface, _Patch]] = []
    for one in cache.candidates(points, slack):
        view = cache.get_view(one, sf._DecodedView)
        if view is None:  # the matcher skips such a record too
            continue
        params = sf._bspline_params(one)
        if any(params == other.params for other, _patch in found):
            continue
        surface_id = id(one)
        # The matcher gives its dense scan to the two nearest patches only, so
        # each patch is asked alone here (#1292).  Both scans end at the first
        # vertex off the patch, and non-matching patches fast-reject before
        # running the 24x24 dense grid projection.
        status, payload = sf._coarse_decoded_eval(
            view,
            points,
            tol_mm,
            early_reject=True,
            match_cache=cache,
            group_key=group_key,
            surface_id=surface_id,
        )
        patch_obj: _Patch | None = None
        if status == "match":
            max_mm, rms_mm, positions = payload  # type: ignore[misc]
            patch_obj = _Patch(params, positions)
            match: FaceSurface | None = sf._validated_surface(
                "B_SPLINE_SURFACE_WITH_KNOTS",
                params,
                same_sense=sf._decoded_bspline_same_sense(view, triangles, positions),
                provenance="decoded",
                rms_mm=rms_mm,
                max_mm=max_mm,
            )
        else:
            first_bad = payload if status == "dropped" else None
            dense = sf._cached_dense_decoded_match(
                view,
                points,
                tol_mm,
                match_cache=cache,
                group_key=group_key,
                surface_id=surface_id,
                first_bad_point=first_bad,  # type: ignore[arg-type]
            )
            if dense is not None:
                patch_obj = _Patch(params, dense[2])
                match = sf._validated_surface(
                    "B_SPLINE_SURFACE_WITH_KNOTS",
                    params,
                    same_sense=sf._joint_axis_score(triangles, patch_obj.normal),
                    provenance="decoded",
                    rms_mm=dense[1],
                    max_mm=dense[0],
                )
            else:
                match = None
        if match is not None and patch_obj is not None:
            found.append((match, patch_obj))
    found = [
        (one, patch_obj)
        for one, patch_obj in found
        if _edges_follow(patch_obj, triangles, tol_mm)
    ]
    if len(found) < 2:
        return found[0][0] if found else None
    (best, patch), *others = sorted(found, key=lambda pair: pair[0].max_mm)
    # The middle of each facet and of each edge, on the best patch.
    inside = [
        patch.nearest(sf._scale(functools.reduce(sf._add, corners), 1.0 / len(corners)))[2]
        for corners in dict.fromkeys(
            tuple(sorted(corners))
            for triangle in triangles
            for corners in (triangle, *itertools.combinations(triangle, 2))
        )
    ]
    for _other, rival in others:
        same = 0
        for point in inside:
            _u, _v, foot, distance = rival.nearest(point)
            if distance <= 2.0 * tol_mm:
                same += 1
            # A file stores one surface trimmed and extended.  Past the side of
            # the trimmed one, its nearest point is that side, on both of them.
            elif patch.nearest(foot)[3] > 2.0 * tol_mm:
                raise TwoPatches("two stored patches pass the vertices of a face")
        if not same:
            raise TwoPatches("two stored patches pass the vertices of a face")
    return best


def _tip(
    vertices: Sequence[Sequence[float]],
    group: FaceGroup,
    surface: FaceSurface,
    tol_mm: float,
) -> int | None:
    """The vertex of the group at the apex of its cone, if it has one."""
    if surface.entity != "CONICAL_SURFACE":
        return None
    origin, axis = surface.params["origin"], surface.params["axis"]
    back = -surface.params["radius"] / math.tan(surface.params["semi_angle"])
    apex = [origin[k] + back * axis[k] for k in range(3)]
    corners = {vertex for triangle in group.triangles for vertex in triangle}
    nearest = min(corners, key=lambda vertex: math.dist(vertices[vertex], apex))
    return nearest if math.dist(vertices[nearest], apex) <= tol_mm else None


def _rim(group: FaceGroup, tip: int) -> set[int]:
    """The vertices that a mesh edge of the group joins to ``tip``."""
    return {v for triangle in group.triangles if tip in triangle for v in triangle} - {
        tip
    }


def _join_tips(
    vertices: Sequence[Sequence[float]],
    groups: Sequence[FaceGroup],
    exact: dict[Any, FaceSurface],
    tol_mm: float,
) -> tuple[FaceGroup, ...]:
    """The groups, with the halves of one cone that share an edge to its apex as one.

    The edge between two such halves goes up to the apex and down the other
    side, so it is no smooth curve and the writer refuses it (#1259).  The
    surfaces of the joined halves leave ``exact``.
    """
    joined: list[FaceGroup] = []
    tips: list[tuple[int, FaceGroup, FaceSurface]] = []
    for group in groups:
        key = (group.face_id, group.component_id)
        surface = exact[key]
        tip = _tip(vertices, group, surface, tol_mm)
        beside = [
            entry
            for entry in tips
            if tip == entry[0]
            and group.component_id == entry[1].component_id
            and surface.params == entry[2].params
            and surface.same_sense == entry[2].same_sense
            # Two sectors that only touch at the apex are two faces.
            and _rim(group, tip) & _rim(entry[1], tip)
        ]
        if not beside:
            joined.append(group)
            if tip is not None:
                tips.append((tip, group, surface))
            continue
        # A sector can close the gap between two others.
        first, *others = beside
        whole = dataclasses.replace(
            first[1],
            triangles=(
                *first[1].triangles,
                *group.triangles,
                *(t for _tip_, other, _cone in others for t in other.triangles),
            ),
        )
        joined[joined.index(first[1])] = whole
        tips[tips.index(first)] = (tip, whole, surface)
        del exact[key]
        for entry in others:
            joined.remove(entry[1])
            tips.remove(entry)
            del exact[(entry[1].face_id, entry[1].component_id)]
    return tuple(joined)


#: How far two stored cylinders may be apart and still be one surface: room for
#: the rounding of the two records, far under the metric tolerance.
SAME_CYLINDER_MM = 1e-6
SAME_AXIS_SINE = 1e-7


def _same_cylinder(first: FaceSurface, second: FaceSurface) -> bool:
    """Whether two stored cylinders are one surface with two origins."""
    if not all(
        surface.curve_confirmed and surface.entity == "CYLINDRICAL_SURFACE"
        for surface in (first, second)
    ) or first.same_sense != second.same_sense:
        return False
    axis, other = first.params["axis"], second.params["axis"]
    if math.hypot(*sf._cross(axis, other)) > SAME_AXIS_SINE:
        return False
    step = sf._sub(second.params["origin"], first.params["origin"])
    return (
        abs(first.params["radius"] - second.params["radius"]) <= SAME_CYLINDER_MM
        and math.hypot(*sf._cross(step, axis)) <= SAME_CYLINDER_MM
    )


def join_same_cylinders(
    groups: Sequence[FaceGroup], fitted: dict[Any, FaceSurface | None]
) -> tuple[tuple[FaceGroup, ...], dict[Any, FaceSurface | None], int]:
    """Adjacent faces on one stored cylinder, as one face.

    A face with a stored surface skips the co-surface merge of the fit ladder.
    The edge between two faces on one surface has no surface pair to cross, so
    the writer cannot make its curve.  The third value is how many faces went
    into a neighbour; the first face of each set keeps its key and surface.
    """
    keys = [(group.face_id, group.component_id) for group in groups]
    surfaces = [fitted.get(key) for key in keys]
    root = list(range(len(groups)))

    def find(index: int) -> int:
        while root[index] != index:
            index = root[index]
        return index

    for left, neighbours in sf._group_adjacency(list(groups)).items():
        for right in neighbours:
            first, second = surfaces[left], surfaces[right]
            if (
                left < right
                and first is not None
                and second is not None
                and groups[left].rgb == groups[right].rgb
                and _same_cylinder(first, second)
            ):
                low, high = sorted((find(left), find(right)))
                root[high] = low
    members: dict[int, list[int]] = {}
    for index in range(len(groups)):
        members.setdefault(find(index), []).append(index)
    joined = len(groups) - len(members)
    if not joined:
        return tuple(groups), fitted, 0
    out: list[FaceGroup] = []
    merged = dict(fitted)
    for first, indices in members.items():
        if len(indices) == 1:
            out.append(groups[first])
            continue
        out.append(
            dataclasses.replace(
                groups[first],
                triangles=tuple(
                    triangle for i in indices for triangle in groups[i].triangles
                ),
                provenance="record-merged",
            )
        )
        merged[keys[first]] = dataclasses.replace(
            surfaces[first],
            rms_mm=max(surfaces[i].rms_mm for i in indices),
            max_mm=max(surfaces[i].max_mm for i in indices),
        )
        for i in indices[1:]:
            del merged[keys[i]]
    return tuple(out), merged, joined


def _accepts_kwarg(func: Callable[..., Any], name: str) -> bool:
    """Whether ``func`` accepts keyword argument ``name`` (explicitly or via **kwargs)."""
    try:
        params = inspect.signature(func).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(
        param.kind is inspect.Parameter.VAR_KEYWORD
        or (
            param.name == name
            and param.kind
            in (
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.KEYWORD_ONLY,
            )
        )
        for param in params
    )


def refine_with_stored_surfaces(
    vertices: Sequence[Sequence[float]],
    groups: Sequence[FaceGroup],
    stored: Sequence[StoredSurface] | None,
    refine: Callable[..., tuple[tuple[FaceGroup, ...], dict[Any, FaceSurface | None]]],
    *,
    tol_mm: float,
    patches_first: bool = False,
    stage_cache: PartStageCache | None = None,
    cached_fits: dict[tuple[Any, Any], tuple[tuple[Any, ...], FaceSurface]] | None = None,
    **options: Any,
) -> tuple[tuple[FaceGroup, ...], dict[Any, FaceSurface | None], int]:
    """``refine`` on the groups with no stored surface, plus those that have one.

    The stored B-spline patches come in the ``decoded_surfaces`` of ``options``.
    With ``patches_first`` they go before ``refine`` too (#1238), and it raises :class:`TwoPatches` for a face that two of them pass.  A face left
    empty would not be enough: the ladder and the later steps fill such a face.

    ``cached_fits`` maps ``(face_id, component_id)`` to ``(triangles, surface)``
    from an earlier pass on the same closed mesh so unchanged groups in ``rest``
    skip redundant analytic re-fitting.

    The third value is how many groups took a stored surface; with none the
    first two are the ones of ``refine``.
    """
    base_refine_options = (
        {**options, "stage_cache": stage_cache}
        if stage_cache is not None and _accepts_kwarg(refine, "stage_cache")
        else options
    )
    if stored is None:
        return *refine(vertices, groups, tol_mm=tol_mm, **base_refine_options), 0
    decoded = options.get("decoded_surfaces") or ()
    fit_cache = (
        None if stage_cache is None else stage_cache.get_fit_cache(vertices, tol_mm)
    )
    stored_cache = (
        stage_cache.get_stored_cache(stored, tol_mm)
        if stage_cache is not None
        else StoredSurfaceCache(stored, tol_mm)
    )
    decoded_cache = (
        (
            stage_cache.get_decoded_cache(decoded, tol_mm)
            if stage_cache is not None
            else DecodedSurfaceCache(decoded, tol_mm)
        )
        if patches_first and decoded
        else None
    )
    exact = {
        (group.face_id, group.component_id): surface
        for group in groups
        if (
            surface := match_stored_surface(
                vertices,
                group,
                stored,
                tol_mm=tol_mm,
                stored_cache=stored_cache,
                fit_cache=fit_cache,
            )
            or (
                _stored_patch(
                    vertices,
                    group,
                    decoded,
                    tol_mm,
                    match_cache=decoded_cache,
                    fit_cache=fit_cache,
                )
                if patches_first
                else None
            )
        )
        is not None
    }
    rest = tuple(
        group for group in groups if (group.face_id, group.component_id) not in exact
    )
    refine_options = dict(base_refine_options)
    if exact:
        integer_ids = [
            group.component_id
            for group in groups
            if isinstance(group.component_id, int)
            and not isinstance(group.component_id, bool)
        ]
        min_component_id = max(integer_ids, default=-1) + 1
        if _accepts_kwarg(refine, "min_component_id"):
            refine_options["min_component_id"] = min_component_id
        if _accepts_kwarg(refine, "reserved_keys"):
            refine_options["reserved_keys"] = frozenset(exact.keys())
    if cached_fits and _accepts_kwarg(refine, "prior_fits"):
        prior_fits: dict[tuple[Any, Any], FaceSurface] = {}
        for group in rest:
            key = (group.face_id, group.component_id)
            cached = cached_fits.get(key)
            if cached is not None and cached[0] == group.triangles:
                prior_fits[key] = cached[1]
        if prior_fits:
            refine_options["prior_fits"] = prior_fits
    refined, fitted = refine(vertices, rest, tol_mm=tol_mm, **refine_options)
    if exact.keys() & fitted.keys():
        # A custom refine ignored min_component_id/reserved_keys: fall back safely.
        refined, fitted = refine(
            vertices, tuple(groups), tol_mm=tol_mm, **base_refine_options
        )
        return refined, fitted, 0
    matched = [
        group for group in groups if (group.face_id, group.component_id) in exact
    ]
    count = len(exact)
    kept = _join_tips(vertices, matched, exact, tol_mm)
    return (*refined, *kept), {**fitted, **exact}, count
