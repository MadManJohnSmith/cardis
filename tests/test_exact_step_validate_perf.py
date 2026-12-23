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
    cases.append(check("bspline_face", bbox_grid(spline, n=5), [spline]))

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
