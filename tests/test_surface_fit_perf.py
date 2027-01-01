"""Speed / provenance / degenerate-shape guards for the surface fitter (dyn-02).

Synthetic tessellations only, no corpus access: this file is CI-safe.  It
pins the four regressions of the dynamic ticket:

- a single flat strip of four vertices must never be claimed as a
  cylinder (``BUG-CP04B``);
- a co-planar merge of two decoded groups keeps ``provenance="decoded"``
  when their ``stored_normal`` values agree;
- ``33 33`` circle records with a negative radius are accepted by
  magnitude and two coaxial circles promote the exact parameters with
  ``provenance="decoded"``;
- the neighbour-cross seed explosion stays bounded, and a large group is
  LM-refined on a subset while the final residual is verified exactly on
  every vertex (so one outlier is still caught).
"""

from __future__ import annotations

import math
import time

import pytest

from catpart.brep import surface_fit as sf
from catpart.brep.surface_fit import (
    FaceGroup,
    fit_all_faces,
    fit_cylinder_group,
    fit_plane_group,
    fit_torus_group,
)

TOL = 1e-3
SHIFT = (-4682.0, 1234.0, -980.25)


# ---------------------------------------------------------------- helpers


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _norm(a):
    return math.sqrt(_dot(a, a))


def _group(triangles, *, normal=None):
    return FaceGroup(
        face_id=0,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
        stored_normal=normal,
    )


def _cylinder_mesh(*, radius=8.0, height=20.0, center=SHIFT, segments=36):
    """Open cylinder wall along +X, wound outward (a boss)."""

    vertices = []
    for axial in (0.0, height):
        for index in range(segments):
            angle = 2.0 * math.pi * index / segments
            vertices.append(
                (
                    center[0] + axial,
                    center[1] + radius * math.cos(angle),
                    center[2] + radius * math.sin(angle),
                )
            )
    triangles = []
    for index in range(segments):
        following = (index + 1) % segments
        a = index
        b = segments + index
        c = segments + following
        d = following
        triangles.append((a, d, c))
        triangles.append((a, c, b))
    return vertices, triangles


# ------------------------------------------------- (a) degenerate strip


def test_single_strip_of_four_vertices_is_not_a_cylinder():
    radius = 5.0
    angles = (0.0, math.radians(30.0))
    vertices = []
    for axial in (0.0, 10.0):
        for angle in angles:
            vertices.append(
                (
                    SHIFT[0] + axial,
                    SHIFT[1] + radius * math.cos(angle),
                    SHIFT[2] + radius * math.sin(angle),
                )
            )
    # One strip: two triangles over the four corners.
    triangles = ((0, 1, 3), (0, 3, 2))
    group = _group(triangles)
    assert fit_cylinder_group(vertices, group) is None
    # The four points are co-planar, so the honest answer is a plane.
    plane = fit_plane_group(vertices, group)
    assert plane is not None and plane.entity == "PLANE"


# --------------------------------------- (b) merge keeps decoded planes


def test_coplanar_merge_keeps_decoded_stored_normal():
    vertices = [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (20.0, 0.0, 0.0),
        (0.0, 10.0, 0.0),
        (10.0, 10.0, 0.0),
        (20.0, 10.0, 0.0),
    ]
    normal = (0.0, 0.0, 1.0)
    left = FaceGroup(
        face_id=3,
        component_id=0,
        triangles=((0, 1, 4), (0, 4, 3)),
        provenance="record",
        stored_normal=normal,
    )
    right = FaceGroup(
        face_id=3,
        component_id=1,
        triangles=((1, 2, 5), (1, 5, 4)),
        provenance="record",
        stored_normal=normal,
    )
    assert fit_plane_group(vertices, left).provenance == "decoded"
    assert fit_plane_group(vertices, right).provenance == "decoded"

    merged, surfaces = fit_all_faces(vertices, (left, right))
    assert len(merged) == 1
    assert merged[0].provenance == "record-merged"
    assert merged[0].stored_normal == normal
    fitted = surfaces[(merged[0].face_id, merged[0].component_id)]
    assert fitted is not None
    assert fitted.entity == "PLANE"
    assert fitted.provenance == "decoded"
    assert fitted.max_mm <= TOL


# ------------------------------------ (c) negative 33 33 radius + coaxial


def test_negative_circle_radius_and_coaxial_promotion():
    vertices, triangles = _cylinder_mesh()
    group = _group(triangles)
    first = (SHIFT[0] + 4.0, SHIFT[1], SHIFT[2])
    second = (SHIFT[0] + 16.0, SHIFT[1], SHIFT[2])
    circles = (
        {"center": first, "normal": (1.0, 0.0, 0.0), "radius": -8.0},
        {"center": second, "normal": (1.0, 0.0, 0.0), "radius": -8.0},
    )
    surface = fit_cylinder_group(vertices, group, circles=circles)
    assert surface is not None
    assert surface.entity == "CYLINDRICAL_SURFACE"
    assert surface.provenance == "decoded"
    assert surface.curve_confirmed is True
    assert surface.params["radius"] == 8.0
    assert abs(_dot(surface.params["axis"], (1.0, 0.0, 0.0))) >= 1.0 - 1e-9
    # The coaxial pair fixes the origin to the first circle's center.
    assert _norm(_sub(surface.params["origin"], first)) <= 1e-9


# ------------------------------------------- (d) seed-explosion guard


def test_neighbor_cross_seed_explosion_is_bounded():
    vertices, triangles = _cylinder_mesh(segments=48)
    neighbors = []
    for index in range(20):
        angle = 0.37 * index
        neighbors.append(
            (
                math.cos(angle),
                math.sin(angle),
                0.2 * math.cos(0.5 * index),
            )
        )
    start = time.perf_counter()
    surface = fit_cylinder_group(
        vertices, _group(triangles), neighbor_axes=tuple(neighbors)
    )
    elapsed = time.perf_counter() - start
    assert surface is not None
    assert surface.entity == "CYLINDRICAL_SURFACE"
    assert elapsed < 0.5


# ------------------------------- (e) large group: subset LM + exact check


def _large_cylinder(segments=1000):
    return _cylinder_mesh(segments=segments)


def test_two_thousand_vertex_cylinder_fits_fast_and_exactly():
    vertices, triangles = _large_cylinder()
    assert len({point for triangle in triangles for point in triangle}) == 2000
    start = time.perf_counter()
    surface = fit_cylinder_group(vertices, _group(triangles))
    elapsed = time.perf_counter() - start
    assert surface is not None
    assert surface.max_mm <= 1e-12
    assert surface.params["radius"] == pytest.approx(8.0, abs=1e-12)
    assert elapsed < 5.0


def test_single_outlier_beyond_tolerance_is_rejected():
    vertices, triangles = _large_cylinder()
    outlier = 123
    x, y, z = vertices[outlier]
    radial = _sub((x, y, z), (x, SHIFT[1], SHIFT[2]))
    length = _norm(radial)
    vertices = list(vertices)
    vertices[outlier] = tuple(
        coordinate + 5e-3 * component / length
        for coordinate, component in zip((x, y, z), radial)
    )
    # 5e-3 mm off the cylinder is five times the 1e-3 mm tolerance: the
    # exact residual over ALL vertices must still reject the group even
    # though the LM itself only saw the representative subset.
    assert fit_cylinder_group(vertices, _group(triangles)) is None


# ---------------------- (f) ill-conditioned freeform & torus seed pruning


def _freeform_saddle_mesh(rows=18, cols=18):
    """Large wavy freeform patch that fits no analytic quadric."""

    vertices = []
    for i in range(rows):
        u = -10.0 + 20.0 * i / (rows - 1)
        for j in range(cols):
            v = -10.0 + 20.0 * j / (cols - 1)
            z = (
                4.0 * math.sin(0.55 * u) * math.cos(0.55 * v)
                + 2.5 * math.cos(0.35 * u + 0.45 * v)
            )
            vertices.append((SHIFT[0] + u, SHIFT[1] + v, SHIFT[2] + z))
    triangles = []
    for i in range(rows - 1):
        for j in range(cols - 1):
            a = i * cols + j
            b = a + 1
            c = a + cols + 1
            d = a + cols
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def test_torus_fallback_uses_lm_subset_and_prunes_ring_sweep(monkeypatch):
    vertices, triangles = _freeform_saddle_mesh()
    assert len(vertices) > sf.LARGE_GROUP_POINTS
    group = _group(triangles)

    # Bypass _excludes_implicit to simulate a freeform face that slips through
    # the algebraic pre-filter into fit_torus_group's fallback sweeps.
    monkeypatch.setattr(sf, "_excludes_implicit", lambda *_a, **_kw: False)

    varproj_sizes: list[int] = []
    orig_varproj = sf._torus_variable_projection

    def spy_varproj(points, seed_axis, seed_origin):
        varproj_sizes.append(len(points))
        return orig_varproj(points, seed_axis, seed_origin)

    ring_calls = 0
    orig_rings = sf._torus_ring_seeds

    def spy_rings(centered, axis):
        nonlocal ring_calls
        ring_calls += 1
        return orig_rings(centered, axis)

    monkeypatch.setattr(sf, "_torus_variable_projection", spy_varproj)
    monkeypatch.setattr(sf, "_torus_ring_seeds", spy_rings)

    start = time.perf_counter()
    surface = fit_torus_group(vertices, group)
    elapsed = time.perf_counter() - start

    assert surface is None
    # Variable projection must run on lm_points, not full centered.
    assert varproj_sizes
    assert all(size <= sf.LM_SUBSET_POINTS for size in varproj_sizes)
    # Best prior residual is far above tol_mm, so ring-seed sweep is skipped.
    assert ring_calls == 0
    assert elapsed < 2.0


def test_ill_conditioned_freeform_patch_has_bounded_lm_work(monkeypatch):
    # Gently warped near-cylinder freeform patch: exercises analytic LM
    # convergence and oscillation guards without chasing sub-ulp updates.
    rows, cols = 12, 12
    vertices = []
    for i in range(rows):
        angle = 0.05 * i
        for j in range(cols):
            axial = 2.0 * j
            r = 80.0 + 0.05 * math.sin(0.4 * axial) + 0.02 * (i - 5.5) ** 2
            vertices.append(
                (SHIFT[0] + axial, SHIFT[1] + r * math.cos(angle), SHIFT[2] + r * math.sin(angle))
            )
    triangles = []
    for i in range(rows - 1):
        for j in range(cols - 1):
            a = i * cols + j
            b = a + 1
            c = a + cols + 1
            d = a + cols
            triangles.append((a, b, c))
            triangles.append((a, c, d))

    monkeypatch.setattr(sf, "_excludes_implicit", lambda *_a, **_kw: False)
    start = time.perf_counter()
    assert fit_torus_group(vertices, _group(triangles)) is None
    elapsed = time.perf_counter() - start
    assert elapsed < 2.0

