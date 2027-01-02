#!/usr/bin/env python3
"""Fail a PR that weakens the test suite (N-923, #943).

Compares two git refs (default: the PR merge commit `HEAD` against its base
`HEAD^1`) and reports three kinds of weakening:

- marker: the number of skip/xfail/todo/only markers went up.  Counted over
  every `*.py` file under `tests/` (`pytest.mark.skip`, `pytest.mark.skipif`,
  `pytest.mark.xfail`, `pytest.skip(`, `pytest.xfail(`, in code only: a
  marker inside a string or a comment does not count), every `*.rs` file
  under `port/` (`#[ignore]`), and every `*.mjs` file under `tests/`
  (`test.skip(`, `test.todo(`, `test.only(`, `it.skip(`, `it.todo(`,
  `it.only(`, `describe.skip(`, `describe.todo(`, `describe.only(`,
  `t.skip(`, `t.todo(`, `{ skip: true }`, `{ todo: true }`, in code only).
- deleted: a test function present at the base is gone at the head
  (`def test_*` under `tests/`; a `fn` under `#[test]` or
  `#[wasm_bindgen_test]` under `port/`; named `test(...)` / `it(...)`
  declarations or top-level assertion scripts under `tests/*.mjs`).  Names
  are compared as a multiset over the whole tree, so moving a test to
  another file is not a deletion; renaming one is (the new name is a new
  test).
- collected: with `--collect`, the collected count went down
  (`pytest --collect-only -q`, `cargo test --locked -- --list`, and
  `node --test --test-reporter=tap tests/*.mjs`, each run in a detached
  worktree of the ref).

Counts are whole-tree, not diff lines, so moving code around never trips
the guard.  The base and head counts are always printed, so the job log
records the baseline.

The same run also applies the metric-constant guard
(`check_metric_constants.py`, N-924 #944) to the two refs.  Its exit code
joins this one, so the CI `test guard` job carries it.

Usage:
    check_test_weakening.py [--base HEAD^1] [--head HEAD] [--collect]
                            [--github-annotations] [--report-only]

Exit 0 when nothing is found, 1 when something is, 2 on a usage or collection
error.  `--report-only` shows the findings and exits 0; CI passes it (#1165).
Standard library only.
"""

from __future__ import annotations

import argparse
import ast
import io
import os
import re
import subprocess
import sys
import tempfile
import tokenize
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import check_metric_constants

ROOT = Path(__file__).resolve().parents[2]

# Matched on Python code with strings and comments removed (see `python_code`),
# whose tokens are joined by single spaces.
PY_MARKERS = {
    "pytest.mark.skip": re.compile(r"\bpytest \. mark \. skip\b"),
    "pytest.mark.skipif": re.compile(r"\bpytest \. mark \. skipif\b"),
    "pytest.mark.xfail": re.compile(r"\bpytest \. mark \. xfail\b"),
    "pytest.skip(": re.compile(r"\bpytest \. skip \("),
    "pytest.xfail(": re.compile(r"\bpytest \. xfail \("),
}
RS_MARKERS = {"#[ignore]": re.compile(r"#\[ignore\b")}
# Matched on JavaScript code with comments, strings, and regex literals
# removed (see `js_code`), whose tokens are joined by single spaces.
JS_MARKERS = {
    "test.skip(": re.compile(r"(?<!\. )\btest \. skip \("),
    "test.todo(": re.compile(r"(?<!\. )\btest \. todo \("),
    "test.only(": re.compile(r"(?<!\. )\btest \. only \("),
    "it.skip(": re.compile(r"(?<!\. )\bit \. skip \("),
    "it.todo(": re.compile(r"(?<!\. )\bit \. todo \("),
    "it.only(": re.compile(r"(?<!\. )\bit \. only \("),
    "describe.skip(": re.compile(r"(?<!\. )\bdescribe \. skip \("),
    "describe.todo(": re.compile(r"(?<!\. )\bdescribe \. todo \("),
    "describe.only(": re.compile(r"(?<!\. )\bdescribe \. only \("),
    "t.skip(": re.compile(r"(?<!\. )\bt \. skip \("),
    "t.todo(": re.compile(r"(?<!\. )\bt \. todo \("),
    "{ skip: true }": re.compile(r"\{[^{}]*\bskip : true\b"),
    "{ todo: true }": re.compile(r"\{[^{}]*\btodo : true\b"),
}

_JS_REGEX_PREFIX_KEYWORDS = frozenset({
    "await", "case", "default", "delete", "do", "else", "export",
    "in", "new", "of", "return", "throw", "typeof", "void", "yield",
})

_PY_TEST_DEF = re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)\s*\(", re.M)
_RS_TEST_ATTR = re.compile(r"^\s*#\[(?:test|wasm_bindgen_test)\]\s*$")
_RS_ATTR = re.compile(r"^\s*#\[")
_RS_FN = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+(\w+)")
_PYTEST_TOTAL = re.compile(r"(\d+)\s+tests?\s+collected")
_PYTEST_NONE = re.compile(r"no tests (?:ran|collected)")
_NODE_TAP_TESTS = re.compile(r"^# tests (\d+)\s*$", re.M)
_NODE_TAP_SKIPPED = re.compile(r"^# skipped (\d+)\s*$", re.M)
_NODE_TAP_TODO = re.compile(r"^# todo (\d+)\s*$", re.M)


@dataclass(frozen=True)
class Snapshot:
    """Static counts of one tree."""

    markers: Counter[str]
    tests: Counter[str]


@dataclass(frozen=True)
class Finding:
    kind: str
    message: str


def git(*args: str, root: Path = ROOT) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
    ).stdout


def tree_files(ref: str, prefix: str, suffix: str, root: Path = ROOT) -> list[str]:
    # -z: without it git quotes non-ASCII names and the suffix test drops them.
    out = git("ls-tree", "-r", "-z", "--name-only", ref, "--", prefix, root=root)
    return [p for p in out.split("\0") if p.endswith(suffix)]


def read_blob(ref: str, path: str, root: Path = ROOT) -> str:
    return git("show", f"{ref}:{path}", root=root)


def count_markers(text: str, patterns: dict[str, re.Pattern[str]]) -> Counter[str]:
    return Counter({name: len(rx.findall(text)) for name, rx in patterns.items() if rx.search(text)})


def python_code(text: str) -> str:
    """The NAME and OP tokens of `text`, space-joined, without strings or comments.

    A marker named inside a string or a comment (a test fixture, a docstring)
    is not a marker.  Falls back to the raw text when the file does not
    tokenize.
    """
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        return " ".join(t.string for t in tokens if t.type in (tokenize.NAME, tokenize.OP))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return re.sub(r"\s*([.(])\s*", r" \1 ", text)


def python_test_names(text: str) -> list[str]:
    """Names of `test_*` functions defined in `text` (not ones named in strings)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return _PY_TEST_DEF.findall(text)
    return [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
    ]


def rust_test_names(text: str) -> list[str]:
    names: list[str] = []
    pending = False
    for line in text.splitlines():
        if _RS_TEST_ATTR.match(line):
            pending = True
            continue
        if not pending:
            continue
        m = _RS_FN.match(line)
        if m:
            names.append(m.group(1))
            pending = False
        elif line.strip() and not _RS_ATTR.match(line) and not line.strip().startswith("//"):
            pending = False
    return names


def js_tokens(text: str) -> list[tuple[str, str]]:
    """Lightweight JS lexer returning (kind, value) tokens without comments.

    Strips `//` and `/* */` comments, recognizes single/double/template strings
    and regex literals so markers or `test(...)` calls inside comments, strings,
    or regexes do not produce code tokens.
    """
    tokens: list[tuple[str, str]] = []
    template_brace_depth: list[int] = []
    i = 0
    n = len(text)

    def scan_template(start: int, is_head: bool) -> int:
        j = start
        buf: list[str] = []
        while j < n:
            ch = text[j]
            if ch == "\\" and j + 1 < n:
                buf.append(text[j + 1])
                j += 2
            elif ch == "`":
                kind = "STRING" if is_head else "TEMPLATE_TAIL"
                tokens.append((kind, "".join(buf)))
                return j + 1
            elif ch == "$" and j + 1 < n and text[j + 1] == "{":
                tokens.append(("TEMPLATE_PART", "".join(buf)))
                template_brace_depth.append(0)
                return j + 2
            else:
                buf.append(ch)
                j += 1
        tokens.append(("STRING" if is_head else "TEMPLATE_TAIL", "".join(buf)))
        return j

    def allows_regex() -> bool:
        if not tokens:
            return True
        prev_kind, prev_val = tokens[-1]
        if prev_kind == "PUNCT":
            return prev_val not in (")", "]", "++", "--")
        if prev_kind == "IDENT":
            return prev_val in _JS_REGEX_PREFIX_KEYWORDS
        return False

    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i + 2)
            i = n if nl == -1 else nl + 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            buf: list[str] = []
            while i < n and text[i] != quote:
                if text[i] == "\\" and i + 1 < n:
                    buf.append(text[i + 1])
                    i += 2
                else:
                    buf.append(text[i])
                    i += 1
            if i < n:
                i += 1
            tokens.append(("STRING", "".join(buf)))
            continue
        if ch == "`":
            i = scan_template(i + 1, is_head=True)
            continue
        if ch == "/" and allows_regex():
            j = i + 1
            in_class = False
            while j < n and text[j] != "\n":
                c = text[j]
                if c == "\\" and j + 1 < n:
                    j += 2
                elif c == "[":
                    in_class = True
                    j += 1
                elif c == "]":
                    in_class = False
                    j += 1
                elif c == "/" and not in_class:
                    j += 1
                    while j < n and text[j].isalpha():
                        j += 1
                    break
                else:
                    j += 1
            tokens.append(("REGEX", text[i:j]))
            i = j
            continue
        if ch.isalpha() or ch in ("_", "$"):
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in ("_", "$")):
                j += 1
            tokens.append(("IDENT", text[i:j]))
            i = j
            continue
        if ch.isdigit():
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in (".", "_")):
                j += 1
            tokens.append(("NUMBER", text[i:j]))
            i = j
            continue
        if ch == "{" and template_brace_depth:
            template_brace_depth[-1] += 1
            tokens.append(("PUNCT", "{"))
            i += 1
            continue
        if ch == "}" and template_brace_depth:
            if template_brace_depth[-1] == 0:
                template_brace_depth.pop()
                i = scan_template(i + 1, is_head=False)
            else:
                template_brace_depth[-1] -= 1
                tokens.append(("PUNCT", "}"))
                i += 1
            continue
        if ch in ("+", "-") and i + 1 < n and text[i + 1] == ch:
            tokens.append(("PUNCT", ch + ch))
            i += 2
            continue
        tokens.append(("PUNCT", ch))
        i += 1

    return tokens


def js_code(text: str) -> str:
    """Space-joined JS code tokens without comments, strings, or regex literals."""
    return " ".join(val for kind, val in js_tokens(text) if kind in ("IDENT", "NUMBER", "PUNCT"))


def js_test_names(text: str, path: str) -> list[str]:
    """Named `test(...)` / `it(...)` declarations in `text`, or `[path]` for scripts.

    Matches both `node:test` files and local `function test(name, fn)` helpers.
    Top-level assertion scripts with no named `test(...)` declarations are
    tracked by their file path so deleting the script is caught.
    """
    tokens = js_tokens(text)
    names: list[str] = []
    for idx, (kind, val) in enumerate(tokens):
        if kind != "IDENT" or val not in ("test", "it"):
            continue
        if idx > 0 and tokens[idx - 1] in (("PUNCT", "."), ("IDENT", "function")):
            continue
        if (
            idx + 3 < len(tokens)
            and tokens[idx + 1] == ("PUNCT", "(")
            and tokens[idx + 2][0] == "STRING"
            and tokens[idx + 3] == ("PUNCT", ",")
        ):
            names.append(tokens[idx + 2][1])
    return names if names else [path]


def snapshot(ref: str, root: Path = ROOT) -> Snapshot:
    markers: Counter[str] = Counter()
    tests: Counter[str] = Counter()
    for path in tree_files(ref, "tests", ".py", root):
        text = read_blob(ref, path, root)
        markers.update(count_markers(python_code(text), PY_MARKERS))
        tests.update(f"py::{name}" for name in python_test_names(text))
    for path in tree_files(ref, "port", ".rs", root):
        text = read_blob(ref, path, root)
        markers.update(count_markers(text, RS_MARKERS))
        tests.update(f"rs::{name}" for name in rust_test_names(text))
    for path in tree_files(ref, "tests", ".mjs", root):
        text = read_blob(ref, path, root)
        markers.update(count_markers(js_code(text), JS_MARKERS))
        tests.update(f"js::{name}" for name in js_test_names(text, path))
    return Snapshot(markers, tests)


def compare(base: Snapshot, head: Snapshot) -> list[Finding]:
    findings: list[Finding] = []
    for name in sorted(set(base.markers) | set(head.markers)):
        b, h = base.markers[name], head.markers[name]
        if h > b:
            findings.append(Finding("marker", f"`{name}` uses went from {b} to {h}"))
    lost = base.tests - head.tests
    for name in sorted(lost):
        lang, _, fn = name.partition("::")
        where = "tests/" if lang in ("py", "js") else "port/"
        n = lost[name]
        extra = f" ({n} of them)" if n > 1 else ""
        findings.append(Finding("deleted", f"test function `{fn}` under {where} is gone{extra}"))
    return findings


def compare_collected(base: dict[str, int], head: dict[str, int]) -> list[Finding]:
    return [
        Finding("collected", f"{suite} collected count went from {base[suite]} to {head.get(suite, 0)}")
        for suite in sorted(base)
        # A suite missing at the head ran nothing there (its files moved or gone).
        if head.get(suite, 0) < base[suite]
    ]


def parse_pytest_count(output: str) -> int:
    """The total from `pytest --collect-only -q` output."""
    m = None
    for m in _PYTEST_TOTAL.finditer(output):
        pass
    if m is not None:
        return int(m.group(1))
    if _PYTEST_NONE.search(output):
        return 0
    lines = [ln for ln in output.splitlines() if "::" in ln and not ln.startswith(" ")]
    if lines:
        return len(lines)
    raise ValueError("no collected count in pytest output")


def parse_cargo_count(output: str) -> int:
    """The number of `<name>: test` lines in `cargo test -- --list` output."""
    return sum(1 for line in output.splitlines() if line.rstrip().endswith(": test"))


def parse_node_tap_count(output: str) -> int:
    """Active (non-skipped, non-todo) test count from `node --test --test-reporter=tap`."""
    m_tests = None
    for m_tests in _NODE_TAP_TESTS.finditer(output):
        pass
    if m_tests is None:
        raise ValueError("no test summary in node TAP output")
    m_skipped = None
    for m_skipped in _NODE_TAP_SKIPPED.finditer(output):
        pass
    m_todo = None
    for m_todo in _NODE_TAP_TODO.finditer(output):
        pass
    total = int(m_tests.group(1))
    skipped = int(m_skipped.group(1)) if m_skipped is not None else 0
    todo = int(m_todo.group(1)) if m_todo is not None else 0
    return max(0, total - skipped - todo)


def collect(ref: str, root: Path = ROOT) -> dict[str, int]:
    """Collected counts of the pytest, cargo, and node suites at `ref`."""
    counts: dict[str, int] = {}
    with tempfile.TemporaryDirectory(prefix="weakening-") as tmp:
        wt = Path(tmp) / "wt"
        git("worktree", "add", "--detach", "--quiet", str(wt), ref, root=root)
        try:
            env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(wt / "src"), str(wt)]))
            run = subprocess.run(
                [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
                cwd=wt, env=env, capture_output=True, text=True,
            )
            if run.returncode not in (0, 5):
                raise RuntimeError(f"pytest collection failed at {ref}:\n{run.stdout[-2000:]}{run.stderr[-2000:]}")
            counts["pytest"] = parse_pytest_count(run.stdout)
            if (wt / "port" / "Cargo.toml").exists():
                run = subprocess.run(
                    ["cargo", "test", "--locked", "--quiet", "--", "--list"],
                    cwd=wt / "port", capture_output=True, text=True,
                )
                if run.returncode != 0:
                    raise RuntimeError(f"cargo test --list failed at {ref}:\n{run.stderr[-2000:]}")
                counts["cargo"] = parse_cargo_count(run.stdout)
            tests_dir = wt / "tests"
            mjs_files = sorted(str(p.relative_to(wt)) for p in tests_dir.glob("*.mjs")) if tests_dir.is_dir() else []
            if mjs_files:
                try:
                    run = subprocess.run(
                        ["node", "--test", "--test-reporter=tap", *mjs_files],
                        cwd=wt, capture_output=True, text=True,
                    )
                except FileNotFoundError as exc:
                    raise RuntimeError(f"node is not available to collect tests/*.mjs at {ref}") from exc
                try:
                    counts["node"] = parse_node_tap_count(run.stdout)
                except ValueError as exc:
                    if run.returncode != 0:
                        raise RuntimeError(
                            f"node --test failed at {ref}:\n{run.stdout[-2000:]}{run.stderr[-2000:]}"
                        ) from exc
                    raise
        finally:
            git("worktree", "remove", "--force", str(wt), root=root)
    return counts


def describe(label: str, snap: Snapshot, collected: dict[str, int] | None) -> str:
    markers = ", ".join(f"{k}={snap.markers[k]}" for k in [*PY_MARKERS, *RS_MARKERS, *JS_MARKERS])
    py = sum(n for k, n in snap.tests.items() if k.startswith("py::"))
    rs = sum(n for k, n in snap.tests.items() if k.startswith("rs::"))
    js = sum(n for k, n in snap.tests.items() if k.startswith("js::"))
    line = f"{label}: test functions py={py} rs={rs} js={js}; markers {markers}"
    if collected:
        line += "; collected " + ", ".join(f"{k}={v}" for k, v in sorted(collected.items()))
    return line


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="HEAD^1", help="base ref (default HEAD^1)")
    ap.add_argument("--head", default="HEAD", help="head ref (default HEAD)")
    ap.add_argument("--collect", action="store_true", help="also compare pytest, cargo, and node collected counts")
    ap.add_argument("--github-annotations", action="store_true", help="print ::warning lines")
    ap.add_argument("--report-only", action="store_true", help="report findings but exit 0")
    ap.add_argument("--repo", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = ap.parse_args(list(argv) if argv is not None else None)

    try:
        base_ref = git("rev-parse", "--verify", f"{args.base}^{{commit}}", root=args.repo).strip()
        head_ref = git("rev-parse", "--verify", f"{args.head}^{{commit}}", root=args.repo).strip()
    except subprocess.CalledProcessError as exc:
        print(f"error: {exc.stderr.strip()}", file=sys.stderr)
        return 2

    base, head = snapshot(base_ref, args.repo), snapshot(head_ref, args.repo)
    findings = compare(base, head)
    base_c = head_c = None
    if args.collect:
        try:
            base_c, head_c = collect(base_ref, args.repo), collect(head_ref, args.repo)
        except (RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        findings += compare_collected(base_c, head_c)

    print(describe(f"base {base_ref[:12]}", base, base_c))
    print(describe(f"head {head_ref[:12]}", head, head_c))
    for f in findings:
        if args.github_annotations:
            print(f"::warning title=test weakening ({f.kind})::{f.message}")
        else:
            print(f"{f.kind}: {f.message}")
    if not findings:
        print("no test weakening found")
        status = 0
    else:
        print(f"{len(findings)} finding(s)")
        status = 1
    metric_args = ["--base", base_ref, "--head", head_ref, "--repo", str(args.repo)]
    if args.github_annotations:
        metric_args.append("--github-annotations")
    status = max(status, check_metric_constants.main(metric_args))
    return 0 if args.report_only and status == 1 else status


if __name__ == "__main__":
    sys.exit(main())
