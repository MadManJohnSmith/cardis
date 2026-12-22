"""Corpus-free pin for the N-234 bag-rep Cube fixture (#817)."""

from __future__ import annotations

import struct

from catpart.geometry import display
from catpart.geometry.export import _export_data
from fixtures_gen import (
    BAGREP_CUBE_ARRAY_GAP,
    BAGREP_CUBE_POINTS,
    build_bagrep_cube_fixture,
)


def test_cube_fixture_is_the_17_point_bagrep_array() -> None:
    data = build_bagrep_cube_fixture()
    assert data == build_bagrep_cube_fixture()
    scan = display.scan_part(data)
    assert scan is not None
    assert scan.bagrep_arrays == 1
    assert scan.bagrep_floats == 51
    assert scan.bagrep_points == 17
    assert scan.points == BAGREP_CUBE_POINTS
    assert scan.segments == ()


def test_cube_fixture_array_starts_after_the_sag_header() -> None:
    # C5: the point array starts after the sag scalar, never on it (the
    # old shift read the scalar as the first coordinate).
    data = build_bagrep_cube_fixture()
    first = struct.pack("<3f", *BAGREP_CUBE_POINTS[0])
    gap = BAGREP_CUBE_ARRAY_GAP
    at = data.find(gap + first)
    assert at >= 0
    assert struct.unpack_from("<f", data, at + len(gap) - 4)[0] == struct.unpack("<f", struct.pack("<f", 0.2))[0]


def test_cube_fixture_exports_no_triangles() -> None:
    summary, vertices, triangles = _export_data(build_bagrep_cube_fixture())
    assert vertices == []
    assert triangles == []
    block = summary["no_surface_display"]
    assert block["bagrep_arrays"] == 1
    assert block["bagrep_points"] == 17
    assert block["sources"] == ["bagrep-f32-points"]
