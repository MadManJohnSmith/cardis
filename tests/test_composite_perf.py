"""Differential parity and benchmark guards for the composite hot paths.

The composite decoder's inner loops (:func:`table_slots`,
:func:`decode_region`, :func:`_loop_triangles`, :func:`_loop_triangles_split`)
were rewritten for speed (dyn-59).  Every rewrite is a pure-Python
transformation, so its contract is *bit-exact parity* with the verbatim
pre-optimization implementation: that implementation is copied here as the
oracle and the optimized one is fuzzed against it over synthetic table
bytes, regions (u8 and P1g-escaped counts), strips, fans, triangle lists and
degenerate/collinear loops.

``_triangulate``'s face tracking is an opt-in side channel, never a change to
the mesh: the same synthetic records are decoded with ``track_faces=False``
and ``track_faces=True`` and the geometry, counters and face-id alignment
must agree.

The last two tests are a light benchmark guard: the optimized helpers must
stay measurably faster than the reference on a large synthetic input, so a
future edit cannot silently reintroduce the slow form.
"""

from __future__ import annotations

import math
import random
import statistics
import struct
import sys
import time

import pytest

from catpart.geometry.composite import (
    LIST_TOKEN,
    NOISE_REL,
    SHAPES,
    ExtendedFacetRecord,
    _loop_triangles,
    _loop_triangles_split,
    _region_absorbs,
    _tol_match,
    _tol_unmatched,
    _triangulate,
    decode_region,
    layout,
    table_slots,
)
from catpart.geometry.errors import ExportError

_F32 = struct.Struct("<f")


# ---------------------------------------------------------------------------
# Verbatim pre-optimization references (the oracle)
# ---------------------------------------------------------------------------


def ref_table_slots(payload, table_start, table_len, element_count):
    slots = []
    for i in range(table_start, table_start + table_len):
        b = payload[i]
        slots += [(b >> 0) & 3, (b >> 2) & 3, (b >> 4) & 3, (b >> 6) & 3]
    return slots[:element_count]


def _f32(data, pos):
    return _F32.unpack_from(data, pos)[0]


def _nice(v):
    return v == v and abs(v) < 1e9


def ref_decode_region(payload, element_count):
    table_start, table_len, count_pos, region_start, write_count = layout(
        payload, element_count
    )
    if write_count > 3 * element_count:
        raise ExportError(
            "undecoded-variant",
            f"declared write count {write_count} exceeds the table's word "
            f"budget (3 x {element_count} elements): the region does not "
            "decode under the table law",
        )
    slots = ref_table_slots(payload, table_start, table_len, element_count)
    region_end = region_start + 4 * write_count
    pos = region_start
    x = y = z = 0.0
    elements = []
    for i, v in enumerate(slots):
        shape = SHAPES[v]
        if shape == 0:
            elements.append((v, None))
            continue
        if pos + 4 * shape > region_end:
            raise ExportError(
                "undecoded-variant",
                f"table walk exceeds the declared region at element {i} "
                f"(shape {v} needs {shape} f32 words, {region_end - pos} left "
                f"of the declared {write_count}): walk-exact failure — the "
                "store's layout family does not decode under the stage-3b "
                "table law (U3-variant residue)",
            )
        if shape == 3:
            x, y, z = _f32(payload, pos), _f32(payload, pos + 4), _f32(payload, pos + 8)
            vals = (x, y, z)
        elif shape == 2:
            y, z = _f32(payload, pos), _f32(payload, pos + 4)
            vals = (y, z)
        else:
            z = _f32(payload, pos)
            vals = (z,)
        if not all(_nice(c) for c in vals):
            raise ExportError(
                "undecoded-variant",
                f"non-finite or implausible coordinate at element {i} "
                f"(write shape {v}): {vals!r}",
            )
        pos += 4 * shape
        elements.append((v, (x, y, z)))
    if pos != region_end:
        raise ExportError(
            "undecoded-variant",
            f"table walk consumed {pos - region_start} of the declared "
            f"{4 * write_count} region words (write count {write_count}): "
            "walk-exact failure — the store's layout family does not decode "
            "under the stage-3b table law (U3-variant residue)",
        )
    info = {
        "table_bytes": table_len,
        "write_count": write_count,
        "region_bytes": 4 * write_count,
        "walk_end": pos,
    }
    return elements, info


def ref_cross_zero(a, b, c):
    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    cross = (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )
    return cross == (0.0, 0.0, 0.0)


def ref_loop_triangles(mk, idxs, points):
    lp = [points[i] for i in idxs]
    triangles = []
    degenerate = 0
    if mk == 0x4C:
        for t in range(1, len(lp) - 1):
            tri = (idxs[0], idxs[t], idxs[t + 1])
            a, b, c = lp[0], lp[t], lp[t + 1]
            if a == b or b == c or a == c:
                degenerate += 1
                continue
            triangles.append(tri)
    else:
        for t in range(len(lp) - 2):
            tri = (idxs[t], idxs[t + 1], idxs[t + 2])
            if t % 2 == 1:
                tri = (tri[2], tri[1], tri[0])
            a, b, c = lp[t], lp[t + 1], lp[t + 2]
            if a == b or b == c or a == c:
                degenerate += 1
                continue
            if ref_cross_zero(a, b, c):
                degenerate += 1
                continue
            triangles.append(tri)
    return triangles, degenerate


def ref_loop_triangles_split(mk, idxs, points):
    lp = [points[i] for i in idxs]
    real = []
    degen = []
    if mk == 0x4C:
        for t in range(1, len(lp) - 1):
            tri = (idxs[0], idxs[t], idxs[t + 1])
            a, b, c = lp[0], lp[t], lp[t + 1]
            if a == b or b == c or a == c:
                degen.append(tri)
                continue
            real.append(tri)
    else:
        for t in range(len(lp) - 2):
            tri = (idxs[t], idxs[t + 1], idxs[t + 2])
            if t % 2 == 1:
                tri = (tri[2], tri[1], tri[0])
            a, b, c = lp[t], lp[t + 1], lp[t + 2]
            if a == b or b == c or a == c or ref_cross_zero(a, b, c):
                degen.append(tri)
                continue
            real.append(tri)
    return real, len(degen), degen


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _enc_count(value):
    """P1g count encoding: one byte, or ``ff`` + u32le for big values."""
    if value < 0xFF:
        return bytes((value,))
    return b"\xff" + value.to_bytes(4, "little")


def _outcome(fn):
    try:
        return ("ok", fn())
    except ExportError as exc:
        return ("err", exc.error_class, exc.detail)


def _make_payload(rng, element_count, write_count_delta=0, big_count=False):
    table_len = (element_count + 3) // 4
    table = bytearray(rng.randrange(256) for _ in range(table_len))
    if table:
        table[0] |= 1  # keep the zero-block scan from eating the table
    slots = []
    for b in table:
        slots += [(b >> 0) & 3, (b >> 2) & 3, (b >> 4) & 3, (b >> 6) & 3]
    slots = slots[:element_count]
    words = sum(SHAPES[v] for v in slots)
    write_count = max(0, words + write_count_delta)
    if big_count:
        write_count += 300  # force the escaped u32le count form
    c1, c2 = rng.randrange(1, 5000), rng.randrange(0, 5000)
    payload = bytearray(LIST_TOKEN)
    payload += _enc_count(c1)
    payload += _enc_count(c2)
    payload += b"\x00\x00\x00\x00"
    payload += table
    payload += _enc_count(write_count)
    values = [rng.uniform(-1e6, 1e6) for _ in range(write_count)]
    payload += struct.pack("<%df" % write_count, *values) if write_count else b""
    return bytes(payload)


# ---------------------------------------------------------------------------
# Differential parity
# ---------------------------------------------------------------------------


def test_table_slots_parity():
    rng = random.Random(59)
    for _ in range(200):
        size = rng.randrange(0, 200)
        payload = bytes(rng.randrange(256) for _ in range(size))
        start = rng.randrange(0, size + 1)
        length = rng.randrange(0, size - start + 1)
        element_count = rng.randrange(0, 4 * length + 5)
        assert table_slots(payload, start, length, element_count) == ref_table_slots(
            payload, start, length, element_count
        )


@pytest.mark.parametrize("big_count", [False, True])
def test_decode_region_parity(big_count):
    rng = random.Random(590 + big_count)
    for _ in range(120):
        element_count = rng.randrange(1, 80)
        delta = rng.choice([0, 0, 0, -1, -3, 1, 5])
        payload = _make_payload(
            rng,
            element_count,
            write_count_delta=delta,
            big_count=big_count and rng.random() < 0.5,
        )
        assert _outcome(lambda: decode_region(payload, element_count)) == _outcome(
            lambda: ref_decode_region(payload, element_count)
        )


def test_decode_region_parity_non_finite():
    rng = random.Random(591)
    for bad in (math.nan, math.inf, -math.inf, 1e9, -1e9):
        element_count = 4
        table = bytes((0,)) * ((element_count + 3) // 4)
        write_count = 12
        payload = bytearray(LIST_TOKEN)
        payload += _enc_count(10) + _enc_count(0)
        payload += b"\x00\x00\x00\x00"
        payload += table
        payload += _enc_count(write_count)
        values = [1.0] * write_count
        values[rng.randrange(write_count)] = bad
        payload += struct.pack("<%df" % write_count, *values)
        payload = bytes(payload)
        assert _outcome(lambda: decode_region(payload, element_count)) == _outcome(
            lambda: ref_decode_region(payload, element_count)
        )


@pytest.mark.parametrize("mk", [0x42, 0x49, 0x4A, 0x4C])
def test_loop_triangles_parity(mk):
    rng = random.Random(500 + mk)
    for _ in range(300):
        n_pts = rng.randrange(0, 8)
        # A small coordinate pool with duplicates forces repeated-coordinate
        # degenerates; collinear triples force the exactly-zero cross product.
        base = [(rng.choice([0.0, 1.0, -2.0]), rng.choice([0.0, 3.0]), 0.0) for _ in range(3)]
        points = base[:n_pts] if n_pts <= 3 else (
            base + [(rng.uniform(-5, 5), rng.uniform(-5, 5), rng.uniform(-5, 5)) for _ in range(n_pts - 3)]
        )
        idxs = [rng.randrange(len(points)) for _ in range(rng.randrange(0, 7))] if points else []
        assert _loop_triangles(mk, idxs, points) == ref_loop_triangles(mk, idxs, points)
        assert _loop_triangles_split(mk, idxs, points) == ref_loop_triangles_split(
            mk, idxs, points
        )


def test_loop_triangles_parity_collinear():
    points = [(0.0, 0.0, 0.0), (1.0, 2.0, 3.0), (2.0, 4.0, 6.0), (3.0, 6.0, 9.0)]
    for mk in (0x42, 0x4C):
        idxs = [0, 1, 2, 3, 2, 1]
        assert _loop_triangles(mk, idxs, points) == ref_loop_triangles(mk, idxs, points)
        assert _loop_triangles_split(mk, idxs, points) == ref_loop_triangles_split(
            mk, idxs, points
        )


# ---------------------------------------------------------------------------
# track_faces is a side channel: same geometry, both modes
# ---------------------------------------------------------------------------


def _strip_stats(stats):
    kept = {k: v for k, v in stats.items() if k not in ("_tri_face_ids", "_face_meta")}
    if "dup_pin" in kept:
        dp = dict(kept["dup_pin"])
        dp.pop("tri_face_ids", None)
        kept["dup_pin"] = dp
    return kept


def _make_scene(rng):
    """Synthetic elements + short/extended/relaxed records for _triangulate."""
    n_pts = rng.randrange(4, 14)
    points = [(rng.uniform(-10, 10), rng.uniform(-10, 10), rng.uniform(-10, 10)) for _ in range(n_pts)]
    elements = []
    written = 0
    for i in range(n_pts + rng.randrange(0, 5)):
        if rng.random() < 0.2:
            elements.append((1, None))  # skip slot (curve entry)
        else:
            elements.append((rng.randrange(4), points[written % n_pts]))
            written += 1
    n_elem = len(elements)

    records = []
    offset = 0
    for _ in range(rng.randrange(1, 5)):
        mk = rng.choice([0x42, 0x49, 0x4A, 0x4C, 0x41, 0x44])
        counts = []
        refs = []
        for _ in range(rng.randrange(1, 4)):
            c = rng.choice([3, 3, 4, 5]) if mk != 0x49 else 3
            counts.append(c)
            refs.extend(rng.randrange(n_elem) for _ in range(c))
        normal = (
            (rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1))
            if rng.random() < 0.5
            else None
        )
        records.append((offset, mk, normal, tuple(counts), tuple(refs), rng.choice([1, 2])))
        offset += 40

    extended = []
    for _ in range(rng.randrange(0, 3)):
        ty = rng.randrange(0, 3)
        strips = rng.randrange(0, 2)
        polygons = rng.randrange(0, 2)
        counts = [rng.choice([3, 4, 5]) for _ in range(strips + polygons)]
        refs = [rng.randrange(n_elem) for _ in range(3 * ty + sum(counts))]
        extended.append(
            ExtendedFacetRecord(
                offset=offset,
                marker=rng.choice([0x47, 0x4F]),
                triangles=ty,
                strips=strips,
                polygons=polygons,
                counts=tuple(counts),
                refs=tuple(refs),
                end=offset + 80,
                normal=(
                    (rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1))
                    if rng.random() < 0.5
                    else None
                ),
                width=rng.choice([1, 2]),
            )
        )
    return elements, records, extended


def test_triangulate_track_faces_parity():
    rng = random.Random(59_000)
    for _ in range(150):
        elements, records, extended = _make_scene(rng)
        plain = _triangulate(elements, records, extended=extended, track_faces=False)
        tracked = _triangulate(elements, records, extended=extended, track_faces=True)
        assert plain[0] == tracked[0], "triangles must not depend on face tracking"
        assert plain[1] == tracked[1]
        assert _strip_stats(plain[2]) == _strip_stats(tracked[2])
        assert len(tracked[2]["_tri_face_ids"]) == len(tracked[0])
        # Determinism: the same input decodes to the same mesh.
        again = _triangulate(elements, records, extended=extended, track_faces=True)
        assert again[0] == tracked[0] and again[2]["_tri_face_ids"] == tracked[2]["_tri_face_ids"]


# ---------------------------------------------------------------------------
# Benchmark guards
# ---------------------------------------------------------------------------


def _best_time(fn, repeats):
    fn()  # warm up
    best = math.inf
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - start)
    return best


def _median_ratio(old_fn, new_fn, repeats):
    """Median of new/old wall time over back-to-back pairs.

    Load on the machine falls on both calls of a pair, and the median drops
    the pairs it split. The best time of each side taken separately can come
    from different moments and has crossed the limits under load (#1644).
    """
    old_fn(), new_fn()  # warm up
    ratios = []
    for _ in range(repeats):
        start = time.perf_counter()
        old_fn()
        middle = time.perf_counter()
        new_fn()
        ratios.append((time.perf_counter() - middle) / (middle - start))
    return statistics.median(ratios)


def test_benchmark_table_slots_speedup():
    rng = random.Random(59_100)
    payload = bytes(rng.randrange(256) for _ in range(120_000))
    element_count = 90_000
    ratio = _median_ratio(
        lambda: ref_table_slots(payload, 0, len(payload), element_count),
        lambda: table_slots(payload, 0, len(payload), element_count),
        9,
    )
    assert ratio < 0.6, f"table_slots not faster: new/old={ratio:.3f}"


def test_benchmark_loop_triangles_speedup():
    """The margin is thin (about 0.8 against 0.9), so compare best CPU times.

    The median of wall-time pairs still reached 0.935 on a loaded machine.
    Alternating the calls shares the load, ``thread_time`` leaves out the
    wait for a core and the minimum drops the slowed samples.
    """
    rng = random.Random(59_200)
    points = [(rng.uniform(-10, 10), rng.uniform(-10, 10), rng.uniform(-10, 10)) for _ in range(400)]
    idxs = list(range(400))
    clock = time.perf_counter if sys.platform == "win32" else time.thread_time

    def sample(function, reps: int) -> float:
        start = clock()
        for _ in range(reps):
            function(0x42, idxs, points)
        return clock() - start

    # A single call is shorter than the CPU clock tick on some hosts, which
    # reads it as zero. Each sample repeats the call until it lasts 20 ms.
    reps = 1
    while sample(ref_loop_triangles, reps) < 0.02:
        reps *= 2
    best_old = best_new = math.inf
    # A busy host can slow one whole window. Later windows only lower the two
    # minima; the limit stays the same.
    for attempt in range(10):
        if attempt:
            time.sleep(0.2)
        for _ in range(9):
            best_old = min(best_old, sample(ref_loop_triangles, reps))
            best_new = min(best_new, sample(_loop_triangles, reps))
        if best_new / best_old < 0.9:
            break
    ratio = best_new / best_old
    assert ratio < 0.9, f"_loop_triangles not faster: new/old={ratio:.3f}"


# ---------------------------------------------------------------------------
# Tolerance-match batch helper parity and benchmark guard
# ---------------------------------------------------------------------------


def _ref_tol_unmatched(unmatched, pts, tol=NOISE_REL):
    return [
        v
        for v in unmatched
        if (best := _tol_match(v, pts)) is None or best > tol
    ]


def test_tol_unmatched_differential_fuzz():
    rng = random.Random(2026_1226)
    for _ in range(150):
        n_pts = rng.randrange(0, 80)
        scale_exp = rng.choice([0.05, 1.0, 100.0, 1e6])
        planar_axis = rng.choice([None, None, 0, 1, 2])
        pts = []
        for _ in range(n_pts):
            coords = [rng.uniform(-scale_exp, scale_exp) for _ in range(3)]
            if planar_axis is not None:
                coords[planar_axis] = rng.choice([0.0, -42.5]) if not pts else pts[0][planar_axis]
            pts.append(tuple(coords))
        if pts and rng.random() < 0.3:
            pts.append(pts[0])  # exercise duplicate points

        unmatched = []
        n_queries = rng.randrange(0, 60)
        for _ in range(n_queries):
            mode = rng.randrange(5)
            if pts and mode == 0:
                # Strictly within NOISE_REL
                p = rng.choice(pts)
                sc = max(1.0, abs(p[0]), abs(p[1]), abs(p[2]))
                unmatched.append(
                    tuple(c + rng.uniform(-0.9, 0.9) * NOISE_REL * sc for c in p)
                )
            elif pts and mode == 1:
                # Near the exact NOISE_REL boundary (slightly inside or outside)
                p = rng.choice(pts)
                sc = max(1.0, abs(p[0]), abs(p[1]), abs(p[2]))
                axis = rng.randrange(3)
                factor = rng.choice([1.0 - 1e-9, 1.0, 1.0 + 1e-9, 1.0 + 1e-6])
                sign = rng.choice([-1.0, 1.0])
                q = list(p)
                q[axis] += sign * factor * NOISE_REL * sc
                unmatched.append(tuple(q))
            elif pts and mode == 2:
                # Exact match
                unmatched.append(rng.choice(pts))
            else:
                # Random point (likely miss)
                unmatched.append(
                    tuple(rng.uniform(-scale_exp, scale_exp) for _ in range(3))
                )

        expected = _ref_tol_unmatched(unmatched, pts)
        got = _tol_unmatched(unmatched, pts)
        assert got == expected
        got_set = _tol_unmatched(unmatched, set(pts))
        assert got_set == expected

        got_first = _tol_unmatched(unmatched, pts, stop_on_first=True)
        if expected:
            assert got_first == [expected[0]]
        else:
            assert got_first == []


def test_tol_unmatched_boundary_and_edge_cases():
    # Empty sets
    assert _tol_unmatched([], []) == []
    assert _tol_unmatched([], [(1.0, 2.0, 3.0)]) == []
    assert _tol_unmatched([(1.0, 2.0, 3.0)], []) == [(1.0, 2.0, 3.0)]
    assert _tol_unmatched(
        [(1.0, 2.0, 3.0), (4.0, 5.0, 6.0)], [], stop_on_first=True
    ) == [(1.0, 2.0, 3.0)]

    # Exact NOISE_REL boundary at negative & large scales
    for base in (0.0, -0.25, -1e6, 1e6):
        v = (base, -base, base * 0.5)
        scale = max(1.0, abs(v[0]), abs(v[1]), abs(v[2]))
        p_in = (v[0] + NOISE_REL * scale * (1.0 - 1e-12), v[1], v[2])
        p_out = (v[0] + NOISE_REL * scale * (1.0 + 1e-12), v[1], v[2])
        assert _tol_unmatched([v], [p_in]) == _ref_tol_unmatched([v], [p_in])
        assert _tol_unmatched([v], [p_out]) == _ref_tol_unmatched([v], [p_out])

    # Planar clouds along each constant axis
    for const_axis in (0, 1, 2):
        pts = []
        for i in range(50):
            c = [float(i), float(-i * 2), float(i * 0.5)]
            c[const_axis] = 7.5
            pts.append(tuple(c))
        queries = [
            tuple(x + (5e-6 if j != const_axis else 0.0) for j, x in enumerate(p))
            for p in pts
        ]
        assert _tol_unmatched(queries, pts) == []

    # Non-finite points in pts must not corrupt bisect ordering or match finite vertices
    pts_with_nonfinite = [
        (math.nan, 0.0, 0.0),
        (0.0, math.inf, 0.0),
        (0.0, 0.0, -math.inf),
        (10.0, 20.0, 30.0),
        (-5.0, 2.0, 1.0),
    ]
    v_match = (10.0 + 1e-7, 20.0, 30.0)
    v_miss = (100.0, 200.0, 300.0)
    v_nan = (math.nan, 20.0, 30.0)
    v_inf = (math.inf, 20.0, 30.0)
    assert _tol_unmatched(
        [v_match, v_miss, v_nan, v_inf], pts_with_nonfinite
    ) == [v_miss, v_nan, v_inf]
    assert _tol_unmatched(
        [v_match, v_nan, v_miss], pts_with_nonfinite, stop_on_first=True
    ) == [v_nan]
    assert _tol_unmatched(
        [v_match], [(math.nan, math.nan, math.nan), (math.inf, 0.0, 0.0)]
    ) == [v_match]


def test_benchmark_tol_unmatched_speedup():
    rng = random.Random(59_300)
    n = 1500
    pts = [
        (rng.uniform(-1000.0, 1000.0), rng.uniform(-1000.0, 1000.0), rng.uniform(-1000.0, 1000.0))
        for _ in range(n)
    ]
    noisy = [
        (x + 1e-7 * max(1.0, abs(x)), y - 1e-7 * max(1.0, abs(y)), z + 1e-7 * max(1.0, abs(z)))
        for (x, y, z) in pts
    ]

    old = _best_time(lambda: _ref_tol_unmatched(noisy, pts), 1)
    new = _best_time(lambda: _tol_unmatched(noisy, pts), 3)
    assert _tol_unmatched(noisy, pts) == []
    assert _region_absorbs(pts, noisy) is True
    assert new < old * 0.05, (
        f"_tol_unmatched not dramatically faster: old={old:.4f}s new={new:.4f}s"
    )

