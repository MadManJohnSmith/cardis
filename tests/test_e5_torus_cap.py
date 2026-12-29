"""A face that names a class-0xcc torus itself (#1197).

The fixture is a bolt with the layout measured on NewScrew. Its head is two
caps of a spindle torus, whose tube crosses the axis at the pole.
"""

from __future__ import annotations

import math
import struct
from pathlib import Path

import fixtures_gen as gen
import pytest

from catpart.fitness.runner import L2_PASS, _score_export
from catpart.geometry import build_export, e5_planar
from catpart.geometry.mesh import signed_volume


def _part(**changes: float) -> bytes:
    return gen.build_catpart(
        header_dword=0x0000_0100,
        payload=gen._e5_torus_cap_payload(**changes),
        pad_before_table=0x600,
    )


def _head(body: e5_planar.PlanarBodyMesh) -> list[e5_planar.Vec3]:
    return [point for point in body.vertices if point[2] > gen.E5_CAP_LENGTH + 1e-9]


def test_the_head_is_on_the_torus() -> None:
    body = e5_planar.decode(_part())

    assert body is not None
    assert len(body.face_ids) == 6
    head = _head(body)
    # Three rows of 24 points between the rim and the pole, and the pole.
    assert len(head) == 3 * 24 + 1
    centre = gen.E5_CAP_LENGTH + gen.E5_CAP_MINOR * math.sin(gen.E5_CAP_RIM_PHI)
    for x, y, z in head:
        from_tube = math.hypot(math.hypot(x, y) - gen.E5_CAP_MAJOR, z - centre)
        assert from_tube == pytest.approx(gen.E5_CAP_MINOR, abs=1e-9)
    top = -gen.E5_CAP_MINOR * math.sin(gen.E5_CAP_POLE_PHI)
    assert max(z for _x, _y, z in head) == pytest.approx(centre + top, abs=1e-9)


def test_the_volume_is_the_one_of_the_solid() -> None:
    body = e5_planar.decode(_part())
    assert body is not None

    def prism(radius: float) -> float:
        """The area of the 24-gon that stands for a circle."""
        return 12.0 * radius**2 * math.sin(math.pi / 12.0)

    rows = 4
    start, end = gen.E5_CAP_RIM_PHI, gen.E5_CAP_POLE_PHI
    rings = []
    for row in range(rows + 1):
        phi = start + (end - start) * row / rows
        rings.append(
            (
                gen.E5_CAP_MAJOR + gen.E5_CAP_MINOR * math.cos(phi),
                -gen.E5_CAP_MINOR * math.sin(phi),
            )
        )
    # Each row is a frustum of 24-gons: no diagonal leaves its flat quad.
    expected = prism(gen.E5_CAP_SHAFT) * gen.E5_CAP_LENGTH + sum(
        (upper[1] - lower[1])
        / 3.0
        * (
            prism(lower[0])
            + prism(upper[0])
            + math.sqrt(prism(lower[0]) * prism(upper[0]))
        )
        for lower, upper in zip(rings, rings[1:], strict=False)
    )
    volume = signed_volume(body.vertices, list(body.triangles), precise=True)
    assert volume == pytest.approx(expected, rel=1e-9)


def test_the_part_passes_the_l2_gate(tmp_path: Path) -> None:
    part = tmp_path / "bolt.CATPart"
    part.write_bytes(_part())
    summary = build_export(part, tmp_path / "bolt.ply")

    assert _score_export(summary)["status"] == L2_PASS
    assert summary["mesh"]["closed"] and summary["mesh"]["manifold"]


@pytest.mark.parametrize("shift", [1e-3, 1.0])
def test_a_rim_that_leaves_the_torus_fails_closed(shift: float) -> None:
    assert e5_planar.decode(_part(rim_shift=shift)) is None


def test_a_loop_that_is_not_a_cap_fails_closed() -> None:
    """A quad patch of the same torus has no measured reading here."""
    torus = next(
        payload
        for record_class, payload in _records().values()
        if record_class == e5_planar.TORUS
    )
    basis = e5_planar._torus_basis(torus)
    assert basis is not None
    corners = [
        e5_planar._torus_point(basis, u, v)
        for u, v in ((0.0, 60.0), (0.5, 60.0), (0.5, 66.0), (0.0, 66.0))
    ]
    edges = tuple(
        e5_planar._Edge(
            v0=index,
            v1=(index + 1) % 4,
            p0=corners[index],
            p1=corners[(index + 1) % 4],
            edge_id=10 + index,
        )
        for index in range(4)
    )
    loop = e5_planar._Face(face_id=1, edges=edges)
    coordinates = dict(enumerate(corners))
    assert e5_planar._triangulate_torus_cap(1, torus, loop, coordinates) is None


@pytest.mark.parametrize("turns", [-1, 1])
def test_meridians_that_go_the_long_way_round_fail_closed(turns: int) -> None:
    """The pole is the same, and the shell would close with another shape."""
    assert e5_planar.decode(_part(pole_turns=turns)) is None


def _cap(
    pole: float = gen.E5_CAP_POLE_PHI,
    tilt: float = 0.0,
    turn: float = 0.0,
    scale: float = 1.0,
    rim_turn: float = math.pi,
    radii: tuple[float, float] | None = None,
    path: tuple[float, ...] = (0.5,),
    rim_steps: tuple[int, ...] = tuple(range(1, 24)),
    dip: float = 0.0,
) -> object:
    """The triangles of a cap whose parts can be moved.

    ``pole`` is the tube angle where both meridians end. ``tilt`` moves the
    middle point of the second one along the tube, ``turn`` moves it around
    the axis and ``scale`` multiplies it. ``rim_turn`` is the length of the
    rim, and ``radii`` the ones that the record gives. ``path`` says how far
    to the pole each inner point of the meridians is, ``rim_steps`` where the
    inner points of the rim are, of 24, and ``dip`` moves them along the tube.
    """
    frame = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
    major, minor = gen.E5_CAP_MAJOR, gen.E5_CAP_MINOR
    payload = b"\x80" + struct.pack(
        "<25d", 0.0, 0.0, 0.0, *frame, *(radii or (major, minor)), *[0.0] * 11
    )

    def at(theta: float, phi: float) -> e5_planar.Vec3:
        ring = major + minor * math.cos(phi)
        return ring * math.cos(theta), ring * math.sin(theta), minor * math.sin(phi)

    rim = gen.E5_CAP_RIM_PHI
    along = [rim + (pole - rim) * share for share in path]
    corners = {0: at(0.0, rim), 1: at(rim_turn, rim), 2: at(0.0, pole)}
    arc = tuple(at(rim_turn * step / 24, rim + dip) for step in rim_steps)
    moved = tuple(
        tuple(value * scale for value in at(rim_turn + turn, phi + tilt)) for phi in along
    )
    back = tuple(at(0.0, phi) for phi in reversed(along))
    edges = (
        e5_planar._Edge(0, 1, corners[0], corners[1], arc, 10),
        e5_planar._Edge(1, 2, corners[1], corners[2], moved, 11),
        e5_planar._Edge(2, 0, corners[2], corners[0], back, 12),
    )
    loop = e5_planar._Face(face_id=1, edges=edges)
    return e5_planar._triangulate_torus_cap(1, payload, loop, corners)


@pytest.mark.parametrize("rim_turn", [math.pi, -math.pi, 1.5 * math.pi])
def test_a_cap_of_up_to_one_turn_is_read(rim_turn: float) -> None:
    assert _cap(rim_turn=rim_turn) is not None


@pytest.mark.parametrize(
    "change", [{"path": (0.3, 0.6)}, {"rim_steps": (6, 12, 18)}], ids=lambda c: "-".join(c)
)
def test_a_cap_with_other_steps_is_read(change: dict) -> None:
    assert _cap(**change) is not None


@pytest.mark.parametrize(
    "change",
    [
        {"pole": gen.E5_CAP_POLE_PHI + 0.1},
        {"tilt": 0.05},
        {"turn": 0.05},
        {"scale": math.nan},
        {"rim_turn": 3.0 * math.pi},
        # Another tube, and a ring torus, which has no pole.
        {"radii": (gen.E5_CAP_MAJOR, gen.E5_CAP_MINOR + 0.1)},
        {"radii": (gen.E5_CAP_MINOR, gen.E5_CAP_MAJOR)},
        # Both meridians come back before they reach the pole.
        {"path": (0.6, 0.3)},
        # The rim comes back, leaves its parallel, or has no inner point.
        {"rim_steps": (1, 2, 3, 4, 5, 4, 3, *range(4, 24))},
        {"dip": 0.05},
        {"rim_steps": ()},
    ],
    ids=lambda change: "-".join(change),
)
def test_a_cap_that_leaves_its_torus_fails_closed(change: dict) -> None:
    assert _cap(**change) is None


@pytest.mark.parametrize("radius", [1e-308, 5e-324])
def test_a_radius_near_zero_gives_no_points(radius: float) -> None:
    """The number of segments is infinite, and nothing may raise."""
    frame = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    plane = b"\x80" + struct.pack("<15d", *[0.0] * 3, *frame, *[1.0] * 6)
    torus = b"\x80" + struct.pack(
        "<25d", *[0.0] * 3, *frame, 0.0, 0.0, 1.0, 1.0, radius, *[0.0] * 11
    )
    arc = b"\x81\x81" + struct.pack("<7d", 0.0, 0.0, 0.0, radius, 0.0, 1.0, 1.0)
    form = b"\x81\x82" + struct.pack("<6d", 0.0, 0.0, 0.0, 1.0, 0.0, 1.0)
    records = {
        1: (e5_planar.PLANE, plane),
        2: (e5_planar.TORUS, torus),
        3: (e5_planar.ARC_PCURVE, arc),
        4: (e5_planar.PCURVE, form),
    }
    assert e5_planar._plane_basis(plane) is not None
    assert e5_planar._torus_basis(torus) is not None
    assert e5_planar._arc97_points(records, 3, 0.0, 1.0) is None
    values = {4: 0.0}, {4: 1.0}
    assert e5_planar._torus_edge_points(records, [4], *values) is None


def _records() -> dict[int, tuple[int, bytes]]:
    records = e5_planar._record_index(_part())
    assert records is not None
    return records
