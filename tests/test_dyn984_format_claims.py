"""The dyn-984 outcome file covers the open claims and backs what it says."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/triage"))

import build_dyn984_format_claims as build


def _row(outcome: str, claim: str = "X-1") -> dict:
    return {"page": "a.md", "claim_id": claim, "rates": claim, "outcome": outcome, "reason": ""}


def test_a_claim_without_a_row_is_reported():
    assert build.problems([], [], {("a.md", "X-1")})


def test_meets_bar_needs_a_rate_at_the_bar():
    low = [{"claim": "X-1", "measure": "m", "passed": "97", "of": "100"}]
    high = [{"claim": "X-1", "measure": "m", "passed": "98", "of": "100"}]
    claims = {("a.md", "X-1")}
    assert build.problems([_row("meets-bar")], low, claims)
    assert not build.problems([_row("meets-bar")], high, claims)


def test_open_rows_and_paragraphs_are_found(tmp_path):
    page = tmp_path / "docs/format/a.md"
    page.parent.mkdir(parents=True)
    page.write_text(
        "| ID | Claim | Label | Scope |\n|---|---|---|---|\n"
        "| X-1 | c | open | s |\n| X-2 | c | established | s |\n\n"
        "- Space flag **(candidate)**: text\n",
        encoding="utf-8",
    )
    assert build.open_claims(tmp_path) == {("a.md", "X-1"), ("a.md", "Space flag")}
