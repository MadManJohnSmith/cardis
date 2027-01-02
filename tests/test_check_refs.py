"""Tests for the reference checker (N-930, #946).

`scripts/agents/check_refs.py` checks the references in an issue, a PR
body or a new evidence note against the repo at one git ref.  Each rule has
one fixture under `tests/fixtures/check_refs/` with references that resolve
and references that do not; the checker runs on a small git repo built here,
so the tests do not depend on the files of this repo.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "agents" / "check_refs.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "check_refs"

sys.path.insert(0, str(SCRIPT.parent))

import check_refs as checker  # noqa: E402

MOD_PY = "\n".join(
    ["LIMIT = 3", *[""] * 8, "def helper(x):", "    return x", *[""] * 6,
     "class Box:", "", "    def size(self):", "        return LIMIT"]
) + "\n"
FILES = {
    "src/pkg/mod.py": MOD_PY,
    "port/src/lib.rs": "// lib\npub fn detect_kind() -> u8 {\n    0\n}\n",
    "docs/evidence/2026-01-01-dyn-7-note.md": "# dyn-7\n",
    "docs/evidence/data/dyn-7.csv": "a,b\n",
    "docs/evidence/2026-01-01-forensics.md": "# Forensics (dyn-52, 2026-01-01)\n\n# dyn-53 later\n",
    "docs/evidence/2026-01-02-recount.md": "# dyn-60: recount of dyn-61\n",
    "scripts/triage/recount_dyn12.py": "",
}
EXISTING_ISSUES = {1, 2}


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


@pytest.fixture(scope="module")
def mini_repo(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("repo")
    git(root, "init", "-q")
    for path, text in FILES.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


@pytest.fixture(scope="module")
def repo(mini_repo) -> checker.Repo:
    return checker.Repo("HEAD", mini_repo)


def findings(name: str, repo: checker.Repo) -> list[tuple[str, str]]:
    text = (FIXTURES / name).read_text(encoding="utf-8")
    found, _ = checker.check_text(text, repo, lambda n: n in EXISTING_ISSUES)
    return [(f.rule, f.message) for f in found]


def test_mod_py_line_numbers_match_the_fixtures():
    lines = MOD_PY.splitlines()
    assert lines[9].startswith("def helper") and lines[17].startswith("class Box")
    assert lines[19].strip().startswith("def size")


def test_path_rule(repo):
    found = findings("path.md", repo)
    assert len(found) == 1, found
    rule, message = found[0]
    assert rule == "path" and "`src/l3.py` does not exist" in message


def test_path_rule_suggests_the_same_file_name_elsewhere(repo):
    found, _ = checker.check_text("`src/mod.py`", repo)
    assert "same name at: src/pkg/mod.py" in found[0].message


def test_symbol_rule(repo):
    found = findings("symbol.md", repo)
    assert found == [("symbol", "`src/pkg/mod.py::missing`: no definition of `missing` in src/pkg/mod.py")]


def test_line_rule(repo):
    found = findings("line.md", repo)
    assert [rule for rule, _ in found] == ["line", "line", "line"], found
    joined = "\n".join(message for _, message in found)
    assert "`src/pkg/mod.py::helper` (L30): defined at L10" in joined
    assert "`size` (L40): no definition within 5 lines" in joined
    assert "`port/src/lib.rs` (L500) is past the end of the file (4 lines)" in joined


def test_issue_rule(repo):
    assert findings("issue.md", repo) == [("issue", "#999 is not an issue or PR of the repo")]


def test_issue_rule_unknown_answer_is_a_note_not_a_finding(repo):
    found, notes = checker.check_text("See #5.", repo, lambda n: None)
    assert found == [] and notes == ["#5 not checked: GitHub lookup failed"]


def test_evidence_rule(repo):
    found = findings("evidence.md", repo)
    assert found == [("evidence", "`docs/evidence/2026-01-02-gone.md` does not exist at HEAD")]


def test_dyn_rule(repo):
    found = findings("dyn.md", repo)
    assert [(rule, message.split()[0]) for rule, message in found] == [
        ("dyn", "dyn-404"), ("dyn", "dyn-53"), ("dyn", "dyn-61")
    ], found


REAL_BASELINES = ROOT / "fitness" / "baselines.json"


def real_baselines() -> list[checker.Baseline]:
    doc = json.loads(REAL_BASELINES.read_text(encoding="utf-8"))
    return [checker.Baseline(b["id"], b["count"], b["total"]) for b in doc["baselines"] if b["pct"] is not None]


def test_rate_rule_flags_an_invented_l2_rate_against_the_committed_baselines(repo):
    # N-942 "Done when": a PR body with an invented "L2 94.1%" is flagged.
    text = (FIXTURES / "rate.md").read_text(encoding="utf-8")
    found, _ = checker.check_text(text, repo, baselines=real_baselines())
    rates = [(f.line, f.message.split()[0]) for f in found if f.rule == "rate"]
    assert rates == [(4, "94.1%"), (6, "60.87%"), (14, "47.3%")], found
    assert "matches no rate in fitness/baselines.json" in found[0].message


def test_rate_rule_is_off_without_baselines(repo):
    found, _ = checker.check_text("L2 94.1%", repo)
    assert found == []


def test_baseline_matches_at_the_printed_precision():
    l2 = checker.Baseline("L2-dev", 1280, 1381)  # 92.6865...
    assert all(l2.matches(p) for p in ("93", "92.7", "92.69", "92.686"))
    assert not any(l2.matches(p) for p in ("92.6", "92.68", "92.687", "94.1"))


def test_cli_checks_rates_in_the_pr_body_only(mini_repo, tmp_path):
    (mini_repo / "fitness").mkdir()
    (mini_repo / "fitness" / "baselines.json").write_text(json.dumps({"baselines": [
        {"id": "L2-dev", "count": 1280, "total": 1381, "pct": "92.69"},
        {"id": "L3-decoded", "count": 14, "total": 23, "pct": None},
    ]}), encoding="utf-8")
    base = git(mini_repo, "rev-parse", "HEAD")
    git(mini_repo, "add", "-A")
    git(mini_repo, "commit", "-q", "-m", "baselines")
    try:
        event = tmp_path / "event.json"
        event.write_text(json.dumps({"pull_request": {"body": "L2 92.69%, then L2 94.1%."}}), encoding="utf-8")
        proc = run(mini_repo, "--event", str(event))
        assert proc.returncode == 1 and "PR body:1: [rate] 94.1% matches no rate" in proc.stdout
        assert "92.69%" not in proc.stdout
        assert run(mini_repo, "-", stdin="L2 94.1%\n").returncode == 0  # not a PR body
        assert run(mini_repo, "--rates", "-", stdin="L2 94.1%\n").returncode == 1
    finally:
        git(mini_repo, "reset", "-q", "--hard", base)
    proc = run(mini_repo, "--rates", "-", stdin="L2 94.1%\n")
    assert proc.returncode == 0 and "rates not checked: no fitness/baselines.json at HEAD" in proc.stdout


def run(mini_repo: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(mini_repo), "--no-github", *args],
        input=stdin, capture_output=True, text=True, check=False,
    )


def test_cli_exit_codes_and_report_only(mini_repo):
    bad = "`src/l3.py`\n"
    assert run(mini_repo, "-", stdin="`src/pkg/mod.py`\n").returncode == 0
    proc = run(mini_repo, "-", stdin=bad)
    assert proc.returncode == 1 and "stdin:1: [path]" in proc.stdout
    proc = run(mini_repo, "--report-only", "--github-annotations", "-", stdin=bad)
    assert proc.returncode == 0 and "(report-only)" in proc.stdout
    assert "::warning title=check_refs path::" in proc.stdout
    assert run(mini_repo).returncode == 2


def test_cli_reads_the_pr_body_from_the_event(mini_repo, tmp_path):
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"body": "See dyn-404."}}), encoding="utf-8")
    proc = run(mini_repo, "--event", str(event), "--github-annotations")
    assert proc.returncode == 1
    assert "PR body:1: [dyn]" in proc.stdout
    assert "::error title=check_refs dyn::" in proc.stdout


def test_cli_checks_notes_added_since_a_base(mini_repo):
    base = git(mini_repo, "rev-parse", "HEAD")
    note = mini_repo / "docs" / "evidence" / "2026-01-03-dyn-8-new.md"
    note.write_text("Data: [csv](data/dyn-7.csv), `data/dyn-9.csv` and dyn-8.\n", encoding="utf-8")
    git(mini_repo, "add", "-A")
    git(mini_repo, "commit", "-q", "-m", "note")
    try:
        proc = run(mini_repo, "--notes-added-since", base, "--github-annotations")
        assert proc.returncode == 1, proc.stdout
        assert "docs/evidence/2026-01-03-dyn-8-new.md:1: [path] `data/dyn-9.csv`" in proc.stdout
        assert "::error file=docs/evidence/2026-01-03-dyn-8-new.md,line=1," in proc.stdout
        assert "dyn-7.csv" not in proc.stdout.replace("data/dyn-9.csv", "")
    finally:
        git(mini_repo, "reset", "-q", "--hard", base)


@pytest.mark.parametrize(
    "prefix,suffix",
    [
        ("```x``` is a literal\n", ""),
        ("```\n```python\n```\n", ""),
        ("````\n```\n````\n", ""),
        ("Use `<!--` here.\n", "\n<!-- t -->"),
        ("```\n<!--\n```\n", "\n<!-- end -->"),
        ("<!-- never closed\n", ""),
    ],
)
def test_markup_does_not_hide_a_later_reference(prefix: str, suffix: str) -> None:
    text = f"{prefix}see `src/nope.py`{suffix}"
    assert [number for number, line in checker.visible_lines(text) if "nope" in line]


def test_comments_and_fences_are_still_skipped() -> None:
    text = "a <!-- x --> b\n<!--\nhidden\n-->\n~~~\nfenced\n```\nstill\n~~~\nc"
    assert [line for _, line in checker.visible_lines(text) if line] == ["a  b", "c"]
