"""Unit tests for AABB spatial indexing, per-part stage cache, and fast-reject."""

from __future__ import annotations

import dataclasses
import importlib.util
import math
import random
from pathlib import Path

import pytest

from catpart.brep import stored_surfaces as stored
from catpart.brep import surface_fit as sf
from catpart.brep.exact_types import FaceGroup
from catpart.brep.spatial_index import (
    AABBIndex,
    DecodedSurfaceCache,
    PartStageCache,
    StoredSurfaceCache,
)
from catpart.brep.spline_geometry import surface_evaluate
from catpart.geometry.surface import DecodedBSplineSurface

REPO_ROOT = Path(__file__).resolve().parents[1]


def _emitter():
    path = REPO_ROOT / "scripts" / "triage" / "exact_step_emitter.py"
    spec = importlib.util.spec_from_file_location("exact_step_emitter_test_mod", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _spring(shift: float = 0.0, offset: int = 0) -> DecodedBSplineSurface:
    turns = 9
    along = 8 * turns + 1
    control = tuple(
        tuple(
            (
                (4.0 + side) * math.cos(0.25 * math.pi * k),
                (4.0 + side) * math.sin(0.25 * math.pi * k),
                0.25 * k + shift,
            )
            for k in range(along)
        )
        for side in (0.0, 0.5, 1.0, 1.5)
    )
    pts = [point for row in control for point in row]
    box = tuple(f(p[k] for p in pts) for k in range(3) for f in (min, max))
    inner = along - 4
    return DecodedBSplineSurface(
        u_degree=3,
        v_degree=3,
        control_points=control,
        u_knots=(0.0, 1.0),
        v_knots=tuple(float(k) for k in range(inner + 2)),
        u_multiplicities=(4, 4),
        v_multiplicities=(4, *([1] * inner), 4),
        weights=None,
        bbox=box,  # type: ignore[arg-type]
        source_family="test",
        source_offset=offset,
    )


def _spring_face(surface: DecodedBSplineSurface, steps: int) -> tuple[list, FaceGroup]:
    params = sf._bspline_params(surface)
    last = surface.v_knots[-1]
    points = [
        surface_evaluate(params, a / 3.0, last * b / steps)
        for b in range(steps + 1)
        for a in range(4)
    ]
    triangles = tuple(
        triangle
        for corner in (4 * b + a for b in range(steps) for a in range(3))
        for triangle in (
            (corner, corner + 1, corner + 5),
            (corner, corner + 5, corner + 4),
        )
    )
    return points, FaceGroup(0, 0, triangles, "record")


def _dome_patch(z_bump: float = 0.25, offset: int = 0) -> tuple[list, FaceGroup, DecodedBSplineSurface]:
    control = tuple(
        tuple(
            (
                2.0 * i / 3.0,
                1.0 * j / 3.0,
                0.2 * (i / 3.0) * (j / 3.0) + z_bump * (i in (1, 2)) * (j in (1, 2)),
            )
            for j in range(4)
        )
        for i in range(4)
    )
    pts = [p for row in control for p in row]
    box = tuple(f(p[k] for p in pts) for k in range(3) for f in (min, max))
    patch = DecodedBSplineSurface(
        u_degree=3,
        v_degree=3,
        control_points=control,
        u_knots=(0.0, 1.0),
        v_knots=(0.0, 1.0),
        u_multiplicities=(4, 4),
        v_multiplicities=(4, 4),
        weights=None,
        bbox=box,  # type: ignore[arg-type]
        source_family="test",
        source_offset=offset,
    )
    params = sf._bspline_params(patch)
    corners = [
        surface_evaluate(params, u, v)
        for u, v in ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
    ]
    group = FaceGroup(0, 0, ((0, 1, 2), (0, 2, 3)), "record")
    return corners, group, patch


def test_aabb_index_matches_linear_bspline_bbox_scan_exactly() -> None:
    """Spatial index returns exact same candidates and order as linear scan."""
    rng = random.Random(20261227)
    surfaces = []
    for idx in range(250):
        # Mix tiny, medium, and large multi-scale boxes plus flat boxes.
        scale = rng.choice([0.05, 1.0, 20.0, 200.0])
        cx, cy, cz = rng.uniform(-100, 100), rng.uniform(-100, 100), rng.uniform(-100, 100)
        dx = 0.0 if idx % 17 == 0 else rng.uniform(0.0, scale)
        dy = rng.uniform(0.0, scale)
        dz = rng.uniform(0.0, scale)
        bbox = (cx - dx, cx + dx, cy - dy, cy + dy, cz - dz, cz + dz)
        surfaces.append(
            dataclasses.make_dataclass("DummySurface", [("id", int), ("bbox", object)])(
                idx, bbox
            )
        )
    # Include None bbox and non-finite bbox edge cases.
    Dummy = type(surfaces[0])
    surfaces.append(Dummy(998, None))
    surfaces.append(Dummy(999, (-math.inf, math.inf, -10.0, 10.0, -10.0, 10.0)))

    tol_mm = 1e-3
    slack = sf.BSPLINE_BBOX_SLACK * tol_mm
    cache = DecodedSurfaceCache(surfaces, tol_mm)

    for _ in range(100):
        bx, by, bz = rng.uniform(-100, 100), rng.uniform(-100, 100), rng.uniform(-100, 100)
        span = rng.choice([0.0, 0.002, 0.5, 5.0])
        points = [
            (
                bx + rng.uniform(-span, span),
                by + rng.uniform(-span, span),
                bz + rng.uniform(-span, span),
            )
            for _ in range(rng.randint(1, 25))
        ]
        linear = [
            s
            for s in surfaces
            if s.bbox is not None and sf._bspline_bbox_hit(points, s.bbox, tol_mm)
        ]
        indexed = cache.candidates(points, slack)
        assert [s.id for s in indexed] == [s.id for s in linear]


def test_stored_surface_cache_matches_linear_box_scan_including_flat_faces() -> None:
    """StoredSurfaceCache returns exact same bounded candidates as linear box check."""
    rng = random.Random(42)

    @dataclasses.dataclass(frozen=True)
    class FakeSweep:
        idx: int
        entity: str
        box: tuple[tuple[float, float, float], tuple[float, float, float]]

    sweeps = []
    for idx in range(120):
        cx, cy, cz = rng.uniform(-50, 50), rng.uniform(-50, 50), rng.uniform(-50, 50)
        sx, sy, sz = rng.uniform(0.1, 30.0), rng.uniform(0.1, 30.0), rng.uniform(0.1, 30.0)
        sweeps.append(
            FakeSweep(
                idx=idx,
                entity="B_SPLINE_SURFACE_WITH_KNOTS",
                box=((cx - sx, cy - sy, cz - sz), (cx + sx, cy + sy, cz + sz)),
            )
        )

    tol_mm = 1e-3
    cache = StoredSurfaceCache(sweeps, tol_mm)
    for trial in range(80):
        px, py, pz = rng.uniform(-50, 50), rng.uniform(-50, 50), rng.uniform(-50, 50)
        # Include flat faces where p_min == p_max so low[k] > high[k].
        dx = 0.0 if trial % 4 == 0 else rng.uniform(0.0, 3.0)
        dy = rng.uniform(0.0, 3.0)
        dz = rng.uniform(0.0, 3.0)
        points = [
            (px - dx, py - dy, pz - dz),
            (px + dx, py + dy, pz + dz),
        ]
        low = [min(p[k] for p in points) + tol_mm for k in range(3)]
        high = [max(p[k] for p in points) - tol_mm for k in range(3)]
        linear = [
            (i, s)
            for i, s in enumerate(sweeps)
            if not any(s.box[0][k] > low[k] or s.box[1][k] < high[k] for k in range(3))
        ]
        indexed = cache.bounded_candidates(points)
        assert [i for i, _ in indexed] == [i for i, _ in linear]


def test_aabb_index_empty_and_boundary_exactness() -> None:
    empty = AABBIndex([])
    assert empty.query_containing(0.0, 1.0, 0.0, 1.0, 0.0, 1.0) == []

    # Exact boundary touch with slack.
    idx = AABBIndex([(0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0, "box")])
    assert idx.query_containing(-0.005, 1.005, 0.0, 1.0, 0.0, 1.0, slack=0.005) == [
        (0, "box")
    ]
    assert idx.query_containing(-0.006, 1.0, 0.0, 1.0, 0.0, 1.0, slack=0.005) == []


def test_fast_reject_skips_dense_24x24_scan_for_non_matching_large_groups(
    monkeypatch,
) -> None:
    """On >512-point groups, non-matching overlapping patches exit before dense 24x24."""
    true_spring = _spring(shift=0.0, offset=100)
    points, group = _spring_face(true_spring, steps=300)
    assert len(points) > sf.BSPLINE_DENSE_RETRY_MAX_POINTS

    # Shift by 0.004 mm (inside 5*tol_mm bbox slack, outside tol_mm surface gate)
    # and widen bbox slightly so all 6 decoys pass AABB and reach fast-reject.
    decoys = tuple(
        dataclasses.replace(
            _spring(shift=0.004 + 0.002 * i, offset=i),
            bbox=(
                true_spring.bbox[0] - 1.0,
                true_spring.bbox[1] + 1.0,
                true_spring.bbox[2] - 1.0,
                true_spring.bbox[3] + 1.0,
                true_spring.bbox[4] - 1.0,
                true_spring.bbox[5] + 1.0,
            ),
        )
        for i in range(6)
    )
    decoded = (*decoys, true_spring)

    fast_reject_calls: list[int] = []
    real_fast_reject = sf._fast_reject_decoded_match

    def spy_fast_reject(view, pts, tol, **kwargs):
        fast_reject_calls.append(view.source_offset)
        return real_fast_reject(view, pts, tol, **kwargs)

    dense_calls: list[int] = []
    real_dense = sf._dense_decoded_match

    def spy_dense(view, pts, tol):
        dense_calls.append(view.source_offset)
        return real_dense(view, pts, tol)

    monkeypatch.setattr(sf, "_fast_reject_decoded_match", spy_fast_reject)
    monkeypatch.setattr(sf, "_dense_decoded_match", spy_dense)

    matched = sf.match_decoded_bspline_group(points, group, decoded, tol_mm=1e-3)
    assert matched is not None
    assert matched.provenance == "decoded"
    assert matched.max_mm <= 1e-3
    # All 6 overlapping decoys were checked by fast-reject and rejected before 24x24 dense.
    assert fast_reject_calls == [0, 1, 2, 3, 4, 5, 100]
    assert dense_calls == [100]

    # Same fast-reject behavior in _stored_patch.
    fast_reject_calls.clear()
    dense_calls.clear()
    matched_patch = stored._stored_patch(points, group, decoded, 1e-3)
    assert matched_patch is not None
    assert fast_reject_calls == [0, 1, 2, 3, 4, 5, 100]
    assert dense_calls == [100]


def test_stage_cache_runs_shell_closure_and_decoded_view_once_across_fallbacks(
    tmp_path: Path, monkeypatch
) -> None:
    """Baseline -> stored_surfaces -> patches_first reuses closure, views, and projections."""
    emitter = _emitter()
    top, top_group, patch = _dome_patch(z_bump=0.25, offset=1)
    decoy = dataclasses.replace(
        patch,
        control_points=tuple(
            tuple((x, y, z + 0.05) for x, y, z in row) for row in patch.control_points
        ),
        bbox=(0.0, 2.0, 0.0, 1.0, -0.1, 0.5),
        source_offset=2,
    )
    vertices = [*top, *((x, y, -1.0) for x, y, _z in top)]
    groups = [
        top_group,
        FaceGroup(1, 0, ((4, 6, 5), (4, 7, 6)), "record"),
    ]
    for i in range(4):
        j = (i + 1) % 4
        groups.append(
            FaceGroup(2 + i, 0, ((i, 4 + i, 4 + j), (i, 4 + j, j)), "record")
        )
    triangles = [tri for g in groups for tri in g.triangles]
    dummy_stored = stored.StoredSurface(
        entity="CYLINDRICAL_SURFACE",
        origin=(500.0, 500.0, 0.0),
        axis=(0.0, 0.0, 1.0),
        params={
            "origin": (500.0, 500.0, 0.0),
            "axis": (0.0, 0.0, 1.0),
            "radius": 1.0,
        },
    )

    closure_calls = 0
    real_closure = emitter._apply_shell_closure

    def spy_closure(*args, **kwargs):
        nonlocal closure_calls
        closure_calls += 1
        return real_closure(*args, **kwargs)

    view_calls = 0
    real_view_cls = sf._DecodedView

    class SpyView(real_view_cls):
        def __init__(self, decoded):
            nonlocal view_calls
            view_calls += 1
            super().__init__(decoded)

    plane_calls = 0
    real_plane = sf.fit_plane_group

    def spy_plane(*args, **kwargs):
        nonlocal plane_calls
        plane_calls += 1
        return real_plane(*args, **kwargs)

    # Force baseline and stored_surfaces passes to fail with unfitted-faces so
    # emit_exact_step walks all three passes: baseline -> stored -> patches_first.
    emit_calls = 0
    real_emit = emitter._emit_from_groups

    def spy_emit(*args, **kwargs):
        nonlocal emit_calls
        emit_calls += 1
        export, tris = real_emit(*args, **kwargs)
        if not kwargs.get("patches_first", False):
            return emitter._refusal("unfitted-faces", export.metadata), tris
        return export, tris

    monkeypatch.setattr(emitter, "_apply_shell_closure", spy_closure)
    monkeypatch.setattr(sf, "_DecodedView", SpyView)
    monkeypatch.setattr(sf, "fit_plane_group", spy_plane)
    monkeypatch.setattr(emitter, "_emit_from_groups", spy_emit)
    monkeypatch.setattr(
        emitter, "export_mesh_with_faces", lambda _data: ({}, vertices, triangles, groups)
    )
    monkeypatch.setattr(
        emitter, "decode_exact_surfaces", lambda *_a, **_k: (decoy, patch)
    )
    monkeypatch.setattr(
        emitter, "read_stored_surfaces", lambda *_a, **_k: (dummy_stored,)
    )
    monkeypatch.setattr(emitter, "stored_sweep_surfaces", lambda *_a, **_k: ())
    monkeypatch.setattr(emitter, "read_stored_extrusions", lambda *_a, **_k: ())
    monkeypatch.setattr(emitter, "read_stored_revolutions", lambda *_a, **_k: ())
    monkeypatch.setattr(emitter, "read_stored_spindles", lambda *_a, **_k: ())
    monkeypatch.setattr(emitter, "read_e5_surfaces", lambda *_a, **_k: ((), ()))
    monkeypatch.setattr(emitter, "extract_store_curves", lambda *_a, **_k: None)

    part = tmp_path / "fallback.CATPart"
    part.write_bytes(b"\0" * 16)
    export, _verts, _tris = emitter.emit_exact_step(part, use_stored_solids=False)

    assert emit_calls == 3
    assert export.refusal is None
    assert "B_SPLINE_SURFACE" in export.step_text
    # Shell closure runs once across all 3 passes.
    assert closure_calls == 1
    # Each decoded surface (decoy, patch) builds _DecodedView at most once.
    assert view_calls <= 2
    # Plane fit runs once per input group (6 groups) across all 3 passes.
    assert plane_calls == len(groups)


def test_projection_cache_avoids_reprojecting_between_matcher_and_stored_patch(
    monkeypatch,
) -> None:
    """Sharing DecodedSurfaceCache avoids projecting the same (group, patch) twice."""
    corners, group, patch = _dome_patch(z_bump=0.25, offset=1)
    project_calls = 0
    real_project = sf._project_decoded_points

    def spy_project(*args, **kwargs):
        nonlocal project_calls
        project_calls += 1
        return real_project(*args, **kwargs)

    monkeypatch.setattr(sf, "_project_decoded_points", spy_project)

    cache = DecodedSurfaceCache((patch,), 1e-3)
    m1 = sf.match_decoded_bspline_group(
        corners, group, (patch,), tol_mm=1e-3, match_cache=cache
    )
    assert m1 is not None
    assert project_calls == 1

    # Calling _stored_patch with the same cache reuses the cached coarse projection.
    m2 = stored._stored_patch(corners, group, (patch,), 1e-3, match_cache=cache)
    assert m2 is not None
    assert m2.params == m1.params
    assert project_calls == 1


def test_two_patches_ambiguity_preserved_with_stage_cache() -> None:
    """TwoPatches ambiguity refusal is preserved identically with stage_cache."""
    corners, group, patch = _dome_patch(z_bump=0.25, offset=1)
    other = dataclasses.replace(
        patch,
        control_points=tuple(
            tuple((x, y, z + 0.3 * (i in (1, 2))) for x, y, z in row)
            for i, row in enumerate(patch.control_points)
        ),
        bbox=(0.0, 2.0, 0.0, 1.0, 0.0, 0.7),
        source_offset=2,
    )
    cache = PartStageCache()
    decoded_cache = cache.get_decoded_cache((patch, other), 1e-3)
    with pytest.raises(stored.TwoPatches):
        stored._stored_patch(
            corners, group, (patch, other), 1e-3, match_cache=decoded_cache
        )


def test_cached_and_uncached_emits_are_deterministic_and_byte_identical() -> None:
    """Repeated cached runs produce byte-identical STEP output to uncached runs."""
    emitter = _emitter()
    top, top_group, patch = _dome_patch(z_bump=0.25, offset=1)
    vertices = [*top, *((x, y, -1.0) for x, y, _z in top)]
    groups = [
        top_group,
        FaceGroup(1, 0, ((4, 6, 5), (4, 7, 6)), "record"),
    ]
    for i in range(4):
        j = (i + 1) % 4
        groups.append(
            FaceGroup(2 + i, 0, ((i, 4 + i, 4 + j), (i, 4 + j, j)), "record")
        )
    triangles = [tri for g in groups for tri in g.triangles]

    uncached, tris_u = emitter._emit_from_groups(
        vertices,
        triangles,
        groups,
        decoded_surfaces=(patch,),
        stored_surfaces=(),
        patches_first=True,
    )
    stage_cache = PartStageCache()
    cached_1, tris_1 = emitter._emit_from_groups(
        vertices,
        triangles,
        groups,
        decoded_surfaces=(patch,),
        stored_surfaces=(),
        patches_first=True,
        stage_cache=stage_cache,
    )
    cached_2, tris_2 = emitter._emit_from_groups(
        vertices,
        triangles,
        groups,
        decoded_surfaces=(patch,),
        stored_surfaces=(),
        patches_first=True,
        stage_cache=stage_cache,
    )
    assert uncached.refusal is None
    assert cached_1.step_text == uncached.step_text
    assert cached_2.step_text == uncached.step_text
    assert tris_1 == tris_u == tris_2
