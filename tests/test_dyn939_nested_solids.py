"""Unit tests for scripts/triage/dyn939_nested_solids.py (OCCT-free)."""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

from catpart.brep.exact_types import ExactStepExport, FaceGroup
from catpart.brep.shell_closure import _components, close_shells
from catpart.geometry.mesh import signed_volume

REPO_ROOT = Path(__file__).resolve().parents[1]
TRIAGE_DIR = REPO_ROOT / "scripts" / "triage"


def _load_dyn939():
    if str(TRIAGE_DIR) not in sys.path:
        sys.path.insert(0, str(TRIAGE_DIR))
    spec = importlib.util.spec_from_file_location(
        "dyn939_nested_solids", TRIAGE_DIR / "dyn939_nested_solids.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["dyn939_nested_solids"] = mod
    spec.loader.exec_module(mod)
    return mod


def _box_mesh(
    x0: float,
    y0: float,
    z0: float,
    x1: float,
    y1: float,
    z1: float,
    *,
    offset: int = 0,
    drop_top: bool = False,
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    verts = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    o = offset
    faces = [
        [(o + 0, o + 2, o + 1), (o + 0, o + 3, o + 2)],  # bottom (-z)
        [(o + 0, o + 1, o + 5), (o + 0, o + 5, o + 4)],  # front (-y)
        [(o + 1, o + 2, o + 6), (o + 1, o + 6, o + 5)],  # right (+x)
        [(o + 2, o + 3, o + 7), (o + 2, o + 7, o + 6)],  # back (+y)
        [(o + 3, o + 0, o + 4), (o + 3, o + 4, o + 7)],  # left (-x)
    ]
    if not drop_top:
        faces.append([(o + 4, o + 5, o + 6), (o + 4, o + 6, o + 7)])  # top (+z)
    tris = [t for f in faces for t in f]
    return verts, tris


def test_outer_capped_housing_with_preclosed_inner_pin_reports_wall_as_solid_zero() -> None:
    """Reproduces the 3 pin-header pattern: outer housing capped, inner pin pre-closed."""
    mod = _load_dyn939()
    outer_v, outer_t = _box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0, offset=0, drop_top=True)
    # Pin partially inside outer housing and sticking out the side so Gate 3 allows the outer cap
    pin_v, pin_t = _box_mesh(4.0, 4.0, -2.0, 6.0, 6.0, 6.0, offset=len(outer_v), drop_top=False)
    vertices = outer_v + pin_v
    groups = (
        FaceGroup(face_id=0, component_id=0, triangles=tuple(outer_t), provenance="segmented"),
        FaceGroup(face_id=1, component_id=1, triangles=tuple(pin_t), provenance="segmented"),
    )
    res = close_shells(vertices, groups, allow_planar_caps=True)
    assert res.refused is None
    assert len(res.planar_caps) == 1
    assert res.capped_solid_indices == (0,)
    assert res.planar_caps[0].solid_index == 0

    flat = [t for g in res.face_groups for t in g.triangles]
    solids = [[flat[i] for i in member] for member in _components([(0, t) for t in flat])]
    assert len(solids) == 2
    volumes = [signed_volume(res.vertices, s) for s in solids]
    pairs = mod.nested_pairs_mesh(res.vertices, solids, volumes)
    assert len(pairs) == 1
    small_idx, large_idx, share = pairs[0]
    assert small_idx == 1 and large_idx == 0 and share > 0.0
    # Outer solid (0) was capped, inner pin (1) was NOT -> wall_as_solid must be 0.
    assert mod._wall_as_solid(pairs, set(res.capped_solid_indices)) == 0
    # Conversely, if the nested inner solid (1) were capped -> wall_as_solid must be 1.
    assert mod._wall_as_solid(pairs, {1}) == 1


def test_scan_part_uses_occt_nested_pairs_for_non_mesh_roads(monkeypatch, tmp_path) -> None:
    """stored_solids and framed_solids roads invoke occt_nested_pairs instead of []."""
    mod = _load_dyn939()
    sys.path.insert(0, str(TRIAGE_DIR))
    import exact_step_emitter

    box_v, box_t = _box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    calls: list[tuple[str, str | None]] = []

    def fake_emit(_path):
        export = ExactStepExport(
            step_text="ISO-10303-21;\nEND-ISO-10303-21;\n",
            shell_count=2,
            metadata={"road": "stored_solids", "stored_solids": 2, "shell_closure_planar_caps": 0},
        )
        return export, box_v, box_t

    def fake_occt_nested_pairs(step_text, *, occ_python=None, **kwargs):
        calls.append((step_text, occ_python))
        return [(1, 0, 0.425)]

    monkeypatch.setattr(exact_step_emitter, "emit_exact_step", fake_emit)
    monkeypatch.setattr(mod, "occt_nested_pairs", fake_occt_nested_pairs)

    part = {"sha256": "a" * 64, "local_path": "dummy.CATPart"}
    row = mod._scan_part((str(tmp_path), part, "/fake/occ/python"))
    assert len(calls) == 1
    assert calls[0][1] == "/fake/occ/python"
    assert row["road"] == "stored_solids"
    assert row["n_solids"] == "2"
    assert row["nested_pairs"] == "1"
    assert row["max_inside_share"] == "0.425"
    assert row["wall_as_solid"] == "0"


def test_dyn939_check_passes_without_occt() -> None:
    mod = _load_dyn939()
    assert mod.check() == 0


def test_check_rejects_a_nested_capped_row_with_wall_as_solid_zero(monkeypatch, tmp_path) -> None:
    mod = _load_dyn939()
    with mod.base.OUT.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    row = next(r for r in rows if r["wall_as_solid"] == "1")
    row["wall_as_solid"] = "0"
    tampered = tmp_path / "nested.csv"
    with tampered.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, mod.HEADER, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    monkeypatch.setattr(mod.base, "OUT", tampered)
    assert mod.check() == 1
