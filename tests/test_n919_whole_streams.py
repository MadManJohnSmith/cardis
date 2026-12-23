"""#1233: the writer reads the rebuilt streams, and finds the near side of a long tube."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest
from test_n476_bspline_nearest import _decoded_tube_face, _tube_params
from test_stream_pieces import build_file

from catpart.brep import surface_fit as sf
from catpart.brep.exact_solid import _signed_distance_gradient
from catpart.brep.exact_types import FaceGroup
from catpart.brep.spline_geometry import surface_evaluate
from catpart.geometry.surface import DecodedBSplineSurface
from catpart.stream_pieces import in_one_piece

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))
import exact_step_emitter as ese  # noqa: E402


def _wide_tube() -> tuple[list, FaceGroup, DecodedBSplineSurface]:
    """The N-476 tube, but it turns by 270 degrees and its spine has more waves."""
    params = _tube_params()
    count, along = len(params["control_points"]), len(params["control_points"][0])
    control = tuple(
        tuple(
            (
                400.0 * t,
                25.0 * math.sin(6.0 * math.pi * t) + 8.0 * math.cos(angle),
                8.0 * math.sin(angle),
            )
            for t in (j / (along - 1) for j in range(along))
        )
        for angle in (math.radians(270.0) * i / (count - 1) for i in range(count))
    )
    params = {**params, "control_points": control}
    points = [surface_evaluate(params, a / 10, b / 40) for a in range(11) for b in range(41)]
    triangles = tuple(
        triangle
        for corner in (41 * a + b for a in range(10) for b in range(40))
        for triangle in ((corner, corner + 41, corner + 42), (corner, corner + 42, corner + 1))
    )
    group = FaceGroup(face_id=0, component_id=0, triangles=triangles, provenance="record")
    axes = list(zip(*(point for row in control for point in row)))
    return points, group, DecodedBSplineSurface(
        u_degree=params["u_degree"],
        v_degree=params["v_degree"],
        control_points=control,
        u_knots=tuple(params["u_knots"]),
        v_knots=tuple(params["v_knots"]),
        u_multiplicities=tuple(params["u_multiplicities"]),
        v_multiplicities=tuple(params["v_multiplicities"]),
        weights=None,
        bbox=tuple(bound for axis in axes for bound in (min(axis), max(axis))),
        source_family="test",
        source_offset=0,
    )


def test_every_reader_of_the_writer_gets_the_rebuilt_file(tmp_path: Path, monkeypatch) -> None:
    raw = build_file(
        [("A", b"first half, second half", [10]), ("B", b"another stream", [])],
        [(0, 0), (1, 0), (0, 1)],
    )
    whole = bytes(in_one_piece(raw))
    assert whole != raw, "the fixture has no stream in two pieces"
    path = tmp_path / "pieces.CATPart"
    path.write_bytes(raw)
    seen: dict[str, bytes] = {}

    def record(name: str, result) -> None:
        def reader(data):
            seen[name] = bytes(data)
            return result

        monkeypatch.setattr(ese, name, reader)

    group = FaceGroup(face_id=1, component_id=0, triangles=((0, 1, 2),), provenance="record")
    corners = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    record("export_mesh_with_faces", ({}, corners, [(0, 1, 2)], [group]))
    record("decode_exact_surfaces", ())
    record("read_stored_surfaces", ())
    record("stored_sweep_surfaces", ())
    record("extract_store_curves", type("Index", (), {"circles": ()})())
    ese.emit_exact_step(path)

    assert len(seen) == 5
    assert [name for name, data in seen.items() if data != whole] == []


def test_a_long_tube_matches_its_stored_surface() -> None:
    points, group, tube = _wide_tube()

    matched = sf.match_decoded_bspline_group(points, group, (tube,))

    assert matched is not None
    assert matched.max_mm <= sf.TOL_MM


def test_a_point_off_the_long_tube_still_refuses_it() -> None:
    points, group, tube = _wide_tube()
    x, y, z = points[225]
    moved = [*points[:225], (x, y, z + 3 * sf.TOL_MM), *points[226:]]

    assert sf.match_decoded_bspline_group(moved, group, (tube,)) is None


def test_an_edge_point_on_a_long_tube_is_at_distance_zero() -> None:
    points, _face, surface = _decoded_tube_face()

    worst = max(abs(_signed_distance_gradient(surface, point)[0]) for point in points)

    assert worst == pytest.approx(0.0, abs=1e-6)
