"""Atomically written outputs get the same permissions as a plain ``open``.

``NamedTemporaryFile`` creates its file as 0600, and renaming it over the
target kept that mode: exports and renders were unreadable by anyone else.
"""

from __future__ import annotations

import os
import stat

import pytest

from catpart.cli import main_export
from catpart.export.atomic import write_atomically
from catpart.render import render_mesh_to_png
from fixtures_gen import build_fixture

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")

TRIANGLE = ([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)], [(0, 1, 2)])


@pytest.fixture
def umask_022():
    previous = os.umask(0o022)
    yield
    os.umask(previous)


def _mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _export(tmp_path, out) -> None:
    part = tmp_path / "part.CATPart"
    part.write_bytes(build_fixture("part", variant="geometry"))
    assert main_export([str(part), "-o", str(out)]) == 0


def _render(tmp_path, out) -> None:
    render_mesh_to_png(*TRIANGLE, out, width=8, height=8)


@pytest.mark.parametrize(
    ("write", "name"),
    [(_export, "m.ply"), (_export, "m.stl"), (_export, "m.glb"), (_render, "m.png")],
)
def test_new_output_follows_the_umask(tmp_path, umask_022, write, name) -> None:
    out = tmp_path / name
    write(tmp_path, out)
    assert _mode(out) == 0o644


@pytest.mark.parametrize(("write", "name"), [(_export, "m.obj"), (_render, "m.png")])
def test_overwritten_output_keeps_its_mode(tmp_path, umask_022, write, name) -> None:
    out = tmp_path / name
    out.write_bytes(b"old")
    out.chmod(0o664)
    write(tmp_path, out)
    assert _mode(out) == 0o664
    assert out.read_bytes() != b"old"
    assert sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".tmp") == []


def test_a_failed_write_keeps_the_target_and_leaves_no_temp_file(tmp_path) -> None:
    target = tmp_path / "out.bin"
    target.write_bytes(b"old")

    def fail(handle) -> None:
        handle.write(b"new")
        raise RuntimeError("stop")

    with pytest.raises(RuntimeError, match="stop"):
        write_atomically(target, fail)
    assert target.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [target]
