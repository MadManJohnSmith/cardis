"""The census of dyn-898 finds a solid inside another one, and not a cavity."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/triage/n1204_capped_holes.py"
spec = importlib.util.spec_from_file_location("n1204_capped_holes", SCRIPT)
census = importlib.util.module_from_spec(spec)
spec.loader.exec_module(census)

QUADS = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]


def _box(vertices: list, low: float, side: float, *, cavity: bool = False):
    base, high = len(vertices), low + side
    vertices += [
        (x, y, z)
        for z in (low, high)
        for x, y in ((low, low), (high, low), (high, high), (low, high))
    ]
    shell = [
        (base + a, base + b, base + c)
        for p, q, r, s in QUADS
        for a, b, c in ((p, q, r), (p, r, s))
    ]
    if cavity:
        return [(a, c, b) for a, b, c in shell], -(side**3), True
    return shell, side**3, True


@pytest.mark.parametrize(
    ("low", "side", "cavity", "expected"),
    [(4.0, 2.0, False, 1), (4.0, 2.0, True, 0), (20.0, 2.0, False, 0), (9.0, 2.0, False, 0)],
)
def test_solids_inside(low: float, side: float, cavity: bool, expected: int) -> None:
    vertices: list = []
    shells = [_box(vertices, 0.0, 10.0), _box(vertices, low, side, cavity=cavity)]
    assert census.solids_inside(vertices, shells) == expected
    closed_in_the_file = [(shell, volume, False) for shell, volume, _capped in shells]
    assert census.solids_inside(vertices, closed_in_the_file) == 0


def test_an_error_after_the_change_is_not_a_part_without_caps(tmp_path: Path) -> None:
    base, head = tmp_path / "base.jsonl", tmp_path / "head.jsonl"
    base.write_text(
        '{"sha12": "a", "path": "x.CATPart", "caps": 2, "shells": 1, "inside": 0,'
        ' "volume_mm3": "5"}\n'
    )
    head.write_text('{"sha12": "a", "path": "x.CATPart", "error": "TimeoutError: "}\n')
    text = census.table(census.build(base, head))
    assert "| parts with no result (no mesh, or out of time) | 0 | 1 |" in text
    assert "2 → TimeoutError" in text
