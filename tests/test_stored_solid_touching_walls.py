"""Four faces on one edge of a shell get two curves, one for each wall."""

from __future__ import annotations

import struct
from types import SimpleNamespace

from catpart.brep.step_entities import StepEntityArena
from catpart.brep.stored_solid import _Writer


def _writer(loops: dict[int, list[tuple[int, int]]]) -> _Writer:
    """A writer over faces whose one loop has the ``(edge, use)`` given."""
    tail = struct.pack("<h", 1)
    store = SimpleNamespace(
        topology=SimpleNamespace(parts=lambda face, _kind: ([0, face], tail))
    )
    writer = _Writer(store, "t")
    writer._chain = lambda loop, _sense: [(edge, use, None) for edge, use in loops[loop]]
    return writer


def test_each_wall_keeps_one_curve() -> None:
    # Edge 9 is on faces 1 and 2, which also share edge 12, and on 3 and 4 (13).
    writer = _writer(
        {
            1: [(9, 1), (12, 1)],
            2: [(9, -1), (12, -1)],
            3: [(9, -1), (13, 1)],
            4: [(9, 1), (13, -1)],
        }
    )
    second = writer._touching([(face, 1) for face in (1, 2, 3, 4)])
    assert second == {(3, 9), (4, 9)}


def test_no_best_pairing_leaves_the_edge() -> None:
    writer = _writer({1: [(9, 1)], 2: [(9, -1)], 3: [(9, -1)], 4: [(9, 1)]})
    assert writer._touching([(face, 1) for face in (1, 2, 3, 4)]) == set()


def test_copy_of_an_entity_is_not_interned() -> None:
    arena = StepEntityArena("t")
    first = arena.cartesian_point((0.0, 0.0, 0.0))
    second = arena.copy_of(first)
    assert second != first
    assert arena.body(second) == arena.body(first)
    assert arena.cartesian_point((0.0, 0.0, 0.0)) == first
