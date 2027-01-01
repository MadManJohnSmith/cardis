"""#1410: a partial export gives way to the stored solid, and is never lost."""

from __future__ import annotations

import pytest

from tests.test_exact_no_closed_shell_rescue import _closed_box, _closed_plus_sheet, _emit, ese
from tests.test_framed_solid import solid_cube


def _with_sheet(x: float, z: float):
    """A 10 mm box and a loose 2 mm square sheet."""
    mesh = _closed_box()
    corners = [(x, 4.0, z), (x + 2.0, 4.0, z), (x + 2.0, 6.0, z), (x, 6.0, z)]
    face = mesh.groups[0]
    a, b, c, d = (mesh.vertex(point) for point in corners)
    mesh.groups.append(
        type(face)(face_id=6, component_id=0, triangles=((a, b, c), (a, c, d)),
                   provenance=face.provenance)
    )
    return mesh


@pytest.mark.parametrize(
    ("x", "z", "off"),
    [
        (4.0, 10.0, False),  # lying on the top face: Rule 3 may pass (#1410 refused it)
        (4.0, 10.5, True),  # half a millimetre above the top face
        (30.0, 0.0, True),
    ],
)
def test_only_a_sheet_surely_off_the_solid_is_marked(x: float, z: float, off: bool) -> None:
    export, _ = _emit(_with_sheet(x, z), rescue_no_closed_shell=False)
    assert export.refusal is None and export.step_text
    assert export.metadata.get("excluded_off_solid", False) is off


def test_a_whole_export_is_not_marked() -> None:
    export, _ = _emit(_closed_box())
    assert "excluded_off_solid" not in export.metadata


def _emit_part(monkeypatch, tmp_path, mesh, write):
    """``emit_exact_step`` on ``mesh``, with ``write`` as the framed-solid road."""
    triangles = [t for g in mesh.groups for t in g.triangles]
    monkeypatch.setattr(
        ese, "export_mesh_with_faces", lambda data: (None, mesh.vertices, triangles, mesh.groups)
    )
    monkeypatch.setattr(ese, "read_records", lambda data: None)
    monkeypatch.setattr(ese, "framed_solid_step", write)
    part = tmp_path / "part.CATPart"
    part.write_bytes(solid_cube()[0].part(by_id=False))
    return ese.emit_exact_step(part)[0]


def test_the_stored_solid_replaces_a_partial_export(monkeypatch, tmp_path) -> None:
    stored, _ = _emit(_closed_box())
    export = _emit_part(monkeypatch, tmp_path, _closed_plus_sheet(), lambda *a: stored)
    assert export.step_text == stored.step_text
    assert export.metadata["first_refusal"] == "partial-open-components"
    assert export.metadata["road"] == "framed_solids"


def _refused(*_args):
    return ese._refusal("stored-solid: no-store")


def _broken(*_args):
    raise ValueError("unreadable")


@pytest.mark.parametrize("write", [_refused, _broken])
def test_a_partial_export_stays_when_no_stored_solid_is_written(
    write, monkeypatch, tmp_path
) -> None:
    export = _emit_part(monkeypatch, tmp_path, _closed_plus_sheet(), write)
    assert export.refusal is None and export.step_text


def test_a_sheet_on_the_solid_never_asks_for_the_stored_solid(monkeypatch, tmp_path) -> None:
    def never(*_args):
        pytest.fail("asked for the stored solid")

    export = _emit_part(monkeypatch, tmp_path, _with_sheet(4.0, 10.0), never)
    assert export.refusal is None and export.step_text
