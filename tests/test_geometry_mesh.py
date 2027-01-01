"""Unit tests for shared mesh-topology and volume helpers in catpart.geometry.mesh."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from catpart.geometry.mesh import (
    DisjointSet,
    MeshStats,
    edge_key,
    edge_uses,
    mesh_stats,
    signed_volume,
)


def _unit_cube() -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    vertices = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (1.0, 1.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
        (1.0, 0.0, 1.0),
        (1.0, 1.0, 1.0),
        (0.0, 1.0, 1.0),
    ]
    triangles = [
        # Bottom (z=0, normal -z)
        (0, 2, 1),
        (0, 3, 2),
        # Top (z=1, normal +z)
        (4, 5, 6),
        (4, 6, 7),
        # Front (y=0, normal -y)
        (0, 1, 5),
        (0, 5, 4),
        # Back (y=1, normal +y)
        (3, 6, 2),
        (3, 7, 6),
        # Left (x=0, normal -x)
        (0, 4, 7),
        (0, 7, 3),
        # Right (x=1, normal +x)
        (1, 2, 6),
        (1, 6, 5),
    ]
    return vertices, triangles


class TestDisjointSet:
    def test_empty_and_single_element(self) -> None:
        empty = DisjointSet(0)
        assert empty._parent == []
        single = DisjointSet(1)
        assert single.find(0) == 0
        single.union(0, 0)
        assert single.find(0) == 0

    def test_rank_balancing_attaches_shorter_tree_under_taller(self) -> None:
        ds = DisjointSet(8)
        # Build a rank-1 tree rooted at 0: {0, 1}
        ds.union(0, 1)
        root_01 = ds.find(0)
        assert ds._rank[root_01] == 1

        # Build another rank-1 tree {2, 3}, then merge -> rank-2 tree
        ds.union(2, 3)
        ds.union(0, 2)
        big_root = ds.find(0)
        assert ds._rank[big_root] == 2

        # Unioning a singleton (rank 0) with the rank-2 tree keeps big_root as root
        ds.union(4, big_root)
        assert ds.find(4) == big_root
        assert ds._parent[4] == big_root
        assert ds._rank[big_root] == 2

    def test_chain_union_keeps_rank_bounded(self) -> None:
        n = 64
        ds = DisjointSet(n)
        for i in range(n - 1):
            ds.union(i, i + 1)
        root = ds.find(0)
        assert all(ds.find(i) == root for i in range(n))
        # Union-by-rank guarantees rank <= floor(log2(n))
        assert max(ds._rank) <= 6

    def test_multiple_components_and_idempotent_union(self) -> None:
        ds = DisjointSet(6)
        ds.union(0, 2)
        ds.union(2, 4)
        ds.union(0, 4)  # idempotent
        ds.union(1, 3)
        components = {
            frozenset(i for i in range(6) if ds.find(i) == root)
            for root in {ds.find(i) for i in range(6)}
        }
        assert components == {frozenset({0, 2, 4}), frozenset({1, 3}), frozenset({5})}


class TestSignedVolume:
    def test_empty_inputs(self) -> None:
        assert signed_volume([], []) == 0.0
        assert signed_volume([], [], precise=True) == 0.0
        assert signed_volume([(0.0, 0.0, 0.0)], []) == 0.0
        assert signed_volume([(0.0, 0.0, 0.0)], [], precise=True) == 0.0

    def test_unit_cube_positive_and_negative_winding(self) -> None:
        vertices, triangles = _unit_cube()
        assert signed_volume(vertices, triangles) == pytest.approx(1.0)
        assert signed_volume(vertices, triangles, precise=True) == pytest.approx(1.0)

        flipped = [(a, c, b) for a, b, c in triangles]
        assert signed_volume(vertices, flipped) == pytest.approx(-1.0)
        assert signed_volume(vertices, flipped, precise=True) == pytest.approx(-1.0)

    def test_precise_mode_avoids_catastrophic_cancellation(self) -> None:
        # Two huge opposite tetrahedra (+/- 1e16 / 6) plus a small unit tetrahedron (1 / 6).
        # Plain float accumulation loses the small term; math.fsum retains it.
        vertices = [
            (1e8, 0.0, 0.0),
            (0.0, 1e8, 0.0),
            (0.0, 0.0, 1.0),
            (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
        ]
        triangles = [
            (0, 1, 2),  # det = +1e16
            (3, 4, 2),  # det = +1.0
            (0, 2, 1),  # det = -1e16
        ]
        assert signed_volume(vertices, triangles, precise=False) == 0.0
        assert signed_volume(vertices, triangles, precise=True) == pytest.approx(
            1.0 / 6.0, rel=1e-12
        )


def test_edge_key_and_edge_uses() -> None:
    assert edge_key(3, 1) == (1, 3)
    assert edge_key(2, 2) == (2, 2)
    uses = edge_uses([(0, 1, 2), (2, 1, 3)])
    assert uses == {
        (0, 1): 1,
        (1, 2): 2,
        (0, 2): 1,
        (1, 3): 1,
        (2, 3): 1,
    }


def test_mesh_module_has_no_catpart_imports() -> None:
    mesh_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "catpart"
        / "geometry"
        / "mesh.py"
    )
    tree = ast.parse(mesh_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("catpart")
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            assert not (node.module or "").startswith("catpart")


def test_mesh_stats_counts_uses_by_direction_and_self_edges():
    closed = [(0, 1, 2), (0, 2, 3), (0, 3, 1), (1, 3, 2)]
    assert mesh_stats(closed) == MeshStats(6, True, True, True, 0)
    flipped = mesh_stats([(0, 1, 2), (0, 1, 3)])
    assert (flipped.manifold, flipped.oriented, flipped.boundary_edges) == (True, False, 4)
    assert not mesh_stats([(0, 1, 2)] * 3).manifold
    # (0, 0) is its own reverse: it never makes a soup unoriented
    assert mesh_stats([(0, 0, 0)]) == MeshStats(1, False, False, True, 0)
