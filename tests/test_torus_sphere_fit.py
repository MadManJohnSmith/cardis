"""Sphere/torus fitting and the cp-08b refine ladder.

The synthetic meshes are fine enough that the cp-04 sub-split pass does
not fire (a coarse torus has >15 degree tube steps and the cone fitter
would legitimately claim each narrow tube arc as a separate cone).  The
suite pins the algebraic/LM fits, the degenerate gates against cylinder,
plane and horn/spindle tori, and the production integration after
plane/cylinder/cone.
"""

from __future__ import annotations

import math
import random

import pytest

from catpart.brep.surface_fit import (
    TOL_MM,
    FaceGroup,
    _sphere_spread,
    fit_cylinder_group,
    fit_plane_group,
    fit_sphere_group,
    fit_torus_group,
    refine_face_groups,
)

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]

SHIFT: Point = (-4682.0, 1234.0, -980.25)


def _group(triangles: list[Triangle], face_id: int = 0) -> FaceGroup:
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


def _dot(a: Point, b: Point) -> float:
    return sum(a[i] * b[i] for i in range(3))


def _sub(a: Point, b: Point) -> Point:
    return tuple(a[i] - b[i] for i in range(3))  # type: ignore[return-value]


def _cross(a: Point, b: Point) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _orient(
    vertices: list[Point],
    triangles: list[Triangle],
    outward,
) -> list[Triangle]:
    """Flip each triangle so its normal agrees with the surface normal."""
    oriented: list[Triangle] = []
    for a, b, c in triangles:
        normal = _cross(_sub(vertices[b], vertices[a]), _sub(vertices[c], vertices[a]))
        centroid = tuple(
            (vertices[a][i] + vertices[b][i] + vertices[c][i]) / 3.0
            for i in range(3)
        )
        reference = outward(centroid)
        oriented.append((a, b, c) if _dot(normal, reference) >= 0.0 else (a, c, b))
    return oriented


def _sphere_mesh(
    *,
    radius: float = 25.0,
    rows: int = 16,
    columns: int = 48,
    latitude: tuple[float, float] = (0.0, math.pi),
    longitude: tuple[float, float] = (0.0, 2.0 * math.pi),
    shift: Point = SHIFT,
) -> tuple[list[Point], list[Triangle]]:
    """A UV sphere sector about +Z, wound outward when both ranges are full."""
    closed = longitude[1] - longitude[0] >= 2.0 * math.pi - 1e-12
    vertices: list[Point] = []
    for i in range(rows + 1):
        angle = latitude[0] + (latitude[1] - latitude[0]) * i / rows
        count = columns if closed else columns + 1
        for j in range(count):
            longitude_angle = longitude[0] + (longitude[1] - longitude[0]) * j / columns
            vertices.append(
                (
                    shift[0] + radius * math.sin(angle) * math.cos(longitude_angle),
                    shift[1] + radius * math.sin(angle) * math.sin(longitude_angle),
                    shift[2] + radius * math.cos(angle),
                )
            )
    stride = columns if closed else columns + 1
    triangles: list[Triangle] = []
    for i in range(rows):
        for j in range(columns):
            a = i * stride + j
            b = i * stride + (j + 1) % stride
            c = (i + 1) * stride + (j + 1) % stride
            d = (i + 1) * stride + j
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, _orient(
        vertices, triangles, lambda point: _sub(point, shift)
    )


def _torus_mesh(
    *,
    major: float = 40.0,
    minor: float = 8.0,
    longitude: tuple[float, float] = (0.0, 2.0 * math.pi),
    tube: tuple[float, float] = (0.0, 2.0 * math.pi),
    longitude_steps: int = 48,
    tube_steps: int = 32,
    shift: Point = SHIFT,
) -> tuple[list[Point], list[Triangle]]:
    """A torus sector about +Z, wound outward from the tube centre."""
    closed_longitude = longitude[1] - longitude[0] >= 2.0 * math.pi - 1e-12
    closed_tube = tube[1] - tube[0] >= 2.0 * math.pi - 1e-12
    longitudes = longitude_steps if closed_longitude else longitude_steps + 1
    tubes = tube_steps if closed_tube else tube_steps + 1
    vertices: list[Point] = []
    for i in range(longitudes):
        angle = longitude[0] + (longitude[1] - longitude[0]) * i / longitude_steps
        for j in range(tubes):
            tube_angle = tube[0] + (tube[1] - tube[0]) * j / tube_steps
            ring = major + minor * math.cos(tube_angle)
            vertices.append(
                (
                    shift[0] + ring * math.cos(angle),
                    shift[1] + ring * math.sin(angle),
                    shift[2] + minor * math.sin(tube_angle),
                )
            )
    triangles: list[Triangle] = []
    for i in range(longitude_steps):
        if closed_longitude:
            next_i = (i + 1) % longitudes
        elif i + 1 >= longitudes:
            break
        else:
            next_i = i + 1
        for j in range(tube_steps):
            if closed_tube:
                next_j = (j + 1) % tubes
            elif j + 1 >= tubes:
                break
            else:
                next_j = j + 1
            a = i * tubes + j
            b = i * tubes + next_j
            c = next_i * tubes + next_j
            d = next_i * tubes + j
            triangles.append((a, b, c))
            triangles.append((a, c, d))

    def outward(point: Point) -> Point:
        longitude_angle = math.atan2(
            point[1] - shift[1], point[0] - shift[0]
        )
        tube_center = (
            shift[0] + major * math.cos(longitude_angle),
            shift[1] + major * math.sin(longitude_angle),
            shift[2],
        )
        return _sub(point, tube_center)

    return vertices, _orient(vertices, triangles, outward)


def _cylinder_mesh(
    *, radius: float = 8.0, height: float = 30.0, segments: int = 48
) -> tuple[list[Point], list[Triangle]]:
    vertices: list[Point] = []
    for z in (0.0, height):
        for j in range(segments):
            angle = 2.0 * math.pi * j / segments
            vertices.append((radius * math.cos(angle), radius * math.sin(angle), z))
    triangles: list[Triangle] = []
    for j in range(segments):
        following = (j + 1) % segments
        triangles.append((j, following, segments + following))
        triangles.append((j, segments + following, segments + j))
    return vertices, triangles


def _plane_mesh(*, size: float = 40.0) -> tuple[list[Point], list[Triangle]]:
    vertices = [
        (SHIFT[0] - size, SHIFT[1] - size, SHIFT[2]),
        (SHIFT[0] - size, SHIFT[1] + size, SHIFT[2]),
        (SHIFT[0] + size, SHIFT[1] + size, SHIFT[2]),
        (SHIFT[0] + size, SHIFT[1] - size, SHIFT[2]),
    ]
    return vertices, [(0, 1, 2), (0, 2, 3)]


def _assert_sphere(fitted, *, center: Point, radius: float) -> None:
    assert fitted is not None
    assert fitted.entity == "SPHERICAL_SURFACE"
    fitted_center = tuple(float(value) for value in fitted.params["center"])
    assert math.dist(fitted_center, center) <= 1e-7
    assert float(fitted.params["radius"]) == pytest.approx(radius, abs=1e-7)
    assert fitted.max_mm <= TOL_MM


def test_fit_full_sphere_shifted_center() -> None:
    vertices, triangles = _sphere_mesh()
    fitted = fit_sphere_group(vertices, _group(triangles))
    _assert_sphere(fitted, center=SHIFT, radius=25.0)
    assert fitted.same_sense is True
    assert fitted.provenance == "fitted"


def test_fit_hemisphere_patch() -> None:
    vertices, triangles = _sphere_mesh(latitude=(0.0, math.pi / 2.0))
    fitted = fit_sphere_group(vertices, _group(triangles))
    _assert_sphere(fitted, center=SHIFT, radius=25.0)


@pytest.mark.parametrize(
    "shift",
    [(0.0, 0.0, 0.0), (400.0, 0.0, 0.0), (0.0, -400.0, 0.0), (0.0, 0.0, 9000.0)],
)
def test_sphere_fit_does_not_depend_on_the_position_of_the_part(shift: Point) -> None:
    """dyn-888: far along one axis, a whole sphere was refused as one direction."""
    vertices, triangles = _sphere_mesh(radius=2.5, shift=shift)
    fitted = fit_sphere_group(vertices, _group(triangles))
    _assert_sphere(fitted, center=shift, radius=2.5)


def _cap_points(axis: Point, half_angle: float) -> list[Point]:
    """Points of a unit-sphere cap of ``half_angle`` about ``axis``."""
    norm = math.sqrt(_dot(axis, axis))
    w = tuple(value / norm for value in axis)
    helper = (1.0, 0.0, 0.0) if abs(w[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = _cross(w, helper)
    length = math.sqrt(_dot(u, u))
    u = tuple(value / length for value in u)
    v = _cross(w, u)
    points = [w]
    for step in (0.5, 1.0):
        polar = half_angle * step
        for k in range(12):
            turn = 2.0 * math.pi * k / 12
            points.append(
                tuple(
                    math.cos(polar) * w[i]
                    + math.sin(polar)
                    * (math.cos(turn) * u[i] + math.sin(turn) * v[i])
                    for i in range(3)
                )
            )
    return points


@pytest.mark.parametrize("axis", [(0.0, 0.0, 1.0), (1.0, 1.0, 1.0), (3.0, -2.0, 0.5)])
def test_angular_spread_does_not_depend_on_the_direction_of_a_cap(axis: Point) -> None:
    """dyn-888: the spread needs the whole covariance matrix, not half of it."""
    origin = (0.0, 0.0, 0.0)
    assert _sphere_spread(_cap_points(axis, 0.05), origin)[0] == 1
    assert _sphere_spread(_cap_points(axis, 1.2), origin)[0] == 3


def test_fit_sphere_with_decode_noise() -> None:
    vertices, triangles = _sphere_mesh(rows=20, columns=56)
    rng = random.Random(11)
    noisy = [
        tuple(component + rng.uniform(-2e-5, 2e-5) for component in point)
        for point in vertices
    ]
    fitted = fit_sphere_group(noisy, _group(triangles))
    assert fitted is not None
    assert fitted.entity == "SPHERICAL_SURFACE"
    assert fitted.max_mm <= TOL_MM


def test_fit_ring_torus_radii_and_axis() -> None:
    vertices, triangles = _torus_mesh()
    fitted = fit_torus_group(vertices, _group(triangles))
    assert fitted is not None
    assert fitted.entity == "TOROIDAL_SURFACE"
    assert float(fitted.params["major_radius"]) == pytest.approx(40.0, abs=1e-7)
    assert float(fitted.params["minor_radius"]) == pytest.approx(8.0, abs=1e-7)
    origin = tuple(float(value) for value in fitted.params["origin"])
    assert math.dist(origin, SHIFT) <= 1e-7
    axis = tuple(float(value) for value in fitted.params["axis"])
    assert abs(_dot(axis, (0.0, 0.0, 1.0))) == pytest.approx(1.0, abs=1e-9)
    assert fitted.max_mm <= TOL_MM
    assert fitted.same_sense is True


def test_fit_torus_sixty_degree_fillet() -> None:
    vertices, triangles = _torus_mesh(
        major=20.0,
        minor=5.0,
        longitude=(0.25, 0.25 + math.pi / 3.0),
        tube=(-0.9, 0.9),
        longitude_steps=12,
        tube_steps=12,
    )
    fitted = fit_torus_group(
        vertices,
        _group(triangles),
        neighbor_axes=((0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
    )
    assert fitted is not None
    assert fitted.entity == "TOROIDAL_SURFACE"
    assert float(fitted.params["major_radius"]) == pytest.approx(20.0, abs=1e-6)
    assert float(fitted.params["minor_radius"]) == pytest.approx(5.0, abs=1e-6)
    assert fitted.max_mm <= TOL_MM


def test_fit_torus_with_decode_noise() -> None:
    vertices, triangles = _torus_mesh(longitude_steps=56, tube_steps=40)
    rng = random.Random(13)
    noisy = [
        tuple(component + rng.uniform(-2e-5, 2e-5) for component in point)
        for point in vertices
    ]
    fitted = fit_torus_group(noisy, _group(triangles))
    assert fitted is not None
    assert fitted.entity == "TOROIDAL_SURFACE"
    assert fitted.max_mm <= TOL_MM


def test_cylinder_is_never_a_sphere_or_torus() -> None:
    # Every vertex of this cylinder band also lies on a sphere through
    # both rims; the Occam RMS floor must keep the cylinder.
    vertices, triangles = _cylinder_mesh()
    group = _group(triangles)
    assert fit_cylinder_group(vertices, group) is not None
    assert fit_sphere_group(vertices, group) is None
    assert fit_torus_group(vertices, group) is None


def test_plane_is_never_a_sphere_or_torus() -> None:
    vertices, triangles = _plane_mesh()
    group = _group(triangles)
    assert fit_plane_group(vertices, group) is not None
    assert fit_sphere_group(vertices, group) is None
    assert fit_torus_group(vertices, group) is None


def test_sphere_is_never_a_torus_and_torus_is_never_a_sphere() -> None:
    sphere_vertices, sphere_triangles = _sphere_mesh()
    assert fit_torus_group(sphere_vertices, _group(sphere_triangles)) is None
    torus_vertices, torus_triangles = _torus_mesh()
    assert fit_sphere_group(torus_vertices, _group(torus_triangles)) is None


@pytest.mark.parametrize(
    "major,minor",
    [(8.0, 8.0), (5.0, 8.0)],
    ids=["horn", "spindle"],
)
def test_horn_and_spindle_tori_are_refused(major: float, minor: float) -> None:
    vertices, triangles = _torus_mesh(major=major, minor=minor)
    assert fit_torus_group(vertices, _group(triangles)) is None


def test_refine_claims_a_sphere_after_the_simpler_ladder() -> None:
    vertices, triangles = _sphere_mesh()
    refined, surfaces = refine_face_groups(vertices, [_group(triangles)])
    assert len(refined) == 1
    surface = surfaces[(refined[0].face_id, refined[0].component_id)]
    assert surface is not None
    assert surface.entity == "SPHERICAL_SURFACE"


def test_refine_claims_a_ring_torus() -> None:
    vertices, triangles = _torus_mesh()
    refined, surfaces = refine_face_groups(vertices, [_group(triangles)])
    assert len(refined) == 1
    surface = surfaces[(refined[0].face_id, refined[0].component_id)]
    assert surface is not None
    assert surface.entity == "TOROIDAL_SURFACE"


def test_refine_keeps_plane_cylinder_and_cone_unchanged() -> None:
    plane_vertices, plane_triangles = _plane_mesh()
    cylinder_vertices, cylinder_triangles = _cylinder_mesh()
    cone_vertices, cone_triangles = _torus_mesh(
        major=20.0,
        minor=8.0,
        longitude=(0.0, 2.0 * math.pi),
        tube=(math.pi / 2.0 - 0.2, math.pi / 2.0 + 0.2),
        longitude_steps=48,
        tube_steps=8,
    )
    cylinder_offset = len(plane_vertices)
    cone_offset = cylinder_offset + len(cylinder_vertices)
    groups = [
        _group(plane_triangles, face_id=0),
        _group(
            [
                (a + cylinder_offset, b + cylinder_offset, c + cylinder_offset)
                for a, b, c in cylinder_triangles
            ],
            face_id=1,
        ),
        _group(
            [
                (a + cone_offset, b + cone_offset, c + cone_offset)
                for a, b, c in cone_triangles
            ],
            face_id=2,
        ),
    ]
    refined, surfaces = refine_face_groups(
        plane_vertices + cylinder_vertices + cone_vertices, groups
    )
    entities: dict[int, set[str]] = {}
    for group in refined:
        surface = surfaces[(group.face_id, group.component_id)]
        if surface is not None:
            entities.setdefault(group.face_id, set()).add(surface.entity)
    assert entities[0] == {"PLANE"}
    assert entities[1] == {"CYLINDRICAL_SURFACE"}
    # The narrow tube band around the outer equator is legitimately a
    # cone under the 1e-3 mm contract; the point of this test is that the
    # plane and cylinder decisions do not move when sphere/torus are
    # appended to the ladder.
    assert entities[2] <= {"CONICAL_SURFACE", "TOROIDAL_SURFACE"}
