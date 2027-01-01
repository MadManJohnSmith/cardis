"""The second try of exact STEP with the surfaces that the file stores (#1202)."""

from __future__ import annotations

import dataclasses
import importlib.util
import itertools
import math
import struct
import sys
from pathlib import Path

import fixtures_gen as gen
import pytest

from catpart.brep import exact_solid
from catpart.brep import stored_surfaces as stored
from catpart.brep.curve_index import IndexedCircle
from catpart.brep.curves import FAMILY_CIRCLE
from catpart.brep.exact_types import FaceGroup, FaceSurface
from catpart.brep.surface_fit import refine_face_groups
from catpart.geometry import e5_planar
from catpart.geometry.surface import DecodedBSplineSurface

ROOT = Path(__file__).resolve().parents[1]
SEGMENTS = 12
ORIGIN = (0.0, 0.0, 0.0)
FRAME = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
#: The same directions, and ``U x V`` points down.
LEFT = (0.0, 1.0, 0.0, 1.0, 0.0, 0.0)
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


def _cylinder(radius: float) -> bytes:
    turn = 2.0 * math.pi * radius
    return _payload(*ORIGIN, *FRAME, radius, 0.0, turn, -9.0, 9.0, 1.0, 1.0)


def _cone(
    angle: float, radius: float, start: float = 0.0, frame: tuple[float, ...] = FRAME
) -> bytes:
    limits = (0.0, 3.0, 0.0, 9.0, 100.0, 1.0, 0.0, start, start + 3.0)
    return _payload(*ORIGIN, *frame, *UP, angle, radius, *limits)


def _torus(major: float, minor: float, frame: tuple[float, ...] = FRAME) -> bytes:
    return _payload(*ORIGIN, *frame, *UP, major, minor, *[0.0] * 11)


def _sphere(radius: float) -> bytes:
    axes = [radius * value for value in (*FRAME, *UP)]
    return _payload(1.0, 0.0, 0.0, *axes, radius, *[0.0] * 6)


def _read(monkeypatch, *records: tuple[int, bytes]) -> tuple[stored.StoredSurface, ...]:
    monkeypatch.setattr(
        e5_planar, "_record_index", lambda _data: dict(enumerate(records))
    )
    return stored.read_stored_surfaces(b"")


def _frustum(low: float, high: float, *, hole: bool = False):
    """A closed frustum of height 1: one wall and two flat ends."""
    vertices = [
        (
            radius * math.cos(2.0 * math.pi * step / SEGMENTS),
            radius * math.sin(2.0 * math.pi * step / SEGMENTS),
            height,
        )
        for height, radius in ((0.0, low), (1.0, high))
        for step in range(SEGMENTS)
    ]
    ring = [(step, (step + 1) % SEGMENTS) for step in range(SEGMENTS)]
    wall = []
    for a, b in ring:
        wall += [(a, b, b + SEGMENTS), (a, b + SEGMENTS, a + SEGMENTS)]
    fan = [(0, step + 1, step) for step in range(1, SEGMENTS - 1)]
    lid = [tuple(SEGMENTS + i for i in (a, c, b)) for a, b, c in fan]
    faces = [wall, fan, lid]
    if hole:
        faces = [[(a, c, b) for a, b, c in face] for face in faces]
    return vertices, [
        FaceGroup(
            face_id=number, component_id=0, triangles=tuple(face), provenance="record"
        )
        for number, face in enumerate(faces)
    ]


def test_records_become_step_surfaces(monkeypatch) -> None:
    found = _read(
        monkeypatch,
        (e5_planar.CYLINDER, _cylinder(2.0)),
        (e5_planar.CYLINDER, _cylinder(2.0)),
        (e5_planar.TORUS, _torus(5.0, 1.0)),
        # The writer has no torus that crosses its own axis.
        (e5_planar.TORUS, _torus(1.0, 5.0)),
        (e5_planar.CONE, _cone(math.nan, 1.0)),
        (e5_planar.PLANE, b""),
    )
    assert [surface.entity for surface in found] == [
        "CYLINDRICAL_SURFACE",
        "TOROIDAL_SURFACE",
    ]
    assert found[1].distance((5.0, 0.0, 1.0)) == pytest.approx(0.0, abs=1e-12)
    assert found[1].normal((5.0, 0.0, 1.0)) == pytest.approx(UP)


def test_a_sphere_record_has_axes_as_long_as_its_radius(monkeypatch) -> None:
    broken = _payload(*ORIGIN, *FRAME, *UP, 3.0, *[0.0] * 6)
    (sphere,) = _read(monkeypatch, (stored.SPHERE, broken), (stored.SPHERE, _sphere(3.0)))
    assert sphere.params == {"center": (1.0, 0.0, 0.0), "radius": 3.0}
    assert sphere.distance((1.0, 0.0, 3.5)) == pytest.approx(0.5)
    assert sphere.normal((1.0, 2.0, 0.0)) == pytest.approx((0.0, 1.0, 0.0))


def _framed(record_class: int, payload: bytes, width: int = 1) -> bytes:
    head = bytes((0xB1 + width, 0x03, record_class, len(payload)))
    return head + b"\x05" * width + payload


def _compact_cylinder(absent: int, axes: tuple[float, ...], tail: bytes) -> bytes:
    limits = (2.0, 0.0, 4.0 * math.pi, -9.0, 9.0)
    return (
        struct.pack("<3d", 1.0, 2.0, 3.0)
        + bytes((absent,))
        + struct.pack(f"<{len(axes) + 5}d", *axes, *limits)
        + tail
    )


@pytest.mark.parametrize(
    ("absent", "axes", "axis"),
    [
        (0b101110, (1.0, 1.0), (0.0, 0.0, 1.0)),
        (0b011101, (1.0, 1.0), (1.0, 0.0, 0.0)),
        (0b001001, (0.6, 0.8, 0.8, -0.6), (-1.0, 0.0, 0.0)),
        (0b000000, (1.0, 0.0, 0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    ],
)
@pytest.mark.parametrize("tail", [b"\x07", b"\x03" + struct.pack("<d", 5.0)])
def test_a_compact_cylinder_leaves_out_the_zeros_of_its_axes(
    absent: int, axes: tuple[float, ...], axis: tuple[float, ...], tail: bytes
) -> None:
    payload = stored._compact_cylinder(_compact_cylinder(absent, axes, tail))
    assert payload is not None
    surface = stored._stored_surface(e5_planar.CYLINDER, payload)
    assert surface is not None
    assert surface.axis == pytest.approx(axis)
    assert surface.origin == (1.0, 2.0, 3.0)
    assert surface.params["radius"] == 2.0


def test_a_compact_cylinder_of_another_length_is_refused() -> None:
    whole = _compact_cylinder(0b101110, (1.0, 1.0), b"\x07")
    for payload in (whole[:-1], whole + b"\x07", whole[:20], b"\xff" * len(whole)):
        assert stored._compact_cylinder(payload) is None


def test_the_framed_records_of_the_part_stream_are_read() -> None:
    angle = math.atan2(1.0, 0.5)
    frames = [
        _framed(0x28, _compact_cylinder(0b101110, (1.0, 1.0), b"\x07")),
        _framed(0x28, _cylinder(3.0) + bytes(8), width=4),
        _framed(0x29, _cone(angle, 2.0)[1:]),
        _framed(0x2A, _sphere(4.0)[1:], width=3),
        _framed(0x2B, _torus(5.0, 1.0)),
        # Not a torus: the header is there, and the law of the class says no.
        _framed(0x2B, bytes(200)),
    ]
    noise = b"\x00" * 40
    data = gen.build_catpart(
        header_dword=0x0000_0100,
        payload=gen.storage_property_block(b"CATPrtCont", b"CATContainer")
        + noise
        + noise.join(frames)
        + noise,
        pad_before_table=0x600,
    )
    found = stored.read_stored_surfaces(data)
    assert [surface.entity for surface in found] == [
        "CYLINDRICAL_SURFACE",
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
    ]
    assert [surface.params.get("radius") for surface in found] == [2.0, 3.0, 2.0, 4.0, None]


@pytest.mark.parametrize("start", [0.0, -1.5])
def test_the_stored_cone_angle_is_from_the_plane_across_the_axis(
    monkeypatch, start: float
) -> None:
    """A wall that rises 1 mm while the radius grows 0.5 mm, from 2 mm."""
    (cone,) = _read(monkeypatch, (e5_planar.CONE, _cone(math.atan2(1.0, 0.5), 2.0, start)))
    assert cone.distance((2.5, 0.0, 1.0)) == pytest.approx(0.0, abs=1e-12)
    assert cone.params["semi_angle"] == pytest.approx(math.atan(0.5))


def test_a_cone_from_its_apex_gets_a_radius(monkeypatch) -> None:
    (cone,) = _read(monkeypatch, (e5_planar.CONE, _cone(math.atan2(1.0, 0.5), 0.0)))
    assert cone.params["radius"] == pytest.approx(0.5)
    for height in (0.0, 1.0, 4.0):
        assert cone.distance((0.5 * height, 0.0, height)) == pytest.approx(0.0, abs=1e-12)


def test_a_left_handed_frame_opens_along_the_stored_axis(monkeypatch) -> None:
    cone, torus = _read(
        monkeypatch,
        (e5_planar.CONE, _cone(math.atan2(1.0, 0.5), 2.0, frame=LEFT)),
        (e5_planar.TORUS, _torus(5.0, 1.0, frame=LEFT)),
    )
    assert cone.axis == torus.axis == UP
    assert cone.distance((2.5, 0.0, 1.0)) == pytest.approx(0.0, abs=1e-12)
    assert cone.distance((2.5, 0.0, -1.0)) > 0.5
    assert torus.distance((5.0, 0.0, 1.0)) == pytest.approx(0.0, abs=1e-12)


@pytest.mark.parametrize("frame", [(1.0, 0.0, 0.0, 0.0, 0.0, 1.0), (1.0, 0.0, 0.0, 0.0, 2.0, 0.0)])
def test_an_axis_that_is_not_across_the_frame_is_refused(
    monkeypatch, frame: tuple[float, ...]
) -> None:
    records = (
        (e5_planar.CONE, _cone(1.0, 2.0, frame=frame)),
        (e5_planar.TORUS, _torus(5.0, 1.0, frame=frame)),
    )
    assert _read(monkeypatch, *records) == ()


def test_a_frame_whose_axes_are_not_across_each_other_is_refused(monkeypatch) -> None:
    """U along V has the cross zero, and a zero axis agrees with it (#1273)."""
    flat = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    limits = [0.0] * 11
    records = (
        (e5_planar.CONE, _payload(*ORIGIN, *flat, *ORIGIN, 1.0, 2.0, *limits[2:])),
        (e5_planar.TORUS, _payload(*ORIGIN, *flat, *ORIGIN, 5.0, 1.0, *limits)),
        (e5_planar.CYLINDER, _payload(*ORIGIN, *flat, 2.0, *limits[:6])),
        (stored.SPHERE, _payload(*ORIGIN, *flat, *UP, 1.0, *limits[:6])),
    )
    assert _read(monkeypatch, *records) == ()


@pytest.mark.parametrize(
    "tail",
    [
        # More than one turn, a scale that is not 1.0, and other numbers.
        (0.0, 20.0, -9.0, 9.0, 1.0, 1.0),
        (0.0, 12.0, -9.0, 9.0, 0.75, 1.0),
        (0.0, 1.0, -9.0, 9.0, 1.0, 3.5e-241, math.nan),
    ],
)
def test_the_end_of_a_cylinder_record_does_not_move_the_cylinder(
    monkeypatch, tail: tuple[float, ...]
) -> None:
    payload = _payload(*ORIGIN, *FRAME, 2.0, *tail)
    assert e5_planar._cylinder_basis(payload) is None
    (cylinder,) = _read(monkeypatch, (e5_planar.CYLINDER, payload))
    assert (cylinder.axis, cylinder.params["radius"]) == (UP, 2.0)


@pytest.mark.parametrize("change", [{3: 0.5}, {7: 0.5}, {9: 0.0}, {9: math.nan}])
def test_a_cylinder_with_another_frame_or_radius_is_refused(monkeypatch, change: dict) -> None:
    values = [*ORIGIN, *FRAME, 2.0, 0.0, 1.0, -9.0, 9.0, 1.0, 1.0]
    for index, value in change.items():
        values[index] = value
    assert _read(monkeypatch, (e5_planar.CYLINDER, _payload(*values))) == ()


@pytest.mark.parametrize("hole", [False, True])
def test_a_face_takes_the_stored_surface_that_passes_its_vertices(
    monkeypatch, hole: bool
) -> None:
    surfaces = _read(
        monkeypatch,
        (e5_planar.CYLINDER, _cylinder(2.0005)),
        (e5_planar.CYLINDER, _cylinder(2.0)),
    )
    vertices, (wall, end, _lid) = _frustum(2.0, 2.0, hole=hole)

    surface = stored.match_stored_surface(vertices, wall, surfaces, tol_mm=1e-3)
    assert surface is not None
    assert surface.params["radius"] == 2.0
    assert surface.provenance == "decoded"
    assert surface.same_sense is not hole
    # The rim of a flat end is on the cylinder too, and the end is a plane.
    assert stored.match_stored_surface(vertices, end, surfaces, tol_mm=1e-3) is None
    far, (wall, *_ends) = _frustum(2.002, 2.002)
    assert stored.match_stored_surface(far, wall, surfaces, tol_mm=1e-3) is None


def _ring_torus(half_turn: float) -> stored.StoredSurface:
    """A torus through both rims of ``_frustum(2.0, 2.0)``, the wall inside it."""
    minor = 0.5 / math.sin(half_turn)
    middle = (0.0, 0.0, 0.5)
    major = 2.0 - minor * math.cos(half_turn)
    params = {"origin": middle, "axis": UP, "major_radius": major, "minor_radius": minor}
    return stored.StoredSurface("TOROIDAL_SURFACE", middle, UP, params)


def test_a_torus_through_the_rims_of_a_wall_is_not_its_surface(monkeypatch) -> None:
    """The edges between the rims would turn 113 degrees, 0.27 mm off (#1273)."""
    vertices, (wall, *_ends) = _frustum(2.0, 2.0)
    torus = _ring_torus(math.radians(56.4))
    assert torus.distance((2.0, 0.0, 0.5)) == pytest.approx(0.27, abs=0.005)
    assert torus.distance(vertices[0]) < 1e-9
    assert stored.match_stored_surface(vertices, wall, [torus], tol_mm=1e-3) is None
    (cylinder,) = _read(monkeypatch, (e5_planar.CYLINDER, _cylinder(2.0)))
    for surfaces in ([torus, cylinder], [cylinder, torus]):
        found = stored.match_stored_surface(vertices, wall, surfaces, tol_mm=1e-3)
        assert found is not None and found.entity == "CYLINDRICAL_SURFACE"


def test_two_stored_surfaces_apart_between_the_vertices_are_no_match(monkeypatch) -> None:
    vertices, (wall, *_ends) = _frustum(2.0, 2.0)
    torus = _ring_torus(math.radians(30.0))
    (cylinder,) = _read(monkeypatch, (e5_planar.CYLINDER, _cylinder(2.0)))
    for surfaces in ([torus, cylinder], [cylinder, torus]):
        assert stored.match_stored_surface(vertices, wall, surfaces, tol_mm=1e-3) is None
    # One row of a coarse fillet is a real face when the file has only its torus.
    alone = stored.match_stored_surface(vertices, wall, [torus], tol_mm=1e-3)
    assert alone is not None and alone.entity == "TOROIDAL_SURFACE"
    # The same cylinder twice is one surface.
    twin = dataclasses.replace(cylinder, origin=(0.0, 0.0, 7.0))
    assert stored.match_stored_surface(vertices, wall, [cylinder, twin], tol_mm=1e-3)


def test_only_the_other_faces_go_to_the_ladder(monkeypatch) -> None:
    surfaces = _read(monkeypatch, (e5_planar.CYLINDER, _cylinder(2.0)))
    vertices, groups = _frustum(2.0, 2.0)
    asked = []

    def refine(vertices, groups, **options):
        asked.append([group.face_id for group in groups])
        return refine_face_groups(vertices, groups, **options)

    refined, fitted, count = stored.refine_with_stored_surfaces(
        vertices, groups, surfaces, refine, tol_mm=1e-3
    )
    assert asked == [[1, 2]]
    assert count == 1
    assert {group.face_id for group in refined} == {0, 1, 2}
    assert fitted[(0, 0)].provenance == "decoded"
    assert fitted[(1, 0)].entity == "PLANE"


def _cone_tip():
    """A closed cone from the origin to a base of radius 2, its wall in two halves."""
    vertices = [
        (2.0 * math.cos(angle), 2.0 * math.sin(angle), 1.0)
        for angle in (2.0 * math.pi * step / SEGMENTS for step in range(SEGMENTS))
    ]
    vertices.append(ORIGIN)
    wall = [((step + 1) % SEGMENTS, step, SEGMENTS) for step in range(SEGMENTS)]
    base = [(0, step, step + 1) for step in range(1, SEGMENTS - 1)]
    half = SEGMENTS // 2
    return vertices, [
        FaceGroup(
            face_id=number, component_id=0, triangles=tuple(face), provenance="record"
        )
        for number, face in enumerate((wall[:half], base, wall[half:]))
    ]


TIP = (e5_planar.CONE, _cone(math.atan2(1.0, 2.0), 0.0))


def test_the_two_halves_of_the_tip_of_a_cone_are_one_face(monkeypatch) -> None:
    vertices, groups = _cone_tip()
    surfaces = _read(monkeypatch, TIP)
    refined, fitted, count = stored.refine_with_stored_surfaces(
        vertices, groups, surfaces, refine_face_groups, tol_mm=1e-3
    )
    assert count == 2
    assert sorted((g.face_id, len(g.triangles)) for g in refined) == [
        (0, SEGMENTS),
        (1, SEGMENTS - 2),
    ]
    assert set(fitted) == {(0, 0), (1, 0)}
    export = _emitter()._emit_from_groups(
        vertices,
        [triangle for group in groups for triangle in group.triangles],
        groups,
        stored_surfaces=surfaces,
    )[0]
    assert export.refusal is None, export.metadata
    assert export.step_text.count("=CONICAL_SURFACE(") == 1


def test_two_sectors_that_only_touch_at_the_tip_stay_two_faces(monkeypatch) -> None:
    vertices, (first, base, second) = _cone_tip()
    quarter = SEGMENTS // 4
    sectors = [
        dataclasses.replace(half, triangles=half.triangles[:quarter])
        for half in (first, second)
    ]
    refined, _fitted, count = stored.refine_with_stored_surfaces(
        vertices, [*sectors, base], _read(monkeypatch, TIP), refine_face_groups, tol_mm=1e-3
    )
    assert count == 2
    assert {group.face_id for group in refined} == {0, 1, 2}


@pytest.mark.parametrize("order", list(itertools.permutations(range(4))))
def test_four_sectors_of_a_tip_are_one_face_in_any_order(monkeypatch, order) -> None:
    """The third sector can close the gap between the first two."""
    vertices, (first, base, second) = _cone_tip()
    wall, quarter = first.triangles + second.triangles, SEGMENTS // 4
    sectors = [
        dataclasses.replace(
            first,
            face_id=10 + place,
            triangles=wall[place * quarter : (place + 1) * quarter],
        )
        for place in order
    ]
    refined, fitted, count = stored.refine_with_stored_surfaces(
        vertices, [*sectors, base], _read(monkeypatch, TIP), refine_face_groups, tol_mm=1e-3
    )
    assert count == 4
    cone = next(group for group in refined if group.face_id != base.face_id)
    assert len(refined) == len(fitted) == 2
    assert sorted(cone.triangles) == sorted(wall)


def test_two_halves_of_a_cone_with_no_tip_stay_two_faces(monkeypatch) -> None:
    vertices, (wall, *ends) = _frustum(2.0, 2.5)
    halves = [
        dataclasses.replace(wall, face_id=face_id, triangles=triangles)
        for face_id, triangles in (
            (0, wall.triangles[:SEGMENTS]),
            (7, wall.triangles[SEGMENTS:]),
        )
    ]
    refined, _fitted, count = stored.refine_with_stored_surfaces(
        vertices, [*halves, *ends], _read(monkeypatch, WALL), refine_face_groups, tol_mm=1e-3
    )
    assert count == 2
    assert {group.face_id for group in refined} == {0, 1, 2, 7}


def _emit(tmp_path: Path, monkeypatch, *records, fails: bool = True, **options):
    """Emit a frustum whose wall the ladder leaves without a surface."""
    emitter = _emitter()
    vertices, groups = _frustum(2.0, 2.5)
    triangles = [triangle for group in groups for triangle in group.triangles]
    calls = []

    def refine(vertices, groups, **options):
        calls.append(len(groups))
        flat = [group for group in groups if group.face_id != 0 or not fails]
        refined, fitted = refine_face_groups(vertices, flat, **options)
        left = [group for group in groups if group not in flat]
        fitted.update({(group.face_id, group.component_id): None for group in left})
        return (*refined, *left), fitted

    monkeypatch.setattr(
        emitter, "export_mesh_with_faces", lambda _data: ({}, vertices, triangles, groups)
    )
    monkeypatch.setattr(emitter, "refine_face_groups", refine)
    monkeypatch.setattr(
        e5_planar, "_record_index", lambda _data: dict(enumerate(records))
    )
    part = tmp_path / "part.CATPart"
    part.write_bytes(b"\0" * 16)
    return emitter.emit_exact_step(part, **options)[0], calls


WALL = (e5_planar.CONE, _cone(math.atan2(1.0, 0.5), 2.0))


def test_a_refused_part_is_tried_again_with_its_stored_surface(
    tmp_path: Path, monkeypatch
) -> None:
    export, calls = _emit(tmp_path, monkeypatch, WALL)
    assert export.refusal is None, export.metadata
    assert export.metadata["first_refusal"] == "unfitted-faces"
    assert export.metadata["stored_surface_groups"] == 1
    assert calls == [3, 2]
    assert "CONICAL_SURFACE" in export.step_text


def test_a_stored_surface_that_does_not_fit_leaves_the_refusal(
    tmp_path: Path, monkeypatch
) -> None:
    export, _calls = _emit(tmp_path, monkeypatch, (e5_planar.CYLINDER, _cylinder(2.0)))
    assert export.refusal == "unfitted-faces"
    assert export.metadata["stored_surface_retry"] == "unfitted-faces"
    assert "first_refusal" not in export.metadata


def test_a_part_that_is_good_today_has_no_second_try(
    tmp_path: Path, monkeypatch
) -> None:
    # The ladder fits this wall as twelve planes, which #1217 repairs.
    export, calls = _emit(
        tmp_path, monkeypatch, WALL, fails=False, use_facet_repair=False
    )
    assert export.refusal is None
    assert calls == [3]
    assert "first_refusal" not in export.metadata


def test_records_that_cannot_be_read_do_not_touch_the_first_try(
    tmp_path: Path, monkeypatch
) -> None:
    def broken(_data):
        raise ValueError("a record that nobody expected")

    monkeypatch.setattr(_emitter(), "read_stored_surfaces", broken)
    export, calls = _emit(
        tmp_path, monkeypatch, WALL, fails=False, use_facet_repair=False
    )
    assert export.refusal is None
    assert calls == [3]


def _thread_patch() -> tuple[
    tuple[tuple[float, ...], ...], FaceGroup, DecodedBSplineSurface
]:
    """A twisted patch, z = x y / 10, and a face with its four corners."""
    corners = ((0.0, 0.0), (2.0, 0.0), (2.0, 1.0), (0.0, 1.0))
    vertices = tuple((x, y, 0.1 * x * y) for x, y in corners)
    net = tuple(
        tuple((2.0 * i / 3, j / 3, 0.1 * 2.0 * i * j / 9) for j in range(4))
        for i in range(4)
    )
    patch = DecodedBSplineSurface(
        u_degree=3,
        v_degree=3,
        control_points=net,
        u_knots=(0.0, 1.0),
        v_knots=(0.0, 1.0),
        u_multiplicities=(4, 4),
        v_multiplicities=(4, 4),
        weights=None,
        bbox=(0.0, 2.0, 0.0, 1.0, 0.0, 0.2),
        source_family="patch",
        source_offset=0,
    )
    return vertices, FaceGroup(0, 0, ((0, 1, 2), (0, 2, 3)), "record"), patch


def test_a_stored_patch_goes_before_a_cylinder_through_four_points() -> None:
    vertices, group, patch = _thread_patch()

    def ladder(vertices, groups, **options):
        return refine_face_groups(vertices, groups, **options)

    def entity(stored_surfaces, decoded):
        _groups, fitted, count = stored.refine_with_stored_surfaces(
            vertices,
            (group,),
            stored_surfaces,
            ladder,
            tol_mm=1e-3,
            decoded_surfaces=decoded,
            patches_first=True,
        )
        return fitted[(0, 0)].entity, count

    # The first try does not change: four points are on some cylinder.
    assert entity(None, (patch,)) == ("CYLINDRICAL_SURFACE", 0)
    assert entity((), (patch,)) == ("B_SPLINE_SURFACE_WITH_KNOTS", 1)
    assert entity((), ()) == ("CYLINDRICAL_SURFACE", 0)


@pytest.mark.parametrize(
    ("corners", "found"),
    [
        # The corners of a lid are on the trough, and its middle is 1.2 away.
        (((-1.9, 0.0), (1.7, 0.0), (1.9, 1.0), (-1.6, 1.0)), False),
        (((0.1, 0.0), (0.7, 0.0), (0.8, 1.0), (0.2, 1.0)), True),
    ],
)
def test_a_lid_over_a_trough_does_not_take_its_patch(
    corners: tuple[tuple[float, float], ...], found: bool
) -> None:
    _vertices, group, patch = _thread_patch()
    # z = x x, for x from -2 to 2.
    heights = (4.0, -4.0 / 3, -4.0 / 3, 4.0)
    trough = dataclasses.replace(
        patch,
        control_points=tuple(
            tuple((4.0 * i / 3 - 2.0, j / 3, height) for j in range(4))
            for i, height in enumerate(heights)
        ),
        bbox=(-2.0, 2.0, 0.0, 1.0, -4.0 / 3, 4.0),
    )
    vertices = tuple((x, y, x * x) for x, y in corners)
    match = stored._stored_patch(vertices, group, (trough,), 1e-3)
    assert (match is not None) is found


@pytest.mark.parametrize(
    ("raised", "found"),
    [
        # The inner points of the net: same border, another middle of the face.
        (lambda i, j: 0.3 if i in (1, 2) and j in (1, 2) else 0.0, False),
        # Two rows of the border: the shared edges differ too.
        (lambda i, j: 0.3 if i in (1, 2) else 0.0, False),
        # The same surface, stored twice.
        (lambda i, j: 0.0, True),
    ],
    ids=["inside", "edges", "same"],
)
def test_two_stored_patches_through_the_same_vertices(raised, found: bool) -> None:
    """Their order in the file must not say which one a face takes (#1238)."""
    vertices, group, patch = _thread_patch()
    other = dataclasses.replace(
        patch,
        control_points=tuple(
            tuple((x, y, z + raised(i, j)) for j, (x, y, z) in enumerate(row))
            for i, row in enumerate(patch.control_points)
        ),
        bbox=(0.0, 2.0, 0.0, 1.0, 0.0, 0.5),
        source_offset=1,
    )
    # A third one passes the vertices too, but the edges do not follow it.
    steep = dataclasses.replace(
        patch,
        control_points=tuple(
            tuple((x, y, z + 20.0 * (i in (1, 2))) for x, y, z in row)
            for i, row in enumerate(patch.control_points)
        ),
        bbox=(0.0, 2.0, 0.0, 1.0, 0.0, 20.2),
        source_offset=2,
    )
    for decoded in itertools.permutations((patch, other, steep)):
        if found:
            assert stored._stored_patch(vertices, group, decoded, 1e-3).params == (
                stored.sf._bspline_params(patch)
            )
            continue
        with pytest.raises(stored.TwoPatches):
            stored._stored_patch(vertices, group, decoded, 1e-3)


def _winding_strip(bulge: float) -> DecodedBSplineSurface:
    """Four turns around an axis, where the first scan ends on the wrong turn."""
    turns, spans = 4, 48
    net = []
    for i in range(spans + 3):
        angle = 2.0 * math.pi * turns * (i - 1) / spans
        net.append(
            tuple(
                (radius * math.cos(angle), radius * math.sin(angle), 0.3 * angle + rise)
                for radius, rise in ((4.0, 0.0), (4.5 + bulge, 0.4), (5.0, 0.0))
            )
        )
    return dataclasses.replace(
        _thread_patch()[2],
        u_degree=3,
        v_degree=2,
        control_points=tuple(net),
        u_knots=tuple(float(k) for k in range(spans + 1)),
        u_multiplicities=(4, *[1] * (spans - 1), 4),
        v_multiplicities=(3, 3),
        bbox=(-6.0, 6.0, -6.0, 6.0, -1.0, 10.0),
        source_offset=int(bulge > 0.0),
    )


def _strip_face(strip: DecodedBSplineSurface) -> tuple[tuple, FaceGroup]:
    vertices = tuple(
        stored.sf._decoded_evaluate(strip, u, v) for u in (21.3, 23.1) for v in (0.0, 1.0)
    )
    return vertices, FaceGroup(0, 0, ((0, 1, 3), (0, 3, 2)), "record")


def _first_scan(vertices, group, patches):
    return stored.sf.match_decoded_bspline_group(
        vertices, group, patches, tol_mm=1e-3, dense_budget=[0]
    )


def test_a_second_patch_that_only_the_dense_scan_finds() -> None:
    """The first scan can miss a strip that winds around an axis (#1238)."""
    one, other = _winding_strip(0.0), _winding_strip(0.1)
    vertices, group = _strip_face(one)
    assert _first_scan(vertices, group, (one,)) is None
    assert _first_scan(vertices, group, (other,)) is None
    assert stored._stored_patch(vertices, group, (one,), 1e-3) is not None
    for decoded in ((one, other), (other, one)):
        with pytest.raises(stored.TwoPatches):
            stored._stored_patch(vertices, group, decoded, 1e-3)


@pytest.mark.parametrize("order", list(itertools.permutations(range(3))))
def test_two_nearer_patches_do_not_hide_the_one_of_the_face(order) -> None:
    """The matcher gives its dense scan to the two nearest patches only (#1292)."""
    strip = _winding_strip(0.0)
    vertices, group = _strip_face(strip)

    def near(lift: float) -> DecodedBSplineSurface:
        """A patch with the four corners of the face, ``lift`` above them."""
        corners = [(x, y, z + lift) for x, y, z in vertices]
        return dataclasses.replace(
            _thread_patch()[2],
            u_degree=1,
            v_degree=1,
            control_points=((corners[0], corners[1]), (corners[2], corners[3])),
            u_multiplicities=(2, 2),
            v_multiplicities=(2, 2),
            bbox=strip.bbox,
        )

    patches = [strip, near(0.05), near(0.06)]
    decoded = tuple(patches[k] for k in order)
    assert stored.sf.match_decoded_bspline_group(vertices, group, decoded) is None
    found = stored._stored_patch(vertices, group, decoded, 1e-3)
    assert found is not None
    assert found.params == stored.sf._bspline_params(strip)


def test_three_vertices_take_no_stored_patch() -> None:
    vertices, _group, patch = _thread_patch()
    lifted = (*vertices[:2], (1.0, 0.5, 0.05))
    group = FaceGroup(0, 0, ((0, 1, 2),), "record")
    assert stored._stored_patch(lifted, group, (patch,), 1e-3) is None


def test_no_later_step_fills_a_face_with_two_stored_patches() -> None:
    """The circles of the file would give it a cylinder (#1238)."""
    top, group, patch = _thread_patch()
    other = dataclasses.replace(
        patch,
        control_points=tuple(
            tuple((x, y, z + 0.3 * (i in (1, 2))) for x, y, z in row)
            for i, row in enumerate(patch.control_points)
        ),
        bbox=(0.0, 2.0, 0.0, 1.0, 0.0, 0.5),
    )
    vertices = [*top, *((x, y, -1.0) for x, y, _z in top)]
    groups = [group, FaceGroup(1, 0, ((4, 6, 5), (4, 7, 6)), "record")]
    for i in range(4):
        j = (i + 1) % 4
        groups.append(FaceGroup(2 + i, 0, ((i, 4 + i, 4 + j), (i, 4 + j, j)), "record"))
    triangles = [triangle for one in groups for triangle in one.triangles]
    circles = tuple(
        IndexedCircle((50.0, 50.0, z), 3.0, FAMILY_CIRCLE, 0, 0) for z in (0.0, 9.0)
    )

    def emit(decoded):
        return _emitter()._emit_from_groups(
            vertices,
            triangles,
            groups,
            merge_cosurface=True,
            tol_mm=1e-3,
            header_name=None,
            shell_closure=True,
            decoded_surfaces=decoded,
            stored_surfaces=(),
            store_circle_index=circles,
            patches_first=True,
        )[0]

    assert "B_SPLINE_SURFACE" in emit((patch,)).step_text
    # A second component that a cap closes: that run keeps the patch too.
    n = len(vertices)
    square = ((20.0, 0.0), (22.0, 0.0), (22.0, 2.0), (20.0, 2.0))
    vertices += [(x, y, z) for z in (1.0, 0.0) for x, y in square]
    groups.append(FaceGroup(10, 1, ((n + 4, n + 6, n + 5), (n + 4, n + 7, n + 6)), "record"))
    for i in range(4):
        a, b = n + i, n + (i + 1) % 4
        groups.append(FaceGroup(11 + i, 1, ((a, a + 4, b + 4), (a, b + 4, b)), "record"))
    triangles = [triangle for one in groups for triangle in one.triangles]
    capped = emit((patch,))
    assert capped.metadata["rescue_dropped_components"]
    assert "B_SPLINE_SURFACE" in capped.step_text
    for decoded in ((patch, other), (other, patch)):
        assert emit(decoded).refusal == "unfitted-faces"


FIRST, SECOND, THIRD = (None, False, False), (("one",), False, False), (("one",), True, False)


@pytest.mark.parametrize(
    ("records", "refusals", "runs"),
    [
        (("one",), (None,), [FIRST]),
        # What the second run writes stays: the rules of the last one can spoil it.
        (("one",), ("unfitted-faces", None), [FIRST, SECOND]),
        (("one",), ("unfitted-faces", "edge-spline-exceeded", None), [FIRST, SECOND, THIRD]),
        (("one",), ("unfitted-faces", "other", "other"), [FIRST, SECOND, THIRD]),
        (("one",), ("other",), [FIRST]),
        # With no stored surface the second run would be the first one again.
        ((), ("unfitted-faces", None), [FIRST, ((), True, False)]),
    ],
)
@pytest.mark.parametrize("pieces", [0, 1])
def test_the_patches_go_first_only_after_the_second_run(
    tmp_path: Path, monkeypatch, records, refusals, runs, pieces: int
) -> None:
    emitter = _emitter()
    seen = []

    def emit(*_args, stored_surfaces=None, patches_first=False, repair_facets=False, **_options):
        assert exact_solid._KEEP_TANGENT_EDGES.get() is patches_first
        seen.append((stored_surfaces, patches_first, repair_facets))
        refusal = None if repair_facets else refusals[len(seen) - 1]
        export = emitter._refusal(refusal or "none", {"facet_pieces": pieces})
        return (export if refusal else dataclasses.replace(export, refusal=None)), []

    monkeypatch.setattr(emitter, "export_mesh_with_faces", lambda _data: ({}, [], [], []))
    monkeypatch.setattr(emitter, "decode_exact_surfaces", lambda *_a, **_k: (object(),))
    monkeypatch.setattr(emitter, "read_stored_surfaces", lambda *_a, **_k: records)
    monkeypatch.setattr(emitter, "_emit_from_groups", emit)
    part = tmp_path / "part.CATPart"
    part.write_bytes(b"\0" * 16)
    export = emitter.emit_exact_step(part)[0]
    if refusals[-1] is None and pieces:  # the facet repair repeats the run that wrote it
        runs = [*runs, (*runs[-1][:2], True)]
    assert seen == runs
    assert export.refusal == (refusals[0] if refusals[-1] else None)
    assert ("patches_first" in export.metadata) is (runs[-1][1] and not (pieces and not export.refusal))


def test_the_rule_of_the_tangent_edges_ends_with_its_block() -> None:
    with pytest.raises(TimeoutError), exact_solid.keep_tangent_edges():
        raise TimeoutError
    assert exact_solid._KEEP_TANGENT_EDGES.get() is False


def test_the_normal_of_a_patch_on_a_side_that_is_one_point() -> None:
    _vertices, _group, patch = _thread_patch()
    # A flat fan: its side u = 0 is one point, with noise across the fan.
    net = tuple(
        tuple((i / 3, i / 3 * j / 3, 0.1 * i / 3 + 1e-16 * j * (i == 0)) for j in range(4))
        for i in range(4)
    )
    fan = dataclasses.replace(patch, control_points=net, bbox=(0.0, 1.0, 0.0, 1.0, 0.0, 0.1))
    corners = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.1), (1.0, 1.0, 0.1))
    more = (*corners, (0.5, 0.25, 0.05))  # the matcher asks for four points
    face = FaceGroup(0, 0, ((0, 1, 3), (1, 2, 3), (2, 0, 3)), "record")
    surface = stored.sf.match_decoded_bspline_group(more, face, (fan,), tol_mm=1e-3)
    normal = stored._Patch(surface.params).normal(corners[0])
    length = math.hypot(0.1, 1.0)
    assert abs(abs(normal[0]) - 0.1 / length) < 1e-6
    assert abs(abs(normal[2]) - 1.0 / length) < 1e-6
    # A wide knot range only makes the derivatives short.
    wide = {**surface.params, "u_knots": (0.0, 1e9), "v_knots": (0.0, 1e9)}
    assert stored.surface_normal(wide, 5e8, 5e8) is not None


@pytest.mark.parametrize(
    ("record", "kept"),
    [(_cylinder(2.0), "decoded"), (_cylinder(2.5), "fitted")],
    ids=["stored", "another-size"],
)
def test_a_stored_surface_goes_before_a_fitted_arc(
    tmp_path: Path, monkeypatch, record: bytes, kept: str
) -> None:
    """A wall with an arc is exact today, and the file can have its surface (#1191)."""
    emitter = _emitter()
    vertices, groups = _frustum(2.0, 2.0)
    triangles = [triangle for group in groups for triangle in group.triangles]
    walls = []

    def refit(vertices, groups, fitted, **_options):
        walls.append({surface.provenance for surface in fitted.values()})
        return groups, fitted, {"walls": 1, "groups_replaced": 1, "pieces": 1}

    monkeypatch.setattr(
        emitter, "export_mesh_with_faces", lambda _data: ({}, vertices, triangles, groups)
    )
    monkeypatch.setattr(emitter, "refit_walls", refit)
    monkeypatch.setattr(
        e5_planar, "_record_index", lambda _data: {1: (e5_planar.CYLINDER, record)}
    )
    part = tmp_path / "part.CATPart"
    part.write_bytes(b"\0" * 16)
    export = emitter.emit_exact_step(part)[0]
    assert export.refusal is None, export.metadata
    assert len(walls) == 2  # the second try has the surfaces of the file
    assert ("decoded" in walls[1]) is (kept == "decoded")
    assert ("stored_surface_groups" in export.metadata) is (kept == "decoded")
    assert "first_refusal" not in export.metadata


def _bent_patch(low: float, high: float, lift: float = 0.0) -> DecodedBSplineSurface:
    """x = s, y = t + s (2 - s) / 10, z = s t / 10, for s and t between two limits."""
    _vertices, _group, patch = _thread_patch()
    side = [((3 - i) * low + i * high) / 3 for i in range(4)]
    # The control values of s * s, from the products of the three ends of each.
    ends = [[low] * (3 - i) + [high] * i for i in range(4)]
    square = [(a * b + a * c + b * c) / 3 for a, b, c in ends]
    return dataclasses.replace(
        patch,
        control_points=tuple(
            tuple(
                (s, t + 0.2 * s - 0.1 * ss, 0.1 * s * t + lift * (i in (1, 2) and j in (1, 2)))
                for j, t in enumerate(side)
            )
            for i, (s, ss) in enumerate(zip(side, square))
        ),
        bbox=(-9.0, 9.0, -9.0, 9.0, -9.0, 9.0),
    )


@pytest.mark.parametrize("turned", [False, True])
def test_a_patch_that_is_stored_trimmed_and_extended_is_one(turned: bool) -> None:
    """The middle of a chord can be past the side of the trimmed copy (#1238)."""
    vertices = tuple((s, t + 0.2 * s - 0.1 * s * s, 0.1 * s * t) for s, t in (
        (0.0, 0.0), (2.0, 0.0), (2.0, 2.0), (0.0, 2.0)
    ))
    group = FaceGroup(0, 0, ((0, 1, 2), (0, 2, 3)), "record")
    # The extended copy is the best one by a hair, so its points are the ones to
    # look for on the trimmed copy.
    trimmed = _bent_patch(0.0, 2.0)
    trimmed = dataclasses.replace(
        trimmed,
        control_points=tuple(
            tuple((x, y, z + 1e-5) for x, y, z in row) for row in trimmed.control_points
        ),
    )
    copies = (trimmed, _bent_patch(-1.0, 3.0))
    assert stored._stored_patch(vertices, group, copies[:: -1 if turned else 1], 1e-3)
    other = (trimmed, _bent_patch(0.0, 2.0, lift=0.3))
    with pytest.raises(stored.TwoPatches):
        stored._stored_patch(vertices, group, other[:: -1 if turned else 1], 1e-3)


def test_refine_with_stored_surfaces_never_calls_refine_twice_on_ladder_split(
    monkeypatch,
) -> None:
    """Reserving exact.keys() prevents component_id collisions when rest splits."""
    # Cylinder wall with (face_id=0, component_id=1) matches the stored cylinder.
    cyl_vertices, cyl_groups = _frustum(2.0, 2.0)
    kept_wall = dataclasses.replace(cyl_groups[0], face_id=0, component_id=1)

    # Sharp 90-degree 3-face corner with (face_id=0, component_id=0) in `rest`:
    # cannot fit a single analytic surface, so refine_face_groups splits it into
    # three record-subsplit components. Without min_component_id reservation,
    # it would assign component_id=1, 2, 3, colliding with kept_wall (0, 1).
    base = len(cyl_vertices)
    bent_vertices = [
        (10.0, 0.0, 0.0),  # 0: corner
        (12.0, 0.0, 0.0),  # 1: +x
        (12.0, 2.0, 0.0),  # 2: +x+y
        (10.0, 2.0, 0.0),  # 3: +y
        (10.0, 0.0, 2.0),  # 4: +z
        (12.0, 0.0, 2.0),  # 5: +x+z
        (10.0, 2.0, 2.0),  # 6: +y+z
        (11.0, 1.0, 0.0),  # 7: xy center
        (11.0, 0.0, 1.0),  # 8: xz center
        (10.0, 1.0, 1.0),  # 9: yz center
    ]
    vertices = [*cyl_vertices, *bent_vertices]
    bent_group = FaceGroup(
        face_id=0,
        component_id=0,
        triangles=(
            # xy face (z=0)
            (base + 0, base + 1, base + 7),
            (base + 1, base + 2, base + 7),
            (base + 2, base + 3, base + 7),
            (base + 3, base + 0, base + 7),
            # xz face (y=0)
            (base + 0, base + 4, base + 8),
            (base + 4, base + 5, base + 8),
            (base + 5, base + 1, base + 8),
            (base + 1, base + 0, base + 8),
            # yz face (x=10)
            (base + 0, base + 3, base + 9),
            (base + 3, base + 6, base + 9),
            (base + 6, base + 4, base + 9),
            (base + 4, base + 0, base + 9),
        ),
        provenance="record",
    )
    groups = [bent_group, kept_wall]
    surfaces = _read(monkeypatch, (e5_planar.CYLINDER, _cylinder(2.0)))

    calls = 0

    def counting_refine(verts, grps, **options):
        nonlocal calls
        calls += 1
        return refine_face_groups(verts, grps, **options)

    refined, fitted, count = stored.refine_with_stored_surfaces(
        vertices, groups, surfaces, counting_refine, tol_mm=1e-3
    )
    assert calls == 1
    assert count == 1
    assert (0, 1) in fitted
    assert fitted[(0, 1)].provenance == "decoded"
    split_ids = [
        group.component_id
        for group in refined
        if group.face_id == 0 and group.component_id != 1
    ]
    assert len(split_ids) == 3
    assert all(isinstance(cid, int) and cid >= 2 for cid in split_ids)


def test_refine_with_stored_surfaces_forwards_cached_fits_for_unchanged_groups(
    monkeypatch,
) -> None:
    """cached_fits reuses Pass 1 analytic fits for unchanged groups and re-fits changed ones."""
    vertices, groups = _frustum(2.0, 2.0)
    surfaces = _read(monkeypatch, (e5_planar.CYLINDER, _cylinder(2.0)))
    # Pass 1 fit for cap group (1, 0) with exact matching triangles; group (2, 0) has stale triangles.
    pass1_refined, pass1_fitted = refine_face_groups(vertices, groups, tol_mm=1e-3)
    assert pass1_fitted[(1, 0)] is not None
    assert pass1_fitted[(2, 0)] is not None
    cap1 = next(g for g in pass1_refined if (g.face_id, g.component_id) == (1, 0))
    cached_fits = {
        (1, 0): (cap1.triangles, pass1_fitted[(1, 0)]),
        (2, 0): ((), pass1_fitted[(2, 0)]),  # mismatched triangles -> must re-fit
    }

    seen_prior: list[dict[tuple[object, object], object] | None] = []

    def recording_refine(verts, grps, **options):
        seen_prior.append(options.get("prior_fits"))
        return refine_face_groups(verts, grps, **options)

    _refined, fitted, count = stored.refine_with_stored_surfaces(
        vertices,
        groups,
        surfaces,
        recording_refine,
        tol_mm=1e-3,
        cached_fits=cached_fits,
    )
    assert count == 1
    assert len(seen_prior) == 1
    assert set(seen_prior[0].keys()) == {(1, 0)}
    assert fitted[(1, 0)] is pass1_fitted[(1, 0)]
    assert fitted[(2, 0)] is not None


def _saddle_and_neighbor_groups():
    """Two edge-adjacent groups: (1, 0) is a wavy freeform patch, (2, 0) is a planar neighbor."""
    vertices: list[tuple[float, float, float]] = []
    rows, cols = 6, 6
    for i in range(rows):
        u = float(i)
        for j in range(cols):
            v = float(j)
            z = 0.0 if i == 0 else (1.5 * math.sin(0.9 * u) * math.cos(0.9 * v) + 0.3 * u)
            vertices.append((u, v, z))
    freeform_tris = []
    for i in range(rows - 1):
        for j in range(cols - 1):
            a = i * cols + j
            b = a + 1
            c = a + cols + 1
            d = a + cols
            freeform_tris.append((a, b, c))
            freeform_tris.append((a, c, d))
    # Adjacent planar strip sharing edge (0, 0)-(0, 1)-...-(0, cols-1) at u=0, z=0.
    base = len(vertices)
    for j in range(cols):
        vertices.append((-2.0, float(j), 0.0))
    neighbor_tris = []
    for j in range(cols - 1):
        a = j
        b = j + 1
        c = base + j + 1
        d = base + j
        neighbor_tris.append((a, b, c))
        neighbor_tris.append((a, c, d))
    freeform_group = FaceGroup(
        face_id=1, component_id=0, triangles=tuple(freeform_tris), provenance="record"
    )
    neighbor_group = FaceGroup(
        face_id=2, component_id=0, triangles=tuple(neighbor_tris), provenance="record"
    )
    return vertices, (freeform_group, neighbor_group)


def _minimal_bspline_surface() -> object:
    from catpart.brep.exact_types import FaceSurface

    return FaceSurface(
        entity="B_SPLINE_SURFACE_WITH_KNOTS",
        params={
            "u_degree": 1,
            "v_degree": 1,
            "control_points": (
                ((0.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
                ((1.0, 0.0, 0.0), (1.0, 1.0, 0.0)),
            ),
            "u_multiplicities": (2, 2),
            "v_multiplicities": (2, 2),
            "u_knots": (0.0, 1.0),
            "v_knots": (0.0, 1.0),
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )


def test_negative_cache_skips_analytic_ladder_when_unchanged(monkeypatch) -> None:
    """Unchanged negative cached_fits entry skips plane, cylinder, cone, sphere, and torus fits."""
    from catpart.brep import surface_fit as sf

    vertices, (freeform_group, neighbor_group) = _saddle_and_neighbor_groups()
    pass1_plane = sf.fit_plane_group(vertices, neighbor_group, tol_mm=1e-3)
    assert pass1_plane is not None and pass1_plane.entity == "PLANE"

    cached_fits = {
        (1, 0): (freeform_group.triangles, None),
        (2, 0): (neighbor_group.triangles, pass1_plane),
    }

    calls = {"plane": 0, "cylinder": 0, "cone": 0, "sphere": 0, "torus": 0}
    monkeypatch.setattr(
        sf, "fit_plane_group", lambda *a, **kw: calls.__setitem__("plane", calls["plane"] + 1)
    )
    monkeypatch.setattr(
        sf, "fit_cylinder_group", lambda *a, **kw: calls.__setitem__("cylinder", calls["cylinder"] + 1)
    )
    monkeypatch.setattr(
        sf, "fit_cone_group", lambda *a, **kw: calls.__setitem__("cone", calls["cone"] + 1)
    )
    monkeypatch.setattr(
        sf, "fit_sphere_group", lambda *a, **kw: calls.__setitem__("sphere", calls["sphere"] + 1)
    )
    monkeypatch.setattr(
        sf, "fit_torus_group", lambda *a, **kw: calls.__setitem__("torus", calls["torus"] + 1)
    )
    # Stored surface matches neighbor with the SAME plane normal -> no new neighbor axis.
    monkeypatch.setattr(
        stored,
        "match_stored_surface",
        lambda _v, g, _s, tol_mm: pass1_plane if (g.face_id, g.component_id) == (2, 0) else None,
    )

    _refined, fitted, count = stored.refine_with_stored_surfaces(
        vertices,
        (freeform_group, neighbor_group),
        (object(),),
        refine_face_groups,
        tol_mm=1e-3,
        rule1_only=True,
        cached_fits=cached_fits,
    )
    assert count == 1
    assert fitted[(1, 0)] is None
    assert calls == {"plane": 0, "cylinder": 0, "cone": 0, "sphere": 0, "torus": 0}


def test_negative_cache_invalidated_when_adjacent_stored_surface_adds_new_axis(
    monkeypatch,
) -> None:
    """Matching an adjacent group with a new axis-bearing surface invalidates negative cache."""
    from catpart.brep import surface_fit as sf
    from catpart.brep.exact_types import FaceSurface

    vertices, (freeform_group, neighbor_group) = _saddle_and_neighbor_groups()
    new_axis_surface = FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    # In Pass 1, both groups were unfitted (no neighbor axis on (2, 0)).
    cached_fits = {
        (1, 0): (freeform_group.triangles, None),
        (2, 0): (neighbor_group.triangles, None),
    }

    curved_calls = 0
    orig_curved = sf._fit_curved_ladder

    def spy_curved(*args, **kwargs):
        nonlocal curved_calls
        curved_calls += 1
        return orig_curved(*args, **kwargs)

    seen_prior: list[object] = []

    def recording_refine(verts, grps, **options):
        seen_prior.append(options.get("prior_fits"))
        return refine_face_groups(verts, grps, **options)

    monkeypatch.setattr(sf, "_fit_curved_ladder", spy_curved)
    monkeypatch.setattr(
        stored,
        "match_stored_surface",
        lambda _v, g, _s, tol_mm: new_axis_surface if (g.face_id, g.component_id) == (2, 0) else None,
    )

    _refined, fitted, count = stored.refine_with_stored_surfaces(
        vertices,
        (freeform_group, neighbor_group),
        (object(),),
        recording_refine,
        tol_mm=1e-3,
        cached_fits=cached_fits,
    )
    assert count == 1
    assert seen_prior == [None]
    assert curved_calls >= 1
    assert fitted[(2, 0)] is new_axis_surface


def test_negative_cache_preserved_when_patches_first_matches_non_axis_bspline(
    monkeypatch,
) -> None:
    """A stored B-spline patch on an adjacent group adds no axis and keeps negative cache valid."""
    from catpart.brep import surface_fit as sf

    vertices, (freeform_group, neighbor_group) = _saddle_and_neighbor_groups()
    bspline_surface = _minimal_bspline_surface()
    cached_fits = {
        (1, 0): (freeform_group.triangles, None),
        (2, 0): (neighbor_group.triangles, None),
    }

    curved_calls = 0

    def spy_curved(*_a, **_kw):
        nonlocal curved_calls
        curved_calls += 1
        return None

    monkeypatch.setattr(sf, "_fit_curved_ladder", spy_curved)
    monkeypatch.setattr(stored, "match_stored_surface", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        stored,
        "_stored_patch",
        lambda _v, g, _d, _t: bspline_surface if (g.face_id, g.component_id) == (2, 0) else None,
    )

    seen_prior: list[object] = []

    def recording_refine(verts, grps, **options):
        seen_prior.append(options.get("prior_fits"))
        return refine_face_groups(verts, grps, **options)

    _refined, fitted, count = stored.refine_with_stored_surfaces(
        vertices,
        (freeform_group, neighbor_group),
        (object(),),
        recording_refine,
        tol_mm=1e-3,
        patches_first=True,
        decoded_surfaces=(object(),),
        cached_fits=cached_fits,
    )
    assert count == 1
    assert seen_prior == [{(1, 0): None}]
    assert curved_calls == 0
    assert fitted[(2, 0)] is bspline_surface


def _two_bands():
    """A closed cylinder of radius 2 with its wall cut by a wavy ring."""
    heights = (
        [0.0] * SEGMENTS,
        [1.0 + 0.4 * math.sin(4.0 * math.pi * k / SEGMENTS) for k in range(SEGMENTS)],
        [2.0] * SEGMENTS,
    )
    vertices = [
        (
            2.0 * math.cos(2.0 * math.pi * step / SEGMENTS),
            2.0 * math.sin(2.0 * math.pi * step / SEGMENTS),
            ring[step],
        )
        for ring in heights
        for step in range(SEGMENTS)
    ]
    bands = []
    for low in (0, SEGMENTS):
        band = []
        for a in range(SEGMENTS):
            b = (a + 1) % SEGMENTS
            band += [
                (low + a, low + b, low + SEGMENTS + b),
                (low + a, low + SEGMENTS + b, low + SEGMENTS + a),
            ]
        bands.append(band)
    base = [(0, step + 1, step) for step in range(1, SEGMENTS - 1)]
    lid = [tuple(2 * SEGMENTS + i for i in (a, c, b)) for a, b, c in base]
    return vertices, [
        FaceGroup(
            face_id=number, component_id=0, triangles=tuple(face), provenance="record"
        )
        for number, face in enumerate((*bands, base, lid))
    ]


def test_the_two_faces_of_one_stored_cylinder_can_be_one(monkeypatch) -> None:
    vertices, groups = _two_bands()
    surfaces = _read(monkeypatch, (e5_planar.CYLINDER, _cylinder(2.0)))
    options = {
        "vertices": vertices,
        "triangles": [t for group in groups for t in group.triangles],
        "groups": groups,
        "stored_surfaces": surfaces,
    }
    apart = _emitter()._emit_from_groups(**options)[0]
    assert apart.refusal is not None
    assert apart.metadata["same_cylinder_faces"] == 1
    one = _emitter()._emit_from_groups(**options, join_cylinders=True)[0]
    assert one.refusal is None, one.metadata
    assert one.step_text.count("=CYLINDRICAL_SURFACE(") == 1


def _halves(radius: float = 2.0, **change):
    """The two bands with a stored cylinder each, the second with ``change``."""
    vertices, groups = _two_bands()
    first = FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": ORIGIN, "axis": UP, "radius": radius},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
        curve_confirmed=True,
    )
    second = dataclasses.replace(
        first, **{"params": {**first.params, "origin": (0.0, 0.0, 7.0)}, **change}
    )
    return groups[:2], {(0, 0): first, (1, 0): second}


def test_one_cylinder_with_two_origins_is_one_face() -> None:
    groups, fitted = _halves(max_mm=5e-4, rms_mm=2e-4)
    joined, fits, count = stored.join_same_cylinders(groups, fitted)
    assert count == 1
    assert [len(group.triangles) for group in joined] == [4 * SEGMENTS]
    assert set(fits) == {(0, 0)}
    assert set(fitted) == {(0, 0), (1, 0)}  # the caller's map stays
    assert (fits[(0, 0)].max_mm, fits[(0, 0)].rms_mm) == (5e-4, 2e-4)  # the worse one


def test_faces_of_one_cylinder_with_two_colours_stay_two_faces() -> None:
    groups, fitted = _halves()
    groups = [groups[0], dataclasses.replace(groups[1], rgb=(255, 0, 0))]
    assert stored.join_same_cylinders(groups, fitted) == (tuple(groups), fitted, 0)


@pytest.mark.parametrize(
    "change",
    [
        {"params": {"origin": (1e-4, 0.0, 0.0), "axis": UP, "radius": 2.0}},
        {"params": {"origin": ORIGIN, "axis": UP, "radius": 2.0001}},
        {"params": {"origin": ORIGIN, "axis": (0.0, 1e-4, 1.0), "radius": 2.0}},
        {"same_sense": False},
        {"curve_confirmed": False},
    ],
    ids=["axis moved", "radius", "axis turned", "sense", "fitted"],
)
def test_two_cylinders_that_differ_stay_two_faces(change: dict) -> None:
    groups, fitted = _halves(**change)
    assert stored.join_same_cylinders(groups, fitted) == (tuple(groups), fitted, 0)


def test_a_part_refused_on_such_an_edge_gets_a_last_try(
    tmp_path: Path, monkeypatch
) -> None:
    emitter = _emitter()
    vertices, groups = _two_bands()
    triangles = [t for group in groups for t in group.triangles]

    def refine(vertices, groups, **options):
        # The ladder leaves the bands; their surface comes from the file.
        flat = [group for group in groups if group.face_id > 1]
        refined, fitted = refine_face_groups(vertices, flat, **options)
        left = [group for group in groups if group not in flat]
        fitted.update({(group.face_id, group.component_id): None for group in left})
        return (*refined, *left), fitted

    monkeypatch.setattr(
        emitter, "export_mesh_with_faces", lambda _data: ({}, vertices, triangles, groups)
    )
    monkeypatch.setattr(emitter, "refine_face_groups", refine)
    monkeypatch.setattr(
        e5_planar,
        "_record_index",
        lambda _data: {0: (e5_planar.CYLINDER, _cylinder(2.0))},
    )
    part = tmp_path / "part.CATPart"
    part.write_bytes(b"\0" * 16)
    export = emitter.emit_exact_step(part)[0]
    assert export.refusal is None, export.metadata
    assert export.metadata["first_refusal"] == "unfitted-faces"
    assert export.metadata["same_cylinder_faces"] == 1

    # A road after the retries that writes the part keeps it: the joined try
    # is not run, so it cannot change that output or delay it.
    stored_solid = dataclasses.replace(export, metadata={})
    monkeypatch.setattr(emitter, "framed_solid_step", lambda *_args: stored_solid)
    asked: list[bool] = []
    emit_from_groups = emitter._emit_from_groups

    def spy(**options):
        asked.append(options.get("join_cylinders", False))
        return emit_from_groups(**options)

    monkeypatch.setattr(emitter, "_emit_from_groups", spy)
    written = emitter.emit_exact_step(part)[0]
    assert written.metadata["road"] == "framed_solids"
    assert asked and not any(asked)

    # A joined try that is refused leaves the result of the tries before it.
    monkeypatch.setattr(emitter, "framed_solid_step", lambda *_args: emitter._refusal("none"))

    def refuse_joined(**options):
        if options.get("join_cylinders"):
            return emitter._refusal("joined-refused"), []
        return emit_from_groups(**options)

    monkeypatch.setattr(emitter, "_emit_from_groups", refuse_joined)
    kept = emitter.emit_exact_step(part)[0]
    assert kept.refusal == "unfitted-faces"
