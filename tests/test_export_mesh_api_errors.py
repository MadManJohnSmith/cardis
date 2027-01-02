"""``catpart.export_mesh`` fails with ``ExportError``, never a bare exception.

The command line checks for empty files before it calls the library, so these
paths are only reached by code that imports ``export_mesh``.
"""

from __future__ import annotations

import pytest

from catpart import export_mesh
from catpart.export import resolve_export_scale
from catpart.geometry.errors import ExportError
from fixtures_gen import build_fixture


def _part(tmp_path):
    part = tmp_path / "part.CATPart"
    part.write_bytes(build_fixture("part", variant="geometry"))
    return part


def test_empty_file_is_a_classified_failure(tmp_path):
    empty = tmp_path / "empty.CATPart"
    empty.write_bytes(b"")
    with pytest.raises(ExportError) as caught:
        export_mesh(empty, tmp_path / "out.ply")
    assert caught.value.error_class == "missing-geometry-store"
    assert not (tmp_path / "out.ply").exists()


def test_missing_input_is_unreadable_file(tmp_path):
    with pytest.raises(ExportError) as caught:
        export_mesh(tmp_path / "absent.CATPart", tmp_path / "out.ply")
    assert caught.value.error_class == "unreadable-file"


def test_unwritable_output_is_io_error(tmp_path):
    out = tmp_path / "no-such-dir" / "out.stl"
    with pytest.raises(ExportError) as caught:
        export_mesh(_part(tmp_path), out)
    assert caught.value.error_class == "io-error"
    assert not out.parent.exists()


def test_scale_multiplies_vertices_and_is_reported(tmp_path):
    part = _part(tmp_path)

    def xs(path):
        return [
            float(line.split()[1])
            for line in path.read_text().splitlines()
            if line.startswith("v ")
        ]

    plain = export_mesh(part, tmp_path / "plain.obj")
    doubled = export_mesh(part, tmp_path / "doubled.obj", scale=2)
    assert "scale_factor" not in plain
    assert (doubled["export_unit"], doubled["scale_factor"]) == ("custom", 2.0)
    assert xs(tmp_path / "doubled.obj") == pytest.approx(
        [2 * x for x in xs(tmp_path / "plain.obj")]
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"unit": "mm", "scale": 1.0},
        {"unit": "ft"},
        {"scale": 0},
        {"scale": -1.0},
        {"scale": float("nan")},
        {"scale": float("inf")},
    ],
)
def test_bad_unit_or_scale_is_a_value_error(kwargs):
    with pytest.raises(ValueError):
        resolve_export_scale(**kwargs)


def test_unit_names_ignore_case():
    assert resolve_export_scale(unit="M") == ("m", 0.001)
