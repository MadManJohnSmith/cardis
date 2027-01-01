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
    assert (count["LINE"], count["CIRCLE"], count["EDGE_CURVE"]) == (4, 2, 6)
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


# -- corner projection, ADR-0007 acceptance, and tightened tolerances ----------


def test_place_vertices_projects_drifted_edge_endpoints_onto_exact_intersection() -> None:
    """A sub-2e-3 mm edge endpoint drift is projected back to the exact surface intersection."""
    bar = HalfBar()
    # Perturb the start parameter of "up +" by 0.0012 mm along z (within 2e-3 mm).
    # Arithmetic averaging would leave vertex b+ at z = 0.0004 mm; exact projection
    # onto {bottom (z=0), side (y=0), round (x^2+y^2=25)} restores (5, 0, 0).
    edge_id = bar.edges["up +"]
    curve, _v0, _v1, start_param, _end_param = st.references(bar.records[edge_id][1])[0]
    broken(bar, start_param, refs(curve) + number(1) + struct.pack("<dI", 0.0012, 1))

    export = write(bar)
    assert export.refusal is None
    corners = {
        point
        for _surface, _sense, loops in faces_of(export.step_text)
        for loop in loops
        for point in loop
    }
    assert any(math.dist(c, (RADIUS, 0.0, 0.0)) < 1e-12 for c in corners)


def test_project_corner_enforces_adr0007_shift_and_residual_gates() -> None:
    """_project_corner enforces the fixed 2e-3 mm shift limit and residual gate."""
    p_x = ss._face_surface(ss._plane(plane((0, 0, 0), (0, 1, 0), (0, 0, 1))), True)
    p_y = ss._face_surface(ss._plane(plane((0, 0, 0), (1, 0, 0), (0, 0, 1))), True)
    p_z = ss._face_surface(ss._plane(plane((0, 0, 0), (1, 0, 0), (0, 1, 0))), True)

    # Inside 2e-3 mm shift budget -> projected to exact origin.
    projected = ss._project_corner((p_x, p_y, p_z), (0.001, 0.001, 0.001))
    assert projected == pytest.approx((0.0, 0.0, 0.0), abs=1e-12)

    # Exceeding fixed 2e-3 mm shift budget -> refused with corner-refit-shift-exceeded.
    with pytest.raises(ss.Unread, match="corner-refit-shift-exceeded"):
        ss._project_corner((p_x, p_y, p_z), (0.003, 0.0, 0.0))

    # 1e-4 mm face mismatch 100 mm from the origin (within RULE_3_MM) -> accepted, not refused.
    p_x_100 = ss._face_surface(ss._plane(plane((100, 0, 0), (0, 1, 0), (0, 0, 1))), True)
    p_z_mismatch = ss._face_surface(ss._plane(plane((100, 0, 1e-4), (1, 0, 0), (0, 1, 0))), True)
    reconciled = ss._project_corner((p_x_100, p_y, p_z, p_z_mismatch), (100.0, 0.0, 0.0))
    assert reconciled == pytest.approx((100.0, 0.0, 0.0), abs=1e-4)

    # Inconsistent parallel planes 0.003 mm apart (min residual 1.5e-3 > RULE_3_MM) -> refused.
    p_z_hi = ss._face_surface(ss._plane(plane((0, 0, 0.003), (1, 0, 0), (0, 1, 0))), True)
    with pytest.raises(ss.Unread, match="corner-refit-residual-exceeded"):
        ss._project_corner((p_x, p_y, p_z, p_z_hi), (0.0, 0.0, 0.0015))


def test_degenerate_fillet_edge_corners_tangent_and_singular() -> None:
    """G1 tangent fillet corners stay on the tangency line; singular corners fail closed."""
    # Cylindrical fillet of radius 2 along z, centered at (0, 2, 0), tangent to y = 0 at (0, 0, z),
    # capped by z = 0 plane.
    cyl = ss._cylinder(
        b"\x80" + doubles(0, 2, 0, 1, 0, 0, 0, 1, 0, 2.0, 0, 12.6, -9, 9, 1.0, 1.0)
    )
    flat = ss._plane(plane((0, 0, 0), (1, 0, 0), (0, 0, 1)))
    cap = ss._plane(plane((0, 0, 0), (1, 0, 0), (0, 1, 0)))
    surfaces = tuple(ss._face_surface(s, True) for s in (cyl, flat, cap))

    # Seed slightly off the tangency line (within 2e-3 mm): _solve_tangent_corner snaps it
    # to the exact tangency point (0, 0, 0) without sliding.
    snapped = ss._project_corner(surfaces, (0.0005, 0.0002, 0.0003))
    assert snapped == pytest.approx((0.0, 0.0, 0.0), abs=1e-9)

    # Degenerate corner on the cylinder axis -> fails closed with a corner-refit-* refusal.
    with pytest.raises(ss.Unread, match="corner-refit-"):
        ss._project_corner((ss._face_surface(cyl, True), ss._face_surface(cap, True)), (0.0, 2.0, 0.0))

    # Zero-radius fillet tip: exact tip is accepted, while a >2e-3 mm drifted seed fails closed.
    from tests.test_framed_solid import fillet as make_fillet

    tapered = ss._swept(ss.FILLET, make_fillet((0.0, 4.0), 1.6))
    tapered_surfaces = (ss._face_surface(tapered, True), ss._face_surface(flat, True))
    assert ss._project_corner(tapered_surfaces, (0.0, 0.0, 0.0)) == pytest.approx(
        (0.0, 0.0, 0.0), abs=1e-9
    )
    with pytest.raises(ss.Unread, match="corner-refit-"):
        ss._project_corner(tapered_surfaces, (0.0, -0.005, 0.0))


def test_tightened_vertex_and_corner_tolerances_reject_drift() -> None:
    """RULE_3_MM (1e-3) refuses mesh-to-surface drift while preserving CATIA p-curve/corner matching."""
    assert ss.VERTEX_TOL_MM == 5e-2
    assert ss.CORNER_TOL_MM == 2e-2

    # 1. Two forms of an edge 0.005 mm apart (CATIA p-curve tolerance <= 5e-2) are accepted and
    # projected cleanly, while > 5e-2 mm still refuses with edge-forms-apart.
    bar = HalfBar()
    curve = st.references(bar.records[bar.edges["up +"]][1])[0][0]
    _first, second = st.references(bar.records[curve][1])[0]
    side = st.references(bar.records[second][1])[0][0]
    for end, value in zip(st.references(bar.records[bar.edges["up +"]][1])[0][3:], (0.0, HEIGHT)):
        keyed = refs(curve, second) + number(2) + struct.pack("<dIdI", value, 1, value, 1)
        broken(bar, end, keyed)
    broken(bar, second, line(side, RADIUS + 0.005, 0, 0, 1, 0, HEIGHT))
    assert write(bar).refusal is None
    broken(bar, second, line(side, RADIUS + 0.06, 0, 0, 1, 0, HEIGHT))
    assert write(bar).refusal == "stored-solid: edge-forms-apart"

    # 2. Mesh shifted 0.003 mm off stored faces (> 1e-3, previously < 2e-2) -> mesh-with-no-body.
    vertices, groups = mesh()
    shifted_vertices = [(x, y + 0.003, z + 0.003) for x, y, z in vertices]
    assert write(HalfBar(), (shifted_vertices, groups)).refusal == "stored-solid: mesh-with-no-body"

    # 3. Single mesh vertex 0.003 mm off all stored faces in _on_faces -> mesh-face-on-no-stored-face.
    store = ss.Store(HalfBar().records)
    lumps = ss._shown_bodies(store, vertices)[0]
    boxes = [ss._FaceBox(store, f) for lump in lumps for f in ss._lump_faces(lump)]
    bad_points = [(RADIUS, 0.0, 0.0), (RADIUS, 0.0, HEIGHT), (RADIUS + 0.003, -0.003, HEIGHT / 2)]
    with pytest.raises(ss.Unread, match="mesh-face-on-no-stored-face"):
        list(ss._on_faces(boxes, bad_points, [(0, 1, 2)]))


def test_stored_solid_recovers_pcurve_outlier_corner_mesh_gap_and_cone_apex() -> None:
    """Recover exact_ok cases: corner-to-mesh offset <= 2e-2, outlier edge endpoint, and cone apex."""
    # 1. Mesh vertex at a B-rep corner shifted 0.005 mm *along* the surface (still 0.0 mm from the
    # faces, <= 2e-2 mm from the B-rep corner): _shown_bodies still accepts the body.
    vertices, groups = mesh()
    slid = [
        (x, y, z + 0.005) if math.dist((x, y, z), (RADIUS, 0.0, 0.0)) < 1e-9 else (x, y, z)
        for x, y, z in vertices
    ]
    assert write(HalfBar(), (slid, groups)).refusal is None

    # 2. One outlier edge endpoint 0.006 mm off while other incident edges sit on the exact
    # intersection: place_vertices recovers the exact intersection via the on-surface endpoint seed.
    bar = HalfBar()
    edge_id = bar.edges["up +"]
    curve, _v0, _v1, start_param, _end_param = st.references(bar.records[edge_id][1])[0]
    broken(bar, start_param, refs(curve) + number(1) + struct.pack("<dI", 0.006, 1))
    export = write(bar)
    assert export.refusal is None
    corners = {
        point
        for _surface, _sense, loops in faces_of(export.step_text)
        for loop in loops
        for point in loop
    }
    assert any(math.dist(c, (RADIUS, 0.0, 0.0)) < 1e-12 for c in corners)

    # 3. Exact cone apex (singular normal in _quadric_unit_gradient, distance == 0.0 mm) is
    # accepted, while a point 0.005 mm off the cone apex still fails closed.
    cone = ss._cone(
        b"\x80"
        + doubles(
            0, 0, 0,
            1, 0, 0,
            0, 1, 0,
            0, 0, 1,
            math.pi / 4.0, 0.0, 0.0, 6.28, 0.0, 10.0, 1.0,
            1.0, 0.0, 0.0, 0.0,
        )
    )
    assert cone is not None
    cap = ss._plane(plane((0, 0, 0), (1, 0, 0), (0, 1, 0)))
    cone_surfaces = (ss._face_surface(cone, True), ss._face_surface(cap, True))
    assert ss._project_corner(cone_surfaces, (0.0, 0.0, 0.0)) == pytest.approx(
        (0.0, 0.0, 0.0), abs=1e-12
    )
    with pytest.raises(ss.Unread, match="corner-refit-"):
        ss._project_corner(cone_surfaces, (0.0, 0.0, -0.005))


def test_edge_curve_writers_match_projected_endpoints_within_curve_tol() -> None:
    """_patch_line and _fitted_curve enforce CURVE_TOL_MM endpoints and on-surface interiors."""
    surface = ss._nurbs(patch(False))
    edge_surface = ss._face_surface(surface, True)
    form = ss._line_form(doubles(0.9, 6.0, -1.0, 0.0, 0.0, 0.7), 7)
    edge = ss.Edge(1, 2, 3, form, surface, 0.0, 0.7)
    raw_start, raw_end = edge.ends

    # Within CURVE_TOL_MM (5e-6 mm): _patch_line snaps its end poles to the projected corners.
    near_start = (raw_start[0] + 5e-6, raw_start[1], raw_start[2])
    near_end = (raw_end[0], raw_end[1] - 5e-6, raw_end[2])
    snapped = ss._patch_line(edge, near_start, near_end)
    assert snapped is not None
    curve, forward = snapped
    assert not forward
    assert math.dist(curve["control_points"][0], near_end) == 0.0
    assert math.dist(curve["control_points"][-1], near_start) == 0.0

    # Beyond CURVE_TOL_MM *along* the surface: _patch_line defers to _fitted_curve,
    # whose endpoints match within CURVE_TOL_MM and interior samples stay within RULE_3_MM.
    proj_start = surface.point(0.9 - 5e-4, 6.0)
    proj_end = surface.point(0.2 + 5e-4, 6.0)
    assert math.dist(proj_start, raw_start) > ss.CURVE_TOL_MM
    assert ss._patch_line(edge, proj_start, proj_end) is None

    fitted = ss._fitted_curve(edge, proj_start, proj_end)
    knots = fitted["knots"]
    eval_start = ss.spline_geometry.curve_evaluate(fitted, knots[0])
    eval_end = ss.spline_geometry.curve_evaluate(fitted, knots[-1])
    assert math.dist(eval_start, proj_start) <= ss.CURVE_TOL_MM
    assert math.dist(eval_end, proj_end) <= ss.CURVE_TOL_MM
    for frac in (0.1, 0.25, 0.5, 0.75, 0.9):
        u_eval = knots[0] + (knots[-1] - knots[0]) * frac
        pt = ss.spline_geometry.curve_evaluate(fitted, u_eval)
        assert ss._surface_gap(edge_surface, pt) <= ss.RULE_3_MM

    # Pulling an endpoint off the surface beyond RULE_3_MM (e.g. 0.004 mm) must be refused
    # rather than silently emitting a spline off its surface.
    off_start = (raw_start[0], raw_start[1], raw_start[2] + 0.004)
    with pytest.raises(ss.Unread, match="edge-off-surface"):
        ss._fitted_curve(edge, off_start, raw_end)


def test_fallback_corner_keeps_exact_circle_and_counts_metadata() -> None:
    """Fallback corners at HalfBar b+ keep exact CIRCLE edges (0 mm off cylinder) and count metadata."""
    for shift in (0.004, 0.010, 0.019):
        bar = HalfBar()
        for name, param_idx, value in (
            ("up +", 3, shift),
            ("arc b", 3, shift),
            ("line b", 4, RADIUS - shift),
        ):
            edge_id = bar.edges[name]
            parts = st.references(bar.records[edge_id][1])[0]
            curve, param = parts[0], parts[param_idx]
            broken(bar, param, refs(curve) + number(1) + struct.pack("<dI", value, 1))
        export = write(bar)
        assert export.refusal is None
        assert export.step_text.count("CIRCLE(") == 2
        assert export.step_text.count("B_SPLINE_CURVE_WITH_KNOTS(") == 0
        assert export.metadata["stored_solids"] == 1
        assert export.metadata["corner_refit_fallbacks"] == 1
        assert export.metadata["corner_refit_fallback_max_gap_mm"] > ss.RULE_3_MM


def test_corner_farther_than_vertex_tolerance_from_a_surface_is_refused(monkeypatch) -> None:
    """The ADR-0007 fallback keeps a corner only within VERTEX_TOL_MM of every surface."""
    far = ss.FaceSurface(
        "PLANE",
        {"origin": (0.0, 0.0, -2 * ss.VERTEX_TOL_MM), "normal": (0.0, 0.0, 1.0)},
        True,
        "decoded",
        0.0,
        0.0,
    )
    collect = ss._Writer._group_surfaces
    monkeypatch.setattr(
        ss._Writer, "_group_surfaces", lambda self, *args: (*collect(self, *args), far)
    )

    export = write(HalfBar())

    assert export.refusal is not None
    assert "corner-refit-" in export.refusal


def test_near_tangent_rank_lt_3_requires_strict_residual_or_marks_unresolved() -> None:
    """Near-tangent rank < 3 corners reject 0.005..0.06 mm tangential drift instead of accepting under RULE_3_MM."""
    cyl = ss.FaceSurface(
        "CYLINDRICAL_SURFACE",
        {"origin": (0.0, 2.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": 2.0},
        True,
        "decoded",
        0.0,
        0.0,
    )
    pl_y = ss.FaceSurface(
        "PLANE",
        {"origin": (0.0, 0.0, 0.0), "normal": (0.0, 1.0, 0.0)},
        True,
        "decoded",
        0.0,
        0.0,
    )
    pl_z = ss.FaceSurface(
        "PLANE",
        {"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)},
        True,
        "decoded",
        0.0,
        0.0,
    )
    surfaces = (cyl, pl_y, pl_z)

    # Exact tangent corner and sub-2e-3 mm drift resolve cleanly to (0, 0, 0).
    assert ss._project_corner(surfaces, (0.0, 0.0, 0.0)) == pytest.approx(
        (0.0, 0.0, 0.0), abs=1e-12
    )
    assert ss._project_corner(surfaces, (0.001, 0.0, 0.0)) == pytest.approx(
        (0.0, 0.0, 0.0), abs=1e-12
    )

    # Tangential drift beyond 2e-3 mm (0.005..0.06 mm) leaves rank < 3 and must be refused
    # by _project_corner rather than accepted under the RULE_3_MM residual floor.
    for drift in (0.005, 0.010, 0.030, 0.060):
        with pytest.raises(ss.Unread, match="corner-refit-"):
            ss._project_corner(surfaces, (drift, 0.0, 0.0))


def test_stored_solid_recovers_spindle_torus_catia_vertex_tol_and_nurbs_search_slack() -> None:
    """Recover horn/spindle tori, 1e-3..5e-2 mm CATIA vertex gaps, and NURBS search slack."""
    # 1. Horn/spindle torus (major <= minor) does not crash _project_corner; remaining surfaces
    # still project cleanly when the projected corner lies on the torus, and refuse when off it.
    spindle_torus = ss.FaceSurface(
        "TOROIDAL_SURFACE",
        {
            "origin": (0.0, 0.0, 0.0),
            "axis": (0.0, 0.0, 1.0),
            "major_radius": 2.0,
            "minor_radius": 2.5,
        },
        True,
        "decoded",
        0.0,
        0.0,
    )
    plane_z = ss._face_surface(ss._plane(plane((0, 0, 0), (1, 0, 0), (0, 1, 0))), True)
    plane_y = ss._face_surface(ss._plane(plane((0, 0, 0), (1, 0, 0), (0, 0, 1))), True)
    # Point (4.5, 0, 0) lies on spindle_torus (major+minor=4.5), plane_z (z=0), and plane_y (y=0).
    snapped = ss._project_corner((spindle_torus, plane_z, plane_y), (4.5, 0.0008, -0.0006))
    assert snapped == pytest.approx((4.5, 0.0, 0.0), abs=1e-9)
    with pytest.raises(ss.Unread, match="corner-refit-"):
        ss._project_corner((spindle_torus, plane_z, plane_y), (4.505, 0.0, 0.0))

    # 2. CATIA V4/V5 vertex with 0.003 mm inter-edge spread (> 2e-3 mm shift, <= 5e-2 mm
    # VERTEX_TOL_MM) keeps ``seed`` in place_vertices rather than failing with unfitted-faces.
    bar = HalfBar()
    # Perturb ALL incident edges at vertex b+ (5, 0, 0) by 0.003 mm off the bottom plane z=0
    # so both seed and best_end exceed RULE_3_MM and ADR-0007's 2e-3 mm shift limit, while
    # staying well inside VERTEX_TOL_MM (5e-2 mm).
    edge_up = bar.edges["up +"]
    curve_up, _v0, _v1, start_up, _end_up = st.references(bar.records[edge_up][1])[0]
    broken(bar, start_up, refs(curve_up) + number(1) + struct.pack("<dI", 0.003, 1))
    writer = ss._Writer(ss.Store(bar.records), "catia_v4_vertex_tol")
    lumps = ss._shown_bodies(writer.store, mesh()[0])[0]
    # Perturb the bottom plane z=0 on a copy of surfaces to verify fallback when seed is 0.003 mm off.
    orig_group = writer._group_surfaces

    def shifted_group(group_edges, edge_surfaces, seed=None):
        surfs = orig_group(group_edges, edge_surfaces, seed)
        if seed is not None and math.dist(seed, (RADIUS, 0.0, 0.0)) < 0.01:
            shifted_plane = ss._face_surface(
                ss._plane(plane((0, 0, -0.003), (1, 0, 0), (0, 1, 0))), True
            )
            return (*surfs, shifted_plane)
        return surfs

    writer._group_surfaces = shifted_group
    writer.place_vertices(
        set().union(*map(ss._lump_edges, lumps)),
        ss._loops(writer.store, lumps),
        ss._edge_surfaces(writer.store, lumps),
    )
    assert any(math.dist(p, (RADIUS, 0.0, 0.0)) <= ss.VERTEX_TOL_MM for p in writer.points.values())

    # 3. _on_faces allows CORNER_TOL_MM (2e-2 mm) search slack for NURBS patches while keeping
    # RULE_3_MM (1e-3 mm) for analytic surfaces.
    nurbs_surface = ss._nurbs(patch(False))
    nurbs_box = object.__new__(ss._FaceBox)
    nurbs_box.surface = nurbs_surface
    nurbs_box.low = [-10.0, -10.0, -10.0]
    nurbs_box.high = [10.0, 10.0, 10.0]
    nurbs_box.distance = lambda _p: 0.0
    nurbs_box.gap = lambda _p: 0.005  # 5e-3 mm: > 2e-3 mm, <= CORNER_TOL_MM (2e-2 mm)
    tri_points = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    assigned = list(ss._on_faces([nurbs_box], tri_points, [(0, 1, 2)]))
    assert assigned == [(None, [(0, 1, 2)])]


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

        # No stored surfaces: the corner is not projected further.
        def ends(self, edge_id: int):
            return (edge_id,)

        def forms(self, curve_id: int):
            return ()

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


def straight_side(record_id: int, end_x: float, curved: bool = False) -> ss.Edge:
    """A side of the plane z=0 from (0, 0) to (end_x, 1), between vertices 1 and 2."""
    surface = ss.Surface(
        ss.PLANE,
        lambda u, v: (u, v, 0.0),
        ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    )
    kind = ss.SPLINE_FORM if curved else ss.LINE_FORM
    bow = 0.1 if curved else 0.0
    form = ss.Form(kind, 0, lambda t: (end_x * t + bow * t * (1.0 - t), t), ())
    return ss.Edge(record_id, 1, 2, form, surface, 0.0, 1.0)


def test_a_sliver_that_comes_to_a_point_keeps_two_sides() -> None:
    # Both sides leave (0, 0); their other ends are 1.05 micrometres apart.
    first, second = straight_side(1, 0.0), straight_side(2, 1.05e-3)

    ((vertex, one, other),) = ss._thin(first, second)

    assert vertex == 2
    assert math.dist(one, other) == pytest.approx(1.05e-3)


def test_two_curves_with_one_end_shared_keep_their_two_vertices() -> None:
    assert ss._thin(straight_side(1, 0.0, True), straight_side(2, 1.05e-3, True)) == []
