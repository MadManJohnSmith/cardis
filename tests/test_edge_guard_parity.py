"""The Rust ``EdgeGuard`` takes the same decisions as the Python one (N-613, #905; #79).

The port exports the two keep-arm fixtures of #902 and every fuzz case of #904
through a ``fidelity-cli`` built from this checkout.  Its PLY (vertices and
triangle list, in order) and its summary must be equal to the Python ones, and a
refused store must have the same error class.  The summary counts the loops that
the guard skipped or kept, which the PLY alone often does not show.  The case
count is ``CATPART_FUZZ_CASES``, as in ``test_fixture_fuzz.py``.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from catpart.geometry.errors import ExportError
from catpart.geometry.export import _export_data
from catpart.geometry.mesh import EdgeGuard
from catpart.geometry.ply import write_binary_little_endian_ply
from fixtures_gen import build_fixture
from test_fixture_fuzz import FUZZ_CASES, fuzz_case
from test_port_fidelity import fidelity

KEEP_ARM_VARIANTS = (
    "geometry-composite-law-primary-keep-fin",
    "geometry-composite-law-primary-keep-relist",
)


def _cases() -> Iterator[tuple[str, bytes]]:
    for variant in KEEP_ARM_VARIANTS:
        yield variant, build_fixture(variant=variant)
    for index in range(FUZZ_CASES):
        variant, applied, data = fuzz_case(index)
        yield f"fuzz {index}: {variant} {applied}", data


def _python_export(data: bytes) -> tuple[str, dict] | str:
    """``(PLY sha256, summary)``, or the error class of a refused store."""
    try:
        summary, vertices, triangles = _export_data(data)
    except ExportError as exc:
        return exc.error_class
    ply = io.BytesIO()
    write_binary_little_endian_ply(ply, vertices, triangles)
    return hashlib.sha256(ply.getvalue()).hexdigest(), json.loads(json.dumps(summary))


def _rust_export(port_bin: Path, data: bytes, tmp_path: Path) -> tuple[str, dict] | str:
    source, ply = tmp_path / "case.CATPart", tmp_path / "case.ply"
    source.write_bytes(data)
    ply.unlink(missing_ok=True)
    proc = subprocess.run(
        [str(port_bin), "export", str(source), str(ply)], capture_output=True, timeout=60
    )
    if proc.returncode == 0:
        return hashlib.sha256(ply.read_bytes()).hexdigest(), json.loads(proc.stdout)
    assert proc.returncode == 1, proc.stderr
    return json.loads(proc.stderr)["error_class"]


@pytest.fixture(scope="module")
def rust(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[str, dict] | str]:
    """The Rust export of every #902 and #904 fixture, by name."""
    override = os.environ.get("CATPART_PORT_BIN")
    port_bin = Path(override) if override else fidelity.build_port_bin()
    tmp_path = tmp_path_factory.mktemp("edge-guard")
    return {name: _rust_export(port_bin, data, tmp_path) for name, data in _cases()}


def test_rust_and_python_export_the_same(rust) -> None:
    assert not [name for name, data in _cases() if _python_export(data) != rust[name]]
    assert all(isinstance(rust[variant], tuple) for variant in KEEP_ARM_VARIANTS)


def test_the_comparison_sees_the_guard(rust, monkeypatch: pytest.MonkeyPatch) -> None:
    """Positive control: a Python guard that refuses nothing no longer agrees
    with Rust on either keep-arm fixture, nor on some fuzz case."""

    def admit_all(self: EdgeGuard, tris) -> bool:
        self.fold(tris)
        return True

    monkeypatch.setattr(EdgeGuard, "admit", admit_all)
    different = (name for name, data in _cases() if _python_export(data) != rust[name])
    assert (next(different), next(different)) == KEEP_ARM_VARIANTS
    assert next(different, None)
