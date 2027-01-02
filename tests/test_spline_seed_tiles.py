"""The tiled seed search returns what sorting the whole scan returns."""

import math
import random

from catpart.brep import spline_geometry as sg


def _params(rng: random.Random, columns: int, rows: int) -> dict:
    control = tuple(
        tuple(
            (i + rng.random(), j + rng.random(), 3.0 * rng.random())
            for j in range(rows)
        )
        for i in range(columns)
    )
    knots = [tuple(float(k) for k in range(n - 2)) for n in (columns, rows)]
    mults = [(4,) + (1,) * (n - 4) + (4,) for n in (columns, rows)]
    return {
        "control_points": control, "weights": None, "u_degree": 3, "v_degree": 3,
        "u_knots": knots[0], "v_knots": knots[1],
        "u_multiplicities": mults[0], "v_multiplicities": mults[1],
    }


def _sorted_scan(patch, point, u_count, v_count):
    """The whole scan sorted, with the distance written as the module writes it."""
    px, py, pz = point
    found = []
    for u, v, (x, y, z) in patch.scan(u_count, v_count):
        dx, dy, dz = x - px, y - py, z - pz
        found.append((math.sqrt(dx * dx + dy * dy + dz * dz), u, v))
    return sorted(found)


def test_nearest_samples_match_a_full_sort() -> None:
    rng = random.Random(7)
    for columns, rows in ((4, 4), (9, 5), (23, 11)):
        patch = sg._patch(_params(rng, columns, rows))
        u_count, v_count = 2 * (columns - 3) + 3, 2 * (rows - 3) + 3
        for _ in range(100):
            point = (
                rng.uniform(-5, columns + 5),
                rng.uniform(-5, rows + 5),
                rng.uniform(-9, 9),
            )
            got = sg._nearest_samples(patch, point, u_count, v_count, 4)
            assert got == _sorted_scan(patch, point, u_count, v_count)[:4]


def test_nearest_samples_keep_ties_of_a_flat_patch() -> None:
    control = tuple(tuple((0.0, 0.0, 0.0) for _ in range(4)) for _ in range(4))
    params = _params(random.Random(1), 4, 4) | {"control_points": control}
    patch = sg._patch(params)
    got = sg._nearest_samples(patch, (1.0, 2.0, 3.0), 12, 12, 4)
    assert got == _sorted_scan(patch, (1.0, 2.0, 3.0), 12, 12)[:4]
