"""Cone emission: CONICAL_SURFACE, periodic faces and cone conics (cp-08a).

The geometric fixtures are closed frusta and cone wedges.  Every emitted
file goes through the pre-registered exact-step metric (rule 1 lexical,
rule 2 OpenCASCADE validity, rule 3 vertex/volume fidelity) when the
dedicated OCCT interpreter exists; the analytic edge checks run
everywhere.  A cone that reaches its apex only through a boundary corner
is a valid patch; an apex interior to a single wire is emitted with the
base ring as its only bound (N-471), and refused with
``cone-apex-degenerate`` only when ``CONE_APEX_REFUSE_INTERIOR`` is set.
"""

from __future__ import annotations

import importlib.util
import math
import sys
import tempfile
from pathlib import Path

import pytest

from catpart.brep import exact_solid
from catpart.brep.exact_solid import (
    FaceGroup,
    FaceSurface,
    _build_edge_curve,
    render_exact_solid_step,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR_SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_validate.py"
_spec = importlib.util.spec_from_file_location("exact_step_validate", VALIDATOR_SCRIPT)
esv = importlib.util.module_from_spec(_spec)
sys.modules["exact_step_validate"] = esv
_spec.loader.exec_module(esv)


def _occ_available() -> bool:
    try:
        esv._resolve_occ_python(None)
    except RuntimeError:
        return False
    return True


OCC_AVAILABLE = _occ_available()
requires_occ = pytest.mark.skipif(
    not OCC_AVAILABLE,
    reason="independent OCCT interpreter not installed at ~/.local/share/catpart-occ",
)

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _frustum(
    *,
    segments: int = 48,
    z0: float = 0.0,
    z1: float = 30.0,
    r0: float = 10.0,
    r1: float = 20.0,
    surface_origin: Point | None = None,
    surface_radius: float | None = None,
) -> tuple[list[Point], list[FaceGroup], dict[int, FaceSurface]]:
    """A closed frustum: conical side + two planar disks."""
    semi_angle = math.atan2(r1 - r0, z1 - z0)
    vertices: list[Point] = []
    for z, radius in ((z0, r0), (z1, r1)):
        for j in range(segments):
            angle = 2.0 * math.pi * j / segments
            vertices.append((radius * math.cos(angle), radius * math.sin(angle), z))
    bottom_center = len(vertices)
    vertices.append((0.0, 0.0, z0))
    top_center = len(vertices)
    vertices.append((0.0, 0.0, z1))

    side: list[Triangle] = []
    for j in range(segments):
        following = (j + 1) % segments
        b0, b1 = j, following
        t0, t1 = segments + j, segments + following
        side.append((b0, b1, t1))
        side.append((b0, t1, t0))
    bottom: list[Triangle] = [
        (bottom_center, (j + 1) % segments, j) for j in range(segments)
    ]
    top: list[Triangle] = [
        (top_center, segments + j, segments + (j + 1) % segments)
        for j in range(segments)
    ]
    groups = [
        FaceGroup(0, 0, tuple(side), "record"),
        FaceGroup(1, 0, tuple(bottom), "record"),
        FaceGroup(2, 0, tuple(top), "record"),
    ]
    origin = surface_origin if surface_origin is not None else (0.0, 0.0, z0)
    radius = surface_radius if surface_radius is not None else r0
    surfaces = {
        0: FaceSurface(
            "CONICAL_SURFACE",
            {
                "origin": origin,
                "axis": (0.0, 0.0, 1.0),
                "radius": radius,
                "semi_angle": semi_angle,
            },
            True,
            "fitted",
            0.0,
            0.0,
        ),
        1: FaceSurface(
            "PLANE",
            {"origin": (0.0, 0.0, z0), "normal": (0.0, 0.0, -1.0)},
            True,
            "fitted",
            0.0,
            0.0,
        ),
        2: FaceSurface(
            "PLANE",
            {"origin": (0.0, 0.0, z1), "normal": (0.0, 0.0, 1.0)},
            True,
            "fitted",
            0.0,
            0.0,
        ),
    }
    return vertices, groups, surfaces


def _full_cone(
    *, segments: int = 48, height: float = 30.0, radius: float = 20.0
) -> tuple[list[Point], list[FaceGroup], dict[int, FaceSurface]]:
    """A cone from an interior apex to a base disk (no seam edge)."""
    vertices: list[Point] = [(0.0, 0.0, 0.0)]
    for j in range(segments):
        angle = 2.0 * math.pi * j / segments
        vertices.append((radius * math.cos(angle), radius * math.sin(angle), height))
    center = len(vertices)
    vertices.append((0.0, 0.0, height))
    side: list[Triangle] = [
        (0, 1 + (j + 1) % segments, 1 + j) for j in range(segments)
    ]
    base: list[Triangle] = [
        (center, 1 + j, 1 + (j + 1) % segments) for j in range(segments)
    ]
    semi_angle = math.atan2(radius, height)
    groups = [
        FaceGroup(0, 0, tuple(side), "record"),
        FaceGroup(1, 0, tuple(base), "record"),
    ]
    surfaces = {
        0: FaceSurface(
            "CONICAL_SURFACE",
            {
                "origin": (0.0, 0.0, 0.0),
                "axis": (0.0, 0.0, 1.0),
                "radius": 0.0,
                "semi_angle": semi_angle,
            },
            True,
            "fitted",
            0.0,
            0.0,
        ),
        1: FaceSurface(
            "PLANE",
            {"origin": (0.0, 0.0, height), "normal": (0.0, 0.0, 1.0)},
            True,
            "fitted",
            0.0,
            0.0,
        ),
    }
    return vertices, groups, surfaces


def _render(vertices, groups, surfaces):
    return render_exact_solid_step(
        vertices, groups, surfaces, part_name="cone_fixture"
    )


def _validate(export, vertices, groups):
    with tempfile.TemporaryDirectory(prefix="cone-") as scratch:
        path = Path(scratch) / "solid.stp"
        path.write_text(export.step_text)
        validator = esv.PersistentOCCTValidator(
            occ_python=str(Path.home() / ".local/share/catpart-occ/bin/python")
        )
        try:
            return esv.validate_exact_step(
                validator,
                path,
                vertices=list(vertices),
                triangles=[
                    triangle for group in groups for triangle in group.triangles
                ],
                chord_tol=export.chord_vol_tol_rel,
            )
        finally:
            validator.close()


def _cone(origin=(0.0, 0.0, 0.0), radius=5.0, semi_angle=math.radians(30.0)):
    return FaceSurface(
        "CONICAL_SURFACE",
        {
            "origin": origin,
            "axis": (0.0, 0.0, 1.0),
            "radius": radius,
            "semi_angle": semi_angle,
        },
        True,
        "fitted",
        0.0,
        0.0,
    )


def _plane(normal=(0.0, 0.0, 1.0), origin=(0.0, 0.0, 0.0)):
    return FaceSurface(
        "PLANE",
        {"normal": normal, "origin": origin},
        True,
        "fitted",
        0.0,
        0.0,
    )


def _cylinder(radius=10.0):
    return FaceSurface(
        "CYLINDRICAL_SURFACE",
        {"origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": radius},
        True,
        "fitted",
        0.0,
        0.0,
    )


def _ring(radius: float, height: float, count: int = 96) -> list[Point]:
    return [
        (
            radius * math.cos(2.0 * math.pi * i / count),
            radius * math.sin(2.0 * math.pi * i / count),
            height,
        )
        for i in range(count + 1)
    ]


def test_cone_frustum_emits_periodic_side_and_two_rings() -> None:
    vertices, groups, surfaces = _frustum()
    export = _render(vertices, groups, surfaces)
    assert export.refusal is None
    counts = export.metadata["entity_counts"]
    assert counts["CONICAL_SURFACE"] == 1
    assert counts["CIRCLE"] == 2
    assert counts["FACE_BOUND"] == 2
    assert counts["FACE_OUTER_BOUND"] == 2
    assert export.chord_vol_tol_rel > 1e-6
    assert "CONICAL_SURFACE" in export.step_text


@requires_occ
def test_cone_frustum_validates_against_real_occt() -> None:
    vertices, groups, surfaces = _frustum(segments=64)
    export = _render(vertices, groups, surfaces)
    assert export.refusal is None
    result = _validate(export, vertices, groups)
    assert result.ok, result.refusal
    assert result.by_surface["CONICAL_SURFACE"] == 1
    assert result.max_vertex_dist_mm <= 1e-3


@requires_occ
def test_cone_radius_zero_surface_is_emitted_positive() -> None:
    semi_angle = math.atan2(10.0, 10.0)
    apex = (0.0, 0.0, 10.0 - 5.0 / math.tan(semi_angle))
    vertices, groups, surfaces = _frustum(
        z0=10.0, z1=20.0, r0=5.0, r1=15.0, surface_origin=apex, surface_radius=0.0
    )
    export = _render(vertices, groups, surfaces)
    assert export.refusal is None
    assert "CONICAL_SURFACE" in export.step_text
    # radius is a positive length in AP214; the emitter shifts the
    # reference plane along the axis instead of writing 0.
    import re

    cones = re.findall(r"CONICAL_SURFACE\('',#\d+,([-+0-9.eE]+),", export.step_text)
    assert cones and all(float(value) > 0.0 for value in cones)
    result = _validate(export, vertices, groups)
    assert result.ok, result.refusal


def test_interior_cone_apex_is_emitted_with_one_bound() -> None:
    # N-471 (#875): a pointed cone tip is one face bounded by its base ring.
    vertices, groups, surfaces = _full_cone()
    export = _render(vertices, groups, surfaces)
    assert export.refusal is None
    counts = export.metadata["entity_counts"]
    assert counts["ADVANCED_FACE"] == 2
    assert counts["CONICAL_SURFACE"] == 1
    assert counts["CIRCLE"] == 1


@requires_occ
def test_interior_cone_apex_validates_against_real_occt() -> None:
    vertices, groups, surfaces = _full_cone(segments=64)
    export = _render(vertices, groups, surfaces)
    assert export.refusal is None
    result = _validate(export, vertices, groups)
    assert result.ok, result.refusal
    exact = math.pi * 20.0**2 * 30.0 / 3.0
    assert abs(result.volume_mm3 - exact) <= 1e-6 * exact


def test_interior_cone_apex_is_refused_with_a_label(monkeypatch) -> None:
    monkeypatch.setattr(exact_solid, "CONE_APEX_REFUSE_INTERIOR", True)
    vertices, groups, surfaces = _full_cone()
    export = _render(vertices, groups, surfaces)
    assert export.refusal == "cone-apex-degenerate"
    assert export.step_text == ""
    assert "interior" in " ".join(export.metadata["annotations"])


def test_plane_cone_circle_edge() -> None:
    cone = _cone()
    edge = _build_edge_curve(
        _plane(), cone, _ring(5.0, 0.0), (5.0, 0.0, 0.0), (5.0, 0.0, 0.0)
    )
    assert edge.kind == "CIRCLE"
    assert edge.closed is True
    assert edge.semi_axis_1 == pytest.approx(5.0, abs=1e-9)
    assert edge.semi_axis_2 == pytest.approx(5.0, abs=1e-9)


def test_a_closed_circle_runs_the_way_its_chain_runs() -> None:
    # In rod_3d.CATPart two such circles share a wire with two arcs.  With
    # one fixed direction OCCT turned the arcs, and the volume was negative.
    ring = _ring(5.0, 0.0)
    ends = (ring[0], ring[-1])
    senses = []
    for chain in (ring, ring[::-1]):
        edge = _build_edge_curve(_plane(), _cone(), chain, *ends)
        assert edge.kind == "CIRCLE" and edge.closed
        assert edge.axis is not None
        first = tuple(b - a for a, b in zip(edge.center, chain[0]))
        second = tuple(b - a for a, b in zip(edge.center, chain[1]))
        turn = sum(
            component * axis
            for component, axis in zip(
                (
                    first[1] * second[2] - first[2] * second[1],
                    first[2] * second[0] - first[0] * second[2],
                    first[0] * second[1] - first[1] * second[0],
                ),
                edge.axis,
            )
        )
        assert edge.same_sense is (turn > 0.0)
        senses.append(edge.same_sense)
    assert senses[0] is not senses[1]


def test_a_chain_that_does_not_go_once_around_keeps_the_direction_of_the_axis() -> None:
    # With more than half a turn between two points, the points do not say the
    # direction.  Rounding must not choose it.
    ring = [
        (5.0 * math.cos(angle), 5.0 * math.sin(angle), 0.0)
        for angle in (math.radians(degrees) for degrees in (0.0, 30.0, 60.0, 0.0))
    ]
    for chain in (ring, ring[::-1]):
        edge = _build_edge_curve(_plane(), _cone(), chain, ring[0], ring[-1])
        assert edge.closed and edge.same_sense is True


def test_plane_cone_ellipse_edge() -> None:
    semi_angle = math.radians(30.0)
    tangent = math.tan(semi_angle)
    normal = (math.sin(math.radians(40.0)), 0.0, math.cos(math.radians(40.0)))
    plane = _plane(normal=normal, origin=(0.0, 0.0, 10.0))
    samples = []
    for i in range(96):
        angle = 2.0 * math.pi * i / 96
        denominator = normal[0] * tangent * math.cos(angle) + normal[2]
        height = (
            normal[2] * 10.0 - normal[0] * 5.0 * math.cos(angle)
        ) / denominator
        radius = 5.0 + height * tangent
        samples.append(
            (radius * math.cos(angle), radius * math.sin(angle), height)
        )
    edge = _build_edge_curve(
        plane, _cone(), samples, samples[0], samples[-1]
    )
    assert edge.kind == "ELLIPSE"
    assert edge.closed is False
    assert edge.semi_axis_1 > edge.semi_axis_2 > 0.0


def test_plane_cone_generatrix_line_edge() -> None:
    tangent = math.tan(math.radians(30.0))
    samples = [(0.0, 5.0 + height * tangent, height) for height in range(20)]
    edge = _build_edge_curve(
        _plane(normal=(1.0, 0.0, 0.0)), _cone(), samples, samples[0], samples[-1]
    )
    assert edge.kind == "LINE"
    assert edge.direction is not None
    assert abs(edge.direction[0]) <= 1e-12


def test_coaxial_cone_cylinder_circle_edge() -> None:
    height = (10.0 - 5.0) / math.tan(math.radians(30.0))
    samples = _ring(10.0, height)
    edge = _build_edge_curve(
        _cone(), _cylinder(), samples, samples[0], samples[-1]
    )
    assert edge.kind == "CIRCLE"
    assert edge.closed is True
    assert edge.semi_axis_1 == pytest.approx(10.0, abs=1e-9)


def test_coaxial_cone_cone_circle_edge() -> None:
    first = _cone(radius=5.0, semi_angle=math.radians(30.0))
    second = _cone(radius=10.0, semi_angle=math.radians(20.0))
    height = (10.0 - 5.0) / (
        math.tan(math.radians(30.0)) - math.tan(math.radians(20.0))
    )
    radius = 5.0 + height * math.tan(math.radians(30.0))
    samples = _ring(radius, height)
    edge = _build_edge_curve(first, second, samples, samples[0], samples[-1])
    assert edge.kind == "CIRCLE"
    assert edge.closed is True


def test_cone_parabola_falls_back_to_fit_aware_spline() -> None:
    semi_angle = math.radians(30.0)
    tangent = math.tan(semi_angle)
    plane = _plane(
        normal=(math.cos(semi_angle), 0.0, -math.sin(semi_angle)),
        origin=(0.0, 0.0, 10.0),
    )
    samples = []
    for i in range(-20, 21):
        y = i * 0.5
        height = (y * y / (tangent * tangent) + 100.0) / 20.0
        samples.append((tangent * (height - 10.0), y, height))
    edge = _build_edge_curve(
        plane, _cone(radius=0.0), samples, samples[0], samples[-1]
    )
    assert edge.kind == "B_SPLINE"
    assert edge.degree == 3
    assert len(edge.control_points) >= 4
