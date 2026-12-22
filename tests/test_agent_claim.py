"""Tests for scripts/agents/claim.py, the shared-account claim protocol (N-910, #938).

``gh api`` is mocked by ``FakeGitHub``: it reads the argv the script would hand
to ``gh`` and answers from one in-memory thread, so two agents can share it.
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "agents" / "claim.py"

T0 = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)


def _load():
    spec = importlib.util.spec_from_file_location("agent_claim", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["agent_claim"] = module
    spec.loader.exec_module(module)
    return module


claim = _load()


def iso(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeGitHub:
    """One issue's comments and labels behind a fake ``gh api``."""

    def __init__(self, issue: int = 938, title: str = "Claim protocol: shared account"):
        self.issue = issue
        self.title = title
        self.comments: list[dict] = []
        self.labels: set[str] = set()
        self.next_id = 1000
        self.clock = T0
        self.calls: list[list[str]] = []

    def add_comment(self, body: str, at: datetime | None = None, association: str = "OWNER") -> dict:
        self.next_id += 1
        comment = {
            "id": self.next_id,
            "created_at": iso(at or self.clock),
            "author_association": association,
            "body": body,
        }
        self.comments.append(comment)
        return comment

    def __call__(self, argv):
        argv = list(argv)
        self.calls.append(argv)
        assert argv[0] == "api"
        args = argv[1:]
        method = "GET"
        if args[0] == "-X":
            method, args = args[1], args[2:]
        if args and args[0] == "--paginate":
            args = args[1:]
        path = args[0].split("?")[0]
        fields = dict(a.split("=", 1) for a in args[1:] if "=" in a and not a.startswith("."))
        base = "repos/{owner}/{repo}/issues"
        if method == "GET" and path == f"{base}/{self.issue}/comments":
            return "".join(json.dumps(c) + "\n" for c in self.comments)
        if method == "POST" and path == f"{base}/{self.issue}/comments":
            return json.dumps(self.add_comment(fields["body"]))
        if method == "DELETE" and path.startswith(f"{base}/comments/"):
            cid = int(path.rsplit("/", 1)[1])
            self.comments = [c for c in self.comments if c["id"] != cid]
            return ""
        if method == "GET" and path == f"{base}/{self.issue}":
            return self.title + "\n"
        if method == "POST" and path == f"{base}/{self.issue}/labels":
            self.labels.add(fields["labels[]"])
            return "[]"
        if method == "DELETE" and path == f"{base}/{self.issue}/labels/{claim.LABEL}":
            if claim.LABEL not in self.labels:
                raise claim.GhError("HTTP 404: Label does not exist")
            self.labels.discard(claim.LABEL)
            return ""
        raise AssertionError(f"unexpected gh call: {argv}")

    def bodies(self) -> list[str]:
        return [c["body"] for c in self.comments]


def run(gh, *argv, now=T0, runner=None):
    out, err = io.StringIO(), io.StringIO()
    code = claim.main(list(argv), runner=runner or gh, now=now, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def test_claim_posts_comment_label_and_branch() -> None:
    gh = FakeGitHub()
    code, out, err = run(gh, "claim", "938", "--agent", "agent-a")
    assert code == 0, err
    assert gh.bodies() == [f"/claim agent=agent-a until={iso(T0 + timedelta(hours=8))}"]
    assert gh.labels == {"claimed"}
    assert "branch: agent/agent-a/938-claim-protocol-shared-account" in out


def test_second_agent_after_first_gets_exit_1_without_posting() -> None:
    gh = FakeGitHub()
    assert run(gh, "claim", "938", "--agent", "agent-a")[0] == 0
    code, _, err = run(gh, "claim", "938", "--agent", "agent-b", now=T0 + timedelta(minutes=5))
    assert code == 1
    assert f"agent=agent-a until={iso(T0 + timedelta(hours=8))}" in err
    assert len(gh.comments) == 1


def test_two_agents_racing_second_gets_exit_1_with_first_claim() -> None:
    """Both read an empty thread, both post; the later comment loses."""
    gh = FakeGitHub()
    first: dict = {}
    b_reads = 0

    def runner_b(argv):
        nonlocal b_reads
        result = gh(argv)
        if argv[1] == "--paginate":
            b_reads += 1
            if b_reads == 1:
                # agent-a claims between agent-b's read and agent-b's post
                gh.clock = T0 + timedelta(seconds=1)
                first["result"] = run(gh, "claim", "938", "--agent", "agent-a", "--until",
                                      "2026-12-13T20:00:00Z", now=gh.clock)
                gh.clock = T0 + timedelta(seconds=2)
        return result

    code, out, err = run(gh, "claim", "938", "--agent", "agent-b", runner=runner_b)
    assert first["result"][0] == 0
    assert code == 1
    assert "claimed by agent=agent-a until=2026-12-13T20:00:00Z" in err
    assert "claimed issue" not in out
    # the loser removed its own comment; the winner's stands
    assert gh.bodies() == ["/claim agent=agent-a until=2026-12-13T20:00:00Z"]
    code, out, _ = run(gh, "status", "938", "--json", now=T0 + timedelta(minutes=1))
    assert json.loads(out) == {
        "issue": 938, "claimed": True, "agent": "agent-a", "until": "2026-12-13T20:00:00Z",
    }


def test_race_resolves_by_comment_order_even_if_loser_comment_stays() -> None:
    gh = FakeGitHub()
    gh.add_comment("/claim agent=agent-a until=2026-12-13T20:00:00Z", at=T0)
    gh.add_comment("/claim agent=agent-b until=2026-12-13T21:00:00Z", at=T0)  # same second
    code, out, _ = run(gh, "status", "938", now=T0 + timedelta(minutes=1))
    assert "agent=agent-a until=2026-12-13T20:00:00Z" in out


def test_claim_expires_at_until() -> None:
    gh = FakeGitHub()
    assert run(gh, "claim", "938", "--agent", "agent-a", "--hours", "1")[0] == 0
    _, out, _ = run(gh, "status", "938", now=T0 + timedelta(minutes=59))
    assert "agent=agent-a" in out
    _, out, _ = run(gh, "status", "938", now=T0 + timedelta(hours=1))
    assert "unclaimed" in out
    gh.clock = T0 + timedelta(hours=2)
    code, _, err = run(gh, "claim", "938", "--agent", "agent-b", now=gh.clock)
    assert code == 0, err
    _, out, _ = run(gh, "status", "938", now=gh.clock)
    assert "agent=agent-b" in out


def test_renew_by_same_agent_moves_until() -> None:
    gh = FakeGitHub()
    assert run(gh, "claim", "938", "--agent", "agent-a", "--hours", "1")[0] == 0
    gh.clock = T0 + timedelta(minutes=50)
    code, _, err = run(gh, "renew", "938", "--agent", "agent-a", "--hours", "8", now=gh.clock)
    assert code == 0, err
    _, out, _ = run(gh, "status", "938", now=T0 + timedelta(hours=2))
    assert f"until={iso(gh.clock + timedelta(hours=8))}" in out


def test_renew_rules() -> None:
    gh = FakeGitHub()
    assert run(gh, "renew", "938", "--agent", "agent-a")[0] == 3
    assert run(gh, "claim", "938", "--agent", "agent-a")[0] == 0
    code, _, err = run(gh, "renew", "938", "--agent", "agent-b")
    assert code == 1 and "agent=agent-a" in err


def test_release_ends_claim_and_removes_label() -> None:
    gh = FakeGitHub()
    assert run(gh, "claim", "938", "--agent", "agent-a")[0] == 0
    code, _, _ = run(gh, "release", "938", "--agent", "agent-b")
    assert code == 1 and gh.labels == {"claimed"}
    gh.clock = T0 + timedelta(hours=1)
    code, _, err = run(gh, "release", "938", "--agent", "agent-a", now=gh.clock)
    assert code == 0, err
    assert gh.bodies()[-1] == "/release agent=agent-a"
    assert gh.labels == set()
    _, out, _ = run(gh, "status", "938", now=gh.clock)
    assert "unclaimed" in out
    # releasing again is a no-op
    assert run(gh, "release", "938", "--agent", "agent-a", now=gh.clock)[0] == 0


def test_release_if_expired_never_ends_a_live_claim() -> None:
    gh = FakeGitHub()
    assert run(gh, "claim", "938", "--agent", "agent-a")[0] == 0
    gh.clock = T0 + timedelta(hours=1)  # the claim is still live
    code, _, err = run(gh, "release", "938", "--agent", "agent-a", "--if-expired", now=gh.clock)
    assert code == 1, err
    assert gh.bodies() == ["/claim agent=agent-a until=2026-12-13T20:00:00Z"]
    assert gh.labels == {"claimed"}


def test_release_if_expired_clears_a_stale_label() -> None:
    gh = FakeGitHub()
    gh.add_comment("/claim agent=agent-a until=2026-12-13T20:00:00Z", at=T0)
    gh.labels.add(claim.LABEL)
    code, _, _ = run(
        gh, "release", "938", "--agent", "agent-a", "--if-expired", now=T0 + timedelta(hours=9)
    )
    assert code == 0
    assert gh.labels == set()
    assert gh.bodies() == ["/claim agent=agent-a until=2026-12-13T20:00:00Z"]


def test_release_from_other_agent_in_thread_is_ignored() -> None:
    gh = FakeGitHub()
    gh.add_comment("/claim agent=agent-a until=2026-12-13T20:00:00Z", at=T0)
    gh.add_comment("/release agent=agent-b", at=T0 + timedelta(minutes=1))
    _, out, _ = run(gh, "status", "938", now=T0 + timedelta(minutes=2))
    assert "agent=agent-a" in out


def test_untrusted_and_malformed_comments_are_ignored() -> None:
    gh = FakeGitHub()
    gh.add_comment("/claim agent=drive-by until=2026-12-13T20:00:00Z", association="NONE")
    gh.add_comment("please /claim agent=x until=2026-12-13T20:00:00Z")
    gh.add_comment("/claim agent=bad/id until=2026-12-13T20:00:00Z")
    gh.add_comment("/claim agent=x until=tomorrow")
    _, out, _ = run(gh, "status", "938", now=T0 + timedelta(minutes=1))
    assert "unclaimed" in out


def test_claim_from_untrusted_account_exits_2_not_1() -> None:
    gh = FakeGitHub()
    real_add = gh.add_comment
    gh.add_comment = lambda body, at=None, association="OWNER": real_add(body, at, "NONE")
    code, _, err = run(gh, "claim", "938", "--agent", "agent-a")
    assert code == 2
    assert "claim not counted" in err
    assert gh.comments == [] and gh.labels == set()


def test_command_on_first_line_with_trailing_notes() -> None:
    gh = FakeGitHub()
    gh.add_comment("/claim agent=agent-a until=2026-12-13T20:00:00+00:00\n\nWorking on it.")
    _, out, _ = run(gh, "status", "938", "--agent", "agent-a", now=T0)
    assert "agent=agent-a until=2026-12-13T20:00:00Z (yours)" in out


@pytest.mark.parametrize(
    "argv",
    [
        ["claim", "938"],
        ["claim", "938", "--agent", "a/b"],
        ["claim", "938", "--agent", "a", "--until", "2026-12-13T20:00:00"],
        ["claim", "938", "--agent", "a", "--until", "2026-12-13T11:00:00Z"],
    ],
)
def test_bad_usage_exits_2_without_writing(argv) -> None:
    gh = FakeGitHub()
    code, _, _ = run(gh, *argv)
    assert code == 2
    assert gh.comments == [] and gh.labels == set()


def test_gh_failure_exits_2() -> None:
    def broken(argv):
        raise claim.GhError("HTTP 502")

    code, _, err = run(None, "status", "938", runner=broken)
    assert code == 2 and "HTTP 502" in err


def test_branch_name() -> None:
    assert claim.branch_name("fleet-7", 938, "N-910 · Claim protocol!") == (
        "agent/fleet-7/938-n-910-claim-protocol"
    )
