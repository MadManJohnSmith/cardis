"""Tests for the evidence-note scaffold (N-932, #948).

`scripts/agents/new_note.py` writes a note, a builder with `--check`, the
builder's first output and the rows of the id and check registries.  Each
test scaffolds into a small git repo under tmp_path, so nothing here
depends on the notes of this repo.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "agents"))

import check_refs  # noqa: E402
import dyn_ids  # noqa: E402
import new_note  # noqa: E402

cr = new_note._checks_registry()
DATE = "2026-12-13"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A git repo with what the scaffold reads: both registries and ADR-0008."""
    (tmp_path / "docs" / "evidence").mkdir(parents=True)
    (tmp_path / "docs" / "adr").mkdir()
    (tmp_path / "scripts" / "triage").mkdir(parents=True)
    (tmp_path / dyn_ids.CSV_PATH).write_text(",".join(dyn_ids.COLUMNS) + "\n", encoding="utf-8")
    (tmp_path / new_note.ADR_0008).write_text("# ADR-0008\n", encoding="utf-8")
    (tmp_path / new_note.REGISTRY).write_text(cr.dump([]), encoding="utf-8")
    (tmp_path / "docs" / "evidence" / "2026-12-01-dyn-41-earlier.md").write_text("# dyn-41\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    return tmp_path


def _run(repo: Path, script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(repo / script), *args], cwd=repo, capture_output=True, text=True, check=False
    )


def test_scaffolded_builder_check_passes_on_its_own_empty_output(repo: Path) -> None:
    n, p = new_note.scaffold(repo, "edge-fallback", 948, date=DATE, offline=True)
    assert n == 42
    assert p["note"].as_posix() == f"docs/evidence/{DATE}-dyn-42-edge-fallback.md"
    assert p["builder"].as_posix() == "scripts/triage/build_dyn42_edge_fallback.py"
    assert (repo / p["csv"]).read_text(encoding="utf-8") == "key,value\n"

    check = _run(repo, p["builder"], "--check")
    assert check.returncode == 0, check.stderr
    before = {k: (repo / v).read_bytes() for k, v in p.items()}
    assert _run(repo, p["builder"]).returncode == 0
    assert {k: (repo / v).read_bytes() for k, v in p.items()} == before


def test_note_has_the_sections_in_order_and_passes_the_refs_check(repo: Path) -> None:
    _, p = new_note.scaffold(repo, "edge-fallback", 948, date=DATE, offline=True)
    text = (repo / p["note"]).read_text(encoding="utf-8")
    headings = [ln[3:] for ln in text.splitlines() if ln.startswith("## ")]
    assert headings == list(new_note.SECTIONS)

    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "scaffold")
    findings, _ = check_refs.check_text(
        text, check_refs.Repo("HEAD", repo), lambda number: number == 948, base_dir="docs/evidence"
    )
    assert findings == []


def test_registries_take_the_new_rows(repo: Path) -> None:
    n, p = new_note.scaffold(repo, "edge-fallback", 948, date=DATE, offline=True)
    assert dyn_ids.check(repo) == []
    (row,) = [r for r in dyn_ids.load(repo) if r.id == n]
    assert (row.note, row.issue, row.date) == (p["note"].as_posix(), "948", DATE)

    registry = repo / new_note.REGISTRY
    assert cr.dump(cr.load(registry)) == registry.read_text(encoding="utf-8")
    (entry,) = cr.load(registry)
    assert entry.script == p["builder"].as_posix() and entry.args == ["--check"]
    assert entry.gated
    assert cr.accepts_check(repo / p["builder"])


@pytest.mark.parametrize("target", ["csv", "note"])
def test_builder_check_fails_when_an_output_drifts(repo: Path, target: str) -> None:
    _, p = new_note.scaffold(repo, "edge-fallback", 948, date=DATE, offline=True)
    path = repo / p[target]
    text = path.read_text(encoding="utf-8")
    path.write_text(text + "x,1\n" if target == "csv" else text.replace("|---|---|", "|---|---|\n| x | 1 |"),
                    encoding="utf-8")
    check = _run(repo, p["builder"], "--check")
    assert check.returncode == 1
    assert p[target].as_posix() in check.stderr
    assert _run(repo, p["builder"]).returncode == 0
    assert _run(repo, p["builder"], "--check").returncode == 0


def test_result_table_is_generated_from_the_built_rows(repo: Path) -> None:
    _, p = new_note.scaffold(repo, "edge-fallback", 948, date=DATE, offline=True)
    builder = repo / p["builder"]
    builder.write_text(
        builder.read_text(encoding="utf-8").replace(
            "    return []\n", '    return [{"key": "a|b", "value": "3"}, {"key": "c", "value": "4"}]\n'
        ),
        encoding="utf-8",
    )
    assert _run(repo, p["builder"], "--check").returncode == 1
    assert _run(repo, p["builder"]).returncode == 0
    assert (repo / p["csv"]).read_text(encoding="utf-8") == "key,value\na|b,3\nc,4\n"
    begin, end = new_note.markers(42)
    note = (repo / p["note"]).read_text(encoding="utf-8")
    table = note.split(begin + "\n", 1)[1].split(end, 1)[0]
    assert table == "| key | value |\n|---|---|\n| a\\|b | 3 |\n| c | 4 |\n"
    assert _run(repo, p["builder"], "--check").returncode == 0


@pytest.mark.parametrize(
    ("topic", "date"), [("Edge_Fallback", DATE), ("edge--fallback", DATE), ("edge", "20261213")]
)
def test_rejects_a_bad_topic_or_date(repo: Path, topic: str, date: str) -> None:
    with pytest.raises(SystemExit):
        new_note.scaffold(repo, topic, 948, date=date, offline=True)
    assert not list((repo / "scripts" / "triage").glob("build_*.py"))
