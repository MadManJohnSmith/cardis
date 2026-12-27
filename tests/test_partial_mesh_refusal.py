"""Unit tests for partial-mesh refusal, excluded component metrics, and fallback routing."""

from __future__ import annotations

import dataclasses
import importlib.util
import sys
from pathlib import Path

import pytest

from catpart.brep.exact_solid import extract_closed_components
from catpart.brep.exact_types import ExactStepExport, FaceGroup

REPO_ROOT = Path(__file__).resolve().parents[1]
EMITTER_SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_emitter.py"


def _load_emitter():
    spec = importlib.util.spec_from_file_location("exact_step_emitter", EMITTER_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ese = _load_emitter()

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _box_mesh(
    origin: Point = (0.0, 0.0, 0.0),
    size: Point = (10.0, 10.0, 10.0),
    *,
    face_id_offset: int = 0,
    component_id: int = 0,
    invert: bool = False,
) -> tuple[list[Point], list[Triangle], list[FaceGroup]]:
    vertices, triangles, groups = ese._box_geometry(
        origin, size, face_id_offset=face_id_offset, component_id=component_id
    )
    if invert:
        groups = [
            dataclasses.replace(
                group,
                triangles=tuple((c, b, a) for a, b, c in group.triangles),
            )
            for group in groups
        ]
        triangles = [tri for group in groups for tri in group.triangles]
    return list(vertices), list(triangles), list(groups)


def _append_mesh(
    base: tuple[list[Point], list[Triangle], list[FaceGroup]],
    extra_vertices: list[Point],
    extra_groups: list[FaceGroup],
) -> tuple[list[Point], list[Triangle], list[FaceGroup]]:
    vertices, triangles, groups = list(base[0]), list(base[1]), list(base[2])
    offset = len(vertices)
    vertices.extend(extra_vertices)
    for group in extra_groups:
        shifted = tuple(
            (a + offset, b + offset, c + offset) for a, b, c in group.triangles
        )
        groups.append(dataclasses.replace(group, triangles=shifted))
        triangles.extend(shifted)
    return vertices, triangles, groups


def _open_sheet(origin: Point = (30.0, 0.0, 0.0), size: float = 10.0, face_id: int = 10):
    x, y, z = origin
    verts: list[Point] = [
        (x, y, z),
        (x + size, y, z),
        (x + size, y + size, z),
        (x, y + size, z),
    ]
    tris = ((0, 1, 2), (0, 2, 3))
    return verts, [FaceGroup(face_id=face_id, component_id=1, triangles=tris, provenance="record")]


def _double_sided_sheet(
    origin: Point = (0.0, 0.0, 0.0),
    size: float = 5.0,
    face_id: int = 20,
) -> tuple[list[Point], list[FaceGroup]]:
    """Closed zero-volume manifold shell (flattened tetrahedron on 4 coplanar vertices)."""
    x, y, z = origin
    verts: list[Point] = [
        (x, y, z),
        (x + size, y, z),
        (x + size, y + size, z),
        (x, y + size, z),
    ]
    # Opposite diagonals (0,2) vs (1,3) give exactly 2 opposite half-edges per edge.
    tris = ((0, 1, 2), (0, 2, 3), (1, 0, 3), (1, 3, 2))
    return verts, [FaceGroup(face_id=face_id, component_id=1, triangles=tris, provenance="record")]


def _open_box(origin: Point = (20.0, 0.0, 0.0), face_id_offset: int = 10):
    verts, _, groups = _box_mesh(origin, (10.0, 10.0, 10.0), face_id_offset=face_id_offset, component_id=1)
    # Drop the top face (z = 10) to leave one planar opening.
    return verts, groups[:-1]


def _non_manifold_component(origin: Point = (30.0, 0.0, 0.0), face_id: int = 10):
    """Three triangles sharing edge (0, 1) -> non-manifold."""
    x, y, z = origin
    verts: list[Point] = [
        (x, y, z),
        (x + 10.0, y, z),
        (x + 5.0, y + 10.0, z),
        (x + 5.0, y, z + 10.0),
        (x + 5.0, y - 10.0, z),
    ]
    tris = ((0, 1, 2), (0, 1, 3), (0, 1, 4))
    return verts, [FaceGroup(face_id=face_id, component_id=1, triangles=tris, provenance="record")]


def _part_file(tmp_path: Path) -> Path:
    part = tmp_path / "part.CATPart"
    part.write_bytes(b"\0" * 32)
    return part


def _patch_geometry(monkeypatch, vertices, triangles, groups) -> None:
    monkeypatch.setattr(
        ese,
        "export_mesh_with_faces",
        lambda _data: ({"schema_version": 1}, vertices, triangles, groups),
    )


# ---------------------------------------------------------------------------
# Requirement 1: ExcludedComponent metrics in extract_closed_components
# ---------------------------------------------------------------------------


def test_excluded_component_records_metrics_for_open_and_non_manifold() -> None:
    box = _box_mesh()
    sheet_v, sheet_g = _open_sheet((30.0, 5.0, 2.0), size=8.0, face_id=10)
    nm_v, nm_g = _non_manifold_component((60.0, 0.0, 0.0), face_id=11)
    verts, _, groups = _append_mesh(_append_mesh(box, sheet_v, sheet_g), nm_v, nm_g)

    extraction = extract_closed_components(verts, groups)
    assert len(extraction.solids) == 1
    assert len(extraction.excluded) == 2

    by_reason = {item.reason: item for item in extraction.excluded}
    assert set(by_reason) == {"open", "non-manifold"}

    open_item = by_reason["open"]
    assert open_item.triangle_count == 2
    assert open_item.vertex_count == 4
    assert len(open_item.vertex_indices) == 4
    assert open_item.bbox_min == pytest.approx((30.0, 5.0, 2.0))
    assert open_item.bbox_max == pytest.approx((38.0, 13.0, 2.0))
    assert open_item.bounding_extent == pytest.approx((8.0, 8.0, 0.0))

    nm_item = by_reason["non-manifold"]
    assert nm_item.triangle_count == 3
    assert nm_item.vertex_count == 5
    assert nm_item.bounding_extent == pytest.approx((10.0, 20.0, 10.0))


def test_excluded_component_records_metrics_for_degenerate_and_orphan_void() -> None:
    box = _box_mesh()
    deg_v, deg_g = _double_sided_sheet((0.0, 0.0, 0.0), size=4.0, face_id=10)
    orphan_v, _, orphan_g = _box_mesh(
        (50.0, 0.0, 0.0), (6.0, 7.0, 8.0), face_id_offset=20, component_id=2, invert=True
    )
    verts, _, groups = _append_mesh(_append_mesh(box, deg_v, deg_g), orphan_v, orphan_g)

    extraction = extract_closed_components(verts, groups)
    assert len(extraction.solids) == 1
    by_reason = {item.reason: item for item in extraction.excluded}
    assert set(by_reason) == {"degenerate", "void-without-outer"}

    deg = by_reason["degenerate"]
    assert deg.triangle_count == 4
    assert deg.vertex_count == 4
    assert deg.bounding_extent == pytest.approx((4.0, 4.0, 0.0))

    orphan = by_reason["void-without-outer"]
    assert orphan.triangle_count == 12
    assert orphan.vertex_count == 8
    assert orphan.bounding_extent == pytest.approx((6.0, 7.0, 8.0))


# ---------------------------------------------------------------------------
# Requirement 2 & 3: Planar-cap rescue precedence & partial-mesh refusal
# ---------------------------------------------------------------------------


def test_planar_cap_rescue_takes_precedence_over_partial_refusal() -> None:
    box = _box_mesh()
    open_v, open_g = _open_box((20.0, 0.0, 0.0))
    verts, tris, groups = _append_mesh(box, open_v, open_g)

    export, _ = ese._emit_from_groups(verts, tris, groups)
    assert export.refusal is None, export.metadata
    assert export.metadata["rescue_dropped_components"] is True
    assert export.shell_count == 2


def test_unclosable_open_sheet_refuses_fail_closed() -> None:
    """Mirrors CAACafSearch: closed solid + distant open sheet refuses instead of partial STEP."""
    box = _box_mesh()
    sheet_v, sheet_g = _open_sheet((200.0, 0.0, 0.0), size=20.0)
    verts, tris, groups = _append_mesh(box, sheet_v, sheet_g)

    export, _ = ese._emit_from_groups(verts, tris, groups)
    assert export.refusal == "partial-open-components"
    assert export.step_text == ""
    assert export.metadata["kept_solid_count"] == 1
    assert export.metadata["excluded_component_count"] == 1
    rec = export.metadata["excluded_components"][0]
    assert rec["reason"] == "open"
    assert rec["triangle_count"] == 2
    assert rec["vertex_count"] == 4
    assert rec["bounding_extent"] == pytest.approx((20.0, 20.0, 0.0))


def test_non_manifold_component_alongside_closed_solid_refuses() -> None:
    box = _box_mesh()
    nm_v, nm_g = _non_manifold_component((40.0, 0.0, 0.0))
    verts, tris, groups = _append_mesh(box, nm_v, nm_g)

    export, _ = ese._emit_from_groups(verts, tris, groups)
    assert export.refusal == "partial-open-components"
    assert export.step_text == ""
    assert export.metadata["excluded_components"][0]["reason"] == "non-manifold"


# ---------------------------------------------------------------------------
# Constraint 4: Zero-volume degenerate artifacts within / outside 1e-3 mm
# ---------------------------------------------------------------------------


def test_zero_volume_degenerate_artifact_on_solid_surface_is_ignored() -> None:
    """Degenerate closed sheet within 1e-3 mm of the emitted solid does not trigger refusal."""
    box = _box_mesh()
    # Placed 0.5e-3 mm above the z=0 face, well inside x,y in [0, 10].
    deg_v, deg_g = _double_sided_sheet((2.0, 2.0, 0.5e-3), size=4.0, face_id=10)
    verts, tris, groups = _append_mesh(box, deg_v, deg_g)

    export, _ = ese._emit_from_groups(verts, tris, groups, shell_closure=False)
    assert export.refusal is None, export.metadata
    assert export.shell_count == 1
    assert export.step_text


def test_zero_volume_degenerate_artifact_away_from_solid_refuses() -> None:
    """Degenerate closed sheet > 1e-3 mm away from the emitted solid violates Rule 3 and refuses."""
    box = _box_mesh()
    # 0.01 mm off the z=0 face (> 1e-3 mm Rule 3 tolerance).
    deg_v, deg_g = _double_sided_sheet((2.0, 2.0, -0.01), size=4.0, face_id=10)
    verts, tris, groups = _append_mesh(box, deg_v, deg_g)

    export, _ = ese._emit_from_groups(verts, tris, groups, shell_closure=False)
    assert export.refusal == "partial-open-components"
    assert export.step_text == ""
    assert export.metadata["excluded_components"][0]["reason"] == "degenerate"


# ---------------------------------------------------------------------------
# Requirement 4 & 5: Stored-solid fallback routing & A/B arm
# ---------------------------------------------------------------------------


def test_partial_refusal_routes_to_stored_solids_fallback(
    tmp_path: Path, monkeypatch
) -> None:
    """When mesh export refuses partial-open-components, emit_exact_step enters stored_solids."""
    box = _box_mesh()
    sheet_v, sheet_g = _open_sheet((50.0, 0.0, 0.0), size=10.0)
    verts, tris, groups = _append_mesh(box, sheet_v, sheet_g)
    _patch_geometry(monkeypatch, verts, tris, groups)

    stored_calls: list[str] = []

    def fake_read_records(_whole):
        return ("dummy-record",)

    def fake_stored_solid_step(_data, _verts, _groups, _name, _records):
        stored_calls.append("stored_solids")
        return ExactStepExport(
            step_text="ISO-10303-21;\nEND-ISO-10303-21;\n",
            faces=(),
            shell_count=2,
            chord_vol_tol_rel=1e-6,
            refusal=None,
            metadata={"source": "stored"},
        )

    monkeypatch.setattr(ese, "read_records", fake_read_records)
    monkeypatch.setattr(ese, "stored_solid_step", fake_stored_solid_step)

    export, _, out_tris = ese.emit_exact_step(_part_file(tmp_path))
    assert stored_calls == ["stored_solids"]
    assert export.refusal is None
    assert export.metadata["road"] == "stored_solids"
    assert export.metadata["first_refusal"] == "partial-open-components"
    assert out_tris == tris


def test_partial_refusal_falls_through_to_framed_solids_and_ab_arm_bypasses(
    tmp_path: Path, monkeypatch
) -> None:
    box = _box_mesh()
    sheet_v, sheet_g = _open_sheet((50.0, 0.0, 0.0), size=10.0)
    verts, tris, groups = _append_mesh(box, sheet_v, sheet_g)
    _patch_geometry(monkeypatch, verts, tris, groups)

    monkeypatch.setattr(ese, "read_records", lambda _whole: None)
    framed_calls: list[str] = []

    def fake_framed_solid_step(_framed, _verts, _groups, _name):
        framed_calls.append("framed_solids")
        return ExactStepExport(
            step_text="ISO-10303-21;\nEND-ISO-10303-21;\n",
            faces=(),
            shell_count=2,
            chord_vol_tol_rel=1e-6,
            refusal=None,
            metadata={"source": "framed"},
        )

    monkeypatch.setattr(ese, "framed_solid_step", fake_framed_solid_step)

    # Default 'after' arm: refuses partial mesh and recovers via framed_solids.
    after, _, _ = ese.emit_exact_step(_part_file(tmp_path))
    assert framed_calls == ["framed_solids"]
    assert after.refusal is None
    assert after.metadata["road"] == "framed_solids"
    assert after.metadata["first_refusal"] == "partial-open-components"

    # A/B 'before' arm: emits partial mesh and never enters framed_solids.
    framed_calls.clear()
    before, _, _ = ese.emit_exact_step_no_partial_refusal(_part_file(tmp_path))
    assert framed_calls == []
    assert before.refusal is None
    assert before.shell_count == 1
    assert "road" not in before.metadata


def test_partial_refusal_stays_fail_closed_when_no_stored_solid_exists(
    tmp_path: Path, monkeypatch
) -> None:
    """Mirrors CAACafSearch (no valid stored solid): returns partial-open-components refusal."""
    box = _box_mesh()
    sheet_v, sheet_g = _open_sheet((200.0, 0.0, 0.0), size=20.0)
    verts, tris, groups = _append_mesh(box, sheet_v, sheet_g)
    _patch_geometry(monkeypatch, verts, tris, groups)

    monkeypatch.setattr(ese, "read_records", lambda _whole: None)
    monkeypatch.setattr(
        ese,
        "framed_solid_step",
        lambda *_args, **_kwargs: ese._refusal("framed-no-solid"),
    )

    export, _, _ = ese.emit_exact_step(_part_file(tmp_path))
    assert export.refusal == "partial-open-components"
    assert export.step_text == ""
    assert export.metadata["framed_solids"] == "framed-no-solid"


# ---------------------------------------------------------------------------
# Guardrail: ADR-0012 cavity winding preservation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("inner_inward", "expected_voids", "expected_solids"),
    [(True, 1, 0), (False, 0, 2)],
)
def test_adr0012_cavity_winding_is_preserved(
    inner_inward: bool, expected_voids: int, expected_solids: int
) -> None:
    outer = _box_mesh((0.0, 0.0, 0.0), (10.0, 10.0, 10.0), face_id_offset=0, component_id=0)
    inner_v, _, inner_g = _box_mesh(
        (2.5, 2.5, 2.5),
        (5.0, 5.0, 5.0),
        face_id_offset=6,
        component_id=1,
        invert=inner_inward,
    )
    verts, tris, groups = _append_mesh(outer, inner_v, inner_g)

    export, _ = ese._emit_from_groups(verts, tris, groups)
    assert export.refusal is None, export.metadata
    assert export.step_text.count("BREP_WITH_VOIDS(") == expected_voids
    assert export.step_text.count("MANIFOLD_SOLID_BREP(") == expected_solids
