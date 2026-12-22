"""Differential and performance guards for the ref-width vote (dyn-54).

The reference functions below are a verbatim copy of the pre-change
``catpart.geometry.vote`` logic (2026-12-07, HEAD 1e5debf).  Every
optimized function is fuzzed against its reference over the full input
domain the decoder uses -- widths 1/2/3, both endians, bytes /
bytearray / memoryview, OOB spans, repeats, skips and dup-pins,
non-planar loops, ties and empty/degenerate records -- so a speed-up can
never quietly change a tie-break, an OOB arm or a boundary decision.
"""

from __future__ import annotations

import random
import struct
import time

import pytest

from catpart.geometry.vote import (
    PLANE_TOL,
    WidthCandidate,
    _rank_key,
    groups_repeat,
    loop_plane_penalty,
    loop_plane_status,
    read_refs,
    refs_oob,
    vote_ref_width,
)


# --- the pre-change reference (verbatim, renamed) -------------------------


def _orig_read_refs(data, start: int, n: int, width: int, little: bool):
    if width == 1:
        return [data[start + j] for j in range(n)]
    if width == 2 and little:
        return [
            int.from_bytes(data[start + 2 * j : start + 2 * j + 2], "little")
            for j in range(n)
        ]
    return [
        int.from_bytes(data[start + width * j : start + width * (j + 1)], "big")
        for j in range(n)
    ]


def _orig_groups_repeat(refs, tri_count: int, counts):
    for start in range(0, 3 * tri_count, 3):
        if len(set(refs[start : start + 3])) < 3:
            return True
    off = 3 * tri_count
    for c in counts:
        if c > 0 and len(set(refs[off : off + c])) < c:
            return True
        off += c
    return False


def _orig_refs_oob(refs, element_count) -> bool:
    return element_count is not None and any(r >= element_count for r in refs)


def _orig_loop_plane_status(loop, normal, elements):
    nn = (normal[0] ** 2 + normal[1] ** 2 + normal[2] ** 2) ** 0.5
    if nn == 0:
        return "nonplanar", 0.0
    pts = [elements[r][1] for r in loop]
    p0 = pts[0]
    worst = 0.0
    for p in pts[1:]:
        d = (
            (p[0] - p0[0]) * normal[0]
            + (p[1] - p0[1]) * normal[1]
            + (p[2] - p0[2]) * normal[2]
        ) / nn
        if abs(d) > worst:
            worst = abs(d)
        if abs(d) > PLANE_TOL:
            return "nonplanar", abs(d)
    return "coplanar", worst


def _orig_dup_pin_map(elements, loop):
    pin = {}
    for r in loop:
        if elements[r][1] is not None:
            continue
        j = r - 1
        while j >= 0 and elements[j][1] is None:
            j -= 1
        if j < 0:
            return None
        pin[r] = j
    return pin


def _orig_loop_plane_penalty(refs, tri_count: int, counts, normal, elements, skips):
    nonplanar = 0
    if normal is None or elements is None:
        return 0
    off = 3 * tri_count
    for c in counts:
        loop = refs[off : off + c]
        off += c
        if not loop:
            continue
        if any(r >= len(elements) for r in loop):
            continue
        if any(r in skips for r in loop):
            pin = _orig_dup_pin_map(elements, loop)
            if pin is None:
                continue
            test = [pin.get(r, r) for r in loop]
        else:
            test = loop
        st, _res = _orig_loop_plane_status(test, normal, elements)
        if st == "nonplanar":
            nonplanar += 1
    return nonplanar


def _orig_vote_ref_width(
    data,
    n: int,
    candidates,
    element_count=None,
    normal=None,
    elements=None,
    repeats_ranked: bool = True,
):
    skips = (
        {i for i, (_v, pt) in enumerate(elements) if pt is None}
        if elements is not None and normal is not None
        else None
    )
    best = None
    best_key = None
    for cand in candidates:
        refs = _orig_read_refs(data, cand.counts_end, n, cand.width, cand.little)
        repeats = _orig_groups_repeat(refs, cand.tri_count, cand.counts)
        if repeats and not repeats_ranked:
            continue
        oob = _orig_refs_oob(refs, element_count)
        nonplanar = _orig_loop_plane_penalty(
            refs, cand.tri_count, cand.counts, normal, elements, skips
        )
        key = _rank_key(cand, oob, repeats, nonplanar)
        if best is None or key < best_key:
            best = (tuple(refs), cand.counts, cand.width, cand.end)
            best_key = key
    if best is None:
        return None
    refs = best[0]
    if _orig_refs_oob(refs, element_count):
        return None
    return best


# --- exact comparison helpers --------------------------------------------


def _bits(value):
    """A structure whose equality is bit-exact (NaN and -0.0 included)."""
    if isinstance(value, float):
        return ("float", struct.pack("<d", value))
    if isinstance(value, tuple):
        return tuple(_bits(v) for v in value)
    return value


def _outcome(fn, *args):
    try:
        return ("ok", _bits(fn(*args)))
    except Exception as exc:  # the failure arm is part of the contract
        return ("error", type(exc))


# --- read_refs ------------------------------------------------------------


def _carriers(raw: bytes):
    yield "bytes", raw
    yield "bytearray", bytearray(raw)
    yield "memoryview", memoryview(raw)


@pytest.mark.parametrize("carrier", ["bytes", "bytearray", "memoryview"])
def test_read_refs_matches_reference(carrier):
    rng = random.Random(0xD54 + len(carrier))
    for _ in range(600):
        raw = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 48)))
        data = dict(_carriers(raw))[carrier]
        start = rng.randrange(-6, 52)
        n = rng.randrange(0, 12)
        width = rng.choice((1, 2, 3, 4))
        little = rng.choice((True, False))
        assert _outcome(read_refs, data, start, n, width, little) == _outcome(
            _orig_read_refs, data, start, n, width, little
        ), (carrier, start, n, width, little)


def test_read_refs_memoryview_formats_match_reference():
    rng = random.Random(4242)
    raw = bytes(rng.randrange(256) for _ in range(64))
    views = [
        memoryview(raw),
        memoryview(raw).cast("b"),
        memoryview(raw).cast("c"),
        memoryview(raw).cast("H"),
        memoryview(bytearray(raw)),
    ]
    for data in views:
        for start in range(-3, 12):
            for n in range(0, 8):
                for width in (1, 2, 3):
                    for little in (True, False):
                        assert _outcome(
                            read_refs, data, start, n, width, little
                        ) == _outcome(
                            _orig_read_refs, data, start, n, width, little
                        ), (data.format, data.itemsize, start, n, width, little)


# --- groups_repeat --------------------------------------------------------


def test_groups_repeat_matches_reference():
    rng = random.Random(0x6E0)
    for _ in range(2500):
        refs = [rng.randrange(0, 6) for _ in range(rng.randrange(0, 20))]
        tri_count = rng.randrange(0, 6)
        counts = tuple(rng.randrange(-1, 7) for _ in range(rng.randrange(0, 6)))
        assert groups_repeat(refs, tri_count, counts) == _orig_groups_repeat(
            refs, tri_count, counts
        ), (refs, tri_count, counts)


def test_groups_repeat_exhaustive_small():
    for length in range(0, 8):
        for bits in range(2**length):
            refs = [(bits >> i) & 1 for i in range(length)]
            for tri_count in range(0, 3):
                for counts in ((), (0,), (1,), (2,), (3,), (4,), (5,), (2, 3)):
                    assert groups_repeat(refs, tri_count, counts) == (
                        _orig_groups_repeat(refs, tri_count, counts)
                    ), (refs, tri_count, counts)


# --- refs_oob -------------------------------------------------------------


def test_refs_oob_matches_reference():
    rng = random.Random(0x0B)
    for _ in range(1000):
        refs = [rng.randrange(-3, 20) for _ in range(rng.randrange(0, 12))]
        element_count = rng.choice((None, -1, 0, 1, 5, 20))
        assert refs_oob(refs, element_count) == _orig_refs_oob(refs, element_count)
        assert refs_oob(tuple(refs), element_count) == _orig_refs_oob(
            tuple(refs), element_count
        )


# --- loop_plane_status ----------------------------------------------------


def _rand_point(rng):
    pool = [0.0, -0.0, 1.0, -1.0, 0.5, 2e-3, 2.0000001e-3]
    if rng.random() < 0.2:
        return rng.choice(
            (
                (float("nan"), 1.0, 2.0),
                (float("inf"), 0.0, 0.0),
                (float("-inf"), 1.0, 0.0),
            )
        )
    return tuple(rng.choice(pool) + rng.uniform(-0.2, 0.2) for _ in range(3))


def test_loop_plane_status_matches_reference():
    rng = random.Random(0x9A4E)
    for _ in range(1200):
        size = rng.randrange(1, 10)
        elements = [(i, _rand_point(rng)) for i in range(size)]
        loop = [rng.randrange(0, size) for _ in range(rng.randrange(1, 6))]
        normal = rng.choice(
            (
                (0.0, 0.0, 0.0),
                (float("nan"), 1.0, 2.0),
                (float("inf"), 0.0, 1.0),
                _rand_point(rng),
            )
        )
        assert _outcome(loop_plane_status, loop, normal, elements) == _outcome(
            _orig_loop_plane_status, loop, normal, elements
        ), (loop, normal, elements)


def test_loop_plane_status_empty_loop_matches_reference():
    elements = [(0, (0.0, 0.0, 0.0))]
    assert _outcome(loop_plane_status, [], (1.0, 0.0, 0.0), elements) == _outcome(
        _orig_loop_plane_status, [], (1.0, 0.0, 0.0), elements
    )


# --- loop_plane_penalty ----------------------------------------------------


def test_loop_plane_penalty_matches_reference():
    rng = random.Random(0x9A4F)
    for _ in range(1200):
        size = rng.randrange(0, 10)
        elements = []
        for i in range(size):
            pt = None if rng.random() < 0.3 else _rand_point(rng)
            elements.append((i, pt))
        skips = {i for i, (_v, pt) in enumerate(elements) if pt is None}
        refs = [rng.randrange(-2, size + 3) for _ in range(rng.randrange(0, 20))]
        tri_count = rng.randrange(0, 4)
        counts = tuple(rng.randrange(-1, 6) for _ in range(rng.randrange(0, 5)))
        normal = rng.choice((None, (0.0, 0.0, 0.0), _rand_point(rng)))
        elems = rng.choice((None, elements))
        assert _outcome(
            loop_plane_penalty, refs, tri_count, counts, normal, elems
        ) == _outcome(
            _orig_loop_plane_penalty, refs, tri_count, counts, normal, elems, skips
        ), (refs, tri_count, counts, normal, elems)


# --- vote_ref_width -------------------------------------------------------


def _random_candidate(rng, n):
    return WidthCandidate(
        width=rng.choice((1, 2, 3)),
        little=rng.choice((True, False)),
        counts=tuple(rng.randrange(0, 5) for _ in range(rng.randrange(0, 4))),
        counts_end=rng.randrange(0, 8),
        end=rng.randrange(0, 40),
        exact=rng.choice((True, False)),
        tri_count=rng.randrange(0, 4),
        relaxed_u16=rng.choice((True, False)),
        k=rng.randrange(0, 4),
    )


def test_vote_ref_width_matches_reference():
    rng = random.Random(0xD54A)
    for _ in range(1500):
        n = rng.randrange(0, 15)
        data = bytes(rng.randrange(256) for _ in range(160))
        candidates = [_random_candidate(rng, n) for _ in range(rng.randrange(0, 6))]
        element_count = rng.choice((None, 0, 1, 4, 8, 50))
        size = rng.randrange(0, 12)
        elements = None
        normal = None
        if rng.random() < 0.6:
            elements = [
                (
                    i,
                    None if rng.random() < 0.25 else _rand_point(rng),
                )
                for i in range(size)
            ]
            normal = rng.choice((None, (0.0, 0.0, 0.0), _rand_point(rng)))
        repeats_ranked = rng.choice((True, False))
        got = _outcome(
            vote_ref_width,
            data,
            n,
            iter(candidates),
            element_count,
            normal,
            elements,
            repeats_ranked,
        )
        want = _outcome(
            _orig_vote_ref_width,
            data,
            n,
            iter(candidates),
            element_count,
            normal,
            elements,
            repeats_ranked,
        )
        assert got == want, (
            n,
            candidates,
            element_count,
            normal,
            elements,
            repeats_ranked,
        )


def test_vote_ref_width_exhaustive_small():
    # Every (width, endian, exact, repeats) shape over a tiny ref stream.
    data = bytes([0, 1, 1, 2, 2, 2, 3, 3, 3, 0, 0, 1, 1, 1, 2, 2])
    for n in range(0, 5):
        for width in (1, 2, 3):
            for little in (True, False):
                for exact in (True, False):
                    for tri_count in (0, 1):
                        for counts in ((), (2,), (3,), (4,), (0, 3)):
                            cands = [
                                WidthCandidate(
                                    width=width,
                                    little=little,
                                    counts=counts,
                                    counts_end=1,
                                    end=1 + width * n,
                                    exact=exact,
                                    tri_count=tri_count,
                                )
                            ]
                            for element_count in (None, 0, 2, 6):
                                for repeats_ranked in (True, False):
                                    assert vote_ref_width(
                                        data,
                                        n,
                                        iter(cands),
                                        element_count=element_count,
                                        repeats_ranked=repeats_ranked,
                                    ) == _orig_vote_ref_width(
                                        data,
                                        n,
                                        iter(cands),
                                        element_count=element_count,
                                        repeats_ranked=repeats_ranked,
                                    )


# --- performance sanity ---------------------------------------------------


def test_read_refs_is_substantially_faster_on_a_large_batch():
    raw = bytes(range(256)) * 4000  # ~1 MiB
    n = 120_000
    # Warm both paths once.
    assert read_refs(raw, 0, n, 1, False) == _orig_read_refs(raw, 0, n, 1, False)

    def best(fn, rounds=3):
        times = []
        for _ in range(rounds):
            t0 = time.perf_counter()
            fn(raw, 0, n, 1, False)
            times.append(time.perf_counter() - t0)
        return min(times)

    fast = best(read_refs)
    slow = best(_orig_read_refs)
    # The u8 path is a C-level slice; even a loaded runner clears this.
    assert fast < slow * 0.5, (fast, slow)
