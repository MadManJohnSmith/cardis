"""Unit tests for EdgeGuard in-place updates and rollback semantics."""

from __future__ import annotations

from catpart.geometry.mesh import EdgeGuard, edge_uses


def test_admit_accepts_manifold_and_rolls_back_conflicts_without_zero_keys() -> None:
    base = [(0, 1, 2), (0, 2, 3)]
    guard = EdgeGuard.from_triangles(base)
    assert guard.uses == edge_uses(base)

    # Valid neighbor sharing boundary edges (0, 1) and (2, 3) is admitted.
    assert guard.admit([(0, 4, 1), (2, 5, 3)])
    assert guard.uses == edge_uses([(0, 1, 2), (0, 2, 3), (0, 4, 1), (2, 5, 3)])

    # Candidate with fresh edges followed by a conflict on (0, 2) (already at 2)
    # must be refused and leave `guard.uses` strictly equal (no 0-count keys).
    before = dict(guard.uses)
    assert not guard.admit([(10, 11, 12), (11, 12, 13), (0, 6, 2)])
    assert guard.uses == before
    assert all(count > 0 for count in guard.uses.values())


def test_admit_rolls_back_internal_duplicates_and_degenerate_triangles() -> None:
    # Internal duplicate edge used 3 times within one candidate.
    guard = EdgeGuard()
    assert not guard.admit([(0, 1, 2), (0, 1, 3), (0, 1, 4)])
    assert guard.uses == {}

    # Degenerate triangle (0, 0, 0) uses edge (0, 0) 3 times in a single triangle.
    assert not guard.admit([(5, 6, 7), (0, 0, 0)])
    assert guard.uses == {}

    # Degenerate triangle (0, 0, 1) adds (0, 1) twice; collides when (0, 1) already has 1 use.
    guard = EdgeGuard.from_triangles([(0, 1, 2)])
    before = dict(guard.uses)
    assert not guard.admit([(10, 11, 12), (0, 0, 1)])
    assert guard.uses == before


def test_admit_handles_non_sliceable_iterables_and_rolls_back() -> None:
    guard = EdgeGuard.from_triangles([(0, 1, 2), (0, 2, 3)])
    assert guard.admit(tri for tri in [(0, 4, 1)])
    assert guard.uses == edge_uses([(0, 1, 2), (0, 2, 3), (0, 4, 1)])

    before = dict(guard.uses)
    # Generator that introduces new edges and then hits edge (0, 2) already at count 2.
    assert not guard.admit(tri for tri in [(20, 21, 22), (0, 6, 2)])
    assert guard.uses == before
    assert all(count > 0 for count in guard.uses.values())

    # Generator with internal duplicate edge used 3 times.
    fresh = EdgeGuard()
    assert not fresh.admit(tri for tri in [(0, 1, 2), (0, 1, 3), (0, 1, 4)])
    assert fresh.uses == {}


def test_fold_and_unfold_round_trip_removes_zero_keys() -> None:
    first = [(0, 1, 2), (0, 2, 3)]
    extra = [(0, 1, 4), (4, 5, 6)]
    guard = EdgeGuard.from_triangles(first)
    before = dict(guard.uses)

    guard.fold(extra)
    assert guard.uses[(0, 1)] == 2
    assert guard.uses[(4, 5)] == 1

    guard.unfold(extra)
    assert guard.uses == before
    assert all(count > 0 for count in guard.uses.values())
