"""Adversarial stress suite for the exact plane/cylinder fitter (cp-04b).

Synthetic tessellations only (no corpus), so it is CI-safe.  It pushes
``fit_plane_group`` / ``fit_cylinder_group`` / ``refine_face_groups`` to
the edges the corpus will meet in waves 3-4:

- giant coordinates (``|X| = 5000 mm`` and ``1e5 mm``) with real ``f32``
  rounding, for planes and boss/hole cylinders;
- very narrow fillets (15/20/30 degrees, 1-3 triangle strips) between
  perpendicular and oblique neighbour planes (45/120 degrees);
- very small (``R = 0.25 mm``) and very large (``R = 2500 mm``) cylinders
  on arbitrary oblique axes with realistic ``f32`` noise (``+-5e-5 mm``);
- critical negatives: soft cones, spheres, tori, a plane noisier than the
  tolerance, and degenerate groups;
- ``refine_face_groups`` sub-split at a 16 degree hinge vs no sub-split at
  14 degrees, merge-toggle stability, and exact triangle preservation.

A case that exposes a real defect of ``surface_fit.py`` is marked
``xfail(strict=True)`` with a ``BUG-CP04B`` reason instead of being
silenced: ``surface_fit.py`` belongs to ``cp-05`` and is never edited
here.  The two pinned defects are documented in
``docs/evidence/2026-12-06-surface-fit-dev-probe.md``.  The one-strip
cylinder defect was fixed by N-474 (#878); its test is no longer an xfail.
"""

from __future__ import annotations

import math
import random
import struct
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from catpart.brep.surface_fit import (
    FaceGroup,
    fit_cylinder_group,
    fit_plane_group,
    refine_face_groups,
)

TOL = 1e-3
REPO_ROOT = Path(__file__).resolve().parents[1]
PROBE_SCRIPT = REPO_ROOT / "scripts" / "triage" / "probe_surface_fit_dev.py"
PROBE_CSV = REPO_ROOT / "docs" / "evidence" / "data" / "surface-fit-dev-probe.csv"

# ---------------------------------------------------------------- helpers


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def _scale(a, k):
    return tuple(x * k for x in a)


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a):
    return math.sqrt(_dot(a, a))


def _unit(a):
    length = _norm(a)
    return tuple(x / length for x in a)


def _perp_basis(axis):
    a = _unit(axis)
    if abs(a[0]) < 0.9:
        reference = (1.0, 0.0, 0.0)
    elif abs(a[1]) < 0.9:
        reference = (0.0, 1.0, 0.0)
    else:
        reference = (0.0, 0.0, 1.0)
    e1 = _unit(_cross(a, reference))
    return e1, _cross(a, e1)


def _f32(values):
    """Round coordinates through IEEE-754 single precision (CATIA storage)."""

    return tuple(struct.unpack("f", struct.pack("f", value))[0] for value in values)


def _perturb(point, *, quantize, noise, rng):
    if noise:
        point = tuple(value + rng.uniform(-noise, noise) for value in point)
    if quantize:
        point = _f32(point)
    return point


def _grid_triangles(nu, nv):
    triangles = []
    for j in range(nv):
        for i in range(nu):
            a = j * (nu + 1) + i
            b = a + 1
            c = a + nu + 2
            d = a + nu + 1
            triangles += [(a, b, c), (a, c, d)]
    return triangles


def _face_group(triangles, *, face_id=0, component_id=0, normal=None, provenance="record"):
    return FaceGroup(
        face_id=face_id,
        component_id=component_id,
        triangles=tuple(triangles),
        provenance=provenance,
        stored_normal=normal,
    )


def _assert_axis_parallel(axis, expected, atol=1e-6):
    assert abs(_dot(_unit(axis), _unit(expected))) >= 1.0 - atol


def _assert_radius(surface, expected, rel=1e-3):
    assert surface.params["radius"] == pytest.approx(expected, rel=rel)


def _plane_grid(origin, u, v, *, nu=4, nv=4, quantize=False, noise=0.0, seed=0):
    u = _unit(u)
    v = _unit(v)
    rng = random.Random(seed)
    vertices = []
    for j in range(nv + 1):
        for i in range(nu + 1):
            point = _add(origin, _add(_scale(u, 10.0 * i / nu), _scale(v, 10.0 * j / nv)))
            vertices.append(_perturb(point, quantize=quantize, noise=noise, rng=rng))
    return vertices, _grid_triangles(nu, nv)


def _cylinder_mesh(
    center,
    axis,
    radius,
    height,
    *,
    segments=36,
    axial_rows=2,
    hole=False,
    quantize=False,
    noise=0.0,
    seed=0,
):
    axis = _unit(axis)
    e1, e2 = _perp_basis(axis)
    rng = random.Random(seed)
    vertices = []
    for k in range(axial_rows):
        axial = height * k / (axial_rows - 1)
        for i in range(segments):
            angle = 2.0 * math.pi * i / segments
            point = _add(
                center,
                _add(
                    _scale(axis, axial),
                    _add(
                        _scale(e1, radius * math.cos(angle)),
                        _scale(e2, radius * math.sin(angle)),
                    ),
                ),
            )
            vertices.append(_perturb(point, quantize=quantize, noise=noise, rng=rng))
    triangles = []
    for k in range(axial_rows - 1):
        for i in range(segments):
            j = (i + 1) % segments
            a = k * segments + i
            b = k * segments + j
            c = (k + 1) * segments + j
            d = (k + 1) * segments + i
            triangles += [(a, b, c), (a, c, d)]
    if hole:
        triangles = [(tri[0], tri[2], tri[1]) for tri in triangles]
    return vertices, triangles


def _fillet_mesh(
    center,
    axis,
    radius,
    span_deg,
    strips,
    *,
    axial_rows=2,
    height=4.0,
    start_deg=0.0,
    quantize=False,
    noise=0.0,
    seed=0,
):
    axis = _unit(axis)
    e1, e2 = _perp_basis(axis)
    rng = random.Random(seed)
    vertices = []
    for k in range(axial_rows):
        axial = height * k / (axial_rows - 1)
        for s in range(strips + 1):
            angle = math.radians(start_deg + span_deg * s / strips)
            point = _add(
                center,
                _add(
                    _scale(axis, axial),
                    _add(
                        _scale(e1, radius * math.cos(angle)),
                        _scale(e2, radius * math.sin(angle)),
                    ),
                ),
            )
            vertices.append(_perturb(point, quantize=quantize, noise=noise, rng=rng))
    stride = strips + 1
    triangles = []
    for k in range(axial_rows - 1):
        for s in range(strips):
            a = k * stride + s
            b = a + 1
            c = (k + 1) * stride + s + 1
            d = (k + 1) * stride + s
            triangles += [(a, b, c), (a, c, d)]
    return vertices, triangles


def _cone_mesh(apex, axis, half_angle_deg, height, *, segments=12, rings=6):
    axis = _unit(axis)
    e1, e2 = _perp_basis(axis)
    tangent = math.tan(math.radians(half_angle_deg))
    vertices = []
    for j in range(rings + 1):
        axial = height * j / rings
        radius = axial * tangent
        for i in range(segments):
            angle = 2.0 * math.pi * i / segments
            vertices.append(
                _add(
                    apex,
                    _add(
                        _scale(axis, axial),
                        _add(
                            _scale(e1, radius * math.cos(angle)),
                            _scale(e2, radius * math.sin(angle)),
                        ),
                    ),
                )
            )
    triangles = []
    for j in range(rings):
        for i in range(segments):
            i2 = (i + 1) % segments
            a = j * segments + i
            b = j * segments + i2
            c = (j + 1) * segments + i2
            d = (j + 1) * segments + i
            triangles += [(a, b, c), (a, c, d)]
    return vertices, triangles


def _sphere_mesh(center, radius, *, segments=16, rings=8):
    vertices = []
    for j in range(rings + 1):
        phi = math.pi * j / rings
        for i in range(segments):
            theta = 2.0 * math.pi * i / segments
            vertices.append(
                _add(
                    center,
                    (
                        radius * math.sin(phi) * math.cos(theta),
                        radius * math.sin(phi) * math.sin(theta),
                        radius * math.cos(phi),
                    ),
                )
            )
    triangles = []
    for j in range(rings):
        for i in range(segments):
            i2 = (i + 1) % segments
            a = j * segments + i
            b = j * segments + i2
            c = (j + 1) * segments + i2
            d = (j + 1) * segments + i
            triangles += [(a, b, c), (a, c, d)]
    return vertices, triangles


def _torus_mesh(center, major, minor, *, segments=24, rings=12):
    vertices = []
    for j in range(rings):
        u = 2.0 * math.pi * j / rings
        for i in range(segments):
            v = 2.0 * math.pi * i / segments
            vertices.append(
                _add(
                    center,
                    (
                        (major + minor * math.cos(v)) * math.cos(u),
                        (major + minor * math.cos(v)) * math.sin(u),
                        minor * math.sin(v),
                    ),
                )
            )
    triangles = []
    for j in range(rings):
        j2 = (j + 1) % rings
        for i in range(segments):
            i2 = (i + 1) % segments
            a = j * segments + i
            b = j * segments + i2
            c = j2 * segments + i2
            d = j2 * segments + i
            triangles += [(a, b, c), (a, c, d)]
    return vertices, triangles


def _hinge_mesh(angle_deg, *, length=10.0, width=10.0, steps=4):
    angle = math.radians(angle_deg)
    xs = [-length + 2.0 * length * i / (2 * steps) for i in range(2 * steps + 1)]
    ys = [width * j / steps for j in range(steps + 1)]
    vertices = []
    for y in ys:
        for x in xs:
            if x >= 0.0:
                vertices.append((x, y, 0.0))
            else:
                vertices.append((x * math.cos(angle), y, -x * math.sin(angle)))
    stride = len(xs)
    triangles = []
    for j in range(steps):
        for i in range(2 * steps):
            a = j * stride + i
            b = a + 1
            c = a + stride + 1
            d = a + stride
            triangles += [(a, b, c), (a, c, d)]
    return vertices, triangles


def _triangle_counter(groups):
    return Counter(tuple(triangle) for group in groups for triangle in group.triangles)


# ---------------------------------------------------------------- planes


@pytest.mark.parametrize(
    "offset", [(-5000.0, 5000.0, -5000.0), (1e5, 1e5, 1e5)], ids=["5000", "1e5"]
)
def test_plane_giant_offset_exact_float64(offset):
    vertices, triangles = _plane_grid(offset, (1.0, 0.3, 0.2), (0.2, 1.0, 0.4))
    surface = fit_plane_group(vertices, _face_group(triangles))
    assert surface is not None
    assert surface.entity == "PLANE"
    assert surface.max_mm <= TOL
    _assert_axis_parallel(surface.params["normal"], _cross((1.0, 0.3, 0.2), (0.2, 1.0, 0.4)), atol=1e-9)


def test_plane_giant_offset_f32_quantized_at_5000():
    vertices, triangles = _plane_grid(
        (-5000.0, 5000.0, -5000.0), (1.0, 0.3, 0.2), (0.2, 1.0, 0.4), quantize=True
    )
    surface = fit_plane_group(vertices, _face_group(triangles))
    assert surface is not None
    assert surface.max_mm <= TOL


@pytest.mark.xfail(
    strict=True,
    reason="BUG-CP04B: at 1e5 mm the f32 ULP (~7.8e-3 mm) exceeds the absolute "
    "TOL_MM=1e-3, so a f32-quantized plane is rejected even though it is the "
    "right plane; the fitted path needs a scale-aware tolerance like the "
    "stored-normal budget already has.",
)
def test_plane_f32_quantized_at_1e5_is_still_fitted():
    vertices, triangles = _plane_grid(
        (1e5, 1e5, 1e5), (1.0, 0.3, 0.2), (0.2, 1.0, 0.4), quantize=True
    )
    assert fit_plane_group(vertices, _face_group(triangles)) is not None


# ---------------------------------------------------------------- cylinders

_CENTER = (-4682.0, 1234.0, -980.25)


@pytest.mark.parametrize(
    "offset", [(-5000.0, 5000.0, -5000.0), (1e5, 1e5, 1e5)], ids=["5000", "1e5"]
)
@pytest.mark.parametrize("hole", [False, True], ids=["boss", "hole"])
def test_cylinder_giant_offset_exact_float64(offset, hole):
    vertices, triangles = _cylinder_mesh(
        offset, (1.0, 0.2, 0.3), 8.0, 20.0, hole=hole
    )
    surface = fit_cylinder_group(vertices, _face_group(triangles))
    assert surface is not None
    assert surface.entity == "CYLINDRICAL_SURFACE"
    assert surface.max_mm <= TOL
    _assert_radius(surface, 8.0)
    _assert_axis_parallel(surface.params["axis"], (1.0, 0.2, 0.3))


@pytest.mark.parametrize("hole", [False, True], ids=["boss", "hole"])
def test_cylinder_giant_offset_f32_quantized_at_5000(hole):
    vertices, triangles = _cylinder_mesh(
        (-5000.0, 5000.0, -5000.0), (1.0, 0.2, 0.3), 8.0, 20.0, hole=hole, quantize=True
    )
    surface = fit_cylinder_group(vertices, _face_group(triangles))
    assert surface is not None
    assert surface.max_mm <= TOL
    _assert_radius(surface, 8.0)


@pytest.mark.parametrize("hole", [False, True], ids=["boss", "hole"])
@pytest.mark.xfail(
    strict=True,
    reason="BUG-CP04B: same absolute-tolerance limit as the plane case — at "
    "1e5 mm the f32 ULP exceeds TOL_MM=1e-3 and the cylinder is rejected.",
)
def test_cylinder_f32_quantized_at_1e5_is_still_fitted(hole):
    vertices, triangles = _cylinder_mesh(
        (1e5, 1e5, 1e5), (1.0, 0.2, 0.3), 8.0, 20.0, hole=hole, quantize=True
    )
    assert fit_cylinder_group(vertices, _face_group(triangles)) is not None


@pytest.mark.parametrize(
    "radius,height", [(0.25, 2.0), (2500.0, 400.0)], ids=["small", "large"]
)
@pytest.mark.parametrize(
    "axis",
    [(1.0, 0.3, 0.2), (-0.2, 1.0, 0.4), (0.5, -0.7, 0.5)],
    ids=["axis-a", "axis-b", "axis-c"],
)
@pytest.mark.parametrize("hole", [False, True], ids=["boss", "hole"])
def test_cylinder_extreme_radius_oblique_axis_f32_noise(radius, height, axis, hole):
    vertices, triangles = _cylinder_mesh(
        _CENTER,
        axis,
        radius,
        height,
        hole=hole,
        quantize=True,
        noise=5e-5,
        seed=7,
    )
    surface = fit_cylinder_group(vertices, _face_group(triangles))
    assert surface is not None
    assert surface.entity == "CYLINDRICAL_SURFACE"
    _assert_radius(surface, radius, rel=2e-3)
    _assert_axis_parallel(surface.params["axis"], axis, atol=1e-5)
    assert surface.max_mm <= TOL


# ---------------------------------------------------------------- fillets


@pytest.mark.parametrize("span", [15.0, 20.0, 30.0], ids=["15deg", "20deg", "30deg"])
@pytest.mark.parametrize("strips", [2, 3], ids=["2strips", "3strips"])
@pytest.mark.parametrize("neighbor_angle", [90.0, 45.0, 120.0], ids=["n90", "n45", "n120"])
def test_narrow_fillet_recovers_cylinder_from_neighbor_axes(
    span, strips, neighbor_angle
):
    axis = (1.0, 0.25, -0.15)
    vertices, triangles = _fillet_mesh(_CENTER, axis, 5.0, span, strips)
    group = _face_group(triangles)
    assert fit_plane_group(vertices, group) is None
    e1, e2 = _perp_basis(axis)
    angle = math.radians(neighbor_angle)
    neighbor_axes = (
        e1,
        _add(_scale(e1, math.cos(angle)), _scale(e2, math.sin(angle))),
    )
    surface = fit_cylinder_group(vertices, group, neighbor_axes=neighbor_axes)
    assert surface is not None
    assert surface.entity == "CYLINDRICAL_SURFACE"
    _assert_radius(surface, 5.0, rel=1e-6)
    _assert_axis_parallel(surface.params["axis"], axis, atol=1e-9)
    assert surface.max_mm <= TOL


def _one_strip_surface(span, neighbor_angle):
    axis = (1.0, 0.25, -0.15)
    vertices, triangles = _fillet_mesh(_CENTER, axis, 5.0, span, 1)
    group = _face_group(triangles)
    e1, e2 = _perp_basis(axis)
    angle = math.radians(neighbor_angle)
    neighbor_axes = (
        e1,
        _add(_scale(e1, math.cos(angle)), _scale(e2, math.sin(angle))),
    )
    return fit_cylinder_group(vertices, group, neighbor_axes=neighbor_axes), axis


@pytest.mark.parametrize("span", [15.0, 20.0, 30.0], ids=["15deg", "20deg", "30deg"])
@pytest.mark.parametrize("neighbor_angle", [90.0, 45.0, 120.0], ids=["n90", "n45", "n120"])
def test_one_strip_fillet_does_not_raise(span, neighbor_angle):
    surface, _axis = _one_strip_surface(span, neighbor_angle)
    assert surface is None or surface.entity == "CYLINDRICAL_SURFACE"


def test_one_strip_fillet_never_claims_a_wrong_cylinder():
    # Was a strict BUG-CP04B xfail: on several seeds the 5-parameter LM
    # returned a zero-residual R~2 cylinder with an axis perpendicular to the
    # true one.  Its facets have no outward sense about that axis, so the
    # N-474 sense gate (#878) now declines it.
    wrong = []
    for span in (15.0, 20.0, 30.0):
        for neighbor_angle in (90.0, 45.0, 120.0):
            surface, axis = _one_strip_surface(span, neighbor_angle)
            if surface is None:
                continue
            radius = surface.params["radius"]
            alignment = abs(_dot(_unit(surface.params["axis"]), _unit(axis)))
            if abs(radius - 5.0) > 5e-6 or alignment < 1.0 - 1e-6:
                wrong.append((span, neighbor_angle, radius, alignment))
    assert not wrong, wrong


# ---------------------------------------------------------------- negatives


@pytest.mark.parametrize("half_angle", [5.0, 15.0], ids=["5deg", "15deg"])
def test_soft_cone_is_not_accepted_as_cylinder(half_angle):
    vertices, triangles = _cone_mesh(_CENTER, (1.0, 0.3, 0.2), half_angle, 20.0)
    group = _face_group(triangles)
    assert fit_plane_group(vertices, group) is None
    assert fit_cylinder_group(vertices, group) is None


@pytest.mark.parametrize("shape", ["sphere", "torus"])
def test_sphere_and_torus_are_not_plane_or_cylinder(shape):
    if shape == "sphere":
        vertices, triangles = _sphere_mesh(_CENTER, 10.0)
    else:
        vertices, triangles = _torus_mesh(_CENTER, 10.0, 3.0)
    group = _face_group(triangles)
    assert fit_plane_group(vertices, group) is None
    assert fit_cylinder_group(vertices, group) is None


@pytest.mark.parametrize("stored_normal", [None, (0.2, 1.0, 0.4)], ids=["fitted", "decoded"])
def test_plane_noise_above_tolerance_is_rejected(stored_normal):
    normal = _unit(stored_normal) if stored_normal else None
    vertices, triangles = _plane_grid(
        _CENTER, (1.0, 0.3, 0.2), (0.2, 1.0, 0.4), noise=2e-3, seed=3
    )
    assert fit_plane_group(vertices, _face_group(triangles, normal=normal)) is None


@pytest.mark.parametrize(
    "vertices,triangles",
    [
        ([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)], [(0, 1, 2)]),
        ([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0)], [(0, 1, 2)]),
        ([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)], []),
        ([(1.0, 1.0, 1.0)] * 3, [(0, 1, 2)]),
    ],
    ids=["one-triangle", "zero-area", "empty", "repeated-points"],
)
def test_degenerate_groups_are_handled_without_exception(vertices, triangles):
    group = _face_group(triangles)
    plane = fit_plane_group(vertices, group)
    cylinder = fit_cylinder_group(vertices, group)
    assert plane is None or plane.entity == "PLANE"
    assert cylinder is None or cylinder.entity == "CYLINDRICAL_SURFACE"
    refined, surfaces = refine_face_groups(vertices, (group,))
    assert sum(len(item.triangles) for item in refined) == len(triangles)
    assert len(surfaces) == len(refined)


# ---------------------------------------------------------------- refinement


def test_hinge_subsplit_threshold_16_splits_14_does_not():
    vertices, triangles = _hinge_mesh(16.0)
    group = _face_group(triangles, face_id=7, component_id=3)
    assert fit_plane_group(vertices, group) is None
    assert fit_cylinder_group(vertices, group) is None
    refined, surfaces = refine_face_groups(vertices, (group,))
    assert len(refined) == 2
    assert {item.provenance for item in refined} == {"record-subsplit"}
    assert all(surface is not None for surface in surfaces.values())

    vertices, triangles = _hinge_mesh(14.0)
    group = _face_group(triangles, face_id=7, component_id=3)
    assert fit_plane_group(vertices, group) is None
    assert fit_cylinder_group(vertices, group) is None
    refined, surfaces = refine_face_groups(vertices, (group,))
    assert refined == (group,)
    assert surfaces == {(7, 3): None}


def _three_coplanar_quads():
    vertices = [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (20.0, 0.0, 0.0),
        (30.0, 0.0, 0.0),
        (0.0, 10.0, 0.0),
        (10.0, 10.0, 0.0),
        (20.0, 10.0, 0.0),
        (30.0, 10.0, 0.0),
    ]
    groups = (
        _face_group(((0, 1, 5), (0, 5, 4)), face_id=3, component_id=0),
        _face_group(((1, 2, 6), (1, 6, 5)), face_id=3, component_id=1),
        _face_group(((2, 3, 7), (2, 7, 6)), face_id=3, component_id=2),
    )
    return vertices, groups


def test_merge_cosurface_toggle_is_stable():
    vertices, groups = _three_coplanar_quads()
    for _repeat in range(2):
        merged, _surfaces = refine_face_groups(vertices, groups, merge_cosurface=True)
        assert len(merged) == 1
        assert merged[0].provenance == "record-merged"
        separate, _surfaces = refine_face_groups(
            vertices, groups, merge_cosurface=False
        )
        assert len(separate) == 3
        assert {item.provenance for item in separate} == {"record"}


@pytest.mark.parametrize("merge_cosurface", [True, False], ids=["merge", "no-merge"])
@pytest.mark.parametrize(
    "fixture",
    ["coplanar", "cylinder-halves", "hinge-16", "mixed-planes"],
    ids=["coplanar", "cylinder-halves", "hinge-16", "mixed-planes"],
)
def test_refine_preserves_the_exact_triangle_multiset(fixture, merge_cosurface):
    if fixture == "coplanar":
        vertices, groups = _three_coplanar_quads()
    elif fixture == "cylinder-halves":
        vertices, triangles = _cylinder_mesh(_CENTER, (1.0, 0.2, 0.3), 8.0, 20.0, segments=24)
        half = len(triangles) // 2
        groups = (
            _face_group(triangles[:half], face_id=1, component_id=0),
            _face_group(triangles[half:], face_id=1, component_id=1),
        )
    elif fixture == "hinge-16":
        vertices, triangles = _hinge_mesh(16.0)
        groups = (_face_group(triangles, face_id=7, component_id=3),)
    else:
        vertices, triangles = _mixed_plane_record()
        groups = (_face_group(triangles, face_id=7, component_id=3),)

    refined, _surfaces = refine_face_groups(
        vertices, groups, merge_cosurface=merge_cosurface
    )
    incoming = _triangle_counter(groups)
    outgoing = _triangle_counter(refined)
    assert outgoing == incoming
    assert sum((incoming - outgoing).values()) == 0
    assert sum((outgoing - incoming).values()) == 0


def _mixed_plane_record():
    vertices = [
        (0.0, 0.0, 0.0),
        (5.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (0.0, 10.0, 0.0),
        (5.0, 10.0, 0.0),
        (10.0, 10.0, 0.0),
        (10.0, 0.0, 5.0),
        (10.0, 10.0, 5.0),
        (10.0, 0.0, 10.0),
        (10.0, 10.0, 10.0),
    ]
    triangles = [
        (0, 1, 4),
        (0, 4, 3),
        (1, 2, 5),
        (1, 5, 4),
        (2, 6, 9),
        (2, 9, 5),
        (6, 8, 9),
        (6, 9, 7),
    ]
    return vertices, triangles


def test_refine_keeps_15_degree_fillet_as_cylinder():
    axis = (1.0, 0.0, 0.0)
    vertices, fillet_triangles = _fillet_mesh(_CENTER, axis, 5.0, 15.0, 3)
    fillet = _face_group(fillet_triangles, face_id=0, component_id=0)
    refined, surfaces = refine_face_groups(vertices, (fillet,))
    assert refined == (fillet,)
    fillet_surface = surfaces[(0, 0)]
    assert fillet_surface is not None
    _assert_radius(fillet_surface, 5.0, rel=1e-6)
    _assert_axis_parallel(fillet_surface.params["axis"], axis, atol=1e-9)


# ---------------------------------------------------------------- probe script


def _run_probe(*arguments):
    return subprocess.run(
        [sys.executable, str(PROBE_SCRIPT), *arguments],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )


def test_probe_script_selftest():
    result = _run_probe("--selftest")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "selftest ok" in result.stdout


def test_probe_csv_is_mechanically_valid():
    result = _run_probe("--check-csv", "--csv", str(PROBE_CSV))
    assert result.returncode == 0, result.stdout + result.stderr
