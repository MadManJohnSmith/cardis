"""Corpus-free tests for the compact see-body face-GP route.

``fixtures_gen`` writes the measured layout (dyn-883). A node declares its
faces, and each face record starts where the one before it ends.
"""

from __future__ import annotations

import struct

import pytest

from catpart.geometry import build_export, mesh, seebody_gp

from fixtures_gen import (
    SEEBODY_CREASE_COLORS,
    build_seebody_crease_fixture,
    p1g,
    seebody_face,
    seebody_node,
    seebody_normals,
    seebody_unclosed_face,
)
from timing_guard import best_seconds

TETRA = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0), (0.0, 0.0, 10.0)]
TETRA_TRIS = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]
FULL = [0, 0, 0, 0]

SIX = [*TETRA, (10.0, 10.0, 0.0), (5.0, 5.0, 10.0)]
#: A strip of 4, a strip of 3 and a fan of 3 on SIX: 4 triangles.
MIXED = {"strips": [(0, 1, 2, 3), (3, 4, 5)], "fans": [(5, 0, 3)]}

RED, GREEN, BLUE = (200, 10, 20), (30, 200, 40), (50, 60, 200)


#: Plain normals (x, y and a bit for the sign of z) that also fit the layout
#: with a 4-bit shape per normal, which would end them too early.
AMBIGUOUS_NORMALS = {
    n: p1g(3 * n) + (b"\x00" + b"\x66" * ((n + 1) // 2)).ljust(4 * n + 1, b"\x00")
    for n in (1, 2, 4)
}


def tetra(*faces, **node) -> bytes:
    node.setdefault("slots", FULL)
    return seebody_node(TETRA, faces or [seebody_face(TETRA_TRIS)], **node)


def counts(scan) -> tuple[int, int, int]:
    return scan.records_total, scan.records_exact_close, scan.records_accepted


def test_a_closed_node_exports(tmp_path) -> None:
    path = tmp_path / "tetra.CATPart"
    path.write_bytes(tetra(seebody_face(TETRA_TRIS, color=RED)))
    summary = build_export(path, tmp_path / "tetra.ply")
    assert (summary["vertex_count"], summary["triangle_count"]) == (4, 4)
    assert summary["mesh"]["closed"] is True
    assert summary["seebody_gp"] == {
        "source": seebody_gp.SOURCE,
        "nodes": 1,
        "full_write_nodes": 0,
        "records_total": 1,
        "records_exact_close": 1,
        "records_accepted": 1,
        "degenerate_filtered": 0,
        "native_color_count": 1,
    }
    assert summary["quality"]["status"] == "complete"
    assert [w["class"] for w in summary["warnings"]] == ["seebody-compact-face-gp-meshed"]


# --- the chain of face records ----------------------------------------------


def test_every_declared_face_is_read_with_its_own_colour() -> None:
    # The attribute comes after its record: a reader that takes it for the
    # start of the next one loses the first face and moves the colours by one.
    scan = seebody_gp.scan_part(
        tetra(
            *(
                seebody_face([tri], color=color)
                for tri, color in zip(TETRA_TRIS, (RED, GREEN, BLUE, RED), strict=True)
            )
        )
    )
    assert counts(scan) == (4, 4, 4)
    assert scan.triangles == tuple(TETRA_TRIS)
    assert scan.tri_colors == (RED, GREEN, BLUE, RED)
    assert scan.tri_face_ids == (0, 1, 2, 3)
    assert [meta["rgb"] for meta in scan.face_meta.values()] == [RED, GREEN, BLUE, RED]


def test_a_face_that_does_not_read_ends_the_walk_and_is_reported(tmp_path) -> None:
    broken = bytearray(seebody_face([TETRA_TRIS[1]]))
    broken[-9] = 1  # the zero byte before the attribute
    data = tetra(seebody_face([TETRA_TRIS[0]]), bytes(broken), seebody_face([TETRA_TRIS[2]]))
    assert counts(seebody_gp.scan_part(data)) == (3, 1, 1)
    path = tmp_path / "partial.CATPart"
    path.write_bytes(data)
    quality = build_export(path, tmp_path / "partial.ply")["quality"]
    assert quality["status"] == "partial"
    assert quality["declined"] == {"route-records-refused": 2}


def test_a_node_that_declares_more_faces_than_it_has_is_partial() -> None:
    scan = seebody_gp.scan_part(tetra(seebody_face(TETRA_TRIS), declared=3))
    assert counts(scan) == (3, 1, 1)


def test_the_declared_count_ends_the_node() -> None:
    scan = seebody_gp.scan_part(tetra(*[seebody_face([t]) for t in TETRA_TRIS], declared=2))
    assert counts(scan) == (2, 2, 2)


def test_each_node_has_its_own_points() -> None:
    first = tetra(seebody_face(TETRA_TRIS, color=RED))
    second = seebody_node(SIX, [seebody_face([(3, 4, 5)], color=BLUE)], slots=[0] * 6)
    scan = seebody_gp.scan_part(b"\x11" * 50 + first + b"\x04\x04\xfd\xff" + second)
    assert scan.nodes == 2
    assert counts(scan) == (2, 2, 2)
    assert scan.triangles == (*TETRA_TRIS, (7, 8, 9))
    assert len(scan.vertices) == 10


# --- the head and the body of a record --------------------------------------


@pytest.mark.parametrize("flag", (0x50, 0x51))
@pytest.mark.parametrize("escape", (False, True))
def test_strips_and_fans_have_a_count_table_each(flag, escape) -> None:
    # One table with the three counts would take a strip value for the count
    # of the fan.
    face = seebody_face([(4, 1, 5)], **MIXED, flag=flag, escape=escape)
    scan = seebody_gp.scan_part(seebody_node(SIX, [face], slots=[0] * 6))
    assert counts(scan) == (1, 1, 1)
    assert scan.triangles == ((4, 1, 5), (0, 1, 2), (3, 2, 1), (3, 4, 5), (5, 0, 3))


@pytest.mark.parametrize("n_points", (255, 256))
def test_references_are_wide_above_255_points(n_points) -> None:
    points = [(float(i), float(i * i % 97), float(i % 5)) for i in range(n_points)]
    face = seebody_face([(0, 1, 2)], fans=[(3, 4, 5)], width=1 if n_points <= 255 else 2)
    scan = seebody_gp.scan_part(seebody_node(points, [face], slots=[0] * n_points))
    assert scan.triangles == ((0, 1, 2), (3, 4, 5))


def test_a_face_with_255_triangles_or_more_escapes_its_count() -> None:
    points = [(float(i), float(i % 2), 0.0) for i in range(302)]
    tris = [(i, i + 1, i + 2) if i % 2 == 0 else (i + 1, i, i + 2) for i in range(300)]
    data = seebody_node(points, [seebody_face(tris, width=2)], slots=[0] * 302)
    assert seebody_gp.scan_part(data).triangles == tuple(tris)


@pytest.mark.parametrize("name", (None, b"", b"32", b"\x51\x00\x00\x02\x0032\x30\x04\x04\xff\xff\xff\xd2\xd2\x50"))
@pytest.mark.parametrize("flag", (0x50, 0x51))
def test_the_name_of_a_record_is_skipped_by_its_length(name, flag) -> None:
    # The last name has the marks of three records: nothing is searched for.
    faces = [seebody_face([tri], name=name, flag=flag) for tri in TETRA_TRIS]
    assert counts(seebody_gp.scan_part(tetra(*faces))) == (4, 4, 4)


KIND_AT = 1 + 4 + 2 + 2 + 40 + 1


@pytest.mark.parametrize("flag, at, value", ((0x51, KIND_AT, 0), (0x51, KIND_AT + 5, 0), (0x50, KIND_AT, 3)))
def test_a_flag_with_the_kind_of_the_other_one_does_not_read(flag, at, value) -> None:
    face = bytearray(seebody_face(TETRA_TRIS, flag=flag))
    assert face[at] != value
    face[at] = value
    assert seebody_gp.scan_part(tetra(bytes(face))) is None


def test_a_transparent_attribute_ends_a_record_too() -> None:
    glass = seebody_face(TETRA_TRIS[:2], mark=0xB0, opacity=0xBD, color=GREEN)
    scan = seebody_gp.scan_part(tetra(glass, seebody_face(TETRA_TRIS[2:], color=RED)))
    assert counts(scan) == (2, 2, 2)
    assert scan.tri_colors == (GREEN, GREEN, RED, RED)


@pytest.mark.parametrize("attribute", ({"mark": 0x31}, {"opacity": 0xBD}, {"mark": 0}))
def test_an_unknown_attribute_does_not_end_a_record(attribute) -> None:
    assert seebody_gp.scan_part(tetra(seebody_face(TETRA_TRIS, **attribute))) is None


@pytest.mark.parametrize(
    "face",
    (
        seebody_face([(0, 1, 9)]),
        seebody_face(strips=[(0, 1)]),
        seebody_face([(0, 1, 2)], normal=(0, 0, 9000)),
        seebody_face([(0, 1, 2), (0, 1, 3), (1, 0, 2)]),
        seebody_face([(0, 0, 1)]),
        seebody_face(),
    ),
    ids=("reference", "short-loop", "normal", "over-used-edge", "collapsed", "empty"),
)
def test_a_face_that_reads_but_is_not_valid_is_refused_alone(face) -> None:
    scan = seebody_gp.scan_part(tetra(face, seebody_face(TETRA_TRIS)))
    assert counts(scan) == (2, 2, 1)
    assert scan.triangles == tuple(TETRA_TRIS)


def test_a_face_that_would_use_an_edge_three_times_is_refused() -> None:
    scan = seebody_gp.scan_part(tetra(seebody_face(TETRA_TRIS), seebody_face([(0, 1, 2)])))
    assert counts(scan) == (2, 2, 1)
    assert mesh.mesh_stats(list(scan.triangles)).manifold is True


# --- the normals and the texture coordinates --------------------------------


@pytest.mark.parametrize(
    "normals",
    (
        seebody_normals(0),
        seebody_normals(1),
        seebody_normals(4),
        seebody_normals(3, shapes=[2, 11, 5]),
        seebody_normals(4, shapes=[0, 6, 7, 8]),
        *AMBIGUOUS_NORMALS.values(),
    ),
    ids=("none", "one", "all", "shaped-odd", "shaped-even", "both-1", "both-2", "both-4"),
)
@pytest.mark.parametrize("texture", (False, True))
def test_the_faces_start_after_the_normals(normals, texture) -> None:
    scan = seebody_gp.scan_part(tetra(normals=normals, texture=texture))
    assert counts(scan) == (1, 1, 1)


@pytest.mark.parametrize(
    "normals",
    (
        b"\x04" + bytes(60),
        seebody_normals(5),
        b"\x03" + b"\xff\x7f\xff\x7f" + b"\x00",
    ),
    ids=("not-triples", "more-than-points", "too-long"),
)
def test_normals_that_do_not_fit_leave_every_face_unread(normals) -> None:
    good = tetra()
    assert seebody_gp.scan_part(tetra(normals=normals)) is None
    assert counts(seebody_gp.scan_part(good + tetra(normals=normals))) == (2, 1, 1)


# --- the points -------------------------------------------------------------


@pytest.mark.parametrize("slots", (None, FULL))
@pytest.mark.parametrize("short_counts", (False, True))
def test_both_point_layouts_and_both_count_forms(slots, short_counts) -> None:
    scan = seebody_gp.scan_part(tetra(slots=slots, short_counts=short_counts))
    assert scan.vertices == tuple(TETRA)
    assert scan.full_write_nodes == (slots is None)


def test_a_point_keeps_the_coordinates_that_it_does_not_write() -> None:
    points = [(1.0, 2.0, 3.0), (1.0, 5.0, 6.0), (1.0, 5.0, 9.0), (4.0, 0.0, 0.0)]
    data = seebody_node(points, [seebody_face(TETRA_TRIS)], slots=[0, 3, 2, 0])
    assert seebody_gp.scan_part(data).vertices == tuple(points)


def test_a_point_that_writes_nothing_is_the_one_before_it() -> None:
    points = [TETRA[0], TETRA[1], TETRA[1], TETRA[2], TETRA[3]]
    tris = [(0, 3, 1), (0, 2, 4), (1, 3, 4), (0, 4, 3)]
    scan = seebody_gp.scan_part(seebody_node(points, [seebody_face(tris)], slots=[0, 0, 1, 0, 0]))
    assert scan.vertices == tuple(TETRA)
    assert scan.triangles == tuple(TETRA_TRIS)


def test_a_leading_keep_is_the_origin_only_if_a_record_uses_it() -> None:
    used = seebody_gp.scan_part(tetra(slots=[1, 0, 0, 0]))
    assert len(used.vertices) == 4 and (0.0, 0.0, 0.0) in used.vertices
    assert mesh.mesh_stats(list(used.triangles)).closed is True
    unused = seebody_gp.scan_part(tetra(seebody_face([(1, 2, 3)]), slots=[1, 0, 0, 0]))
    assert unused.vertices == tuple(TETRA[1:])


def test_a_wrong_write_count_skips_the_node() -> None:
    data = bytearray(tetra())
    at = data.find(b"\xa5\xd4\x68\x53\x00") + 5 + 1
    assert struct.unpack_from("<I", data, at)[0] == 12
    struct.pack_into("<I", data, at, 13)
    assert seebody_gp.scan_part(bytes(data)) is None


def test_an_unknown_point_layout_skips_the_node() -> None:
    data = bytearray(tetra(slots=None))
    data[data.find(b"\xa5\xd4\x68\x53") + 4] = 2
    assert seebody_gp.scan_part(bytes(data)) is None


# --- bytes that are not a node ----------------------------------------------


def test_a_cut_part_never_raises() -> None:
    normals = seebody_normals(3, shapes=[2, 11, 5])
    faces = [seebody_face(TETRA_TRIS[:1], fans=TETRA_TRIS[1:2]), seebody_face(TETRA_TRIS[2:])]
    data = tetra(*faces, normals=normals, texture=True)
    whole = counts(seebody_gp.scan_part(data))
    assert whole == (2, 2, 2)
    for cut in range(len(data)):
        scan = seebody_gp.scan_part(data[:cut])
        assert scan is None or counts(scan)[0] == 2


@pytest.mark.parametrize("value", (0xFFFFFFFF, 1 << 31, 3 * (1 << 28)))
def test_wild_counts_are_refused_before_they_are_used(value) -> None:
    wild = b"\xff" + struct.pack("<I", value)
    face = seebody_face([(0, 1, 2)])
    head = 1 + 4 + 2 + 2 + 40 + 1 + 1  # the P1g of the triangles
    for at in (head, head + 1, head + 2):
        assert seebody_gp.scan_part(tetra(face[:at] + wild + face[at + 1 :])) is None
    data = tetra()
    for at in (seebody_gp.COUNTS_AT + 4, seebody_gp.COUNTS_AT + 5):
        assert seebody_gp.scan_part(data[:at] + wild + data[at + 1 :]) is None


def test_the_points_of_a_node_are_not_searched_for_another() -> None:
    # The shape table of the outer node has the bytes of a whole node.
    table = tetra()
    slots = [byte >> shift & 3 for byte in table for shift in (0, 2, 4, 6)]
    outer = seebody_node([(1.0, 1.0, 1.0)] * len(slots), [], slots=slots, declared=1)
    assert table in outer
    assert seebody_gp.scan_part(outer) is None
    assert counts(seebody_gp.scan_part(outer + tetra())) == (2, 1, 1)


def test_nodes_that_read_the_same_bytes_again_and_again_refuse_the_part() -> None:
    # Good points and a face with more triangles than bytes of its own: each
    # node reads the rest of the part and fails.
    endless = tetra(seebody_unclosed_face(3000))
    good = bytes(9000) + tetra()
    assert counts(seebody_gp.scan_part(endless * 2 + good)) == (3, 1, 1)
    assert seebody_gp.scan_part(endless * 4 + good) is None


def test_many_nodes_that_do_not_read_do_not_refuse_the_part() -> None:
    broken = tetra().replace(struct.pack("<I", 12), struct.pack("<I", 13), 1)
    assert counts(seebody_gp.scan_part(broken * 40 + tetra())) == (1, 1, 1)
    unclosed = tetra(seebody_face(TETRA_TRIS, mark=0))
    assert counts(seebody_gp.scan_part(unclosed * 40 + tetra())) == (41, 1, 1)


def test_the_viewer_crease_fixture_decodes_two_native_colors(tmp_path) -> None:
    # The Playwright case (scripts/viewer_acceptance.py) renders this part;
    # the reference pins what the WASM must hand the viewer.
    path = tmp_path / "crease.CATPart"
    path.write_bytes(build_seebody_crease_fixture())
    summary = build_export(path, tmp_path / "crease.ply")
    assert summary["triangle_count"] == 8 and summary["mesh"]["manifold"] is True
    assert summary["seebody_gp"]["native_color_count"] == 2
    scan = seebody_gp.scan_part(path.read_bytes())
    a, c = SEEBODY_CREASE_COLORS
    assert scan.tri_colors == (a,) * 4 + (c,) * 4


# --- AUD-06: keep-run resolution is O(1) per reference -----------------------


def _naive_resolve(elems, r):
    """The pre-AUD-06 walk-back, kept as the oracle for the resolver."""
    if r >= len(elems):
        return None
    j = r
    while j >= 0 and elems[j][1] is None:
        j -= 1
    return j if j >= 0 else -1  # -1: the origin


def test_resolving_a_long_keep_run_is_linear():
    """AUD-06: 200k keep slots behind one written element resolve in O(1)
    per reference; the walk-back visits the whole run per reference."""
    elems = [(1, None)] * 200_000
    elems[0] = (0, (1.0, 2.0, 3.0))
    points = []
    resolver = seebody_gp._KeepResolver(elems, points)
    def resolve_all():
        for _ in range(100_000):
            assert resolver.resolve(199_999) == 0

    (elapsed,), _ = best_seconds(resolve_all, repeats=3)
    assert elapsed < 10.0, f"200k-slot keep run took {elapsed:.1f}s"


def test_the_keep_resolver_matches_the_naive_walk():
    state = 20261207
    for _ in range(60):
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        length = state % 40
        pattern = []
        written = []
        for _i in range(length):
            state = (state * 1103515245 + 12345) & 0x7FFFFFFF
            is_written = state % 3 == 0
            pattern.append(is_written)
            if is_written:
                written.append(len(pattern) - 1)
        elems = [
            (0, (float(i), 0.0, 0.0)) if is_written else (1, None)
            for i, is_written in enumerate(pattern)
        ]
        rank_of = {index: rank for rank, index in enumerate(written)}
        points = []
        resolver = seebody_gp._KeepResolver(elems, points)
        origin_used = False
        for r in range(length + 2):
            naive = _naive_resolve(elems, r)
            if naive is None:
                expected = None
            elif naive == -1:
                expected = len(written)
                origin_used = True
            else:
                expected = rank_of[naive]
            assert resolver.resolve(r) == expected, (pattern, r)
        expected_points = [(float(i), 0.0, 0.0) for i in written]
        if origin_used:
            expected_points.append((0.0, 0.0, 0.0))
        assert points == expected_points
