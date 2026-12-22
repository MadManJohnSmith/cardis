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


def _slow_common(a: bytes, b: bytes) -> int:
    row = [0] * (len(b) + 1)
    for x in a:
        new = [0]
        for j, y in enumerate(b):
            new.append(row[j] + 1 if x == y else max(row[j + 1], new[j]))
        row = new
    return row[-1]


def test_the_common_bytes_and_the_bound_agree_with_a_slow_count() -> None:
    rng = random.Random(885)
    for _ in range(200):
        a, b = (bytes(rng.choices(b"abc", k=rng.randrange(40))) for _ in range(2))
        common = _slow_common(a, b)
        assert n504.common_bytes(a, b, 64) == common
        for band in (3, 8, 16):
            near = n504.common_bytes(a, b, band)
            assert near <= common
            assert near == common or max(len(a), len(b)) - common >= band
        assert n504.missing_windows(b, a) <= len(a) + len(b) - 2 * common


def test_scattered_single_byte_edits_count_one_byte_each() -> None:
    rng = random.Random(1)
    a = rng.randbytes(10_000)
    b = bytearray(a)
    for at in range(16, 10_000, 33):
        b[at] ^= 0xFF
    at_least, exact = n504.change(a, bytes(b))
    assert at_least <= 303 and exact == (at_least, at_least)


@pytest.mark.parametrize("length", [0, 17, 1000])
def test_a_planted_parameter_change_is_found_and_is_local(length: int) -> None:
    result = n504.compare(_file(2.5), _file(7.25, random.Random(2).randbytes(length)))
    assert result["localised_1kb"] == "yes"
    assert length <= result["only_in_b"] <= length + 8
    assert (result["parameters_a"], result["parameters_changed"]) == (1, 1)


def test_the_limit_of_a_local_change() -> None:
    a = _file(2.5)
    new = _file(2.5, random.Random(1).randbytes(n504.LOCAL_BYTES))
    assert n504.change(a, a) == (0, (0, 0))
    assert n504.change(a, new) == (n504.LOCAL_BYTES, (0, n504.LOCAL_BYTES))
    assert n504.compare(a, new)["localised_1kb"] == "no"
    assert n504.compare(a, new)["parameters_changed"] == 0
    assert n504.change(a, _file(2.5, random.Random(1).randbytes(n504.EXACT_BYTES)))[1] is None


def test_the_committed_csv_has_the_pairs_of_the_manifest() -> None:
    assert n504.main(["--check"]) == 0
