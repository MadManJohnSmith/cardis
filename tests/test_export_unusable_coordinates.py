"""Exporters on coordinates a mesh format cannot hold."""

import io
import json
import struct

import pytest

from catpart.export import export_mesh, write_binary_glb, writer
from catpart.geometry.errors import ExportError

TRIANGLE = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]


def _document(vertices, faces):
    out = io.BytesIO()
    write_binary_glb(out, vertices, faces)
    data = out.getvalue()
    length = struct.unpack_from("<I", data, 12)[0]

    def reject(token):
        raise AssertionError(f"{token} in glTF JSON")

    return json.loads(data[20 : 20 + length], parse_constant=reject), data[28 + length :]


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_glb_drops_triangles_with_a_nonfinite_vertex(value):
    doc, binary = _document(TRIANGLE + [(value, 2.0, 2.0)], [(0, 1, 2), (1, 3, 2)])
    assert doc["accessors"][1]["count"] == 3
    assert doc["accessors"][0]["max"] == [1.0, 1.0, 0.0]
    assert struct.unpack_from("<3I", binary, 48) == (0, 1, 2)
    assert all(v - v == 0 for v in struct.unpack_from("<12f", binary))


def test_glb_without_a_usable_vertex_is_an_empty_scene():
    doc, binary = _document([(float("inf"), 0.0, 0.0)], [])
    assert doc["scenes"] == [{}] and binary == b""


@pytest.mark.parametrize("fmt", ["ply", "stl", "glb"])
def test_a_scale_beyond_float32_is_a_classified_error(tmp_path, monkeypatch, fmt):
    part = tmp_path / "in.CATPart"
    part.write_bytes(b"x")
    monkeypatch.setattr(writer, "_export_data", lambda data: ({}, TRIANGLE, [(0, 1, 2)]))
    out = tmp_path / f"out.{fmt}"
    with pytest.raises(ExportError) as caught:
        export_mesh(part, out, scale=1e40)
    assert caught.value.error_class == "coordinate-out-of-range"
    assert list(tmp_path.iterdir()) == [part]
