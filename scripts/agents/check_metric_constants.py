#!/usr/bin/env python3
"""Guard the metric constants (N-924, #944).

A metric constant is a module-level assignment whose value changes what the
exact-STEP metric's Rules 1-3 accept (ADR-0006) or what the exact emitter
refuses, the ADR-0007 corner-refit budgets included.  Each one carries a
tag on the first line of its assignment, naming the ADR(s) that govern it:

    MAX_VERTEX_DIST_MM = 1e-3  # metric-constant: ADR-0006

and a row in `docs/agents/metric-constants.csv` (file, name, value, adr,
why).  Tags are read from tracked `*.py` files under `src/` and `scripts/`.
Values are compared as Python literals (`1e-3`, `0.001` and `1.0e-3` are one
value; a set compares as a set), and as syntax trees when not literals.

Two modes:

- inventory (default): the tagged constants of the working tree and the CSV
  rows must agree on file, name, value and ADRs.  Run as a test
  (`tests/test_check_metric_constants.py`) in the CI `tests` job, so a
  tagged value changed without its row fails there.
- PR (`--base REF --head REF`): a constant tagged at the base whose value
  changed at the head, or which is gone, untagged or bound a second time
  there (`X *= 2`, a rebinding under `if`), is a finding.
  Findings pass only when the PR (read from `--event`) has the
  `owner-approved` label and its body names an ADR (`ADR-NNNN`).  Run by
  `check_test_weakening.py`, i.e. in the CI `test guard` job.

Usage:
    check_metric_constants.py [--csv docs/agents/metric-constants.csv]
    check_metric_constants.py --base HEAD^1 --head HEAD
                              [--event "$GITHUB_EVENT_PATH"] [--github-annotations]

Exit 0 when nothing is found (or the PR is approved), 1 when something is,
2 on a usage error.  Standard library only.
"""

from __future__ import annotations

import argparse
import ast
import csv
import io
import json
import re
import subprocess
import sys
import tokenize
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CSV_PATH = "docs/agents/metric-constants.csv"
CSV_FIELDS = ("file", "name", "value", "adr", "why")
SCAN_DIRS = ("src", "scripts")
APPROVAL_LABEL = "owner-approved"
TAG_MARKER = "metric-constant:"

_TAG = re.compile(r"#\s*metric-constant:(.*)")
_ADR = re.compile(r"\bADR-\d{4}\b")


@dataclass(frozen=True)
class Constant:
    path: str
    name: str
    line: int
    value: str
    adrs: tuple[str, ...]


@dataclass(frozen=True)
class Finding:
    kind: str
    message: str


def assignments(text: str) -> dict[str, tuple[int, str]]:
    """Module-level `NAME = value` / `NAME: T = value`: name -> (line, value source)."""
    out: dict[str, tuple[int, str]] = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        else:
            continue
        if isinstance(target, ast.Name):
            segment = ast.get_source_segment(text, value) or ""
            out[target.id] = (node.lineno, segment if "\n" not in segment else ast.unparse(value))
    return out


_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def bindings(text: str) -> dict[str, list[int]]:
    """Name -> lines that bind it in module scope (`X *= 2`, `if ...: X = ...`, `global X` too)."""
    out: dict[str, list[int]] = {}

    def visit(node: ast.AST, module_scope: bool) -> None:
        for child in ast.iter_child_nodes(node):
            names: list[str] = []
            if isinstance(child, ast.Global):
                names = child.names
            elif module_scope and isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                names = [child.id]
            elif module_scope and isinstance(child, _SCOPES[:3]):
                names = [child.name]
            elif module_scope and isinstance(child, ast.alias):
                names = [(child.asname or child.name).split(".")[0]]
            for name in names:
                out.setdefault(name, []).append(child.lineno)
            visit(child, module_scope and not isinstance(child, _SCOPES))

    visit(ast.parse(text), True)
    return out


def tag_lines(text: str) -> dict[int, tuple[str, ...]]:
    """Line -> ADRs of each `# metric-constant:` comment (strings do not count)."""
    tags: dict[int, tuple[str, ...]] = {}
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT and (m := _TAG.match(tok.string)):
            tags[tok.start[0]] = tuple(_ADR.findall(m.group(1)))
    return tags


def scan(files: Mapping[str, str]) -> tuple[dict[tuple[str, str], Constant], list[Finding]]:
    """The tagged constants of `files` (path -> text), and malformed tags."""
    constants: dict[tuple[str, str], Constant] = {}
    findings: list[Finding] = []
    for path, text in sorted(files.items()):
        tags = tag_lines(text)
        if not tags:
            continue
        by_line = {line: (name, value) for name, (line, value) in assignments(text).items()}
        for line, adrs in sorted(tags.items()):
            if line not in by_line:
                findings.append(Finding("tag", f"{path}:{line}: tag is not on the first line of a module-level constant"))
            elif not adrs:
                findings.append(Finding("tag", f"{path}:{line}: tag names no ADR (`# {TAG_MARKER} ADR-NNNN`)"))
            else:
                name, value = by_line[line]
                constants[(path, name)] = Constant(path, name, line, value, adrs)
    return constants, findings


def normal(source: str) -> object:
    """A comparable form of a value's source: the literal, else its syntax tree."""
    node = ast.parse(source.strip(), mode="eval").body
    try:
        return ("literal", ast.literal_eval(node))
    except (ValueError, TypeError):
        pass
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ("frozenset", "set", "tuple")
        and len(node.args) == 1
        and not node.keywords
    ):
        try:
            return ("literal", frozenset(ast.literal_eval(node.args[0])) if node.func.id != "tuple"
                    else tuple(ast.literal_eval(node.args[0])))
        except (ValueError, TypeError):
            pass
    return ("ast", ast.dump(node))


def same_value(a: str, b: str) -> bool:
    try:
        return normal(a) == normal(b)
    except SyntaxError:
        return a.strip() == b.strip()


def git(*args: str, root: Path = ROOT) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout


def tagged_files(ref: str | None, root: Path = ROOT) -> dict[str, str]:
    """Tracked `*.py` files under SCAN_DIRS that mention the tag, at `ref` (None: working tree)."""
    cmd = ["grep", "-l", "-I", "-F", "-e", TAG_MARKER]
    if ref is not None:
        cmd.append(ref)
    try:
        out = git(*cmd, "--", *SCAN_DIRS, root=root)
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 1:  # no match
            return {}
        raise
    paths = [line.removeprefix(f"{ref}:") if ref else line for line in out.splitlines()]
    return {p: read(ref, p, root) for p in paths if p.endswith(".py")}


def read(ref: str | None, path: str, root: Path = ROOT) -> str:
    if ref is None:
        return (root / path).read_text(encoding="utf-8")
    return git("show", f"{ref}:{path}", root=root)


def read_csv(text: str) -> tuple[dict[tuple[str, str], dict[str, str]], list[Finding]]:
    reader = csv.DictReader(io.StringIO(text))
    if tuple(reader.fieldnames or ()) != CSV_FIELDS:
        return {}, [Finding("inventory", f"{CSV_PATH} header must be {','.join(CSV_FIELDS)}")]
    rows: dict[tuple[str, str], dict[str, str]] = {}
    findings: list[Finding] = []
    for row in reader:
        key = (row["file"], row["name"])
        if key in rows:
            findings.append(Finding("inventory", f"{CSV_PATH}: `{key[1]}` in {key[0]} has two rows"))
        rows[key] = row
    return rows, findings


def check_inventory(constants: Mapping[tuple[str, str], Constant],
                    rows: Mapping[tuple[str, str], Mapping[str, str]]) -> list[Finding]:
    findings: list[Finding] = []
    for key in sorted(set(constants) | set(rows)):
        path, name = key
        c, row = constants.get(key), rows.get(key)
        if row is None:
            findings.append(Finding("inventory", f"{path}: `{name}` is tagged but has no row in {CSV_PATH}"))
        elif c is None:
            findings.append(Finding("inventory", f"{CSV_PATH}: `{name}` in {path} is not a tagged constant"))
        else:
            if not same_value(c.value, row["value"]):
                findings.append(Finding(
                    "value", f"{path}:{c.line}: `{name}` is {c.value} but {CSV_PATH} says {row['value']}"
                ))
            if set(c.adrs) != set(_ADR.findall(row["adr"])):
                findings.append(Finding(
                    "adr", f"{path}:{c.line}: `{name}` is tagged {' '.join(c.adrs)} but {CSV_PATH} says {row['adr']}"
                ))
            if not row["why"].strip():
                findings.append(Finding("inventory", f"{CSV_PATH}: `{name}` in {path} has no why"))
    return findings


def compare(base: Mapping[tuple[str, str], Constant], head_files: Mapping[str, str | None]) -> list[Finding]:
    """Base-tagged constants that changed, went away, lost their tag or are rebound at the head.

    `head_files` maps each base path to its head text (None when deleted).
    """
    findings: list[Finding] = []
    head_tagged = scan({p: t for p, t in head_files.items() if t is not None})[0]
    for (path, name), c in sorted(base.items()):
        text = head_files.get(path)
        assigned = assignments(text) if text is not None else {}
        bound = bindings(text) if text is not None else {}
        adrs = " ".join(c.adrs)
        if name not in assigned:
            findings.append(Finding("gone", f"`{name}` ({adrs}) is no longer assigned in {path}"))
            continue
        line, value = assigned[name]
        if not same_value(c.value, value):
            findings.append(Finding("value", f"{path}:{line}: `{name}` ({adrs}) changed from {c.value} to {value}"))
        if (path, name) not in head_tagged:
            findings.append(Finding("untagged", f"{path}:{line}: `{name}` ({adrs}) lost its `{TAG_MARKER}` tag"))
        if len(bound.get(name, [])) > 1:
            others = ", ".join(str(n) for n in bound[name] if n != line)
            findings.append(Finding("rebound", f"{path}: `{name}` ({adrs}) is also bound at line(s) {others}"))
    return findings


def approval(event_path: str | None) -> tuple[bool, list[str]]:
    """Whether the PR has the approval label, and the ADRs its body names."""
    if not event_path:
        return False, []
    pr = json.loads(Path(event_path).read_text(encoding="utf-8")).get("pull_request") or {}
    labelled = any(label.get("name") == APPROVAL_LABEL for label in pr.get("labels") or [])
    return labelled, sorted(set(_ADR.findall(pr.get("body") or "")))


def report(findings: Iterable[Finding], annotations: bool) -> None:
    for f in findings:
        if annotations:
            print(f"::error title=metric constant ({f.kind})::{f.message}")
        else:
            print(f"{f.kind}: {f.message}")


def run_inventory(root: Path, csv_path: Path, annotations: bool) -> int:
    constants, findings = scan(tagged_files(None, root))
    try:
        rows, csv_findings = read_csv(csv_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        rows, csv_findings = {}, [Finding("inventory", f"{csv_path} is missing")]
    findings += csv_findings + check_inventory(constants, rows)
    print(f"metric constants: {len(constants)} tagged, {len(rows)} rows in {CSV_PATH}")
    report(findings, annotations)
    return 1 if findings else 0


def run_pr(root: Path, base: str, head: str, event: str | None, annotations: bool) -> int:
    base_constants, _ = scan(tagged_files(base, root))
    head_files: dict[str, str | None] = {}
    for path in {c.path for c in base_constants.values()}:
        try:
            head_files[path] = read(head, path, root)
        except subprocess.CalledProcessError:
            head_files[path] = None
    findings = compare(base_constants, head_files)
    print(f"metric constants: {len(base_constants)} tagged at the base")
    report(findings, annotations)
    if not findings:
        print("no metric constant changed")
        return 0
    labelled, adrs = approval(event)
    if labelled and adrs:
        print(f"{len(findings)} change(s), PR has `{APPROVAL_LABEL}` and names {', '.join(adrs)}: passing")
        return 0
    missing = [m for m, ok in ((f"the `{APPROVAL_LABEL}` label", labelled), ("an ADR reference in the PR body", adrs)) if not ok]
    print(f"{len(findings)} metric constant change(s) need {' and '.join(missing)}")
    return 1


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--csv", type=Path, help=f"inventory CSV (default {CSV_PATH})")
    ap.add_argument("--base", help="PR mode: base ref (with --head)")
    ap.add_argument("--head", help="PR mode: head ref (with --base)")
    ap.add_argument("--event", help="GitHub event file: label and PR body")
    ap.add_argument("--github-annotations", action="store_true", help="print ::error lines")
    ap.add_argument("--repo", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = ap.parse_args(list(argv) if argv is not None else None)

    if (args.base is None) != (args.head is None):
        ap.error("--base and --head go together")
    try:
        if args.base is None:
            return run_inventory(args.repo, args.csv or args.repo / CSV_PATH, args.github_annotations)
        base = git("rev-parse", "--verify", f"{args.base}^{{commit}}", root=args.repo).strip()
        head = git("rev-parse", "--verify", f"{args.head}^{{commit}}", root=args.repo).strip()
        return run_pr(args.repo, base, head, args.event, args.github_annotations)
    except subprocess.CalledProcessError as exc:
        print(f"error: {exc.stderr.strip()}", file=sys.stderr)
        return 2
    except (SyntaxError, tokenize.TokenError) as exc:
        print(f"error: cannot parse a tagged file: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
