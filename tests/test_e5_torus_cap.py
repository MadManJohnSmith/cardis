"""A face that names a class-0xcc torus itself (#1197).

The fixture is a bolt with the layout measured on NewScrew. Its head is two
caps of a spindle torus, whose tube crosses the axis at the pole.
"""

from __future__ import annotations

import math
from pathlib import Path

import fixtures_gen as gen
import pytest

from catpart.fitness.runner import L2_PASS, _score_export
from catpart.geometry import build_export, e5_planar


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
    volume = e5_planar._signed_volume(body.vertices, list(body.triangles))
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


def _cap(
    pole_phi: float = gen.E5_CAP_POLE_PHI, tilt: float = 0.0, row: float = 1.0
) -> object:
    """The triangles of a half cap with one meridian that can be moved.

    ``pole_phi`` moves the end of both meridians, ``tilt`` the middle point
    of the second one along the tube, and ``row`` scales its distance.
    """
    torus = next(
        payload
        for record_class, payload in _records().values()
        if record_class == e5_planar.TORUS
    )
    basis = e5_planar._torus_basis(torus)
    assert basis is not None

    def at(theta: float, phi: float) -> e5_planar.Vec3:
        point = e5_planar._torus_point(
            basis, theta * gen.E5_CAP_MAJOR, phi * gen.E5_CAP_MINOR
        )
        assert point is not None
        return point

    rim, middle = gen.E5_CAP_RIM_PHI, (gen.E5_CAP_RIM_PHI + pole_phi) / 2.0
    corners = {0: at(0.0, rim), 1: at(math.pi, rim), 2: at(0.0, pole_phi)}
    moved = tuple(value * row for value in at(math.pi, middle + tilt))
    edges = (
        e5_planar._Edge(0, 1, corners[0], corners[1], (at(math.pi / 2, rim),), 10),
        e5_planar._Edge(1, 2, corners[1], corners[2], (moved,), 11),
        e5_planar._Edge(2, 0, corners[2], corners[0], (at(0.0, middle),), 12),
    )
    loop = e5_planar._Face(face_id=1, edges=edges)
    return e5_planar._triangulate_torus_cap(1, torus, loop, corners)


def test_a_cap_needs_its_pole_and_two_level_meridians() -> None:
    assert _cap() is not None
    assert _cap(pole_phi=gen.E5_CAP_POLE_PHI + 0.1) is None
    assert _cap(tilt=0.05) is None
    assert _cap(row=math.nan) is None


def _records() -> dict[int, tuple[int, bytes]]:
    records = e5_planar._record_index(_part())
    assert records is not None
    return records
