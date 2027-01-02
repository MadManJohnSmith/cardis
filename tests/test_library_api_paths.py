"""Library entry points never overwrite their own input (the CLI already refuses).

``export_mesh`` and ``build_export`` are public, so the guard cannot live only
in ``catpart/cli.py``.
"""

from __future__ import annotations

import os

import pytest

import catpart
from catpart.geometry.errors import ExportError
from fixtures_gen import build_fixture


def _part(tmp_path):
    part = tmp_path / "part.CATPart"
    part.write_bytes(build_fixture("part", variant="geometry"))
    return part


def _calls():
    return [
        lambda src, out: catpart.export_mesh(src, out, fmt="ply"),
        catpart.build_export,
    ]


@pytest.mark.parametrize("call", _calls(), ids=["export_mesh", "build_export"])
@pytest.mark.parametrize("alias", ["same", "hardlink", "symlink"])
def test_output_that_is_the_input_is_refused(tmp_path, call, alias):
    part = _part(tmp_path)
    original = part.read_bytes()
    out = part
    if alias != "same":
        out = tmp_path / "alias"
        try:
            (os.link if alias == "hardlink" else os.symlink)(part, out)
        except OSError:
            pytest.skip("links unavailable")
    with pytest.raises(ExportError) as caught:
        call(part, out)
    assert caught.value.error_class == "output-is-input"
    assert part.read_bytes() == original


def test_inspect_report_accepts_a_str_path(tmp_path):
    part = _part(tmp_path)
    assert catpart.build_inspect_report(str(part)) == catpart.build_inspect_report(part)
