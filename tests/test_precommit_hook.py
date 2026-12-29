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

    def git(self, *args: str, env_overrides: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        if env_overrides:
            env.update(env_overrides)
        return subprocess.run(["git", *identity, *args], cwd=self.path, capture_output=True, text=True, env=env)

    def commit(
        self,
        files: dict[str, str | bytes],
        *,
        env_overrides: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        for name, content in files.items():
            target = self.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                target.write_bytes(content)
            else:
                target.write_text(content, encoding="utf-8")
        self.git("add", "-A")
        return self.git("commit", "-q", "-m", "x", env_overrides=env_overrides)


def _stub_rustfmt_env(bin_root: Path) -> dict[str, str]:
    fake_bin = bin_root / "fake_rust_bin"
    fake_bin.mkdir(exist_ok=True)
    stub = fake_bin / "rustfmt"
    stub.write_text(
        '#!/bin/sh\n'
        'input=$(cat)\n'
        'case "$input" in\n'
        '  *SYNTAX_ERR*) echo "error: expected item" >&2; exit 1 ;;\n'
        '  *BAD*) echo "Diff in <stdin>:1: cwd=$(pwd) args=$*" ;;\n'
        'esac\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return {"PATH": f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}"}


def _path_without_rustfmt(bin_root: Path) -> str:
    dirs: list[str] = []
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        p = Path(entry)
        if (p / "rustfmt").exists():
            if any((p / tool).exists() for tool in ("git", "bash", "sh", "dirname")):
                clean = bin_root / f"no_rustfmt_bin_{len(dirs)}"
                clean.mkdir(exist_ok=True)
                for item in p.iterdir():
                    if item.name != "rustfmt" and not (clean / item.name).exists():
                        (clean / item.name).symlink_to(item)
                dirs.append(str(clean))
        else:
            dirs.append(entry)
    return os.pathsep.join(dirs)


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


def test_rustfmt_allows_formatted_staged_rust_file(repo: Repo, tmp_path_factory: pytest.TempPathFactory) -> None:
    env = _stub_rustfmt_env(tmp_path_factory.mktemp("rust_bin"))
    done = repo.commit({"port/src/lib.rs": "pub fn ok() {}\n"}, env_overrides=env)
    assert done.returncode == 0, done.stderr


def test_rustfmt_blocks_unformatted_staged_rust_file(repo: Repo, tmp_path_factory: pytest.TempPathFactory) -> None:
    env = _stub_rustfmt_env(tmp_path_factory.mktemp("rust_bin"))
    done = repo.commit({"port/src/sub/mod.rs": "BAD\n"}, env_overrides=env)
    assert done.returncode != 0
    assert "[rustfmt]" in done.stderr
    assert "args=--check --edition 2024" in done.stderr
    assert f"cwd={repo.path / 'port'}" in done.stderr
    assert "port/src/sub/mod.rs" in done.stderr


@pytest.mark.parametrize(
    "name",
    [
        "part.CATPart",
        "part.catpart",
        "asm.CATProduct",
        "asm.catproduct",
        "surf.CatShape",
        "surf.catshape",
        "dwg.CATDrawing",
        "dwg.catdrawing",
        "mesh.CGR",
        "mesh.cgr",
        "legacy.Model",
        "legacy.model",
    ],
)
def test_catia_binary_suffixes_are_blocked(repo: Repo, name: str) -> None:
    done = repo.commit({name: b"not even catia bytes"})
    assert done.returncode != 0
    assert "[binary guard]" in done.stderr and name in done.stderr


def test_renamed_catia_magic_blob_is_blocked(repo: Repo) -> None:
    done = repo.commit({"data/disguised.bin": CATIA_MAGIC + b"rest of payload"})
    assert done.returncode != 0
    assert "[binary guard]" in done.stderr and "data/disguised.bin" in done.stderr


@pytest.mark.parametrize(
    ("staged", "on_disk", "commits"),
    [("BAD\n", "pub fn ok() {}\n", False), ("pub fn ok() {}\n", "BAD\n", True)],
)
def test_rustfmt_reads_what_is_staged(
    repo: Repo,
    tmp_path_factory: pytest.TempPathFactory,
    staged: str,
    on_disk: str,
    commits: bool,
) -> None:
    env = _stub_rustfmt_env(tmp_path_factory.mktemp("rust_bin"))
    target = repo.path / "port" / "src" / "lib.rs"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(staged, encoding="utf-8")
    repo.git("add", "port/src/lib.rs")
    target.write_text(on_disk, encoding="utf-8")
    done = repo.git("commit", "-q", "-m", "x", env_overrides=env)
    assert (done.returncode == 0) == commits, done.stderr


def test_rustfmt_skips_deleted_rust_files(repo: Repo, tmp_path_factory: pytest.TempPathFactory) -> None:
    env = _stub_rustfmt_env(tmp_path_factory.mktemp("rust_bin"))
    assert repo.commit({"port/src/old.rs": "pub fn ok() {}\n"}, env_overrides=env).returncode == 0
    assert repo.git("rm", "-q", "port/src/old.rs").returncode == 0
    done = repo.git("commit", "-q", "-m", "delete old", env_overrides=env)
    assert done.returncode == 0, done.stderr


def test_missing_rustfmt_fails_instead_of_skipping(repo: Repo, tmp_path_factory: pytest.TempPathFactory) -> None:
    env = {"PATH": _path_without_rustfmt(tmp_path_factory.mktemp("no_rust_bin"))}
    done = repo.commit({"port/src/lib.rs": "pub fn ok() {}\n"}, env_overrides=env)
    assert done.returncode != 0
    assert "rustfmt not found on PATH" in done.stderr
    assert "port/rust-toolchain.toml" in done.stderr


def test_rust_only_commit_succeeds_without_venv(repo: Repo, tmp_path_factory: pytest.TempPathFactory) -> None:
    shutil.rmtree(repo.path / ".venv")
    env = _stub_rustfmt_env(tmp_path_factory.mktemp("rust_bin"))
    done = repo.commit({"port/src/lib.rs": "pub fn ok() {}\n"}, env_overrides=env)
    assert done.returncode == 0, done.stderr


def test_rustfmt_blocks_on_nonzero_exit(repo: Repo, tmp_path_factory: pytest.TempPathFactory) -> None:
    env = _stub_rustfmt_env(tmp_path_factory.mktemp("rust_bin"))
    done = repo.commit({"port/src/broken.rs": "SYNTAX_ERR\n"}, env_overrides=env)
    assert done.returncode != 0
    assert "[rustfmt]" in done.stderr
    assert "port/src/broken.rs" in done.stderr
    assert "error: expected item" in done.stderr


@pytest.mark.parametrize(
    ("staged", "on_disk", "commits"),
    [
        (CATIA_MAGIC + b"staged", b"clean text\n", False),
        (b"clean text\n", CATIA_MAGIC + b"working tree", True),
    ],
)
def test_binary_guard_reads_what_is_staged(repo: Repo, staged: bytes, on_disk: bytes, commits: bool) -> None:
    target = repo.path / "blob.bin"
    target.write_bytes(staged)
    repo.git("add", "blob.bin")
    target.write_bytes(on_disk)
    done = repo.git("commit", "-q", "-m", "x")
    assert (done.returncode == 0) == commits
    if not commits:
        assert "[binary guard]" in done.stderr


@pytest.mark.parametrize(
    "files",
    [
        {"fixture.CATPart": b"placeholder"},
        {"renamed.dat": CATIA_MAGIC + b"payload"},
    ],
)
def test_catia_binary_is_blocked_without_venv(repo: Repo, files: dict[str, bytes]) -> None:
    shutil.rmtree(repo.path / ".venv")
    done = repo.commit(files)
    assert done.returncode != 0
    assert "[binary guard]" in done.stderr
    assert "no .venv with ruff" not in done.stderr


@pytest.mark.parametrize(
    ("header", "commits"),
    [
        (b"CLEANHDR", True),
        (CATIA_MAGIC, False),
    ],
)
def test_binary_guard_handles_large_staged_blobs(repo: Repo, header: bytes, commits: bool) -> None:
    payload = header + b"\x00" * (256 * 1024)
    done = repo.commit({"large.bin": payload})
    assert (done.returncode == 0) == commits
    if not commits:
        assert "[binary guard]" in done.stderr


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
    done = repo.git("commit", "-q", "-m", "x", env_overrides={"PATH": str(minimal_bin)})
    assert done.returncode != 0
    assert "[binary guard]" in done.stderr
    assert "no python3 interpreter found" in done.stderr
