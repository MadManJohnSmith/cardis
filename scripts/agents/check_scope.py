#!/usr/bin/env python3
"""Scope guard for PRs that close an issue carrying an ``agent-spec`` (N-920, #941).

Compares the files changed between ``--base`` and ``--head`` with the
``allowed_paths`` / ``forbidden_paths`` globs of the issues the PR closes, read
by ``scripts/agents/issue_spec.py``. A changed path is in scope when one of
those issues allows it: it matches at least one ``allowed_paths`` glob and no
``forbidden_paths`` glob. A rename is its delete and its add. An issue without
an ``agent-spec`` allows nothing by itself; when none has one there is no scope
to check, and the guard passes with a note.

Usage:
    check_scope.py (--event "$GITHUB_EVENT_PATH" | --issue <n>) [--base <sha>]
                   [--head <sha>] [--github-annotations] [--repo PATH]

``--issue`` replaces the issues that the body of the event's PR closes.
Exit 0 when every changed path is in scope (or the PR carries the
``scope-override`` label), 1 when one or more paths are out of scope or the PR
closes no issue, 2 on a usage error or when a spec is invalid or cannot be
fetched.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import issue_spec  # noqa: E402
from check_claim_pr import closed_issues  # noqa: E402
from check_protected_paths import changes, glob_regex  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OVERRIDE_LABEL = "scope-override"


def has_label(event_path: str | None, name: str) -> bool:
    if not event_path:
        return False
    event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    labels = (event.get("pull_request") or {}).get("labels") or []
    return any(label.get("name") == name for label in labels)


def out_of_scope(paths: Iterable[str], spec: dict) -> list[str]:
    allowed = [glob_regex(glob) for glob in spec["allowed_paths"]]
    forbidden = [glob_regex(glob) for glob in spec["forbidden_paths"]]
    return [
        path
        for path in paths
        if any(regex.match(path) for regex in forbidden)
        or not any(regex.match(path) for regex in allowed)
    ]


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--issue", type=int, help="issue the PR closes (default: read its body)")
    ap.add_argument("--base", default="HEAD^1", help="base ref (default HEAD^1)")
    ap.add_argument("--head", default="HEAD", help="head ref (default HEAD)")
    ap.add_argument("--event", help="GitHub event file; the scope-override label makes the job pass")
    ap.add_argument("--github-annotations", action="store_true", help="print ::error lines")
    ap.add_argument("--repo", type=Path, default=ROOT, help="git repo to check")
    args = ap.parse_args(list(argv) if argv is not None else None)
    if args.issue is None and args.event is None:
        ap.error("give --event or --issue")

    try:
        issues = [args.issue]
        if args.issue is None:
            pull = json.loads(Path(args.event).read_text(encoding="utf-8"))["pull_request"]
            issues = closed_issues(pull["body"] or "")
        specs = {}
        for issue in issues:
            try:
                specs[issue] = issue_spec.parse_spec(issue_spec.fetch_body(issue))
            except issue_spec.NoSpecError:
                print(f"issue #{issue} has no agent-spec")
            except issue_spec.SpecError as exc:
                print(f"error: issue #{issue}: {exc}", file=sys.stderr)
                return 2
        paths = [change.path for change in changes(args.base, args.head, args.repo)]
        overridden = has_label(args.event, OVERRIDE_LABEL)
    except subprocess.CalledProcessError as exc:
        print(f"error: {exc.stderr.decode().strip()}", file=sys.stderr)
        return 2
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if not issues:
        print("the PR body closes no issue (`Closes #<n>`)")
        return 1
    if not specs:
        print("no scope to check")
        return 0
    findings = paths
    for spec in specs.values():
        findings = out_of_scope(findings, spec)
    names = ", ".join(f"#{issue}" for issue in specs)
    print(f"scope of {names}: {len(paths)} changed path(s), {len(findings)} out of scope")
    for path in findings:
        text = f"{path}: outside allowed_paths or inside forbidden_paths"
        print(f"::error file={path},title=scope::{text}" if args.github_annotations else text)
    if findings and overridden:
        print(f"the PR has the `{OVERRIDE_LABEL}` label: passing")
    elif findings:
        print(f"the owner can accept them with the `{OVERRIDE_LABEL}` label")
    return 1 if findings and not overridden else 0


if __name__ == "__main__":
    sys.exit(main())
