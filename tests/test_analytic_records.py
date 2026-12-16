"""Analytic face records (cadmpeg §5.8 port) and their unfitted-group fallback.

Corpus-free: every record is built here from the grammar, byte by byte.
"""

from __future__ import annotations

import math
import struct
from dataclasses import replace as dataclasses_replace

import pytest

from catpart.brep.analytic_face_fallback import fit_unfitted_from_records
from catpart.brep.analytic_records import iter_analytic_records
from catpart.brep.exact_types import FaceGroup, FaceSurface

SEGMENTS = 16

#: kind -> (prebyte, length, bounds offset, sense offset)
LAYOUT = {
    0x33: (0x1A, 73, 32, 72),
    0x34: (0x1A, 73, 32, 72),
    0x35: (0x12, 65, 24, 64),
    0x38: (0x1E, 77, 36, 76),
}


def _record(kind, params, *, center=(0.0, 0.0, 0.0), half=(1.0, 1.0, 1.0),
            sense=0x01, prebyte=None, tag=0x01020304):
    """One complete record: tag, prebyte, ``00 33 kind``, params, bounds, sense."""
    default_prebyte, length, bounds_at, sense_at = LAYOUT[kind]
    radius = math.sqrt(sum(h * h for h in half)) * 1.001
    out = bytearray(length)
    struct.pack_into("<I", out, 0, tag)
    out[4] = default_prebyte if prebyte is None else prebyte
    out[5:8] = bytes((0x00, 0x33, kind))
    struct.pack_into(f">{len(params)}f", out, 8, *params)
    struct.pack_into("<10f", out, bounds_at, *center, *half, *center, radius)
    out[sense_at] = sense
    return bytes(out)


def _only(data):
    records = iter_analytic_records(data)
    assert len(records) == 1
    return records[0]


def test_cylinder_axis_z_sign_rides_on_the_radius_sign() -> None:
    up = _only(_record(0x33, (1.0, 2.0, 3.0, 0.0, 0.0, 5.0)))
    down = _only(_record(0x33, (1.0, 2.0, 3.0, 0.0, 0.0, -5.0)))
    assert up.entity == "CYLINDRICAL_SURFACE"
    assert up.params["axis"] == (0.0, 0.0, 1.0)
    assert down.params["axis"] == (0.0, 0.0, -1.0)
    assert up.params["radius"] == down.params["radius"] == 5.0
    assert up.params["origin"] == (1.0, 2.0, 3.0)


def test_cone_is_decoded_at_its_apex_with_the_absolute_half_angle() -> None:
    cone = _only(_record(0x34, (0.0, 0.0, 60.0, 0.0, 0.0, -0.25)))
    assert cone.entity == "CONICAL_SURFACE"
    assert cone.params["origin"] == (0.0, 0.0, 60.0)
    assert cone.params["axis"] == (0.0, 0.0, -1.0)
    assert cone.params["radius"] == 0.0
    assert math.isclose(cone.params["semi_angle"], 0.25, rel_tol=1e-7)


def test_sphere_and_torus_parameters() -> None:
    sphere = _only(_record(0x35, (1.0, -2.0, 3.5, 4.0)))
    assert sphere.entity == "SPHERICAL_SURFACE"
    assert sphere.params == {"center": (1.0, -2.0, 3.5), "radius": 4.0}
    torus = _only(_record(0x38, (0.0, 0.0, 0.0, 0.6, 0.0, -10.0, 2.0)))
    assert torus.entity == "TOROIDAL_SURFACE"
    assert torus.params["major_radius"] == 10.0
    assert torus.params["minor_radius"] == 2.0
    assert torus.params["axis"][2] == pytest.approx(-0.8, abs=1e-7)


def test_unit_xy_pair_does_not_invent_a_z_component() -> None:
    # 0.6^2 + 0.8^2 in binary32 lands a hair below 1; that is roundoff.
    record = _only(_record(0x33, (0.0, 0.0, 0.0, 0.6, 0.8, 1.0)))
    assert record.params["axis"][2] == 0.0


def test_the_face_sense_byte_is_kept() -> None:
    assert _only(_record(0x35, (0.0, 0.0, 0.0, 1.0), sense=0xFF)).forward is False


@pytest.mark.parametrize(
    "data",
    [
        _record(0x33, (0.0, 0.0, 0.0, 0.0, 0.0, 1.0), prebyte=0x12),
        _record(0x33, (0.0, 0.0, 0.0, 0.0, 0.0, 1.0), sense=0x00),
        _record(0x33, (0.0, 0.0, 0.0, 0.0, 0.0, math.nan)),
        _record(0x33, (0.0, 0.0, 0.0, 0.9, 0.9, 1.0)),
        _record(0x34, (0.0, 0.0, 0.0, 0.0, 0.0, 1.6)),
        _record(0x35, (0.0, 0.0, 0.0, -1.0)),
        _record(0x33, (0.0, 0.0, 0.0, 0.0, 0.0, 1.0))[:-1],
    ],
    ids=["prebyte", "sense", "nan", "axis-norm", "half-angle", "radius", "truncated"],
)
def test_malformed_records_are_skipped(data) -> None:
    assert iter_analytic_records(data) == []


def test_a_box_outside_its_bounding_sphere_is_refused() -> None:
    good = bytearray(_record(0x35, (0.0, 0.0, 0.0, 1.0)))
    struct.pack_into("<f", good, 24 + 36, 0.5)  # sphere radius < box half-diagonal
    assert iter_analytic_records(bytes(good)) == []


def test_adjacent_records_inside_other_bytes_are_all_found() -> None:
    data = (
        b"\x00\x33\x33junk"
        + _record(0x35, (0.0, 0.0, 0.0, 1.0))
        + _record(0x33, (0.0, 0.0, 0.0, 0.0, 0.0, 2.0))
        + b"\x00\x33"
    )
    found = iter_analytic_records(data)
    assert [record.entity for record in found] == ["SPHERICAL_SURFACE", "CYLINDRICAL_SURFACE"]
    assert found[0].offset == 7


def _band(radius_at, z0: float, z1: float, *, outward: bool = True):
    """A surface-of-revolution band about +Z with ``radius_at(z)``."""
    vertices = []
    for z in (z0, z1):
        r = radius_at(z)
        for i in range(SEGMENTS):
            angle = 2.0 * math.pi * i / SEGMENTS
            vertices.append((r * math.cos(angle), r * math.sin(angle), z))
    triangles = []
    for i in range(SEGMENTS):
        a, a1 = i, (i + 1) % SEGMENTS
        b, b1 = SEGMENTS + i, SEGMENTS + (i + 1) % SEGMENTS
        pair = ((a, a1, b1), (a, b1, b))
        if not outward:
            pair = tuple((t[0], t[2], t[1]) for t in pair)
        triangles.extend(pair)
    group = FaceGroup(face_id=3, component_id=0, triangles=tuple(triangles), provenance="record")
    return vertices, group


def _box(z0, z1, r):
    return {"center": (0.0, 0.0, (z0 + z1) / 2), "half": (r, r, (z1 - z0) / 2)}


def test_an_unfitted_cylinder_group_takes_the_matching_record() -> None:
    vertices, group = _band(lambda z: 2.0, 0.0, 5.0)
    records = iter_analytic_records(
        _record(0x33, (0.0, 0.0, 0.0, 0.0, 0.0, 2.1), **_box(0.0, 5.0, 2.1))
        + _record(0x33, (0.0, 0.0, 0.0, 0.0, 0.0, 2.0), **_box(0.0, 5.0, 2.0))
    )
    out, stats = fit_unfitted_from_records(
        vertices, [group], {(3, 0): None}, records, tol_mm=1e-3
    )
    surface = out[(3, 0)]
    assert stats["filled"] == 1 and stats["filled_cylindrical"] == 1
    assert surface.entity == "CYLINDRICAL_SURFACE"
    assert surface.provenance == "decoded"
    assert surface.params["radius"] == 2.0
    assert surface.same_sense is True


def test_a_record_off_the_mesh_is_not_claimed() -> None:
    vertices, group = _band(lambda z: 2.0, 0.0, 5.0)
    records = iter_analytic_records(
        _record(0x33, (0.0, 0.0, 0.0, 0.0, 0.0, 2.01), **_box(0.0, 5.0, 2.0))
    )
    out, stats = fit_unfitted_from_records(
        vertices, [group], {(3, 0): None}, records, tol_mm=1e-3
    )
    assert out[(3, 0)] is None
    assert stats["filled"] == 0


def test_a_fitted_group_is_never_touched() -> None:
    vertices, group = _band(lambda z: 2.0, 0.0, 5.0)
    kept = FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )
    records = iter_analytic_records(
        _record(0x33, (0.0, 0.0, 0.0, 0.0, 0.0, 2.0), **_box(0.0, 5.0, 2.0))
    )
    out, stats = fit_unfitted_from_records(
        vertices, [group], {(3, 0): kept}, records, tol_mm=1e-3
    )
    assert out[(3, 0)] is kept
    assert stats["unfitted"] == 0


def test_a_cone_record_is_rebased_on_its_face_and_winding_sets_the_sense() -> None:
    half = 0.25
    # Apex at z=10, axis -Z: radius grows as z falls.
    vertices, group = _band(lambda z: (10.0 - z) * math.tan(half), 2.0, 6.0, outward=False)
    records = iter_analytic_records(
        _record(0x34, (0.0, 0.0, 10.0, 0.0, 0.0, -half), **_box(2.0, 6.0, 8.0 * math.tan(half)))
    )
    out, stats = fit_unfitted_from_records(
        vertices, [group], {(3, 0): None}, records, tol_mm=1e-3
    )
    surface = out[(3, 0)]
    assert stats["filled_conical"] == 1
    assert surface.params["origin"][2] == pytest.approx(4.0, abs=1e-5)
    assert surface.params["radius"] == pytest.approx(6.0 * math.tan(half), abs=1e-5)
    assert surface.same_sense is False


def _fitted_cylinder(radius: float) -> FaceSurface:
    return FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": radius},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )


def test_a_fitted_curved_surface_is_upgraded_to_the_matching_record() -> None:
    from catpart.brep.analytic_face_fallback import upgrade_fitted_from_records

    vertices, group = _band(lambda z: 2.0, 0.0, 5.0)
    guess = _fitted_cylinder(2.0000004)
    records = iter_analytic_records(
        _record(0x33, (0.0, 0.0, 0.0, 0.0, 0.0, 2.0), **_box(0.0, 5.0, 2.0))
    )
    out, stats = upgrade_fitted_from_records(
        vertices, [group], {(3, 0): guess}, records, tol_mm=1e-3
    )
    assert stats == {"candidates": 1, "upgraded": 1, "upgraded_cylindrical": 1}
    assert out[(3, 0)].provenance == "decoded"
    assert out[(3, 0)].params["radius"] == 2.0


def test_upgrade_keeps_planes_decoded_surfaces_and_unmatched_fits() -> None:
    from catpart.brep.analytic_face_fallback import upgrade_fitted_from_records

    vertices, group = _band(lambda z: 2.0, 0.0, 5.0)
    records = iter_analytic_records(
        _record(0x33, (0.0, 0.0, 0.0, 0.0, 0.0, 2.0), **_box(0.0, 5.0, 2.0))
    )
    plane = FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )
    decoded = dataclasses_replace(_fitted_cylinder(2.0), provenance="decoded")
    for kept in (plane, decoded):
        out, stats = upgrade_fitted_from_records(
            vertices, [group], {(3, 0): kept}, records, tol_mm=1e-3
        )
        assert out[(3, 0)] is kept
        assert stats["upgraded"] == 0
    off = iter_analytic_records(
        _record(0x33, (0.0, 0.0, 0.0, 0.0, 0.0, 2.01), **_box(0.0, 5.0, 2.0))
    )
    guess = _fitted_cylinder(2.0)
    out, stats = upgrade_fitted_from_records(
        vertices, [group], {(3, 0): guess}, off, tol_mm=1e-3
    )
    assert out[(3, 0)] is guess
    assert stats == {"candidates": 1, "upgraded": 0}
