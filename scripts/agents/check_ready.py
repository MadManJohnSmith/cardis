#!/usr/bin/env python3
"""Definition-of-ready checker for ``ready-for-agent`` issues (N-904, #936).

Lists the open issues that carry the ``ready-for-agent`` label and reports
each one that lacks any of:

* a valid ``agent-spec`` block (read by ``scripts/agents/issue_spec.py``,
  N-903, #935; format in ``docs/agents/agent-spec.md``) whose ``done_check``
  can fail: a placeholder such as ``true`` says "done" before the work starts,
  so it counts as no spec (N-961, #960);
* a "Do" line;
* a "Done when" line;
* a parts list or a reproduce command.

A field counts in either of the two shapes the issues use: a labelled line
(``- Do: …``, ``**Done when**: …``) or a heading followed by text, as GitHub
renders the issue forms of ``.github/ISSUE_TEMPLATE/`` (``### Do``). Lines
inside fenced code blocks are not labels, and the section headed "Rules for
this issue" (the shared plan rules, which mention part lists) is skipped. A
value of ``none`` or ``_No response_`` is no value. The parts-or-reproduce
item also holds when the valid ``agent-spec`` block names a ``parts_list``
or at least one entry in ``commands``. Labels read here: ``Do``;
``Done when``; ``Part``, ``Parts``, ``Parts list``, ``Part list``,
``Part lists``; ``Reproduce``, ``Repro``.

The report is Markdown, ready to post as an issue comment; ``--json`` prints
the per-issue findings instead. The script only reads: it changes no label
and posts nothing.

Usage::

    scripts/agents/check_ready.py [--repo owner/name] [--label ready-for-agent] [--json]
    scripts/agents/check_ready.py --issues-file issues.json   # offline; '-' reads stdin

``--issues-file`` takes a JSON array of issue objects as ``gh api
repos/<repo>/issues`` returns them (``number``, ``title``, ``body``; pull
requests are dropped). Exit codes: 0 every listed issue is ready; 1 at
least one lacks something; 2 bad usage or a ``gh api`` failure.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import claim  # noqa: E402 - sibling scripts, path set up above
import issue_spec  # noqa: E402

DEFAULT_REPO = issue_spec.DEFAULT_REPO
DEFAULT_LABEL = "ready-for-agent"
LIST_JQ = ".[] | @json"

EXIT_OK = 0
EXIT_NOT_READY = 1
EXIT_USAGE = 2

SPEC = "agent-spec"
DO = "Do"
DONE_WHEN = "Done when"
PARTS_OR_REPRODUCE = "parts list or reproduce command"
REQUIREMENTS = (SPEC, DO, DONE_WHEN, PARTS_OR_REPRODUCE)

# Lower-cased label -> the field it fills.
LABELS = {
    "do": DO,
    "done when": DONE_WHEN,
    "part": "parts",
    "parts": "parts",
    "parts list": "parts",
    "part list": "parts",
    "part lists": "parts",
    "reproduce": "reproduce",
    "repro": "reproduce",
}
SKIPPED_SECTION = "rules for this issue"

# A done_check that exits 0 whatever the repo holds: a no-op, or a command
# whose failure is swallowed. An earlier non-zero `exit` or a `set -e` can
# still end the line with a failure, so neither is refused.
_NO_OP = r"(?:true|/bin/true|/usr/bin/true|:|exit\s+0)"
_CANNOT_FAIL = re.compile(rf"(?:exit|(?:.*(?:\|\||;)\s*)?{_NO_OP})\s*;?")
_EARLY_FAILURE = re.compile(r"\bexit\s+(?!0\b)\S|\bset\s+-\w*e")

EMPTY_VALUES = frozenset({"", "none", "no response", "n/a"})

_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
# A labelled line: optional list marker, optional bold, label, colon, value.
_LABELLED = re.compile(
    r"^\s*(?:[-*+][ \t]+)?(?:\*\*|__)?(?P<label>[A-Za-z][A-Za-z ]*?)[ \t]*"
    r"(?::[ \t]*(?:\*\*|__)|(?:\*\*|__)[ \t]*:|:)[ \t]*(?P<value>.*)$"
)


@dataclass
class Finding:
    number: int
    title: str
    missing: list[str] = field(default_factory=list)
    spec_error: str | None = None

    @property
    def ready(self) -> bool:
        return not self.missing


def _clean(text: str) -> str:
    return re.sub(r"[*_`]+", "", text).strip().rstrip(":").strip().lower()


def _has_value(value: str) -> bool:
    return value.strip().strip("*_`").strip().rstrip(".").lower() not in EMPTY_VALUES


def _sections(body: str) -> list[tuple[str | None, list[tuple[str, bool]]]]:
    """Split ``body`` at headings outside fences.

    Returns ``(heading, lines)`` pairs, the heading cleaned and lower-cased
    (``None`` before the first heading); each line comes with a flag that
    says whether it sits inside a fenced block (fence lines included).
    """
    lines = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    sections: list[tuple[str | None, list[tuple[str, bool]]]] = [(None, [])]
    fence: str | None = None
    for line in lines:
        opening = _FENCE.match(line)
        if fence is not None:
            sections[-1][1].append((line, True))
            closing = re.match(r"^ {0,3}(" + re.escape(fence[0]) + r"+)[ \t]*$", line)
            if closing and len(closing.group(1)) >= len(fence):
                fence = None
            continue
        if opening:
            fence = opening.group(1)
            sections[-1][1].append((line, True))
            continue
        heading = _HEADING.match(line)
        if heading:
            sections.append((_clean(heading.group(2)), []))
            continue
        sections[-1][1].append((line, False))
    return sections


def prose_fields(body: str) -> set[str]:
    """The fields (``Do``, ``Done when``, ``parts``, ``reproduce``) ``body`` fills."""
    found: set[str] = set()
    for heading, lines in _sections(body):
        if heading == SKIPPED_SECTION:
            continue
        if heading in LABELS:
            content = "\n".join(
                text for text, fenced in lines if not (fenced and _FENCE.match(text))
            )
            if _has_value(content):
                found.add(LABELS[heading])
        for text, fenced in lines:
            if fenced:
                continue
            match = _LABELLED.match(text)
            if match is None:
                continue
            name = LABELS.get(match.group("label").strip().lower())
            if name is not None and _has_value(match.group("value")):
                found.add(name)
    return found


def _without_comment(line: str) -> str:
    """``line`` up to its shell comment: a ``#`` outside quotes that starts a word."""
    quote = ""
    word_start = True
    index = 0
    while index < len(line):
        char = line[index]
        if quote:
            if char == "\\" and quote == '"':
                index += 1
            elif char == quote:
                quote = ""
        elif char == "#" and word_start:
            return line[:index]
        elif char == "\\":
            index += 1
        elif char in "'\"":
            quote = char
        word_start = not quote and char in " \t;|&()<>"
        index += 1
    return line


def cannot_fail(done_check: str) -> bool:
    """Whether ``done_check`` is a no-op or ends by swallowing its own failure."""
    command = _without_comment(done_check).strip()
    if not command:
        return True
    return _CANNOT_FAIL.fullmatch(command) is not None and not _EARLY_FAILURE.search(command)


def check_issue(number: int, title: str, body: str) -> Finding:
    """Check one issue body against the four requirements."""
    finding = Finding(number=number, title=title)
    spec: dict | None = None
    try:
        spec = issue_spec.parse_spec(body)
        if cannot_fail(spec["done_check"]):
            raise issue_spec.SpecError(
                f"done_check `{spec['done_check']}` cannot fail, so it does not check 'Done when'"
            )
    except issue_spec.SpecError as exc:
        spec = None
        finding.spec_error = str(exc)
    fields = prose_fields(body)
    if spec is not None and (spec.get("parts_list") or spec.get("commands")):
        fields.add("parts")
    if spec is None:
        finding.missing.append(SPEC)
    if DO not in fields:
        finding.missing.append(DO)
    if DONE_WHEN not in fields:
        finding.missing.append(DONE_WHEN)
    if not fields & {"parts", "reproduce"}:
        finding.missing.append(PARTS_OR_REPRODUCE)
    return finding


def check_issues(issues: Sequence[dict]) -> list[Finding]:
    """Check every issue (pull requests dropped), in ascending number order."""
    plain = [issue for issue in issues if "pull_request" not in issue]
    return [
        check_issue(int(issue["number"]), issue.get("title") or "", issue.get("body") or "")
        for issue in sorted(plain, key=lambda issue: int(issue["number"]))
    ]


def fetch_issues(repo: str, label: str, runner: claim.Runner = claim.run_gh) -> list[dict]:
    """Open issues of ``repo`` labelled ``label``, through ``gh api``."""
    out = runner(
        [
            "api",
            "--paginate",
            f"repos/{repo}/issues?state=open&labels={label}&per_page=100",
            "--jq",
            LIST_JQ,
        ]
    )
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def render(findings: Sequence[Finding], label: str, now: datetime) -> str:
    """The Markdown report."""
    lacking = [finding for finding in findings if not finding.ready]
    stamp = now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [
        f"## Definition-of-ready report: `{label}`",
        "",
        f"Open issues labelled `{label}` at {stamp}: {len(findings)}; "
        f"ready: {len(findings) - len(lacking)}; lacking something: {len(lacking)}.",
        "Checker: `scripts/agents/check_ready.py` (N-904, #936). "
        "Spec format: `docs/agents/agent-spec.md`.",
        "",
    ]
    if not lacking:
        lines.append("Every listed issue meets the definition of ready.")
        return "\n".join(lines) + "\n"
    counts = ", ".join(
        f"{name}: {sum(name in finding.missing for finding in findings)}"
        for name in REQUIREMENTS
    )
    lines += [f"Missing, by requirement: {counts}.", ""]
    lines.append("| Issue | " + " | ".join(REQUIREMENTS) + " |")
    lines.append("|---" * (len(REQUIREMENTS) + 1) + "|")
    for finding in lacking:
        title = finding.title.replace("|", "\\|")
        cells = []
        for name in REQUIREMENTS:
            if name not in finding.missing:
                cells.append("ok")
            elif name == SPEC and finding.spec_error and "no ```" not in finding.spec_error:
                cells.append("invalid")
            else:
                cells.append("missing")
        lines.append(f"| #{finding.number} {title} | " + " | ".join(cells) + " |")
    invalid = [
        finding
        for finding in lacking
        if finding.spec_error and "no ```" not in finding.spec_error
    ]
    if invalid:
        lines += ["", "Invalid `agent-spec` blocks:", ""]
        lines += [f"- #{finding.number}: {finding.spec_error}" for finding in invalid]
    return "\n".join(lines) + "\n"


def as_json(findings: Sequence[Finding]) -> str:
    return json.dumps(
        [dict(asdict(finding), ready=finding.ready) for finding in findings], indent=2
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Report open ready-for-agent issues that miss part of the definition of ready."
    )
    parser.add_argument("--repo", default=DEFAULT_REPO, help="owner/name (default: %(default)s)")
    parser.add_argument("--label", default=DEFAULT_LABEL, help="label to list (default: %(default)s)")
    parser.add_argument(
        "--issues-file",
        help="read the issue list (JSON array, as gh api returns it) from this file; '-' for stdin",
    )
    parser.add_argument("--json", action="store_true", help="print the findings as JSON")
    return parser


def main(
    argv: Sequence[str] | None = None,
    runner: claim.Runner = claim.run_gh,
    now: datetime | None = None,
    out=None,
    err=None,
) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return EXIT_USAGE if exc.code else EXIT_OK
    try:
        if args.issues_file == "-":
            issues = json.load(sys.stdin)
        elif args.issues_file is not None:
            issues = json.loads(Path(args.issues_file).read_text(encoding="utf-8"))
        else:
            issues = fetch_issues(args.repo, args.label, runner)
    except claim.GhError as exc:
        print(f"check_ready: gh api failed: {exc}", file=err)
        return EXIT_USAGE
    except (OSError, json.JSONDecodeError) as exc:
        print(f"check_ready: cannot read the issue list: {exc}", file=err)
        return EXIT_USAGE
    if not isinstance(issues, list):
        print("check_ready: the issue list must be a JSON array", file=err)
        return EXIT_USAGE

    findings = check_issues(issues)
    if args.json:
        print(as_json(findings), file=out)
    else:
        print(render(findings, args.label, now or datetime.now(UTC)), end="", file=out)
    return EXIT_OK if all(finding.ready for finding in findings) else EXIT_NOT_READY


if __name__ == "__main__":
    sys.exit(main())
