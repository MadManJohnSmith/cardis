#!/usr/bin/env python3
"""Check an agent PR body against `.github/pull_request_template.md` (N-950, #956).

The body must carry every `## <field>` section of the template with real
content (HTML comments and placeholders such as `TBD` do not count), and
the checklist must have its three items ticked.  A few fields also have a
shape:

- Closes: a closing keyword and an issue number (`Closes #123`);
- Metric effect: `none`, or an `ab-*.csv` path;
- Commands run and where: says where they ran (`VM` or `local`).

Usage:
    check_pr_body.py --body-file body.md     # `-` reads stdin
    check_pr_body.py --event "$GITHUB_EVENT_PATH"

Exit 0 when the body passes, 1 when it does not (one line per problem),
2 on a usage error.  Standard library only, so CI needs no install.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Same order as the template's headings (a test keeps the two in sync).
FIELDS = (
    "Closes",
    "Agent id",
    "Claim",
    "Scope",
    "What changed",
    "Metric effect",
    "Evidence files",
    "Commands run and where",
    "What this does NOT show",
)
CHECKLIST = "Checklist"
# Checklist item name -> pattern that finds it in the item's text.
CHECKLIST_ITEMS = {
    "R-CHECK green": re.compile(r"\bR-CHECK\b", re.I),
    "no protected path": re.compile(r"\bprotected path", re.I),
    "no new skip": re.compile(r"\bskip\b", re.I),
}

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_HEADING = re.compile(r"^##[ \t]+(.+?)[ \t#]*$")
_PLACEHOLDER = re.compile(r"^[-*+]?\s*(?:tbd|todo|\.\.\.|…|<[^>]*>)?\s*$", re.I)
_CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#\d+\b", re.I)
_METRIC_NONE = re.compile(r"^\W*none\b", re.I)
_METRIC_AB = re.compile(r"\bab-[^\s`'\"]*\.csv\b")
_WHERE = re.compile(r"\b(?:vm|local)\b", re.I)
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_TASK = re.compile(r"^\s*[-*+]\s+\[([ xX])\]\s*(.*)$")


def fence_flags(lines: list[str]) -> list[bool]:
    """True for each line that is part of a fenced code block.

    A closing fence repeats the opening character at least as many times and
    carries nothing after it; a backtick line with a backtick after the run
    opens none (CommonMark).
    """
    flags, fence = [], ""
    for line in lines:
        found = _FENCE.match(line)
        if fence:
            flags.append(True)
            if found and found[1].startswith(fence) and not found[2].strip():
                fence = ""
        elif found and not (found[1][0] == "`" and "`" in found[2]):
            flags.append(True)
            fence = found[1]
        else:
            flags.append(False)
    return flags


def split_sections(body: str) -> tuple[dict[str, str], list[str]]:
    """Map lower-cased `## ` heading -> section text (comments removed).

    Returns the map and the names of headings that appear more than once.
    """
    sections: dict[str, str] = {}
    duplicates: list[str] = []
    current: str | None = None
    lines: list[str] = []

    def flush() -> None:
        if current is None:
            return
        if current in sections:
            duplicates.append(current)
        else:
            sections[current] = "\n".join(lines)

    visible = _COMMENT.sub("", body.replace("\r\n", "\n")).split("\n")
    for line, in_fence in zip(visible, fence_flags(visible), strict=True):
        match = None if in_fence else _HEADING.match(line)
        if match:
            flush()
            current = match.group(1).strip().lower()
            lines = []
        else:
            lines.append(line)
    flush()
    return sections, duplicates


def is_empty(text: str) -> bool:
    return all(_PLACEHOLDER.match(line) for line in text.splitlines())


def check_body(body: str) -> list[str]:
    """Every problem with `body`, one human-readable line each."""
    sections, duplicates = split_sections(body or "")
    problems = [f"section '## {name}' appears more than once" for name in duplicates]

    for field in FIELDS:
        text = sections.get(field.lower())
        if text is None:
            problems.append(f"missing section '## {field}'")
        elif is_empty(text):
            problems.append(f"empty section '## {field}'")
        elif field == "Closes" and not _CLOSES.search(text):
            problems.append("'## Closes' needs a closing keyword and issue number, e.g. 'Closes #123'")
        elif field == "Metric effect" and not (_METRIC_NONE.match(text.strip()) or _METRIC_AB.search(text)):
            problems.append("'## Metric effect' must be 'none' or name an ab-*.csv path")
        elif field == "Commands run and where" and not _WHERE.search(text):
            problems.append("'## Commands run and where' must say where each command ran: 'VM' or 'local'")

    checklist = sections.get(CHECKLIST.lower())
    if checklist is None:
        problems.append(f"missing section '## {CHECKLIST}'")
    else:
        # A box shown inside a code block is an example, not a tick.
        shown = checklist.split("\n")
        outside = [line for line, fenced in zip(shown, fence_flags(shown), strict=True) if not fenced]
        tasks = [m.groups() for m in map(_TASK.match, outside) if m]
        for name, pattern in CHECKLIST_ITEMS.items():
            marks = [mark for mark, text in tasks if pattern.search(text)]
            if not marks:
                problems.append(f"checklist item '{name}' is missing")
            elif not any(mark.lower() == "x" for mark in marks):
                problems.append(f"checklist item '{name}' is not ticked")
    return problems


def body_from_event(path: str) -> str:
    """The PR body of a GitHub pull_request event file (also used by check_refs.py)."""
    event = json.loads(Path(path).read_text(encoding="utf-8"))
    pull = event.get("pull_request")
    if pull is None:
        print(f"{Path(sys.argv[0]).stem}: {path} is not a pull_request event", file=sys.stderr)
        raise SystemExit(2)
    return pull.get("body") or ""


def read_body(args: argparse.Namespace) -> str:
    if args.event:
        return body_from_event(args.event)
    if args.body_file == "-":
        return sys.stdin.read()
    return Path(args.body_file).read_text(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--body-file", help="file with the PR body; '-' reads stdin")
    source.add_argument("--event", help="GitHub event JSON (pull_request event)")
    args = parser.parse_args(argv)

    problems = check_body(read_body(args))
    if problems:
        print(f"check_pr_body: FAIL — {len(problems)} problem(s); see .github/pull_request_template.md")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("check_pr_body: OK — every required section is filled")
    return 0


if __name__ == "__main__":
    sys.exit(main())
