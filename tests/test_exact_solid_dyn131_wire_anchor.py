"""dyn-131 phase 2: wire anchoring and shell-wire fail-closed audit.

The kernel rejects a ``CLOSED_SHELL`` whose face loop is closed on paper
but whose analytic ``CIRCLE``/``ELLIPSE`` does not pass through the
emitted ``VERTEX_POINT``: the STEP reader trims a conic by projecting
the vertices onto it, so an off-conic corner leaves the adjacent pcurve
ends apart.  These tests pin the two phase-2 behaviours:

* a conic edge whose vertex is off the curve is re-anchored on that
  vertex (the conic is translated, never replaced by a worse curve),
  and the projected B-spline is still the fallback when re-anchoring
  cannot stay on both surfaces;
* ``_emit_shell`` refuses a topology whose loop/edge-use audit cannot
  close, before writing ``CLOSED_SHELL``.

Metric sources do not move; the last test re-checks the registered
constants and the independent validator's limits.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import math
import sys
from pathlib import Path

import pytest

from catpart.brep import exact_solid
from catpart.brep.exact_solid import (
    ANALYTIC_EDGE_ANCHOR_TOLERANCE_MM,
    ANALYTIC_EDGE_TOLERANCE_MM,
    EDGE_REFIT_TOLERANCE_MM,
    SPLINE_SURFACE_TOLERANCE_MM,
    ExactSolidError,
    FaceGroup,
    FaceSurface,
    _add_shell,
    _audit_shell_wires,
    _build_edge_curve,
    build_shell_topology,
    extract_closed_components,
)
from catpart.brep.step_entities import StepEntityArena
from catpart.brep.exact_types import ExactStepExport  # noqa: F401  (type context)

Point = tuple[float, float, float]
REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = REPO_ROOT / "scripts" / "triage" / "exact_step_validate.py"


def _load_validator():
    spec = importlib.util.spec_from_file_location("exact_step_validate", VALIDATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["exact_step_validate"] = module
    spec.loader.exec_module(module)
    return module


def _plane(
    normal: Point, origin: Point, *, max_mm: float = 0.0
) -> FaceSurface:
    return FaceSurface(
        entity="PLANE",
        params={"normal": normal, "origin": origin},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=max_mm,
    )


def _cylinder(
    origin: Point, axis: Point, radius: float, *, max_mm: float = 0.0
) -> FaceSurface:
    return FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": origin, "axis": axis, "radius": radius},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=max_mm,
    )


def _point_on_circle(radius: float, angle: float, z: float = 0.0) -> Point:
    return (radius * math.cos(angle), radius * math.sin(angle), z)


def _anchoring_case(offset: float):
    """Plane/cylinder circle arc with ``offset`` on the start vertex."""
    plane = _plane((0.0, 0.0, 1.0), (0.0, 0.0, 3.0))
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    start = _point_on_circle(5.0, 0.0, 3.0)
    middle = _point_on_circle(5.0, math.pi / 4.0, 3.0)
    end = _point_on_circle(5.0, math.pi / 2.0, 3.0)
    shifted = (start[0] - offset, start[1], start[2])
    return plane, cylinder, shifted, middle, end


def test_conic_edge_reanchors_instead_of_spline() -> None:
    plane, cylinder, start, middle, end = _anchoring_case(2.0e-5)
    curve = _build_edge_curve(plane, cylinder, [start, middle, end], start, end)
    assert curve.kind == "CIRCLE"
    assert curve.closed is False
    assert curve.same_sense is True
    # The whole point: both endpoints are the emitted vertices, so the
    # STEP EDGE_CURVE is anchored at its VERTEX_POINTs.
    assert exact_solid._conic_endpoint_gap(curve, start) <= exact_solid.CONIC_ANCHOR_EPS_MM
    assert exact_solid._conic_endpoint_gap(curve, end) <= exact_solid.CONIC_ANCHOR_EPS_MM
    assert curve.start == pytest.approx(start)
    assert curve.end == pytest.approx(end)


def test_conic_edge_falls_back_to_anchored_spline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(exact_solid, "_reanchor_conic", lambda *_args: None)
    plane, cylinder, start, middle, end = _anchoring_case(2.0e-5)
    curve = _build_edge_curve(plane, cylinder, [start, middle, end], start, end)
    assert curve.kind == "B_SPLINE"
    assert curve.closed is False
    assert curve.same_sense is True
    # The whole point: both interpolated endpoints are the emitted
    # vertices, so the STEP EDGE_CURVE is anchored at its VERTEX_POINTs.
    assert curve.control_points[0] == pytest.approx(start)
    assert curve.control_points[-1] == pytest.approx(end)
    assert curve.start == pytest.approx(start)
    assert curve.end == pytest.approx(end)


def test_a_vertex_off_the_plane_of_the_conic_takes_the_spline() -> None:
    # Moving the conic in its own plane cannot reach this vertex.
    plane, cylinder, start, middle, end = _anchoring_case(0.0)
    start = (start[0], start[1], start[2] + 2.0e-5)
    curve = _build_edge_curve(plane, cylinder, [start, middle, end], start, end)
    assert curve.kind == "B_SPLINE"
    assert curve.control_points[0] == pytest.approx(start)


def test_a_miss_the_kernel_cannot_see_does_not_take_the_circle_off_its_axis() -> None:
    # 99ea903ca869: the vertex misses by less than the kernel confusion, but on
    # so short an arc the centre would move by more than it.
    plane, cylinder, _start, _middle, end = _anchoring_case(0.0)
    miss = 8.0e-8
    angle = math.pi / 2.0 - 0.3
    start = _point_on_circle(5.0 - miss, angle, 3.0)
    raw = exact_solid._build_edge_curve_analytic(
        plane, cylinder, [start, end], start, end
    )
    moved = exact_solid._reanchor_conic(raw, start, end, [start, end], plane, cylinder)
    assert moved is not None
    assert math.dist(raw.center, moved.center) > exact_solid.KERNEL_CONFUSION_MM
    curve = _build_edge_curve(plane, cylinder, [start, end], start, end)
    assert curve.center == raw.center


def test_two_point_conic_chain_is_reanchored() -> None:
    """The N-452 case: a two-point chain the spline cannot interpolate.

    A 2e-7 miss is under the old 1e-6 law, so the conic used to be kept
    as-is; the pcurve ends at the shared corner then disagree by that
    miss and a near-tangent wire is read as self-intersecting.
    """
    plane, cylinder, start, _middle, end = _anchoring_case(2.0e-7)
    curve = _build_edge_curve(plane, cylinder, [start, end], start, end)
    assert curve.kind == "CIRCLE"
    assert exact_solid._conic_endpoint_gap(curve, start) <= exact_solid.CONIC_ANCHOR_EPS_MM
    assert exact_solid._conic_endpoint_gap(curve, end) <= exact_solid.CONIC_ANCHOR_EPS_MM


def test_conic_edge_stays_conic_when_vertices_are_on_the_curve() -> None:
    plane, cylinder, start, middle, end = _anchoring_case(0.0)
    curve = _build_edge_curve(plane, cylinder, [start, middle, end], start, end)
    assert curve.kind == "CIRCLE"
    assert curve.semi_axis_1 == pytest.approx(5.0)


def test_anchor_keeps_the_conic_when_the_projected_spline_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plane, cylinder, start, middle, end = _anchoring_case(2.0e-5)

    def refuse(*_args, **_kwargs):
        raise ExactSolidError("edge-spline-exceeded", "synthetic refusal")

    monkeypatch.setattr(exact_solid, "_interpolating_curve", refuse)
    monkeypatch.setattr(exact_solid, "_reanchor_conic", lambda *_args: None)
    curve = _build_edge_curve(plane, cylinder, [start, middle, end], start, end)
    assert curve.kind == "CIRCLE"
    assert exact_solid._conic_endpoint_gap(curve, start) > (
        ANALYTIC_EDGE_ANCHOR_TOLERANCE_MM
    )


def test_reanchor_refuses_when_the_arc_leaves_the_surfaces() -> None:
    plane, cylinder, _start, _middle, end = _anchoring_case(0.0)
    start = _point_on_circle(5.0, 0.0, 3.0)
    conic = exact_solid._build_edge_curve_analytic(
        plane, cylinder, [start, end], start, end
    )
    assert conic.kind == "CIRCLE"
    far = (start[0] + 1.0, start[1], start[2])
    assert (
        exact_solid._reanchor_conic(conic, far, end, [far, end], plane, cylinder)
        is None
    )


def test_conic_endpoint_gap_zero_on_the_axis_endpoints() -> None:
    plane, cylinder, start, middle, end = _anchoring_case(0.0)
    conic = exact_solid._build_edge_curve_analytic(
        plane, cylinder, [start, middle, end], start, end
    )
    assert conic.kind == "CIRCLE"
    for point in (start, middle, end):
        assert exact_solid._conic_endpoint_gap(conic, point) == pytest.approx(0.0)


class _Tetrahedron:
    """A closed four-face tetrahedron with four PLANE surfaces."""

    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    ]

    def __init__(self) -> None:
        root = 1.0 / math.sqrt(3.0)
        self.groups = [
            FaceGroup(
                face_id=0,
                component_id=0,
                triangles=((0, 2, 1),),
                provenance="record",
            ),
            FaceGroup(
                face_id=1,
                component_id=0,
                triangles=((0, 1, 3),),
                provenance="record",
            ),
            FaceGroup(
                face_id=2,
                component_id=0,
                triangles=((2, 0, 3),),
                provenance="record",
            ),
            FaceGroup(
                face_id=3,
                component_id=0,
                triangles=((1, 2, 3),),
                provenance="record",
            ),
        ]
        self.surfaces = {
            0: _plane((0.0, 0.0, -1.0), (0.0, 0.0, 0.0)),
            1: _plane((0.0, -1.0, 0.0), (0.0, 0.0, 0.0)),
            2: _plane((-1.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
            3: _plane((root, root, root), (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0)),
        }

    def topology(self):
        extraction = extract_closed_components(self.vertices, self.groups)
        assert len(extraction.solids) == 1
        return build_shell_topology(
            self.vertices, extraction.solids[0].outer, self.surfaces
        )


def test_shell_wire_audit_passes_a_closed_tetrahedron() -> None:
    topology = _Tetrahedron().topology()
    _audit_shell_wires(topology)
    arena = StepEntityArena("tetrahedron")
    shell_ref = _add_shell(arena, topology)
    assert shell_ref >= 1
    assert arena.body(shell_ref).startswith("CLOSED_SHELL(")


def test_shell_wire_audit_refuses_an_open_loop() -> None:
    topology = _Tetrahedron().topology()
    face = topology.faces[0]
    broken_loop = dataclasses.replace(
        face.loops[0], edge_uses=face.loops[0].edge_uses[:-1]
    )
    broken_face = dataclasses.replace(face, loops=(broken_loop,))
    broken = dataclasses.replace(
        topology,
        faces=tuple(broken_face if item is face else item for item in topology.faces),
    )
    with pytest.raises(ExactSolidError) as info:
        _audit_shell_wires(broken)
    assert info.value.refusal == "shell-wire-unclosed"
    with pytest.raises(ExactSolidError):
        _add_shell(StepEntityArena("broken"), broken)


def test_shell_wire_audit_refuses_a_flipped_edge_use() -> None:
    topology = _Tetrahedron().topology()
    edge_index, forward = topology.faces[0].loops[0].edge_uses[0]
    flipped = dataclasses.replace(
        topology.faces[0].loops[0],
        edge_uses=((edge_index, not forward),)
        + topology.faces[0].loops[0].edge_uses[1:],
    )
    face = dataclasses.replace(topology.faces[0], loops=(flipped,))
    broken = dataclasses.replace(
        topology,
        faces=tuple(
            face if item is topology.faces[0] else item for item in topology.faces
        ),
    )
    with pytest.raises(ExactSolidError) as info:
        _audit_shell_wires(broken)
    assert info.value.refusal == "shell-wire-unclosed"


def test_dyn131_does_not_move_registered_metric_sources() -> None:
    assert ANALYTIC_EDGE_ANCHOR_TOLERANCE_MM == 1e-6
    assert ANALYTIC_EDGE_TOLERANCE_MM == 5e-5
    assert SPLINE_SURFACE_TOLERANCE_MM == 5e-5
    assert exact_solid.RELAXED_SPLINE_TOLERANCE_MM == 1e-3
    assert EDGE_REFIT_TOLERANCE_MM == 2e-3
    assert exact_solid.CORNER_REFIT_TOLERANCE_MM == 2e-3
    assert exact_solid.CORNER_REFIT_RESIDUAL_FLOOR_MM == 1e-8
    validator = _load_validator()
    assert validator.MAX_VERTEX_DIST_MM == 1e-3
    assert validator.PLANE_VOLUME_TOL_REL == 1e-6
