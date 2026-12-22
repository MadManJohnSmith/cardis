"""Class-0xcc torus surface records (N-251, issue #821).

The synthetic fixture is the one ``port/src/geometry/torus.rs`` tests, so
the Python reference and the Rust port are held to the same numbers.
Evidence: ``docs/evidence/2026-12-13-n251-torus-0xcc.md``.
"""

from __future__ import annotations

import math
import struct

import pytest

from catpart.geometry import e5_planar

HALF_PI = math.pi / 2.0

# centre, U, V, W = U x V, R, r, then the eleven words the parser does not
# consume (two angle-limit pairs per direction, the repeated R/r, a last word).
FIXTURE_WORDS = (
    1.5, -2.0, 3.25,
    0.6, 0.8, 0.0,
    0.0, 0.0, 1.0,
    0.8, -0.6, 0.0,
    38.0, 2.0,
    0.0, math.pi, -HALF_PI, 3.0 * HALF_PI,
    0.0, math.pi, -HALF_PI, 3.0 * HALF_PI,
    38.0, 2.0, 0.0,
)  # fmt: skip


def _payload(words=FIXTURE_WORDS) -> bytes:
    return b"\x80" + struct.pack("<25d", *words)


def _close(a, b) -> bool:
    return all(abs(x - y) <= 1e-12 for x, y in zip(a, b, strict=True))


def test_fixture_decodes_centre_frame_and_radii() -> None:
    assert e5_planar.TORUS == 0xCC
    assert len(_payload()) == 201
    basis = e5_planar._torus_basis(_payload())
    assert basis is not None
    origin, u_axis, v_axis, w_axis, major, minor = basis
    assert origin == (1.5, -2.0, 3.25)
    assert u_axis == (0.6, 0.8, 0.0)
    assert v_axis == (0.0, 0.0, 1.0)
    assert w_axis == (0.8, -0.6, 0.0)
    assert (major, minor) == (38.0, 2.0)


def test_parameters_are_arc_lengths() -> None:
    basis = e5_planar._torus_basis(_payload())
    assert basis is not None
    point = e5_planar._torus_point
    assert _close(point(basis, 0.0, 0.0), (1.5 + 40.0 * 0.6, -2.0 + 40.0 * 0.8, 3.25))
    assert _close(point(basis, 38.0 * HALF_PI, 0.0), (1.5, -2.0, 3.25 + 40.0))
    assert _close(
        point(basis, 0.0, 2.0 * HALF_PI),
        (1.5 + 38.0 * 0.6 + 1.6, -2.0 + 38.0 * 0.8 - 1.2, 3.25),
    )
    p = point(basis, 10.0, 1.3)
    rel = (p[0] - 1.5, p[1] + 2.0, p[2] - 3.25)
    x = rel[0] * 0.6 + rel[1] * 0.8
    y = rel[2]
    w = rel[0] * 0.8 - rel[1] * 0.6
    assert abs(math.hypot(math.hypot(x, y) - 38.0, w) - 2.0) <= 1e-12
    assert abs(math.atan2(y, x) - 10.0 / 38.0) <= 1e-12
    assert abs(math.atan2(w, math.hypot(x, y) - 38.0) - 1.3 / 2.0) <= 1e-12


def _mutated(**changes: float) -> bytes:
    words = list(FIXTURE_WORDS)
    for key, value in changes.items():
        words[int(key[1:])] = value
    return _payload(words)


@pytest.mark.parametrize(
    "payload",
    [
        _payload()[:-1],
        b"\x81" + _payload()[1:],
        _mutated(w0=math.nan),
        _mutated(w20=math.inf),
        _mutated(w3=0.61),  # U not unit
        _mutated(w13=0.0),  # r not positive
        _mutated(w12=-38.0),  # R not positive
        _mutated(w9=-0.8, w10=0.6),  # W = -(U x V)
        _mutated(w6=0.8, w7=-0.6, w8=0.0),  # V not orthogonal to U
    ],
)
def test_degenerate_records_fail_closed(payload: bytes) -> None:
    assert e5_planar._torus_basis(payload) is None


def test_decoder_routes_faces_to_the_torus() -> None:
    """N-250: the surface evaluator dispatches on class 0xcc."""
    record = (e5_planar.TORUS, _payload())
    decoded = e5_planar._surface_uv_point(record, 0.0, 0.0)
    assert decoded is not None
    point, uv = decoded
    assert _close(point, (1.5 + 40.0 * 0.6, -2.0 + 40.0 * 0.8, 3.25))
    assert uv == (0.0, 0.0)
