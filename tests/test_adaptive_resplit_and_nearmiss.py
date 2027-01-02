"""Unit tests for adaptive re-splitting in refine_face_groups and near-miss diagnostics."""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from catpart.brep import surface_fit as sf
from catpart.brep.exact_types import FaceGroup


def _hinge_mesh(angle_deg: float, *, offset_x: float = 0.0) -> tuple[list[tuple[float, float, float]], tuple[tuple[int, int, int], ...]]:
    """Two planar strips meeting along x = offset_x at ``angle_deg``."""
    theta = math.radians(angle_deg)
    vertices: list[tuple[float, float, float]] = []
    # 5 rows in y, 5 columns in x (-10, -5, 0, 5, 10)
    xs = (-10.0, -5.0, 0.0, 5.0, 10.0)
    ys = (0.0, 2.5, 5.0, 7.5, 10.0)
    for y in ys:
        for x in xs:
            if x <= 0.0:
                vertices.append((offset_x + x, y, 0.0))
            else:
                vertices.append((offset_x + x * math.cos(theta), y, x * math.sin(theta)))
    triangles = []
    cols = len(xs)
    for r in range(len(ys) - 1):
        for c in range(cols - 1):
            i0 = r * cols + c
            i1 = i0 + 1
            i2 = i0 + cols
            i3 = i2 + 1
            triangles.append((i0, i1, i3))
            triangles.append((i0, i3, i2))
    return vertices, tuple(triangles)


def _decoded_bspline_patch(
    u_range: tuple[float, float],
    v_range: tuple[float, float],
    z_fn,
) -> SimpleNamespace:
    """Create a synthetic decoded cubic B-spline patch object compatible with surface_fit."""
    u0, u1 = u_range
    v0, v1 = v_range
    us = [u0 + (u1 - u0) * i / 3.0 for i in range(4)]
    vs = [v0 + (v1 - v0) * j / 3.0 for j in range(4)]
    poles = tuple(
        tuple((u, v, float(z_fn(u, v))) for v in vs)
        for u in us
    )
    flat = [p for row in poles for p in row]
    bbox = (
        min(p[0] for p in flat),
        max(p[0] for p in flat),
        min(p[1] for p in flat),
        max(p[1] for p in flat),
        min(p[2] for p in flat),
        max(p[2] for p in flat),
    )
    return SimpleNamespace(
        u_degree=3,
        v_degree=3,
        control_points=poles,
        weights=None,
        u_knots=(u0, u1),
        v_knots=(v0, v1),
        u_multiplicities=(4, 4),
        v_multiplicities=(4, 4),
        u_knot_vector=(u0, u0, u0, u0, u1, u1, u1, u1),
        v_knot_vector=(v0, v0, v0, v0, v1, v1, v1, v1),
        u_domain=(u0, u1),
        v_domain=(v0, v1),
        bbox=bbox,
        source_family="bspline",
        source_offset=0,
    )


def _sample_patch_mesh(
    patch: SimpleNamespace,
    nu: int = 5,
    nv: int = 5,
    z_shift: float = 0.0,
) -> tuple[list[tuple[float, float, float]], tuple[tuple[int, int, int], ...]]:
    view = sf._DecodedView(patch)
    u0, u1 = view.u_domain
    v0, v1 = view.v_domain
    vertices = []
    for i in range(nu):
        u = u0 + (u1 - u0) * i / (nu - 1)
        for j in range(nv):
            v = v0 + (v1 - v0) * j / (nv - 1)
            x, y, z = sf._decoded_evaluate(view, u, v)
            vertices.append((x, y, z + z_shift))
    triangles = []
    for i in range(nu - 1):
        for j in range(nv - 1):
            a = i * nv + j
            b = a + 1
            c = a + nv
            d = c + 1
            triangles.append((a, b, d))
            triangles.append((a, d, c))
    return vertices, tuple(triangles)


def test_adaptive_resplit_recovers_shallow_crease_without_altering_fitted_group() -> None:
    """A 6-degree shallow crease (< 15 deg) is split and fitted; already-fitted group stays untouched."""
    hinge_verts, hinge_tris = _hinge_mesh(6.0)
    # Add an independent already-fitted planar quad far away.
    base_idx = len(hinge_verts)
    plane_verts = [
        (50.0, 0.0, 0.0),
        (60.0, 0.0, 0.0),
        (60.0, 10.0, 0.0),
        (50.0, 10.0, 0.0),
    ]
    vertices = hinge_verts + plane_verts
    plane_group = FaceGroup(
        face_id=1,
        component_id=0,
        triangles=((base_idx, base_idx + 1, base_idx + 2), (base_idx, base_idx + 2, base_idx + 3)),
        provenance="record",
    )
    hinge_group = FaceGroup(
        face_id=2,
        component_id=0,
        triangles=hinge_tris,
        provenance="record",
    )

    # Default 15-degree pass leaves the 6-degree hinge unfitted.
    default_groups, default_fitted = sf.refine_face_groups(
        vertices, (plane_group, hinge_group), rule1_only=True
    )
    assert default_fitted[(1, 0)] is not None
    assert default_fitted[(2, 0)] is None

    # Adaptive re-split recovers both planes of the 6-degree crease and keeps face 1 identical.
    adapt_groups, adapt_fitted = sf.refine_face_groups(
        vertices, (plane_group, hinge_group), rule1_only=True, adaptive_resplit=True
    )
    assert len(adapt_groups) == 3
    assert all(surface is not None for surface in adapt_fitted.values())
    assert adapt_fitted[(1, 0)] == default_fitted[(1, 0)]
    hinge_subgroups = [g for g in adapt_groups if g.face_id == 2]
    assert len(hinge_subgroups) == 2
    assert {g.provenance for g in hinge_subgroups} == {"record-subsplit"}


def test_adaptive_resplit_remerges_oversplit_sibling_groups() -> None:
    """Two over-split unfitted sibling fragments of one face_id re-merge and fit a torus."""
    major_r, minor_r = 10.0, 3.0

    def torus_pt(u_deg: float, v_deg: float) -> tuple[float, float, float]:
        u, v = math.radians(u_deg), math.radians(v_deg)
        rho = major_r + minor_r * math.cos(v)
        return (rho * math.cos(u), rho * math.sin(u), minor_r * math.sin(v))

    verts: list[tuple[float, float, float]] = []
    tris_a: list[tuple[int, int, int]] = []
    tris_b: list[tuple[int, int, int]] = []
    for u_vals, out in (((0.0, 6.0, 12.0), tris_a), ((60.0, 66.0, 72.0), tris_b)):
        base = len(verts)
        for u in u_vals:
            for v in (0.0, 12.0, 24.0):
                verts.append(torus_pt(u, v))
        for i in range(2):
            for j in range(2):
                a = base + i * 3 + j
                out.append((a, a + 1, a + 4))
                out.append((a, a + 4, a + 3))
    frag_a = FaceGroup(
        face_id=9,
        component_id=0,
        triangles=tuple(tris_a),
        provenance="record-subsplit",
    )
    frag_b = FaceGroup(
        face_id=9,
        component_id=1,
        triangles=tuple(tris_b),
        provenance="record-subsplit",
    )

    default_groups, default_fitted = sf.refine_face_groups(
        verts,
        (frag_a, frag_b),
        rule1_only=True,
        merge_cosurface=False,
    )
    assert all(surface is None for surface in default_fitted.values())

    adapt_groups, adapt_fitted = sf.refine_face_groups(
        verts,
        (frag_a, frag_b),
        rule1_only=True,
        merge_cosurface=False,
        adaptive_resplit=True,
    )
    assert len(adapt_groups) == 1
    assert adapt_groups[0].provenance == "record-merged"
    surface = adapt_fitted[(adapt_groups[0].face_id, adapt_groups[0].component_id)]
    assert surface is not None
    assert surface.entity == "TOROIDAL_SURFACE"


def test_adaptive_resplit_decoded_guided_partition() -> None:
    """A single group spanning two smooth decoded patches is partitioned via decoded surfaces."""
    patch_left = _decoded_bspline_patch((0.0, 10.0), (0.0, 10.0), lambda u, v: 0.01 * u * v)
    patch_right = _decoded_bspline_patch((10.0, 20.0), (0.0, 10.0), lambda u, v: 0.01 * (20.0 - u) * v)
    v_left, t_left = _sample_patch_mesh(patch_left, nu=4, nv=4)
    v_right, t_right = _sample_patch_mesh(patch_right, nu=4, nv=4)
    offset = len(v_left)
    verts = v_left + v_right
    combined_tris = t_left + tuple((a + offset, b + offset, c + offset) for a, b, c in t_right)
    mixed = FaceGroup(face_id=5, component_id=0, triangles=combined_tris, provenance="record")

    adapt_groups, adapt_fitted = sf.refine_face_groups(
        verts,
        (mixed,),
        decoded_surfaces=(patch_left, patch_right),
        rule1_only=True,
        merge_cosurface=False,
        adaptive_resplit=True,
    )
    assert len(adapt_groups) == 2
    assert all(surface is not None for surface in adapt_fitted.values())
    assert all(s.entity == "B_SPLINE_SURFACE_WITH_KNOTS" for s in adapt_fitted.values() if s)


def test_decoded_guided_partition_skips_patches_too_far_to_hold_a_vertex(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A vertex outside a patch's control-point box is never projected on it."""
    patch_left = _decoded_bspline_patch((0.0, 10.0), (0.0, 10.0), lambda u, v: 0.01 * u * v)
    patch_right = _decoded_bspline_patch((10.0, 20.0), (0.0, 10.0), lambda u, v: 0.01 * (20.0 - u) * v)
    v_left, t_left = _sample_patch_mesh(patch_left, nu=4, nv=4)
    v_right, t_right = _sample_patch_mesh(patch_right, nu=4, nv=4)
    offset = len(v_left)
    triangles = t_left + tuple((a + offset, b + offset, c + offset) for a, b, c in t_right)
    mixed = FaceGroup(face_id=5, component_id=0, triangles=triangles, provenance="record")
    real = sf.surface_nearest
    seen: list[tuple[float, float]] = []

    def spy(params, point, **kwargs):
        low = params["control_points"][0][0][0]
        high = params["control_points"][-1][0][0]
        seen.append((max(low - point[0], point[0] - high), point[0]))
        return real(params, point, **kwargs)

    monkeypatch.setattr(sf, "surface_nearest", spy)
    found = sf._decoded_guided_partition(
        v_left + v_right, mixed, (patch_left, patch_right), 1e-3, [1], None
    )
    assert found is not None
    assert [len(group.triangles) for group in found[0]] == [len(t_left), len(t_right)]
    assert seen
    assert max(outside for outside, _x in seen) <= 2e-3


def test_match_decoded_bspline_distinguishes_nearmiss_and_projection_miss(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Near-miss (5 um) logs diagnostics without bypassing 1 um gate; projection miss recovers."""
    patch = _decoded_bspline_patch((0.0, 10.0), (0.0, 10.0), lambda u, v: 0.02 * u * v)

    # 1. Exact mesh -> matched
    exact_v, exact_t = _sample_patch_mesh(patch, nu=4, nv=4, z_shift=0.0)
    exact_group = FaceGroup(face_id=1, component_id=0, triangles=exact_t, provenance="record")
    diag_exact: list[sf.DecodedMatchDiagnostic] = []
    matched = sf.match_decoded_bspline_group(
        exact_v, exact_group, (patch,), diagnostics=diag_exact
    )
    assert matched is not None
    assert len(diag_exact) == 1
    assert diag_exact[0].classification == "matched"
    assert diag_exact[0].dense_max_mm is not None and diag_exact[0].dense_max_mm <= 1e-3

    # 2. True near-miss (5 um, inside the 2.9-11 um CAASDD/RunCam band) -> refused (None) + near_miss
    near_v, near_t = _sample_patch_mesh(patch, nu=4, nv=4, z_shift=5e-3)
    near_group = FaceGroup(face_id=2, component_id=0, triangles=near_t, provenance="record")
    diag_near: list[sf.DecodedMatchDiagnostic] = []
    refused = sf.match_decoded_bspline_group(
        near_v, near_group, (patch,), diagnostics=diag_near
    )
    assert refused is None  # Rule 3 1 um gate is never bypassed
    assert len(diag_near) == 1
    assert diag_near[0].classification == "near_miss"
    assert diag_near[0].dense_max_mm is not None
    assert 1e-3 < diag_near[0].dense_max_mm <= sf.NEAR_MISS_MAX_MM
    assert diag_near[0].estimated_chord_sag_mm is not None
    assert diag_near[0].max_edge_mm > 0.0

    # 3. Coarse projection miss recovered by dense retry -> returns FaceSurface + projection_miss_recovered
    real_project = sf._project_decoded_points

    def miss_coarse_only(*args, **kwargs):
        if kwargs.get("coarse_grid") == sf.BSPLINE_COARSE_GRID:
            distances, positions = real_project(*args, **kwargs)
            return [0.05 for _ in distances], {
                pt: (0.0, 0.0) for pt in positions
            }
        return real_project(*args, **kwargs)

    monkeypatch.setattr(sf, "_project_decoded_points", miss_coarse_only)
    diag_recovered: list[sf.DecodedMatchDiagnostic] = []
    recovered = sf.match_decoded_bspline_group(
        exact_v, exact_group, (patch,), diagnostics=diag_recovered
    )
    assert recovered is not None
    assert len(diag_recovered) == 1
    assert diag_recovered[0].classification == "projection_miss_recovered"
    assert diag_recovered[0].coarse_max_mm is not None and diag_recovered[0].coarse_max_mm > 1e-3
    assert diag_recovered[0].dense_max_mm is not None and diag_recovered[0].dense_max_mm <= 1e-3


def test_emit_from_groups_defaults_adaptive_resplit_off() -> None:
    """_emit_from_groups defaults to adaptive_resplit=False so primary roads stay unchanged."""
    import inspect

    from scripts.triage import exact_step_emitter as emitter

    sig = inspect.signature(emitter._emit_from_groups)
    assert sig.parameters["adaptive_resplit"].default is False

