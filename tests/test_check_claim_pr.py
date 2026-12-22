"""Tests for the PR claim/issue guard (N-912, #940), on a fake ``gh api``."""

from __future__ import annotations

import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "agents"))
import check_claim_pr as guard  # noqa: E402

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
OWN = "/claim agent=alice until=2026-12-21T20:00:00Z"
FOREIGN = "/claim agent=bob until=2026-12-21T20:00:00Z"
EXPIRED = "/claim agent=alice until=2026-12-21T08:00:00Z"


def run(
    tmp_path: Path,
    threads: dict[int, str],
    *,
    branch: str = "agent/alice/123-do-the-thing",
    body: str = "Closes #123",
    blockers: dict[int, int] | None = None,
) -> int:
    """Run the guard on a PR event; ``threads`` maps an issue to its one comment."""

    def gh(args) -> str:
        path = args[2]
        issue = int(re.search(r"/issues/(\d+)/", path).group(1))
        if "/dependencies/blocked_by" in path:
            return str((blockers or {}).get(issue, ""))
        if issue not in threads:
            raise guard.claim.GhError("gh: Not Found (HTTP 404)")
        return json.dumps({
            "id": 1,
            "created_at": "2026-12-21T07:00:00Z",
            "author_association": "OWNER",
            "body": threads[issue],
        })

    event = tmp_path / "event.json"
    event.write_text(
        json.dumps({"pull_request": {"head": {"ref": branch}, "body": body}}), encoding="utf-8"
    )
    return guard.main(["--event", str(event)], runner=gh, now=NOW)


@pytest.mark.parametrize(
    ("comment", "code"), [(OWN, 0), (FOREIGN, 1), (EXPIRED, 1), ("no claim here", 1)]
)
def test_the_issue_must_be_claimed_by_the_branch_agent(tmp_path, comment, code) -> None:
    assert run(tmp_path, {123: comment}) == code


def test_an_open_blocker_fails(tmp_path) -> None:
    assert run(tmp_path, {123: OWN}, blockers={123: 99}) == 1


def test_every_closed_issue_is_checked(tmp_path) -> None:
    body = "- Closes #123\n- Fixes: #124\n"
    assert run(tmp_path, {123: OWN, 124: OWN}, body=body) == 0
    assert run(tmp_path, {123: OWN, 124: FOREIGN}, body=body) == 1


@pytest.mark.parametrize("body", ["no issue here", "<!-- Closes #123 -->"])
def test_a_body_that_closes_nothing_fails(tmp_path, body) -> None:
    assert run(tmp_path, {123: OWN}, body=body) == 1


def test_a_branch_without_an_agent_fails(tmp_path) -> None:
    assert run(tmp_path, {123: OWN}, branch="fix-things") == 1


def test_a_gh_failure_is_not_a_verdict(tmp_path) -> None:
    assert run(tmp_path, {}) == 2
