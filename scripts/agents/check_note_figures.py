#!/usr/bin/env python3
"""Check that the figures in a note's Result section come from its sources (N-931, #947).

An evidence note declares the committed CSVs its figures come from in YAML
front matter at the very top of the file::

    ---
    sources:
      - docs/evidence/data/dyn-831-figure-provenance.csv
    ---
    # dyn-831: ...

The checker reads every section whose heading starts with "Result" (any
level, e.g. ``## Result``, ``## Results``, ``## Result 2: ...``, with its
subsections) and extracts three kinds of figure:

* an integer of 10 or more (``1,682`` counts as 1682);
* a fraction ``a/b`` of two integers (``1,442/1,442``, ``0/9``);
* a percentage (``12%``, ``12.5 %``).

A figure passes when the declared sources account for it:

* integer: a numeric cell of a source, a source's row count, the number of
  rows that carry one value in one column (or one value in each of two
  grouping columns), the number of non-empty cells of a column, or the sum
  of a numeric column over all rows or over the rows that share one value of
  a grouping column.  A grouping column has at most ``GROUP_LIMIT``
  distinct values; ``Sources(grouped=False)`` drops the grouped terms;
* fraction: a cell ``a/b``, or ``a`` and ``b`` both pass as integers (small
  values included);
* percentage: a percentage cell, a cell of a ``pct``/``percent``/``share``/
  ``rate``/``ratio``/``frac`` column (as is, or times 100), a cell ``a/b``
  times 100, or ``100 * a / b`` for two integers that pass, with ``a <= b``,
  rounded to the decimals shown.

Anything else carries a ``[derived: <formula>]`` tag right after it, e.g.
``a quarter of them (18 [derived: 72 / 4])``.  Fenced code blocks (one that never closes is a finding), HTML comments,
code spans and link targets are not read, and neither are decimals without
a ``%`` nor numbers glued to a word, an id or a date (``dyn-825``, ``#807``,
``L2``, ``0x5f``, ``2026-12-14``).

What this does NOT check: that a figure that passes is the right cell (the
sources usually hold many numbers; dyn-831 measures how often an off-by-one
drift still passes), figures outside the Result sections, decimals, or the
truth of a ``[derived: ...]`` formula.

Which notes must pass: every ``docs/evidence/*.md`` whose file name starts
with a date on or after ``NEW_NOTES_FROM``, and every older note that
declares ``sources:``.  ``tests/test_check_note_figures.py`` runs that gate
in CI; notes written before it are not judged (dyn-831 measured them).

Usage:
    check_note_figures.py <note>...                       # exit 1 on a finding
    check_note_figures.py --new                           # the gate's notes
    check_note_figures.py --report-only <note>...         # print, exit 0

Exit 0 when nothing is found, 1 when something is, 2 on a usage error.
Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = Path("docs/evidence")
# Notes whose file name starts with this date or a later one are new: they
# must pass (tests/test_check_note_figures.py).  Older notes are checked only
# when they declare `sources:` front matter.
NEW_NOTES_FROM = "2026-12-16"
# A column with at most this many distinct values is a grouping column.
GROUP_LIMIT = 50

_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
_RESULT = re.compile(r"results?\b", re.I)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_CODE_SPAN = re.compile(r"(`+)(.+?)\1", re.S)
_LINK_TARGET = re.compile(r"\]\([^)\s]*\)")
_DERIVED = re.compile(r"\[derived:[^\]\n]*\]")
_TAG = "\0"  # what a derived tag is blanked to, so its formula is not read
_TAGGED = re.compile(r"[ \t]*\0")
_NUM = r"\d{1,3}(?:,\d{3})+(?!\d)|\d+"
_FIGURE = re.compile(
    rf"(?<![\w.,#/+:\-])(?P<a>{_NUM})(?:\.(?P<dec>\d+))?"
    rf"(?:(?P<pct>\s?%)|/(?P<b>{_NUM})(?![.,]\d))?"
    r"(?![\w%/]|\.\d|-\d)"
)
_RATIO_COLUMN = re.compile(r"pct|percent|share|rate|ratio|frac", re.I)
_CELL_INT = re.compile(rf"^[+-]?(?:{_NUM})$")
_CELL_DEC = re.compile(r"^[+-]?\d+\.\d+$")
_CELL_PCT = re.compile(r"^([+-]?\d+(?:\.\d+)?)\s?%$")
_CELL_FRAC = re.compile(rf"^({_NUM})/({_NUM})$")


def _int(text: str) -> int:
    return int(text.replace(",", ""))


@dataclass(frozen=True)
class Figure:
    kind: str  # "integer", "fraction" or "percent"
    text: str
    line: int
    a: int = 0
    b: int = 0
    pct: Fraction = Fraction(0)
    decimals: int = 0
    derived: bool = False


@dataclass
class Finding:
    line: int
    message: str


@dataclass
class Report:
    figures: list[Figure] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)


# --- note parsing ---------------------------------------------------------


def front_matter(text: str) -> tuple[dict[str, list[str] | str] | None, int]:
    """The front matter's keys and the number of lines it spans.

    Only what the checker needs: ``key: value``, ``key: [a, b]`` and a key
    followed by ``- item`` lines.  None when the file does not start with
    ``---``.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, 0
    data: dict[str, list[str] | str] = {}
    key = None
    for i, raw in enumerate(lines[1:], start=1):
        line = raw.rstrip()
        if line.strip() == "---":
            return data, i + 1
        item = re.match(r"^\s*-\s+(.*)$", line)
        if item and key is not None:
            value = data.setdefault(key, [])
            if isinstance(value, list):
                value.append(item.group(1).strip().strip("'\""))
            continue
        kv = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if kv:
            key, value = kv.group(1), kv.group(2).strip()
            if value.startswith("[") and value.endswith("]"):
                data[key] = [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
            elif value:
                data[key] = value.strip("'\"")
            else:
                data[key] = []
    return None, 0


def next_fence(fence: str | None, line: str) -> str | None:
    """The code fence open after ``line``, given the one open before it.

    As in CommonMark, only a run of the same character, at least as long and
    with nothing after it, closes a fence; any other marker is code.
    """
    marker = _FENCE.match(line)
    if not marker:
        return fence
    if fence is None:
        # ``` `x` ``` at the start of a line is a code span, not a fence.
        inline = marker.group(1)[0] == "`" and "`" in marker.group(2)
        return None if inline else marker.group(1)
    closes = marker.group(1).startswith(fence) and not marker.group(2).strip()
    return None if closes else fence


def unclosed_fence(text: str) -> int | None:
    """The line of a code fence that never closes: nothing after it is read."""
    fence, opened = None, None
    for no, line in enumerate(text.splitlines(), start=1):
        before, fence = fence, next_fence(fence, line)
        if before is None and fence:
            opened = no
    return opened if fence else None


def result_lines(text: str) -> list[tuple[int, str]]:
    """(1-based line number, text) of every line inside a Result section.

    A section starts at a heading whose text starts with "Result" and ends
    at the next heading of the same or a higher level that does not.
    Fenced code is dropped (a ``#`` line inside a fence is not a heading).
    """
    out: list[tuple[int, str]] = []
    level = 0  # 0: outside a Result section
    fence = None
    for no, line in enumerate(text.splitlines(), start=1):
        opened, fence = fence, next_fence(fence, line)
        if opened or fence:
            continue
        heading = _HEADING.match(line)
        if heading:
            depth, title = len(heading.group(1)), heading.group(2)
            if _RESULT.match(title):
                if not level or depth <= level:
                    level = depth
                continue
            if level and depth <= level:
                level = 0
            if level:
                continue
        if level:
            out.append((no, line))
    return out


def _blank(match: re.Match[str]) -> str:
    """Spaces for a match, keeping its newlines so line numbers hold."""
    return re.sub(r"[^\n]", " ", match.group(0))


def figures(lines: list[tuple[int, str]]) -> list[Figure]:
    """The integers >= 10, fractions and percentages in the given lines."""
    if not lines:
        return []
    numbers = [no for no, _ in lines]
    text = "\n".join(line for _, line in lines)
    for pattern in (_COMMENT, _CODE_SPAN):
        text = pattern.sub(_blank, text)
    text = _LINK_TARGET.sub(lambda m: "]" + " " * (len(m.group(0)) - 1), text)
    text = _DERIVED.sub(lambda m: _TAG * len(m.group(0)), text)
    starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            starts.append(i + 1)
    out = []
    for m in _FIGURE.finditer(text):
        line = numbers[_line_index(starts, m.start())]
        derived = bool(_TAGGED.match(text, m.end()))
        a = _int(m.group("a"))
        if m.group("pct"):
            dec = m.group("dec") or ""
            pct = Fraction(f"{a}.{dec}") if dec else Fraction(a)
            out.append(Figure("percent", m.group(0).strip(), line, pct=pct, decimals=len(dec), derived=derived))
        elif m.group("dec"):
            continue
        elif m.group("b"):
            out.append(Figure("fraction", m.group(0), line, a=a, b=_int(m.group("b")), derived=derived))
        elif a >= 10:
            out.append(Figure("integer", m.group(0), line, a=a, derived=derived))
    return out


def _line_index(starts: list[int], pos: int) -> int:
    lo, hi = 0, len(starts) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if starts[mid] <= pos:
            lo = mid
        else:
            hi = mid - 1
    return lo


# --- sources --------------------------------------------------------------


class Sources:
    """What a set of CSVs can account for."""

    def __init__(self, *, grouped: bool = True) -> None:
        self.grouped = grouped
        self.ints: set[int] = set()  # counts, sums and integer cells
        self.numbers: set[Fraction] = set()  # every numeric cell
        self.pcts: set[Fraction] = set()  # percentage values from cells
        self.fractions: set[tuple[int, int]] = set()

    @classmethod
    def from_paths(cls, paths: list[Path], *, grouped: bool = True) -> Sources:
        src = cls(grouped=grouped)
        for path in paths:
            with path.open(encoding="utf-8", newline="") as fh:
                src.add(list(csv.reader(fh)))
        return src

    def add(self, table: list[list[str]]) -> None:
        if not table:
            return
        header, rows = table[0], table[1:]
        self.ints.add(len(rows))
        columns: list[list[str]] = []
        numbers: list[list[Fraction | None]] = []
        for col, name in enumerate(header):
            values = [row[col].strip() if col < len(row) else "" for row in rows]
            columns.append(values)
            self.ints.update(Counter(values).values())
            self.ints.add(sum(1 for v in values if v))
            ratio = bool(_RATIO_COLUMN.search(name))
            numbers.append([self._cell(value, ratio=ratio) for value in values])
        numeric = [col for col, nums in enumerate(numbers) if any(n is not None for n in nums)]
        groups = [col for col, values in enumerate(columns) if len(set(values)) <= GROUP_LIMIT]
        for col in numeric:
            self._add_sum(numbers[col])
        if not self.grouped:
            return
        # Per group: the rows that carry one value of a low-cardinality column,
        # and of two such columns, counted; the numeric columns summed.
        for i, g in enumerate(groups):
            by_value: dict[str, list[int]] = {}
            for r, value in enumerate(columns[g]):
                by_value.setdefault(value, []).append(r)
            for members in by_value.values():
                for col in numeric:
                    self._add_sum([numbers[col][r] for r in members])
            for h in groups[i + 1:]:
                self.ints.update(Counter(zip(columns[g], columns[h])).values())

    def _add_sum(self, values: list[Fraction | None]) -> None:
        total = sum((v for v in values if v is not None), Fraction(0))
        if total.denominator == 1:
            self.ints.add(int(total))

    def _cell(self, value: str, *, ratio: bool) -> Fraction | None:
        """Record one cell; return its value when it is a plain number."""
        if not value:
            return None
        if m := _CELL_PCT.match(value):
            self.pcts.add(Fraction(m.group(1)))
            return None
        if m := _CELL_FRAC.match(value):
            a, b = _int(m.group(1)), _int(m.group(2))
            self.fractions.add((a, b))
            self.ints.update((a, b))
            if b:
                self.pcts.add(Fraction(100 * a, b))
            return None
        if _CELL_INT.match(value):
            number = Fraction(_int(value))
            self.ints.add(int(number))
        elif _CELL_DEC.match(value):
            number = Fraction(value)
        else:
            return None
        self.numbers.add(number)
        if ratio:
            self.pcts.update((number, number * 100))
        return number

    def accounts_for(self, fig: Figure) -> bool:
        if fig.kind == "integer":
            return fig.a in self.ints or Fraction(fig.a) in self.numbers
        if fig.kind == "fraction":
            return (fig.a, fig.b) in self.fractions or (fig.a in self.ints and fig.b in self.ints)
        tol = Fraction(1, 2 * 10**fig.decimals)
        if any(abs(p - fig.pct) <= tol for p in self.pcts):
            return True
        for b in self.ints:
            if b <= 0:
                continue
            guess = fig.pct * b / 100
            for a in {math.floor(guess), math.ceil(guess)}:
                if 0 <= a <= b and a in self.ints and abs(Fraction(100 * a, b) - fig.pct) <= tol:
                    return True
        return False


# --- the check ------------------------------------------------------------


def declared_sources(text: str) -> list[str] | None:
    data, _ = front_matter(text)
    if data is None:
        return None
    value = data.get("sources")
    if isinstance(value, str):
        return [value]
    return value


def check_text(text: str, root: Path = ROOT, sources: list[str] | None = None) -> Report:
    """Check one note's text.  ``sources`` overrides the front matter."""
    report = Report()
    if sources is None:
        sources = declared_sources(text)
        if not sources:
            report.findings.append(Finding(1, "no `sources:` list in front matter (committed CSV paths)"))
            sources = []
    paths = []
    for rel in sources:
        path = root / rel
        if not rel.endswith(".csv"):
            report.findings.append(Finding(1, f"source {rel} is not a .csv"))
        elif not path.is_file():
            report.findings.append(Finding(1, f"source {rel} does not exist"))
        else:
            paths.append(path)
    if line := unclosed_fence(text):
        report.findings.append(Finding(line, "code fence is never closed, so the figures after it are not read"))
    lines = result_lines(text)
    if not lines:
        report.findings.append(Finding(1, "no Result section (a heading starting with 'Result')"))
        return report
    index = Sources.from_paths(paths)
    report.figures = figures(lines)
    for fig in report.figures:
        if not fig.derived and not index.accounts_for(fig):
            report.findings.append(Finding(
                fig.line, f"{fig.kind} {fig.text} is not in the sources; cite it or tag it [derived: <formula>]"
            ))
    return report


def check_note(path: Path, root: Path = ROOT, sources: list[str] | None = None) -> Report:
    return check_text(path.read_text(encoding="utf-8"), root, sources)


def in_scope(path: Path) -> bool:
    """True for a note the gate checks: dated NEW_NOTES_FROM or later, or with `sources:`."""
    date = re.match(r"(\d{4}-\d{2}-\d{2})-", path.name)
    if date and date.group(1) >= NEW_NOTES_FROM:
        return True
    return declared_sources(path.read_text(encoding="utf-8")) is not None


def new_notes(root: Path = ROOT) -> list[Path]:
    """The docs/evidence/*.md notes the gate checks (see ``in_scope``)."""
    return sorted(p for p in (root / EVIDENCE).glob("*.md") if in_scope(p))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("notes", nargs="*", type=Path, help="evidence notes to check")
    parser.add_argument("--new", action="store_true",
                        help=f"check every note dated {NEW_NOTES_FROM} or later or with `sources:`")
    parser.add_argument("--in-scope", action="store_true",
                        help="of the notes given, skip those --new would not check")
    parser.add_argument("--root", type=Path, default=ROOT, help="repo checkout (default: this script's repo)")
    parser.add_argument("--report-only", action="store_true", help="report findings but exit 0")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if not (args.notes or args.new):
        parser.error("give a note or --new")
    notes = list(args.notes) + (new_notes(root) if args.new else [])
    total = 0
    for note in notes:
        if not note.is_file():
            parser.error(f"{note}: no such file")
        if args.in_scope and not in_scope(note):
            continue
        report = check_note(note, root)
        total += len(report.findings)
        for f in report.findings:
            print(f"{note}:{f.line}: {f.message}")
        print(f"{note}: {len(report.figures)} figure(s), {len(report.findings)} finding(s)")
    mode = " (report-only)" if args.report_only else ""
    print(f"check_note_figures: {'OK' if not total else f'{total} finding(s)'}{mode}")
    return 1 if total and not args.report_only else 0


if __name__ == "__main__":
    sys.exit(main())
