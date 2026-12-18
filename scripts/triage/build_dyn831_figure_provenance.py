#!/usr/bin/env python3
"""Build the dyn-831 CSVs and the Result table of its note (issue #947, N-931).

dyn-831 measures how often ``scripts/agents/check_note_figures.py`` flags a
figure in notes that were written before it existed, to decide whether the
check may block new notes (#947: block only under 10%).

The notes are the 20 most recently added ``docs/evidence/*.md`` files whose
name does not contain "recount", in the order git added them (newest first),
pinned in NOTES at ``main @ 2676680``::

    git log --diff-filter=A --name-only --format= -- 'docs/evidence/*.md' \\
        | grep -v recount | head -20

None of them declares ``sources:``, so each note's sources are inferred:
every committed ``*.csv`` it names anywhere in its text, resolved as a repo
path, as a path relative to the note, or as a bare name under
``docs/evidence/data/``.  Each figure of the note's Result sections is
judged twice:

* ``strict``: cells, row counts, one-column value counts, non-empty counts
  and column sums only (``Sources(grouped=False)``);
* ``grouped``: as shipped, adding per-group sums and two-column counts;

and, when it passes the grouped model, the same figure plus one (``a + 1``
for an integer or a fraction's numerator, one percentage point for a
percentage) is judged again: ``caught`` when that drift would be flagged.

Outputs:

* ``docs/evidence/data/dyn-831-figure-provenance.csv``: one row per figure,
  and one ``no-result-section`` row per note without a Result section;
* ``docs/evidence/data/dyn-831-figure-provenance-summary.csv``: the rates;
* the table between the markers under Result in
  ``docs/evidence/2026-12-15-dyn-831-figure-provenance.md``.

Run::

    python scripts/triage/build_dyn831_figure_provenance.py          # measure, write all three
    python scripts/triage/build_dyn831_figure_provenance.py --check  # compare, write nothing

``--check`` rebuilds the summary and the table from the committed per-figure
CSV (and checks that it covers exactly NOTES); it does not re-measure, so a
later change to the checker or to one of the 20 notes does not turn it red.
The plain run re-measures; at the commit that added dyn-831 it reproduces
the per-figure CSV byte for byte.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import io
import re
import sys
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "agents"))

import check_note_figures as cnf  # noqa: E402

NOTE = ROOT / "docs/evidence/2026-12-15-dyn-831-figure-provenance.md"
CSV = ROOT / "docs/evidence/data/dyn-831-figure-provenance.csv"
SUMMARY = ROOT / "docs/evidence/data/dyn-831-figure-provenance-summary.csv"
BEGIN = "<!-- dyn-831:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-831:result-table:end -->"
THRESHOLD = Fraction(10)  # percent, from #947

NOTES = (
    "docs/evidence/2026-12-15-dyn-825-reference-plane-no-bounded-face.md",
    "docs/evidence/2026-12-14-dyn-823-l2-coverage-field.md",
    "docs/evidence/2026-12-14-dyn-820-crv06-bspline-curves.md",
    "docs/evidence/2026-12-14-dyn-821-release-twin-alignment.md",
    "docs/evidence/2026-12-14-dyn-822-empty-mesh-render-check.md",
    "docs/evidence/2026-12-14-n476-bspline-containment.md",
    "docs/evidence/2026-12-14-dyn-819-n622-grid-route-firings.md",
    "docs/evidence/2026-12-14-dyn-818-l2-decision-tree.md",
    "docs/evidence/2026-12-14-dyn-817-uv-surface-eval.md",
    "docs/evidence/2026-12-14-dyn-816-n631-circle-orientation.md",
    "docs/evidence/2026-12-14-dyn-813-n621-multiregion-fixture.md",
    "docs/evidence/2026-12-14-dyn-812-dedup-runtime-share.md",
    "docs/evidence/2026-12-14-dyn-814-template-library-index.md",
    "docs/evidence/2026-12-14-dyn-815-sibling-oracles.md",
    "docs/evidence/2026-12-14-n473-closed-sphere.md",
    "docs/evidence/2026-12-14-dyn-808-n623-relist-tiebreak-firings.md",
    "docs/evidence/2026-12-14-dyn-811-stale-parameter-edit.md",
    "docs/evidence/2026-12-14-n471-cone-apex.md",
    "docs/evidence/2026-12-14-n472-closed-chain-split.md",
    "docs/evidence/2026-12-14-dyn-810-p50-negative-map.md",
)

FIELDS = ("note", "line", "kind", "figure", "sources", "strict", "grouped", "grouped_plus_one")
NO_SECTION = "no-result-section"
_CSV_NAME = re.compile(r"[\w./-]+\.csv")


def inferred_sources(note: str, text: str) -> list[str]:
    """The committed CSVs a note names anywhere in its text."""
    found = set()
    for token in _CSV_NAME.findall(text):
        for cand in (ROOT / token, (ROOT / note).parent / token, ROOT / "docs/evidence/data" / Path(token).name):
            if cand.is_file():
                found.add(cand.resolve().relative_to(ROOT).as_posix())
                break
    return sorted(found)


def _plus_one(fig: cnf.Figure) -> cnf.Figure:
    if fig.kind == "percent":
        return dataclasses.replace(fig, pct=fig.pct + 1)
    return dataclasses.replace(fig, a=fig.a + 1)


def measure() -> list[dict[str, str]]:
    rows = []
    for note in NOTES:
        text = (ROOT / note).read_text(encoding="utf-8")
        sources = inferred_sources(note, text)
        lines = cnf.result_lines(text)
        if not lines:
            rows.append(dict.fromkeys(FIELDS, "") | {"note": note, "kind": NO_SECTION, "sources": str(len(sources))})
            continue
        paths = [ROOT / s for s in sources]
        strict = cnf.Sources.from_paths(paths, grouped=False)
        grouped = cnf.Sources.from_paths(paths, grouped=True)
        for fig in cnf.figures(lines):
            if fig.derived:
                verdict_s = verdict_g = "derived"
            else:
                verdict_s = "pass" if strict.accounts_for(fig) else "flag"
                verdict_g = "pass" if grouped.accounts_for(fig) else "flag"
            plus = ""
            if verdict_g == "pass":
                plus = "passes" if grouped.accounts_for(_plus_one(fig)) else "caught"
            rows.append({
                "note": note, "line": str(fig.line), "kind": fig.kind, "figure": fig.text,
                "sources": str(len(sources)), "strict": verdict_s, "grouped": verdict_g,
                "grouped_plus_one": plus,
            })
    return rows


def _pct(a: int, b: int) -> str:
    return f"{float(Fraction(100 * a, b)):.1f}%" if b else ""


def summarize(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    figs = [r for r in rows if r["kind"] != NO_SECTION]
    notes_without = sorted({r["note"] for r in rows if r["kind"] == NO_SECTION})
    notes_with = sorted({r["note"] for r in figs})
    strict_flags = sum(r["strict"] == "flag" for r in figs)
    grouped_flags = sum(r["grouped"] == "flag" for r in figs)
    flagged_notes = sorted({r["note"] for r in figs if r["grouped"] == "flag"})
    passed = [r for r in figs if r["grouped"] == "pass"]
    caught = sum(r["grouped_plus_one"] == "caught" for r in passed)
    rate = Fraction(100 * grouped_flags, len(figs)) if figs else Fraction(0)
    out = [
        ("notes measured", str(len({r["note"] for r in rows}))),
        ("notes without a Result section", str(len(notes_without))),
        ("notes with a Result section", str(len(notes_with))),
        ("figures checked", str(len(figs))),
        ("integers", str(sum(r["kind"] == "integer" for r in figs))),
        ("fractions", str(sum(r["kind"] == "fraction" for r in figs))),
        ("percentages", str(sum(r["kind"] == "percent" for r in figs))),
        ("figures flagged, strict model", str(strict_flags)),
        ("flag rate, strict model", _pct(strict_flags, len(figs))),
        ("figures flagged, grouped model (shipped)", str(grouped_flags)),
        ("flag rate, grouped model (shipped)", _pct(grouped_flags, len(figs))),
        ("notes with a Result section and a flag, grouped model", str(len(flagged_notes))),
        ("notes that would fail the gate (a flag or no Result section)",
         str(len(flagged_notes) + len(notes_without))),
        ("figures that pass, grouped model", str(len(passed))),
        ("of those, a +1 drift is flagged", str(caught)),
        ("+1 drift catch rate", _pct(caught, len(passed))),
        ("decision (block when the shipped flag rate is under 10%)",
         "block new notes" if rate < THRESHOLD else "do not block"),
    ]
    return [{"metric": m, "value": v} for m, v in out]


def render_csv(rows: list[dict[str, str]], fields: tuple[str, ...]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    lines = ["| metric | value |", "|---|---:|"]
    lines += [f"| {r['metric']} | {r['value']} |" for r in rows]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def read_rows() -> list[dict[str, str]]:
    with CSV.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.check:
        if not CSV.is_file():
            print(f"dyn-831: FAIL, {CSV.relative_to(ROOT)} missing", file=sys.stderr)
            return 1
        rows = read_rows()
        covered = []
        for r in rows:
            if r["note"] not in covered:
                covered.append(r["note"])
        if tuple(covered) != NOTES:
            print("dyn-831: FAIL, the per-figure CSV does not cover exactly NOTES", file=sys.stderr)
            return 1
    else:
        rows = measure()
    summary = summarize(rows)
    want = {
        CSV: render_csv(rows, FIELDS),
        SUMMARY: render_csv(summary, ("metric", "value")),
        NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(summary)),
    }
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-831: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-831: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-831: wrote {CSV.relative_to(ROOT)}, {SUMMARY.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
