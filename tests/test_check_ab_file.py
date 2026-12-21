"""Tests for the A/B file guard (N-941, #953)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "agents" / "check_ab_file.py"

sys.path.insert(0, str(SCRIPT.parent))
import check_ab_file as guard  # noqa: E402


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


def make_repo(root: Path, head: dict[str, str | None]) -> tuple[Path, str, str]:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    write(root, {"src/catpart/geometry/x.py": "X = 1\n"})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    base = git(root, "rev-parse", "HEAD")
    write(root, head)
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", "head")
    head_sha = git(root, "rev-parse", "HEAD")
    return root, base, head_sha


def make_repo_with_ab(
    tmp_path: Path, ab_text: str, *, base_sha: str | None = None, head_sha: str | None = None
) -> tuple[Path, str, str]:
    """A repo whose PR changes a watched file and adds one ab-*.csv."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    write(root, {"src/catpart/geometry/x.py": "X = 1\n"})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    base = git(root, "rev-parse", "HEAD")
    write(root, {"src/catpart/geometry/x.py": "X = 2\n"})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "head")
    code_head = git(root, "rev-parse", "HEAD")
    name = (
        f"docs/evidence/data/ab-{base_sha or base[:7]}-{head_sha or code_head[:7]}"
        "-dyn126-regression-200.csv"
    )
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(ab_text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "ab")
    return root, base, git(root, "rev-parse", "HEAD")


def run(root: Path, base: str, head: str, *, event: Path | None = None) -> tuple[int, str]:
    import io
    import contextlib
    args = ["--repo", str(root), "--base", base, "--head", head]
    if event is not None:
        args += ["--event", str(event)]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = guard.main(args)
    return rc, buf.getvalue()


def test_no_watched_passes(tmp_path: Path) -> None:
    repo, base, head = make_repo(tmp_path / "repo", {"README.md": "hi\n"})
    rc, out = run(repo, base, head)
    assert rc == 0, out


def test_missing_ab_fails(tmp_path: Path) -> None:
    repo, base, head = make_repo(tmp_path / "repo", {"src/catpart/geometry/x.py": "X = 2\n"})
    rc, out = run(repo, base, head)
    assert rc == 1, out


def test_clean_ab_passes(tmp_path: Path) -> None:
    repo, base, head = make_repo(tmp_path / "repo", {
        "src/catpart/geometry/x.py": "X = 2\n",
    })
    # add ab file in a second commit? Simpler: include ab file in head
    # Rebuild with ab file present
    root = tmp_path / "repo2"
    root.mkdir()
    git(root, "init", "-q")
    write(root, {"src/catpart/geometry/x.py": "X = 1\n"})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    base = git(root, "rev-parse", "HEAD")
    ab = f"docs/evidence/data/ab-{base[:7]}-HEADSHA-dyn126-regression-200.csv".replace("HEADSHA", "0" * 7)
    # need actual head sha; do two-step
    write(root, {"src/catpart/geometry/x.py": "X = 2\n"})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "head")
    head = git(root, "rev-parse", "HEAD")
    ab = f"docs/evidence/data/ab-{base[:7]}-{head[:7]}-dyn126-regression-200.csv"
    (root / "docs/evidence/data").mkdir(parents=True, exist_ok=True)
    (root / ab).write_text("sha256,base_status,head_status,change\nabc,pass,pass,same\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "ab")
    head = git(root, "rev-parse", "HEAD")
    rc, out = run(root, base, head)
    assert rc == 0, out


def test_lost_fails(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    write(root, {"src/catpart/geometry/x.py": "X = 1\n"})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    base = git(root, "rev-parse", "HEAD")
    write(root, {"src/catpart/geometry/x.py": "X = 2\n"})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "head")
    head = git(root, "rev-parse", "HEAD")
    ab = f"docs/evidence/data/ab-{base[:7]}-{head[:7]}-dyn126-regression-200.csv"
    (root / "docs/evidence/data").mkdir(parents=True, exist_ok=True)
    (root / ab).write_text("sha256,base_status,head_status,change\nabc,pass,fail,lost\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "ab")
    head = git(root, "rev-parse", "HEAD")
    rc, out = run(root, base, head)
    assert rc == 1, out


def test_empty_ab_file_fails(tmp_path: Path) -> None:
    repo, base, head = make_repo_with_ab(tmp_path, "")
    rc, out = run(repo, base, head)
    assert rc == 1, out
    assert "no data rows" in out


def test_header_only_ab_file_fails(tmp_path: Path) -> None:
    repo, base, head = make_repo_with_ab(tmp_path, "sha256,base_status,head_status,change\n")
    rc, out = run(repo, base, head)
    assert rc == 1, out
    assert "no data rows" in out


def test_ab_file_without_change_column_fails(tmp_path: Path) -> None:
    repo, base, head = make_repo_with_ab(tmp_path, "sha256,base_status,head_status\nabc,pass,pass\n")
    rc, out = run(repo, base, head)
    assert rc == 1, out
    assert "change" in out


def test_wrong_base_sha_in_name_fails(tmp_path: Path) -> None:
    repo, base, head = make_repo_with_ab(
        tmp_path, "sha256,base_status,head_status,change\nabc,pass,pass,same\n", base_sha="0" * 7
    )
    rc, out = run(repo, base, head)
    assert rc == 1, out


def test_head_sha_not_on_branch_fails(tmp_path: Path) -> None:
    repo, base, head = make_repo_with_ab(
        tmp_path, "sha256,base_status,head_status,change\nabc,pass,pass,same\n", head_sha="0" * 7
    )
    rc, out = run(repo, base, head)
    assert rc == 1, out


def test_override_passes(tmp_path: Path) -> None:
    repo, base, head = make_repo(tmp_path / "repo", {"src/catpart/geometry/x.py": "X = 2\n"})
    event = tmp_path / "event.json"
    import json
    event.write_text(json.dumps({"pull_request": {"labels": [{"name": "owner-approved"}]}}), encoding="utf-8")
    rc, out = run(repo, base, head, event=event)
    assert rc == 0, out
