"""Exact cylinders, analytic edge curves and real-OCCT validation (cp-07a).

The five synthetic fixtures exercise the cp-07a families:

1. a 360-degree cylinder (origin and ``X = -4682 mm``),
2. a plate with a round through hole (``same_sense=.F.`` cylinder),
3. a cylinder cut by a 30-degree oblique plane (``ELLIPSE`` edge),
4. a block with a quarter-cylinder G1 fillet (tangent plane/cylinder
   and edge, rank-deficient Gauss-Newton corner),
5. a T-cross lateral hole: ``CYLINDER cap CYLINDER`` projected
   ``B_SPLINE_CURVE_WITH_KNOTS`` rims on a 360-degree cylinder.

Every emitted file goes through the pre-registered exact-step metric
of ``scripts/triage/exact_step_validate.py``: rule 1 (lexical surface /
provenance names), rule 2 (``BRepCheck_Analyzer`` validity, zero free
bounds, one positive solid) and rule 3 (every tessellation vertex
within ``1e-3 mm`` of the faces, volume inside the declared
``chord_vol_tol_rel``), all through the persistent OCCT worker at
``~/.local/share/catpart-occ``.  The kernel tests are skipped only when
that interpreter is absent (CI); a host with it must run 0 skipped.

The unit tests run everywhere: Newton projection onto ``S1 cap S2``
below ``1e-10 mm``, ``CIRCLE``/``ELLIPSE`` short-vs-long arc sense by
the chain midpoint, and the cylinder chord-volume bound.
"""

from __future__ import annotations

import importlib.util
import math
import re
import sys
from pathlib import Path

import pytest

from catpart.brep.exact_solid import (
    ANALYTIC_EDGE_TOLERANCE_MM,
    FaceGroup,
    FaceSurface,
    _arc_covers,
    _build_edge_curve,
    _choose_arc_sense,
    _project_to_intersection,
    _refit_corner,
    _signed_distance_gradient,
    build_shell_topology,
    extract_closed_components,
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
Triangle = tuple[Point, Point, Point]


# ---------------------------------------------------------------------------
# Synthetic mesh builder
# ---------------------------------------------------------------------------


class _Mesh:
    """Coordinate-welding triangle mesh with per-face analytic surfaces."""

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
        entity: str,
        params: dict[str, object],
        *,
        same_sense: bool = True,
    ) -> int:
        face_id = self._next_face
        self._next_face += 1
        corners = []
        for a, b, c in triangles:
            corners.append((self.vertex(a), self.vertex(b), self.vertex(c)))
        self.groups.append(
            FaceGroup(
                face_id=face_id,
                component_id=0,
                triangles=tuple(corners),
                provenance="record",
            )
        )
        self.surfaces[face_id] = FaceSurface(
            entity=entity,
            params=params,
            same_sense=same_sense,
            provenance="decoded",
            rms_mm=0.0,
            max_mm=0.0,
        )
        return face_id

    def add_plane(
        self, triangles: list[Triangle], normal: Point, origin: Point
    ) -> int:
        return self.add_face(
            triangles, "PLANE", {"normal": normal, "origin": origin}
        )

    def add_cylinder(
        self,
        triangles: list[Triangle],
        origin: Point,
        axis: Point,
        radius: float,
        *,
        same_sense: bool = True,
    ) -> int:
        return self.add_face(
            triangles,
            "CYLINDRICAL_SURFACE",
            {"origin": origin, "axis": axis, "radius": radius},
            same_sense=same_sense,
        )


def _cross(a: Point, b: Point) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _unit(vector: Point) -> Point:
    length = math.sqrt(sum(component * component for component in vector))
    return tuple(component / length for component in vector)


def _quad(triangles: list[Triangle], points: list[Point], normal: Point) -> None:
    """Append two triangles of a convex quad, oriented by ``normal``."""
    p0, p1, p2, p3 = points
    candidates = [(p0, p1, p2), (p0, p2, p3)]
    for triangle in candidates:
        cross = _cross(
            (
                triangle[1][0] - triangle[0][0],
                triangle[1][1] - triangle[0][1],
                triangle[1][2] - triangle[0][2],
            ),
            (
                triangle[2][0] - triangle[0][0],
                triangle[2][1] - triangle[0][1],
                triangle[2][2] - triangle[0][2],
            ),
        )
        if sum(cross[i] * normal[i] for i in range(3)) < 0.0:
            triangles.append((triangle[0], triangle[2], triangle[1]))
        else:
            triangles.append(triangle)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _cylinder_360(offset: float = 0.0, n: int = 24, phase: float = 0.0) -> _Mesh:
    mesh = _Mesh()
    radius, height = 5.0, 20.0
    axis = (0.0, 0.0, 1.0)
    center = (offset, 0.0, 0.0)
    ring = [
        (
            offset + radius * math.cos(phase + 2.0 * math.pi * i / n),
            radius * math.sin(phase + 2.0 * math.pi * i / n),
            0.0,
        )
        for i in range(n)
    ]
    top = [(x, y, height) for x, y, _ in ring]
    lateral: list[Triangle] = []
    for i in range(n):
        j = (i + 1) % n
        b0, b1, t1, t0 = ring[i], ring[j], top[j], top[i]
        lateral.append((b0, b1, t1))
        lateral.append((b0, t1, t0))
    mesh.add_cylinder(lateral, center, axis, radius)
    center_bottom = (offset, 0.0, 0.0)
    center_top = (offset, 0.0, height)
    mesh.add_plane(
        [(center_top, top[i], top[(i + 1) % n]) for i in range(n)],
        (0.0, 0.0, 1.0),
        center_top,
    )
    mesh.add_plane(
        [(center_bottom, ring[(i + 1) % n], ring[i]) for i in range(n)],
        (0.0, 0.0, -1.0),
        center_bottom,
    )
    return mesh


def _plate_round_hole(
    n: int = 24,
    length: float = 100.0,
    width: float = 60.0,
    height: float = 10.0,
    radius: float = 8.0,
) -> _Mesh:
    mesh = _Mesh()
    cx, cy = length / 2.0, width / 2.0
    corners = [(0.0, 0.0), (length, 0.0), (length, width), (0.0, width)]
    angles = {2.0 * math.pi * i / n for i in range(n)}
    for x, y in corners:
        angle = math.atan2(y - cy, x - cx)
        angles.add(angle if angle >= 0.0 else angle + 2.0 * math.pi)
    thetas = sorted(angles)
    count = len(thetas)

    def outer_point(theta: float) -> tuple[float, float]:
        dx, dy = math.cos(theta), math.sin(theta)
        candidates = []
        if dx > 1e-12:
            candidates.append((length - cx) / dx)
        elif dx < -1e-12:
            candidates.append((0.0 - cx) / dx)
        if dy > 1e-12:
            candidates.append((width - cy) / dy)
        elif dy < -1e-12:
            candidates.append((0.0 - cy) / dy)
        distance = min(value for value in candidates if value > 0.0)
        return (cx + distance * dx, cy + distance * dy)

    def side_of(point: tuple[float, float]) -> int:
        x, y = point
        edges = [
            ((0.0, 0.0), (length, 0.0)),
            ((length, 0.0), (length, width)),
            ((length, width), (0.0, width)),
            ((0.0, width), (0.0, 0.0)),
        ]
        for index, (a, b) in enumerate(edges):
            cross = (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])
            if abs(cross) <= 1e-9:
                if (
                    min(a[0], b[0]) - 1e-9 <= x <= max(a[0], b[0]) + 1e-9
                    and min(a[1], b[1]) - 1e-9 <= y <= max(a[1], b[1]) + 1e-9
                ):
                    return index
        raise AssertionError(f"{point} is not on the plate boundary")

    circle = [
        (cx + radius * math.cos(theta), cy + radius * math.sin(theta))
        for theta in thetas
    ]
    outer = [outer_point(theta) for theta in thetas]
    bottom = [(x, y, 0.0) for x, y in circle]
    top = [(x, y, height) for x, y in circle]
    outer_bottom = [(x, y, 0.0) for x, y in outer]
    outer_top = [(x, y, height) for x, y in outer]
    top_triangles: list[Triangle] = []
    bottom_triangles: list[Triangle] = []
    for i in range(count):
        j = (i + 1) % count
        top_triangles.append((outer_top[i], outer_top[j], top[j]))
        top_triangles.append((outer_top[i], top[j], top[i]))
        bottom_triangles.append((outer_bottom[j], outer_bottom[i], bottom[i]))
        bottom_triangles.append((outer_bottom[j], bottom[i], bottom[j]))
    mesh.add_plane(top_triangles, (0.0, 0.0, 1.0), (0.0, 0.0, height))
    mesh.add_plane(bottom_triangles, (0.0, 0.0, -1.0), (0.0, 0.0, 0.0))

    side_quads: dict[int, list[list[Point]]] = {}
    for i in range(count):
        j = (i + 1) % count
        midpoint = (
            (outer[i][0] + outer[j][0]) / 2.0,
            (outer[i][1] + outer[j][1]) / 2.0,
        )
        side = side_of(midpoint)
        side_quads.setdefault(side, []).append(
            [outer_bottom[i], outer_bottom[j], outer_top[j], outer_top[i]]
        )
    normals = {
        0: (0.0, -1.0, 0.0),
        1: (1.0, 0.0, 0.0),
        2: (0.0, 1.0, 0.0),
        3: (-1.0, 0.0, 0.0),
    }
    for side in sorted(side_quads):
        triangles: list[Triangle] = []
        for quad in side_quads[side]:
            _quad(triangles, quad, normals[side])
        mesh.add_plane(triangles, normals[side], side_quads[side][0][0])

    hole: list[Triangle] = []
    for i in range(count):
        j = (i + 1) % count
        b0, b1, t1, t0 = bottom[i], bottom[j], top[j], top[i]
        hole.append((b0, t0, t1))
        hole.append((b0, t1, b1))
    mesh.add_cylinder(
        hole, (cx, cy, 0.0), (0.0, 0.0, 1.0), radius, same_sense=False
    )
    return mesh


def _oblique_cylinder(
    n: int = 24, rows: int = 6, radius: float = 10.0, height: float = 20.0
) -> _Mesh:
    mesh = _Mesh()
    angle = math.radians(30.0)
    slope = math.tan(angle)
    normal = _unit((math.sin(angle), 0.0, math.cos(angle)))
    thetas = [2.0 * math.pi * i / n for i in range(n)]
    top_z = [height - slope * radius * math.cos(theta) for theta in thetas]
    rings = [
        [
            (radius * math.cos(theta), radius * math.sin(theta), top_z[i] * j / rows)
            for i, theta in enumerate(thetas)
        ]
        for j in range(rows + 1)
    ]
    lateral: list[Triangle] = []
    for j in range(rows):
        for i in range(n):
            k = (i + 1) % n
            b0, b1 = rings[j][i], rings[j][k]
            t1, t0 = rings[j + 1][k], rings[j + 1][i]
            lateral.append((b0, b1, t1))
            lateral.append((b0, t1, t0))
    mesh.add_cylinder(lateral, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), radius)
    bottom = [
        (radius * math.cos(theta), radius * math.sin(theta), 0.0)
        for theta in thetas
    ]
    mesh.add_plane(
        [((0.0, 0.0, 0.0), bottom[(i + 1) % n], bottom[i]) for i in range(n)],
        (0.0, 0.0, -1.0),
        (0.0, 0.0, 0.0),
    )
    top = [
        (radius * math.cos(theta), radius * math.sin(theta), top_z[i])
        for i, theta in enumerate(thetas)
    ]
    mesh.add_plane(
        [((0.0, 0.0, height), top[i], top[(i + 1) % n]) for i in range(n)],
        normal,
        (0.0, 0.0, height),
    )
    return mesh


def _fillet_block(
    n: int = 12,
    length: float = 40.0,
    width: float = 40.0,
    height: float = 20.0,
    radius: float = 10.0,
) -> _Mesh:
    mesh = _Mesh()
    cx, cy = length - radius, width - radius
    quarter = math.pi / 2.0
    arc = [
        (
            cx + radius * math.cos(quarter * i / n),
            cy + radius * math.sin(quarter * i / n),
        )
        for i in range(n + 1)
    ]
    loop = (
        [(0.0, 0.0), (length, 0.0), (length, cy)]
        + arc[1:-1]
        + [(cx, width), (0.0, width)]
    )
    center_x = sum(point[0] for point in loop) / len(loop)
    center_y = sum(point[1] for point in loop) / len(loop)
    top_triangles: list[Triangle] = []
    bottom_triangles: list[Triangle] = []
    for i in range(len(loop)):
        j = (i + 1) % len(loop)
        top_triangles.append(
            (
                (center_x, center_y, height),
                (loop[i][0], loop[i][1], height),
                (loop[j][0], loop[j][1], height),
            )
        )
        bottom_triangles.append(
            (
                (center_x, center_y, 0.0),
                (loop[j][0], loop[j][1], 0.0),
                (loop[i][0], loop[i][1], 0.0),
            )
        )
    mesh.add_plane(top_triangles, (0.0, 0.0, 1.0), (0.0, 0.0, height))
    mesh.add_plane(bottom_triangles, (0.0, 0.0, -1.0), (0.0, 0.0, 0.0))
    sides = [
        ((0.0, 0.0), (length, 0.0), (0.0, -1.0, 0.0)),
        ((length, 0.0), (length, cy), (1.0, 0.0, 0.0)),
        ((cx, width), (0.0, width), (0.0, 1.0, 0.0)),
        ((0.0, width), (0.0, 0.0), (-1.0, 0.0, 0.0)),
    ]
    for a, b, normal in sides:
        quad = [
            (a[0], a[1], 0.0),
            (b[0], b[1], 0.0),
            (b[0], b[1], height),
            (a[0], a[1], height),
        ]
        triangles: list[Triangle] = []
        _quad(triangles, quad, normal)
        mesh.add_plane(triangles, normal, quad[0])
    lateral: list[Triangle] = []
    for i in range(n):
        theta0 = quarter * i / n
        theta1 = quarter * (i + 1) / n
        b0 = (cx + radius * math.cos(theta0), cy + radius * math.sin(theta0), 0.0)
        b1 = (cx + radius * math.cos(theta1), cy + radius * math.sin(theta1), 0.0)
        t1 = (b1[0], b1[1], height)
        t0 = (b0[0], b0[1], height)
        lateral.append((b0, b1, t1))
        lateral.append((b0, t1, t0))
    mesh.add_cylinder(lateral, (cx, cy, 0.0), (0.0, 0.0, 1.0), radius)
    return mesh


def _t_hole(
    band_steps: int = 8,
    gap_steps: int = 6,
    tube_rows: int = 6,
    radius: float = 10.0,
    height: float = 30.0,
    hole_radius: float = 4.0,
    hole_z: float = 15.0,
) -> _Mesh:
    """A 360-degree cylinder with a diametral cross hole (CYL cap CYL)."""
    mesh = _Mesh()
    alpha = math.asin(hole_radius / radius)
    band_positive = [
        -alpha + 2.0 * alpha * k / band_steps for k in range(band_steps + 1)
    ]
    gap_positive = [
        alpha + (math.pi - 2.0 * alpha) * k / (gap_steps + 1)
        for k in range(1, gap_steps + 1)
    ]
    band_negative = [
        math.pi - alpha + 2.0 * alpha * k / band_steps
        for k in range(band_steps + 1)
    ]
    gap_negative = [
        math.pi + alpha + (math.pi - 2.0 * alpha) * k / (gap_steps + 1)
        for k in range(1, gap_steps + 1)
    ]
    thetas = band_positive + gap_positive + band_negative + gap_negative
    columns: list[tuple[float, float | None, float | None]] = []
    for theta in thetas:
        y = radius * math.sin(theta)
        square = hole_radius * hole_radius - y * y
        if square >= -1e-7:
            offset = math.sqrt(max(0.0, square))
            if offset > 1e-5:
                columns.append((theta, hole_z - offset, hole_z + offset))
            else:
                columns.append((theta, hole_z, hole_z))
        else:
            columns.append((theta, None, None))

    def point(theta: float, z: float) -> Point:
        return (radius * math.cos(theta), radius * math.sin(theta), z)

    lateral: list[Triangle] = []

    def polygon(points: list[tuple[float, float]]) -> None:
        mapped = [point(theta, z) for theta, z in points]
        for i in range(1, len(mapped) - 1):
            lateral.append((mapped[0], mapped[i], mapped[i + 1]))

    count = len(columns)
    for i in range(count):
        theta_l, low_l, high_l = columns[i]
        theta_r, low_r, high_r = columns[(i + 1) % count]
        if low_l is None and low_r is None:
            polygon([(theta_l, 0.0), (theta_r, 0.0), (theta_r, height), (theta_l, height)])
        elif low_l is None and abs(low_r - high_r) <= 1e-12:
            polygon(
                [
                    (theta_l, 0.0),
                    (theta_r, 0.0),
                    (theta_r, low_r),
                    (theta_r, height),
                    (theta_l, height),
                ]
            )
        elif low_r is None and abs(low_l - high_l) <= 1e-12:
            polygon(
                [
                    (theta_l, 0.0),
                    (theta_r, 0.0),
                    (theta_r, height),
                    (theta_l, height),
                    (theta_l, low_l),
                ]
            )
        else:
            polygon(
                [
                    (theta_l, 0.0),
                    (theta_r, 0.0),
                    (theta_r, low_r),
                    (theta_l, low_l),
                ]
            )
            polygon(
                [
                    (theta_l, high_l),
                    (theta_r, high_r),
                    (theta_r, height),
                    (theta_l, height),
                ]
            )
    mesh.add_cylinder(lateral, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), radius)
    ring_bottom = [point(theta, 0.0) for theta in thetas]
    ring_top = [point(theta, height) for theta in thetas]
    mesh.add_plane(
        [
            ((0.0, 0.0, 0.0), ring_bottom[(i + 1) % count], ring_bottom[i])
            for i in range(count)
        ],
        (0.0, 0.0, -1.0),
        (0.0, 0.0, 0.0),
    )
    mesh.add_plane(
        [
            ((0.0, 0.0, height), ring_top[i], ring_top[(i + 1) % count])
            for i in range(count)
        ],
        (0.0, 0.0, 1.0),
        (0.0, 0.0, height),
    )

    def rim(band: list[float]) -> list[Point]:
        upper = []
        lower = []
        for theta in band:
            y = radius * math.sin(theta)
            offset = math.sqrt(max(0.0, hole_radius * hole_radius - y * y))
            x = radius * math.cos(theta)
            upper.append((x, y, hole_z + offset))
            lower.append((x, y, hole_z - offset))
        return upper + lower[-2:0:-1]

    plus_rim = rim(band_positive)
    grid: list[list[Point]] = []
    for row in range(tube_rows + 1):
        levels = []
        for x, y, z in plus_rim:
            half_length = math.sqrt(max(0.0, radius * radius - y * y))
            levels.append((-half_length + 2.0 * half_length * row / tube_rows, y, z))
        grid.append(levels)
    tube: list[Triangle] = []
    rim_count = len(plus_rim)
    for k in range(rim_count):
        k_next = (k + 1) % rim_count
        for row in range(tube_rows):
            p00 = grid[row][k]
            p10 = grid[row][k_next]
            p11 = grid[row + 1][k_next]
            p01 = grid[row + 1][k]
            tube.append((p00, p10, p11))
            tube.append((p00, p11, p01))
    mesh.add_cylinder(
        tube, (0.0, 0.0, hole_z), (1.0, 0.0, 0.0), hole_radius, same_sense=False
    )
    return mesh


FIXTURES = {
    "cylinder_360": (_cylinder_360, 3, 1, math.pi * 25.0 * 20.0),
    "cylinder_360_offset": (
        lambda: _cylinder_360(-4682.0),
        3,
        1,
        math.pi * 25.0 * 20.0,
    ),
    "plate_round_hole": (
        _plate_round_hole,
        7,
        1,
        100.0 * 60.0 * 10.0 - math.pi * 64.0 * 10.0,
    ),
    "oblique_cylinder": (
        _oblique_cylinder,
        3,
        1,
        math.pi * 100.0 * 20.0,
    ),
    "fillet_block": (
        _fillet_block,
        7,
        1,
        (40.0 * 40.0 - (100.0 - math.pi * 100.0 / 4.0)) * 20.0,
    ),
}


# ---------------------------------------------------------------------------
# OCCT subprocess validation (rules 2 and 3 of the exact-step metric)
# ---------------------------------------------------------------------------

def _validate_with_metric(
    tmp_path: Path,
    export,
    mesh: _Mesh,
    mesh_volume: float,
):
    """Run the pre-registered exact-step metric (rules 1+2+3)."""
    step_path = tmp_path / "solid.stp"
    step_path.write_text(export.step_text, encoding="utf-8")
    triangles = [
        list(triangle) for group in mesh.groups for triangle in group.triangles
    ]
    with esv.PersistentOCCTValidator() as validator:
        return esv.validate_exact_step(
            validator,
            step_path,
            vertices=[list(vertex) for vertex in mesh.vertices],
            triangles=triangles,
            mesh_volume_mm3=mesh_volume,
            expected_solids=1,
            chord_tol=export.chord_vol_tol_rel,
        )


def _mesh_volume(mesh: _Mesh) -> float:
    extraction = extract_closed_components(mesh.vertices, mesh.groups)
    assert len(extraction.solids) == 1, extraction.excluded
    solid = extraction.solids[0]
    return solid.outer.signed_volume + sum(void.signed_volume for void in solid.voids)


def _render(mesh: _Mesh):
    export = render_exact_solid_step(mesh.vertices, mesh.groups, mesh.surfaces)
    assert export.refusal is None, (export.refusal, export.metadata["annotations"])
    return export


def _t_hole_expected_volume(
    radius: float, height: float, hole_radius: float, steps: int = 200
) -> float:
    removed = 0.0
    delta_r = hole_radius / steps
    delta_a = 2.0 * math.pi / steps
    for i in range(steps):
        rho = (i + 0.5) * delta_r
        for j in range(steps):
            phi = (j + 0.5) * delta_a
            removed += (
                2.0
                * math.sqrt(radius * radius - (rho * math.cos(phi)) ** 2)
                * rho
                * delta_r
                * delta_a
            )
    return math.pi * radius * radius * height - removed


# ---------------------------------------------------------------------------
# Positive fixtures against real OCCT
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(FIXTURES))
@requires_occ
def test_positive_cylinder_solids_validate_against_real_occt(
    name: str, tmp_path: Path
) -> None:
    factory, expected_faces, expected_solids, expected_volume = FIXTURES[name]
    mesh = factory()
    extraction = extract_closed_components(mesh.vertices, mesh.groups)
    assert len(extraction.solids) == expected_solids, extraction.excluded
    assert not extraction.excluded, extraction.excluded
    mesh_volume = _mesh_volume(mesh)
    assert mesh_volume > 0.0

    export = _render(mesh)
    assert export.metadata["entity_counts"]["CYLINDRICAL_SURFACE"] >= 1
    assert export.metadata["entity_counts"]["ADVANCED_FACE"] == expected_faces
    assert export.chord_vol_tol_rel > 1e-6
    assert "PLANE+CYLINDRICAL_SURFACE B-Rep emitted by cp-07a" in export.step_text
    assert "PLANE-only" not in export.step_text

    validation = _validate_with_metric(tmp_path, export, mesh, mesh_volume)
    assert validation.rule1_ok is True, (validation.refusal, validation)
    assert validation.rule2_ok is True, (validation.refusal, validation)
    assert validation.rule3_ok is True, (validation.refusal, validation)
    assert validation.ok is True, (validation.refusal, validation)
    assert validation.by_surface["CYLINDRICAL_SURFACE"] >= 1
    assert validation.by_surface["PLANE"] >= 2
    assert validation.by_provenance == {"decoded": expected_faces}
    assert validation.n_solids == expected_solids, validation
    assert validation.is_valid is True, validation
    assert validation.free_edges == 0, validation
    assert validation.max_vertex_dist_mm is not None
    assert validation.max_vertex_dist_mm <= 1e-3, validation
    assert validation.volume_mm3 is not None
    relative = abs(validation.volume_mm3 - expected_volume) / expected_volume
    assert relative <= export.chord_vol_tol_rel, (validation, relative)
    assert relative <= 0.05, validation


@requires_occ
def test_t_hole_cylinder_cap_cylinder_validates_against_real_occt(
    tmp_path: Path,
) -> None:
    mesh = _t_hole()
    extraction = extract_closed_components(mesh.vertices, mesh.groups)
    assert len(extraction.solids) == 1, extraction.excluded
    assert not extraction.excluded, extraction.excluded
    export = _render(mesh)
    counts = export.metadata["entity_counts"]
    assert counts["CYLINDRICAL_SURFACE"] == 2
    assert counts["CIRCLE"] == 2
    assert counts["B_SPLINE_CURVE_WITH_KNOTS"] >= 4
    assert export.chord_vol_tol_rel > 1e-6

    mesh_volume = _mesh_volume(mesh)
    validation = _validate_with_metric(tmp_path, export, mesh, mesh_volume)
    expected = _t_hole_expected_volume(10.0, 30.0, 4.0)
    assert validation.rule1_ok is True, (validation.refusal, validation)
    assert validation.ok is True, (validation.refusal, validation)
    assert validation.by_surface == {"CYLINDRICAL_SURFACE": 2, "PLANE": 2}
    assert validation.n_solids == 1, validation
    assert validation.is_valid is True, validation
    assert validation.free_edges == 0, validation
    assert validation.max_vertex_dist_mm is not None
    assert validation.max_vertex_dist_mm <= 1e-3, validation
    assert validation.volume_mm3 is not None
    assert abs(validation.volume_mm3 - expected) / expected <= 1e-6, validation


# ---------------------------------------------------------------------------
# Unit tests (always run, no OCCT needed)
# ---------------------------------------------------------------------------


def _plane(normal: Point, origin: Point) -> FaceSurface:
    return FaceSurface(
        entity="PLANE",
        params={"normal": normal, "origin": origin},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )


def _cylinder(origin: Point, axis: Point, radius: float) -> FaceSurface:
    return FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": origin, "axis": axis, "radius": radius},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )


def _point_on_circle(radius: float, angle: float, z: float = 0.0) -> Point:
    return (radius * math.cos(angle), radius * math.sin(angle), z)


def _point_on_ellipse(
    semi_major: float, semi_minor: float, angle: float, z: float = 0.0
) -> Point:
    return (semi_major * math.cos(angle), semi_minor * math.sin(angle), z)


def test_newton_projection_to_cylinder_intersection_below_1e_10() -> None:
    main = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 10.0)
    cross = _cylinder((0.0, 0.0, 15.0), (1.0, 0.0, 0.0), 4.0)
    phi = 0.7
    y = 4.0 * math.cos(phi)
    z = 15.0 + 4.0 * math.sin(phi)
    exact = (math.sqrt(100.0 - y * y), y, z)
    for seed in (
        (exact[0] + 0.4, exact[1] - 0.3, exact[2] + 0.2),
        (exact[0] - 0.01, exact[1], exact[2]),
        exact,
    ):
        projected = _project_to_intersection(seed, main, cross)
        for surface in (main, cross):
            distance, _ = _signed_distance_gradient(surface, projected)
            assert abs(distance) <= 1e-10, (seed, projected, distance)
        if seed == exact:
            assert math.dist(projected, exact) <= 1e-12


def test_newton_projection_plane_cylinder_below_1e_10() -> None:
    plane = _plane((0.0, 0.0, 1.0), (0.0, 0.0, 3.0))
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    exact = _point_on_circle(5.0, 1.1, 3.0)
    projected = _project_to_intersection(
        (exact[0] + 0.2, exact[1] - 0.1, exact[2] + 0.3), plane, cylinder
    )
    for surface in (plane, cylinder):
        distance, _ = _signed_distance_gradient(surface, projected)
        assert abs(distance) <= 1e-10
    assert abs(projected[2] - 3.0) <= 1e-12


def test_circle_arc_sense_short_long_and_over_180() -> None:
    plane = _plane((0.0, 0.0, 1.0), (0.0, 0.0, 0.0))
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    short = [
        _point_on_circle(5.0, 0.0),
        _point_on_circle(5.0, math.pi / 4.0),
        _point_on_circle(5.0, math.pi / 2.0),
    ]
    curve = _build_edge_curve(plane, cylinder, short, short[0], short[-1])
    assert curve.kind == "CIRCLE"
    assert curve.closed is False
    assert curve.same_sense is True
    assert curve.semi_axis_1 == pytest.approx(5.0)

    long_arc = [
        _point_on_circle(5.0, 0.0),
        _point_on_circle(5.0, 3.0 * math.pi / 2.0),
        _point_on_circle(5.0, math.pi),
        _point_on_circle(5.0, 3.0 * math.pi / 4.0),
        _point_on_circle(5.0, math.pi / 2.0),
    ]
    curve = _build_edge_curve(plane, cylinder, long_arc, long_arc[0], long_arc[-1])
    assert curve.same_sense is False

    over_180 = [
        _point_on_circle(5.0, 0.0),
        _point_on_circle(5.0, math.pi / 2.0),
        _point_on_circle(5.0, math.pi),
        _point_on_circle(5.0, 3.0 * math.pi / 2.0),
    ]
    curve = _build_edge_curve(
        plane, cylinder, over_180, over_180[0], over_180[-1]
    )
    assert curve.same_sense is True

    start = 0.0
    end = math.pi / 2.0
    assert _choose_arc_sense(start, end, [math.pi / 4.0]) is True
    assert _choose_arc_sense(start, end, [3.0 * math.pi / 4.0]) is False
    assert _arc_covers(start, end, [math.pi / 4.0], True)
    assert not _arc_covers(start, end, [3.0 * math.pi / 4.0], True)


def test_ellipse_arc_sense_and_semi_axes() -> None:
    angle = math.radians(30.0)
    normal = (math.sin(angle), 0.0, math.cos(angle))
    plane = _plane(normal, (0.0, 0.0, 20.0))
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 10.0)
    semi_major = 10.0 / math.cos(angle)
    semi_minor = 10.0
    major = (math.cos(angle), 0.0, -math.sin(angle))
    second = _cross(normal, major)
    center = (0.0, 0.0, 20.0)

    def ellipse_point(parameter: float) -> Point:
        return (
            center[0]
            + semi_major * math.cos(parameter) * major[0]
            + semi_minor * math.sin(parameter) * second[0],
            center[1]
            + semi_major * math.cos(parameter) * major[1]
            + semi_minor * math.sin(parameter) * second[1],
            center[2]
            + semi_major * math.cos(parameter) * major[2]
            + semi_minor * math.sin(parameter) * second[2],
        )

    short = [
        ellipse_point(0.0),
        ellipse_point(math.pi / 4.0),
        ellipse_point(math.pi / 2.0),
    ]
    curve = _build_edge_curve(plane, cylinder, short, short[0], short[-1])
    assert curve.kind == "ELLIPSE"
    assert curve.semi_axis_1 == pytest.approx(semi_major, rel=1e-12)
    assert curve.semi_axis_2 == pytest.approx(semi_minor, rel=1e-12)
    assert curve.same_sense is True

    long_arc = [
        ellipse_point(0.0),
        ellipse_point(3.0 * math.pi / 2.0),
        ellipse_point(math.pi),
        ellipse_point(math.pi / 2.0),
    ]
    curve = _build_edge_curve(plane, cylinder, long_arc, long_arc[0], long_arc[-1])
    assert curve.kind == "ELLIPSE"
    assert curve.same_sense is False


def test_gauss_newton_tangent_corner_is_rank_stable() -> None:
    plane_x = _plane((1.0, 0.0, 0.0), (40.0, 0.0, 0.0))
    plane_z = _plane((0.0, 0.0, 1.0), (0.0, 0.0, 0.0))
    cylinder = _cylinder((30.0, 30.0, 0.0), (0.0, 0.0, 1.0), 10.0)
    seed = (40.0005, 30.0002, 0.0006)
    point, residual = _refit_corner([plane_x, plane_z, cylinder], seed, 0)
    assert residual <= 1e-9
    assert abs(point[0] - 40.0) <= 1e-9
    assert abs(point[2]) <= 1e-9
    assert math.dist(point, seed) <= 2e-3
    for surface in (plane_x, plane_z, cylinder):
        distance, _ = _signed_distance_gradient(surface, point)
        assert abs(distance) <= 1e-9


def test_tangent_corner_tangential_displacement_is_not_a_refit_failure() -> None:
    """A G1 corner cannot resolve a tangential mesh displacement.

    Moving the tangent vertex 0.01 mm along the flat direction changes
    the cylinder residual by only ~5e-6 mm (about one float32 ULP at
    40 mm), so the rank-truncated refit keeps the decoded corner and
    emits a solid that still contains it.  This is not the cp-06
    *normal* displacement negative: the planar 0.01 mm test below still
    refuses, and a residual above the measured input precision refuses.
    """
    mesh = _fillet_block()
    target = (40.0, 30.0, 0.0)
    index = next(
        position
        for position, vertex in enumerate(mesh.vertices)
        if math.dist(vertex, target) <= 1e-9
    )
    x, y, z = mesh.vertices[index]
    mesh.vertices[index] = (x, y + 0.01, z)
    export = render_exact_solid_step(mesh.vertices, mesh.groups, mesh.surfaces)
    assert export.refusal is None
    assert export.step_text


def test_cylinder_360_step_structure_and_chord_bound() -> None:
    mesh = _cylinder_360()
    export = _render(mesh)
    counts = export.metadata["entity_counts"]
    assert counts["CYLINDRICAL_SURFACE"] == 1
    assert counts["CIRCLE"] == 2
    assert counts.get("LINE", 0) == 0
    assert counts.get("B_SPLINE_CURVE_WITH_KNOTS", 0) == 0
    assert counts["FACE_BOUND"] == 2
    assert export.chord_vol_tol_rel > 1e-6
    assert "PLANE+CYLINDRICAL_SURFACE B-Rep emitted by cp-07a" in export.step_text
    assert "PLANE-only" not in export.step_text
    # Both cap rings are emitted as closed edges sharing one vertex.
    closed = [
        line
        for line in export.step_text.splitlines()
        if line.startswith("#") and "=EDGE_CURVE(" in line
    ]
    assert len(closed) == 2
    for line in closed:
        vertex_refs = re.findall(r"EDGE_CURVE\('',(#\d+),(#\d+),", line)
        assert vertex_refs and vertex_refs[0][0] == vertex_refs[0][1]


def test_cylinder_seam_passes_through_a_closed_edge_vertex() -> None:
    """A seam away from that vertex opened two Dev shells in OCCT (#869)."""
    text = _render(_cylinder_360(phase=0.1)).step_text
    entity = dict(re.findall(r"(#\d+)=(.+);", text))

    def numbers(ref: str) -> list[float]:
        return [float(value) for value in re.findall(r"-?\d+\.\d*(?:E-?\d+)?", entity[ref])]

    placement = next(body for body in entity.values() if body.startswith("CYLINDRICAL_SURFACE"))
    _origin, _axis, reference = re.findall(r"#\d+", entity[re.findall(r"#\d+", placement)[0]])
    vertices = [
        numbers(re.findall(r"#\d+", body)[0])
        for body in entity.values()
        if body.startswith("VERTEX_POINT")
    ]
    x, y, _z = numbers(reference)
    seam = pytest.approx(math.atan2(y, x), abs=1e-9)
    assert any(math.atan2(vertex[1], vertex[0]) == seam for vertex in vertices)


def test_round_hole_cylinder_same_sense_is_negative() -> None:
    mesh = _plate_round_hole()
    export = _render(mesh)
    cylinders = {
        line.split("=")[0].lstrip("#")
        for line in export.step_text.splitlines()
        if "CYLINDRICAL_SURFACE(" in line
    }
    negative = [
        line
        for line in export.step_text.splitlines()
        if "=ADVANCED_FACE(" in line and line.rstrip().endswith(",.F.);")
    ]
    assert negative, export.step_text[-2000:]
    assert any(
        any(f"#{reference}" in line for reference in cylinders)
        for line in negative
    )


def test_t_hole_emits_projected_bspline_rims() -> None:
    mesh = _t_hole()
    export = _render(mesh)
    counts = export.metadata["entity_counts"]
    assert counts["CYLINDRICAL_SURFACE"] == 2
    assert counts["B_SPLINE_CURVE_WITH_KNOTS"] >= 4
    assert counts.get("ELLIPSE", 0) == 0
    assert export.chord_vol_tol_rel > 1e-6
    # Every B-spline is a clamped cubic with a consistent knot vector.
    for line in export.step_text.splitlines():
        if "B_SPLINE_CURVE_WITH_KNOTS(" not in line:
            continue
        assert "'',3," in line
        assert "),.UNSPECIFIED.,.F.,.F.," in line


@pytest.mark.parametrize(
    "factory",
    [_cylinder_360, _plate_round_hole, _oblique_cylinder, _fillet_block, _t_hole],
)
def test_analytic_edge_curves_within_chain_tolerance(factory) -> None:
    mesh = factory()
    _render(mesh)
    extraction = extract_closed_components(mesh.vertices, mesh.groups)
    topology = build_shell_topology(
        mesh.vertices, extraction.solids[0].outer, mesh.surfaces
    )
    face_by_index = {face.index: face for face in topology.faces}
    for edge in topology.edges:
        surfaces = [face_by_index[index].surface for index in edge.faces]
        chain = [topology.positions[vertex] for vertex in edge.vertices]
        curve = _build_edge_curve(
            surfaces[0],
            surfaces[1],
            chain,
            topology.positions[edge.start],
            topology.positions[edge.end],
        )
        assert curve.kind in {"LINE", "CIRCLE", "ELLIPSE", "B_SPLINE"}
        if curve.kind == "B_SPLINE":
            assert curve.max_deviation_mm <= 5e-5 + 1e-12
        else:
            assert curve.same_sense in {True, False}
        if curve.kind in {"CIRCLE", "ELLIPSE"}:
            assert curve.semi_axis_1 is not None
            assert curve.semi_axis_1 >= ANALYTIC_EDGE_TOLERANCE_MM


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
