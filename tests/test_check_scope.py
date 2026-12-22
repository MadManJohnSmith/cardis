"""Tests for the scope guard (N-920, #941)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "agents"))
import check_scope as guard  # noqa: E402

SPEC = {
    "allowed_paths": ["src/ok.py", "tests/**", "manifests/**"],
    "done_check": "true",
    "metric_effect": "none",
    "size": "S",
}
BODY = f"Do it.\n\n```agent-spec\n{json.dumps(SPEC)}\n```\n"


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", *args],
        capture_output=True, check=True,
    )


@pytest.fixture
def check(tmp_path: Path, monkeypatch):
    """Commit ``files`` (None deletes) on a base with two files, and run the guard."""

    def _check(
        files: dict[str, str | None],
        *,
        body: str = BODY,
        labels: tuple[str, ...] = (),
        closes: dict[int, str] | None = None,
    ) -> int:
        bodies = {1: body} if closes is None else closes
        monkeypatch.setattr(guard.issue_spec, "fetch_body", bodies.__getitem__)
        root = tmp_path / "repo"
        root.mkdir()
        git(root, "init", "-q")
        for step in ({"README.md": "read me\n", "src/ok.py": "X = 1\n"}, files):
            for name, text in step.items():
                path = root / name
                if text is None:
                    path.unlink()
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(text, encoding="utf-8")
            git(root, "add", "-A")
            git(root, "commit", "-q", "-m", "step")
        event = tmp_path / "event.json"
        event.write_text(
            json.dumps({"pull_request": {
                "labels": [{"name": name} for name in labels],
                "body": "\n".join(f"Closes #{number}" for number in bodies),
            }}),
            encoding="utf-8",
        )
        return guard.main(["--repo", str(root), "--event", str(event)])

    return _check


def test_changes_inside_the_scope_pass(check) -> None:
    assert check({"src/ok.py": "X = 2\n", "tests/a/test_ok.py": "pass\n"}) == 0


def test_a_file_outside_the_scope_fails_unless_overridden(check, capsys) -> None:
    assert check({"src/ok.py": "X = 2\n", "docs/new.md": "hi\n"}) == 1
    assert "docs/new.md" in capsys.readouterr().out


def test_the_override_label_passes(check) -> None:
    assert check({"docs/new.md": "hi\n"}, labels=("scope-override",)) == 0


def test_a_default_forbidden_path_fails_even_when_allowed(check) -> None:
    assert check({"manifests/x.csv": "a,b\n"}) == 1


def test_a_delete_outside_the_scope_fails(check) -> None:
    assert check({"README.md": None}) == 1


def test_a_rename_into_the_scope_still_deletes_its_source(check, capsys) -> None:
    assert check({"README.md": None, "tests/readme.md": "read me\n"}) == 1
    assert "README.md" in capsys.readouterr().out


def test_an_issue_without_a_spec_has_no_scope(check) -> None:
    assert check({"docs/new.md": "hi\n"}, body="Just prose.") == 0


def test_an_invalid_spec_is_an_error(check) -> None:
    assert check({"src/ok.py": "X = 2\n"}, body="```agent-spec\n{}\n```\n") == 2


def test_the_scope_is_what_the_closed_issues_allow_together(check) -> None:
    docs = BODY.replace("src/ok.py", "docs/note.md")
    closes = {7: "no spec here", 1: BODY, 2: docs}
    assert check({"src/ok.py": "X = 2\n", "docs/note.md": "n\n"}, closes=closes) == 0


def test_an_issue_without_a_spec_does_not_widen_the_scope(check) -> None:
    assert check({"README.md": "changed\n"}, closes={7: "no spec here", 1: BODY}) == 1


def test_a_pr_that_closes_no_issue_fails(check) -> None:
    assert check({"src/ok.py": "X = 2\n"}, closes={}) == 1
