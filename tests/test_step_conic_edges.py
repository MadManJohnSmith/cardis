"""``PARABOLA`` and ``HYPERBOLA`` edge curves of the STEP writer (#863).

Each solid is a prism: a conic arc and its chord, extruded. The curved face is
the exact B-spline surface of the same arc, so a wrong conic leaves its own
surface, and the volume has a closed form.

The tests of the text run everywhere. The round trip needs the OCCT venv.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from test_step_entities import esv, requires_occt

from catpart.brep.step_entities import StepEntityArena, StepEntityError

HEIGHT = 7.0
FOCAL, HALF_WIDTH = 2.5, 6.0
#: The imaginary semi-axis is the larger one: that is not valid in an ellipse.
SEMI_AXIS, SEMI_IMAG, U_END = 3.0, 4.0, 1.1

#: A tilted right-handed frame (origin, x, y, z).
FRAME = (
    (10.0, -20.0, 5.0),
    (2 / 3, 2 / 3, 1 / 3),
    (-2 / 3, 1 / 3, 2 / 3),
    (1 / 3, -2 / 3, 2 / 3),
)


def _world(x: float, y: float, z: float) -> tuple[float, float, float]:
    origin, *axes = FRAME
    return tuple(
        origin[k] + sum(c * axis[k] for c, axis in zip((x, y, z), axes)) for k in range(3)
    )


def _parabola_arc() -> tuple[list, list[float], list]:
    """Bezier poles, weights and points of ``x = y^2 / 4f``."""
    x_end = HALF_WIDTH**2 / (4 * FOCAL)
    poles = [(x_end, -HALF_WIDTH), (-x_end, 0.0), (x_end, HALF_WIDTH)]
    u_end = HALF_WIDTH / (2 * FOCAL)
    params = [u_end * k / 8 for k in range(-8, 9)]
    return poles, [1.0] * 3, [(FOCAL * u * u, 2 * FOCAL * u) for u in params]


def _hyperbola_arc() -> tuple[list, list[float], list]:
    """Bezier poles, weights and points of the positive branch."""
    cosh, sinh = math.cosh(U_END), math.sinh(U_END)
    poles = [
        (SEMI_AXIS * cosh, -SEMI_IMAG * sinh),
        (SEMI_AXIS / cosh, 0.0),
        (SEMI_AXIS * cosh, SEMI_IMAG * sinh),
    ]
    params = [U_END * k / 8 for k in range(-8, 9)]
    points = [(SEMI_AXIS * math.cosh(u), SEMI_IMAG * math.sinh(u)) for u in params]
    return poles, [1.0, cosh, 1.0], points


def _conic_prism(kind: str) -> tuple[str, list[list[float]]]:
    """The solid between a conic arc and its chord, and points of its two arcs."""
    arena = StepEntityArena(f"{kind}_prism")
    axis, ref_dir = FRAME[3], FRAME[1]
    poles, weights, points = _parabola_arc() if kind == "parabola" else _hyperbola_arc()

    def conic(z: float) -> int:
        center = _world(0.0, 0.0, z)
        if kind == "parabola":
            return arena.parabola(center, axis, FOCAL, ref_dir)
        return arena.hyperbola(center, axis, SEMI_AXIS, SEMI_IMAG, ref_dir)

    def segment(p, q) -> int:
        return arena.edge_curve(p, q, arena.line(p, [b - a for a, b in zip(p, q)]))

    p0, q0 = _world(*poles[0], 0.0), _world(*poles[2], 0.0)
    p1, q1 = _world(*poles[0], HEIGHT), _world(*poles[2], HEIGHT)
    arc0, arc1 = arena.edge_curve(p0, q0, conic(0.0)), arena.edge_curve(p1, q1, conic(HEIGHT))
    chord0, chord1 = segment(p0, q0), segment(p1, q1)
    side_p, side_q = segment(p0, p1), segment(q0, q1)

    wall = arena.b_spline_surface_with_knots({
        "u_degree": 2,
        "v_degree": 1,
        "control_points": [[_world(*pole, z) for z in (0.0, HEIGHT)] for pole in poles],
        "weights": [[weight, weight] for weight in weights],
        "u_multiplicities": [3, 3],
        "v_multiplicities": [2, 2],
        "u_knots": [0.0, 1.0],
        "v_knots": [0.0, 1.0],
    })
    down = tuple(-c for c in axis)
    faces = [
        (arena.plane(p1, axis), [(chord1, True), (arc1, False)], True),
        (arena.plane(p0, down), [(arc0, True), (chord0, False)], True),
        (
            arena.plane(p0, ref_dir),
            [(chord0, True), (side_q, True), (chord1, False), (side_p, False)],
            True,
        ),
        (wall, [(arc0, False), (side_p, True), (arc1, True), (side_q, False)], False),
    ]
    arena.manifold_solid_brep(arena.closed_shell([
        arena.advanced_face(
            face_id,
            "decoded",
            [arena.face_outer_bound(arena.edge_loop([
                arena.oriented_edge(edge, forward) for edge, forward in loop
            ]))],
            surface,
            same_sense,
        )
        for face_id, (surface, loop, same_sense) in enumerate(faces)
    ]))
    return arena.render(), [list(_world(x, y, z)) for x, y in points for z in (0.0, HEIGHT)]


def test_conic_records() -> None:
    arena = StepEntityArena("conics")
    parabola = arena.parabola((1, 2, 3), (0, 0, 1), 2.5, (0, 1, 0))
    hyperbola = arena.hyperbola((1, 2, 3), (0, 0, 1), 3.0, 4.0, (0, 1, 0))
    placement = arena.axis2_placement_3d((1, 2, 3), (0, 0, 1), (0, 1, 0))
    assert arena.body(parabola) == f"PARABOLA('',#{placement},2.5)"
    assert arena.body(hyperbola) == f"HYPERBOLA('',#{placement},3.,4.)"
    assert arena.parabola((1, 2, 3), (0, 0, 1), 2.5, (0, 1, 0)) == parabola


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf])
def test_conic_sizes_must_be_positive_and_finite(bad: float) -> None:
    arena = StepEntityArena("bad_conics")
    with pytest.raises(StepEntityError, match="focal_dist"):
        arena.parabola((0, 0, 0), (0, 0, 1), bad)
    with pytest.raises(StepEntityError, match="semi_axis"):
        arena.hyperbola((0, 0, 0), (0, 0, 1), bad, 1.0)
    with pytest.raises(StepEntityError, match="semi_imag_axis"):
        arena.hyperbola((0, 0, 0), (0, 0, 1), 1.0, bad)


@pytest.mark.parametrize("arc", [_parabola_arc, _hyperbola_arc])
def test_the_wall_has_the_arc_of_the_conic(arc) -> None:
    """The fixture itself: a point of the conic is on the rational Bezier arc."""
    poles, weights, points = arc()
    (_, y0), (_, _), (_, y2) = poles
    for x, y in points:
        # By symmetry y is monotonic in t, so bisection finds the parameter.
        low, high = 0.0, 1.0
        for _ in range(80):
            t = (low + high) / 2
            basis = [(1 - t) ** 2, 2 * t * (1 - t), t * t]
            w = sum(b * c for b, c in zip(basis, weights))
            at = [sum(b * c * p[k] for b, c, p in zip(basis, weights, poles)) / w for k in (0, 1)]
            low, high = (t, high) if at[1] < y else (low, t)
        assert y0 <= y <= y2
        assert at == pytest.approx([x, y], abs=1e-12)


@pytest.mark.parametrize("kind", ["parabola", "hyperbola"])
def test_conic_prism_passes_rule_1(kind: str) -> None:
    text, _ = _conic_prism(kind)
    outcome = esv.analyze_rule1(text)
    assert outcome.ok
    assert text.count(f"= {kind.upper()}(") == 2


@requires_occt
@pytest.mark.parametrize(
    ("kind", "area"),
    [
        ("parabola", 4 / 3 * HALF_WIDTH * HALF_WIDTH**2 / (4 * FOCAL)),
        ("hyperbola", SEMI_AXIS * SEMI_IMAG * (math.sinh(U_END) * math.cosh(U_END) - U_END)),
    ],
)
def test_occt_reads_the_conic_edges(tmp_path: Path, kind: str, area: float) -> None:
    text, vertices = _conic_prism(kind)
    path = tmp_path / "part.stp"
    path.write_text(text, encoding="utf-8")
    with esv.PersistentOCCTValidator() as validator:
        result = esv.validate_exact_step(
            validator, path, vertices=vertices, allow_missing_rule3=True
        )
    assert result.ok and result.refusal is None
    assert result.is_valid and result.free_edges == 0 and result.n_solids == 1
    assert result.volume_mm3 == pytest.approx(area * HEIGHT, rel=1e-9)
    assert result.max_vertex_dist_mm <= 1e-6
