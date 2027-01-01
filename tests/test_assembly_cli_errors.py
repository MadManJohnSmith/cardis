"""Summary output, error exits and module entry of ``catpart.assembly``."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

import catpart.fixtures_assembly as fa
from catpart.assembly import AssemblyGraphError
from catpart.assembly import cli as assembly_cli


def _product(tmp_path) -> str:
    fixture = fa.fixture_assembly_canonical()
    fa.write_to_directory(fixture, tmp_path)
    return str(tmp_path / fixture.product_filename)


def test_summary_output(tmp_path, capsys) -> None:
    assert assembly_cli.main([_product(tmp_path), "--no-parts"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("root ")
    assert "parts 3)" in out
    assert "(with bbox 0)" in out
    assert "  unresolved " in out


@pytest.mark.parametrize(
    ("raised", "error_class"),
    [
        (AssemblyGraphError("bad graph"), "assembly-graph-error"),
        (ValueError("bad value"), "invalid-input"),
        (PermissionError("denied"), "unreadable-file"),
    ],
)
def test_build_failures_are_exit_1(monkeypatch, capsys, raised, error_class) -> None:
    def fail(*_args, **_kwargs):
        raise raised

    monkeypatch.setattr(assembly_cli, "build_assembly_graph", fail)
    assert assembly_cli.main(["x.CATProduct", "--json"]) == 1
    captured = capsys.readouterr()
    assert error_class in captured.out + captured.err
    assert str(raised) in captured.out + captured.err


def test_module_entry_point(tmp_path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "catpart.assembly", _product(tmp_path), "--json"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["stats"]["parts"] == 3
