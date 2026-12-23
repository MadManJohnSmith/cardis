"""Positive control of the torus search behind dyn-906 (#853)."""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path

import pytest

from catpart.brep.exact_types import FaceGroup

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/triage/n427_torus_deep_seed.py"
spec = importlib.util.spec_from_file_location("n427_torus_deep_seed", SCRIPT)
n427 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(n427)

ROWS, COLUMNS = 5, 7


def _patch(shift: tuple[float, float, float]):
    """60 degrees of the ring by 60 degrees of the tube, both radii 10 and 2 mm."""
    vertices = []
    for row in range(ROWS):
        tube = math.radians(20.0 + 60.0 * row / (ROWS - 1))
        for column in range(COLUMNS):
            ring = math.radians(60.0 * column / (COLUMNS - 1))
            reach = 10.0 + 2.0 * math.cos(tube)
            point = (reach * math.cos(ring), reach * math.sin(ring), 2.0 * math.sin(tube))
            vertices.append(tuple(point[i] + shift[i] for i in range(3)))
    triangles = []
    for start in range((ROWS - 1) * COLUMNS):
        if start % COLUMNS < COLUMNS - 1:
            other = start + COLUMNS
            triangles += [(start, start + 1, other + 1), (start, other + 1, other)]
    return vertices, triangles


@pytest.mark.parametrize("flat", [False, True], ids=["whole", "with-a-flat-triangle"])
@pytest.mark.parametrize("shift", [(0.0, 0.0, 0.0), (300.0, -120.0, 75.0)])
@pytest.mark.parametrize(
    "axes",
    [((0.0, 0.0, 1.0),), ((1.0, 0.0, 0.0),), ()],
    ids=["its-axis", "another-axis", "no-axis"],
)
def test_the_search_finds_a_real_torus(axes, shift, flat: bool) -> None:
    vertices, triangles = _patch(shift)
    if flat:
        triangles.append((0, 1, 0))
    group = FaceGroup(
        face_id=0, component_id=0, triangles=tuple(triangles), provenance="record"
    )
    values = dict(zip(n427.FIELDS[3:], n427.compare(vertices, group, axes), strict=True))
    assert values["major_mm"] == pytest.approx(10.0, abs=1e-3)
    assert values["minor_mm"] == pytest.approx(2.0, abs=1e-3)
    assert values["vertices_max_mm"] < n427.GATE_MM
    # The facets follow it: no more than the sag of steps of 10 and 15 degrees.
    assert values["least_turn_deg"] < 15.0
    assert values["facet_middle_max_mm"] < 0.1
