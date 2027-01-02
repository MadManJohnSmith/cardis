"""The prefiltered name scans find what the plain scans find."""

from __future__ import annotations

import random

from catpart.parametric import spec_tree


def _plain_framed(data: bytes, lo: int, hi: int):
    for match in spec_tree.NAME_RE.finditer(data, lo, hi):
        start, end = match.span()
        length = end - start + 1
        if (
            start >= 1
            and data[start - 1] == length
            and spec_tree.MIN_LEN <= length <= spec_tree.MAX_LEN
        ):
            yield start, length, match.group()


def _noise(rng: random.Random, size: int) -> bytes:
    out = bytearray()
    while len(out) < size:
        pool = rng.choice((b"abcXY09_.-", b"abcXY09_.- ()\xc3\xa9\x80"))
        run = bytes(rng.choice(pool) for _ in range(rng.randint(1, 90)))
        length = rng.choice((len(run) + 1, rng.randint(0, 45)))
        out += bytes((length % 256,)) + run + bytes((rng.choice((0, 2, 0xFE, 65)),))
    return bytes(out[:size])


def test_framed_names_matches_the_plain_scan():
    rng = random.Random(7)
    found = 0
    for _ in range(200):
        data = _noise(rng, 2000)
        lo = rng.randint(0, 50)
        hi = rng.randint(lo, len(data))
        expected = list(_plain_framed(data, lo, hi))
        assert list(spec_tree.framed_names(data, lo, hi)) == expected
        found += len(expected)
    assert found > 100


def test_extended_names_keeps_a_name_in_a_run_cut_at_64_bytes():
    # "(" is the length byte 40 and a run byte; the name ends past byte 64
    name = ("abcd" + "é" * 17 + "f").encode()
    assert len(name) == 39
    data = b"\x00" + b"\x80" * 60 + b"(" + name + b"\x02" + b"\xfe\x05abcd\x00"
    data = data.replace(b"\x80(", b"\xfe(")
    names = list(spec_tree.framed_names(data))
    assert [item[3] for item in spec_tree.extended_names(data, names)] == [
        name.decode()
    ]
