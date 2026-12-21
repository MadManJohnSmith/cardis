"""Tests for the scope guard (N-920, #941)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "agents" / "check_scope.py"

sys.path.insert(0, str(SCRIPT.parent))
import check_scope as guard  # noqa: E402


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


def make_repo(root: Path, head: dict[str, str | None]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    write(root, {"src/ok.py": "X = 1\n"})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    write(root, head)
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", "head")
    return root


SPEC = {
    "allowed_paths": ["src/ok.py", "tests/test_ok.py"],
    "forbidden_paths": ["manifests/**"],
    "done_check": "true",
    "metric_effect": "none",
    "size": "S",
}


def run(root: Path, spec: dict, *, event: Path | None = None) -> tuple[int, str]:
    spec_path = root / "spec.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    args = ["--repo", str(root), "--spec-file", str(spec_path)]
    if event is not None:
        args += ["--event", str(event)]
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = guard.main(args)
    return rc, buf.getvalue()


def test_in_scope_passes(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo", {"src/ok.py": "X = 2\n", "tests/test_ok.py": "pass\n"})
    rc, out = run(repo, SPEC)
    assert rc == 0, out


def test_extra_file_fails(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo", {"src/ok.py": "X = 2\n", "README.md": "hi\n"})
    rc, out = run(repo, SPEC)
    assert rc == 1, out
    assert "README.md" in out


def test_forbidden_fails(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo", {"manifests/x.csv": "a,b\n"})
    rc, out = run(repo, SPEC)
    assert rc == 1, out


def test_delete_outside_allowed_fails(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    write(root, {"README.md": "read me\n", "src/ok.py": "X = 1\n"})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    (root / "README.md").unlink()
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "delete outside scope")
    rc, out = run(root, SPEC)
    assert rc == 1, out
    assert "README.md" in out


def test_rename_from_outside_into_allowed_fails(tmp_path: Path) -> None:
    # git diff --name-only reports only the destination of a rename; the
    # source (outside allowed_paths) must still be checked.
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    write(root, {"README.md": "read me\n", "src/ok.py": "X = 1\n", "tests/.keep": ""})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    git(root, "mv", "README.md", "tests/test_ok.py")
    git(root, "commit", "-q", "-m", "rename into scope")
    rc, out = run(root, SPEC)
    assert rc == 1, out
    assert "README.md" in out


def test_override_label_passes(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo", {"README.md": "hi\n"})
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"labels": [{"name": "scope-override"}]}}), encoding="utf-8")
    rc, out = run(repo, SPEC, event=event)
    assert rc == 0, out


def test_usage_error(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo", {})
    rc, out = run_missing(repo)
    assert rc == 2


def run_missing(root: Path) -> tuple[int, str]:
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = guard.main(["--repo", str(root)])
    return rc, buf.getvalue()
