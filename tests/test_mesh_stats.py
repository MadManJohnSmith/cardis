"""Parity and edge-case unit tests for ``catpart.geometry.mesh.mesh_stats``."""

from __future__ import annotations

from collections import Counter

import pytest

from catpart.geometry.mesh import MeshStats, mesh_stats


def _baseline_mesh_stats(triangles: list[tuple[int, int, int]]) -> MeshStats:
    """Reference dual-Counter implementation for exact parity checks."""
    edge: Counter[tuple[int, int]] = Counter()
    directed: Counter[tuple[int, int]] = Counter()
    for tri in triangles:
        for e in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            edge[tuple(sorted(e))] += 1
            directed[e] += 1
    return MeshStats(
        edge_count=len(edge),
        manifold=all(v <= 2 for v in edge.values()),
        closed=all(v == 2 for v in edge.values()),
        oriented=all(directed[(a, b)] == directed[(b, a)] for (a, b) in directed),
        boundary_edges=sum(1 for v in edge.values() if v == 1),
    )


def test_empty_mesh() -> None:
    stats = mesh_stats([])
    assert stats == MeshStats(
        edge_count=0,
        manifold=True,
        closed=True,
        oriented=True,
        boundary_edges=0,
    )
    assert stats == _baseline_mesh_stats([])


def test_open_shell_single_triangle() -> None:
    tris = [(0, 1, 2)]
    stats = mesh_stats(tris)
    assert stats == MeshStats(
        edge_count=3,
        manifold=True,
        closed=False,
        oriented=False,
        boundary_edges=3,
    )
    assert stats == _baseline_mesh_stats(tris)


def test_open_shell_two_adjacent_triangles() -> None:
    tris = [(0, 1, 2), (2, 1, 3)]
    stats = mesh_stats(tris)
    assert stats == MeshStats(
        edge_count=5,
        manifold=True,
        closed=False,
        oriented=False,
        boundary_edges=4,
    )
    assert stats == _baseline_mesh_stats(tris)


def test_closed_oriented_tetrahedron() -> None:
    tetrahedron = [(0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0)]
    stats = mesh_stats(tetrahedron)
    assert stats == MeshStats(
        edge_count=6,
        manifold=True,
        closed=True,
        oriented=True,
        boundary_edges=0,
    )
    assert stats == _baseline_mesh_stats(tetrahedron)


def test_non_manifold_edge_used_three_times() -> None:
    overused = [(0, 1, 2), (1, 2, 3), (2, 1, 3)]
    stats = mesh_stats(overused)
    assert not stats.manifold
    assert not stats.closed
    assert not stats.oriented
    assert stats == _baseline_mesh_stats(overused)


def test_duplicate_faces_same_winding() -> None:
    dup = [(0, 1, 2), (0, 1, 2)]
    stats = mesh_stats(dup)
    assert stats == MeshStats(
        edge_count=3,
        manifold=True,
        closed=True,
        oriented=False,
        boundary_edges=0,
    )
    assert stats == _baseline_mesh_stats(dup)


def test_two_sided_sheet_opposite_windings() -> None:
    sheet = [(0, 1, 2), (0, 2, 1)]
    stats = mesh_stats(sheet)
    assert stats == MeshStats(
        edge_count=3,
        manifold=True,
        closed=True,
        oriented=True,
        boundary_edges=0,
    )
    assert stats == _baseline_mesh_stats(sheet)


@pytest.mark.parametrize(
    "triangles,expected",
    [
        (
            [(0, 0, 1)],
            MeshStats(
                edge_count=2,
                manifold=True,
                closed=False,
                oriented=True,
                boundary_edges=1,
            ),
        ),
        (
            [(0, 0, 0)],
            MeshStats(
                edge_count=1,
                manifold=False,
                closed=False,
                oriented=True,
                boundary_edges=0,
            ),
        ),
        (
            [(0, 0, 1), (1, 0, 0)],
            MeshStats(
                edge_count=2,
                manifold=False,
                closed=False,
                oriented=True,
                boundary_edges=0,
            ),
        ),
        (
            [(0, 0, 1), (0, 1, 2)],
            MeshStats(
                edge_count=4,
                manifold=False,
                closed=False,
                oriented=False,
                boundary_edges=3,
            ),
        ),
    ],
)
def test_degenerate_self_loop_edges(
    triangles: list[tuple[int, int, int]],
    expected: MeshStats,
) -> None:
    stats = mesh_stats(triangles)
    assert stats == expected
    assert stats == _baseline_mesh_stats(triangles)
