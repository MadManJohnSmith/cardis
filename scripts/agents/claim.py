#!/usr/bin/env python3
"""Claim an issue when every agent pushes from the same GitHub account (N-910, #938).

``gh issue edit <n> --add-assignee @me`` cannot tell agents apart when they all
share one account, so a claim lives in the issue thread instead:

* ``/claim agent=<agent-id> until=<UTC ISO-8601>`` as the first line of a
  comment starts a claim, and the label ``claimed`` marks the issue for the
  frontier query.
* A new ``/claim`` from the same id renews it (moves ``until``).
* ``/release agent=<agent-id>`` ends it, and the label comes off.
* A claim expires by itself at ``until`` (default: 8 hours after the claim).

The thread is replayed in comment order (``created_at``, then comment id), so
the outcome is the same for every reader. While a claim is live, a ``/claim``
or ``/release`` from another id is ignored. Two agents racing therefore both
post, re-read the thread, and only the earlier comment wins; the later agent
deletes its own comment (best effort) and exits 1, naming the holder and the
expiry. Only comments by the repo's owner, members or collaborators count.

The branch for a claimed issue carries the id: ``agent/<agent-id>/<issue>-<slug>``.

Usage::

    scripts/agents/claim.py claim   <issue> --agent <id> [--hours 8 | --until <ISO>]
    scripts/agents/claim.py renew   <issue> --agent <id> [--hours 8 | --until <ISO>]
    scripts/agents/claim.py release <issue> --agent <id> [--if-expired]
    scripts/agents/claim.py status  <issue> [--agent <id>] [--json]

``release --if-expired`` refuses (exit 1) when the claim is still live, so a
sweeper can never end a claim that was renewed after it looked expired.

Exit codes: 0 done; 1 another agent holds a live claim; 2 bad usage, a
``gh api`` failure, or a ``gh`` account whose comments do not count; 3 ``renew``
without a live claim of your own.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

LABEL = "claimed"
DEFAULT_HOURS = 8.0
TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})

EXIT_OK = 0
EXIT_HELD = 1
EXIT_USAGE = 2
EXIT_NOT_HOLDER = 3

# Git-ref-safe and slash-free: the id is one path segment of the branch name.
AGENT_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
CLAIM_RE = re.compile(r"/claim\s+agent=(\S+)\s+until=(\S+)")
RELEASE_RE = re.compile(r"/release\s+agent=(\S+)")

Runner = Callable[[Sequence[str]], str]


class GhError(RuntimeError):
    """A ``gh api`` call failed."""


@dataclass(frozen=True)
class Comment:
    id: int
    created_at: datetime
    body: str
    author_association: str = "OWNER"


@dataclass(frozen=True)
class Command:
    kind: str  # "claim" or "release"
    agent: str
    until: datetime | None = None


@dataclass(frozen=True)
class Claim:
    agent: str
    until: datetime
    comment_id: int  # the /claim comment that last set ``until``


@dataclass(frozen=True)
class Replay:
    active: Claim | None  # live at ``now``
    accepted: frozenset[int]  # ids of the commands that took effect
    holder_at: dict[int, Claim]  # claim live just before each ignored /claim


def parse_time(text: str) -> datetime:
    """Parse an ISO-8601 time with a zone (``Z`` or an offset) into UTC."""
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        raise ValueError(f"time {text!r} has no zone; use UTC, e.g. 2026-12-13T18:00:00Z")
    return value.astimezone(UTC)


def format_time(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def valid_agent_id(agent: str) -> bool:
    return AGENT_ID_RE.fullmatch(agent) is not None


def parse_command(body: str) -> Command | None:
    """Read a ``/claim`` or ``/release`` command from a comment's first line."""
    lines = body.strip().splitlines()
    if not lines:
        return None
    first = lines[0].strip()
    match = CLAIM_RE.fullmatch(first)
    if match:
        agent, until = match.groups()
        if not valid_agent_id(agent):
            return None
        try:
            return Command("claim", agent, parse_time(until))
        except ValueError:
            return None
    match = RELEASE_RE.fullmatch(first)
    if match and valid_agent_id(match.group(1)):
        return Command("release", match.group(1))
    return None


def replay(comments: Sequence[Comment], now: datetime) -> Replay:
    """Replay the thread in order and return who holds the issue at ``now``."""
    active: Claim | None = None
    accepted: set[int] = set()
    holder_at: dict[int, Claim] = {}
    for comment in sorted(comments, key=lambda c: (c.created_at, c.id)):
        if comment.author_association not in TRUSTED_ASSOCIATIONS:
            continue
        command = parse_command(comment.body)
        if command is None:
            continue
        if active is not None and comment.created_at >= active.until:
            active = None  # expired before this comment
        if command.kind == "claim":
            assert command.until is not None
            if active is None or active.agent == command.agent:
                active = Claim(command.agent, command.until, comment.id)
                accepted.add(comment.id)
            else:
                holder_at[comment.id] = active
        elif active is not None and active.agent == command.agent:
            active = None
            accepted.add(comment.id)
    if active is not None and now >= active.until:
        active = None
    return Replay(active, frozenset(accepted), holder_at)


def slugify(title: str, limit: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug[:limit].rstrip("-") or "issue"


def branch_name(agent: str, issue: int, title: str) -> str:
    """The branch for a claimed issue: ``agent/<agent-id>/<issue>-<slug>``."""
    return f"agent/{agent}/{issue}-{slugify(title)}"


def run_gh(args: Sequence[str]) -> str:
    proc = subprocess.run(["gh", *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise GhError(proc.stderr.strip() or f"gh {' '.join(args)} exited {proc.returncode}")
    return proc.stdout


class Issue:
    """One issue's thread and labels, through ``gh api``."""

    def __init__(self, number: int, repo: str = "{owner}/{repo}", runner: Runner = run_gh):
        self.number = number
        self.base = f"repos/{repo}/issues"
        self.runner = runner

    def _api(self, *args: str) -> str:
        return self.runner(["api", *args])

    def comments(self) -> list[Comment]:
        out = self._api(
            "--paginate",
            f"{self.base}/{self.number}/comments?per_page=100",
            "--jq",
            ".[] | {id, created_at, author_association, body} | @json",
        )
        return [_comment(json.loads(line)) for line in out.splitlines() if line.strip()]

    def post(self, body: str) -> Comment:
        out = self._api("-X", "POST", f"{self.base}/{self.number}/comments", "-f", f"body={body}")
        return _comment(json.loads(out))

    def delete_comment(self, comment_id: int) -> None:
        self._api("-X", "DELETE", f"{self.base}/comments/{comment_id}")

    def title(self) -> str:
        return self._api(f"{self.base}/{self.number}", "--jq", ".title").strip()

    def add_label(self) -> None:
        self._api("-X", "POST", f"{self.base}/{self.number}/labels", "-f", f"labels[]={LABEL}")

    def remove_label(self) -> None:
        try:
            self._api("-X", "DELETE", f"{self.base}/{self.number}/labels/{LABEL}")
        except GhError as exc:
            if "HTTP 404" not in str(exc):  # 404: not there, nothing to remove
                raise


def _comment(raw: dict) -> Comment:
    return Comment(
        id=int(raw["id"]),
        created_at=parse_time(raw["created_at"]),
        body=raw.get("body") or "",
        author_association=raw.get("author_association") or "NONE",
    )


def _held(issue: int, claim: Claim, err) -> int:
    print(
        f"issue #{issue} is claimed by agent={claim.agent} until={format_time(claim.until)}",
        file=err,
    )
    return EXIT_HELD


def _post_claim(issue: Issue, agent: str, until: datetime, now: datetime, out, err) -> int:
    posted = issue.post(f"/claim agent={agent} until={format_time(until)}")
    thread = issue.comments()
    if all(c.id != posted.id for c in thread):
        thread.append(posted)  # the listing may lag the post
    after = replay(thread, now)
    if posted.id not in after.accepted:
        holder = after.holder_at.get(posted.id) or after.active
        try:
            issue.delete_comment(posted.id)
        except GhError:
            pass  # an ignored /claim changes nothing; deleting only tidies the thread
        if holder is None:  # our own comment was skipped by the author filter
            print(
                f"issue #{issue.number}: claim not counted; only comments by the repo's "
                "owner, members or collaborators count",
                file=err,
            )
            return EXIT_USAGE
        return _held(issue.number, holder, err)
    issue.add_label()
    print(f"claimed issue #{issue.number} agent={agent} until={format_time(until)}", file=out)
    return EXIT_OK


def cmd_claim(issue: Issue, agent: str, until: datetime, now: datetime, out, err) -> int:
    state = replay(issue.comments(), now)
    if state.active is not None and state.active.agent != agent:
        return _held(issue.number, state.active, err)
    code = _post_claim(issue, agent, until, now, out, err)
    if code == EXIT_OK:
        print(f"branch: {branch_name(agent, issue.number, issue.title())}", file=out)
    return code


def cmd_renew(issue: Issue, agent: str, until: datetime, now: datetime, out, err) -> int:
    state = replay(issue.comments(), now)
    if state.active is None:
        print(f"issue #{issue.number} has no live claim to renew; use claim", file=err)
        return EXIT_NOT_HOLDER
    if state.active.agent != agent:
        return _held(issue.number, state.active, err)
    return _post_claim(issue, agent, until, now, out, err)


def cmd_release(issue: Issue, agent: str, now: datetime, out, err, if_expired: bool = False) -> int:
    state = replay(issue.comments(), now)
    if state.active is None:
        issue.remove_label()  # an expired claim may have left it behind
        print(f"issue #{issue.number} has no live claim; nothing to release", file=out)
        return EXIT_OK
    if if_expired:
        print(
            f"issue #{issue.number} is still claimed by agent={state.active.agent} "
            f"until={format_time(state.active.until)}; not releasing",
            file=err,
        )
        return EXIT_HELD
    if state.active.agent != agent:
        return _held(issue.number, state.active, err)
    issue.post(f"/release agent={agent}")
    issue.remove_label()
    print(f"released issue #{issue.number} agent={agent}", file=out)
    return EXIT_OK


def cmd_status(issue: Issue, agent: str | None, now: datetime, as_json: bool, out) -> int:
    state = replay(issue.comments(), now)
    active = state.active
    if as_json:
        record = {
            "issue": issue.number,
            "claimed": active is not None,
            "agent": active.agent if active else None,
            "until": format_time(active.until) if active else None,
        }
        if agent is not None:
            record["mine"] = active is not None and active.agent == agent
        print(json.dumps(record), file=out)
    elif active is None:
        print(f"issue #{issue.number} is unclaimed", file=out)
    else:
        mine = " (yours)" if agent is not None and active.agent == agent else ""
        print(
            f"issue #{issue.number} is claimed by agent={active.agent} "
            f"until={format_time(active.until)}{mine}",
            file=out,
        )
    return EXIT_OK


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="claim.py",
        description="Claim, renew, release or check an issue claim (one shared GitHub account).",
    )
    parser.add_argument("action", choices=["claim", "renew", "release", "status"])
    parser.add_argument("issue", type=int)
    parser.add_argument("--agent", help="agent id: letters, digits, '.', '_' or '-'")
    parser.add_argument("--repo", default="{owner}/{repo}", help="OWNER/REPO (default: this clone)")
    when = parser.add_mutually_exclusive_group()
    when.add_argument("--hours", type=float, default=DEFAULT_HOURS, help="claim length (default 8)")
    when.add_argument("--until", help="claim end, UTC ISO-8601 (e.g. 2026-12-13T18:00:00Z)")
    parser.add_argument("--json", action="store_true", help="status as one JSON object")
    parser.add_argument(
        "--if-expired",
        action="store_true",
        help="release only when the claim has already expired",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    runner: Runner = run_gh,
    now: datetime | None = None,
    out=None,
    err=None,
) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    args = _parser().parse_args(argv)
    now = now or datetime.now(UTC)
    if args.agent is not None and not valid_agent_id(args.agent):
        print(f"bad agent id {args.agent!r}: letters, digits, '.', '_' or '-'", file=err)
        return EXIT_USAGE
    if args.action != "status" and args.agent is None:
        print(f"{args.action} needs --agent", file=err)
        return EXIT_USAGE
    if args.until is not None:
        try:
            until = parse_time(args.until)
        except ValueError as exc:
            print(str(exc), file=err)
            return EXIT_USAGE
    else:
        until = now + timedelta(hours=args.hours)
    if args.action in ("claim", "renew") and until <= now:
        print(f"until={format_time(until)} is not in the future", file=err)
        return EXIT_USAGE

    issue = Issue(args.issue, args.repo, runner)
    try:
        if args.action == "claim":
            return cmd_claim(issue, args.agent, until, now, out, err)
        if args.action == "renew":
            return cmd_renew(issue, args.agent, until, now, out, err)
        if args.action == "release":
            return cmd_release(issue, args.agent, now, out, err, args.if_expired)
        return cmd_status(issue, args.agent, now, args.json, out)
    except GhError as exc:
        print(f"gh api failed: {exc}", file=err)
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
