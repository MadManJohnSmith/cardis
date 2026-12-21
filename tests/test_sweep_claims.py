"""Tests for the expired-claim sweeper (N-911, #939), on a fake ``gh api``."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "agents"))
import sweep_claims  # noqa: E402

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
EXPIRED = "/claim agent=alice until=2026-12-21T08:00:00Z"
RENEWED = "/claim agent=alice until=2026-12-21T20:00:00Z"
RELEASED = "/release agent=alice"


class FakeGitHub:
    """One ``claimed`` issue (#123) with a thread, plus the repo's open PRs."""

    def __init__(self, *bodies: str, prs: tuple[dict, ...] = (), renewed_after_scan: bool = False):
        self.thread = [self._comment(i, body) for i, body in enumerate(bodies, 1)]
        self.prs = prs
        self.renewed_after_scan = renewed_after_scan
        self.label = True
        self.posted: list[str] = []

    @staticmethod
    def _comment(number: int, body: str) -> dict:
        return {
            "id": number,
            "created_at": f"2026-12-21T0{number}:00:00Z",
            "author_association": "OWNER",
            "body": body,
        }

    def __call__(self, args) -> str:
        if "POST" in args:
            self.posted.append(args[-1].removeprefix("body="))
            return json.dumps(self._comment(9, self.posted[-1]))
        if "DELETE" in args:
            assert args[-1].endswith("/issues/123/labels/claimed")
            self.label = False
            return ""
        path = args[2]
        if "/pulls?" in path:
            rows = self.prs
        elif "/comments?" in path:
            rows = tuple(self.thread)
            if self.renewed_after_scan:
                self.thread.append(self._comment(len(self.thread) + 1, RENEWED))
                self.renewed_after_scan = False
        else:
            rows = ({"number": 123},)
        return "\n".join(json.dumps(row) for row in rows)


def _sweep(github: FakeGitHub, *argv: str) -> None:
    assert sweep_claims.main(list(argv), runner=github, now=NOW) == 0


def test_an_expired_claim_is_released_and_commented() -> None:
    github = FakeGitHub(EXPIRED)
    _sweep(github, "--apply")
    assert not github.label
    assert github.posted == [
        "claim by `alice` expired at `2026-12-21T08:00:00Z`, no linked PR"
    ]


def test_a_dry_run_reports_and_changes_nothing(capsys) -> None:
    github = FakeGitHub(EXPIRED)
    _sweep(github)
    assert "claim by alice expired at 2026-12-21T08:00:00Z" in capsys.readouterr().out
    assert github.label and not github.posted


def test_live_and_released_claims_are_left_alone() -> None:
    for bodies in ((EXPIRED, RENEWED), (EXPIRED, RELEASED)):
        github = FakeGitHub(*bodies)
        _sweep(github, "--apply")
        assert github.label and not github.posted


def test_a_claim_renewed_after_the_scan_is_not_released() -> None:
    github = FakeGitHub(EXPIRED, renewed_after_scan=True)
    _sweep(github, "--apply")
    assert github.label and not github.posted


def test_only_an_open_pr_for_this_issue_keeps_the_claim() -> None:
    own = {"body": "Closes #123", "head": "agent/alice/123-x"}
    other = {"body": "Closes #1234", "head": "agent/bob/1234-x"}
    for prs, kept in (((own,), True), ((other,), False)):
        github = FakeGitHub(EXPIRED, prs=prs)
        _sweep(github, "--apply")
        assert github.label is kept
