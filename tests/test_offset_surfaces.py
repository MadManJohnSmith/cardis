"""Unit tests for framed class 0x31 offset surfaces and Store._surface evaluation."""

from __future__ import annotations

import math
import struct

import pytest

from catpart.brep import framed_solid as fs
from catpart.brep import spline_geometry, stored_profiles
from catpart.brep import stored_solid as ss
from catpart.brep.exact_types import FaceGroup
from tests.test_framed_solid import Records, bits, shorts, solid_cube, torus
from tests.test_stored_topology import cube


def _e5_ref(record_id: int) -> bytes:
    return b"\x81\x78" + struct.pack("<I", record_id)


def _plane_payload(
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
    u_axis: tuple[float, float, float] = (1.0, 0.0, 0.0),
    v_axis: tuple[float, float, float] = (0.0, 1.0, 0.0),
) -> bytes:
    return b"\x80" + struct.pack(
        "<15d", *origin, *u_axis, *v_axis, -10.0, 10.0, -10.0, 10.0, 1.0, 1.0
    )


def _cylinder_payload(radius: float = 5.0, turn: float = 1.0) -> bytes:
    return b"\x80" + struct.pack(
        "<16d",
        0.0, 0.0, 0.0,
        1.0, 0.0, 0.0,
        0.0, 1.0, 0.0,
        radius,
        0.0, 2.0 * math.pi * radius / turn,
        0.0, 10.0,
        turn, 1.0,
    )


def _sphere_payload(radius: float = 5.0) -> bytes:
    return b"\x80" + struct.pack(
        "<19d",
        0.0, 0.0, 0.0,
        radius, 0.0, 0.0,
        0.0, radius, 0.0,
        0.0, 0.0, radius,
        radius,
        0.0, 2.0 * math.pi,
        -math.pi / 2.0, math.pi / 2.0,
        radius,
        0.0,
    )


def _cone_payload(
    wall: float = math.pi / 4.0,
    radius: float = 3.0,
    w: float = 1.0,
    v_high: float = 10.0,
) -> bytes:
    return b"\x80" + struct.pack(
        "<23d",
        0.0, 0.0, 0.0,
        1.0, 0.0, 0.0,
        0.0, 1.0, 0.0,
        0.0, 0.0, w,
        wall,
        radius,
        0.0, 2.0 * math.pi,
        0.0, v_high,
        1.0,
        1.0, 0.0,
        0.0, 0.0,
    )


def _parabolic_nurbs_payload() -> bytes:
    """Quadratic B-spline patch z = 0.05 * (u^2 + v^2) over [0, 4] x [0, 4]."""
    knots = (0.0, 4.0)
    mults = (3, 3)
    # Bezier poles for z = 0.05 * (u^2 + v^2) on [0, 4] x [0, 4]:
    # 1D quadratic t^2 on [0, 4] has Bezier control values [0, 0, 16].
    vals = (0.0, 0.0, 16.0)
    coords = (0.0, 2.0, 4.0)
    poles = []
    for i, u in enumerate(coords):
        for j, v in enumerate(coords):
            poles.extend((u, v, 0.05 * (vals[i] + vals[j])))
    lane = struct.pack("<5I2d2I", 2, 0, 0, 2, 0, *knots, *mults)
    return b"\x80" + lane + lane + b"\x00\x00" + struct.pack(f"<{len(poles)}d", *poles)


@pytest.mark.parametrize("by_id", [True, False])
def test_framed_class_0x31_decodes_to_e5_0xd7(by_id: bool) -> None:
    records = Records()
    plane_frame = struct.pack("<9d", 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    plane_limits = struct.pack("<6d", 0.0, 10.0, 0.0, 10.0, 1.0, 1.0)
    absent = sum((x == 0.0) << k for k, x in enumerate((1.0, 0.0, 0.0, 0.0, 1.0, 0.0)))
    plane_packed = plane_frame[:24] + bytes((0x40 | absent,))
    plane_packed += struct.pack("<2d", 1.0, 1.0) + plane_limits[:32]
    plane_id = records.add(0x27, (), plane_frame + plane_limits, plane_packed)
    offset_tail = struct.pack("<d", 2.5)
    offset_id = records.add(0x31, (plane_id,), offset_tail, offset_tail)
    # Pad run to >= 6 records so _runs detects the framed stream.
    for _ in range(5):
        records.add(0x5D, (), b"\x00", b"\x00")

    decoded = fs.read_framed_records(records.part(by_id))
    assert offset_id in decoded
    record_class, _payload = decoded[offset_id]
    assert record_class == ss.OFFSET
    store = ss.Store(decoded)
    surf = store.surface(offset_id)
    assert surf.kind == ss.PLANE
    assert surf.point(3.0, 4.0) == pytest.approx((3.0, 4.0, 2.5))


def test_framed_0x31_rejects_malformed_tails() -> None:
    assert fs._offset_surface(1, struct.pack("<d", 1.5), False) == struct.pack("<d", 1.5)
    assert fs._offset_surface(1, b"\x01" + struct.pack("<d", -2.0), False) == struct.pack("<d", -2.0)
    assert fs._offset_surface(1, struct.pack("<d", math.nan), False) is None
    assert fs._offset_surface(1, struct.pack("<d", math.inf), False) is None
    assert fs._offset_surface(1, b"\x00\x00\x00", False) is None
    assert fs._offset_surface(2, struct.pack("<d", 1.0), False) is None


@pytest.mark.parametrize("by_id", [True, False])
def test_framed_solid_step_with_offset_plane_face(by_id: bool) -> None:
    """Replace the top plane of a cube with a class 0x31 offset of z=0 by +10 mm."""
    size = 10.0
    records = Records()
    faces = [[tuple(size * x for x in p) for p in face] for face in cube(0.0)]
    planes = []
    for idx, face in enumerate(faces):
        u = tuple((b - a) / size for a, b in zip(face[0], face[1]))
        v = tuple((b - a) / size for a, b in zip(face[0], face[3]))
        frame = struct.pack("<9d", *face[0], *u, *v)
        limits = struct.pack("<6d", 0.0, size, 0.0, size, 1.0, 1.0)
        absent = sum((x == 0.0) << k for k, x in enumerate((*u, *v)))
        packed = frame[:24] + bytes((0x40 | absent,))
        packed += struct.pack("<2d", *(x for x in (*u, *v) if x)) + limits[:32]
        if idx == 0:
            # Create base plane shifted back along normal by 2.0 mm, then offset +2.0 mm.
            n = (
                u[1] * v[2] - u[2] * v[1],
                u[2] * v[0] - u[0] * v[2],
                u[0] * v[1] - u[1] * v[0],
            )
            shifted_origin = tuple(o - 2.0 * ni for o, ni in zip(face[0], n))
            base_frame = struct.pack("<9d", *shifted_origin, *u, *v)
            base_packed = base_frame[:24] + bytes((0x40 | absent,))
            base_packed += struct.pack("<2d", *(x for x in (*u, *v) if x)) + limits[:32]
            base_id = records.add(0x27, (), base_frame + limits, base_packed)
            off_tail = struct.pack("<d", 2.0)
            surf_id = records.add(0x31, (base_id,), off_tail, off_tail)
            planes.append((surf_id, face[0], u, v))
        else:
            planes.append((records.add(0x27, (), frame + limits, packed), face[0], u, v))

    points = sorted({p for face in faces for p in face})
    corner = {p: records.add(0x5D, (), b"\0", b"\0") for p in points}
    edges: dict[tuple, int] = {}
    uses: dict[tuple, list] = {}
    for face in faces:
        for a, b in zip(face, face[1:] + face[:1]):
            uses.setdefault((min(a, b), max(a, b)), []).append(face)
    for (a, b), (one, other) in uses.items():
        way = tuple((y - x) / size for x, y in zip(a, b))
        forms = []
        for face in (one, other):
            plane_id, origin, u, v = planes[faces.index(face)]
            offset = [x - o for x, o in zip(a, origin)]
            numbers = [sum(x * y for x, y in zip(offset, axis)) for axis in (u, v)]
            numbers += [sum(x * y for x, y in zip(way, axis)) for axis in (u, v)]
            line = struct.pack("<6d", *numbers, 0.0, size)
            forms.append(records.add(0x18, (plane_id,), b"\x01" + line, b"\x01" + line))
        curve = records.add(0x23, tuple(forms), b"\x81", b"\x81")
        ends = []
        for value in (0.0, size):
            one_end = struct.pack("<dI", value, 1) * 2
            how = b"\x88" if value == 0.0 else b"\x84"
            ends.append(records.add(0x06, (curve, forms[0]), b"\x82" + one_end, how))
        edges[a, b] = records.add(0x5E, (curve, corner[a], corner[b], *ends), b"\x21", b"\x21")
    shell = []
    for face, (plane_id, *_frame) in zip(faces, planes):
        ids, senses = [], []
        for a, b in zip(face, face[1:] + face[:1]):
            ids += [plane_id, edges[min(a, b), max(a, b)]]
            senses += [1, 1, 1 if a < b else -1]
        loop = records.add(
            0x62, (*ids, plane_id), b"\x84" + shorts(1, *senses, 1), b"\x84" + bits(senses, 0, 8)
        )
        shell.append(records.add(0x5F, (plane_id, loop), b"\x05", b"\x05"))
    held = records.add(
        0x61, tuple(shell), b"\x86" + shorts(1, *[1] * 6, 1), bits([1] * 6, 1, 4)
    )
    cell = records.add(0x60, (held,), b"", b"")
    lump = records.add(0x65, (cell,), b"\x05\x0d", b"\x05\x0d")
    records.add(0x5B, (lump,), b"", b"")
    groups = [
        FaceGroup(index, 0, ((points.index(f[0]), points.index(f[1]), points.index(f[2])),
                             (points.index(f[0]), points.index(f[2]), points.index(f[3]))), "record")
        for index, f in enumerate(faces)
    ]
    export = fs.framed_solid_step(records.part(by_id), points, groups)
    assert export.refusal is None
    assert export.step_text.count("ADVANCED_FACE") == 6
    assert export.step_text.count("MANIFOLD_SOLID_BREP") == 1
    assert "OFFSET_SURFACE" not in export.step_text


def test_stored_solid_offset_analytic_surfaces() -> None:
    store = ss.Store(
        {
            1: (ss.PLANE, _plane_payload()),
            2: (ss.OFFSET, _e5_ref(1) + struct.pack("<d", 3.5)),
            3: (ss.CYLINDER, _cylinder_payload(radius=5.0)),
            4: (ss.OFFSET, _e5_ref(3) + struct.pack("<d", 2.0)),
            5: (ss.SPHERE, _sphere_payload(radius=5.0)),
            6: (ss.OFFSET, _e5_ref(5) + struct.pack("<d", -1.5)),
            7: (ss.CONE, _cone_payload(wall=math.pi / 4.0, radius=4.0)),
            8: (ss.OFFSET, _e5_ref(7) + struct.pack("<d", 1.0)),
            9: (ss.TORUS, torus(8.0, 2.0)),
            10: (ss.OFFSET, _e5_ref(9) + struct.pack("<d", 0.5)),
            11: (ss.OFFSET, _e5_ref(3) + struct.pack("<d", 0.0)),
        }
    )
    assert store.surface(2).point(1.0, 2.0) == pytest.approx((1.0, 2.0, 3.5))
    cyl = store.surface(4)
    assert cyl.kind == ss.CYLINDER
    assert cyl.frame[4] == pytest.approx(7.0)
    assert cyl.scales[0] == pytest.approx(5.0)  # keeps base arc-length scale
    assert cyl.point(0.0, 3.0) == pytest.approx((7.0, 0.0, 3.0))

    sph = store.surface(6)
    assert sph.kind == ss.SPHERE
    assert sph.frame[4] == pytest.approx(3.5)
    assert sph.point(0.0, 0.0) == pytest.approx((3.5, 0.0, 0.0))

    cone_base = store.surface(7)
    cone_off = store.surface(8)
    assert cone_off.kind == ss.CONE
    # Outward normal of cone at u=0, wall=pi/4 is (+sin(pi/4), 0, -cos(pi/4)).
    p0 = cone_base.point(0.0, 2.0)
    p1 = cone_off.point(0.0, 2.0)
    s2 = math.sqrt(0.5)
    assert p1 == pytest.approx((p0[0] + s2, p0[1], p0[2] - s2))

    tor_off = store.surface(10)
    assert tor_off.kind == ss.TORUS
    assert tor_off.frame[5] == pytest.approx(2.5)
    assert tor_off.point(0.0, 0.0) == pytest.approx((10.5, 0.0, 0.0))

    # Zero offset returns an equivalent base surface.
    zero_off = store.surface(11)
    base_cyl = store.surface(3)
    assert zero_off.kind == base_cyl.kind
    assert zero_off.frame == base_cyl.frame
    assert zero_off.scales == base_cyl.scales
    assert zero_off.point(0.5, 2.0) == pytest.approx(base_cyl.point(0.5, 2.0))


def test_stored_solid_offset_nurbs_patch_materializes_bspline() -> None:
    base_payload = _parabolic_nurbs_payload()
    store = ss.Store(
        {
            1: (ss.NURBS, base_payload),
            2: (ss.OFFSET, _e5_ref(1) + struct.pack("<d", 0.5)),
        }
    )
    base = store.surface(1)
    offset = store.surface(2)
    assert offset.kind == ss.NURBS
    assert isinstance(offset.frame, dict)
    # Check several interior points against analytical normal of z = 0.05*(u^2 + v^2).
    for u in (0.5, 2.0, 3.5):
        for v in (0.5, 2.0, 3.5):
            px, py, pz = base.point(u, v)
            nx, ny, nz = -0.1 * u, -0.1 * v, 1.0
            norm = math.sqrt(nx * nx + ny * ny + nz * nz)
            expected = (px + 0.5 * nx / norm, py + 0.5 * ny / norm, pz + 0.5 * nz / norm)
            assert offset.point(u, v) == pytest.approx(expected, abs=1e-4)


def test_stored_solid_offset_fails_closed_on_degenerate_offset() -> None:
    store = ss.Store(
        {
            1: (ss.CYLINDER, _cylinder_payload(radius=2.0)),
            2: (ss.OFFSET, _e5_ref(1) + struct.pack("<d", -2.5)),
            3: (ss.OFFSET, _e5_ref(1) + struct.pack("<d", math.nan)),
        }
    )
    with pytest.raises(ss.Unread, match="surface-0xd7"):
        store.surface(2)
    with pytest.raises(ss.Unread, match="surface-0xd7"):
        store.surface(3)


def test_framed_cube_baseline_unchanged() -> None:
    records, points, groups = solid_cube()
    export = fs.framed_solid_step(records.part(False), points, groups)
    assert export.refusal is None


def test_stored_solid_offset_tip_origin_cone() -> None:
    """Tip-origin cones (radius < 1e-3) keep point(u, v) aligned with base.point(u, v) + d*n."""
    wall = math.pi / 4.0
    out, up = math.cos(wall), math.sin(wall)
    store = ss.Store(
        {
            1: (ss.CONE, _cone_payload(wall=wall, radius=0.0, v_high=10.0)),
            2: (ss.OFFSET, _e5_ref(1) + struct.pack("<d", 0.5)),
            3: (ss.OFFSET, _e5_ref(2) + struct.pack("<d", 0.3)),
            4: (ss.CONE, _cone_payload(wall=wall, radius=0.0, w=-1.0, v_high=10.0)),
            5: (ss.OFFSET, _e5_ref(4) + struct.pack("<d", 0.5)),
        }
    )
    base = store.surface(1)
    off = store.surface(2)
    chained = store.surface(3)
    assert off.kind == ss.CONE
    assert off.frame[5] > 0.0  # STEP placement radius stays positive
    for u in (0.0, 0.7, 2.1):
        for v in (1.0, 5.0, 9.0):
            p0 = base.point(u, v)
            normal = (up * math.cos(u), up * math.sin(u), -out)
            expected = tuple(p0[i] + 0.5 * normal[i] for i in range(3))
            assert off.point(u, v) == pytest.approx(expected, abs=1e-12)
            assert ss._distance(off, off.point(u, v)) == pytest.approx(0.0, abs=1e-12)
            expected_chained = tuple(p0[i] + 0.8 * normal[i] for i in range(3))
            assert chained.point(u, v) == pytest.approx(expected_chained, abs=1e-12)

    # Left-handed tip-origin cone: analytic offset matches _surface_unit_normal (du x dv).
    lh_base = store.surface(4)
    lh_off = store.surface(5)
    assert lh_base.flipped is True
    assert lh_off.flipped is True
    for u in (0.5, 1.2):
        for v in (2.0, 6.0):
            n_fd = ss._surface_unit_normal(lh_base, u, v, (0.0, 2.0 * math.pi), (0.0, 10.0))
            assert n_fd is not None
            p0 = lh_base.point(u, v)
            expected = tuple(p0[i] + 0.5 * n_fd[i] for i in range(3))
            assert lh_off.point(u, v) == pytest.approx(expected, abs=1e-8)
            assert ss._distance(lh_off, lh_off.point(u, v)) == pytest.approx(0.0, abs=1e-12)


def test_stored_solid_offset_self_intersecting_torus() -> None:
    """Self-intersecting tori (minor >= major) offset analytically without transposing (u, v)."""
    store = ss.Store(
        {
            1: (ss.TORUS, torus(2.0, 3.0)),
            2: (ss.OFFSET, _e5_ref(1) + struct.pack("<d", 0.2)),
            3: (ss.TORUS, torus(2.0, 2.1)),
            4: (ss.OFFSET, _e5_ref(3) + struct.pack("<d", -0.5)),
            5: (ss.TORUS, torus(2.0, 3.0, w=-1.0)),
            6: (ss.OFFSET, _e5_ref(5) + struct.pack("<d", 0.2)),
        }
    )
    # Case 1: stays self-intersecting (minor 3.0 -> 3.2 >= major 2.0).
    base = store.surface(1)
    off = store.surface(2)
    assert base.patch is not None
    assert base.flipped is True
    assert off.kind == ss.TORUS
    assert off.frame[5] == pytest.approx(3.2)
    assert off.patch is not None
    assert off.flipped is True
    su, sv = base.scales
    for turn in (0.0, 1.0, 2.5):
        for tube in (0.2, 0.8, 1.2):
            u, v = turn * su, tube * sv
            p0 = base.point(u, v)
            # Outward tube normal at (turn, tube):
            normal = (
                math.cos(tube) * math.cos(turn),
                math.cos(tube) * math.sin(turn),
                math.sin(tube),
            )
            expected = tuple(p0[i] + 0.2 * normal[i] for i in range(3))
            assert off.point(u, v) == pytest.approx(expected, abs=1e-12)
            # Written rational B-spline patch contains off.point(u, v) exactly.
            _pu, _pv, _pt, gap = spline_geometry.surface_nearest(
                off.patch, expected, span_seeds=True, descend=True
            )
            assert gap == pytest.approx(0.0, abs=1e-9)

    # Case 2: offset inward past major (minor 2.1 -> 1.6 < major 2.0) drops patch & un-flips.
    in_base = store.surface(3)
    in_off = store.surface(4)
    assert in_base.patch is not None
    assert in_off.kind == ss.TORUS
    assert in_off.frame[5] == pytest.approx(1.6)
    assert in_off.patch is None
    assert in_off.flipped is False
    assert in_off.point(0.0, 0.0) == pytest.approx((3.6, 0.0, 0.0))

    # Case 3: left-handed self-intersecting torus keeps flipped=False and offsets along du x dv.
    lh_base = store.surface(5)
    lh_off = store.surface(6)
    assert lh_base.patch is not None
    assert lh_base.flipped is False
    assert lh_off.kind == ss.TORUS
    assert lh_off.frame[5] == pytest.approx(2.8)
    assert lh_off.patch is not None
    assert lh_off.flipped is False
    su, sv = lh_base.scales
    u, v = 0.5 * su, 0.4 * sv
    n_fd = ss._surface_unit_normal(lh_base, u, v, (0.0, 2.0 * math.pi * su), (0.0, math.pi * sv))
    assert n_fd is not None
    p0 = lh_base.point(u, v)
    expected = tuple(p0[i] + 0.2 * n_fd[i] for i in range(3))
    assert lh_off.point(u, v) == pytest.approx(expected, abs=1e-7)
    _pu, _pv, _pt, gap = spline_geometry.surface_nearest(
        lh_off.patch, lh_off.point(u, v), span_seeds=True, descend=True
    )
    assert gap == pytest.approx(0.0, abs=1e-9)


def test_offset_of_a_revolution_takes_the_arc_length_of_its_base() -> None:
    """Revolution patches store radian knots while point() takes arc length."""
    scale, angle = 5.0, 0.5
    sweep = stored_profiles.StoredRevolution(
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
        0.0,
        angle * scale,
        scale,
        None,
    )
    line = {
        "degree": 1,
        "control_points": [(4.0, 0.0, 0.0), (5.0, 0.0, 10.0)],
        "knots": [0.0, 10.0],
        "multiplicities": [2, 2],
        "weights": [1.0, 1.0],
    }
    base = ss.Surface(
        ss.REVOLUTION,
        lambda u, v: sweep.point((4.0 + u / 10.0, 0.0, u), v),
        ss._revolved(line, sweep.origin, sweep.u_axis, sweep.v_axis, sweep.axis, sweep.angles),
        (None, scale),
    )
    offset = ss._offset_surface(base, 0.5)
    assert offset is not None
    slant = math.hypot(1.0, 0.1)
    for u, turn in ((1.0, 0.05), (5.0, 0.25), (9.0, 0.45)):
        # du x dv of this cone points toward the axis.
        ring, height = 4.0 + u / 10.0 - 0.5 / slant, u + 0.05 / slant
        wanted = (ring * math.cos(turn), ring * math.sin(turn), height)
        assert offset.point(u, turn * scale) == pytest.approx(wanted, abs=1e-4)

