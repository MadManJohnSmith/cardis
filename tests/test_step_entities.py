"""Contract, Rule-1 and OpenCASCADE tests for the AP214 entity arena (cp-08).

``catpart.brep.step_entities`` is the geometry half of the exact-STEP
pipeline: quadric/B-spline surface emitters, 3D curve emitters and the
B-Rep assembly helpers.  This module pins it on three levels:

- **Contract** (always runs): ``#N`` interning, orthonormal
  ``AXIS2_PLACEMENT_3D`` frames, the exact ``ADVANCED_FACE`` name format,
  and ``ValueError`` on every invalid parameter (the emitter validates
  through ``exact_types.validate_surface_params``).
- **Rule 1** (always runs): the lexical validator of
  ``scripts/triage/exact_step_validate.py`` accepts all six allowed
  surfaces (including the complex rational B-spline entity) and the four
  curve entities.
- **Rules 2/3** (OCCT-gated): closed AP214 solids built with the arena
  read back as one valid solid with zero free edges and tessellation
  vertices on the faces: a cone frustum, a capped hemisphere, a torus
  and a B-spline block (non-rational and rational top surface, with
  ``B_SPLINE_CURVE_WITH_KNOTS`` boundary edges).
"""

from __future__ import annotations

import importlib.util
import math
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_validate.py"

_spec = importlib.util.spec_from_file_location("exact_step_validate", SCRIPT)
esv = importlib.util.module_from_spec(_spec)
sys.modules["exact_step_validate"] = esv  # dataclasses resolves __module__ via sys.modules
_spec.loader.exec_module(esv)

from catpart.brep.step_entities import (  # noqa: E402
    StepEntityArena,
    StepEntityError,
    _real,
    _ref_direction,
    _step_string,
)


def occ_available() -> bool:
    """True when the dedicated OCCT venv interpreter is usable."""
    try:
        esv._resolve_occ_python(None)
    except RuntimeError:
        return False
    return True


requires_occt = pytest.mark.skipif(not occ_available(), reason="OCCT venv not installed")


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


def _spline_surface_params(rational: bool = False) -> dict:
    points = [
        [(float(u), float(v), 0.0) for v in range(3)] for u in range(3)
    ]
    params = {
        "u_degree": 2,
        "v_degree": 2,
        "control_points": points,
        "u_multiplicities": [3, 3],
        "v_multiplicities": [3, 3],
        "u_knots": [0.0, 1.0],
        "v_knots": [0.0, 1.0],
    }
    if rational:
        params["weights"] = [[1.0, 1.5, 1.0] for _ in range(3)]
    return params


def _all_surfaces(arena: StepEntityArena) -> dict[str, int]:
    return {
        "PLANE": arena.plane((0, 0, 0), (0, 0, 1)),
        "CYLINDRICAL_SURFACE": arena.cylindrical_surface((0, 0, 0), (0, 0, 1), 5.0),
        "CONICAL_SURFACE": arena.conical_surface((0, 0, 0), (0, 0, 1), 3.0, 0.4),
        "SPHERICAL_SURFACE": arena.spherical_surface((0, 0, 0), 5.0),
        "TOROIDAL_SURFACE": arena.toroidal_surface((0, 0, 0), (0, 0, 1), 10.0, 3.0),
        "B_SPLINE_SURFACE_WITH_KNOTS": arena.b_spline_surface_with_knots(
            _spline_surface_params()
        ),
    }


def _face(arena: StepEntityArena, surface: int, face_id: int = 0) -> int:
    edge = arena.edge_curve((0, 0, 0), (1, 0, 0), arena.line((0, 0, 0), (1, 0, 0)))
    loop = arena.edge_loop([arena.oriented_edge(edge)])
    return arena.advanced_face(
        face_id, "decoded", [arena.face_outer_bound(loop)], surface
    )


def _solid_text(arena: StepEntityArena, faces: list[int]) -> str:
    arena.manifold_solid_brep(arena.closed_shell(faces))
    return arena.render()


class _Edges:
    """One shared ``EDGE_CURVE`` per (undirected vertex pair, curve)."""

    def __init__(self, arena: StepEntityArena) -> None:
        self.a = arena
        self.edges: dict[tuple, tuple[int, tuple]] = {}

    def oriented(self, p: tuple, q: tuple, curve: int) -> int:
        key = (tuple(sorted((p, q))), curve)
        if key not in self.edges:
            edge = self.a.edge_curve(p, q, curve)
            self.edges[key] = (edge, p)
            return self.a.oriented_edge(edge, True)
        edge, start = self.edges[key]
        return self.a.oriented_edge(edge, start == p)


# ---------------------------------------------------------------------------
# Contract (always runs)
# ---------------------------------------------------------------------------


def test_shared_writer_add_comment_and_counts() -> None:
    arena = StepEntityArena(
        "subset_part",
        length_unit="CM",
        point_digits=9,
        derived_digits=12,
        intern=False,
    )
    arena.comment("UNIT: caller-supplied CM")
    p1 = arena.cartesian_point((0.123456789123456, 0.0, 0.0))
    p2 = arena.cartesian_point((0.123456789123456, 0.0, 0.0))
    assert p1 != p2
    assert arena.body(p1) == "CARTESIAN_POINT('',(0.123456789,0.,0.))"

    surf = arena.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), point_digits=12)
    edge = arena.edge_curve(
        arena.vertex_point(p1),
        arena.vertex_point(p2),
        arena.line(p1, (1.0, 0.0, 0.0), 1.5),
    )
    loop = arena.edge_loop([arena.oriented_edge(edge)])
    face = arena.advanced_face(
        None, None, [arena.face_outer_bound(loop)], surf, name="facet[0] derived_from face[0]"
    )
    outer = arena.closed_shell([face])
    inner = arena.closed_shell([face])
    arena.brep_with_voids(outer, [inner], oriented_voids=False)

    text = arena.render(
        description="subset test",
        file_name="custom",
        time_stamp="2026-01-01T00:00:00",
        schema="AP203",
        product_structure=False,
        preprocessor="catpart brep graph",
        originating_system="catpart",
        compact=True,
    )
    assert "FILE_DESCRIPTION(('subset test'),'2;1');" in text
    assert "FILE_NAME('custom','2026-01-01T00:00:00'" in text
    assert "FILE_SCHEMA(('CONFIG_CONTROL_DESIGN'));" in text
    assert "/* UNIT: caller-supplied CM */" in text
    assert "SI_UNIT(.CENTI.,.METRE.)" in text
    assert "ORIENTED_CLOSED_SHELL" not in text
    assert "PRODUCT(" not in text
    assert "#1=CARTESIAN_POINT(" in text
    counts = arena.counts()
    assert counts["LENGTH_UNIT"] == 1
    assert counts["GEOMETRIC_REPRESENTATION_CONTEXT"] == 1
    assert counts["UNCERTAINTY_MEASURE_WITH_UNIT"] == 1
    assert counts["BREP_WITH_VOIDS"] == 1


def test_arena_compound_context_counts_in_ap214_mode() -> None:
    arena = StepEntityArena("ap214_counts", length_unit="M")
    surface = arena.plane((0, 0, 0), (0, 0, 1))
    _solid_text(arena, [_face(arena, surface)])
    counts = arena.counts()
    assert counts["LENGTH_UNIT"] == 1
    assert counts["PLANE_ANGLE_UNIT"] == 1
    assert counts["SOLID_ANGLE_UNIT"] == 1
    assert counts["GEOMETRIC_REPRESENTATION_CONTEXT"] == 1
    assert counts["UNCERTAINTY_MEASURE_WITH_UNIT"] == 1
    assert counts["ADVANCED_BREP_SHAPE_REPRESENTATION"] == 1
    assert counts["PRODUCT_RELATED_PRODUCT_CATEGORY"] == 1


def test_arena_upfront_context_ordering_and_preemitted_children() -> None:
    # Upfront AP214 product context matches exact_solid.py layout (#1..#13 first,
    # custom application_context, no PRODUCT_RELATED_PRODUCT_CATEGORY).
    arena = StepEntityArena("ordered_part", intern=False)
    ctx_ref = arena.emit_product_context(application_context="automotive design")
    assert ctx_ref == 13
    assert arena.emit_product_context(application_context="ignored") == 13

    # Pre-emitted vector for line() and pre-emitted axis1_placement for surface_of_revolution()
    vec = arena.vector(arena.direction((0.0, 0.0, 1.0)), 5.0)
    line_ref = arena.line((1.0, 0.0, 0.0), vec)
    assert arena.body(vec).startswith("VECTOR(")
    assert arena.body(line_ref) == f"LINE('',#{line_ref - 1},#{vec})"

    axis1 = arena.axis1_placement((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    rev = arena.surface_of_revolution(None, None, line_ref, placement=axis1)
    assert arena.body(rev) == f"SURFACE_OF_REVOLUTION('',#{line_ref},#{axis1})"

    # Rational B-spline surface counted with/without rational subtype tag
    bspline = arena.b_spline_surface_with_knots(
        {
            "u_degree": 1,
            "v_degree": 1,
            "control_points": [
                [(0.0, 0.0, 0.0), (0.0, 1.0, 0.0)],
                [(1.0, 0.0, 0.0), (1.0, 1.0, 0.0)],
            ],
            "u_multiplicities": [2, 2],
            "v_multiplicities": [2, 2],
            "u_knots": [0.0, 1.0],
            "v_knots": [0.0, 1.0],
            "weights": [[1.0, 1.0], [1.0, 1.0]],
        }
    )
    face = _face(arena, bspline)
    arena.manifold_solid_brep(arena.closed_shell([face]))
    text = arena.render(compact=True, include_product_category=False)
    assert "#1=APPLICATION_CONTEXT('automotive design');" in text
    assert "PRODUCT_RELATED_PRODUCT_CATEGORY" not in text
    assert arena.counts(include_rational_subtypes=True)["RATIONAL_B_SPLINE_SURFACE"] == 1
    assert "RATIONAL_B_SPLINE_SURFACE" not in arena.counts(include_rational_subtypes=False)
    assert arena.counts(include_rational_subtypes=False)["B_SPLINE_SURFACE_WITH_KNOTS"] == 1

    # Upfront STEP_SUBSET context matches step_export.py layout (#1..#3 first)
    sub = StepEntityArena("subset_ordered", intern=False)
    sub.comment("UNIT: caller-supplied MM")
    unit_ref = sub.emit_subset_context()
    assert unit_ref == 1
    assert sub.emit_subset_context() == 1
    sub_surf = sub.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    sub.manifold_solid_brep(sub.closed_shell([_face(sub, sub_surf)]))
    sub_text = sub.render(product_structure=False, compact=True)
    assert "#1=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));" in sub_text
    assert "#2=(GEOMETRIC_REPRESENTATION_CONTEXT(3)" in sub_text
    assert "#3=UNCERTAINTY_MEASURE_WITH_UNIT(" in sub_text
    assert sub.counts()["LENGTH_UNIT"] == 1


def test_shared_real_formatting() -> None:
    assert _real(0.0) == "0."
    assert _real(-0.0) == "0."
    assert _real(1.0) == "1."
    assert _real(-2.0, 9) == "-2."
    assert _real(0.1 + 0.2, 12) == "0.3"
    assert _real(1.5e-7, 12) == "1.5E-7"
    assert _real(1e-7) == "1.E-7"


def test_shared_step_string_escapes_single_quotes() -> None:
    assert _step_string("plain") == "plain"
    assert _step_string("O'Brien's part") == "O''Brien''s part"


@pytest.mark.parametrize(
    "axis",
    [
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
        (1.0, 2.0, 3.0),
        (-3.0, 4.0, -5.0),
    ],
)
def test_shared_ref_direction_is_unit_and_perpendicular(axis: tuple[float, float, float]) -> None:
    ref = _ref_direction(axis)
    norm = math.sqrt(sum(c * c for c in ref))
    dot = sum(a * b for a, b in zip(axis, ref))
    assert abs(norm - 1.0) < 1e-12
    assert abs(dot) < 1e-12


def test_shared_ref_direction_degenerate_axis_fallback() -> None:
    assert _ref_direction((0.0, 0.0, 0.0)) == (1.0, 0.0, 0.0)


def test_entity_ids_are_interned() -> None:
    arena = StepEntityArena("dedup")
    first = arena.plane((0, 0, 0), (0, 0, 1))
    second = arena.plane((0, 0, 0), (0, 0, 1))
    assert first == second
    assert arena.counts()["PLANE"] == 1
    assert arena.counts()["AXIS2_PLACEMENT_3D"] == 1
    # one placement, one point, one axis direction and one reference direction
    assert len(arena) == 5
    assert arena.body(first) == "PLANE('',#4)"


def test_axis2_placement_is_orthonormal() -> None:
    arena = StepEntityArena("frame")
    # deliberately non-orthogonal, non-unit inputs
    placement = arena.axis2_placement_3d((1, 2, 3), (0, 0, 2), (1, 1, 0))
    bodies = arena.entity_bodies
    refs = [int(token) for token in re.findall(r"#(\d+)", bodies[placement - 1])]
    directions = []
    for ref in refs[1:]:
        body = bodies[ref - 1]
        coordinates = re.findall(r"\(([-+0-9.eE,]+)\)", body)[0]
        directions.append([float(value) for value in coordinates.split(",")])
    z, x = directions
    for axis in (z, x):
        assert abs(math.sqrt(sum(component * component for component in axis)) - 1.0) < 1e-12
    assert abs(sum(a * b for a, b in zip(z, x))) < 1e-12


def test_advanced_face_name_format() -> None:
    arena = StepEntityArena("name")
    surface = arena.plane((0, 0, 0), (0, 0, 1))
    face = arena.advanced_face(
        3, "fitted", [arena.face_outer_bound(arena.edge_loop([]))], surface,
        rms_mm=0.001, max_mm=0.002,
    )
    name = arena.body(face).split("'")[1]
    assert name == "face[3] fitted rms=0.001 max=0.002"
    assert esv.FACE_NAME_RE.match(name)


def test_all_six_surfaces_rule1() -> None:
    arena = StepEntityArena("surfaces")
    faces = [_face(arena, surface, i) for i, surface in enumerate(_all_surfaces(arena).values())]
    text = _solid_text(arena, faces)
    outcome = esv.analyze_rule1(text)
    assert outcome.ok and outcome.refusal is None
    assert outcome.by_surface == {
        "PLANE": 1,
        "CYLINDRICAL_SURFACE": 1,
        "CONICAL_SURFACE": 1,
        "SPHERICAL_SURFACE": 1,
        "TOROIDAL_SURFACE": 1,
        "B_SPLINE_SURFACE_WITH_KNOTS": 1,
    }


def test_rational_bspline_is_complex_entity() -> None:
    arena = StepEntityArena("rational")
    surface = arena.b_spline_surface_with_knots(_spline_surface_params(rational=True))
    body = arena.body(surface)
    assert body.startswith("( BOUNDED_SURFACE() B_SPLINE_SURFACE(")
    for member in (
        "B_SPLINE_SURFACE_WITH_KNOTS(",
        "GEOMETRIC_REPRESENTATION_ITEM()",
        "RATIONAL_B_SPLINE_SURFACE(",
        "REPRESENTATION_ITEM('')",
        "SURFACE()",
    ):
        assert member in body
    text = _solid_text(arena, [_face(arena, surface)])
    outcome = esv.analyze_rule1(text)
    assert outcome.ok
    assert outcome.by_surface == {"B_SPLINE_SURFACE_WITH_KNOTS": 1}


def test_four_curve_entities() -> None:
    arena = StepEntityArena("curves")
    curve_ids = {
        "LINE": arena.line((0, 0, 0), (1, 0, 0)),
        "CIRCLE": arena.circle((0, 0, 0), (0, 0, 1), 2.0),
        "ELLIPSE": arena.ellipse((0, 0, 0), (0, 0, 1), 3.0, 1.0),
        "B_SPLINE_CURVE_WITH_KNOTS": arena.b_spline_curve_with_knots(
            2, [(0, 0, 0), (1, 1, 0), (2, 0, 0)], [3, 3], [0.0, 1.0]
        ),
    }
    records = esv.parse_step_records("".join(
        f"#{i} = {arena.body(curve)};\n" for i, curve in enumerate(curve_ids.values(), 1)
    ))
    names = {record.names[0] for record in records.values()}
    assert names == set(curve_ids)


def test_document_context() -> None:
    arena = StepEntityArena("context")
    text = _solid_text(arena, [_face(arena, arena.plane((0, 0, 0), (0, 0, 1)))])
    assert "SI_UNIT(.MILLI.,.METRE.)" in text
    assert "SI_UNIT($,.RADIAN.)" in text
    assert "UNCERTAINTY_MEASURE_WITH_UNIT(" in text
    assert "MANIFOLD_SOLID_BREP(" in text
    assert "ADVANCED_BREP_SHAPE_REPRESENTATION(" in text


def test_brep_with_voids_assembly() -> None:
    arena = StepEntityArena("voids")
    surface = arena.plane((0, 0, 0), (0, 0, 1))
    outer = arena.closed_shell([_face(arena, surface, 0)])
    inner = arena.closed_shell([_face(arena, surface, 1)])
    solid = arena.brep_with_voids(outer, [inner])
    text = arena.render()
    assert arena.body(solid).startswith("BREP_WITH_VOIDS(")
    assert "ORIENTED_CLOSED_SHELL(" in text


def test_negative_surface_params() -> None:
    arena = StepEntityArena("negative")
    with pytest.raises(ValueError):
        arena.plane((0, 0, 0), (0, 0, 2))
    with pytest.raises(ValueError):
        arena.cylindrical_surface((0, 0, 0), (0, 0, 1), 0.0)
    with pytest.raises(ValueError):
        arena.conical_surface((0, 0, 0), (0, 0, 1), 1.0, math.pi / 2)
    with pytest.raises(ValueError):
        arena.conical_surface((0, 0, 0), (0, 0, 1), -1.0, 0.4)
    with pytest.raises(ValueError):
        arena.spherical_surface((0, 0, 0), -2.0)
    with pytest.raises(ValueError):
        arena.toroidal_surface((0, 0, 0), (0, 0, 2), 10.0, 3.0)
    bad = _spline_surface_params()
    bad["u_multiplicities"] = [2, 3]
    with pytest.raises(ValueError):
        arena.b_spline_surface_with_knots(bad)
    bad = _spline_surface_params(rational=True)
    bad["weights"] = [[1.0, 0.0, 1.0] for _ in range(3)]
    with pytest.raises(ValueError):
        arena.b_spline_surface_with_knots(bad)


def test_negative_curve_params() -> None:
    arena = StepEntityArena("negative_curves")
    with pytest.raises(StepEntityError):
        arena.circle((0, 0, 0), (0, 0, 1), 0.0)
    with pytest.raises(StepEntityError):
        arena.ellipse((0, 0, 0), (0, 0, 1), 1.0, 3.0)
    with pytest.raises(StepEntityError):
        arena.b_spline_curve_with_knots(2, [(0, 0, 0)], [3, 3], [0.0, 1.0])
    with pytest.raises(StepEntityError):
        arena.b_spline_curve_with_knots(
            2, [(0, 0, 0), (1, 1, 0), (2, 0, 0)], [3, 3], [1.0, 0.0]
        )
    with pytest.raises(StepEntityError):
        arena.b_spline_curve_with_knots(
            2, [(0, 0, 0), (1, 1, 0), (2, 0, 0)], [2, 3], [0.0, 1.0]
        )


def test_render_requires_solid() -> None:
    with pytest.raises(StepEntityError):
        StepEntityArena("empty").render()


# ---------------------------------------------------------------------------
# OCCT solids (rules 2/3)
# ---------------------------------------------------------------------------


def _build_cone_frustum() -> tuple[str, list[list[float]]]:
    arena = StepEntityArena("cone_frustum")
    r0, r1, height = 6.0, 10.0, 12.0
    semi_angle = math.atan((r1 - r0) / height)
    bottom_point, top_point = (r0, 0.0, 0.0), (r1, 0.0, height)
    bottom = arena.circle((0, 0, 0), (0, 0, 1), r0)
    top = arena.circle((0, 0, height), (0, 0, 1), r1)
    seam = arena.line(
        bottom_point, (top_point[0] - bottom_point[0], 0.0, height)
    )
    e_bottom = arena.edge_curve(bottom_point, bottom_point, bottom)
    e_top = arena.edge_curve(top_point, top_point, top)
    e_seam = arena.edge_curve(bottom_point, top_point, seam)
    lateral_loop = arena.edge_loop([
        arena.oriented_edge(e_top, False),
        arena.oriented_edge(e_seam, False),
        arena.oriented_edge(e_bottom, True),
        arena.oriented_edge(e_seam, True),
    ])
    cone = arena.conical_surface((0, 0, 0), (0, 0, 1), r0, semi_angle)
    faces = [arena.advanced_face(0, "decoded", [arena.face_outer_bound(lateral_loop)], cone, True)]
    top_plane = arena.plane((0, 0, height), (0, 0, 1))
    faces.append(arena.advanced_face(
        1, "decoded",
        [arena.face_outer_bound(arena.edge_loop([arena.oriented_edge(e_top, True)]))],
        top_plane, True,
    ))
    bottom_plane = arena.plane((0, 0, 0), (0, 0, 1))
    faces.append(arena.advanced_face(
        2, "decoded",
        [arena.face_outer_bound(arena.edge_loop([arena.oriented_edge(e_bottom, False)]))],
        bottom_plane, False,
    ))
    arena.manifold_solid_brep(arena.closed_shell(faces))
    vertices = []
    for index in range(16):
        angle = 2 * math.pi * index / 16
        vertices.append([r0 * math.cos(angle), r0 * math.sin(angle), 0.0])
        vertices.append([r1 * math.cos(angle), r1 * math.sin(angle), height])
    vertices += [[0, 0, 0], [0, 0, height]]
    return arena.render(), vertices


def _build_capped_hemisphere() -> tuple[str, list[list[float]]]:
    arena = StepEntityArena("hemisphere")
    radius = 10.0
    equator_point, pole = (radius, 0.0, 0.0), (0.0, 0.0, radius)
    seam = arena.circle((0, 0, 0), (0, -1, 0), radius, ref_dir=(1, 0, 0))
    equator = arena.circle((0, 0, 0), (0, 0, 1), radius)
    e_seam = arena.edge_curve(equator_point, pole, seam)
    e_equator = arena.edge_curve(equator_point, equator_point, equator)
    sphere_loop = arena.edge_loop([
        arena.oriented_edge(e_seam, True),
        arena.oriented_edge(e_seam, False),
        arena.oriented_edge(e_equator, True),
    ])
    sphere = arena.spherical_surface((0, 0, 0), radius)
    faces = [arena.advanced_face(0, "decoded", [arena.face_outer_bound(sphere_loop)], sphere, True)]
    cap = arena.plane((0, 0, 0), (0, 0, 1))
    cap_loop = arena.edge_loop([arena.oriented_edge(e_equator, True)])
    faces.append(arena.advanced_face(1, "decoded", [arena.face_outer_bound(cap_loop)], cap, False))
    arena.manifold_solid_brep(arena.closed_shell(faces))
    vertices = []
    for index in range(16):
        angle = 2 * math.pi * index / 16
        vertices.append([radius * math.cos(angle), radius * math.sin(angle), 0.0])
    vertices += [[0, 0, radius], [0, 0, 0]]
    return arena.render(), vertices


def _build_torus() -> tuple[str, list[list[float]]]:
    arena = StepEntityArena("torus")
    major, minor = 12.0, 4.0
    apex = (major + minor, 0.0, 0.0)
    u_seam = arena.circle((0, 0, 0), (0, 0, 1), major + minor)
    v_seam = arena.circle((major, 0, 0), (0, 1, 0), minor, ref_dir=(1, 0, 0))
    e_u = arena.edge_curve(apex, apex, u_seam)
    e_v = arena.edge_curve(apex, apex, v_seam)
    loop = arena.edge_loop([
        arena.oriented_edge(e_u, False),
        arena.oriented_edge(e_v, False),
        arena.oriented_edge(e_u, True),
        arena.oriented_edge(e_v, True),
    ])
    surface = arena.toroidal_surface((0, 0, 0), (0, 0, 1), major, minor)
    face = arena.advanced_face(0, "decoded", [arena.face_outer_bound(loop)], surface, True)
    arena.manifold_solid_brep(arena.closed_shell([face]))
    vertices = []
    for i in range(16):
        u = 2 * math.pi * i / 16
        for j in range(8):
            v = 2 * math.pi * j / 8
            vertices.append([
                (major + minor * math.cos(v)) * math.cos(u),
                (major + minor * math.cos(v)) * math.sin(u),
                minor * math.sin(v),
            ])
    return arena.render(), vertices


def _build_bspline_block(rational: bool, height: float = 5.0) -> tuple[str, list[list[float]]]:
    arena = StepEntityArena("bspline_block_rational" if rational else "bspline_block")
    xs = [0.0, 10.0, 20.0, 30.0]
    ys = [0.0, 10.0, 20.0, 30.0]
    points, weights = [], []
    for i, x in enumerate(xs):
        row, weight_row = [], []
        for j, y in enumerate(ys):
            bump = 3.0 if (0 < i < 3 and 0 < j < 3) else 0.0
            row.append((x, y, 10.0 + bump))
            weight_row.append(2.0 if (rational and bump) else 1.0)
        points.append(row)
        weights.append(weight_row)
    params = {
        "u_degree": 3,
        "v_degree": 3,
        "control_points": points,
        "u_multiplicities": [4, 4],
        "v_multiplicities": [4, 4],
        "u_knots": [0.0, 1.0],
        "v_knots": [0.0, 1.0],
    }
    if rational:
        params["weights"] = weights
    top_surface = arena.b_spline_surface_with_knots(params)

    def curve(control_points):
        return arena.b_spline_curve_with_knots(3, control_points, [4, 4], [0.0, 1.0])

    c1 = curve([points[i][0] for i in range(4)])
    c2 = curve([points[3][j] for j in range(4)])
    c3 = curve([points[3 - i][3] for i in range(4)])
    c4 = curve([points[0][3 - j] for j in range(4)])

    a, b = (0.0, 0.0, 10.0), (30.0, 0.0, 10.0)
    c, d = (30.0, 30.0, 10.0), (0.0, 30.0, 10.0)
    a2, b2, c2p, d2 = (
        (a[0], a[1], a[2] - height),
        (b[0], b[1], b[2] - height),
        (c[0], c[1], c[2] - height),
        (d[0], d[1], d[2] - height),
    )
    edges = _Edges(arena)

    def line(p, q):
        low, high = sorted((p, q))
        return arena.line(low, tuple(high[k] - low[k] for k in range(3)))

    def loop(pairs):
        return arena.edge_loop([edges.oriented(p, q, curve_id) for p, q, curve_id in pairs])

    faces = [
        arena.advanced_face(
            0, "decoded",
            [arena.face_outer_bound(loop([(a, b, c1), (b, c, c2), (c, d, c3), (d, a, c4)]))],
            top_surface, True,
        )
    ]
    for face_id, pairs, origin, normal in (
        (1, [(b, a, c1), (a, a2, line(a, a2)), (a2, b2, line(a2, b2)), (b2, b, line(b2, b))],
         a, (0, -1, 0)),
        (2, [(c, b, c2), (b, b2, line(b, b2)), (b2, c2p, line(b2, c2p)), (c2p, c, line(c2p, c))],
         b, (1, 0, 0)),
        (3, [(d, c, c3), (c, c2p, line(c, c2p)), (c2p, d2, line(c2p, d2)), (d2, d, line(d2, d))],
         c, (0, 1, 0)),
        (4, [(a, d, c4), (d, d2, line(d, d2)), (d2, a2, line(d2, a2)), (a2, a, line(a2, a))],
         d, (-1, 0, 0)),
    ):
        plane = arena.plane(origin, normal)
        faces.append(arena.advanced_face(
            face_id, "decoded", [arena.face_outer_bound(loop(pairs))], plane, True
        ))
    bottom_loop = loop([
        (a2, d2, line(a2, d2)),
        (d2, c2p, line(d2, c2p)),
        (c2p, b2, line(c2p, b2)),
        (b2, a2, line(b2, a2)),
    ])
    bottom = arena.plane(a2, (0, 0, -1))
    faces.append(arena.advanced_face(
        5, "decoded", [arena.face_outer_bound(bottom_loop)], bottom, True
    ))
    arena.manifold_solid_brep(arena.closed_shell(faces))
    vertices = [list(p) for p in (a, b, c, d, a2, b2, c2p, d2)]
    return arena.render(), vertices


def _validate(tmp_path: Path, text: str, vertices: list[list[float]]):
    path = tmp_path / "part.stp"
    path.write_text(text, encoding="utf-8")
    with esv.PersistentOCCTValidator() as validator:
        # These fixtures pin kernel surface decoding and assert the
        # distance component of rule 3 only; they carry no triangulation,
        # so the volume comparison has no mesh to compare against.
        return esv.validate_exact_step(
            validator, path, vertices=vertices, allow_missing_rule3=True
        )


@requires_occt
def test_occt_cone_frustum(tmp_path) -> None:
    text, vertices = _build_cone_frustum()
    result = _validate(tmp_path, text, vertices)
    assert result.ok and result.refusal is None
    assert result.is_valid and result.free_edges == 0 and result.n_solids == 1
    # 784*pi proves the semi-angle was read in radians, not degrees.
    assert result.volume_mm3 == pytest.approx(784.0 * math.pi, rel=1e-9)
    assert result.max_vertex_dist_mm <= 1e-3


@requires_occt
def test_occt_capped_hemisphere(tmp_path) -> None:
    text, vertices = _build_capped_hemisphere()
    result = _validate(tmp_path, text, vertices)
    assert result.ok and result.refusal is None
    assert result.is_valid and result.free_edges == 0 and result.n_solids == 1
    assert result.volume_mm3 == pytest.approx(2.0 / 3.0 * math.pi * 1000.0, rel=1e-9)
    assert result.max_vertex_dist_mm <= 1e-3


@requires_occt
def test_occt_torus(tmp_path) -> None:
    text, vertices = _build_torus()
    result = _validate(tmp_path, text, vertices)
    assert result.ok and result.refusal is None
    assert result.is_valid and result.free_edges == 0 and result.n_solids == 1
    assert result.volume_mm3 == pytest.approx(2 * math.pi**2 * 12.0 * 16.0, rel=1e-9)
    assert result.max_vertex_dist_mm <= 1e-3


@requires_occt
@pytest.mark.parametrize("rational", [False, True], ids=["non_rational", "rational"])
def test_occt_bspline_block(tmp_path, rational: bool) -> None:
    text, vertices = _build_bspline_block(rational)
    result = _validate(tmp_path, text, vertices)
    assert result.ok and result.refusal is None
    assert result.is_valid and result.free_edges == 0 and result.n_solids == 1
    assert result.by_surface == {"B_SPLINE_SURFACE_WITH_KNOTS": 1, "PLANE": 5}
    assert result.max_vertex_dist_mm <= 1e-3
