"""Unit tests for the store curve index and coaxial seeds (dyn-04).

Synthetic fixtures only (the corpus binaries stay out of the test
suite — the closed-dev population probe runs standalone, never here).
Every discriminating edge carries a negative fixture:

- ``iter_curve_records`` parity against the byte-by-byte reference walk
  over ``bytes`` / ``bytearray`` / ``memoryview`` and every window
  shape, plus a synthetic speed check of the ``find`` fast path;
- ``extract_store_curves`` over a minimal-but-valid ``CATStdCont``
  store (the real container-probing law, not a stub) — per-family
  positives, per-law negatives, dedup, fallback and the AABB filter;
- ``infer_coaxial_pairs`` — cylinder/cone seeds with their orientation
  laws, the rejection edges and the large-table time/size ceiling;
- the ellipse/line edge matchers.
"""

from __future__ import annotations

import math
import random
import struct
import time

import pytest

from catpart.brep import curve_index, curves
from catpart.geometry.errors import ExportError
from timing_guard import best_seconds

CB0001 = b"CATIA_V5 CB0001\x00"
CB_END = b"CB__END\x00"


# ------------------------------------------------------------ fixtures


def be_f32(*values: float) -> bytes:
    return b"".join(struct.pack(">f", v) for v in values)


def le_f32(*values: float) -> bytes:
    return b"".join(struct.pack("<f", v) for v in values)


def record(family: int, payload: bytes, tag_a: int = 0x01, tag_b: int = 0x22,
           ident: int = 15, length: int | None = None) -> bytes:
    """A 7-B header + family + payload curve record."""
    ln = len(payload) if length is None else length
    return (
        bytes([tag_a, tag_b])
        + struct.pack("<H", ident)
        + b"\x00"
        + struct.pack("<H", ln)
        + bytes([0x33, family])
        + payload
    )


def line_block(p, q, length: float | None = None) -> bytes:
    """A 40-B [P][Q][P]+|Q| f32le block."""
    if length is None:
        length = math.sqrt(q[0] ** 2 + q[1] ** 2 + q[2] ** 2)
    return le_f32(*p, *q, *p, length)


def circle_record(x, y, z, r) -> bytes:
    return record(curves.FAMILY_CIRCLE, be_f32(x, y, z, r) + b"\x00\x80")


def midring_record(x, y, z, cos_t, sin_t, r) -> bytes:
    return record(curves.FAMILY_MIDRING, be_f32(x, y, z, cos_t, sin_t, r) + b"\x00\x00")


def conic_record(x, y, z, cos_t, sin_t, a, b) -> bytes:
    return record(curves.FAMILY_CONIC, be_f32(x, y, z, cos_t, sin_t, a, b) + b"\x00\x00")


def line_record(p, q, length: float | None = None) -> bytes:
    return record(curves.FAMILY_LINE, b"", length=2) + line_block(p, q, length)


def _catalog_tail() -> bytes:
    """A 52-B catalog tail satisfying the N6 trailer laws."""
    trailer = (
        b"\x00" * 8
        + struct.pack(">I", 0x11223344)
        + struct.pack(">I", 0x11223344)
        + b"\x00" * 8
        + struct.pack(">I", 52)
        + CB_END
    )
    assert len(trailer) == 36
    return CB0001 + trailer


def synthetic_store_file(body: bytes) -> bytes:
    """A minimal file whose ``CATStdCont`` store body is exactly ``body``.

    Real container-probing law, real N2/N6 validations: storage block
    with the CATUnicodeString name, the 32-B ``V5_CFV2`` header, the
    ``CB0001`` catalog magic at ``origin + dword8`` and a trailer-tail
    with ``CB__END``, ``C == D`` and ``G == tail length``.
    """
    prefix = b"\x00" * 14  # outer head; dword8 slot (8:12) stays 0
    block = (
        b"\x34\x12"
        + b"CATStorageProperty"
        + b"CATUnicodeString"
        + b"\xa0\x02\x00\x00\x00\x00"
        + b"\x34"
        + bytes([10])
        + b"CATStdCont"
    )
    blk = len(prefix)
    j = blk + len(block)
    body_lo = j + 32
    cb = body_lo + len(body)
    tail = _catalog_tail()
    d8n = cb - j
    d12n = len(tail)
    header = (
        b"V5_CFV2\x00"
        + struct.pack(">I", d8n)
        + struct.pack(">I", d12n)
        + b"\xff" * 8
        + b"\x00" * 8
    )
    assert len(header) == 32
    return prefix + block + header + body + tail


def store_span(file: bytes) -> tuple[int, int]:
    """The located store body of :func:`synthetic_store_file`."""
    blk = 14
    j = blk + len(b"\x34\x12CATStoragePropertyCATUnicodeString\xa0\x02\x00\x00\x00\x00\x34\x0aCATStdCont")
    return (j + 32, j + 32 + len(file) - (j + 32) - 52)


def _circle(x, y, z, r, offset=0, family=curves.FAMILY_CIRCLE, ident=0):
    return curve_index.IndexedCircle((x, y, z), r, family, offset, ident)


# ------------------------------------------------- walker parity (dyn-04)


def _reference_walk(data, lo: int, hi: int) -> list:
    """The pre-optimization byte-by-byte walker, kept verbatim as the
    parity oracle for :func:`curves.iter_curve_records`."""
    out = []
    p = lo
    while p < hi - curves.HEADER_BYTES - 2:
        if data[p] == 0x33 and data[p + 1] in curves.FAMILIES:
            ln = int.from_bytes(data[p - 2 : p], "little")
            fam = data[p + 1]
            if 0 < ln <= curves.MAX_RECORD_LEN and p - 6 >= lo:
                pay = data[p + 2 : p + 2 + ln]
                ok = len(pay) == ln
                if ok and fam in (
                    curves.FAMILY_MIDRING,
                    curves.FAMILY_CIRCLE,
                    curves.FAMILY_CONIC,
                ):
                    nbe = min((ln - 2) // 4, 7)
                    vals = [struct.unpack_from(">f", pay, 4 * i)[0] for i in range(nbe)]
                    ok = all(
                        math.isfinite(v) and abs(v) < curves.MAX_VALUE for v in vals
                    )
                if ok:
                    out.append(
                        curves.CurveRecord(
                            offset=p,
                            family=fam,
                            tag_a=data[p - 6],
                            ident=int.from_bytes(data[p - 5 : p - 3], "little"),
                            length=ln,
                            payload=pay,
                            end=p + 2 + ln,
                        )
                    )
                    p += (
                        curves.LINE_BLOCK.size + 2
                        if fam == curves.FAMILY_LINE and ln == 2
                        else 2 + ln
                    )
                    continue
        p += 1
    return out


def _proj(rec) -> tuple:
    """Type-normalized record projection (payload bytes, not view)."""
    return (
        rec.offset,
        rec.family,
        rec.tag_a,
        rec.ident,
        rec.length,
        bytes(rec.payload),
        rec.end,
    )


def _mixed_records_buffer() -> bytes:
    line = line_record((0.0, 0.0, 1.0), (3.0, 4.0, 0.0))
    circ = circle_record(1.0, 1.0, 0.0, 2.0)
    ring = midring_record(2.0, 0.0, 0.0, 1.0, 0.0, -2.36)
    conic = conic_record(0.0, 0.0, 0.0, math.cos(0.5), math.sin(0.5), 3.0, 1.0)
    other = record(curves.FAMILIES[2], b"\x00\x00")  # 33 36: walked, undecoded
    garbage = b"\x01\x22\x0f\x00\x00\xff\xff" + b"\x33\x37" + b"\xaa" * 8
    return garbage + line + circ + ring + conic + other + garbage


class TestWalkerParity:
    def test_parity_bytes_bytearray_memoryview(self):
        buf = _mixed_records_buffer()
        for view in (bytes(buf), bytearray(buf), memoryview(bytes(buf))):
            got = [
                _proj(r) for r in curves.iter_curve_records(view, 0, len(view))
            ]
            want = [_proj(r) for r in _reference_walk(view, 0, len(view))]
            assert got == want
            assert got, "fixture must produce records"

    def test_parity_random_buffers_and_windows(self):
        rng = random.Random(0xC0FFEE)
        base = bytearray(rng.randbytes(4096))
        buf = _mixed_records_buffer()
        for pos in (100, 700, 1500, 2500):
            base[pos : pos + len(buf)] = buf
        raw = bytes(base)
        windows = [
            (0, len(raw)),
            (0, len(raw) - 1),
            (3, len(raw)),
            (9, len(raw) - 7),
            (17, len(raw)),
            (0, 15),
            (0, 12),
            (0, 10),
            (0, 9),
            (0, 8),
            (0, 3),
            (0, 0),
        ]
        for lo, hi in windows:
            for view in (raw, bytearray(raw), memoryview(raw)):
                got = [
                    _proj(r) for r in curves.iter_curve_records(view, lo, hi)
                ]
                want = [_proj(r) for r in _reference_walk(view, lo, hi)]
                assert got == want, (lo, hi, type(view))

    def test_parity_line_at_end_of_buffer(self):
        # A canonical 33 32 whose 40-B block runs past the buffer: the
        # walker must treat it identically in both paths.
        rec = record(curves.FAMILY_LINE, b"", length=2)
        data = b"\x00" * 20 + rec + line_block((1.0, 2.0, 3.0), (0.0, 1.0, 0.0))[:10]
        for view in (data, bytearray(data), memoryview(data)):
            got = [_proj(r) for r in curves.iter_curve_records(view, 0, len(view))]
            want = [_proj(r) for r in _reference_walk(view, 0, len(view))]
            assert got == want

    def test_parity_family_lead_must_be_0x33(self):
        # A candidate whose family byte pair reads 44 32 (not 33 32):
        # plausible header and block, but the family lead is wrong —
        # both walks must reject it (the slow path visits the position
        # without the find lead, so the 0x33 check lives in the shared
        # candidate body).
        rec = record(curves.FAMILY_LINE, b"", length=2)
        broken = rec[:7] + b"\x44" + rec[8:] + line_block(
            (1.0, 2.0, 3.0), (0.0, 1.0, 0.0)
        )
        for view in (broken, bytearray(broken), memoryview(broken)):
            got = [_proj(r) for r in curves.iter_curve_records(view, 0, len(view))]
            want = [_proj(r) for r in _reference_walk(view, 0, len(view))]
            assert got == want == []

    def test_find_fast_path_is_faster(self):
        # Synthetic speed check: a sparse ~600 KB buffer (the corpus
        # store-body shape) — the find walk must beat the byte walk on
        # the same machine while returning the same records.  No ratio
        # is pinned: the bound is one-sided and same-process.
        filler = bytes(random.Random(7).randbytes(2048)).replace(
            b"\x33", b"\x44"
        )
        chunk = _mixed_records_buffer()
        buf = bytearray()
        for _ in range(300):
            buf += filler
            buf += chunk
        raw = bytes(buf)
        (t_fast, t_slow), (fast, slow) = best_seconds(
            lambda: curves.iter_curve_records(raw, 0, len(raw)),
            lambda: _reference_walk(raw, 0, len(raw)),
        )
        assert [_proj(r) for r in fast] == [_proj(r) for r in slow]
        assert t_fast < t_slow
        assert t_fast < 0.5, f"fast path regressed: {t_fast:.3f}s"


# -------------------------------------------------------------- extract


class TestExtractStoreCurves:
    def test_synthetic_store_all_families(self):
        body = (
            circle_record(1.0, 2.0, 3.0, 4.0)
            + midring_record(5.0, 0.0, 0.0, 1.0, 0.0, -2.36)
            + conic_record(0.0, 0.0, 0.0, math.cos(0.7), math.sin(0.7), 3.0, 1.0)
            + line_record((1.0, 2.0, 3.0), (10.0, 0.0, 30.0))
            + line_record((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), length=99.0)  # |Q| law fails
            + circle_record(0.0, 0.0, 0.0, 0.0)  # zero radius: decoder negative
            + b"\x99\x33\x37\xde\xad"  # implausible pseudo-record: walker skips
        )
        data = synthetic_store_file(body)
        idx = curve_index.extract_store_curves(data)
        lo, hi = store_span(data)
        assert idx.spans_scanned == 1
        assert len(idx.circles) == 2
        families = {c.family for c in idx.circles}
        assert families == {curves.FAMILY_CIRCLE, curves.FAMILY_MIDRING}
        big = next(c for c in idx.circles if c.family == curves.FAMILY_MIDRING)
        assert big.radius == pytest.approx(2.36)  # the negative r rescued by abs
        assert big.center == (5.0, 0.0, 0.0)
        circ = next(c for c in idx.circles if c.family == curves.FAMILY_CIRCLE)
        assert (circ.center, circ.radius) == ((1.0, 2.0, 3.0), 4.0)
        assert [c.semi_a for c in idx.conics] == [3.0]
        assert [c.semi_b for c in idx.conics] == [1.0]
        assert len(idx.lines) == 1
        seg = idx.lines[0]
        assert seg.p0 == (1.0, 2.0, 3.0)
        assert seg.p1 == (11.0, 2.0, 33.0)
        assert seg.length == pytest.approx(math.sqrt(10**2 + 30**2))
        assert idx.conics[0].direction[0] == pytest.approx(math.cos(0.7))
        assert hi - lo == len(body)

    def test_family_36_is_walked_but_not_indexed(self):
        body = record(curves.FAMILIES[2], b"\x21\x43") + circle_record(0, 0, 0, 1.0)
        idx = curve_index.extract_store_curves(synthetic_store_file(body))
        assert idx.circles and not idx.conics and not idx.lines

    def test_fallback_full_buffer_without_store(self):
        body = (
            circle_record(1.0, 1.0, 0.0, 2.0) + line_record((0.0, 0.0, 0.0), (3.0, 4.0, 0.0))
        )
        data = b"\x00" * 64 + body  # no storage block anywhere
        idx = curve_index.extract_store_curves(data)
        assert idx.spans_scanned == 1  # the fallback marks the full buffer
        assert len(idx.circles) == 1 and len(idx.lines) == 1

    def test_two_stores_both_scanned(self):
        first = synthetic_store_file(circle_record(1.0, 0.0, 0.0, 2.0))
        second = synthetic_store_file(circle_record(50.0, 0.0, 0.0, 3.0))
        idx = curve_index.extract_store_curves(first + second)
        assert idx.spans_scanned == 2
        assert sorted(c.radius for c in idx.circles) == [2.0, 3.0]

    def test_dedupe_by_family_offset(self):
        rec = curves.CurveRecord(
            offset=100, family=curves.FAMILY_CIRCLE, tag_a=1, ident=7,
            length=18, payload=be_f32(1, 2, 3, 4) + b"\x00\x00", end=120,
        )
        rec2 = curves.CurveRecord(
            offset=200, family=curves.FAMILY_LINE, tag_a=1, ident=8,
            length=2, payload=b"\x00\x00", end=202,
        )
        block = line_block((0.0, 0.0, 0.0), (1.0, 0.0, 0.0))
        records = [rec, rec2, rec]  # duplicate (family, offset), out of family order
        # the line block sits exactly at rec2.offset + 2 (where decode_line reads)
        circles, conics, lines = curve_index._index_records(
            records, bytes(rec2.offset + 2) + block + b"\x00" * 64
        )
        assert [c.offset for c in circles] == [100]
        assert [c.ident for c in lines] == [8]

    def test_dedupe_keeps_extract_deterministic(self):
        body = circle_record(1.0, 2.0, 3.0, 4.0) + line_record((0, 0, 0), (1, 0, 0))
        data = synthetic_store_file(body)
        assert curve_index.extract_store_curves(data) == curve_index.extract_store_curves(
            data
        )

    def test_bbox_filter(self):
        body = (
            circle_record(1.0, 2.0, 3.0, 4.0)
            + circle_record(1000.0, 0.0, 0.0, 1.0)
            + line_record((0.0, 0.0, 0.0), (1.0, 0.0, 0.0))
        )
        data = synthetic_store_file(body)
        box = ((-10.0, -10.0, -10.0), (10.0, 10.0, 10.0))
        idx = curve_index.extract_store_curves(data, bbox=box)
        assert [c.center for c in idx.circles] == [(1.0, 2.0, 3.0)]
        assert len(idx.lines) == 1  # the line endpoints are inside the box
        assert curve_index.extract_store_curves(data, bbox=((-5, -5, -5), (5, 5, 5))) == (
            curve_index.extract_store_curves(data, bbox=((-5, -5, -5), (5, 5, 5)))
        )
        far = ((5000.0, 5000.0, 5000.0), (5001.0, 5001.0, 5001.0))
        empty = curve_index.extract_store_curves(data, bbox=far)
        assert not empty.circles and not empty.conics and not empty.lines

    def test_bbox_default_pad_is_diag_scaled(self):
        body = circle_record(1000.0, 0.0, 0.0, 1.0)
        data = synthetic_store_file(body)
        box = ((-10.0, -10.0, -10.0), (10.0, 10.0, 10.0))
        # default pad = max(1, 0.05 * diag ~ 3.46) — far below the 990 mm gap
        assert curve_index.extract_store_curves(data, bbox=box).circles == ()
        # an explicit pad closes the gap: the anchor point enters the box
        kept = curve_index.extract_store_curves(data, bbox=box, pad_mm=991.0)
        assert [c.center for c in kept.circles] == [(1000.0, 0.0, 0.0)]

    def test_bbox_validation(self):
        body = circle_record(1.0, 2.0, 3.0, 4.0)
        data = synthetic_store_file(body)
        with pytest.raises(ValueError):
            curve_index.extract_store_curves(data, bbox=((0, 0), (1, 1, 1)))

    def test_line_rejects_law_violating_records(self):
        # p_rep holds but |Q| is off: the G2 strict reading leaves it out
        body = line_record((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), length=42.0)
        idx = curve_index.extract_store_curves(synthetic_store_file(body))
        assert idx.lines == ()
        # the laws as flags on the walked record, for the record
        walked = curves.iter_curve_records(
            synthetic_store_file(body), *store_span(synthetic_store_file(body))
        )
        assert len(walked) == 1


# ------------------------------------------------------- coaxial pairs


class TestInferCoaxialPairs:
    def test_cylinder_seed_orientation(self):
        a = _circle(0, 0, 0, 5, offset=1)
        b = _circle(0, 0, 10, 5, offset=2)
        cyl, cone = curve_index.infer_coaxial_pairs([a, b])
        assert not cone and len(cyl) == 1
        s = cyl[0]
        assert s.origin == (0.0, 0.0, 0.0)
        assert s.axis == (0.0, 0.0, 1.0)
        assert s.radius == 5.0
        assert s.circle_a is a and s.circle_b is b

    def test_cone_seed_points_to_larger_radius(self):
        small = _circle(0, 0, 0, 1, offset=1)
        big = _circle(10, 0, 0, 2, offset=2)
        cyl, cone = curve_index.infer_coaxial_pairs([small, big])
        assert not cyl and len(cone) == 1
        s = cone[0]
        assert s.origin == (0.0, 0.0, 0.0)
        assert s.axis == (1.0, 0.0, 0.0)
        assert s.radius == 1.0
        assert s.semi_angle == pytest.approx(math.atan(1.0 / 10.0))
        assert s.circle_a is small and s.circle_b is big
        # the same pair, reversed in the table: the seed is the same cone
        cyl2, cone2 = curve_index.infer_coaxial_pairs([big, small])
        assert not cyl2 and len(cone2) == 1
        assert cone2[0].origin == s.origin and cone2[0].axis == s.axis
        assert cone2[0].semi_angle == pytest.approx(s.semi_angle)

    def test_negative_below_min_separation(self):
        a = _circle(0, 0, 0, 5)
        b = _circle(1e-4, 0, 0, 5)
        assert curve_index.infer_coaxial_pairs([a, b]) == ((), ())

    def test_negative_above_max_separation(self):
        a = _circle(0, 0, 0, 5)
        b = _circle(0, 0, 100, 5)
        assert curve_index.infer_coaxial_pairs(
            [a, b], max_separation_mm=50.0
        ) == ((), ())
        # and the same pair inside the bound produces the cylinder
        assert len(curve_index.infer_coaxial_pairs([a, b])[0]) == 1

    def test_negative_semi_angle_out_of_window(self):
        # dr = 0.01 is past the cylinder tolerance (cone branch), and
        # atan(0.01 / 10) ~ 0.001 rad is below the 0.005 rad floor
        flat = (_circle(0, 0, 0, 5.0), _circle(10.0, 0, 0, 5.01))
        assert curve_index.infer_coaxial_pairs(flat) == ((), ())
        # atan(1000 / 1) ~ 89.94 deg: past the pi/2 - 0.005 ceiling
        steep = (_circle(0, 0, 0, 5.0), _circle(1.0, 0, 0, 1005.0))
        assert curve_index.infer_coaxial_pairs(steep) == ((), ())

    def test_redundant_ring_pairs_dedupe_to_one_seed(self):
        rings = [
            _circle(0, 0, 0, 5, offset=1),
            _circle(0, 0, 10, 5, offset=2),
            _circle(0, 0, 20, 5, offset=3),
        ]
        cyl, cone = curve_index.infer_coaxial_pairs(rings)
        assert not cone and len(cyl) == 1

    def test_max_seeds_caps_the_total(self):
        circles = []
        for k in range(300):
            circles.append(_circle(100.0 * k, 0, 0, 5, offset=2 * k))
            circles.append(_circle(100.0 * k, 0, 10, 5, offset=2 * k + 1))
        cyl, cone = curve_index.infer_coaxial_pairs(
            circles, max_separation_mm=20.0, max_seeds=256
        )
        assert len(cyl) + len(cone) == 256
        assert curve_index.infer_coaxial_pairs(
            circles, max_separation_mm=20.0, max_seeds=0
        ) == ((), ())

    def test_large_table_ceiling(self):
        # 1500 circles in a compact cluster: the spatial hash must keep
        # the pair search well under a second (design target < 100 ms
        # on the dev machine; CI gets the generous bound).
        rng = random.Random(20261206)
        circles = [
            _circle(
                rng.uniform(0.0, 200.0),
                rng.uniform(0.0, 200.0),
                rng.uniform(0.0, 200.0),
                rng.uniform(1.0, 10.0),
                offset=i,
            )
            for i in range(1500)
        ]
        t0 = time.perf_counter()
        cyl, cone = curve_index.infer_coaxial_pairs(
            circles, max_separation_mm=20.0, max_seeds=256
        )
        elapsed = time.perf_counter() - t0
        assert len(cyl) + len(cone) <= 256
        assert elapsed < 1.0, f"large-table ceiling broken: {elapsed:.3f}s"

    def test_invalid_inputs(self):
        with pytest.raises(ValueError):
            curve_index.infer_coaxial_pairs([(0.0, 0.0, 0.0)])
        with pytest.raises(ValueError):
            curve_index.infer_coaxial_pairs([], radius_tol_mm=0.0)
        with pytest.raises(ValueError):
            curve_index.infer_coaxial_pairs([], max_separation_mm=0.0)
        with pytest.raises(ValueError):
            curve_index.infer_coaxial_pairs([], min_separation_mm=-1.0)
        with pytest.raises(ValueError):
            curve_index.infer_coaxial_pairs([], max_seeds=-1)


# ---------------------------------------------------------- edge match


class TestMatchEllipseForEdge:
    def _conic(self, x=0.0, y=0.0, z=3.0, a=2.0, b=4.0):
        return curve_index.IndexedConic((x, y, z), (1.0, 0.0), a, b, 9, 1)

    def test_oblique_intersection_matches(self):
        # R = 2 cylinder along z; plane normal at 60 deg -> n.a = 0.5,
        # the ellipse semi-axes are (2, 4).
        n = (math.sin(math.pi / 3), 0.0, math.cos(math.pi / 3))
        conic = self._conic()
        assert curve_index.match_ellipse_for_edge(
            [conic], n, (0.0, 0.0, 1.0), (0.0, 0.0, 3.0), 2.0
        ) is conic

    def test_negative_semi_axis_mismatch(self):
        n = (math.sin(math.pi / 3), 0.0, math.cos(math.pi / 3))
        assert curve_index.match_ellipse_for_edge(
            [self._conic(a=2.01, b=4.0)], n, (0, 0, 1), (0, 0, 3), 2.0
        ) is None
        assert curve_index.match_ellipse_for_edge(
            [self._conic(a=2.0, b=4.01)], n, (0, 0, 1), (0, 0, 3), 2.0
        ) is None

    def test_negative_center_off_axis(self):
        n = (math.sin(math.pi / 3), 0.0, math.cos(math.pi / 3))
        assert curve_index.match_ellipse_for_edge(
            [self._conic(y=0.05)], n, (0, 0, 1), (0, 0, 3), 2.0
        ) is None
        # ...but inside tol_mm it matches
        assert curve_index.match_ellipse_for_edge(
            [self._conic(y=0.005)], n, (0, 0, 1), (0, 0, 3), 2.0
        ) is not None

    def test_negative_outside_oblique_window(self):
        conic = self._conic()
        assert curve_index.match_ellipse_for_edge(
            [conic], (0.0, 0.0, 1.0), (0.0, 0.0, 1.0), (0, 0, 3), 2.0
        ) is None  # |n.a| == 1: plane parallel to the axis cross-section
        assert curve_index.match_ellipse_for_edge(
            [conic], (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0, 0, 3), 2.0
        ) is None  # |n.a| == 0: perpendicular, a circle not an ellipse

    def test_invalid_inputs(self):
        conic = self._conic()
        with pytest.raises(ValueError):
            curve_index.match_ellipse_for_edge(
                [conic], (0.0, 0.0, 2.0), (0, 0, 1), (0, 0, 3), 2.0
            )
        with pytest.raises(ValueError):
            curve_index.match_ellipse_for_edge(
                [conic], (0.0, 0.0, 1.0), (0, 0, 1), (0, 0, 3), 0.0
            )
        with pytest.raises(ValueError):
            # an in-window normal so the conic list is actually walked
            curve_index.match_ellipse_for_edge(
                ["nope"], (0.6, 0.0, 0.8), (0, 0, 1), (0, 0, 3), 2.0
            )


class TestMatchLineForEdge:
    def _seg(self, p0=(0.0, 0.0, 0.0), p1=(10.0, 0.0, 0.0)):
        return curve_index.IndexedLine(p0, p1, math.dist(p0, p1), 5, 2)

    def test_exact_endpoints_both_orders(self):
        seg = self._seg()
        assert curve_index.match_line_for_edge(
            [seg], (0.0, 0.0, 0.0), (10.0, 0.0, 0.0)
        ) is seg
        assert curve_index.match_line_for_edge(
            [seg], (10.0, 0.0, 0.0), (0.0, 0.0, 0.0)
        ) is seg

    def test_collinear_covering_segment(self):
        seg = self._seg()
        assert curve_index.match_line_for_edge(
            [seg], (2.0, 0.0, 0.0), (7.0, 0.0, 0.0)
        ) is seg

    def test_within_tolerance(self):
        seg = self._seg()
        assert curve_index.match_line_for_edge(
            [seg], (0.0, 0.0, 0.001), (10.0, 0.0, 0.0), tol_mm=2e-3
        ) is seg
        assert curve_index.match_line_for_edge(
            [seg], (0.0, 0.0, 0.01), (10.0, 0.0, 0.0), tol_mm=2e-3
        ) is None

    def test_negative_off_segment(self):
        seg = self._seg()
        assert curve_index.match_line_for_edge(
            [seg], (2.0, 0.1, 0.0), (7.0, 0.0, 0.0)
        ) is None
        # beyond an end of the stored segment is a miss too
        assert curve_index.match_line_for_edge(
            [seg], (12.0, 0.0, 0.0), (20.0, 0.0, 0.0)
        ) is None

    def test_zero_length_stored_segment(self):
        seg = curve_index.IndexedLine((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 0.0, 5, 2)
        assert curve_index.match_line_for_edge(
            [seg], (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
        ) is seg
        assert (
            curve_index.match_line_for_edge([seg], (1.0, 0.0, 0.0), (2.0, 0.0, 0.0))
            is None
        )

    def test_invalid_inputs(self):
        with pytest.raises(ValueError):
            curve_index.match_line_for_edge(["nope"], (0, 0, 0), (1, 0, 0))
        with pytest.raises(ValueError):
            curve_index.match_line_for_edge([self._seg()], (0, 0), (1, 0, 0))


# ---------------------------------------------------------- dataclasses


class TestIndexedInvariants:
    def test_circle_folds_negative_radius(self):
        c = _circle(1, 2, 3, -2.5, family=curves.FAMILY_MIDRING)
        assert c.radius == 2.5

    def test_circle_rejects_zero_and_unknown_family(self):
        with pytest.raises(ValueError):
            _circle(0, 0, 0, 0.0)
        with pytest.raises(ValueError):
            _circle(0, 0, 0, 1.0, family=curves.FAMILY_LINE)

    def test_conic_folds_axes_and_rejects_zero(self):
        c = curve_index.IndexedConic((0, 0, 0), (1, 0), -3.0, 1.0, 0, 0)
        assert c.semi_a == 3.0 and c.semi_b == 1.0
        with pytest.raises(ValueError):
            curve_index.IndexedConic((0, 0, 0), (1, 0), 0.0, 1.0, 0, 0)

    def test_line_rejects_negative_length(self):
        with pytest.raises(ValueError):
            curve_index.IndexedLine((0, 0, 0), (1, 0, 0), -1.0, 0, 0)

    def test_seed_rejects_out_of_window_semi_angle(self):
        a = _circle(0, 0, 0, 1)
        b = _circle(10, 0, 0, 1.5)
        cyl, cone = curve_index.infer_coaxial_pairs([a, b])
        assert not cyl
        with pytest.raises(ValueError):
            curve_index.CoaxialConeSeed(
                (0, 0, 0), (1.0, 0, 0), 1.0, 0.004, a, b
            )
        with pytest.raises(ValueError):
            curve_index.CoaxialConeSeed(
                (0, 0, 0), (1.0, 0, 0), 1.0, math.pi / 2.0, a, b
            )

    def test_seed_rejects_non_unit_axis(self):
        a = _circle(0, 0, 0, 1)
        b = _circle(10, 0, 0, 1.5)
        cyl, cone = curve_index.infer_coaxial_pairs([a, b])
        assert not cyl and cone
        with pytest.raises(ValueError):
            curve_index.CoaxialConeSeed(
                (0, 0, 0), (2.0, 0, 0), 1.0, cone[0].semi_angle, a, b
            )
        with pytest.raises(ValueError):
            curve_index.CoaxialCylinderSeed((0, 0, 0), (0, 0, 2.0), 1.0, a, b)

    def test_seed_rejects_non_indexed_circles(self):
        with pytest.raises(ValueError):
            curve_index.CoaxialCylinderSeed(
                (0, 0, 0), (0, 0, 1.0), 1.0, "circle", "circle"
            )

    def test_export_error_is_the_decode_rejection_class(self):
        # pin the exception pair _index_records swallows per record
        rec = curves.CurveRecord(
            offset=0, family=curves.FAMILY_CIRCLE, tag_a=1, ident=0,
            length=18, payload=be_f32(0, 0, 0, 0.0) + b"\x00\x00", end=18,
        )
        circles, _c, _l = curve_index._index_records([rec], b"")
        assert circles == ()
        with pytest.raises(ExportError):
            curves.decode_circle(rec)
