"""Exactness/performance tests for the Rule 3 distance acceleration (dyn-58).

Two layers:

* CI-safe pure-Python tests for the exact-coordinate deduplication and the
  conservative point-to-AABB lower bound (no OCCT required).
* OCCT-gated equivalence tests that compare
  :func:`exact_step_validate._max_vertex_face_distance` against the naive
  reference (one ``BRepExtrema_DistShapeShape(vertex, faces_compound)``
  per vertex) on cube, cylinder, plate-with-hole, cone, sphere, torus and
  B-spline faces, plus duplicate and displaced vertices.

The OCCT cases run in the dedicated OCCT venv as a subprocess: the test
process itself never imports ``OCP`` (same discipline as
``tests/test_exact_step_validate.py``).
"""

from __future__ import annotations

import importlib.util
import json
import math
import random
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_validate.py"

_spec = importlib.util.spec_from_file_location("exact_step_validate_perf", SCRIPT)
esv = importlib.util.module_from_spec(_spec)
sys.modules["exact_step_validate_perf"] = esv
_spec.loader.exec_module(esv)


def occ_available() -> bool:
    """True when the dedicated OCCT venv interpreter is usable."""
    try:
        esv._resolve_occ_python(None)
    except RuntimeError:
        return False
    return True


requires_occt = pytest.mark.skipif(not occ_available(), reason="OCCT venv not installed")


# ---------------------------------------------------------------------------
# CI-safe pure-Python helpers
# ---------------------------------------------------------------------------


def test_point_to_aabb_lower_bound_is_zero_inside_and_on_boundary() -> None:
    box = (0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    for point in ((5.0, 5.0, 5.0), (0.0, 0.0, 0.0), (10.0, 10.0, 10.0), (0.1, 9.9, 5.0)):
        assert esv._point_to_aabb_lower_bound(point, box) == 0.0


def test_point_to_aabb_lower_bound_axis_and_corner_distances() -> None:
    box = (0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    assert esv._point_to_aabb_lower_bound((-3.0, 5.0, 5.0), box) == pytest.approx(3.0)
    assert esv._point_to_aabb_lower_bound((13.0, 5.0, 5.0), box) == pytest.approx(3.0)
    assert esv._point_to_aabb_lower_bound((5.0, -4.0, 5.0), box) == pytest.approx(4.0)
    assert esv._point_to_aabb_lower_bound((-3.0, -4.0, 5.0), box) == pytest.approx(5.0)
    assert esv._point_to_aabb_lower_bound(
        (-3.0, -4.0, -12.0), box
    ) == pytest.approx(math.sqrt(9.0 + 16.0 + 144.0))


def test_point_to_aabb_lower_bound_never_exceeds_a_box_member() -> None:
    """The helper is a true lower bound for every point of the box."""
    rng = random.Random(58)
    for _ in range(150):
        low = [rng.uniform(-10.0, 10.0) for _ in range(3)]
        high = [low[index] + rng.uniform(0.1, 10.0) for index in range(3)]
        box = (low[0], low[1], low[2], high[0], high[1], high[2])
        point = (rng.uniform(-25.0, 25.0), rng.uniform(-25.0, 25.0), rng.uniform(-25.0, 25.0))
        lower = esv._point_to_aabb_lower_bound(point, box)
        for _ in range(40):
            member = (
                rng.uniform(low[0], high[0]),
                rng.uniform(low[1], high[1]),
                rng.uniform(low[2], high[2]),
            )
            assert lower <= math.dist(point, member) + 1e-12


def test_dedupe_vertex_coords_preserves_first_index_and_order() -> None:
    vertices = [
        [1, 2, 3],
        [1.0, 2.0, 3.0],
        [4, 5, 6],
        [1, 2, 3],
        [7, 8, 9],
    ]
    assert esv._dedupe_vertex_coords(vertices) == [
        ((1.0, 2.0, 3.0), 0),
        ((4.0, 5.0, 6.0), 2),
        ((7.0, 8.0, 9.0), 4),
    ]


def test_dedupe_vertex_coords_zero_sign_is_identical() -> None:
    assert esv._dedupe_vertex_coords(
        [[0.0, 0.0, 0.0], [-0.0, -0.0, -0.0]]
    ) == [((0.0, 0.0, 0.0), 0)]


def test_dedupe_vertex_coords_empty_and_invalid_length() -> None:
    assert esv._dedupe_vertex_coords([]) == []
    with pytest.raises(IndexError):
        esv._dedupe_vertex_coords([[0.0, 0.0, 0.0], [1.0]])


def test_bvh_pruning_matches_bruteforce_on_randomized_boxes() -> None:
    """Best-first BVH traversal never exceeds true distance and prunes far boxes."""
    rng = random.Random(939)
    boxes: list[tuple[float, float, float, float, float, float]] = []
    for index in range(250):
        cx = rng.uniform(-200.0, 200.0)
        cy = rng.uniform(-200.0, 200.0)
        cz = rng.uniform(-200.0, 200.0)
        hx = rng.uniform(0.2, 4.0)
        hy = rng.uniform(0.2, 4.0)
        hz = rng.uniform(0.2, 4.0)
        boxes.append((cx - hx, cy - hy, cz - hz, cx + hx, cy + hy, cz + hz))

    root = esv._build_bvh([(box, i) for i, box in enumerate(boxes)])
    assert root is not None
    assert esv._build_bvh([]) is None

    total_evals = 0
    for _ in range(80):
        point = (
            rng.uniform(-220.0, 220.0),
            rng.uniform(-220.0, 220.0),
            rng.uniform(-220.0, 220.0),
        )
        # True distance to each box is the exact point-to-AABB distance here.
        expected = min(esv._point_to_aabb_lower_bound(point, b) for b in boxes)
        evals = 0

        def _eval(idx: int, _best: float, _pt=point) -> float:
            nonlocal evals
            evals += 1
            return esv._point_to_aabb_lower_bound(_pt, boxes[idx])

        got = esv._bvh_best_first_distance(root, point, eval_item=_eval)
        assert got == pytest.approx(expected, abs=1e-12)
        total_evals += evals

    # On 250 spread-out boxes, BVH should prune the vast majority of candidates.
    assert total_evals < 80 * 40


def test_face_probe_lower_bound_is_o1_and_bspline_cost_defers_to_analytic() -> None:
    """_FaceProbe.lower_bound stays O(1) even with sub_boxes, and B-splines defer on ties."""
    box = (0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    sub_boxes = tuple((float(i), 0.0, 0.0, float(i + 1), 1.0, 1.0) for i in range(10))
    plane_probe = esv._FaceProbe(
        face=None, box=box, kind=1, params=(0.0, 0.0, 0.0, 0.0, 0.0, 1.0),
        edges=[None] * 6, edge_boxes=[], accel=None, surface_analysis=None,
        uv_bounds=(0.0, 1.0, 0.0, 1.0), tolerance=1e-6,
    )
    bs_probe = esv._FaceProbe(
        face=None, box=box, kind=6, params=(),
        edges=[None] * 4, edge_boxes=[], accel=None, surface_analysis=None,
        uv_bounds=(0.0, 1.0, 0.0, 1.0), tolerance=1e-6, sub_boxes=sub_boxes,
    )
    # B-spline tie-break cost must exceed analytic faces so cheap faces run first.
    assert bs_probe.cost > plane_probe.cost
    # lower_bound uses the face AABB directly (O(1)) rather than scanning all sub_boxes.
    assert bs_probe.lower_bound((5.0, 5.0, 5.0)) == 0.0
    assert bs_probe.lower_bound((13.0, 5.0, 5.0)) == pytest.approx(
        3.0 - esv._BND_BOX_SAFETY_MM
    )


def test_lazy_plane_probe_skips_edge_bvh_and_keeps_zero_cost() -> None:
    """Lazy PLANE probes carry no edge boxes/BVH and still compute O(1) bounds."""
    box = (0.0, 0.0, 0.0, 10.0, 10.0, 0.0)
    probe = esv._FaceProbe(
        face=None, box=box, kind=1, params=(0.0, 0.0, 0.0, 0.0, 0.0, 1.0),
        edges=[], edge_boxes=[], accel=None, surface_analysis=None,
        uv_bounds=(0.0, 0.0, 0.0, 0.0), tolerance=0.0, cost=0,
    )
    assert probe.edges == []
    assert probe.edge_boxes == []
    assert probe.edge_bvh is None
    assert probe.accel is None
    assert probe.torus_frame is None
    assert probe.cost == 0
    assert probe.lower_bound((5.0, 5.0, 4.0)) == pytest.approx(4.0 - 1e-9)


def test_per_face_edge_bvh_prunes_near_boundary_and_boundary_distance() -> None:
    """Per-face edge BVH prunes far edges in _bvh_any_within and _bvh_best_first_distance."""
    edge_boxes = [
        (float(i * 10), 0.0, 0.0, float(i * 10 + 1), 1.0, 1.0)
        for i in range(120)
    ]
    root = esv._build_bvh([(box, idx) for idx, box in enumerate(edge_boxes)])
    assert root is not None

    # Far away: 0 predicate calls.
    far_calls = 0

    def _far_pred(_idx: int) -> bool:
        nonlocal far_calls
        far_calls += 1
        return True

    assert not esv._bvh_any_within(root, (-50.0, 0.0, 0.0), 1e-3, _far_pred)
    assert far_calls == 0

    # Near edge 73 only: visits only a tiny subset of the 120 edges.
    near_calls = 0

    def _near_pred(idx: int) -> bool:
        nonlocal near_calls
        near_calls += 1
        return idx == 73

    assert esv._bvh_any_within(root, (730.5, 0.5, 0.0005), 1e-3, _near_pred)
    assert 1 <= near_calls <= 8

    # initial_best smaller than every box distance prunes the whole tree in O(1).
    eval_calls = 0

    def _eval(idx: int, _best: float) -> float:
        nonlocal eval_calls
        eval_calls += 1
        return esv._point_to_aabb_lower_bound((730.5, 5.0, 0.0), edge_boxes[idx])

    pruned = esv._bvh_best_first_distance(
        root, (730.5, 5.0, 0.0), eval_item=_eval, initial_best=1.0
    )
    assert pruned == 1.0
    assert eval_calls == 0

    exact = esv._bvh_best_first_distance(
        root, (730.5, 5.0, 0.0), eval_item=_eval, initial_best=10.0
    )
    assert exact == pytest.approx(4.0, abs=1e-12)
    assert 1 <= eval_calls <= 8


def test_torus_project_accuracy_and_degenerate_fallbacks() -> None:
    """Closed-form torus projection is exact on ring tori and fails closed on degeneracies."""
    # Standard ring torus centered at origin, axis +Z, R=12, r=3.
    frame = (
        0.0, 0.0, 0.0,
        1.0, 0.0, 0.0,
        0.0, 1.0, 0.0,
        0.0, 0.0, 1.0,
        12.0, 3.0,
    )
    # Point at (17, 0, 0): closest point on outer equator (15, 0, 0), dist = 2.0, u=0, v=0.
    proj = esv._torus_project(frame, (17.0, 0.0, 0.0))
    assert proj is not None
    dist, closest, u, v = proj
    assert dist == pytest.approx(2.0, abs=1e-12)
    assert closest == pytest.approx((15.0, 0.0, 0.0), abs=1e-12)
    assert u == pytest.approx(0.0, abs=1e-12)
    assert v == pytest.approx(0.0, abs=1e-12)

    # Point inside the tube at (12, 0, 1): closest point (12, 0, 3), dist = 2.0, v=pi/2.
    proj_in = esv._torus_project(frame, (12.0, 0.0, 1.0))
    assert proj_in is not None
    assert proj_in[0] == pytest.approx(2.0, abs=1e-12)
    assert proj_in[1] == pytest.approx((12.0, 0.0, 3.0), abs=1e-12)

    # Degenerate fallbacks must return None (fail closed to _authoritative):
    # 1. On / near torus symmetry axis (rho <= tol)
    assert esv._torus_project(frame, (0.0, 0.0, 5.0)) is None
    assert esv._torus_project(frame, (1e-8, 0.0, 5.0)) is None
    # 2. On / near tube centerline (s <= tol)
    assert esv._torus_project(frame, (12.0, 0.0, 0.0)) is None
    assert esv._torus_project(frame, (12.0, 0.0, 1e-8)) is None
    # 3. Non-finite coordinates
    assert esv._torus_project(frame, (math.nan, 0.0, 0.0)) is None
    assert esv._torus_project(frame, (math.inf, 0.0, 0.0)) is None
    # 4. Spindle / horn torus (R <= r + tol)
    spindle = frame[:-2] + (3.0, 3.0)
    assert esv._torus_project(spindle, (10.0, 0.0, 0.0)) is None


def test_cone_lower_bound_never_exceeds_true_distance() -> None:
    """Closed-form cone lower bound is 0 on the surface and conservative everywhere."""
    rng = random.Random(5805)
    for _ in range(120):
        apex = (
            rng.uniform(-50.0, 50.0),
            rng.uniform(-50.0, 50.0),
            rng.uniform(-50.0, 50.0),
        )
        raw_axis = (rng.gauss(0.0, 1.0), rng.gauss(0.0, 1.0), rng.gauss(0.0, 1.0))
        norm = math.sqrt(sum(c * c for c in raw_axis))
        if norm < 1e-6:
            continue
        axis = tuple(c / norm for c in raw_axis)
        # Build an orthonormal basis (u, v, axis) for sampling points on the cone.
        ref = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
        ux = axis[1] * ref[2] - axis[2] * ref[1]
        uy = axis[2] * ref[0] - axis[0] * ref[2]
        uz = axis[0] * ref[1] - axis[1] * ref[0]
        un = math.sqrt(ux * ux + uy * uy + uz * uz)
        u = (ux / un, uy / un, uz / un)
        v = (
            axis[1] * u[2] - axis[2] * u[1],
            axis[2] * u[0] - axis[0] * u[2],
            axis[0] * u[1] - axis[1] * u[0],
        )

        alpha = rng.uniform(0.05, 1.45)
        params = (
            apex[0], apex[1], apex[2],
            axis[0], axis[1], axis[2],
            math.cos(alpha), math.sin(alpha),
        )

        # Points lying on either nappe of the cone must have ~0 lower bound.
        for s in (-12.0, -3.5, 0.0, 4.2, 18.0):
            theta = rng.uniform(0.0, 2.0 * math.pi)
            rad = abs(s) * math.tan(alpha)
            on_cone = (
                apex[0] + s * axis[0] + rad * (math.cos(theta) * u[0] + math.sin(theta) * v[0]),
                apex[1] + s * axis[1] + rad * (math.cos(theta) * u[1] + math.sin(theta) * v[1]),
                apex[2] + s * axis[2] + rad * (math.cos(theta) * u[2] + math.sin(theta) * v[2]),
            )
            assert esv._surface_lower_bound(5, params, on_cone) <= 1e-11

        # For random query points, the lower bound must never exceed true distance.
        point = (
            rng.uniform(-80.0, 80.0),
            rng.uniform(-80.0, 80.0),
            rng.uniform(-80.0, 80.0),
        )
        lower = esv._surface_lower_bound(5, params, point)
        assert lower >= 0.0
        for _ in range(30):
            s = rng.uniform(-30.0, 30.0)
            theta = rng.uniform(0.0, 2.0 * math.pi)
            rad = abs(s) * math.tan(alpha)
            sample = (
                apex[0] + s * axis[0] + rad * (math.cos(theta) * u[0] + math.sin(theta) * v[0]),
                apex[1] + s * axis[1] + rad * (math.cos(theta) * u[1] + math.sin(theta) * v[1]),
                apex[2] + s * axis[2] + rad * (math.cos(theta) * u[2] + math.sin(theta) * v[2]),
            )
            assert lower <= math.dist(point, sample) + 1e-11


def test_rule1_parser_preserves_comments_quotes_and_multiline() -> None:
    """Bulk regex Rule 1 scanner preserves STEP comment, quote, and multi-line rules."""
    step = (
        "ISO-10303-21;\n"
        "HEADER;\n"
        "/* leading comment with 'quotes' and ; */\n"
        "FILE_DESCRIPTION(('desc;with''quote''and/*not comment*/'),'2;1');\n"
        "ENDSEC;\n"
        "DATA;\n"
        "#1 = CARTESIAN_POINT('it''s \\'escaped\\' \\\\ /* keep */;', (0.,0.,0.));\n"
        "/* mid-file comment */\n"
        "#2 = PLANE(\n"
        "  'multi;line',\n"
        "  #10\n"
        ");\n"
        "#3 = ( B_SPLINE_SURFACE_WITH_KNOTS('s',2,((#1)),UNSPECIFIED.,.F.,.F.,2)\n"
        "       RATIONAL_B_SPLINE_SURFACE(((1.))) );\n"
        "#4 = ADVANCED_FACE('face[0] decoded rms=0 max=0',(#5),#2,.T.);\n"
        "/* trailing unterminated comment"
    )
    stripped = esv._strip_comments(step)
    assert "leading comment" not in stripped
    assert "mid-file comment" not in stripped
    assert "trailing unterminated" not in stripped
    assert "/*not comment*/" in stripped
    assert "/* keep */" in stripped

    records = esv.parse_step_records(step)
    assert set(records) == {1, 2, 3, 4}
    assert records[1].names == ("CARTESIAN_POINT",)
    assert "/* keep */;" in records[1].body
    assert records[2].names == ("PLANE",)
    assert records[3].names == (
        "B_SPLINE_SURFACE_WITH_KNOTS",
        "RATIONAL_B_SPLINE_SURFACE",
    )
    assert records[4].names == ("ADVANCED_FACE",)
    outcome = esv.analyze_rule1(step)
    assert outcome.ok and outcome.n_faces == 1 and outcome.by_surface == {"PLANE": 1}


def test_rule1_parser_25k_faces_performance() -> None:
    """25,000-face STEP file parses accurately and well under the 15s budget."""
    lines = [
        "ISO-10303-21;\nHEADER;\n/* 25k-face benchmark */\nENDSEC;\nDATA;\n",
        "#1 = CARTESIAN_POINT('',(0.,0.,0.));\n",
        "#2 = DIRECTION('',(0.,0.,1.));\n",
        "#3 = DIRECTION('',(1.,0.,0.));\n",
        "#4 = AXIS2_PLACEMENT_3D('',#1,#2,#3);\n",
        "#6 = EDGE_LOOP('',());\n",
        "#7 = FACE_OUTER_BOUND('',#6,.T.);\n",
    ]
    for i in range(25_000):
        rid = 100 + i * 2
        lines.append(f"#{rid} = PLANE('',#4);\n")
        lines.append(
            f"#{rid + 1} = ADVANCED_FACE('face[{i}] fitted rms=0 max=0',(#7),#{rid},.T.);\n"
        )
    lines.append("ENDSEC;\nEND-ISO-10303-21;\n")
    text = "".join(lines)

    started = time.perf_counter()
    outcome = esv.analyze_rule1(text)
    elapsed = time.perf_counter() - started
    assert outcome.ok
    assert outcome.n_faces == 25_000
    assert outcome.by_surface == {"PLANE": 25_000}
    assert elapsed < 5.0, f"25k-face Rule 1 parse took {elapsed:.2f}s"


# ---------------------------------------------------------------------------
# OCCT-gated equivalence against the naive reference
# ---------------------------------------------------------------------------

_OCCT_CASES = textwrap.dedent(
    """
    import importlib.util
    import json
    import math
    import sys

    from OCP.BRep import BRep_Builder
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBuilderAPI import (
        BRepBuilderAPI_MakeFace,
        BRepBuilderAPI_MakeVertex,
        BRepBuilderAPI_Transform,
    )
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepPrimAPI import (
        BRepPrimAPI_MakeBox,
        BRepPrimAPI_MakeCone,
        BRepPrimAPI_MakeCylinder,
        BRepPrimAPI_MakeSphere,
        BRepPrimAPI_MakeTorus,
    )
    from OCP.collections import Array2_gp_Pnt
    from OCP.GeomAPI import GeomAPI_PointsToBSplineSurface
    from OCP.Geom import (
        Geom_ConicalSurface,
        Geom_CylindricalSurface,
        Geom_SphericalSurface,
        Geom_ToroidalSurface,
    )
    from OCP.gp import gp_Ax1, gp_Ax2, gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS, TopoDS_Compound

    spec = importlib.util.spec_from_file_location("esv_perf_snippet", __SCRIPT__)
    module = importlib.util.module_from_spec(spec)
    sys.modules["esv_perf_snippet"] = module
    spec.loader.exec_module(module)


    def faces_of(shape):
        faces = []
        explorer = TopExp_Explorer(shape, TopAbs_FACE)
        while explorer.More():
            faces.append(TopoDS.Face(explorer.Current()))
            explorer.Next()
        return faces


    def compound_of(faces):
        compound = TopoDS_Compound()
        builder = BRep_Builder()
        builder.MakeCompound(compound)
        for face in faces:
            builder.Add(compound, face)
        return compound


    def naive_max(vertices, compound):
        worst = 0.0
        for xyz in vertices:
            vertex = BRepBuilderAPI_MakeVertex(
                gp_Pnt(float(xyz[0]), float(xyz[1]), float(xyz[2]))
            ).Vertex()
            distance = BRepExtrema_DistShapeShape(vertex, compound)
            if not distance.IsDone():
                raise RuntimeError("naive distance failed")
            worst = max(worst, distance.Value())
        return worst


    def check(case, vertices, faces):
        if module._prepare_face_probes(faces) is None:
            raise RuntimeError("accelerated probes unavailable for " + case)
        compound = compound_of(faces)
        naive = naive_max(vertices, compound)
        fast = module._max_vertex_face_distance(vertices, faces, compound)
        return {"case": case, "naive": naive, "fast": fast, "diff": abs(fast - naive)}


    def bbox_grid(shape, n=4, margin=0.2):
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib

        box = Bnd_Box()
        BRepBndLib.Add_s(shape, box, False)
        xmin, ymin, zmin, xmax, ymax, zmax = (
            box.GetXMin(), box.GetYMin(), box.GetZMin(),
            box.GetXMax(), box.GetYMax(), box.GetZMax(),
        )
        dx, dy, dz = xmax - xmin, ymax - ymin, zmax - zmin
        pad = max(dx, dy, dz) * margin
        points = []
        for ix in range(n):
            for iy in range(n):
                for iz in range(n):
                    points.append([
                        xmin - pad + (dx + 2 * pad) * ix / (n - 1),
                        ymin - pad + (dy + 2 * pad) * iy / (n - 1),
                        zmin - pad + (dz + 2 * pad) * iz / (n - 1),
                    ])
        return points


    def surface_points(shape, n=6):
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib

        box = Bnd_Box()
        BRepBndLib.Add_s(shape, box, False)
        xmin, ymin, zmin, xmax, ymax, zmax = (
            box.GetXMin(), box.GetYMin(), box.GetZMin(),
            box.GetXMax(), box.GetYMax(), box.GetZMax(),
        )
        points = []
        for ix in range(n):
            for iy in range(n):
                points.append([xmin + (xmax - xmin) * ix / (n - 1),
                               ymin + (ymax - ymin) * iy / (n - 1), zmax])
                points.append([xmin + (xmax - xmin) * ix / (n - 1),
                               ymin + (ymax - ymin) * iy / (n - 1), zmin])
        return points


    def bspline_face():
        poles = Array2_gp_Pnt(1, 4, 1, 4)
        for row in range(1, 5):
            for col in range(1, 5):
                x = float(col - 1) * 10.0
                y = float(row - 1) * 10.0
                z = 2.0 * ((col - 2.5) ** 2 + (row - 2.5) ** 2) / 10.0
                poles.SetValue(row, col, gp_Pnt(x, y, z))
        surface = GeomAPI_PointsToBSplineSurface(poles).Surface()
        maker = BRepBuilderAPI_MakeFace(surface, 1e-7)
        if not maker.IsDone():
            raise RuntimeError("B-spline face construction failed")
        return maker.Face()


    def cylinder_with_holes():
        shape = BRepPrimAPI_MakeCylinder(10.0, 20.0).Shape()
        for index in range(3):
            angle = 2.0 * math.pi * index / 3.0
            box = BRepPrimAPI_MakeBox(gp_Pnt(8.0, -1.5, 9.0), 6.0, 3.0, 2.0).Shape()
            transform = gp_Trsf()
            transform.SetRotation(
                gp_Ax1(gp_Pnt(0.0, 0.0, 0.0), gp_Dir(0.0, 0.0, 1.0)), angle
            )
            box = BRepBuilderAPI_Transform(box, transform, True).Shape()
            cut = BRepAlgoAPI_Cut(shape, box)
            if not cut.IsDone():
                raise RuntimeError("cylinder cut failed")
            shape = cut.Shape()
        return shape


    def plate_with_hole():
        plate = BRepPrimAPI_MakeBox(60.0, 40.0, 10.0).Shape()
        axis = gp_Ax2(gp_Pnt(30.0, 20.0, -5.0), gp_Dir(0.0, 0.0, 1.0))
        drill = BRepPrimAPI_MakeCylinder(axis, 8.0, 20.0).Shape()
        cut = BRepAlgoAPI_Cut(plate, drill)
        if not cut.IsDone():
            raise RuntimeError("boolean cut failed")
        return cut.Shape()


    cases = []
    cube = BRepPrimAPI_MakeBox(10.0, 10.0, 10.0).Shape()
    cube_vertices = surface_points(cube) + bbox_grid(cube)
    cases.append(check("cube", cube_vertices, faces_of(cube)))

    cylinder = BRepPrimAPI_MakeCylinder(5.0, 20.0).Shape()
    cases.append(check("cylinder", bbox_grid(cylinder), faces_of(cylinder)))

    holed_cylinder = cylinder_with_holes()
    cases.append(
        check(
            "cylinder_with_holes",
            bbox_grid(holed_cylinder, n=5),
            faces_of(holed_cylinder),
        )
    )

    plate = plate_with_hole()
    plate_vertices = bbox_grid(plate)
    plate_vertices += [[30.0 + 8.0 * math.cos(angle), 20.0 + 8.0 * math.sin(angle), 5.0]
                       for angle in (0.0, 1.3, 2.7, 4.4, 5.9)]
    cases.append(check("plate_with_hole", plate_vertices, faces_of(plate)))

    for name, shape in (
        ("cone", BRepPrimAPI_MakeCone(8.0, 3.0, 15.0).Shape()),
        ("sphere", BRepPrimAPI_MakeSphere(9.0).Shape()),
        ("torus", BRepPrimAPI_MakeTorus(12.0, 3.0).Shape()),
    ):
        cases.append(check(name, bbox_grid(shape), faces_of(shape)))

    spline = bspline_face()
    spline_probes = module._prepare_face_probes([spline])
    if not spline_probes or spline_probes[0].kind != 6 or not spline_probes[0].sub_boxes:
        raise RuntimeError("B-spline sub_boxes missing")
    cases.append(check("bspline_face", bbox_grid(spline, n=5), [spline]))

    # Multi-turn helical B-spline face (representative of spring/screw parts).
    nu, nv = 24, 6
    hpoles = Array2_gp_Pnt(1, nu, 1, nv)
    for iu in range(1, nu + 1):
        theta = 2.0 * math.pi * 3.0 * (iu - 1) / (nu - 1)
        cx, cy, cz = 15.0 * math.cos(theta), 15.0 * math.sin(theta), 6.0 * theta / (2.0 * math.pi)
        rx, ry = math.cos(theta), math.sin(theta)
        for iv in range(1, nv + 1):
            phi = 2.0 * math.pi * (iv - 1) / (nv - 1)
            hpoles.SetValue(
                iu,
                iv,
                gp_Pnt(
                    cx + 1.5 * math.cos(phi) * rx,
                    cy + 1.5 * math.cos(phi) * ry,
                    cz + 1.5 * math.sin(phi),
                ),
            )
    helix_surf = GeomAPI_PointsToBSplineSurface(hpoles).Surface()
    helix_face = BRepBuilderAPI_MakeFace(helix_surf, 1e-7).Face()
    helix_probes = module._prepare_face_probes([helix_face])
    if not helix_probes or len(helix_probes[0].sub_boxes) <= 1:
        raise RuntimeError("helical B-spline sub_boxes missing")
    # Every clipped sub-box must lie inside the trimmed face AABB.
    hbox = helix_probes[0].box
    for sb in helix_probes[0].sub_boxes:
        if (
            sb[0] < hbox[0] - 1e-12 or sb[1] < hbox[1] - 1e-12 or sb[2] < hbox[2] - 1e-12
            or sb[3] > hbox[3] + 1e-12 or sb[4] > hbox[4] + 1e-12 or sb[5] > hbox[5] + 1e-12
        ):
            raise RuntimeError("helical B-spline sub_box not clipped to face AABB")
    if helix_probes[0].accel is not None:
        raise RuntimeError("B-spline face should not enable slow untrimmed accel")
    cases.append(check("helical_bspline", bbox_grid(helix_face, n=4), [helix_face]))

    # Translated/rotated cone (exercises kind == 5 analytic cone bound with TopLoc_Location).
    cone_trsf = gp_Trsf()
    cone_trsf.SetRotation(gp_Ax1(gp_Pnt(3.0, -4.0, 2.0), gp_Dir(1.0, 2.0, 3.0)), 0.85)
    moved_cone = BRepBuilderAPI_Transform(
        BRepPrimAPI_MakeCone(8.0, 3.0, 15.0).Shape(), cone_trsf, False
    ).Shape()
    moved_cone_faces = faces_of(moved_cone)
    cone_probes = module._prepare_face_probes(moved_cone_faces)
    if not cone_probes or not any(p.kind == 5 for p in cone_probes):
        raise RuntimeError("cone analytic kind == 5 missing")
    cases.append(check("moved_cone", bbox_grid(moved_cone), moved_cone_faces))

    # Faces of more than half a turn that start late in the turn (#1242): the
    # points inside them were measured to the edge of the face.  The fast way
    # is for faces with many edges, and here it also runs with four.
    fewest_edges, module._MIN_ACCEL_EDGES = module._MIN_ACCEL_EDGES, 1
    frame = gp_Ax3(gp_Pnt(0.0, 0.0, 0.0), gp_Dir(0.0, 0.0, 1.0))
    for name, surface, bounds in (
        ("wide_cylinder", Geom_CylindricalSurface(frame, 49.9), (4.03, 7.48, -1.7, 5.3)),
        ("wide_cone", Geom_ConicalSurface(frame, 0.4, 20.0), (4.03, 8.9, 0.0, 9.0)),
        ("wide_sphere", Geom_SphericalSurface(frame, 9.0), (3.5, 9.5, -1.0, 1.0)),
        ("wide_torus", Geom_ToroidalSurface(frame, 12.0, 3.0), (4.5, 8.5, 4.03, 7.9)),
    ):
        maker = BRepBuilderAPI_MakeFace(surface, *bounds, 1e-7)
        u0, u1, v0, v1 = bounds
        inside = []
        for a in range(1, 12):
            for b in range(1, 12):
                point = surface.Value(u0 + (u1 - u0) * a / 12, v0 + (v1 - v0) * b / 12)
                inside.append([point.X(), point.Y(), point.Z()])
        for point in inside:
            case = check(name, [point], [maker.Face()])
            if case["diff"] > 1e-9:
                break
        cases.append(case)
    module._MIN_ACCEL_EDGES = fewest_edges

    duplicated = [list(point) for point in cube_vertices for _ in range(3)]
    cases.append(check("duplicate_vertices", duplicated, faces_of(cube)))

    displaced = [list(point) for point in cube_vertices]
    displaced.append([5.0, 5.0, 10.01])
    cases.append(check("displaced_0_01", displaced, faces_of(cube)))
    displaced = [list(point) for point in cube_vertices]
    displaced.append([5.0, 5.0, 10.002])
    cases.append(check("displaced_0_002", displaced, faces_of(cube)))

    # Perforated trimmed B-spline face with >= 36 trim edges: must NOT enable
    # untrimmed-face accel (a wavy B-spline can have a closer interior local
    # minimum than any boundary edge), and must still match naive distance.
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    from OCP.BRepLib import BRepLib
    from OCP.Geom2d import Geom2d_Circle
    from OCP.gp import gp_Ax2d, gp_Dir2d, gp_Pnt2d

    perf_poles = Array2_gp_Pnt(1, 4, 1, 4)
    for row in range(1, 5):
        for col in range(1, 5):
            px = float(col - 1) * 40.0
            py = float(row - 1) * 40.0
            pz = 3.0 * math.sin(px / 40.0) * math.cos(py / 40.0)
            perf_poles.SetValue(row, col, gp_Pnt(px, py, pz))
    perf_surf = GeomAPI_PointsToBSplineSurface(perf_poles).Surface()
    pu0, pu1, pv0, pv1 = perf_surf.Bounds()
    perf_maker = BRepBuilderAPI_MakeFace(perf_surf, pu0, pu1, pv0, pv1, 1e-7)
    for ix in range(6):
        for iy in range(6):
            cu = pu0 + (pu1 - pu0) * (ix + 1) / 7.0
            cv = pv0 + (pv1 - pv0) * (iy + 1) / 7.0
            rad = min(pu1 - pu0, pv1 - pv0) * 0.03
            circ2d = Geom2d_Circle(gp_Ax2d(gp_Pnt2d(cu, cv), gp_Dir2d(1.0, 0.0)), rad)
            hole_edge = BRepBuilderAPI_MakeEdge(circ2d, perf_surf).Edge()
            hole_wire = BRepBuilderAPI_MakeWire(hole_edge).Wire()
            hole_wire.Reverse()
            perf_maker.Add(hole_wire)
    perf_face = perf_maker.Face()
    BRepLib.BuildCurves3d_s(perf_face)
    perf_probes = module._prepare_face_probes([perf_face])
    if (
        not perf_probes
        or perf_probes[0].kind != 6
        or perf_probes[0].accel is not None
        or perf_probes[0].fclass is not None
        or perf_probes[0].edge_bvh is not None
        or not perf_probes[0].sub_boxes
    ):
        raise RuntimeError("perforated B-spline must not enable untrimmed accel")
    cases.append(check("perforated_bspline", bbox_grid(perf_face, n=4), [perf_face]))

    # High-edge trimmed cylinder (>= 12 trim edges): verify untrimmed accel +
    # cached TopolTool classifier + ParOnFaceS2 + per-face edge BVH are enabled and exact.
    holed_cyl_probes = module._prepare_face_probes(faces_of(holed_cylinder))
    if not holed_cyl_probes or not any(
        p.kind == 2 and p.accel is not None and p.fclass is not None and p.edge_bvh is not None
        for p in holed_cyl_probes
    ):
        raise RuntimeError("high-edge cylinder accel + fclass + edge_bvh not enabled")

    # 12-torus solid/compound (exercises validated closed-form torus projection).
    torus_faces = []
    for tidx in range(12):
        angle = 2.0 * math.pi * tidx / 12.0
        t_frame = gp_Ax3(
            gp_Pnt(30.0 * math.cos(angle), 30.0 * math.sin(angle), float(tidx) * 2.0),
            gp_Dir(math.cos(angle), math.sin(angle), 0.5),
        )
        t_surf = Geom_ToroidalSurface(t_frame, 10.0, 2.5)
        t_face = BRepBuilderAPI_MakeFace(t_surf, 0.3, 4.8, 0.2, 5.1, 1e-7).Face()
        torus_faces.append(t_face)
    torus_probes = module._prepare_face_probes(torus_faces)
    if (
        not torus_probes
        or not all(
            p.kind == 4 and p.torus_frame is not None and p.fclass is not None and p.edge_bvh is not None
            for p in torus_probes
        )
    ):
        raise RuntimeError("12-torus closed-form fast path not enabled")
    torus_compound = compound_of(torus_faces)
    torus_pts = bbox_grid(torus_compound, n=4)
    # Include axis and tube-centerline points to exercise fail-closed fallbacks.
    torus_pts.extend([[30.0, 0.0, 0.0], [40.0, 0.0, 0.0]])
    cases.append(check("twelve_torus_solid", torus_pts, torus_faces))

    # Large planar solid (60+ planar faces): verify lazy PLANE probe setup skips
    # edges/edge_boxes/edge_bvh and matches naive distance.
    planar_faces = []
    for pidx in range(12):
        step_box = BRepPrimAPI_MakeBox(
            gp_Pnt(float(pidx) * 12.0, 0.0, 0.0), 10.0, 10.0, 10.0
        ).Shape()
        planar_faces.extend(faces_of(step_box))
    planar_probes = module._prepare_face_probes(planar_faces)
    if (
        not planar_probes
        or not all(
            p.kind == 1 and not p.edges and not p.edge_boxes and p.edge_bvh is None
            for p in planar_probes
        )
    ):
        raise RuntimeError("large planar solid did not use lazy PLANE probe setup")
    cases.append(
        check("large_planar_solid", bbox_grid(compound_of(planar_faces), n=4), planar_faces)
    )

    print(json.dumps(cases))
    """
)


def _run_occt_cases() -> list[dict[str, object]]:
    python = esv._resolve_occ_python(None)
    snippet = _OCCT_CASES.replace("__SCRIPT__", repr(str(SCRIPT)))
    proc = subprocess.run(
        [str(python), "-c", snippet],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=REPO_ROOT,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return json.loads(proc.stdout)


@requires_occt
def test_fast_distance_matches_naive_reference() -> None:
    cases = _run_occt_cases()
    assert {case["case"] for case in cases} >= {
        "cube",
        "cylinder",
        "cylinder_with_holes",
        "plate_with_hole",
        "cone",
        "sphere",
        "torus",
        "bspline_face",
        "helical_bspline",
        "moved_cone",
        "wide_cylinder",
        "wide_cone",
        "wide_sphere",
        "wide_torus",
        "duplicate_vertices",
        "displaced_0_01",
        "displaced_0_002",
        "perforated_bspline",
        "twelve_torus_solid",
        "large_planar_solid",
    }
    for case in cases:
        assert math.isfinite(float(case["naive"])), case
        assert float(case["diff"]) <= 1e-9, case


@requires_occt
def test_occt_facts_emits_stage_timings_and_single_solid_volume(tmp_path: Path) -> None:
    """_occt_facts emits all 6 stage timings and deduplicates single-solid volume."""
    python = esv._resolve_occ_python(None)
    step_path = tmp_path / "cube.step"
    snippet = textwrap.dedent(
        f"""
        import importlib.util, json, sys
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

        box = BRepPrimAPI_MakeBox(10.0, 10.0, 10.0).Shape()
        writer = STEPControl_Writer()
        writer.Transfer(box, STEPControl_AsIs)
        writer.Write({str(step_path)!r})

        spec = importlib.util.spec_from_file_location("esv_stage", {str(SCRIPT)!r})
        mod = importlib.util.module_from_spec(spec)
        sys.modules["esv_stage"] = mod
        spec.loader.exec_module(mod)

        verts = [[0.0, 0.0, 0.0], [10.0, 10.0, 10.0], [5.0, 5.0, 0.0]]
        facts = mod._occt_facts({str(step_path)!r}, verts, None, 1000.0)
        print(json.dumps(facts))
        """
    )
    proc = subprocess.run(
        [str(python), "-c", snippet],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=REPO_ROOT,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    json_lines = [line for line in proc.stdout.splitlines() if line.startswith("{")]
    assert json_lines, proc.stdout + proc.stderr
    facts = json.loads(json_lines[-1])
    assert facts["n_solids"] == 1
    assert facts["per_solid_volumes"] == [facts["volume_mm3"]]
    assert facts["volume_mm3"] == pytest.approx(1000.0, rel=1e-6)
    for key in (
        "read_ms",
        "brepcheck_ms",
        "free_bounds_ms",
        "volume_ms",
        "probe_setup_ms",
        "distance_ms",
    ):
        assert key in facts, f"missing timing field {key}"
        assert isinstance(facts[key], (int, float))
        assert math.isfinite(facts[key]) and facts[key] >= 0.0
