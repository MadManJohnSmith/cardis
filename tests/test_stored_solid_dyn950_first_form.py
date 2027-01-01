"""Where the two forms of an edge part, the edge is the first one (dyn-950).

The first form of a curve has its parameter.  On a tolerant edge the other face
has its own form some micrometres away, and the mesh follows the first one.
"""

from __future__ import annotations

import struct
from types import SimpleNamespace

import pytest

from catpart.brep import stored_solid as ss
from catpart.brep import stored_topology as st

from tests.test_stored_solid import HEIGHT, HalfBar, entities, line, write
from tests.test_stored_topology import number, refs

#: Above Rule 3 and far below the limit for the ends of a vertex.
GAP = 0.005


class PartedArc(HalfBar):
    """The same bar, where the simpler form of the lower arc is ``gap`` too high.

    The ends of that edge have their parameter on both forms.
    """

    def __init__(self, gap: float) -> None:
        self.gap = gap
        self.parted = False
        super().__init__()

    def edge(self, start, end, low, high, *forms):
        if self.parted:
            return super().edge(start, end, low, high, *forms)
        self.parted = True
        flat = self.add(*forms[0])
        bent = self.add(0x96, line(self.round, 0, self.gap, 1, 0, low, high))
        curve = self.add(0xC0, refs(flat, bent))
        ends = [
            self.add(
                0x0E,
                refs(curve, bent) + number(2) + struct.pack("<dIdI", value, 1, value, 1),
            )
            for value in (low, high)
        ]
        return self.add(st.EDGE, refs(curve, start, end, *ends) + b"\x21")


def heights(text: str) -> set[float]:
    return {
        round(float(rest.split("(")[1].split(")")[0].split(",")[2]), 6)
        for name, rest in entities(text).values()
        if name == "CARTESIAN_POINT"
    }


@pytest.mark.parametrize("gap", [GAP, -GAP])
def test_a_form_that_parts_from_the_first_one_is_not_written(gap: float) -> None:
    export = write(PartedArc(gap))

    assert export.refusal is None, export.refusal
    assert heights(export.step_text) == {0.0, HEIGHT}


def test_a_form_that_stays_on_the_first_one_is_the_one_written() -> None:
    export = write(PartedArc(1e-4))

    assert export.refusal is None, export.refusal
    assert heights(export.step_text) != {0.0, HEIGHT}


A, B, C = (0.0, 0.0, 0.0), (0.005, 0.0, 0.0), (0.0, 0.005, 0.0)


def edge(chosen, *others):
    """An edge whose forms end at these points, the chosen one first."""
    stated = tuple((point, point) for point in (chosen, *others))
    return SimpleNamespace(ends=stated[0], stated=stated), 0


@pytest.mark.parametrize(
    ("ends", "corner"),
    [
        # Two chosen forms of three end at one point.
        ([edge(A, B), edge(A), edge(B, B)], A),
        # No two chosen forms agree, and every edge has a form at B.
        ([edge(A, B), edge(B), edge(C, B)], B),
        # Nothing settles it: the middle of the ends stays.
        ([edge(A), edge(B)], None),
        ([edge(A, B), edge(B, A)], None),
        # The chosen forms agree.
        ([edge(A, B), edge(A, B)], None),
    ],
)
def test_the_corner_of_edges_that_part(ends, corner) -> None:
    assert ss._agreed_end(ends) == corner
