"""dyn-828 (#913, N-641): the extended-record area census, re-derived from its CSVs.

The corpus run is not repeated here (CI has no corpus): the test checks that
the committed note's tables are exactly what the committed CSVs give, that
the CSVs agree with each other, and the census's geometric tests on synthetic
meshes: the blockwise cover, duplicate and edge measures against a plain loop
over every pair (#71).
"""

from __future__ import annotations

import importlib.util
import math
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "dyn828_census", ROOT / "scripts/triage/dyn828_extended_area_census.py"
)
assert _spec and _spec.loader
dyn828 = importlib.util.module_from_spec(_spec)
sys.modules["dyn828_census"] = dyn828
_spec.loader.exec_module(dyn828)


def test_note_tables_rederive_from_the_csvs() -> None:
    parts = dyn828.read_csv(dyn828.PARTS_CSV)
    buckets = dyn828.read_csv(dyn828.PART_BUCKETS_CSV)
    note = dyn828.NOTE.read_text(encoding="utf-8")
    assert note == dyn828.splice(note, dyn828.render_tables(parts, buckets))


def test_csvs_are_consistent() -> None:
    parts = dyn828.read_csv(dyn828.PARTS_CSV)
    buckets = dyn828.read_csv(dyn828.PART_BUCKETS_CSV)
    assert parts and buckets
    assert dyn828.consistency(parts, buckets) == []


def test_the_candidate_never_takes_an_l2_pass_away() -> None:
    for row in dyn828.read_csv(dyn828.PARTS_CSV):
        if row["l2_before"] == dyn828.L2_PASS:
            assert row["l2_after"] == dyn828.L2_PASS, row["sha12"]
        if row["guard"] == "reverted-open":
            assert row["candidate_triangles"] == "0", row["sha12"]


def test_bucket_names() -> None:
    assert dyn828.bucket_name(0x47, "esc", 2) == "0x47-esc-w2"
    for row in dyn828.read_csv(dyn828.PART_BUCKETS_CSV):
        marker, form, width = row["bucket"].split("-")
        assert int(marker, 16) in dyn828.EXTENDED_MARKERS
        assert form in dyn828.FORMS
        assert width in ("w1", "w2", "w3")


def test_cover_selftest() -> None:
    pytest.importorskip("numpy")
    assert dyn828.selftest() == 0


# --- the blockwise measures against the plain definition (#71) ---------------


def _random_mesh(seed: int):
    """Triangles on a coarse grid of three z planes, with planted overlaps.

    The grid makes coplanar overlaps common; on top of the random triangles go
    re-listings of either winding, degenerate triangles, slivers and one
    triangle hundreds of cells wide in x and y.
    """
    rng = random.Random(seed)
    points, tris = [], []

    def corner(x, y, z):
        points.append((float(x), float(y), float(z)))
        return len(points) - 1

    for _ in range(45):
        x, y, z = rng.randrange(6), rng.randrange(6), rng.choice((0.0, 1e-3, 1.0))
        a, b = rng.choice((1, 2)), rng.choice((1, 2))
        t = [corner(x, y, z), corner(x + a, y, z), corner(x, y + b, z)]
        rng.shuffle(t)
        tris.append(tuple(t))
    for t in rng.sample(tris, 6):
        tris.append((t[1], t[2], t[0]))
        tris.append((t[0], t[2], t[1]))
        tris.append(tuple(corner(*points[i]) for i in t))
    p, q = corner(1, 1, 0), corner(3, 3, 0)
    tris += [(p, p, q), (p, q, corner(2, 2, 0))]
    tris.append((p, corner(5, 1, 0), corner(5, 1.05, 0)))
    tris.append((corner(-400, -400, 0), corner(900, -400, 0), corner(-400, 900, 0)))
    tris.append((corner(-9, -9, -9), corner(9, 9, 9), corner(-9, 9, 9)))
    rng.shuffle(tris)
    faces = [rng.randrange(12) for _ in tris]
    return points, tris, faces


def _dot(u, v):
    return sum(x * y for x, y in zip(u, v))


def _sub(u, v):
    return [x - y for x, y in zip(u, v)]


def _cross(u, v):
    return [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]


def _covered_by_definition(points, tris, faces, extended, tol):
    """The four cover flags from the docstring's definition, one pair at a time."""
    shapes, boxes, sides = [], [], []
    for t in tris:
        a, b, c = (points[i] for i in t)
        normal = _cross(_sub(b, a), _sub(c, a))
        size = math.sqrt(_dot(normal, normal))
        centroid = [(x + y + z) / 3.0 for x, y, z in zip(a, b, c)]
        shapes.append(((a, b, c), [x / size for x in normal] if size else None, centroid))
        low = [min(v) - tol for v in zip(a, b, c)]
        high = [max(v) + tol for v in zip(a, b, c)]
        boxes.append((low, high))
        sides.append(max(_sub(high, low)))
    ranked = sorted(sides)
    half = len(ranked) // 2
    median = ranked[half] if len(ranked) % 2 else (ranked[half - 1] + ranked[half]) / 2
    cell = max(median, tol)
    flags = [[False] * len(tris) for _ in range(4)]
    wide = 0
    for j, (corners, normal, _centroid) in enumerate(shapes):
        if normal is None:
            continue
        low, high = boxes[j]
        first = [math.floor(v / cell) for v in low]
        last = [math.floor(v / cell) for v in high]
        big = math.prod(k - i + 1 for i, k in zip(first, last)) > dyn828.BIG_SPAN_CELLS
        wide += big
        for i, (_corners, facing, p) in enumerate(shapes):
            if i == j or not extended[i] or facing is None:
                continue
            if big:
                near = all(lo <= x <= hi for lo, x, hi in zip(low, p, high))
            else:
                near = all(lo <= math.floor(x / cell) <= hi for lo, x, hi in zip(first, p, last))
            distance = _dot(_sub(p, corners[0]), normal)
            if not near or abs(distance) > tol:
                continue
            foot = [x - distance * n for x, n in zip(p, normal)]
            inside = True
            for u, v in zip(corners, corners[1:] + corners[:1]):
                edge = _sub(v, u)
                margin = _dot(_cross(edge, _sub(foot, u)), normal)
                inside &= margin >= -tol * math.sqrt(_dot(edge, edge))
            if not inside:
                continue
            same_facing = _dot(facing, normal) > 0
            if faces[i] == faces[j]:
                flags[2][i] = True
            elif same_facing:
                flags[0][i] = True
                flags[3][i] |= j < i
            else:
                flags[1][i] = True
    return flags, wide


@pytest.mark.parametrize("seed", range(4))
def test_cover_flags_match_the_pairwise_definition(seed: int) -> None:
    np = pytest.importorskip("numpy")
    points, tris, faces = _random_mesh(seed)
    extended = [f % 4 != 0 for f in faces]
    V, T, fid = np.array(points), np.array(tris), np.array(faces)
    unit, area, cen = dyn828.tri_geometry(np, V, T)
    query = np.nonzero(np.array(extended) & (area > 0))[0]
    tol = dyn828.COVER_TOL_MM
    expected, wide = _covered_by_definition(points, tris, faces, extended, tol)
    # Every branch is exercised: each flag is set and unset, one triangle is wide.
    assert all(any(flag) and not all(flag) for flag in expected)
    assert wide
    for block, limit in ((1, 1), (3, 7), (dyn828.TRIANGLE_BLOCK, dyn828.PAIR_BLOCK)):
        got = dyn828.cover_flags(np, V, T, fid, unit, area, cen, query, tol, block, limit)
        assert [flag.tolist() for flag in got] == expected


@pytest.mark.parametrize("length, covered", [(300.0, True), (3000.0, False)])
def test_a_wide_triangle_covers_only_inside_its_grown_box(length: float, covered: bool) -> None:
    """Past a sharp tip the side test still holds; only the wide rule looks at the box."""
    np = pytest.importorskip("numpy")
    V = np.array(
        [[0, 0, 0], [length, 0, 0], [length, 0.5, 0], [-1, -0.5, 0], [0, -0.5, 0], [-0.5, 1, 0],
         [0, 50, 0], [1, 50, 0], [0, 51, 0]], dtype=float
    )
    T = np.array([[0, 1, 2], [3, 4, 5], [6, 7, 8]])
    unit, area, cen = dyn828.tri_geometry(np, V, T)
    same, *_ = dyn828.cover_flags(
        np, V, T, np.arange(3), unit, area, cen, np.array([1]), dyn828.COVER_TOL_MM
    )
    assert same.tolist() == [False, covered, False]


def test_cover_pairs_are_listed_once_and_in_bounded_blocks() -> None:
    np = pytest.importorskip("numpy")
    points, tris, _faces = _random_mesh(0)
    V, T = np.array(points), np.array(tris)
    _unit, area, cen = dyn828.tri_geometry(np, V, T)
    query = np.nonzero(area > 0)[0]

    def listed(block, limit):
        found = []
        for pa, pb in dyn828.cover_pairs(np, V, T, area, cen, query, 2e-3, block, limit):
            assert 0 < len(pa) == len(pb) <= limit
            found += zip(pa.tolist(), pb.tolist())
        assert len(found) == len(set(found))
        return set(found)

    assert listed(2, 5) == listed(dyn828.TRIANGLE_BLOCK, dyn828.PAIR_BLOCK) != set()


def test_coordinate_duplicates_match_the_tuple_identity() -> None:
    np = pytest.importorskip("numpy")
    points, tris, _faces = _random_mesh(1)
    n = len(points)
    # -0.0 is 0.0; a NaN coordinate never repeats, not even through one vertex.
    points += [(0.0, 7.0, 0.0), (-0.0, 7.0, -0.0), (9.0, 9.0, 9.0), (8.0, 8.0, 0.0)]
    points += [(math.nan, 0.0, 0.0)]
    tris += [(n, n + 2, n + 3), (n + 3, n + 1, n + 2), (n + 2, n + 3, n + 4), (n + 2, n + 3, n + 4)]
    V, T = np.array(points), np.array(tris)
    seen, expected = set(), []
    for t in tris:
        key = tuple(sorted(tuple(V[i].tolist()) for i in t))
        expected.append(key in seen)
        seen.add(key)
    assert expected[-4:] == [False, True, False, False]
    assert sum(expected) > 6
    assert dyn828.coordinate_duplicates(np, V, T).tolist() == expected


def test_edge_invariants_match_mesh_stats() -> None:
    np = pytest.importorskip("numpy")
    from catpart.geometry.mesh import mesh_stats

    tetra = [(0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0)]
    meshes = [[], tetra, tetra[:3], tetra + [(0, 1, 4)], tetra + tetra, [(0, 0, 1)]]
    meshes.append(_random_mesh(2)[1])
    seen = set()
    for tris in meshes:
        stats = mesh_stats(tris)
        got = dyn828.edge_invariants(np, np.array(tris, dtype=np.int64).reshape(-1, 3))
        assert got == (stats.manifold, stats.closed)
        seen.add(got)
    assert seen == {(True, True), (True, False), (False, False)}


def test_capture_names_the_bucket_of_each_parsed_record() -> None:
    from catpart.geometry import composite

    refs = b"".join(i.to_bytes(2, "big") for i in (0, 1, 2, 3, 1, 4))
    size = (6).to_bytes(4, "little")
    plain = b"\x01\x47\x01\x01\x00\xff" + size + b"\x03" + refs
    escaped = b"\x01\x47\xff" + (1).to_bytes(4, "little") + b"\x01\x00\xff" + size + b"\x03" + refs
    data = plain + escaped
    capture = dyn828._Capture(composite)
    try:
        capture.reset(data)
        records, _ = composite.parse_extended_facet_records(data, 0, len(data), 100, [])
    finally:
        composite.parse_extended_facet_records = capture._orig_parse
        composite._parse_escaped_extended_records = capture._orig_escaped
    assert [r.offset for r in records] == [0, len(plain)]
    assert {o: capture.bucket(o) for o in capture.records} == {
        0: "0x47-u8-w2",
        len(plain): "0x47-esc-w2",
    }


def test_the_vulcan_rows_add_up_and_stay_under_the_reopen_criterion() -> None:
    parts = dyn828.read_csv(dyn828.VULCAN_PARTS_CSV)
    buckets = dyn828.read_csv(dyn828.VULCAN_BUCKETS_CSV)
    assert len(parts) == 1 and len(buckets) == 22
    assert dyn828.vulcan_errors(parts, buckets) == []
    # Positive controls: a repeated bucket and a lost record are both seen.
    repeated = [dict(buckets[0], dup_area=buckets[0]["area"]), *buckets[1:]]
    assert any("reopen" in e for e in dyn828.vulcan_errors(parts, repeated))
    assert dyn828.vulcan_errors(parts, buckets[1:])
