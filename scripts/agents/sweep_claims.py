#!/usr/bin/env python3
"""Sweep expired claims (N-911, #939).

Reads every open issue carrying the ``claimed`` label, replays its thread with
``scripts/agents/claim.py`` and reports the claims whose ``until`` has passed
and that no open PR references. With ``--apply`` it removes the label and posts
the expiry comment; the default only prints (dry run).

Usage:
    sweep_claims.py [--apply | --dry-run] [--repo OWNER/REPO] [--github-annotations]

Exit 0 when the sweep ran, 2 on a usage error or a ``gh api`` failure.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claim  # noqa: E402
from preflight import cites_issue  # noqa: E402

DEFAULT_REPO = "MadManJohnSmith/catpart-parser"


def _rows(runner: claim.Runner, path: str, jq: str) -> list[dict]:
    out = runner(["api", "--paginate", path, "--jq", f"{jq} | @json"])
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def expired_claim(comments: Sequence[claim.Comment], now: datetime) -> claim.Claim | None:
    """The claim that ran out, or None when it is live, released or absent.

    ``replay`` at the current time (and so ``claim.py status``) already drops an
    expired claim; replaying at the beginning of time keeps the last holder.
    """
    last = claim.replay(comments, datetime.min.replace(tzinfo=UTC)).active
    return last if last is not None and last.until <= now else None


def references(issue: int, pr: dict) -> bool:
    head = pr["head"].split("/")
    return cites_issue(pr["body"], issue) or (
        head[0] == "agent" and head[-1].startswith(f"{issue}-")
    )


def main(
    argv: Sequence[str] | None = None,
    runner: claim.Runner = claim.run_gh,
    now: datetime | None = None,
) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="release the expired claims")
    mode.add_argument("--dry-run", action="store_true", help="only print them (default)")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--github-annotations", action="store_true")
    args = ap.parse_args(argv)
    now = now or datetime.now(UTC)

    try:
        numbers = _rows(
            runner,
            f"repos/{args.repo}/issues?labels={claim.LABEL}&state=open&per_page=100",
            ".[] | select(.pull_request == null) | {number}",
        )
        prs = _rows(
            runner,
            f"repos/{args.repo}/pulls?state=open&per_page=100",
            ".[] | {body, head: .head.ref}",
        )
        expired = []
        for number in (row["number"] for row in numbers):
            issue = claim.Issue(number, args.repo, runner)
            last = expired_claim(issue.comments(), now)
            if last is not None and not any(references(number, pr) for pr in prs):
                expired.append((issue, last))

        print(f"scanned {len(numbers)} claimed issue(s); {len(expired)} expired with no open PR")
        for issue, last in expired:
            until = claim.format_time(last.until)
            text = f"issue #{issue.number}: claim by {last.agent} expired at {until}, no linked PR"
            print(f"::warning title=sweep::{text}" if args.github_annotations else text)
            if not args.apply:
                continue
            # cmd_release re-reads the thread, so a claim renewed since the scan is kept.
            code = claim.cmd_release(
                issue, last.agent, now, sys.stdout, sys.stderr, if_expired=True
            )
            if code == claim.EXIT_OK:
                issue.post(f"claim by `{last.agent}` expired at `{until}`, no linked PR")
    except claim.GhError as exc:
        print(f"gh api failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
