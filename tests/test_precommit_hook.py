"""scripts/hooks/pre-commit blocks a bad evidence note at `git commit`."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
COPIED = (
    "scripts/hooks/pre-commit",
    "scripts/agents/check_catia_binaries.py",
    "scripts/agents/check_note_figures.py",
    "scripts/agents/check_recount_policy.py",
    "scripts/agents/dyn_ids.py",
)
CATIA_MAGIC = b"V5_CFV2\x00"
GOOD = "---\nsources:\n  - docs/evidence/data/x.csv\n---\n# dyn-9001: x\n\n## Result\n\n42 parts.\n"
NOTE = "docs/evidence/2099-01-01-dyn-9001-x.md"


class Repo:
    def __init__(self, path: Path) -> None:
        self.path = path

    def git(self, *args: str, env_override: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        if env_override:
            env.update(env_override)
        return subprocess.run(["git", *identity, *args], cwd=self.path, capture_output=True, text=True, env=env)

    def commit(self, files: dict[str, str | bytes]) -> subprocess.CompletedProcess[str]:
        for name, content in files.items():
            target = self.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                target.write_bytes(content)
            else:
                target.write_text(content, encoding="utf-8")
        self.git("add", "-A")
        return self.git("commit", "-q", "-m", "x")


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    made = Repo(tmp_path)
    for name in COPIED:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    for name in ("docs/evidence/dyn-ids.csv", "docs/agents/recount-baseline.txt"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        first = (ROOT / name).read_text(encoding="utf-8").splitlines()[0]
        (tmp_path / name).write_text(first + "\n" if name.endswith(".csv") else "", encoding="utf-8")
    bin_dir = tmp_path / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "python").symlink_to(sys.executable)
    (bin_dir / "ruff").write_text('#!/bin/sh\necho "ruff $*"\n! grep BAD\n', encoding="utf-8")
    (bin_dir / "ruff").chmod(0o755)
    (tmp_path / ".gitignore").write_text(".venv/\n__pycache__/\n", encoding="utf-8")
    made.git("init", "-q")
    made.git("add", "-A")
    assert made.git("commit", "-q", "-m", "base").returncode == 0
    made.git("config", "core.hooksPath", "scripts/hooks")
    return made


def test_a_sourced_note_commits(repo: Repo) -> None:
    done = repo.commit({"docs/evidence/data/x.csv": "parts\n42\n", NOTE: GOOD})
    assert done.returncode == 0, done.stderr


def test_a_figure_without_a_source_is_blocked(repo: Repo) -> None:
    done = repo.commit({"docs/evidence/data/x.csv": "parts\n42\n", NOTE: GOOD.replace("42", "185")})
    assert done.returncode != 0
    assert "integer 185 is not in the sources" in done.stderr and "[note figures]" in done.stderr


def test_a_reused_dyn_id_is_blocked(repo: Repo) -> None:
    data = {"docs/evidence/data/x.csv": "parts\n42\n"}
    done = repo.commit({**data, NOTE: GOOD, NOTE.replace("-x.md", "-y.md"): GOOD})
    assert done.returncode != 0 and "[dyn ids]" in done.stderr


def test_a_note_from_before_the_rule_may_be_amended(repo: Repo) -> None:
    done = repo.commit({"docs/evidence/2026-12-01-dyn-9002-old.md": "# old\n\n## Result\n\n185 parts.\n"})
    assert done.returncode == 0, done.stderr


def test_ruff_sees_only_the_staged_python_files(repo: Repo) -> None:
    done = repo.commit({"src/a.py": "BAD\n"})
    assert done.returncode != 0
    assert "--stdin-filename src/a.py" in done.stderr and "[ruff]" in done.stderr


@pytest.mark.parametrize(("staged", "on_disk", "commits"), [("BAD\n", "x = 1\n", False), ("x = 1\n", "BAD\n", True)])
def test_ruff_reads_what_is_staged(repo: Repo, staged: str, on_disk: str, commits: bool) -> None:
    (repo.path / "a.py").write_text(staged, encoding="utf-8")
    repo.git("add", "a.py")
    (repo.path / "a.py").write_text(on_disk, encoding="utf-8")
    assert (repo.git("commit", "-q", "-m", "x").returncode == 0) == commits


@pytest.mark.parametrize("move", [("rm", "-q"), ("mv",)])
def test_a_listed_recount_note_cannot_leave_docs_evidence(repo: Repo, move: tuple[str, ...]) -> None:
    note, listed = "docs/evidence/2026-12-01-dyn-9002-recount.md", "docs/agents/recount-baseline.txt"
    text = "# old\n\n## Result\n\n185 parts.\n"
    assert repo.commit({note: text, listed: Path(note).name + "\n"}).returncode == 0
    assert repo.git(*move, note, *(["docs/old.md"] if move == ("mv",) else [])).returncode == 0
    done = repo.git("commit", "-q", "-m", "x")
    assert done.returncode != 0 and "[recount policy]" in done.stderr


def test_a_name_added_to_the_recount_baseline_is_checked(repo: Repo) -> None:
    done = repo.commit({"docs/agents/recount-baseline.txt": "2026-12-01-dyn-9002-recount.md\n"})
    assert done.returncode != 0 and "[recount policy]" in done.stderr


def test_a_missing_environment_fails_instead_of_skipping(repo: Repo) -> None:
    shutil.rmtree(repo.path / ".venv")
    assert repo.commit({"README.md": "x\n"}).returncode == 0
    done = repo.commit({"src/a.py": "x = 1\n"})
    assert done.returncode != 0 and "no .venv with ruff" in done.stderr


@pytest.mark.parametrize(
    "filename",
    [
        "part.CATPart",
        "part.catpart",
        "asm.CATProduct",
        "asm.catproduct",
        "shape.catshape",
        "shape.CATShape",
        "drawing.catdrawing",
        "drawing.CATDrawing",
        "mesh.cgr",
        "mesh.CGR",
        "legacy.model",
        "legacy.MODEL",
    ],
)
def test_forbidden_catia_suffixes_are_blocked(repo: Repo, filename: str) -> None:
    done = repo.commit({filename: "plain text\n"})
    assert done.returncode != 0
    assert "[binary guard]" in done.stderr
    assert filename in done.stderr


def test_renamed_catia_magic_blob_is_blocked(repo: Repo) -> None:
    done = repo.commit({"renamed.bin": CATIA_MAGIC + b"\x00" * 32})
    assert done.returncode != 0
    assert "[binary guard]" in done.stderr
    assert "renamed.bin" in done.stderr


@pytest.mark.parametrize(
    ("staged", "on_disk", "commits"),
    [
        (CATIA_MAGIC + b"payload", b"clean text\n", False),
        (b"clean text\n", CATIA_MAGIC + b"payload", True),
    ],
)
def test_binary_guard_reads_staged_blob_not_working_tree(
    repo: Repo,
    staged: bytes,
    on_disk: bytes,
    commits: bool,
) -> None:
    target = repo.path / "renamed.bin"
    target.write_bytes(staged)
    repo.git("add", "renamed.bin")
    target.write_bytes(on_disk)
    done = repo.git("commit", "-q", "-m", "x")
    assert (done.returncode == 0) == commits
    if not commits:
        assert "[binary guard]" in done.stderr


def test_binary_guard_blocks_without_venv(repo: Repo) -> None:
    shutil.rmtree(repo.path / ".venv")
    done_suffix = repo.commit({"part.CATPart": "x\n"})
    assert done_suffix.returncode != 0 and "[binary guard]" in done_suffix.stderr
    repo.git("reset", "-q", "--hard", "HEAD")
    (repo.path / "part.CATPart").unlink(missing_ok=True)

    done_magic = repo.commit({"renamed.bin": CATIA_MAGIC + b"rest"})
    assert done_magic.returncode != 0 and "[binary guard]" in done_magic.stderr


def test_binary_guard_handles_deletions_and_symlinks(repo: Repo) -> None:
    assert repo.commit({"docs/note.txt": "hello\n"}).returncode == 0
    assert repo.git("rm", "-q", "docs/note.txt").returncode == 0
    assert repo.git("commit", "-q", "-m", "delete").returncode == 0

    (repo.path / "safe_link").symlink_to("nonexistent_target")
    repo.git("add", "safe_link")
    assert repo.git("commit", "-q", "-m", "safe symlink").returncode == 0

    (repo.path / "bad_link.CATPart").symlink_to("nonexistent_target")
    repo.git("add", "bad_link.CATPart")
    done = repo.git("commit", "-q", "-m", "bad symlink")
    assert done.returncode != 0 and "[binary guard]" in done.stderr


def test_binary_guard_fails_closed_without_any_python(repo: Repo, tmp_path: Path) -> None:
    shutil.rmtree(repo.path / ".venv")
    minimal_bin = tmp_path / "minimal_bin"
    minimal_bin.mkdir()
    for tool in ("git", "dirname"):
        found = shutil.which(tool)
        assert found is not None
        (minimal_bin / tool).symlink_to(found)
    (repo.path / "README.md").write_text("hi\n", encoding="utf-8")
    repo.git("add", "README.md")
    done = repo.git("commit", "-q", "-m", "x", env_override={"PATH": str(minimal_bin)})
    assert done.returncode != 0
    assert "[binary guard]" in done.stderr
    assert "no python3 interpreter found" in done.stderr
