"""The timing builder of dyn-893 refuses a changed answer (#872)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts/triage/n461_bspline_projection_speed.py"
)
_spec = importlib.util.spec_from_file_location("n461_speed", SCRIPT)
assert _spec is not None and _spec.loader is not None
speed = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(speed)


def _csv_rows() -> list[dict]:
    return [
        {
            "sample": sample,
            "sha12": sha12,
            "base_cpu_s": "2.00",
            "head_cpu_s": "1.00",
            "base_result": "step",
            "head_result": "step",
            "base_step_sha12": "aa",
            "head_step_sha12": "aa",
        }
        for sha12, sample in speed.sample_parts().items()
    ]


def test_equal_answers_pass_and_a_timeout_may_become_an_answer() -> None:
    rows = _csv_rows()
    assert speed.check(rows) == []
    rows[0].update(base_result="timeout", base_step_sha12="")
    assert speed.check(rows) == []


@pytest.mark.parametrize(
    "change",
    [{"head_step_sha12": "bb"}, {"head_result": "timeout", "head_step_sha12": ""}],
)
def test_another_answer_fails(change: dict) -> None:
    rows = _csv_rows()
    rows[3].update(change)
    (problem,) = speed.check(rows)
    assert rows[3]["sha12"] in problem


def test_a_missing_part_fails() -> None:
    assert speed.check(_csv_rows()[1:])


def test_build_refuses_two_answers_of_one_arm(tmp_path: Path) -> None:
    sha12 = next(iter(speed.sample_parts()))
    raw = tmp_path / "rows.csv"
    raw.write_text(f"base,{sha12},1.0,step,aa\nbase,{sha12},1.0,step,bb\n")
    with pytest.raises(SystemExit, match="2 different results"):
        speed.build(raw)


def test_a_named_refusal_may_become_a_step_file_and_nothing_else() -> None:
    sha12, refusal = next(iter(speed.REFUSED_BEFORE.items()))
    rows = _csv_rows()
    (row,) = (row for row in rows if row["sha12"] == sha12)
    row.update(base_result=refusal, base_step_sha12="")
    assert speed.check(rows) == []
    row.update(base_result="unfitted-faces")
    assert len(speed.check(rows)) == 1
    row.update(base_result=refusal, head_result="no-closed-shell", head_step_sha12="")
    assert len(speed.check(rows)) == 1
