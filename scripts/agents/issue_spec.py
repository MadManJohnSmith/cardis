#!/usr/bin/env python3
"""Print the ``agent-spec`` block of a GitHub issue as validated JSON (N-903, #935).

A ``ready-for-agent`` issue carries one fenced block whose info string is
``agent-spec`` and whose content is a JSON object following
``src/catpart/schema/agent-issue-spec-v0.json``; the format is documented
in ``docs/agents/agent-spec.md``. This script fetches the issue body with
``gh api``, extracts that block, validates it with
:func:`catpart.schema.validate.validate`, fills in the defaults and prints
the result as JSON on stdout.

Usage::

    python3 scripts/agents/issue_spec.py 935
    python3 scripts/agents/issue_spec.py --body-file body.md   # offline; '-' reads stdin

Exit codes: 0 valid spec printed; 1 the body has no block, more than one,
or an invalid one (reason on stderr); 2 usage error or the body could not
be fetched.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from catpart.schema import load_schema  # noqa: E402 - path setup first
from catpart.schema.validate import ValidationError, validate  # noqa: E402

SCHEMA_NAME = "agent-issue-spec-v0"
INFO_STRING = "agent-spec"
DEFAULT_REPO = "MadManJohnSmith/catpart-parser"
DOC = "docs/agents/agent-spec.md"

# An opening fence: up to 3 spaces, then 3+ backticks or tildes, then the
# info string. Its closing fence is the same character, at least as long.
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*([^\s`]*)[^\n]*$")


class SpecError(Exception):
    """The issue body has no valid agent-spec block."""


class NoSpecError(SpecError):
    """The issue body has no agent-spec block at all."""


def extract_block(body: str) -> str:
    """Return the content of the single ``agent-spec`` fenced block in ``body``.

    Raises :class:`SpecError` when there is none, more than one, or the
    block is never closed. Fences of other info strings are skipped whole,
    so an ``agent-spec`` example quoted inside another fence is ignored.
    """
    lines = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[str] = []
    index = 0
    while index < len(lines):
        opening = _FENCE.match(lines[index])
        if opening is None:
            index += 1
            continue
        fence, info = opening.group(1), opening.group(2)
        closing = re.compile(
            r"^ {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}[ \t]*$"
        )
        end = index + 1
        while end < len(lines) and closing.match(lines[end]) is None:
            end += 1
        if info == INFO_STRING:
            if end == len(lines):
                raise SpecError(f"the {INFO_STRING} block is never closed")
            blocks.append("\n".join(lines[index + 1 : end]))
        index = end + 1
    if not blocks:
        raise NoSpecError(f"no ```{INFO_STRING} block in the issue body")
    if len(blocks) > 1:
        raise SpecError(f"{len(blocks)} {INFO_STRING} blocks in the issue body; expected one")
    return blocks[0]


def parse_spec(body: str) -> dict:
    """Extract, validate and normalize the agent-spec of an issue ``body``.

    The result holds every schema field except an absent ``parts_list``:
    absent ``commands``/``blocked_by`` become ``[]``, and ``forbidden_paths``
    is the default list followed by the block's extra globs.
    """
    text = extract_block(body)
    try:
        spec = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SpecError(f"the {INFO_STRING} block is not valid JSON: {exc}") from exc
    schema = load_schema(SCHEMA_NAME)
    try:
        validate(spec, schema)
    except ValidationError as exc:
        raise SpecError(f"invalid {INFO_STRING} block: {exc}") from exc

    properties = schema["properties"]
    normalized: dict = {}
    for name, sub_schema in properties.items():
        if name == "forbidden_paths":
            defaults = list(sub_schema["default"])
            extra = [glob for glob in spec.get(name, []) if glob not in defaults]
            normalized[name] = defaults + extra
        elif name in spec:
            normalized[name] = spec[name]
        elif "default" in sub_schema:
            normalized[name] = list(sub_schema["default"])
    return normalized


def fetch_body(number: int, repo: str = DEFAULT_REPO) -> str:
    """Return the body of issue ``number`` in ``repo`` through ``gh api``."""
    result = subprocess.run(
        ["gh", "api", f"repos/{repo}/issues/{number}", "--jq", '.body // ""'],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise OSError(f"gh api failed for issue #{number}: {result.stderr.strip()}")
    return result.stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Print the agent-spec block of an issue as validated JSON."
    )
    parser.add_argument("number", nargs="?", type=int, help="issue number")
    parser.add_argument("--repo", default=DEFAULT_REPO, help="owner/name (default: %(default)s)")
    parser.add_argument(
        "--body-file", help="read the issue body from this file instead of gh ('-' for stdin)"
    )
    args = parser.parse_args(argv)
    if (args.number is None) == (args.body_file is None):
        parser.print_usage(sys.stderr)
        print("issue_spec: give an issue number or --body-file, not both", file=sys.stderr)
        return 2

    try:
        if args.body_file == "-":
            body = sys.stdin.read()
        elif args.body_file is not None:
            body = Path(args.body_file).read_text(encoding="utf-8")
        else:
            body = fetch_body(args.number, args.repo)
    except OSError as exc:
        print(f"issue_spec: {exc}", file=sys.stderr)
        return 2

    try:
        spec = parse_spec(body)
    except SpecError as exc:
        where = f"#{args.number}" if args.number is not None else args.body_file
        print(f"issue_spec: {where}: {exc} (format: {DOC})", file=sys.stderr)
        return 1
    print(json.dumps(spec, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
