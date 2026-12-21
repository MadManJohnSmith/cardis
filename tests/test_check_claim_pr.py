"""Tests for the PR claim/issue guard (N-912, #940)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "agents" / "check_claim_pr.py"

sys.path.insert(0, str(SCRIPT.parent))
import check_claim_pr as guard  # noqa: E402

LIVE = {"claimed": True, "agent": "alice", "until": "2999-01-01T00:00:00Z"}


def event(
    tmp_path: Path,
    *,
    branch: str = "agent/alice/123-do-the-thing",
    body: str = "Closes #123",
    number: int = 7,
) -> Path:
    """One pull_request event payload, as GitHub delivers it."""
    path = tmp_path / "event.json"
    path.write_text(
        json.dumps(
            {
                "pull_request": {
                    "number": number,
                    "head": {"ref": branch},
                    "body": body,
                }
            }
        ),
        encoding="utf-8",
    )
    return path


def run(
    monkeypatch,
    event_path: Path,
    *,
    claim: dict | None = None,
    blockers: int = 0,
) -> int:
    monkeypatch.setattr(
        guard, "claim_status", lambda issue, repo: claim if claim is not None else {}
    )
    monkeypatch.setattr(guard, "open_blockers", lambda issue, repo: blockers)
    return guard.main(["--event", str(event_path)])


def test_own_claim_passes(monkeypatch, tmp_path: Path) -> None:
    assert run(monkeypatch, event(tmp_path), claim=LIVE) == 0


def test_foreign_claim_fails(monkeypatch, tmp_path: Path) -> None:
    foreign = {"claimed": True, "agent": "bob", "until": "2999-01-01T00:00:00Z"}
    assert run(monkeypatch, event(tmp_path), claim=foreign) == 1


def test_expired_claim_fails(monkeypatch, tmp_path: Path) -> None:
    # A status record can lag the clock (or be cached); the guard must not
    # trust ``claimed`` alone.
    expired = {"claimed": True, "agent": "alice", "until": "2020-01-01T00:00:00Z"}
    assert run(monkeypatch, event(tmp_path), claim=expired) == 1


def test_blocked_issue_fails(monkeypatch, tmp_path: Path) -> None:
    assert run(monkeypatch, event(tmp_path), claim=LIVE, blockers=1) == 1


def test_no_live_claim_fails(monkeypatch, tmp_path: Path) -> None:
    assert run(monkeypatch, event(tmp_path), claim={"claimed": False}) == 1


def test_branch_and_body_must_name_agent_and_issue(monkeypatch, tmp_path: Path) -> None:
    assert run(monkeypatch, event(tmp_path, branch="main"), claim=LIVE) == 1
    assert run(monkeypatch, event(tmp_path, body="no issue here"), claim=LIVE) == 1
