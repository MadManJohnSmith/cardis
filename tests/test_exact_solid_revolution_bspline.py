"""Revolution and B-spline exact solids (cp-08c).

The revolution fixture is a vase: a smooth meridian profile revolved
around +Z with planar caps.  The B-spline fixture is a saddle patch
closing a box-like solid.  Structural assertions run everywhere; the
pre-registered rules 1-3 are applied when the dedicated OCCT interpreter
exists.
"""

from __future__ import annotations

import importlib.util
import math
import sys
import tempfile
from pathlib import Path

import pytest

from catpart.brep.exact_solid import (
    FaceGroup,
    FaceSurface,
    render_exact_solid_step,
)
from catpart.brep.surface_fit import refine_face_groups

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


def _vase(rings: int = 33, segments: int = 40) -> tuple[list[Point], list[FaceGroup]]:
    height = 9.0
    profile: list[tuple[float, float]] = []
    for index in range(rings):
        parameter = index / (rings - 1)
        h = height * parameter
        radius = 10.0 + 1.0 * math.sin(2.0 * math.pi * parameter)
        profile.append((h, radius))
    vertices: list[Point] = []
    for h, radius in profile:
        for index in range(segments):
            angle = 2.0 * math.pi * index / segments
            vertices.append(
                (radius * math.cos(angle), radius * math.sin(angle), h)
            )
    bottom_center = len(vertices)
    vertices.append((0.0, 0.0, 0.0))
    top_center = len(vertices)
    vertices.append((0.0, 0.0, height))
    side: list[Triangle] = []
    for ring in range(rings - 1):
        for index in range(segments):
            following = (index + 1) % segments
            a = ring * segments + index
            b = ring * segments + following
            c = (ring + 1) * segments + following
            d = (ring + 1) * segments + index
            side.append((a, b, c))
            side.append((a, c, d))
    bottom = [
        (bottom_center, (index + 1) % segments, index)
        for index in range(segments)
    ]
    top = [
        (
            top_center,
            (rings - 1) * segments + index,
            (rings - 1) * segments + (index + 1) % segments,
        )
        for index in range(segments)
    ]
    groups = [
        FaceGroup(0, 0, tuple(side), "record"),
        FaceGroup(1, 0, tuple(bottom), "record"),
        FaceGroup(2, 0, tuple(top), "record"),
    ]
    return vertices, groups


def _int_keyed(refined, fitted):
    return {
        group.face_id: fitted[(group.face_id, group.component_id)]
        for group in refined
    }


def _validate(export, vertices, groups):
    with tempfile.TemporaryDirectory(prefix="revolution-") as scratch:
        path = Path(scratch) / "solid.stp"
        path.write_text(export.step_text)
        validator = esv.PersistentOCCTValidator(
            occ_python=str(Path.home() / ".local/share/catpart-occ/bin/python")
        )
        try:
            return esv.validate_exact_step(
                validator,
                path,
                vertices=[list(vertex) for vertex in vertices],
                triangles=[triangle for group in groups for triangle in group.triangles],
                chord_tol=export.chord_vol_tol_rel,
            )
        finally:
            validator.close()


def test_vase_refines_to_surface_of_revolution():
    vertices, groups = _vase()
    refined, fitted = refine_face_groups(vertices, groups)
    surfaces = _int_keyed(refined, fitted)
    assert surfaces[0] is not None
    assert surfaces[0].entity == "SURFACE_OF_REVOLUTION"
    assert surfaces[1].entity == "PLANE"
    assert surfaces[2].entity == "PLANE"
    assert surfaces[0].max_mm <= 1e-3


def test_vase_emits_revolution_with_a_bspline_profile():
    vertices, groups = _vase()
    refined, fitted = refine_face_groups(vertices, groups)
    export = render_exact_solid_step(
        vertices, refined, _int_keyed(refined, fitted), part_name="cp08c_vase"
    )
    assert export.refusal is None, export.metadata
    counts = export.metadata["entity_counts"]
    assert counts["SURFACE_OF_REVOLUTION"] == 1
    assert counts["ADVANCED_FACE"] == 3
    assert "B_SPLINE_CURVE_WITH_KNOTS" in export.step_text
    assert "SURFACE_OF_REVOLUTION" in export.step_text
    assert export.chord_vol_tol_rel < 0.1
    # Structural emission is not metric eligibility: §1 has no amendment
    # admitting SURFACE_OF_REVOLUTION, so rule 1 refuses it.
    outcome = esv.analyze_rule1(export.step_text)
    assert not outcome.ok
    assert "SURFACE_OF_REVOLUTION" in (outcome.refusal or "")


@requires_occ
def test_vase_is_emitted_but_rule1_rejects_revolution():
    vertices, groups = _vase()
    refined, fitted = refine_face_groups(vertices, groups)
    export = render_exact_solid_step(
        vertices, refined, _int_keyed(refined, fitted), part_name="cp08c_vase"
    )
    assert export.refusal is None, export.metadata
    result = _validate(export, vertices, refined)
    assert not result.ok
    assert not result.rule1_ok
    assert result.refusal and "SURFACE_OF_REVOLUTION" in result.refusal
    assert result.n_faces == 3


@requires_occ
def test_line_profile_revolution_emits_as_axis1_placement_but_fails_rule1():
    """A cylinder written as SURFACE_OF_REVOLUTION is emitted, not exact."""
    segments = 32
    radius = 8.0
    height = 20.0
    vertices: list[Point] = []
    for z in (0.0, height):
        for index in range(segments):
            angle = 2.0 * math.pi * index / segments
            vertices.append(
                (radius * math.cos(angle), radius * math.sin(angle), z)
            )
    bottom_center = len(vertices)
    vertices.append((0.0, 0.0, 0.0))
    top_center = len(vertices)
    vertices.append((0.0, 0.0, height))
    side: list[Triangle] = []
    bottom: list[Triangle] = []
    top: list[Triangle] = []
    for index in range(segments):
        following = (index + 1) % segments
        side.append((index, following, segments + following))
        side.append((index, segments + following, segments + index))
        bottom.append((bottom_center, following, index))
        top.append((top_center, segments + index, segments + following))
    groups = [
        FaceGroup(0, 0, tuple(side), "record"),
        FaceGroup(1, 0, tuple(bottom), "record"),
        FaceGroup(2, 0, tuple(top), "record"),
    ]
    surfaces = {
        0: FaceSurface(
            "SURFACE_OF_REVOLUTION",
            {
                "origin": (0.0, 0.0, 0.0),
                "axis": (0.0, 0.0, 1.0),
                "profile": {
                    "kind": "line",
                    "origin": [0.0, radius],
                    "direction": [1.0, 0.0],
                },
            },
            True,
            "fitted",
            0.0,
            0.0,
        ),
        1: FaceSurface(
            "PLANE",
            {"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, -1.0)},
            True,
            "fitted",
            0.0,
            0.0,
        ),
        2: FaceSurface(
            "PLANE",
            {"origin": (0.0, 0.0, height), "normal": (0.0, 0.0, 1.0)},
            True,
            "fitted",
            0.0,
            0.0,
        ),
    }
    export = render_exact_solid_step(
        vertices, groups, surfaces, part_name="cp08c_cylinder_revolution"
    )
    assert export.refusal is None, export.metadata
    assert export.metadata["entity_counts"]["AXIS1_PLACEMENT"] == 1
    result = _validate(export, vertices, groups)
    assert not result.ok
    assert not result.rule1_ok
    assert result.refusal and "SURFACE_OF_REVOLUTION" in result.refusal


def _saddle_solid() -> tuple[list[Point], list[FaceGroup]]:
    """A closed box whose top is a single B-spline saddle graph."""
    nx, ny = 16, 12
    width, depth = 10.0, 8.0
    base, amplitude = 5.0, 0.8

    def top_height(x: float, y: float) -> float:
        return base + amplitude * math.sin(math.pi * x / width) * math.sin(
            math.pi * y / depth
        )

    vertices: list[Point] = []
    top: dict[tuple[int, int], int] = {}
    for j in range(ny + 1):
        y = depth * j / ny
        for i in range(nx + 1):
            x = width * i / nx
            top[(i, j)] = len(vertices)
            vertices.append((x, y, top_height(x, y)))
    bottom: dict[tuple[int, int], int] = {}
    for j in range(ny + 1):
        y = depth * j / ny
        for i in range(nx + 1):
            if i in (0, nx) or j in (0, ny):
                x = width * i / nx
                bottom[(i, j)] = len(vertices)
                vertices.append((x, y, 0.0))

    def quad(indices: list[int], normal: Point) -> list[Triangle]:
        points = [vertices[index] for index in indices]
        first = tuple(points[1][k] - points[0][k] for k in range(3))
        second = tuple(points[2][k] - points[0][k] for k in range(3))
        cross = (
            first[1] * second[2] - first[2] * second[1],
            first[2] * second[0] - first[0] * second[2],
            first[0] * second[1] - first[1] * second[0],
        )
        if sum(cross[k] * normal[k] for k in range(3)) < 0.0:
            indices = [indices[0], indices[3], indices[2], indices[1]]
        return [
            (indices[0], indices[1], indices[2]),
            (indices[0], indices[2], indices[3]),
        ]

    top_triangles: list[Triangle] = []
    for j in range(ny):
        for i in range(nx):
            top_triangles += quad(
                [
                    top[(i, j)],
                    top[(i + 1, j)],
                    top[(i + 1, j + 1)],
                    top[(i, j + 1)],
                ],
                (0.0, 0.0, 1.0),
            )
    groups = [FaceGroup(0, 0, tuple(top_triangles), "record")]

    center = len(vertices)
    vertices.append((width / 2.0, depth / 2.0, 0.0))
    bottom_triangles: list[Triangle] = []
    for i in range(nx):
        bottom_triangles.append((center, bottom[(i + 1, 0)], bottom[(i, 0)]))
        bottom_triangles.append(
            (center, bottom[(i, ny)], bottom[(i + 1, ny)])
        )
    for j in range(ny):
        bottom_triangles.append((center, bottom[(0, j)], bottom[(0, j + 1)]))
        bottom_triangles.append(
            (center, bottom[(nx, j + 1)], bottom[(nx, j)])
        )
    groups.append(FaceGroup(1, 0, tuple(bottom_triangles), "record"))

    front: list[Triangle] = []
    right: list[Triangle] = []
    back: list[Triangle] = []
    left: list[Triangle] = []
    for i in range(nx):
        front += quad(
            [
                bottom[(i, 0)],
                bottom[(i + 1, 0)],
                top[(i + 1, 0)],
                top[(i, 0)],
            ],
            (0.0, -1.0, 0.0),
        )
        back += quad(
            [
                bottom[(i + 1, ny)],
                bottom[(i, ny)],
                top[(i, ny)],
                top[(i + 1, ny)],
            ],
            (0.0, 1.0, 0.0),
        )
    for j in range(ny):
        right += quad(
            [
                bottom[(nx, j)],
                bottom[(nx, j + 1)],
                top[(nx, j + 1)],
                top[(nx, j)],
            ],
            (1.0, 0.0, 0.0),
        )
        left += quad(
            [
                bottom[(0, j + 1)],
                bottom[(0, j)],
                top[(0, j)],
                top[(0, j + 1)],
            ],
            (-1.0, 0.0, 0.0),
        )
    for face_id, wall in ((2, front), (3, right), (4, back), (5, left)):
        groups.append(FaceGroup(face_id, 0, tuple(wall), "record"))
    return vertices, groups


def test_saddle_emits_one_bspline_surface_with_scanning_trim_loops():
    vertices, groups = _saddle_solid()
    refined, fitted = refine_face_groups(vertices, groups)
    surfaces = _int_keyed(refined, fitted)
    assert surfaces[0].entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    export = render_exact_solid_step(
        vertices, refined, surfaces, part_name="cp08c_saddle"
    )
    assert export.refusal is None, export.metadata
    counts = export.metadata["entity_counts"]
    assert counts["B_SPLINE_SURFACE_WITH_KNOTS"] == 1
    assert counts["ADVANCED_FACE"] == 6
    assert export.chord_vol_tol_rel < 0.1


@requires_occ
def test_saddle_fitted_bspline_is_emitted_but_fails_rule1():
    """A fitted B-spline is structural output, not a §1 exact metric face."""
    vertices, groups = _saddle_solid()
    refined, fitted = refine_face_groups(vertices, groups)
    export = render_exact_solid_step(
        vertices, refined, _int_keyed(refined, fitted), part_name="cp08c_saddle"
    )
    assert export.refusal is None, export.metadata
    result = _validate(export, vertices, refined)
    assert not result.ok
    assert not result.rule1_ok
    assert result.refusal and "B_SPLINE_SURFACE_WITH_KNOTS" in result.refusal
    assert "decoded" in result.refusal


def test_rational_weights_emit_the_complex_b_spline_entity():
    """Weights=1 is the rational encoding of the same saddle patch."""
    import dataclasses

    from catpart.brep.surface_fit import fit_bspline_surface_group

    vertices, groups = _saddle_solid()
    refined, fitted = refine_face_groups(vertices, groups)
    fitted[(0, 0)] = fit_bspline_surface_group(vertices, groups[0])
    surfaces = _int_keyed(refined, fitted)
    base = surfaces[0]
    weights = [
        [1.0 for _point in row] for row in base.params["control_points"]
    ]
    surfaces[0] = dataclasses.replace(
        base, params={**base.params, "weights": weights}
    )
    export = render_exact_solid_step(
        vertices, refined, surfaces, part_name="cp08c_saddle_rational"
    )
    assert export.refusal is None, export.metadata
    assert "RATIONAL_B_SPLINE_SURFACE" in export.step_text
    outcome = esv.analyze_rule1(export.step_text)
    assert not outcome.ok
    assert "B_SPLINE_SURFACE_WITH_KNOTS" in (outcome.refusal or "")
    assert "decoded" in (outcome.refusal or "")
