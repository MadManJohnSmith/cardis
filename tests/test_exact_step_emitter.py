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

    assert export.refusal == "open-sheet-not-solid"
    assert export.step_text == ""
    assert export.metadata["closure_diagnostics"]["open_components"] == 1
    assert export.metadata["closure_diagnostics"]["flat_components"] == 1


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
