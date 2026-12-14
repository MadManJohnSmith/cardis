#!/usr/bin/env python3
"""Re-run a PR's declared commands in a clean worktree of its head (N-951, #957).

Reads the PR body's ``## Commands run and where`` and ``## Evidence files``
sections (split by ``scripts/agents/check_pr_body.py``, N-950, #956), checks
out the PR head in a throwaway ``git worktree``, re-runs the commands it is
allowed to run, and compares every evidence file (and any other tracked file
the re-run changed) byte for byte with the committed one.

The body is untrusted text, so nothing in it reaches a shell.  A command is
a code span (```...```) or a line of a fenced block, and it runs only when
it is one of these shapes, executed as an argument list with ``shell=False``:

* ``[PYTHONPATH=src] python [-I] [-B] <script> <args>`` where ``<script>`` has
  an entry in ``scripts/triage/checks.toml`` (a bare file name resolves to the
  one entry that ends with it) and ``<args>`` are that entry's own args, or
  drawn from ``--check``, ``--selftest``, ``--summary``, ``--jobs <int>`` and
  ``--corpus-root <placeholder>`` (only with ``--corpus-root DIR`` here, which
  replaces the placeholder);
* ``python scripts/triage/checks_registry.py run|list|missing``;
* ``[python -m] pytest`` with ``tests/...`` files or node ids, ``-k`` with a
  plain expression, and a few output flags (``-q``, ``-x``, ``-v``, ...);
  without a target, or with ``tests`` itself, it is the full suite, which is heavy;
* ``[python -m] ruff check`` with optional repo paths (no ``--fix``);
* ``[bash] scripts/check.sh`` (heavy).

Anything else -- shell syntax (``; | & $ ` < > ( ) { } * ? ! ~``), another
environment assignment, ``python -c``, an unregistered script, an unknown
flag, a ``<placeholder>`` -- is refused and named, never run.  Heavy commands
run only with ``--heavy``; run this script on the Build VM for those
(``cloud-build run -- 'python scripts/agents/verify_pr.py --pr N --heavy'``).
The allow-list is read from the PR head's ``checks.toml`` (a PR's own new
checker can be re-run); that adds no risk beyond the one this script exists
for, which is running the PR's code: run it where no credentials are kept.
A PR from a fork is refused.  Commands get a minimal environment (no tokens,
no ``CATPART_CORPUS``) with ``PYTHONPATH=<worktree>/src:<worktree>``.

Verdicts: ``reproduced`` (every declared command re-ran green and every
evidence file is byte-identical), ``differs`` (first differing line named),
``failed`` (a re-run command exited non-zero) and ``partial`` (nothing
differed, but some command was not re-run or an evidence path did not
resolve; the reasons are listed).

Usage::

    verify_pr.py --pr 1042 [--corpus-root DIR] [--heavy] [--json] [--post]
    verify_pr.py --body-file body.md --ref <sha> [--dry-run]

``--dry-run`` only classifies the commands and resolves the evidence paths.
``--post`` adds the one-line result as a PR comment (``gh api``); without it
the comment text is only printed.

Exit codes: 0 reproduced; 1 differs, failed or partial; 2 bad usage, a
``git``/``gh`` failure or a fork PR.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

from check_pr_body import split_sections  # noqa: E402 - sibling script, path set up above
from check_protected_paths import glob_regex  # noqa: E402

DEFAULT_REPO = "MadManJohnSmith/catpart-parser"
COMMANDS_SECTION = "commands run and where"
EVIDENCE_SECTION = "evidence files"
REGISTRY = "scripts/triage/checks.toml"
REGISTRY_SCRIPT = "scripts/triage/checks_registry.py"
REGISTRY_MODES = (["run"], ["list"], ["missing"])
GATE = "scripts/check.sh"

CORPUS = "@CORPUS@"  # stands for `--corpus-root <placeholder>` once parsed
SHELL_SYNTAX = frozenset(";|&$`<>(){}*?!~\\\n")
PYTHON = re.compile(r"(?:.*/)?python(?:3(?:\.\d+)?)?\Z")
PYTHON_FLAGS = frozenset({"-I", "-B"})
PYTHONPATH_OK = frozenset({"PYTHONPATH=src", "PYTHONPATH=src:.", "PYTHONPATH=.:src"})
ENV_ASSIGN = re.compile(r"[A-Za-z_]\w*=")
SCRIPT_FLAGS = frozenset({"--check", "--selftest", "--summary"})
PYTEST_FLAGS = frozenset({
    "-q", "-qq", "-x", "-v", "-vv", "-s", "-ra", "-rs", "-rA", "--no-header",
    "--tb=short", "--tb=line", "--tb=no", "--tb=long",
})
PYTEST_TARGET = re.compile(r"tests(?:/[\w.-]+)*(?:\.py)?(?:::[\w\[\].,-]+)*/?\Z")
PYTEST_K = re.compile(r"[\w\s\[\].-]+\Z")
RUFF_FLAGS = frozenset({"-q", "--quiet", "--no-cache"})
REPO_PATH = re.compile(r"(?:\.|[\w-][\w.-]*(?:/[\w.-]+)*/?)\Z")
PROGRAMS = frozenset({
    "python", "python3", "pytest", "ruff", "bash", "sh", "cargo", "cd", "uv",
    "cloud-build", "gh", "git", "wasm-pack", "npm", "npx", "node", "flock",
    "unshare", "make", "env", "sudo", "rm", "curl", "timeout",
})
SPAN = re.compile(r"(`+)(.+?)\1")
FENCE = re.compile(r"\s*(```|~~~)")
KEEP_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "USER")


class VerifyError(Exception):
    """A git or gh failure, or a PR this script refuses (exit 2)."""


Runner = Callable[[Sequence[str]], str]


def run_gh(args: Sequence[str]) -> str:
    proc = subprocess.run(["gh", *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise VerifyError(proc.stderr.strip() or f"gh {' '.join(args)} exited {proc.returncode}")
    return proc.stdout


def git(repo: Path, *args: str, binary: bool = False) -> str | bytes:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)
    if proc.returncode != 0:
        raise VerifyError(proc.stderr.decode(errors="replace").strip() or f"git {' '.join(args)} failed")
    return proc.stdout if binary else proc.stdout.decode()


# --------------------------------------------------------------------------- commands


@dataclass
class Command:
    text: str
    argv: list[str] | None = None  # None: refused
    kind: str = ""
    reason: str = ""  # why it is refused or skipped
    heavy: bool = False
    status: str = "pending"  # ok | fail | timeout | refused | skipped | dry-run
    exit_code: int | None = None
    seconds: float = 0.0
    tail: str = ""


def is_command(span: str) -> bool:
    """Whether a code span reads as a command (not a sha, a flag or a file name)."""
    words = span.split()
    while words and ENV_ASSIGN.match(words[0]):
        words.pop(0)
    if not words:
        return False
    first = words[0]
    if first.startswith("tests/"):
        return False  # a test file named in prose; pytest runs tests
    if first.endswith((".py", ".sh")):
        return True
    return PurePosixPath(first).name in PROGRAMS and (len(words) > 1 or first == "pytest")


def continue_command(command: str, flags: str) -> str | None:
    """A flags-only span after a script command repeats that command with them.

    A flag the command already has takes the new value (```--jobs 1``` after
    ``x.py --corpus-root D --jobs 4`` -> ``x.py --corpus-root D --jobs 1``);
    otherwise the flags replace the script's arguments (```--selftest``` after
    ``x.py --check`` -> ``x.py --selftest``).
    """
    words, new = command.split(), flags.split()
    script = next((i for i, word in enumerate(words) if word.endswith(".py")), None)
    if script is None:
        return None
    if new[0] in words[script + 1:]:
        i = words.index(new[0], script + 1)
        old_len = 2 if i + 1 < len(words) and not words[i + 1].startswith("-") else 1
        return " ".join([*words[:i], *new, *words[i + old_len:]])
    return " ".join([*words[: script + 1], *new])


def extract_commands(section: str) -> list[str]:
    """The commands a ``## Commands run and where`` section declares, in order, once each.

    A command is a code span whose first word is a program or a ``.py``/``.sh``
    path, or a line of a fenced block.  A span that is only flags (```--selftest```)
    after a script command on the same line repeats that script with them.
    """
    found: list[str] = []
    in_fence = False
    for line in section.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            if line.strip():
                found.append(line.strip())
            continue
        last: str | None = None
        for _, span in SPAN.findall(line):
            span = span.strip()
            if is_command(span):
                found.append(span)
                last = span
            elif span.startswith("--") and last and (repeat := continue_command(last, span)):
                found.append(repeat)
    return list(dict.fromkeys(found))


def load_registry(text: str) -> dict[str, list[str]]:
    """``checks.toml`` -> {script: args}."""
    return {entry["script"]: list(entry.get("args", [])) for entry in tomllib.loads(text).get("check", [])}


def _refuse(cmd: Command, reason: str) -> Command:
    cmd.argv, cmd.status, cmd.reason = None, "refused", reason
    return cmd


def classify(
    text: str,
    registry: dict[str, list[str]],
    *,
    corpus_root: Path | None = None,
    python: str = sys.executable,
) -> Command:
    """Map one declared command to an argument list, or refuse it with a reason."""
    cmd = Command(text=text)
    marked = re.sub(r"--corpus-root[ =]<[^<>]*>", f"--corpus-root {CORPUS}", text)
    if re.search(r"<[^<>]*>", marked):
        return _refuse(cmd, "has a <placeholder> this script cannot fill")
    bad = sorted({ch for ch in marked if ch in SHELL_SYNTAX})
    if bad:
        return _refuse(cmd, f"shell syntax {' '.join(repr(ch) for ch in bad)} is never run")
    try:
        words = shlex.split(marked)
    except ValueError as exc:
        return _refuse(cmd, f"cannot split: {exc}")

    while words and ENV_ASSIGN.match(words[0]):
        assign = words.pop(0)
        if assign not in PYTHONPATH_OK:
            return _refuse(cmd, f"environment assignment {assign!r} is not allow-listed")
    if not words:
        return _refuse(cmd, "empty command")

    head = words[0]
    if PYTHON.match(head):
        words.pop(0)
        flags: list[str] = []
        while words and words[0].startswith("-"):
            flag = words.pop(0)
            if flag in PYTHON_FLAGS:
                flags.append(flag)
            elif flag == "-m" and words:
                module = words.pop(0)
                if module == "pytest":
                    return _pytest(cmd, words, [python, *flags, "-m", "pytest"])
                if module == "ruff":
                    return _ruff(cmd, words, [python, "-m", "ruff"])
                return _refuse(cmd, f"python -m {module} is not allow-listed")
            else:
                return _refuse(cmd, f"python flag {flag!r} is not allow-listed")
        if not words:
            return _refuse(cmd, "python with no script")
        return _script(cmd, words[0], words[1:], [python, *flags], registry, corpus_root)
    if head == "pytest":
        return _pytest(cmd, words[1:], [python, "-m", "pytest"])
    if head == "ruff":
        return _ruff(cmd, words[1:], [python, "-m", "ruff"])
    if head in ("bash", "sh") and words[1:2] and words[1].removeprefix("./") == GATE:
        words = words[1:]
        head = words[0]
    if head.removeprefix("./") == GATE:
        if len(words) > 1:
            return _refuse(cmd, f"{GATE} takes no arguments here")
        cmd.argv, cmd.kind, cmd.heavy = ["bash", GATE], "gate", True
        return cmd
    if head.endswith(".py"):
        return _script(cmd, head, words[1:], [python], registry, corpus_root)
    return _refuse(cmd, f"program {head!r} is not allow-listed")


def _script(
    cmd: Command,
    path: str,
    args: list[str],
    prefix: list[str],
    registry: dict[str, list[str]],
    corpus_root: Path | None,
) -> Command:
    path = path.removeprefix("./")
    if "/" not in path:
        matches = [script for script in registry if PurePosixPath(script).name == path]
        if len(matches) != 1:
            return _refuse(cmd, f"script name {path!r} matches {len(matches)} entries of {REGISTRY}")
        path = matches[0]
    if path == REGISTRY_SCRIPT:
        if args not in REGISTRY_MODES:
            return _refuse(cmd, f"only {' / '.join(m[0] for m in REGISTRY_MODES)} of {path} is allow-listed")
        cmd.argv, cmd.kind = [*prefix, path, *args], "registry"
        return cmd
    if path not in registry:
        return _refuse(cmd, f"{path} has no entry in {REGISTRY}")
    if args != registry[path]:
        i = 0
        while i < len(args):
            arg = args[i]
            if arg in SCRIPT_FLAGS:
                i += 1
            elif arg == "--jobs" and i + 1 < len(args) and args[i + 1].isdigit():
                i += 2
            elif arg == "--corpus-root" and i + 1 < len(args) and args[i + 1] == CORPUS:
                if corpus_root is None:
                    return _refuse(cmd, "needs the Dev corpus (pass --corpus-root DIR)")
                args = [*args[: i + 1], str(corpus_root), *args[i + 2:]]
                i += 2
            else:
                return _refuse(cmd, f"argument {arg!r} is not allow-listed for {path}")
    cmd.argv, cmd.kind = [*prefix, path, *args], "script"
    return cmd


def _pytest(cmd: Command, args: list[str], prefix: list[str]) -> Command:
    targets = 0
    whole_suite = False
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in PYTEST_FLAGS:
            i += 1
        elif arg == "-k" and i + 1 < len(args) and PYTEST_K.match(args[i + 1]):
            i += 2
        elif PYTEST_TARGET.match(arg) and ".." not in arg:
            targets += 1
            whole_suite = whole_suite or arg.rstrip("/") == "tests"
            i += 1
        else:
            return _refuse(cmd, f"pytest argument {arg!r} is not allow-listed")
    cmd.argv, cmd.kind, cmd.heavy = [*prefix, *args], "pytest", targets == 0 or whole_suite
    return cmd


def _ruff(cmd: Command, args: list[str], prefix: list[str]) -> Command:
    if args[:1] != ["check"]:
        return _refuse(cmd, "only 'ruff check' is allow-listed")
    for arg in args[1:]:
        if arg not in RUFF_FLAGS and (arg.startswith("-") or not REPO_PATH.match(arg) or ".." in arg):
            return _refuse(cmd, f"ruff argument {arg!r} is not allow-listed")
    cmd.argv, cmd.kind = [*prefix, *args], "ruff"
    return cmd


# --------------------------------------------------------------------------- evidence


def _split_tokens(line: str) -> list[str]:
    """Split on whitespace and on commas outside braces."""
    tokens: list[str] = []
    word: list[str] = []
    depth = 0
    for ch in line:
        depth += (ch == "{") - (ch == "}")
        if ch.isspace() or (ch == "," and depth == 0):
            if word:
                tokens.append("".join(word))
            word = []
        else:
            word.append(ch)
    if word:
        tokens.append("".join(word))
    return tokens


def expand_braces(token: str) -> list[str]:
    """``a-{1..3}.csv`` -> three names; ``{x,y}.md`` -> two."""
    match = re.search(r"\{([^{}]*)\}", token)
    if not match:
        return [token]
    inner = match.group(1)
    rng = re.fullmatch(r"(\d+)\.\.(\d+)", inner)
    if rng:
        lo, hi = int(rng.group(1)), int(rng.group(2))
        width = len(rng.group(1)) if rng.group(1).startswith("0") else 0
        options = [str(n).zfill(width) for n in range(lo, hi + 1)]
    else:
        options = inner.split(",")
    head, tail = token[: match.start()], token[match.end():]
    return [name for option in options for name in expand_braces(head + option + tail)]


_LAST_NUMBER = re.compile(r"(.*?)(\d+)(\D*)\Z", re.S)


def expand_range(first: str, last: str) -> list[str]:
    """``x-1.csv .. x-5.csv`` -> x-1..x-5, when the two differ only in one number."""
    a, b = _LAST_NUMBER.fullmatch(first), _LAST_NUMBER.fullmatch(last)
    if not (a and b) or (a.group(1), a.group(3)) != (b.group(1), b.group(3)):
        return [first, last]
    lo, hi = int(a.group(2)), int(b.group(2))
    width = len(a.group(2)) if a.group(2).startswith("0") else 0
    return [f"{a.group(1)}{str(n).zfill(width)}{a.group(3)}" for n in range(lo, hi + 1)]


def _looks_like_path(token: str) -> bool:
    return "<" not in token and bool(re.search(r"[\w*}]\.[A-Za-z]{2,5}\Z", token))


def extract_evidence(section: str) -> list[str]:
    """Path patterns an ``## Evidence files`` section names, in order, once each.

    A bare file name takes the directory of the path before it on the same
    line; ``{1..4}`` and ``{a,b}`` expand; ``x-1.csv .. x-5.csv`` is a range.
    """
    found: list[str] = []
    for line in section.splitlines():
        directory = ""
        pending_range = False
        for raw in _split_tokens(line.replace("`", " ")):
            if raw in ("..", "…"):
                pending_range = bool(found)
                continue
            token = raw.strip("'\"()[];:").rstrip(".")
            if not _looks_like_path(token):
                pending_range = False
                continue
            if "/" in token:
                directory = str(PurePosixPath(token).parent)
            elif directory:
                token = f"{directory}/{token}"
            names = expand_braces(token)
            if pending_range and len(names) == 1:
                names = expand_range(found.pop(), names[0])
            found.extend(names)
            pending_range = False
    return list(dict.fromkeys(found))


def resolve_evidence(patterns: list[str], files: set[str]) -> tuple[list[str], list[str]]:
    """(resolved paths, unresolved patterns) against the files tracked at the head."""
    resolved: list[str] = []
    unresolved: list[str] = []
    for pattern in patterns:
        if "*" in pattern:
            regex = glob_regex(pattern)
            hits = sorted(path for path in files if regex.match(path))
        elif pattern in files:
            hits = [pattern]
        elif "/" not in pattern:
            hits = [path for path in files if PurePosixPath(path).name == pattern]
            hits = hits if len(hits) == 1 else []
        else:
            hits = []
        if hits:
            resolved.extend(hits)
        else:
            unresolved.append(pattern)
    return list(dict.fromkeys(resolved)), unresolved


@dataclass
class FileResult:
    path: str
    status: str  # identical | differs | deleted | not-compared (dry run)
    rewritten: bool = False
    line: int | None = None
    committed: str | None = None
    rerun: str | None = None


def first_difference(committed: bytes, rerun: bytes) -> tuple[int, str, str]:
    """(1-based line, committed line, re-run line) of the first differing line."""
    old = committed.decode("utf-8", errors="replace").splitlines(keepends=True)
    new = rerun.decode("utf-8", errors="replace").splitlines(keepends=True)
    for i in range(max(len(old), len(new))):
        a = old[i] if i < len(old) else "<end of file>"
        b = new[i] if i < len(new) else "<end of file>"
        if a != b:
            return i + 1, a.rstrip("\r\n")[:200], b.rstrip("\r\n")[:200]
    return len(old) + 1, "<end of file>", "<end of file>"


def compare(worktree: Path, sha: str, path: str, before_mtime: int | None) -> FileResult:
    committed = git(worktree, "cat-file", "blob", f"{sha}:{path}", binary=True)
    current = worktree / path
    if not current.is_file():
        return FileResult(path, "deleted", rewritten=True)
    rerun = current.read_bytes()
    rewritten = before_mtime is not None and current.stat().st_mtime_ns != before_mtime
    if rerun == committed:
        return FileResult(path, "identical", rewritten=rewritten)
    line, old, new = first_difference(committed, rerun)
    return FileResult(path, "differs", rewritten=True, line=line, committed=old, rerun=new)


# --------------------------------------------------------------------------- report


@dataclass
class Report:
    sha: str
    pr: int | None = None
    commands: list[Command] = field(default_factory=list)
    files: list[FileResult] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    verdict: str = ""
    reasons: list[str] = field(default_factory=list)

    def decide(self) -> None:
        ran = [c for c in self.commands if c.status in ("ok", "fail", "timeout")]
        failed = [c for c in ran if c.status != "ok"]
        differs = [f for f in self.files if f.status in ("differs", "deleted")]
        self.reasons = [f"not re-run: `{c.text}`: {c.reason}" for c in self.commands if c.status in ("refused", "skipped")]
        self.reasons += [f"evidence path did not resolve at the head: {p}" for p in self.unresolved]
        if not self.commands:
            self.reasons.append("the body declares no command in a code span")
        if failed:
            self.verdict = "failed"
        elif differs:
            self.verdict = "differs"
        elif any(c.status == "dry-run" for c in self.commands):
            self.verdict = "dry-run"
        elif self.reasons or not ran:
            self.verdict = "partial"
        else:
            self.verdict = "reproduced"

    def comment(self) -> str:
        """The one-line result posted on the PR."""
        sha = self.sha[:12]
        ran = sum(c.status == "ok" for c in self.commands)
        same = [f for f in self.files if f.status == "identical"]
        rewritten = sum(f.rewritten for f in same)
        if self.verdict == "failed":
            cmd = next(c for c in self.commands if c.status in ("fail", "timeout"))
            what = "timed out" if cmd.status == "timeout" else f"exited {cmd.exit_code}"
            return f"verify_pr at {sha}: failed: `{cmd.text}` {what}: {cmd.tail}"
        if self.verdict == "differs":
            first = next(f for f in self.files if f.status in ("differs", "deleted"))
            if first.status == "deleted":
                return f"verify_pr at {sha}: differs: `{first.path}` was deleted by the re-run"
            return (
                f"verify_pr at {sha}: differs: `{first.path}` line {first.line}: "
                f"committed `{first.committed}`, re-run `{first.rerun}`"
            )
        summary = (
            f"{ran} command(s) re-ran green; {len(same)} evidence file(s) byte-identical"
            f" ({rewritten} rewritten by the re-run)"
        )
        if self.verdict == "reproduced":
            return f"verify_pr at {sha}: reproduced: {summary}"
        return f"verify_pr at {sha}: {self.verdict}: {summary}; not reproduced because: " + "; ".join(self.reasons)

    def to_json(self) -> dict:
        data = asdict(self)
        data["comment"] = self.comment()
        return data


def print_report(report: Report) -> None:
    target = f"PR #{report.pr} " if report.pr else ""
    print(f"verify_pr: {target}head {report.sha[:12]}")
    print("commands:")
    for cmd in report.commands:
        line = f"  [{cmd.status}] {cmd.text}"
        if cmd.status in ("ok", "fail", "timeout"):
            line += f"  ({cmd.seconds:.1f}s, exit {cmd.exit_code})"
            if cmd.status != "ok" and cmd.tail:
                line += f": {cmd.tail}"
        elif cmd.reason:
            line += f"  -- {cmd.reason}"
        print(line)
    if not report.commands:
        print("  (none)")
    print("files:")
    for res in report.files:
        extra = " (rewritten by the re-run)" if res.rewritten and res.status == "identical" else ""
        if res.status == "differs":
            extra = f": line {res.line}: committed {res.committed!r}, re-run {res.rerun!r}"
        print(f"  [{res.status}] {res.path}{extra}")
    for pattern in report.unresolved:
        print(f"  [unresolved] {pattern}")
    if not report.files and not report.unresolved:
        print("  (none)")
    print(report.comment())


# --------------------------------------------------------------------------- running


def command_env(worktree: Path) -> dict[str, str]:
    env = {key: os.environ[key] for key in KEEP_ENV if key in os.environ}
    bindir = str(Path(sys.executable).parent)
    env["PATH"] = os.pathsep.join(filter(None, [bindir, env.get("PATH", "")]))
    env["PYTHONPATH"] = f"{worktree / 'src'}{os.pathsep}{worktree}"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_command(cmd: Command, worktree: Path, timeout: float) -> None:
    assert cmd.argv is not None
    start = time.monotonic()
    try:
        proc = subprocess.Popen(
            cmd.argv, cwd=worktree, env=command_env(worktree), shell=False,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, errors="replace", start_new_session=True,
        )
    except OSError as exc:
        cmd.status, cmd.exit_code, cmd.tail = "fail", None, str(exc)
        return
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        # The whole group, so no child of the command outlives it (and its worktree).
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        cmd.status, cmd.seconds = "timeout", time.monotonic() - start
        cmd.tail = f"no exit after {timeout:.0f}s"
        return
    cmd.seconds = time.monotonic() - start
    cmd.exit_code = proc.returncode
    cmd.status = "ok" if proc.returncode == 0 else "fail"
    lines = [line for line in (stdout + stderr).splitlines() if line.strip()]
    cmd.tail = lines[-1].strip()[:300] if lines else ""


def fetch_pr(number: int, repo: str, clone: Path, gh: Runner = run_gh) -> tuple[str, str]:
    """(body, head sha) of a same-repo PR, with the head fetched into ``clone``."""
    pull = json.loads(gh(["api", f"repos/{repo}/pulls/{number}"]))
    head_repo = ((pull.get("head") or {}).get("repo") or {}).get("full_name")
    base_repo = ((pull.get("base") or {}).get("repo") or {}).get("full_name")
    if not head_repo or head_repo != base_repo:
        raise VerifyError(f"PR #{number} comes from {head_repo or 'a deleted fork'}, not {base_repo}: refused")
    sha = pull["head"]["sha"]
    git(clone, "fetch", "--no-tags", "origin", f"refs/pull/{number}/head")
    git(clone, "cat-file", "-e", f"{sha}^{{commit}}")
    return pull.get("body") or "", sha


def verify(
    body: str,
    sha: str,
    clone: Path,
    *,
    pr: int | None = None,
    corpus_root: Path | None = None,
    heavy: bool = False,
    dry_run: bool = False,
    timeout: float = 1800.0,
    keep: bool = False,
) -> Report:
    sha = git(clone, "rev-parse", "--verify", f"{sha}^{{commit}}").strip()
    sections, _ = split_sections(body)
    report = Report(sha=sha, pr=pr)
    try:
        registry = load_registry(git(clone, "show", f"{sha}:{REGISTRY}"))
    except VerifyError:
        registry = {}
    for text in extract_commands(sections.get(COMMANDS_SECTION, "")):
        cmd = classify(text, registry, corpus_root=corpus_root)
        if cmd.argv is not None and cmd.heavy and not heavy:
            cmd.status, cmd.reason = "skipped", "heavy: pass --heavy (on the Build VM)"
        elif cmd.argv is not None and dry_run:
            cmd.status = "dry-run"
        report.commands.append(cmd)
    files = set(git(clone, "ls-tree", "-r", "--name-only", sha).splitlines())
    paths, report.unresolved = resolve_evidence(extract_evidence(sections.get(EVIDENCE_SECTION, "")), files)

    if dry_run:
        report.files = [FileResult(path, "not-compared") for path in paths]
        report.decide()
        return report

    tmp = Path(tempfile.mkdtemp(prefix="verify-pr-"))
    worktree = tmp / "head"
    git(clone, "worktree", "add", "--detach", str(worktree), sha)
    try:
        before = {p: (worktree / p).stat().st_mtime_ns for p in paths if (worktree / p).is_file()}
        for cmd in report.commands:
            if cmd.status == "pending":
                run_command(cmd, worktree, timeout)
        changed = [
            line[3:] for line in git(worktree, "status", "--porcelain", "--untracked-files=no").splitlines()
        ]
        for path in [*paths, *(p for p in changed if p not in paths)]:
            report.files.append(compare(worktree, sha, path, before.get(path)))
    finally:
        if keep:
            print(f"verify_pr: worktree kept at {worktree}", file=sys.stderr)
        else:
            subprocess.run(["git", "-C", str(clone), "worktree", "remove", "--force", str(worktree)],
                           capture_output=True, check=False)
            shutil.rmtree(tmp, ignore_errors=True)
    report.decide()
    return report


def main(argv: list[str] | None = None, gh: Runner = run_gh) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--pr", type=int, help="PR number (body and head through gh api)")
    source.add_argument("--body-file", type=Path, help="PR body file (with --ref)")
    parser.add_argument("--ref", help="commit to check out with --body-file")
    parser.add_argument("--repo", default=DEFAULT_REPO, help="GitHub owner/name (default %(default)s)")
    parser.add_argument("--clone", type=Path, default=REPO_ROOT, help="local clone (default: this checkout)")
    parser.add_argument("--corpus-root", type=Path, help="Dev corpus root for '--corpus-root <...>' commands")
    parser.add_argument("--heavy", action="store_true", help="also run scripts/check.sh and full-suite pytest")
    parser.add_argument("--dry-run", action="store_true", help="classify and resolve only; run nothing")
    parser.add_argument("--timeout", type=float, default=1800.0, help="seconds per command")
    parser.add_argument("--keep", action="store_true", help="keep the worktree")
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    parser.add_argument("--post", action="store_true", help="post the result as a PR comment (needs --pr)")
    args = parser.parse_args(argv)
    if args.body_file and not args.ref:
        parser.error("--body-file needs --ref")
    if args.post and not args.pr:
        parser.error("--post needs --pr")

    try:
        if args.pr:
            body, sha = fetch_pr(args.pr, args.repo, args.clone, gh)
        else:
            body, sha = args.body_file.read_text(encoding="utf-8"), args.ref
        report = verify(
            body, sha, args.clone, pr=args.pr, corpus_root=args.corpus_root, heavy=args.heavy,
            dry_run=args.dry_run, timeout=args.timeout, keep=args.keep,
        )
        if args.post and not args.dry_run:
            gh(["api", f"repos/{args.repo}/issues/{args.pr}/comments", "-f", f"body={report.comment()}"])
    except (VerifyError, OSError) as exc:
        print(f"verify_pr: error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report.to_json(), indent=2))
    else:
        print_report(report)
    return 0 if report.verdict == "reproduced" else 1


if __name__ == "__main__":
    sys.exit(main())
