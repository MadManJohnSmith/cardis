"""``diff_files`` lets the first file go while it scans the second one."""

from __future__ import annotations

import os
import threading

import pytest

from catpart.diff import diff_versions, version_diff
from catpart.diff.version_diff import diff_files
from fixtures_gen import build_catpart


def _pair(tmp_path):
    first = build_catpart()
    second = first + b"\x00changed"
    (tmp_path / "a.CATPart").write_bytes(first)
    (tmp_path / "b.CATPart").write_bytes(second)
    return tmp_path / "a.CATPart", tmp_path / "b.CATPart", first, second


def test_same_result_as_diff_versions(tmp_path):
    path_a, path_b, first, second = _pair(tmp_path)
    diff, a, b = diff_files(path_a, path_b)
    assert (a, b) == (first, second)
    assert diff.to_dict() == diff_versions(first, second).to_dict()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_a_pipe_is_read_once(tmp_path):
    _, path_b, first, second = _pair(tmp_path)
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    writer = threading.Thread(target=pipe.write_bytes, args=(first,), daemon=True)
    writer.start()
    diff, a, _ = diff_files(pipe, path_b)
    assert a == first
    assert diff.to_dict() == diff_versions(first, second).to_dict()


def test_a_file_that_changes_meanwhile_is_refused(tmp_path, monkeypatch):
    path_a, path_b, first, _ = _pair(tmp_path)
    scan = version_diff._scan_side

    def scan_and_rewrite(data, *, mesh):
        side = scan(data, mesh=mesh)
        path_a.write_bytes(first + b"!")
        return side

    monkeypatch.setattr(version_diff, "_scan_side", scan_and_rewrite)
    with pytest.raises(OSError, match="changed while"):
        diff_files(path_a, path_b)
