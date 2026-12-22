#!/usr/bin/env python3
"""Reopen an issue that was closed as completed with nothing merged.

On 2026-12-19 agents closed eight issues by hand whose deliverable was only on
a local branch, or not built at all (#863, #918, #933, #939, #940, #941, #951,
#959).  Agents and owner share one GitHub account, so the closer's name says
nothing; what counts is how the issue was closed.  A close stands when:

* a PR merged into this repo's default branch, or a commit of this repo, closed
  it; or such a PR is linked as closing it and merged after the last reopen;
* its reason is "not planned" or "duplicate";
* it has the ``owner-approved`` label (a decision, not a deliverable);
* it is a wayfinder ticket (any ``wayfinder:*`` label), which is resolved by a
  comment (docs/agents/issue-tracker.md, Resolve);
* it is an epic and all its sub-issues are closed as completed.

Usage:
    check_issue_close.py <issue> [--repo OWNER/REPO] [--apply]

Prints the verdict.  With ``--apply`` it reopens an unsupported close and says
why in a comment.  Exit 0 when the close stands, the issue is open, or it was
reopened; 1 for an unsupported close without ``--apply``; 2 on a usage error or
a ``gh`` failure.  Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claim  # noqa: E402

DEFAULT_REPO = "MadManJohnSmith/catpart-parser"
OWNER_LABEL = "owner-approved"
QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    nameWithOwner
    defaultBranchRef { name }
    issue(number: $number) {
      state
      stateReason
      labels(first: 100) { nodes { name } }
      subIssuesSummary { total completed }
      closedByPullRequestsReferences(first: 100, includeClosedPrs: true) {
        nodes { number merged mergedAt baseRefName repository { nameWithOwner } }
      }
      reopened: timelineItems(last: 1, itemTypes: [REOPENED_EVENT]) {
        nodes { ... on ReopenedEvent { createdAt } }
      }
      closed: timelineItems(last: 1, itemTypes: [CLOSED_EVENT]) {
        nodes {
          ... on ClosedEvent {
            closer {
              __typename
              ... on PullRequest { number merged baseRefName repository { nameWithOwner } }
              ... on Commit { oid repository { nameWithOwner } }
            }
          }
        }
      }
    }
  }
}
"""
COMMENT = """\
Reopened automatically: this issue was {why}.

An issue is done when its "Done when" holds on `main`. To close it:

- merge a PR whose body says `Closes #{number}`; or
- close it as "not planned" if it will not be done; or
- if it only needed a decision, the owner adds the `owner-approved` label and closes it.

Rule: `scripts/agents/check_issue_close.py`.
"""


def verdict(repository: dict) -> tuple[bool, str]:
    """(the close stands, why) for the ``repository`` object of ``QUERY``."""
    branch, issue = repository["defaultBranchRef"]["name"], repository["issue"]

    def here(source: dict) -> bool:
        return source["repository"]["nameWithOwner"] == repository["nameWithOwner"]

    def merged_here(pr: dict) -> bool:
        return pr["merged"] and pr["baseRefName"] == branch and here(pr)

    if issue["state"] != "CLOSED":
        return True, "the issue is open"
    if issue["stateReason"] in ("NOT_PLANNED", "DUPLICATE"):
        return True, f"closed as {issue['stateReason'].lower().replace('_', ' ')}"
    for label in (node["name"] for node in issue["labels"]["nodes"]):
        if label == OWNER_LABEL or label.startswith("wayfinder:"):
            return True, f"label {label}"
    closed = issue["closed"]["nodes"]
    closer = (closed[0].get("closer") if closed else None) or {}
    if closer.get("__typename") == "Commit" and here(closer):
        return True, f"closed by commit {closer['oid'][:8]}"
    if closer.get("__typename") == "PullRequest" and merged_here(closer):
        return True, f"PR #{closer['number']} is merged into {branch}"
    # A PR merged before a reopen did not finish the issue. A PR of a repo that
    # the token cannot read comes back as null.
    reopened = max((node["createdAt"] for node in issue["reopened"]["nodes"]), default="")
    for pr in filter(None, issue["closedByPullRequestsReferences"]["nodes"]):
        if merged_here(pr) and pr["mergedAt"] > reopened:
            return True, f"PR #{pr['number']} is merged into {branch}"
    children = issue["subIssuesSummary"]
    if children["total"] and children["completed"] == children["total"]:
        return True, f"all {children['total']} sub-issues are completed"
    since = " since it was last reopened" if reopened else ""
    return False, f"closed as completed with no PR merged into {branch}{since}"


def fetch(number: int, repo: str, runner: claim.Runner) -> dict:
    owner, _, name = repo.partition("/")
    out = runner([
        "api", "graphql", "-f", f"query={QUERY}",
        "-f", f"owner={owner}", "-f", f"name={name}", "-F", f"number={number}",
    ])
    return json.loads(out)["data"]["repository"]


def main(argv: Sequence[str] | None = None, runner: claim.Runner = claim.run_gh) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("issue", type=int)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--apply", action="store_true", help="reopen an unsupported close and comment")
    args = parser.parse_args(argv)
    try:
        stands, why = verdict(fetch(args.issue, args.repo, runner))
        print(f"#{args.issue}: {'OK' if stands else 'UNSUPPORTED CLOSE'}: {why}")
        if stands or not args.apply:
            return 0 if stands else 1
        path = f"repos/{args.repo}/issues/{args.issue}"
        runner(["api", "-X", "PATCH", path, "-f", "state=open"])
        runner(["api", f"{path}/comments", "-f", f"body={COMMENT.format(number=args.issue, why=why)}"])
    except claim.GhError as exc:
        print(f"gh api failed: {exc}", file=sys.stderr)
        return 2
    print(f"#{args.issue}: reopened")
    return 0


if __name__ == "__main__":
    sys.exit(main())
