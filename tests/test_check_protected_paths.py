"""Tests for the protected-path guard (N-921, #942).

`scripts/agents/check_protected_paths.py` checks a PR's changed paths
against `docs/agents/protected-paths.txt` as it stands at the base.  Each
case builds a small git repo whose base commit carries this repo's real
rules file and one file per rule, then applies one fixture diff as the head.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "agents" / "check_protected_paths.py"
RULES = ROOT / "docs" / "agents" / "protected-paths.txt"

sys.path.insert(0, str(SCRIPT.parent))

import check_protected_paths as guard  # noqa: E402

HISTORY = '{"row": 1}\n{"row": 2}\n{"row": 3}\n'
NOTE = "# dyn-7 note (2026-12-01)\n\nBody.\n"
BASE = {
    "docs/adr/0001-fitness-protocol.md": "# ADR-0001\n",
    "manifests/corpus-manifest.csv": "sha256,split\n",
    ".github/workflows/ci.yml": "name: CI\n",
    "scripts/agents/check_refs.py": "# checker\n",
    "port/rust-toolchain.toml": "[toolchain]\n",
    "port/pkg/port.js": "// built\n",
    "site/viewer/pkg/port.js": "// built\n",
    "fitness/history.jsonl": HISTORY,
    "fitness/heldout-v2/history.jsonl": HISTORY,
    "fitness/reports/r1.json": "{}\n",
    "docs/evidence/data/dyn-7.csv": "a,b\n1,2\n",
    "docs/evidence/2026-12-01-dyn-7.md": NOTE,
    "docs/evidence/marathon/w1-progress.md": "# w1\n",
    "src/catpart/free.py": "X = 1\n",
}


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", *args],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


def write(root: Path, files: dict[str, str | None]) -> None:
    for path, text in files.items():
        if text is None:
            (root / path).unlink()
        else:
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")


def make_repo(root: Path, head: dict[str, str | None], *, renames: dict[str, str] | None = None,
              rules: str | None = None) -> Path:
    """A repo whose HEAD^1 is BASE plus the rules file, and whose HEAD applies `head`."""
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    write(root, {**BASE, guard.RULES_PATH: RULES.read_text(encoding="utf-8") if rules is None else rules})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    for old, new in (renames or {}).items():
        (root / new).parent.mkdir(parents=True, exist_ok=True)
        git(root, "mv", old, new)
    write(root, head)
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", "head")
    return root


def findings(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    rc = guard.main(["--repo", str(root)])
    return rc, capsys.readouterr().out


# The five cases the issue names as "Done when".

def test_editing_an_adr_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = findings(make_repo(tmp_path, {"docs/adr/0001-fitness-protocol.md": "# ADR-0001 (edited)\n"}), capsys)
    assert rc == 1
    assert "docs/adr/0001-fitness-protocol.md: edited, but the path is frozen" in out


def test_editing_an_agent_script_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = findings(make_repo(tmp_path, {"scripts/agents/check_refs.py": "# edited\n"}), capsys)
    assert rc == 1
    assert "scripts/agents/check_refs.py: edited, but the path is frozen" in out


def test_appending_a_history_row_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = findings(make_repo(tmp_path, {"fitness/history.jsonl": HISTORY + '{"row": 4}\n'}), capsys)
    assert rc == 0, out
    assert "no protected path broken" in out


def test_rewriting_history_row_3_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = HISTORY.replace('{"row": 3}', '{"row": 33}') + '{"row": 4}\n'
    rc, out = findings(make_repo(tmp_path, {"fitness/heldout-v2/history.jsonl": text}), capsys)
    assert rc == 1
    assert "fitness/heldout-v2/history.jsonl: edited before its end" in out
    assert '"row"' not in out  # contents are never printed


def test_deleting_an_evidence_csv_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = findings(make_repo(tmp_path, {"docs/evidence/data/dyn-7.csv": None}), capsys)
    assert rc == 1
    assert "docs/evidence/data/dyn-7.csv: deleted, but the path is add-only" in out


def test_appending_a_dated_section_to_a_note_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = NOTE + "\n## Addendum (2026-12-13): a later count\n\nMore.\n"
    rc, out = findings(make_repo(tmp_path, {"docs/evidence/2026-12-01-dyn-7.md": text}), capsys)
    assert rc == 0, out


# The other edges of each mode.

@pytest.mark.parametrize(
    "head",
    [
        {"docs/evidence/2026-12-01-dyn-7.md": NOTE + "\nMore text with no heading.\n"},
        {"docs/evidence/2026-12-01-dyn-7.md": NOTE + "\n## Later update\n\nNo date.\n"},
        {"docs/evidence/2026-12-01-dyn-7.md": NOTE.replace("Body.", "Body, edited.")},
        {"docs/evidence/2026-12-01-dyn-7.md": None},
    ],
    ids=["undated-text", "undated-heading", "edit-in-place", "delete"],
)
def test_note_changes_that_fail(tmp_path: Path, capsys: pytest.CaptureFixture[str], head: dict[str, str | None]) -> None:
    rc, _ = findings(make_repo(tmp_path, head), capsys)
    assert rc == 1


@pytest.mark.parametrize(
    "head",
    [
        {"docs/evidence/2026-12-13-new-note.md": "# New\n"},
        {"docs/evidence/data/dyn-8.csv": "a\n"},
        {"fitness/reports/r2.json": "{}\n"},
        {"docs/evidence/marathon/w1-progress.md": "# w1, rewritten\n"},  # only top-level notes are append-dated
        {"src/catpart/free.py": "X = 2\n"},
    ],
    ids=["new-note", "new-data-csv", "new-report", "marathon-note", "free-path"],
)
def test_changes_that_pass(tmp_path: Path, capsys: pytest.CaptureFixture[str], head: dict[str, str | None]) -> None:
    rc, out = findings(make_repo(tmp_path, head), capsys)
    assert rc == 0, out


@pytest.mark.parametrize(
    "head",
    [
        {"docs/adr/0011-new.md": "# ADR-0011\n"},
        {"manifests/corpus-manifest.csv": "sha256,split\nabc,dev\n"},
        {".github/workflows/new.yml": "name: x\n"},
        {"port/rust-toolchain.toml": "[toolchain]\nchannel = 'x'\n"},
        {"port/pkg/port.js": "// rebuilt\n"},
        {"site/viewer/pkg/port.js": None},
        {"fitness/history.jsonl": None},
        {"fitness/reports/r1.json": '{"x": 1}\n'},
        {"docs/evidence/data/dyn-7.csv": "a,b\n1,3\n"},
    ],
    ids=["new-adr", "manifest-edit", "new-workflow", "toolchain", "pkg-edit", "pkg-delete",
         "history-delete", "report-edit", "data-edit"],
)
def test_changes_that_fail(tmp_path: Path, capsys: pytest.CaptureFixture[str], head: dict[str, str | None]) -> None:
    rc, _ = findings(make_repo(tmp_path, head), capsys)
    assert rc == 1


def test_renaming_an_evidence_csv_is_a_delete(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_repo(tmp_path, {}, renames={"docs/evidence/data/dyn-7.csv": "docs/evidence/data/dyn-7-renamed.csv"})
    rc, out = findings(root, capsys)
    assert rc == 1
    assert "docs/evidence/data/dyn-7.csv: deleted" in out
    assert "dyn-7-renamed.csv" not in out  # the new path is an add, which passes


def test_rules_come_from_the_base(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    loosened = RULES.read_text(encoding="utf-8").replace("frozen        docs/adr/**\n", "")
    root = make_repo(tmp_path, {guard.RULES_PATH: loosened, "docs/adr/0001-fitness-protocol.md": "# edited\n"})
    rc, out = findings(root, capsys)
    assert rc == 1
    assert "docs/agents/protected-paths.txt: edited, but the path is frozen" in out
    assert "docs/adr/0001-fitness-protocol.md: edited" in out


def test_empty_rules_file_at_the_base_enforces_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = findings(make_repo(tmp_path, {"docs/adr/0001-fitness-protocol.md": "# edited\n"}, rules="# none\n"), capsys)
    assert rc == 0, out
    assert "(0 rules)" in out


def test_missing_rules_file_at_the_base_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    write(root, {"docs/adr/0001.md": "# a\n"})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    write(root, {"docs/adr/0001.md": "# b\n"})
    git(root, "commit", "-qam", "head")
    assert guard.main(["--repo", str(root)]) == 0
    assert "no docs/agents/protected-paths.txt at" in capsys.readouterr().out


def test_annotations_are_warnings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_repo(tmp_path, {"docs/adr/0001-fitness-protocol.md": "# edited\n"})
    assert guard.main(["--repo", str(root), "--github-annotations"]) == 1
    assert "::warning file=docs/adr/0001-fitness-protocol.md,title=protected path::" in capsys.readouterr().out
    assert guard.main(["--repo", str(root), "--report-only"]) == 0
    assert "1 finding(s)" in capsys.readouterr().out


def test_malformed_rules_is_a_usage_error(tmp_path: Path) -> None:
    root = make_repo(tmp_path, {}, rules="frozen\nlocked docs/**\n")
    assert guard.main(["--repo", str(root)]) == 2


def test_glob_semantics() -> None:
    assert guard.glob_regex("docs/adr/**").match("docs/adr/a/b.md")
    assert guard.glob_regex("docs/evidence/*.md").match("docs/evidence/n.md")
    assert not guard.glob_regex("docs/evidence/*.md").match("docs/evidence/marathon/n.md")
    assert not guard.glob_regex("docs/adr/**").match("docs/adrx/a.md")
    assert guard.glob_regex("**/x.txt").match("x.txt") and guard.glob_regex("**/x.txt").match("a/b/x.txt")


def test_committed_rules_parse_and_each_matches_a_tracked_file() -> None:
    rules = guard.parse_rules(RULES.read_text(encoding="utf-8"))
    assert [r.mode for r in rules].count("frozen") == 8
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True).stdout.split()
    assert tracked, "the test runs in a git checkout"
    for rule in rules:
        assert any(rule.regex.match(p) for p in tracked), f"rule line {rule.line} matches no tracked file: {rule.glob}"


def test_text_added_to_the_last_line_of_a_note_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    unterminated = "# dyn-9\n\nCount: 1"
    root = make_repo(tmp_path, {"docs/evidence/2026-12-01-dyn-9.md": unterminated})
    write(root, {"docs/evidence/2026-12-01-dyn-9.md": unterminated + "## Addendum (2026-12-13)\n"})
    git(root, "commit", "-q", "-am", "glued")
    rc, out = findings(root, capsys)
    assert rc == 1
    assert "on its own line" in out

    write(root, {"docs/evidence/2026-12-01-dyn-9.md": unterminated + "\n\n## Addendum (2026-12-13)\n"})
    git(root, "commit", "-q", "-am", "own line")
    assert guard.main(["--repo", str(root), "--base", "HEAD~2"]) == 0
