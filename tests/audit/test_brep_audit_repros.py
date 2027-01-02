"""dyn-47 brep audit repros: each test pins ONE audited defect.

All four repros (AUD-01 through AUD-04) are now fixed regressions and run
green (AUD-01/AUD-04 fixed in dyn-48; AUD-02/AUD-03 fixed in dyn-49).
They are CI-safe synthetic repros: no corpus, no OCCT, no cargo.

The matching rows live in ``docs/evidence/data/brep-audit-findings.csv``
and the prose in ``docs/evidence/2026-12-07-brep-audit.md``.
"""

from __future__ import annotations

import math

from catpart.brep import boundary_weld, exact_solid
from catpart.brep.exact_types import FaceSurface
from catpart.geometry import composite


# ---------------------------------------------------------------------------
# AUD-01 (parity): the Rust see-body strip predicate runs on the flipped
# triple, so its exact-zero cross test is not winding invariant.
# ---------------------------------------------------------------------------


def _rust_strip_degenerate_count(idxs, points) -> int:
    """Mirror of port/src/geometry/seebody_gp.rs ``loop_triangles`` (strips).

    Since AUD-01 the Rust twin classifies ``lp[t], lp[t+1], lp[t+2]`` in
    loop order (exactly like the Python reference) and applies the
    odd-window winding flip only to the emitted index triple.
    """
    count = 0
    for t in range(len(idxs) - 2):
        a, b, c = points[idxs[t]], points[idxs[t + 1]], points[idxs[t + 2]]
        if a == b or b == c or a == c or composite._cross_zero(a, b, c):
            count += 1
    return count


def test_strip_degeneracy_predicate_is_winding_invariant() -> None:
    # The six LCP elements of the brep-audit twin-fuzz seed 20261207 case
    # 128 (500 seeded mutations of the seebody fixtures).
    points = [
        (0.0, 0.0, 0.0),
        (10.0, 946073408.0, 1.2384653406927304e-38),
        (0.0, 0.0, 0.0),
        (5.980786687289178e-39, 0.0, 0.0),
        (0.0, 5.980786687289178e-39, 5.980786687289178e-39),
        (5.980786687289178e-39, 0.0, 5.934868939210182e-39),
    ]
    loop = [0, 1, 2, 3]
    _python_triangles, python_degenerate = composite._loop_triangles(
        0x42, loop, points
    )
    rust_degenerate = _rust_strip_degenerate_count(loop, points)
    assert rust_degenerate == python_degenerate


# ---------------------------------------------------------------------------
# AUD-02 (metric-integrity): rule 3's volume comparison is skipped when the
# mesh volume is falsy, so a zero-volume mesh validates.
# ---------------------------------------------------------------------------


class _StubValidator:
    """A worker response with no kernel behind it (the metric is the unit)."""

    def __init__(self, response: dict) -> None:
        self.response = response

    def validate(self, step_path, vertices=None, triangles=None, mesh_volume_mm3=None):
        return dict(self.response)


def _load_exact_step_validate():
    import importlib.util
    import sys
    from pathlib import Path

    script = (
        Path(__file__).resolve().parents[2]
        / "scripts"
        / "triage"
        / "exact_step_validate.py"
    )
    spec = importlib.util.spec_from_file_location("exact_step_validate", script)
    module = importlib.util.module_from_spec(spec)
    sys.modules["exact_step_validate"] = module
    spec.loader.exec_module(module)
    return module


def test_rule3_is_not_ok_without_a_volume_comparison(tmp_path) -> None:
    esv = _load_exact_step_validate()
    step_path = tmp_path / "selftest.stp"
    step_path.write_text(esv._selftest_step(), encoding="utf-8")
    validator = _StubValidator(
        {
            "n_solids": 1,
            "is_valid": True,
            "free_edges": 0,
            "volume_mm3": 1000.0,
            "per_solid_volumes": [1000.0],
            "mesh_volume_mm3": 0.0,
            "max_edge_face_dist_mm": 0.0,
            "max_vertex_dist_mm": 0.0,
            "occt_statuses": [],
        }
    )
    result = esv.validate_exact_step(
        validator,
        step_path,
        vertices=[[0.0, 0.0, 0.0]],
        triangles=[[0, 0, 0]],
        mesh_volume_mm3=0.0,
    )
    assert result.rule1_ok
    assert result.rule2_ok
    assert not result.rule3_ok


# ---------------------------------------------------------------------------
# AUD-03 (wrong-geometry): the coaxial cone/cone intercept double-applies the
# axis sign, so the returned circle does not lie on the second cone.
# ---------------------------------------------------------------------------


def _cone(origin, axis, radius, semi_angle) -> FaceSurface:
    return FaceSurface(
        entity="CONICAL_SURFACE",
        params={
            "origin": origin,
            "axis": axis,
            "radius": radius,
            "semi_angle": semi_angle,
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )


def _cone_residual(surface: FaceSurface, point) -> float:
    origin, axis, radius, semi_angle = exact_solid._cone_equation(surface)
    delta = tuple(point[i] - origin[i] for i in range(3))
    height = sum(delta[i] * axis[i] for i in range(3))
    radial = math.sqrt(sum((delta[i] - height * axis[i]) ** 2 for i in range(3)))
    return radial - (radius + math.tan(semi_angle) * height)


def test_coaxial_cone_intersection_lies_on_both_cones() -> None:
    first = _cone((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.0, math.pi / 4.0)
    second = _cone((0.0, 0.0, 10.0), (0.0, 0.0, -1.0), 20.0, math.pi / 4.0)
    geometry = exact_solid._coaxial_cone_geometry(first, second)
    assert geometry is not None
    _kind, center, axis, _reference, semi_1, _semi_2, _directions = geometry
    helper = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = exact_solid._unit(exact_solid._cross(axis, helper))
    v = exact_solid._cross(axis, u)
    for step in range(8):
        angle = 2.0 * math.pi * step / 8
        point = tuple(
            center[i] + semi_1 * (math.cos(angle) * u[i] + math.sin(angle) * v[i])
            for i in range(3)
        )
        assert abs(_cone_residual(first, point)) <= 1e-6
        assert abs(_cone_residual(second, point)) <= 1e-6


# ---------------------------------------------------------------------------
# AUD-04 (wrong-geometry): the tolerance weld chains through one bucketed
# anchor, so a cluster can span twice the declared tolerance.
# ---------------------------------------------------------------------------


def test_grid_clusters_never_span_more_than_the_tolerance() -> None:
    tol = 1e-4
    # The middle point is the anchor (processed first by index order); both
    # ends are within tol of it and 2*tol apart from each other.
    vertices = [(tol, 0.0, 0.0), (0.0, 0.0, 0.0), (2.0 * tol, 0.0, 0.0)]
    clusters = boundary_weld._grid_clusters(vertices, [0, 1, 2], tol)
    assert clusters
    for cluster in clusters:
        for left in cluster:
            for right in cluster:
                assert math.dist(vertices[left], vertices[right]) <= tol
