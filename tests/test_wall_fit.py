"""#1191: thin walls of raised text get arcs that share their edges (corpus-free)."""

from __future__ import annotations

import importlib.util
import math
import struct
import sys
from pathlib import Path

import pytest

from catpart.brep.exact_types import FaceGroup, FaceSurface
from catpart.brep.wall_fit import _pinned_arc, refit_walls

TOL_MM = 1e-3
HEIGHT = 0.01
KEY = (1, 0)
CAP = FaceSurface(
    entity="PLANE",
    params={"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)},
    same_sense=True,
    provenance="decoded",
    rms_mm=0.0,
    max_mm=0.0,
)


def _f32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _arc(centre, radius, start_deg, end_deg, count):
    out = []
    for i in range(count + 1):
        angle = math.radians(start_deg + (end_deg - start_deg) * i / count)
        out.append(
            (
                round(centre[0] + radius * math.cos(angle), 9),
                round(centre[1] + radius * math.sin(angle), 9),
            )
        )
    return out


def _wall(low, high, *, top=HEIGHT, face_id=1):
    """A strip between two rims that share their first and last place.

    The rims can have different points between the ends, as in the corpus.
    The second group is a flat face that touches the low rim.
    """
    vertices = [(_f32(x), _f32(y), 0.0) for x, y in low]
    first_high = len(vertices)
    vertices += [(_f32(x), _f32(y), _f32(top)) for x, y in high]
    far = len(vertices)
    vertices.append((_f32(low[0][0] - 5.0), _f32(low[0][1] - 5.0), 0.0))
    triangles = []
    i = j = 0
    while i < len(low) - 1 or j < len(high) - 1:
        ahead_low = (i + 1) / (len(low) - 1)
        ahead_high = (j + 1) / (len(high) - 1)
        if ahead_low <= ahead_high:
            triangles.append((i, i + 1, first_high + j))
            i += 1
        else:
            triangles.append((i, first_high + j + 1, first_high + j))
            j += 1
    cap = tuple((k + 1, k, far) for k in range(len(low) - 1))
    return vertices, [
        FaceGroup(face_id, 0, tuple(triangles), "record"),
        FaceGroup(face_id + 1, 0, cap, "record"),
    ]


def _cylinder(lean=0.0, provenance="fitted"):
    axis = (lean, 0.0, math.sqrt(1.0 - lean * lean))
    params = {"origin": (0.0, 0.0, 0.0), "axis": axis, "radius": 0.2}
    return FaceSurface("CYLINDRICAL_SURFACE", params, True, provenance, 1e-4, 5e-4)


def _wrong(entity="TOROIDAL_SURFACE"):
    params = {"origin": (0.0, 0.0, 0.005), "axis": (0.0, 0.0, 1.0)}
    if entity == "CONICAL_SURFACE":
        params |= {"radius": 0.2, "semi_angle": 0.1}
    else:
        params |= {"major_radius": 0.195, "minor_radius": 0.005}
    return FaceSurface(entity, params, True, "fitted", 1e-4, 5e-4)


def _two_piece_wall():
    parts = []
    for centre, radius, a, b in (
        ((0.0, 0.0), 0.1, 180, 90),
        ((0.0, -0.1), 0.2, 90, 20),
    ):
        parts.append((_arc(centre, radius, a, b, 4), _arc(centre, radius, a, b, 5)))
    vertices, triangles, cap = [], [], []
    index: dict = {}

    def add(point, z):
        key = (_f32(point[0]), _f32(point[1]), _f32(z))
        if key not in index:
            index[key] = len(vertices)
            vertices.append(key)
        return index[key]

    far = add((-5.0, -5.0), 0.0)
    for low, high in parts:
        i = j = 0
        while i < len(low) - 1 or j < len(high) - 1:
            here, there = add(low[i], 0.0), add(high[j], HEIGHT)
            if (i + 1) / (len(low) - 1) <= (j + 1) / (len(high) - 1):
                triangles.append((here, add(low[i + 1], 0.0), there))
                cap.append((add(low[i + 1], 0.0), here, far))
                i += 1
            else:
                triangles.append((here, add(high[j + 1], HEIGHT), there))
                j += 1
    return vertices, [
        FaceGroup(1, 0, tuple(triangles), "record"),
        FaceGroup(2, 0, tuple(cap), "record"),
    ]


def _distance(surface, point):
    if surface.entity == "PLANE":
        return sum(
            (point[i] - surface.params["origin"][i]) * surface.params["normal"][i]
            for i in range(3)
        )
    origin = surface.params["origin"]
    assert surface.params["axis"] == pytest.approx((0.0, 0.0, 1.0), abs=1e-12)
    return (
        math.hypot(point[0] - origin[0], point[1] - origin[1])
        - surface.params["radius"]
    )


@pytest.mark.parametrize("entity", ["TOROIDAL_SURFACE", "CONICAL_SURFACE"])
def test_a_wall_with_an_impossible_surface_becomes_pinned_arcs(entity) -> None:
    vertices, groups = _two_piece_wall()
    fitted = {KEY: _wrong(entity), (2, 0): CAP}
    out, surfaces, stats = refit_walls(vertices, groups, fitted, tol_mm=TOL_MM)

    assert stats == {"walls": 1, "groups_replaced": 1, "pieces": 2}
    pieces = [group for group in out if group.face_id == 1]
    assert KEY not in surfaces
    assert sorted(t for g in pieces for t in g.triangles) == sorted(groups[0].triangles)
    # Both pieces contain the whole edge that they share, not only pass near it.
    corners = [{i for t in g.triangles for i in t} for g in pieces]
    shared = corners[0] & corners[1]
    assert len(shared) == 2
    for group in pieces:
        surface = surfaces[(group.face_id, group.component_id)]
        assert surface.entity == "CYLINDRICAL_SURFACE"
        assert surface.max_mm <= TOL_MM
        for index in shared:
            assert abs(_distance(surface, vertices[index])) < 1e-8
    radii = sorted(
        surfaces[(g.face_id, g.component_id)].params["radius"] for g in pieces
    )
    assert radii == pytest.approx([0.1, 0.2], abs=1e-4)


def test_a_cylinder_that_leans_is_refitted_and_a_straight_one_is_not() -> None:
    vertices, groups = _wall(_arc((0, 0), 0.2, 0, 90, 4), _arc((0, 0), 0.2, 0, 90, 5))
    straight = {KEY: _cylinder(), (2, 0): CAP}
    out, surfaces, stats = refit_walls(vertices, groups, straight, tol_mm=TOL_MM)
    assert stats["walls"] == 0
    assert list(out) == groups and surfaces == straight

    leaning = {KEY: _cylinder(0.0049), (2, 0): CAP}
    _out, surfaces, stats = refit_walls(vertices, groups, leaning, tol_mm=TOL_MM)
    assert stats["walls"] == 1
    (surface,) = [s for key, s in surfaces.items() if key[0] == 1]
    assert surface.params["axis"] == pytest.approx((0.0, 0.0, 1.0), abs=1e-12)
    assert surface.params["radius"] == pytest.approx(0.2, abs=1e-5)


@pytest.mark.parametrize("before", [None, _cylinder()])
def test_the_extra_try_takes_every_wall(before) -> None:
    vertices, groups = _wall(_arc((0, 0), 0.2, 0, 90, 4), _arc((0, 0), 0.2, 0, 90, 5))
    fitted = {KEY: before, (2, 0): CAP}
    assert refit_walls(vertices, groups, fitted, tol_mm=TOL_MM)[2]["walls"] == 0
    _out, surfaces, stats = refit_walls(
        vertices, groups, fitted, tol_mm=TOL_MM, all_walls=True
    )
    assert stats["walls"] == 1
    assert all(surface is not None for surface in surfaces.values())


def test_the_side_of_the_material_follows_the_triangles() -> None:
    low, high = _arc((0, 0), 0.2, 0, 90, 4), _arc((0, 0), 0.2, 0, 90, 5)
    vertices, groups = _wall(low, high)
    turned = FaceGroup(
        1, 0, tuple((a, c, b) for a, b, c in groups[0].triangles), "record"
    )
    senses = []
    for wall in (groups[0], turned):
        fitted = {KEY: None, (2, 0): CAP}
        _out, surfaces, _stats = refit_walls(
            vertices, [wall, groups[1]], fitted, tol_mm=TOL_MM, all_walls=True
        )
        (surface,) = [s for key, s in surfaces.items() if key[0] == 1]
        senses.append(surface.same_sense)
    assert senses == [True, False]


def test_a_straight_wall_becomes_a_plane_that_looks_outward() -> None:
    line = [(0.3 * i / 4, 0.0) for i in range(5)]
    vertices, groups = _wall(line, line)
    fitted = {KEY: _wrong(), (2, 0): CAP}
    _out, surfaces, _stats = refit_walls(vertices, groups, fitted, tol_mm=TOL_MM)
    (surface,) = [s for key, s in surfaces.items() if key[0] == 1]
    a, b, c = (vertices[i] for i in groups[0].triangles[0])
    cross_y = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])
    assert surface.entity == "PLANE"
    assert surface.params["normal"][1] == pytest.approx(math.copysign(1.0, cross_y))


def test_a_cone_between_two_planes_stays_a_cone() -> None:
    # A chamfer also has two rims on parallel planes, but no vertical edge.
    vertices, groups = _wall(_arc((0, 0), 0.2, 0, 90, 4), _arc((0, 0), 0.19, 0, 90, 4))
    fitted = {KEY: _wrong("CONICAL_SURFACE"), (2, 0): CAP}
    out, surfaces, stats = refit_walls(
        vertices, groups, fitted, tol_mm=TOL_MM, all_walls=True
    )
    assert stats["walls"] == 0
    assert list(out) == groups and surfaces == fitted


def test_a_wall_outside_the_tolerance_keeps_its_surface() -> None:
    # One point 3 um off the arc, in a wall with no shared column to cut at.
    low, high = _arc((0, 0), 0.2, 0, 90, 4), _arc((0, 0), 0.2, 0, 90, 5)
    low[2] = (low[2][0] + 0.003, low[2][1] + 0.003)
    vertices, groups = _wall(low, high)
    fitted = {KEY: _wrong(), (2, 0): CAP}
    out, surfaces, stats = refit_walls(vertices, groups, fitted, tol_mm=TOL_MM)
    assert stats["walls"] == 0
    assert list(out) == groups and surfaces == fitted


def test_a_surface_of_the_file_is_never_replaced() -> None:
    vertices, groups = _wall(_arc((0, 0), 0.2, 0, 90, 4), _arc((0, 0), 0.2, 0, 90, 5))
    fitted = {KEY: _cylinder(0.1, "decoded"), (2, 0): CAP}
    assert (
        refit_walls(vertices, groups, fitted, tol_mm=TOL_MM, all_walls=True)[2]["walls"]
        == 0
    )


def _prism(corners):
    """The wall and the lower face of a closed outline with equal rims."""
    vertices = [(_f32(x), _f32(y), z) for z in (0.0, _f32(HEIGHT)) for x, y in corners]
    n = len(corners)
    wall, cap = [], []
    for i in range(n):
        j = (i + 1) % n
        wall += [(i, j, n + j), (i, n + j, n + i)]
        if 0 < i < n - 1:
            cap.append((0, i + 1, i))
    groups = [
        FaceGroup(1, 0, tuple(wall), "record"),
        FaceGroup(2, 0, tuple(cap), "record"),
    ]
    return vertices, groups


def test_a_closed_wall_is_cut_at_two_columns() -> None:
    vertices, groups = _prism(_arc((0, 0), 0.2, 0, 360, 36)[:-1])
    fitted = {KEY: _wrong(), (2, 0): CAP}
    out, surfaces, stats = refit_walls(vertices, groups, fitted, tol_mm=TOL_MM)
    assert stats["pieces"] == 2
    assert sum(len(g.triangles) for g in out if g.face_id == 1) == 2 * 36
    for key, surface in surfaces.items():
        if key[0] == 1:
            assert surface.params["radius"] == pytest.approx(0.2, abs=1e-5)


@pytest.mark.parametrize(
    "corners",
    [
        pytest.param([(0, 0), (0.1, 0), (0.1, 0.02), (0, 0.02)], id="a rectangle"),
        pytest.param(_arc((0, 0), 0.05, 0, 360, 6)[:-1], id="a hexagon"),
    ],
)
def test_the_corners_of_a_polygon_are_not_an_arc(corners) -> None:
    """All of them lie on one circle, so the vertices alone fit it exactly."""
    vertices, groups = _prism(corners)
    fitted = {KEY: _wrong(), (2, 0): CAP}
    _out, surfaces, stats = refit_walls(vertices, groups, fitted, tol_mm=TOL_MM)
    assert stats["pieces"] == len(corners)
    assert {s.entity for key, s in surfaces.items() if key[0] == 1} == {"PLANE"}


def _ellipse(count, scale=1.0):
    return [
        (scale * math.cos(math.radians(a)), 0.4 * scale * math.sin(math.radians(a)))
        for a in (90.0 * i / count for i in range(count + 1))
    ]


@pytest.mark.parametrize("count", [6, 7, 9])
def test_arcs_through_three_places_prove_nothing(count) -> None:
    """Three places are always on one circle, so a coarse curve would pass."""
    rim = _ellipse(count, 20.0)
    vertices, groups = _wall(rim, rim)
    fitted = {KEY: None, (2, 0): CAP}
    _, got, stats = refit_walls(vertices, groups, fitted, tol_mm=TOL_MM, all_walls=True)
    assert stats["groups_replaced"] == 0 and got[KEY] is None


@pytest.mark.parametrize("scale, count", [(20.0, 400), (0.1, 6)])
def test_a_fine_curve_or_a_small_one_gets_arcs(scale, count) -> None:
    """With more places, or with arcs that follow the mesh between them."""
    rim = _ellipse(count, scale)
    vertices, groups = _wall(rim, rim)
    fitted = {KEY: None, (2, 0): CAP}
    _, got, stats = refit_walls(vertices, groups, fitted, tol_mm=TOL_MM, all_walls=True)
    assert stats["groups_replaced"] == 1
    assert "CYLINDRICAL_SURFACE" in {s.entity for s in got.values()}


@pytest.mark.parametrize("steps, sweep", [(3, 90), (2, 90), (2, 16), (8, 200)])
def test_a_coarse_round_corner_stays_round(steps, sweep) -> None:
    """The files draw a corner of 90° with steps of 30° or 45°, not as flats."""
    rim = _arc((1.0, 2.0), 3.5, 0, sweep, steps)
    vertices, groups = _wall(rim, rim, top=8.0)
    fitted = {KEY: _cylinder(lean=0.5), (2, 0): CAP}
    _, got, stats = refit_walls(vertices, groups, fitted, tol_mm=TOL_MM)
    (surface,) = [s for key, s in got.items() if key != (2, 0)]
    assert stats["pieces"] == 1 and surface.entity == "CYLINDRICAL_SURFACE"
    assert surface.params["radius"] == pytest.approx(3.5, abs=1e-4)


@pytest.mark.parametrize(
    "length, radius, step, steps",
    [(0.508, 0.363, 0.010, 6), (0.341, 0.069, 0.003, 5), (0.709, 2.411, 0.084, 2)],
)
def test_a_long_flat_beside_a_fine_curve_is_not_in_its_arc(
    length, radius, step, steps
) -> None:
    """The cases of the review of #1226: one large circle passes them all."""
    curve = _arc(
        (length, radius), radius, -90, -90 + math.degrees(step / radius) * steps, steps
    )
    rim = [(0.0, 0.0), *curve]
    vertices, groups = _wall(rim, rim)
    fitted = {KEY: _cylinder(lean=0.5), (2, 0): CAP}
    new, got, _ = refit_walls(vertices, groups, fitted, tol_mm=TOL_MM)
    ends = {vertices[0][:2], vertices[1][:2]}
    for group in new:
        surface = got[(group.face_id, group.component_id)]
        places = {vertices[i][:2] for t in group.triangles for i in t}
        if group.face_id == 1 and ends <= places and surface != fitted[KEY]:
            assert surface.entity == "PLANE"


def test_two_flats_that_can_be_a_round_corner_are_not_written() -> None:
    """A straight side, then a corner of 90° in two steps: no fourth place."""
    corner = _arc((0.0, 0.0), 3.5, 0, 90, 2)
    rim = [(3.5, -9.0), *corner, (-9.0, 3.5)]
    vertices, groups = _wall(rim, rim, top=8.0)
    fitted = {KEY: _cylinder(lean=0.5), (2, 0): CAP}
    _, got, stats = refit_walls(vertices, groups, fitted, tol_mm=TOL_MM)
    assert stats["pieces"] == 0 and got == fitted


def test_a_short_rest_takes_places_from_its_neighbours() -> None:
    """Here the longest pieces first leave an arc through three places."""
    rim = _ellipse(25, 10.0)
    vertices, groups = _wall(rim, rim)
    fitted = {KEY: None, (2, 0): CAP}
    new, got, stats = refit_walls(
        vertices, groups, fitted, tol_mm=TOL_MM, all_walls=True
    )
    assert stats["groups_replaced"] == 1
    for group in new:
        if (
            group.face_id == 1
            and got[(group.face_id, group.component_id)].entity == "CYLINDRICAL_SURFACE"
        ):
            places = {vertices[i][:2] for t in group.triangles for i in t}
            assert len(places) >= 4


@pytest.mark.parametrize("sweep", [1, 60, 179, 200, 300])
def test_the_pinned_arc_finds_the_circle(sweep) -> None:
    points = _arc((3.0, -2.0), 0.7, 25, 25 + sweep, 9)
    worst, centre, radius = _pinned_arc(points, points[0], points[-1])
    assert worst < 1e-8
    assert centre == pytest.approx((3.0, -2.0), abs=1e-5)
    assert radius == pytest.approx(0.7, abs=1e-5)


def test_the_pinned_arc_of_a_line_has_no_centre_or_a_far_one() -> None:
    points = [(0.1 * i, 0.2 * i) for i in range(6)]
    worst, _centre, radius = _pinned_arc(points, points[0], points[-1])
    assert worst < 1e-12
    assert radius > 1e6
    assert _pinned_arc(points, points[0], points[0]) is None


# ---------------------------------------------------------------------------
# A whole raised shape through the exact exporter
# ---------------------------------------------------------------------------


def _load(name: str):
    path = Path(__file__).resolve().parents[1] / "scripts" / "triage" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, module)
    spec.loader.exec_module(module)
    return module


ese = _load("exact_step_emitter")


def _raised_shape(columns, low_steps, high_steps, skew):
    """A closed freeform outline, 0.01 mm high, as one wall and two flat faces.

    The outline is not made of arcs.  The rims share ``columns`` places and
    have their own points between them, as the text of the corpus has.
    """

    def outline(t):
        return (
            0.12 * math.cos(t) * (1 + skew * math.sin(t)),
            0.06 * math.sin(t) * (1 + skew * math.cos(2 * t)),
        )

    vertices, index = [], {}

    def add(x, y, z):
        key = (_f32(round(x, 9)), _f32(round(y, 9)), _f32(z))
        if key not in index:
            index[key] = len(vertices)
            vertices.append(key)
        return index[key]

    wall, low_rim, high_rim = [], [], []
    width = 2 * math.pi / columns
    for column in range(columns):
        at = width * column
        low = [
            add(*outline(at + width * i / low_steps), 0.0) for i in range(low_steps + 1)
        ]
        high = [
            add(*outline(at + width * i / high_steps), HEIGHT)
            for i in range(high_steps + 1)
        ]
        i = j = 0
        while i < low_steps or j < high_steps:
            if j == high_steps or (
                i < low_steps and (i + 1) / low_steps <= (j + 1) / high_steps
            ):
                wall.append((low[i], low[i + 1], high[j]))
                i += 1
            else:
                wall.append((low[i], high[j + 1], high[j]))
                j += 1
        low_rim += low[:-1]
        high_rim += high[:-1]
    below, above = add(0.0, 0.0, 0.0), add(0.0, 0.0, HEIGHT)
    n, m = len(low_rim), len(high_rim)
    faces = (
        wall,
        [(below, low_rim[(i + 1) % n], low_rim[i]) for i in range(n)],
        [(above, high_rim[i], high_rim[(i + 1) % m]) for i in range(m)],
    )
    groups = [
        FaceGroup(face_id, 0, tuple(face), "record")
        for face_id, face in enumerate(faces)
    ]
    return vertices, [t for face in faces for t in face], groups


def _emit(vertices, triangles, groups):
    export, _triangles = ese._emit_from_groups(
        vertices,
        triangles,
        groups,
        merge_cosurface=True,
        tol_mm=TOL_MM,
        header_name=None,
        shell_closure=True,
        absorb_slivers_enabled=False,
    )
    return export


@pytest.mark.parametrize(
    ("shape", "refusal", "step"),
    [
        ((8, 2, 3, 0.2), "edge-spline-exceeded", "wall_fit"),
        ((16, 1, 2, 0.1), "edge-spline-exceeded", "wall_fit"),
        ((12, 2, 3, 0.2), "unfitted-faces", "wall_fit"),
        ((16, 2, 3, 0.1), "unfitted-faces", "wall_refit"),
    ],
)
def test_a_raised_shape_gets_an_exact_step(monkeypatch, shape, refusal, step) -> None:
    part = _raised_shape(*shape)
    export = _emit(*part)
    assert export.refusal is None
    assert export.metadata[step]["walls"] == 1

    monkeypatch.setattr(
        ese,
        "refit_walls",
        lambda _vertices, groups, fitted, **_options: (groups, fitted, {"walls": 0}),
    )
    assert _emit(*part).refusal == refusal


def test_a_failing_refit_leaves_the_refusal_of_the_part(monkeypatch) -> None:
    def broken(*_args, **_options):
        raise ArithmeticError("no")

    monkeypatch.setattr(ese, "refit_walls", broken)
    export = _emit(*_raised_shape(8, 2, 3, 0.2))
    assert export.refusal == "edge-spline-exceeded"


def test_the_raised_shape_is_valid_in_occt(tmp_path) -> None:
    esv = _load("exact_step_validate")
    try:
        esv._resolve_occ_python(None)
    except RuntimeError:
        pytest.skip("OCCT venv not installed")
    vertices, triangles, groups = _raised_shape(8, 2, 3, 0.2)
    export = _emit(vertices, triangles, groups)
    validation = ese._validate_export(export, vertices, triangles, None)
    assert validation["rule1_ok"] and validation["rule2_ok"], validation
    assert validation["max_vertex_dist_mm"] <= TOL_MM
    # ``_validate_export`` compares with the tolerance of a flat solid; the
    # official runner uses the chord bound that the export declares.
    assert validation["rel_volume_err"] <= export.chord_vol_tol_rel
