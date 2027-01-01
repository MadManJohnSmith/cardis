"""A reader that closes the pipe early (``cardis inspect x | head``) ends the CLI quietly."""

from __future__ import annotations

import errno
import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from catpart import _cli_contract
from fixtures_gen import build_fixture

ROOT = Path(__file__).resolve().parents[1]

COMMANDS = [
    ("catpart", "inspect"),
    ("catpart", "describe"),
    ("catpart", "describe", "--json"),
    ("catpart", "properties"),
    ("catpart", "export", "-o", "out.ply"),
    ("catpart", "render", "-o", "out.png"),
    ("catpart.describe",),
]


@pytest.mark.parametrize("command", COMMANDS, ids=" ".join)
def test_closed_stdout_pipe_prints_no_traceback(tmp_path: Path, command) -> None:
    part = tmp_path / "part.CATPart"
    part.write_bytes(build_fixture("part", variant="geometry"))
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    env.pop("PYTHONUNBUFFERED", None)
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        proc = subprocess.run(
            [sys.executable, "-m", *command, str(part)],
            stdout=write_end,
            stderr=subprocess.PIPE,
            cwd=tmp_path,
            env=env,
            text=True,
            timeout=120,
        )
    finally:
        os.close(write_end)
    assert "Traceback" not in proc.stderr, proc.stderr
    assert "BrokenPipeError" not in proc.stderr, proc.stderr
    assert proc.returncode == 1


def test_closed_stdout_pipe_on_help() -> None:
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    env.pop("PYTHONUNBUFFERED", None)
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "catpart", "inspect", "--help"],
            stdout=write_end,
            stderr=subprocess.PIPE,
            env=env,
            text=True,
            timeout=120,
        )
    finally:
        os.close(write_end)
    assert "BrokenPipeError" not in proc.stderr, proc.stderr
    assert proc.returncode == 1


@pytest.mark.parametrize("module", ["catpart.diff", "catpart.assembly"])
def test_closed_stdout_pipe_in_module_clis(tmp_path: Path, module: str) -> None:
    part = tmp_path / "part.CATProduct"
    part.write_bytes(build_fixture("product"))
    args = [str(part), str(part)] if module == "catpart.diff" else [str(part)]
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    env.pop("PYTHONUNBUFFERED", None)
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        proc = subprocess.run(
            [sys.executable, "-m", module, *args],
            stdout=write_end,
            stderr=subprocess.PIPE,
            env=env,
            text=True,
            timeout=120,
        )
    finally:
        os.close(write_end)
    assert "BrokenPipeError" not in proc.stderr, proc.stderr
    assert proc.returncode == 1


class _EinvalStdout(io.StringIO):
    """Stdout as Windows behaves once the reader has gone: EINVAL, no filename."""

    def __init__(self, failing: str) -> None:
        super().__init__()
        self.failing = failing

    def write(self, text: str) -> int:
        if self.failing == "write":
            raise OSError(errno.EINVAL, "Invalid argument")
        return super().write(text)

    def flush(self) -> None:
        if self.failing == "flush":
            raise OSError(errno.EINVAL, "Invalid argument")


@pytest.mark.parametrize("failing", ["write", "flush"])
def test_windows_einval_on_closed_pipe_is_quiet(monkeypatch, failing: str) -> None:
    monkeypatch.setattr(_cli_contract, "_WINDOWS", True)
    monkeypatch.setattr(sys, "stdout", _EinvalStdout(failing))

    @_cli_contract.quiet_broken_pipe
    def main() -> int:
        print("x")
        return 0

    assert main() == 1


@pytest.mark.parametrize(
    "windows, filename", [(True, "bad?name"), (False, None)], ids=["bad-path", "posix"]
)
def test_other_einval_errors_still_raise(monkeypatch, windows: bool, filename) -> None:
    monkeypatch.setattr(_cli_contract, "_WINDOWS", windows)

    @_cli_contract.quiet_broken_pipe
    def main() -> int:
        raise OSError(errno.EINVAL, "Invalid argument", filename)

    with pytest.raises(OSError):
        main()
