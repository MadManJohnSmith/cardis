"""Closed data contract for exact STEP solids (cp-00, plan §1 of 2026-12-06).

The exact-STEP effort (``docs/agents/archive/exact-step-coding-plan-2026-12-06.md``)
needs one shared vocabulary between the future emitters (``exact_solid.py``,
``surface_fit.py``) and the independent OpenCASCADE validator
(``scripts/triage/exact_step_validate.py``).  This module is that
contract: the only surface types an exact export may claim, the
provenance labels every ``ADVANCED_FACE`` name must carry, and the
frozen dataclasses both sides exchange.

Two standing constraints:

- **stdlib only.**  ``tests/test_import_hygiene.py`` statically pins
  every ``src/catpart`` module to standard-library and intra-package
  imports, so no OCP, numpy or catpart-external imports may appear here.
- **Validate on construction.**  Every dataclass checks its invariants
  in ``__post_init__`` and raises :class:`ValueError`; a consumer can
  therefore trust any instance it holds without re-checking.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "ALLOWED_ENTITIES",
    "METRIC_ALLOWED_ENTITIES",
    "MAX_CHORD_VOLUME_TOL_REL",
    "FACE_GROUP_PROVENANCES",
    "SURFACE_PROVENANCES",
    "FaceGroup",
    "FaceSurface",
    "ExactStepExport",
    "SolidValidation",
    "validate_surface_params",
]

#: Surface types the exact exporter may structurally emit.  This is the
#: production-support contract, not the metric: ``SURFACE_OF_REVOLUTION``
#: is fully supported and emittable but is absent from
#: :data:`METRIC_ALLOWED_ENTITIES` because plan §1 has no explicit
#: amendment admitting it.  ``B_SPLINE_SURFACE_WITH_KNOTS`` covers
#: B-rep NURBS; complex STEP entities carrying it alongside
#: ``RATIONAL_B_SPLINE_SURFACE`` count under this same label.
ALLOWED_ENTITIES: frozenset[str] = frozenset(
    {
        "PLANE",
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
        "SURFACE_OF_REVOLUTION",
        "B_SPLINE_SURFACE_WITH_KNOTS",
    }
)

#: Surface types eligible under plan §1 rule 1, exactly the pre-registered
#: list: the five analytic quadrics plus byte-decoded B-spline.  A
#: ``B_SPLINE_SURFACE_WITH_KNOTS`` face counts only when its
#: ``ADVANCED_FACE`` name says ``decoded``; the validator enforces that
#: provenance condition.  Emitting a surface outside this set (currently
#: ``SURFACE_OF_REVOLUTION``) is legal production output but never an exact
#: solid under the metric.
METRIC_ALLOWED_ENTITIES: frozenset[str] = frozenset(  # metric-constant: ADR-0006
    {
        "PLANE",
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
        "B_SPLINE_SURFACE_WITH_KNOTS",
    }
)

#: Provenance labels legal inside an ``ADVANCED_FACE`` name and in
#: :attr:`FaceGroup.provenance`.  ``record`` / ``record-merged`` /
#: ``record-subsplit`` / ``segmented`` are the face-group lineages of
#: the ``face_id`` side channel (plan §3 lever 3).
FACE_GROUP_PROVENANCES: frozenset[str] = frozenset(
    {"record", "record-merged", "record-subsplit", "segmented"}
)

#: Surface-fit provenances carried by ``ADVANCED_FACE`` names of the
#: exact exporter: ``face[<id>] (decoded|fitted) rms=<x> max=<y>``.
SURFACE_PROVENANCES: frozenset[str] = frozenset({"decoded", "fitted"})

#: Upper ceiling on the declared chord-height relative volume tolerance
#: (ADR-0006 Rule 3).  A tolerance >= 1.0 is vacuous (any positive solid
#: volume below 2x the mesh volume would pass).  Calibrated on Dev: all
#: valid curved parts sit below 0.25 (max observed 0.222).
MAX_CHORD_VOLUME_TOL_REL: float = 0.25  # metric-constant: ADR-0006

_UNIT_TOL = 1e-6


def _num(value: Any, label: str) -> float:
    """A finite non-bool number, or :class:`ValueError`."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label}: expected a number, got {value!r}")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{label}: expected a finite number, got {value!r}")
    return value


def _integer(value: Any, label: str, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label}: expected an int, got {value!r}")
    if minimum is not None and value < minimum:
        raise ValueError(f"{label}: expected >= {minimum}, got {value!r}")
    return value


def _vec3(value: Any, label: str) -> tuple[float, float, float]:
    """A 3-tuple of finite numbers, or :class:`ValueError`."""
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise ValueError(f"{label}: expected a 3-tuple, got {value!r}")
    vec = tuple(_num(component, f"{label}[{i}]") for i, component in enumerate(value))
    return (vec[0], vec[1], vec[2])


def _unit_vec3(value: Any, label: str) -> tuple[float, float, float]:
    vec = _vec3(value, label)
    norm = math.sqrt(vec[0] * vec[0] + vec[1] * vec[1] + vec[2] * vec[2])
    if abs(norm - 1.0) > _UNIT_TOL:
        raise ValueError(f"{label}: expected a unit vector (|norm-1| <= 1e-6), got {value!r}")
    return vec


def _positive(value: Any, label: str) -> float:
    num = _num(value, label)
    if num <= 0.0:
        raise ValueError(f"{label}: expected > 0, got {value!r}")
    return num


def _nonnegative(value: Any, label: str) -> float:
    num = _num(value, label)
    if num < 0.0:
        raise ValueError(f"{label}: expected >= 0, got {value!r}")
    return num


def _validate_b_spline_params(params: dict[str, Any]) -> None:
    """Knot-vector consistency for ``B_SPLINE_SURFACE_WITH_KNOTS``.

    The standard relation ``len(control points) == sum(multiplicities)
    - degree - 1`` is checked on both axes; weights, when present, must
    mirror the control-point grid with strictly positive values.
    """
    unknown = set(params) - {
        "u_degree",
        "v_degree",
        "control_points",
        "u_multiplicities",
        "v_multiplicities",
        "u_knots",
        "v_knots",
        "weights",
        "u_closed",
        "v_closed",
        "surface_form",
        "frame",
    }
    if unknown:
        raise ValueError(f"B_SPLINE_SURFACE_WITH_KNOTS: unknown params keys {sorted(unknown)}")

    u_degree = _integer(params.get("u_degree"), "u_degree", minimum=1)
    v_degree = _integer(params.get("v_degree"), "v_degree", minimum=1)

    control_points = params.get("control_points")
    if not isinstance(control_points, (tuple, list)) or not control_points:
        raise ValueError("control_points: expected a non-empty sequence of rows")
    grid = [_vec3(point, f"control_points[{u}][{v}]")
           for u, row in enumerate(control_points)
           for v, point in _enumerate_row(row, u)]
    n_u = len(control_points)
    n_v = len(grid) // n_u if n_u else 0
    if n_v == 0 or len(grid) != n_u * n_v:
        raise ValueError("control_points: rows must share one common width")
    if n_u < u_degree + 1 or n_v < v_degree + 1:
        raise ValueError(
            "control_points: each axis needs at least degree+1 points "
            f"(u={n_u} vs {u_degree + 1}, v={n_v} vs {v_degree + 1})"
        )

    for axis, knots_key, mults_key, count, degree in (
        ("u", "u_knots", "u_multiplicities", n_u, u_degree),
        ("v", "v_knots", "v_multiplicities", n_v, v_degree),
    ):
        knots = params.get(knots_key)
        mults = params.get(mults_key)
        if not isinstance(knots, (tuple, list)) or not isinstance(mults, (tuple, list)):
            raise ValueError(f"{knots_key}/{mults_key}: expected sequences")
        if len(knots) != len(mults):
            raise ValueError(
                f"{axis}: {len(knots)} knots vs {len(mults)} multiplicities must match"
            )
        values = [_num(k, f"{knots_key}[{i}]") for i, k in enumerate(knots)]
        if any(b <= a for a, b in itertools.pairwise(values)):
            raise ValueError(f"{knots_key}: knots must be strictly increasing, got {values}")
        total = 0
        for i, mult in enumerate(mults):
            total += _integer(mult, f"{mults_key}[{i}]", minimum=1)
        if total != count + degree + 1:
            raise ValueError(
                f"{axis}: sum(multiplicities)={total} must equal "
                f"n_points({count}) + degree({degree}) + 1"
            )

    weights = params.get("weights")
    if weights is not None:
        if not isinstance(weights, (tuple, list)) or len(weights) != n_u:
            raise ValueError("weights: expected one row per control-point row")
        for u, row in enumerate(weights):
            if not isinstance(row, (tuple, list)) or len(row) != n_v:
                raise ValueError(f"weights[{u}]: expected {n_v} entries")
            for v, weight in enumerate(row):
                if _num(weight, f"weights[{u}][{v}]") <= 0.0:
                    raise ValueError(f"weights[{u}][{v}]: weights must be > 0")

    for key in ("u_closed", "v_closed"):
        if params.get(key) is not None and not isinstance(params[key], bool):
            raise ValueError(f"{key}: expected bool, got {params[key]!r}")
    form = params.get("surface_form")
    if form is not None and not isinstance(form, str):
        raise ValueError(f"surface_form: expected str, got {form!r}")

    frame = params.get("frame")
    if frame is not None:
        if not isinstance(frame, dict):
            raise ValueError("frame: expected a dict")
        required = {
            "origin",
            "normal",
            "u_dir",
            "v_dir",
            "u_min",
            "v_min",
            "u_span",
            "v_span",
        }
        if set(frame) != required:
            raise ValueError(
                "frame: expected exactly "
                f"{sorted(required)}, got {sorted(frame)}"
            )
        _vec3(frame["origin"], "frame.origin")
        normal = _unit_vec3(frame["normal"], "frame.normal")
        u_dir = _unit_vec3(frame["u_dir"], "frame.u_dir")
        v_dir = _unit_vec3(frame["v_dir"], "frame.v_dir")
        if abs(sum(a * b for a, b in zip(u_dir, v_dir))) > _UNIT_TOL:
            raise ValueError("frame.u_dir/frame.v_dir must be orthogonal")
        for label, direction in (("u_dir", u_dir), ("v_dir", v_dir)):
            if abs(sum(a * b for a, b in zip(direction, normal))) > _UNIT_TOL:
                raise ValueError(f"frame.{label} must be perpendicular to normal")
        for key in ("u_span", "v_span"):
            if _positive(frame[key], f"frame.{key}") <= 0.0:
                raise ValueError(f"frame.{key}: expected > 0")
        _num(frame["u_min"], "frame.u_min")
        _num(frame["v_min"], "frame.v_min")


def _validate_profile(profile: Any) -> None:
    if not isinstance(profile, dict):
        raise ValueError("profile: expected a dict")
    kind = profile.get("kind")
    if kind == "line":
        if set(profile) != {"kind", "origin", "direction"}:
            raise ValueError("profile(line): expected kind/origin/direction")
        origin = _vec2(profile["origin"], "profile.origin")
        direction = _vec2(profile["direction"], "profile.direction")
        if abs(direction[0]) + abs(direction[1]) <= _UNIT_TOL:
            raise ValueError("profile.direction: expected a non-zero 2D vector")
        del origin
        return
    if kind == "circle":
        if set(profile) != {"kind", "center", "radius"}:
            raise ValueError("profile(circle): expected kind/center/radius")
        center = _vec2(profile["center"], "profile.center")
        del center
        radius = _positive(profile["radius"], "profile.radius")
        del radius
        return
    if kind == "bspline":
        if set(profile) != {
            "kind",
            "degree",
            "control_points",
            "knots",
            "multiplicities",
        }:
            raise ValueError(
                "profile(bspline): expected kind/degree/control_points/"
                "knots/multiplicities"
            )
        degree = _integer(profile["degree"], "profile.degree", minimum=1)
        control = profile["control_points"]
        if not isinstance(control, (tuple, list)) or not control:
            raise ValueError("profile.control_points: expected a non-empty sequence")
        if len(control) < degree + 1:
            raise ValueError("profile.control_points: too few points for the degree")
        for index, point in enumerate(control):
            _vec2(point, f"profile.control_points[{index}]")
        knots = profile["knots"]
        mults = profile["multiplicities"]
        if not isinstance(knots, (tuple, list)) or not isinstance(
            mults, (tuple, list)
        ):
            raise ValueError("profile: knots/multiplicities must be sequences")
        if len(knots) != len(mults):
            raise ValueError("profile: knots and multiplicities must match")
        values = [
            _num(value, f"profile.knots[{index}]")
            for index, value in enumerate(knots)
        ]
        if any(b <= a for a, b in itertools.pairwise(values)):
            raise ValueError("profile.knots: must be strictly increasing")
        total = sum(
            _integer(mult, f"profile.multiplicities[{index}]", minimum=1)
            for index, mult in enumerate(mults)
        )
        if total != len(control) + degree + 1:
            raise ValueError(
                "profile: sum(multiplicities) must equal controls + degree + 1"
            )
        return
    raise ValueError(f"profile.kind: expected line/circle/bspline, got {kind!r}")


def _vec2(value: Any, label: str) -> tuple[float, float]:
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError(f"{label}: expected a 2-tuple, got {value!r}")
    return (_num(value[0], f"{label}[0]"), _num(value[1], f"{label}[1]"))


def _enumerate_row(row: Any, u: int):
    if not isinstance(row, (tuple, list)):
        raise ValueError(f"control_points[{u}]: expected a row sequence, got {row!r}")
    return enumerate(row)


def validate_surface_params(entity: str, params: dict[str, Any]) -> None:
    """Validate ``params`` against the schema of ``entity``.

    Raises :class:`ValueError` on any violation.  Param key sets are
    closed: unknown keys and missing required keys both fail.
    """
    if not isinstance(params, dict):
        raise ValueError(f"{entity}: params must be a dict, got {type(params).__name__}")

    if entity == "B_SPLINE_SURFACE_WITH_KNOTS":
        _validate_b_spline_params(params)
        return

    def require(key: str) -> Any:
        if key not in params:
            raise ValueError(f"{entity}: missing required params key {key!r}")
        return params[key]

    optional_keys = {"ref_dir"} if entity != "SPHERICAL_SURFACE" else set()
    known = set(params)
    if entity == "PLANE":
        required = {"origin", "normal"}
    elif entity == "CYLINDRICAL_SURFACE":
        required = {"origin", "axis", "radius"}
    elif entity == "CONICAL_SURFACE":
        required = {"origin", "axis", "radius", "semi_angle"}
    elif entity == "SPHERICAL_SURFACE":
        required = {"center", "radius"}
    elif entity == "TOROIDAL_SURFACE":
        required = {"origin", "axis", "major_radius", "minor_radius"}
    elif entity == "SURFACE_OF_REVOLUTION":
        required = {"origin", "axis", "profile"}
    else:
        raise ValueError(f"entity {entity!r} is not in ALLOWED_ENTITIES")
    unknown = known - required - optional_keys
    if unknown:
        raise ValueError(f"{entity}: unknown params keys {sorted(unknown)}")
    missing = required - known
    if missing:
        raise ValueError(f"{entity}: missing required params keys {sorted(missing)}")

    if entity == "PLANE":
        _vec3(require("origin"), "origin")
        _unit_vec3(require("normal"), "normal")
    elif entity == "CYLINDRICAL_SURFACE":
        _vec3(require("origin"), "origin")
        _unit_vec3(require("axis"), "axis")
        _positive(require("radius"), "radius")
    elif entity == "CONICAL_SURFACE":
        _vec3(require("origin"), "origin")
        _unit_vec3(require("axis"), "axis")
        _nonnegative(require("radius"), "radius")
        semi_angle = _num(require("semi_angle"), "semi_angle")
        if not 0.0 < semi_angle < math.pi / 2:
            raise ValueError(f"semi_angle: expected 0 < angle < pi/2, got {semi_angle}")
    elif entity == "SPHERICAL_SURFACE":
        _vec3(require("center"), "center")
        _positive(require("radius"), "radius")
    elif entity == "TOROIDAL_SURFACE":
        _vec3(require("origin"), "origin")
        _unit_vec3(require("axis"), "axis")
        _positive(require("major_radius"), "major_radius")
        _positive(require("minor_radius"), "minor_radius")
    elif entity == "SURFACE_OF_REVOLUTION":
        _vec3(require("origin"), "origin")
        _unit_vec3(require("axis"), "axis")
        _validate_profile(require("profile"))

    ref_dir = params.get("ref_dir")
    if ref_dir is not None:
        _vec3(ref_dir, "ref_dir")


@dataclass(frozen=True)
class FaceGroup:
    """One decoded face's mesh group with its provenance lineage.

    ``triangles`` index into the part's vertex pool; ``provenance`` is
    one of :data:`FACE_GROUP_PROVENANCES` (record lineage vs segmented
    synthetic face), ``stored_normal`` the opt-in per-face normal of
    the ``face_id`` side channel, and ``source_marker``/``source_offset``
    point back at the byte range the group came from.
    """

    face_id: int
    component_id: int
    triangles: tuple[tuple[int, int, int], ...]
    provenance: str
    stored_normal: tuple[float, float, float] | None = None
    source_marker: str | None = None
    source_offset: int | None = None
    rgb: tuple[int, int, int] | None = None

    def __post_init__(self) -> None:
        _integer(self.face_id, "face_id", minimum=0)
        _integer(self.component_id, "component_id", minimum=0)
        if not isinstance(self.triangles, tuple):
            object.__setattr__(
                self, "triangles", tuple(
                    tuple(tri) if isinstance(tri, (list, tuple)) else tri
                    for tri in self.triangles
                )
            )
        for i, tri in enumerate(self.triangles):
            if not isinstance(tri, (tuple, list)) or len(tri) != 3:
                raise ValueError(f"triangles[{i}]: expected an index triple, got {tri!r}")
            for j, index in enumerate(tri):
                _integer(index, f"triangles[{i}][{j}]", minimum=0)
        if self.provenance not in FACE_GROUP_PROVENANCES:
            raise ValueError(
                f"provenance {self.provenance!r} not in {sorted(FACE_GROUP_PROVENANCES)}"
            )
        if self.stored_normal is not None:
            object.__setattr__(self, "stored_normal", _vec3(self.stored_normal, "stored_normal"))
        if self.source_offset is not None:
            _integer(self.source_offset, "source_offset", minimum=0)
        if self.rgb is not None:
            rgb = _vec3(self.rgb, "rgb")
            for channel in rgb:
                if not 0 <= channel <= 255 or channel != int(channel):
                    raise ValueError(f"rgb channels must be ints in 0..255, got {self.rgb!r}")
            object.__setattr__(self, "rgb", tuple(int(channel) for channel in rgb))


@dataclass(frozen=True)
class FaceSurface:
    """One ``ADVANCED_FACE`` of an exact export: surface + provenance.

    ``entity`` must be in :data:`ALLOWED_ENTITIES`, ``provenance`` in
    :data:`SURFACE_PROVENANCES`; ``rms_mm``/``max_mm`` are the fit
    residuals declared in the face's STEP name; ``same_sense`` is the
    STEP ``ADVANCED_FACE`` orientation flag and ``curve_confirmed``
    marks the ``33 37`` curve cross-check of plan §3 lever 2.
    """

    entity: str
    params: dict[str, Any]
    same_sense: bool
    provenance: str
    rms_mm: float
    max_mm: float
    curve_confirmed: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.entity, str) or self.entity not in ALLOWED_ENTITIES:
            raise ValueError(f"entity {self.entity!r} not in {sorted(ALLOWED_ENTITIES)}")
        if self.provenance not in SURFACE_PROVENANCES:
            raise ValueError(
                f"provenance {self.provenance!r} not in {sorted(SURFACE_PROVENANCES)}"
            )
        _nonnegative(self.rms_mm, "rms_mm")
        _nonnegative(self.max_mm, "max_mm")
        if not isinstance(self.same_sense, bool):
            raise ValueError(f"same_sense: expected bool, got {self.same_sense!r}")
        if not isinstance(self.curve_confirmed, bool):
            raise ValueError(f"curve_confirmed: expected bool, got {self.curve_confirmed!r}")
        validate_surface_params(self.entity, self.params)


@dataclass(frozen=True)
class ExactStepExport:
    """A rendered exact STEP text plus the faces it claims to carry.

    ``chord_vol_tol_rel`` is the declared chord-height volume tolerance
    the metric (plan §1 rule 3) applies to curved-face solids; when
    ``refusal`` is set the export gave up and ``faces`` must be empty.
    """

    step_text: str
    faces: tuple[FaceSurface, ...] = ()
    shell_count: int = 0
    chord_vol_tol_rel: float = 1e-6
    refusal: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.step_text, str):
            raise ValueError(f"step_text: expected str, got {type(self.step_text).__name__}")
        if not isinstance(self.faces, tuple):
            object.__setattr__(self, "faces", tuple(self.faces))
        _integer(self.shell_count, "shell_count", minimum=0)
        tol = _num(self.chord_vol_tol_rel, "chord_vol_tol_rel")
        if tol <= 0.0 or tol >= 1.0:
            raise ValueError(
                f"chord_vol_tol_rel: expected 0 < tol < 1, got {self.chord_vol_tol_rel!r}"
            )
        if self.refusal is not None:
            if not isinstance(self.refusal, str) or not self.refusal:
                raise ValueError("refusal: expected a non-empty str or None")
            if self.faces:
                raise ValueError("a refused export must not carry faces")


@dataclass(frozen=True)
class SolidValidation:
    """Outcome of the pre-registered metric (plan §1) on one part.

    ``ok`` is the gate: true iff rules 1-3 all passed without refusal.
    ``is_valid``/``free_edges``/``volume_mm3``/``occt_statuses`` come
    from the independent OpenCASCADE kernel, ``by_surface`` /
    ``by_provenance`` from the lexical rule, and the fidelity numbers
    (``rel_volume_err``, ``max_vertex_dist_mm``) from rule 3.
    """

    ok: bool
    rule1_ok: bool
    rule2_ok: bool
    rule3_ok: bool
    n_solids: int
    n_faces: int
    by_surface: dict[str, int]
    by_provenance: dict[str, int]
    is_valid: bool
    free_edges: int
    volume_mm3: float | None
    mesh_volume_mm3: float | None
    rel_volume_err: float | None
    max_vertex_dist_mm: float | None
    volume_tol_rel: float | None = None
    occt_statuses: tuple[str, ...] = ()
    refusal: str | None = None
    elapsed_ms: float = 0.0
    #: The farthest that an edge goes from the surface of its own face (rule 2).
    max_edge_face_dist_mm: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """A JSON-safe dict preserving every field exactly."""
        return {
            "ok": self.ok,
            "rule1_ok": self.rule1_ok,
            "rule2_ok": self.rule2_ok,
            "rule3_ok": self.rule3_ok,
            "n_solids": self.n_solids,
            "n_faces": self.n_faces,
            "by_surface": dict(self.by_surface),
            "by_provenance": dict(self.by_provenance),
            "is_valid": self.is_valid,
            "free_edges": self.free_edges,
            "volume_mm3": self.volume_mm3,
            "mesh_volume_mm3": self.mesh_volume_mm3,
            "rel_volume_err": self.rel_volume_err,
            "max_edge_face_dist_mm": self.max_edge_face_dist_mm,
            "max_vertex_dist_mm": self.max_vertex_dist_mm,
            "volume_tol_rel": self.volume_tol_rel,
            "occt_statuses": list(self.occt_statuses),
            "refusal": self.refusal,
            "elapsed_ms": self.elapsed_ms,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SolidValidation:
        """Rebuild from :meth:`to_dict` output (JSON round trip).

        Missing optional fields take their dataclass defaults; absent
        numeric/counter fields default to their no-data values so a
        truncated batch row still round trips into a usable record.
        """
        required = ("ok", "rule1_ok", "rule2_ok", "rule3_ok", "is_valid")
        for key in required:
            if key not in data:
                raise ValueError(f"SolidValidation.from_dict: missing required key {key!r}")
        statuses = data.get("occt_statuses") or ()
        return cls(
            ok=bool(data["ok"]),
            rule1_ok=bool(data["rule1_ok"]),
            rule2_ok=bool(data["rule2_ok"]),
            rule3_ok=bool(data["rule3_ok"]),
            n_solids=int(data.get("n_solids") or 0),
            n_faces=int(data.get("n_faces") or 0),
            by_surface=dict(data.get("by_surface") or {}),
            by_provenance=dict(data.get("by_provenance") or {}),
            is_valid=bool(data["is_valid"]),
            free_edges=int(data.get("free_edges") or 0),
            volume_mm3=_optional_num(data.get("volume_mm3"), "volume_mm3"),
            mesh_volume_mm3=_optional_num(data.get("mesh_volume_mm3"), "mesh_volume_mm3"),
            rel_volume_err=_optional_num(data.get("rel_volume_err"), "rel_volume_err"),
            max_edge_face_dist_mm=_optional_num(
                data.get("max_edge_face_dist_mm"), "max_edge_face_dist_mm"
            ),
            max_vertex_dist_mm=_optional_num(
                data.get("max_vertex_dist_mm"), "max_vertex_dist_mm"
            ),
            volume_tol_rel=_optional_num(data.get("volume_tol_rel"), "volume_tol_rel"),
            occt_statuses=tuple(str(s) for s in statuses),
            refusal=data.get("refusal"),
            elapsed_ms=float(data.get("elapsed_ms") or 0.0),
        )


def _optional_num(value: Any, label: str) -> float | None:
    if value is None:
        return None
    return _num(value, label)
