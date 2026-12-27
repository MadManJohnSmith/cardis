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


def test_surface_lower_bound_cone_conservative() -> None:
    """Closed-form cone lower bound is zero on the cone and <= true distance."""
    theta = math.radians(30.0)
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    params = (0.0, 0.0, 0.0, 0.0, 0.0, 1.0, cos_t, sin_t)
    # Points on both nappes have 0 distance.
    for z in (-10.0, 0.0, 5.0, 12.0):
        r = abs(z) * math.tan(theta)
        assert esv._surface_lower_bound(5, params, (r, 0.0, z)) == pytest.approx(0.0, abs=1e-12)
        assert esv._surface_lower_bound(5, params, (0.0, -r, z)) == pytest.approx(0.0, abs=1e-12)
    # Point on the axis at z=10 has perpendicular distance 10 * sin(theta).
    assert esv._surface_lower_bound(5, params, (0.0, 0.0, 10.0)) == pytest.approx(10.0 * sin_t)
    # Point in z=0 plane at r=10 has perpendicular distance 10 * cos(theta).
    assert esv._surface_lower_bound(5, params, (10.0, 0.0, 0.0)) == pytest.approx(10.0 * cos_t)


def _make_stub_probe(
    box: tuple[float, float, float, float, float, float],
    *,
    cost: int = 4,
    kind: int = 0,
    params: tuple[float, ...] = (),
) -> object:
    return esv._FaceProbe(
        face=None,
        box=box,
        kind=kind,
        params=params,
        edges=[None] * cost,
        edge_boxes=[],
        accel=None,
        surface_analysis=None,
        uv_bounds=(0.0, 0.0, 0.0, 0.0),
        tolerance=1e-7,
    )


def test_bvh_matches_bruteforce_random_and_degenerate_coplanar() -> None:
    """BVH returns identical nearest-face distances and tie-break order as brute force."""
    rng = random.Random(939)
    probes = []
    # 120 random 3D boxes with varying costs
    for _ in range(120):
        x0 = rng.uniform(-50.0, 50.0)
        y0 = rng.uniform(-50.0, 50.0)
        z0 = rng.uniform(-50.0, 50.0)
        box = (x0, y0, z0, x0 + rng.uniform(0.1, 8.0), y0 + rng.uniform(0.1, 8.0), z0 + rng.uniform(0.1, 8.0))
        probes.append(_make_stub_probe(box, cost=rng.choice([3, 4, 8, 16])))
    # 30 degenerate coplanar/identical-centroid boxes on z = 0
    for idx in range(30):
        half = 1.0 + (idx % 5) * 0.5
        box = (-half, -half, 0.0, half, half, 0.0)
        probes.append(_make_stub_probe(box, cost=(idx % 7) + 1))

    bvh = esv._FaceBVH(probes)
    queries = [
        (rng.uniform(-60.0, 60.0), rng.uniform(-60.0, 60.0), rng.uniform(-60.0, 60.0))
        for _ in range(80)
    ] + [(0.0, 0.0, 0.0), (0.0, 0.0, 1e-4), (0.25, -0.25, 0.0)]

    for point in queries:
        # Reference brute-force scan with identical (lower_bound, cost) order
        lbs = [p.lower_bound(point) for p in probes]
        order = sorted(range(len(probes)), key=lambda i: (lbs[i], probes[i].cost, i))
        brute_best = math.inf
        brute_first_eval: list[int] = []
        for idx in order:
            if lbs[idx] >= brute_best:
                break
            brute_first_eval.append(idx)
            d = esv._point_to_aabb_lower_bound(point, probes[idx].box)
            if d < brute_best:
                brute_best = d
                if brute_best == 0.0:
                    break

        bvh_eval: list[int] = []
        probe_to_idx = {id(p): i for i, p in enumerate(probes)}

        def eval_probe(probe, best, stop_at):
            bvh_eval.append(probe_to_idx[id(probe)])
            return esv._point_to_aabb_lower_bound(point, probe.box)

        bvh_best = bvh.query_distance(point, eval_probe, stop_at=0.0)
        assert bvh_best == pytest.approx(brute_best, abs=1e-12)
        assert bvh_eval[0] == brute_first_eval[0]


def test_bvh_high_face_count_synthetic_benchmark_under_2s() -> None:
    """25,154-face, 13,599-vertex synthetic benchmark completes in < 2.0s."""
    n_faces = 25_154
    n_vertices = 13_599
    side = int(round(n_faces ** (1.0 / 3.0))) + 1
    probes = []
    for idx in range(n_faces):
        ix = idx % side
        iy = (idx // side) % side
        iz = idx // (side * side)
        x0, y0, z0 = ix * 2.0, iy * 2.0, iz * 2.0
        box = (x0, y0, z0, x0 + 1.0, y0 + 1.0, z0 + 1e-6)
        probes.append(
            _make_stub_probe(box, cost=4, kind=1, params=(x0, y0, z0, 0.0, 0.0, 1.0))
        )
    vertices = []
    for idx in range(n_vertices):
        b = probes[(idx * 7) % n_faces].box
        vertices.append((0.5 * (b[0] + b[3]), 0.5 * (b[1] + b[4]), b[2] + 1e-5))

    started = time.perf_counter()
    bvh = esv._FaceBVH(probes)
    worst = 0.0
    for coord in vertices:
        dist = bvh.query_distance(
            coord,
            lambda probe, best, stop_at: esv._point_to_aabb_lower_bound(coord, probe.box),
            stop_at=worst,
        )
        if dist > worst:
            worst = dist
    elapsed = time.perf_counter() - started
    assert worst == pytest.approx(9e-6, abs=1e-9)
    assert elapsed < 2.0, f"25,154-face x 13,599-vertex BVH benchmark took {elapsed:.3f}s"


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


    def multipatch_bspline_face():
        poles = Array2_gp_Pnt(1, 8, 1, 8)
        for row in range(1, 9):
            for col in range(1, 9):
                x = float(col - 1) * 10.0
                y = float(row - 1) * 10.0
                z = 3.0 * math.sin(col * 0.7) * math.cos(row * 0.6)
                poles.SetValue(row, col, gp_Pnt(x, y, z))
        surface = GeomAPI_PointsToBSplineSurface(poles).Surface()
        maker = BRepBuilderAPI_MakeFace(surface, 1e-7)
        if not maker.IsDone():
            raise RuntimeError("multi-patch B-spline face construction failed")
        return maker.Face(), surface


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
    cases.append(check("bspline_face", bbox_grid(spline, n=5), [spline]))

    mp_face, mp_surf = multipatch_bspline_face()
    mp_probes = module._prepare_face_probes([mp_face])
    if not mp_probes or not mp_probes[0].bspline_patches:
        raise RuntimeError("multi-patch B-spline acceleration did not activate")
    u0, u1, v0, v1 = mp_probes[0].uv_bounds
    mp_vertices = bbox_grid(mp_face, n=4)
    for iu in range(1, 6):
        for iv in range(1, 6):
            p = mp_surf.Value(u0 + (u1 - u0) * iu / 6.0, v0 + (v1 - v0) * iv / 6.0)
            mp_vertices.append([p.X(), p.Y(), p.Z() + 0.0005])
    cases.append(check("multipatch_bspline", mp_vertices, [mp_face]))

    # Displaced vertices near the 1e-3 mm Rule 3 threshold on B-spline.
    p_mid = mp_surf.Value(0.5 * (u0 + u1), 0.5 * (v0 + v1))
    for label, delta in (
        ("bspline_near_threshold_below", 0.0009),
        ("bspline_near_threshold_above", 0.0012),
    ):
        verts = [[p_mid.X(), p_mid.Y(), p_mid.Z() + delta]]
        cases.append(check(label, verts, [mp_face]))

    # Verify cone analytic kind=5 and curved low-edge acceleration activate.
    cone_faces = faces_of(BRepPrimAPI_MakeCone(8.0, 3.0, 15.0).Shape())
    cone_probes = module._prepare_face_probes(cone_faces)
    if not any(p.kind == 5 and p.accel is not None for p in cone_probes):
        raise RuntimeError("cone analytic + accel did not activate")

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
        "multipatch_bspline",
        "bspline_near_threshold_below",
        "bspline_near_threshold_above",
        "wide_cylinder",
        "wide_cone",
        "wide_sphere",
        "wide_torus",
        "duplicate_vertices",
        "displaced_0_01",
        "displaced_0_002",
    }
    for case in cases:
        assert math.isfinite(float(case["naive"])), case
        assert float(case["diff"]) <= 1e-9, case
