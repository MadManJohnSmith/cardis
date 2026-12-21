#!/usr/bin/env python3
"""Scope guard for PRs that close an issue carrying an ``agent-spec`` (N-920, #941).

Compares the files changed between ``--base`` and ``--head`` with the
issue's ``allowed_paths`` / ``forbidden_paths`` globs (fetched via
``scripts/agents/issue_spec.py``). A changed path is in scope when it
matches at least one ``allowed_paths`` glob and no ``forbidden_paths``
glob. Forbidden wins over allowed.

Usage:
    check_scope.py --base <sha> --head <sha> --issue <n>
                   [--event "$GITHUB_EVENT_PATH"] [--github-annotations]
                   [--repo PATH]

Exit 0 when every changed path is in scope (or the PR carries the
``scope-override`` label), 1 when one or more paths are out of scope,
2 on a usage error or when the issue's spec cannot be fetched.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OVERRIDE_LABEL = "scope-override"


def git(*args: str, root: Path) -> bytes:
    return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.PIPE)


def fetch_spec(issue: int, root: Path) -> dict:
    script = root / "scripts" / "agents" / "issue_spec.py"
    out = subprocess.check_output(
        [sys.executable, str(script), str(issue)], cwd=root, stderr=subprocess.PIPE
    )
    return json.loads(out)


def changed_paths(base: str, head: str, root: Path) -> list[str]:
    # --name-status, not --name-only: a rename reports only its destination
    # there, so a rename out of an out-of-scope path would slip through.
    out = git("diff", "--name-status", "-z", "-M", f"{base}..{head}", root=root)
    fields = out.decode("utf-8", "replace").split("\0")
    paths: list[str] = []
    index = 0
    while index < len(fields) and fields[index]:
        status = fields[index]
        if status[0] in "RC":
            old, new = fields[index + 1], fields[index + 2]
            if status[0] == "R":
                paths.append(old)
            paths.append(new)
            index += 3
        else:
            paths.append(fields[index + 1])
            index += 2
    return list(dict.fromkeys(paths))


def segment_match(segment: str, pattern: str) -> bool:
    # Convert a single-segment glob (* ?) to a regex anchored to the segment.
    regex = ["^"]
    for ch in pattern:
        if ch == "*":
            regex.append("[^/]*")
        elif ch == "?":
            regex.append("[^/]")
        else:
            regex.append(re.escape(ch))
    regex.append("$")
    return re.match("".join(regex), segment) is not None


def match_path(path: str, pattern: str) -> bool:
    # path and pattern are POSIX, slash-separated. ** is a whole segment
    # matching zero or more segments.
    path_parts = path.split("/")
    pat_parts = pattern.split("/")
    # validate no empty
    if any(p == "" for p in pat_parts):
        return False

    memo: dict[tuple[int, int], bool] = {}

    def rec(i: int, j: int) -> bool:
        key = (i, j)
        if key in memo:
            return memo[key]
        if j == len(pat_parts):
            res = i == len(path_parts)
            memo[key] = res
            return res
        if pat_parts[j] == "**":
            # ** consumes zero or more path segments
            # try skip ** entirely, or consume one segment and keep **
            res = rec(i, j + 1) or (i < len(path_parts) and rec(i + 1, j))
            memo[key] = res
            return res
        if i >= len(path_parts):
            memo[key] = False
            return False
        if not segment_match(path_parts[i], pat_parts[j]):
            memo[key] = False
            return False
        res = rec(i + 1, j + 1)
        memo[key] = res
        return res

    return rec(0, 0)


def in_scope(path: str, allowed: list[str], forbidden: list[str]) -> bool:
    if any(match_path(path, g) for g in forbidden):
        return False
    return any(match_path(path, g) for g in allowed)


def approved(event_path: str | None) -> bool:
    if not event_path:
        return False
    event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    labels = (event.get("pull_request") or {}).get("labels") or []
    return any(label.get("name") == OVERRIDE_LABEL for label in labels)


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="HEAD^1", help="base ref (default HEAD^1)")
    ap.add_argument("--head", default="HEAD", help="head ref (default HEAD)")
    ap.add_argument("--issue", type=int, help="issue number carrying the agent-spec")
    ap.add_argument("--spec-file", type=Path, help="read the agent-spec JSON from this file instead of fetching --issue")
    ap.add_argument("--event", help="GitHub event file; the scope-override label makes the job pass")
    ap.add_argument("--github-annotations", action="store_true", help="print ::error lines")
    ap.add_argument("--repo", type=Path, default=ROOT, help="git repo to check")
    args = ap.parse_args(list(argv) if argv is not None else None)
    root = args.repo

    try:
        base = git("rev-parse", "--verify", f"{args.base}^{{commit}}", root=root).decode().strip()
        head = git("rev-parse", "--verify", f"{args.head}^{{commit}}", root=root).decode().strip()
    except subprocess.CalledProcessError as exc:
        print(f"error: {exc.stderr.decode().strip()}", file=sys.stderr)
        return 2

    if args.spec_file is not None:
        try:
            spec = json.loads(args.spec_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"error: could not read spec file: {exc}", file=sys.stderr)
            return 2
    elif args.issue is not None:
        try:
            spec = fetch_spec(args.issue, root)
        except (subprocess.CalledProcessError, json.JSONDecodeError, FileNotFoundError) as exc:
            print(f"error: could not fetch/parse agent-spec for issue {args.issue}: {exc}", file=sys.stderr)
            return 2
    else:
        print("error: one of --issue or --spec-file is required", file=sys.stderr)
        return 2

    allowed = spec.get("allowed_paths") or []
    forbidden = spec.get("forbidden_paths") or []
    # issue_spec.py already merges defaults into forbidden_paths, but be safe.
    paths = changed_paths(base, head, root)

    findings: list[str] = []
    for p in paths:
        if not in_scope(p, allowed, forbidden):
            findings.append(p)

    print(f"issue #{args.issue}: {len(paths)} changed path(s), {len(findings)} out of scope "
          f"({base[:12]}..{head[:12]})")
    for p in findings:
        text = f"{p}: outside allowed_paths or inside forbidden_paths"
        print(f"::error file={p},title=scope::{text}" if args.github_annotations else text)

    if not findings:
        print("all changed paths in scope")
        return 0
    if approved(args.event):
        print(f"{len(findings)} out-of-scope path(s), but the PR has the `{OVERRIDE_LABEL}` label: passing")
        return 0
    print(f"{len(findings)} out-of-scope path(s); override with the `{OVERRIDE_LABEL}` label")
    return 1


if __name__ == "__main__":
    sys.exit(main())
