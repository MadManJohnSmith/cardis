"""Regression tests for the dyn-49 Brep audit findings AUD-02 and AUD-03.

AUD-02 (metric integrity): ``exact_step_validate.validate_exact_step``
must refuse rule 3 when the worker did not actually run the fidelity
comparison.  The old ``if mesh_volume:`` guard treated a 0.0 volume as
"nothing to compare" and a missing vertex list as a vacuous pass.

AUD-03 (wrong geometry): ``exact_solid._coaxial_cone_geometry`` must
place its intersection circle on both coaxial surfaces for same- and
opposite-facing cones and for cone/cylinder pairs.  The old intercept
applied the axis sign twice, so opposite-facing pairs produced a circle
that only satisfied one surface.

Both findings are pure-Python: no corpus, no OCCT, no cargo.
"""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import pytest

from catpart.brep import exact_solid
from catpart.brep.exact_types import FaceSurface

ROOT = Path(__file__).resolve().parents[1]
VALIDATE_SCRIPT = ROOT / "scripts" / "triage" / "exact_step_validate.py"

_spec = importlib.util.spec_from_file_location(
    "exact_step_validate_audit_aud02", VALIDATE_SCRIPT
)
esv = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = esv  # dataclasses resolves __module__ via sys.modules
_spec.loader.exec_module(esv)


# ---------------------------------------------------------------------------
# AUD-02: rule 3 is fail-closed
# ---------------------------------------------------------------------------


class _StubValidator:
    """A worker response with no kernel behind it (the metric is the unit)."""

    def __init__(self, response: dict) -> None:
        self.response = response
        self.last_request: dict | None = None

    def validate(self, step_path, vertices=None, triangles=None, mesh_volume_mm3=None):
        self.last_request = {
            "vertices": vertices,
            "triangles": triangles,
            "mesh_volume_mm3": mesh_volume_mm3,
        }
        return dict(self.response)


def _worker_facts(**overrides):
    facts = {
        "n_solids": 1,
        "is_valid": True,
        "free_edges": 0,
        "volume_mm3": 1000.0,
        "per_solid_volumes": [1000.0],
        "mesh_volume_mm3": 1000.0,
        "max_edge_face_dist_mm": 0.0,
        "max_vertex_dist_mm": 0.0,
        "occt_statuses": [],
    }
    facts.update(overrides)
    return facts


_VERTICES = [[0.0, 0.0, 0.0]]
_TRIANGLES = [[0, 0, 0]]


@pytest.fixture()
def step_path(tmp_path: Path) -> Path:
    path = tmp_path / "selftest.stp"
    path.write_text(esv._selftest_step(), encoding="utf-8")
    return path


def _run(step_path: Path, facts: dict, **kwargs):
    return esv.validate_exact_step(
        _StubValidator(facts), step_path, **kwargs
    )


def test_aud02_rule3_cannot_vacuously_pass(step_path: Path) -> None:
    """A rule-2 pass without any mesh input must still refuse rule 3."""
    facts = _worker_facts()
    facts.pop("mesh_volume_mm3")
    facts.pop("max_vertex_dist_mm")
    result = _run(step_path, facts)
    assert result.rule1_ok
    assert result.rule2_ok
    assert not result.rule3_ok
    assert not result.ok
    assert result.rel_volume_err is None
    assert result.refusal is not None and result.refusal.startswith("rule3:")


@pytest.mark.parametrize(
    ("worker_volume", "supplied_volume"),
    [
        (0.0, 0.0),
        (-1000.0, -1000.0),
        (math.nan, math.nan),
        (None, None),
        (None, 1000.0),  # caller supplied it, the worker dropped it
    ],
    ids=["zero", "negative", "nan", "both-none", "worker-omitted"],
)
def test_aud02_bad_mesh_volume_fails_closed(
    step_path: Path, worker_volume, supplied_volume
) -> None:
    result = _run(
        step_path,
        _worker_facts(mesh_volume_mm3=worker_volume),
        vertices=_VERTICES,
        triangles=_TRIANGLES,
        mesh_volume_mm3=supplied_volume,
    )
    assert result.rule2_ok
    assert not result.rule3_ok
    assert not result.ok
    assert result.rel_volume_err is None


@pytest.mark.parametrize(
    "max_dist",
    [None, math.nan, 1.001e-3],
    ids=["none", "nan", "too-far"],
)
def test_aud02_bad_max_vertex_distance_fails_closed(
    step_path: Path, max_dist
) -> None:
    result = _run(
        step_path,
        _worker_facts(max_vertex_dist_mm=max_dist),
        vertices=_VERTICES,
        mesh_volume_mm3=1000.0,
    )
    assert result.rule2_ok
    assert not result.rule3_ok
    assert not result.ok


@pytest.mark.parametrize("vertices", [None, []], ids=["none", "empty"])
def test_aud02_missing_vertices_fail_closed(step_path: Path, vertices) -> None:
    result = _run(
        step_path,
        _worker_facts(),
        vertices=vertices,
        mesh_volume_mm3=1000.0,
    )
    assert result.rule2_ok
    assert not result.rule3_ok
    assert not result.ok


def test_aud02_allow_missing_rule3_skips_only_absent_inputs(
    step_path: Path,
) -> None:
    facts = _worker_facts()
    facts.pop("mesh_volume_mm3")
    facts.pop("max_vertex_dist_mm")
    result = _run(step_path, facts, allow_missing_rule3=True)
    assert result.rule1_ok and result.rule2_ok and result.rule3_ok
    assert result.ok and result.refusal is None
    assert result.mesh_volume_mm3 is None
    assert result.rel_volume_err is None
    assert result.max_vertex_dist_mm is None


def test_aud02_allow_missing_rule3_still_checks_supplied_volume(
    step_path: Path,
) -> None:
    result = _run(
        step_path,
        _worker_facts(mesh_volume_mm3=0.0),
        vertices=_VERTICES,
        triangles=_TRIANGLES,
        mesh_volume_mm3=0.0,
        allow_missing_rule3=True,
    )
    assert result.rule2_ok
    assert not result.rule3_ok
    assert not result.ok


def test_aud02_allow_missing_rule3_still_checks_supplied_vertices(
    step_path: Path,
) -> None:
    result = _run(
        step_path,
        _worker_facts(max_vertex_dist_mm=None),
        vertices=_VERTICES,
        mesh_volume_mm3=1000.0,
        allow_missing_rule3=True,
    )
    assert result.rule2_ok
    assert not result.rule3_ok
    assert not result.ok


def test_aud02_empty_fidelity_containers_are_not_absent(
    step_path: Path,
) -> None:
    """An empty list is supplied input, not permission to skip the rule."""
    facts = _worker_facts()
    facts.pop("mesh_volume_mm3")
    facts.pop("max_vertex_dist_mm")
    result = _run(
        step_path,
        facts,
        vertices=[],
        triangles=[],
        allow_missing_rule3=True,
    )
    assert result.rule2_ok
    assert not result.rule3_ok
    assert not result.ok


def test_aud02_full_comparison_passes(step_path: Path) -> None:
    result = _run(
        step_path,
        _worker_facts(
            volume_mm3=1000.05,
            per_solid_volumes=[1000.05],
            mesh_volume_mm3=1000.0,
            max_vertex_dist_mm=1e-4,
        ),
        vertices=_VERTICES,
        triangles=_TRIANGLES,
        mesh_volume_mm3=1000.0,
    )
    assert result.rule1_ok and result.rule2_ok and result.rule3_ok
    assert result.ok and result.refusal is None
    assert result.rel_volume_err == pytest.approx(5e-5)
    assert result.max_vertex_dist_mm == pytest.approx(1e-4)


def test_aud02_relative_volume_error_over_tolerance_fails(
    step_path: Path,
) -> None:
    result = _run(
        step_path,
        _worker_facts(volume_mm3=1001.0, per_solid_volumes=[1001.0]),
        vertices=_VERTICES,
        mesh_volume_mm3=1000.0,
    )
    assert result.rule2_ok
    assert not result.rule3_ok
    assert not result.ok
    assert result.rel_volume_err == pytest.approx(1e-3)
    assert result.refusal is not None and "rel_volume_err=" in result.refusal


def test_aud02_non_finite_solid_volume_fails_closed(step_path: Path) -> None:
    result = _run(
        step_path,
        _worker_facts(volume_mm3=math.nan, per_solid_volumes=[math.nan]),
        vertices=_VERTICES,
        mesh_volume_mm3=1000.0,
    )
    assert not result.rule2_ok
    assert not result.rule3_ok
    assert not result.ok


# ---------------------------------------------------------------------------
# AUD-03: coaxial cone geometry
# ---------------------------------------------------------------------------


def _surface(
    entity: str,
    origin,
    axis,
    radius: float,
    semi_angle: float | None = None,
) -> FaceSurface:
    params: dict[str, object] = {
        "origin": origin,
        "axis": axis,
        "radius": radius,
    }
    if semi_angle is not None:
        params["semi_angle"] = semi_angle
    return FaceSurface(
        entity=entity,
        params=params,
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )


def _cone(origin, axis, radius: float, semi_angle: float) -> FaceSurface:
    return _surface("CONICAL_SURFACE", origin, axis, radius, semi_angle)


def _cylinder(origin, axis, radius: float) -> FaceSurface:
    return _surface("CYLINDRICAL_SURFACE", origin, axis, radius)


def _residual(surface: FaceSurface, point) -> float:
    """Signed distance from ``point`` to the axisymmetric surface."""
    origin, axis, radius, semi_angle = exact_solid._axisymmetric_equation(surface)
    delta = exact_solid._sub(point, origin)
    height = exact_solid._dot(delta, axis)
    radial = exact_solid._norm(
        exact_solid._sub(delta, exact_solid._scale(axis, height))
    )
    return radial - (radius + math.tan(semi_angle) * height)


def _circle_points(geometry, samples: int = 32):
    kind, center, axis, _reference, semi_1, _semi_2, _directions = geometry
    assert kind == "CIRCLE"
    helper = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = exact_solid._unit(exact_solid._cross(axis, helper))
    assert u is not None
    v = exact_solid._cross(axis, u)
    points = []
    for step in range(samples):
        angle = 2.0 * math.pi * step / samples
        points.append(
            tuple(
                center[i] + semi_1 * (math.cos(angle) * u[i] + math.sin(angle) * v[i])
                for i in range(3)
            )
        )
    return points


def _assert_coaxial_circle(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    expected_center,
    expected_radius: float,
) -> None:
    geometry = exact_solid._coaxial_cone_geometry(surface_a, surface_b)
    assert geometry is not None
    kind, center, _axis, _reference, semi_1, semi_2, _directions = geometry
    assert kind == "CIRCLE"
    assert center == pytest.approx(expected_center)
    assert semi_1 == pytest.approx(expected_radius)
    assert semi_2 == pytest.approx(expected_radius)
    for point in _circle_points(geometry):
        assert abs(_residual(surface_a, point)) <= 1e-9
        assert abs(_residual(surface_b, point)) <= 1e-9


def test_aud03_same_direction_cones_with_offset_origins() -> None:
    """Both axes point +z; only the intercept sign was ever untested."""
    first = _cone((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.0, math.pi / 4.0)
    second = _cone((0.0, 0.0, 4.0), (0.0, 0.0, 1.0), 1.0, math.atan(2.0))
    # rho = 1 + h and rho = 1 + 2 (h - 4) => h = 8, rho = 9.
    _assert_coaxial_circle(first, second, (0.0, 0.0, 8.0), 9.0)


def test_aud03_opposite_direction_cones_with_offset_origins() -> None:
    """The AUD-03 reproducer: the second axis is negated."""
    first = _cone((0.0, 0.0, -3.0), (0.0, 0.0, 1.0), 2.0, math.atan(0.5))
    second = _cone((0.0, 0.0, 7.0), (0.0, 0.0, -1.0), 4.0, math.atan(3.0))
    # rho_a = 3.5 + 0.5 h and rho_b = 25 - 3 h => h = 43/7, rho = 46/7.
    _assert_coaxial_circle(first, second, (0.0, 0.0, 43.0 / 7.0), 46.0 / 7.0)


def test_aud03_audit_reproducer_circle_lies_on_both_cones() -> None:
    first = _cone((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.0, math.pi / 4.0)
    second = _cone((0.0, 0.0, 10.0), (0.0, 0.0, -1.0), 20.0, math.pi / 4.0)
    # The unfixed code returned center z = 9, radius 10 (a circle on the
    # first cone only); the correct meridian meeting is z = 14.5, rho = 15.5.
    _assert_coaxial_circle(first, second, (0.0, 0.0, 14.5), 15.5)


def test_aud03_cone_cylinder_pair() -> None:
    cone = _cone((0.0, 0.0, -2.0), (0.0, 0.0, 1.0), 1.0, math.pi / 4.0)
    cylinder = _cylinder((0.0, 0.0, 10.0), (0.0, 0.0, -1.0), 5.0)
    # rho_cone = 3 + h meets rho_cylinder = 5 at h = 2.
    _assert_coaxial_circle(cone, cylinder, (0.0, 0.0, 2.0), 5.0)


def test_aud03_cone_cylinder_pair_reversed_order() -> None:
    """The result must not depend on which surface is ``surface_a``."""
    cone = _cone((0.0, 0.0, -2.0), (0.0, 0.0, 1.0), 1.0, math.pi / 4.0)
    cylinder = _cylinder((0.0, 0.0, 10.0), (0.0, 0.0, -1.0), 5.0)
    _assert_coaxial_circle(cylinder, cone, (0.0, 0.0, 2.0), 5.0)


def test_aud03_parallel_coaxial_cones_have_no_edge() -> None:
    first = _cone((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.0, math.pi / 4.0)
    second = _cone((0.0, 0.0, 2.0), (0.0, 0.0, 1.0), 3.0, math.pi / 4.0)
    assert exact_solid._coaxial_cone_geometry(first, second) is None


def test_aud03_non_coaxial_pair_is_refused() -> None:
    first = _cone((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.0, math.pi / 4.0)
    second = _cone((0.01, 0.0, 0.0), (0.0, 0.0, -1.0), 2.0, math.pi / 4.0)
    assert exact_solid._coaxial_cone_geometry(first, second) is None
