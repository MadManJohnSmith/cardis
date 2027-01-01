"""Mesh invariants over the decoded triangle soup (G3 F6/F8 measures).

Adapted from ``scripts/triage/decode_facet_semantics.py``'s
``soup_stats`` with the semantics unchanged: undirected edge usage,
manifold (no edge used more than twice), closure (every edge exactly
twice), orientation consistency (each edge used once per direction) and
the boundary-edge count — the numbers G3 validated the acceptance-seed
soup with (140 triangles, 210 edges, closed manifold, oriented).

A non-closed result is legitimate geometry (the sheet-like open shells
of F6: 10/76 clean-store soups), reported as the ``open-shell`` warning
class, never an error.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Sequence


@dataclasses.dataclass(frozen=True)
class MeshStats:
    """Invariants of one decoded triangle mesh."""

    edge_count: int  # distinct undirected edges
    manifold: bool  # every edge used at most twice
    closed: bool  # every edge used exactly twice
    oriented: bool  # each edge used once per direction
    boundary_edges: int  # edges used exactly once


def mesh_stats(triangles: list[tuple[int, int, int]]) -> MeshStats:
    """Edge histogram and closure/orientation invariants (G3 soup_stats).

    One table with an int key and an int count per undirected edge: a
    tuple-keyed pair of tables was the peak allocation of a large export.
    Low 32 bits of a count are the ``lo -> hi`` uses, the rest ``hi -> lo``.
    """
    uses: dict[int, int] = {}
    get = uses.get
    for i, j, k in triangles:
        for a, b in ((i, j), (j, k), (k, i)):
            if a <= b:
                key = a << 32 | b
                uses[key] = get(key, 0) + 1
            else:
                key = b << 32 | a
                uses[key] = get(key, 0) + 0x1_0000_0000
    manifold = closed = oriented = True
    boundary = 0
    for key, count in uses.items():
        forward = count & 0xFFFF_FFFF
        backward = count >> 32
        total = forward + backward
        if total != 2:
            closed = False
            if total == 1:
                boundary += 1
            else:
                manifold = False
        # a self-edge (a, a) is its own reverse, so it is always oriented
        if forward != backward and key >> 32 != key & 0xFFFF_FFFF:
            oriented = False
    return MeshStats(
        edge_count=len(uses),
        manifold=manifold,
        closed=closed,
        oriented=oriented,
        boundary_edges=boundary,
    )


def is_manifold(triangles) -> bool:
    """``mesh_stats(triangles).manifold`` without the other invariants.

    The decode routes only ask this one question on most of their calls;
    answering it alone skips the directed-edge histogram and stops at the
    first third use.  Edges are keyed as one integer (pool indices are
    non-negative and below 2**32).
    """
    uses: dict[int, int] = {}
    get = uses.get
    for a, b, c in triangles:
        for key in (
            a << 32 | b if a <= b else b << 32 | a,
            b << 32 | c if b <= c else c << 32 | b,
            c << 32 | a if c <= a else a << 32 | c,
        ):
            count = get(key, 0)
            if count > 1:
                return False
            uses[key] = count + 1
    return True


def used_vertex_count(triangles: list[tuple[int, int, int]], n_vertices: int) -> int:
    """How many of the ``n_vertices`` pool positions any triangle uses."""
    used = {i for tri in triangles for i in tri}
    return sum(1 for i in range(n_vertices) if i in used)


# --- the emission guards (2026-11-18, #34) --------------------------------
#
# ONE topology lever and its area measures, shared by every emission
# site of the composite decode: the dup-pin weld, the extended-header
# records, the T3 relaxed loops and the primary-emit seam all admit
# units through :class:`EdgeGuard`, and the seam's sliver rule reads
# the loop/store areas below.  They were composite-private helpers
# before the vote/guard split; the behavior is unchanged.


class EdgeGuard:
    """The incremental manifold guard — ONE topology lever.

    ``admit`` is true when adding ``tris`` keeps every undirected edge
    at two uses or fewer, in which case the edges are folded in; a
    refused unit leaves the histogram untouched (fail-closed,
    deterministic in record/loop order).  ``False`` means the unit
    would tip the assembled mesh past the G3 manifold invariant.  A
    caller that deliberately KEEPS an over-using unit (the primary
    seam's large-loop arm) folds it explicitly with :meth:`fold`, so
    later units see the same histogram the unguarded emission produced.
    """

    __slots__ = ("uses",)

    def __init__(self) -> None:
        self.uses: dict[tuple[int, int], int] = {}

    @classmethod
    def from_triangles(cls, triangles) -> EdgeGuard:
        guard = cls()
        guard.fold(triangles)
        return guard

    def _rollback_sequence(
        self,
        tris: Sequence[tuple[int, int, int]],
        tri_idx: int,
        partial_edges: tuple[tuple[int, int], ...],
    ) -> None:
        uses = self.uses
        for edge in partial_edges:
            remaining = uses[edge] - 1
            if remaining:
                uses[edge] = remaining
            else:
                del uses[edge]
        for i in range(tri_idx):
            a, b, c = tris[i]
            for edge in (
                (a, b) if a <= b else (b, a),
                (b, c) if b <= c else (c, b),
                (c, a) if c <= a else (a, c),
            ):
                remaining = uses[edge] - 1
                if remaining:
                    uses[edge] = remaining
                else:
                    del uses[edge]

    def _admit_iterable(self, tris) -> bool:
        uses = self.uses
        applied: list[tuple[int, int]] = []
        for a, b, c in tris:
            for edge in (
                (a, b) if a <= b else (b, a),
                (b, c) if b <= c else (c, b),
                (c, a) if c <= a else (a, c),
            ):
                count = uses.get(edge, 0)
                if count >= 2:
                    for prev in applied:
                        remaining = uses[prev] - 1
                        if remaining:
                            uses[prev] = remaining
                        else:
                            del uses[prev]
                    return False
                uses[edge] = count + 1
                applied.append(edge)
        return True

    def admit(self, tris) -> bool:
        if not isinstance(tris, (list, tuple)):
            return self._admit_iterable(tris)
        uses = self.uses
        for tri_idx, (a, b, c) in enumerate(tris):
            e0 = (a, b) if a <= b else (b, a)
            c0 = uses.get(e0, 0)
            if c0 >= 2:
                self._rollback_sequence(tris, tri_idx, ())
                return False
            uses[e0] = c0 + 1

            e1 = (b, c) if b <= c else (c, b)
            c1 = uses.get(e1, 0)
            if c1 >= 2:
                self._rollback_sequence(tris, tri_idx, (e0,))
                return False
            uses[e1] = c1 + 1

            e2 = (c, a) if c <= a else (a, c)
            c2 = uses.get(e2, 0)
            if c2 >= 2:
                self._rollback_sequence(tris, tri_idx, (e0, e1))
                return False
            uses[e2] = c2 + 1
        return True

    def admit_partial(self, tris, *, require_boundary: bool = False) -> tuple[list, int]:
        """Admit each non-conflicting triangle in order, refusing only those
        that would push an undirected edge past two uses.

        Returns ``(admitted, refused_count)``.  Each admitted triangle is
        folded into ``self.uses`` immediately so later triangles in the
        same batch see the updated histogram (deterministic in input order,
        fail-closed per triangle).  When ``require_boundary`` is true, the
        salvaged subset is kept only if at least one admitted triangle
        touches an undirected edge that had 1 use (an open boundary edge)
        before this call; otherwise the admitted edges are unfolded and
        ``([], len(tris))`` is returned.
        """
        boundary_edges = None
        if require_boundary:
            boundary_edges = {
                key
                for a, b, c in tris
                for key in (edge_key(a, b), edge_key(b, c), edge_key(c, a))
                if self.uses.get(key, 0) == 1
            }
            if not boundary_edges:
                return [], len(tris)
        admitted = []
        refused = 0
        for tri in tris:
            if self.admit((tri,)):
                admitted.append(tri)
            else:
                refused += 1
        if (
            boundary_edges is not None
            and admitted
            and not any(
                key in boundary_edges
                for a, b, c in admitted
                for key in (edge_key(a, b), edge_key(b, c), edge_key(c, a))
            )
        ):
            self.unfold(admitted)
            return [], len(tris)
        return admitted, refused

    def fold(self, tris) -> None:
        """Fold one unit's edge uses into the histogram (the accept arm
        of :meth:`admit`; the seam's keep arm)."""
        uses = self.uses
        for a, b, c in tris:
            e0 = (a, b) if a <= b else (b, a)
            uses[e0] = uses.get(e0, 0) + 1
            e1 = (b, c) if b <= c else (c, b)
            uses[e1] = uses.get(e1, 0) + 1
            e2 = (c, a) if c <= a else (a, c)
            uses[e2] = uses.get(e2, 0) + 1

    def unfold(self, tris) -> None:
        """Take one unit's edge uses out again."""
        uses = self.uses
        for a, b, c in tris:
            for edge in (
                (a, b) if a <= b else (b, a),
                (b, c) if b <= c else (c, b),
                (c, a) if c <= a else (a, c),
            ):
                remaining = uses[edge] - 1
                if remaining:
                    uses[edge] = remaining
                else:
                    del uses[edge]


def edge_key(a: int, b: int) -> tuple[int, int]:
    """The undirected edge key (the mesh-stat edge histogram's key)."""
    return (a, b) if a <= b else (b, a)


def edge_uses(triangles):
    """Undirected edge-use histogram of a triangle list (the mesh
    invariant's key; ``manifold`` == every value <= 2)."""
    uses: dict[tuple[int, int], int] = {}
    for tri in triangles:
        a, b, c = tri
        for key in (edge_key(a, b), edge_key(b, c), edge_key(c, a)):
            uses[key] = uses.get(key, 0) + 1
    return uses


def triangle_area(tri, points):
    """One triangle's area from the written points (mm²)."""
    a, b, c = points[tri[0]], points[tri[1]], points[tri[2]]
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    cx = uy * vz - uz * vy
    cy = uz * vx - ux * vz
    cz = ux * vy - uy * vx
    return 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)


def loop_area(tris, points):
    """A candidate loop's area (the sum over its emitted triangles)."""
    return sum(triangle_area(tri, points) for tri in tris)


def mesh_area(triangles, points):
    """The assembled mesh's area — the primary seam's reference (the
    store-level mesh area, so the rule is order-independent)."""
    return sum(triangle_area(tri, points) for tri in triangles)


def bounding_box(
    pool: list[tuple[float, float, float]],
) -> tuple[list[float], list[float]]:
    """The pool coordinate extents as ``(min, max)`` triples."""
    xs, ys, zs = zip(*pool)
    return (
        [min(xs), min(ys), min(zs)],
        [max(xs), max(ys), max(zs)],
    )


class DisjointSet:
    """Union-find with union-by-rank and path halving."""

    __slots__ = ("_parent", "_rank")

    def __init__(self, size: int) -> None:
        self._parent = list(range(size))
        self._rank = [0] * size

    def find(self, item: int) -> int:
        parent = self._parent
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(self, left: int, right: int) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        if self._rank[left_root] < self._rank[right_root]:
            left_root, right_root = right_root, left_root
        self._parent[right_root] = left_root
        if self._rank[left_root] == self._rank[right_root]:
            self._rank[left_root] += 1


def signed_volume(
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[tuple[int, int, int]],
    *,
    precise: bool = False,
) -> float:
    """Signed tetrahedron volume of a triangle mesh (mm³).

    With ``precise=False`` (default), accumulates in plain float and divides
    by ``6.0`` once at the end.  With ``precise=True``, uses :func:`math.fsum`
    with per-triangle ``/ 6.0``.
    """
    if precise:
        return math.fsum(
            (
                vertices[a][0]
                * (vertices[b][1] * vertices[c][2] - vertices[b][2] * vertices[c][1])
                + vertices[a][1]
                * (vertices[b][2] * vertices[c][0] - vertices[b][0] * vertices[c][2])
                + vertices[a][2]
                * (vertices[b][0] * vertices[c][1] - vertices[b][1] * vertices[c][0])
            )
            / 6.0
            for a, b, c in triangles
        )
    total = 0.0
    for a, b, c in triangles:
        pa, pb, pc = vertices[a], vertices[b], vertices[c]
        total += (
            pa[0] * (pb[1] * pc[2] - pb[2] * pc[1])
            + pa[1] * (pb[2] * pc[0] - pb[0] * pc[2])
            + pa[2] * (pb[0] * pc[1] - pb[1] * pc[0])
        )
    return total / 6.0
