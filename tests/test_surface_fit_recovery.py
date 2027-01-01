"""Targeted recovery paths in the surface fitter (dyn-68).

Two fail-closed recoveries are pinned:

* the B-spline graph frame: when the PCA minimum-variance plane folds a
  *minority* of the triangles, the area-weighted mean normal and the
  Chebyshev max-min-dot normal are tried, and only those that project
  without a fold;
* the torus tube circle: when the ordinary axis-seed path yields no
  acceptable candidate, the normal-offset scan fixes the axis *line* and
  a profiled circle fit seeds the seven-parameter LM.

The positive fixtures are synthetic: a curled sheet whose PCA plane folds
but whose mean normal does not, and a short torus tube arc whose
algebraic circle seed is too biased for the ordinary LM.  The negative
fixtures pin the fail-closed contracts (minority-fold bound, genuinely
self-folding sheets, spindle/horn tori, the Occam winners on the
supported primitives).
"""

from __future__ import annotations

import math

from catpart.brep.exact_types import FaceGroup
from catpart.brep.surface_fit import (
    TOL_MM,
    _bspline_patch_params,
    _plane_geometry,
    _projection_fold_count,
    _unique_points,
    _unfolded_projection_normals,
    fit_bspline_surface_group,
    fit_cylinder_group,
    fit_plane_group,
    fit_sphere_group,
    fit_torus_group,
    refine_face_groups,
)

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _group(triangles: list[Triangle], face_id: int = 0) -> FaceGroup:
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


def _position_triangles(
    vertices: list[Point], triangles: list[Triangle]
) -> list[tuple[Point, Point, Point]]:
    return [(vertices[a], vertices[b], vertices[c]) for a, b, c in triangles]


def _grid_triangles(nx: int, ny: int) -> list[Triangle]:
    triangles: list[Triangle] = []
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            b = a + 1
            c = a + nx + 2
            d = a + nx + 1
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return triangles


def _curled_patch(
    *,
    radius: float = 5.0,
    theta_max_deg: float = 120.0,
    flat: float = 12.0,
    width: float = 6.0,
    nx: int = 18,
    ny: int = 10,
) -> tuple[list[Point], list[Triangle]]:
    """A flat strip whose far edge rolls back over more than a quadrant.

    The flat part dominates the point covariance, so the PCA plane keeps
    the flat normal while the rolled edge turns past 90 degrees from it;
    the area-weighted mean normal leans into the roll and the Chebyshev
    normal covers it.
    """

    theta_max = math.radians(theta_max_deg)
    total = flat + radius * theta_max
    vertices: list[Point] = []
    for j in range(ny + 1):
        y = width * j / ny
        for i in range(nx + 1):
            s = total * i / nx
            if s <= flat:
                x, z = s, 0.0
            else:
                arc = s - flat
                theta = min(arc / radius, theta_max)
                x = flat + radius * math.sin(theta)
                z = radius * (1.0 - math.cos(theta))
                if arc > radius * theta_max:
                    extra = arc - radius * theta_max
                    x += extra * math.cos(theta_max)
                    z += extra * math.sin(theta_max)
            vertices.append((x, y, z))
    return vertices, _grid_triangles(nx, ny)


def _saddle_patch(
    *, nx: int = 16, ny: int = 14, amplitude: float = 2.0, stretch: float = 1.0
) -> tuple[list[Point], list[Triangle]]:
    vertices: list[Point] = []
    for j in range(ny + 1):
        y = 8.0 * j / ny
        for i in range(nx + 1):
            x = 10.0 * i / nx
            z = amplitude * math.sin(math.pi * x / 10.0) * math.sin(
                math.pi * y / 8.0
            )
            vertices.append((x, y, z * stretch))
    return vertices, _grid_triangles(nx, ny)


def _bilinear_saddle(
    *, steps: int = 20
) -> tuple[list[Point], list[Triangle]]:
    xs = [-2.0 + 4.0 * index / steps for index in range(steps + 1)]
    vertices: list[Point] = []
    for y in xs:
        for x in xs:
            vertices.append((x, y, x * y))
    return vertices, _grid_triangles(steps, steps)


def _torus_patch(
    *,
    major: float = 20.0,
    minor: float = 2.0,
    ring_deg: float = 90.0,
    tube_deg: float = 90.0,
    ring_steps: int = 16,
    tube_steps: int = 12,
) -> tuple[list[Point], list[Triangle]]:
    ring = math.radians(ring_deg)
    tube = math.radians(tube_deg)
    vertices: list[Point] = []
    for i in range(ring_steps + 1):
        u = ring * i / ring_steps
        for j in range(tube_steps + 1):
            v = tube * j / tube_steps
            radius = major + minor * math.cos(v)
            vertices.append(
                (radius * math.cos(u), radius * math.sin(u), minor * math.sin(v))
            )
    triangles: list[Triangle] = []
    for i in range(ring_steps):
        for j in range(tube_steps):
            a = i * (tube_steps + 1) + j
            b = a + 1
            c = a + tube_steps + 2
            d = a + tube_steps + 1
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _sphere_mesh(*, radius: float = 25.0, rows: int = 12, columns: int = 32):
    vertices: list[Point] = []
    for i in range(rows + 1):
        latitude = math.pi * i / rows
        for j in range(columns):
            longitude = 2.0 * math.pi * j / columns
            vertices.append(
                (
                    radius * math.sin(latitude) * math.cos(longitude),
                    radius * math.sin(latitude) * math.sin(longitude),
                    radius * math.cos(latitude),
                )
            )
    triangles: list[Triangle] = []
    for i in range(rows):
        for j in range(columns):
            following = (j + 1) % columns
            a = i * columns + j
            b = i * columns + following
            c = (i + 1) * columns + following
            d = (i + 1) * columns + j
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _cylinder_mesh(*, radius: float = 8.0, height: float = 30.0, segments: int = 48):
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


def _plane_mesh(*, size: float = 40.0):
    vertices = [(-size, -size, 0.0), (-size, size, 0.0), (size, size, 0.0), (size, -size, 0.0)]
    return vertices, [(0, 1, 2), (0, 2, 3)]


# ---------------------------------------------------------------------------
# B-spline unfolded projection
# ---------------------------------------------------------------------------


def test_pca_plane_folds_a_minority_while_mean_normal_unfolds() -> None:
    vertices, index_triangles = _curled_patch()
    triangles = _position_triangles(vertices, index_triangles)
    points = _unique_points(triangles)
    pca = _plane_geometry(points, triangles)[0]
    folded = _projection_fold_count(points, triangles, pca)
    assert folded > 0
    # The repair is bounded to a minority fold.
    assert folded * 4 <= len(triangles)
    alternates = _unfolded_projection_normals(triangles, pca)
    assert alternates
    assert any(
        _projection_fold_count(points, triangles, normal) == 0
        for normal in alternates
    )


def test_unfolded_frame_fits_when_the_budget_allows() -> None:
    vertices, index_triangles = _curled_patch()
    triangles = _position_triangles(vertices, index_triangles)
    points = _unique_points(triangles)
    assert _bspline_patch_params(points, triangles, TOL_MM) is None
    loose = _bspline_patch_params(points, triangles, 5.0)
    assert loose is not None
    assert loose[1] <= 5.0


def test_minority_fold_guard_keeps_the_bilinear_saddle_refused() -> None:
    # z = x*y is a perfect graph over +Z, but its PCA plane is in-plane and
    # folds almost half the triangles: the guard must not re-orient it.
    vertices, index_triangles = _bilinear_saddle()
    triangles = _position_triangles(vertices, index_triangles)
    points = _unique_points(triangles)
    pca = _plane_geometry(points, triangles)[0]
    folded = _projection_fold_count(points, triangles, pca)
    assert folded * 4 > len(triangles)
    assert _bspline_patch_params(points, triangles, 5.0) is None


def test_self_folding_roll_is_refused() -> None:
    # A 300 degree roll spans more than a hemisphere of normals; no frame
    # unfolds it and the minority bound refuses the repair outright.
    vertices, index_triangles = _curled_patch(
        radius=5.0, theta_max_deg=300.0, flat=2.0
    )
    triangles = _position_triangles(vertices, index_triangles)
    points = _unique_points(triangles)
    pca = _plane_geometry(points, triangles)[0]
    assert _projection_fold_count(points, triangles, pca) * 4 > len(triangles)
    assert _bspline_patch_params(points, triangles, 5.0) is None


def test_ordinary_bicubic_patch_does_not_touch_the_recovery(monkeypatch) -> None:
    import catpart.brep.surface_fit as fitter

    vertices, index_triangles = _saddle_patch()

    def refuse(*_arguments, **_keywords):
        raise AssertionError("unfolded projection must not run when PCA succeeds")

    monkeypatch.setattr(fitter, "_unfolded_projection_normals", refuse)
    surface = fit_bspline_surface_group(vertices, _group(index_triangles))
    assert surface is not None
    assert surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"


def test_stretched_saddle_keeps_the_minority_bound() -> None:
    # Stretching the saddle in z makes the point covariance pick an
    # in-plane minimum-variance axis (half the triangles fold) ...
    vertices, index_triangles = _saddle_patch(stretch=6.0)
    triangles = _position_triangles(vertices, index_triangles)
    points = _unique_points(triangles)
    assert _projection_fold_count(points, triangles, _plane_geometry(points, triangles)[0]) > 0
    # ... while +Z is still a graph, so the direct graph fit over +Z works
    # but the minority bound keeps the automatic re-orientation off.
    assert _bspline_patch_params(points, triangles, TOL_MM) is None


# ---------------------------------------------------------------------------
# Torus tube-circle seed recovery
# ---------------------------------------------------------------------------


def test_torus_recovery_fits_a_short_tube_arc(monkeypatch) -> None:
    import catpart.brep.surface_fit as fitter

    vertices, index_triangles = _torus_patch(
        major=50.0, minor=2.0, ring_deg=30.0, tube_deg=30.0
    )
    calls: list[int] = []
    original = fitter._torus_tube_circle_seeds

    def counting(*arguments, **keywords):
        calls.append(1)
        return original(*arguments, **keywords)

    monkeypatch.setattr(fitter, "_torus_tube_circle_seeds", counting)
    surface = fit_torus_group(vertices, _group(index_triangles))
    assert calls, "the ordinary path should have failed and triggered recovery"
    assert surface is not None
    assert surface.entity == "TOROIDAL_SURFACE"
    assert abs(float(surface.params["major_radius"]) - 50.0) <= 1e-6
    assert abs(float(surface.params["minor_radius"]) - 2.0) <= 1e-6
    assert surface.max_mm <= TOL_MM


def test_torus_recovery_is_skipped_when_the_ordinary_path_fits(monkeypatch) -> None:
    import catpart.brep.surface_fit as fitter

    vertices, index_triangles = _torus_patch(
        major=20.0, minor=2.0, ring_deg=90.0, tube_deg=90.0
    )

    def refuse(*_arguments, **_keywords):
        raise AssertionError("recovery must not run when the ordinary path fits")

    monkeypatch.setattr(fitter, "_torus_tube_circle_seeds", refuse)
    surface = fit_torus_group(vertices, _group(index_triangles))
    assert surface is not None
    assert surface.entity == "TOROIDAL_SURFACE"


def test_torus_recovery_keeps_the_ring_gate() -> None:
    # A spindle torus (minor > major) must stay refused even through the
    # tube-circle recovery.
    vertices, index_triangles = _torus_patch(
        major=2.0, minor=5.0, ring_deg=90.0, tube_deg=90.0
    )
    assert fit_torus_group(vertices, _group(index_triangles)) is None


def test_torus_recovery_keeps_the_scale_gate() -> None:
    # A tiny arc of a gigantic torus is locally a cylinder; the
    # ``major <= 50 * diagonal`` bound must refuse it.
    vertices, index_triangles = _torus_patch(
        major=200000.0, minor=1.0, ring_deg=1.0, tube_deg=90.0
    )
    assert fit_torus_group(vertices, _group(index_triangles)) is None


# ---------------------------------------------------------------------------
# Occam winners stay where they were
# ---------------------------------------------------------------------------


def test_supported_primitives_keep_their_occam_winners() -> None:
    plane_vertices, plane_triangles = _plane_mesh()
    cylinder_vertices, cylinder_triangles = _cylinder_mesh()
    sphere_vertices, sphere_triangles = _sphere_mesh()
    torus_vertices, torus_triangles = _torus_patch(
        major=40.0, minor=8.0, ring_deg=360.0, tube_deg=360.0,
        ring_steps=48, tube_steps=32,
    )
    assert fit_plane_group(plane_vertices, _group(plane_triangles)) is not None
    assert fit_cylinder_group(cylinder_vertices, _group(cylinder_triangles)) is not None
    assert fit_sphere_group(sphere_vertices, _group(sphere_triangles)) is not None
    assert fit_torus_group(torus_vertices, _group(torus_triangles)) is not None

    offset = len(plane_vertices)
    groups = [_group(plane_triangles, face_id=0)]
    vertices = list(plane_vertices)
    for face_id, (mesh_vertices, mesh_triangles) in enumerate(
        ((cylinder_vertices, cylinder_triangles), (sphere_vertices, sphere_triangles)),
        start=1,
    ):
        groups.append(
            _group(
                [
                    (a + offset, b + offset, c + offset)
                    for a, b, c in mesh_triangles
                ],
                face_id=face_id,
            )
        )
        vertices.extend(mesh_vertices)
        offset += len(mesh_vertices)
    refined, surfaces = refine_face_groups(vertices, groups)
    entities: dict[int, set[str]] = {}
    for group in refined:
        surface = surfaces[(group.face_id, group.component_id)]
        if surface is not None:
            entities.setdefault(group.face_id, set()).add(surface.entity)
    assert entities[0] == {"PLANE"}
    assert entities[1] == {"CYLINDRICAL_SURFACE"}
    # A coarse sphere band can be vertex-exact as a cone; the contract here
    # is that the appended torus recovery never claims it as a torus.
    assert entities[2] & {"SPHERICAL_SURFACE", "CONICAL_SURFACE"}
    assert "TOROIDAL_SURFACE" not in entities[2]
