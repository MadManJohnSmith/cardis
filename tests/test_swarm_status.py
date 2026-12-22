"""scripts/agents/swarm_status.py on real worktrees and a real process."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "agents"))

import swarm_status as ss  # noqa: E402

HOUR_AGO = str(int(time.time()) - 3600)
ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_AUTHOR_DATE": f"{HOUR_AGO} +0000",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_COMMITTER_DATE": f"{HOUR_AGO} +0000",
}


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    root = tmp_path / "main"

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=ENV)

    root.mkdir()
    git("init", "-q", "-b", "main")
    (root / ".gitignore").write_text(".runtime/\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "one")
    git("worktree", "add", "-q", "-b", "agent/a", str(tmp_path / "a"))
    git("worktree", "add", "-q", "-b", "agent/b", str(root / "nested-b"))
    (root / ".git" / "info" / "exclude").write_text("nested-b/\n", encoding="utf-8")
    return root


def lines_of(out: str) -> dict[str, str]:
    return {line.split()[1]: line for line in out.splitlines() if line.startswith(("LIVE", "QUIET"))}


def lines(capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    return lines_of(capsys.readouterr().out)


def test_a_dead_swarm_is_quiet(clone: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert ss.main(["--root", str(clone), "--no-vm"]) == 1
    seen = lines(capsys)
    assert set(seen) == {"main", "agent/a", "agent/b"}
    assert all(line.startswith("QUIET") for line in seen.values())
    assert "unpushed 1" in seen["agent/a"]


def test_a_process_makes_only_its_own_worktree_live(clone: Path, capsys: pytest.CaptureFixture[str]) -> None:
    child = subprocess.Popen(["sleep", "60"], cwd=clone / "nested-b")
    try:
        assert ss.main(["--root", str(clone), "--no-vm"]) == 0
    finally:
        child.kill()
        child.wait()
    out = capsys.readouterr().out
    assert "sleep 60" in out
    assert [line.split()[1] for line in out.splitlines() if line.startswith("LIVE")] == ["agent/b"]


@pytest.mark.parametrize("name", ["new.txt", ".runtime/arm/parts.jsonl"])
def test_a_recent_write_makes_a_worktree_live(clone: Path, name: str, capsys: pytest.CaptureFixture[str]) -> None:
    written = clone.parent / "a" / name
    written.parent.mkdir(parents=True, exist_ok=True)
    written.write_text("x", encoding="utf-8")
    assert ss.main(["--root", str(clone), "--no-vm"]) == 0
    seen = lines(capsys)
    assert seen["agent/a"].startswith("LIVE") and seen["agent/b"].startswith("QUIET")


@pytest.mark.parametrize(
    ("output", "rc", "alive", "code"),
    [
        ("gate RUNNING | última salida hace 3s | ok", 0, True, 0),
        ("gate DEAD (sin proceso y sin rc) | última salida hace 90s | RUNNING", 0, False, 1),
        ("VM buildvm: TERMINATED. No corre ningún trabajo.", 3, False, 1),
        ("ssh: connect to host 192.0.2.1 port 22: Connection timed out", 255, None, 2),
    ],
)
def test_vm_jobs(
    clone: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, output: str, rc: int, alive: bool | None, code: int
) -> None:
    stub = tmp_path / "cloud-build"
    stub.write_text(f"#!/bin/sh\necho '{output}'\nexit {rc}\n", encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    assert ss.vm_jobs() == (alive, output if alive is not None else f"UNKNOWN: {output}")
    assert ss.main(["--root", str(clone)]) == code


def test_a_worktree_with_no_commit_does_not_hide_the_others(clone: Path, capsys: pytest.CaptureFixture[str]) -> None:
    subprocess.run(
        ["git", "-C", str(clone), "worktree", "add", "-q", "--orphan", "-b", "new", str(clone.parent / "new")], check=True
    )
    assert ss.main(["--root", str(clone), "--no-vm"]) == 2
    out = capsys.readouterr().out
    assert "UNKNOWN new " in out and set(lines_of(out)) == {"main", "agent/a", "agent/b"}
