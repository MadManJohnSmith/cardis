"""The nearest point of a patch that is much longer than wide (#1254, dyn-918)."""

from __future__ import annotations

import math

import pytest

from catpart.brep import spline_geometry as sg
from catpart.brep import stored_solid

WIDTH, LENGTH = 0.08, 1500.0


def _sheet(u_middle: float, v_middle: tuple[float, float], wave: float) -> dict:
    """A bent sheet of five by six poles, with parameters 0.08 by 1500."""
    rows, x, z = [], 0.0, 0.0
    for i in range(5):
        rows.append(
            tuple(
                (x + wave * math.sin(2 * j), 300.0 * j, z + wave * math.cos(j))
                for j in range(6)
            )
        )
        x += 2.0 * math.cos(1.2 * i)
        z += 2.0 * math.sin(1.2 * i)
    return {
        "u_degree": 3,
        "v_degree": 3,
        "control_points": tuple(rows),
        "u_knots": (0.0, u_middle, WIDTH),
        "v_knots": (0.0, *v_middle, LENGTH),
        "u_multiplicities": (4, 1, 4),
        "v_multiplicities": (4, 1, 1, 4),
        "weights": None,
    }


def _points(params: dict) -> list:
    return [
        sg.surface_evaluate(params, WIDTH * a / 11, LENGTH * b / 13)
        for a in range(12)
        for b in range(14)
    ]


@pytest.mark.parametrize(
    ("u_middle", "v_middle", "wave"),
    [
        (0.01, (30.0, 1470.0), 100.0),
        (0.04, (30.0, 1470.0), 100.0),
        (0.01, (700.0, 710.0), 100.0),
        (0.04, (700.0, 710.0), 100.0),
        (0.04, (700.0, 710.0), 20.0),
    ],
)
def test_a_point_of_the_patch_is_on_the_patch(
    u_middle: float, v_middle: tuple[float, float], wave: float
) -> None:
    params = _sheet(u_middle, v_middle, wave)
    far = [sg.surface_nearest(params, p, span_seeds=True, descend=True)[3] for p in _points(params)]
    assert max(far) <= sg.SPAN_SEED_RETRY_MM


def test_the_descent_never_ends_farther(monkeypatch: pytest.MonkeyPatch) -> None:
    params = _sheet(0.04, (700.0, 710.0), 100.0)
    # Half of the points are on the sheet and half are 3 mm from one that is.
    points = [(x + 3.0 * (k % 2), y, z) for k, (x, y, z) in enumerate(_points(params))]
    after = [sg.surface_nearest(params, p, span_seeds=True, descend=True)[3] for p in points]
    monkeypatch.setattr(sg, "_descend", lambda patch, point, found: found)
    sg._patches.clear()
    before = [sg.surface_nearest(params, p, span_seeds=True, descend=True)[3] for p in points]
    sg._patches.clear()
    assert all(a <= b for a, b in zip(after, before))
    assert sum(b - a > 1.0 for a, b in zip(after, before)) >= 5


def test_the_result_is_the_distance_to_the_point_it_gives() -> None:
    params = _sheet(0.01, (700.0, 710.0), 100.0)
    for point in _points(params)[::7]:
        moved = (point[0], point[1] + 1.0, point[2] - 2.0)
        u, v, on, distance = sg.surface_nearest(params, moved, span_seeds=True, descend=True)
        assert 0.0 <= u <= WIDTH and 0.0 <= v <= LENGTH
        assert on == sg.surface_evaluate(params, u, v)
        assert distance == pytest.approx(math.dist(on, moved), abs=1e-12)


def test_an_edge_does_not_get_the_descent(monkeypatch: pytest.MonkeyPatch) -> None:
    params = _sheet(0.04, (700.0, 710.0), 100.0)
    points = _points(params)
    # The two answers for one point must not share a place in the cache.
    face = [sg.surface_nearest(params, p, span_seeds=True, descend=True)[3] for p in points]
    edge = [sg.surface_nearest(params, p, span_seeds=True)[3] for p in points]
    assert max(face) <= sg.SPAN_SEED_RETRY_MM < max(edge)
    monkeypatch.setattr(sg, "_descend", None)
    sg._patches.clear()
    assert edge == [sg.surface_nearest(params, p, span_seeds=True)[3] for p in points]


@pytest.mark.parametrize("v_middle", [(30.0, 1470.0), (700.0, 710.0)])
def test_the_gap_of_small_triangles_on_the_patch_is_small(v_middle: tuple) -> None:
    # The gap goes into the volume tolerance of Rule 3, so a search that stops
    # short would let a wrong solid pass.
    params = _sheet(0.04, v_middle, 100.0)
    points, triangles, area = [], [], 0.0
    for a in range(8):
        for b in range(2):
            u, v = WIDTH * (a + 0.5) / 8, LENGTH * (b + 0.5) / 2
            corner = [
                sg.surface_evaluate(params, u + du, v + dv)
                for du, dv in ((0.0, 0.0), (0.001, 0.0), (0.0, 1.0))
            ]
            triangles.append(tuple(range(len(points), len(points) + 3)))
            points += corner
            area += stored_solid._area(corner)
    assert stored_solid._patch_gap(params, points, triangles) / area < 0.01
