"""Exact STEP emitter adapter (dyn-09): pipeline, refusals, key collision.

The adapter turns a decoded mesh into ``(ExactStepExport, vertices,
triangles)`` under the cp-07b emitter contract.  Most tests drive it
with a synthetic planar box (``export_mesh_with_faces`` monkeypatched),
so they stay CI-safe; the integration test runs the cp-00 metric with
the real OCCT kernel when the dedicated interpreter is installed.

The multi-component test is the dyn-scout-01 regression: two disjoint
boxes that reuse the same ``face_id`` sequence.  ``refine_face_groups``
keys surfaces by ``(face_id, component_id)`` while ``exact_solid``
looks them up by ``int``; without the adapter's deterministic
re-indexing the second box would be emitted with the first box's
surfaces.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_exact_solid_revolution_bspline import _saddle_solid, _vase

REPO_ROOT = Path(__file__).resolve().parents[1]
EMITTER_SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_emitter.py"
VALIDATOR_SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_validate.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses resolves __module__ via sys.modules
    spec.loader.exec_module(module)
    return module


ese = _load("exact_step_emitter", EMITTER_SCRIPT)
esv = _load("exact_step_validate", VALIDATOR_SCRIPT)

from catpart.brep.exact_types import FaceGroup  # noqa: E402

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def occ_available() -> bool:
    try:
        esv._resolve_occ_python(None)
    except RuntimeError:
        return False
    return True


requires_occt = pytest.mark.skipif(
    not occ_available(), reason="OCCT venv not installed"
)


# ---------------------------------------------------------------------------
# Synthetic planar box
# ---------------------------------------------------------------------------


def _cross(a: Point, b: Point) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _box(
    origin: Point = (0.0, 0.0, 0.0),
    size: Point = (10.0, 10.0, 10.0),
    *,
    component_id: int = 0,
) -> tuple[list[Point], list[Triangle], list[FaceGroup]]:
    """A closed planar box: six quad face groups, outward winding."""
    x0, y0, z0 = origin
    x1, y1, z1 = x0 + size[0], y0 + size[1], z0 + size[2]
    faces: list[tuple[list[Point], Point]] = [
        ([(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)], (0.0, 0.0, -1.0)),
        ([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], (0.0, 0.0, 1.0)),
        ([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], (0.0, -1.0, 0.0)),
        ([(x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)], (0.0, 1.0, 0.0)),
        ([(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)], (-1.0, 0.0, 0.0)),
        ([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], (1.0, 0.0, 0.0)),
    ]
    vertices: list[Point] = []
    index: dict[Point, int] = {}

    def vertex(point: Point) -> int:
        if point not in index:
            index[point] = len(vertices)
            vertices.append(point)
        return index[point]

    groups: list[FaceGroup] = []
    triangles: list[Triangle] = []
    for face_index, (quad, normal) in enumerate(faces):
        points = list(quad)
        if _dot(_cross(_sub(points[1], points[0]), _sub(points[2], points[0])), normal) < 0:
            points = [points[0], points[3], points[2], points[1]]
        face_triangles = (
            (vertex(points[0]), vertex(points[1]), vertex(points[2])),
            (vertex(points[0]), vertex(points[2]), vertex(points[3])),
        )
        triangles.extend(face_triangles)
        groups.append(
            FaceGroup(
                face_id=face_index,
                component_id=component_id,
                triangles=face_triangles,
                provenance="record",
            )
        )
    return vertices, triangles, groups


def _two_boxes() -> tuple[list[Point], list[Triangle], list[FaceGroup]]:
    """Two disjoint boxes that reuse face ids 0..5 (a real collision)."""
    vertices_a, triangles_a, groups_a = _box(component_id=0)
    vertices_b, triangles_b, groups_b = _box(
        origin=(20.0, 0.0, 0.0), component_id=1
    )
    offset = len(vertices_a)
    shifted_b = [
        (a + offset, b + offset, c + offset) for a, b, c in triangles_b
    ]
    shifted_groups_b = [
        FaceGroup(
            face_id=group.face_id,
            component_id=group.component_id,
            triangles=tuple(
                (a + offset, b + offset, c + offset) for a, b, c in group.triangles
            ),
            provenance=group.provenance,
        )
        for group in groups_b
    ]
    return vertices_a + vertices_b, triangles_a + shifted_b, groups_a + shifted_groups_b


def _patch_geometry(monkeypatch, vertices, triangles, groups) -> None:
    monkeypatch.setattr(
        ese,
        "export_mesh_with_faces",
        lambda _data: ({"schema_version": 1}, vertices, triangles, groups),
    )


def _part_file(tmp_path: Path) -> Path:
    part = tmp_path / "part.CATPart"
    part.write_bytes(b"\0" * 16)
    return part


def _write_step(tmp_path: Path, export, name: str = "part") -> Path:
    step_path = tmp_path / f"{name}.stp"
    step_path.write_text(export.step_text, encoding="utf-8")
    return step_path


# ---------------------------------------------------------------------------
# Positive pipeline
# ---------------------------------------------------------------------------


def test_planar_box_emits_exact_step(tmp_path: Path, monkeypatch) -> None:
    vertices, triangles, groups = _box()
    _patch_geometry(monkeypatch, vertices, triangles, groups)

    export, out_vertices, out_triangles = ese.emit_exact_step(_part_file(tmp_path))

    assert export.refusal is None, export.metadata
    assert export.step_text
    assert export.shell_count == 1
    assert export.metadata["reindexed_faces"] == 0
    assert export.metadata["face_id_collisions"] == 0
    assert out_vertices == vertices
    assert out_triangles == triangles
    rule1 = esv.analyze_rule1(export.step_text)
    assert rule1.ok, rule1.refusal
    assert rule1.by_surface == {"PLANE": 6}


def test_decoded_surfaces_reach_the_refine_pass(tmp_path: Path, monkeypatch) -> None:
    """dyn-134: a non-empty decode rides the real refine call as a keyword."""

    vertices, triangles, groups = _box()
    _patch_geometry(monkeypatch, vertices, triangles, groups)
    decoded = (SimpleNamespace(bbox=None),)
    monkeypatch.setattr(ese, "decode_exact_surfaces", lambda _data: decoded)
    seen: dict[str, object] = {}
    real_refine = ese.refine_face_groups

    def recording_refine(*args, **kwargs):
        seen["decoded"] = kwargs.get("decoded_surfaces")
        return real_refine(*args, **kwargs)

    monkeypatch.setattr(ese, "refine_face_groups", recording_refine)

    export, _out_vertices, _out_triangles = ese.emit_exact_step(
        _part_file(tmp_path)
    )

    assert export.refusal is None, export.metadata
    assert seen["decoded"] == decoded
    assert export.metadata["decoded_surface_count"] == 1
    assert export.metadata["surface_fit_path"] == "refine_face_groups+decoded"


def test_decoder_failure_is_fail_closed_to_refine(
    tmp_path: Path, monkeypatch
) -> None:
    """dyn-134: a decoder defect leaves the historical pipeline untouched."""

    vertices, triangles, groups = _box()
    _patch_geometry(monkeypatch, vertices, triangles, groups)

    def boom(_data):
        raise ValueError("malformed record")

    monkeypatch.setattr(ese, "decode_exact_surfaces", boom)
    refined: list[object] = []
    real_refine = ese.refine_face_groups

    def recording_refine(*args, **kwargs):
        refined.append(kwargs.get("decoded_surfaces"))
        return real_refine(*args, **kwargs)

    monkeypatch.setattr(ese, "refine_face_groups", recording_refine)

    export, _out_vertices, _out_triangles = ese.emit_exact_step(
        _part_file(tmp_path)
    )

    assert export.refusal is None, export.metadata
    assert refined == [()]
    assert export.metadata["decoded_surface_count"] == 0
    assert export.metadata["surface_fit_path"] == "refine_face_groups"
    assert export.metadata["decoded_surfaces_error"].startswith("ValueError")


def test_no_decoded_arm_skips_the_decoder(tmp_path: Path, monkeypatch) -> None:
    """dyn-134 A/B arm: the before emitter never decodes and never changes path."""

    vertices, triangles, groups = _box()
    _patch_geometry(monkeypatch, vertices, triangles, groups)
    calls: list[int] = []

    def decode(_data):
        calls.append(1)
        return (SimpleNamespace(bbox=None),)

    monkeypatch.setattr(ese, "decode_exact_surfaces", decode)

    export, _out_vertices, _out_triangles = ese.emit_exact_step_no_decoded(
        _part_file(tmp_path)
    )

    assert export.refusal is None, export.metadata
    assert calls == []
    assert export.metadata["decoded_surface_count"] == 0
    assert export.metadata["surface_fit_path"] == "refine_face_groups"


def test_shell_closure_rescues_flipped_face(tmp_path: Path, monkeypatch) -> None:
    vertices, triangles, groups = _box()
    broken_groups = list(groups)
    first, second = broken_groups[5].triangles
    broken_groups[5] = FaceGroup(
        face_id=5,
        component_id=0,
        triangles=((first[0], first[2], first[1]), second),
        provenance="record",
    )
    broken_triangles = [
        triangle for group in broken_groups for triangle in group.triangles
    ]
    _patch_geometry(monkeypatch, vertices, broken_triangles, broken_groups)

    before, _, _ = ese.emit_exact_step(
        _part_file(tmp_path), shell_closure=False
    )
    assert before.refusal == "no-closed-shell"

    after, out_vertices, out_triangles = ese.emit_exact_step(
        _part_file(tmp_path), shell_closure=True
    )
    assert after.refusal is None, after.metadata
    assert after.metadata["shell_closure_steps"] == ["orient"]
    assert after.metadata["shell_closure_closed_after"] == 1
    assert len(out_vertices) == len(vertices)
    assert len(out_triangles) == len(broken_triangles)
    assert esv.analyze_rule1(after.step_text).ok


def test_multicomponent_face_id_collision_is_reindexed(
    tmp_path: Path, monkeypatch
) -> None:
    vertices, triangles, groups = _two_boxes()
    _patch_geometry(monkeypatch, vertices, triangles, groups)

    export, _out_vertices, _out_triangles = ese.emit_exact_step(_part_file(tmp_path))

    assert export.refusal is None, export.metadata
    assert export.metadata["face_id_collisions"] == 6
    assert export.metadata["reindexed_faces"] == 12
    assert export.metadata["surface_count"] == 12
    assert export.shell_count == 2
    assert export.step_text.count("MANIFOLD_SOLID_BREP") == 2
    assert esv.analyze_rule1(export.step_text).ok


# ---------------------------------------------------------------------------
# Structured refusals (never an exception)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("stage", ["export", "fit", "extraction", "render"])
def test_timeout_propagates_to_the_runner_cap(
    tmp_path: Path, monkeypatch, stage: str
) -> None:
    """The runner's SIGALRM timeout must not be folded into a refusal."""
    vertices, triangles, groups = _box()
    _patch_geometry(monkeypatch, vertices, triangles, groups)

    def cap(*_args, **_kwargs):
        raise TimeoutError("emitter exceeded 0.1s")

    if stage == "export":
        monkeypatch.setattr(ese, "export_mesh_with_faces", cap)
    elif stage == "fit":
        monkeypatch.setattr(ese, "refine_face_groups", cap)
    elif stage == "extraction":
        monkeypatch.setattr(ese.exact_solid, "extract_closed_components", cap)
    else:
        monkeypatch.setattr(ese.exact_solid, "render_exact_solid_step", cap)

    with pytest.raises(TimeoutError, match="emitter exceeded 0.1s"):
        ese.emit_exact_step(_part_file(tmp_path))


def test_export_failure_is_structured(tmp_path: Path, monkeypatch) -> None:
    def boom(_data):
        raise ValueError("undecodable store")

    monkeypatch.setattr(ese, "export_mesh_with_faces", boom)

    export, vertices, triangles = ese.emit_exact_step(_part_file(tmp_path))

    assert export.refusal is not None
    assert export.refusal.startswith("export-failed:ValueError")
    assert export.step_text == ""
    assert export.faces == ()
    assert vertices == [] and triangles == []


def test_open_sheet_refuses_no_closed_shell(tmp_path: Path, monkeypatch) -> None:
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (1.0, 1.0, 0.0),
        (0.0, 1.0, 0.0),
    ]
    triangles = [(0, 1, 2), (0, 2, 3)]
    groups = [FaceGroup(face_id=0, component_id=0, triangles=tuple(triangles), provenance="record")]
    _patch_geometry(monkeypatch, vertices, triangles, groups)

    export, _, _ = ese.emit_exact_step(_part_file(tmp_path))

    assert export.refusal == "no-closed-shell"
    assert export.step_text == ""


def test_unfitted_face_is_refused(tmp_path: Path, monkeypatch) -> None:
    vertices, triangles, groups = _box()
    _patch_geometry(monkeypatch, vertices, triangles, groups)
    real_refine = ese.refine_face_groups

    def unfitted(vertices, groups, **kwargs):
        refined, fitted = real_refine(vertices, groups, **kwargs)
        for key in fitted:
            fitted[key] = None
            break
        return refined, fitted

    monkeypatch.setattr(ese, "refine_face_groups", unfitted)

    export, _, _ = ese.emit_exact_step(_part_file(tmp_path))

    assert export.refusal == "unfitted-faces"
    assert export.step_text == ""


@pytest.mark.parametrize("solid", [_vase, _saddle_solid])
def test_face_that_only_a_rule1_refused_fit_explains_is_refused(
    solid, tmp_path: Path, monkeypatch
) -> None:
    """N-429: no fitted surface of revolution or B-spline is emitted."""
    vertices, groups = solid()
    triangles = [triangle for group in groups for triangle in group.triangles]
    _patch_geometry(monkeypatch, vertices, triangles, groups)

    export, _, _ = ese.emit_exact_step(_part_file(tmp_path))

    assert export.refusal == "unfitted-faces"


def test_unsupported_surface_is_refused(tmp_path: Path, monkeypatch) -> None:
    vertices, triangles, groups = _box()
    _patch_geometry(monkeypatch, vertices, triangles, groups)
    real_refine = ese.refine_face_groups

    def unsupported(vertices, groups, **kwargs):
        refined, fitted = real_refine(vertices, groups, **kwargs)
        key = next(iter(fitted))
        fitted[key] = SimpleNamespace(entity="OFFSET_SURFACE")
        return refined, fitted

    monkeypatch.setattr(ese, "refine_face_groups", unsupported)

    export, _, _ = ese.emit_exact_step(_part_file(tmp_path))

    assert export.refusal == "unsupported-surface:OFFSET_SURFACE"


def test_selftest_passes(monkeypatch) -> None:
    # Keep the unit selftest independent of the optional OCCT venv; the
    # integration test below exercises the real kernel.
    monkeypatch.setattr(ese, "_validate_export", lambda *args, **kwargs: {"ok": True})
    # The 2026-12-07 adapter selftest still uses CONICAL_SURFACE as its
    # "unsupported" example; dyn-28 owns that file and cp-08a makes cones
    # emittable.  Keep the selftest exercising its refusal branch by
    # narrowing only the adapter's support probe; production cone support
    # is covered by tests/test_exact_solid_cone.py.
    monkeypatch.setattr(
        ese,
        "_supported_entities",
        lambda: frozenset(
            {
                "PLANE",
                "CYLINDRICAL_SURFACE",
                "CONICAL_SURFACE",
                "SPHERICAL_SURFACE",
                "TOROIDAL_SURFACE",
                "SURFACE_OF_REVOLUTION",
                "B_SPLINE_SURFACE_WITH_KNOTS",
            }
        ),
    )
    assert ese.main(["--selftest"]) == 0


# ---------------------------------------------------------------------------
# Real OCCT integration (cp-00 metric)
# ---------------------------------------------------------------------------


@requires_occt
def test_real_occt_validates_planar_and_multicomponent(
    tmp_path: Path, monkeypatch
) -> None:
    cases = [
        (_box(), 1),
        (_two_boxes(), 2),
    ]
    validator = esv.PersistentOCCTValidator()
    with validator:
        for index, (geometry, expected_solids) in enumerate(cases):
            vertices, triangles, groups = geometry
            _patch_geometry(monkeypatch, vertices, triangles, groups)
            export, out_vertices, out_triangles = ese.emit_exact_step(
                _part_file(tmp_path)
            )
            assert export.refusal is None, export.metadata
            step_path = _write_step(tmp_path, export, f"case{index}")
            result = esv.validate_exact_step(
                validator,
                step_path,
                vertices=[list(vertex) for vertex in out_vertices],
                triangles=[list(triangle) for triangle in out_triangles],
            )
            assert result.ok, result.refusal
            assert result.n_solids == expected_solids
            assert result.rule1_ok and result.rule2_ok and result.rule3_ok


# ---------------------------------------------------------------------------
# Retry caching, deterministic retry work cap, and fallback A/B toggle
# ---------------------------------------------------------------------------


def test_close_shells_cached_once_per_key_across_retry_passes(
    tmp_path: Path, monkeypatch
) -> None:
    """close_shells runs once per (shell_closure, planar_caps) key across Passes 1-4."""
    vertices, triangles, groups = _box()
    _patch_geometry(monkeypatch, vertices, triangles, groups)

    close_calls: list[bool] = []
    real_close_shells = ese.close_shells

    def counting_close_shells(pts, grps, *, allow_planar_caps=False, **kwargs):
        close_calls.append(bool(allow_planar_caps))
        return real_close_shells(pts, grps, allow_planar_caps=allow_planar_caps, **kwargs)

    monkeypatch.setattr(ese, "close_shells", counting_close_shells)
    monkeypatch.setattr(ese, "read_stored_surfaces", lambda _data: (object(),))
    monkeypatch.setattr(ese, "decode_exact_surfaces", lambda _data: (object(),))
    monkeypatch.setattr(ese, "read_e5_surfaces", lambda _data: ((object(),), ()))
    monkeypatch.setattr(
        ese,
        "stored_pieces",
        lambda *_a, **_k: ([object()], {}, {}),
    )
    monkeypatch.setattr(
        ese,
        "join_facets",
        lambda _v, refined, fitted, *_a, **_k: (refined, fitted),
    )

    # Trigger Pass 1 -> refusal, Pass 2 -> refusal, Pass 3 -> ok (+ facet_pieces), Pass 4 -> ok.
    real_render = ese.exact_solid.render_exact_solid_step
    render_calls = 0

    def scripted_render(*args, **kwargs):
        nonlocal render_calls
        render_calls += 1
        if render_calls <= 2:
            return ese._refusal("edge-spline-exceeded")
        return real_render(*args, **kwargs)

    monkeypatch.setattr(ese.exact_solid, "render_exact_solid_step", scripted_render)
    monkeypatch.setattr(
        ese,
        "refine_with_stored_surfaces",
        lambda verts, grps, _stored, refine, **opts: (
            *refine(
                verts,
                grps,
                **{k: v for k, v in opts.items() if k not in ("patches_first", "cached_fits")},
            ),
            0,
        ),
    )

    part = _part_file(tmp_path)
    export, _v, _t = ese.emit_exact_step(part)
    assert export.refusal is None, export.metadata
    assert render_calls == 4
    # Cached arm: close_shells(allow_planar_caps=False) runs only once across all 4 passes.
    assert close_calls == [False]

    # A/B baseline arm disables retry caching: close_shells runs on every pass.
    close_calls.clear()
    render_calls = 0
    export_ab, _v, _t = ese.emit_exact_step_no_retry_cache(part)
    assert export_ab.refusal is None, export_ab.metadata
    assert render_calls == 4
    assert close_calls == [False, False, False, False]


def test_pass1_analytic_fits_cached_across_retries_and_pass4_skips_refine(
    tmp_path: Path, monkeypatch
) -> None:
    """Pass 1 analytic fits are forwarded to Passes 2-3; Pass 4 reuses cached refinement."""
    from catpart.brep import surface_fit

    vertices, triangles, groups = _box()
    _patch_geometry(monkeypatch, vertices, triangles, groups)
    monkeypatch.setattr(ese, "read_stored_surfaces", lambda _data: (object(),))
    monkeypatch.setattr(ese, "decode_exact_surfaces", lambda _data: (object(),))
    monkeypatch.setattr(ese, "read_e5_surfaces", lambda _data: ((object(),), ()))
    monkeypatch.setattr(ese, "stored_pieces", lambda *_a, **_k: ([object()], {}, {}))
    monkeypatch.setattr(
        ese, "join_facets", lambda _v, refined, fitted, *_a, **_k: (refined, fitted)
    )

    plane_fit_calls = 0
    real_fit_plane = surface_fit.fit_plane_group

    def counting_fit_plane(*args, **kwargs):
        nonlocal plane_fit_calls
        plane_fit_calls += 1
        return real_fit_plane(*args, **kwargs)

    monkeypatch.setattr(surface_fit, "fit_plane_group", counting_fit_plane)

    # Make match_stored_surface return None so all 6 faces stay in `rest` and use cached_fits.
    from catpart.brep import stored_surfaces as ss

    monkeypatch.setattr(ss, "match_stored_surface", lambda *_a, **_k: None)
    monkeypatch.setattr(ss, "_stored_patch", lambda *_a, **_k: None)

    refine_calls = 0
    real_refine_stored = ese.refine_with_stored_surfaces

    def counting_refine_stored(*args, **kwargs):
        nonlocal refine_calls
        refine_calls += 1
        return real_refine_stored(*args, **kwargs)

    monkeypatch.setattr(ese, "refine_with_stored_surfaces", counting_refine_stored)

    render_calls = 0
    real_render = ese.exact_solid.render_exact_solid_step

    def scripted_render(*args, **kwargs):
        nonlocal render_calls
        render_calls += 1
        if render_calls <= 2:
            return ese._refusal("edge-spline-exceeded")
        return real_render(*args, **kwargs)

    monkeypatch.setattr(ese.exact_solid, "render_exact_solid_step", scripted_render)

    export, _v, _t = ese.emit_exact_step(_part_file(tmp_path))
    assert export.refusal is None, export.metadata
    assert render_calls == 4
    # Pass 4 (repair_facets=True) hits refine_cache, so refine_with_stored_surfaces runs 3x (not 4x).
    assert refine_calls == 3
    # All 6 planar faces fit on Pass 1 only; Passes 2 and 3 reuse cached Pass 1 analytic fits.
    assert plane_fit_calls == 6


def test_negative_fit_cache_skips_analytic_ladder_across_retry_passes(
    tmp_path: Path, monkeypatch
) -> None:
    """Unchanged Pass 1 unfitted faces skip plane/cylinder/cone/sphere/torus fits on Passes 2-3."""
    from catpart.brep import stored_surfaces as ss
    from catpart.brep import surface_fit

    vertices, triangles, groups = _box()
    _patch_geometry(monkeypatch, vertices, triangles, groups)
    monkeypatch.setattr(ese, "read_stored_surfaces", lambda _data: (object(),))
    monkeypatch.setattr(ese, "decode_exact_surfaces", lambda _data: (object(),))
    monkeypatch.setattr(ss, "match_stored_surface", lambda *_a, **_k: None)
    monkeypatch.setattr(ss, "_stored_patch", lambda *_a, **_k: None)

    # Simulate face_id=1 failing every analytic fitter in Pass 1 (freeform face)
    # while the other 5 faces fit as planes.
    unfitted_face_id = groups[0].face_id
    curved_calls: list[int] = []
    real_plane = surface_fit.fit_plane_group
    real_cyl = surface_fit.fit_cylinder_group
    real_curved = surface_fit._fit_curved_ladder

    plane_calls_on_unfitted = 0
    cyl_calls_on_unfitted = 0

    def spy_plane(verts, grp, **kw):
        nonlocal plane_calls_on_unfitted
        if grp.face_id == unfitted_face_id:
            plane_calls_on_unfitted += 1
            return None
        return real_plane(verts, grp, **kw)

    def spy_cyl(verts, grp, **kw):
        nonlocal cyl_calls_on_unfitted
        if grp.face_id == unfitted_face_id:
            cyl_calls_on_unfitted += 1
            return None
        return real_cyl(verts, grp, **kw)

    def spy_curved(verts, grp, axes, tol_mm):
        if grp.face_id == unfitted_face_id:
            curved_calls.append(grp.face_id)
            return None
        return real_curved(verts, grp, axes, tol_mm)

    monkeypatch.setattr(surface_fit, "fit_plane_group", spy_plane)
    monkeypatch.setattr(surface_fit, "fit_cylinder_group", spy_cyl)
    monkeypatch.setattr(surface_fit, "_fit_curved_ladder", spy_curved)
    monkeypatch.setattr(surface_fit, "match_decoded_bspline_group", lambda *_a, **_k: None)

    export, _v, _t = ese.emit_exact_step(_part_file(tmp_path))
    assert export.refusal == "unfitted-faces"
    # Pass 1 ran plane, cylinder, and curved ladder once on the unfitted face;
    # Passes 2 (stored_surfaces) and 3 (patches_first) reused the negative cache.
    assert plane_calls_on_unfitted == 1
    assert cyl_calls_on_unfitted == 1
    assert len(curved_calls) == 1


def test_negative_fit_cache_covers_decoded_bspline_pass1_hits(
    tmp_path: Path, monkeypatch
) -> None:
    """Pass 1 decoded B-spline hits record negative analytic cache so retries skip analytic fits."""
    from catpart.brep import stored_surfaces as ss
    from catpart.brep import surface_fit
    from catpart.brep.exact_types import FaceSurface

    vertices, triangles, groups = _box()
    _patch_geometry(monkeypatch, vertices, triangles, groups)
    monkeypatch.setattr(ese, "read_stored_surfaces", lambda _data: (object(),))
    monkeypatch.setattr(ese, "decode_exact_surfaces", lambda _data: (object(),))
    monkeypatch.setattr(ss, "match_stored_surface", lambda *_a, **_k: None)
    monkeypatch.setattr(ss, "_stored_patch", lambda *_a, **_k: None)

    bspline_face_id = groups[0].face_id
    bspline_surface = FaceSurface(
        entity="B_SPLINE_SURFACE_WITH_KNOTS",
        params={
            "u_degree": 1,
            "v_degree": 1,
            "control_points": (
                ((0.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
                ((1.0, 0.0, 0.0), (1.0, 1.0, 0.0)),
            ),
            "u_multiplicities": (2, 2),
            "v_multiplicities": (2, 2),
            "u_knots": (0.0, 1.0),
            "v_knots": (0.0, 1.0),
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    real_plane = surface_fit.fit_plane_group
    curved_calls = 0

    def spy_plane(verts, grp, **kw):
        if grp.face_id == bspline_face_id:
            return None
        return real_plane(verts, grp, **kw)

    def spy_curved(verts, grp, axes, tol_mm):
        nonlocal curved_calls
        if grp.face_id == bspline_face_id:
            curved_calls += 1
            return None
        return None

    monkeypatch.setattr(surface_fit, "fit_plane_group", spy_plane)
    monkeypatch.setattr(surface_fit, "fit_cylinder_group", lambda *_a, **_k: None)
    monkeypatch.setattr(surface_fit, "_fit_curved_ladder", spy_curved)
    monkeypatch.setattr(
        surface_fit,
        "match_decoded_bspline_group",
        lambda _v, grp, *_a, **_k: bspline_surface if grp.face_id == bspline_face_id else None,
    )
    monkeypatch.setattr(
        ese.exact_solid,
        "render_exact_solid_step",
        lambda *_a, **_k: ese._refusal("edge-spline-exceeded"),
    )

    export, _v, _t = ese.emit_exact_step(_part_file(tmp_path))
    assert export.refusal == "edge-spline-exceeded"
    # Curved ladder ran once on Pass 1; Passes 2 and 3 skipped it via negative cache.
    assert curved_calls == 1


def test_retry_budget_routes_directly_to_stored_solid_step(
    tmp_path: Path, monkeypatch
) -> None:
    """Exhausting deterministic retry budget proceeds directly to stored_solid_step."""
    vertices, triangles, groups = _box()  # 12 triangles
    _patch_geometry(monkeypatch, vertices, triangles, groups)
    monkeypatch.setattr(ese, "read_stored_surfaces", lambda _data: (object(),))
    monkeypatch.setattr(ese, "decode_exact_surfaces", lambda _data: (object(),))
    monkeypatch.setattr(ese, "read_records", lambda _data: {1: ("stub", b"")})

    emit_calls: list[tuple[object, bool]] = []
    real_emit_groups = ese._emit_from_groups

    def recording_emit(*args, stored_surfaces=None, patches_first=False, **kwargs):
        emit_calls.append((stored_surfaces is not None, bool(patches_first)))
        if not emit_calls or len(emit_calls) == 1:
            return ese._refusal("unfitted-faces"), triangles
        return real_emit_groups(
            *args, stored_surfaces=stored_surfaces, patches_first=patches_first, **kwargs
        )

    monkeypatch.setattr(ese, "_emit_from_groups", recording_emit)

    stored_calls: list[str] = []

    def fake_stored_solid(_data, _verts, _groups, _name, _records):
        stored_calls.append("stored")
        return ese.ExactStepExport(
            step_text="ISO-10303-21;\nEND-ISO-10303-21;\n",
            faces=(),
            shell_count=1,
            chord_vol_tol_rel=1e-6,
            refusal=None,
            metadata={},
        )

    monkeypatch.setattr(ese, "stored_solid_step", fake_stored_solid)

    # Budget = 12 triangles: Pass 1 uses 12; Pass 2 would require 24 > 12 -> skip directly to stored_solid_step.
    export, _v, out_triangles = ese.emit_exact_step(
        _part_file(tmp_path), retry_budget_triangles=12
    )
    assert export.refusal is None
    assert export.metadata["road"] == "stored_solids"
    assert emit_calls == [(False, False)]
    assert stored_calls == ["stored"]
    assert out_triangles == triangles


def test_emit_stored_solid_fallback_and_ab_toggle(tmp_path: Path, monkeypatch) -> None:
    """emit_stored_solid_fallback returns original mesh; A/B baseline arm omits it."""
    vertices, triangles, groups = _box()
    _patch_geometry(monkeypatch, vertices, triangles, groups)
    monkeypatch.setattr(ese, "read_records", lambda _data: None)
    monkeypatch.setattr(
        ese,
        "framed_solid_step",
        lambda _framed, _v, _g, _name: ese.ExactStepExport(
            step_text="ISO-10303-21;\nEND-ISO-10303-21;\n",
            faces=(),
            shell_count=1,
            chord_vol_tol_rel=1e-6,
            refusal=None,
            metadata={},
        ),
    )

    assert getattr(ese.emit_exact_step, "stored_solid_fallback", None) is ese.emit_stored_solid_fallback
    assert getattr(ese.emit_exact_step_no_retry_cache, "stored_solid_fallback", None) is None
    assert getattr(ese.emit_exact_step_no_stored_solids, "stored_solid_fallback", None) is None

    fb_export, fb_vertices, fb_triangles = ese.emit_stored_solid_fallback(
        _part_file(tmp_path)
    )
    assert fb_export.refusal is None
    assert fb_export.metadata["road"] == "framed_solids"
    assert fb_export.metadata["validation_fallback"] is True
    assert fb_vertices == vertices
    assert fb_triangles == triangles

