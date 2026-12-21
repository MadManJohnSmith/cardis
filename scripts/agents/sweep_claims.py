#!/usr/bin/env python3
"""Sweep expired claims (N-911, #939).

Lists open issues carrying the ``claimed`` label, replays each claim via
``scripts/agents/claim.py status``, and reports claims whose ``until`` has
passed and that have no open PR referencing the issue. With ``--apply`` it
posts the expiry comment and removes the label; otherwise (default) it only
prints (dry run).

Usage:
    sweep_claims.py [--apply] [--repo OWNER/REPO] [--github-annotations]

Exit 0 always (reporting only); 2 on usage error. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPO = "MadManJohnSmith/catpart-parser"


def gh(*args: str) -> str:
    return subprocess.check_output(["gh", *args], text=True)


def claim_status(issue: int) -> dict:
    out = subprocess.check_output(
        [sys.executable, str(ROOT / "scripts" / "agents" / "claim.py"), "status", str(issue), "--json"],
        text=True, stderr=subprocess.DEVNULL,
    )
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return {}


def open_prs_for_issue(issue: int, repo: str) -> list[dict]:
    out = gh("pr", "list", "--repo", repo, "--state", "open", "--json", "number,body")
    prs = json.loads(out)
    return [p for p in prs if f"#{issue}" in (p.get("body") or "")]


def parse_until(s: str | None) -> datetime | None:
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="actually release expired claims")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--github-annotations", action="store_true")
    args = ap.parse_args(argv)

    issues = json.loads(gh("issue", "list", "--repo", args.repo, "--label", "claimed",
                           "--state", "open", "--json", "number"))
    now = datetime.now(timezone.utc)
    expired = []
    for it in issues:
        n = it["number"]
        st = claim_status(n)
        if not st.get("claimed"):
            continue
        until = parse_until(st.get("until"))
        if until is None or until > now:
            continue
        prs = open_prs_for_issue(n, args.repo)
        if prs:
            continue
        expired.append((n, st.get("agent"), st.get("until")))

    print(f"scanned {len(issues)} claimed issue(s); {len(expired)} expired with no open PR")
    for n, agent, until in expired:
        msg = f"issue #{n}: claim by {agent} expired at {until}, no linked PR"
        print(f"::warning title=sweep::{msg}" if args.github_annotations else msg)
        if args.apply:
            # The scan above may be minutes old: re-read before acting, and
            # let claim.py's --if-expired guard decide at replay time too.
            current = claim_status(n)
            current_until = parse_until(current.get("until"))
            if current.get("claimed") and (current_until is None or current_until > datetime.now(timezone.utc)):
                print(f"issue #{n}: claim renewed since the scan; not releasing")
                continue
            subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "agents" / "claim.py"), "release", str(n),
                 "--agent", agent or "sweeper", "--if-expired"],
                check=False,
            )
            gh("issue", "comment", str(n), "--repo", args.repo,
               "--body", f"claim by `{agent}` expired at `{until}`, no linked PR")
    return 0


if __name__ == "__main__":
    sys.exit(main())
