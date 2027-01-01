"""Exact planar solids: topology, AP214 emission and real-OCCT validation.

The synthetic fixtures exercise the seven cp-06 families: a translated
cube (``X = -4682 mm``), an L prism, plates with one and two through
holes, a box with an internal cubic cavity (``BREP_WITH_VOIDS``), two
disjoint closed cubes plus an open sheet that must be dropped, and a
pinch case.  Every emitted file is read by the independent OpenCASCADE
kernel installed at ``~/.local/share/catpart-occ``; the validation is
skipped only when that interpreter is absent (CI), never on a host that
has it (``gallifrey`` must run 0 skipped).

The negative tests run everywhere: unit refusal, open shell, a corner
moved ``0.01 mm`` and the 3x3 refit precision bound.
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from catpart.brep.exact_solid import (
    FaceGroup,
    FaceSurface,
    build_shell_topology,
    extract_closed_components,
    extract_face_boundary_loops,
    render_exact_solid_step,
)

OCC_PYTHON = Path.home() / ".local/share/catpart-occ/bin/python"
OCC_AVAILABLE = OCC_PYTHON.is_file()
requires_occ = pytest.mark.skipif(
    not OCC_AVAILABLE,
    reason="independent OCCT interpreter not installed at ~/.local/share/catpart-occ",
)

# ---------------------------------------------------------------------------
# Synthetic mesh builder
# ---------------------------------------------------------------------------

Point = tuple[float, float, float]
Triangle = tuple[Point, Point, Point]


def _cross(a: Point, b: Point) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _unit(vector: Point) -> Point:
    length = math.sqrt(sum(component * component for component in vector))
    assert length > 0.0
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _frame(normal: Point) -> tuple[Point, Point]:
    axes = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    candidate = min(axes, key=lambda axis: (abs(sum(axis[i] * normal[i] for i in range(3))), axis))
    u = _unit(_cross(candidate, normal))
    v = _cross(normal, u)
    return u, v


def _ordered_quad(points: list[Point], normal: Point) -> list[Point]:
    u, v = _frame(normal)
    center = (
        sum(point[0] for point in points) / len(points),
        sum(point[1] for point in points) / len(points),
        sum(point[2] for point in points) / len(points),
    )
    return sorted(
        points,
        key=lambda point: math.atan2(
            sum((point[i] - center[i]) * v[i] for i in range(3)),
            sum((point[i] - center[i]) * u[i] for i in range(3)),
        ),
    )


class _Mesh:
    """Coordinate-welding triangle mesh with face groups and plane surfaces."""

    def __init__(self) -> None:
        self.vertices: list[Point] = []
        self._index: dict[tuple[float, float, float], int] = {}
        self.groups: list[FaceGroup] = []
        self.surfaces: dict[int, FaceSurface] = {}
        self._next_face = 0

    def vertex(self, point: Point) -> int:
        key = tuple(round(float(component), 9) for component in point)
        index = self._index.get(key)
        if index is None:
            index = len(self.vertices)
            self._index[key] = index
            self.vertices.append(tuple(float(component) for component in point))
        return index

    def add_face(
        self,
        triangles: list[Triangle],
        normal: Point,
        origin: Point,
        *,
        provenance: str = "record",
        invert: bool = False,
    ) -> int:
        face_id = self._next_face
        self._next_face += 1
        corners: list[tuple[int, int, int]] = []
        for a, b, c in triangles:
            ia, ib, ic = self.vertex(a), self.vertex(b), self.vertex(c)
            corners.append((ia, ic, ib) if invert else (ia, ib, ic))
        self.groups.append(
            FaceGroup(
                face_id=face_id,
                component_id=0,
                triangles=tuple(corners),
                provenance=provenance,
            )
        )
        self.surfaces[face_id] = FaceSurface(
            entity="PLANE",
            params={"origin": origin, "normal": normal},
            same_sense=True,
            provenance="fitted",
            rms_mm=0.0,
            max_mm=0.0,
        )
        return face_id

    def add_quads(
        self,
        quads: list[list[Point]],
        normal: Point,
        origin: Point,
        *,
        provenance: str = "record",
        invert: bool = False,
    ) -> int:
        triangles: list[Triangle] = []
        for quad in quads:
            ordered = _ordered_quad(quad, normal)
            triangles.append((ordered[0], ordered[1], ordered[2]))
            triangles.append((ordered[0], ordered[2], ordered[3]))
        return self.add_face(
            triangles,
            normal,
            origin,
            provenance=provenance,
            invert=invert,
        )

    def add_box(
        self,
        origin: Point,
        size: Point,
        *,
        invert: bool = False,
        provenance: str = "record",
    ) -> None:
        x0, y0, z0 = origin
        x1, y1, z1 = origin[0] + size[0], origin[1] + size[1], origin[2] + size[2]
        self.add_quads(
            [[(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)]],
            (0.0, 0.0, -1.0),
            (0.0, 0.0, z0),
            provenance=provenance,
            invert=invert,
        )
        self.add_quads(
            [[(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]],
            (0.0, 0.0, 1.0),
            (0.0, 0.0, z1),
            provenance=provenance,
            invert=invert,
        )
        self.add_quads(
            [[(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]],
            (0.0, -1.0, 0.0),
            (0.0, y0, 0.0),
            provenance=provenance,
            invert=invert,
        )
        self.add_quads(
            [[(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]],
            (0.0, 1.0, 0.0),
            (0.0, y1, 0.0),
            provenance=provenance,
            invert=invert,
        )
        self.add_quads(
            [[(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)]],
            (-1.0, 0.0, 0.0),
            (x0, 0.0, 0.0),
            provenance=provenance,
            invert=invert,
        )
        self.add_quads(
            [[(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)]],
            (1.0, 0.0, 0.0),
            (x1, 0.0, 0.0),
            provenance=provenance,
            invert=invert,
        )


def _cells_quads(
    cells: set[tuple[int, int]],
    xs: list[float],
    ys: list[float],
    z: float,
) -> list[list[Point]]:
    quads: list[list[Point]] = []
    for ix, iy in sorted(cells):
        x0, x1 = xs[ix], xs[ix + 1]
        y0, y1 = ys[iy], ys[iy + 1]
        quads.append([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)])
    return quads


def _extruded_cells(
    cells: set[tuple[int, int]],
    xs: list[float],
    ys: list[float],
    z0: float,
    z1: float,
) -> _Mesh:
    mesh = _Mesh()
    mesh.add_quads(
        _cells_quads(cells, xs, ys, z1), (0.0, 0.0, 1.0), (0.0, 0.0, z1)
    )
    mesh.add_quads(
        _cells_quads(cells, xs, ys, z0), (0.0, 0.0, -1.0), (0.0, 0.0, z0)
    )
    side_groups: dict[tuple[str, float, float], list[list[Point]]] = {}
    for ix, iy in sorted(cells):
        x0, x1 = xs[ix], xs[ix + 1]
        y0, y1 = ys[iy], ys[iy + 1]
        if (ix - 1, iy) not in cells:
            key = ("x", x0, -1.0)
            side_groups.setdefault(key, []).append(
                [(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)]
            )
        if (ix + 1, iy) not in cells:
            key = ("x", x1, 1.0)
            side_groups.setdefault(key, []).append(
                [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)]
            )
        if (ix, iy - 1) not in cells:
            key = ("y", y0, -1.0)
            side_groups.setdefault(key, []).append(
                [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]
            )
        if (ix, iy + 1) not in cells:
            key = ("y", y1, 1.0)
            side_groups.setdefault(key, []).append(
                [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]
            )
    for (axis, coordinate, sign), quads in sorted(side_groups.items()):
        normal = (sign, 0.0, 0.0) if axis == "x" else (0.0, sign, 0.0)
        origin = quads[0][0]
        mesh.add_quads(quads, normal, origin)
    return mesh


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _cube(offset: float = 0.0) -> _Mesh:
    mesh = _Mesh()
    mesh.add_box((offset, 0.0, 0.0), (10.0, 10.0, 10.0))
    return mesh


def _oblique_cube() -> _Mesh:
    """A rotated cube far from the origin: non-axis-aligned 3x3 corners."""

    def rotate(point: Point) -> Point:
        x, y, z = point
        az, ay = 0.37, -0.21
        x, y, z = x * math.cos(ay) + z * math.sin(ay), y, -x * math.sin(ay) + z * math.cos(ay)
        x, y = x * math.cos(az) - y * math.sin(az), x * math.sin(az) + y * math.cos(az)
        return (x - 4682.0, y + 1000.0, z + 500.0)

    def rotate_direction(vector: Point) -> Point:
        origin = rotate((0.0, 0.0, 0.0))
        tip = rotate(vector)
        return (tip[0] - origin[0], tip[1] - origin[1], tip[2] - origin[2])

    mesh = _Mesh()
    faces = [
        ([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)], (0.0, 0.0, -1.0)),
        ([(0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)], (0.0, 0.0, 1.0)),
        ([(0, 0, 0), (10, 0, 0), (10, 0, 10), (0, 0, 10)], (0.0, -1.0, 0.0)),
        ([(0, 10, 0), (10, 10, 0), (10, 10, 10), (0, 10, 10)], (0.0, 1.0, 0.0)),
        ([(0, 0, 0), (0, 10, 0), (0, 10, 10), (0, 0, 10)], (-1.0, 0.0, 0.0)),
        ([(10, 0, 0), (10, 10, 0), (10, 10, 10), (10, 0, 10)], (1.0, 0.0, 0.0)),
    ]
    for corners, normal in faces:
        transformed = [rotate(point) for point in corners]
        mesh.add_quads(
            [transformed], rotate_direction(normal), transformed[0]
        )
    return mesh


def _l_prism() -> _Mesh:
    xs = [0.0, 5.0, 10.0]
    ys = [0.0, 5.0, 10.0]
    return _extruded_cells({(0, 0), (1, 0), (0, 1)}, xs, ys, 0.0, 10.0)


def _plate_one_hole() -> _Mesh:
    xs = [0.0, 3.0, 7.0, 10.0]
    ys = [0.0, 3.0, 7.0, 10.0]
    cells = {
        (ix, iy) for ix in range(3) for iy in range(3) if (ix, iy) != (1, 1)
    }
    return _extruded_cells(cells, xs, ys, 0.0, 2.0)


def _plate_two_holes() -> _Mesh:
    xs = [0.0, 2.0, 4.0, 6.0, 8.0, 10.0]
    ys = [0.0, 2.0, 4.0, 6.0, 8.0, 10.0]
    cells = {
        (ix, iy) for ix in range(5) for iy in range(5) if (ix, iy) not in {(1, 1), (3, 3)}
    }
    return _extruded_cells(cells, xs, ys, 0.0, 2.0)


def _plate_pinch_holes() -> _Mesh:
    xs = [0.0, 2.0, 4.0, 6.0, 8.0, 10.0]
    ys = [0.0, 2.0, 4.0, 6.0, 8.0, 10.0]
    cells = {
        (ix, iy) for ix in range(5) for iy in range(5) if (ix, iy) not in {(1, 1), (2, 2)}
    }
    return _extruded_cells(cells, xs, ys, 0.0, 2.0)


def _cavity_box() -> _Mesh:
    mesh = _Mesh()
    mesh.add_box((0.0, 0.0, 0.0), (20.0, 20.0, 20.0))
    mesh.add_box((5.0, 5.0, 5.0), (10.0, 10.0, 10.0), invert=True)
    return mesh


def _two_cubes_and_open_sheet() -> _Mesh:
    mesh = _Mesh()
    mesh.add_box((0.0, 0.0, 0.0), (5.0, 5.0, 5.0))
    mesh.add_box((10.0, 0.0, 0.0), (5.0, 5.0, 5.0))
    # The sheet shares only the (5, 0, 5) vertex with the first cube: the
    # components are edge-connected, so the open sheet is dropped without
    # dragging the closed body with it.
    mesh.add_quads(
        [[(5.0, 0.0, 5.0), (9.0, 0.0, 5.0), (9.0, 0.0, 9.0), (5.0, 0.0, 9.0)]],
        (0.0, 1.0, 0.0),
        (5.0, 0.0, 5.0),
        provenance="segmented",
    )
    return mesh


def _vertex_pinch_box() -> _Mesh:
    """A 10x10x10 box with two 2x2x5 notches that touch at one point.

    Notch 1 opens on the top face (``z=10``, depth 5); notch 2 opens on
    the bottom face (``z=0``, depth 5).  Their floors/ceilings meet only
    at ``(4, 4, 5)``: the shell is edge-manifold but its vertex link is
    disconnected, which is the pinch case the topology walk must keep.
    """
    mesh = _Mesh()
    xs = [0.0, 2.0, 4.0, 6.0, 10.0]
    ys = [0.0, 2.0, 4.0, 6.0, 10.0]
    cells = {(ix, iy) for ix in range(4) for iy in range(4)}
    top_cells = cells - {(1, 1)}       # hole [2,4] x [2,4] at z=10
    bottom_cells = cells - {(2, 2)}    # hole [4,6] x [4,6] at z=0
    mesh.add_quads(
        _cells_quads(top_cells, xs, ys, 10.0),
        (0.0, 0.0, 1.0),
        (0.0, 0.0, 10.0),
    )
    mesh.add_quads(
        _cells_quads(bottom_cells, xs, ys, 0.0),
        (0.0, 0.0, -1.0),
        (0.0, 0.0, 0.0),
    )
    # Outer walls, split at the shared grid so top and bottom face
    # boundaries are conforming.
    quads: list[list[Point]] = []
    for index in range(4):
        x0, x1 = xs[index], xs[index + 1]
        quads.append([(x0, 0.0, 0.0), (x1, 0.0, 0.0), (x1, 0.0, 10.0), (x0, 0.0, 10.0)])
    mesh.add_quads(quads, (0.0, -1.0, 0.0), (0.0, 0.0, 0.0))
    quads = []
    for index in range(4):
        x0, x1 = xs[index], xs[index + 1]
        quads.append(
            [(x0, 10.0, 0.0), (x1, 10.0, 0.0), (x1, 10.0, 10.0), (x0, 10.0, 10.0)]
        )
    mesh.add_quads(quads, (0.0, 1.0, 0.0), (0.0, 10.0, 0.0))
    quads = []
    for index in range(4):
        y0, y1 = ys[index], ys[index + 1]
        quads.append([(0.0, y0, 0.0), (0.0, y1, 0.0), (0.0, y1, 10.0), (0.0, y0, 10.0)])
    mesh.add_quads(quads, (-1.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    quads = []
    for index in range(4):
        y0, y1 = ys[index], ys[index + 1]
        quads.append(
            [(10.0, y0, 0.0), (10.0, y1, 0.0), (10.0, y1, 10.0), (10.0, y0, 10.0)]
        )
    mesh.add_quads(quads, (1.0, 0.0, 0.0), (10.0, 0.0, 0.0))
    # Top notch walls (material outside, normal points into the notch).
    mesh.add_quads(
        [[(2.0, 2.0, 5.0), (2.0, 4.0, 5.0), (2.0, 4.0, 10.0), (2.0, 2.0, 10.0)]],
        (1.0, 0.0, 0.0),
        (2.0, 2.0, 5.0),
    )
    mesh.add_quads(
        [[(4.0, 2.0, 5.0), (4.0, 4.0, 5.0), (4.0, 4.0, 10.0), (4.0, 2.0, 10.0)]],
        (-1.0, 0.0, 0.0),
        (4.0, 2.0, 5.0),
    )
    mesh.add_quads(
        [[(2.0, 2.0, 5.0), (4.0, 2.0, 5.0), (4.0, 2.0, 10.0), (2.0, 2.0, 10.0)]],
        (0.0, 1.0, 0.0),
        (2.0, 2.0, 5.0),
    )
    mesh.add_quads(
        [[(2.0, 4.0, 5.0), (4.0, 4.0, 5.0), (4.0, 4.0, 10.0), (2.0, 4.0, 10.0)]],
        (0.0, -1.0, 0.0),
        (2.0, 4.0, 5.0),
    )
    mesh.add_quads(
        [[(2.0, 2.0, 5.0), (4.0, 2.0, 5.0), (4.0, 4.0, 5.0), (2.0, 4.0, 5.0)]],
        (0.0, 0.0, 1.0),
        (2.0, 2.0, 5.0),
    )
    # Bottom notch walls.
    mesh.add_quads(
        [[(4.0, 4.0, 0.0), (4.0, 6.0, 0.0), (4.0, 6.0, 5.0), (4.0, 4.0, 5.0)]],
        (1.0, 0.0, 0.0),
        (4.0, 4.0, 0.0),
    )
    mesh.add_quads(
        [[(6.0, 4.0, 0.0), (6.0, 6.0, 0.0), (6.0, 6.0, 5.0), (6.0, 4.0, 5.0)]],
        (-1.0, 0.0, 0.0),
        (6.0, 4.0, 0.0),
    )
    mesh.add_quads(
        [[(4.0, 4.0, 0.0), (6.0, 4.0, 0.0), (6.0, 4.0, 5.0), (4.0, 4.0, 5.0)]],
        (0.0, 1.0, 0.0),
        (4.0, 4.0, 0.0),
    )
    mesh.add_quads(
        [[(4.0, 6.0, 0.0), (6.0, 6.0, 0.0), (6.0, 6.0, 5.0), (4.0, 6.0, 5.0)]],
        (0.0, -1.0, 0.0),
        (4.0, 6.0, 0.0),
    )
    mesh.add_quads(
        [[(4.0, 4.0, 5.0), (6.0, 4.0, 5.0), (6.0, 6.0, 5.0), (4.0, 6.0, 5.0)]],
        (0.0, 0.0, -1.0),
        (4.0, 4.0, 5.0),
    )
    return mesh


FIXTURES = {
    "cube": (_cube, 1, 1000.0),
    "l_prism": (_l_prism, 1, 750.0),
    "plate_one_hole": (_plate_one_hole, 1, 168.0),
    "plate_two_holes": (_plate_two_holes, 1, 184.0),
    "cavity_box": (_cavity_box, 1, 7000.0),
    "two_cubes_and_open_sheet": (_two_cubes_and_open_sheet, 2, 250.0),
    "vertex_pinch_box": (_vertex_pinch_box, 1, 960.0),
}


# ---------------------------------------------------------------------------
# OCCT subprocess validation
# ---------------------------------------------------------------------------

_OCC_SCRIPT = r"""
import json
import sys

from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_EDGE, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.gp import gp_Pnt

step_path, vertices_path = sys.argv[1], sys.argv[2]
vertices = json.load(open(vertices_path, "r", encoding="utf-8"))
result = {}
reader = STEPControl_Reader()
status = reader.ReadFile(step_path)
result["ret_done"] = status == IFSelect_RetDone
result["status"] = str(status)
if result["ret_done"]:
    result["roots"] = int(reader.TransferRoots())
    shape = reader.OneShape()
    result["valid"] = bool(BRepCheck_Analyzer(shape).IsValid())
    count = 0
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        count += 1
        explorer.Next()
    result["n_solids"] = count
    free = ShapeAnalysis_FreeBounds(shape)
    edges = 0
    for compound in (free.GetOpenWires(), free.GetClosedWires()):
        explorer = TopExp_Explorer(compound, TopAbs_EDGE)
        while explorer.More():
            edges += 1
            explorer.Next()
    result["free_edges"] = edges
    properties = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, properties)
    result["volume"] = float(properties.Mass())
    maximum = 0.0
    for x, y, z in vertices:
        vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(float(x), float(y), float(z))).Vertex()
        distance = BRepExtrema_DistShapeShape(vertex, shape)
        distance.Perform()
        maximum = max(maximum, float(distance.Value()))
    result["max_vertex_distance"] = maximum
print(json.dumps(result, sort_keys=True))
"""


def _occ_validate(
    tmp_path: Path,
    step_text: str,
    vertices: list[Point],
) -> dict[str, object]:
    step_path = tmp_path / "solid.stp"
    step_path.write_text(step_text, encoding="utf-8")
    vertices_path = tmp_path / "vertices.json"
    vertices_path.write_text(json.dumps(vertices), encoding="utf-8")
    completed = subprocess.run(
        [str(OCC_PYTHON), "-c", _OCC_SCRIPT, str(step_path), str(vertices_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    assert result["ret_done"], result
    return result


@pytest.mark.parametrize("name", sorted(FIXTURES))
@requires_occ
def test_positive_solids_validate_against_real_occt(
    name: str, tmp_path: Path
) -> None:
    factory, expected_solids, expected_volume = FIXTURES[name]
    mesh = factory()
    extraction = extract_closed_components(mesh.vertices, mesh.groups)
    assert len(extraction.solids) == expected_solids, extraction.excluded
    if name == "two_cubes_and_open_sheet":
        assert [item.reason for item in extraction.excluded] == ["open"]
    else:
        assert not extraction.excluded, extraction.excluded

    mesh_volume = sum(
        solid.outer.signed_volume
        + sum(void.signed_volume for void in solid.voids)
        for solid in extraction.solids
    )
    assert mesh_volume == pytest.approx(expected_volume, rel=1e-12)

    export = render_exact_solid_step(mesh.vertices, mesh.groups, mesh.surfaces)
    assert export.refusal is None, (export.refusal, export.metadata["annotations"])
    assert export.step_text
    assert len(export.metadata["sha256"]) == 64

    indices: set[int] = set()
    for solid in extraction.solids:
        indices.update(solid.outer.vertex_indices)
        for void in solid.voids:
            indices.update(void.vertex_indices)
    vertices = [mesh.vertices[index] for index in sorted(indices)]
    result = _occ_validate(tmp_path, export.step_text, vertices)

    assert result["roots"] >= 1
    assert result["n_solids"] == expected_solids, result
    assert result["valid"] is True, result
    assert result["free_edges"] == 0, result
    assert result["volume"] > 0.0
    relative = abs(float(result["volume"]) - mesh_volume) / abs(mesh_volume)
    assert relative <= 1e-6, (result, mesh_volume)
    assert float(result["max_vertex_distance"]) <= 1e-3, result


@requires_occ
def test_offset_cube_validates_against_real_occt(tmp_path: Path) -> None:
    mesh = _cube(-4682.0)
    export = render_exact_solid_step(mesh.vertices, mesh.groups, mesh.surfaces)
    assert export.refusal is None
    result = _occ_validate(tmp_path, export.step_text, list(mesh.vertices))
    assert result["n_solids"] == 1
    assert result["valid"] is True
    assert result["free_edges"] == 0
    relative = abs(float(result["volume"]) - 1000.0) / 1000.0
    assert relative <= 1e-6
    assert float(result["max_vertex_distance"]) <= 1e-3


def test_cavity_box_emits_brep_with_voids() -> None:
    mesh = _cavity_box()
    export = render_exact_solid_step(mesh.vertices, mesh.groups, mesh.surfaces)
    assert export.refusal is None
    assert "BREP_WITH_VOIDS" in export.step_text
    assert "ORIENTED_CLOSED_SHELL" in export.step_text
    assert export.metadata["entity_counts"]["BREP_WITH_VOIDS"] == 1
    assert export.metadata["entity_counts"]["ORIENTED_CLOSED_SHELL"] == 1


def test_two_disjoint_cubes_rescue_closed_components() -> None:
    mesh = _two_cubes_and_open_sheet()
    extraction = extract_closed_components(mesh.vertices, mesh.groups)
    assert len(extraction.solids) == 2
    assert len(extraction.excluded) == 1
    assert extraction.excluded[0].reason == "open"
    export = render_exact_solid_step(mesh.vertices, mesh.groups, mesh.surfaces)
    assert export.refusal is None
    assert export.metadata["entity_counts"]["MANIFOLD_SOLID_BREP"] == 2


def test_cube_face_names_carry_provenance() -> None:
    mesh = _cube()
    export = render_exact_solid_step(mesh.vertices, mesh.groups, mesh.surfaces)
    assert export.refusal is None
    assert "face[0] fitted rms=0 max=0" in export.step_text
    assert "length_unit=MM is caller-supplied" in export.step_text
    assert "AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }" in export.step_text


# ---------------------------------------------------------------------------
# Topology units (always run)
# ---------------------------------------------------------------------------


def _pinched_lobes() -> tuple[list[Point], tuple[tuple[int, int, int], ...]]:
    """Two square patches that share one vertex index and no edge."""
    vertices = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (1.0, 1.0, 0.0),
        (0.0, 1.0, 0.0),
        (2.0, 1.0, 0.0),
        (2.0, 2.0, 0.0),
        (1.0, 2.0, 0.0),
    ]
    triangles = ((0, 1, 2), (0, 2, 3), (2, 4, 5), (2, 5, 6))
    return vertices, triangles


def test_pinch_face_boundary_loops_are_split_at_one_vertex() -> None:
    _, triangles = _pinched_lobes()
    loops = extract_face_boundary_loops(triangles)
    assert len(loops) == 2, loops
    assert [len(loop) for loop in loops] == [4, 4], loops
    assert set(loops[0]) & set(loops[1]) == {2}


def test_pinch_solid_is_excluded_as_non_manifold() -> None:
    """The literal through-hole pinch has a 4-face vertical edge.

    Its top-face boundary is one figure-eight loop visiting the pinch
    vertex twice; the fan walk is deterministic and does not merge the
    two disjoint material sectors.  The shell is refused by the strict
    edge-manifold law, which is why the OCCT-valid pinch fixture is a
    vertex pinch (two blind notches) instead of a through-hole contact.
    """
    mesh = _plate_pinch_holes()
    extraction = extract_closed_components(mesh.vertices, mesh.groups)
    assert extraction.solids == ()
    assert extraction.excluded
    assert extraction.excluded[0].reason in {"non-manifold", "not-oriented"}
    top = next(
        group
        for group in mesh.groups
        if mesh.surfaces[group.face_id].params["normal"] == (0.0, 0.0, 1.0)
    )
    loops = extract_face_boundary_loops(top.triangles)
    assert len(loops) == 2  # outer rectangle + one figure-eight hole loop
    figure_eight = min(loops, key=len)
    assert len(figure_eight) == len(set(figure_eight)) + 1  # the pinch repeats


def test_vertex_pinch_box_is_closed_and_oriented() -> None:
    mesh = _vertex_pinch_box()
    extraction = extract_closed_components(mesh.vertices, mesh.groups)
    assert len(extraction.solids) == 1
    assert not extraction.excluded
    assert extraction.solids[0].outer.signed_volume == pytest.approx(960.0)


def test_loop_orientation_outer_and_holes() -> None:
    mesh = _plate_two_holes()
    extraction = extract_closed_components(mesh.vertices, mesh.groups)
    topology = build_shell_topology(
        mesh.vertices, extraction.solids[0].outer, mesh.surfaces
    )
    top = next(
        face
        for face in topology.faces
        if face.surface.params["normal"] == (0.0, 0.0, 1.0)
    )
    assert len(top.loops) == 3
    outer = [loop for loop in top.loops if loop.is_outer]
    inner = [loop for loop in top.loops if not loop.is_outer]
    assert len(outer) == 1 and len(inner) == 2
    assert outer[0].signed_area > 0.0
    assert all(loop.signed_area < 0.0 for loop in inner)


def test_refit_3x3_precision_below_1e_11_mm() -> None:
    mesh = _oblique_cube()
    extraction = extract_closed_components(mesh.vertices, mesh.groups)
    assert len(extraction.solids) == 1
    topology = build_shell_topology(
        mesh.vertices, extraction.solids[0].outer, mesh.surfaces
    )
    assert 0.0 < topology.max_refit_mm < 1e-11
    assert topology.max_edge_deviation_mm < 1e-11


def test_flipped_plane_emits_negative_same_sense() -> None:
    mesh = _cube()
    surface = mesh.surfaces[1]
    normal = tuple(-component for component in surface.params["normal"])
    mesh.surfaces[1] = FaceSurface(
        entity="PLANE",
        params={"origin": surface.params["origin"], "normal": normal},
        same_sense=False,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )
    export = render_exact_solid_step(mesh.vertices, mesh.groups, mesh.surfaces)
    assert export.refusal is None
    face_lines = [line for line in export.step_text.splitlines() if line and "face[1]" in line]
    assert len(face_lines) == 1
    assert face_lines[0].endswith(".F.);")


def test_extract_closed_components_face_grouping_order_empty_and_split() -> None:
    """Single-pass grouping preserves face/triangle order, skips empty groups,
    and splits a shared FaceGroup across disjoint closed components."""
    mesh_a = _Mesh()
    mesh_a.add_box((0.0, 0.0, 0.0), (10.0, 10.0, 10.0))
    mesh_b = _Mesh()
    mesh_b.add_box((50.0, 0.0, 0.0), (10.0, 10.0, 10.0))

    vertices = list(mesh_a.vertices) + list(mesh_b.vertices)
    offset = len(mesh_a.vertices)
    b_groups_shifted = [
        tuple((a + offset, b + offset, c + offset) for a, b, c in group.triangles)
        for group in mesh_b.groups
    ]

    # Put empty groups at index 0 and in the middle, a FaceGroup split across
    # both cubes (with stored_normal), and non-monotonic face_ids to confirm
    # ShellComponent.faces is ordered by group index and preserves triangle order.
    split_triangles = mesh_a.groups[0].triangles + b_groups_shifted[0]
    groups: list[FaceGroup] = [
        FaceGroup(face_id=900, component_id=0, triangles=(), provenance="record"),
        FaceGroup(
            face_id=500,
            component_id=0,
            triangles=split_triangles,
            provenance="record",
            stored_normal=(0.0, 0.0, -1.0),
        ),
    ]
    for i in range(1, 6):
        groups.append(
            FaceGroup(
                face_id=100 - i,
                component_id=0,
                triangles=mesh_a.groups[i].triangles,
                provenance="record",
            )
        )
    groups.append(
        FaceGroup(face_id=901, component_id=0, triangles=(), provenance="record")
    )
    for i in range(1, 6):
        groups.append(
            FaceGroup(
                face_id=200 - i,
                component_id=0,
                triangles=b_groups_shifted[i],
                provenance="record",
            )
        )

    extraction = extract_closed_components(vertices, groups)
    assert not extraction.excluded
    assert len(extraction.solids) == 2

    solids = sorted(extraction.solids, key=lambda solid: solid.outer.bbox_min)
    outer_a, outer_b = solids[0].outer, solids[1].outer

    # Empty groups (indices 0 and 7) are omitted; remaining groups stay sorted by group index.
    assert [face.group for face in outer_a.faces] == [1, 2, 3, 4, 5, 6]
    assert [face.face_id for face in outer_a.faces] == [500, 99, 98, 97, 96, 95]
    assert outer_a.faces[0].triangles == mesh_a.groups[0].triangles
    assert outer_a.faces[0].stored_normal == (0.0, 0.0, -1.0)
    assert outer_a.faces[1].stored_normal is None
    for i in range(1, 6):
        assert outer_a.faces[i].triangles == mesh_a.groups[i].triangles

    assert [face.group for face in outer_b.faces] == [1, 8, 9, 10, 11, 12]
    assert [face.face_id for face in outer_b.faces] == [500, 199, 198, 197, 196, 195]
    assert outer_b.faces[0].triangles == b_groups_shifted[0]
    assert outer_b.faces[0].stored_normal == (0.0, 0.0, -1.0)
    for i in range(1, 6):
        assert outer_b.faces[i].triangles == b_groups_shifted[i]


def _watertight_torus(n_faces: int) -> tuple[list[Point], list[FaceGroup]]:
    """Build a closed, manifold torus mesh with ``n_faces`` groups (10 tris/face)."""
    n_v = 25  # 5 quads per face -> 5 faces per ring
    assert n_faces % 5 == 0
    n_u = n_faces // 5
    r_major, r_minor = 20.0, 5.0
    vertices: list[Point] = []
    for i in range(n_u):
        u = 2.0 * math.pi * i / n_u
        cu, su = math.cos(u), math.sin(u)
        for j in range(n_v):
            v = 2.0 * math.pi * j / n_v
            cv, sv = math.cos(v), math.sin(v)
            r = r_major + r_minor * cv
            vertices.append((r * cu, r * su, r_minor * sv))

    def vid(i: int, j: int) -> int:
        return (i % n_u) * n_v + (j % n_v)

    groups: list[FaceGroup] = []
    face_id = 0
    for i in range(n_u):
        for j0 in range(0, n_v, 5):
            tris: list[tuple[int, int, int]] = []
            for j in range(j0, j0 + 5):
                v00 = vid(i, j)
                v10 = vid(i + 1, j)
                v11 = vid(i + 1, j + 1)
                v01 = vid(i, j + 1)
                tris.append((v00, v10, v11))
                tris.append((v00, v11, v01))
            groups.append(
                FaceGroup(
                    face_id=face_id,
                    component_id=0,
                    triangles=tuple(tris),
                    provenance="record",
                )
            )
            face_id += 1
    return vertices, groups


def test_extract_closed_components_scales_linearly_with_face_count() -> None:
    """Guard against O(F * T) face-group scanning regressions."""
    import gc
    import sys
    import time

    # Warm up allocator / bytecode caches on a small mesh.
    warm_v, warm_g = _watertight_torus(100)
    extract_closed_components(warm_v, warm_g)

    small_v, small_g = _watertight_torus(500)
    large_v, large_g = _watertight_torus(2500)

    # Best of several alternating samples with the garbage collector off:
    # its passes grow with the whole test process's heap, not with this
    # code. CPU time of this thread, because a long sample is preempted more
    # often than a short one and wall time then inflates the ratio under load
    # (#1644). Windows keeps wall time: its thread clock ticks every 16 ms.
    clock = time.perf_counter if sys.platform == "win32" else time.thread_time
    t_small = t_large = float("inf")
    collecting = gc.isenabled()
    try:
        for _ in range(5):
            gc.collect()
            gc.disable()
            t0 = clock()
            small_res = extract_closed_components(small_v, small_g)
            t_small = min(t_small, clock() - t0)

            t0 = clock()
            large_res = extract_closed_components(large_v, large_g)
            t_large = min(t_large, clock() - t0)
            gc.enable()
    finally:
        if collecting:
            gc.enable()
        else:
            gc.disable()

    assert len(small_res.solids) == 1 and not small_res.excluded
    assert len(small_res.solids[0].outer.faces) == 500
    assert len(large_res.solids) == 1 and not large_res.excluded
    assert len(large_res.solids[0].outer.faces) == 2500
    assert len(large_res.solids[0].outer.triangles) == 25000

    # 5x more faces & triangles: O(T + F log F) scales ~5x-7x; O(F * T) scales ~16x-20x.
    ratio = t_large / max(t_small, 1e-6)
    assert ratio < 11.0, (
        f"extract_closed_components scaled {ratio:.2f}x from 500 to 2500 faces "
        f"({t_small * 1000:.1f} ms -> {t_large * 1000:.1f} ms); expected near-linear scaling"
    )


# ---------------------------------------------------------------------------
# Negatives (always run, no OCCT needed)
# ---------------------------------------------------------------------------


def test_negative_unit_undetermined() -> None:
    mesh = _cube()
    export = render_exact_solid_step(
        mesh.vertices, mesh.groups, mesh.surfaces, length_unit=None
    )
    assert export.refusal == "unit-undetermined"
    assert export.step_text == ""


def test_negative_unit_not_mm_is_refused() -> None:
    mesh = _cube()
    export = render_exact_solid_step(
        mesh.vertices, mesh.groups, mesh.surfaces, length_unit="M"
    )
    assert export.refusal == "unit-undetermined"
    assert export.step_text == ""


def test_negative_open_shell_has_no_closed_shell() -> None:
    mesh = _cube()
    mesh.groups.pop()
    export = render_exact_solid_step(mesh.vertices, mesh.groups, mesh.surfaces)
    assert export.refusal == "no-closed-shell"
    assert export.step_text == ""


def test_negative_corner_moved_0_01_mm() -> None:
    mesh = _cube()
    mesh.vertices[0] = (mesh.vertices[0][0] + 0.01, mesh.vertices[0][1], mesh.vertices[0][2])
    export = render_exact_solid_step(mesh.vertices, mesh.groups, mesh.surfaces)
    assert export.refusal == "corner-refit-shift-exceeded"
    assert export.step_text == ""


def test_negative_unsupported_surface() -> None:
    mesh = _cube()
    mesh.surfaces[0] = FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )
    export = render_exact_solid_step(mesh.vertices, mesh.groups, mesh.surfaces)
    assert export.refusal == "unsupported-surface"
    assert export.step_text == ""


def test_extract_closed_components_face_grouping_deterministic_equivalence() -> None:
    """Face grouping keeps ShellFaceGroup order and triangles, and renders deterministically."""
    mesh = _cavity_box()
    outer_groups = mesh.groups[:6]
    cavity_groups = mesh.groups[6:]
    interleaved: list[FaceGroup] = []
    for idx, (outer_group, cavity_group) in enumerate(zip(outer_groups, cavity_groups)):
        outer_normal = mesh.surfaces[outer_group.face_id].params["normal"]
        interleaved.append(
            FaceGroup(
                face_id=outer_group.face_id,
                component_id=outer_group.component_id,
                triangles=outer_group.triangles,
                provenance=outer_group.provenance,
                stored_normal=outer_normal if idx % 2 == 0 else None,
            )
        )
        interleaved.append(
            FaceGroup(
                face_id=cavity_group.face_id,
                component_id=cavity_group.component_id,
                triangles=cavity_group.triangles,
                provenance=cavity_group.provenance,
                stored_normal=(
                    None
                    if idx % 2 == 0
                    else mesh.surfaces[cavity_group.face_id].params["normal"]
                ),
            )
        )

    extraction = extract_closed_components(mesh.vertices, interleaved)
    assert len(extraction.solids) == 1
    assert len(extraction.solids[0].voids) == 1
    assert not extraction.excluded

    for shell in (extraction.solids[0].outer, extraction.solids[0].voids[0]):
        expected_groups = sorted({use.group for use in shell.triangles})
        assert [face.group for face in shell.faces] == expected_groups
        for face in shell.faces:
            expected_triangles = tuple(
                use.corners for use in shell.triangles if use.group == face.group
            )
            assert face.triangles == expected_triangles
            src = interleaved[face.group]
            expected_normal = tuple(src.stored_normal) if src.stored_normal else None
            assert face.stored_normal == expected_normal

    export_a = render_exact_solid_step(mesh.vertices, interleaved, mesh.surfaces)
    export_b = render_exact_solid_step(mesh.vertices, interleaved, mesh.surfaces)
    assert export_a.refusal is None
    assert export_a.step_text == export_b.step_text
    assert export_a.metadata["sha256"] == export_b.metadata["sha256"]
    assert export_a.metadata["sha256"] == hashlib.sha256(
        export_a.step_text.encode("utf-8")
    ).hexdigest()


def _subdivided_box_shell(
    origin: tuple[float, float, float],
    size: float,
    divs: int = 1,
    *,
    inward: bool = False,
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Closed box shell with ``12 * divs * divs`` triangles."""
    x0, y0, z0 = origin
    verts: list[tuple[float, float, float]] = []
    vmap: dict[tuple[int, int, int], int] = {}

    def vid(ix: int, iy: int, iz: int) -> int:
        key = (ix, iy, iz)
        index = vmap.get(key)
        if index is None:
            index = len(verts)
            vmap[key] = index
            verts.append(
                (
                    x0 + size * ix / divs,
                    y0 + size * iy / divs,
                    z0 + size * iz / divs,
                )
            )
        return index

    tris: list[tuple[int, int, int]] = []

    def add_quad(a: int, b: int, c: int, d: int) -> None:
        if inward:
            tris.append((a, c, b))
            tris.append((a, d, c))
        else:
            tris.append((a, b, c))
            tris.append((a, c, d))

    for i in range(divs):
        for j in range(divs):
            add_quad(vid(i, j, 0), vid(i, j + 1, 0), vid(i + 1, j + 1, 0), vid(i + 1, j, 0))
            add_quad(
                vid(i, j, divs), vid(i + 1, j, divs), vid(i + 1, j + 1, divs), vid(i, j + 1, divs)
            )
            add_quad(vid(i, 0, j), vid(i + 1, 0, j), vid(i + 1, 0, j + 1), vid(i, 0, j + 1))
            add_quad(
                vid(i, divs, j), vid(i, divs, j + 1), vid(i + 1, divs, j + 1), vid(i + 1, divs, j)
            )
            add_quad(vid(0, i, j), vid(0, i, j + 1), vid(0, i + 1, j + 1), vid(0, i + 1, j))
            add_quad(
                vid(divs, i, j), vid(divs, i + 1, j), vid(divs, i + 1, j + 1), vid(divs, i, j + 1)
            )
    return verts, tris


def test_shell_contains_precomputed_bbox_matches_default() -> None:
    """``_shell_contains`` accepts optional precomputed bounds and matches 4-arg behavior."""
    from catpart.brep.exact_solid import _bbox, _bbox_strictly_contains, _shell_contains

    vertices: list[tuple[float, float, float]] = []

    def add_box(
        origin: tuple[float, float, float], size: float, *, inward: bool = False
    ) -> tuple[list[tuple[int, int, int]], tuple[tuple[float, float, float], tuple[float, float, float]]]:
        v, t = _subdivided_box_shell(origin, size, divs=1, inward=inward)
        offset = len(vertices)
        vertices.extend(v)
        shifted = [(a + offset, b + offset, c + offset) for a, b, c in t]
        bbox = _bbox(vertices, [corner for tri in shifted for corner in tri])
        return shifted, bbox

    outer, outer_bbox = add_box((0.0, 0.0, 0.0), 10.0, inward=False)
    inner, inner_bbox = add_box((2.0, 2.0, 2.0), 6.0, inward=True)
    touching, touching_bbox = add_box((0.0, 2.0, 2.0), 6.0, inward=True)
    disjoint, disjoint_bbox = add_box((20.0, 0.0, 0.0), 6.0, inward=True)

    assert _bbox_strictly_contains(outer_bbox[0], outer_bbox[1], inner_bbox[0], inner_bbox[1])
    assert not _bbox_strictly_contains(
        outer_bbox[0], outer_bbox[1], touching_bbox[0], touching_bbox[1]
    )
    assert not _bbox_strictly_contains(
        outer_bbox[0], outer_bbox[1], disjoint_bbox[0], disjoint_bbox[1]
    )

    for candidate, candidate_bbox, expected in (
        (inner, inner_bbox, True),
        (touching, touching_bbox, False),
        (disjoint, disjoint_bbox, False),
    ):
        legacy = _shell_contains(vertices, outer, candidate, -216.0)
        precomputed = _shell_contains(
            vertices,
            outer,
            candidate,
            -216.0,
            outer_bbox=outer_bbox,
            inner_bbox=candidate_bbox,
        )
        assert legacy is expected
        assert precomputed is expected


def test_group_solids_precomputed_bbox_edge_cases() -> None:
    """Disjoint bodies, nested cavities, touching bounds, and orphan voids group identically."""
    vertices: list[tuple[float, float, float]] = []
    groups: list[FaceGroup] = []

    def append_box(
        origin: tuple[float, float, float], size: float, *, inward: bool = False
    ) -> None:
        v, t = _subdivided_box_shell(origin, size, divs=1, inward=inward)
        offset = len(vertices)
        vertices.extend(v)
        groups.append(
            FaceGroup(
                face_id=len(groups),
                component_id=0,
                triangles=tuple((a + offset, b + offset, c + offset) for a, b, c in t),
                provenance="record",
            )
        )

    # Disjoint solid A with cavity A_void
    append_box((0.0, 0.0, 0.0), 10.0, inward=False)
    append_box((2.0, 2.0, 2.0), 6.0, inward=True)
    # Concentric solids B_outer > B_inner > B_void (void must attach to B_inner)
    append_box((30.0, 0.0, 0.0), 20.0, inward=False)
    append_box((34.0, 4.0, 4.0), 12.0, inward=False)
    append_box((36.0, 6.0, 6.0), 8.0, inward=True)
    # Solid C with a negative shell touching x=70 plane (strict inequality rejects containment)
    append_box((70.0, 0.0, 0.0), 10.0, inward=False)
    append_box((70.0, 2.0, 2.0), 6.0, inward=True)
    # Orphan negative shell D with no overlapping positive shell
    append_box((100.0, 0.0, 0.0), 4.0, inward=True)

    extraction = extract_closed_components(vertices, groups)
    assert len(extraction.solids) == 4
    by_origin_x = {round(solid.outer.bbox_min[0]): solid for solid in extraction.solids}
    assert sorted(by_origin_x) == [0, 30, 34, 70]
    assert len(by_origin_x[0].voids) == 1
    assert round(by_origin_x[0].voids[0].bbox_min[0]) == 2
    assert len(by_origin_x[30].voids) == 0
    assert len(by_origin_x[34].voids) == 1
    assert round(by_origin_x[34].voids[0].bbox_min[0]) == 36
    assert len(by_origin_x[70].voids) == 0

    assert len(extraction.excluded) == 2
    assert all(item.reason == "void-without-outer" for item in extraction.excluded)


def test_group_solids_scales_linearly_with_disjoint_bodies() -> None:
    """Guard against O(N^2 * T) pairwise bbox/triangle scans in ``_group_solids``."""
    import time

    from catpart.brep.exact_solid import _group_solids

    def build_disjoint_bodies(count: int, divs: int = 4) -> tuple[list[tuple[float, float, float]], list[FaceGroup]]:
        verts: list[tuple[float, float, float]] = []
        face_groups: list[FaceGroup] = []
        for idx in range(count):
            ox = idx * 20.0
            for origin, size, inward in (
                ((ox, 0.0, 0.0), 10.0, False),
                ((ox + 2.0, 2.0, 2.0), 6.0, True),
            ):
                v, t = _subdivided_box_shell(origin, size, divs=divs, inward=inward)
                off = len(verts)
                verts.extend(v)
                face_groups.append(
                    FaceGroup(
                        face_id=len(face_groups),
                        component_id=0,
                        triangles=tuple((a + off, b + off, c + off) for a, b, c in t),
                        provenance="record",
                    )
                )
        return verts, face_groups

    def extract_shells(count: int):
        v, g = build_disjoint_bodies(count)
        res = extract_closed_components(v, g)
        shells = [shell for solid in res.solids for shell in (solid.outer, *solid.voids)]
        return v, shells

    # Warm up allocator / bytecode caches.
    warm_v, warm_shells = extract_shells(5)
    _group_solids(warm_shells, warm_v)

    small_v, small_shells = extract_shells(20)
    large_v, large_shells = extract_shells(80)

    t0 = time.perf_counter()
    small_solids, small_orphans = _group_solids(small_shells, small_v)
    t_small = time.perf_counter() - t0

    t0 = time.perf_counter()
    large_solids, large_orphans = _group_solids(large_shells, large_v)
    t_large = time.perf_counter() - t0

    assert len(small_solids) == 20 and not small_orphans
    assert all(len(solid.voids) == 1 for solid in small_solids)
    assert len(large_solids) == 80 and not large_orphans
    assert all(len(solid.voids) == 1 for solid in large_solids)

    # 4x more bodies (16x more pairs): precomputed AABB filtering scales ~4x;
    # O(N^2 * T) recomputing _bbox on every pair scaled ~14x-16x.
    ratio = t_large / max(t_small, 1e-6)
    assert ratio < 9.0, (
        f"_group_solids scaled {ratio:.2f}x from 20+20 to 80+80 shells "
        f"({t_small * 1000:.1f} ms -> {t_large * 1000:.1f} ms); expected near-linear scaling"
    )


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
