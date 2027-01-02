"""An edge that the file has on one of its faces only is written near both (#1895)."""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from catpart.brep import settled_edges as se
from catpart.brep import stored_solid as ss

from tests.test_step_entities import esv, requires_occt
from tests.test_stored_solid import HalfBar, entities, mesh, plane, write

LIMIT = 1e-3
X, Y, Z = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)


def flat(origin, normal) -> se.Sheet:
    return se.Sheet("plane", (origin, X, Y, normal))


def along_x(start: float = 0.0, end: float = 2.0) -> SimpleNamespace:
    return SimpleNamespace(point=lambda t: (t, 0.0, 0.0), t_start=start, t_end=end)


def distances(edge, sheets, share) -> tuple[float, float]:
    """How far the settled edge is from its faces, and from the stored edge."""
    far = moved = 0.0
    for point in se._along(edge, 40):
        there = se.settle(point, sheets, share)
        far = max(far, se.farthest(there, sheets))
        moved = max(moved, math.dist(point, there))
    return far, moved


@pytest.mark.parametrize(
    ("other", "far", "moved"),
    [
        # A wall 0.0015 mm beside the edge: half of the way is enough.
        pytest.param(((0.0, 0.0015, 0.0), Y), 0.00075, 0.00075, id="crossing"),
        # A floor 0.0019 mm under the edge: only the middle is near enough.
        pytest.param(((0.0, 0.0, -0.0019), Z), 0.00095, 0.00095, id="side by side"),
    ],
)
def test_an_edge_goes_within_the_limit_of_both_faces(other, far, moved) -> None:
    edge, sheets = along_x(), [flat((0.0, 0.0, 0.0), Z), flat(*other)]

    assert se.is_far(edge, sheets)
    share = se.edge_share(edge, sheets)

    assert distances(edge, sheets, share) == pytest.approx((far, moved), rel=0.05)


def test_two_floors_too_far_apart_leave_no_place() -> None:
    edge, sheets = along_x(), [flat((0.0, 0.0, 0.0), Z), flat((0.0, 0.0, -0.0025), Z)]

    assert se.is_far(edge, sheets)
    assert se.edge_share(edge, sheets) is None


@pytest.mark.parametrize(
    ("corners", "share"),
    [
        pytest.param([], 0.75, id="none"),
        # The floor would end 0.0025 mm before this corner, and 0.00125 mm is not enough.
        pytest.param([(1.03, 0.0, 0.0)], None, id="on the floor"),
        # Past the end, and beside the edge: corners of other edges.
        pytest.param([(2.0005, 0.0, 0.0), (1.0, 0.0, 0.5)], 0.75, id="elsewhere"),
    ],
)
def test_an_edge_does_not_leave_a_facet_corner_behind(corners, share) -> None:
    edge, sheets = along_x(), [flat((0.0, 0.0, 0.0), Z), flat((0.0, 0.0025, 0.0), Y)]

    assert se.is_far(edge, sheets)
    assert se.edge_share(edge, sheets, corners) == share


def test_a_facet_corner_beside_two_floors_keeps_its_face() -> None:
    # The edge goes up to the middle, and the corner is still on the lower floor.
    edge, sheets = along_x(), [flat((0.0, 0.0, 0.0), Z), flat((0.0, 0.0, 0.0019), Z)]

    assert se.edge_share(edge, sheets, [(1.0, 0.0, 0.0)]) == 1.0


def test_a_step_of_exactly_the_limit_is_not_far() -> None:
    # 0.3 + 0.001 - 0.3 is a little more than 0.001.
    sheets = [flat((0.0, 0.0, 0.3 + LIMIT), Z)]
    edge = SimpleNamespace(point=lambda t: (t, 0.0, 0.3), t_start=0.0, t_end=1.0)

    assert se.farthest(edge.point(0.0), sheets) > LIMIT
    assert not se.is_far(edge, sheets)


def test_a_gap_between_the_first_points_is_found() -> None:
    # The edge rises only between two of the points of the first look.
    def point(t: float):
        return t, 0.0, 0.0006 + 0.0008 * max(0.0, 1.0 - abs(t - 1.03) / 0.04)

    edge = SimpleNamespace(point=point, t_start=0.0, t_end=2.0)
    assert se.is_far(edge, [flat((0.0, 0.0, 0.0), Z)])


@pytest.mark.parametrize(
    ("kind", "frame", "point", "distance"),
    [
        ("plane", ((0, 0, 1), X, Y, Z), (3.0, 4.0, 1.5), 0.5),
        ("cylinder", ((0, 0, 0), X, Y, Z, 4.5), (3.0, 4.0, 7.0), 0.5),
        ("sphere", ((0, 0, 0), X, Y, Z, 13.5), (3.0, 4.0, 12.0), -0.5),
        ("torus", ((0, 0, 0), X, Y, Z, 5.0, 2.0), (3.0, 4.0, 2.5), 0.5),
        # The wall is 30 degrees from the plane across the axis.
        ("cone", ((0, 0, 0), X, Y, Z, math.radians(30.0), 5.0), (3.0, 4.0, 1.0), -math.cos(math.radians(30.0))),
    ],
)
def test_the_distance_to_a_sheet_and_the_way_back(kind, frame, point, distance) -> None:
    sheet = se.Sheet(kind, frame)
    found, way = sheet.offset(point)

    assert found == pytest.approx(distance)
    back = tuple(p - found * w for p, w in zip(point, way))
    assert sheet.offset(back)[0] == pytest.approx(0.0, abs=1e-12)


def square() -> dict:
    """A flat patch over the unit square."""
    return {
        "u_degree": 1,
        "v_degree": 1,
        "control_points": (((0.0, 0.0, 0.0), (0.0, 1.0, 0.0)), ((1.0, 0.0, 0.0), (1.0, 1.0, 0.0))),
        "u_knots": (0.0, 1.0),
        "v_knots": (0.0, 1.0),
        "u_multiplicities": (2, 2),
        "v_multiplicities": (2, 2),
    }


@pytest.mark.parametrize("seeds", [[], [((0.9, 0.5, 0.0), (0.9, 0.5))]])
def test_past_the_border_of_a_patch_the_whole_distance_counts(seeds) -> None:
    sheet = se.Sheet("patch", square()).near(seeds)

    distance, way = sheet.offset((1.3, 0.5, 0.4))
    assert distance == pytest.approx(0.5)
    assert way == pytest.approx((0.6, 0.0, 0.8))
    # Over the patch the way is its normal, also at no distance.
    assert sheet.offset((0.5, 0.5, 0.0))[1] == pytest.approx(Z)


class SteppedBar(HalfBar):
    """The half bar with its flat side this far from the edges of that side."""

    def __init__(self, gap: float) -> None:
        super().__init__()
        side = next(
            i for i, (_c, payload) in self.records.items()
            if payload == plane((0.0, 0, 0), (1, 0, 0), (0, 0, 1))
        )
        self.records[side] = (0xC8, plane((0.0, gap, 0), (1, 0, 0), (0, 0, 1)))


def heights_over_the_side(text: str) -> set[float]:
    """The y of the corners of the bar."""
    table = entities(text)
    corners = [int(rest.split("#")[1].split(")")[0]) for name, rest in table.values() if name == "VERTEX_POINT"]
    return {round(float(table[i][1].split("(")[1].split(")")[0].split(",")[1]), 5) for i in corners}


@pytest.mark.parametrize(
    ("gap", "corners"),
    [(0.0015, 0.00075), (-0.0015, -0.00075), (0.001, 0.0), (0.0025, 0.0)],
)
def test_the_corners_go_with_the_edges_or_the_body_stays(gap, corners) -> None:
    export = write(SteppedBar(gap))

    assert export.refusal is None, export.refusal
    assert heights_over_the_side(export.step_text) == {corners}
    # A settled edge is a B-spline; the edges of the file are lines and arcs.
    assert ("B_SPLINE_CURVE_WITH_KNOTS" in export.step_text) == (corners != 0.0)


@requires_occt
@pytest.mark.parametrize(
    ("gap", "far", "ok"),
    [(0.0015, 0.00075, True), (0.001, 0.001, True), (0.0025, 0.0025, False)],
)
def test_occt_measures_the_edges_and_rule2_has_the_limit(tmp_path, gap, far, ok) -> None:
    vertices, groups = mesh()
    export = write(SteppedBar(gap))
    path = tmp_path / "bar.stp"
    path.write_text(export.step_text, encoding="utf-8")
    with esv.PersistentOCCTValidator() as validator:
        result = esv.validate_exact_step(
            validator,
            path,
            vertices=vertices,
            triangles=[t for g in groups for t in g.triangles],
            chord_tol=export.chord_vol_tol_rel,
        )
    assert result.is_valid
    assert result.max_edge_face_dist_mm == pytest.approx(far, rel=0.01)
    assert result.ok is ok, result.refusal
    assert ok or result.refusal.startswith("rule2:")


def test_a_knot_that_the_file_has_twice_makes_one_cut() -> None:
    surface = ss.Surface(ss.PLANE, lambda u, v: (u, v, 0.0), ((0, 0, 0), X, Y, Z))
    form = ss.Form(ss.SPLINE_FORM, 1, lambda t: (t, t * t), (0.0, 1.0, 1.0 + 4e-16, 2.0))
    edge = ss.Edge(1, 1, 2, form, surface, 0.0, 2.0)

    assert ss._cuts(edge) == [0.0, 1.0, 2.0]
    assert ss._fitted_curve(edge, edge.point(0.0), edge.point(2.0))["degree"] == 3
