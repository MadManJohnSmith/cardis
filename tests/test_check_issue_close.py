"""scripts/agents/check_issue_close.py: which closes stand.

The base objects are GitHub's own answers of 2026-12-21 for #814 (closed by a
merged PR) and #951 (closed by hand on 2026-12-19 with its CI job not built).
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "agents"))

import check_issue_close as guard  # noqa: E402
import claim  # noqa: E402

PR_1134 = {"number": 1134, "merged": True, "baseRefName": "main"}
BY_PR = {
    "defaultBranchRef": {"name": "main"},
    "issue": {
        "state": "CLOSED",
        "stateReason": "COMPLETED",
        "labels": {"nodes": [{"name": "ready-for-agent"}, {"name": "l2"}]},
        "subIssuesSummary": {"total": 0, "completed": 0},
        "closedByPullRequestsReferences": {"nodes": [PR_1134]},
        "timelineItems": {"nodes": [{"closer": {"__typename": "PullRequest", **PR_1134}}]},
    },
}
BY_HAND = {
    "defaultBranchRef": {"name": "main"},
    "issue": {
        "state": "CLOSED",
        "stateReason": "COMPLETED",
        "labels": {"nodes": [{"name": "ready-for-agent"}, {"name": "process"}]},
        "subIssuesSummary": {"total": 0, "completed": 0},
        "closedByPullRequestsReferences": {"nodes": []},
        "timelineItems": {"nodes": [{"closer": None}]},
    },
}


def by_hand(**changes: object) -> dict:
    answer = copy.deepcopy(BY_HAND)
    answer["issue"].update(changes)
    return answer


def test_a_merged_pr_closes_and_a_hand_does_not() -> None:
    assert guard.verdict(BY_PR) == (True, "PR #1134 is merged into main")
    assert guard.verdict(BY_HAND) == (False, "closed as completed with no PR merged into main")


@pytest.mark.parametrize(
    "changes",
    [
        {"state": "OPEN", "stateReason": "REOPENED"},
        {"stateReason": "NOT_PLANNED"},
        {"stateReason": "DUPLICATE"},
        {"labels": {"nodes": [{"name": "process"}, {"name": "owner-approved"}]}},
        {"labels": {"nodes": [{"name": "wayfinder:research"}]}},
        {"subIssuesSummary": {"total": 29, "completed": 29}},
        {"closedByPullRequestsReferences": {"nodes": [PR_1134]}},
        {"timelineItems": {"nodes": [{"closer": {"__typename": "Commit", "oid": "a" * 40}}]}},
    ],
)
def test_closes_that_stand(changes: dict) -> None:
    assert guard.verdict(by_hand(**changes))[0]


@pytest.mark.parametrize(
    "changes",
    [
        {"labels": {"nodes": [{"name": "ready-for-human"}]}},
        {"subIssuesSummary": {"total": 29, "completed": 20}},
        {"closedByPullRequestsReferences": {"nodes": [{**PR_1134, "merged": False}]}},
        {"closedByPullRequestsReferences": {"nodes": [{**PR_1134, "baseRefName": "integration/x"}]}},
    ],
)
def test_closes_that_do_not(changes: dict) -> None:
    assert not guard.verdict(by_hand(**changes))[0]


class Gh:
    def __init__(self, answer: dict) -> None:
        self.answer, self.writes = answer, []

    def __call__(self, args: list[str]) -> str:
        if args[1] == "graphql":
            return json.dumps({"data": {"repository": self.answer}})
        self.writes.append(args)
        return ""


def test_apply_reopens_and_says_why() -> None:
    gh = Gh(BY_HAND)
    assert guard.main(["951", "--repo", "o/r", "--apply"], gh) == 0
    reopen, comment = gh.writes
    assert reopen == ["api", "-X", "PATCH", "repos/o/r/issues/951", "-f", "state=open"]
    assert comment[1] == "repos/o/r/issues/951/comments" and "Closes #951" in comment[-1]


@pytest.mark.parametrize(("answer", "code"), [(BY_HAND, 1), (BY_PR, 0)])
def test_without_apply_nothing_is_written(answer: dict, code: int) -> None:
    gh = Gh(answer)
    assert guard.main(["951"], gh) == code
    assert gh.writes == []


def test_a_gh_failure_is_not_a_verdict() -> None:
    def broken(args: list[str]) -> str:
        raise claim.GhError("HTTP 502")

    assert guard.main(["951", "--apply"], broken) == 2
