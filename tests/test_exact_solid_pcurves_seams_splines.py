"""Unit tests for STEP AP214 pcurves, generalized seams, and tangent-clamped splines."""

from __future__ import annotations

import importlib.util
import math
import re
import sys
from pathlib import Path

import pytest

from catpart.brep import exact_solid as es
from catpart.brep.exact_types import FaceSurface
from catpart.brep.step_entities import StepEntityArena, StepEntityError

REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR_SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_validate.py"
_spec = importlib.util.spec_from_file_location("exact_step_validate", VALIDATOR_SCRIPT)
esv = importlib.util.module_from_spec(_spec)
sys.modules["exact_step_validate"] = esv
_spec.loader.exec_module(esv)


# ---------------------------------------------------------------------------
# 1. StepEntityArena AP214 syntax for PCURVE and SURFACE_CURVE
# ---------------------------------------------------------------------------


def test_step_entity_arena_pcurve_and_surface_curve_ap214_syntax() -> None:
    arena = StepEntityArena("pcurve_syntax")
    plane = arena.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    cyl = arena.cylindrical_surface((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    c3d = arena.circle((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    c2d_cyl = arena.line_2d((0.0, 0.0), (1.0, 0.0), 1.0)
    c2d_plane = arena.b_spline_curve_2d(
        3,
        [(5.0, 0.0), (5.0, 5.0), (-5.0, 5.0), (-5.0, 0.0)],
        [4, 4],
        [0.0, math.pi],
    )
    pc1 = arena.pcurve(cyl, c2d_cyl)
    pc2 = arena.pcurve(plane, c2d_plane)
    sc = arena.surface_curve(c3d, [pc1, pc2], master_representation="curve_3d")
    edge = arena.edge_curve((5.0, 0.0, 0.0), (5.0, 0.0, 0.0), sc)
    loop = arena.edge_loop([arena.oriented_edge(edge)])
    face = arena.advanced_face(0, "decoded", [arena.face_outer_bound(loop)], cyl)
    arena.manifold_solid_brep(arena.closed_shell([face]))
    text = arena.render()

    assert arena.body(pc1).startswith(f"PCURVE('',#{cyl},#")
    assert arena.body(pc2).startswith(f"PCURVE('',#{plane},#")
    assert arena.body(sc) == f"SURFACE_CURVE('',#{c3d},(#{pc1},#{pc2}),.CURVE_3D.)"
    assert "PARAMETRIC_REPRESENTATION_CONTEXT()" in text
    assert "GEOMETRIC_REPRESENTATION_CONTEXT(2)" in text
    assert "DEFINITIONAL_REPRESENTATION(" in text
    assert arena.counts()["PCURVE"] == 2
    assert arena.counts()["SURFACE_CURVE"] == 1
    assert esv.analyze_rule1(text).ok


def test_step_entity_arena_pcurve_and_surface_curve_validation() -> None:
    arena = StepEntityArena("pcurve_errors")
    plane = arena.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    c3d = arena.line((0.0, 0.0, 0.0), (1.0, 0.0, 0.0))
    c2d = arena.line_2d((0.0, 0.0), (1.0, 0.0))
    pc = arena.pcurve(plane, c2d)

    with pytest.raises(StepEntityError):
        arena.cartesian_point_2d((1.0, 2.0, 3.0))
    with pytest.raises(StepEntityError):
        arena.direction_2d((0.0, 0.0))
    with pytest.raises(StepEntityError):
        arena.pcurve(9999, c2d)
    with pytest.raises(StepEntityError):
        arena.surface_curve(c3d, [])
    with pytest.raises(StepEntityError):
        arena.surface_curve(c3d, [pc, pc, pc])
    with pytest.raises(StepEntityError):
        arena.surface_curve(c3d, [pc], master_representation="unspecified")


# ---------------------------------------------------------------------------
# 2. UV agreement on cylinder, cone, sphere, torus, and B-spline surfaces
# ---------------------------------------------------------------------------


def _parse_tuple_floats(record: str) -> list[float]:
    inner = record[record.rindex("(") + 1 : record.index(")", record.rindex("("))]
    return [float(x) for x in inner.split(",")]


def _eval_step_2d_curve(writer: es._Writer, ref: str, t: float) -> tuple[float, float]:
    """Parse an emitted 2D LINE or B_SPLINE_CURVE_WITH_KNOTS from ``_Writer``."""
    records = {
        line.split("=", 1)[0]: line.split("=", 1)[1].rstrip(";")
        for line in writer.lines
    }
    body = records[ref]
    if body.startswith("LINE("):
        pt_ref, vec_ref = re.findall(r"#\d+", body)
        pt_vals = _parse_tuple_floats(records[pt_ref])
        dir_ref = re.findall(r"#\d+", records[vec_ref])[0]
        mag = float(records[vec_ref].rsplit(",", 1)[1].rstrip(")"))
        dir_vals = _parse_tuple_floats(records[dir_ref])
        return (pt_vals[0] + t * mag * dir_vals[0], pt_vals[1] + t * mag * dir_vals[1])
    assert body.startswith("B_SPLINE_CURVE_WITH_KNOTS(")
    m = re.match(
        r"B_SPLINE_CURVE_WITH_KNOTS\('',(\d+),\(([^)]+)\),[^,]+,[^,]+,[^,]+,"
        r"\(([^)]+)\),\(([^)]+)\),[^)]+\)",
        body,
    )
    assert m is not None
    degree = int(m.group(1))
    pt_refs = m.group(2).split(",")
    mults = [int(x) for x in m.group(3).split(",")]
    knots = [float(x) for x in m.group(4).split(",")]
    controls = []
    for pr in pt_refs:
        vals = _parse_tuple_floats(records[pr])
        controls.append((vals[0], vals[1]))
    expanded = es.expand_knots(knots, mults)
    span = es.find_span(len(controls), degree, t, expanded)
    start, weights = es.basis(span, t, degree, expanded)
    u = sum(controls[start + i][0] * w for i, w in enumerate(weights))
    v = sum(controls[start + i][1] * w for i, w in enumerate(weights))
    return u, v


def _bspline_saddle_surface() -> FaceSurface:
    grid = [
        [(float(i) * 2.0, float(j) * 2.0, 0.1 * float(i) * float(j)) for j in range(4)]
        for i in range(4)
    ]
    return FaceSurface(
        entity="B_SPLINE_SURFACE_WITH_KNOTS",
        params={
            "u_degree": 3,
            "v_degree": 3,
            "control_points": grid,
            "u_knots": [0.0, 1.0],
            "v_knots": [0.0, 1.0],
            "u_multiplicities": [4, 4],
            "v_multiplicities": [4, 4],
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )


def test_pcurve_uv_agreement_across_all_surface_families() -> None:
    # 1. Oblique ELLIPSE on CYLINDRICAL_SURFACE
    cyl = FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    tilt = math.radians(30.0)
    plane_normal = (0.0, math.sin(tilt), math.cos(tilt))
    major = (0.0, -math.cos(tilt), math.sin(tilt))
    ellipse = es.EdgeCurveGeometry(
        kind="ELLIPSE",
        start=(5.0, 0.0, 0.0),
        end=(5.0, 0.0, 0.0),
        closed=True,
        same_sense=True,
        center=(0.0, 0.0, 0.0),
        axis=plane_normal,
        reference=major,
        semi_axis_1=5.0 / math.cos(tilt),
        semi_axis_2=5.0,
    )

    # 2. Generatrix LINE on CONICAL_SURFACE
    cone = FaceSurface(
        entity="CONICAL_SURFACE",
        params={
            "origin": (0.0, 0.0, 0.0),
            "axis": (0.0, 0.0, 1.0),
            "radius": 2.0,
            "semi_angle": math.radians(20.0),
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    cone_frame = es._surface_frame(cone)
    cone_p0 = es._surface_evaluate_uv(cone, cone_frame, 0.7, 0.0)
    cone_p1 = es._surface_evaluate_uv(cone, cone_frame, 0.7, 4.0)
    cone_line = es.EdgeCurveGeometry(
        kind="LINE",
        start=cone_p0,
        end=cone_p1,
        closed=False,
        same_sense=True,
        direction=es._unit(es._sub(cone_p1, cone_p0)),
    )

    # 3. Latitude CIRCLE on SPHERICAL_SURFACE
    sphere = FaceSurface(
        entity="SPHERICAL_SURFACE",
        params={"center": (0.0, 0.0, 0.0), "radius": 6.0},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    lat = math.radians(30.0)
    r_lat = 6.0 * math.cos(lat)
    z_lat = 6.0 * math.sin(lat)
    sphere_circle = es.EdgeCurveGeometry(
        kind="CIRCLE",
        start=(r_lat, 0.0, z_lat),
        end=(0.0, r_lat, z_lat),
        closed=False,
        same_sense=True,
        center=(0.0, 0.0, z_lat),
        axis=(0.0, 0.0, 1.0),
        reference=(1.0, 0.0, 0.0),
        semi_axis_1=r_lat,
        semi_axis_2=r_lat,
    )

    # 4. Minor-circle arc on TOROIDAL_SURFACE
    torus = FaceSurface(
        entity="TOROIDAL_SURFACE",
        params={
            "origin": (0.0, 0.0, 0.0),
            "axis": (0.0, 0.0, 1.0),
            "major_radius": 10.0,
            "minor_radius": 3.0,
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    torus_circle = es.EdgeCurveGeometry(
        kind="CIRCLE",
        start=(13.0, 0.0, 0.0),
        end=(10.0, 0.0, 3.0),
        closed=False,
        same_sense=True,
        center=(10.0, 0.0, 0.0),
        axis=(0.0, -1.0, 0.0),
        reference=(1.0, 0.0, 0.0),
        semi_axis_1=3.0,
        semi_axis_2=3.0,
    )

    # 5. Diagonal curve on B_SPLINE_SURFACE_WITH_KNOTS
    bsurf = _bspline_saddle_surface()
    bsurf_frame = es._surface_frame(bsurf)
    diag_pts = [
        es._surface_evaluate_uv(bsurf, bsurf_frame, s, s)
        for s in (0.0, 0.25, 0.5, 0.75, 1.0)
    ]
    ctrl, knots_full = es._interpolate_spline(diag_pts, 3)
    distinct, mults = [], []
    for k in knots_full:
        if distinct and abs(k - distinct[-1]) <= 1e-12:
            mults[-1] += 1
        else:
            distinct.append(k)
            mults.append(1)
    bsurf_curve = es.EdgeCurveGeometry(
        kind="B_SPLINE",
        start=diag_pts[0],
        end=diag_pts[-1],
        closed=False,
        same_sense=True,
        control_points=ctrl,
        degree=3,
        knots=tuple(distinct),
        multiplicities=tuple(mults),
    )

    cases = [
        (cyl, es._surface_frame(cyl), ellipse),
        (cone, cone_frame, cone_line),
        (sphere, es._surface_frame(sphere), sphere_circle),
        (torus, es._surface_frame(torus), torus_circle),
        (bsurf, bsurf_frame, bsurf_curve),
    ]
    for surface, frame, curve in cases:
        writer = es._Writer()
        c2d_ref = es._emit_pcurve_2d_curve(writer, curve, surface, frame)
        assert c2d_ref is not None
        t0, t1, eval_3d = es._curve_parameter_domain(curve)
        for i in range(11):
            t = t0 + (t1 - t0) * i / 10.0
            u, v = _eval_step_2d_curve(writer, c2d_ref, t)
            p_uv = es._surface_evaluate_uv(surface, frame, u, v)
            p_3d = eval_3d(t)
            assert math.dist(p_uv, p_3d) < 1e-4, (
                f"{surface.entity} mismatch at t={t}: {math.dist(p_uv, p_3d)}"
            )


def test_selective_pcurve_policy_skips_plane_plane_and_emits_on_targets() -> None:
    plane_z = FaceSurface(
        entity="PLANE",
        params={"normal": (0.0, 0.0, 1.0), "origin": (0.0, 0.0, 0.0)},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    plane_y = FaceSurface(
        entity="PLANE",
        params={"normal": (0.0, 1.0, 0.0), "origin": (0.0, 0.0, 0.0)},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    line = es.EdgeCurveGeometry(
        kind="LINE",
        start=(0.0, 0.0, 0.0),
        end=(10.0, 0.0, 0.0),
        closed=False,
        same_sense=True,
        direction=(1.0, 0.0, 0.0),
    )
    assert not es._needs_pcurves(
        line,
        plane_z,
        es._surface_frame(plane_z),
        plane_y,
        es._surface_frame(plane_y),
    )

    cyl = FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    ellipse = es.EdgeCurveGeometry(
        kind="ELLIPSE",
        start=(5.0, 0.0, 0.0),
        end=(5.0, 0.0, 0.0),
        closed=True,
        same_sense=True,
        center=(0.0, 0.0, 0.0),
        axis=(0.0, 0.5, math.sqrt(3.0) / 2.0),
        reference=(0.0, -math.sqrt(3.0) / 2.0, 0.5),
        semi_axis_1=5.0 / (math.sqrt(3.0) / 2.0),
        semi_axis_2=5.0,
    )
    assert es._needs_pcurves(
        ellipse,
        cyl,
        es._surface_frame(cyl),
        plane_z,
        es._surface_frame(plane_z),
    )

    # Seam generatrix line on cylinder at u = 0 triggers pcurves.
    cyl_frame = es._surface_frame(cyl)
    p0 = es._surface_evaluate_uv(cyl, cyl_frame, 0.0, 0.0)
    p1 = es._surface_evaluate_uv(cyl, cyl_frame, 0.0, 10.0)
    seam_line = es.EdgeCurveGeometry(
        kind="LINE",
        start=p0,
        end=p1,
        closed=False,
        same_sense=True,
        direction=(0.0, 0.0, 1.0),
    )
    assert es._needs_pcurves(
        seam_line,
        cyl,
        cyl_frame,
        plane_y,
        es._surface_frame(plane_y),
    )


# ---------------------------------------------------------------------------
# 3. Seam-aware 2D parameter unwrapper
# ---------------------------------------------------------------------------


def test_unwrap_uv_chain_across_periodic_seam_and_closed_bspline() -> None:
    two_pi = 2.0 * math.pi
    raw = [(two_pi - 0.3, 1.0), (two_pi - 0.1, 1.0), (0.1, 1.0), (0.3, 1.0)]
    unwrapped = es._unwrap_uv_chain(raw, u_period=two_pi)
    diffs = [b[0] - a[0] for a, b in zip(unwrapped, unwrapped[1:])]
    assert all(abs(d - 0.2) < 1e-12 for d in diffs)

    # Second consecutive edge anchored at the end of the first edge agrees in UV space.
    raw_next = [(0.3, 1.0), (0.5, 1.0), (0.7, 1.0)]
    unwrapped_next = es._unwrap_uv_chain(
        raw_next, u_period=two_pi, anchor=unwrapped[-1]
    )
    assert abs(unwrapped_next[0][0] - unwrapped[-1][0]) < 1e-12
    assert abs(unwrapped_next[0][1] - unwrapped[-1][1]) < 1e-12

    # Closed B-spline surface with u in [0, 1] period = 1.0.
    raw_bs = [(0.85, 0.2), (0.95, 0.2), (0.05, 0.2), (0.15, 0.2)]
    unwrapped_bs = es._unwrap_uv_chain(raw_bs, u_period=1.0, u_min=0.0)
    bs_diffs = [b[0] - a[0] for a, b in zip(unwrapped_bs, unwrapped_bs[1:])]
    assert all(abs(d - 0.1) < 1e-12 for d in bs_diffs)


# ---------------------------------------------------------------------------
# 4. Generalized _seam_reference on cones, tori, spheres, and revolutions
# ---------------------------------------------------------------------------


def _make_periodic_face_topology(
    surface: FaceSurface,
    outer_angles: list[float],
    inner_angles: list[float] | None,
    radius: float,
    z_outer: float = 0.0,
    z_inner: float = 1.0,
) -> tuple[es.FaceTopology, es.ShellTopology]:
    positions: dict[int, tuple[float, float, float]] = {}
    edges: list[es.EdgeTopology] = []
    loops: list[es.LoopTopology] = []

    def add_ring(angles: list[float], z_val: float, is_outer: bool) -> None:
        start_vid = len(positions)
        vids = []
        for idx, ang in enumerate(angles):
            vid = start_vid + idx
            positions[vid] = (radius * math.cos(ang), radius * math.sin(ang), z_val)
            vids.append(vid)
        edge_idx = len(edges)
        chain = tuple(vids + [vids[0]])
        edges.append(
            es.EdgeTopology(
                index=edge_idx,
                start=vids[0],
                end=vids[0],
                vertices=chain,
                faces=(0, 1),
                line_start=positions[vids[0]],
                line_end=positions[vids[0]],
            )
        )
        loops.append(
            es.LoopTopology(
                edge_uses=((edge_idx, True),),
                vertices=tuple(vids),
                signed_area=1.0 if is_outer else -1.0,
                is_outer=is_outer,
            )
        )

    add_ring(outer_angles, z_outer, is_outer=True)
    if inner_angles is not None:
        add_ring(inner_angles, z_inner, is_outer=False)

    face = es.FaceTopology(
        index=0,
        group=0,
        face_id=0,
        surface=surface,
        same_sense=True,
        loops=tuple(loops),
        mesh_normal=(1.0, 0.0, 0.0),
    )
    topology = es.ShellTopology(
        faces=(face,),
        edges=tuple(edges),
        positions=positions,
        corners=tuple(positions.keys()),
        max_refit_mm=0.0,
        max_edge_deviation_mm=0.0,
        signed_volume=1.0,
    )
    return face, topology


@pytest.mark.parametrize(
    "surface",
    [
        FaceSurface(
            entity="CONICAL_SURFACE",
            params={
                "origin": (0.0, 0.0, 0.0),
                "axis": (0.0, 0.0, 1.0),
                "radius": 5.0,
                "semi_angle": 0.3,
            },
            same_sense=True,
            provenance="decoded",
            rms_mm=0.0,
            max_mm=0.0,
        ),
        FaceSurface(
            entity="TOROIDAL_SURFACE",
            params={
                "origin": (0.0, 0.0, 0.0),
                "axis": (0.0, 0.0, 1.0),
                "major_radius": 8.0,
                "minor_radius": 2.0,
            },
            same_sense=True,
            provenance="decoded",
            rms_mm=0.0,
            max_mm=0.0,
        ),
        FaceSurface(
            entity="SPHERICAL_SURFACE",
            params={"center": (0.0, 0.0, 0.0), "radius": 5.0},
            same_sense=True,
            provenance="decoded",
            rms_mm=0.0,
            max_mm=0.0,
        ),
        FaceSurface(
            entity="SURFACE_OF_REVOLUTION",
            params={
                "origin": (0.0, 0.0, 0.0),
                "axis": (0.0, 0.0, 1.0),
                "profile": {
                    "kind": "line",
                    "origin": [0.0, 5.0],
                    "direction": [1.0, 0.0],
                },
            },
            same_sense=True,
            provenance="decoded",
            rms_mm=0.0,
            max_mm=0.0,
        ),
    ],
)
def test_seam_reference_avoids_interior_loop_on_non_cylindrical_surfaces(
    surface: FaceSurface,
) -> None:
    # Full outer loop starting at theta=0 (which sits INSIDE the interior hole
    # spanning [-0.4, +0.4] rad around +X).  _seam_reference must NOT place the
    # seam inside [-0.4, +0.4] rad!
    outer_angles = [2.0 * math.pi * i / 16.0 for i in range(16)]
    inner_angles = [-0.35, -0.15, 0.15, 0.35]
    face, topology = _make_periodic_face_topology(
        surface, outer_angles, inner_angles, radius=5.0
    )
    seam = es._seam_reference(face, topology)
    assert seam is not None
    seam_angle = math.atan2(seam[1], seam[0])
    # Must be well outside the interior loop's angular span [-0.35, 0.35].
    assert abs(seam_angle) > 0.5


def test_seam_reference_preserves_cylinder_two_edge_rim_behavior() -> None:
    cyl = FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    positions = {0: (5.0, 0.0, 0.0), 1: (-5.0, 0.0, 0.0)}
    edges = (
        es.EdgeTopology(
            index=0,
            start=0,
            end=1,
            vertices=(0, 1),
            faces=(0, 1),
            line_start=positions[0],
            line_end=positions[1],
        ),
        es.EdgeTopology(
            index=1,
            start=1,
            end=0,
            vertices=(1, 0),
            faces=(0, 1),
            line_start=positions[1],
            line_end=positions[0],
        ),
    )
    loop = es.LoopTopology(
        edge_uses=((0, True), (1, True)),
        vertices=(0, 1),
        signed_area=1.0,
        is_outer=True,
    )
    face = es.FaceTopology(
        index=0,
        group=0,
        face_id=0,
        surface=cyl,
        same_sense=True,
        loops=(loop,),
        mesh_normal=(1.0, 0.0, 0.0),
    )
    topology = es.ShellTopology(
        faces=(face,),
        edges=edges,
        positions=positions,
        corners=(0, 1),
        max_refit_mm=0.0,
        max_edge_deviation_mm=0.0,
        signed_volume=1.0,
    )
    assert es._seam_reference(face, topology) is None


# ---------------------------------------------------------------------------
# 5. Tangent-clamped cubic B-splines (no overshoot at near-tangent corners)
# ---------------------------------------------------------------------------


def test_tangent_clamped_spline_matches_analytic_tangents_without_overshoot() -> None:
    # A 90-degree arc of radius 10 meeting a tangent circle of radius 10 at (10, 0, 0)
    # where the tangent direction is (0, 1, 0), and ending at (0, 10, 0) with (-1, 0, 0).
    radius = 10.0
    angles = [0.0, math.pi / 6.0, math.pi / 3.0, math.pi / 2.0]
    points = [(radius * math.cos(a), radius * math.sin(a), 0.0) for a in angles]
    t_start = (0.0, 1.0, 0.0)
    t_end = (-1.0, 0.0, 0.0)

    controls, knots = es._interpolate_spline(
        points, 3, start_tangent=t_start, end_tangent=t_end
    )

    # Check exact endpoint positions and exact endpoint tangent directions.
    assert math.dist(controls[0], points[0]) < 1e-12
    assert math.dist(controls[-1], points[-1]) < 1e-12
    d0 = es._unit(es._sub(controls[1], controls[0]))
    d1 = es._unit(es._sub(controls[-1], controls[-2]))
    assert d0 is not None and es._dot(d0, t_start) > 1.0 - 1e-12
    assert d1 is not None and es._dot(d1, t_end) > 1.0 - 1e-12

    # Check that near contact (u in (0, 0.05]) the clamped spline does NOT overshoot
    # past x = radius into the tangent circle x > radius.
    for step in range(1, 21):
        u = step * 0.0025
        pt = es._evaluate_spline(controls, 3, knots, u)
        assert pt[0] <= radius + 1e-9, f"overshot tangent circle at u={u}: x={pt[0]}"


def test_tangent_clamped_spline_single_end_constraint() -> None:
    points = [(0.0, 0.0, 0.0), (1.0, 0.4, 0.0), (2.0, 0.6, 0.0), (3.0, 0.0, 0.0)]
    t_start = (1.0, 0.0, 0.0)
    controls, knots = es._interpolate_spline(points, 3, start_tangent=t_start)
    d0 = es._unit(es._sub(controls[1], controls[0]))
    assert d0 is not None and es._dot(d0, t_start) > 1.0 - 1e-12
    assert math.dist(es._evaluate_spline(controls, 3, knots, 0.0), points[0]) < 1e-12
    assert math.dist(es._evaluate_spline(controls, 3, knots, 1.0), points[-1]) < 1e-12


# ---------------------------------------------------------------------------
# 6. Curvature-weighted knot budgeting & local span subdivision
# ---------------------------------------------------------------------------


def test_high_curvature_intersection_converges_within_400_point_budget() -> None:
    # Two intersecting cylinders of radii 2.5 and 1.25 (M2.5-scale tight fillet/chamfer
    # intersection) with a sparse 6-point initial chain.
    cyl_a = FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": 2.5},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    cyl_b = FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": (0.0, 0.0, 0.0), "axis": (1.0, 0.0, 0.0), "radius": 1.25},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    angles = [math.pi * i / 5.0 for i in range(6)]
    chain = [
        (
            math.sqrt(2.5 * 2.5 - (1.25 * math.cos(a)) ** 2),
            1.25 * math.cos(a),
            1.25 * math.sin(a),
        )
        for a in angles
    ]
    curve = es._interpolating_curve(cyl_a, cyl_b, chain, chain[0], chain[-1])
    assert curve.kind == "B_SPLINE"
    assert len(curve.control_points) <= es._SPLINE_MAX_DATA_POINTS + 2
    assert curve.max_deviation_mm <= es.SPLINE_SURFACE_TOLERANCE_MM


@pytest.mark.parametrize("kind", ["CIRCLE", "ELLIPSE"])
@pytest.mark.parametrize("same_sense", [True, False])
def test_conic_pcurve_parameter_domain_is_nonnegative_for_seam_crossing_arcs(
    kind: str, same_sense: bool
) -> None:
    """Seam-crossing conic arcs must normalize t_first into [0, 2*pi) to match OCCT."""
    a, b = (2.0, 1.2) if kind == "ELLIPSE" else (2.0, 2.0)
    # Angles -0.4 rad and +1.4 rad cross u = 0; with same_sense=True the arc runs
    # from -0.4 to +1.4 (length 1.8), with same_sense=False from +1.4 to -0.4.
    p_neg = (a * math.cos(-0.4), b * math.sin(-0.4), 0.0)
    p_pos = (a * math.cos(1.4), b * math.sin(1.4), 0.0)
    start, end = (p_neg, p_pos) if same_sense else (p_pos, p_neg)
    curve = es.EdgeCurveGeometry(
        kind=kind,
        start=start,
        end=end,
        closed=False,
        same_sense=same_sense,
        center=(0.0, 0.0, 0.0),
        axis=(0.0, 0.0, 1.0),
        reference=(1.0, 0.0, 0.0),
        semi_axis_1=a,
        semi_axis_2=b if kind == "ELLIPSE" else None,
    )
    t_first, t_last, eval_3d = es._curve_parameter_domain(curve)
    two_pi = 2.0 * math.pi
    assert 0.0 <= t_first < two_pi
    assert t_first == pytest.approx(two_pi - 0.4, abs=1e-12)
    assert t_last == pytest.approx(two_pi + 1.4, abs=1e-12)
    assert math.dist(eval_3d(t_first), p_neg) < 1e-12
    assert math.dist(eval_3d(t_last), p_pos) < 1e-12


def test_pcurve_returns_none_when_out_of_tolerance_and_leaves_no_orphans() -> None:
    """Pcurves still out of tolerance after refinement return None and emit no orphans."""
    cyl = FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    plane = FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    # 3D curve offset 1.0 mm off the cylinder (radius 6.0 instead of 5.0):
    # exceeds RELAXED_SPLINE_TOLERANCE_MM on the cylinder, exact on the plane.
    off_curve = es.EdgeCurveGeometry(
        kind="CIRCLE",
        start=(6.0, 0.0, 0.0),
        end=(0.0, 6.0, 0.0),
        closed=False,
        same_sense=True,
        center=(0.0, 0.0, 0.0),
        axis=(0.0, 0.0, 1.0),
        reference=(1.0, 0.0, 0.0),
        semi_axis_1=6.0,
        semi_axis_2=6.0,
    )
    cyl_frame = es._surface_frame(cyl)
    plane_frame = es._surface_frame(plane)
    assert es._fit_pcurve_2d(off_curve, cyl, cyl_frame) is None

    writer = es._Writer()
    assert es._emit_pcurve_2d_curve(writer, off_curve, cyl, cyl_frame) is None
    assert writer.lines == []

    # When one face fits (plane) and the other fails (cylinder), _emit_edge_curve
    # must omit SURFACE_CURVE and leave no orphaned 2D B-spline entities in writer.
    surf_a = es._emit_surface(writer, plane)
    surf_b = es._emit_surface(writer, cyl)
    v0 = writer.add("VERTEX_POINT", f"VERTEX_POINT('',{es._emit_point(writer, (6.0, 0.0, 0.0))})")
    v1 = writer.add("VERTEX_POINT", f"VERTEX_POINT('',{es._emit_point(writer, (0.0, 6.0, 0.0))})")
    edge = es.EdgeTopology(
        index=0,
        start=0,
        end=1,
        vertices=(0, 1),
        faces=(0, 1),
        line_start=0,
        line_end=1,
    )
    # Force _needs_pcurves via ELLIPSE on cylinder with off-surface radius.
    off_ellipse = es.EdgeCurveGeometry(
        kind="ELLIPSE",
        start=(6.0, 0.0, 0.0),
        end=(0.0, 6.0, 0.0),
        closed=False,
        same_sense=True,
        center=(0.0, 0.0, 0.0),
        axis=(0.0, 0.0, 1.0),
        reference=(1.0, 0.0, 0.0),
        semi_axis_1=6.0,
        semi_axis_2=6.0,
    )
    es._emit_edge_curve(
        writer,
        edge,
        off_ellipse,
        {0: v0, 1: v1},
        surface_pair=(
            (surf_a, plane, plane_frame, None),
            (surf_b, cyl, cyl_frame, None),
        ),
    )
    step_body = "\n".join(writer.lines)
    assert "SURFACE_CURVE" not in step_body
    assert "PCURVE" not in step_body
    assert "B_SPLINE_CURVE_WITH_KNOTS" not in step_body


@pytest.mark.parametrize("kind", ["CIRCLE", "ELLIPSE"])
def test_closed_conic_parameter_domain_starts_at_vertex_angle(kind: str) -> None:
    """Closed CIRCLE/ELLIPSE domain must be [t_v, t_v + 2*pi] matching OCCT trimming."""
    a, b = (5.0, 3.0) if kind == "ELLIPSE" else (5.0, 5.0)
    t_v = 1.5
    p_v = (a * math.cos(t_v), b * math.sin(t_v), 0.0)
    curve = es.EdgeCurveGeometry(
        kind=kind,
        start=p_v,
        end=p_v,
        closed=True,
        same_sense=True,
        center=(0.0, 0.0, 0.0),
        axis=(0.0, 0.0, 1.0),
        reference=(1.0, 0.0, 0.0),
        semi_axis_1=a,
        semi_axis_2=b if kind == "ELLIPSE" else None,
    )
    t_first, t_last, eval_3d = es._curve_parameter_domain(curve)
    assert t_first == pytest.approx(t_v, abs=1e-12)
    assert t_last == pytest.approx(t_v + 2.0 * math.pi, abs=1e-12)
    assert math.dist(eval_3d(t_first), p_v) < 1e-12
    assert math.dist(eval_3d(t_last), p_v) < 1e-12


def test_revolution_surface_uv_circle_and_line_match_step_parameterization() -> None:
    """SURFACE_OF_REVOLUTION UV formulas match STEP/OCCT for circle and line profiles."""
    circle_rev = FaceSurface(
        entity="SURFACE_OF_REVOLUTION",
        params={
            "origin": (0.0, 0.0, 0.0),
            "axis": (0.0, 0.0, 1.0),
            "profile": {"kind": "circle", "center": [0.0, 10.0], "radius": 3.0},
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    assert es._surface_periods(circle_rev) == (2.0 * math.pi, 2.0 * math.pi, 0.0, 0.0)
    c_frame = es._surface_frame(circle_rev)
    for u in (0.4, 2.1, 5.0):
        for v in (0.3, 1.4, 4.7):
            p = es._surface_evaluate_uv(circle_rev, c_frame, u, v)
            # Emitted CIRCLE has normal = axis x ref, second = -axis -> z = cz - R*sin(v).
            assert p[2] == pytest.approx(-3.0 * math.sin(v), abs=1e-12)
            u2, v2 = es._surface_uv(circle_rev, c_frame, p)
            p2 = es._surface_evaluate_uv(circle_rev, c_frame, u2, v2)
            assert math.dist(p, p2) < 1e-12

    line_rev = FaceSurface(
        entity="SURFACE_OF_REVOLUTION",
        params={
            "origin": (0.0, 0.0, 0.0),
            "axis": (0.0, 0.0, 1.0),
            "profile": {"kind": "line", "origin": [0.0, 5.0], "direction": [3.0, 4.0]},
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    l_frame = es._surface_frame(line_rev)
    for u in (0.5, 3.2):
        for v in (0.0, 2.5, 7.0):
            p = es._surface_evaluate_uv(line_rev, l_frame, u, v)
            # Arc-length parameterization along unit(3, 4) = (0.6, 0.8).
            assert p[2] == pytest.approx(0.6 * v, abs=1e-12)
            assert math.hypot(p[0], p[1]) == pytest.approx(5.0 + 0.8 * v, abs=1e-12)
            u2, v2 = es._surface_uv(line_rev, l_frame, p)
            assert v2 == pytest.approx(v, abs=1e-12)


def test_single_end_tangent_clamped_spline_no_overshoot_on_short_chord() -> None:
    """Single-end tangent clamping must scale p1 by the first chord, not (u1+u2)/3."""
    pts = [
        (0.0, 0.0, 0.0),
        (0.02, 0.02, 0.0),
        (5.0, 0.1, 0.0),
        (10.0, 0.2, 0.0),
        (15.0, 0.3, 0.0),
    ]
    t_start = (0.0, 1.0, 0.0)
    controls, knots = es._interpolate_spline(pts, 3, start_tangent=t_start)
    chord_0 = math.dist(pts[0], pts[1])
    assert math.dist(controls[0], controls[1]) == pytest.approx(chord_0 / 3.0, rel=1e-9)
    assert controls[1][1] < pts[1][1]
    assert math.dist(es._evaluate_spline(controls, 3, knots, 0.0), pts[0]) < 1e-12
    assert math.dist(es._evaluate_spline(controls, 3, knots, 1.0), pts[-1]) < 1e-12

    pts_rev = list(reversed(pts))
    t_end = (0.0, -1.0, 0.0)
    controls_e, knots_e = es._interpolate_spline(pts_rev, 3, end_tangent=t_end)
    assert math.dist(controls_e[-1], controls_e[-2]) == pytest.approx(
        chord_0 / 3.0, rel=1e-9
    )
    assert math.dist(es._evaluate_spline(controls_e, 3, knots_e, 1.0), pts_rev[-1]) < 1e-12


def test_pcurve_omitted_near_sphere_pole_and_outside_bspline_bounds() -> None:
    """Singular spherical pole curves and out-of-bounds B-spline curves omit pcurves."""
    sphere = FaceSurface(
        entity="SPHERICAL_SURFACE",
        params={"center": (0.0, 0.0, 0.0), "radius": 6.0},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    # Meridian arc reaching the north pole (0, 0, 6).
    meridian = es.EdgeCurveGeometry(
        kind="CIRCLE",
        start=(6.0, 0.0, 0.0),
        end=(0.0, 0.0, 6.0),
        closed=False,
        same_sense=True,
        center=(0.0, 0.0, 0.0),
        axis=(0.0, -1.0, 0.0),
        reference=(1.0, 0.0, 0.0),
        semi_axis_1=6.0,
        semi_axis_2=6.0,
    )
    assert es._fit_pcurve_2d(meridian, sphere, es._surface_frame(sphere)) is None

    # Curve extending far past the [0, 1] x [0, 1] B-spline patch boundary.
    bsurf = _bspline_saddle_surface()
    outside_line = es.EdgeCurveGeometry(
        kind="LINE",
        start=(0.0, 0.0, 0.0),
        end=(15.0, 15.0, 0.0),
        closed=False,
        same_sense=True,
        direction=es._unit((15.0, 15.0, 0.0)),
    )
    assert es._fit_pcurve_2d(outside_line, bsurf, es._surface_frame(bsurf)) is None


def test_pcurve_warm_start_and_unmarked_bspline_seam_guard() -> None:
    """Warm-start B-spline UV matches global nearest, and unmarked seams omit pcurves."""
    bsurf = _bspline_saddle_surface()
    frame = es._surface_frame(bsurf)
    pt_prev = es._surface_evaluate_uv(bsurf, frame, 0.35, 0.45)
    pt_curr = es._surface_evaluate_uv(bsurf, frame, 0.42, 0.51)
    u0, v0 = es._surface_uv(bsurf, frame, pt_prev)
    u1_warm, v1_warm = es._surface_uv(bsurf, frame, pt_curr, seed_uv=(u0, v0))
    assert u1_warm == pytest.approx(0.42, abs=1e-7)
    assert v1_warm == pytest.approx(0.51, abs=1e-7)

    # Geometrically closed B-spline with u_closed=False must be detected as unmarked seam.
    nu, nv = 6, 4
    cps = [
        [
            (
                2.0 * math.cos(2.0 * math.pi * i / (nu - 1)),
                2.0 * math.sin(2.0 * math.pi * i / (nu - 1)),
                float(j),
            )
            for j in range(nv)
        ]
        for i in range(nu)
    ]
    unmarked_closed = FaceSurface(
        entity="B_SPLINE_SURFACE_WITH_KNOTS",
        params={
            "u_degree": 3,
            "v_degree": 3,
            "control_points": cps,
            "u_knots": [0.0, 0.33, 0.67, 1.0],
            "v_knots": [0.0, 1.0],
            "u_multiplicities": [4, 1, 1, 4],
            "v_multiplicities": [4, 4],
            "u_closed": False,
            "v_closed": False,
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    assert es._bspline_has_unmarked_seam(unmarked_closed.params)
    seam_line = es.EdgeCurveGeometry(
        kind="LINE",
        start=(2.0, 0.0, 0.0),
        end=(2.0, 0.0, 3.0),
        closed=False,
        same_sense=True,
        direction=(0.0, 0.0, 1.0),
    )
    plane = FaceSurface(
        entity="PLANE",
        params={"normal": (0.0, 1.0, 0.0), "origin": (0.0, 0.0, 0.0)},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    assert not es._needs_pcurves(
        seam_line,
        unmarked_closed,
        es._surface_frame(unmarked_closed),
        plane,
        es._surface_frame(plane),
    )
    assert (
        es._fit_pcurve_2d(
            seam_line, unmarked_closed, es._surface_frame(unmarked_closed)
        )
        is None
    )


def test_closed_circle_skips_pcurves_on_torus_and_sphere() -> None:
    """Closed CIRCLE rims on TOROIDAL_SURFACE and SPHERICAL_SURFACE omit pcurves."""
    plane = FaceSurface(
        entity="PLANE",
        params={"normal": (0.0, 0.0, 1.0), "origin": (0.0, 0.0, 0.0)},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    torus = FaceSurface(
        entity="TOROIDAL_SURFACE",
        params={
            "origin": (0.0, 0.0, 0.0),
            "axis": (0.0, 0.0, 1.0),
            "major_radius": 10.0,
            "minor_radius": 2.0,
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    sphere = FaceSurface(
        entity="SPHERICAL_SURFACE",
        params={"center": (0.0, 0.0, 0.0), "radius": 12.0},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    closed_circle = es.EdgeCurveGeometry(
        kind="CIRCLE",
        start=(12.0, 0.0, 0.0),
        end=(12.0, 0.0, 0.0),
        closed=True,
        same_sense=True,
        center=(0.0, 0.0, 0.0),
        axis=(0.0, 0.0, 1.0),
        reference=(1.0, 0.0, 0.0),
        semi_axis_1=12.0,
        semi_axis_2=12.0,
    )
    for surf in (torus, sphere):
        assert not es._needs_pcurves(
            closed_circle,
            surf,
            es._surface_frame(surf),
            plane,
            es._surface_frame(plane),
        )


def test_seam_reference_ignores_sparse_large_angle_step() -> None:
    """_seam_reference avoids rotating a seam when consecutive vertices span > 135 deg."""
    cone = FaceSurface(
        entity="CONICAL_SURFACE",
        params={
            "origin": (0.0, 0.0, 0.0),
            "axis": (0.0, 0.0, 1.0),
            "radius": 5.0,
            "semi_angle": 0.25,
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    # 3-vertex sparse chain spanning 160 degrees in a single chord (ambiguous arc side).
    outer_angles = [0.0, 2.8, 3.0]
    face, topology = _make_periodic_face_topology(cone, outer_angles, None, radius=5.0)
    assert es._seam_reference(face, topology) is None


def test_pcurve_tolerance_capped_at_relaxed_limit_even_when_surface_max_mm_is_large() -> None:
    """_fit_pcurve_2d never emits a pcurve looser than RELAXED_SPLINE_TOLERANCE_MM."""
    plane = FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.002,
        max_mm=0.006,
    )
    # Line hovering 0.003 mm above the plane: below surface.max_mm (0.006) but
    # above RELAXED_SPLINE_TOLERANCE_MM (1e-3), so it must be omitted.
    hover_line = es.EdgeCurveGeometry(
        kind="LINE",
        start=(0.0, 0.0, 0.003),
        end=(10.0, 0.0, 0.003),
        closed=False,
        same_sense=True,
        direction=(1.0, 0.0, 0.0),
    )
    assert es._fit_pcurve_2d(hover_line, plane, es._surface_frame(plane)) is None


def test_bspline_pcurve_uv_cache_reuses_shared_corner_projections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Shared corner vertices on a B-spline face reuse cached UV projections."""
    grid = [
        [(float(i) * 2.0, float(j) * 2.0, 0.1 * math.sin(i + j)) for j in range(4)]
        for i in range(4)
    ]
    bspline = FaceSurface(
        entity="B_SPLINE_SURFACE_WITH_KNOTS",
        params={
            "u_degree": 3,
            "v_degree": 3,
            "control_points": grid,
            "u_knots": [0.0, 1.0],
            "v_knots": [0.0, 1.0],
            "u_multiplicities": [4, 4],
            "v_multiplicities": [4, 4],
            "u_closed": False,
            "v_closed": False,
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    frame = es._surface_frame(bspline)
    p00 = es._spline_surface_evaluate(bspline.params, 0.0, 0.0)
    p10 = es._spline_surface_evaluate(bspline.params, 1.0, 0.0)
    p11 = es._spline_surface_evaluate(bspline.params, 1.0, 1.0)
    edge1 = es.EdgeCurveGeometry(
        kind="B_SPLINE",
        start=p00,
        end=p10,
        closed=False,
        same_sense=True,
        degree=3,
        control_points=tuple(grid[i][0] for i in range(4)),
        knots=(0.0, 1.0),
        multiplicities=(4, 4),
    )
    edge2 = es.EdgeCurveGeometry(
        kind="B_SPLINE",
        start=p10,
        end=p11,
        closed=False,
        same_sense=True,
        degree=3,
        control_points=tuple(grid[3][j] for j in range(4)),
        knots=(0.0, 1.0),
        multiplicities=(4, 4),
    )
    cold_calls = 0
    orig_nearest = es._spline_surface_nearest

    def counting_nearest(*args, **kwargs):
        nonlocal cold_calls
        cold_calls += 1
        return orig_nearest(*args, **kwargs)

    monkeypatch.setattr(es, "_spline_surface_nearest", counting_nearest)
    uv_cache: dict[tuple[float, float, float], tuple[float, float]] = {}
    fit1 = es._fit_pcurve_2d(edge1, bspline, frame, uv_cache=uv_cache)
    assert fit1 is not None
    assert p10 in uv_cache
    calls_after_edge1 = cold_calls
    fit2 = es._fit_pcurve_2d(edge2, bspline, frame, uv_cache=uv_cache)
    assert fit2 is not None
    # Edge 2 starts at cached corner p10, so no cold-start nearest projection is needed.
    assert cold_calls == calls_after_edge1




