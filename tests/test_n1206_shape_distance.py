"""The shape check sees a solid that is longer than its mesh (#1206)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/triage/n1206_shape_distance.py"
_spec = importlib.util.spec_from_file_location("n1206_shape_distance", SCRIPT)
assert _spec is not None and _spec.loader is not None
shape = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(shape)


def _strip(length: int) -> tuple[list, list]:
    """A flat strip along x, 1 mm wide, two triangles per millimetre."""
    vertices = [[float(x), float(y), 0.0] for x in range(length + 1) for y in (0, 1)]
    triangles = []
    for k in range(0, 2 * length, 2):
        triangles += [[k, k + 1, k + 2], [k + 1, k + 3, k + 2]]
    return vertices, triangles


def test_the_control_drops_only_the_end_of_the_longest_side() -> None:
    vertices, triangles = _strip(20)
    kept = shape.without_the_end(vertices, triangles)
    assert kept == triangles[:36]


def test_the_samples_are_a_grid_with_the_corners() -> None:
    corners = [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0]]
    points = shape.sample_points(corners, [[0, 1, 2]], steps=2)
    middles = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [1.0, 1.0, 0.0]]
    assert sorted(points) == sorted(corners + middles)
    assert len(shape.sample_points(corners, [[0, 1, 2]])) == 45


def test_a_piece_too_many_is_seen_from_one_side_only() -> None:
    pytest.importorskip("vtkmodules")
    long_v, long_t = _strip(20)
    short_v, short_t = _strip(15)
    assert shape._largest_distance(shape.sample_points(short_v, short_t), long_v, long_t) == 0.0
    assert shape._largest_distance(long_v, short_v, short_t) == pytest.approx(5.0)
