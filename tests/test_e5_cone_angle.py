"""The angle words of E5 cones and ellipses (#1214, dyn-909).

A cone record stores the angle between its wall and the plane across the axis,
and an ellipse stores the tilt of its first axis. At 45 degrees, and at a tilt
of 0 or pi, the other readings give the same points.
"""

from __future__ import annotations

import math
import struct
import subprocess
from pathlib import Path

import pytest

from catpart.geometry import build_export, e5_planar
from catpart.geometry.mesh import signed_volume
from test_e5_planar import _cone_frustum_part, _plane121_payload, _refs
from test_port_fidelity import fidelity


@pytest.mark.parametrize("height", [0.5, 2.0, 6.0])
def test_a_cone_wall_of_any_angle_has_the_volume_of_the_frustum(
    tmp_path: Path, height: float
) -> None:
    part = tmp_path / "frustum.CATPart"
    part.write_bytes(_cone_frustum_part(height))

    body = e5_planar.decode(part.read_bytes())
    assert body is not None
    assert max(point[2] for point in body.vertices) == pytest.approx(height)
    # Two circles of 24 points, of radius 1 and 3, joined by flat quads.
    area = 12.0 * math.sin(math.pi / 12.0)
    expected = height / 3.0 * area * (1.0 + 3.0 + 9.0)
    volume = signed_volume(body.vertices, list(body.triangles), precise=True)
    assert volume == pytest.approx(expected, rel=1e-9)

    build_export(part, tmp_path / "python.ply")
    subprocess.run(
        [fidelity.build_port_bin(), "export", part, tmp_path / "port.ply"],
        check=True,
        capture_output=True,
    )
    assert (tmp_path / "port.ply").read_bytes() == (
        tmp_path / "python.ply"
    ).read_bytes()


def _ellipse(tilt: float, start: float, end: float) -> bytes:
    return (
        _refs((10,))
        + struct.pack("<2d2I", 50.0, -40.0, 1, 1)
        + struct.pack("<6d", 30.0, 20.0, tilt, start, end, 1.0)
    )


def test_the_ellipse_angle_turns_its_axes() -> None:
    scale = math.hypot(30.0, 20.0)
    turn = 2.0 * math.pi * scale
    plane = (e5_planar.PLANE, _plane121_payload())
    evaluated = e5_planar._ellipse98_points(
        _ellipse(math.pi / 2.0, 0.0, turn), 10, plane, 0.0, turn / 4.0
    )

    assert evaluated is not None
    # The long axis is along v now, and the short one along -u.
    assert evaluated[0][0] == pytest.approx((50.0, -10.0, 0.0))
    assert evaluated[0][-1] == pytest.approx((30.0, -40.0, 0.0))


@pytest.mark.parametrize(
    ("start", "end", "reads"),
    [(0.0, 1.0, True), (0.25, 0.75, True), (0.5, 0.5, False), (0.0, 1.1, False)],
)
def test_an_ellipse_can_be_a_part_of_the_turn(
    start: float, end: float, reads: bool
) -> None:
    turn = 2.0 * math.pi * math.hypot(30.0, 20.0)
    ellipse = e5_planar._ellipse98(_ellipse(0.0, start * turn, end * turn))

    assert (ellipse is not None) == reads
