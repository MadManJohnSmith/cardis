"""Figure provenance in evidence notes (N-931, #947, dyn-831).

`scripts/agents/check_note_figures.py` checks that every integer >= 10,
fraction and percentage in a note's Result section comes from the CSVs the
note declares in `sources:` front matter, or carries `[derived: ...]`.
The unit tests run on synthetic notes and CSVs; `test_new_notes_pass` is the
gate on the repo's own notes (dated NEW_NOTES_FROM or later, or declaring
`sources:`).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "agents"))

import check_note_figures as cnf  # noqa: E402
import new_note  # noqa: E402

CSV = """\
part,status,family,faces,share
a,pass,plane,12,0.25
b,pass,plane,30,0.5
c,fail,cone,100,0.125
d,fail,plane,7,1/4
e,pass,cone,1,40%
"""


def note(result: str, sources: str | None = "data/x.csv") -> str:
    head = f"---\nsources:\n  - {sources}\n---\n" if sources is not None else ""
    return f"{head}# dyn-1: test\n\n## Question\n\n99 questions.\n\n## Result\n\n{result}\n\n## Limits\n\n77 limits.\n"


def run(tmp_path: Path, result: str, **kw: str | None) -> cnf.Report:
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data" / "x.csv").write_text(CSV, encoding="utf-8")
    return cnf.check_text(note(result, **kw), tmp_path)


def flagged(report: cnf.Report) -> list[str]:
    return [f.message.split(" is not")[0] for f in report.findings]


# --- parsing ---------------------------------------------------------------


def test_front_matter_list_and_inline() -> None:
    assert cnf.declared_sources("---\nsources:\n  - a.csv\n  - 'b.csv'\n---\n# t\n") == ["a.csv", "b.csv"]
    assert cnf.declared_sources("---\nsources: [a.csv, b.csv]\n---\n") == ["a.csv", "b.csv"]
    assert cnf.declared_sources("# t\n---\nsources: [a.csv]\n---\n") is None
    assert cnf.declared_sources("---\nsources: [a.csv]\n") is None  # never closed


def test_result_sections_and_their_subsections_only() -> None:
    text = (
        "# t\n## Question\n11\n## Result 1: x\n12\n### detail\n13\n"
        "```sh\n# not a heading\n14\n```\n## Reading\n15\n## Results\n16\n# Top\n17\n"
    )
    assert [line for _, line in cnf.result_lines(text)] == ["12", "13", "16"]


def test_figures_extracted_and_skipped() -> None:
    lines = list(enumerate([
        "44 parts, 1,682/1,751 files, 12.5% and 7 % of 9; 3.25 s; 5 rows",
        "dyn-825 #807 L2 0x5f N-931 2026-12-14 V5R21 v1.99.1 (8d) 44th",
        "`123 in code` <!-- 456 --> [see](docs/x-789.md) 213,136,251..237,822,102",
        "about 18 [derived: 72/4] and 19",
    ], start=1))
    got = [(f.kind, f.text, f.line, f.derived) for f in cnf.figures(lines)]
    assert got == [
        ("integer", "44", 1, False),
        ("fraction", "1,682/1,751", 1, False),
        ("percent", "12.5%", 1, False),
        ("percent", "7 %", 1, False),
        ("integer", "213,136,251", 3, False),
        ("integer", "18", 4, True),
        ("integer", "19", 4, False),
    ]


# --- what the sources account for ------------------------------------------


def test_figures_the_sources_account_for_pass(tmp_path: Path) -> None:
    result = (
        "12 and 100 faces (cells), 150 faces in all (column sum), 107 on fails and "
        "49 on planes (group sums), 3/5 pass (value count over row count), 2/3 of the "
        "passes are planes (two-column count), 60% pass (100 * 3 / 5), 40% (percentage "
        "cell), 12.5% and 50% (share column x 100), 25% (cell 1/4), 18 [derived: 3 * 6]"
    )
    assert run(tmp_path, result).findings == []


def test_a_drifted_figure_is_flagged(tmp_path: Path) -> None:
    # The discriminating edge: each of these is one off a figure that passes.
    report = run(tmp_path, "151 faces in all, 108 on fails, 41% of one cell, 4/6 rows, 18 untagged")
    assert flagged(report) == ["integer 151", "integer 108", "percent 41%", "fraction 4/6", "integer 18"]


def test_the_strict_model_has_no_group_sums(tmp_path: Path) -> None:
    (tmp_path / "x.csv").write_text(CSV, encoding="utf-8")
    fig = cnf.figures([(1, "107 faces")])[0]
    assert cnf.Sources.from_paths([tmp_path / "x.csv"]).accounts_for(fig)
    assert not cnf.Sources.from_paths([tmp_path / "x.csv"], grouped=False).accounts_for(fig)


def test_figures_outside_result_are_not_checked(tmp_path: Path) -> None:
    assert run(tmp_path, "nothing here").findings == []


# --- note-level findings ------------------------------------------------------


def test_missing_front_matter_is_a_finding(tmp_path: Path) -> None:
    report = run(tmp_path, "12 faces", sources=None)
    assert [f.message.split(" (")[0] for f in report.findings] == [
        "no `sources:` list in front matter", "integer 12 is not in the sources; cite it or tag it [derived: <formula>]"
    ]


def test_a_missing_or_non_csv_source_is_a_finding(tmp_path: Path) -> None:
    assert flagged(run(tmp_path, "5 rows", sources="data/nope.csv")) == ["source data/nope.csv does not exist"]
    assert flagged(run(tmp_path, "5 rows", sources="data/x.md")) == ["source data/x.md"]


def test_no_result_section_is_a_finding(tmp_path: Path) -> None:
    text = "---\nsources: [data/x.csv]\n---\n# t\n## Measurements\n12\n"
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "x.csv").write_text(CSV, encoding="utf-8")
    assert [f.message for f in cnf.check_text(text, tmp_path).findings] == [
        "no Result section (a heading starting with 'Result')"
    ]


def test_scope_is_new_dates_or_declared_sources(tmp_path: Path) -> None:
    old, new, declared = (tmp_path / n for n in ("2026-12-01-a.md", f"{cnf.NEW_NOTES_FROM}-b.md", "2026-12-01-c.md"))
    old.write_text("# a\n", encoding="utf-8")
    new.write_text("# b\n", encoding="utf-8")
    declared.write_text("---\nsources: [x.csv]\n---\n# c\n", encoding="utf-8")
    assert [cnf.in_scope(p) for p in (old, new, declared)] == [False, True, True]


def test_the_scaffolded_note_passes(tmp_path: Path) -> None:
    p = new_note.paths(7, "edge-fallback", "2026-12-20")
    (tmp_path / p["csv"]).parent.mkdir(parents=True)
    (tmp_path / p["csv"]).write_text("key,value\n", encoding="utf-8")
    text = new_note.note_text(7, "edge-fallback", 1, "2026-12-20", "Edge fallback")
    assert cnf.declared_sources(text) == [p["csv"].as_posix()]
    assert cnf.check_text(text, tmp_path).findings == []


# --- the gate on this repo's notes ----------------------------------------------


def test_new_notes_pass() -> None:
    notes = cnf.new_notes(ROOT)
    assert ROOT / "docs/evidence/2026-12-15-dyn-831-figure-provenance.md" in notes
    failures = []
    for path in notes:
        for f in cnf.check_note(path, ROOT).findings:
            failures.append(f"{path.relative_to(ROOT)}:{f.line}: {f.message}")
    assert not failures, (
        "new evidence notes must declare `sources:` and every Result figure must come from them "
        "(scripts/agents/check_note_figures.py, dyn-831):\n" + "\n".join(failures)
    )


@pytest.mark.parametrize("inner", ["~~~", "``", "```python"])
def test_only_a_matching_marker_closes_a_fence(tmp_path: Path, inner: str) -> None:
    report = run(tmp_path, f"```\n{inner}\n```\n\n9999 parts")
    assert flagged(report) == ["integer 9999"]


def test_a_fence_that_never_closes_is_a_finding(tmp_path: Path) -> None:
    report = run(tmp_path, "12 parts\n\n```\n9999 parts")
    assert any("never closed" in f.message for f in report.findings)


def test_a_code_span_of_three_backticks_is_not_a_fence(tmp_path: Path) -> None:
    assert flagged(run(tmp_path, "``` `x` ``` is code\n\n9999 parts")) == ["integer 9999"]
