"""N-428: unfitted face groups get a store-circle seed (corpus-free)."""

from __future__ import annotations

import math

from catpart.brep import curves
from catpart.brep.curve_index import IndexedCircle
from catpart.brep.exact_types import FaceGroup, FaceSurface
from catpart.brep.store_face_fallback import (
    cone_residual,
    cylinder_residual,
    fit_unfitted_from_store,
)

SEGMENTS = 12


def _circle(center, radius, offset):
    return IndexedCircle(center, radius, curves.FAMILY_CIRCLE, offset, 0)


def _frustum(r0: float, r1: float, height: float, *, outward: bool = True):
    """A cone band from ``(z=0, r0)`` to ``(z=height, r1)``, vertices on the cone."""
    vertices = []
    for z, r in ((0.0, r0), (height, r1)):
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
    group = FaceGroup(
        face_id=7, component_id=0, triangles=tuple(triangles), provenance="record"
    )
    return vertices, group


def test_exact_cone_from_a_coaxial_circle_pair() -> None:
    vertices, group = _frustum(2.0, 3.0, 1.0)
    circles = (_circle((0.0, 0.0, 0.0), 2.0, 1), _circle((0.0, 0.0, 1.0), 3.0, 2))
    out, stats = fit_unfitted_from_store(
        vertices, [group], {(7, 0): None}, circles, tol_mm=1e-3
    )
    surface = out[(7, 0)]
    assert stats == {"unfitted": 1, "exact_pair": 1, "seeded_fit": 0}
    assert surface.entity == "CONICAL_SURFACE"
    assert surface.provenance == "decoded"
    assert surface.max_mm <= 1e-9
    assert math.isclose(surface.params["semi_angle"], math.atan(1.0))
    assert surface.same_sense is True


def test_reversed_winding_flips_the_sense() -> None:
    vertices, group = _frustum(2.0, 3.0, 1.0, outward=False)
    circles = (_circle((0.0, 0.0, 0.0), 2.0, 1), _circle((0.0, 0.0, 1.0), 3.0, 2))
    out, _stats = fit_unfitted_from_store(
        vertices, [group], {(7, 0): None}, circles, tol_mm=1e-3
    )
    assert out[(7, 0)].same_sense is False


def test_exact_cylinder_from_equal_circles() -> None:
    vertices, group = _frustum(2.0, 2.0, 5.0)
    circles = (_circle((0.0, 0.0, 0.0), 2.0, 1), _circle((0.0, 0.0, 5.0), 2.0, 2))
    out, stats = fit_unfitted_from_store(
        vertices, [group], {(7, 0): None}, circles, tol_mm=1e-3
    )
    assert stats["exact_pair"] == 1
    assert out[(7, 0)].entity == "CYLINDRICAL_SURFACE"
    assert out[(7, 0)].params["radius"] == 2.0


def test_fitted_groups_are_never_touched() -> None:
    vertices, group = _frustum(2.0, 3.0, 1.0)
    kept = FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )
    circles = (_circle((0.0, 0.0, 0.0), 2.0, 1), _circle((0.0, 0.0, 1.0), 3.0, 2))
    fitted = {(7, 0): kept}
    out, stats = fit_unfitted_from_store(
        vertices, [group], fitted, circles, tol_mm=1e-3
    )
    assert out[(7, 0)] is kept
    assert stats == {"unfitted": 0, "exact_pair": 0, "seeded_fit": 0}
    assert out is not fitted


def test_no_store_circles_changes_nothing() -> None:
    vertices, group = _frustum(2.0, 3.0, 1.0)
    out, stats = fit_unfitted_from_store(
        vertices, [group], {(7, 0): None}, (), tol_mm=1e-3
    )
    assert out == {(7, 0): None}
    assert stats == {"unfitted": 1, "exact_pair": 0, "seeded_fit": 0}


def test_circles_off_the_face_give_no_exact_pair() -> None:
    vertices, group = _frustum(2.0, 3.0, 1.0)
    circles = (_circle((0.0, 0.0, 0.0), 2.5, 1), _circle((0.0, 0.0, 1.0), 3.5, 2))
    _out, stats = fit_unfitted_from_store(
        vertices, [group], {(7, 0): None}, circles, tol_mm=1e-3
    )
    assert stats["exact_pair"] == 0


def test_residuals() -> None:
    points = [(2.0, 0.0, 0.0), (0.0, 2.001, 3.0)]
    assert math.isclose(
        cylinder_residual(points, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 2.0),
        0.001,
        rel_tol=1e-9,
    )
    cone_points = [(2.0, 0.0, 0.0), (3.0, 0.0, 1.0)]
    assert (
        cone_residual(cone_points, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 2.0, math.pi / 4)
        < 1e-12
    )


def test_builder_and_checker_agree_on_outcome():
    import importlib.util
    from pathlib import Path

    triage = Path(__file__).resolve().parents[1] / "scripts" / "triage"

    def load(name):
        spec = importlib.util.spec_from_file_location(name, triage / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    build = load("build_n428_csvs")
    check = load("check_n428_csvs")
    cases = [
        (
            "emitter_refused",
            "emitter_refused",
            "unfitted-faces",
            "unfitted-faces",
            "unchanged",
        ),
        (
            "emitter_refused",
            "emitter_refused",
            "unfitted-faces",
            "edge-spline-exceeded",
            "moved_cause",
        ),
        ("emitter_refused", "exact_ok", "unfitted-faces", "exact_ok", "gained_exact"),
        ("exact_ok", "validation_failed", "exact_ok", "rule2", "lost_exact"),
    ]
    for before, after, before_cause, after_cause, expected in cases:
        assert build.outcome(before, after, before_cause, after_cause) == expected
        row = {
            "before_status": before,
            "after_status": after,
            "before_cause": before_cause,
            "after_cause": after_cause,
        }
        assert check._outcome(row) == expected
