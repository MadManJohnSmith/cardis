"""Tests for the agent PR body checker (N-950, #956).

`scripts/agents/check_pr_body.py` fails a PR whose body leaves a field of
`.github/pull_request_template.md` empty.  Two fixture bodies under
`tests/fixtures/pr_body/` pin the contract: a filled body passes, a body
with one empty section fails naming that section.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "agents" / "check_pr_body.py"
TEMPLATE = ROOT / ".github" / "pull_request_template.md"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "pr_body"

sys.path.insert(0, str(SCRIPT.parent))

import check_pr_body as checker  # noqa: E402


def run(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        input=stdin, capture_output=True, text=True, check=False,
    )


def test_valid_fixture_passes():
    proc = run("--body-file", str(FIXTURES / "valid.md"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "OK" in proc.stdout


def test_empty_field_fixture_fails_naming_the_field():
    proc = run("--body-file", str(FIXTURES / "empty_field.md"))
    assert proc.returncode == 1
    assert "empty section '## Commands run and where'" in proc.stdout
    assert checker.check_body((FIXTURES / "empty_field.md").read_text()) == [
        "empty section '## Commands run and where'"
    ]


def test_template_headings_match_checker_fields():
    headings = re.findall(r"^## (.+)$", TEMPLATE.read_text(), re.M)
    assert headings == [*checker.FIELDS, checker.CHECKLIST]


def test_unfilled_template_fails_on_every_field_and_checklist_item():
    problems = checker.check_body(TEMPLATE.read_text())
    assert problems == [
        *(f"empty section '## {field}'" for field in checker.FIELDS),
        *(f"checklist item '{name}' is not ticked" for name in checker.CHECKLIST_ITEMS),
    ]


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("## Agent id\n\nsonnet-a7\n", "", "missing section '## Agent id'"),
        ("sonnet-a7", "TBD", "empty section '## Agent id'"),
        ("Closes #123", "Closes the bug", "'## Closes' needs a closing keyword"),
        ("none — tooling only", "L2 went up", "'## Metric effect' must be 'none'"),
        ("(local)", "", None),  # still says VM/local on another line
        ("- [x] No protected path", "- [ ] No protected path", "checklist item 'no protected path' is not ticked"),
        ("- [x] No new skip or xfail, no deleted test\n", "", "checklist item 'no new skip' is missing"),
    ],
)
def test_single_edits_to_the_valid_body(old, new, problem):
    body = (FIXTURES / "valid.md").read_text()
    assert old in body
    problems = checker.check_body(body.replace(old, new, 1))
    if problem is None:
        assert problems == []
    else:
        assert len(problems) == 1 and problems[0].startswith(problem), problems


def test_metric_effect_accepts_an_ab_csv_path():
    body = (FIXTURES / "valid.md").read_text().replace(
        "none — tooling only, no parser output changes.",
        "`docs/evidence/data/ab-n123-l2.csv`",
    )
    assert checker.check_body(body) == []


def test_reads_body_from_github_event_and_stdin(tmp_path):
    body = (FIXTURES / "valid.md").read_text()
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"body": body}}))
    assert run("--event", str(event)).returncode == 0
    assert run("--body-file", "-", stdin=body).returncode == 0

    event.write_text(json.dumps({"pull_request": {"body": None}}))
    proc = run("--event", str(event))
    assert proc.returncode == 1 and "missing section '## Closes'" in proc.stdout

    event.write_text(json.dumps({"push": {}}))
    assert run("--event", str(event)).returncode == 2


def test_inline_backticks_do_not_open_a_fence():
    body = (FIXTURES / "valid.md").read_text()
    body = body.replace("## Agent id\n\n", "## Agent id\n\n```x``` is a span, not a fence.\n", 1)
    assert checker.check_body(body) == []


def test_a_shorter_fence_inside_a_block_does_not_close_it():
    hidden = "````markdown\n```\n" + (FIXTURES / "valid.md").read_text() + "\n````\n"
    assert "missing section '## Closes'" in checker.check_body(hidden)


def test_a_box_ticked_only_inside_a_code_block_does_not_count():
    body = (FIXTURES / "valid.md").read_text()
    ticked = "- [x] No protected path"
    line = next(line for line in body.split("\n") if line.startswith(ticked))
    body = body.replace(line, line.replace("[x]", "[ ]") + f"\n\n```\n{line}\n```", 1)
    assert checker.check_body(body) == ["checklist item 'no protected path' is not ticked"]
