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


def test_both_curved_and_planar_extended_records_strip_shared_folds() -> None:
    for normal in (None, (0.0, 0.0, 1.0)):
        points, records = _store(normal)
        triangles, degenerate, stats = composite._triangulate(
            points, (), records, track_faces=True
        )
        assert (len(triangles), degenerate, stats["extended_declined"]) == (6, 0, 0)
        assert max(edge_uses(triangles).values()) <= 2
        assert stats["_tri_face_ids"] == [0, 0, 0, 1, 1, 1]


def test_edge_guard_admit_partial_is_deterministic_and_manifold() -> None:
    base = [(0, 1, 2), (1, 0, 3)]  # edge (0, 1) already has 2 uses
    guard = EdgeGuard.from_triangles(base)
    candidate = [(0, 1, 4), (2, 3, 4), (3, 4, 5), (0, 1, 6)]
    admitted, refused = guard.admit_partial(candidate)
    assert admitted == [(2, 3, 4), (3, 4, 5)]
    assert refused == 2
    uses = edge_uses(base + admitted)
    assert max(uses.values()) <= 2
    assert {edge: n for edge, n in guard.uses.items() if n} == uses

    # All-conflicting batch leaves histogram untouched.
    before = dict(guard.uses)
    admitted2, refused2 = guard.admit_partial([(0, 1, 7), (1, 0, 8)])
    assert (admitted2, refused2) == ([], 2)
    assert guard.uses == before


@pytest.mark.parametrize(
    ("marker", "normal"),
    [
        pytest.param(0x47, None, id="0x47-curved"),
        pytest.param(0x4F, (0.0, 0.0, 1.0), id="0x4f-planar"),
    ],
)
def test_extended_header_partial_salvage_around_contact_seam(marker, normal) -> None:
    """When a contact seam blocks one triangle of a 0x47/0x4f record, salvage
    admits the non-conflicting triangles in record order and keeps tri_face_ids
    aligned."""
    points = [
        (0, (0.0, 0.0, 0.0)),  # 0
        (0, (1.0, 0.0, 0.0)),  # 1
        (0, (0.5, 1.0, 0.0)),  # 2
        (0, (0.5, -1.0, 0.0)),  # 3
        (0, (2.0, 1.0, 0.0)),  # 4
        (0, (3.0, 0.0, 0.0)),  # 5
        (0, (3.0, 1.0, 0.0)),  # 6
    ]
    # Base record uses undirected edge (0, 1) twice: (0, 1, 2) and (1, 0, 3).
    base_rec = composite.ExtendedFacetRecord(
        0, marker, 2, 0, 0, (), (0, 1, 2, 1, 0, 3), 0, normal
    )
    # Second record has 3 triangles: (0, 1, 4) conflicts on (0, 1); (1, 4, 5)
    # and (4, 5, 6) are clean non-conflicting triangles.
    seam_rec = composite.ExtendedFacetRecord(
        1, marker, 3, 0, 0, (), (0, 1, 4, 1, 4, 5, 4, 5, 6), 0, normal
    )
    triangles, degenerate, stats = composite._triangulate(
        points, (), [base_rec, seam_rec], track_faces=True
    )
    assert degenerate == 0
    assert stats["extended_declined"] == 0
    assert stats["extended_triangles_declined"] == 1
    assert stats["extended_triangles"] == 4
    assert triangles == [(0, 1, 2), (1, 0, 3), (1, 4, 5), (4, 5, 6)]
    assert stats["_tri_face_ids"] == [0, 0, 1, 1]
    assert max(edge_uses(triangles).values()) <= 2


def test_extended_header_all_conflicting_record_stays_declined() -> None:
    points = [
        (0, (0.0, 0.0, 0.0)),
        (0, (1.0, 0.0, 0.0)),
        (0, (0.5, 1.0, 0.0)),
        (0, (0.5, -1.0, 0.0)),
        (0, (0.5, 2.0, 0.0)),
    ]
    base_rec = composite.ExtendedFacetRecord(
        0, 0x4F, 2, 0, 0, (), (0, 1, 2, 1, 0, 3), 0, (0.0, 0.0, 1.0)
    )
    blocked_rec = composite.ExtendedFacetRecord(
        1, 0x4F, 1, 0, 0, (), (0, 1, 4), 0, (0.0, 0.0, 1.0)
    )
    triangles, degenerate, stats = composite._triangulate(
        points, (), [base_rec, blocked_rec], track_faces=True
    )
    assert degenerate == 0
    assert stats["extended_declined"] == 1
    assert "extended_triangles_declined" not in stats
    assert stats["extended_triangles"] == 2
    assert triangles == [(0, 1, 2), (1, 0, 3)]
    assert stats["_tri_face_ids"] == [0, 0]


def test_e0b_dup_pin_planar_shared_fold_and_partial_salvage() -> None:
    """Planar curve-entry loops with stored normals can strip shared folds and
    isolate single-seam conflicts per triangle while preserving tri_face_ids."""
    # Nine coplanar points on z = 0, plus a skip slot at index 9 pinning to 8.
    coords = [
        (0.0, 0.0, 0.0),  # 0
        (2.0, 0.0, 0.0),  # 1
        (1.0, 1.0, 0.0),  # 2
        (0.0, 2.0, 0.0),  # 3
        (3.0, 1.0, 0.0),  # 4
        (1.0, -1.0, 0.0),  # 5
        (2.0, 2.0, 0.0),  # 6
        (3.0, 2.0, 0.0),  # 7
        (4.0, 1.0, 0.0),  # 8
    ]
    elements = [(0, p) for p in coords] + [(1, None)]
    points = [p for _v, p in elements if p is not None]
    rank = {i: n for n, i in enumerate(i for i, (_v, p) in enumerate(elements) if p)}

    # Case 1: planar loop with a shared fold (2, 1, 0) against placed (0, 1, 2).
    # 0x42 strip [2, 1, 0, 6] emits (2, 1, 0) and (6, 0, 1) -> fold (0,1,2)/(2,1,0)
    # is stripped and (6, 0, 1) welds cleanly.
    placed = [(0, 1, 2), (0, 2, 3), (2, 1, 4), (1, 0, 5)]
    placed_faces = [10, 10, 10, 10]
    # Add skip slot 9 (pins to 8) as 5th vertex in a planar 0x42 strip:
    # [2, 1, 0, 6, 9] -> (2, 1, 0), (6, 0, 1), (0, 6, 8)
    dropped_fold = [(0x42, (0.0, 0.0, 1.0), (2, 1, 0, 6, 9), 20)]
    pin = composite._e0b_dup_pin(
        elements, points, rank, dropped_fold, placed, track_faces=True, face_ids=placed_faces
    )
    assert pin["loops"] == 1
    assert pin["refused"] == 0
    assert pin["degenerate"] == 0
    assert pin["triangles_declined"] == 0
    assert placed == [(0, 2, 3), (2, 1, 4), (1, 0, 5)]
    assert placed_faces == [10, 10, 10]
    assert len(pin["triangles"]) == 2
    assert pin["tri_face_ids"] == [20, 20]
    assert max(edge_uses(placed + pin["triangles"]).values()) <= 2

    # Case 2: planar loop blocked on one seam edge (0, 1) already at 2 uses
    # (no reversed fold) isolates the conflicting triangle and admits the rest
    # when the salvaged triangles stitch onto an open boundary edge (0, 2).
    base = [(0, 1, 2), (1, 0, 5)]
    base_faces = [30, 30]
    # 0x4C polygon fan [0, 1, 2, 7, 9(->8)] -> (0, 1, 2) conflicts on (0, 1);
    # (0, 2, 7) closes boundary edge (0, 2) and (0, 7, 8) follows in order.
    dropped_seam = [(0x4C, (0.0, 0.0, 1.0), (0, 1, 2, 7, 9), 40)]
    pin2 = composite._e0b_dup_pin(
        elements, points, rank, dropped_seam, base, track_faces=True, face_ids=base_faces
    )
    assert pin2["loops"] == 1
    assert pin2["refused"] == 0
    assert pin2["degenerate"] == 0
    assert pin2["triangles_declined"] == 1
    assert pin2["triangles"] == [(0, 2, 7), (0, 7, 8)]
    assert pin2["tri_face_ids"] == [40, 40]
    assert max(edge_uses(base + pin2["triangles"]).values()) <= 2

    # Case 3: disconnected fragment (no boundary edge touched) is refused so
    # partial salvage never breaks a closed shell by attaching a stray triangle.
    dropped_detached = [(0x4C, (0.0, 0.0, 1.0), (0, 1, 4, 7, 9), 50)]
    pin3 = composite._e0b_dup_pin(
        elements, points, rank, dropped_detached, base, track_faces=True, face_ids=base_faces
    )
    assert pin3["loops"] == 0
    assert pin3["refused"] == 1
    assert pin3["triangles_declined"] == 0
    assert pin3["triangles"] == []
    assert pin3["tri_face_ids"] == []



def _notched_cap():
    """A planar curve-entry fan with one triangle on an edge that is full."""
    coords = [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (1.0, 1.0, 0.0), (1.0, -1.0, 0.0),
              (0.0, 2.0, 0.0), (-1.0, 2.0, 0.0)]  # fmt: skip
    elements = [(0, p) for p in coords] + [(1, None)]
    rank = {i: i for i in range(len(coords))}
    placed = [(0, 1, 2), (1, 0, 3)]
    # 0x4C fan (0, 1, 2), (0, 2, 4), (0, 4, 5): the first is refused on (0, 1).
    dropped = [(0x4C, (0.0, 0.0, 1.0), (0, 1, 2, 4, 5, 6))]
    return elements, coords, rank, dropped, placed


def test_whole_curve_loops_refuses_a_loop_that_only_partly_fits() -> None:
    """A B-rep cannot fill the notch of a partly welded face (65329ee154d0)."""
    mesh_pin = composite._e0b_dup_pin(*_notched_cap())
    assert mesh_pin["loops"] == 1 and mesh_pin["triangles_declined"] > 0
    with composite.whole_curve_loops():
        brep_pin = composite._e0b_dup_pin(*_notched_cap())
    assert (brep_pin["loops"], brep_pin["refused"], brep_pin["triangles"]) == (0, 1, [])
    assert composite._e0b_dup_pin(*_notched_cap()) == mesh_pin
