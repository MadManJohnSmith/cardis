"""Every path and command that docs/agents/START.md cites must exist (N-901, #933)."""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START = ROOT / "docs" / "agents" / "START.md"
REPO_PATH = re.compile(r"(?:\.github|docs|manifests|port|scripts|src|tests)/[\w./-]*\w")


def _spans() -> list[str]:
    return re.findall(r"`([^`]+)`", START.read_text(encoding="utf-8"))


def test_entry_files_link_start_in_first_five_lines() -> None:
    for name in ("AGENTS.md", "CLAUDE.md"):
        lines = (ROOT / name).read_text(encoding="utf-8").splitlines()[:5]
        assert any("docs/agents/START.md" in line for line in lines), name


def test_paths_in_start_exist() -> None:
    paths = {path for span in _spans() for path in REPO_PATH.findall(span)}
    assert "scripts/agents/claim.py" in paths
    assert not [path for path in sorted(paths) if not (ROOT / path).exists()]


def test_commands_in_start_can_be_run() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    console = pyproject["project"]["scripts"]
    broken = []
    for span in _spans():
        command = span.split()[0]
        if command.startswith("catpart-") and command not in console:
            broken.append(span)
        elif command.startswith("scripts/") and not os.access(ROOT / command, os.X_OK):
            broken.append(f"{span} (not executable: call it with python)")
    assert not broken
