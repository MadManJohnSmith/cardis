"""The search of dyn-906 has to find a torus where there is one (#853)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/triage/n427_torus_deep_seed.py"


def _script():
    spec = importlib.util.spec_from_file_location("n427_torus_deep_seed", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_search_finds_the_known_tori() -> None:
    found = _script().control()
    assert len(found) == 48
    # One row of facets that turn 90 degrees does not follow its torus.
    assert [size for size, _first, deep in found if not deep] == [(3.5, 2.0, 40, 90, 1)]


def test_a_triangle_with_no_area_does_not_stop_the_search() -> None:
    script = _script()
    triangles = script.patch(20.0, 2.0, 120, 90, 4, (30.0, -80.0, 5.0), (0.3, 0.2, 1.0))
    a, b, _c = triangles[0]
    _nearest, follows = script.search([*triangles, (a, b, b)], [(0.0, 0.0, 1.0)])
    assert follows is not None and follows.max_mm <= script.GATE_MM
    assert abs(follows.major_radius - 20.0) < 1e-2 and abs(follows.minor_radius - 2.0) < 1e-2
