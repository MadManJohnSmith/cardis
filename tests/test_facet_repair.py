"""Faces made of facets take the curved surface that the file stores (#1217)."""

from __future__ import annotations

import importlib.util
import math
import struct
import sys
from pathlib import Path

import pytest

from catpart.brep import facet_repair
from catpart.brep.exact_types import FaceGroup, FaceSurface
from catpart.brep.surface_fit import refine_face_groups
from catpart.geometry import e5_planar

ROOT = Path(__file__).resolve().parents[1]
RADIUS = 2.0
SEGMENTS = 12
FRAME = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
UP = (0.0, 0.0, 1.0)


def _emitter():
    name = "exact_step_emitter"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, ROOT / "scripts" / "triage" / f"{name}.py"
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _payload(*values: float) -> bytes:
    return b"\x80" + struct.pack(f"<{len(values)}d", *values)


def _cylinder(radius: float) -> tuple[int, bytes]:
    limits = (0.0, 2.0 * math.pi * radius, -9.0, 9.0, 1.0, 1.0)
    return e5_planar.CYLINDER, _payload(0.0, 0.0, 0.0, *FRAME, radius, *limits)


def _sphere(radius: float) -> tuple[int, bytes]:
    axes = [radius * value for value in (*FRAME, *UP)]
    return 0xCB, _payload(0.0, 0.0, 0.0, *axes, radius, *[0.0] * 5)


def _group(number: int, *triangles: tuple[int, int, int]) -> FaceGroup:
    return FaceGroup(
        face_id=number, component_id=0, triangles=triangles, provenance="record"
    )


def _drum(*, whole: bool = False) -> tuple[list, list[FaceGroup]]:
    """A closed cylinder whose wall is one face, or one face per side."""
    vertices = [
        (
            RADIUS * math.cos(2.0 * math.pi * step / SEGMENTS),
            RADIUS * math.sin(2.0 * math.pi * step / SEGMENTS),
            height,
        )
        for height in (0.0, 5.0)
        for step in range(SEGMENTS)
    ]
    sides = []
    for a in range(SEGMENTS):
        b = (a + 1) % SEGMENTS
        sides.append(((a, b, b + SEGMENTS), (a, b + SEGMENTS, a + SEGMENTS)))
    fan = [(0, step + 1, step) for step in range(1, SEGMENTS - 1)]
    lid = [tuple(SEGMENTS + i for i in (a, c, b)) for a, b, c in fan]
    walls = [tuple(t for side in sides for t in side)] if whole else sides
    return vertices, [_group(n, *face) for n, face in enumerate((fan, lid, *walls))]


def _records(monkeypatch, *records: tuple[int, bytes]) -> None:
    monkeypatch.setattr(
        e5_planar, "_record_index", lambda _data: dict(enumerate(records))
    )


def _emit(tmp_path: Path, monkeypatch, drum, *records):
    emitter = _emitter()
    vertices, groups = drum
    triangles = [triangle for group in groups for triangle in group.triangles]
    calls = []

    def refine(*args, **options):
        calls.append(1)
        return refine_face_groups(*args, **options)

    monkeypatch.setattr(
        emitter, "export_mesh_with_faces", lambda _data: ({}, vertices, triangles, groups)
    )
    monkeypatch.setattr(emitter, "refine_face_groups", refine)
    _records(monkeypatch, *records)
    part = tmp_path / "part.CATPart"
    part.write_bytes(b"\0" * 16)
    return emitter.emit_exact_step(part)[0], len(calls)


def _count(export, entity: str) -> int:
    return export.step_text.count(f"={entity}(") + export.step_text.count(f"= {entity}(")


def test_the_sides_of_a_drum_become_its_stored_cylinder(tmp_path, monkeypatch) -> None:
    export, calls = _emit(tmp_path, monkeypatch, _drum(), _cylinder(RADIUS))
    assert export.refusal is None, export.metadata
    assert export.metadata["facet_repair"] == "taken"
    assert _count(export, "ADVANCED_FACE") == 3
    assert _count(export, "CYLINDRICAL_SURFACE") == 1
    assert _count(export, "PLANE") == 2
    assert calls == 2


@pytest.mark.parametrize("records", [(), (_cylinder(RADIUS + 0.01),)])
def test_without_the_stored_surface_the_facets_stay(
    tmp_path, monkeypatch, records
) -> None:
    export, calls = _emit(tmp_path, monkeypatch, _drum(), *records)
    assert export.refusal is None
    assert _count(export, "PLANE") == SEGMENTS + 2
    assert "facet_repair" not in export.metadata
    assert calls == 1


def test_a_face_that_is_right_is_not_written_again(tmp_path, monkeypatch) -> None:
    export, calls = _emit(tmp_path, monkeypatch, _drum(whole=True), _cylinder(RADIUS))
    assert export.refusal is None
    assert _count(export, "CYLINDRICAL_SURFACE") == 1
    assert calls == 1


def test_a_result_that_the_writer_refuses_is_not_taken(tmp_path, monkeypatch) -> None:
    join = facet_repair.join_facets

    def without_surface(*args):
        groups, surfaces = join(*args)
        return groups, dict.fromkeys(surfaces)

    monkeypatch.setattr(_emitter(), "join_facets", without_surface)
    export, calls = _emit(tmp_path, monkeypatch, _drum(), _cylinder(RADIUS))
    assert export.refusal is None
    assert export.metadata["facet_repair"] == "unfitted-faces"
    assert _count(export, "PLANE") == SEGMENTS + 2
    assert calls == 2


@pytest.mark.parametrize(
    "name", ["read_e5_surfaces", "stored_pieces", "join_facets"]
)
def test_an_error_in_the_repair_keeps_the_first_result(
    tmp_path, monkeypatch, name
) -> None:
    def broken(*_args, **_options):
        raise ValueError(name)

    monkeypatch.setattr(_emitter(), name, broken)
    export, calls = _emit(tmp_path, monkeypatch, _drum(), _cylinder(RADIUS))
    assert export.refusal is None
    assert _count(export, "PLANE") == SEGMENTS + 2
    assert calls == (2 if name == "join_facets" else 1)
    assert export.metadata.get("facet_repair") != "taken"


def _pieces(monkeypatch, vertices, groups, *records):
    _records(monkeypatch, *records)
    refined, fitted = refine_face_groups(vertices, groups, rule1_only=True)
    pieces, triangles, _owner = facet_repair.stored_pieces(
        vertices, refined, fitted, *facet_repair.read_e5_surfaces(b""), tol_mm=1e-3
    )
    return [{triangles[index] for index in piece} for _surface, piece in pieces]


def _level(height: float) -> tuple[int, bytes]:
    """The record of the plane z = ``height``."""
    return e5_planar.PLANE, _payload(0.0, 0.0, height) + bytes([0b101110]) + _payload(
        *[1.0] * 4, *[9.0] * 4
    )[1:]


def _flat_of(vertices, side: FaceGroup) -> tuple[int, bytes]:
    """The plane record of a side whose axes are (x, y, 0) and (0, 0, 1)."""
    a, b, _c = (vertices[ref] for ref in side.triangles[0])
    along = [(b[i] - a[i]) / math.dist(a, b) for i in range(3)]
    rest = _payload(*along[:2], 1.0, 1.0, 1.0, *[9.0] * 4)[1:]
    return e5_planar.PLANE, _payload(*a) + bytes([0b011100]) + rest


def test_a_flat_that_the_file_stores_is_not_a_facet(monkeypatch) -> None:
    vertices, groups = _drum()
    side = groups[5]
    plane = _flat_of(vertices, side)
    (piece,) = _pieces(monkeypatch, vertices, groups, _cylinder(RADIUS), plane)
    walls = {t for group in groups[2:] for t in group.triangles}
    assert piece == walls - set(side.triangles)


@pytest.mark.parametrize(
    ("u_axis", "v_axis", "absent"),
    [
        ((1 / 3, 2 / 3, 2 / 3), (2 / 3, 1 / 3, -2 / 3), 0b000000),
        ((0.0, 0.8, 0.6), (0.8, -0.36, 0.48), 0b000001),
        ((0.6, 0.0, 0.8), (0.64, 0.6, -0.48), 0b000010),
        ((0.6, 0.8, 0.0), (0.64, -0.48, 0.6), 0b000100),
        ((0.8, -0.36, 0.48), (0.0, 0.8, 0.6), 0b001000),
        ((0.6, 0.8, 0.0), (-0.8, 0.6, 0.0), 0b100100),
        ((0.0, 0.6, 0.8), (1.0, 0.0, 0.0), 0b110001),
        ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0), 0b011101),
    ],
)
def test_a_plane_record_leaves_out_the_zeros_of_its_axes(
    u_axis, v_axis, absent: int
) -> None:
    axes = (*u_axis, *v_axis)
    stored = [value for bit, value in enumerate(axes) if not absent >> bit & 1]
    record = _payload(1.0, 2.0, 3.0) + bytes([absent])
    record += _payload(*stored, 1.0, 1.0, *[9.0] * 4)[1:]
    origin, normal = facet_repair._plane(record)
    assert origin == (1.0, 2.0, 3.0)
    assert math.hypot(*normal) == pytest.approx(1.0)
    for axis in (u_axis, v_axis):
        assert sum(a * b for a, b in zip(axis, normal, strict=True)) == pytest.approx(0.0)
    assert facet_repair._plane(record[:-8]) is None


def test_a_part_with_a_plane_that_cannot_be_read_is_left_alone(
    tmp_path, monkeypatch
) -> None:
    unknown = e5_planar.PLANE, b"\x80" + bytes(99)
    export, calls = _emit(tmp_path, monkeypatch, _drum(), _cylinder(RADIUS), unknown)
    assert export.refusal is None
    assert _count(export, "PLANE") == SEGMENTS + 2
    assert calls == 1


def _three_sided_boss() -> tuple[list, list[FaceGroup]]:
    """A plate with a cylinder whose wall has three facets."""
    turn = [2.0 * math.pi * step / 3 for step in range(3)]
    ring = [(RADIUS * math.cos(a), RADIUS * math.sin(a)) for a in turn]
    plate = [(12.0 * math.cos(a), 12.0 * math.sin(a)) for a in turn]
    levels = ((plate, -5.0), (plate, 0.0), (ring, 0.0), (ring, 5.0))
    vertices = [(x, y, z) for points, z in levels for x, y in points]

    def band(low: int, high: int) -> list[tuple]:
        sides = [(k, (k + 1) % 3) for k in range(3)]
        return [
            ((low + a, low + b, high + b), (low + a, high + b, high + a)) for a, b in sides
        ]

    floor = tuple(triangle for side in band(3, 6) for triangle in side)
    faces = [((0, 2, 1),), *band(0, 3), floor, *band(6, 9), ((9, 10, 11),)]
    return vertices, [_group(number, *face) for number, face in enumerate(faces)]


def test_the_flat_end_of_a_wall_with_three_facets_stays(tmp_path, monkeypatch) -> None:
    levels = [_level(height) for height in (-5.0, 0.0, 5.0)]
    export, _calls = _emit(
        tmp_path, monkeypatch, _three_sided_boss(), _cylinder(RADIUS), *levels
    )
    assert export.refusal is None, export.metadata
    assert export.metadata["facet_repair"] == "taken"
    assert _count(export, "CYLINDRICAL_SURFACE") == 1
    assert _count(export, "ADVANCED_FACE") == 7


def test_a_face_keeps_a_triangle_that_a_tangent_surface_is_near(monkeypatch) -> None:
    """The first strip of the small cylinder is 0.0008 mm from the big one too."""
    small, big = 10.0, 12.0

    def point(radius: float, along: float, height: float) -> tuple[float, float, float]:
        angle = along / radius
        return small - radius + radius * math.cos(angle), radius * math.sin(angle), height

    steps = [(big, -6.0), (big, -3.0), (small, 0.0), (small, 0.3), (small, 1.5)]
    vertices = [point(r, s, height) for height in (0.0, 5.0) for r, s in steps]
    sides = [((a, a + 1, a + 6), (a, a + 6, a + 5)) for a in range(4)]
    groups = [
        _group(0, sides[0][0], sides[0][1]),
        _group(1, *sides[1]),
        _group(2, *sides[2], *sides[3]),
    ]
    at = (small - big, 0.0, 0.0)
    wall = {"origin": (0.0, 0.0, 0.0), "axis": UP, "radius": small}
    own = FaceSurface("CYLINDRICAL_SURFACE", wall, True, "fitted", 0.0, 0.0)
    flat = FaceSurface("PLANE", {"origin": at, "normal": UP}, True, "fitted", 0.0, 0.0)
    fitted = {(0, 0): flat, (1, 0): flat, (2, 0): own}
    limits = (0.0, 2.0 * math.pi * big, -9.0, 9.0, 1.0, 1.0)
    second = e5_planar.CYLINDER, _payload(*at, *FRAME, big, *limits)
    _records(monkeypatch, _cylinder(small), second)
    pieces, triangles, _owner = facet_repair.stored_pieces(
        vertices, groups, fitted, *facet_repair.read_e5_surfaces(b""), tol_mm=1e-3
    )
    found = {s.params["radius"]: {triangles[i] for i in piece} for s, piece in pieces}
    assert found[big] == {*sides[0], *sides[1]}
    assert found.get(small, {*sides[2], *sides[3]}) == {*sides[2], *sides[3]}


@pytest.mark.parametrize("height", [1.0, 1.9])
def test_a_flat_with_three_corners_on_a_ball_stays(monkeypatch, height: float) -> None:
    vertices, count = [], 3
    for level in (height, 0.0, -1.2):
        ring = math.sqrt(RADIUS**2 - level**2)
        for step in range(count):
            angle = 2.0 * math.pi * step / count
            vertices.append((ring * math.cos(angle), ring * math.sin(angle), level))
    vertices.append((0.0, 0.0, -RADIUS))
    flat, ball = (0, 1, 2), []
    for low in (3, 6):
        for a in range(count):
            b = (a + 1) % count
            ball += [
                (low + a, low + b, low + b - count),
                (low + a, low + b - count, low + a - count),
            ]
    ball += [(9, 6 + (a + 1) % count, 6 + a) for a in range(count)]
    groups = [_group(number, face) for number, face in enumerate((flat, *ball))]
    (piece,) = _pieces(monkeypatch, vertices, groups, _sphere(RADIUS), _level(height))
    assert piece == set(ball)


@pytest.mark.parametrize("records", [(), (_level(0.0),)])
def test_a_triangle_that_closes_a_gap_across_the_ball_goes_with_it(
    monkeypatch, records
) -> None:
    """One half has the edge 0-2, the other 0-1-2: the mesh fills in (0, 1, 2).

    It is a gap too when a plane of the file goes through the ball just there.
    """
    count = 8
    ring = [
        (
            RADIUS * math.cos(2.0 * math.pi * step / count),
            RADIUS * math.sin(2.0 * math.pi * step / count),
            0.0,
        )
        for step in range(count)
    ]
    vertices = [*ring, (0.0, 0.0, RADIUS), (0.0, 0.0, -RADIUS)]
    top = [(step, (step + 1) % count, count) for step in range(count)]
    steps = [0, *range(2, count)]
    bottom = [(b, a, count + 1) for a, b in zip(steps, steps[1:] + steps[:1])]
    faces = [*top, *bottom, (0, 2, 1)]
    groups = [_group(number, face) for number, face in enumerate(faces)]
    (piece,) = _pieces(monkeypatch, vertices, groups, _sphere(RADIUS), *records)
    assert piece == set(faces)


def test_open_triangle_on_e5_cylinder_survives_via_facet_repair_retry(
    tmp_path, monkeypatch
) -> None:
    """Defer open-component-excluded until after facet_repair replaces planar facets."""
    vertices, groups = _drum()
    # Place one open triangle with vertices on the E5 cylinder between the 12-gon
    # corners (so it sits ~0.068 mm outside the 12 planar facets, but 0 mm from the
    # repaired E5 cylinder).
    a0 = math.pi / SEGMENTS
    a1 = a0 + 0.05
    base = len(vertices)
    vertices.extend(
        [
            (RADIUS * math.cos(a0), RADIUS * math.sin(a0), 1.0),
            (RADIUS * math.cos(a1), RADIUS * math.sin(a1), 1.0),
            (RADIUS * math.cos(a0), RADIUS * math.sin(a0), 2.0),
        ]
    )
    groups.append(_group(len(groups), (base, base + 1, base + 2)))

    export, calls = _emit(tmp_path, monkeypatch, (vertices, groups), _cylinder(RADIUS))
    assert export.refusal is None, export.metadata
    assert export.metadata["facet_repair"] == "taken"
    assert _count(export, "CYLINDRICAL_SURFACE") == 1
    assert calls == 2

    # Without the E5 cylinder, no facet repair happens and the deferred gate refuses.
    refused, refused_calls = _emit(tmp_path, monkeypatch, (vertices, groups))
    assert refused.refusal == "open-component-excluded"
    assert refused.step_text == ""
    assert refused_calls == 1

