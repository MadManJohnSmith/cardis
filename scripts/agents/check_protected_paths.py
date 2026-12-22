#!/usr/bin/env python3
"""Enforce the protected-path rules on a PR (N-921, #942).

The rules live in `docs/agents/protected-paths.txt` (one `<mode> <glob>`
per line; the file explains the four modes).  This script lists what
changed between `--base` and `--head` (`git diff --name-status -M`) and
checks each changed path against the first rule whose glob matches it:

- frozen: any add, edit, delete or rename is a finding;
- append-only: a delete is a finding; an edit must keep the base blob as an
  exact byte prefix of the head blob;
- add-only: only adds pass; an edit, delete or rename away is a finding;
- append-dated: a delete is a finding; an edit must keep the base blob as an
  exact byte prefix and the appended text must start with a markdown heading
  that carries a `YYYY-MM-DD` date.

A rename counts as a delete of the old path and an add of the new one.
The rules are read from the base ref (`--rules-ref`, default the base), so a
PR cannot loosen the rules that judge it; with no rules file at that ref the
script reports so and passes.  When the PR carries the `owner-approved` label
(read from `--event`), findings are printed but the exit code is 0.  File
contents are compared as bytes and never printed.

Usage:
    check_protected_paths.py [--base HEAD^1] [--head HEAD]
                             [--event "$GITHUB_EVENT_PATH"] [--github-annotations]

Exit 0 when nothing is found (or the PR is owner-approved), 1 when something
is, 2 on a usage error or a malformed rules file.  Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RULES_PATH = "docs/agents/protected-paths.txt"
APPROVAL_LABEL = "owner-approved"
MODES = ("frozen", "append-only", "add-only", "append-dated")

_DATED_HEADING = re.compile(rb"^#{1,6}\s.*\b\d{4}-\d{2}-\d{2}\b")


@dataclass(frozen=True)
class Rule:
    mode: str
    glob: str
    line: int

    @property
    def regex(self) -> re.Pattern[str]:
        return glob_regex(self.glob)


@dataclass(frozen=True)
class Change:
    status: str  # A, M, D, T (rename/copy are split into D + A / A)
    path: str


@dataclass(frozen=True)
class Finding:
    path: str
    rule: Rule
    message: str


@cache
def glob_regex(glob: str) -> re.Pattern[str]:
    out: list[str] = []
    i = 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def parse_rules(text: str) -> list[Rule]:
    rules: list[Rule] = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 2 or parts[0] not in MODES:
            raise ValueError(f"{RULES_PATH}:{n}: expected `<mode> <glob>` with mode in {', '.join(MODES)}: {raw!r}")
        rules.append(Rule(parts[0], parts[1], n))
    return rules


def match(rules: list[Rule], path: str) -> Rule | None:
    return next((r for r in rules if r.regex.match(path)), None)


def git(*args: str, root: Path = ROOT) -> bytes:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True).stdout


def blob(ref: str, path: str, root: Path = ROOT) -> bytes:
    return git("show", f"{ref}:{path}", root=root)


def changes(base: str, head: str, root: Path = ROOT) -> list[Change]:
    out = git("diff", "--name-status", "-z", "-M", "--no-ext-diff", base, head, root=root).decode()
    fields = out.split("\0")
    result: list[Change] = []
    i = 0
    while i < len(fields) and fields[i]:
        status = fields[i]
        kind = status[0]
        if kind in "RC":
            old, new = fields[i + 1], fields[i + 2]
            if kind == "R":
                result.append(Change("D", old))
            result.append(Change("A", new))
            i += 3
        else:
            result.append(Change(kind, fields[i + 1]))
            i += 2
    return result


def check_change(change: Change, rule: Rule, base: str, head: str, root: Path = ROOT) -> str | None:
    """The finding message for one changed path, or None when it passes."""
    s, mode = change.status, rule.mode
    if mode == "frozen":
        verb = {"A": "added", "D": "deleted"}.get(s, "edited")
        return f"{verb}, but the path is frozen"
    if s == "A":
        return None
    if s == "D":
        return f"deleted, but the path is {mode}"
    if mode == "add-only":
        return "edited, but the path is add-only (add a new file instead)"
    old, new = blob(base, change.path, root), blob(head, change.path, root)
    if not new.startswith(old):
        where = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
        return f"edited before its end (first changed byte at offset {where} of {len(old)}), but the path is {mode}"
    if mode == "append-only":
        return None
    added = new[len(old):]
    first = next((ln for ln in added.splitlines() if ln.strip()), b"")
    if _DATED_HEADING.match(first):
        return None
    return "edited, but an existing note takes edits only as a new section at the end whose heading carries a date"


def has_label(event_path: str | None, name: str) -> bool:
    if not event_path:
        return False
    event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    labels = (event.get("pull_request") or {}).get("labels") or []
    return any(label.get("name") == name for label in labels)


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="HEAD^1", help="base ref (default HEAD^1)")
    ap.add_argument("--head", default="HEAD", help="head ref (default HEAD)")
    ap.add_argument("--rules-ref", help="ref to read the rules from (default: the base)")
    ap.add_argument("--event", help="GitHub event file; the owner-approved label makes the job pass")
    ap.add_argument("--github-annotations", action="store_true", help="print ::error lines")
    ap.add_argument("--repo", type=Path, default=ROOT, help="git repo to check (default: the one holding this script)")
    args = ap.parse_args(list(argv) if argv is not None else None)
    root = args.repo

    try:
        base = git("rev-parse", "--verify", f"{args.base}^{{commit}}", root=root).decode().strip()
        head = git("rev-parse", "--verify", f"{args.head}^{{commit}}", root=root).decode().strip()
        rules_ref = base if args.rules_ref is None else git(
            "rev-parse", "--verify", f"{args.rules_ref}^{{commit}}", root=root).decode().strip()
    except subprocess.CalledProcessError as exc:
        print(f"error: {exc.stderr.decode().strip()}", file=sys.stderr)
        return 2

    try:
        rules_text = blob(rules_ref, RULES_PATH, root).decode("utf-8")
    except subprocess.CalledProcessError:
        print(f"no {RULES_PATH} at {rules_ref[:12]}: no rules to enforce")
        return 0
    try:
        rules = parse_rules(rules_text)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    changed = changes(base, head, root)
    findings: list[Finding] = []
    covered = 0
    for change in changed:
        rule = match(rules, change.path)
        if rule is None:
            continue
        covered += 1
        message = check_change(change, rule, base, head, root)
        if message:
            findings.append(Finding(change.path, rule, message))

    print(f"rules from {rules_ref[:12]} ({len(rules)} rules); {len(changed)} changed path(s) "
          f"{base[:12]}..{head[:12]}, {covered} under a rule")
    for f in findings:
        text = f"{f.path}: {f.message} (rule line {f.rule.line}: {f.rule.mode} {f.rule.glob})"
        print(f"::error file={f.path},title=protected path::{text}" if args.github_annotations else text)
    if not findings:
        print("no protected path broken")
        return 0
    if has_label(args.event, APPROVAL_LABEL):
        print(f"{len(findings)} finding(s), but the PR has the `{APPROVAL_LABEL}` label: passing")
        return 0
    print(f"{len(findings)} finding(s); the owner can accept them with the `{APPROVAL_LABEL}` label")
    return 1


if __name__ == "__main__":
    sys.exit(main())
