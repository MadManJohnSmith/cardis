#!/usr/bin/env python3
"""PR claim/issue guard (N-912, #940).

For a pull request from ``agent/<agent-id>/<issue>-<slug>``, every issue that
its body closes must

* have no open blocker, and
* carry a live claim (replayed by ``scripts/agents/claim.py``) held by that agent.

Usage:
    check_claim_pr.py --event "$GITHUB_EVENT_PATH" [--repo OWNER/REPO]
    check_claim_pr.py --agent <id> --issue <n> [--issue <m>] [--repo OWNER/REPO]

Exit 0 when OK, 1 when the guard fails, 2 on a usage error or a ``gh api``
failure. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claim  # noqa: E402

DEFAULT_REPO = "MadManJohnSmith/catpart-parser"
BRANCH_RE = re.compile(rf"agent/({claim.AGENT_ID_RE.pattern})/\d+-")
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
CLOSES_RE = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+#(\d+)\b", re.I)


def closed_issues(body: str) -> list[int]:
    numbers = (int(n) for n in CLOSES_RE.findall(COMMENT_RE.sub("", body)))
    return list(dict.fromkeys(numbers))


def problems(issue: int, agent: str, repo: str, runner: claim.Runner, now: datetime) -> list[str]:
    out = runner([
        "api", "--paginate", f"repos/{repo}/issues/{issue}/dependencies/blocked_by?per_page=100",
        "--jq", '.[] | select(.state == "open") | .number',
    ])
    found = [f"issue #{issue} is blocked by open issue #{number}" for number in out.split()]
    active = claim.replay(claim.Issue(issue, repo, runner).comments(), now).active
    if active is None:
        found.append(f"issue #{issue} has no live claim")
    elif active.agent != agent:
        found.append(f"issue #{issue} is claimed by {active.agent}, not {agent}")
    return found


def main(
    argv: Sequence[str] | None = None,
    runner: claim.Runner = claim.run_gh,
    now: datetime | None = None,
) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--event", type=Path, help="GitHub pull_request event payload")
    source.add_argument("--issue", type=int, action="append", help="issue the PR closes")
    ap.add_argument("--agent", help="agent id (with --issue)")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    args = ap.parse_args(argv)
    if (args.issue is None) != (args.agent is None):
        ap.error("--agent goes with --issue")

    agent, issues = args.agent, args.issue
    if args.event:
        try:
            pull = json.loads(args.event.read_text(encoding="utf-8"))["pull_request"]
            branch, body = pull["head"]["ref"], pull["body"] or ""
        except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
            print(f"cannot read the pull request from {args.event}: {exc!r}", file=sys.stderr)
            return 2
        match = BRANCH_RE.match(branch)
        if match is None:
            print(f"branch {branch!r} does not name an agent (agent/<id>/<issue>-<slug>)")
            return 1
        agent, issues = match.group(1), closed_issues(body)
        if not issues:
            print("the PR body closes no issue (`Closes #<n>`)")
            return 1

    try:
        now = now or datetime.now(UTC)
        found = [text for issue in issues for text in problems(issue, agent, args.repo, runner, now)]
    except claim.GhError as exc:
        print(f"gh api failed: {exc}", file=sys.stderr)
        return 2
    for text in found:
        print(text)
    if not found:
        print(f"{', '.join(f'#{n}' for n in issues)}: unblocked and claimed by {agent}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
