"""N-504 (#885): the measure of how local a revision is, and its committed CSV."""

from __future__ import annotations

import importlib.util
import random
from pathlib import Path

import pytest

from fixtures_gen import build_fixture
from test_spec_tree import parameter

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "n504_revision_pairs", ROOT / "scripts" / "triage" / "n504_revision_pairs.py"
)
assert _spec and _spec.loader
n504 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(n504)


def _file(value: float, inserted: bytes = b"") -> bytes:
    """A container with one parameter; ``inserted`` shifts everything after it."""
    noise = random.Random(504).randbytes(20_000)
    return build_fixture() + noise + inserted + parameter("Hole_Depth", value) + noise[::-1]


@pytest.mark.parametrize("length", [0, 17, 1000])
def test_a_planted_parameter_change_is_found_and_is_local(length: int) -> None:
    result = n504.compare(_file(2.5), _file(7.25, random.Random(2).randbytes(length)))
    assert result["localised_1kb"] == "yes"
    assert result["only_in_b"] >= length
    assert (result["parameters_a"], result["parameters_changed"]) == (1, 1)


def test_the_limit_of_a_local_change() -> None:
    new = random.Random(1).randbytes(n504.LOCAL_BYTES + 1)
    a, b = _file(2.5), _file(2.5, new)
    assert n504.compare(a, a)["only_in_b"] == 0
    assert n504.compare(a, b)["localised_1kb"] == "no"
    assert n504.compare(a, b)["parameters_changed"] == 0


def test_the_committed_csv_has_the_pairs_of_the_manifest() -> None:
    assert n504.main(["--check"]) == 0
