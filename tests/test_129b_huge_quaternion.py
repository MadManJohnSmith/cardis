"""A huge double in a damaged 129-byte record is rejected, not a crash."""

import struct

from catpart import fixtures_assembly as fa


def _record(doubles) -> bytes:
    return b"\xb5\x13\x27\x79" + struct.pack("<I", 7) + b"\x80" + struct.pack("<15d", *doubles)


def test_a_huge_quaternion_term_does_not_lose_the_other_records():
    good = _record([0, 0, 0, 1, *[0] * 11])
    bad = _record([0, 0, 0, 1e200, *[0] * 11])
    records = fa.parse_129b_transform_records(bad + good)
    assert [r["offset"] for r in records] == [len(bad)]
