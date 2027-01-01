"""The STEP file of a solid that the E5 store describes (dyn-933, #1281).

The store is made byte by byte: half a round bar, standing on z = 0.  It has
two flat ends, one flat side and one round side, so its edges are lines on two
kinds of surface and arcs.
"""

from __future__ import annotations

import dataclasses
import json
import math
import re
import struct

import pytest

from catpart.brep import stored_solid as ss
from catpart.brep import stored_topology as st
from catpart.brep.exact_types import FaceGroup
from tests.test_e5_surface import e5_part, e5_record
from tests.test_step_entities import esv, requires_occt
from tests.test_stored_topology import number, refs, shorts

RADIUS, HEIGHT = 5.0, 12.0


def doubles(*values: float) -> bytes:
    return struct.pack(f"<{len(values)}d", *values)


def plane(origin, u_axis, v_axis) -> bytes:
    """A plane leaves out the components that are zero, and says which."""
    axes = (*u_axis, *v_axis)
    zeros = sum(1 << i for i, value in enumerate(axes) if value == 0.0)
    stored = [value for value in axes if value != 0.0]
    return b"\x80" + doubles(*origin) + bytes((zeros,)) + doubles(*stored, 1.0, 1.0, -9, 9, -9, 9)


def line(surface: int, u, v, du, dv, low, high) -> bytes:
    return refs(surface) + doubles(u, v, du, dv, low, high)


def arc(surface: int, u, v, radius, low, high) -> bytes:
    return refs(surface) + doubles(u, v) + struct.pack("<2I", 1, 1) + doubles(radius, low, high, 1.0)


class HalfBar:
    """The records of the bar.  ``change`` can break one of them."""

    def __init__(self, first_id: int = 0x1F0, shift: float = 0.0) -> None:
        self.records: dict[int, tuple[int, bytes]] = {}
        self.next_id = first_id
        r, h, x = RADIUS, HEIGHT, shift
        turn = math.pi * r
        add = self.add
        bottom = add(0xC8, plane((x, 0, 0), (1, 0, 0), (0, 1, 0)))
        top = add(0xC8, plane((x, 0, h), (1, 0, 0), (0, 1, 0)))
        side = add(0xC8, plane((x, 0, 0), (1, 0, 0), (0, 0, 1)))
        self.round = add(
            0xC9,
            b"\x80" + doubles(x, 0, 0, 1, 0, 0, 0, 1, 0, r, 0, 2 * turn, -9, 99, 1.0, 1.0),
        )
        vertex = {name: add(0xFE, refs()) for name in ("b+", "b-", "t+", "t-")}
        # Name: start, end, then a form on each face with the same parameter.
        self.edges = {
            "arc b": self.edge(
                vertex["b+"], vertex["b-"], 0.0, turn,
                (0x97, arc(bottom, 0, 0, r, 0, turn)),
                (0x96, line(self.round, 0, 0, 1, 0, 0, turn)),
            ),
            "arc t": self.edge(
                vertex["t+"], vertex["t-"], 0.0, turn,
                (0x97, arc(top, 0, 0, r, 0, turn)),
                (0x96, line(self.round, 0, h, 1, 0, 0, turn)),
            ),
            "line b": self.edge(
                vertex["b-"], vertex["b+"], -r, r,
                (0x96, line(bottom, 0, 0, 1, 0, -r, r)),
                (0x96, line(side, 0, 0, 1, 0, -r, r)),
            ),
            "line t": self.edge(
                vertex["t-"], vertex["t+"], -r, r,
                (0x96, line(top, 0, 0, 1, 0, -r, r)),
                (0x96, line(side, 0, h, 1, 0, -r, r)),
            ),
            "up +": self.edge(
                vertex["b+"], vertex["t+"], 0.0, h,
                (0x96, line(self.round, 0, 0, 0, 1, 0, h)),
                (0x96, line(side, r, 0, 0, 1, 0, h)),
            ),
            "up -": self.edge(
                vertex["b-"], vertex["t-"], 0.0, h,
                (0x96, line(self.round, turn, 0, 0, 1, 0, h)),
                (0x96, line(side, -r, 0, 0, 1, 0, h)),
            ),
        }
        # Each loop turns to the left about U x V, and the last number says
        # whether that is the way out.
        self.faces = [
            self.face(bottom, [("arc b", 1), ("line b", 1)], -1),
            self.face(top, [("arc t", 1), ("line t", 1)], 1),
            self.face(side, [("line b", 1), ("up +", 1), ("line t", -1), ("up -", -1)], 1),
            self.face(
                self.round, [("arc b", 1), ("up -", 1), ("arc t", -1), ("up +", -1)], 1
            ),
        ]
        self.close()

    def close(self) -> None:
        self.shell = self.shell_of(self.faces)
        cell = self.add(st.CELL, refs(self.shell))
        self.lump = self.add(st.LUMP, refs(cell) + struct.pack("<Ih", 1, 3))
        self.body = self.add(st.BODY, refs(self.lump))

    def add(self, record_class: int, payload: bytes) -> int:
        self.next_id += 1
        self.records[self.next_id] = (record_class, payload)
        return self.next_id

    def edge(self, start: int, end: int, low: float, high: float, *forms) -> int:
        curve = self.add(0xC0, refs(*(self.add(kind, payload) for kind, payload in forms)))
        ends = [
            self.add(0x0E, refs(curve) + number(1) + struct.pack("<dI", value, 1))
            for value in (low, high)
        ]
        return self.add(st.EDGE, refs(curve, start, end, *ends) + b"\x21")

    def face(self, surface: int, steps, outward: int) -> tuple[int, int]:
        """A face whose own sense is the opposite of the first one each time."""
        own = -1 if len(self.records) % 2 else 1
        ids, senses = [], []
        # A loop of a face with sense -1 is stored from its end to its start.
        for name, sense in steps if own == 1 else reversed(steps):
            ids += [1, self.edges[name]]
            senses += [1, -1, sense]
        loop = self.add(st.LOOP, refs(*ids, surface) + number(len(steps)) + shorts(1, *senses))
        return self.add(st.FACE, refs(surface, loop) + shorts(own)), outward * own

    def shell_of(self, faces, side: int = 1) -> int:
        tail = number(len(faces)) + shorts(side, *(sense for _face, sense in faces), -1)
        return self.add(st.SHELL, refs(*(face for face, _sense in faces)) + tail)

    def data(self) -> bytes:
        return e5_part(
            b"".join(e5_record(p, c, i) for i, (c, p) in self.records.items())
        )


class ThinPlate(HalfBar):
    """A plate one micrometre high.  Its two outlines have the same vertices.

    A side has two edges, and nothing between them.  The store has no face at
    all for the sides in ``left_out``, and there both outlines have one edge.
    """

    CORNERS = ((0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0))
    HIGH = 0.001

    def __init__(self, left_out: tuple[int, ...] = ()) -> None:
        self.records = {}
        self.next_id = 0x1F0
        low, high = (
            self.add(0xC8, plane((0, 0, z), (1, 0, 0), (0, 1, 0))) for z in (0, self.HIGH)
        )
        vertex = [self.add(0xFE, refs()) for _corner in self.CORNERS]
        self.edges = {}
        self.faces = []
        for i, (x, y) in enumerate(self.CORNERS):
            a, b = self.CORNERS[(i + 1) % 4]
            length = math.dist((x, y), (a, b))
            u, v = (a - x) / length, (b - y) / length
            side = self.add(0xC8, plane((x, y, 0), (u, v, 0), (0, 0, 1)))
            ends = vertex[i], vertex[(i + 1) % 4], 0.0, length
            for name, flat, z in (("low", low, 0), ("high", high, self.HIGH)):
                self.edges[name, i] = self.edge(
                    *ends,
                    (0x96, line(flat, x, y, u, v, 0, length)),
                    (0x96, line(side, 0, z, 1, 0, 0, length)),
                )
            if i in left_out:
                self.edges["high", i] = self.edges["low", i]
            else:
                self.faces.append(self.face(side, [(("low", i), 1), (("high", i), -1)], 1))
        self.faces.append(self.face(low, [(("low", i), 1) for i in range(4)], -1))
        self.faces.append(self.face(high, [(("high", i), 1) for i in range(4)], 1))
        self.close()

    def mesh(self):
        vertices = [(x, y, z) for z in (0.0, self.HIGH) for x, y in self.CORNERS]
        flat = [[(0, 2, 1), (0, 3, 2)], [(4, 5, 6), (4, 6, 7)]]
        sides = [[(i, j, j + 4), (i, j + 4, i + 4)] for i in range(4) for j in [(i + 1) % 4]]
        return vertices, tuple(
            FaceGroup(face_id=i, component_id=0, triangles=tuple(fan), provenance="record")
            for i, fan in enumerate(flat + sides)
        )


def mesh(shift: float = 0.0, steps: int = 48):
    """The same bar as triangles, one group for each face."""
    angles = [math.pi * i / steps for i in range(steps + 1)]
    ring = [(shift + RADIUS * math.cos(a), RADIUS * math.sin(a)) for a in angles]
    vertices = [(x, y, z) for z in (0.0, HEIGHT) for x, y in ring]
    n = steps + 1
    fans = [
        [(0, i + 1, i) for i in range(1, steps)],
        [(n, n + i, n + i + 1) for i in range(1, steps)],
        [(0, n, 2 * n - 1), (0, 2 * n - 1, n - 1)],
        [t for i in range(steps) for t in ((i, i + 1, n + i), (i + 1, n + i + 1, n + i))],
    ]
    groups = tuple(
        FaceGroup(face_id=i, component_id=0, triangles=tuple(fan), provenance="record")
        for i, fan in enumerate(fans)
    )
    return vertices, groups


def write(bar: HalfBar, shape=None):
    vertices, groups = shape or mesh()
    return ss.stored_solid_step(bar.data(), vertices, groups, "bar")


def entities(text: str) -> dict[int, tuple[str, str]]:
    found = {}
    for number_, name, rest in re.findall(r"^#(\d+) = ([A-Z0-9_]+)\((.*)\);$", text, re.M):
        found[int(number_)] = (name, rest)
    return found


def faces_of(text: str):
    """For each face: its surface, its sense, and its corners in order."""
    table = entities(text)

    def ids(rest: str) -> list[int]:
        return [int(i) for i in re.findall(r"#(\d+)", rest)]

    def corner(vertex: int) -> tuple[float, ...]:
        (point,) = ids(table[vertex][1])
        return tuple(map(float, re.findall(r"[-+]?\d+\.\d*(?:E[-+]?\d+)?", table[point][1])))

    for name, rest in table.values():
        if name != "ADVANCED_FACE":
            continue
        *bounds, surface = ids(rest)
        loops = []
        for bound in bounds:
            corners = []
            for oriented in ids(table[ids(table[bound][1])[0]][1]):
                (edge,) = ids(table[oriented][1])
                ends = ids(table[edge][1])[:2]
                corners.append(corner(ends[0] if table[oriented][1].endswith(".T.") else ends[1]))
            loops.append(corners)
        yield table[surface][0], rest.endswith(".T."), loops


def test_the_bar_is_written_with_its_own_surfaces_and_curves() -> None:
    export = write(HalfBar())

    assert export.refusal is None
    names = [name for name, _rest in entities(export.step_text).values()]
    count = {name: names.count(name) for name in set(names)}
    assert (count["PLANE"], count["CYLINDRICAL_SURFACE"]) == (3, 1)
    assert (count["LINE"], count["CIRCLE"], count["EDGE_CURVE"]) == (5, 3, 6)
    assert (count["SURFACE_CURVE"], count["PCURVE"]) == (4, 4)
    assert count["DEFINITIONAL_REPRESENTATION"] >= 1
    assert (count["VERTEX_POINT"], count["MANIFOLD_SOLID_BREP"]) == (4, 1)
    assert not any(name.startswith("B_SPLINE") for name in names)
    assert (len(export.faces), export.shell_count) == (4, 1)
    assert esv.analyze_rule1(export.step_text).ok


def test_every_loop_is_a_chain_and_the_flat_side_looks_out() -> None:
    export = write(HalfBar())

    found = list(faces_of(export.step_text))
    corners = {
        (x, 0.0, z) for x in (-RADIUS, RADIUS) for z in (0.0, HEIGHT)
    }
    for _surface, _sense, loops in found:
        for loop in loops:
            near = {min(corners, key=lambda c: math.dist(c, p)) for p in loop}
            assert len(near) == len(loop)
    (side,) = [f for f in found if f[0] == "PLANE" and len(f[2][0]) == 4]
    a, b, c, _d = side[2][0]
    turn = ss._cross(ss._along(b, (-1.0, a)), ss._along(c, (-1.0, b)))
    assert turn[1] < 0.0 and abs(turn[0]) + abs(turn[2]) < 1e-9


def test_a_loop_turns_to_the_left_about_the_way_out() -> None:
    """The own sense of a face counts for its edges, and here every other one is -1."""
    middle = (0.0, 1.0, HEIGHT / 2)
    seen = 0
    for name, _sense, loops in faces_of(write(HalfBar()).step_text):
        if name != "PLANE" or len(loops[0]) != 4:
            continue
        seen += 1
        a, b, c, _d = loops[0]
        turn = ss._cross(ss._along(b, (-1.0, a)), ss._along(c, (-1.0, b)))
        assert ss._dot(turn, ss._along(a, (-1.0, middle))) > 0.0
    assert seen == 1
    for record_id, (kind, _payload) in HalfBar().records.items():
        if kind == st.SHELL:
            shell = st.Topology(HalfBar().records).shell(record_id)
            assert all(sorted(uses) == [-1, 1] for uses in shell.edges.values())


def uses_of_edges(text: str) -> dict[str, list[str]]:
    table = entities(text)
    uses: dict[str, list[str]] = {}
    for name, rest in table.values():
        if name == "EDGE_LOOP":
            for oriented in re.findall(r"#(\d+)", rest):
                edge = table[int(oriented)][1]
                uses.setdefault(re.findall(r"#(\d+)", edge)[0], []).append(edge[-3:])
    return uses


@pytest.mark.parametrize("left_out", [(), (1,), (1, 2)])
def test_the_corners_of_a_plate_one_micrometre_high_go_apart(left_out) -> None:
    plate = ThinPlate(left_out)
    export = write(plate, plate.mesh())

    assert export.refusal is None
    names = [name for name, _rest in entities(export.step_text).values()]
    # A vertex that a side names has two corners and an edge between them.
    named = len({corner for i in range(4) if i not in left_out for corner in (i, (i + 1) % 4)})
    assert names.count("VERTEX_POINT") == 4 + named
    assert names.count("EDGE_CURVE") == 8 - len(left_out) + named
    uses = uses_of_edges(export.step_text)
    assert all(sorted(found) == [".F.", ".T."] for found in uses.values())
    for _surface, _sense, loops in faces_of(export.step_text):
        for loop in loops:
            assert all(math.dist(a, b) > 5e-4 for a, b in zip(loop, loop[1:] + loop[:1]))


@requires_occt
def test_occt_reads_one_valid_solid_with_the_right_volume(tmp_path) -> None:
    vertices, groups = mesh()
    export = write(HalfBar())
    path = tmp_path / "bar.stp"
    path.write_text(export.step_text, encoding="utf-8")
    with esv.PersistentOCCTValidator() as validator:
        result = esv.validate_exact_step(
            validator,
            path,
            vertices=vertices,
            triangles=[t for g in groups for t in g.triangles],
            chord_tol=export.chord_vol_tol_rel,
        )
    assert result.ok, result.refusal
    assert result.volume_mm3 == pytest.approx(math.pi * RADIUS**2 / 2 * HEIGHT, rel=1e-9)


def test_the_volume_tolerance_covers_the_arcs_and_is_not_much_more() -> None:
    export = write(HalfBar())
    exact = math.pi * RADIUS**2 / 2 * HEIGHT
    flat = 48 * RADIUS**2 * math.sin(math.pi / 48) / 2 * HEIGHT
    missing = (exact - flat) / flat
    assert missing < export.chord_vol_tol_rel < 5 * missing


def broken(bar: HalfBar, record_id: int, payload: bytes) -> HalfBar:
    bar.records[record_id] = (bar.records[record_id][0], payload)
    return bar


def test_one_record_that_does_not_read_gives_no_text() -> None:
    bar = HalfBar()
    export = write(broken(bar, bar.round, b"\x80" + bytes(128)))
    assert (export.step_text, export.refusal) == ("", "stored-solid: surface-0xc9")
    assert write(HalfBar(), ([], ())).refusal == "stored-solid: mesh-with-no-body"
    assert ss.stored_solid_step(b"", *mesh()).refusal == "stored-solid: no-store"


def test_two_forms_of_an_edge_in_two_places_are_refused() -> None:
    bar = HalfBar()
    curve = st.references(bar.records[bar.edges["up +"]][1])[0][0]
    first, second = st.references(bar.records[curve][1])[0]
    side = st.references(bar.records[second][1])[0][0]
    # The curve gives the parameter of the first form only, so key the second too.
    for end, value in zip(st.references(bar.records[bar.edges["up +"]][1])[0][3:], (0.0, HEIGHT)):
        keyed = refs(curve, second) + number(2) + struct.pack("<dIdI", value, 1, value, 1)
        broken(bar, end, keyed)
    assert write(bar).refusal is None
    broken(bar, second, line(side, RADIUS + 0.1, 0, 0, 1, 0, HEIGHT))
    assert write(bar).refusal == "stored-solid: edge-forms-apart"


def test_a_mesh_with_something_more_than_the_bodies_is_refused() -> None:
    vertices, groups = mesh()
    more, _groups = mesh(shift=40.0)
    export = write(HalfBar(), (vertices + more, groups))
    assert export.refusal == "stored-solid: mesh-with-no-body"


def test_two_bodies_are_two_solids_and_an_old_version_is_left_out() -> None:
    first, second = HalfBar(), HalfBar(first_id=0x900, shift=40.0)
    # The same bar once more, with other records: a version of the model.
    again = HalfBar(first_id=0x1200)
    first.records |= second.records | again.records
    vertices, groups = mesh()
    more, more_groups = mesh(shift=40.0)
    moved = [
        dataclasses.replace(
            group,
            face_id=group.face_id + 4,
            component_id=1,
            triangles=tuple(tuple(i + len(vertices) for i in t) for t in group.triangles),
        )
        for group in more_groups
    ]
    export = write(first, (vertices + more, (*groups, *moved)))
    assert export.refusal is None
    assert export.step_text.count("MANIFOLD_SOLID_BREP") == 2
    assert export.metadata == {"stored_solids": 2}


def test_records_can_come_from_another_reader() -> None:
    vertices, groups = mesh()
    export = ss.stored_solid_step(None, vertices, groups, "bar", HalfBar().records)
    assert export.step_text == write(HalfBar()).step_text


# -- the laws of the single records --------------------------------------------


@pytest.mark.parametrize(
    "axes",
    [
        ((1, 0, 0), (0, 1, 0)),
        ((0, 0.6, 0.8), (-1, 0, 0)),
        ((0.6, 0.8, 0), (-0.8, 0.6, 0)),
        ((0.36, 0.48, 0.8), (0.8, -0.6, 0)),
    ],
)
def test_a_plane_with_any_of_its_components_left_out(axes) -> None:
    surface = ss._plane(plane((1, 2, 3), *axes))
    u_axis, v_axis = axes
    expected = [o + 2 * u - 3 * v for o, u, v in zip((1, 2, 3), u_axis, v_axis)]
    assert surface.point(2.0, -3.0) == pytest.approx(expected)
    assert ss._plane(plane((1, 2, 3), u_axis, u_axis)) is None


def test_a_cone_with_its_origin_at_the_tip_is_written_away_from_it() -> None:
    wall = 1.0
    payload = b"\x80" + doubles(
        0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, wall, 0.0, 0, 6, 2, 9, 100.0, 1.0, 0.0, -1, 5
    )
    cone = ss._cone(payload)
    assert cone.point(0.0, 5.0) == pytest.approx((5 * math.cos(wall), 0, 5 * math.sin(wall)))
    assert cone.frame[0][2] == pytest.approx(9 * math.sin(wall)) and cone.frame[5] > 0.0
    for v in (2.0, 5.0, 9.0):
        assert ss._distance(cone, cone.point(130.0, v)) < 1e-9
    left = bytearray(payload)
    struct.pack_into("<3d", left, 1 + 72, 0, 0, -1)
    assert ss._cone(bytes(left)).flipped and not cone.flipped


def test_the_segments_of_a_spline_can_start_before_the_edge() -> None:
    """The number after the count of knots is where segment 1 starts."""

    def spline(base: int) -> bytes:
        knots = (-1.0, 0.0, 2.0, 5.0)
        n = len(knots)
        # u = t and v = t * t, with two derivatives.
        lanes = (*knots, *(t * t for t in knots), *[1.0] * n, *(2 * t for t in knots))
        return (
            struct.pack("<4Ii", 5, 0, 0, n, base)
            + doubles(*knots)
            + struct.pack(f"<{n}IHh", 6, 3, 3, 6, n, base)
            + doubles(*lanes)
            + b"\x01\x00"
            + doubles(*[0.0] * n, *[2.0] * n, 0.0, 5.0)
        )

    form = ss._spline_form(spline(1), 7)
    assert form.parameter(0.5, 1) == 0.5 and form.parameter(0.5, 2) == 2.5
    assert form.uv(3.0) == pytest.approx((3.0, 9.0))
    assert ss._spline_form(spline(0), 7).parameter(0.5, 1) == -0.5
    with pytest.raises(ss.Unread, match="parameter-segment"):
        form.parameter(0.0, 9)
    assert ss._spline_form(spline(1)[:-8], 7) is None


def patch(rational: bool) -> bytes:
    """A quarter of a tube of radius 2 along z, or a flat strip."""
    weight = math.sqrt(0.5) if rational else 1.0
    lane = struct.pack("<5I", 2, 0, 0, 2, 0) + doubles(0, 1) + struct.pack("<2I", 3, 3)
    along = struct.pack("<5I", 1, 0, 0, 2, 0) + doubles(0, 6) + struct.pack("<2I", 2, 2)
    poles = [(x, y, z) for x, y in ((2, 0), (2, 2), (0, 2)) for z in (0.0, 6.0)]
    body = b"\x80" + lane + along + (b"\x01\x00" if rational else b"\x00\x00")
    body += doubles(*(c for pole in poles for c in pole))
    if rational:
        body += doubles(1, 1, weight, weight, 1, 1)
    return body + bytes(148)


@pytest.mark.parametrize("rational", [False, True])
def test_the_border_of_a_patch_is_written_as_the_exact_curve(rational) -> None:
    surface = ss._nurbs(patch(rational))
    if rational:
        assert math.hypot(*surface.point(0.3, 1.0)[:2]) == pytest.approx(2.0)
    form = ss._line_form(doubles(0.9, 6.0, -1.0, 0.0, 0.0, 0.7), 7)
    edge = ss.Edge(1, 2, 3, form, surface, 0.0, 0.7)

    curve, forward = ss._patch_line(edge)

    assert not forward and ("weights" in curve) == rational
    assert (curve["knots"][0], curve["knots"][-1]) == pytest.approx((0.2, 0.9))
    ends = curve["control_points"][0], curve["control_points"][-1]
    assert ends[0] == pytest.approx(edge.ends[1]) and ends[1] == pytest.approx(edge.ends[0])
    if rational:
        assert surface.frame["weights"][1][0] < 1.0
    # A line that crosses the patch has no such curve.
    across = dataclasses.replace(edge, form=ss._line_form(doubles(0, 0, 1, 6, 0, 1), 7))
    assert ss._patch_line(across) is None


def test_a_helix_is_followed_as_close_as_the_limit() -> None:
    cylinder = ss._cylinder(
        b"\x80" + doubles(0, 0, 0, 1, 0, 0, 0, 1, 0, 3, 0, 99, -9, 9, 1.0, 1.0)
    )
    form = ss._line_form(doubles(0, 0, 1.0, 0.1, 0, 40), 7)
    edge = ss.Edge(1, 2, 3, form, cylinder, 0.0, 40.0)
    curve = ss._fitted_curve(edge, *edge.ends)
    knots = curve["knots"]
    for step in range(200):
        t = knots[-1] * step / 199
        point = ss.spline_geometry.curve_evaluate(curve, t)
        nearest = min(math.dist(point, edge.point(40.0 * (step + d / 50) / 199)) for d in range(-50, 51))
        assert abs(math.hypot(*point[:2]) - 3.0) < 2 * ss.CURVE_TOL_MM and nearest < 1e-2


def test_a_tube_that_crosses_its_axis_is_written_as_one_side_of_it() -> None:
    limits = (0.0, 2.0, 0.0, 6.28, -0.5, 1.2, -3.0, 3.0)
    payload = b"\x80" + doubles(
        0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1.0, 3.0, *limits, 1.0, 3.0, 0.0
    )
    torus = ss._torus(payload)
    assert torus.patch is not None and torus.patch["weights"][0][0] == pytest.approx(1.0)
    for angle, tube in ((0.0, -0.5), (1.1, 0.4), (2.0, 1.2)):
        point = torus.point(angle * 1.0, tube * 3.0)
        found = ss.spline_geometry.surface_nearest(torus.patch, point, span_seeds=True)
        assert found[3] < 1e-7
    assert ss._face_surface(torus, True).entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    ring = bytearray(payload)
    struct.pack_into("<2d", ring, 1 + 96, 5.0, 3.0)
    assert ss._torus(bytes(ring)).patch is None


def test_the_emitter_only_asks_the_store_after_a_refusal(tmp_path, monkeypatch) -> None:
    from tests.test_exact_step_emitter import ese as emitter

    vertices, groups = mesh()
    triangles = [t for g in groups for t in g.triangles]
    monkeypatch.setattr(
        emitter, "export_mesh_with_faces", lambda data: (None, vertices, triangles, groups)
    )
    part = tmp_path / "bar.CATPart"
    part.write_bytes(HalfBar().data())

    normal, _vertices, _triangles = emitter.emit_exact_step(part)
    assert normal.refusal is None and "first_refusal" not in normal.metadata

    refused = emitter._refusal("unfitted-faces")
    monkeypatch.setattr(emitter, "_emit_from_groups", lambda *a, **k: (refused, []))
    export, _vertices, found = emitter.emit_exact_step(part)
    assert export.refusal is None and export.metadata["first_refusal"] == "unfitted-faces"
    assert found == triangles
    assert json.dumps(export.metadata)
    before, *_rest = emitter.emit_exact_step_no_stored_solids(part)
    assert before.refusal == "unfitted-faces"

    def broken_reader(_data):
        raise struct.error("a record that ends too soon")

    # A bad store takes nothing away from a part that the mesh writes.
    monkeypatch.setattr(emitter, "read_records", broken_reader)
    export, *_rest = emitter.emit_exact_step(part)
    assert export.refusal == "unfitted-faces"


def test_any_error_in_the_store_is_a_refusal_but_not_the_time_limit(monkeypatch) -> None:
    def fails(error):
        def reader(*_args):
            raise error

        return reader

    monkeypatch.setattr(ss, "_shown_bodies", fails(IndexError("far")))
    assert write(HalfBar()).refusal == "stored-solid: IndexError: far"
    monkeypatch.setattr(ss, "_shown_bodies", fails(TimeoutError()))
    with pytest.raises(TimeoutError):
        write(HalfBar())


def test_dual_form_edge_emits_surface_curve_with_two_pcurves() -> None:
    """When all edges of both adjacent faces carry continuous forms, SURFACE_CURVE pairs both."""
    bar = HalfBar()
    turn = math.pi * RADIUS
    for name in ("arc b", "arc t"):
        edge_id = bar.edges[name]
        curve = st.references(bar.records[edge_id][1])[0][0]
        _first, second = st.references(bar.records[curve][1])[0]
        for end, value in zip(st.references(bar.records[edge_id][1])[0][3:], (0.0, turn)):
            keyed = refs(curve, second) + number(2) + struct.pack("<dIdI", value, 1, value, 1)
            broken(bar, end, keyed)

    store = ss.Store(bar.records)
    decoded = store.edge(bar.edges["arc b"])
    assert len(decoded.forms) == 2

    export = write(bar)
    assert export.refusal is None
    table = entities(export.step_text)
    surface_curves = [rest for name, rest in table.values() if name == "SURFACE_CURVE"]
    assert len(surface_curves) == 6
    dual = [
        rest
        for rest in surface_curves
        if len(re.findall(r"#(\d+)", rest.split("(", 1)[1].split(")", 1)[0])) == 2
    ]
    assert len(dual) == 2
    for item in dual:
        pcurve_ids = [
            int(i) for i in re.findall(r"#(\d+)", item.split("(", 1)[1].split(")", 1)[0])
        ]
        pcurve_surfaces = {
            table[int(re.findall(r"#(\d+)", table[pc][1])[0])][0] for pc in pcurve_ids
        }
        assert pcurve_surfaces == {"PLANE", "CYLINDRICAL_SURFACE"}
    assert esv.analyze_rule1(export.step_text).ok


def test_periodic_cylinder_and_shifted_cone_uv_mapping() -> None:
    """Periodic analytic UV scales by 1/scale continuously and honors Surface.written."""
    cyl = ss._cylinder(
        b"\x80" + doubles(0, 0, 0, 1, 0, 0, 0, 1, 0, RADIUS, 0, 100, -9, 9, 1.0, 1.0)
    )
    assert cyl is not None
    # u runs from 2*pi*R to 3*pi*R: stays continuous at [2*pi, 3*pi] (no per-edge
    # shift that would split adjacent edges across a periodic seam).
    turn = math.pi * RADIUS
    form = ss._line_form(doubles(2.0 * turn, 1.0, 1.0, 0.0, 0.0, turn), 7)
    assert form is not None
    arena = ss.StepEntityArena("uv")
    c2d = ss._pcurve_2d(arena, ss.EdgeForm(form, cyl, 0.0, turn))
    assert c2d is not None
    pt_id = int(re.findall(r"#(\d+)", arena.body(c2d))[0])
    u0, v0 = map(float, re.findall(r"[-+]?\d+\.\d*(?:E[-+]?\d+)?", arena.body(pt_id)))
    assert u0 == pytest.approx(2.0 * math.pi, abs=1e-9)
    assert v0 == pytest.approx(1.0, abs=1e-9)

    # Cone with origin at tip (away != 0) shifts v by -away via Surface.written.
    wall = 1.0
    cone = ss._cone(
        b"\x80"
        + doubles(0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, wall, 0.0, 0, 6, 2, 9, 100.0, 1.0, 0.0, -1, 5)
    )
    assert cone is not None and cone.written is not None
    assert ss._surface_uv(cone, 100.0, 9.0) == pytest.approx((1.0, 0.0))


def test_pcurve_2d_rejects_same_parameter_mismatch_without_polluting_arena() -> None:
    """A pcurve whose 2D parameterization disagrees with the 3D curve is skipped cleanly."""
    cyl = ss._cylinder(
        b"\x80" + doubles(0, 0, 0, 1, 0, 0, 0, 1, 0, RADIUS, 0, 100, -9, 9, 1.0, 1.0)
    )
    assert cyl is not None
    turn = math.pi * RADIUS
    form = ss._line_form(doubles(0.0, 0.0, 1.0, 0.0, 0.0, turn), 7)
    assert form is not None
    arena = ss.StepEntityArena("mismatch")
    before_count = len(arena._bodies)
    # Wrong 3D evaluator (shifted by 1.0 mm in Z) must fail the 5-point gate.
    c2d = ss._pcurve_2d(
        arena,
        ss.EdgeForm(form, cyl, 0.0, turn),
        curve_domain=(0.0, math.pi),
        curve_eval=lambda s: (RADIUS * math.cos(s), RADIUS * math.sin(s), 1.0),
        curve_kind="CIRCLE",
    )
    assert c2d is None
    assert len(arena._bodies) == before_count


def test_unpaired_three_edge_vertex_jitter_does_not_refuse_step_of_one_face() -> None:
    """A small unpaired endpoint jitter on a 3+-edge loop stays merged instead of refusing."""
    bar = HalfBar()
    # Jitter one end of a single edge by 5e-4 mm (within VERTEX_TOL_MM, > SAME_POINT_MM).
    edge_id = bar.edges["up +"]
    curve_id = st.references(bar.records[edge_id][1])[0][0]
    p0_id = st.references(bar.records[edge_id][1])[0][3]
    broken(bar, p0_id, refs(curve_id) + number(1) + struct.pack("<dI", 5e-4, 1))
    export = write(bar)
    assert export.refusal is None
    assert esv.analyze_rule1(export.step_text).ok


class ThreeEdgeSidePlate(ThinPlate):
    """A 0.001 mm plate where every side face has a 3-edge loop (no 2-edge loops)."""

    def __init__(self) -> None:
        self.records = {}
        self.next_id = 0x1F0
        low, high = (
            self.add(0xC8, plane((0, 0, z), (1, 0, 0), (0, 1, 0))) for z in (0, self.HIGH)
        )
        vertex = [self.add(0xFE, refs()) for _corner in self.CORNERS]
        mids = [self.add(0xFE, refs()) for _corner in self.CORNERS]
        self.edges = {}
        self.faces = []
        low_loop: list[tuple[tuple, int]] = []
        for i, (x, y) in enumerate(self.CORNERS):
            a, b = self.CORNERS[(i + 1) % 4]
            length = math.dist((x, y), (a, b))
            half = length / 2.0
            u, v = (a - x) / length, (b - y) / length
            mx, my = x + half * u, y + half * v
            side = self.add(0xC8, plane((x, y, 0), (u, v, 0), (0, 0, 1)))
            self.edges["low", i, 0] = self.edge(
                vertex[i], mids[i], 0.0, half,
                (0x96, line(low, x, y, u, v, 0, half)),
                (0x96, line(side, 0, 0, 1, 0, 0, half)),
            )
            self.edges["low", i, 1] = self.edge(
                mids[i], vertex[(i + 1) % 4], 0.0, half,
                (0x96, line(low, mx, my, u, v, 0, half)),
                (0x96, line(side, half, 0, 1, 0, 0, half)),
            )
            self.edges["high", i] = self.edge(
                vertex[i], vertex[(i + 1) % 4], 0.0, length,
                (0x96, line(high, x, y, u, v, 0, length)),
                (0x96, line(side, 0, self.HIGH, 1, 0, 0, length)),
            )
            self.faces.append(
                self.face(side, [(("low", i, 0), 1), (("low", i, 1), 1), (("high", i), -1)], 1)
            )
            low_loop.extend([( ("low", i, 0), 1 ), ( ("low", i, 1), 1 )])
        self.faces.append(self.face(low, low_loop, -1))
        self.faces.append(self.face(high, [(("high", i), 1) for i in range(4)], 1))
        self.close()

    def mesh(self):
        vertices, groups = super().mesh()
        mids = [
            (
                0.5 * (self.CORNERS[i][0] + self.CORNERS[(i + 1) % 4][0]),
                0.5 * (self.CORNERS[i][1] + self.CORNERS[(i + 1) % 4][1]),
                0.0,
            )
            for i in range(4)
        ]
        return vertices + mids, groups


def test_three_edge_micro_loop_splits_separated_vertices() -> None:
    plate = ThreeEdgeSidePlate()
    export = write(plate, plate.mesh())

    assert export.refusal is None
    names = [name for name, _rest in entities(export.step_text).values()]
    # 4 corner vertices split into 8 + 4 unsplit midpoint vertices = 12 VERTEX_POINTs.
    assert names.count("VERTEX_POINT") == 12
    # 12 real edges (8 low + 4 high) + 4 paired bridge edges = 16 EDGE_CURVEs.
    assert names.count("EDGE_CURVE") == 16
    uses = uses_of_edges(export.step_text)
    assert all(sorted(found) == [".F.", ".T."] for found in uses.values())
    for _surface, _sense, loops in faces_of(export.step_text):
        for loop in loops:
            assert all(math.dist(a, b) > 5e-4 for a, b in zip(loop, loop[1:] + loop[:1]))
    assert esv.analyze_rule1(export.step_text).ok


def test_non_unit_speed_line_pcurve_emits_bounded_degree1_bspline() -> None:
    """LINE_FORM with speed != 1 or s0 != 0 emits a bounded degree-1 B-spline, not LINE_2D."""
    surface = ss._nurbs(patch(False))
    assert surface is not None
    # On patch(False), u in [0, 1] maps to a curved arc of length ~2.9 mm while v = 6.0.
    form = ss._line_form(doubles(0.9, 6.0, -1.0, 0.0, 0.0, 0.7), 7)
    assert form is not None
    edge = ss.Edge(1, 2, 3, form, surface, 0.0, 0.7)
    curve_3d, forward = ss._patch_line(edge)
    assert not forward
    s0, s1 = curve_3d["knots"][0], curve_3d["knots"][-1]
    arena = ss.StepEntityArena("nurbs_line")
    c2d = ss._pcurve_2d(
        arena,
        ss.EdgeForm(form, surface, 0.0, 0.7),
        forward,
        curve_domain=(s0, s1),
        curve_eval=lambda s: ss._eval_bspline(curve_3d, s),
        curve_kind="BSPLINE",
        start_3d=edge.ends[0],
        end_3d=edge.ends[1],
    )
    assert c2d is not None
    body = arena.body(c2d)
    assert body.startswith("B_SPLINE_CURVE_WITH_KNOTS('',1,")
    assert "(2,2)" in body


def test_cone_pcurve_is_skipped() -> None:
    """CONICAL_SURFACE skips pcurve emission to avoid STEP/OCCT v-scaling mismatches."""
    wall = 1.0
    cone = ss._cone(
        b"\x80"
        + doubles(0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, wall, 0.0, 0, 6, 2, 9, 100.0, 1.0, 0.0, -1, 5)
    )
    assert cone is not None
    form = ss._line_form(doubles(0.0, 2.0, 0.0, 1.0, 0.0, 5.0), 7)
    assert form is not None
    arena = ss.StepEntityArena("cone")
    assert ss._pcurve_2d(arena, ss.EdgeForm(form, cone, 0.0, 5.0)) is None


def test_partial_or_discontinuous_uv_loop_skips_face_pcurves() -> None:
    """Incomplete or UV-discontinuous face loops do not emit partial/broken PCURVEs."""
    # Partial coverage: keying only arc b (not arc t) on round leaves round incomplete.
    bar = HalfBar()
    turn = math.pi * RADIUS
    edge_id = bar.edges["arc b"]
    curve = st.references(bar.records[edge_id][1])[0][0]
    _first, second = st.references(bar.records[curve][1])[0]
    for end, value in zip(st.references(bar.records[edge_id][1])[0][3:], (0.0, turn)):
        keyed = refs(curve, second) + number(2) + struct.pack("<dIdI", value, 1, value, 1)
        broken(bar, end, keyed)
    export = write(bar)
    assert export.refusal is None
    table = entities(export.step_text)
    pcurve_surfaces = {
        table[int(re.findall(r"#(\d+)", rest)[0])][0]
        for name, rest in table.values()
        if name == "PCURVE"
    }
    assert "CYLINDRICAL_SURFACE" not in pcurve_surfaces

    # 2*pi periodic UV discontinuity: shift up + by 2*pi on round while arc b starts at u=0.
    bar2 = HalfBar()
    for name in ("arc b", "arc t"):
        eid = bar2.edges[name]
        cid = st.references(bar2.records[eid][1])[0][0]
        _f1, f2 = st.references(bar2.records[cid][1])[0]
        for end, value in zip(st.references(bar2.records[eid][1])[0][3:], (0.0, turn)):
            keyed = refs(cid, f2) + number(2) + struct.pack("<dIdI", value, 1, value, 1)
            broken(bar2, end, keyed)
    up_plus = bar2.edges["up +"]
    up_curve = st.references(bar2.records[up_plus][1])[0][0]
    up_form = st.references(bar2.records[up_curve][1])[0][0]
    broken(bar2, up_form, line(bar2.round, 2.0 * turn, 0, 0, 1, 0, HEIGHT))
    export2 = write(bar2)
    assert export2.refusal is None
    table2 = entities(export2.step_text)
    pcurve_surfaces2 = {
        table2[int(re.findall(r"#(\d+)", rest)[0])][0]
        for name, rest in table2.values()
        if name == "PCURVE"
    }
    assert "CYLINDRICAL_SURFACE" not in pcurve_surfaces2


def test_groups_keeps_two_corners_for_two_edge_apart() -> None:
    """_groups preserves exact 2-corner splitting for 2-edge apart vertices."""
    pts = [(0.0, 0.0, 0.0), (0.01, 0.0, 0.0), (0.005, 0.005, 0.0)]
    pairs = [(pts[0], pts[1]), (pts[0], pts[2])]
    assert len(ss._groups(pts, pairs)) == 2
    assert len(ss._groups_multi(pts, pairs)) == 3


def flat_edge(record_id: int, centre, radius: float, from_angle: float, to_angle: float) -> ss.Edge:
    """An arc of the plane z=0 that starts at vertex 1 and ends at its own vertex."""
    surface = ss.Surface(
        ss.PLANE,
        lambda u, v: (u, v, 0.0),
        ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    )
    form = ss.Form(
        ss.ARC_FORM,
        0,
        lambda t: (centre[0] + radius * math.cos(t), centre[1] + radius * math.sin(t)),
        (),
        (*centre, radius),
    )
    return ss.Edge(record_id, 1, 1 + record_id, form, surface, from_angle, to_angle)


def placed(*edges: ss.Edge):
    class Store:
        def edge(self, edge_id: int) -> ss.Edge:
            return edges[edge_id - 1]

    writer = ss._Writer(Store(), "corner")
    writer.place_vertices({edge.record_id for edge in edges}, [])
    return writer.points[1, 0]


def test_the_vertex_of_two_arcs_that_cross_at_a_slant_is_on_both() -> None:
    # Both arcs start at the origin, 30 degrees apart; the stored start
    # parameters are rounded, so each start is a little along its own arc.
    slant = math.radians(30.0)
    other = (9.0 * math.cos(math.pi + slant), 9.0 * math.sin(math.pi + slant))
    first = flat_edge(1, (-40.0, 0.0), 40.0, 4e-7 / 40.0, 0.5)
    second = flat_edge(2, other, 9.0, slant + 3e-6 / 9.0, slant + 0.5)
    vertex = placed(first, second)
    assert math.dist(vertex, (0.0, 0.0, 0.0)) < 1e-9


def test_the_vertex_of_two_arcs_that_touch_stays_in_the_middle_of_their_ends() -> None:
    first = flat_edge(1, (-40.0, 0.0), 40.0, 4e-7 / 40.0, 0.5)
    second = flat_edge(2, (-9.0, 0.0), 9.0, 3e-6 / 9.0, 0.5)
    middle = tuple((a + b) / 2.0 for a, b in zip(first.ends[0], second.ends[0]))
    assert placed(first, second) == pytest.approx(middle, abs=1e-12)
