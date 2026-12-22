"""Corpus-free pin for the N-234 bag-rep Cube fixture (#817)."""

from __future__ import annotations

import itertools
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


def test_cube_fixture_array_is_the_box() -> None:
    # The points start right after the sag of the header, and every one of
    # them is a corner of the 240 x 140 x 20 box. The word after the array is
    # a zero, so only the header says where the array ends.
    data = build_bagrep_cube_fixture()
    first = struct.pack("<3f", *BAGREP_CUBE_POINTS[0])
    gap = BAGREP_CUBE_ARRAY_GAP
    at = data.find(gap + first)
    assert at >= 0
    start = at + len(gap)
    assert struct.unpack_from("<f", data, start - 4) == struct.unpack("<f", struct.pack("<f", 0.2))
    assert struct.unpack_from("<f", data, start + 12 * len(BAGREP_CUBE_POINTS)) == (0.0,)
    points = display.scan_part(data).points
    axes = [sorted({point[axis] for point in points}) for axis in range(3)]
    assert axes == [[-120.0, 120.0], [-70.0, 70.0], [0.0, 20.0]]
    assert set(points[:8]) == set(points) == set(itertools.product(*axes))


def test_cube_fixture_exports_no_triangles() -> None:
    summary, vertices, triangles = _export_data(build_bagrep_cube_fixture())
    assert vertices == []
    assert triangles == []
    block = summary["no_surface_display"]
    assert block["bagrep_arrays"] == 1
    assert block["bagrep_points"] == 17
    assert block["sources"] == ["bagrep-f32-points"]
