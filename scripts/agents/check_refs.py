#!/usr/bin/env python3
"""Check the references in an issue, a PR body or a new note (N-930, #946).

Seven rules, each checked against the repo at one git ref (default `HEAD`):

- path: every backticked repo path exists (a file or a directory);
- symbol: every backticked `path::name` resolves to a definition in that
  file (`def`/`class` or an assignment in Python; `fn`/`struct`/`enum`/
  `trait`/`type`/`const`/`static`/`mod` in Rust; `function`/`class`/a
  method/`const`/`let`/`var` in JavaScript);
- line: every `(Lnnn)` right after a backticked name is within 5 lines of
  that name's definition (after a bare path: within the file's length);
- issue: every `#<n>` is an issue or a pull request of the repo (`gh api`);
- evidence: every `docs/evidence/...` path cited, backticked or not, exists;
- dyn: every `dyn-<n>` cited has a committed artefact, i.e. a path at the
  ref whose name carries `dyn-<n>` or `dyn<n>` (an evidence note, its data,
  a triage script or a test), or a `docs/evidence/` note whose title (its
  first `# ` line) names `dyn-<n>` first, as in `# ... (dyn-52, ...)`;
- rate (PR bodies only, N-942): every percentage on a line that names a
  baselined metric (`L1`, `L2`, `L3`, `exact`, `parity`) equals, at the
  precision it is printed with, the rate of one entry of
  `fitness/baselines.json` at the ref.  A line that carries `shadow:` and an
  `ab-*.csv` path is a shadow A/B figure, exempt with the rest of its
  paragraph.  L3 has no rate there: it is construct coverage, so any L3
  percentage is flagged unless it equals another baseline's.

Fenced code blocks and HTML comments are skipped.  A backticked token
counts as a repo path when its first segment is a top-level entry of the
repo or it ends in a known file extension; a bare file name (no `/`) is
found by its base name anywhere in the repo.  Globs and placeholders
(`*`, `<n>`, `…`) are skipped.

Usage:
    check_refs.py [--ref <sha>] [--rates] <file-or-->...   # `-` reads stdin
    check_refs.py --event "$GITHUB_EVENT_PATH" --notes-added-since HEAD^1

Exit 0 when nothing is found, 1 when something is (one line each), 2 on a
usage error.  `--report-only` reports findings but exits 0; CI passes it
until the owner sets `REFS_BLOCKING` in `.github/workflows/pr-body.yml`.
Standard library only, so CI needs no install.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from pathlib import Path

from check_pr_body import body_from_event

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPO = "MadManJohnSmith/cardis"
LINE_SLACK = 5
EXTENSIONS = frozenset(
    "py pyi rs md csv json jsonl toml yml yaml txt sh js mjs ts html css lock cfg ini svg wasm".split()
)
# A bare file name (no `/`) is checked only for these: data and output names
# (`s6.csv`) are usually local files, not repo paths.
BARE_EXTENSIONS = frozenset("py pyi rs md toml yml yaml sh js mjs ts".split())

_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_CODE_SPAN = re.compile(r"(`+)(.+?)\1")
_SKIP_CHARS = re.compile(r"[\s*?<>{}\[\]…|=(),;:'\"$~]|\.\.\.")
_LINE_SUFFIX = re.compile(r"(?::\d+(?:[-–]\d+)?|#L\d+(?:-L?\d+)?)$")
_EXT = re.compile(r"\.([A-Za-z0-9]{1,5})$")
_LINE_AFTER = re.compile(r"\s*\(L(\d+)")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ISSUE = re.compile(r"(?<![\w&#/])#(\d+)\b")
_EVIDENCE = re.compile(r"(?<![\w./-])docs/evidence/[A-Za-z0-9_./-]*")
_DYN = re.compile(r"(?<![\w-])dyn-(\d+)\b")
_DYN_IN_PATH = re.compile(r"dyn-?(\d+)(?!\d)")
BASELINES_PATH = "fitness/baselines.json"
_RATE = re.compile(r"(?<![\w.,])(\d+(?:\.\d+)?)\s?%")
_METRIC = re.compile(r"(?<![\w-])(?:L[123]|(?i:exact|parity))(?![\w-])")
_SHADOW = re.compile(r"(?i)\bshadow:")
_AB_CSV = re.compile(r"(?<![\w-])ab-[A-Za-z0-9_.-]*\.csv\b")


@dataclass(frozen=True)
class Baseline:
    """One locked figure of `fitness/baselines.json` that has a rate."""

    id: str
    count: int
    total: int

    def matches(self, printed: str) -> bool:
        """True when `printed` (`92.7`, `92.69`) is this rate at its precision."""
        decimals = len(printed.partition(".")[2])
        rate = (Decimal(100 * self.count) / Decimal(self.total)).quantize(
            Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP
        )
        return rate == Decimal(printed)


def load_baselines(repo: Repo) -> list[Baseline] | None:
    """The baselines with a rate at the repo's ref; None when the file is absent."""
    lines = repo.lines(BASELINES_PATH)
    if not lines:
        return None
    doc = json.loads("\n".join(lines))
    return [
        Baseline(b["id"], int(b["count"]), int(b["total"]))
        for b in doc["baselines"]
        if b.get("pct") is not None
    ]


@dataclass(frozen=True)
class Finding:
    rule: str
    line: int
    message: str


class Repo:
    """Read-only view of the repo tree at one ref, through `git`."""

    def __init__(self, ref: str = "HEAD", root: Path = ROOT) -> None:
        self.ref = ref
        self.root = root
        out = self._git("ls-tree", "-r", "--name-only", "-z", ref)
        self.files = frozenset(p for p in out.split("\0") if p)
        self.dirs = frozenset(str(parent) for f in self.files for parent in Path(f).parents if str(parent) != ".")
        self.top = frozenset(p.split("/", 1)[0] for p in self.files)
        self.by_name: dict[str, list[str]] = {}
        for f in sorted(self.files):
            self.by_name.setdefault(f.rsplit("/", 1)[-1], []).append(f)
        self.dyn_ids = frozenset(int(m) for f in self.files for m in _DYN_IN_PATH.findall(f)) | self._titled_dyn_ids()

    def _git(self, *args: str) -> str:
        proc = subprocess.run(
            ["git", "-C", str(self.root), *args], capture_output=True, text=True, check=False
        )
        if proc.returncode != 0:
            raise SystemExit(f"check_refs: git {' '.join(args[:2])} failed: {proc.stderr.strip()}")
        return proc.stdout

    def _titled_dyn_ids(self) -> set[int]:
        """The dyn id a docs/evidence note's title names first (`# ... (dyn-52, ...)`)."""
        proc = subprocess.run(
            ["git", "-C", str(self.root), "grep", "-n", "-E", "^# ", self.ref, "--", "docs/evidence/*.md"],
            capture_output=True, text=True, check=False,
        )
        ids, titled = set(), set()
        for row in proc.stdout.splitlines():
            _, path, _, title = row.split(":", 3)
            if path in titled:
                continue
            titled.add(path)
            m = _DYN.search(title)
            if m:
                ids.add(int(m.group(1)))
        return ids

    def exists(self, path: str) -> bool:
        path = path.rstrip("/")
        return path in self.files or path in self.dirs

    def lines(self, path: str) -> list[str]:
        return _read(self.root, self.ref, path)

    def grep_definitions(self, name: str) -> list[tuple[str, int]]:
        """(path, line) of every definition of `name` in .py/.rs/.js files."""
        hits = []
        for pattern, globs in (
            (_py_def(name).pattern, ("*.py", "*.pyi")),
            (_rs_def(name).pattern, ("*.rs",)),
            (_js_def(name).pattern, ("*.js", "*.mjs", "*.ts")),
        ):
            proc = subprocess.run(
                ["git", "-C", str(self.root), "grep", "-n", "-P", pattern, self.ref, "--", *globs],
                capture_output=True, text=True, check=False,
            )
            for row in proc.stdout.splitlines():
                _, path, num, _ = row.split(":", 3)
                hits.append((path, int(num)))
        return hits


@cache
def _read(root: Path, ref: str, path: str) -> list[str]:
    proc = subprocess.run(
        ["git", "-C", str(root), "show", f"{ref}:{path}"], capture_output=True, text=True, check=False
    )
    return proc.stdout.splitlines() if proc.returncode == 0 else []


def _py_def(name: str) -> re.Pattern[str]:
    n = re.escape(name)
    return re.compile(rf"^\s*(?:(?:async\s+)?def\s+{n}\b|class\s+{n}\b|{n}\s*(?::[^=]*)?=(?!=))")


def _rs_def(name: str) -> re.Pattern[str]:
    n = re.escape(name)
    return re.compile(
        rf"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:(?:const|async|unsafe|extern\s+\"[^\"]*\")\s+)*"
        rf"(?:fn|struct|enum|trait|type|const|static|mod|union)\s+{n}\b"
    )


def _js_def(name: str) -> re.Pattern[str]:
    n = re.escape(name)
    return re.compile(
        rf"^\s*(?:export\s+)?(?:(?:async\s+)?function\*?\s+{n}\b|class\s+{n}\b|(?:const|let|var)\s+{n}\b"
        rf"|(?:static\s+)?(?:async\s+)?{n}\s*\([^)]*\)\s*\{{)"
    )


def definitions(lines: list[str], path: str, name: str) -> list[int]:
    """1-based line numbers where `name` is defined in the file `path`."""
    ext = path.rsplit(".", 1)[-1]
    pattern = {"py": _py_def, "pyi": _py_def, "rs": _rs_def, "js": _js_def, "mjs": _js_def, "ts": _js_def}.get(ext)
    if pattern is None:
        return []
    regex = pattern(name)
    return [i for i, line in enumerate(lines, 1) if regex.search(line)]


def visible_lines(text: str) -> list[tuple[int, str]]:
    """(line number, text) of every line outside fences, comments removed.

    Fences follow CommonMark: a closing fence repeats the opening character at
    least as many times and carries no info string, and a line such as
    ```` ```x``` is ```` opens none.  A `<!--` inside a code span or a fence is
    literal text.  Anything wrongly skipped here goes unchecked.
    """
    lines = text.replace("\r\n", "\n").split("\n")
    last_close = max((i for i, line in enumerate(lines) if "-->" in line), default=-1)
    out, fence, comment = [], None, False
    for index, line in enumerate(lines):
        if fence is not None:
            m = _FENCE.match(line)
            if m and m.group(1).startswith(fence) and not m.group(2).strip():
                fence = None
            continue
        line, comment = _strip_comments(line, comment, index < last_close)
        m = _FENCE.match(line)
        if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            fence = m.group(1)
            continue
        out.append((index + 1, line))
    return out


def _strip_comments(line: str, comment: bool, closes_later: bool) -> tuple[str, bool]:
    """`line` without its HTML comments, and whether one is still open.

    A `<!--` that nothing ever closes stays text, so it hides nothing.
    """
    kept, pos = [], 0
    while True:
        if comment:
            end = line.find("-->", pos)
            if end < 0:
                return "".join(kept), True
            pos, comment = end + 3, False
        rest = line[pos:]
        spans = [m.span() for m in _CODE_SPAN.finditer(rest)]
        start = rest.find("<!--")
        while start >= 0 and any(a < start < b for a, b in spans):
            start = rest.find("<!--", start + 4)
        if start < 0 or ("-->" not in rest[start + 4 :] and not closes_later):
            return "".join(kept) + rest, False
        kept.append(rest[:start])
        pos, comment = pos + start + 4, True


@dataclass(frozen=True)
class Token:
    """A backticked token read as a repo path, possibly with `::names`."""

    path: str
    names: tuple[str, ...]


def parse_token(text: str, repo: Repo) -> Token | None:
    """The token as a repo path, or None when it does not look like one."""
    raw = text.strip()
    if "://" in raw or raw.startswith("/"):
        return None
    path, _, rest = raw.partition("::")
    names = tuple(n for part in rest.split("::") for n in part.split(".") if n) if rest else ()
    path = _LINE_SUFFIX.sub("", path.removeprefix("./"))
    if not path or _SKIP_CHARS.search(path) or any(not _IDENT.fullmatch(n) for n in names):
        return None
    ext = _EXT.search(path.rstrip("/"))
    known_ext = bool(ext) and ext.group(1).lower() in EXTENSIONS
    first = path.split("/", 1)[0]
    if first.startswith(".") and first not in repo.top:
        return None  # `.runtime/...`, `.venv/...`: untracked local directories
    if "/" in path.rstrip("/"):
        if first in repo.top or known_ext:
            return Token(path, names)
        return None
    bare_ext = bool(ext) and ext.group(1).lower() in BARE_EXTENSIONS
    if bare_ext or (known_ext and names) or (path.rstrip("/") in repo.top and (path.endswith("/") or names)):
        return Token(path, names)
    return None


def resolve(token: Token, repo: Repo, base_dir: str | None = None) -> list[str]:
    """Repo files (or a directory) the token's path names; empty if none.

    A path is read from the repo root, then (for a repo file such as a new
    note) relative to that file's directory; a bare name also by base name.
    """
    path = token.path
    for candidate in (path, f"{base_dir}/{path}" if base_dir else None):
        if candidate and repo.exists(candidate):
            return [candidate.rstrip("/")]
    if "/" not in path.rstrip("/"):
        return repo.by_name.get(path, [])
    return []


def _near(lines: list[int], target: int) -> bool:
    return any(abs(n - target) <= LINE_SLACK for n in lines)


def check_text(
    text: str,
    repo: Repo,
    issue_exists: Callable[[int], bool | None] | None = None,
    base_dir: str | None = None,
    baselines: list[Baseline] | None = None,
) -> tuple[list[Finding], list[str]]:
    """Findings in `text`, and notes about what could not be checked.

    `issue_exists(n)` answers True/False/None (unknown) for `#n`; None skips
    the issue rule.  `base_dir` is the repo directory of the checked file.
    `baselines` turns the rate rule on (PR bodies); None skips it.
    """
    findings: list[Finding] = []
    notes: list[str] = []
    seen: set[tuple[str, str]] = set()

    def report(rule: str, line: int, key: str, message: str) -> None:
        if (rule, key) not in seen:
            seen.add((rule, key))
            findings.append(Finding(rule, line, message))

    context: str | None = None  # last existing backticked file in this paragraph
    shadow = False  # this paragraph carries a `shadow:` label with an ab-*.csv path
    issues: dict[int, int] = {}
    for num, line in visible_lines(text):
        if not line.strip():
            context = None
            shadow = False
        if baselines is not None:
            shadow = shadow or bool(_SHADOW.search(line) and _AB_CSV.search(line))
            if not shadow and _METRIC.search(line):
                for m in _RATE.finditer(line):
                    printed = m.group(1)
                    if not any(b.matches(printed) for b in baselines):
                        report("rate", num, printed,
                               f"{printed}% matches no rate in {BASELINES_PATH}; quote a baseline, "
                               "or label an A/B figure `shadow:` with its ab-*.csv path")
        for m in _CODE_SPAN.finditer(line):
            span = m.group(2)
            line_ref = _LINE_AFTER.match(line, m.end())
            token = parse_token(span, repo)
            if token is not None:
                rule = "evidence" if token.path.startswith("docs/evidence/") else "path"
                targets = resolve(token, repo, base_dir)
                if not targets:
                    hint = repo.by_name.get(token.path.rstrip("/").rsplit("/", 1)[-1], [])[:3]
                    extra = f" (same name at: {', '.join(hint)})" if hint else ""
                    report(rule, num, token.path, f"`{token.path}` does not exist at {repo.ref}{extra}")
                    continue
                files = [t for t in targets if t in repo.files]
                if len(files) == 1 and not token.names:
                    context = files[0]
                if token.names:
                    check_symbol(token, files, repo, num, line_ref, report)
                elif line_ref and len(files) == 1:
                    count = len(repo.lines(files[0]))
                    target = int(line_ref.group(1))
                    if target > count:
                        report("line", num, f"{span}:{target}",
                               f"`{token.path}` (L{target}) is past the end of the file ({count} lines)")
                continue
            if line_ref:
                name = definition_name(span)
                if name:
                    check_bare_line(name, int(line_ref.group(1)), context, repo, num, report)
        for m in _ISSUE.finditer(_CODE_SPAN.sub("", line)):
            issues.setdefault(int(m.group(1)), num)
        for m in _EVIDENCE.finditer(line):
            path = m.group(0).rstrip(".")
            if "..." in m.group(0) or line[m.end():m.end() + 1] in ("*", "<", "…", "{", "["):
                continue
            if not repo.exists(path):
                report("evidence", num, path, f"`{path}` does not exist at {repo.ref}")
        for m in _DYN.finditer(line):
            if int(m.group(1)) not in repo.dyn_ids:
                report("dyn", num, str(int(m.group(1))),
                       f"dyn-{m.group(1)} has no committed artefact at {repo.ref} (no path names it)")

    if issue_exists is None and issues:
        notes.append(f"#<n> not checked ({len(issues)} cited): GitHub lookups disabled")
    elif issue_exists is not None:
        for number, num in sorted(issues.items()):
            found = issue_exists(number)
            if found is None:
                notes.append(f"#{number} not checked: GitHub lookup failed")
            elif not found:
                report("issue", num, str(number), f"#{number} is not an issue or PR of the repo")
    findings.sort(key=lambda f: (f.line, f.rule))
    return findings, notes


def definition_name(span: str) -> str | None:
    """The name a backticked span defines, or None for a call or prose."""
    span = span.strip()
    if "(" in span:
        return None
    head = re.split(r"\s*(?::[^=]*)?=\s*", span, maxsplit=1)[0] if "=" in span else span
    head = head.split("::")[-1].split(".")[-1]
    return head if _IDENT.fullmatch(head) else None


def check_symbol(token, files, repo, num, line_ref, report) -> None:
    checkable = [f for f in files if f.rsplit(".", 1)[-1] in ("py", "pyi", "rs", "js", "mjs", "ts")]
    if not checkable:
        return
    label = f"{token.path}::{'.'.join(token.names)}"
    hits: list[int] = []
    for name in token.names:
        per_file = {f: definitions(repo.lines(f), f, name) for f in checkable}
        if not any(per_file.values()):
            report("symbol", num, label, f"`{label}`: no definition of `{name}` in {', '.join(checkable)}")
            return
        hits = [n for lines in per_file.values() for n in lines]
    if line_ref:
        target = int(line_ref.group(1))
        if not _near(hits, target):
            report("line", num, f"{label}:{target}",
                   f"`{label}` (L{target}): defined at L{', L'.join(map(str, hits[:3]))}, "
                   f"more than {LINE_SLACK} lines away")


def check_bare_line(name, target, context, repo, num, report) -> None:
    if context:
        here = definitions(repo.lines(context), context, name)
        if _near(here, target):
            return
    hits = repo.grep_definitions(name)
    if any(_near([n], target) for _, n in hits):
        return
    where = f" in `{context}`" if context else ""
    if not hits:
        report("line", num, f"{name}:{target}", f"`{name}` (L{target}): no definition of `{name}` found{where}")
    else:
        sample = ", ".join(f"{p}:{n}" for p, n in hits[:3])
        report("line", num, f"{name}:{target}",
               f"`{name}` (L{target}): no definition within {LINE_SLACK} lines{where}; defined at {sample}")


def gh_issue_exists(repo: str) -> Callable[[int], bool | None]:
    """`#n` lookup through `gh api`: True, False (404/410) or None (unknown)."""
    gh = shutil.which("gh")

    @cache
    def lookup(number: int) -> bool | None:
        if gh is None:
            return None
        proc = subprocess.run(
            [gh, "api", f"repos/{repo}/issues/{number}", "--jq", ".number"],
            capture_output=True, text=True, check=False,
        )
        if proc.returncode == 0:
            return True
        if re.search(r"HTTP 4(?:04|10)\b", proc.stderr):
            return False
        return None

    return lookup


def added_notes(base: str, ref: str, root: Path = ROOT) -> list[str]:
    proc = subprocess.run(
        ["git", "-C", str(root), "diff", "--name-only", "-z", "--diff-filter=A", base, ref, "--", "docs/evidence/"],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise SystemExit(f"check_refs: git diff {base} {ref} failed: {proc.stderr.strip()}")
    return sorted(p for p in proc.stdout.split("\0") if p.endswith(".md"))


def sources(args: argparse.Namespace, repo: Repo) -> Iterable[tuple[str, str, str | None, bool]]:
    """(label, text, repo path or None, is a PR body) for each input."""
    if args.event:
        yield "PR body", body_from_event(args.event), None, True
    for name in args.files:
        if name == "-":
            yield "stdin", sys.stdin.read(), None, args.rates
        else:
            file = Path(name).resolve()
            inside = file.is_relative_to(repo.root)
            rel = file.relative_to(repo.root).as_posix() if inside else None
            yield name, file.read_text(encoding="utf-8"), rel, args.rates
    if args.notes_added_since:
        for path in added_notes(args.notes_added_since, repo.ref, repo.root):
            yield path, "\n".join(repo.lines(path)), path, False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("files", nargs="*", help="files to check; '-' reads stdin")
    parser.add_argument("--ref", default="HEAD", help="git ref the repo is checked at (default HEAD)")
    parser.add_argument("--root", type=Path, default=ROOT, help="repo checkout (default: this script's repo)")
    parser.add_argument("--event", help="GitHub pull_request event JSON: check the PR body")
    parser.add_argument("--notes-added-since", metavar="BASE",
                        help="also check docs/evidence/*.md files added between BASE and --ref")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO),
                        help="owner/name for #<n> lookups")
    parser.add_argument("--no-github", action="store_true", help="do not look up #<n> on GitHub")
    parser.add_argument("--report-only", action="store_true", help="report findings but exit 0")
    parser.add_argument("--rates", action="store_true",
                        help=f"read the files/stdin as PR bodies: also check rates against {BASELINES_PATH}")
    parser.add_argument("--github-annotations", action="store_true",
                        help="also print ::warning/::error workflow commands")
    args = parser.parse_args(argv)
    if not (args.files or args.event or args.notes_added_since):
        parser.error("give a file, '-', --event or --notes-added-since")

    repo = Repo(args.ref, args.root.resolve())
    lookup = None if args.no_github else gh_issue_exists(args.repo)
    blocking = not args.report_only
    baselines = load_baselines(repo)
    total = 0
    labels = []
    for label, text, path, pr_body in sources(args, repo):
        labels.append(label)
        base_dir = str(Path(path).parent) if path else None
        findings, notes = check_text(text, repo, lookup, base_dir, baselines if pr_body else None)
        if pr_body and baselines is None:
            notes.append(f"rates not checked: no {BASELINES_PATH} at {repo.ref}")
        total += len(findings)
        for f in findings:
            print(f"{label}:{f.line}: [{f.rule}] {f.message}")
            if args.github_annotations:
                level = "error" if blocking else "warning"
                where = f"file={path},line={f.line}," if path else ""
                print(f"::{level} {where}title=check_refs {f.rule}::{label}:{f.line}: {f.message}")
        for note in notes:
            print(f"{label}: note: {note}")
    status = "OK" if total == 0 else f"{total} finding(s)"
    mode = "" if blocking else " (report-only)"
    checked = ", ".join(labels) if len(labels) <= 5 else f"{len(labels)} inputs"
    print(f"check_refs: {status} at {args.ref}{mode}; checked: {checked or 'nothing'}")
    return 1 if total and blocking else 0


if __name__ == "__main__":
    sys.exit(main())
