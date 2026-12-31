"""AP214 STEP entity arena: analytic surfaces, curves and B-Rep assembly.

This is the geometry half of the exact-STEP pipeline (ticket ``cp-08``):
:class:`StepEntityArena` emits the six surface families allowed by
:data:`catpart.brep.exact_types.ALLOWED_ENTITIES` plus the 3D curve
entities a B-Rep edge needs, and assembles them into a complete
ISO-10303-21 (AP214) file that OpenCASCADE's ``STEPControl_Reader``
accepts.

Design rules (kept deliberately narrow):

- **Validate on emission.**  Every surface emitter routes its parameter
  dict through :func:`catpart.brep.exact_types.validate_surface_params`
  before a single character is written, so an invalid quadric can never
  reach the STEP text.
- **Dedup by body.**  ``#N`` ids are interned on the exact record body:
  re-emitting the same point, direction, placement, surface or edge
  returns the existing id.  The output is therefore deterministic and
  free of duplicate instances regardless of call order.
- **Orthonormal placements.**  ``AXIS2_PLACEMENT_3D`` axes are
  normalized and Gram-Schmidt orthogonalized in float64 (with the same
  deterministic fallback reference direction as ``exact_solid``), which
  is what OCCT's surface constructors require.
- **Rule-1 compatible faces.**  ``ADVANCED_FACE`` names are exactly
  ``face[<id>] (decoded|fitted) rms=<x> max=<y>`` and the rational
  B-spline surface is the AP214 complex entity
  ``( BOUNDED_SURFACE() B_SPLINE_SURFACE(...) B_SPLINE_SURFACE_WITH_KNOTS(...)
  GEOMETRIC_REPRESENTATION_ITEM() RATIONAL_B_SPLINE_SURFACE(...)
  REPRESENTATION_ITEM('') SURFACE() )`` so both OCCT and the lexical
  validator in ``scripts/triage/exact_step_validate.py`` accept it.

The module stays stdlib + ``catpart.*`` only (``test_import_hygiene``).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from typing import Any

from catpart.brep.exact_types import (
    SURFACE_PROVENANCES,
    validate_surface_params,
)

__all__ = [
    "StepEntityArena",
    "StepEntityError",
]

Point = tuple[float, float, float]

#: STEP ``surface_form`` enum names for the B-spline surface entity.
_SURFACE_FORMS: dict[str, str] = {
    "planar": ".PLANAR.",
    "cylindrical": ".CYLINDRICAL.",
    "conical": ".CONICAL.",
    "spherical": ".SPHERICAL.",
    "toroidal": ".TOROIDAL.",
    "general": ".UNSPECIFIED.",
    "unspecified": ".UNSPECIFIED.",
}

#: STEP ``curve_form`` enum names for the B-spline curve entity.
_CURVE_FORMS: dict[str, str] = {
    "polyline": ".POLYLINE.",
    "circular_arc": ".CIRCULAR_ARC.",
    "elliptic_arc": ".ELLIPTIC_ARC.",
    "parabolic_arc": ".PARABOLIC_ARC.",
    "hyperbolic_arc": ".HYPERBOLIC_ARC.",
    "general": ".UNSPECIFIED.",
    "unspecified": ".UNSPECIFIED.",
}


#: STEP ``SI_UNIT`` suffixes by caller-supplied length unit.
_UNIT_ENTITIES: dict[str, str] = {
    "MM": "(.MILLI.,.METRE.)",
    "CM": "(.CENTI.,.METRE.)",
    "M": "($,.METRE.)",
}

#: STEP ``FILE_SCHEMA`` identifiers by schema name.
_SCHEMA_IDENTIFIERS: dict[str, str] = {
    "AP214": "AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }",
    "AP203": "CONFIG_CONTROL_DESIGN",
}


class StepEntityError(ValueError):
    """An entity cannot be emitted (invalid parameter or degenerate axis)."""


# ---------------------------------------------------------------------------
# Vector / formatting helpers (stdlib only)
# ---------------------------------------------------------------------------


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Sequence[float], b: Sequence[float]) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _sub(a: Sequence[float], b: Sequence[float]) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _norm(vector: Sequence[float]) -> float:
    return math.sqrt(_dot(vector, vector))


def _unit(vector: Sequence[float]) -> Point | None:
    length = _norm(vector)
    if length == 0.0 or not math.isfinite(length):
        return None
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _point(value: Sequence[float]) -> Point:
    if len(value) != 3:
        raise StepEntityError(f"expected a 3-tuple, got {value!r}")
    result = (float(value[0]), float(value[1]), float(value[2]))
    if not all(math.isfinite(component) for component in result):
        raise StepEntityError(f"expected finite coordinates, got {value!r}")
    return result


def _real(value: float, digits: int = 15) -> str:
    """A deterministic STEP real (no ``-0`` and always a decimal point)."""
    if value == 0.0:
        return "0."
    text = f"{value:.{digits}g}"
    mantissa, separator, exponent = text.partition("e")
    if "." not in mantissa:
        mantissa += "."
    if separator:
        return f"{mantissa}E{int(exponent)}"
    return mantissa


def _name_real(value: float) -> str:
    """The ``rms=``/``max=`` number form the Rule-1 regex expects."""
    return f"{float(value):.6g}"


def _step_string(value: str) -> str:
    return value.replace("'", "''")


def _ref_direction(axis: Point) -> Point:
    """A deterministic unit X axis perpendicular to ``axis``."""
    axes: tuple[Point, ...] = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    candidate = min(axes, key=lambda item: (abs(_dot(axis, item)), item))
    reference = _unit(_cross(candidate, axis))
    return reference if reference is not None else (1.0, 0.0, 0.0)


def _orthonormal_frame(
    axis: Sequence[float], ref_dir: Sequence[float] | None
) -> tuple[Point, Point]:
    """Return ``(z, x)`` unit and mutually orthogonal for a placement."""
    z = _unit(axis)
    if z is None:
        raise StepEntityError(f"placement axis is degenerate: {tuple(axis)!r}")
    x: Point | None = None
    if ref_dir is not None:
        reference = _point(ref_dir)
        projected = tuple(_dot(reference, z) * component for component in z)
        x = _unit(_sub(reference, projected))
    if x is None:
        x = _ref_direction(z)
    return z, x


def _enum(table: dict[str, str], value: str | None, fallback: str) -> str:
    if not value:
        return fallback
    key = value.lower()
    if key not in table:
        raise StepEntityError(f"unknown form {value!r}; expected one of {sorted(table)}")
    return table[key]


# ---------------------------------------------------------------------------
# Arena
# ---------------------------------------------------------------------------


class StepEntityArena:
    """Deterministic AP214 DATA-section builder with ``#N`` interning.

    Every public emitter returns the integer entity id.  :meth:`render`
    appends the product structure / units / uncertainty context and
    returns the complete ISO-10303-21 text; it is idempotent because the
    context records are interned like everything else.
    """

    def __init__(
        self,
        part_name: str = "catpart_exact_solid",
        *,
        uncertainty_mm: float = 1e-7,
        length_unit: str = "MM",
        point_digits: int = 15,
        derived_digits: int = 15,
        intern: bool = True,
    ) -> None:
        if not math.isfinite(uncertainty_mm) or uncertainty_mm <= 0.0:
            raise StepEntityError(
                f"uncertainty_mm must be positive and finite, got {uncertainty_mm!r}"
            )
        unit = length_unit.upper()
        if unit not in _UNIT_ENTITIES:
            raise StepEntityError(
                f"length unit {length_unit!r} is not emitted; "
                f"expected one of {sorted(_UNIT_ENTITIES)}"
            )
        for label, value in (
            ("point_digits", point_digits),
            ("derived_digits", derived_digits),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise StepEntityError(f"{label} must be an int >= 1, got {value!r}")
        self.part_name = part_name
        self.uncertainty_mm = float(uncertainty_mm)
        self.length_unit = unit
        self.point_digits = point_digits
        self.derived_digits = derived_digits
        self._intern = bool(intern)
        self._bodies: list[str] = []
        self._ids: dict[str, int] = {}
        self._leading_comments: list[str] = []
        self._solid_refs: list[int] = []
        self._axis_ref: int | None = None
        self._product_ref: int = 0
        self._definition_shape: int = 0
        self._context_ref: int | None = None
        self._representation_emitted: bool = False
        self._subset_length_unit_ref: int | None = None

    # -- identity ----------------------------------------------------------

    def __len__(self) -> int:
        return len(self._bodies)

    def _add(self, body: str) -> int:
        if self._intern:
            existing = self._ids.get(body)
            if existing is not None:
                return existing
        identifier = len(self._bodies) + 1
        if self._intern:
            self._ids[body] = identifier
        self._bodies.append(body)
        return identifier

    def comment(self, text: str) -> None:
        """Append a leading comment emitted at the start of the DATA section."""
        self._leading_comments.append(f"/* {text} */")

    def body(self, identifier: int) -> str:
        """The record body of ``identifier`` (``#N = body;`` minus wrapper)."""
        if not 1 <= identifier <= len(self._bodies):
            raise StepEntityError(f"entity #{identifier} does not exist")
        return self._bodies[identifier - 1]

    @property
    def entity_bodies(self) -> tuple[str, ...]:
        """All record bodies in emission order (id ``i + 1``)."""
        return tuple(self._bodies)

    def counts(self, *, include_rational_subtypes: bool = True) -> dict[str, int]:
        """Entity-name histogram of the emitted DATA section."""
        tally: dict[str, int] = {}
        spline_tokens = (
            (
                "B_SPLINE_SURFACE_WITH_KNOTS",
                "RATIONAL_B_SPLINE_SURFACE",
                "B_SPLINE_CURVE_WITH_KNOTS",
                "RATIONAL_B_SPLINE_CURVE",
            )
            if include_rational_subtypes
            else (
                "B_SPLINE_SURFACE_WITH_KNOTS",
                "B_SPLINE_CURVE_WITH_KNOTS",
            )
        )
        for body in self._bodies:
            name = body.lstrip()
            if name.startswith("("):
                matched = False
                for token in spline_tokens:
                    if token in body:
                        tally[token] = tally.get(token, 0) + 1
                        matched = True
                if matched:
                    continue
                for token in (
                    "GEOMETRIC_REPRESENTATION_CONTEXT",
                    "LENGTH_UNIT",
                    "PLANE_ANGLE_UNIT",
                    "SOLID_ANGLE_UNIT",
                ):
                    if token in body:
                        tally[token] = tally.get(token, 0) + 1
                        break
                continue
            head = name.split("(", 1)[0].strip()
            tally[head] = tally.get(head, 0) + 1
        return tally

    # -- elementary geometry ----------------------------------------------

    def cartesian_point(
        self, xyz: Sequence[float], *, digits: int | None = None
    ) -> int:
        point = _point(xyz)
        prec = self.point_digits if digits is None else digits
        coordinates = ",".join(_real(component, prec) for component in point)
        return self._add(f"CARTESIAN_POINT('',({coordinates}))")

    def direction(
        self, vector: Sequence[float], *, digits: int | None = None
    ) -> int:
        unit = _unit(_point(vector))
        if unit is None:
            raise StepEntityError(f"direction is degenerate: {tuple(vector)!r}")
        prec = self.derived_digits if digits is None else digits
        coordinates = ",".join(_real(component, prec) for component in unit)
        return self._add(f"DIRECTION('',({coordinates}))")

    def vector(
        self,
        direction: int,
        magnitude: float = 1.0,
        *,
        digits: int | None = None,
    ) -> int:
        if not math.isfinite(magnitude) or magnitude <= 0.0:
            raise StepEntityError(f"vector magnitude must be positive, got {magnitude!r}")
        prec = self.derived_digits if digits is None else digits
        return self._add(f"VECTOR('',#{direction},{_real(float(magnitude), prec)})")

    def axis2_placement_3d(
        self,
        origin: Sequence[float],
        axis: Sequence[float],
        ref_dir: Sequence[float] | None = None,
        *,
        point_digits: int | None = None,
    ) -> int:
        """An orthonormal ``AXIS2_PLACEMENT_3D`` (float64 Gram-Schmidt)."""
        z, x = _orthonormal_frame(axis, ref_dir)
        point_ref = self.cartesian_point(origin, digits=point_digits)
        axis_ref = self.direction(z)
        ref_ref = self.direction(x)
        return self._add(
            f"AXIS2_PLACEMENT_3D('',#{point_ref},#{axis_ref},#{ref_ref})",
        )

    # -- surfaces ----------------------------------------------------------

    def plane(
        self,
        origin: Sequence[float],
        normal: Sequence[float],
        ref_dir: Sequence[float] | None = None,
        *,
        point_digits: int | None = None,
    ) -> int:
        params: dict[str, Any] = {"origin": _point(origin), "normal": _point(normal)}
        if ref_dir is not None:
            params["ref_dir"] = _point(ref_dir)
        validate_surface_params("PLANE", params)
        placement = self.axis2_placement_3d(
            origin, normal, ref_dir, point_digits=point_digits
        )
        return self._add(f"PLANE('',#{placement})")

    def cylindrical_surface(
        self,
        origin: Sequence[float],
        axis: Sequence[float],
        radius: float,
        ref_dir: Sequence[float] | None = None,
        *,
        point_digits: int | None = None,
    ) -> int:
        params: dict[str, Any] = {
            "origin": _point(origin),
            "axis": _point(axis),
            "radius": float(radius),
        }
        if ref_dir is not None:
            params["ref_dir"] = _point(ref_dir)
        validate_surface_params("CYLINDRICAL_SURFACE", params)
        placement = self.axis2_placement_3d(
            origin, axis, ref_dir, point_digits=point_digits
        )
        return self._add(
            f"CYLINDRICAL_SURFACE('',#{placement},{_real(float(radius), self.derived_digits)})",
        )

    def conical_surface(
        self,
        origin: Sequence[float],
        axis: Sequence[float],
        radius: float,
        semi_angle: float,
        ref_dir: Sequence[float] | None = None,
    ) -> int:
        params: dict[str, Any] = {
            "origin": _point(origin),
            "axis": _point(axis),
            "radius": float(radius),
            "semi_angle": float(semi_angle),
        }
        if ref_dir is not None:
            params["ref_dir"] = _point(ref_dir)
        validate_surface_params("CONICAL_SURFACE", params)
        placement = self.axis2_placement_3d(origin, axis, ref_dir)
        return self._add(
            f"CONICAL_SURFACE('',#{placement},{_real(float(radius), self.derived_digits)},"
            f"{_real(float(semi_angle), self.derived_digits)})",
        )

    def spherical_surface(
        self,
        center: Sequence[float],
        radius: float,
        axis: Sequence[float] = (0.0, 0.0, 1.0),
        ref_dir: Sequence[float] | None = None,
    ) -> int:
        validate_surface_params(
            "SPHERICAL_SURFACE", {"center": _point(center), "radius": float(radius)}
        )
        placement = self.axis2_placement_3d(center, axis, ref_dir)
        return self._add(
            f"SPHERICAL_SURFACE('',#{placement},{_real(float(radius), self.derived_digits)})",
        )

    def toroidal_surface(
        self,
        origin: Sequence[float],
        axis: Sequence[float],
        major_radius: float,
        minor_radius: float,
        ref_dir: Sequence[float] | None = None,
    ) -> int:
        params: dict[str, Any] = {
            "origin": _point(origin),
            "axis": _point(axis),
            "major_radius": float(major_radius),
            "minor_radius": float(minor_radius),
        }
        if ref_dir is not None:
            params["ref_dir"] = _point(ref_dir)
        validate_surface_params("TOROIDAL_SURFACE", params)
        placement = self.axis2_placement_3d(origin, axis, ref_dir)
        return self._add(
            f"TOROIDAL_SURFACE('',#{placement},{_real(float(major_radius), self.derived_digits)},"
            f"{_real(float(minor_radius), self.derived_digits)})",
        )

    def axis1_placement(
        self, origin: Sequence[float], axis: Sequence[float]
    ) -> int:
        """An ``AXIS1_PLACEMENT`` for a revolution axis."""
        point_ref = self.cartesian_point(origin)
        axis_ref = self.direction(axis)
        return self._add(
            f"AXIS1_PLACEMENT('',#{point_ref},#{axis_ref})",
        )

    def surface_of_revolution(
        self,
        origin: Sequence[float] | None,
        axis: Sequence[float] | None,
        swept_curve: int,
        *,
        placement: int | None = None,
    ) -> int:
        """``SURFACE_OF_REVOLUTION`` with Part-21's curve/axis order."""
        if placement is None:
            if origin is None or axis is None:
                raise StepEntityError(
                    "origin and axis are required when placement is not provided"
                )
            placement = self.axis1_placement(origin, axis)
        return self._add(
            f"SURFACE_OF_REVOLUTION('',#{swept_curve},#{placement})",
        )

    def b_spline_surface_with_knots(self, params: dict[str, Any]) -> int:
        """``B_SPLINE_SURFACE_WITH_KNOTS`` (rational form when weighted)."""
        validate_surface_params("B_SPLINE_SURFACE_WITH_KNOTS", params)
        u_degree = int(params["u_degree"])
        v_degree = int(params["v_degree"])
        grid = [[self.cartesian_point(point) for point in row] for row in params["control_points"]]
        grid_text = "(" + ",".join(
            "(" + ",".join(f"#{ref}" for ref in row) + ")" for row in grid
        ) + ")"
        u_mults = "(" + ",".join(str(int(value)) for value in params["u_multiplicities"]) + ")"
        v_mults = "(" + ",".join(str(int(value)) for value in params["v_multiplicities"]) + ")"
        u_knots = "(" + ",".join(
            _real(float(value), self.derived_digits) for value in params["u_knots"]
        ) + ")"
        v_knots = "(" + ",".join(
            _real(float(value), self.derived_digits) for value in params["v_knots"]
        ) + ")"
        form = _enum(_SURFACE_FORMS, params.get("surface_form"), ".UNSPECIFIED.")
        u_closed = ".T." if params.get("u_closed") else ".F."
        v_closed = ".T." if params.get("v_closed") else ".F."

        weights = params.get("weights")
        if weights is None:
            body = (
                f"B_SPLINE_SURFACE_WITH_KNOTS('',{u_degree},{v_degree},{grid_text},"
                f"{form},{u_closed},{v_closed},.F.,{u_mults},{v_mults},"
                f"{u_knots},{v_knots},.UNSPECIFIED.)"
            )
        else:
            weights_text = "(" + ",".join(
                "("
                + ",".join(_real(float(weight), self.derived_digits) for weight in row)
                + ")"
                for row in weights
            ) + ")"
            # AP214 complex entity; member order mirrors OCCT's own writer.
            body = (
                "( BOUNDED_SURFACE() "
                f"B_SPLINE_SURFACE({u_degree},{v_degree},{grid_text},"
                f"{form},{u_closed},{v_closed},.F.) "
                f"B_SPLINE_SURFACE_WITH_KNOTS({u_mults},{v_mults},"
                f"{u_knots},{v_knots},.UNSPECIFIED.) "
                "GEOMETRIC_REPRESENTATION_ITEM() "
                f"RATIONAL_B_SPLINE_SURFACE({weights_text}) "
                "REPRESENTATION_ITEM('') SURFACE() )"
            )
        return self._add(body)

    # -- curves ------------------------------------------------------------

    def line(
        self,
        origin: int | Sequence[float],
        direction: int | Sequence[float],
        magnitude: float = 1.0,
    ) -> int:
        point_ref = (
            origin
            if isinstance(origin, int) and not isinstance(origin, bool)
            else self.cartesian_point(origin)
        )
        vector_ref = (
            direction
            if isinstance(direction, int) and not isinstance(direction, bool)
            else self.vector(self.direction(direction), magnitude)
        )
        return self._add(f"LINE('',#{point_ref},#{vector_ref})")

    def circle(
        self,
        center: Sequence[float],
        axis: Sequence[float],
        radius: float,
        ref_dir: Sequence[float] | None = None,
    ) -> int:
        if not math.isfinite(radius) or radius <= 0.0:
            raise StepEntityError(f"circle radius must be > 0, got {radius!r}")
        placement = self.axis2_placement_3d(center, axis, ref_dir)
        return self._add(
            f"CIRCLE('',#{placement},{_real(float(radius), self.derived_digits)})"
        )

    def ellipse(
        self,
        center: Sequence[float],
        axis: Sequence[float],
        semi_axis_1: float,
        semi_axis_2: float,
        ref_dir: Sequence[float] | None = None,
    ) -> int:
        if not math.isfinite(semi_axis_1) or semi_axis_1 <= 0.0:
            raise StepEntityError(f"semi_axis_1 must be > 0, got {semi_axis_1!r}")
        if not math.isfinite(semi_axis_2) or semi_axis_2 <= 0.0:
            raise StepEntityError(f"semi_axis_2 must be > 0, got {semi_axis_2!r}")
        if semi_axis_1 < semi_axis_2:
            raise StepEntityError(
                "ellipse expects semi_axis_1 >= semi_axis_2 "
                f"(got {semi_axis_1!r}, {semi_axis_2!r})"
            )
        placement = self.axis2_placement_3d(center, axis, ref_dir)
        return self._add(
            f"ELLIPSE('',#{placement},{_real(float(semi_axis_1), self.derived_digits)},"
            f"{_real(float(semi_axis_2), self.derived_digits)})",
        )

    def parabola(
        self,
        vertex: Sequence[float],
        axis: Sequence[float],
        focal_dist: float,
        ref_dir: Sequence[float] | None = None,
    ) -> int:
        """``C + f (u^2 x + 2 u y)``: ``ref_dir`` (x) points to the focus."""
        if not math.isfinite(focal_dist) or focal_dist <= 0.0:
            raise StepEntityError(f"focal_dist must be > 0, got {focal_dist!r}")
        placement = self.axis2_placement_3d(vertex, axis, ref_dir)
        return self._add(
            f"PARABOLA('',#{placement},{_real(float(focal_dist), self.derived_digits)})"
        )

    def hyperbola(
        self,
        center: Sequence[float],
        axis: Sequence[float],
        semi_axis: float,
        semi_imag_axis: float,
        ref_dir: Sequence[float] | None = None,
    ) -> int:
        """``C + a cosh(u) x + b sinh(u) y``: the branch on the ``ref_dir`` side.

        Unlike an ellipse, ``semi_axis`` can be the smaller one.
        """
        if not math.isfinite(semi_axis) or semi_axis <= 0.0:
            raise StepEntityError(f"semi_axis must be > 0, got {semi_axis!r}")
        if not math.isfinite(semi_imag_axis) or semi_imag_axis <= 0.0:
            raise StepEntityError(f"semi_imag_axis must be > 0, got {semi_imag_axis!r}")
        placement = self.axis2_placement_3d(center, axis, ref_dir)
        return self._add(
            f"HYPERBOLA('',#{placement},{_real(float(semi_axis), self.derived_digits)},"
            f"{_real(float(semi_imag_axis), self.derived_digits)})",
        )

    def b_spline_curve_with_knots(
        self,
        degree: int,
        control_points: Sequence[Sequence[float]],
        multiplicities: Sequence[int],
        knots: Sequence[float],
        curve_form: str | None = None,
        closed: bool = False,
        weights: Sequence[float] | None = None,
    ) -> int:
        if isinstance(degree, bool) or not isinstance(degree, int) or degree < 1:
            raise StepEntityError(f"degree must be an int >= 1, got {degree!r}")
        points = [_point(point) for point in control_points]
        if not points:
            raise StepEntityError("control_points must not be empty")
        if len(points) < degree + 1:
            raise StepEntityError(
                f"need at least degree+1 control points ({degree + 1}), got {len(points)}"
            )
        mults = list(multiplicities)
        knot_values = [float(value) for value in knots]
        if len(mults) != len(knot_values):
            raise StepEntityError(
                f"{len(knot_values)} knots vs {len(mults)} multiplicities must match"
            )
        for mult in mults:
            if isinstance(mult, bool) or not isinstance(mult, int) or mult < 1:
                raise StepEntityError(f"multiplicities must be int >= 1, got {mult!r}")
        if any(not math.isfinite(value) for value in knot_values):
            raise StepEntityError(f"knots must be finite, got {knot_values!r}")
        if any(b <= a for a, b in zip(knot_values, knot_values[1:])):
            raise StepEntityError(f"knots must be strictly increasing, got {knot_values!r}")
        total = sum(mults)
        if total != len(points) + degree + 1:
            raise StepEntityError(
                f"sum(multiplicities)={total} must equal "
                f"n_points({len(points)}) + degree({degree}) + 1"
            )
        point_refs = ",".join(f"#{self.cartesian_point(point)}" for point in points)
        mult_text = "(" + ",".join(str(mult) for mult in mults) + ")"
        knot_text = "(" + ",".join(
            _real(value, self.derived_digits) for value in knot_values
        ) + ")"
        form = _enum(_CURVE_FORMS, curve_form, ".UNSPECIFIED.")
        if weights is not None:
            if len(weights) != len(points) or not all(
                math.isfinite(w) and w > 0.0 for w in weights
            ):
                raise StepEntityError("weights must be positive, one for each control point")
            weight_text = "(" + ",".join(
                _real(float(w), self.derived_digits) for w in weights
            ) + ")"
            # AP214 complex entity; member order mirrors OCCT's own writer.
            return self._add(
                f"( BOUNDED_CURVE() B_SPLINE_CURVE({degree},({point_refs}),{form},"
                f"{'.T.' if closed else '.F.'},.F.) "
                f"B_SPLINE_CURVE_WITH_KNOTS({mult_text},{knot_text},.UNSPECIFIED.) "
                "CURVE() GEOMETRIC_REPRESENTATION_ITEM() "
                f"RATIONAL_B_SPLINE_CURVE({weight_text}) REPRESENTATION_ITEM('') )",
            )
        return self._add(
            f"B_SPLINE_CURVE_WITH_KNOTS('',{degree},({point_refs}),{form},"
            f"{'.T.' if closed else '.F.'},.F.,{mult_text},{knot_text},.UNSPECIFIED.)",
        )

    # -- topology ----------------------------------------------------------

    def vertex_point(self, xyz: int | Sequence[float]) -> int:
        point_ref = (
            xyz
            if isinstance(xyz, int) and not isinstance(xyz, bool)
            else self.cartesian_point(xyz)
        )
        return self._add(f"VERTEX_POINT('',#{point_ref})")

    def edge_curve(
        self,
        start: int | Sequence[float],
        end: int | Sequence[float],
        curve: int,
        same_sense: bool = True,
    ) -> int:
        start_ref = (
            start
            if isinstance(start, int) and not isinstance(start, bool)
            else self.vertex_point(start)
        )
        end_ref = (
            end
            if isinstance(end, int) and not isinstance(end, bool)
            else self.vertex_point(end)
        )
        sense = ".T." if same_sense else ".F."
        return self._add(
            f"EDGE_CURVE('',#{start_ref},#{end_ref},#{curve},{sense})",
        )

    def oriented_edge(self, edge: int, forward: bool = True) -> int:
        sense = ".T." if forward else ".F."
        return self._add(f"ORIENTED_EDGE('',*,*,#{edge},{sense})")

    def edge_loop(self, oriented_edges: Iterable[int]) -> int:
        refs = ",".join(f"#{edge}" for edge in oriented_edges)
        return self._add(f"EDGE_LOOP('',({refs}))")

    def face_outer_bound(self, loop: int, orientation: bool = True) -> int:
        sense = ".T." if orientation else ".F."
        return self._add(f"FACE_OUTER_BOUND('',#{loop},{sense})")

    def face_bound(self, loop: int, orientation: bool = True) -> int:
        sense = ".T." if orientation else ".F."
        return self._add(f"FACE_BOUND('',#{loop},{sense})")

    def advanced_face(
        self,
        face_id: int | None,
        provenance: str | None,
        bounds: Iterable[int],
        surface: int,
        same_sense: bool = True,
        *,
        rms_mm: float = 0.0,
        max_mm: float = 0.0,
        name: str | None = None,
    ) -> int:
        if name is None:
            if face_id is None:
                raise StepEntityError("face_id is required when name is not provided")
            if provenance not in SURFACE_PROVENANCES:
                raise StepEntityError(
                    f"provenance {provenance!r} not in {sorted(SURFACE_PROVENANCES)}"
                )
            if not math.isfinite(rms_mm) or rms_mm < 0.0:
                raise StepEntityError(f"rms_mm must be >= 0 and finite, got {rms_mm!r}")
            if not math.isfinite(max_mm) or max_mm < 0.0:
                raise StepEntityError(f"max_mm must be >= 0 and finite, got {max_mm!r}")
            face_name = (
                f"face[{int(face_id)}] {provenance} "
                f"rms={_name_real(rms_mm)} max={_name_real(max_mm)}"
            )
        else:
            face_name = name
        bound_refs = ",".join(f"#{bound}" for bound in bounds)
        sense = ".T." if same_sense else ".F."
        return self._add(
            f"ADVANCED_FACE('{_step_string(face_name)}',({bound_refs}),#{surface},{sense})",
        )

    def closed_shell(self, faces: Iterable[int]) -> int:
        refs = ",".join(f"#{face}" for face in faces)
        return self._add(f"CLOSED_SHELL('',({refs}))")

    def manifold_solid_brep(self, shell: int) -> int:
        solid = self._add(f"MANIFOLD_SOLID_BREP('',#{shell})")
        if solid not in self._solid_refs:
            self._solid_refs.append(solid)
        return solid

    def brep_with_voids(
        self,
        outer_shell: int,
        void_shells: Iterable[int],
        *,
        oriented_voids: bool = True,
    ) -> int:
        if oriented_voids:
            void_refs = [
                self._add(f"ORIENTED_CLOSED_SHELL('',*,#{shell},.F.)")
                for shell in void_shells
            ]
        else:
            void_refs = list(void_shells)
        refs = ",".join(f"#{shell}" for shell in void_refs)
        solid = self._add(
            f"BREP_WITH_VOIDS('',#{outer_shell},({refs}))",
        )
        if solid not in self._solid_refs:
            self._solid_refs.append(solid)
        return solid

    # -- document ----------------------------------------------------------

    def emit_product_context(
        self,
        *,
        application_context: str = (
            "core data for automotive mechanical design processes"
        ),
    ) -> int:
        """Emit AP214 product structure, units, uncertainty, and context (idempotent)."""
        if self._context_ref is not None:
            return self._context_ref
        app_context = self._add(
            f"APPLICATION_CONTEXT('{_step_string(application_context)}')",
        )
        self._add(
            "APPLICATION_PROTOCOL_DEFINITION('international standard',"
            f"'automotive_design',2000,#{app_context})",
        )
        product_context = self._add(
            f"PRODUCT_CONTEXT('',#{app_context},'mechanical')",
        )
        product = self._add(
            f"PRODUCT('{_step_string(self.part_name)}',"
            f"'{_step_string(self.part_name)}','',(#{product_context}))",
        )
        self._product_ref = product
        formation = self._add(
            f"PRODUCT_DEFINITION_FORMATION('','',#{product})",
        )
        definition_context = self._add(
            f"PRODUCT_DEFINITION_CONTEXT('part definition',#{app_context},'design')",
        )
        definition = self._add(
            f"PRODUCT_DEFINITION('design','',#{formation},#{definition_context})",
        )
        definition_shape = self._add(
            f"PRODUCT_DEFINITION_SHAPE('','',#{definition})",
        )

        length_unit = self._add(
            f"(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT{_UNIT_ENTITIES[self.length_unit]})",
        )
        angle_unit = self._add(
            "(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))",
        )
        solid_angle_unit = self._add(
            "(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())",
        )
        uncertainty = self._add(
            "UNCERTAINTY_MEASURE_WITH_UNIT("
            f"LENGTH_MEASURE({_real(self.uncertainty_mm, 6)}),#{length_unit},"
            "'distance_accuracy_value','confusion accuracy')",
        )
        representation_context = self._add(
            "(GEOMETRIC_REPRESENTATION_CONTEXT(3)"
            f"GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{uncertainty}))"
            f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{length_unit},#{angle_unit},"
            f"#{solid_angle_unit}))REPRESENTATION_CONTEXT('',''))",
        )
        self._definition_shape = definition_shape
        self._context_ref = representation_context
        return representation_context

    def emit_subset_context(self) -> int:
        """Emit minimal STEP_SUBSET units, context, and uncertainty (idempotent)."""
        if self._subset_length_unit_ref is not None:
            return self._subset_length_unit_ref
        length_unit = self._add(
            f"(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT{_UNIT_ENTITIES[self.length_unit]})",
        )
        self._add(
            "(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNIT_ASSIGNED_CONTEXT"
            f"((#{length_unit}))REPRESENTATION_CONTEXT('',''))",
        )
        self._add(
            "UNCERTAINTY_MEASURE_WITH_UNIT("
            f"LENGTH_MEASURE({_real(self.uncertainty_mm, 6)}),#{length_unit},'','')",
        )
        self._subset_length_unit_ref = length_unit
        return length_unit

    def render(
        self,
        *,
        description: str | None = None,
        file_name: str | None = None,
        time_stamp: str = "",
        schema: str = "AP214",
        product_structure: bool = True,
        include_product_category: bool = True,
        preprocessor: str = "catpart exact solid",
        originating_system: str = "CARDIS",
        compact: bool = False,
    ) -> str:
        """The complete ISO-10303-21 STEP text (idempotent)."""
        if schema not in _SCHEMA_IDENTIFIERS:
            raise StepEntityError(
                f"schema {schema!r} is not supported; "
                f"expected one of {sorted(_SCHEMA_IDENTIFIERS)}"
            )
        if not self._solid_refs:
            raise StepEntityError("no solid was assembled; add a MANIFOLD_SOLID_BREP first")
        if product_structure:
            representation_context = self.emit_product_context()
            if self._intern or not self._representation_emitted:
                if self._axis_ref is None:
                    self._axis_ref = self.axis2_placement_3d(
                        (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)
                    )
                representation = self._add(
                    "ADVANCED_BREP_SHAPE_REPRESENTATION('',"
                    f"({','.join([*(f'#{solid}' for solid in self._solid_refs), f'#{self._axis_ref}'])}),"
                    f"#{representation_context})",
                )
                self._add(
                    f"SHAPE_DEFINITION_REPRESENTATION(#{self._definition_shape},#{representation})",
                )
                if include_product_category:
                    self._add(
                        f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,#{self._product_ref})",
                    )
                self._representation_emitted = True
        else:
            self.emit_subset_context()

        resolved_description = (
            description
            if description is not None
            else f"catpart exact solid; AP214 B-Rep emitted by cp-08 (part {self.part_name})"
        )
        resolved_file_name = (
            file_name if file_name is not None else f"{self.part_name}.stp"
        )
        separator = "=" if compact else " = "
        lines = [
            "ISO-10303-21;",
            "HEADER;",
            f"FILE_DESCRIPTION(('{_step_string(resolved_description)}'),'2;1');",
            "FILE_NAME("
            f"'{_step_string(resolved_file_name)}','{_step_string(time_stamp)}',"
            f"('catpart'),('catpart'),'{_step_string(preprocessor)}',"
            f"'{_step_string(originating_system)}','');",
            f"FILE_SCHEMA(('{_SCHEMA_IDENTIFIERS[schema]}'));",
            "ENDSEC;",
            "DATA;",
            *self._leading_comments,
            *(
                f"#{index}{separator}{body};"
                for index, body in enumerate(self._bodies, start=1)
            ),
            "ENDSEC;",
            "END-ISO-10303-21;",
        ]
        return "\n".join(lines) + "\n"
