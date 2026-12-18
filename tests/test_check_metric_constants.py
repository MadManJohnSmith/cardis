"""Tests for the metric-constant guard (N-924, #944).

`scripts/agents/check_metric_constants.py` has two modes: the inventory
(tagged constants of the tree == `docs/agents/metric-constants.csv`), run
here against this repo, and the PR mode (base vs head refs plus the PR's
label and body), run here on small git repos built per case.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "agents"))

import check_metric_constants as mc  # noqa: E402
import check_test_weakening as weakening  # noqa: E402

VALIDATE = "scripts/triage/exact_step_validate.py"
TOLERANCE_LINE = "MAX_VERTEX_DIST_MM = 1e-3  # metric-constant: ADR-0006"

BASE = {
    "scripts/metric.py": (
        '"""A fixture module."""\n\n'
        f"{TOLERANCE_LINE}\n"
        "ENTITIES = frozenset(  # metric-constant: ADR-0006\n"
        '    {"PLANE", "CYLINDRICAL_SURFACE"}\n'
        ")\n"
        "UNTAGGED = 5\n"
    ),
    "tests/test_x.py": "def test_x():\n    assert True\n",
}


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", *args],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


def make_repo(root: Path, head: dict[str, str | None]) -> Path:
    """A repo whose HEAD^1 is BASE and whose HEAD applies `head` (None deletes)."""
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    for commit, files in (("base", BASE), ("head", head)):
        for path, text in files.items():
            if text is None:
                (root / path).unlink()
            else:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(text, encoding="utf-8")
        git(root, "add", "-A")
        git(root, "commit", "-q", "--allow-empty", "-m", commit)
    return root


def event(tmp_path: Path, labels: list[str], body: str) -> str:
    path = tmp_path / "event.json"
    path.write_text(
        json.dumps({"pull_request": {"labels": [{"name": n} for n in labels], "body": body}}), encoding="utf-8"
    )
    return str(path)


def edited(old: str, new: str) -> dict[str, str | None]:
    text = BASE["scripts/metric.py"]
    assert old in text
    return {"scripts/metric.py": text.replace(old, new)}


def pr_findings(root: Path) -> list[mc.Finding]:
    base = mc.scan(mc.tagged_files("HEAD^1", root))[0]
    head = {c.path: mc.read("HEAD", c.path, root) for c in base.values() if (root / c.path).exists()}
    return mc.compare(base, head)


# --- inventory: this repo ---------------------------------------------------


def test_repo_inventory_matches_the_csv(capsys: pytest.CaptureFixture[str]) -> None:
    assert mc.main([]) == 0, capsys.readouterr().out


def test_inventory_covers_the_rule_3_and_fit_budget_constants() -> None:
    constants, findings = mc.scan(mc.tagged_files(None))
    assert findings == []
    assert constants[(VALIDATE, "MAX_VERTEX_DIST_MM")].value == "1e-3"
    assert constants[(VALIDATE, "PLANE_VOLUME_TOL_REL")].value == "1e-6"
    assert constants[("scripts/triage/exact_step_emitter.py", "FIT_BUDGET_TRIANGLES")].value == "475_000"
    assert constants[("src/catpart/brep/exact_solid.py", "CORNER_REFIT_TOLERANCE_MM")].adrs == ("ADR-0007",)


def test_changing_the_vertex_tolerance_breaks_the_inventory() -> None:
    text = (ROOT / VALIDATE).read_text(encoding="utf-8")
    assert TOLERANCE_LINE in text
    constants, _ = mc.scan({VALIDATE: text.replace(TOLERANCE_LINE, TOLERANCE_LINE.replace("1e-3", "2e-3"))})
    rows, _ = mc.read_csv((ROOT / mc.CSV_PATH).read_text(encoding="utf-8"))
    rows = {k: v for k, v in rows.items() if k[0] == VALIDATE}
    found = mc.check_inventory(constants, rows)
    assert [(f.kind, "MAX_VERTEX_DIST_MM" in f.message) for f in found] == [("value", True)]


def test_inventory_flags_missing_rows_stale_rows_and_adr_mismatch() -> None:
    constants, _ = mc.scan({"scripts/metric.py": BASE["scripts/metric.py"]})
    rows = {
        ("scripts/metric.py", "MAX_VERTEX_DIST_MM"): {"value": "0.001", "adr": "ADR-0007", "why": "Rule 3"},
        ("scripts/metric.py", "GONE"): {"value": "1", "adr": "ADR-0006", "why": "x"},
    }
    kinds = sorted(f.kind for f in mc.check_inventory(constants, rows))
    # ENTITIES has no row, GONE is not tagged, the tolerance row names another ADR.
    assert kinds == ["adr", "inventory", "inventory"]


def test_malformed_tags_are_findings() -> None:
    text = "X = 1  # metric-constant: see the plan\n\ndef f():\n    # metric-constant: ADR-0006\n    return 1\n"
    constants, found = mc.scan({"scripts/bad.py": text})
    assert constants == {}
    assert [f.message.split(": ", 1)[1] for f in found] == [
        "tag names no ADR (`# metric-constant: ADR-NNNN`)",
        "tag is not on the first line of a module-level constant",
    ]


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("1e-3", "0.001", True),
        ("2.0e-3", "2e-3", True),
        ("475_000", "475000", True),
        ("1e-3", "2e-3", False),
        ("frozenset({'A', 'B'})", "frozenset({'B', 'A'})", True),
        ("frozenset({'A', 'B'})", "frozenset({'A'})", False),
        ("re.compile('a\\\\Z')", "re.compile('a\\\\Z')", True),
        ("re.compile('a\\\\Z')", "re.compile('a$')", False),
    ],
)
def test_same_value(a: str, b: str, same: bool) -> None:
    assert mc.same_value(a, b) is same


# --- PR mode ----------------------------------------------------------------


def test_unchanged_or_reformatted_values_are_not_findings(tmp_path: Path) -> None:
    head = edited("MAX_VERTEX_DIST_MM = 1e-3", "MAX_VERTEX_DIST_MM = 0.001")
    head["scripts/new.py"] = "NEW = 3  # metric-constant: ADR-0006\n"
    assert pr_findings(make_repo(tmp_path, head)) == []


def test_changed_value_is_a_finding(tmp_path: Path) -> None:
    found = pr_findings(make_repo(tmp_path, edited("= 1e-3", "= 2e-3")))
    assert [(f.kind, f.message) for f in found] == [
        ("value", "scripts/metric.py:3: `MAX_VERTEX_DIST_MM` (ADR-0006) changed from 1e-3 to 2e-3")
    ]


@pytest.mark.parametrize(
    "rebinding",
    [
        "MAX_VERTEX_DIST_MM *= 2\n",
        "if True:\n    MAX_VERTEX_DIST_MM = 2e-3\n",
        "def widen():\n    global MAX_VERTEX_DIST_MM\n    MAX_VERTEX_DIST_MM = 2e-3\n",
    ],
)
def test_rebinding_the_tagged_name_is_a_finding(tmp_path: Path, rebinding: str) -> None:
    head = {"scripts/metric.py": BASE["scripts/metric.py"] + rebinding}
    assert [f.kind for f in pr_findings(make_repo(tmp_path, head))] == ["rebound"]


def test_removed_tag_deleted_constant_and_deleted_file_are_findings(tmp_path: Path) -> None:
    assert [f.kind for f in pr_findings(make_repo(tmp_path / "a", edited("1e-3  # metric-constant: ADR-0006\n", "1e-3\n")))] == [
        "untagged"
    ]
    assert [f.kind for f in pr_findings(make_repo(tmp_path / "b", edited(TOLERANCE_LINE + "\n", "")))] == ["gone"]
    assert sorted(f.kind for f in pr_findings(make_repo(tmp_path / "c", {"scripts/metric.py": None}))) == [
        "gone", "gone"
    ]


def test_cli_needs_both_the_label_and_an_adr_reference(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_repo(tmp_path / "repo", edited("= 1e-3", "= 2e-3"))
    args = ["--repo", str(root), "--base", "HEAD^1", "--head", "HEAD"]
    assert mc.main(args) == 1
    assert mc.main([*args, "--event", event(tmp_path, ["owner-approved"], "No reference.")]) == 1
    assert "an ADR reference in the PR body" in capsys.readouterr().out
    assert mc.main([*args, "--event", event(tmp_path, ["process"], "Per ADR-0007.")]) == 1
    assert "the `owner-approved` label" in capsys.readouterr().out
    assert mc.main([*args, "--event", event(tmp_path, ["owner-approved"], "Per ADR-0007."), "--github-annotations"]) == 0
    out = capsys.readouterr().out
    assert "::error title=metric constant (value)::" in out
    assert "names ADR-0007: passing" in out


def test_cli_usage_errors(tmp_path: Path) -> None:
    root = make_repo(tmp_path, {})
    assert mc.main(["--repo", str(root), "--base", "no-such-ref", "--head", "HEAD"]) == 2
    with pytest.raises(SystemExit):
        mc.main(["--repo", str(root), "--base", "HEAD^1"])


def test_test_guard_job_carries_the_metric_guard(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The CI `test guard` job runs check_test_weakening.py, which runs this guard."""
    root = make_repo(tmp_path / "repo", edited("= 1e-3", "= 2e-3"))
    assert weakening.main(["--repo", str(root)]) == 1
    out = capsys.readouterr().out
    assert "no test weakening found" in out
    assert "`MAX_VERTEX_DIST_MM` (ADR-0006) changed from 1e-3 to 2e-3" in out
    approved = event(tmp_path, ["owner-approved"], "Moves the Rule 3 budget per ADR-0006.")
    assert weakening.main(["--repo", str(root), "--event", approved]) == 0
