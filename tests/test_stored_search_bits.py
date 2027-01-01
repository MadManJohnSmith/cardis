"""The quick searches on stored surfaces give the bits of the plain ones."""

from __future__ import annotations

import bisect
import itertools
import math
import random

import pytest
from test_framed_sweeps import _parabola, _payload, _ruled, _screw

from catpart.brep import curves, framed_sweeps, store_face_fallback
from catpart.brep import stored_extrusions as ext
from catpart.brep import stored_revolutions as rev
from catpart.brep.curve_index import IndexedCircle, infer_coaxial_pairs
from catpart.brep.exact_types import FaceGroup

UP = (0.0, 0.0, 1.0)


def _bits(value):
    if isinstance(value, float):
        return value.hex()
    return tuple(_bits(item) for item in value) if isinstance(value, (tuple, list)) else value


def _profile(rng: random.Random, degree: int, rational: bool) -> ext.Profile:
    knots = tuple(itertools.accumulate(rng.uniform(0.1, 2.0) for _ in range(4)))
    inner = tuple(rng.randint(1, degree) for _ in knots[1:-1])
    count = degree + 1 + sum(inner)
    return ext.Profile(
        degree,
        knots,
        (degree + 1, *inner, degree + 1),
        tuple((2.0 + rng.random(), rng.uniform(-1, 1), 0.5 * k) for k in range(count)),
        tuple(rng.uniform(0.5, 2.0) for _ in range(count)) if rational else None,
    )


def _plain_at(profile: ext.Profile, parameter: float):
    """De Boor on lists, as loops."""
    full, degree = profile._full, profile.degree
    span = min(
        max(bisect.bisect_right(full, parameter) - 1, degree), len(full) - degree - 2
    )
    weights = profile.weights or (1.0,) * len(profile.poles)
    work = [
        [*(c * weights[i] for c in profile.poles[i]), weights[i]]
        for i in range(span - degree, span + 1)
    ]
    slope = [0.0] * 4
    for level in range(1, degree + 1):
        if level == degree:
            width = full[span + 1] - full[span]
            slope = [degree * (b - a) / width for a, b in zip(work[-2], work[-1])]
        for index in range(degree, level - 1, -1):
            low = full[index + span - degree]
            high = full[index + 1 + span - level]
            share = (parameter - low) / (high - low)
            work[index] = [
                (1.0 - share) * a + share * b for a, b in zip(work[index - 1], work[index])
            ]
    x, y, z, w = work[-1]
    point = (x / w, y / w, z / w)
    return point, tuple((slope[k] - point[k] * slope[3]) / w for k in range(3))


def _plain_foot(samples, apart, slope):
    """The feet that sixty halvings leave, from the three nearest samples."""
    for index in sorted(range(len(samples)), key=apart.__getitem__)[:3]:
        low = samples[max(index - 1, 0)][0]
        high = samples[min(index + 1, len(samples) - 1)][0]
        for _ in range(60):
            middle = 0.5 * (low + high)
            if slope(middle) > 0.0:
                low = middle
            else:
                high = middle
        yield from (low, high)


@pytest.mark.parametrize("rational", [False, True])
@pytest.mark.parametrize("degree", [1, 2, 3, 5])
def test_a_profile_and_its_feet(degree: int, rational: bool) -> None:
    rng = random.Random(10 * degree + rational)
    for _ in range(5):
        profile = _profile(rng, degree, rational)
        low, high = profile.knots[0], profile.knots[-1]
        for t in (*profile.knots, *(rng.uniform(low - 0.1, high + 0.1) for _ in range(20))):
            assert _bits(profile.at(t)) == _bits(_plain_at(profile, t))

        wall = ext.Extrusion(profile, UP, (0.0, 1.0))
        turned = rev.Revolution(profile, (0.0, 0.0, 0.0), UP, (0.0, 1.0))
        for _ in range(4):
            point = (rng.uniform(1, 4), rng.uniform(-1, 1), rng.uniform(-1, 4))

            def across(place, point=point):
                return math.hypot(*wall._flat(ext._sub(point, place)))

            def along(t, point=point):
                place, tangent = _plain_at(profile, t)
                return ext._dot(wall._flat(ext._sub(point, place)), tangent)

            feet = _plain_foot(
                profile.samples, [across(place) for _, place in profile.samples], along
            )
            best = (math.inf, 0.0)
            for t in feet:
                gap = across(_plain_at(profile, t)[0])
                if gap < best[0]:
                    best = (gap, t)
            want = (*best, _plain_at(profile, best[1])[1])
            assert _bits(wall._foot(point)) == _bits(want)
            assert _bits(wall._foot(point)) == _bits(want)  # the kept one

            radius, height = turned._flat(point)

            def rise(t, radius=radius, height=height):
                place, tangent = _plain_at(profile, t)
                r, h = turned._flat(place)
                out, up = ext._dot(tangent, turned._azimuth), ext._dot(tangent, UP)
                return (radius - r) * out + (height - h) * up

            curve = turned._curve
            apart = [math.hypot(r - radius, h - height) for _, r, h in curve]
            best = (math.inf, 0.0)
            for t in _plain_foot(curve, apart, rise):
                r, h = turned._flat(_plain_at(profile, t)[0])
                gap = math.hypot(radius - r, height - h)
                if gap < best[0]:
                    best = (gap, t)
            assert _bits(turned._foot(point)) == _bits(best)
            assert _bits(turned._foot(list(point))) == _bits(best)


def _plain_sweep_at(sweep, parameter: float, columns: range):
    span = min(
        max(bisect.bisect_right(sweep.knots, parameter) - 1, 0), len(sweep.knots) - 2
    )
    width = sweep.knots[span + 1] - sweep.knots[span]
    t = (parameter - sweep.knots[span]) / width
    out = []
    for column in columns:
        f0, d0, s0 = sweep.jets[span][column]
        f1, d1, s1 = sweep.jets[span + 1][column]
        b0, b1, b2 = f0, d0 * width, 0.5 * s0 * width * width
        rise, slope = f1 - b0 - b1 - b2, d1 * width - b1 - 2.0 * b2
        bend = 0.5 * s1 * width * width - b2
        b3 = 10.0 * rise - 4.0 * slope + bend
        b4 = -15.0 * rise + 7.0 * slope - 2.0 * bend
        b5 = 6.0 * rise - 3.0 * slope + bend
        out.append(
            (
                b0 + t * (b1 + t * (b2 + t * (b3 + t * (b4 + t * b5)))),
                (b1 + t * (2 * b2 + t * (3 * b3 + t * (4 * b4 + t * 5 * b5)))) / width,
                (2 * b2 + t * (6 * b3 + t * (12 * b4 + t * 20 * b5))) / (width * width),
            )
        )
    return out


#: The arc of the second fillet closes to one point at its start.
SWEEPS = {
    "fillet": (0x32, lambda: _payload(_parabola), lambda t: _parabola(t)[0]),
    "closing": (0x32, lambda: _payload(_parabola, turn=0.8), lambda t: _parabola(t)[0]),
    "ruled": (0x39, _ruled, lambda t: _screw(t)[0]),
}


@pytest.mark.parametrize("name", SWEEPS)
def test_a_sweep_and_its_feet(name: str) -> None:
    record, data, path = SWEEPS[name]
    sweep = framed_sweeps._read(record, data())
    rng = random.Random(record)
    for t in (*sweep.knots, *(rng.uniform(-3.5, 3.5) for _ in range(30))):
        for columns in (range(6), range(3, 6), range(len(sweep.jets[0]))):
            got = sweep.at(t, columns)
            assert _bits(got) == _bits(_plain_sweep_at(sweep, t, columns))
            values = [jet[0] for jet in _plain_sweep_at(sweep, t, range(columns.stop))]
            assert _bits(sweep._values(t, columns.stop)) == _bits(values)
    for _ in range(20):
        point = tuple(a + rng.uniform(-0.3, 0.3) for a in path(rng.uniform(-1.5, 1.5)))
        feet = sweep._feet(point)
        nearest = min(feet, key=lambda foot: sweep._reach(point, foot))
        for _again in range(2):
            assert _bits(sweep.distance(point)) == _bits(
                min(sweep._reach(point, foot) for foot in feet)
            )
            assert _bits(sweep._nearest(point)) == _bits(nearest)
    if record == 0x32:
        short = 0
        for t in (*sweep.knots, *(rng.uniform(-1.5, 1.5) for _ in range(20))):
            jets = _plain_sweep_at(sweep, t, range(9))
            ends = [tuple(jet[0] for jet in jets[k : k + 3]) for k in (0, 3, 6)]
            across = framed_sweeps._cross(*(framed_sweeps._sub(e, ends[2]) for e in ends[:2]))
            if math.hypot(*across) <= framed_sweeps._SHORT_ARC * sweep.radius**2:
                short += 1
                across = framed_sweeps._scaled([jet[1] for jet in jets[6:]], sweep._sense)
            unit = framed_sweeps._scaled(across, 1.0 / math.hypot(*across))
            assert _bits(sweep._section(t)) == _bits((*ends, unit))
        assert (short > 0) == (name == "closing")


def _band(turn: float):
    """A band of facets on no surface in particular, near the axis of some circles."""
    rng = random.Random(3)
    rings = [
        (r * math.cos(a + turn), r * math.sin(a + turn), z + rng.uniform(-0.05, 0.05))
        for z, r in ((0.0, 2.0), (1.0, 2.6))
        for a in (0.5 * k for k in range(6))
    ]
    triangles = [t for k in range(5) for t in ((k, k + 1, k + 7), (k, k + 7, k + 6))]
    return rings, FaceGroup(1, 0, tuple(triangles), "record")


def test_the_pairs_past_the_bound_change_neither_the_match_nor_the_seeds() -> None:
    rng = random.Random(5)
    circles = tuple(
        IndexedCircle((0.0, 0.0, z), 2.0 + 0.6 * z + d, curves.FAMILY_CIRCLE, k, 0)
        for k, (z, d) in enumerate(
            [(0.0, 0.0), (1.0, 0.0), *((rng.uniform(0, 3), rng.choice([0, 0.1, 1])) for _ in range(20))]
        )
    )
    cylinders, cones = infer_coaxial_pairs(circles, max_seeds=20_000)
    assert len(cylinders) + len(cones) > 4 * store_face_fallback.SEED_TOP
    vertices, group = _band(0.0)
    points = vertices
    triangles = [tuple(vertices[i] for i in t) for t in group.triangles]
    subset = store_face_fallback._rank_subset(points)
    for tol_mm in (1e-3, 0.2, 5.0):
        ranked = sorted(
            [
                (store_face_fallback.cylinder_residual(subset, s.origin, s.axis, s.radius), k, s)
                for k, s in enumerate(cylinders)
            ]
            + [
                (
                    store_face_fallback.cone_residual(
                        subset, s.origin, s.axis, s.radius, s.semi_angle
                    ),
                    len(cylinders) + k,
                    s,
                )
                for k, s in enumerate(cones)
            ],
            key=lambda item: item[:2],
        )
        full = []
        for residual, order, s in ranked:
            if residual <= tol_mm:
                if hasattr(s, "semi_angle"):
                    worst = store_face_fallback.cone_residual(
                        points, s.origin, s.axis, s.radius, s.semi_angle
                    )
                else:
                    worst = store_face_fallback.cylinder_residual(
                        points, s.origin, s.axis, s.radius
                    )
                if worst <= tol_mm:
                    full.append((worst, order, s))
        surface, axes = store_face_fallback._exact_surface(
            points, triangles, cylinders, cones, tol_mm
        )
        assert axes == [s.axis for _, _, s in ranked[: store_face_fallback.SEED_TOP]]
        if not full:
            assert surface is None
            continue
        worst, _order, best = min(full, key=lambda item: item[:2])
        assert (surface.max_mm, surface.params["origin"], surface.params["radius"]) == (
            worst,
            best.origin,
            best.radius,
        )


def test_a_second_try_of_a_part_fits_only_the_faces_that_are_new(monkeypatch) -> None:
    fits = []
    fit = store_face_fallback.sf.fit_cone_group
    monkeypatch.setattr(
        store_face_fallback.sf,
        "fit_cone_group",
        lambda vertices, group, **options: fits.append(group) or fit(vertices, group, **options),
    )
    circles = tuple(
        IndexedCircle((0.0, 0.0, z), r, curves.FAMILY_CIRCLE, k, 0)
        for k, (z, r) in enumerate([(0.0, 2.5), (1.0, 3.5)])
    )
    vertices, group = _band(0.0)
    moved = _band(1.0)[0]
    known: dict = {}

    def run(vertices, known):
        return store_face_fallback.fit_unfitted_from_store(
            vertices, [group], {(1, 0): None}, circles, tol_mm=1e-3, known=known
        )

    first = run(vertices, known)
    assert len(fits) == 1
    assert run(vertices, known) == first == run(vertices, None)
    assert len(fits) == 2
    # The same triangles, with their corners in another place.
    run(moved, known)
    assert len(fits) == 3
