"""#1224: a cap does not use a diagonal that is already an edge of the mesh.

The wall of the block below goes along the chord of two corners of the open
top, and a small facet in the plane of the top hangs from that chord. So the
hole has four corners, and only one of its two diagonals is free. The housing
of Dev part 48fb5a24b5a7 is open for this reason.
"""

from __future__ import annotations

from collections import Counter

import pytest

from catpart.brep.exact_types import FaceGroup
from catpart.brep.shell_closure import _triangulate_polygon, close_shells

CORNERS = [(0.0, 0.0), (1.0, 0.0), (0.52, 0.52), (0.0, 1.0)]


def _block_with_a_facet_on_the_chord(turn: int):
    """Corners 0, 1 and 3 are the block; corner 2 is the tip of the facet."""
    vertices = [(x, y, 1.0) for x, y in CORNERS]
    vertices += [(x, y, 0.0) for x, y in (CORNERS[0], CORNERS[1], CORNERS[3])]
    low = {0: 4, 1: 5, 3: 6}
    triangles = [(4, 6, 5), (1, 3, 2)]
    for start, end in ((0, 1), (1, 3), (3, 0)):
        triangles += [(low[start], low[end], end), (low[start], end, start)]
    # The first open edge of the list is where the cap starts.
    triangles = triangles[turn:] + triangles[:turn]
    return vertices, (FaceGroup(0, 0, tuple(triangles), "record"),)


@pytest.mark.parametrize("turn", range(8))
def test_the_cap_takes_the_free_diagonal(turn: int) -> None:
    vertices, groups = _block_with_a_facet_on_the_chord(turn)
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert len(result.planar_caps) == 1
    assert result.planar_caps[0].volume_mm3 == pytest.approx(0.5)
    edges = Counter(
        frozenset(edge)
        for group in result.face_groups
        for a, b, c in group.triangles
        for edge in ((a, b), (b, c), (c, a))
    )
    assert set(edges.values()) == {2}
    # The facets of the file stay as they are.
    assert result.face_groups[0] == groups[0]


def test_the_diagonals_that_are_left() -> None:
    def used(triangles):
        return {i for t in triangles for i in t if sum(i in u for u in triangles) == 2}

    assert used(_triangulate_polygon(CORNERS)) == {1, 3}
    assert used(_triangulate_polygon(CORNERS, lambda a, b: {a, b} == {1, 3})) == {0, 2}
    assert _triangulate_polygon(CORNERS, lambda _a, _b: True) is None
