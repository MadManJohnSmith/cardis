"""Sphere/torus emission: SPHERICAL_SURFACE, TOROIDAL_SURFACE and edges.

Every closed fixture is a real two-manifold solid.  The structural tests
run without OpenCASCADE (entity counts, periodic bounds, named seam and
spindle refusals, analytic edge kinds); the kernel tests apply the
pre-registered exact-step metric when the dedicated OCCT interpreter is
installed.
"""

from __future__ import annotations

import importlib.util
import math
import re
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


def _sphere_surface(center=(0.0, 0.0, 0.0), radius=10.0, same_sense=True):
    return FaceSurface(
        "SPHERICAL_SURFACE",
        {"center": center, "radius": radius},
        same_sense,
        "fitted",
        0.0,
        0.0,
    )


def _torus_surface(
    origin=(0.0, 0.0, 0.0), major=20.0, minor=5.0, axis=(0.0, 0.0, 1.0)
):
    return FaceSurface(
        "TOROIDAL_SURFACE",
        {
            "origin": origin,
            "axis": axis,
            "major_radius": major,
            "minor_radius": minor,
        },
        True,
        "fitted",
        0.0,
        0.0,
    )


def _plane_surface(normal=(0.0, 0.0, 1.0), origin=(0.0, 0.0, 0.0)):
    return FaceSurface(
        "PLANE",
        {"normal": normal, "origin": origin},
        True,
        "fitted",
        0.0,
        0.0,
    )


def _cylinder_surface(radius=5.0, origin=(0.0, 0.0, 0.0)):
    return FaceSurface(
        "CYLINDRICAL_SURFACE",
        {"origin": origin, "axis": (0.0, 0.0, 1.0), "radius": radius},
        True,
        "fitted",
        0.0,
        0.0,
    )


def _ring(radius: float, center: Point = (0.0, 0.0, 0.0), count: int = 96) -> list[Point]:
    return [
        (
            center[0] + radius * math.cos(2.0 * math.pi * i / count),
            center[1] + radius * math.sin(2.0 * math.pi * i / count),
            center[2],
        )
        for i in range(count + 1)
    ]


def _sphere_hemispheres(
    radius: float = 10.0, rows: int = 16, columns: int = 48
) -> tuple[list[Point], list[FaceGroup], dict[int, FaceSurface]]:
    """One closed sphere split into north/south hemisphere faces."""
    vertices: list[Point] = [(0.0, 0.0, radius)]
    for i in range(1, rows):
        angle = math.pi * i / rows
        for j in range(columns):
            longitude = 2.0 * math.pi * j / columns
            vertices.append(
                (
                    radius * math.sin(angle) * math.cos(longitude),
                    radius * math.sin(angle) * math.sin(longitude),
                    radius * math.cos(angle),
                )
            )
    vertices.append((0.0, 0.0, -radius))
    south_pole = len(vertices) - 1

    def ring(index: int) -> int:
        return 1 + (index - 1) * columns

    north: list[Triangle] = [
        (0, ring(1) + j, ring(1) + (j + 1) % columns) for j in range(columns)
    ]
    for i in range(1, rows // 2):
        for j in range(columns):
            a = ring(i) + j
            b = ring(i) + (j + 1) % columns
            c = ring(i + 1) + (j + 1) % columns
            d = ring(i + 1) + j
            north.append((a, c, b))
            north.append((a, d, c))
    south: list[Triangle] = []
    for i in range(rows // 2, rows - 1):
        for j in range(columns):
            a = ring(i) + j
            b = ring(i) + (j + 1) % columns
            c = ring(i + 1) + (j + 1) % columns
            d = ring(i + 1) + j
            south.append((a, c, b))
            south.append((a, d, c))
    south.extend(
        (south_pole, ring(rows - 1) + (j + 1) % columns, ring(rows - 1) + j)
        for j in range(columns)
    )
    groups = [
        FaceGroup(0, 0, tuple(north), "record"),
        FaceGroup(1, 0, tuple(south), "record"),
    ]
    surfaces = {0: _sphere_surface(radius=radius), 1: _sphere_surface(radius=radius)}
    return vertices, groups, surfaces


def _sphere_cap_disk(
    radius: float = 10.0, rows: int = 8, columns: int = 48
) -> tuple[list[Point], list[FaceGroup], dict[int, FaceSurface]]:
    """A spherical cap closed by its equatorial planar disk."""
    vertices: list[Point] = [(0.0, 0.0, radius)]
    for i in range(1, rows + 1):
        angle = (math.pi / 2.0) * i / rows
        for j in range(columns):
            longitude = 2.0 * math.pi * j / columns
            vertices.append(
                (
                    radius * math.sin(angle) * math.cos(longitude),
                    radius * math.sin(angle) * math.sin(longitude),
                    radius * math.cos(angle),
                )
            )
    center = len(vertices)
    vertices.append((0.0, 0.0, 0.0))

    def ring(index: int) -> int:
        return 1 + (index - 1) * columns

    cap: list[Triangle] = [
        (0, ring(1) + j, ring(1) + (j + 1) % columns) for j in range(columns)
    ]
    for i in range(1, rows):
        for j in range(columns):
            a = ring(i) + j
            b = ring(i) + (j + 1) % columns
            c = ring(i + 1) + (j + 1) % columns
            d = ring(i + 1) + j
            cap.append((a, c, b))
            cap.append((a, d, c))
    disk = [
        (center, ring(rows) + (j + 1) % columns, ring(rows) + j)
        for j in range(columns)
    ]
    groups = [
        FaceGroup(0, 0, tuple(cap), "record"),
        FaceGroup(1, 0, tuple(disk), "record"),
    ]
    surfaces = {
        0: _sphere_surface(radius=radius),
        1: _plane_surface(normal=(0.0, 0.0, -1.0)),
    }
    return vertices, groups, surfaces


def _torus_half_caps(
    major: float = 20.0, minor: float = 5.0, longitude_steps: int = 24, tube_steps: int = 32
) -> tuple[list[Point], list[FaceGroup], dict[int, FaceSurface]]:
    """Half a ring torus (u in [-pi/2, pi/2]) closed by its two tube disks."""
    vertices: list[Point] = []
    for i in range(longitude_steps + 1):
        longitude = -math.pi / 2.0 + math.pi * i / longitude_steps
        for j in range(tube_steps):
            tube = 2.0 * math.pi * j / tube_steps
            ring = major + minor * math.cos(tube)
            vertices.append(
                (
                    ring * math.cos(longitude),
                    ring * math.sin(longitude),
                    minor * math.sin(tube),
                )
            )

    def vertex(i: int, j: int) -> int:
        return i * tube_steps + (j % tube_steps)

    side: list[Triangle] = []
    for i in range(longitude_steps):
        for j in range(tube_steps):
            a = vertex(i, j)
            b = vertex(i, j + 1)
            c = vertex(i + 1, j + 1)
            d = vertex(i + 1, j)
            side.append((a, c, b))
            side.append((a, d, c))
    caps: list[list[Triangle]] = []
    for end in (0, longitude_steps):
        sign = 1.0 if end == longitude_steps else -1.0
        center = len(vertices)
        vertices.append((0.0, sign * major, 0.0))
        triangles: list[Triangle] = []
        for j in range(tube_steps):
            a = vertex(end, j)
            b = vertex(end, j + 1)
            triangles.append((center, b, a) if end == longitude_steps else (center, a, b))
        caps.append(triangles)
    groups = [
        FaceGroup(0, 0, tuple(side), "record"),
        FaceGroup(1, 0, tuple(caps[1]), "record"),
        FaceGroup(2, 0, tuple(caps[0]), "record"),
    ]
    surfaces = {
        0: _torus_surface(major=major, minor=minor),
        1: _plane_surface(normal=(1.0, 0.0, 0.0), origin=(0.0, major, 0.0)),
        2: _plane_surface(normal=(-1.0, 0.0, 0.0), origin=(0.0, -major, 0.0)),
    }
    return vertices, groups, surfaces


def _full_sphere(
    radius: float = 10.0, rows: int = 16, columns: int = 48
) -> tuple[list[Point], list[FaceGroup], dict[int, FaceSurface]]:
    vertices, groups, _surfaces = _sphere_hemispheres(radius, rows, columns)
    triangles = tuple(groups[0].triangles) + tuple(groups[1].triangles)
    return (
        vertices,
        [FaceGroup(0, 0, triangles, "record")],
        {0: _sphere_surface(radius=radius)},
    )


def _full_torus(
    major: float = 20.0,
    minor: float = 5.0,
    longitude_steps: int = 48,
    tube_steps: int = 32,
) -> tuple[list[Point], list[FaceGroup], dict[int, FaceSurface]]:
    vertices: list[Point] = []
    for i in range(longitude_steps):
        longitude = 2.0 * math.pi * i / longitude_steps
        for j in range(tube_steps):
            tube = 2.0 * math.pi * j / tube_steps
            ring = major + minor * math.cos(tube)
            vertices.append(
                (
                    ring * math.cos(longitude),
                    ring * math.sin(longitude),
                    minor * math.sin(tube),
                )
            )
    triangles: list[Triangle] = []
    for i in range(longitude_steps):
        next_i = (i + 1) % longitude_steps
        for j in range(tube_steps):
            next_j = (j + 1) % tube_steps
            a = i * tube_steps + j
            b = i * tube_steps + next_j
            c = next_i * tube_steps + next_j
            d = next_i * tube_steps + j
            triangles.append((a, c, b))
            triangles.append((a, d, c))
    return (
        vertices,
        [FaceGroup(0, 0, tuple(triangles), "record")],
        {0: _torus_surface(major=major, minor=minor)},
    )


def _render(vertices, groups, surfaces, name: str):
    return render_exact_solid_step(vertices, groups, surfaces, part_name=name)


def _validate(export, vertices, groups):
    validator = esv.PersistentOCCTValidator(
        occ_python=str(Path.home() / ".local/share/catpart-occ/bin/python")
    )
    # A directory per call: a fixed /tmp path made suites that ran at the same
    # time on the build VM validate each other's solid.
    with tempfile.TemporaryDirectory(prefix="torus-sphere-") as directory:
        path = Path(directory) / "solid.stp"
        path.write_text(export.step_text)
        try:
            return esv.validate_exact_step(
                validator,
                path,
                vertices=list(vertices),
                triangles=[triangle for group in groups for triangle in group.triangles],
                chord_tol=export.chord_vol_tol_rel,
            )
        finally:
            validator.close()


def test_two_hemispheres_emit_spherical_faces_with_a_periodic_rim() -> None:
    vertices, groups, surfaces = _sphere_hemispheres()
    export = _render(vertices, groups, surfaces, "sphere_hemispheres")
    assert export.refusal is None
    counts = export.metadata["entity_counts"]
    assert counts["SPHERICAL_SURFACE"] == 2
    assert counts["ADVANCED_FACE"] == 2
    assert counts["FACE_OUTER_BOUND"] == 2
    assert "TOROIDAL_SURFACE" not in counts
    assert export.chord_vol_tol_rel > 1e-6
    assert "SPHERICAL_SURFACE" in export.step_text


def test_spherical_cap_and_disk_emit_one_circle_rim() -> None:
    vertices, groups, surfaces = _sphere_cap_disk()
    export = _render(vertices, groups, surfaces, "sphere_cap_disk")
    assert export.refusal is None
    counts = export.metadata["entity_counts"]
    assert counts["SPHERICAL_SURFACE"] == 1
    # The closed rim is split into two arc edges, exactly like every
    # other closed non-conic chain (the single-circle form is read by
    # OCCT as a zero-length edge).
    assert counts["CIRCLE"] == 2
    assert counts["ADVANCED_FACE"] == 2


def test_a_sphere_puts_its_poles_away_from_the_rim() -> None:
    vertices, groups, surfaces = _sphere_cap_disk()

    def sphere_axis(export) -> tuple[float, ...]:
        lines = dict(re.findall(r"(#\d+)=(.*);", export.step_text))
        (sphere,) = [line for line in lines.values() if line.startswith("SPHERICAL_SURFACE")]
        placement = lines[re.findall(r"#\d+", sphere)[0]]
        axis = lines[re.findall(r"#\d+", placement)[1]]
        return tuple(float(c) for c in axis[axis.rindex("(") + 1 : axis.index(")")].split(","))

    assert sphere_axis(_render(vertices, groups, surfaces, "rim_far")) == (0.0, 0.0, 1.0)
    # The same solid with its rim in the plane x = 0, through both poles of +Z.
    turned = [(z, x, y) for x, y, z in vertices]
    surfaces = {**surfaces, 1: _plane_surface(normal=(-1.0, 0.0, 0.0))}
    export = _render(turned, groups, surfaces, "rim_through_poles")
    assert export.refusal is None
    assert sphere_axis(export) == (1.0, 0.0, 0.0)


def test_torus_half_emits_periodic_bounds_and_two_circle_caps() -> None:
    vertices, groups, surfaces = _torus_half_caps()
    export = _render(vertices, groups, surfaces, "torus_half_caps")
    assert export.refusal is None
    counts = export.metadata["entity_counts"]
    assert counts["TOROIDAL_SURFACE"] == 1
    assert counts["CIRCLE"] == 4
    assert counts["FACE_BOUND"] == 2
    assert counts["FACE_OUTER_BOUND"] == 2


def test_full_sphere_face_without_a_seam_is_refused_by_name(monkeypatch) -> None:
    # N-473: the refusal is the switch-off arm of the seam synthesis.
    monkeypatch.setattr(exact_solid, "SPHERE_CLOSED_SEAM", False)
    vertices, groups, surfaces = _full_sphere()
    export = _render(vertices, groups, surfaces, "full_sphere")
    assert export.refusal == "sphere-pole-degenerate"
    assert export.step_text == ""
    assert "seam" in " ".join(export.metadata["annotations"])


def test_full_sphere_face_emits_one_meridian_seam() -> None:
    # N-473: a lone closed sphere gets the OCCT seam form, one half circle
    # from pole to pole used once each way in one loop.
    vertices, groups, surfaces = _full_sphere()
    export = _render(vertices, groups, surfaces, "full_sphere")
    assert export.refusal is None
    counts = export.metadata["entity_counts"]
    assert counts["SPHERICAL_SURFACE"] == 1
    assert counts["ADVANCED_FACE"] == 1
    assert counts["FACE_OUTER_BOUND"] == 1
    assert counts["EDGE_CURVE"] == 1
    assert counts["CIRCLE"] == 1
    assert counts["ORIENTED_EDGE"] == 2
    assert counts["VERTEX_POINT"] == 2


@requires_occ
def test_full_sphere_face_validates_against_real_occt() -> None:
    vertices, groups, surfaces = _full_sphere()
    export = _render(vertices, groups, surfaces, "full_sphere")
    assert export.refusal is None
    result = _validate(export, vertices, groups)
    assert result.ok, result.refusal
    assert result.rule1_ok and result.rule2_ok and result.rule3_ok


def test_full_torus_face_without_a_seam_is_refused_by_name() -> None:
    vertices, groups, surfaces = _full_torus()
    export = _render(vertices, groups, surfaces, "full_torus")
    assert export.refusal == "torus-seam-degenerate"
    assert export.step_text == ""


def test_spindle_torus_surface_is_refused_by_name() -> None:
    vertices, groups, surfaces = _torus_half_caps()
    surfaces[0] = _torus_surface(major=5.0, minor=8.0)
    export = _render(vertices, groups, surfaces, "spindle_torus")
    assert export.refusal == "torus-spindle-degenerate"
    assert export.step_text == ""


def test_plane_sphere_circle_edge() -> None:
    sphere = _sphere_surface()
    points = _ring(10.0)
    edge = _build_edge_curve(
        _plane_surface(), sphere, points, points[0], points[-1]
    )
    assert edge.kind == "CIRCLE"
    assert edge.closed is True
    assert edge.semi_axis_1 == pytest.approx(10.0, abs=1e-9)


def test_plane_sphere_offset_circle_edge() -> None:
    sphere = _sphere_surface()
    plane = _plane_surface(origin=(0.0, 0.0, 4.0))
    radius = math.sqrt(10.0**2 - 4.0**2)
    points = _ring(radius, center=(0.0, 0.0, 4.0))
    edge = _build_edge_curve(
        plane, sphere, points, points[0], points[-1]
    )
    assert edge.kind == "CIRCLE"
    assert edge.center == pytest.approx((0.0, 0.0, 4.0), abs=1e-9)
    assert edge.semi_axis_1 == pytest.approx(radius, abs=1e-9)


def test_plane_torus_perpendicular_outer_and_inner_circles() -> None:
    torus = _torus_surface()
    plane = _plane_surface()
    for radius in (25.0, 15.0):
        points = _ring(radius)
        edge = _build_edge_curve(
            plane, torus, points, points[0], points[-1]
        )
        assert edge.kind == "CIRCLE"
        assert edge.semi_axis_1 == pytest.approx(radius, abs=1e-9)


def test_plane_torus_through_axis_picks_the_near_circle() -> None:
    torus = _torus_surface()
    plane = _plane_surface(normal=(1.0, 0.0, 0.0))
    for sign in (1.0, -1.0):
        points = [
            (
                0.0,
                sign * 20.0 + 5.0 * math.cos(2.0 * math.pi * i / 96),
                5.0 * math.sin(2.0 * math.pi * i / 96),
            )
            for i in range(97)
        ]
        edge = _build_edge_curve(
            plane, torus, points, points[0], points[-1]
        )
        assert edge.kind == "CIRCLE"
        assert edge.center == pytest.approx((0.0, sign * 20.0, 0.0), abs=1e-9)


def test_coaxial_torus_cylinder_circle_edge() -> None:
    torus = _torus_surface()
    cylinder = _cylinder_surface(radius=25.0)
    points = _ring(25.0)
    edge = _build_edge_curve(
        torus, cylinder, points, points[0], points[-1]
    )
    assert edge.kind == "CIRCLE"
    assert edge.semi_axis_1 == pytest.approx(25.0, abs=1e-9)


def test_oblique_torus_plane_uses_the_fit_aware_spline() -> None:
    """A generic plane/torus quartic (Villarceau-class included) is no conic."""
    torus = _torus_surface()
    normal = (0.0, 1.0 / math.sqrt(2.0), 1.0 / math.sqrt(2.0))
    plane = _plane_surface(normal=normal)
    sin_beta = normal[1]
    cos_beta = normal[2]
    major = 20.0
    minor = 5.0
    limit = math.asin(
        (minor * cos_beta)
        / math.sqrt(major * major * sin_beta * sin_beta - minor * minor * sin_beta * sin_beta)
    )
    def point(longitude: float, tube: float) -> Point:
        ring = major + minor * math.cos(tube)
        return (
            ring * math.cos(longitude),
            ring * math.sin(longitude),
            minor * math.sin(tube),
        )

    plus: list[Point] = []
    minus: list[Point] = []
    upper = 128
    for i in range(upper + 1):
        longitude = -limit + 2.0 * limit * i / upper
        amplitude = math.hypot(
            sin_beta * minor * math.sin(longitude), cos_beta * minor
        )
        value = -sin_beta * major * math.sin(longitude)
        ratio = max(-1.0, min(1.0, value / amplitude))
        offset = math.acos(ratio)
        phase = math.atan2(
            cos_beta * minor, sin_beta * minor * math.sin(longitude)
        )
        plus.append(point(longitude, phase + offset))
        minus.append(point(longitude, phase - offset))
    # One continuous closed chain: the + branch forward, the - branch back.
    samples = plus + list(reversed(minus[1:-1]))
    edge = _build_edge_curve(
        plane, torus, samples, samples[0], samples[-1]
    )
    assert edge.kind == "B_SPLINE"
    assert edge.degree == 3
    assert edge.max_deviation_mm <= 1e-3


@requires_occ
@pytest.mark.parametrize(
    "builder,name",
    [
        (_sphere_hemispheres, "sphere_hemispheres"),
        (_sphere_cap_disk, "sphere_cap_disk"),
        (_torus_half_caps, "torus_half_caps"),
    ],
    ids=["full-sphere", "cap-disk", "ring-torus"],
)
def test_sphere_and_torus_solids_pass_the_occt_metric(builder, name) -> None:
    vertices, groups, surfaces = builder()
    export = _render(vertices, groups, surfaces, name)
    assert export.refusal is None
    result = _validate(export, vertices, groups)
    assert result.ok, result.refusal
    assert result.rule1_ok and result.rule2_ok and result.rule3_ok
    assert result.max_vertex_dist_mm is not None
    assert result.max_vertex_dist_mm <= 1e-3
