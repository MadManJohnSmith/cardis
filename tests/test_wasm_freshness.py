"""Unit tests for the cross-OS WASM freshness check (scripts/check_wasm_freshness.py).

Verifies:
- The committed WASM packages match the current Rust source tree digest.
- Modifying any file under ``port/src/`` (in an isolated temp copy, never
  mutating tracked files) causes the freshness check to fail with a clear
  rebuild instruction.
- Divergence between ``port/pkg/`` and ``site/viewer/pkg/`` or drifted JS/TS
  bindings fails the freshness check.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import check_wasm_freshness as freshness  # noqa: E402


def _require_node() -> bool:
    return os.environ.get("GEOMETRY_PARITY_REQUIRE") == "1"


def _copy_minimal_repo(tmp_path: Path) -> Path:
    """Copy port/src, Cargo files, port/pkg, and site/viewer/pkg into tmp_path."""
    repo = tmp_path / "repo"
    shutil.copytree(REPO_ROOT / "port" / "src", repo / "port" / "src")
    shutil.copy2(REPO_ROOT / "port" / "Cargo.toml", repo / "port" / "Cargo.toml")
    shutil.copy2(REPO_ROOT / "port" / "Cargo.lock", repo / "port" / "Cargo.lock")
    shutil.copytree(REPO_ROOT / "port" / "pkg", repo / "port" / "pkg")
    shutil.copytree(REPO_ROOT / "site" / "viewer" / "pkg", repo / "site" / "viewer" / "pkg")
    return repo


def test_source_digest_changes_when_rust_source_changes(tmp_path: Path) -> None:
    repo = _copy_minimal_repo(tmp_path)
    before = freshness.compute_source_digest(repo / "port")
    assert len(before) == 64

    lib_rs = repo / "port" / "src" / "lib.rs"
    lib_rs.write_text(lib_rs.read_text(encoding="utf-8") + "\n// touch\n", encoding="utf-8")
    after = freshness.compute_source_digest(repo / "port")
    assert after != before


def test_freshness_passes_on_clean_tree_and_fails_on_stale_source(tmp_path: Path) -> None:
    if shutil.which("node") is None:
        if _require_node():
            pytest.fail("GEOMETRY_PARITY_REQUIRE=1 but node is not on PATH")
        return

    # 1. Clean repo passes.
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "check_wasm_freshness.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"freshness check failed on clean tree:\n{proc.stderr}"

    # 2. Modifying a file under port/src/ in a temp copy fails with rebuild instruction.
    repo = _copy_minimal_repo(tmp_path)
    target = repo / "port" / "src" / "geometry" / "framed_brep.rs"
    target.write_text(target.read_text(encoding="utf-8") + "\n// stale edit\n", encoding="utf-8")

    stale = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "check_wasm_freshness.py"),
            "--repo-root",
            str(repo),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert stale.returncode != 0
    assert "does not match current Rust source digest" in stale.stderr
    assert "scripts/rebuild_wasm.sh" in stale.stderr


def test_freshness_detects_pkg_sync_and_binding_drift(tmp_path: Path) -> None:
    if shutil.which("node") is None:
        if _require_node():
            pytest.fail("GEOMETRY_PARITY_REQUIRE=1 but node is not on PATH")
        return

    repo = _copy_minimal_repo(tmp_path)
    check_dir = tmp_path / "wasm-pack-check"
    shutil.copytree(repo / "port" / "pkg", check_dir)

    # Matching check-dir passes.
    _, errors = freshness.check_freshness(repo, check_dir=check_dir)
    assert not errors, errors

    # Drifted JS binding in check-dir fails.
    (check_dir / "port.js").write_text("// drifted\n", encoding="utf-8")
    _, errors = freshness.check_freshness(repo, check_dir=check_dir)
    assert any("port.js" in err for err in errors), errors

    # Diverged site/viewer/pkg fails.
    (repo / "site" / "viewer" / "pkg" / "port.d.ts").write_text("// drifted\n", encoding="utf-8")
    _, errors = freshness.check_freshness(repo)
    assert any("port.d.ts" in err for err in errors), errors
