"""Tests for scripts/agents/check_ready.py, the definition-of-ready checker (N-904, #936).

No network: ``gh api`` is replaced by a fake runner. The fixture
``tests/fixtures/check_ready/issues-ready-for-agent.json`` holds 10 real open
``ready-for-agent`` issues recorded on 2026-12-15 (``gh api
'repos/MadManJohnSmith/catpart-parser/issues?state=open&labels=ready-for-agent'``),
trimmed to ``number``, ``title``, ``labels`` and ``body``. Each was checked by
hand against the four requirements; ``HAND_CHECKED`` is that reading, so a
false positive (a field reported missing that the body has) fails a test.
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "agents" / "check_ready.py"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "check_ready" / "issues-ready-for-agent.json"
REPO = "MadManJohnSmith/cardis"
NOW = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)


def _load():
    spec = importlib.util.spec_from_file_location("agent_check_ready", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["agent_check_ready"] = module
    spec.loader.exec_module(module)
    return module


check_ready = _load()
SPEC = check_ready.SPEC
DO = check_ready.DO
DONE = check_ready.DONE_WHEN
PARTS = check_ready.PARTS_OR_REPRODUCE

# Hand-checked on 2026-12-15: what each recorded body lacks. None of the 10
# carries an agent-spec block yet.
HAND_CHECKED = {
    801: [SPEC],  # Do, Reproduce, Done when
    808: [SPEC],  # Parts, Do, Reproduce, Done when, ### Part lists
    814: [SPEC],  # Part, Do, Done when
    822: [SPEC, DO, DONE, PARTS],  # one prose line only
    835: [SPEC, PARTS],  # "reproduces" appears only inside Context/Done when prose
    853: [SPEC, DO, PARTS],  # Context and Done when only
    866: [SPEC],  # Parts, Do, Done when, ### Part lists
    896: [SPEC, DO, PARTS],  # Done when only
    936: [SPEC, PARTS],  # Do, Done when
    961: [SPEC, PARTS],  # Do, Done when
}

VALID_SPEC = {
    "allowed_paths": ["scripts/agents/check_ready.py"],
    "done_check": "python3 -m pytest -q tests/test_agent_check_ready.py",
    "metric_effect": "none",
    "size": "S",
}


def _spec_block(spec: dict | str = VALID_SPEC) -> str:
    text = spec if isinstance(spec, str) else json.dumps(spec)
    return f"```agent-spec\n{text}\n```\n"


def _issues() -> list[dict]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _form_body(parts: str, reproduce: str, spec: str) -> str:
    """A body as GitHub renders the Lever issue form (.github/ISSUE_TEMPLATE/lever.yml)."""
    return (
        "### Plan ID\n\nN-999\n\n### Parent\n\n#932\n\n### Size\n\nS\n\n"
        "### Metric\n\nexact\n\n### Context\n\nAt `main @ abc1234`: something.\n\n"
        f"### Parts list\n\n```text\n{parts}\n```\n\n"
        f"### Reproduce\n\n```shell\n{reproduce}\n```\n\n"
        "### Do\n\nTry the change.\n\n### Done when\n\nA test passes.\n\n"
        f"### Blocked by\n\nnone\n\n### agent-spec block\n\n{spec}"
    )


class FakeGh:
    """A fake ``gh`` that answers the issue-list call from ``issues``."""

    def __init__(self, issues: list[dict], fail: bool = False):
        self.issues = issues
        self.fail = fail
        self.calls: list[list[str]] = []

    def __call__(self, argv):
        argv = list(argv)
        self.calls.append(argv)
        if self.fail:
            raise check_ready.claim.GhError("HTTP 502: bad gateway")
        assert argv[:2] == ["api", "--paginate"]
        assert argv[3:] == ["--jq", check_ready.LIST_JQ]
        return "".join(json.dumps(issue) + "\n" for issue in self.issues)


def _run(argv, runner=None):
    out, err = io.StringIO(), io.StringIO()
    code = check_ready.main(argv, runner=runner or FakeGh([]), now=NOW, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


# --- the 10 hand-checked issues -----------------------------------------------


def test_fixture_holds_the_ten_hand_checked_issues():
    assert sorted(issue["number"] for issue in _issues()) == sorted(HAND_CHECKED)
    for issue in _issues():
        assert "ready-for-agent" in [label["name"] for label in issue["labels"]]


@pytest.mark.parametrize("number", sorted(HAND_CHECKED))
def test_hand_checked_issue_reports_exactly_what_it_lacks(number):
    issue = next(issue for issue in _issues() if issue["number"] == number)
    finding = check_ready.check_issue(number, issue["title"], issue["body"])
    assert finding.missing == HAND_CHECKED[number]


def test_issues_without_a_block_say_so_and_are_not_called_invalid():
    finding = check_ready.check_issue(936, "t", next(i for i in _issues() if i["number"] == 936)["body"])
    assert finding.spec_error is not None and "no ```agent-spec" in finding.spec_error


# --- what counts as a field -----------------------------------------------------


def test_labelled_lines_with_a_spec_make_an_issue_ready():
    body = "- Do: change it.\n- Reproduce: `python x.py`.\n- Done when: tests pass.\n\n" + _spec_block()
    finding = check_ready.check_issue(1, "t", body)
    assert finding.ready and finding.missing == []


@pytest.mark.parametrize(
    "line",
    ["**Do**: change it.", "**Do:** change it.", "* Do: change it.", "Do: change it.", "- __Do__: x"],
)
def test_bold_and_bare_labels_count(line):
    assert check_ready.DO in check_ready.prose_fields(line + "\n")


def test_done_when_is_not_read_as_do_and_empty_values_do_not_count():
    fields = check_ready.prose_fields("- Done when: x.\n- Do:\n- Parts: none\n- Reproduce: _No response_\n")
    assert fields == {check_ready.DONE_WHEN}


def test_labels_inside_a_fence_do_not_count():
    body = "Example:\n\n```markdown\n- Do: x\n- Done when: y\n- Parts: list `A` (3)\n```\n"
    assert check_ready.prose_fields(body) == set()


def test_rules_section_part_lists_rule_does_not_count_as_a_parts_list():
    body = (
        "- Do: x\n- Done when: y\n\n### Rules for this issue\n"
        "- **Part lists**: `sha12  local_path  [extra]`, generated by `lists.py`.\n"
        "- Reproduce: not a real field here\n"
    )
    assert check_ready.prose_fields(body) == {check_ready.DO, check_ready.DONE_WHEN}


def test_part_lists_heading_counts():
    body = "- Do: x\n\n### Part lists\n\n**`L`** (1 parts)\n```\nabcdef012345  a.CATPart\n```\n"
    assert "parts" in check_ready.prose_fields(body)


def test_rendered_issue_form_with_spec_is_ready():
    body = _form_body("abcdef012345  corpus/a.CATPart", "python -m catpart x", _spec_block())
    assert check_ready.check_issue(1, "t", body).missing == []


def test_rendered_issue_form_with_no_parts_and_no_reproduce():
    body = _form_body("none", "_No response_", _spec_block()).replace(
        "```shell\n_No response_\n```", "_No response_"
    )
    assert check_ready.check_issue(1, "t", body).missing == [PARTS]


def test_spec_parts_list_or_commands_fill_the_parts_or_reproduce_item():
    prose = "- Do: x\n- Done when: y\n\n"
    with_parts = dict(VALID_SPEC, parts_list="X/val/open-shell-3-free-edges")
    with_commands = dict(VALID_SPEC, commands=["python3 -m pytest -q tests/test_x.py"])
    assert check_ready.check_issue(1, "t", prose + _spec_block(with_parts)).ready
    assert check_ready.check_issue(1, "t", prose + _spec_block(with_commands)).ready
    assert check_ready.check_issue(1, "t", prose + _spec_block()).missing == [PARTS]


def test_invalid_spec_is_missing_with_its_reason():
    bad = dict(VALID_SPEC)
    del bad["done_check"]
    finding = check_ready.check_issue(1, "t", "- Do: x\n- Done when: y\n- Reproduce: z\n\n" + _spec_block(bad))
    assert finding.missing == [SPEC]
    assert "done_check" in finding.spec_error


@pytest.mark.parametrize(
    "done_check",
    [
        "true",
        ":",
        "exit",
        "exit 0",
        "exit  0",
        "/bin/true",
        "true;",
        "pytest -q || true",
        "pytest -q; exit 0",
        "true # placeholder",
        "# TODO",
        "pytest -q || true # todo",
        "grep -q '#' f || true # it's a todo",
        "exit;",
        "test $# = 0 || true",
        "grep -q -e'#960' f || true",
        'grep -q "\\"" f || true',
        "grep -q \\\\# f || true;# todo",
    ],
)
def test_a_done_check_that_cannot_fail_is_no_spec(done_check):
    # Real placeholders of 2026-12-19 (#960): `true` passed on 16 open issues.
    body = "- Do: x\n- Done when: y\n- Reproduce: z\n\n" + _spec_block(dict(VALID_SPEC, done_check=done_check))
    finding = check_ready.check_issue(1, "t", body)
    assert finding.missing == [SPEC]
    assert "cannot fail" in finding.spec_error
    assert "| #1 t | invalid | ok | ok | ok |" in check_ready.render([finding], "ready-for-agent", NOW)


@pytest.mark.parametrize(
    "done_check",
    [
        "test -s docs/true",
        "for n in 1 2; do test -s $n || exit 1; done",
        "grep -q true x.txt",
        "test \"$(cat x)\" = true",
        "grep -q BAD f && exit 1 || true",
        "set -e; pytest -q; exit 0",
        "pytest -q || exit",
        "grep -q ' # true' f",
        "test $# = 0 || test -s a#b",
    ],
)
def test_a_done_check_that_can_fail_counts(done_check):
    body = "- Do: x\n- Done when: y\n- Reproduce: z\n\n" + _spec_block(dict(VALID_SPEC, done_check=done_check))
    assert check_ready.check_issue(1, "t", body).ready


# --- report and CLI -------------------------------------------------------------


def test_report_from_fixture_file(tmp_path):
    issues = _issues() + [{"number": 999, "title": "a PR", "body": "", "pull_request": {}}]
    path = tmp_path / "issues.json"
    path.write_text(json.dumps(issues), encoding="utf-8")
    code, out, err = _run(["--issues-file", str(path)])
    assert code == check_ready.EXIT_NOT_READY and err == ""
    assert "at 2026-12-15T12:00:00Z: 10; ready: 0; lacking something: 10." in out
    assert "agent-spec: 10, Do: 3, Done when: 1, parts list or reproduce command: 6." in out
    assert "| #822 N-252 · Parser for `0xcb` surface records to unblock `0xf1` kind 3 | missing | missing | missing | missing |" in out
    assert "#999" not in out


def test_json_output_and_invalid_block_in_report():
    bad = dict(VALID_SPEC, size="L")
    issues = [
        {"number": 2, "title": "bad | spec", "body": "- Do: x\n- Done when: y\n- Parts: `a`\n\n" + _spec_block(bad)},
        {"number": 1, "title": "ok", "body": "- Do: x\n- Done when: y\n- Parts: `a`\n\n" + _spec_block()},
    ]
    gh = FakeGh(issues)
    code, out, _ = _run(["--json"], runner=gh)
    assert code == check_ready.EXIT_NOT_READY
    data = json.loads(out)
    assert [row["number"] for row in data] == [1, 2]
    assert data[0]["ready"] is True and data[1]["missing"] == [SPEC]
    code, out, _ = _run([], runner=gh)
    assert "| #2 bad \\| spec | invalid | ok | ok | ok |" in out
    assert "Invalid `agent-spec` blocks:" in out and "- #2: invalid agent-spec block" in out


def test_all_ready_exits_zero_and_lists_with_a_get_only():
    issue = {"number": 5, "title": "ok", "body": "- Do: x\n- Done when: y\n- Reproduce: z\n\n" + _spec_block()}
    gh = FakeGh([issue])
    code, out, _ = _run(["--label", "ready-for-agent"], runner=gh)
    assert code == check_ready.EXIT_OK
    assert "Every listed issue meets the definition of ready." in out
    assert gh.calls == [
        [
            "api",
            "--paginate",
            f"repos/{REPO}/issues?state=open&labels=ready-for-agent&per_page=100",
            "--jq",
            check_ready.LIST_JQ,
        ]
    ]


def test_gh_failure_and_bad_input_exit_two(tmp_path):
    code, _, err = _run([], runner=FakeGh([], fail=True))
    assert code == check_ready.EXIT_USAGE and "gh api failed" in err
    path = tmp_path / "issues.json"
    path.write_text('{"number": 1}', encoding="utf-8")
    code, _, err = _run(["--issues-file", str(path)])
    assert code == check_ready.EXIT_USAGE and "JSON array" in err
    code, _, _ = _run(["--bogus"])
    assert code == check_ready.EXIT_USAGE
