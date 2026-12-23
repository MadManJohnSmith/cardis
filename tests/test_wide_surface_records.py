"""Corpus-free tests for the B-spline surfaces in wide class-``0x34`` frames
(#1212, docs/evidence/2026-12-22-dyn-903-wide-surface-records.md).

The payload has the fields of the E5 ``0xe7`` record with packed integers.
The bytes here are synthetic and no corpus file is read."""

from __future__ import annotations

import math
import struct

import pytest

from catpart.geometry import surface

HALF = math.sqrt(0.5)


def _packed(value: int, width: int = 0) -> bytes:
    if not width:
        return bytes([value << 2 | 1])
    return bytes([{1: 0x08, 2: 0x18, 3: 0x38}[width]]) + value.to_bytes(width, "little")


def _payload(*, tail: int = 141, marker: int = 5, width: int = 0) -> bytes:
    """A quarter of a cylinder of radius 10: 2 poles along z, 3 around it."""
    out = b"\x80"
    for degree, mult in ((1, 2), (2, 3)):
        out += _packed(degree) + b"\x01\x01" + _packed(2) + b"\x01"
        out += struct.pack("<2d", 0.0, 1.0) + _packed(mult, width) * 2
    out += bytes([marker])
    for z in (0.0, 5.0):
        for x, y in ((10.0, 0.0), (10.0, 10.0), (0.0, 10.0)):
            out += struct.pack("<3d", x, y, z)
    if marker == 5:
        out += struct.pack("<6d", 1.0, HALF, 1.0, 1.0, HALF, 1.0)
    return out + bytes(tail)


def _frame(payload: bytes, token: int = 4) -> bytes:
    return (
        bytes([0xA4 + token, 0x03, 0x34])
        + struct.pack("<I", len(payload))
        + bytes([7] * token)
        + payload
    )


def _part(*frames: bytes) -> bytes:
    name = b"CATPrtCont"
    block = b"\x34\x12CATStorageProperty" + bytes(10) + b"CATUnicodeString"
    block += b"\xa0\x02\x00\x00\x00\x00\x34" + bytes([len(name)]) + name
    return bytes(32) + block + bytes(64) + b"".join(frames) + bytes(16)


@pytest.mark.parametrize("token", [1, 2, 3, 4])
@pytest.mark.parametrize("width", [0, 1, 2, 3])
def test_a_packed_surface_is_read_at_every_width(token: int, width: int) -> None:
    data = _part(_frame(_payload(width=width), token))
    if token == 1:
        # ``a5 03 34`` belongs to the older grammars, which refuse this payload.
        assert surface.decode_exact_surfaces(data) == ()
        return
    (found,) = surface.decode_exact_surfaces(data)
    assert (found.u_degree, found.v_degree, found.source_family) == (2, 1, "wide-34")
    assert found.control_points[1] == ((10.0, 10.0, 0.0), (10.0, 10.0, 5.0))
    assert found.weights == ((1.0, 1.0), (HALF, HALF), (1.0, 1.0))
    # Every point of it is on the cylinder.
    basis = surface.basis_values(0.3, found.u_knot_vector, 2, 3)
    weight = sum(b * w[0] for b, w in zip(basis, found.weights))
    x, y = (
        sum(b * w[0] * p[0][k] for b, w, p in zip(basis, found.weights, found.control_points))
        / weight
        for k in (0, 1)
    )
    assert math.hypot(x, y) == pytest.approx(10.0, abs=1e-12)


def test_copies_of_one_record_give_one_surface() -> None:
    frame = _frame(_payload())
    assert len(surface.decode_exact_surfaces(_part(frame, frame))) == 1


def test_a_record_that_does_not_close_is_dropped() -> None:
    for payload in (_payload(tail=140), _payload(marker=9), _payload()[1:]):
        assert surface.decode_exact_surfaces(_part(_frame(payload))) == ()


def test_the_mesh_route_does_not_change() -> None:
    data = _part(_frame(_payload()))
    assert surface.candidate_frames(data) == []
    assert surface.scan_part(data).candidates == 0


@pytest.mark.parametrize(
    "lanes",
    [
        pytest.param(((1, (65_537,) * 2), (1, (513,) * 2)), id="2**32 bytes of poles"),
        pytest.param(((5, (1, 1)), (1, (2, 2))), id="the sum is below the degree"),
    ],
)
def test_multiplicities_that_fit_no_record_are_refused(lanes) -> None:
    """The twin of the overflow test of the port (#1265)."""
    out = b"\x80"
    for degree, mults in lanes:
        out += _packed(degree) + b"\x01\x01" + _packed(2) + b"\x01"
        out += struct.pack("<2d", 0.0, 1.0) + b"".join(_packed(m, 3) for m in mults)
    out += bytes([5]) + bytes(141)
    assert surface.parse_packed_surface(out, 0, len(out)) is None
