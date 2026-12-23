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


def test_a_curved_record_joins_and_a_flat_one_stays_out() -> None:
    points, records = _store(None)
    triangles, _degenerate, stats = composite._triangulate(points, (), records)
    assert (len(triangles), stats["extended_declined"]) == (6, 0)
    points, records = _store((0.0, 0.0, 1.0))
    triangles, _degenerate, stats = composite._triangulate(points, (), records)
    assert (len(triangles), stats["extended_declined"]) == (4, 1)
