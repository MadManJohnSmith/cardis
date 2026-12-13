#!/usr/bin/env python3
"""Fail a PR that weakens the test suite (N-923, #943).

Compares two git refs (default: the PR merge commit `HEAD` against its base
`HEAD^1`) and reports three kinds of weakening:

- marker: the number of skip/xfail markers went up.  Counted over every
  `*.py` file under `tests/` (`pytest.mark.skip`, `pytest.mark.skipif`,
  `pytest.mark.xfail`, `pytest.skip(`, `pytest.xfail(`, in code only: a
  marker inside a string or a comment does not count) and every `*.rs`
  file under `port/` (`#[ignore`).
- deleted: a test function present at the base is gone at the head
  (`def test_*` under `tests/`; a `fn` under `#[test]` or
  `#[wasm_bindgen_test]` under `port/`).  Names are compared as a multiset
  over the whole tree, so moving a test to another file is not a deletion;
  renaming one is (the new name is a new test).
- collected: with `--collect`, the collected count went down
  (`pytest --collect-only -q` and `cargo test --locked -- --list`, each run
  in a detached worktree of the ref).

Counts are whole-tree, not diff lines, so moving code around never trips
the guard.  The base and head counts are always printed, so the job log
records the baseline.

When the PR carries the `owner-approved` label (read from `--event`), the
findings are printed but the exit code is 0.

The same run also applies the metric-constant guard
(`check_metric_constants.py`, N-924 #944) to the two refs: a tagged metric
constant whose value changes needs the label and an ADR reference in the PR
body.  Its exit code joins this one, so the CI `test guard` job carries it.

Usage:
    check_test_weakening.py [--base HEAD^1] [--head HEAD] [--collect]
                            [--event "$GITHUB_EVENT_PATH"] [--github-annotations]

Exit 0 when nothing is found (or the PR is owner-approved), 1 when something
is, 2 on a usage or collection error.  Standard library only.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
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
APPROVAL_LABEL = "owner-approved"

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

_PY_TEST_DEF = re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)\s*\(", re.M)
_RS_TEST_ATTR = re.compile(r"^\s*#\[(?:test|wasm_bindgen_test)\]\s*$")
_RS_ATTR = re.compile(r"^\s*#\[")
_RS_FN = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+(\w+)")
_PYTEST_TOTAL = re.compile(r"(\d+)\s+tests?\s+collected")
_PYTEST_NONE = re.compile(r"no tests (?:ran|collected)")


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
    out = git("ls-tree", "-r", "--name-only", ref, "--", prefix, root=root)
    return [p for p in out.splitlines() if p.endswith(suffix)]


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
        where = "tests/" if lang == "py" else "port/"
        n = lost[name]
        extra = f" ({n} of them)" if n > 1 else ""
        findings.append(Finding("deleted", f"test function `{fn}` under {where} is gone{extra}"))
    return findings


def compare_collected(base: dict[str, int], head: dict[str, int]) -> list[Finding]:
    return [
        Finding("collected", f"{suite} collected count went from {base[suite]} to {head[suite]}")
        for suite in sorted(base)
        if suite in head and head[suite] < base[suite]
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


def collect(ref: str, root: Path = ROOT) -> dict[str, int]:
    """Collected counts of the pytest and cargo suites at `ref`."""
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
        finally:
            git("worktree", "remove", "--force", str(wt), root=root)
    return counts


def approved(event_path: str | None) -> bool:
    if not event_path:
        return False
    event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    labels = (event.get("pull_request") or {}).get("labels") or []
    return any(label.get("name") == APPROVAL_LABEL for label in labels)


def describe(label: str, snap: Snapshot, collected: dict[str, int] | None) -> str:
    markers = ", ".join(f"{k}={snap.markers[k]}" for k in [*PY_MARKERS, *RS_MARKERS])
    py = sum(n for k, n in snap.tests.items() if k.startswith("py::"))
    rs = sum(n for k, n in snap.tests.items() if k.startswith("rs::"))
    line = f"{label}: test functions py={py} rs={rs}; markers {markers}"
    if collected:
        line += "; collected " + ", ".join(f"{k}={v}" for k, v in sorted(collected.items()))
    return line


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="HEAD^1", help="base ref (default HEAD^1)")
    ap.add_argument("--head", default="HEAD", help="head ref (default HEAD)")
    ap.add_argument("--collect", action="store_true", help="also compare pytest and cargo collected counts")
    ap.add_argument("--event", help="GitHub event file; the owner-approved label makes the job pass")
    ap.add_argument("--github-annotations", action="store_true", help="print ::error lines")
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
            print(f"::error title=test weakening ({f.kind})::{f.message}")
        else:
            print(f"{f.kind}: {f.message}")
    if not findings:
        print("no test weakening found")
        status = 0
    elif approved(args.event):
        print(f"{len(findings)} finding(s), but the PR has the `{APPROVAL_LABEL}` label: passing")
        status = 0
    else:
        print(f"{len(findings)} finding(s); the owner can accept them with the `{APPROVAL_LABEL}` label")
        status = 1
    metric_args = ["--base", base_ref, "--head", head_ref, "--repo", str(args.repo)]
    if args.event:
        metric_args += ["--event", args.event]
    if args.github_annotations:
        metric_args.append("--github-annotations")
    return max(status, check_metric_constants.main(metric_args))


if __name__ == "__main__":
    sys.exit(main())
