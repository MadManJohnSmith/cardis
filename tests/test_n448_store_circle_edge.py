"""N-448: decoded store circles as the fallback of the exact edge stage.

The intersection ladder of ``_build_edge_curve`` is unchanged; a store
circle is tried only when it refuses ``edge-spline-exceeded``, and only a
circle that is anchored on both vertices and lies on both surfaces is
accepted.
"""

from __future__ import annotations

import math

import pytest

from catpart.brep.exact_solid import (
    ExactSolidError,
    FaceSurface,
    _build_edge_curve,
    _store_circle_edge,
)


def _cylinder(
    origin, axis, radius: float, max_mm: float = 0.0
) -> FaceSurface:
    return FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": origin, "axis": axis, "radius": radius},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=max_mm,
    )


def _arc(radius: float, start: float, stop: float, count: int, z: float = 1.0):
    return [
        (
            -87.5 + radius * math.cos(start + (stop - start) * i / (count - 1)),
            -29.5 + radius * math.sin(start + (stop - start) * i / (count - 1)),
            z,
        )
        for i in range(count)
    ]


# A hole split into two faces whose separate fits are not exactly
# coaxial (radius 1.49995 vs 1.50000 mm, axis tilt 1.5e-4 rad): the shape
# of the dev edges this fallback closes.  The ladder cannot intersect two
# almost identical cylinders; the store records the 1.5 mm circle.
LOWER = _cylinder(
    (-87.49999964873531, -29.499916538471567, -0.032576102869869866),
    (-3.4010573545438143e-07, -0.0001465130251716094, 0.9999999892669089),
    1.4999465079187597,
    0.00027202792599867465,
)
UPPER = _cylinder(
    (-87.5, -29.499998350275188, 4.0),
    (0.0, 0.0, 1.0),
    1.500001311922809,
    2.6112355477891924e-06,
)
STORE = [((-80.0, -10.0, 1.0), 1.5), ((-87.5, -29.5, 1.0), 1.5)]


def _seam_edge():
    return LOWER, UPPER, _arc(1.4999739091536952, math.pi, 2.0 * math.pi, 15)


def test_seam_circle_without_store_circles_still_refuses() -> None:
    surface_a, surface_b, chain = _seam_edge()
    with pytest.raises(ExactSolidError) as caught:
        _build_edge_curve(surface_a, surface_b, chain, chain[0], chain[-1])
    assert caught.value.refusal == "edge-spline-exceeded"


def test_seam_circle_is_built_from_a_store_circle() -> None:
    surface_a, surface_b, chain = _seam_edge()
    curve = _build_edge_curve(
        surface_a, surface_b, chain, chain[0], chain[-1], STORE
    )
    assert curve.kind == "CIRCLE"
    assert not curve.closed
    assert curve.start == chain[0] and curve.end == chain[-1]
    assert curve.semi_axis_1 == pytest.approx(1.4999739091536952, abs=1e-9)
    assert curve.center == pytest.approx((-87.5, -29.5, 1.0), abs=1e-9)
    assert abs(curve.axis[2]) == pytest.approx(1.0)
    # The arc runs from the first to the last chain vertex the short way.
    second = (
        curve.axis[1] * curve.reference[2] - curve.axis[2] * curve.reference[1],
        curve.axis[2] * curve.reference[0] - curve.axis[0] * curve.reference[2],
        curve.axis[0] * curve.reference[1] - curve.axis[1] * curve.reference[0],
    )
    middle = chain[len(chain) // 2]
    toward_middle = sum((middle[i] - curve.center[i]) * second[i] for i in range(3))
    assert (toward_middle > 0.0) == curve.same_sense


def test_closed_seam_circle_is_built_from_a_store_circle() -> None:
    surface_a, surface_b, _ = _seam_edge()
    chain = _arc(1.4999739091536952, 0.0, 2.0 * math.pi, 25)
    chain[-1] = chain[0]
    curve = _build_edge_curve(
        surface_a, surface_b, chain, chain[0], chain[-1], STORE
    )
    assert curve.kind == "CIRCLE"
    assert curve.closed


def test_store_circle_off_the_surfaces_is_rejected() -> None:
    # The chain sits on the 1.5 mm store circle, but the other face was
    # fitted as a wider cylinder (the dev misfits this fallback must not
    # paper over): the arc leaves that face, so no circle is offered.
    wider = _cylinder((-87.5, -29.5, 0.0), (0.0, 0.0, 1.0), 2.5)
    chain = _arc(1.5, math.pi, 1.5 * math.pi, 5)
    assert (
        _store_circle_edge(UPPER, wider, chain, chain[0], chain[-1], STORE)
        is None
    )
    assert _store_circle_edge(
        UPPER, UPPER, chain, chain[0], chain[-1], STORE
    ) is not None


def test_store_circle_far_from_the_chain_is_not_a_candidate() -> None:
    surface_a, surface_b, chain = _seam_edge()
    with pytest.raises(ExactSolidError):
        _build_edge_curve(
            surface_a,
            surface_b,
            chain,
            chain[0],
            chain[-1],
            [((-87.5, -29.5, 1.0), 1.51)],
        )


def test_an_edge_the_ladder_builds_ignores_store_circles() -> None:
    plane = FaceSurface(
        entity="PLANE",
        params={"normal": (0.0, 0.0, 1.0), "origin": (0.0, 0.0, 1.0)},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )
    cylinder = _cylinder((-87.5, -29.5, 0.0), (0.0, 0.0, 1.0), 1.5)
    chain = _arc(1.5, 0.0, math.pi / 2.0, 5)
    plain = _build_edge_curve(plane, cylinder, chain, chain[0], chain[-1])
    seeded = _build_edge_curve(
        plane, cylinder, chain, chain[0], chain[-1], [((-87.5, -29.5, 1.0), 1.5001)]
    )
    assert plain.kind == "CIRCLE"
    assert seeded == plain
