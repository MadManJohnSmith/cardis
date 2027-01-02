"""The STEP file of a solid that the E5 store describes (dyn-933, #1281).

The store is made byte by byte: half a round bar, standing on z = 0.  It has
two flat ends, one flat side and one round side, so its edges are lines on two
kinds of surface and arcs.
"""

from __future__ import annotations

import dataclasses
import json
import math
import random
import re
import struct
import types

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

    def __init__(self, left_out: tuple[int, ...] = (), bow: float = 0.0) -> None:
        """``bow`` bends the one edge of each side in ``left_out`` outwards."""
        self.left_out, self.bow = left_out, bow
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
                if i in left_out and bow:
                    middle = (x + a) / 2 + v * bow, (y + b) / 2 - u * bow
                    self.edges[name, i] = self.edge(
                        *ends, (ss.BSPLINE_FORM, bezier(flat, (x, y), middle, (a, b), length))
                    )
                    break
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
        outline, sides = [], []
        for i, (x, y) in enumerate(self.CORNERS):
            a, b = self.CORNERS[(i + 1) % 4]
            bow = self.bow if i in self.left_out else 0.0
            steps = 512 if bow else 1
            out = (b - y) / math.dist((x, y), (a, b)), (x - a) / math.dist((x, y), (a, b))
            sides.append(range(len(outline), len(outline) + steps))
            for step in range(steps):
                t = step / steps
                off = 2 * t * (1 - t) * bow
                outline.append((x + (a - x) * t + out[0] * off, y + (b - y) * t + out[1] * off))
        n = len(outline)
        vertices = [(x, y, z) for z in (0.0, self.HIGH) for x, y in outline]
        flat = [
            [(0, i + 1, i) for i in range(1, n - 1)],
            [(n, n + i, n + i + 1) for i in range(1, n - 1)],
        ]
        walls = [
            [t for i in side for j in [(i + 1) % n] for t in ((i, j, j + n), (i, j + n, i + n))]
            for side in sides
        ]
        return vertices, tuple(
            FaceGroup(face_id=i, component_id=0, triangles=tuple(fan), provenance="record")
            for i, fan in enumerate(flat + walls)
        )


def bezier(surface: int, start, middle, end, length: float) -> bytes:
    """A quadratic B-spline in the (u, v) of a plane."""
    head = b"\0\0" + struct.pack("<4Ii", 2, 0, 0, 2, 0)
    knots = doubles(0.0, length) + struct.pack("<2I", 3, 3)
    return refs(surface) + head + knots + doubles(*start, *middle, *end) + bytes(37)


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
@pytest.mark.parametrize("bow", [0.0, 0.6])
def test_the_corners_of_a_plate_one_micrometre_high_go_apart(left_out, bow) -> None:
    plate = ThinPlate(left_out, bow)
    export = write(plate, plate.mesh())

    assert export.refusal is None
    names = [name for name, _rest in entities(export.step_text).values()]
    # Also a side that the store has no face for has two edges and its wall.
    assert (names.count("VERTEX_POINT"), names.count("EDGE_CURVE")) == (8, 12)
    assert (names.count("ADVANCED_FACE"), len(export.faces)) == (6, 6)
    uses = uses_of_edges(export.step_text)
    assert all(sorted(found) == [".F.", ".T."] for found in uses.values())
    for _surface, _sense, loops in faces_of(export.step_text):
        for loop in loops:
            assert all(math.dist(a, b) > 5e-4 for a, b in zip(loop, loop[1:] + loop[:1]))


@requires_occt
@pytest.mark.parametrize("left_out", [(1,), (1, 2)])
@pytest.mark.parametrize("bow", [0.0, 0.6])
def test_occt_reads_the_plate_with_welded_sides(tmp_path, left_out, bow) -> None:
    plate = ThinPlate(left_out, bow)
    vertices, groups = plate.mesh()
    export = write(plate, (vertices, groups))
    path = tmp_path / "plate.stp"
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
    # A side of length L that is bent by b adds L * b / 3 to the 4 x 3 plate.
    added = sum(math.dist(plate.CORNERS[i], plate.CORNERS[(i + 1) % 4]) for i in left_out)
    assert result.volume_mm3 == pytest.approx((12.0 + added * bow / 3) * plate.HIGH, rel=1e-6)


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


@pytest.mark.parametrize("hand", [1, -1])
@pytest.mark.parametrize("minor", [1.0, 3.0])
@pytest.mark.parametrize("way", [1.0, -1.0])
def test_an_arc_round_a_torus_goes_the_way_of_its_edge(hand, minor, way) -> None:
    """Also on a torus written as a patch, where ``flipped`` has another sense (#1283)."""
    limits = (0.0, 2.0, 0.0, 6.28, 0.1, 1.2, -3.0, 3.0)
    payload = b"\x80" + doubles(
        0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, hand, 2.0, minor, *limits, 1.0, 1.0, 0.0
    )
    torus = ss._torus(payload)
    assert (torus.patch is not None) == (minor > 2.0)
    form = ss._line_form(doubles(0.0, 0.7, way, 0.0, 0.0, 9.0), 7)
    edge = ss.Edge(1, 2, 3, form, torus, 0.2, 1.9)

    circle = ss._circle(edge)

    across = ss._cross(circle.axis, circle.towards)
    half = 1.7 / 2
    middle = ss._along(circle.centre, (math.cos(half), circle.towards), (math.sin(half), across))
    assert middle == pytest.approx(edge.point((0.2 + 1.9) / 2))


class WoundBar(HalfBar):
    """The same bar.  Its round side is a patch that goes round three times.

    The form of one straight side is in another round than the rest of the face.
    """

    def __init__(self) -> None:
        super().__init__()
        quarter = math.pi * RADIUS / 2
        knots = [quarter * i for i in range(-4, 9)]
        half = math.sqrt(0.5)
        poles, weights = [], []
        for i in range(2 * len(knots) - 1):
            angle, size = math.pi / 4 * i, half if i % 2 else 1.0
            x, y = RADIUS * math.cos(angle) / size, RADIUS * math.sin(angle) / size
            poles += [(x, y, 0.0), (x, y, HEIGHT)]
            weights += [size, size]
        count = len(knots)
        turning = struct.pack("<5I", 2, 0, 0, count, 0) + doubles(*knots)
        turning += struct.pack(f"<{count}I", 3, *[2] * (count - 2), 3)
        along = struct.pack("<5I", 1, 0, 0, 2, 0) + doubles(0, HEIGHT) + struct.pack("<2I", 2, 2)
        body = b"\x80" + turning + along + b"\x01\x00"
        body += doubles(*(c for pole in poles for c in pole)) + doubles(*weights)
        self.records[self.round] = (0xE7, body + bytes(148))
        turn = math.pi * RADIUS
        side = line(self.round, turn, 0, 0, 1, 0, HEIGHT)
        (self.moved,) = (i for i, (_c, payload) in self.records.items() if payload == side)
        self.records[self.moved] = (0x96, line(self.round, -turn, 0, 0, 1, 0, HEIGHT))
        # An end of an edge says its parameter on both forms too, here one number.
        for i, (kind, payload) in list(self.records.items()):
            if kind == 0x0E:
                (curve,), at = st.references(payload)
                named = (curve, *st.references(self.records[curve][1])[0])
                value = payload[at + len(number(1)) :]
                self.records[i] = (kind, refs(*named) + number(len(named)) + len(named) * value)


def test_a_face_on_a_patch_that_covers_itself_gets_its_own_part() -> None:
    bar = WoundBar()
    store = ss.Store(bar.records)
    whole = store.surface(bar.round)
    face = bar.faces[3][0]
    loops = store.topology.parts(face, st.FACE)[0][1:]

    part = ss._Writer(store, "bar")._own_part(bar.round, loops)

    knots = part.frame["u_knots"]
    turn = math.pi * RADIUS
    assert knots[-1] - knots[0] == pytest.approx(turn * (1 + 2 * ss.CUT_ROOM))
    cut = ss._spline_surface(part.frame)
    for i in range(20):
        u, v = knots[0] + (knots[-1] - knots[0]) * i / 19, HEIGHT * i / 19
        assert math.dist(cut.point(u, v), whole.point(u, v)) < 1e-9


def test_a_patch_stays_whole_when_the_loop_does_not_say_its_part() -> None:
    bar = WoundBar()
    turn = math.pi * RADIUS
    # Half a round away the surface is at other points.
    bar.records[bar.moved] = (0x96, line(bar.round, 0, 0, 0, 1, 0, HEIGHT))
    store = ss.Store(bar.records)
    writer = ss._Writer(store, "bar")
    loops = store.topology.parts(bar.faces[3][0], st.FACE)[0][1:]
    assert writer._own_part(bar.round, loops) is None
    assert writer._own_part(bar.round, [*loops, *loops]) is None
    # A patch with less than a round is not cut.
    assert not ss._covers_itself(ss._nurbs(patch(True)).frame)
    # A face that goes all the way round has no part with one end.
    tube = store.surface(bar.round)
    limits = [(-2 * turn, 4 * turn), (0.0, HEIGHT)]
    ring = [[(0.0, 0.0), (2 * turn, 0.0)], [(0.0, 0.0), (0.0, 1.0)], [(2 * turn, 1.0), (0.0, 1.0)]]
    assert ss._Writer._joined(tube, [ring[0]], limits) is None


@requires_occt
def test_occt_reads_the_bar_with_the_patch_that_covers_itself(tmp_path) -> None:
    bar = WoundBar()
    # OCCT's default volume of a rational patch with a knot each quarter is 0.2 %
    # off, so the mesh is coarse enough for Rule 3 to allow that.
    vertices, groups = mesh(steps=24)
    export = write(bar, (vertices, groups))
    assert export.refusal is None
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
    assert result.volume_mm3 == pytest.approx(math.pi * RADIUS**2 / 2 * HEIGHT, rel=3e-3)


def face_boxes() -> list[ss._FaceBox]:
    """Faces of every kind with a formula, turned any way, each in the box of a ball."""
    pick = random.Random(871)
    boxes = []
    for kind in (ss.PLANE, ss.CYLINDER, ss.CONE, ss.SPHERE, ss.TORUS) * 20:
        origin = [pick.uniform(-50, 50) for _axis in range(3)]
        turned = [pick.gauss(0, 1) for _axis in range(3)]
        straight = [0.0, 0.0, 0.0]
        straight[pick.randrange(3)] = pick.choice((-1.0, 1.0))
        normal = pick.choice((turned, straight))
        normal = [x / math.hypot(*normal) for x in normal]
        radii = {ss.PLANE: (), ss.CONE: (pick.uniform(0.2, 1.3), 2.0), ss.TORUS: (8.0, 0.5)}
        box = ss._FaceBox.__new__(ss._FaceBox)
        frame = (origin, None, None, normal, *radii.get(kind, (5.0,)))
        box.surface = types.SimpleNamespace(kind=kind, frame=frame)
        size = pick.uniform(1, 12)
        box.low, box.high = ([x + side * size for x in origin] for side in (-1, 1))
        boxes.append(box)
    return boxes


def test_the_slabs_leave_out_no_face_that_can_hold_a_point() -> None:
    pick = random.Random(872)
    boxes = face_boxes()
    index = ss._FaceBoxes(boxes)
    near = 0
    for box in boxes:
        # The corners of the box are where a slab starts or ends.
        points = [box.low, box.high]
        for _try in range(50):
            point = [pick.uniform(a, b) for a, b in zip(box.low, box.high)]
            # Down the slope of the distance to a place just inside the tolerance.
            for _step in range(3):
                gap = box.distance(point) - 0.999 * ss.CORNER_TOL_MM
                moved = [[x + 1e-6 * (i == axis) for i, x in enumerate(point)] for axis in range(3)]
                slope = [(ss._distance(box.surface, m) - ss._distance(box.surface, point)) / 1e-6 for m in moved]
                if not math.isfinite(gap) or not any(slope):
                    break
                point = [x - gap * s / math.hypot(*slope) ** 2 for x, s in zip(point, slope)]
            points.append(point)
        for point in points:
            distances = [other.distance(point) for other in boxes]
            whole = list(index.at((point,), index.whole))
            close = list(index.at((point,), index.near))
            assert [b for b, d in zip(boxes, distances) if d < math.inf and b not in whole] == []
            assert [b for b, d in zip(boxes, distances) if d <= ss.CORNER_TOL_MM and b not in close] == []
            assert whole == [b for b in boxes if b in whole]
            assert index.distance(point) == min(distances)
            near += box in close and box.distance(point) <= ss.CORNER_TOL_MM
    assert near > 5 * len(boxes)


def test_a_flat_ring_is_only_tried_for_points_at_its_height() -> None:
    rings = []
    for height in (0.0, 30.0, 60.0):
        ring = ss._FaceBox.__new__(ss._FaceBox)
        frame = ((0.0, 0.0, height), None, None, (0.0, 0.0, 1.0), 100.0, 0.5)
        ring.surface = types.SimpleNamespace(kind=ss.TORUS, frame=frame)
        ring.low, ring.high = ([x + side * 100.5 for x in frame[0]] for side in (-1, 1))
        rings.append(ring)
    index = ss._FaceBoxes(rings)
    at_rings = list(index.at(((100.0, 0.0, 30.5),), index.near))
    assert rings[1] in at_rings and rings[2] not in at_rings
    assert rings[0] not in index.at(((100.0, 0.0, 45.0),), index.near)
    assert list(index.at(((100.0, 0.0, 45.0),), index.whole)) == rings
    assert index.distance((100.0, 0.0, 45.0)) == 14.5
