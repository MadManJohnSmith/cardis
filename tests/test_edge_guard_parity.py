"""The Rust ``EdgeGuard`` keeps the same triangles as the Python one (N-613, #905; #79).

The port exports the two keep-arm fixtures of #902 and every fuzz case of #904
through the release ``fidelity-cli``.  Its PLY (vertices and triangle list, in
order) must have the same bytes as the Python export, and a refused store must
have the same error class.  The case count is ``CATPART_FUZZ_CASES``, as in
``test_fixture_fuzz.py``.
"""

from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path

import pytest

from catpart.geometry.errors import ExportError
from catpart.geometry.export import _export_data
from catpart.geometry.mesh import EdgeGuard
from catpart.geometry.ply import write_binary_little_endian_ply
from fixtures_gen import build_fixture
from test_fitness_speed import _port_bin_or_skip
from test_fixture_fuzz import FUZZ_CASES, fuzz_case

KEEP_ARM_VARIANTS = (
    "geometry-composite-law-primary-keep-fin",
    "geometry-composite-law-primary-keep-relist",
)


def _python_export(data: bytes) -> bytes | str:
    """The PLY bytes, or the error class of a refused store."""
    try:
        _summary, vertices, triangles = _export_data(data)
    except ExportError as exc:
        return exc.error_class
    ply = io.BytesIO()
    write_binary_little_endian_ply(ply, vertices, triangles)
    return ply.getvalue()


def _rust_export(port_bin: Path, data: bytes, tmp_path: Path) -> bytes | str:
    source, ply = tmp_path / "case.CATPart", tmp_path / "case.ply"
    source.write_bytes(data)
    proc = subprocess.run(
        [str(port_bin), "export", str(source), str(ply)], capture_output=True, timeout=60
    )
    if proc.returncode == 0:
        return ply.read_bytes()
    assert proc.returncode == 1, proc.stderr
    return json.loads(proc.stderr)["error_class"]


@pytest.fixture(scope="module")
def exports(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[bytes, bytes | str]]:
    """``name -> (file bytes, Rust export)`` of every #902 and #904 fixture."""
    port_bin = _port_bin_or_skip()
    tmp_path = tmp_path_factory.mktemp("edge-guard")
    cases = {variant: build_fixture(variant=variant) for variant in KEEP_ARM_VARIANTS}
    for index in range(FUZZ_CASES):
        variant, applied, data = fuzz_case(index)
        cases[f"fuzz {index}: {variant} {applied}"] = data
    return {name: (data, _rust_export(port_bin, data, tmp_path)) for name, data in cases.items()}


def _different(exports: dict[str, tuple[bytes, bytes | str]]) -> list[str]:
    return [name for name, (data, rust) in exports.items() if _python_export(data) != rust]


def test_rust_and_python_export_the_same_triangles(exports) -> None:
    assert _different(exports) == []


def test_the_fixtures_reach_the_guard(exports, monkeypatch: pytest.MonkeyPatch) -> None:
    """Positive control: a Python guard that refuses nothing no longer agrees
    with Rust, so the test above does compare the guard's decisions."""

    def admit_all(self: EdgeGuard, tris) -> bool:
        self.fold(tris)
        return True

    monkeypatch.setattr(EdgeGuard, "admit", admit_all)
    different = _different(exports)
    assert KEEP_ARM_VARIANTS[1] in different
    assert any(name.startswith("fuzz ") for name in different)
