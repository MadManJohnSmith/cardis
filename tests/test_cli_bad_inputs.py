"""Bad-input cases of the CLI contract: a full disk behind stdout, and
``python -m catpart.edit`` on files that are not CATIA containers."""

from __future__ import annotations

import errno
import io
import json
import sys

import pytest

from catpart import _cli_contract, cli
from catpart._cli_contract import quiet_broken_pipe, quiet_broken_pipe_json
from catpart.edit import main as main_edit


class _FullStdout:
    def write(self, text: str) -> int:
        raise OSError(errno.ENOSPC, "No space left on device")

    def flush(self) -> None:
        pass

    def fileno(self) -> int:
        raise io.UnsupportedOperation("no descriptor")


class _FullAtFlush(_FullStdout):
    def flush(self) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")


def _print_one(_argv=None) -> int:
    sys.stdout.write("{}\n")
    return 0


@pytest.mark.parametrize("decorator", [quiet_broken_pipe, quiet_broken_pipe_json])
def test_full_stdout_exits_one_with_one_line(monkeypatch, capsys, decorator) -> None:
    monkeypatch.setattr(_cli_contract.sys, "stdout", _FullStdout())
    assert decorator(_print_one)() == 1
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    if decorator is quiet_broken_pipe_json:
        assert json.loads(lines[0])["error_class"] == "io-error"
    else:
        assert lines[0].startswith("cardis: error: cannot write standard output")


@pytest.mark.parametrize(
    "entry", ["main_export", "main_render", "main_rewrite", "main_properties"]
)
def test_json_commands_report_a_full_stdout_as_json(monkeypatch, capsys, entry) -> None:
    monkeypatch.setattr(_cli_contract.sys, "stdout", _FullAtFlush())
    assert getattr(cli, entry)(["--help"]) == 1
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["error_class"] == "io-error"


def test_full_disk_on_a_named_file_is_not_swallowed() -> None:
    def main(_argv=None) -> int:
        raise OSError(errno.ENOSPC, "No space left on device", "mesh.ply")

    with pytest.raises(OSError):
        quiet_broken_pipe(main)()


@pytest.mark.parametrize(
    "data", [b"", b"V5_CFV2\0", b"plain text, long enough to pass the size check"]
)
def test_edit_refuses_non_catia_input(tmp_path, capsys, data: bytes) -> None:
    source = tmp_path / "bad.CATPart"
    source.write_bytes(data)
    assert main_edit([str(source)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err)["error_class"] == "edit-refused"
