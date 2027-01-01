"""Unit tests for mesh-road shrinkage fixes and stored-solid fidelity fallback.

Covers:
1. Area-weighted plane offsets in ``_plane_geometry`` / ``fit_plane_group``,
   unweighted fallback for zero-area inputs, and the
   ``PLANE_AREA_WEIGHTED_OFFSET`` A/B switch.
2. Tightened planar co-surface merge guard in ``_merge_compatible`` /
   ``_merge_groups`` and the ``PLANE_MERGE_GUARD`` A/B switch.
3. Fail-closed post-build vertex-distance check in ``exact_solid`` and the
   ``POST_BUILD_VERTEX_DIST_CHECK`` A/B switch.
4. Routing flagged mesh-road outputs in ``emit_exact_step`` to
   ``stored_solid_step`` with structured fallback metadata distinguishing
   mesh-fidelity fallbacks from topology refusals, plus the emitter A/B arms.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from catpart.brep import exact_solid, surface_fit
from catpart.brep.exact_types import ExactStepExport, FaceGroup, FaceSurface

REPO_ROOT = Path(__file__).resolve().parents[1]
EMITTER_SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_emitter.py"

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _load_emitter():
    spec = importlib.util.spec_from_file_location("exact_step_emitter", EMITTER_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["exact_step_emitter"] = module
    spec.loader.exec_module(module)
    return module


ese = _load_emitter()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _small_face_with_dense_micro_feature(
    *,
    outer_size: float = 2.0,
    micro_size: float = 0.01,
    inward_shift: float = -8e-4,
    micro_grid: int = 5,
) -> tuple[list[Point], FaceGroup]:
    """A 2x2 mm outer face at z=0 with a dense micro-feature shifted inward."""
    # Large outer quad split into two triangles at z = 0.0 (area = 4.0 mm^2).
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (outer_size, 0.0, 0.0),
        (outer_size, outer_size, 0.0),
        (0.0, outer_size, 0.0),
    ]
    triangles: list[Triangle] = [(0, 1, 2), (0, 2, 3)]

    # Dense micro-feature patch centered on the outer face at z = inward_shift
    # (area = 1e-4 mm^2, 36 vertices).
    base = len(vertices)
    step = micro_size / micro_grid
    offset_xy = 0.5 * (outer_size - micro_size)
    for iy in range(micro_grid + 1):
        for ix in range(micro_grid + 1):
            vertices.append(
                (offset_xy + ix * step, offset_xy + iy * step, inward_shift)
            )
    stride = micro_grid + 1
    for iy in range(micro_grid):
        for ix in range(micro_grid):
            a = base + iy * stride + ix
            b = a + 1
            c = a + stride + 1
            d = a + stride
            triangles.append((a, b, c))
            triangles.append((a, c, d))

    group = FaceGroup(
        face_id=0,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
        stored_normal=(0.0, 0.0, 1.0),
    )
    return vertices, group


def _two_parallel_planar_groups(
    gap_mm: float,
) -> tuple[list[Point], tuple[FaceGroup, FaceGroup]]:
    """Two adjacent planar quads sharing a border, parallel and offset by gap_mm.

    A tiny vertical bridge triangle is avoided by sharing two edge vertices
    along x=1 while offsetting the second quad's remaining vertices or by
    using a shared edge at the step boundary so adjacency is established.
    """
    # Left quad on z = 0.0: x in [0, 1], y in [0, 1]
    # Right quad on z = gap_mm: x in [1, 2], y in [0, 1]
    # To make them adjacent in the face graph while keeping each group strictly
    # planar at its own z level, share edge (1, 2) only via a separate test;
    # here we test both _merge_compatible directly and refine_face_groups with
    # a shared seam edge.
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),  # 0
        (1.0, 0.0, 0.0),  # 1
        (1.0, 1.0, 0.0),  # 2
        (0.0, 1.0, 0.0),  # 3
        (2.0, 0.0, gap_mm),  # 4
        (2.0, 1.0, gap_mm),  # 5
        (1.0, 0.0, gap_mm),  # 6
        (1.0, 1.0, gap_mm),  # 7
    ]
    # Share edge (1, 2) on a tiny bridge triangle only if needed, OR put both
    # quads sharing (1, 2) tilted? Better: place right quad at z = gap_mm and
    # include a shared edge (1, 2) with tiny right-side triangles at z = gap_mm:
    # actually, to keep BOTH groups strictly flat (max_mm = 0) at z=0 and
    # z=gap_mm, their vertices must have constant z=0 and z=gap_mm respectively.
    # For refine_face_groups adjacency, two groups are adjacent iff they share
    # an undirected edge, so if they share an edge they share its two vertices.
    # We therefore test:
    #   - _merge_compatible on two strictly parallel planes at z=0 and z=gap_mm
    #   - refine_face_groups on two adjacent groups whose planes sit at z=0
    #     and z=gap_mm (large flat areas + shared seam).
    left = FaceGroup(
        face_id=0,
        component_id=0,
        triangles=((0, 1, 2), (0, 2, 3)),
        provenance="record",
    )
    right = FaceGroup(
        face_id=1,
        component_id=0,
        triangles=((6, 4, 5), (6, 5, 7)),
        provenance="record",
    )
    return vertices, (left, right)


def _adjacent_stepped_planar_groups(
    gap_mm: float,
) -> tuple[list[Point], tuple[FaceGroup, FaceGroup]]:
    """Two edge-adjacent planar groups with planes separated by ~gap_mm."""
    # Left face: large flat region at z=0 (x in [-10, 0], y in [0, 10])
    # Right face: large flat region at z=gap_mm (x in [0.001, 10], y in [0, 10])
    # Both share the seam vertices at x=0, z=0 (tiny sliver area on right so
    # right's area-weighted plane stays at z=gap_mm while sharing edge (1, 2)).
    vertices: list[Point] = [
        (-10.0, 0.0, 0.0),  # 0
        (0.0, 0.0, 0.0),  # 1 (shared)
        (0.0, 10.0, 0.0),  # 2 (shared)
        (-10.0, 10.0, 0.0),  # 3
        (0.01, 0.0, gap_mm),  # 4
        (0.01, 10.0, gap_mm),  # 5
        (10.0, 0.0, gap_mm),  # 6
        (10.0, 10.0, gap_mm),  # 7
    ]
    left = FaceGroup(
        face_id=0,
        component_id=0,
        triangles=((0, 1, 2), (0, 2, 3)),
        provenance="record",
    )
    right = FaceGroup(
        face_id=1,
        component_id=0,
        triangles=(
            (1, 4, 5),
            (1, 5, 2),
            (4, 6, 7),
            (4, 7, 5),
        ),
        provenance="record",
    )
    return vertices, (left, right)


def _box(
    size: float = 10.0,
) -> tuple[list[Point], list[Triangle], list[FaceGroup], dict[int, FaceSurface]]:
    """Closed planar box with exact outward-oriented faces and surfaces."""
    s = size
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),  # 0
        (s, 0.0, 0.0),  # 1
        (s, s, 0.0),  # 2
        (0.0, s, 0.0),  # 3
        (0.0, 0.0, s),  # 4
        (s, 0.0, s),  # 5
        (s, s, s),  # 6
        (0.0, s, s),  # 7
    ]
    quads = [
        ((0, 3, 2, 1), (0.0, 0.0, -1.0), (0.0, 0.0, 0.0)),
        ((4, 5, 6, 7), (0.0, 0.0, 1.0), (0.0, 0.0, s)),
        ((0, 1, 5, 4), (0.0, -1.0, 0.0), (0.0, 0.0, 0.0)),
        ((1, 2, 6, 5), (1.0, 0.0, 0.0), (s, 0.0, 0.0)),
        ((2, 3, 7, 6), (0.0, 1.0, 0.0), (0.0, s, 0.0)),
        ((3, 0, 4, 7), (-1.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
    ]
    groups: list[FaceGroup] = []
    triangles: list[Triangle] = []
    surfaces: dict[int, FaceSurface] = {}
    for face_id, (quad, normal, origin) in enumerate(quads):
        tris = ((quad[0], quad[1], quad[2]), (quad[0], quad[2], quad[3]))
        triangles.extend(tris)
        groups.append(
            FaceGroup(
                face_id=face_id,
                component_id=0,
                triangles=tris,
                provenance="record",
            )
        )
        surfaces[face_id] = FaceSurface(
            entity="PLANE",
            params={"origin": origin, "normal": normal},
            same_sense=True,
            provenance="decoded",
            rms_mm=0.0,
            max_mm=0.0,
        )
    return vertices, triangles, groups, surfaces


# ---------------------------------------------------------------------------
# Requirement 1: Area-weighted plane offset + zero-area fallback + A/B switch
# ---------------------------------------------------------------------------


def test_area_weighted_plane_offset_preserves_outer_plane(monkeypatch) -> None:
    vertices, group = _small_face_with_dense_micro_feature(inward_shift=-8e-4)
    group_no_normal = FaceGroup(
        face_id=group.face_id,
        component_id=group.component_id,
        triangles=group.triangles,
        provenance=group.provenance,
        stored_normal=None,
    )
    vertices_dec, group_dec = _small_face_with_dense_micro_feature(inward_shift=-8e-5)

    monkeypatch.setattr(surface_fit, "PLANE_AREA_WEIGHTED_OFFSET", True)
    fitted_aw = surface_fit.fit_plane_group(vertices, group_no_normal)
    decoded_aw = surface_fit.fit_plane_group(vertices_dec, group_dec)
    assert fitted_aw is not None and fitted_aw.provenance == "fitted"
    assert decoded_aw is not None and decoded_aw.provenance == "decoded"
    # Outer plane sits at z = 0.0; area-weighted offset stays within 1e-6 mm.
    assert abs(fitted_aw.params["origin"][2]) < 1e-6
    assert abs(decoded_aw.params["origin"][2]) < 1e-6

    # A/B switch off restores unweighted vertex mean (pulled inward by dense micro-feature).
    monkeypatch.setattr(surface_fit, "PLANE_AREA_WEIGHTED_OFFSET", False)
    fitted_uw = surface_fit.fit_plane_group(vertices, group_no_normal)
    decoded_uw = surface_fit.fit_plane_group(vertices_dec, group_dec)
    assert fitted_uw is not None
    assert decoded_uw is not None
    assert fitted_uw.params["origin"][2] < -5e-4
    assert decoded_uw.params["origin"][2] < -5e-5


def test_plane_geometry_invariant_to_area_weighted_switch(monkeypatch) -> None:
    """_plane_geometry keeps main's exact PCA normal and flatness residual."""
    vertices, group = _small_face_with_dense_micro_feature(inward_shift=-8e-4)
    triangles, _refs = surface_fit._group_triangles(vertices, group)
    points = surface_fit._unique_points(triangles)

    monkeypatch.setattr(surface_fit, "PLANE_AREA_WEIGHTED_OFFSET", False)
    geom_off = surface_fit._plane_geometry(points, triangles)
    monkeypatch.setattr(surface_fit, "PLANE_AREA_WEIGHTED_OFFSET", True)
    geom_on = surface_fit._plane_geometry(points, triangles)
    assert geom_off is not None and geom_on == geom_off


def test_fit_plane_group_zero_area_and_budget_fallback(monkeypatch) -> None:
    monkeypatch.setattr(surface_fit, "PLANE_AREA_WEIGHTED_OFFSET", True)
    # 1. Zero-area triangles fall back to unweighted vertex mean.
    points: list[Point] = [
        (0.0, 0.0, 1.0),
        (2.0, 0.0, 1.0),
        (0.0, 2.0, 1.0),
        (1.0, 1.0, 1.0004),
    ]
    zero_area_group = FaceGroup(
        face_id=0,
        component_id=0,
        triangles=((0, 0, 1), (2, 2, 3)),
        provenance="record",
    )
    surface = surface_fit.fit_plane_group(points, zero_area_group)
    assert surface is not None
    # Expected unweighted mean z = (1.0 + 1.0 + 1.0 + 1.0004) / 4 = 1.0001
    assert abs(surface.params["origin"][2]) == pytest.approx(1.0001, abs=1e-6)

    # 2. When area-weighted offset would exceed tol_mm (1e-3) while unweighted
    #    stays within tol_mm, fit_plane_group falls back to unweighted instead
    #    of rejecting the plane.
    bal_verts: list[Point] = [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (10.0, 10.0, 0.0),
        (0.0, 10.0, 0.0),
        (4.995, 4.995, -1.2e-3),
        (5.005, 4.995, -1.2e-3),
        (5.005, 5.005, -1.2e-3),
        (4.995, 5.005, -1.2e-3),
    ]
    bal_group = FaceGroup(
        face_id=1,
        component_id=0,
        triangles=((0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7)),
        provenance="record",
        stored_normal=(0.0, 0.0, 1.0),
    )
    fitted_bal = surface_fit.fit_plane_group(bal_verts, bal_group, tol_mm=1e-3)
    assert fitted_bal is not None
    assert fitted_bal.max_mm == pytest.approx(6e-4, abs=1e-6)
    assert fitted_bal.params["origin"][2] == pytest.approx(-6e-4, abs=1e-6)

    # 3. Same fallback preserves provenance="decoded" when area-weighted offset
    #    would exceed STORED_NORMAL_ABS (1e-4) while unweighted stays within it.
    dec_verts: list[Point] = [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (10.0, 10.0, 0.0),
        (0.0, 10.0, 0.0),
        (4.995, 4.995, -1.5e-4),
        (5.005, 4.995, -1.5e-4),
        (5.005, 5.005, -1.5e-4),
        (4.995, 5.005, -1.5e-4),
    ]
    dec_group = FaceGroup(
        face_id=2,
        component_id=0,
        triangles=((0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7)),
        provenance="record",
        stored_normal=(0.0, 0.0, 1.0),
    )
    decoded_bal = surface_fit.fit_plane_group(dec_verts, dec_group, tol_mm=1e-3)
    assert decoded_bal is not None
    assert decoded_bal.provenance == "decoded"
    assert decoded_bal.max_mm == pytest.approx(7.5e-5, abs=1e-7)


# ---------------------------------------------------------------------------
# Requirement 2: Tightened planar merge guard + A/B switch
# ---------------------------------------------------------------------------


def test_plane_merge_guard_keeps_1um_parallel_planes_separate(monkeypatch) -> None:
    plane_a = FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )
    plane_b = FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 1e-3), "normal": (0.0, 0.0, 1.0)},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )
    plane_coplanar = FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 1e-6), "normal": (0.0, 0.0, 1.0)},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=1e-6,
    )
    plane_coplanar_noisy = FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 1e-6), "normal": (0.0, 0.0, 1.0)},
        same_sense=True,
        provenance="fitted",
        rms_mm=2e-4,
        max_mm=7e-4,
    )

    monkeypatch.setattr(surface_fit, "PLANE_MERGE_GUARD", True)
    assert surface_fit._merge_compatible(plane_a, plane_b) is False
    assert surface_fit._merge_compatible(plane_a, plane_coplanar) is True
    assert surface_fit._merge_compatible(plane_a, plane_coplanar_noisy) is True

    monkeypatch.setattr(surface_fit, "PLANE_MERGE_GUARD", False)
    assert surface_fit._merge_compatible(plane_a, plane_b) is True


def test_refine_face_groups_merge_guard_toggle(monkeypatch) -> None:
    vertices, groups = _adjacent_stepped_planar_groups(gap_mm=1e-3)

    monkeypatch.setattr(surface_fit, "PLANE_MERGE_GUARD", True)
    kept, _surfaces = surface_fit.refine_face_groups(
        vertices, groups, merge_cosurface=True
    )
    assert len(kept) == 2

    monkeypatch.setattr(surface_fit, "PLANE_MERGE_GUARD", False)
    merged, _surfaces = surface_fit.refine_face_groups(
        vertices, groups, merge_cosurface=True
    )
    assert len(merged) == 1
    assert merged[0].provenance == "record-merged"


def test_refine_face_groups_still_merges_coplanar_planes_under_guard(
    monkeypatch,
) -> None:
    vertices, groups = _adjacent_stepped_planar_groups(gap_mm=1e-6)

    monkeypatch.setattr(surface_fit, "PLANE_MERGE_GUARD", True)
    merged, _surfaces = surface_fit.refine_face_groups(
        vertices, groups, merge_cosurface=True
    )
    assert len(merged) == 1
    assert merged[0].provenance == "record-merged"


# ---------------------------------------------------------------------------
# Requirement 3: Post-build vertex-distance check in exact_solid + A/B switch
# ---------------------------------------------------------------------------


def test_post_build_vertex_distance_check_flags_face_distance_exceeded(
    monkeypatch,
) -> None:
    # Case 1: Interior face vertex displaced 1.4e-3 mm off its emitted plane
    # (genuine Rule 3 vertex-to-face violation).
    vertices, _triangles, groups, surfaces = _box(size=10.0)
    center_idx = len(vertices)
    vertices.append((5.0, 5.0, 1.4e-3))
    groups[0] = FaceGroup(
        face_id=0,
        component_id=0,
        triangles=(
            (0, 3, center_idx),
            (3, 2, center_idx),
            (2, 1, center_idx),
            (1, 0, center_idx),
        ),
        provenance="record",
    )

    monkeypatch.setattr(exact_solid, "POST_BUILD_VERTEX_DIST_CHECK", True)
    flagged = exact_solid.render_exact_solid_step(vertices, groups, surfaces)
    assert flagged.refusal == "vertex-distance-exceeded"
    assert flagged.step_text == ""
    assert flagged.faces == ()
    assert flagged.metadata["refusal_kind"] == "mesh-fidelity"
    assert flagged.metadata["fallback_reason"] == "vertex-distance-exceeded"
    assert flagged.metadata["max_vertex_dist_mm"] == pytest.approx(1.4e-3, abs=1e-6)
    assert flagged.metadata["worst_vertex_id"] == center_idx
    assert flagged.metadata["worst_face_id"] == 0
    assert (
        flagged.metadata["vertex_dist_limit_mm"]
        == exact_solid.POST_BUILD_MAX_VERTEX_DIST_MM
    )

    monkeypatch.setattr(exact_solid, "POST_BUILD_VERTEX_DIST_CHECK", False)
    unflagged = exact_solid.render_exact_solid_step(vertices, groups, surfaces)
    assert unflagged.refusal is None
    assert unflagged.step_text

    # Case 2: Corner vertex displaced 1.1e-3 mm from all three incident planes
    # (within CORNER_REFIT_TOLERANCE_MM=2e-3 since sqrt(3)*1.1e-3 ~ 1.905e-3,
    # but every incident face is > 1e-3 mm away).
    c_vertices, _c_tris, c_groups, c_surfaces = _box(size=1000.0)
    c_vertices[0] = (1.1e-3, 1.1e-3, 1.1e-3)
    monkeypatch.setattr(exact_solid, "POST_BUILD_VERTEX_DIST_CHECK", True)
    c_flagged = exact_solid.render_exact_solid_step(c_vertices, c_groups, c_surfaces)
    assert c_flagged.refusal == "vertex-distance-exceeded"
    assert c_flagged.metadata["max_vertex_dist_mm"] == pytest.approx(1.1e-3, abs=1e-6)
    assert c_flagged.metadata["worst_vertex_id"] == 0


def test_post_build_vertex_distance_check_preserves_adr0007_corner_shift(
    monkeypatch,
) -> None:
    monkeypatch.setattr(exact_solid, "POST_BUILD_VERTEX_DIST_CHECK", True)

    # Reproduction 1: 1000 mm box with vertex 0 moved by (0.0014, 0, 0) mm.
    # Vertex 0 still lies on the z=0 and y=0 emitted faces (distance 0.0 mm),
    # and the 1.4e-3 mm corner shift is within ADR-0007's 2e-3 mm limit.
    vertices_a, _tris_a, groups_a, surfaces_a = _box(size=1000.0)
    vertices_a[0] = (0.0014, 0.0, 0.0)
    export_a = exact_solid.render_exact_solid_step(vertices_a, groups_a, surfaces_a)
    assert export_a.refusal is None
    assert export_a.step_text

    # Reproduction 2: 1000 mm box with vertex 0 moved by (0.0009, 0.0009, 0.0009) mm.
    # Distance to each incident face is 0.0009 mm <= 1e-3 mm, while the
    # Euclidean corner shift is sqrt(3)*0.0009 ~ 1.559e-3 mm <= 2e-3 mm.
    vertices_b, _tris_b, groups_b, surfaces_b = _box(size=1000.0)
    vertices_b[0] = (0.0009, 0.0009, 0.0009)
    export_b = exact_solid.render_exact_solid_step(vertices_b, groups_b, surfaces_b)
    assert export_b.refusal is None
    assert export_b.step_text


def test_post_build_vertex_distance_check_allows_clean_box(monkeypatch) -> None:
    vertices, _triangles, groups, surfaces = _box(size=10.0)
    monkeypatch.setattr(exact_solid, "POST_BUILD_VERTEX_DIST_CHECK", True)
    export = exact_solid.render_exact_solid_step(vertices, groups, surfaces)
    assert export.refusal is None
    assert export.step_text


def test_shell_max_vertex_distance_reuses_validated_curved_cache(monkeypatch) -> None:
    """_shell_max_vertex_distance reuses _validate_surface_fit curved results."""
    points = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
    ]
    curved_group = exact_solid.ShellFaceGroup(
        group=0,
        face_id=0,
        provenance="decoded",
        triangles=((0, 1, 2),),
    )
    bspline_surface = FaceSurface(
        entity="B_SPLINE_SURFACE_WITH_KNOTS",
        params={
            "u_degree": 1,
            "v_degree": 1,
            "u_knots": (0.0, 1.0),
            "v_knots": (0.0, 1.0),
            "u_multiplicities": (2, 2),
            "v_multiplicities": (2, 2),
            "control_points": (
                ((0.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
                ((1.0, 0.0, 0.0), (1.0, 1.0, 0.0)),
            ),
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )

    def _boom(*_args, **_kwargs):
        raise AssertionError("should not recompute cached curved-surface distances")

    monkeypatch.setattr(exact_solid, "_bspline_signed_distance_gradient", _boom)
    monkeypatch.setattr(exact_solid, "_surface_distance", _boom)

    # Case 1: worst <= limit -> per_vertex is None, cache satisfies every vertex.
    max_ok, worst_v_ok, worst_f_ok = exact_solid._shell_max_vertex_distance(
        points,
        [curved_group],
        {0: bspline_surface},
        validated_curved={id(curved_group): (2.5e-4, None)},
    )
    assert max_ok == pytest.approx(2.5e-4)
    assert worst_v_ok == 0
    assert worst_f_ok == 0

    # Case 2: worst > limit -> per_vertex exact map is reused without recomputing.
    max_bad, worst_v_bad, worst_f_bad = exact_solid._shell_max_vertex_distance(
        points,
        [curved_group],
        {0: bspline_surface},
        validated_curved={id(curved_group): (1.3e-3, {0: 1e-4, 1: 1.3e-3, 2: 2e-4})},
    )
    assert max_bad == pytest.approx(1.3e-3)
    assert worst_v_bad == 1
    assert worst_f_bad == 0


# ---------------------------------------------------------------------------
# Requirement 3 & 4: Emitter fallback to stored_solid_step + metadata
# ---------------------------------------------------------------------------


def _part_file(tmp_path: Path) -> Path:
    part = tmp_path / "part.CATPart"
    part.write_bytes(b"\0" * 32)
    return part


def test_emit_exact_step_routes_vertex_dist_refusal_to_stored_solid(
    tmp_path: Path, monkeypatch
) -> None:
    vertices, triangles, groups, _surfaces = _box(size=10.0)
    monkeypatch.setattr(
        ese,
        "export_mesh_with_faces",
        lambda _data: ({"schema_version": 1}, vertices, triangles, groups),
    )

    # Simulate mesh road tripping the 1e-3 mm vertex-distance pre-check.
    mesh_refusal = exact_solid._refused(
        "vertex-distance-exceeded",
        "solid[0] outer shell vertex distance 0.00139 mm exceeds 0.001 mm",
        extra_metadata={
            "refusal_kind": "mesh-fidelity",
            "fallback_reason": "vertex-distance-exceeded",
            "max_vertex_dist_mm": 0.00139,
            "vertex_dist_limit_mm": 1e-3,
        },
    )
    monkeypatch.setattr(
        ese.exact_solid,
        "render_exact_solid_step",
        lambda *_args, **_kwargs: mesh_refusal,
    )

    stored_calls: list[int] = []
    fake_stored = ExactStepExport(
        step_text="ISO-10303-21;\nEND-ISO-10303-21;\n",
        shell_count=1,
        refusal=None,
        metadata={"source": "stored"},
    )

    def fake_stored_solid_step(*_args, **_kwargs) -> ExactStepExport:
        stored_calls.append(1)
        return fake_stored

    monkeypatch.setattr(ese, "read_records", lambda _data: ["dummy-record"])
    monkeypatch.setattr(ese, "stored_solid_step", fake_stored_solid_step)

    export, _out_v, _out_t = ese.emit_exact_step(_part_file(tmp_path))

    assert stored_calls == [1]
    assert export.refusal is None
    assert export.step_text == fake_stored.step_text
    assert export.metadata["road"] == "stored_solids"
    assert export.metadata["first_refusal"] == "vertex-distance-exceeded"
    assert export.metadata["fallback_kind"] == "mesh-fidelity"
    assert export.metadata["fallback_reason"] == "vertex-distance-exceeded"
    assert export.metadata["mesh_max_vertex_dist_mm"] == pytest.approx(0.00139)
    assert export.metadata["mesh_vertex_dist_limit_mm"] == pytest.approx(1e-3)


def test_emit_exact_step_distinguishes_topology_refusal_fallback(
    tmp_path: Path, monkeypatch
) -> None:
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (1.0, 1.0, 0.0),
        (0.0, 1.0, 0.0),
    ]
    triangles = [(0, 1, 2), (0, 2, 3)]
    groups = [
        FaceGroup(
            face_id=0,
            component_id=0,
            triangles=tuple(triangles),
            provenance="record",
        )
    ]
    monkeypatch.setattr(
        ese,
        "export_mesh_with_faces",
        lambda _data: ({"schema_version": 1}, vertices, triangles, groups),
    )
    fake_stored = ExactStepExport(
        step_text="ISO-10303-21;\nEND-ISO-10303-21;\n",
        shell_count=1,
        refusal=None,
        metadata={},
    )
    monkeypatch.setattr(ese, "read_records", lambda _data: ["dummy-record"])
    monkeypatch.setattr(ese, "stored_solid_step", lambda *_a, **_k: fake_stored)

    export, _out_v, _out_t = ese.emit_exact_step(_part_file(tmp_path))

    assert export.refusal is None
    assert export.metadata["road"] == "stored_solids"
    assert export.metadata["first_refusal"] == "no-closed-shell"
    assert export.metadata["fallback_kind"] == "topology-refusal"
    assert export.metadata["fallback_reason"] == "no-closed-shell"


def test_emitter_ab_arms_toggle_and_restore_flags(tmp_path: Path, monkeypatch) -> None:
    vertices, triangles, groups, _surfaces = _box(size=10.0)
    monkeypatch.setattr(
        ese,
        "export_mesh_with_faces",
        lambda _data: ({"schema_version": 1}, vertices, triangles, groups),
    )

    seen: dict[str, bool] = {}
    real_emit = ese.emit_exact_step

    def spy_emit(path, **kwargs):
        seen["area_weighted"] = surface_fit.PLANE_AREA_WEIGHTED_OFFSET
        seen["merge_guard"] = surface_fit.PLANE_MERGE_GUARD
        seen["vertex_check"] = exact_solid.POST_BUILD_VERTEX_DIST_CHECK
        return real_emit(path, **kwargs)

    monkeypatch.setattr(ese, "emit_exact_step", spy_emit)
    part = _part_file(tmp_path)

    ese.emit_exact_step_unweighted_plane_offset(part)
    assert seen["area_weighted"] is False
    assert surface_fit.PLANE_AREA_WEIGHTED_OFFSET is True

    ese.emit_exact_step_no_plane_merge_guard(part)
    assert seen["merge_guard"] is False
    assert surface_fit.PLANE_MERGE_GUARD is True

    ese.emit_exact_step_no_vertex_dist_check(part)
    assert seen["vertex_check"] is False
    assert exact_solid.POST_BUILD_VERTEX_DIST_CHECK is True
