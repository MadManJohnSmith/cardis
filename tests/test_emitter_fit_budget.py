"""dyn-40: deterministic fit-budget refusal in the emitter adapter.

CI-safe synthetic geometry only: no corpus, no OCCT.  The budget is a
fail-closed work cap (decoded triangles), not a timeout, so the same mesh
must always refuse at the same point with the same metadata.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
EMITTER_SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_emitter.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses resolves __module__ via sys.modules
    spec.loader.exec_module(module)
    return module


ese = _load("exact_step_emitter_budget", EMITTER_SCRIPT)

from catpart.brep.exact_types import FaceGroup  # noqa: E402

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _box() -> tuple[list[Point], list[Triangle], list[FaceGroup]]:
    vertices, triangles, groups = ese._box_geometry()
    return vertices, triangles, groups


def test_default_budget_is_the_documented_constant():
    assert ese.FIT_BUDGET_TRIANGLES == 475_000


def test_fit_budget_refusal_is_deterministic():
    vertices, triangles, groups = _box()
    first, first_triangles = ese._emit_from_groups(
        vertices, triangles, groups, shell_closure=False, fit_budget_triangles=1
    )
    second, second_triangles = ese._emit_from_groups(
        vertices, triangles, groups, shell_closure=False, fit_budget_triangles=1
    )
    assert first.refusal == second.refusal == "fit-budget-exceeded"
    assert first.step_text == second.step_text == ""
    assert first.faces == second.faces == ()
    assert first.metadata == second.metadata
    assert first.metadata["fit_triangles"] == len(triangles) == 12
    assert first.metadata["fit_budget_triangles"] == 1
    assert first.metadata["shell_closure_skipped"] == "fit-budget-exceeded"
    assert "shell_closure_steps" not in first.metadata
    assert first_triangles == second_triangles


def test_fit_budget_above_the_mesh_keeps_the_normal_path():
    vertices, triangles, groups = _box()
    export, _emitted = ese._emit_from_groups(
        vertices, triangles, groups, shell_closure=False, fit_budget_triangles=100
    )
    assert export.refusal is None
    assert export.step_text
    assert export.faces


def test_zero_or_negative_budget_disables_the_cap():
    vertices, triangles, groups = _box()
    export, _emitted = ese._emit_from_groups(
        vertices, triangles, groups, shell_closure=False, fit_budget_triangles=0
    )
    assert export.refusal is None
    assert export.step_text
