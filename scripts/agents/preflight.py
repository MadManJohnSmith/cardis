#!/usr/bin/env python3
"""Preflight one issue before an agent starts on it (N-905, #937).

Prints, for one issue:

* its state and labels;
* its open blockers (GitHub issue dependencies, ``GET …/issues/<n>/dependencies/blocked_by``);
* its live claim, replayed from the thread by ``scripts/agents/claim.py`` (N-910, #938);
* open PRs whose body says ``#<n>`` (or links ``/issues/<n>``), or whose diff touches
  the issue's ``allowed_paths`` (read by ``scripts/agents/issue_spec.py``, N-903, #935;
  an issue without an ``agent-spec`` block skips the diff check and says so);
* every function the body cites as ```path::function``` (optionally followed by
  ``(Lnnn)`` or ``, Lnnn``): its line at the pinned commit and at HEAD, and whether
  it moved more than 5 lines or vanished. The pin is ``--pin``, else the body's
  ``main @ <sha>``, else ``680a563`` (the pin of the N-issues).

A bare file name (``display.py::_centre``) resolves to the one path in the tree
that ends with it; a name with dots (``Class.method``) is searched component by
component. A definition is what ``scripts/agents/check_refs.py`` calls one
(Python, Rust and JS files; other files are left unchecked). When the name is
defined more than once, the definition nearest the cited line (at the pin) or
the pin's line (at HEAD) is used.

Usage::

    scripts/agents/preflight.py <issue> [--agent <id>] [--pin <sha>] [--json]

Exit codes: 0 clear to start; 1 blocked by an open issue, claimed by another
agent (any live claim when ``--agent`` is not given), or a cited function no
longer exists at HEAD; 2 bad usage, a ``gh api`` failure, or a pin or HEAD
that is not in the clone. A moved function only warns.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import check_refs  # noqa: E402 - sibling scripts, path set up above
import claim  # noqa: E402
import issue_spec  # noqa: E402
from check_protected_paths import glob_regex  # noqa: E402

DEFAULT_REPO = issue_spec.DEFAULT_REPO
DEFAULT_PIN = "680a563"
MOVE_LIMIT = check_refs.LINE_SLACK  # 5: lines a cited function may drift before it "moved"
# The extensions check_refs.definitions has a definition grammar for.
CODE_EXTENSIONS = frozenset({"py", "pyi", "rs", "js", "mjs", "ts"})

EXIT_OK = 0
EXIT_BLOCKED = 1
EXIT_USAGE = 2

LIST_JQ = ".[] | @json"
PIN_RE = re.compile(r"\bmain @ `?([0-9a-f]{7,40})\b")
_IDENT = r"[A-Za-z_$][A-Za-z0-9_$]*"
CITE_RE = re.compile(
    r"`(?P<path>[\w./-]*\w\.\w+)::(?P<name>" + _IDENT + r"(?:\." + _IDENT + r")*)`"
    r"(?:\s*\(L(?P<paren>\d+)|,\s*L(?P<comma>\d+))?"
)


class GitError(RuntimeError):
    """A git call failed (unknown revision, not a repository, …)."""


@dataclass
class Citation:
    path: str  # as written in the body
    name: str
    cited_line: int | None
    resolved: str | None = None  # repo path it resolved to
    pin_line: int | None = None
    head_line: int | None = None
    status: str = "unchecked"  # or ok, moved, vanished, unresolved
    note: str = ""

    @property
    def ref(self) -> str:
        return f"{self.path}::{self.name}"


@dataclass
class Report:
    issue: int
    title: str
    state: str
    labels: list[str]
    url: str
    open_blockers: list[dict] = field(default_factory=list)
    closed_blockers: int = 0
    claim: dict | None = None
    claim_mine: bool = False
    allowed_paths: list[str] | None = None
    spec_note: str = ""
    prs: list[dict] = field(default_factory=list)
    pin: str = ""
    head: str = ""
    citations: list[Citation] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# --- issue body -------------------------------------------------------------


def parse_citations(body: str) -> list[Citation]:
    """Every distinct ```path::function``` in ``body``, with its cited line if any."""
    seen: dict[tuple[str, str], Citation] = {}
    for match in CITE_RE.finditer(body):
        key = (match["path"], match["name"])
        line = match["paren"] or match["comma"]
        if key not in seen:
            seen[key] = Citation(match["path"], match["name"], int(line) if line else None)
        elif seen[key].cited_line is None and line:
            seen[key].cited_line = int(line)
    return list(seen.values())


def pin_from_body(body: str) -> str | None:
    match = PIN_RE.search(body)
    return match.group(1) if match else None


def cites_issue(text: str, number: int) -> bool:
    pattern = rf"(?<![\w/&])#{number}(?!\d)|/issues/{number}(?!\d)"
    return re.search(pattern, text or "") is not None


def touched(files: Sequence[dict], globs: Sequence[str]) -> list[str]:
    """Paths of a PR's files (old and new name of a rename) that match ``globs``."""
    regexes = [glob_regex(g) for g in globs]
    hits: list[str] = []
    for entry in files:
        for path in (entry.get("filename"), entry.get("previous_filename")):
            if path and path not in hits and any(r.match(path) for r in regexes):
                hits.append(path)
    return hits


# --- git and definitions ----------------------------------------------------


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        raise GitError(proc.stderr.strip() or f"git {' '.join(args)} exited {proc.returncode}")
    return proc.stdout


def commit_of(repo: Path, rev: str) -> str:
    return git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}").strip()


def tree_files(repo: Path, rev: str) -> list[str]:
    return git(repo, "ls-tree", "-r", "--name-only", "-z", rev).split("\0")[:-1]


def resolve_path(path: str, files: Sequence[str]) -> str | None:
    if path in files:
        return path
    candidates = [f for f in files if f.endswith("/" + path)]
    return candidates[0] if len(candidates) == 1 else None


def definition_lines(text: str, path: str, dotted: str) -> list[int]:
    """1-based lines where ``dotted`` (``f`` or ``Class.method``) is defined in ``path``.

    Uses ``check_refs.definitions``, so a definition here is the same thing it
    is for the reference check of issue and PR bodies (N-930, #946).
    """
    lines = text.splitlines()
    parts = dotted.split(".")
    found: list[int] = []
    for line in check_refs.definitions(lines, path, parts[0]):
        for part in parts[1:]:
            later = [n for n in check_refs.definitions(lines, path, part) if n > line]
            if not later:
                break
            line = later[0]
        else:
            found.append(line)
    return found


def nearest(lines: Sequence[int], target: int | None) -> int | None:
    if not lines:
        return None
    if target is None:
        return lines[0]
    return min(lines, key=lambda line: (abs(line - target), line))


def check_citations(
    citations: Sequence[Citation], repo: Path, pin: str, head: str
) -> None:
    """Fill each citation's lines and status, comparing ``pin`` with ``head``."""
    pin_files, head_files = tree_files(repo, pin), tree_files(repo, head)
    for cite in citations:
        resolved = resolve_path(cite.path, pin_files)
        at_pin = resolved is not None
        if resolved is None:
            resolved = resolve_path(cite.path, head_files)
        if resolved is None:
            cite.status = "unresolved"
            cite.note = "no single file with this path at the pin or HEAD"
            continue
        cite.resolved = resolved
        if resolved.rsplit(".", 1)[-1] not in CODE_EXTENSIONS:
            cite.note = "no definition grammar for this file type"
            continue
        if at_pin:
            pin_text = git(repo, "show", f"{pin}:{resolved}")
            cite.pin_line = nearest(definition_lines(pin_text, resolved, cite.name), cite.cited_line)
        base = cite.pin_line if cite.pin_line is not None else cite.cited_line
        if resolved not in head_files:
            cite.status = "vanished"
            cite.note = "file gone at HEAD"
            continue
        head_text = git(repo, "show", f"{head}:{resolved}")
        cite.head_line = nearest(definition_lines(head_text, resolved, cite.name), base)
        if not at_pin:
            cite.note = "file not at the pin"
        elif cite.pin_line is None:
            cite.note = "not defined at the pin"
        if cite.head_line is None:
            cite.status = "vanished"
            cite.note = "; ".join(filter(None, ["not defined at HEAD", cite.note]))
        elif base is not None and abs(cite.head_line - base) > MOVE_LIMIT:
            cite.status = "moved"
        else:
            cite.status = "ok"


# --- GitHub -----------------------------------------------------------------


class GitHub:
    def __init__(self, repo: str, runner: claim.Runner):
        self.repo = repo
        self.runner = runner

    def get(self, path: str) -> dict:
        return json.loads(self.runner(["api", f"repos/{self.repo}/{path}"]))

    def get_list(self, path: str) -> list[dict]:
        sep = "&" if "?" in path else "?"
        out = self.runner(
            ["api", "--paginate", f"repos/{self.repo}/{path}{sep}per_page=100", "--jq", LIST_JQ]
        )
        return [json.loads(line) for line in out.splitlines() if line.strip()]


def collect(
    number: int,
    gh: GitHub,
    repo_dir: Path,
    agent: str | None,
    now: datetime,
    pin: str | None,
    head: str,
) -> Report:
    raw = gh.get(f"issues/{number}")
    body = raw.get("body") or ""
    report = Report(
        issue=number,
        title=raw.get("title", ""),
        state=raw.get("state", ""),
        labels=[label["name"] for label in raw.get("labels", [])],
        url=raw.get("html_url", ""),
    )

    blockers = gh.get_list(f"issues/{number}/dependencies/blocked_by")
    report.open_blockers = [
        {"number": b["number"], "title": b.get("title", "")}
        for b in blockers
        if b.get("state") == "open"
    ]
    report.closed_blockers = len(blockers) - len(report.open_blockers)
    if report.open_blockers:
        listed = ", ".join(f"#{b['number']}" for b in report.open_blockers)
        report.reasons.append(f"blocked by open {listed}")

    active = claim.replay(claim.Issue(number, gh.repo, gh.runner).comments(), now).active
    if active is not None:
        report.claim = {"agent": active.agent, "until": claim.format_time(active.until)}
        report.claim_mine = agent is not None and active.agent == agent
        if not report.claim_mine:
            report.reasons.append(
                f"claimed by agent={active.agent} until={claim.format_time(active.until)}"
            )

    try:
        report.allowed_paths = issue_spec.parse_spec(body)["allowed_paths"]
    except issue_spec.SpecError as exc:
        report.spec_note = f"{exc}; diff check skipped"

    for pr in gh.get_list("pulls?state=open"):
        why: list[str] = []
        if cites_issue(pr.get("body") or "", number):
            why.append(f"body cites #{number}")
        hits: list[str] = []
        if report.allowed_paths:
            hits = touched(gh.get_list(f"pulls/{pr['number']}/files"), report.allowed_paths)
            if hits:
                why.append("diff touches allowed_paths")
        if why:
            report.prs.append(
                {
                    "number": pr["number"],
                    "title": pr.get("title", ""),
                    "branch": (pr.get("head") or {}).get("ref", ""),
                    "why": why,
                    "paths": hits,
                }
            )
    if report.prs:
        listed = ", ".join(f"#{p['number']}" for p in report.prs)
        report.warnings.append(f"open PRs overlap this issue: {listed}")

    pin_rev = pin or pin_from_body(body) or DEFAULT_PIN
    report.citations = parse_citations(body)
    try:
        report.head = commit_of(repo_dir, head)
        report.pin = commit_of(repo_dir, pin_rev)
    except GitError as exc:
        raise GitError(f"cannot resolve the pin {pin_rev!r} or HEAD {head!r}: {exc}") from exc
    check_citations(report.citations, repo_dir, report.pin, report.head)
    for cite in report.citations:
        if cite.status == "vanished":
            report.reasons.append(f"{cite.ref} no longer exists ({cite.note})")
        elif cite.status == "moved":
            report.warnings.append(f"{cite.ref} moved")
        elif cite.status == "unresolved":
            report.warnings.append(f"{cite.ref} unresolved")
    return report


# --- output -----------------------------------------------------------------


def _line(value: int | None) -> str:
    return f"L{value}" if value is not None else "-"


def render(report: Report) -> str:
    out = [
        f"#{report.issue} {report.title}",
        f"state: {report.state}; labels: {', '.join(report.labels) or 'none'}",
    ]
    if report.open_blockers:
        listed = ", ".join(f"#{b['number']} {b['title']}" for b in report.open_blockers)
        out.append(f"blockers: OPEN {listed}")
    else:
        out.append(f"blockers: none open ({report.closed_blockers} closed)")
    if report.claim is None:
        out.append("claim: none live")
    else:
        mine = " (yours)" if report.claim_mine else ""
        out.append(f"claim: agent={report.claim['agent']} until={report.claim['until']}{mine}")
    if report.allowed_paths is None:
        out.append(f"allowed_paths: {report.spec_note}")
    else:
        out.append(f"allowed_paths: {', '.join(report.allowed_paths)}")
    if not report.prs:
        out.append("open PRs: none citing this issue or touching its allowed_paths")
    for pr in report.prs:
        paths = f" [{', '.join(pr['paths'])}]" if pr["paths"] else ""
        out.append(f"open PR #{pr['number']} ({pr['branch']}): {'; '.join(pr['why'])}{paths}")
    out.append(
        f"citations: {len(report.citations)} at pin {report.pin[:9]} -> HEAD {report.head[:9]}"
    )
    for cite in report.citations:
        drift = ""
        base = cite.pin_line if cite.pin_line is not None else cite.cited_line
        if base is not None and cite.head_line is not None:
            drift = f" ({cite.head_line - base:+d})"
        note = f"; {cite.note}" if cite.note else ""
        out.append(
            f"  {cite.status.upper():<10} {cite.ref}: cited {_line(cite.cited_line)}, "
            f"pin {_line(cite.pin_line)}, HEAD {_line(cite.head_line)}{drift}{note}"
        )
    for warning in report.warnings:
        out.append(f"warning: {warning}")
    if report.reasons:
        out.append("verdict: STOP (" + "; ".join(report.reasons) + ")")
    else:
        out.append("verdict: clear to start")
    return "\n".join(out)


def as_json(report: Report) -> str:
    record = asdict(report)
    record["citations"] = [{"ref": c.ref, **asdict(c)} for c in report.citations]
    record["ok"] = not report.reasons
    return json.dumps(record, indent=2)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="preflight.py",
        description="Check one issue's blockers, claim, overlapping PRs and cited functions.",
    )
    parser.add_argument("issue", type=int)
    parser.add_argument("--agent", help="your agent id: a live claim by this id is not a stop")
    parser.add_argument("--repo", default=DEFAULT_REPO, help="OWNER/REPO (default: %(default)s)")
    parser.add_argument("--pin", help="commit the body's line numbers refer to "
                        "(default: the body's 'main @ <sha>', else 680a563)")
    parser.add_argument("--head", default="HEAD", help="revision to compare with (default HEAD)")
    parser.add_argument("--repo-dir", type=Path, default=REPO_ROOT, help="git clone to read")
    parser.add_argument("--json", action="store_true", help="print one JSON object")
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
    args = _parser().parse_args(argv)
    if args.agent is not None and not claim.valid_agent_id(args.agent):
        print(f"bad agent id {args.agent!r}: letters, digits, '.', '_' or '-'", file=err)
        return EXIT_USAGE
    try:
        report = collect(
            args.issue,
            GitHub(args.repo, runner),
            args.repo_dir,
            args.agent,
            now or datetime.now(UTC),
            args.pin,
            args.head,
        )
    except claim.GhError as exc:
        print(f"gh api failed: {exc}", file=err)
        return EXIT_USAGE
    except GitError as exc:
        print(f"git: {exc}", file=err)
        return EXIT_USAGE
    print(as_json(report) if args.json else render(report), file=out)
    return EXIT_BLOCKED if report.reasons else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
