"""Positive control of the N-417 classification: planted defects are found (#845)."""

import importlib.util
from pathlib import Path

import pytest

from catpart.brep.exact_types import FaceGroup

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "triage" / "n417_open_component.py"
spec = importlib.util.spec_from_file_location("n417_open_component", SCRIPT)
n417 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(n417)

SIDE = 10.0
CORNERS = [(x, y, z) for z in (0.0, SIDE) for y in (0.0, SIDE) for x in (0.0, SIDE)]
QUADS = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
SHEET = [(20.0, 0.0, 0.0), (30.0, 0.0, 0.0), (30.0, 10.0, 0.0)]


def _box(skip=()):
    return [
        [(a, b, c), (a, c, d)] for i, (a, b, c, d) in enumerate(QUADS) if i not in skip
    ]


def _classify(points, groups):
    row = dict.fromkeys(n417.HEADER, "")
    faces = [
        FaceGroup(face_id=i, component_id=0, triangles=tuple(triangles), provenance="segmented")
        for i, triangles in enumerate(groups)
    ]
    row.update(n417.measure(points, faces))
    return n417.part_class(row), row


def _slit(gap):
    # The front face leaves the box along the top edge 4-5 and the edge 5-1, by
    # up to `gap`.  The opening is not planar, so no cap fits it.
    points = [*CORNERS, (SIDE / 2, 0.0, SIDE), (SIDE / 2, gap, SIDE), (SIDE, -gap, SIDE)]
    groups = _box(skip=(1, 2))
    groups.append([(0, 1, 8), (1, 10, 8), (0, 8, 4)])
    groups.append([(4, 9, 6), (9, 7, 6), (9, 5, 7)])
    return points, groups


def _warped_hole():
    points = [list(p) for p in CORNERS]
    points[7][2] += 3.0
    return points, _box(skip=(1,))


def test_closed_box_is_closed():
    assert _classify(CORNERS, _box())[0] == "closed-now"


def test_crack_whose_sides_meet_at_both_ends_is_found():
    name, row = _classify(*_slit(1.5e-3))
    assert (name, row["n_crack"]) == ("crack", "1")


def test_a_wide_slit_is_not_a_crack():
    name, row = _classify(*_slit(0.5))
    assert name != "crack" and row["n_crack"] == "0" and row["boundary_edges_left"] != "0"


def test_warped_hole_is_found():
    name, row = _classify(*_warped_hole())
    assert (name, row["n_small_warped"]) == ("small-warped", "1")


def test_planar_hole_is_found_where_the_cap_refuses():
    # A dimple vertex on the missing top plane trips Gate 2 so the planar cap
    # refuses, while the loose flat sheet still counts in flat_components.
    apex = (SIDE / 2, SIDE / 2, SIDE)
    points = [*CORNERS, *SHEET, apex]
    dimple = [(0, 2, 11), (2, 3, 11), (3, 1, 11), (1, 0, 11)]
    name, row = _classify(points, [*_box(skip=(0, 1)), dimple, [(8, 9, 10)]])
    assert (name, row["n_small_hole"], row["flat_components"]) == ("small-hole", "1", "1")


def test_closed_box_beside_a_sheet_shows_its_closed_shell():
    name, row = _classify([*CORNERS, *SHEET], [*_box(), [(8, 9, 10)]])
    assert (name, row["closed_shells"]) == ("flat-sheet", "1")


def test_inner_wall_is_not_closed_now():
    assert _classify(CORNERS, [*_box(), [(0, 1, 7), (0, 7, 6)]])[0] != "closed-now"


def test_a_wide_hole_with_short_edges_is_not_a_crack():
    # Corners cut by 1e-3 mm: each vertex has the next edge of its own side near.
    c = 1e-3
    loop = [(c, 0, 0), (9, 0, 0), (9 + c, c, 0), (9 + c, 9, 0), (9, 9 + c, 0), (c, 9 + c, 0), (0, 9, 0), (0, c, 0)]
    order = list(range(len(loop)))
    edges = [tuple(sorted((i, (i + 1) % len(loop)))) for i in order]
    assert not n417._is_crack(order, edges, loop)


def test_a_planar_hole_with_no_loose_sheet_closes():
    assert _classify(CORNERS, _box(skip=(1,)))[0] == "closed-now"


def test_a_closure_that_does_not_run_is_an_error():
    with pytest.raises(RuntimeError, match="non-finite-vertex"):
        _classify([(float("nan"), 0.0, 0.0), *CORNERS[1:]], _box())
