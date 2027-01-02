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


def _path_without_tool(bin_root: Path, tool: str) -> str:
    dirs: list[str] = []
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        p = Path(entry)
        if (p / tool).exists():
            if any((p / keep).exists() for keep in ("git", "bash", "sh", "dirname")):
                clean = bin_root / f"no_{tool}_bin_{len(dirs)}"
                clean.mkdir(exist_ok=True)
                for item in p.iterdir():
                    if item.name != tool and not (clean / item.name).exists():
                        (clean / item.name).symlink_to(item)
                dirs.append(str(clean))
        else:
            dirs.append(entry)
    return os.pathsep.join(dirs)


def _path_without_rustfmt(bin_root: Path) -> str:
    return _path_without_tool(bin_root, "rustfmt")


STUB_SITE_CHROME = """\
import sys
from pathlib import Path

assert "--check" in sys.argv, f"expected --check, got {sys.argv}"
site = Path(__file__).resolve().parent.parent / "site"
stale = [
    p for p in sorted(site.rglob("*"))
    if p.is_file() and (p.suffix == ".html" or p.name in {"sitemap.xml", "robots.txt"})
    and "STALE" in p.read_text(encoding="utf-8")
]
if stale:
    for p in stale:
        print(f"stale chrome: {p.relative_to(site)}", file=sys.stderr)
    sys.exit(1)
"""

STUB_BUILD_EVIDENCE_DATA = """\
import sys
from pathlib import Path

assert "--check" in sys.argv, f"expected --check, got {sys.argv}"
root = Path(__file__).resolve().parent.parent
out_dir = root / "site" / "evidence-data"
if not out_dir.is_dir():
    sys.exit(0)
data_dir = root / "docs" / "evidence" / "data"
bad = []
for csv_file in sorted(data_dir.glob("*.csv")) if data_dir.is_dir() else []:
    json_file = out_dir / f"{csv_file.stem}.json"
    if not json_file.is_file() or json_file.read_text(encoding="utf-8") != csv_file.read_text(encoding="utf-8"):
        bad.append(csv_file.name)
for json_file in sorted(out_dir.glob("*.json")):
    if json_file.name == "manifest.json":
        if "STALE" in json_file.read_text(encoding="utf-8"):
            bad.append(json_file.name)
        continue
    csv_file = data_dir / f"{json_file.stem}.csv"
    if not csv_file.is_file() or json_file.read_text(encoding="utf-8") != csv_file.read_text(encoding="utf-8"):
        bad.append(json_file.name)
if bad:
    print("evidence data drift: " + ", ".join(bad), file=sys.stderr)
    sys.exit(1)
"""


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    made = Repo(tmp_path)
    for name in COPIED:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    (tmp_path / "scripts" / "site_chrome.py").write_text(STUB_SITE_CHROME, encoding="utf-8")
    (tmp_path / "scripts" / "build_evidence_data.py").write_text(STUB_BUILD_EVIDENCE_DATA, encoding="utf-8")
    for name in ("docs/evidence/dyn-ids.csv", "docs/agents/recount-baseline.txt"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        first = (ROOT / name).read_text(encoding="utf-8").splitlines()[0]
        (tmp_path / name).write_text(first + "\n" if name.endswith(".csv") else "", encoding="utf-8")
    bin_dir = tmp_path / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "python").symlink_to(sys.executable)
    (bin_dir / "ruff").write_text('#!/bin/sh\necho "ruff $*"\n! grep BAD\n', encoding="utf-8")
    (bin_dir / "ruff").chmod(0o755)
    (tmp_path / ".gitignore").write_text(".venv/\nnode_modules/\n__pycache__/\n", encoding="utf-8")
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


def test_binary_guard_reads_a_symlink_that_becomes_a_catia_file(repo: Repo) -> None:
    target = repo.path / "fixture.bin"
    target.symlink_to("nonexistent_target")
    repo.git("add", "fixture.bin")
    assert repo.git("commit", "-q", "-m", "symlink").returncode == 0

    target.unlink()
    target.write_bytes(CATIA_MAGIC + b"payload")
    repo.git("add", "fixture.bin")
    done = repo.git("commit", "-q", "-m", "now a file")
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


def test_pkg_sync_blocks_drifted_wasm_packages_and_passes_when_matched(repo: Repo) -> None:
    drifted = repo.commit(
        {
            "port/pkg/catpart_port.js": "export const v = 1;\n",
            "site/viewer/pkg/catpart_port.js": "export const v = 2;\n",
        }
    )
    assert drifted.returncode != 0
    assert "[pkg sync]" in drifted.stderr

    synced = repo.commit(
        {
            "port/pkg/catpart_port.js": "export const v = 2;\n",
            "site/viewer/pkg/catpart_port.js": "export const v = 2;\n",
        }
    )
    assert synced.returncode == 0, synced.stderr


def test_pkg_sync_triggers_from_site_viewer_pkg_without_venv(repo: Repo) -> None:
    shutil.rmtree(repo.path / ".venv")
    assert (
        repo.commit(
            {
                "port/pkg/catpart_port.js": "export const v = 1;\n",
                "site/viewer/pkg/catpart_port.js": "export const v = 1;\n",
            }
        ).returncode
        == 0
    )
    drifted = repo.commit({"site/viewer/pkg/catpart_port.js": "export const v = 9;\n"})
    assert drifted.returncode != 0
    assert "[pkg sync]" in drifted.stderr
    assert "no .venv with ruff" not in drifted.stderr


@pytest.mark.parametrize(
    "path",
    [
        "site/index.html",
        "site/es/index.html",
        "site/sitemap.xml",
        "site/robots.txt",
    ],
)
def test_site_chrome_blocks_stale_and_passes_when_clean_without_venv(repo: Repo, path: str) -> None:
    shutil.rmtree(repo.path / ".venv")
    stale = repo.commit({path: "STALE\n"})
    assert stale.returncode != 0
    assert "[site chrome]" in stale.stderr
    assert "no .venv with ruff" not in stale.stderr

    clean = repo.commit({path: "clean\n"})
    assert clean.returncode == 0, clean.stderr


def test_site_chrome_script_change_triggers_check(repo: Repo) -> None:
    assert repo.commit({"site/index.html": "clean\n"}).returncode == 0
    (repo.path / "site" / "index.html").write_text("STALE\n", encoding="utf-8")
    done = repo.commit({"scripts/site_chrome.py": STUB_SITE_CHROME + "# updated\n"})
    assert done.returncode != 0
    assert "[site chrome]" in done.stderr


def test_evidence_data_blocks_drift_and_passes_when_synced_without_venv(repo: Repo) -> None:
    shutil.rmtree(repo.path / ".venv")
    drifted = repo.commit(
        {
            "docs/evidence/data/claims.csv": "k,v\na,1\n",
            "site/evidence-data/claims.json": "k,v\na,0\n",
        }
    )
    assert drifted.returncode != 0
    assert "[evidence data]" in drifted.stderr
    assert "no .venv with ruff" not in drifted.stderr

    synced = repo.commit(
        {
            "docs/evidence/data/claims.csv": "k,v\na,1\n",
            "site/evidence-data/claims.json": "k,v\na,1\n",
        }
    )
    assert synced.returncode == 0, synced.stderr


def test_evidence_data_triggers_on_site_json_and_script(repo: Repo) -> None:
    assert (
        repo.commit(
            {
                "docs/evidence/data/claims.csv": "k,v\na,1\n",
                "site/evidence-data/claims.json": "k,v\na,1\n",
                "site/evidence-data/manifest.json": "ok\n",
            }
        ).returncode
        == 0
    )

    bad_manifest = repo.commit({"site/evidence-data/manifest.json": "STALE\n"})
    assert bad_manifest.returncode != 0
    assert "[evidence data]" in bad_manifest.stderr

    (repo.path / "site" / "evidence-data" / "manifest.json").write_text("STALE\n", encoding="utf-8")
    bad_script = repo.commit({"scripts/build_evidence_data.py": STUB_BUILD_EVIDENCE_DATA + "# updated\n"})
    assert bad_script.returncode != 0
    assert "[evidence data]" in bad_script.stderr


@pytest.mark.parametrize(
    "files",
    [
        {"site/index.html": "clean\n"},
        {"docs/evidence/data/x.csv": "parts\n42\n"},
    ],
)
def test_missing_python3_fails_instead_of_skipping(
    repo: Repo,
    tmp_path_factory: pytest.TempPathFactory,
    files: dict[str, str],
) -> None:
    shutil.rmtree(repo.path / ".venv")
    env = {"PATH": _path_without_tool(tmp_path_factory.mktemp("no_py3_bin"), "python3")}
    done = repo.commit(files, env_overrides=env)
    assert done.returncode != 0
    assert "python3 not found on PATH" in done.stderr


def _install_stub_eslint(repo: Repo) -> None:
    eslint = repo.path / "node_modules" / ".bin" / "eslint"
    eslint.parent.mkdir(parents=True, exist_ok=True)
    eslint.write_text(
        '#!/bin/sh\n'
        'echo "eslint $*"\n'
        '! grep -q "LINT_BAD"\n',
        encoding="utf-8",
    )
    eslint.chmod(0o755)


def test_js_checks_allow_valid_staged_script_esm_and_mjs_without_venv(repo: Repo) -> None:
    shutil.rmtree(repo.path / ".venv")
    _install_stub_eslint(repo)
    done = repo.commit(
        {
            "site/common.js": "var x = 1;\n",
            "site/viewer/embed.js": "export const ok = 1;\n",
            "tests/sample.mjs": "export function f() { return 1; }\n",
        }
    )
    assert done.returncode == 0, done.stderr


def test_js_syntax_blocks_invalid_staged_js(repo: Repo) -> None:
    _install_stub_eslint(repo)
    done = repo.commit({"site/viewer/embed.js": "export function broken( {\n"})
    assert done.returncode != 0
    assert "[js syntax]" in done.stderr
    assert "site/viewer/embed.js" in done.stderr


def test_eslint_blocks_lint_error_in_staged_js(repo: Repo) -> None:
    _install_stub_eslint(repo)
    done = repo.commit({"site/viewer/assembly_ui.js": "export const x = 'LINT_BAD';\n"})
    assert done.returncode != 0
    assert "[eslint]" in done.stderr
    assert "--stdin-filename site/viewer/assembly_ui.js" in done.stderr


@pytest.mark.parametrize(
    ("staged", "on_disk", "commits"),
    [
        ("export const x = 'LINT_BAD';\n", "export const x = 1;\n", False),
        ("export const x = 1;\n", "export const x = 'LINT_BAD';\n", True),
        ("export function broken( {\n", "export const x = 1;\n", False),
        ("export const x = 1;\n", "export function broken( {\n", True),
    ],
)
def test_js_checks_read_what_is_staged(repo: Repo, staged: str, on_disk: str, commits: bool) -> None:
    _install_stub_eslint(repo)
    target = repo.path / "site" / "viewer" / "embed.js"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(staged, encoding="utf-8")
    repo.git("add", "site/viewer/embed.js")
    target.write_text(on_disk, encoding="utf-8")
    done = repo.git("commit", "-q", "-m", "x")
    assert (done.returncode == 0) == commits, done.stderr


def test_js_checks_skip_excluded_generated_and_vendored_files(repo: Repo) -> None:
    done = repo.commit(
        {
            "port/pkg/port.js": "LINT_BAD syntax ( {\n",
            "site/viewer/pkg/port.js": "LINT_BAD syntax ( {\n",
            "site/viewer/three.module.min.js": "LINT_BAD syntax ( {\n",
        }
    )
    assert done.returncode == 0, done.stderr


def test_js_checks_skip_deleted_js_files(repo: Repo) -> None:
    _install_stub_eslint(repo)
    assert repo.commit({"site/old.js": "var ok = 1;\n"}).returncode == 0
    shutil.rmtree(repo.path / "node_modules")
    assert repo.git("rm", "-q", "site/old.js").returncode == 0
    done = repo.git("commit", "-q", "-m", "delete js")
    assert done.returncode == 0, done.stderr


def test_missing_eslint_fails_instead_of_skipping(repo: Repo) -> None:
    done = repo.commit({"site/common.js": "var ok = 1;\n"})
    assert done.returncode != 0
    assert "no node_modules/.bin/eslint" in done.stderr
    assert "npm ci" in done.stderr


def test_missing_node_fails_instead_of_skipping(repo: Repo, tmp_path_factory: pytest.TempPathFactory) -> None:
    _install_stub_eslint(repo)
    env = {"PATH": _path_without_tool(tmp_path_factory.mktemp("no_node_bin"), "node")}
    done = repo.commit({"site/common.js": "var ok = 1;\n"}, env_overrides=env)
    assert done.returncode != 0
    assert "node not found on PATH" in done.stderr

