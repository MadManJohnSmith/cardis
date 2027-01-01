"""Identity-cache safety and bit-exact parity for the surface-fit fast path.

The fit ladder asks every family to resolve the same immutable face group,
so ``_group_triangles``, ``_unique_points`` and ``_plane_geometry`` keep a
one-entry identity-keyed cache.  These tests pin the hit/miss contract, the
identity isolation between equal-but-distinct inputs, and the fact that no
caller of the cached lists mutates them in place.  Every analytic family
(plane, cylinder, cone, sphere, torus, revolution and B-spline) is fitted
cold and then warm, and the two surfaces must compare bit-exactly.
"""

from __future__ import annotations

import copy
import math

import pytest

from catpart.brep import surface_fit
from catpart.brep.surface_fit import (
    FaceGroup,
    _group_triangles,
    _plane_geometry,
    _unique_points,
    fit_bspline_surface_group,
    fit_cone_group,
    fit_cylinder_group,
    fit_plane_group,
    fit_revolution_group,
    fit_sphere_group,
    fit_torus_group,
)
from catpart.geometry.surface import DecodedBSplineSurface

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _group(triangles: list[Triangle], face_id: int = 0) -> FaceGroup:
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


@pytest.fixture(autouse=True)
def _empty_caches():
    """Every test starts and ends with the surface-fit caches empty."""

    for name in (
        "_GROUP_TRIANGLES_CACHE",
        "_UNIQUE_POINTS_CACHE",
        "_PLANE_GEOMETRY_CACHE",
    ):
        setattr(surface_fit, name, None)
    surface_fit._bspline_grid_cache.clear()
    yield
    for name in (
        "_GROUP_TRIANGLES_CACHE",
        "_UNIQUE_POINTS_CACHE",
        "_PLANE_GEOMETRY_CACHE",
    ):
        setattr(surface_fit, name, None)
    surface_fit._bspline_grid_cache.clear()


# ---------------------------------------------------------------- meshes


def _plane_mesh(*, size: float = 10.0, steps: int = 4) -> tuple[list[Point], list[Triangle]]:
    vertices = [
        (size * i / steps, size * j / steps, 0.0)
        for i in range(steps + 1)
        for j in range(steps + 1)
    ]
    triangles: list[Triangle] = []
    for i in range(steps):
        for j in range(steps):
            a = i * (steps + 1) + j
            b = a + 1
            c = a + steps + 2
            d = a + steps + 1
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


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


def _cone_band_mesh(
    *,
    semi_angle_deg: float = 30.0,
    r0: float = 10.0,
    height: float = 40.0,
    segments: int = 32,
    axial: int = 4,
    shift: Point = (3.0, -2.0, 5.0),
) -> tuple[list[Point], list[Triangle]]:
    semi_angle = math.radians(semi_angle_deg)
    vertices: list[Point] = []
    for i in range(axial + 1):
        h = height * i / axial
        radius = r0 + h * math.tan(semi_angle)
        for j in range(segments):
            angle = 2.0 * math.pi * j / segments
            vertices.append(
                (
                    shift[0] + radius * math.cos(angle),
                    shift[1] + radius * math.sin(angle),
                    shift[2] + h,
                )
            )
    triangles: list[Triangle] = []
    for i in range(axial):
        for j in range(segments):
            following = (j + 1) % segments
            a = i * segments + j
            b = i * segments + following
            c = (i + 1) * segments + following
            d = (i + 1) * segments + j
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _dot(a: Point, b: Point) -> float:
    return sum(a[i] * b[i] for i in range(3))


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Point, b: Point) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _orient(
    vertices: list[Point], triangles: list[Triangle], outward
) -> list[Triangle]:
    oriented: list[Triangle] = []
    for a, b, c in triangles:
        normal = _cross(_sub(vertices[b], vertices[a]), _sub(vertices[c], vertices[a]))
        centroid = tuple(
            (vertices[a][i] + vertices[b][i] + vertices[c][i]) / 3.0
            for i in range(3)
        )
        oriented.append((a, b, c) if _dot(normal, outward(centroid)) >= 0.0 else (a, c, b))
    return oriented


def _sphere_mesh(
    *, radius: float = 25.0, rows: int = 16, columns: int = 48
) -> tuple[list[Point], list[Triangle]]:
    shift: Point = (-4682.0, 1234.0, -980.25)
    vertices: list[Point] = []
    for i in range(rows + 1):
        latitude = math.pi * i / rows
        for j in range(columns):
            longitude = 2.0 * math.pi * j / columns
            vertices.append(
                (
                    shift[0] + radius * math.sin(latitude) * math.cos(longitude),
                    shift[1] + radius * math.sin(latitude) * math.sin(longitude),
                    shift[2] + radius * math.cos(latitude),
                )
            )
    triangles: list[Triangle] = []
    for i in range(rows):
        for j in range(columns):
            a = i * columns + j
            b = i * columns + (j + 1) % columns
            c = (i + 1) * columns + (j + 1) % columns
            d = (i + 1) * columns + j
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, _orient(vertices, triangles, lambda point: _sub(point, shift))


def _torus_mesh(
    *,
    major: float = 40.0,
    minor: float = 8.0,
    longitude_steps: int = 48,
    tube_steps: int = 32,
) -> tuple[list[Point], list[Triangle]]:
    shift: Point = (-4682.0, 1234.0, -980.25)
    vertices: list[Point] = []
    for i in range(longitude_steps):
        angle = 2.0 * math.pi * i / longitude_steps
        for j in range(tube_steps):
            tube_angle = 2.0 * math.pi * j / tube_steps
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
        next_i = (i + 1) % longitude_steps
        for j in range(tube_steps):
            next_j = (j + 1) % tube_steps
            a = i * tube_steps + j
            b = i * tube_steps + next_j
            c = next_i * tube_steps + next_j
            d = next_i * tube_steps + j
            triangles.append((a, b, c))
            triangles.append((a, c, d))

    def outward(point: Point) -> Point:
        angle = math.atan2(point[1] - shift[1], point[0] - shift[0])
        centre = (
            shift[0] + major * math.cos(angle),
            shift[1] + major * math.sin(angle),
            shift[2],
        )
        return _sub(point, centre)

    return vertices, _orient(vertices, triangles, outward)


def _revolution_mesh() -> tuple[list[Point], list[Triangle]]:
    # Smooth vase profile from the cp-08c revolution suite.
    count = 41
    profile = [
        (
            9.0 * index / (count - 1),
            10.0
            + 1.2 * math.sin(2.0 * math.pi * index / (count - 1))
            + 0.4 * math.sin(4.0 * math.pi * index / (count - 1)),
        )
        for index in range(count)
    ]
    segments = 48
    shift: Point = (3.0, -2.0, 5.0)
    vertices: list[Point] = []
    for height, radius in profile:
        for index in range(segments):
            angle = 2.0 * math.pi * index / segments
            vertices.append(
                (
                    shift[0] + radius * math.cos(angle),
                    shift[1] + radius * math.sin(angle),
                    shift[2] + height,
                )
            )
    triangles: list[Triangle] = []
    for ring in range(len(profile) - 1):
        for index in range(segments):
            following = (index + 1) % segments
            a = ring * segments + index
            b = ring * segments + following
            c = (ring + 1) * segments + following
            d = (ring + 1) * segments + index
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _bspline_patch() -> tuple[list[Point], list[Triangle]]:
    nx, ny = 16, 14
    vertices: list[Point] = []
    for j in range(ny + 1):
        y = 8.0 * j / ny
        for i in range(nx + 1):
            x = 10.0 * i / nx
            z = 2.0 * math.sin(math.pi * x / 10.0) * math.sin(math.pi * y / 8.0)
            vertices.append((x, y, z))
    triangles: list[Triangle] = []
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            b = a + 1
            c = a + nx + 2
            d = a + nx + 1
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


# ------------------------------------------------------- cache contracts


def test_group_triangles_cache_hits_and_isolates_identity() -> None:
    vertices, triangles = _plane_mesh()
    group = _group(triangles)
    first_positions, first_refs = _group_triangles(vertices, group)
    second_positions, second_refs = _group_triangles(vertices, group)

    assert second_positions is first_positions
    assert second_refs is first_refs
    assert surface_fit._GROUP_TRIANGLES_CACHE == (
        group,
        vertices,
        first_positions,
        first_refs,
    )

    other = _group(triangles, face_id=1)
    third_positions, third_refs = _group_triangles(vertices, other)
    assert third_positions is not first_positions
    assert third_refs is not first_refs
    assert third_positions == first_positions
    assert third_refs == first_refs
    # The one-entry cache now holds the newer group, not both.
    assert surface_fit._GROUP_TRIANGLES_CACHE[0] is other


def test_unique_points_cache_hits_and_isolates_identity() -> None:
    vertices, raw = _plane_mesh()
    triangles, _refs = _group_triangles(vertices, _group(raw))

    first = _unique_points(triangles)
    second = _unique_points(triangles)
    assert second is first

    equal_but_distinct = list(triangles)
    third = _unique_points(equal_but_distinct)
    assert third is not first
    assert third == first
    assert surface_fit._UNIQUE_POINTS_CACHE[0] is equal_but_distinct


def test_plane_geometry_cache_hits_and_isolates_identity() -> None:
    vertices, raw = _plane_mesh()
    triangles, _refs = _group_triangles(vertices, _group(raw))
    points = _unique_points(triangles)

    first = _plane_geometry(points, triangles)
    second = _plane_geometry(points, triangles)
    assert first is not None
    assert second is first

    equal_points = list(points)
    third = _plane_geometry(equal_points, triangles)
    assert third == first
    assert third is not first
    assert surface_fit._PLANE_GEOMETRY_CACHE[0] is equal_points


def test_plane_geometry_does_not_cache_a_refusal() -> None:
    vertices, raw = _plane_mesh()
    triangles, _refs = _group_triangles(vertices, _group(raw))
    points = _unique_points(triangles)

    assert _plane_geometry(points[:2], triangles) is None
    assert surface_fit._PLANE_GEOMETRY_CACHE is None


def test_cached_lists_are_not_mutated_by_the_fit_ladder() -> None:
    vertices, raw = _torus_mesh(longitude_steps=36, tube_steps=24)
    group = _group(raw)
    triangles, refs = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    geometry = _plane_geometry(points, triangles)
    assert geometry is not None

    snapshot_triangles = copy.deepcopy(triangles)
    snapshot_refs = copy.deepcopy(refs)
    snapshot_points = copy.deepcopy(points)
    snapshot_geometry = copy.deepcopy(geometry)

    assert fit_torus_group(vertices, group) is not None

    assert triangles == snapshot_triangles
    assert refs == snapshot_refs
    assert points == snapshot_points
    assert geometry == snapshot_geometry
    # Identity is preserved: the fit read the same cached objects.
    assert surface_fit._GROUP_TRIANGLES_CACHE[2] is triangles
    assert surface_fit._GROUP_TRIANGLES_CACHE[3] is refs
    assert surface_fit._UNIQUE_POINTS_CACHE[1] is points
    assert surface_fit._PLANE_GEOMETRY_CACHE[2] is geometry


# ------------------------------------------------------- warm parity


def _plane_case():
    vertices, triangles = _plane_mesh()
    return vertices, _group(triangles), fit_plane_group, "PLANE"


def _cylinder_case():
    vertices, triangles = _cylinder_mesh()
    return vertices, _group(triangles), fit_cylinder_group, "CYLINDRICAL_SURFACE"


def _cone_case():
    vertices, triangles = _cone_band_mesh()
    return vertices, _group(triangles), fit_cone_group, "CONICAL_SURFACE"


def _sphere_case():
    vertices, triangles = _sphere_mesh()
    return vertices, _group(triangles), fit_sphere_group, "SPHERICAL_SURFACE"


def _torus_case():
    vertices, triangles = _torus_mesh(longitude_steps=36, tube_steps=24)
    return vertices, _group(triangles), fit_torus_group, "TOROIDAL_SURFACE"


def _revolution_case():
    vertices, triangles = _revolution_mesh()
    return vertices, _group(triangles), fit_revolution_group, "SURFACE_OF_REVOLUTION"


def _bspline_case():
    vertices, triangles = _bspline_patch()
    return (
        vertices,
        _group(triangles),
        fit_bspline_surface_group,
        "B_SPLINE_SURFACE_WITH_KNOTS",
    )


@pytest.mark.parametrize(
    "build",
    [
        _plane_case,
        _cylinder_case,
        _cone_case,
        _sphere_case,
        _torus_case,
        _revolution_case,
        _bspline_case,
    ],
    ids=["plane", "cylinder", "cone", "sphere", "torus", "revolution", "bspline"],
)
def test_warm_cache_is_bit_exact(build) -> None:
    vertices, group, fit, entity = build()

    cold = fit(vertices, group)
    assert cold is not None
    assert cold.entity == entity
    cached = (
        surface_fit._GROUP_TRIANGLES_CACHE,
        surface_fit._UNIQUE_POINTS_CACHE,
        surface_fit._PLANE_GEOMETRY_CACHE,
    )
    assert all(entry is not None for entry in cached)

    warm = fit(vertices, group)
    assert warm == cold
    # A hit never replaces the entry, so the cached objects are the same.
    assert surface_fit._GROUP_TRIANGLES_CACHE is cached[0]
    assert surface_fit._UNIQUE_POINTS_CACHE is cached[1]
    assert surface_fit._PLANE_GEOMETRY_CACHE is cached[2]


# ------------------------------------------- decoded B-spline grid cache


def _decoded_bspline_surface(
    *,
    rational: bool = False,
    z_shift: float = 0.0,
    zero_weights: bool = False,
) -> DecodedBSplineSurface:
    nu, nv = 6, 6
    poles = tuple(
        tuple(
            (
                10.0 * i / (nu - 1),
                8.0 * j / (nv - 1),
                z_shift
                + 1.5
                * math.sin(math.pi * i / (nu - 1))
                * math.sin(math.pi * j / (nv - 1))
                + 0.25 * math.cos(2.0 * math.pi * i / (nu - 1)),
            )
            for j in range(nv)
        )
        for i in range(nu)
    )
    weights: tuple[tuple[float, ...], ...] | None = None
    if zero_weights:
        weights = tuple(tuple(0.0 for _ in range(nv)) for _ in range(nu))
    elif rational:
        weights = tuple(
            tuple(1.0 + 0.1 * ((i + j) % 3) for j in range(nv))
            for i in range(nu)
        )
    xs = [p[0] for row in poles for p in row]
    ys = [p[1] for row in poles for p in row]
    zs = [p[2] for row in poles for p in row]
    return DecodedBSplineSurface(
        u_degree=3,
        v_degree=3,
        control_points=poles,
        u_knots=(0.0, 0.35, 0.7, 1.0),
        v_knots=(0.0, 0.4, 0.75, 1.0),
        u_multiplicities=(4, 1, 1, 4),
        v_multiplicities=(4, 1, 1, 4),
        weights=weights,
        bbox=(min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)),
        source_family="test",
        source_offset=0,
    )


@pytest.mark.parametrize(
    ("rational", "coarse_grid"),
    [(False, 8), (False, 24), (True, 8), (True, 24)],
    ids=["nonrational-8", "nonrational-24", "rational-8", "rational-24"],
)
def test_grid_samples_separable_parity(rational: bool, coarse_grid: int) -> None:
    surface = _decoded_bspline_surface(rational=rational)
    view = surface_fit._DecodedView(surface)

    u0, u1 = view.u_domain
    v0, v1 = view.v_domain
    span_u = max(u1 - u0, 1e-30)
    span_v = max(v1 - v0, 1e-30)
    expected = tuple(
        (
            u0 + span_u * i / (coarse_grid - 1),
            v0 + span_v * j / (coarse_grid - 1),
            surface_fit._dense_evaluate(
                view,
                u0 + span_u * i / (coarse_grid - 1),
                v0 + span_v * j / (coarse_grid - 1),
            ),
        )
        for i in range(coarse_grid)
        for j in range(coarse_grid)
    )

    actual = surface_fit._grid_samples(view, coarse_grid, surface_fit._dense_evaluate)
    assert isinstance(actual, tuple)
    assert actual == expected


def test_grid_samples_zero_weight_sum_raises_without_caching() -> None:
    surface = _decoded_bspline_surface(zero_weights=True)
    view = surface_fit._DecodedView(surface)

    with pytest.raises(ZeroDivisionError):
        surface_fit._grid_samples(view, 8, surface_fit._dense_evaluate)
    assert len(surface_fit._bspline_grid_cache) == 0


def test_grid_samples_cache_hits_across_fresh_decoded_views(monkeypatch) -> None:
    surface = _decoded_bspline_surface(rational=True)
    view_a = surface_fit._DecodedView(surface)
    view_b = surface_fit._DecodedView(surface)

    first = surface_fit._grid_samples(view_a, 8, surface_fit._dense_evaluate)
    assert len(surface_fit._bspline_grid_cache) == 1

    def fail_basis(*_args, **_kwargs):
        raise AssertionError("cache hit must not recompute basis values")

    monkeypatch.setattr(surface_fit, "_local_basis", fail_basis)
    second = surface_fit._grid_samples(view_b, 8, surface_fit._dense_evaluate)
    third = surface_fit._grid_samples(surface, 8, surface_fit._dense_evaluate)
    assert second is first
    assert third is first

    # Built-in _decoded_evaluate is cached under its own evaluator key.
    shipped_a = surface_fit._grid_samples(view_a, 8, surface_fit._decoded_evaluate)
    shipped_b = surface_fit._grid_samples(view_b, 8, surface_fit._decoded_evaluate)
    assert shipped_b is shipped_a
    assert len(surface_fit._bspline_grid_cache) == 2


def test_grid_samples_bypasses_cache_for_mutable_and_custom_evaluators() -> None:
    surface = _decoded_bspline_surface()

    class _MutableSurface:
        def __init__(self, base: DecodedBSplineSurface) -> None:
            self.u_degree = base.u_degree
            self.v_degree = base.v_degree
            self.control_points = [list(row) for row in base.control_points]
            self.weights = base.weights
            self.u_multiplicities = base.u_multiplicities
            self.v_multiplicities = base.v_multiplicities
            self.u_knots = base.u_knots
            self.v_knots = base.v_knots
            self.u_knot_vector = base.u_knot_vector
            self.v_knot_vector = base.v_knot_vector
            self.u_domain = base.u_domain
            self.v_domain = base.v_domain

    mutable = _MutableSurface(surface)
    before = surface_fit._grid_samples(mutable, 4, surface_fit._dense_evaluate)
    assert len(surface_fit._bspline_grid_cache) == 0

    px, py, pz = mutable.control_points[0][0]
    mutable.control_points[0][0] = (px, py, pz + 5.0)
    after = surface_fit._grid_samples(mutable, 4, surface_fit._dense_evaluate)
    assert len(surface_fit._bspline_grid_cache) == 0
    assert after[0][2][2] != before[0][2][2]

    # Mutable domain also bypasses cache without raising TypeError.
    mutable_domain = _MutableSurface(surface)
    mutable_domain.control_points = surface.control_points
    mutable_domain.u_domain = list(surface.u_domain)
    surface_fit._grid_samples(mutable_domain, 4, surface_fit._dense_evaluate)
    assert len(surface_fit._bspline_grid_cache) == 0

    # Custom evaluator bypasses cache and runs on every call.
    view = surface_fit._DecodedView(surface)
    calls = 0

    def custom_eval(decoded, u: float, v: float) -> Point:
        nonlocal calls
        calls += 1
        return surface_fit._dense_evaluate(decoded, u, v)

    first = surface_fit._grid_samples(view, 4, custom_eval)
    second = surface_fit._grid_samples(view, 4, custom_eval)
    assert first == second
    assert calls == 32
    assert len(surface_fit._bspline_grid_cache) == 0


def test_grid_samples_cache_bounded_eviction() -> None:
    limit = surface_fit._BSPLINE_GRID_CACHE_SIZE
    for index in range(limit):
        surface = _decoded_bspline_surface(z_shift=0.01 * index)
        surface_fit._grid_samples(
            surface_fit._DecodedView(surface), 4, surface_fit._dense_evaluate
        )
    assert len(surface_fit._bspline_grid_cache) == limit

    extra = _decoded_bspline_surface(z_shift=0.01 * limit)
    surface_fit._grid_samples(
        surface_fit._DecodedView(extra), 4, surface_fit._dense_evaluate
    )
    assert len(surface_fit._bspline_grid_cache) == 1


def test_dense_decoded_match_reuses_grid_and_probe_projections(monkeypatch) -> None:
    surface = _decoded_bspline_surface(rational=True)
    view = surface_fit._DecodedView(surface)
    u0, u1 = view.u_domain
    v0, v1 = view.v_domain
    points = [
        surface_fit._decoded_evaluate(
            view,
            u0 + (u1 - u0) * (i + 0.5) / 10,
            v0 + (v1 - v0) * (j + 0.5) / 10,
        )
        for i in range(10)
        for j in range(10)
    ]
    assert len(points) == 100
    assert len(points) > surface_fit.BSPLINE_DENSE_SUBSET_POINTS

    # Reference: uncached full projection of all points in original order.
    ref_projected = surface_fit._project_decoded_points(
        view,
        points,
        coarse_grid=surface_fit.BSPLINE_DENSE_GRID,
        max_iterations=surface_fit.BSPLINE_DENSE_MAX_ITERATIONS,
        evaluate=surface_fit._dense_evaluate,
    )
    assert ref_projected is not None
    _, ref_positions = ref_projected
    ref_verified = surface_fit._verify_decoded_positions(
        view, ref_positions, surface_fit.TOL_MM
    )
    assert ref_verified is not None
    expected = (ref_verified[0], ref_verified[1], ref_positions)

    surface_fit._bspline_grid_cache.clear()
    grid_calls = 0
    project_calls = 0
    real_grid_samples = surface_fit._grid_samples
    real_bspline_project = surface_fit._bspline_project

    def counting_grid_samples(*args, **kwargs):
        nonlocal grid_calls
        grid_calls += 1
        return real_grid_samples(*args, **kwargs)

    def counting_bspline_project(*args, **kwargs):
        nonlocal project_calls
        project_calls += 1
        return real_bspline_project(*args, **kwargs)

    monkeypatch.setattr(surface_fit, "_grid_samples", counting_grid_samples)
    monkeypatch.setattr(surface_fit, "_bspline_project", counting_bspline_project)

    result = surface_fit._dense_decoded_match(view, points, surface_fit.TOL_MM)
    assert result == expected
    assert list(result[2].keys()) == points
    assert grid_calls == 1
    assert project_calls == len(points)

    # Perturbing one non-probe vertex off the surface must still reject with 1 grid call.
    subset = set(
        surface_fit._representative_subset(points, surface_fit.BSPLINE_DENSE_SUBSET_POINTS)
    )
    non_probe_idx = next(i for i, pt in enumerate(points) if pt not in subset)
    perturbed = list(points)
    px, py, pz = perturbed[non_probe_idx]
    perturbed[non_probe_idx] = (px, py, pz + 0.05)

    grid_calls = 0
    assert surface_fit._dense_decoded_match(view, perturbed, surface_fit.TOL_MM) is None
    assert grid_calls == 1
