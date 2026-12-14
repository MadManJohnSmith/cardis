"""N-472 (#876): a closed chain is cut at the same two vertices by both faces.

Two curved faces that meet along a whole ring (two coaxial cylinders, for
example) each walk the ring in their own loop, in opposite directions.
``_split_closed_chain`` cuts the ring at its smallest vertex and at the
vertex half way round.  On a ring with an odd number of vertices "half
way" depends on the direction of the walk, so the two faces cut it at
different vertices, no arc is shared by both faces and the emitter refused
with ``shell-non-manifold``.  The cut must depend only on the ring.
"""

from __future__ import annotations

import pytest

from catpart.brep import exact_solid
from catpart.brep.exact_solid import _canonical_chain, _split_closed_chain


# A ring shared by two cylinders of a Dev part, as the first face walks it.
CORPUS_RING = tuple(
    int(vertex)
    for vertex in "116 121 131 137 143 152 157 161 167 171 "
    "166 162 158 153 145 140 132 123 120 116".split()
)


def _walks(ring: list[int]) -> list[tuple[int, ...]]:
    """Every closed walk of ``ring``: each start, both directions."""
    walks = []
    for sequence in (ring, list(reversed(ring))):
        for start in range(len(sequence)):
            rotated = sequence[start:] + sequence[:start]
            walks.append(tuple(rotated + [rotated[0]]))
    return walks


def _arcs(chain: tuple[int, ...]) -> frozenset[tuple[int, ...]]:
    return frozenset(_canonical_chain(arc) for arc in _split_closed_chain(chain))


@pytest.mark.parametrize("size", [5, 6, 7, 19, 20])
def test_every_walk_of_a_ring_gives_the_same_two_arcs(size):
    ring = [100 + (7 * index) % 97 for index in range(size)]
    assert len(set(ring)) == size
    results = {_arcs(walk) for walk in _walks(ring)}
    assert len(results) == 1
    (arcs,) = results
    assert len(arcs) == 2
    for arc in arcs:
        assert arc[0] != arc[-1]


def test_the_corpus_ring_is_cut_alike_by_its_two_faces():
    # The second face walks the same ring the other way round.
    assert _arcs(CORPUS_RING) == _arcs(tuple(reversed(CORPUS_RING)))


def test_switch_off_cuts_an_odd_ring_by_the_walk(monkeypatch):
    monkeypatch.setattr(exact_solid, "CLOSED_CHAIN_SPLIT_DIRECTION_FREE", False)
    assert _arcs(CORPUS_RING) != _arcs(tuple(reversed(CORPUS_RING)))
