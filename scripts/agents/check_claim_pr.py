#!/usr/bin/env python3
"""PR claim/issue guard (N-912, #940).

For a pull request that closes an issue, verify that

* the issue has no open blockers;
* the issue carries a live claim (a claim whose ``until`` is in the future);
* the agent named by the branch (``agent/<agent-id>/<issue>-<slug>``) is the
  claim holder.

The issue comes from ``Closes #<n>`` (or ``Fixes``/``Resolves``) in the PR
body, or from ``--issue``; the agent comes from the branch name, or from
``--agent``. ``--event`` reads a GitHub ``pull_request`` event payload;
``--branch``/``--body`` give the same values directly.

Usage:
    check_claim_pr.py --event "$GITHUB_EVENT_PATH" [--repo OWNER/REPO]
    check_claim_pr.py --pr <n> --issue <n> [--agent <id>] [--repo OWNER/REPO]

Exit 0 when OK, 1 when the guard fails, 2 on a usage error or a ``gh``
failure. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPO = "MadManJohnSmith/catpart-parser"
LIST_JQ = ".[] | @json"
BRANCH_RE = re.compile(r"^agent/([A-Za-z0-9][A-Za-z0-9._-]{0,63})/(\d+)-")
ISSUE_RE = re.compile(r"(?im)^\s*(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)\b")


def gh(*args: str) -> str:
    return subprocess.check_output(["gh", *args], text=True)


def claim_status(issue: int, repo: str) -> dict:
    try:
        out = subprocess.check_output(
            [sys.executable, str(ROOT / "scripts" / "agents" / "claim.py"),
             "status", str(issue), "--json", "--repo", repo],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError:
        return {}
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return {}


def open_blockers(issue: int, repo: str) -> int:
    """Open issues in the issue's blocked_by dependency list.

    The REST issue object has no dependency summary; the dependencies
    endpoint does.
    """
    out = gh(
        "api", "--paginate",
        f"repos/{repo}/issues/{issue}/dependencies/blocked_by?per_page=100",
        "--jq", LIST_JQ,
    )
    return sum(
        1 for line in out.splitlines() if line.strip() and json.loads(line).get("state") == "open"
    )


def parse_until(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def event_pull_request(path: str) -> dict:
    event = json.loads(Path(path).read_text(encoding="utf-8"))
    return event.get("pull_request") or {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--pr", type=int, help="PR number (only used in messages)")
    ap.add_argument("--issue", type=int, help="issue the PR closes")
    ap.add_argument("--agent", help="agent id expected to hold the claim")
    ap.add_argument("--branch", help="PR branch, agent/<id>/<issue>-<slug>")
    ap.add_argument("--body", help="PR body, with 'Closes #<n>'")
    ap.add_argument("--event", help="GitHub pull_request event payload")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    args = ap.parse_args(argv)

    branch, body = args.branch, args.body
    if args.event:
        try:
            payload = event_pull_request(args.event)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"cannot read event payload: {exc}", file=sys.stderr)
            return 2
        if args.pr is None:
            args.pr = payload.get("number")
        if branch is None:
            branch = (payload.get("head") or {}).get("ref")
        if body is None:
            body = payload.get("body")

    issue = args.issue
    if issue is None and body:
        match = ISSUE_RE.search(body)
        issue = int(match.group(1)) if match else None
    if issue is None:
        print("no issue: pass --issue or a PR body with 'Closes #<n>'")
        return 1

    agent = args.agent
    if agent is None and branch:
        match = BRANCH_RE.match(branch)
        agent = match.group(1) if match else None
    if branch and agent is None:
        print(f"branch {branch!r} does not name an agent (agent/<id>/<issue>-<slug>)")
        return 1

    try:
        blockers = open_blockers(issue, args.repo)
    except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        print(f"gh api failed: {exc}", file=sys.stderr)
        return 2
    if blockers > 0:
        print(f"issue #{issue} has {blockers} open blocker(s)")
        return 1

    status = claim_status(issue, args.repo)
    if not status.get("claimed"):
        print(f"issue #{issue} has no live claim")
        return 1
    until = parse_until(status.get("until"))
    if until is None or until <= datetime.now(UTC):
        print(f"issue #{issue} claim by {status.get('agent')} expired at {status.get('until')}")
        return 1
    if agent is not None and status.get("agent") != agent:
        print(f"issue #{issue} is claimed by {status.get('agent')}, not {agent}")
        return 1
    where = f"PR #{args.pr}: " if args.pr else ""
    print(
        f"{where}issue #{issue} unblocked and claimed by {status.get('agent')} "
        f"until {status.get('until')}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
