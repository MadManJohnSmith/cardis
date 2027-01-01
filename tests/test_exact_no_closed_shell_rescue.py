"""dyn-126: fail-closed planar-cap rescue for no-closed-shell parts.

The rescue is a second, opt-in closure attempt in the exact emitter: the
pre-dyn-126 no-cap pass runs first, and only when it finds zero closed
components does the emitter ask :func:`close_shells` for planar caps.
Caps are added only when ``close_shells`` can close *every* component of
the part and its through-geometry gate accepts the cap polygon.  The
independent OCCT validator (Rule 1/2/3 of the pre-registered metric) is
still the acceptance authority; this silo only proves the emitter's
half.

Positives build real meshes and validate them with the dedicated OCCT
interpreter (skipped only when that interpreter is absent, as in CI).
Negatives run everywhere and prove the rescue stays fail-closed: a flat
sheet, a non-planar boundary, and the explicit off switch.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
EMITTER_SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_emitter.py"
VALIDATOR_SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_validate.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


ese = _load("exact_step_emitter", EMITTER_SCRIPT)
esv = _load("exact_step_validate", VALIDATOR_SCRIPT)

from catpart.brep.exact_types import FaceGroup  # noqa: E402

Point = tuple[float, float, float]


def _occ_available() -> bool:
    try:
        esv._resolve_occ_python(None)
    except RuntimeError:
        return False
    return True


requires_occt = pytest.mark.skipif(
    not _occ_available(), reason="independent OCCT interpreter not installed"
)


class _Mesh:
    """Minimal quad mesh with one FaceGroup per planar face."""

    def __init__(self) -> None:
        self.vertices: list[Point] = []
        self.groups: list[FaceGroup] = []
        self._index: dict[Point, int] = {}

    def vertex(self, point: Point) -> int:
        if point not in self._index:
            self._index[point] = len(self.vertices)
            self.vertices.append(point)
        return self._index[point]

    def add_quad(self, quad: list[Point]) -> None:
        indices = [self.vertex(point) for point in quad]
        a, b, c, d = indices
        self.groups.append(
            FaceGroup(
                face_id=len(self.groups),
                component_id=0,
                triangles=((a, b, c), (a, c, d)),
                provenance="record",
            )
        )


def _open_box(*, missing_bottom: bool = False) -> _Mesh:
    """A 10 mm box missing its top face (and optionally its bottom)."""
    x0 = y0 = 0.0
    x1 = y1 = z1 = 10.0
    z0 = 0.0
    mesh = _Mesh()
    if not missing_bottom:
        mesh.add_quad([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)])
    mesh.add_quad(
        [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]
    )
    mesh.add_quad(
        [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]
    )
    mesh.add_quad(
        [(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)]
    )
    mesh.add_quad(
        [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)]
    )
    return mesh


def _closed_box() -> _Mesh:
    x0 = y0 = z0 = 0.0
    x1 = y1 = z1 = 10.0
    mesh = _Mesh()
    mesh.add_quad([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)])
    mesh.add_quad([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)])
    mesh.add_quad([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)])
    mesh.add_quad([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)])
    mesh.add_quad([(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)])
    mesh.add_quad([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)])
    return mesh


def _add_open_box(mesh: _Mesh, origin: Point) -> None:
    """Add a 10 mm box missing its top face at ``origin``."""
    x0, y0, z0 = origin
    x1, y1, z1 = x0 + 10.0, y0 + 10.0, z0 + 10.0
    mesh.add_quad([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)])
    mesh.add_quad([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)])
    mesh.add_quad([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)])
    mesh.add_quad([(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)])
    mesh.add_quad([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)])


def _closed_plus_open() -> _Mesh:
    """One closed box plus a separate open box (the dropped-component case)."""
    mesh = _closed_box()
    _add_open_box(mesh, (20.0, 0.0, 0.0))
    return mesh


def _closed_plus_sheet() -> _Mesh:
    """One closed box plus a separate flat sheet that cannot be capped."""
    mesh = _closed_box()
    x, y, z = 30.0, 0.0, 0.0
    a = mesh.vertex((x, y, z))
    b = mesh.vertex((x + 10.0, y, z))
    c = mesh.vertex((x + 10.0, y + 10.0, z))
    d = mesh.vertex((x, y + 10.0, z))
    mesh.groups.append(
        FaceGroup(
            face_id=len(mesh.groups),
            component_id=0,
            triangles=((a, b, c), (a, c, d)),
            provenance="record",
        )
    )
    return mesh


def _flat_sheet() -> _Mesh:
    mesh = _Mesh()
    a = mesh.vertex((0.0, 0.0, 0.0))
    b = mesh.vertex((10.0, 0.0, 0.0))
    c = mesh.vertex((10.0, 10.0, 0.0))
    d = mesh.vertex((0.0, 10.0, 0.0))
    mesh.groups.append(
        FaceGroup(
            face_id=0,
            component_id=0,
            triangles=((a, b, c), (a, c, d)),
            provenance="record",
        )
    )
    return mesh


def _emit(mesh: _Mesh, **kwargs):
    triangles = [triangle for group in mesh.groups for triangle in group.triangles]
    return ese._emit_from_groups(mesh.vertices, triangles, mesh.groups, **kwargs)


def _validate(export, vertices, triangles, tmp_path: Path):
    assert export.step_text
    step_path = tmp_path / "rescue.stp"
    step_path.write_text(export.step_text, encoding="utf-8")
    validator = esv.PersistentOCCTValidator(esv._resolve_occ_python(None))
    with validator:
        return esv.validate_exact_step(
            validator,
            step_path,
            vertices=[list(vertex) for vertex in vertices],
            triangles=[list(triangle) for triangle in triangles],
            chord_tol=export.chord_vol_tol_rel,
        )


@requires_occt
@pytest.mark.parametrize(
    ("name", "mesh_factory", "expected_caps"),
    [
        ("missing_top", _open_box, 1),
        ("missing_top_and_bottom", lambda: _open_box(missing_bottom=True), 2),
    ],
)
def test_rescue_closes_planar_shells_and_validates(
    name: str, mesh_factory, expected_caps: int, tmp_path: Path
) -> None:
    mesh = mesh_factory()
    export, triangles = _emit(mesh)
    assert export.refusal is None, (name, export.refusal)
    assert export.metadata["rescue_no_closed_shell"] is True
    assert export.metadata["shell_closure_planar_caps"] == expected_caps
    assert len(export.step_text) > 0

    result = _validate(export, mesh.vertices, triangles, tmp_path)
    assert result.ok, (name, result.refusal)
    assert result.rule1_ok and result.rule2_ok and result.rule3_ok
    assert result.n_solids >= 1
    assert result.max_vertex_dist_mm <= 1e-3
    assert result.rel_volume_err <= result.volume_tol_rel


@requires_occt
def test_dropped_component_is_capped_and_validates(tmp_path: Path) -> None:
    """A closed component must not silence the cap rescue for the others."""
    mesh = _closed_plus_open()
    export, triangles = _emit(mesh)
    assert export.refusal is None
    assert export.metadata["rescue_dropped_components"] is True
    assert export.metadata["shell_closure_planar_caps"] == 1
    assert export.shell_count == 2

    result = _validate(export, mesh.vertices, triangles, tmp_path)
    assert result.ok, result.refusal
    assert result.n_solids == 2


def test_dropped_component_rescue_is_off_switchable() -> None:
    mesh = _closed_plus_open()
    export, _ = _emit(mesh, rescue_no_closed_shell=False)
    assert export.refusal == "open-component-excluded"
    assert export.step_text == ""
    assert "rescue_dropped_components" not in export.metadata
    assert export.metadata["shell_closure_planar_caps"] == 0
    assert export.metadata["excluded_component_count"] == 1


def test_unclosable_dropped_component_keeps_the_first_export() -> None:
    """An unclosable excluded component must refuse fail-closed rather than emit a partial solid."""
    mesh = _closed_plus_sheet()
    before, before_triangles = _emit(mesh, rescue_no_closed_shell=False)
    after, after_triangles = _emit(mesh)
    assert before.refusal == "open-component-excluded"
    assert after.refusal == "open-component-excluded"
    assert before.step_text == "" and after.step_text == ""
    assert after_triangles == before_triangles
    assert "rescue_dropped_components" not in after.metadata
    assert after.metadata["excluded_component_count"] == 1


def test_coplanar_excluded_sheet_keeps_the_first_export() -> None:
    """An excluded sheet whose vertices lie on the emitted solid must not be falsely refused."""
    mesh = _closed_box()
    # Add an open duplicate sheet sitting right on the z=0 face (distinct vertices).
    a = mesh.vertex((2.0, 2.0, 0.0))
    b = mesh.vertex((8.0, 2.0, 0.0))
    c = mesh.vertex((8.0, 8.0, 0.0))
    d = mesh.vertex((2.0, 8.0, 0.0))
    mesh.groups.append(
        FaceGroup(
            face_id=len(mesh.groups),
            component_id=0,
            triangles=((a, b, c), (a, c, d)),
            provenance="record",
        )
    )
    export, _triangles = _emit(mesh)
    assert export.refusal is None
    assert export.step_text
    assert export.shell_count == 1


def _box_with_top_pyramid(loose_z_offset: float) -> _Mesh:
    """10 mm box with a tiny pyramid (h=0.0009, w=0.005) in its top FaceGroup + loose triangle."""
    mesh = _Mesh()
    # Five flat box faces (bottom and four sides)
    mesh.add_quad([(0.0, 0.0, 0.0), (0.0, 10.0, 0.0), (10.0, 10.0, 0.0), (10.0, 0.0, 0.0)])
    mesh.add_quad([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 0.0, 10.0), (0.0, 0.0, 10.0)])
    mesh.add_quad([(0.0, 10.0, 0.0), (0.0, 10.0, 10.0), (10.0, 10.0, 10.0), (10.0, 10.0, 0.0)])
    mesh.add_quad([(0.0, 0.0, 0.0), (0.0, 0.0, 10.0), (0.0, 10.0, 10.0), (0.0, 10.0, 0.0)])
    mesh.add_quad([(10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (10.0, 10.0, 10.0), (10.0, 0.0, 10.0)])

    # Top face at z=10 with a tiny pyramid (h=0.0009, w=0.005) centered at (5, 5),
    # all in one FaceGroup so refine_face_groups fits a PLANE and
    # _split_nonplanar_plane_faces splits it during rendering.
    half = 0.005 / 2.0
    apex_z = 10.0 + 0.0009
    o0 = mesh.vertex((0.0, 0.0, 10.0))
    o1 = mesh.vertex((10.0, 0.0, 10.0))
    o2 = mesh.vertex((10.0, 10.0, 10.0))
    o3 = mesh.vertex((0.0, 10.0, 10.0))
    i0 = mesh.vertex((5.0 - half, 5.0 - half, 10.0))
    i1 = mesh.vertex((5.0 + half, 5.0 - half, 10.0))
    i2 = mesh.vertex((5.0 + half, 5.0 + half, 10.0))
    i3 = mesh.vertex((5.0 - half, 5.0 + half, 10.0))
    apex = mesh.vertex((5.0, 5.0, apex_z))
    top_tris = (
        (o0, o1, i1),
        (o0, i1, i0),
        (o1, o2, i2),
        (o1, i2, i1),
        (o2, o3, i3),
        (o2, i3, i2),
        (o3, o0, i0),
        (o3, i0, i3),
        (i0, i1, apex),
        (i1, i2, apex),
        (i2, i3, apex),
        (i3, i0, apex),
    )
    mesh.groups.append(
        FaceGroup(
            face_id=len(mesh.groups),
            component_id=0,
            triangles=top_tris,
            provenance="record",
        )
    )

    # Loose open triangle ``loose_z_offset`` above the pyramid apex.
    z = apex_z + loose_z_offset
    la = mesh.vertex((5.0, 5.0, z))
    lb = mesh.vertex((5.0 + 0.0005, 5.0, z))
    lc = mesh.vertex((5.0, 5.0 + 0.0005, z))
    mesh.groups.append(
        FaceGroup(
            face_id=len(mesh.groups),
            component_id=0,
            triangles=((la, lb, lc),),
            provenance="record",
        )
    )
    return mesh


def test_split_nonplanar_plane_face_pyramid_does_not_falsely_refuse() -> None:
    """A loose triangle 0.0005 mm above a split-plane pyramid must not be refused."""
    mesh = _box_with_top_pyramid(loose_z_offset=0.0005)
    export, _triangles = _emit(mesh)
    assert export.refusal is None, export.metadata
    assert export.step_text
    assert export.shell_count == 1
    # Confirm _split_nonplanar_plane_faces actually split the top face into per-triangle planes.
    plane_count = export.step_text.count("= PLANE(") + export.step_text.count("=PLANE(")
    assert plane_count > 6

    # Negative control: a loose triangle 0.002 mm above the pyramid apex still refuses.
    far_mesh = _box_with_top_pyramid(loose_z_offset=0.002)
    far_export, _ = _emit(far_mesh)
    assert far_export.refusal == "open-component-excluded"
    assert far_export.step_text == ""


def test_rescue_is_off_switchable() -> None:
    mesh = _open_box()
    export, _ = _emit(mesh, rescue_no_closed_shell=False)
    assert export.refusal == "no-closed-shell"
    assert export.step_text == ""
    assert "rescue_no_closed_shell" not in export.metadata


def test_closed_part_never_takes_the_rescue_path() -> None:
    mesh = _closed_box()
    after, after_triangles = _emit(mesh)
    before, before_triangles = _emit(mesh, rescue_no_closed_shell=False)
    assert after.refusal is None and before.refusal is None
    assert after.step_text == before.step_text
    assert after_triangles == before_triangles
    assert "rescue_no_closed_shell" not in after.metadata
    assert after.metadata["shell_closure_planar_caps"] == 0


def _box_in_a_box(inner_inward: bool) -> _Mesh:
    outer, _, outer_groups = ese._box_geometry()
    inner, _, inner_groups = ese._box_geometry(
        (2.5, 2.5, 2.5), (5.0, 5.0, 5.0), face_id_offset=6, component_id=1
    )
    mesh = _Mesh()
    mesh.vertices = [*outer, *inner]
    step = -1 if inner_inward else 1
    mesh.groups = [
        *outer_groups,
        *(
            dataclasses.replace(
                group, triangles=tuple(tuple(v + 8 for v in tri[::step]) for tri in group.triangles)
            )
            for group in inner_groups
        ),
    ]
    return mesh


@pytest.mark.parametrize(
    ("inner_inward", "voids", "solids", "volume"),
    [(True, 1, 0, 1000.0 - 125.0), (False, 0, 2, 1000.0 + 125.0)],
)
def test_the_winding_of_an_inner_shell_says_if_it_is_a_cavity(
    inner_inward: bool, voids: int, solids: int, volume: float
) -> None:
    # ADR-0012: the STEP and the Rule 3 reference volume agree on it.
    mesh = _box_in_a_box(inner_inward)
    export, triangles = _emit(mesh)
    assert export.refusal is None
    assert export.step_text.count("BREP_WITH_VOIDS(") == voids
    assert export.step_text.count("MANIFOLD_SOLID_BREP(") == solids
    assert esv._signed_mesh_volume_mm3(mesh.vertices, triangles) == pytest.approx(volume)


def _split_faces(mesh: _Mesh, faces: range) -> _Mesh:
    """Give each of ``faces`` its own vertices, so that only a weld closes the shell."""
    split = _Mesh()
    split.vertices, split.groups = list(mesh.vertices), list(mesh.groups)
    for index in faces:
        group = split.groups[index]
        own = {}
        for v in {v for tri in group.triangles for v in tri}:
            own[v] = len(split.vertices)
            split.vertices.append(split.vertices[v])
        split.groups[index] = dataclasses.replace(
            group, triangles=tuple(tuple(own[v] for v in tri) for tri in group.triangles)
        )
    return split


@pytest.mark.parametrize("faces", [range(6), range(6, 12)], ids=["outer", "inner"])
def test_a_cavity_is_kept_when_a_shell_closes_by_weld(faces: range) -> None:
    export, _ = _emit(_split_faces(_box_in_a_box(True), faces))
    assert export.refusal is None
    assert export.step_text.count("BREP_WITH_VOIDS(") == 1


def test_an_inner_shell_with_mixed_winding_is_a_body() -> None:
    mesh = _split_faces(_box_in_a_box(True), range(6, 7))
    odd = mesh.groups[-1]
    mesh.groups[-1] = dataclasses.replace(
        odd, triangles=tuple(tri[::-1] for tri in odd.triangles)
    )
    export, _ = _emit(mesh)
    assert export.refusal is None
    assert export.step_text.count("MANIFOLD_SOLID_BREP(") == 2


@requires_occt
def test_rule3_accepts_a_cavity_only_where_the_file_has_one(tmp_path: Path) -> None:
    cavity, body = _box_in_a_box(True), _box_in_a_box(False)
    (cavity_step, cavity_mesh), (body_step, body_mesh) = _emit(cavity), _emit(body)
    for export, mesh in ((cavity_step, cavity_mesh), (body_step, body_mesh)):
        result = _validate(export, cavity.vertices, mesh, tmp_path)
        assert result.ok, result.refusal
    for export, mesh in ((cavity_step, body_mesh), (body_step, cavity_mesh)):
        assert not _validate(export, cavity.vertices, mesh, tmp_path).rule3_ok


def test_flat_sheet_is_not_capped_into_a_solid() -> None:
    mesh = _flat_sheet()
    export, _ = _emit(mesh)
    assert export.refusal == "no-closed-shell"
    assert export.step_text == ""
    assert export.metadata["rescue_no_closed_shell"] is True
    assert export.metadata["shell_closure_planar_caps"] == 0


def test_non_planar_boundary_is_refused() -> None:
    mesh = _open_box()
    # Lift one top corner: the top boundary loop is no longer planar and
    # the cap gate must refuse rather than invent a plane.
    mesh.vertices[mesh.vertices.index((10.0, 10.0, 10.0))] = (10.0, 10.0, 11.0)
    export, _ = _emit(mesh)
    assert export.refusal is not None
    assert export.step_text == ""
    assert export.metadata["rescue_no_closed_shell"] is True
    assert export.metadata["shell_closure_planar_caps"] == 0


def test_non_positive_mesh_volume_is_refused_before_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A part whose emitted mesh has non-positive signed volume refuses fail-closed."""
    outer, _, outer_groups = ese._box_geometry()
    inverted_triangles = [
        (c, b, a) for group in outer_groups for a, b, c in group.triangles
    ]
    monkeypatch.setattr(
        ese,
        "export_mesh_with_faces",
        lambda _data: ({}, outer, inverted_triangles, outer_groups),
    )
    monkeypatch.setattr(
        ese,
        "_emit_from_groups",
        lambda *args, **kwargs: (
            ese.ExactStepExport(
                step_text="ISO-10303-21;\nEND-ISO-10303-21;\n",
                faces=(),
                shell_count=1,
                chord_vol_tol_rel=1e-6,
            ),
            inverted_triangles,
        ),
    )
    part = tmp_path / "inverted.CATPart"
    part.write_bytes(b"\0" * 16)
    export, _vertices, _triangles = ese.emit_exact_step(part, use_stored_solids=False)
    assert export.refusal == "non-positive-mesh-volume"
    assert export.step_text == ""
    assert export.metadata["mesh_volume_mm3"] < 0.0
