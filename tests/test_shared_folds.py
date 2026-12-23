"""Two curved faces that both have the sliver along the edge they share (#1241).

Each face is triangulated on its own, and three points of a shared arc can make
a flat triangle in both, seen from one side in one face and from the other in
the other. Together they put four uses on the chord, and the second face was
refused as a whole.
"""

from __future__ import annotations

import pytest

from catpart.geometry import composite
from catpart.geometry.mesh import EdgeGuard, edge_uses

#: The sliver (0, 1, 2) and three triangles around it.
FIRST = [(0, 1, 2), (0, 2, 3), (2, 1, 4), (1, 0, 5)]
SECOND = [(2, 1, 0), (0, 6, 2), (1, 7, 0), (2, 8, 1)]


def test_the_faces_meet_without_the_sliver() -> None:
    mesh, faces = list(FIRST), [7, 7, 7, 7]
    guard = EdgeGuard.from_triangles(mesh)
    assert not guard.admit(SECOND)
    rest = composite._without_shared_folds(guard, [(mesh, faces)], SECOND)
    assert rest == SECOND[1:]
    assert (mesh, faces) == (FIRST[1:], [7, 7, 7])
    uses = edge_uses(mesh + rest)
    assert max(uses.values()) == 2
    assert {edge: n for edge, n in guard.uses.items() if n} == uses


def test_the_sliver_can_be_in_a_loop_joined_before() -> None:
    mesh, welded = FIRST[1:3], [FIRST[0], FIRST[3]]
    guard = EdgeGuard.from_triangles(mesh + welded)
    rest = composite._without_shared_folds(guard, [(mesh, None), (welded, None)], SECOND)
    assert (rest, mesh, welded) == (SECOND[1:], FIRST[1:3], [FIRST[3]])


@pytest.mark.parametrize(
    ("mesh", "candidate"),
    [
        pytest.param(FIRST, [(0, 1, 2), (0, 6, 2)], id="the same side twice"),
        pytest.param(FIRST, [(2, 1, 0)], id="a whole sheet seen from behind"),
        pytest.param(
            [*FIRST, (3, 2, 9)], [(2, 1, 0), (3, 10, 2)], id="the rest does not fit"
        ),
        pytest.param(FIRST, [(20, 21, 22)], id="nothing in common"),
    ],
)
def test_nothing_changes_when_it_is_no_fold(mesh, candidate) -> None:
    placed = list(mesh)
    guard = EdgeGuard.from_triangles(placed)
    before = dict(guard.uses)
    assert composite._without_shared_folds(guard, [(placed, None)], candidate) is None
    assert (placed, guard.uses) == (mesh, before)


def test_a_loop_can_fold_on_itself() -> None:
    """A fan that comes back to a point has one of its triangles twice."""
    fan = [(0, 1, 2), (0, 2, 3), (0, 3, 2), (0, 2, 4)]
    guard = EdgeGuard()
    assert not guard.admit(fan)
    assert composite._without_shared_folds(guard, [([], None)], fan) == [fan[0], fan[3]]


def test_a_fold_placed_before_leaves_its_edges_to_the_next_face() -> None:
    fold = [(0, 1, 2), (2, 1, 0)]
    mesh = [(7, 8, 9), *fold]
    guard = EdgeGuard.from_triangles(mesh)
    face = [(0, 1, 3), (1, 2, 3)]
    assert composite._without_shared_folds(guard, [(mesh, None)], face) == face
    assert mesh == [(7, 8, 9)]


def _store(normal):
    """Two faces of four triangles over nine points, in two long records."""
    points = [(0, (float(i % 3), float(i // 3), 0.3 * (i % 2))) for i in range(9)]
    records = [
        composite.ExtendedFacetRecord(
            offset, 0x4F if normal else 0x47, 4, 0, 0, (), tuple(sum(face, ())), 0, normal
        )
        for offset, face in enumerate((FIRST, SECOND))
    ]
    return points, records


#: Five points on z = 0, the last one 0.035 off, and a copy of the point 2.
LOOP = [(0, p) for p in [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (3.0, 1.0, 0.0)]]
LOOP += [(1, None), (0, (2.0, 2.0, 0.0)), (0, (0.0, 2.0, 0.035))]


@pytest.mark.parametrize(
    ("elements", "loops"),
    [
        pytest.param(LOOP, 1, id="a stored point is off the plane"),
        pytest.param([*LOOP[:2], (0, (3.0, 1.0, 0.5)), *LOOP[3:]], 0, id="the pin is off"),
        pytest.param([*LOOP[:4], (0, (2.0, 2.0, 0.5)), LOOP[5]], 0, id="two points on it"),
    ],
)
def test_the_plane_proves_the_pins_and_not_the_stored_points(elements, loops) -> None:
    points = [p for _v, p in elements if p is not None]
    rank = {i: n for n, i in enumerate(i for i, (_v, p) in enumerate(elements) if p)}
    dropped = [(0x4C, (0.0, 0.0, 1.0), (0, 1, 3, 4, 5))]
    pin = composite._e0b_dup_pin(elements, points, rank, dropped, [])
    assert (pin["loops"], len(pin["triangles"])) == (loops, 3 * loops)


def test_a_curved_record_joins_and_a_flat_one_stays_out() -> None:
    points, records = _store(None)
    triangles, _degenerate, stats = composite._triangulate(points, (), records)
    assert (len(triangles), stats["extended_declined"]) == (6, 0)
    points, records = _store((0.0, 0.0, 1.0))
    triangles, _degenerate, stats = composite._triangulate(points, (), records)
    assert (len(triangles), stats["extended_declined"]) == (4, 1)
