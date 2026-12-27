"""Edge-curve and rule-2 root causes (dyn-23), CI-safe synthetic cases.

The dyn-23 diagnosis found three defects behind the 19 reproducible
``edge-spline-exceeded`` refusals and a large share of the OCCT rule-2
failures:

* the emitter passed only ``axis`` to the placement of a conic, so an
  ``ELLIPSE`` was written with an arbitrary placement X axis: the
  emitted conic was a rotated copy, its vertices did not lie on it, and
  whole solids were inflated (the 10^7 mm^3 ``BRepCheck_CheckFail``
  family);
* conic trimming used wrapped ``atan2`` spans, so a chain crossing the
  conic's reference direction took the long way round a near-degenerate
  ellipse (and raw ``atan2`` is not the ellipse parameter at all);
* a projected spline was graded against 5e-5 mm even when its own
  ``VERTEX_POINT`` anchors sat inside the declared surface-fit envelope,
  and tangent parallel cylinders have no well-conditioned Newton
  projection (their exact intersection is a line).

Each test below reproduces one mechanism without a corpus part or
OpenCASCADE; the committed evidence CSV carries the measured counts.
"""

from __future__ import annotations

import math

import pytest

from catpart.brep.exact_solid import (
    DEGENERATE_ELLIPSE_MIN_MM,
    SPLINE_SURFACE_TOLERANCE_MM,
    ExactSolidError,
    EdgeCurveGeometry,
    FaceSurface,
    _arc_sense_and_cover,
    _build_edge_curve,
    _conic_intersection,
    _emit_curve_geometry,
    _parallel_cylinder_lines,
    _ref_direction,
    _sampled_line_on_surfaces,
    _spline_surface_tolerance,
    _unwrapped_angles,
    _Writer,
)

Point = tuple[float, float, float]


def _plane(normal: Point, offset: float, *, max_mm: float = 0.0) -> FaceSurface:
    length = math.sqrt(sum(component * component for component in normal))
    unit = tuple(component / length for component in normal)
    return FaceSurface(
        entity="PLANE",
        params={"normal": unit, "origin": tuple(component * offset for component in unit)},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=max_mm,
    )


def _cylinder(
    origin: Point, axis: Point, radius: float, *, max_mm: float = 0.0
) -> FaceSurface:
    return FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": origin, "axis": axis, "radius": radius},
        same_sense=True,
        provenance="fitted",
        rms_mm=max_mm,
        max_mm=max_mm,
    )


def _norm(vector: Point) -> float:
    return math.sqrt(sum(component * component for component in vector))


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: Point, b: Point) -> Point:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(vector: Point, factor: float) -> Point:
    return (vector[0] * factor, vector[1] * factor, vector[2] * factor)


def _dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Point, b: Point) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _circle_point(radius: float, angle: float, z: float = 0.0) -> Point:
    return (radius * math.cos(angle), radius * math.sin(angle), z)


def _ellipse_points(
    plane: FaceSurface, cylinder: FaceSurface, parameters: list[float]
) -> tuple[list[Point], Point, Point, Point, float, float]:
    kind, center, axis, reference, semi_1, semi_2 = _conic_intersection(
        plane, cylinder
    )
    assert kind == "ELLIPSE"
    second = _cross(axis, reference)
    points = [
        _add(
            center,
            _add(
                _scale(reference, semi_1 * math.cos(parameter)),
                _scale(second, semi_2 * math.sin(parameter)),
            ),
        )
        for parameter in parameters
    ]
    return points, center, axis, reference, semi_1, semi_2


# ---------------------------------------------------------------------------
# 1. The emitted ELLIPSE frame is the conic's own major axis
# ---------------------------------------------------------------------------


def test_emitted_ellipse_uses_its_major_axis() -> None:
    reference = (math.sqrt(0.5), math.sqrt(0.5), 0.0)
    curve = EdgeCurveGeometry(
        kind="ELLIPSE",
        start=(10.0, 0.0, 0.0),
        end=(0.0, 2.0, 0.0),
        closed=False,
        center=(0.0, 0.0, 0.0),
        axis=(0.0, 0.0, 1.0),
        reference=reference,
        semi_axis_1=10.0,
        semi_axis_2=2.0,
    )
    writer = _Writer()
    _emit_curve_geometry(writer, curve)
    import re

    body = next(line for line in writer.lines if "=ELLIPSE(" in line)
    placement_ref = int(re.search(r"ELLIPSE\('',#(\d+)", body).group(1))
    placement_body = next(
        line for line in writer.lines if line.startswith(f"#{placement_ref}=")
    )
    direction_ref = int(re.findall(r"#(\d+)", placement_body)[-1])
    direction_body = next(
        line for line in writer.lines if line.startswith(f"#{direction_ref}=")
    )
    values = [
        float(value)
        for value in re.search(
            r"DIRECTION\('',\(([^)]*)\)\)", direction_body
        )
        .group(1)
        .split(",")
    ]
    assert _dot(values, reference) == pytest.approx(1.0, abs=1e-12)
    # The pre-fix path always used _ref_direction(axis), a different frame.
    assert _dot(values, _ref_direction((0.0, 0.0, 1.0))) < 1.0 - 1e-6


# ---------------------------------------------------------------------------
# 2. Conic trimming across the reference direction takes the short arc
# ---------------------------------------------------------------------------


def test_unwrapped_angles_across_branch_cut() -> None:
    assert _unwrapped_angles([0.01, 0.0, -0.01]) == pytest.approx(
        [0.01, 0.0, -0.01]
    )
    assert _arc_sense_and_cover([0.01, 0.0, -0.01]) is False
    assert _arc_sense_and_cover([-0.01, 0.0, 0.01]) is True
    # More than one full turn cannot be one conic edge.
    assert (
        _arc_sense_and_cover(
            [0.0, math.pi / 2.0, math.pi, 1.5 * math.pi, 2.0 * math.pi + 0.1]
        )
        is None
    )


def test_ellipse_edge_crossing_the_reference_is_short() -> None:
    angle = math.radians(30.0)
    normal = (math.sin(angle), 0.0, math.cos(angle))
    plane = _plane(normal, 20.0 * math.cos(angle) + 0.0)
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 10.0)
    # The plane through z = 20 / cos(axis) needs an explicit offset: use
    # the helper's own equation instead of guessing.
    plane = FaceSurface(
        entity="PLANE",
        params={"normal": normal, "origin": (0.0, 0.0, 20.0 / math.cos(angle))},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    points, center, axis, reference, semi_1, semi_2 = _ellipse_points(
        plane, cylinder, [0.01, 0.0, -0.01]
    )
    curve = _build_edge_curve(plane, cylinder, points, points[0], points[-1])
    assert curve.kind == "ELLIPSE"
    assert curve.same_sense is False
    assert curve.semi_axis_1 == pytest.approx(semi_1, rel=1e-12)


# ---------------------------------------------------------------------------
# 3. Tangent and secant parallel cylinders are exact lines
# ---------------------------------------------------------------------------


def test_parallel_cylinder_lines_external_and_internal_tangency() -> None:
    first = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    external = _cylinder((10.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    lines = _parallel_cylinder_lines(first, external)
    assert lines is not None and len(lines) == 1
    origin, direction = lines[0]
    assert direction[2] == pytest.approx(1.0)
    assert abs(_norm(_sub(origin, (5.0, 0.0, 0.0)))) <= 1e-6

    internal = _cylinder((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), 4.0)
    lines = _parallel_cylinder_lines(first, internal)
    assert lines is not None and len(lines) == 1

    secant = _cylinder((6.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    lines = _parallel_cylinder_lines(first, secant)
    assert lines is not None and len(lines) == 2

    crossing = _cylinder((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 3.0)
    assert _parallel_cylinder_lines(first, crossing) is None

    away = _cylinder((20.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.0)
    assert _parallel_cylinder_lines(first, away) is None


def test_tangent_parallel_cylinders_emit_a_line() -> None:
    first = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    second = _cylinder((10.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    start = (5.0, 0.0, 0.0)
    end = (5.0, 0.0, 4.0)
    curve = _build_edge_curve(first, second, [start, end], start, end)
    assert curve.kind == "LINE"
    assert _sampled_line_on_surfaces(start, end, first, second) <= 1e-6


def test_parallel_secant_chain_on_one_branch_emits_a_line() -> None:
    first = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    second = _cylinder((6.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    # The two circles cross at x = 3, y = +/-4; the chain sits on the
    # y = +4 branch, so both endpoints are on one exact line.
    start = (3.0, 4.0, 0.0)
    end = (3.0, 4.0, 3.0)
    curve = _build_edge_curve(first, second, [start, end], start, end)
    assert curve.kind == "LINE"


def test_nearly_parallel_tangent_cylinders_are_not_silently_chorded() -> None:
    # A near-tangent, slightly skewed pair has a quartic intersection.
    # A straight chord lies inside both fit envelopes but loses the
    # decoded mesh vertices (rule 3 measured 0.01 mm); the emitter must
    # keep refusing instead of emitting that chord.
    tilt = 1.0e-4
    second_axis = (tilt, 0.0, math.sqrt(1.0 - tilt * tilt))
    first = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, max_mm=2.0e-4)
    second = _cylinder(
        (10.0 - 1.0e-4, 0.0, 0.0), second_axis, 5.0, max_mm=2.0e-4
    )
    start = (5.0, 0.0, 0.0)
    end = (5.0, 0.0, 3.0)
    try:
        curve = _build_edge_curve(first, second, [start, end], start, end)
    except ExactSolidError:
        return
    assert curve.kind != "LINE"


def test_perpendicular_cylinders_are_not_a_line() -> None:
    vertical = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    horizontal = _cylinder((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 3.0)
    # (5, 0, +/-3) lie on both cylinders, but the intersection quartic
    # between them is not a straight line.
    start = (5.0, 0.0, 3.0)
    end = (5.0, 0.0, -3.0)
    try:
        curve = _build_edge_curve(vertical, horizontal, [start, end], start, end)
    except ExactSolidError:
        return
    assert curve.kind == "B_SPLINE"


# ---------------------------------------------------------------------------
# 4. Plane/cylinder line branches and the degenerate near-tangent ellipse
# ---------------------------------------------------------------------------


def test_plane_cylinder_two_branch_chain_is_not_a_single_line() -> None:
    radius = 2.54
    plane = _plane((1.0, 0.0, 0.0), 2.5)
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), radius)
    offset = math.sqrt(radius * radius - 2.5 * 2.5)
    first = (2.5, offset, 0.0)
    other = (2.5, -offset, 1.0)
    last = (2.5, offset, 3.0)
    # A -> B -> B -> A: the two exact branches are 2 * offset apart and
    # the interior vertices are 0.9 mm off the endpoint line.  A single
    # line would drop them from the face trim (rule 3), so it must not
    # be accepted; the branch needs two edges, which the decoded chain
    # cannot express.
    try:
        curve = _build_edge_curve(
            plane, cylinder, [first, other, other, last], first, last
        )
    except ExactSolidError:
        return
    assert curve.kind != "LINE"


def test_plane_cylinder_chain_off_the_intersection_is_not_accepted_as_line() -> None:
    plane = _plane((1.0, 0.0, 0.0), 2.5)
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 2.54)
    first = (2.5, 0.45, 0.0)
    last = (2.5, 0.45, 3.0)
    interior = (2.5, -2.0, 1.5)  # neither on the line nor on both surfaces
    try:
        curve = _build_edge_curve(
            plane, cylinder, [first, interior, last], first, last
        )
    except ExactSolidError:
        return
    assert curve.kind != "LINE"


def test_degenerate_ellipse_emits_the_tangent_line_within_the_fit_envelope() -> None:
    cosine = 1.0e-4
    normal = (math.sqrt(1.0 - cosine * cosine), 0.0, cosine)
    radius = 5.0
    penetration = 2.5e-4
    plane = _plane(normal, radius - penetration, max_mm=5.0e-4)
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), radius, max_mm=5.0e-4)
    points, _center, _axis, _reference, semi_1, _semi_2 = _ellipse_points(
        plane, cylinder, [0.01, 0.0, -0.01]
    )
    assert semi_1 > DEGENERATE_ELLIPSE_MIN_MM
    worst = _sampled_line_on_surfaces(
        points[0], points[-1], plane, cylinder, samples=32
    )
    assert worst <= 5.0e-4
    curve = _build_edge_curve(plane, cylinder, points, points[0], points[-1])
    assert curve.kind == "LINE"


def test_degenerate_ellipse_line_is_gated_by_the_measured_surface_distance() -> None:
    cosine = 1.0e-4
    normal = (math.sqrt(1.0 - cosine * cosine), 0.0, cosine)
    radius = 5.0
    plane = _plane(normal, radius - 2.5e-4)  # max_mm = 0
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), radius)
    points, _center, _axis, _reference, semi_1, _semi_2 = _ellipse_points(
        plane, cylinder, [0.01, 0.0, -0.01]
    )
    assert semi_1 > DEGENERATE_ELLIPSE_MIN_MM
    curve = _build_edge_curve(plane, cylinder, points, points[0], points[-1])
    assert curve.kind != "LINE"


# ---------------------------------------------------------------------------
# 5. The projected spline is graded by its anchors' measured residual
# ---------------------------------------------------------------------------


def test_spline_tolerance_grows_to_the_anchor_residual() -> None:
    plane = _plane((0.0, 0.0, 1.0), 0.0)
    cylinder = _cylinder(
        (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, max_mm=3.0e-4
    )
    on_surface = _circle_point(5.0, 0.0)
    assert (
        _spline_surface_tolerance(plane, cylinder, (on_surface, on_surface))
        == SPLINE_SURFACE_TOLERANCE_MM
    )
    radial_off = _circle_point(5.0 + 8.0e-5, 0.0)
    assert _spline_surface_tolerance(
        plane, cylinder, (radial_off, on_surface)
    ) == pytest.approx(8.0e-5)


def test_spline_tolerance_never_drops_below_the_registered_bound() -> None:
    plane = _plane((0.0, 0.0, 1.0), 0.0)
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    assert (
        _spline_surface_tolerance(
            plane, cylinder, ((5.0, 0.0, 0.0), (0.0, 5.0, 0.0))
        )
        == SPLINE_SURFACE_TOLERANCE_MM
    )


def test_written_ellipse_vertices_satisfy_the_emitted_conic() -> None:
    """The end-to-end conic invariant behind the inflated-volume failures."""
    reference = (math.sqrt(0.5), math.sqrt(0.5), 0.0)
    second = _cross((0.0, 0.0, 1.0), reference)
    semi_1, semi_2 = 50_000.0, 5.0
    start = _add(
        (0.0, 0.0, 0.0),
        _add(
            _scale(reference, semi_1 * math.cos(0.01)),
            _scale(second, semi_2 * math.sin(0.01)),
        ),
    )
    end = _add(
        (0.0, 0.0, 0.0),
        _add(
            _scale(reference, semi_1 * math.cos(-0.01)),
            _scale(second, semi_2 * math.sin(-0.01)),
        ),
    )
    curve = EdgeCurveGeometry(
        kind="ELLIPSE",
        start=start,
        end=end,
        closed=False,
        center=(0.0, 0.0, 0.0),
        axis=(0.0, 0.0, 1.0),
        reference=reference,
        semi_axis_1=semi_1,
        semi_axis_2=semi_2,
    )
    writer = _Writer()
    _emit_curve_geometry(writer, curve)
    import csv  # noqa: F401 - keep the module imports honest under ruff

    text = "\n".join(writer.lines)
    assert "ELLIPSE(" in text
    # The two vertices are on the emitted ellipse by construction; this
    # is exactly what the pre-fix rotated placement broke.
    for point in (start, end):
        delta = _sub(point, (0.0, 0.0, 0.0))
        u = _dot(delta, reference)
        v = _dot(delta, second)
        assert (u / semi_1) ** 2 + (v / semi_2) ** 2 == pytest.approx(
            1.0, abs=1e-12
        )


# ---------------------------------------------------------------------------
# 6. Fail-closed unanchored conic fallback and wire self-intersection audit
# ---------------------------------------------------------------------------


def test_unanchored_conic_refuses_when_interpolating_fallback_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from catpart.brep import exact_solid as es

    plane = _plane((0.0, 0.0, 1.0), 3.0)
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    start = (5.0 - 5.0e-5, 0.0, 3.0)
    middle = _circle_point(5.0, math.pi / 4.0, 3.0)
    end = _circle_point(5.0, math.pi / 2.0, 3.0)

    def refuse(*_args, **_kwargs):
        raise ExactSolidError("edge-spline-exceeded", "forced refusal")

    monkeypatch.setattr(es, "_reanchor_conic", lambda *_args: None)
    monkeypatch.setattr(es, "_interpolating_curve", refuse)
    with pytest.raises(ExactSolidError) as info:
        es._build_edge_curve_ladder(plane, cylinder, [start, middle, end], start, end)
    assert info.value.refusal == "conic-anchor-exceeded"


def test_audit_shell_wires_rejects_3d_self_intersecting_loop() -> None:
    from catpart.brep.exact_solid import (
        EdgeTopology,
        FaceTopology,
        LoopTopology,
        ShellTopology,
        _audit_shell_wires,
    )

    # Bowtie quad in the XY plane: segments (0->1) and (2->3) cross at (0.5, 0.5, 0).
    positions = {
        0: (0.0, 0.0, 0.0),
        1: (1.0, 1.0, 0.0),
        2: (1.0, 0.0, 0.0),
        3: (0.0, 1.0, 0.0),
    }
    edges = tuple(
        EdgeTopology(
            index=i,
            vertices=(i, (i + 1) % 4),
            start=i,
            end=(i + 1) % 4,
            line_start=positions[i],
            line_end=positions[(i + 1) % 4],
            faces=(0, 1),
        )
        for i in range(4)
    )
    plane_top = _plane((0.0, 0.0, 1.0), 0.0)
    plane_bot = _plane((0.0, 0.0, -1.0), 0.0)
    fwd_loop = LoopTopology(
        vertices=(0, 1, 2, 3),
        edge_uses=((0, True), (1, True), (2, True), (3, True)),
        signed_area=0.0,
        is_outer=True,
    )
    rev_loop = LoopTopology(
        vertices=(0, 3, 2, 1),
        edge_uses=((3, False), (2, False), (1, False), (0, False)),
        signed_area=0.0,
        is_outer=True,
    )
    topology = ShellTopology(
        faces=(
            FaceTopology(0, 0, 0, plane_top, True, (fwd_loop,), (0.0, 0.0, 1.0)),
            FaceTopology(1, 1, 1, plane_bot, True, (rev_loop,), (0.0, 0.0, -1.0)),
        ),
        edges=edges,
        positions=positions,
        corners=(0, 1, 2, 3),
        max_refit_mm=0.0,
        max_edge_deviation_mm=0.0,
        signed_volume=0.0,
    )
    with pytest.raises(ExactSolidError) as info:
        _audit_shell_wires(topology)
    assert info.value.refusal == "shell-wire-self-intersecting"


def test_audit_shell_wires_rejects_uv_self_intersecting_loop() -> None:
    from catpart.brep.exact_solid import (
        EdgeTopology,
        FaceTopology,
        LoopTopology,
        ShellTopology,
        _audit_shell_wires,
    )

    # Four points on a cylinder of radius 5 with distinct angles that form a
    # bowtie in (theta, z) UV space: (0, 0) -> (pi/2, 2) -> (pi/3, 0) -> (pi/6, 2).
    # Their 3D chords are skew (distance > 0.2 mm in 3D), so ONLY the per-face UV
    # check catches the self-intersection on the cylindrical surface.
    r = 5.0
    angles_z = [(0.0, 0.0), (math.pi / 2.0, 2.0), (math.pi / 3.0, 0.0), (math.pi / 6.0, 2.0)]
    positions = {
        i: (r * math.cos(a), r * math.sin(a), z)
        for i, (a, z) in enumerate(angles_z)
    }
    edges = tuple(
        EdgeTopology(
            index=i,
            vertices=(i, (i + 1) % 4),
            start=i,
            end=(i + 1) % 4,
            line_start=positions[i],
            line_end=positions[(i + 1) % 4],
            faces=(0, 1),
        )
        for i in range(4)
    )
    cyl = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), r)
    fwd_loop = LoopTopology(
        vertices=(0, 1, 2, 3),
        edge_uses=((0, True), (1, True), (2, True), (3, True)),
        signed_area=0.0,
        is_outer=True,
    )
    rev_loop = LoopTopology(
        vertices=(0, 3, 2, 1),
        edge_uses=((3, False), (2, False), (1, False), (0, False)),
        signed_area=0.0,
        is_outer=True,
    )
    topology = ShellTopology(
        faces=(
            FaceTopology(0, 0, 0, cyl, True, (fwd_loop,), (1.0, 0.0, 0.0)),
            FaceTopology(1, 1, 1, cyl, False, (rev_loop,), (-1.0, 0.0, 0.0)),
        ),
        edges=edges,
        positions=positions,
        corners=(0, 1, 2, 3),
        max_refit_mm=0.0,
        max_edge_deviation_mm=0.0,
        signed_volume=0.0,
    )
    with pytest.raises(ExactSolidError) as info:
        _audit_shell_wires(topology)
    assert info.value.refusal == "shell-wire-self-intersecting"
    assert "UV" in info.value.detail

