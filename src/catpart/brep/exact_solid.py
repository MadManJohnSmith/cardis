"""Exact, planar B-Rep topology and ISO 10303-21 (AP214) emission.

This module is the topology half of the exact-STEP pipeline (ticket
``cp-06``): it turns a decoded triangle soup plus per-face analytic
surfaces into a kernel-checkable B-Rep.  It is deliberately independent
from :mod:`catpart.brep.step_export` (which keeps the legacy facet/exact
modes) and imports the shared contract records directly from
:mod:`catpart.brep.exact_types`.

The pipeline is:

``extract_closed_components``
    Split the triangle set into edge-connected components, keep only the
    closed, oriented, edge-manifold ones, and group them into solids
    (one outer shell plus optional cavity shells).  Open and
    non-manifold components are reported and dropped; closed components
    inside the same mesh survive independently.

``extract_face_boundary_loops``
    Recover the boundary cycles of one face group.  The walk pivots
    around the destination vertex through the local triangle fan
    instead of a ``vertex -> next vertex`` dictionary: two disconnected
    lobes that share one vertex index yield distinct cycles, and a
    genuine face pinch yields its deterministic figure-eight boundary
    instead of an arbitrary ``v -> next_v`` branch.

``build_shell_topology``
    Build the canonical edge table shared by adjacent faces, merge
    collinear chains between corners, refit every corner to the
    intersection of its incident analytic planes (3x3 exact or normal
    equations for more), and classify each loop as ``FACE_OUTER_BOUND``
    or ``FACE_BOUND`` from its signed area in the face frame.

``render_exact_solid_step``
    Emit a complete AP214 file (product structure, three units,
    uncertainty, ``MANIFOLD_SOLID_BREP``/``BREP_WITH_VOIDS``) whose
    ``ADVANCED_FACE`` names carry the provenance required by the
    pre-registered metric.  Refusals are fail-closed and never produce
    partial STEP text.

``PLANE``, ``CYLINDRICAL_SURFACE`` and ``CONICAL_SURFACE`` faces are
emitted (``cp-07a``/``cp-08a``).  Plane/plane edges are ``LINE``;
plane/cylinder and plane/cone edges are the exact ``CIRCLE``, generatrix
``LINE`` or oblique ``ELLIPSE``; every other supported pair projects a
cubic clamped ``B_SPLINE_CURVE_WITH_KNOTS`` onto ``S1 cap S2``.  A cone
apex that is interior to its single closed wire is emitted with the base
loop as the only bound (N-471; ``CONE_APEX_REFUSE_INTERIOR`` restores the
old ``cone-apex-degenerate`` refusal); the surface/edge emitters stay
separate functions so later families add branches without touching the
topology.
"""

from __future__ import annotations

import bisect
import contextlib
import contextvars
import dataclasses
import hashlib
import itertools
import math
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from catpart.brep.exact_types import (
    ALLOWED_ENTITIES,
    ExactStepExport,
    FaceGroup,
    FaceSurface,
)
from catpart.brep.quadric_intersections import (
    intersect_analytic_pair as _intersect_analytic_pair,
    signed_distance as _quadric_signed_distance,
    solve_corner_svd as _solve_corner_svd,
    unit_gradient as _quadric_unit_gradient,
)
from catpart.brep.revolution import (
    meridian_coordinates as _meridian_coordinates,
    profile_evaluate as _profile_evaluate,
    profile_world_control_points as _profile_world_control_points,
    surface_signed_distance_gradient as _revolution_distance_gradient,
)
from catpart.brep.spline_geometry import (
    basis,
    expand_knots,
    find_span,
    surface_derivatives as _spline_surface_derivatives,
    surface_evaluate as _spline_surface_evaluate,
    surface_nearest as _spline_surface_nearest,
    surface_normal as _bspline_normal,
)
from catpart.brep.step_format import (
    StepWriter as _Writer,
    assemble_part21,
    escape_step_string as _step_string,
    format_step_real as _real,
    step_ref_direction as _ref_direction,
)
from catpart.geometry.mesh import DisjointSet, signed_volume


Point = tuple[float, float, float]
Triangle = tuple[int, int, int]

#: CSG callers of :func:`render_exact_solid_step` must pass the measured
#: unit explicitly.  The corpus has no model unit (U2 0/108), so a
#: default would silently invent one.
DEFAULT_LENGTH_UNIT = "MM"

#: Corner refit tolerance from the cp-06 contract.  A refit that moves a
#: mesh corner farther than this is refused instead of emitting a solid
#: that no longer contains the decoded vertices.
CORNER_REFIT_TOLERANCE_MM = 2.0e-3  # metric-constant: ADR-0007

#: A planar solid is emitted only when every chain vertex stays this
#: close to the canonical edge line (same tolerance family as the
#: corner refit; exact meshes are orders of magnitude below it).
EDGE_REFIT_TOLERANCE_MM = 2.0e-3  # metric-constant: ADR-0007

#: The analytic edge curve (``LINE``/``CIRCLE``/``ELLIPSE``) must stay
#: this close to every chain vertex; otherwise the general projected
#: B-spline fallback is used.
ANALYTIC_EDGE_TOLERANCE_MM = 5.0e-5

#: General ``S1 cap S2`` curves are accepted only when the emitted cubic
#: B-spline stays this close to both analytic surfaces.
SPLINE_SURFACE_TOLERANCE_MM = 5.0e-5  # metric-constant: ADR-0006

#: A ``CIRCLE``/``ELLIPSE`` edge must pass through both of its declared
#: ``VERTEX_POINT``s within this distance.  The STEP reader trims a conic
#: by projecting the edge vertices onto it; when the conic misses a
#: vertex, the two pcurve ends at that corner disagree and the kernel
#: reads the wire as open/self-intersecting even though the emitted
#: ``EDGE_LOOP`` is closed.  This is an anchoring test on the emitted
#: curve, not a metric tolerance: the fallback is the projected B-spline
#: that interpolates the *same* vertices, so no rule-3 budget moves.
ANALYTIC_EDGE_ANCHOR_TOLERANCE_MM = 1.0e-6

#: A conic is re-anchored when it misses a ``VERTEX_POINT`` by more than
#: this.  The 1e-6 law above is the refusal bound; the kernel's actual
#: need is tighter: at a near-tangent join a miss of 1e-7 (the kernel's
#: default confusion) already leaves the two pcurve ends apart and
#: ``BRepCheck`` reads the wire as self-intersecting (N-452).  A moved
#: conic that still misses a vertex by more than the 1e-6 law is dropped.
CONIC_ANCHOR_EPS_MM = 1.0e-9

#: OCCT's ``Precision::Confusion``: two points closer than this are one.
KERNEL_CONFUSION_MM = 1.0e-7

#: Fallback bound for a projected spline whose *tight* bound cannot be
#: met.  It never exceeds the rule-3 vertex-fidelity budget (``1e-3 mm``)
#: and is used only after the tight attempt failed, so every currently
#: accepted edge keeps its exact geometry.  Near-tangent cylinder pairs
#: are excluded: their two-point projected splines are underdetermined
#: and the analytic/chain-line branches are the faithful edge.
RELAXED_SPLINE_TOLERANCE_MM = 1.0e-3  # metric-constant: ADR-0006

#: A cone vertex this close to the analytic apex (plus the surface fit
#: envelope) is a singular apex.  With ``CONE_APEX_REFUSE_INTERIOR`` set,
#: an apex interior to the face is refused as ``cone-apex-degenerate``.
CONE_APEX_TOLERANCE_MM = 1.0e-6  # metric-constant: ADR-0006

# N-471 (#875): a cone face whose apex is interior to its one closed wire
# (a pointed tip) used to be refused as ``cone-apex-degenerate`` on the
# belief that OpenCASCADE rejects a nappe bounded only by its base circle.
# The validator reads such a face as a valid solid with the exact volume,
# so the face is now emitted.  True restores the refusal (A/B switch only).
CONE_APEX_REFUSE_INTERIOR = False

# N-443 (#860): a sphere is placed on the first of these axes, unless a loop is
# nearer to one of its poles than this share of the radius.
SPHERE_AXES = (
    (0.0, 0.0, 1.0),
    (1.0, 0.0, 0.0),
    (0.0, 1.0, 0.0),
    (0.6, 0.48, 0.64),
)
SPHERE_POLE_CLEARANCE = 0.1

# How far a fitted rim may be from the vertex that it touches a border at.
RIM_TOUCH_MM = 1e-6

# N-473 (#877): a closed sphere (one SPHERICAL_SURFACE face with no mesh
# boundary, a ball) is emitted the way OpenCASCADE writes one: a single
# EDGE_LOOP of the meridian seam (a half CIRCLE from the south pole to the
# north pole of the +Z placement) used once each way.  Off, the face is
# refused as ``sphere-pole-degenerate``.  A/B switch only.
SPHERE_CLOSED_SEAM = True

# N-476 (#880): the vertex-containment check of a decoded B-spline patch
# (one that carries no fitted graph frame) retries a far projection from
# a scan with at least two samples per knot span.  The fixed 6-step scan
# seeds a long patch (a 40-span harness tube) in the wrong basin, so the
# projection lands on the far side of the tube and a face whose vertices
# lie on the patch to 1e-5 mm reads as 16 mm off and is refused as
# ``unsupported-surface``.  The distance of an edge or corner point has the
# same defect (#1233), so it uses the seeds too.  Off restores the fixed
# scan.  A/B switch only.
BSPLINE_NEAREST_SPAN_SEEDS = True

# The corner residual limit's fit envelope (ADR-0007) also carries the
# float64 arithmetic floor: re-evaluating a fitted surface at the vertex
# that set its ``max_mm`` can land a few double ulps above it.  Off, the
# envelope is the bare ``max_mm`` again.  A/B switch only.
CORNER_FIT_ENVELOPE_ROUNDING = True

#: Gauss-Newton corner refit convergence on the incident signed
#: distances (the planar 3x3 refit is the linear special case).
CORNER_GN_RESIDUAL_MM = 1.0e-11
_CORNER_GN_MAX_ITERATIONS = 80
_SPLINE_MAX_DATA_POINTS = 400

_UNIT_MM = "MM"

_SUPPORTED_ENTITIES = frozenset(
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

#: A ring torus needs ``major > minor``.  Horn tori (``major == minor``)
#: have a singular tube centre on the axis and spindle tori
#: (``major < minor``) self-intersect; the emitter refuses both with
#: ``torus-spindle-degenerate`` instead of writing an invalid surface.
TORUS_MIN_RING_MARGIN = 1e-3  # metric-constant: ADR-0006

# N-475 (#879): a B-spline face's loops are classified
# against its oriented area vector (the sum of its triangles' cross
# products, outward by the mesh winding).  By Stokes the outer boundary
# projects to that vector's full length, so it is positive whatever the
# curvature.  Off, the loops are projected on the surface normal at the
# first triangle, which is the wrong sign when the face's sense is
# reversed.  A/B switch only.
BSPLINE_LOOPS_BY_AREA_VECTOR = True

# N-472 (#876): a closed non-conic chain is cut at its minimum vertex and
# at the vertex half way round.  The direction that picks "half way" must
# not depend on which adjacent face walks the loop; otherwise an odd loop
# is cut at two different vertices by its two faces (shell-non-manifold).
# A/B switch only.
CLOSED_CHAIN_SPLIT_DIRECTION_FREE = True

_RAY_DIRECTIONS: tuple[Point, ...] = (
    (0.7351, 0.2137, 0.6413),
    (-0.4117, 0.8831, 0.2219),
    (0.1173, -0.3337, 0.9355),
)


class ExactSolidError(Exception):
    """A fail-closed topology refusal (``refusal`` is the metric class)."""

    def __init__(self, refusal: str, detail: str) -> None:
        super().__init__(f"{refusal}: {detail}")
        self.refusal = refusal
        self.detail = detail


# ---------------------------------------------------------------------------
# Small vector helpers (stdlib only; the package core stays dependency free)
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


def _scale(vector: Sequence[float], factor: float) -> Point:
    return (vector[0] * factor, vector[1] * factor, vector[2] * factor)


def _norm(vector: Sequence[float]) -> float:
    return math.sqrt(_dot(vector, vector))


def _unit(vector: Sequence[float]) -> Point | None:
    length = _norm(vector)
    if length == 0.0 or not math.isfinite(length):
        return None
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _point(vertex: Sequence[float]) -> Point:
    return (float(vertex[0]), float(vertex[1]), float(vertex[2]))


def _solve_3x3(rows: Sequence[Sequence[float]], rhs: Sequence[float]) -> Point | None:
    """Solve a 3x3 system in float64 with partial pivoting.

    Returns ``None`` when the matrix is singular to working precision.
    """
    matrix = [[float(rows[i][j]) for j in range(3)] + [float(rhs[i])] for i in range(3)]
    scale = max((abs(value) for row in matrix for value in row[:3]), default=0.0)
    if scale == 0.0:
        return None
    pivot_tolerance = 1e-12 * scale
    for column in range(3):
        pivot = max(range(column, 3), key=lambda row: abs(matrix[row][column]))
        if abs(matrix[pivot][column]) <= pivot_tolerance:
            return None
        if pivot != column:
            matrix[column], matrix[pivot] = matrix[pivot], matrix[column]
        divisor = matrix[column][column]
        for row in range(column + 1, 3):
            factor = matrix[row][column] / divisor
            if factor == 0.0:
                continue
            for k in range(column, 4):
                matrix[row][k] -= factor * matrix[column][k]
    solution = [0.0, 0.0, 0.0]
    for row in range(2, -1, -1):
        value = matrix[row][3]
        for column in range(row + 1, 3):
            value -= matrix[row][column] * solution[column]
        solution[row] = value / matrix[row][row]
    return (solution[0], solution[1], solution[2])


def _least_squares_planes(
    rows: Sequence[Sequence[float]], rhs: Sequence[float]
) -> Point | None:
    """Solve ``A^T A x = A^T b`` for one or more (overdetermined) planes."""
    if len(rows) == 3:
        direct = _solve_3x3(rows, rhs)
        if direct is not None:
            return direct
    normal = [[0.0] * 3 for _ in range(3)]
    target = [0.0, 0.0, 0.0]
    for row, value in zip(rows, rhs):
        for i in range(3):
            target[i] += row[i] * value
            for j in range(3):
                normal[i][j] += row[i] * row[j]
    return _solve_3x3(normal, target)


def _add(a: Sequence[float], b: Sequence[float]) -> Point:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _solve_square(
    matrix: Sequence[Sequence[float]], rhs: Sequence[float]
) -> list[float] | None:
    """Dense Gaussian elimination with partial pivoting (small systems)."""
    size = len(rhs)
    rows = [[float(value) for value in matrix[i]] + [float(rhs[i])] for i in range(size)]
    scale = max((abs(value) for row in rows for value in row[:size]), default=0.0)
    if scale == 0.0:
        return None
    tolerance = 1e-14 * scale
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(rows[row][column]))
        if abs(rows[pivot][column]) <= tolerance:
            return None
        if pivot != column:
            rows[column], rows[pivot] = rows[pivot], rows[column]
        divisor = rows[column][column]
        for row in range(column + 1, size):
            factor = rows[row][column] / divisor
            if factor == 0.0:
                continue
            for k in range(column, size + 1):
                rows[row][k] -= factor * rows[column][k]
    solution = [0.0] * size
    for row in range(size - 1, -1, -1):
        value = rows[row][size]
        for column in range(row + 1, size):
            value -= rows[row][column] * solution[column]
        solution[row] = value / rows[row][row]
    return solution


def _solve_2x2(
    rows: Sequence[Sequence[float]], rhs: Sequence[float], damping: float
) -> tuple[float, float] | None:
    """Solve a damped 2x2 system (the min-norm projection normal equations)."""
    a = _dot(rows[0], rows[0]) + damping
    b = _dot(rows[0], rows[1])
    d = _dot(rows[1], rows[1]) + damping
    determinant = a * d - b * b
    scale = max(abs(a * d), abs(b * b), 1.0)
    if determinant <= 1e-18 * scale:
        return None
    inverse = 1.0 / determinant
    return (
        (d * rhs[0] - b * rhs[1]) * inverse,
        (a * rhs[1] - b * rhs[0]) * inverse,
    )


# ---------------------------------------------------------------------------
# Analytic surface geometry (planes and cylinders)
# ---------------------------------------------------------------------------


def _parse_axis_origin(
    surface: FaceSurface,
    *,
    origin_keys: Sequence[str],
    zero_axis_error: str,
    missing_origin_error: str,
) -> tuple[Point, Point]:
    """Return ``(origin, unit_axis)`` for an axis-aligned quadric surface."""
    params = surface.params
    axis_value = params.get("axis")
    if axis_value is None:
        raise ExactSolidError(
            "unsupported-surface",
            f"face surface {surface.entity!r} has no usable axis",
        )
    axis = _unit(tuple(float(component) for component in axis_value))
    if axis is None:
        raise ExactSolidError(
            "unsupported-surface",
            f"face surface {surface.entity!r} {zero_axis_error}",
        )
    origin_value = None
    for key in origin_keys:
        candidate = params.get(key)
        if candidate:
            origin_value = candidate
            break
    if origin_value is None:
        raise ExactSolidError(
            "unsupported-surface",
            f"face surface {surface.entity!r} {missing_origin_error}",
        )
    origin = tuple(float(component) for component in origin_value)
    return origin, axis


def _parse_axis_origin_radius(
    surface: FaceSurface,
    *,
    allow_zero_radius: bool = False,
) -> tuple[Point, Point, float]:
    """Return ``(axis_origin, unit_axis, radius)`` for a cylinder or cone."""
    origin, axis = _parse_axis_origin(
        surface,
        origin_keys=("origin", "axis_point", "point"),
        zero_axis_error="has a zero-length axis",
        missing_origin_error="has no axis origin",
    )
    radius_value = surface.params.get("radius")
    if radius_value is None:
        raise ExactSolidError(
            "unsupported-surface",
            f"face surface {surface.entity!r} has no radius",
        )
    radius = float(radius_value)
    invalid_radius = radius < 0.0 if allow_zero_radius else radius <= 0.0
    if not math.isfinite(radius) or invalid_radius:
        raise ExactSolidError(
            "unsupported-surface",
            f"face surface {surface.entity!r} has radius {radius!r}",
        )
    return origin, axis, radius


def _cylinder_equation(surface: FaceSurface) -> tuple[Point, Point, float]:
    """Return ``(axis_origin, unit_axis, radius)`` for a cylinder surface."""
    return _parse_axis_origin_radius(surface, allow_zero_radius=False)


def _cone_equation(
    surface: FaceSurface,
) -> tuple[Point, Point, float, float]:
    """Return ``(axis_origin, unit_axis, radius_at_origin, semi_angle)``."""
    origin, axis, radius = _parse_axis_origin_radius(
        surface, allow_zero_radius=True
    )
    semi_value = surface.params.get("semi_angle")
    if semi_value is None:
        raise ExactSolidError(
            "unsupported-surface",
            f"face surface {surface.entity!r} has no semi_angle",
        )
    semi_angle = float(semi_value)
    if not 0.0 < semi_angle < math.pi / 2.0:
        raise ExactSolidError(
            "unsupported-surface",
            f"face surface {surface.entity!r} has semi_angle {semi_angle!r}",
        )
    return origin, axis, radius, semi_angle


def _sphere_equation(surface: FaceSurface) -> tuple[Point, float]:
    """Return ``(center, positive radius)`` for a spherical surface."""
    params = surface.params
    center_value = params.get("center") or params.get("origin")
    if center_value is None:
        raise ExactSolidError(
            "unsupported-surface",
            f"face surface {surface.entity!r} has no usable center",
        )
    center = tuple(float(component) for component in center_value)
    if not all(math.isfinite(component) for component in center):
        raise ExactSolidError(
            "unsupported-surface",
            f"face surface {surface.entity!r} has a non-finite center",
        )
    radius = float(params.get("radius", float("nan")))
    if not math.isfinite(radius) or radius <= 0.0:
        raise ExactSolidError(
            "sphere-pole-degenerate",
            f"face surface {surface.entity!r} has radius {radius!r}; "
            "a sphere needs a positive radius",
        )
    return center, radius


def _torus_equation(
    surface: FaceSurface,
) -> tuple[Point, Point, float, float]:
    """Return ``(origin, unit_axis, major_radius, minor_radius)``.

    Only ring tori are emittable.  A spindle/horn torus is refused with
    the named ``torus-spindle-degenerate`` class because its implicit
    surface either self-intersects or has a singular tube centre, so the
    fitted patch cannot be represented by an ``ADVANCED_FACE`` without
    inventing a topology the mesh does not have.
    """
    origin, axis = _parse_axis_origin(
        surface,
        origin_keys=("origin", "center"),
        zero_axis_error="has no usable axis",
        missing_origin_error="has no usable origin",
    )
    params = surface.params
    major = float(params.get("major_radius", float("nan")))
    minor = float(params.get("minor_radius", float("nan")))
    if not math.isfinite(major) or not math.isfinite(minor):
        raise ExactSolidError(
            "torus-degenerate",
            f"face surface {surface.entity!r} has non-finite radii "
            f"major={major!r} minor={minor!r}",
        )
    if major <= 0.0 or minor <= 0.0:
        raise ExactSolidError(
            "torus-degenerate",
            f"face surface {surface.entity!r} has non-positive radii "
            f"major={major!r} minor={minor!r}",
        )
    if major <= minor * (1.0 + TORUS_MIN_RING_MARGIN):
        raise ExactSolidError(
            "torus-spindle-degenerate",
            f"face surface {surface.entity!r} is not a ring torus "
            f"(major={major:g}, minor={minor:g}): a horn/spindle torus "
            "has a singular or self-intersecting tube",
        )
    return origin, axis, major, minor


def _radial_vector(
    point: Sequence[float], origin: Sequence[float], axis: Sequence[float]
) -> Point:
    """The in-plane component of ``point - origin`` around ``axis``."""
    direction = _sub(point, origin)
    axial = _dot(direction, axis)
    return _sub(direction, _scale(axis, axial))


def _bspline_signed_distance_gradient(
    params: Mapping[str, Any], point: Point, *, span_seeds: bool = False
) -> tuple[float, Point]:
    """Signed distance and unit gradient of a B-spline patch.

    A fitted patch carries a ``frame`` whose Greville-spaced control net
    makes ``(u, v)`` the exact planar coordinate: the point's own
    parameters are read directly from the frame, so no projection search
    is needed.  A decoded patch (no frame) falls back to the deterministic
    nearest-parameter search shared with :mod:`catpart.brep.spline_geometry`.
    """
    frame = params.get("frame") if params.get("weights") is None else None
    if isinstance(frame, Mapping):
        origin = tuple(float(value) for value in frame["origin"])
        u_dir = tuple(float(value) for value in frame["u_dir"])
        v_dir = tuple(float(value) for value in frame["v_dir"])
        u_span = float(frame["u_span"])
        v_span = float(frame["v_span"])
        u_min = float(frame["u_min"])
        v_min = float(frame["v_min"])
        delta = _sub(point, origin)
        u = (_dot(delta, u_dir) - u_min) / u_span
        v = (_dot(delta, v_dir) - v_min) / v_span
        sample = _spline_surface_evaluate(params, u, v)
        derivative_u, derivative_v = _spline_surface_derivatives(
            params, u, v
        )
        gradient = _unit(_cross(derivative_u, derivative_v))
        if gradient is None:
            raise ExactSolidError(
                "bspline-degenerate",
                "B-spline patch has a singular parameterization",
            )
        return _dot(_sub(point, sample), gradient), gradient
    _u, _v, sample, _distance = _spline_surface_nearest(
        params, point, span_seeds=span_seeds
    )
    gradient = _bspline_normal(params, _u, _v)
    if gradient is None:
        raise ExactSolidError(
            "bspline-degenerate",
            "B-spline patch has a singular parameterization",
        )
    return _dot(_sub(point, sample), gradient), gradient


def _signed_distance_gradient(
    surface: FaceSurface, point: Point
) -> tuple[float, Point]:
    """Signed distance to the surface and its unit gradient at ``point``."""
    if surface.entity == "PLANE":
        normal, offset = _plane_equation(surface)
        return _dot(normal, point) - offset, normal
    if surface.entity == "CYLINDRICAL_SURFACE":
        origin, axis, radius = _cylinder_equation(surface)
        radial = _radial_vector(point, origin, axis)
        length = _norm(radial)
        if length <= 1e-12:
            raise ExactSolidError(
                "corner-refit-degenerate",
                "cylinder signed distance is undefined on the axis",
            )
        gradient = _scale(radial, 1.0 / length)
        return length - radius, gradient
    if surface.entity == "SURFACE_OF_REVOLUTION":
        return _revolution_distance_gradient(surface.params, point)
    if surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
        return _bspline_signed_distance_gradient(
            surface.params, point, span_seeds=BSPLINE_NEAREST_SPAN_SEEDS
        )
    if surface.entity in {
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
        "SURFACE_OF_REVOLUTION",
        "B_SPLINE_SURFACE_WITH_KNOTS",
    }:
        if surface.entity == "TOROIDAL_SURFACE":
            _torus_equation(surface)
        try:
            return (
                _quadric_signed_distance(surface, point),
                _quadric_unit_gradient(surface, point),
            )
        except (TypeError, ValueError, ZeroDivisionError) as exc:
            raise ExactSolidError(
                "unsupported-surface",
                f"face surface {surface.entity!r} cannot be evaluated: {exc}",
            ) from exc
    raise ExactSolidError(
        "unsupported-surface",
        f"{surface.entity!r}: the exact emitter supports PLANE, "
        "CYLINDRICAL_SURFACE, CONICAL_SURFACE, SPHERICAL_SURFACE and "
        "TOROIDAL_SURFACE",
    )


def _face_orientation(
    surface: FaceSurface,
    points: Sequence[Point],
    triangles: Sequence[Triangle],
) -> tuple[bool, Point]:
    """Return ``(same_sense, mesh_normal_hint)`` for one face group.

    Planar faces keep the cp-06 area-weighted normal.  A full cylindrical
    or conical face has area-weighted normals that cancel exactly, so
    orientation is measured against the analytic surface normal at every
    triangle centroid (the radial component for a cylinder, the exact
    ``radial cos(a) - axis sin(a)`` gradient for a cone).
    """
    if surface.entity == "PLANE":
        mesh_normal = _mesh_normal(points, triangles)
        normal, _ = _plane_equation(surface)
        return _dot(normal, mesh_normal) >= 0.0, mesh_normal
    if surface.entity in {
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
        "SURFACE_OF_REVOLUTION",
        "B_SPLINE_SURFACE_WITH_KNOTS",
    }:
        total = 0.0
        hint: Point | None = None
        for triangle in triangles:
            a, b, c = (
                points[triangle[0]],
                points[triangle[1]],
                points[triangle[2]],
            )
            cross = _cross(_sub(b, a), _sub(c, a))
            area = 0.5 * _norm(cross)
            if area == 0.0:
                continue
            normal = _unit(cross)
            if normal is None:
                continue
            centroid = (
                (a[0] + b[0] + c[0]) / 3.0,
                (a[1] + b[1] + c[1]) / 3.0,
                (a[2] + b[2] + c[2]) / 3.0,
            )
            _value, outward = _signed_distance_gradient(surface, centroid)
            if surface.entity == "TOROIDAL_SURFACE":
                # The chords of a long arc can sag by more than a thin tube
                # is wide, and then the centroid is past the tube centre
                # (#1222).  The corners are on the surface.
                for corner in (a, b, c):
                    _value, side = _signed_distance_gradient(surface, corner)
                    total += area * _dot(normal, side) / 3.0
            else:
                total += area * _dot(normal, outward)
            if hint is None:
                hint = outward
        if hint is None or total == 0.0:
            raise ExactSolidError(
                "face-degenerate-triangle",
                f"{surface.entity.lower()} face has zero projected area "
                "about its analytic normal",
            )
        return total > 0.0, hint
    origin, axis, _ = _cylinder_equation(surface)
    total = 0.0
    hint: Point | None = None
    for triangle in triangles:
        a, b, c = (points[triangle[0]], points[triangle[1]], points[triangle[2]])
        cross = _cross(_sub(b, a), _sub(c, a))
        area = 0.5 * _norm(cross)
        if area == 0.0:
            continue
        centroid = (
            (a[0] + b[0] + c[0]) / 3.0,
            (a[1] + b[1] + c[1]) / 3.0,
            (a[2] + b[2] + c[2]) / 3.0,
        )
        radial = _unit(_radial_vector(centroid, origin, axis))
        if radial is None:
            continue
        normal = _unit(cross)
        if normal is None:
            continue
        total += area * _dot(normal, radial)
        if hint is None:
            hint = radial
    if hint is None or total == 0.0:
        raise ExactSolidError(
            "face-degenerate-triangle",
            "cylindrical face has zero projected area about its axis",
        )
    return total > 0.0, hint


# ---------------------------------------------------------------------------
# Corner refit (Gauss-Newton on the incident signed distances)
# ---------------------------------------------------------------------------


#: Modes of the corner Jacobian whose singular value is below this
#: fraction of the largest are tangency/near-tangency (G1) directions.
#: Taking their correction is what slides a tangent corner by
#: ``sqrt(2 R delta)`` for a micro-fit residual ``delta``; the cp-07c
#: pilot (dyn-18) measured 0.002-0.035 mm slides on 1e-6..1e-4 mm
#: residuals, so those modes are discarded and the seed position is kept
#: when it already lies inside the declared fit envelope.
CORNER_REFIT_RANK_TOL = 1e-2  # metric-constant: ADR-0007

#: Absolute residual floor (mm) for the corner refit.  Five orders of
#: magnitude below the 1e-3 mm surface-fit budget and above float64
#: arithmetic noise over the corpus coordinate range.
CORNER_REFIT_RESIDUAL_FLOOR_MM = 1e-8  # metric-constant: ADR-0007

#: Arithmetic residual floor: 32 double-precision ulps of the largest
#: coordinate involved (covers the radial-distance cancellation).
_CORNER_ARITHMETIC_ULPS = 32.0  # metric-constant: ADR-0007

#: One float32 ULP of the largest coordinate.  The decoded tessellation
#: is float32, so a sub-ULP residual is not a geometric error; cp-07d
#: measured 142/157 residual rejects within one ULP (median 0.036 ULP),
#: independently of this branch's 163/22 split.  k=1 is the measured,
#: minimal rescue.
CORNER_REFIT_RESIDUAL_ULPS = 1.0  # metric-constant: ADR-0007


#: Sine of the largest angle between a cylinder's axis and a plane that is
#: read as touching it.  A gate on which solve runs, not a tolerance: the
#: corner still has to meet the ADR-0007 budgets.
TANGENT_CORNER_ANGLE_TOL = 1e-6


def _float32_ulp(magnitude: float) -> float:
    """The float32 spacing at ``|magnitude|`` (subnormal-safe)."""
    magnitude = abs(magnitude)
    if magnitude == 0.0:
        return 2.0**-149
    return math.ldexp(1.0, math.frexp(magnitude)[1] - 24)


def _corner_shift_limit() -> float:
    """The pre-registered cp-06 displacement allowance for one corner.

    The cp-07c pilot's large-coordinate corners need 2.2-4.2 float32
    ULPs (measured by ``scripts/triage/diag_corner_refit.py``).  A
    scale-aware allowance ``max(2e-3, 8 * float32_ulp)`` was implemented
    and A/B-tested over the 185 pilot failures; it changed zero part
    outcomes, because a seed inside its declared fit envelope is kept by
    :func:`_accept_corner_refit` instead of being moved.  The metric's
    fixed 2e-3 mm threshold therefore stays unchanged.
    """
    return CORNER_REFIT_TOLERANCE_MM


def _corner_residual_limit(
    surfaces: Sequence[FaceSurface], seed: Point
) -> float:
    """The residual a refit must reach: fit accuracy plus arithmetic floor.

    ``FaceSurface.max_mm`` is the declared worst residual of the fitted
    surface over its own vertices; a corner vertex belongs to every
    incident face, so its seed residual is at most that envelope.  A
    refit point is only accepted when all incident distances stay inside
    the same envelope, never against a fixed 1e-9 mm idealization.

    The envelope carries the same float64 arithmetic floor as the bare
    term: the fitter measured ``max_mm`` with its own arithmetic, so
    re-evaluating the distance at the very vertex that set it can land a
    few double ulps above it (measured 1.4e-17..1.1e-15 mm on nine parts
    whose last unfitted faces the analytic-record fallback filled), and a
    seed exactly on its own declared envelope must not be refused for
    that rounding.
    """
    magnitude = max(1.0, *(abs(component) for component in seed))
    arithmetic = _CORNER_ARITHMETIC_ULPS * math.ulp(1.0) * magnitude
    input_precision = CORNER_REFIT_RESIDUAL_ULPS * _float32_ulp(magnitude)
    fit = max((surface.max_mm for surface in surfaces), default=0.0)
    if fit > 0.0 and CORNER_FIT_ENVELOPE_ROUNDING:
        fit += arithmetic
    return max(
        CORNER_REFIT_RESIDUAL_FLOOR_MM, arithmetic, input_precision, fit
    )


@dataclasses.dataclass(frozen=True)
class _CornerSolve:
    """One truncated-SVD corner solve before the acceptance policy."""

    point: Point
    residual_mm: float
    seed_residual_mm: float
    shift_mm: float
    rank: int
    failure: str | None = None


def _surface_residuals(
    surfaces: Sequence[FaceSurface], point: Point
) -> list[float]:
    return [
        _signed_distance_gradient(surface, point)[0] for surface in surfaces
    ]


def _solve_corner(
    surfaces: Sequence[FaceSurface], seed: Point
) -> _CornerSolve:
    """Solve one corner with the dyn-10 truncated-SVD Gauss-Newton.

    Returns the candidate and the seed diagnostics; it never raises for
    a merely unattained residual, because the acceptance policy needs
    both the candidate and the seed to decide.
    """
    try:
        seed_values = _surface_residuals(surfaces, seed)
    except ExactSolidError:
        return _CornerSolve(seed, math.inf, math.inf, 0.0, 0, "non-finite")
    seed_residual = max((abs(value) for value in seed_values), default=0.0)
    try:
        candidate = _solve_corner_svd(
            surfaces,
            seed,
            max_shift_mm=1.0e9,
            rank_tol=CORNER_REFIT_RANK_TOL,
            max_iters=_CORNER_GN_MAX_ITERATIONS,
            residual_tol_mm=CORNER_GN_RESIDUAL_MM,
        )
    except (ValueError, ExactSolidError):
        return _CornerSolve(
            seed, seed_residual, seed_residual, 0.0, 0, "degenerate"
        )
    if candidate.refusal == "non-finite":
        return _CornerSolve(
            seed, seed_residual, seed_residual, 0.0, 0, "non-finite"
        )
    try:
        values = _surface_residuals(surfaces, candidate.point)
    except ExactSolidError:
        return _CornerSolve(
            seed, seed_residual, seed_residual, 0.0, 0, "non-finite"
        )
    residual = max((abs(value) for value in values), default=0.0)
    shift = _norm(_sub(candidate.point, seed))
    return _CornerSolve(
        candidate.point, residual, seed_residual, shift, candidate.rank
    )


def _tangent_line_plane(first: FaceSurface, second: FaceSurface) -> FaceSurface | None:
    """The plane that cuts ``first`` and ``second`` in their line of contact.

    A plane and a cylinder that touch along a line have the same normal
    there, so the two of them do not say where the corner is across that
    line.  The plane through the axis, along the common normal, does.
    """
    if first.entity == "CYLINDRICAL_SURFACE":
        first, second = second, first
    if first.entity != "PLANE" or second.entity != "CYLINDRICAL_SURFACE":
        return None
    normal, _offset = _plane_equation(first)
    axis = _unit(second.params["axis"])
    center = _point(second.params["origin"])
    across = _cross(axis, normal)
    if abs(_dot(axis, normal)) > TANGENT_CORNER_ANGLE_TOL:
        return None
    height = abs(_signed_distance_gradient(first, center)[0])
    slack = _corner_residual_limit((first, second), center)
    if abs(height - float(second.params["radius"])) > slack:
        return None
    return FaceSurface(
        entity="PLANE",
        params={"origin": center, "normal": _unit(across)},
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )


def _solve_tangent_corner(
    usual: _CornerSolve,
    surfaces: Sequence[FaceSurface],
    seed: Point,
    shift_limit: float,
    residual_limit: float,
) -> _CornerSolve:
    """Put a corner on the line where a plane touches a cylinder.

    Left where the mesh has it, the corner is some 1e-5 mm past that line.
    An arc that ends there folds back over the straight edge, and OCCT
    reads a wire that crosses itself.  The ``usual`` solve stays when its
    surfaces fix the corner already, when there is no such line, and when
    the new point breaks a budget on the real surfaces.
    """
    if usual.rank >= 3:
        return usual
    for index, first in enumerate(surfaces):
        for second in surfaces[index + 1 :]:
            plane = _tangent_line_plane(first, second)
            if plane is None:
                continue
            solved = _solve_corner((*surfaces, plane), seed)
            if solved.failure is not None or solved.shift_mm > shift_limit:
                continue
            on_line = abs(_signed_distance_gradient(plane, solved.point)[0])
            residual = max(
                abs(value) for value in _surface_residuals(surfaces, solved.point)
            )
            if residual <= residual_limit and on_line <= residual_limit:
                return dataclasses.replace(solved, residual_mm=residual)
    return usual


def _accept_corner_refit(
    solved: _CornerSolve,
    seed: Point,
    shift_limit: float,
    residual_limit: float,
) -> tuple[Point, str | None, str]:
    """Apply the fail-closed acceptance policy to one corner solve.

    The candidate wins when it satisfies both measured budgets.  When it
    does not, a seed that already sits inside the declared surface-fit
    envelope is kept instead: on a G1 tangent corner the candidate is a
    spurious ``sqrt(2 R delta)`` slide caused by a micro-fit radius
    error, while the seed is the decoded corner.  Anything else is a
    refusal.
    """
    if (
        solved.failure is None
        and solved.residual_mm <= residual_limit
        and solved.shift_mm <= shift_limit
    ):
        return solved.point, None, "candidate"
    if solved.seed_residual_mm <= residual_limit:
        return seed, None, "seed"
    if solved.failure is not None:
        return seed, f"corner-refit-{solved.failure}", "refused"
    if solved.shift_mm > shift_limit:
        return seed, "corner-refit-shift-exceeded", "refused"
    return seed, "corner-refit-residual-exceeded", "refused"


def _refit_corner(
    surfaces: Sequence[FaceSurface], seed: Point, corner: int
) -> tuple[Point, float]:
    """Project ``seed`` onto the intersection of the incident surfaces.

    Kept as the unit-test seam (the cp-07a tests import it): it returns
    the accepted point and its largest residual, or raises the specific
    refusal class the renderer would use.
    """
    solved = _solve_corner(surfaces, seed)
    point, refusal, action = _accept_corner_refit(
        solved,
        seed,
        _corner_shift_limit(),
        _corner_residual_limit(surfaces, seed),
    )
    if refusal is not None:
        raise ExactSolidError(
            refusal,
            f"vertex {corner}: refit {action} "
            f"(shift {solved.shift_mm:.6g} mm, "
            f"residual {solved.residual_mm:.6g} mm)",
        )
    residual = max(
        (abs(value) for value in _surface_residuals(surfaces, point)),
        default=0.0,
    )
    return point, residual


# ---------------------------------------------------------------------------
# Edge curves: analytic conics and the projected S1 cap S2 B-spline fallback
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class EdgeCurveGeometry:
    """One ``EDGE_CURVE`` geometry in canonical start -> end direction."""

    kind: str
    start: Point
    end: Point
    closed: bool
    same_sense: bool = True
    direction: Point | None = None
    center: Point | None = None
    axis: Point | None = None
    reference: Point | None = None
    radius: float | None = None
    semi_axis_1: float | None = None
    semi_axis_2: float | None = None
    control_points: tuple[Point, ...] = ()
    degree: int = 3
    knots: tuple[float, ...] = ()
    multiplicities: tuple[int, ...] = ()
    max_deviation_mm: float = 0.0


def _projection_residual(
    point: Point,
    surface_a: FaceSurface,
    surface_b: FaceSurface,
) -> tuple[float, Point, Point, Point, Point]:
    """Residual and gradients of ``point`` against both joined surfaces."""
    value_a, gradient_a = _signed_distance_gradient(surface_a, point)
    value_b, gradient_b = _signed_distance_gradient(surface_b, point)
    return max(abs(value_a), abs(value_b)), gradient_a, gradient_b, value_a, value_b


def _project_to_intersection_legacy(
    point: Sequence[float],
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    *,
    tolerance_mm: float,
) -> Point:
    """The pre-D1 unbounded Newton projection, kept as a last resort.

    D1 adds a step cap and a strict-decrease line search.  Edges that
    already converted under the old trajectory must keep converting, so
    when the robust corrector cannot reach the tolerance the legacy
    corrector gets the original point and the original budget.
    """
    current = _point(point)
    for _ in range(80):
        value_a, gradient_a = _signed_distance_gradient(surface_a, current)
        value_b, gradient_b = _signed_distance_gradient(surface_b, current)
        residual = max(abs(value_a), abs(value_b))
        if residual <= 1e-13:
            return current
        values = [value_a, value_b]
        rows = [gradient_a, gradient_b]
        damping = 1e-15
        multiplier: tuple[float, float] | None = None
        for _attempt in range(12):
            multiplier = _solve_2x2(rows, values, damping)
            if multiplier is not None:
                break
            damping = max(damping * 100.0, 1e-30)
        if multiplier is None:
            break
        step = (
            -(gradient_a[0] * multiplier[0] + gradient_b[0] * multiplier[1]),
            -(gradient_a[1] * multiplier[0] + gradient_b[1] * multiplier[1]),
            -(gradient_a[2] * multiplier[0] + gradient_b[2] * multiplier[1]),
        )
        current = _add(current, step)
        if not all(math.isfinite(component) for component in current):
            break
        if _norm(step) <= 1e-15:
            break
    value_a, _ = _signed_distance_gradient(surface_a, current)
    value_b, _ = _signed_distance_gradient(surface_b, current)
    if not (
        all(math.isfinite(component) for component in current)
        and math.isfinite(value_a)
        and math.isfinite(value_b)
    ):
        raise ExactSolidError(
            "edge-spline-exceeded",
            "Newton projection to the surface intersection diverged",
        )
    if max(abs(value_a), abs(value_b)) > tolerance_mm:
        raise ExactSolidError(
            "edge-spline-exceeded",
            f"Newton projection to the surface intersection stalled at "
            f"({value_a:.6g}, {value_b:.6g}) mm",
        )
    return current


#: Sine of the angle between surface gradients below which a pair is treated
#: as near-tangent for step-oscillation guarding in ``_project_to_intersection``.
_TANGENT_GRADIENT_SIN = 1e-2


def _project_to_intersection(
    point: Sequence[float],
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    *,
    tolerance_mm: float = SPLINE_SURFACE_TOLERANCE_MM,
    seed: Sequence[float] | None = None,
    trust_radius_mm: float | None = None,
) -> Point:
    """Project ``point`` onto ``S1 cap S2`` with a damped, backtracked Newton.

    The Newton step is the min-norm solution of the two signed-distance
    equations.  A step is accepted only when it strictly decreases
    ``max(|f_a|, |f_b|)``: the full step first, then up to eight halvings,
    then a Levenberg-damped step.  ``trust_radius_mm`` bounds one step by
    the local chain scale so a projection cannot jump to a different
    intersection branch.  ``seed`` allows continuation along a chain: the
    caller passes the previous projected point plus the raw displacement,
    and the corrector stays in that branch.

    Where the two surfaces touch along the edge, their residual stops far
    above zero.  More steps only move the point along the contact, so the
    search ends when three steps in a row each take off less than a tenth of a
    residual that is already ten times under :data:`SPLINE_SURFACE_TOLERANCE_MM`.
    A wider ``tolerance_mm`` does not end it sooner: a slow search can still be
    on its way to a real crossing.  When the two surface gradients are nearly
    parallel (``sin(angle) < _TANGENT_GRADIENT_SIN``), consecutive direction
    reversals are damped by halving the previous step norm and capped so a
    tangent edge cannot oscillate for the full 80-iteration budget before
    returning or falling back to :func:`_project_to_intersection_legacy`.
    """
    settled = 0.1 * min(tolerance_mm, SPLINE_SURFACE_TOLERANCE_MM)
    current = _point(seed if seed is not None else point)
    slow, last = 0, math.inf
    tangent_stall = 0
    prev_step: Point | None = None
    prev_step_norm = 0.0
    oscillations = 0
    for _ in range(80):
        try:
            residual, gradient_a, gradient_b, value_a, value_b = (
                _projection_residual(current, surface_a, surface_b)
            )
        except ExactSolidError:
            raise
        if not (
            math.isfinite(residual)
            and math.isfinite(value_a)
            and math.isfinite(value_b)
            and all(math.isfinite(component) for component in gradient_a)
            and all(math.isfinite(component) for component in gradient_b)
        ):
            break
        slow = slow + 1 if residual > 0.9 * last else 0
        if residual <= 1e-13 or (slow >= 3 and residual <= settled):
            return current
        norm_a = _norm(gradient_a)
        norm_b = _norm(gradient_b)
        near_parallel = (
            norm_a > 0.0
            and norm_b > 0.0
            and _norm(_cross(gradient_a, gradient_b))
            < _TANGENT_GRADIENT_SIN * norm_a * norm_b
        )
        tangent_stall = (
            tangent_stall + 1
            if near_parallel and residual > 0.98 * last
            else 0
        )
        if near_parallel and (
            oscillations >= 4
            or (oscillations >= 3 and residual > 0.9 * last)
            or tangent_stall >= 6
        ):
            break
        last = residual
        step_cap = trust_radius_mm
        if near_parallel and oscillations > 0 and prev_step_norm > 0.0:
            oscillation_cap = 0.5 * prev_step_norm
            step_cap = (
                oscillation_cap
                if step_cap is None
                else min(step_cap, oscillation_cap)
            )
        values = [value_a, value_b]
        rows = [gradient_a, gradient_b]
        damping = 1e-15
        multiplier: tuple[float, float] | None = None
        for _attempt in range(12):
            multiplier = _solve_2x2(rows, values, damping)
            if multiplier is not None:
                break
            damping = max(damping * 100.0, 1e-30)
        if multiplier is None:
            break
        accepted = False
        step: Point = (0.0, 0.0, 0.0)
        # A full step, then backtracking halvings: accept only a strict
        # residual decrease.  A good edge takes the full step exactly as
        # before, so already-converging projections are unchanged.
        for _halving in range(9):
            candidate = (
                -(gradient_a[0] * multiplier[0] + gradient_b[0] * multiplier[1]),
                -(gradient_a[1] * multiplier[0] + gradient_b[1] * multiplier[1]),
                -(gradient_a[2] * multiplier[0] + gradient_b[2] * multiplier[1]),
            )
            length = _norm(candidate)
            if step_cap is not None and length > step_cap:
                candidate = _scale(candidate, step_cap / length)
            trial = _add(current, candidate)
            if not all(math.isfinite(component) for component in trial):
                break
            trial_residual, *_ = _projection_residual(
                trial, surface_a, surface_b
            )
            if trial_residual < residual:
                current = trial
                step = candidate
                accepted = True
                break
            multiplier = (0.5 * multiplier[0], 0.5 * multiplier[1])
        if not accepted:
            # The undamped min-norm step cannot descend; take a damped
            # Gauss-Newton/Levenberg step before giving up.
            for lambda_mm in (1e-6, 1e-4, 1e-2, 1.0, 1e2):
                multiplier = _solve_2x2(rows, values, lambda_mm)
                if multiplier is None:
                    continue
                candidate = (
                    -(gradient_a[0] * multiplier[0] + gradient_b[0] * multiplier[1]),
                    -(gradient_a[1] * multiplier[0] + gradient_b[1] * multiplier[1]),
                    -(gradient_a[2] * multiplier[0] + gradient_b[2] * multiplier[1]),
                )
                length = _norm(candidate)
                if step_cap is not None and length > step_cap:
                    candidate = _scale(candidate, step_cap / length)
                trial = _add(current, candidate)
                if not all(math.isfinite(component) for component in trial):
                    continue
                trial_residual, *_ = _projection_residual(
                    trial, surface_a, surface_b
                )
                if trial_residual < residual:
                    current = trial
                    step = candidate
                    accepted = True
                    break
        if not accepted:
            break
        step_norm = _norm(step)
        if step_norm <= 1e-15:
            break
        if (
            near_parallel
            and prev_step is not None
            and prev_step_norm > 0.0
            and _dot(step, prev_step) < -0.5 * step_norm * prev_step_norm
        ):
            oscillations += 1
        else:
            oscillations = 0
        prev_step = step
        prev_step_norm = step_norm
    value_a, _ = _signed_distance_gradient(surface_a, current)
    value_b, _ = _signed_distance_gradient(surface_b, current)
    if not (
        all(math.isfinite(component) for component in current)
        and math.isfinite(value_a)
        and math.isfinite(value_b)
    ):
        try:
            return _project_to_intersection_legacy(
                point, surface_a, surface_b, tolerance_mm=tolerance_mm
            )
        except ExactSolidError:
            raise ExactSolidError(
                "edge-spline-exceeded",
                "Newton projection to the surface intersection diverged",
            ) from None
    if max(abs(value_a), abs(value_b)) > tolerance_mm:
        try:
            return _project_to_intersection_legacy(
                point, surface_a, surface_b, tolerance_mm=tolerance_mm
            )
        except ExactSolidError:
            pass
        raise ExactSolidError(
            "edge-spline-exceeded",
            f"Newton projection to the surface intersection stalled at "
            f"({value_a:.6g}, {value_b:.6g}) mm (residual "
            f"{max(abs(value_a), abs(value_b)):.6g} mm)",
        )
    return current


def _chord_parameters(points: Sequence[Point]) -> list[float]:
    parameters = [0.0]
    for previous, current in itertools.pairwise(points):
        parameters.append(parameters[-1] + _norm(_sub(current, previous)))
    total = parameters[-1]
    if not math.isfinite(total) or total <= 0.0:
        raise ExactSolidError(
            "edge-spline-exceeded",
            "edge chain has zero or non-finite chord length",
        )
    return [value / total for value in parameters]


def _spline_knots(parameters: Sequence[float], degree: int) -> list[float]:
    """Clamped B-spline knot vector for interpolation at ``parameters``."""
    count = len(parameters)
    knots = [0.0] * (degree + 1)
    for index in range(1, count - degree):
        average = sum(parameters[index:index + degree]) / degree
        knots.append(average)
    knots.extend([1.0] * (degree + 1))
    return knots


def _solve_banded(
    rows: Sequence[Mapping[int, float]],
    rhs: Sequence[Sequence[float]],
    bandwidth: int,
) -> list[list[float]] | None:
    """Solve a banded system with three right-hand sides (no pivoting)."""
    size = len(rows)
    matrix = [dict(row) for row in rows]
    vectors = [
        [float(rhs[component][index]) for component in range(3)]
        for index in range(size)
    ]
    for column in range(size):
        pivot = matrix[column].get(column, 0.0)
        if abs(pivot) <= 1e-15:
            return None
        for row_index in range(column + 1, min(column + bandwidth + 1, size)):
            factor = matrix[row_index].get(column, 0.0) / pivot
            if factor == 0.0:
                continue
            del matrix[row_index][column]
            for k in range(column + 1, min(column + bandwidth + 1, size)):
                source = matrix[column].get(k, 0.0)
                if source == 0.0:
                    continue
                matrix[row_index][k] = matrix[row_index].get(k, 0.0) - factor * source
            for component in range(3):
                vectors[row_index][component] -= factor * vectors[column][component]
    solution = [[0.0, 0.0, 0.0] for _ in range(size)]
    for row_index in range(size - 1, -1, -1):
        diagonal = matrix[row_index].get(row_index, 0.0)
        if abs(diagonal) <= 1e-15:
            return None
        total = list(vectors[row_index])
        for k in range(row_index + 1, min(row_index + bandwidth + 1, size)):
            coefficient = matrix[row_index].get(k, 0.0)
            if coefficient == 0.0:
                continue
            for component in range(3):
                total[component] -= coefficient * solution[k][component]
        solution[row_index] = [value / diagonal for value in total]
    return solution


def _interpolate_spline(
    points: Sequence[Point],
    degree: int,
    *,
    start_tangent: Point | None = None,
    end_tangent: Point | None = None,
) -> tuple[tuple[Point, ...], tuple[float, ...]]:
    """Clamped cubic B-spline interpolating ``points`` by chord length.

    When ``start_tangent`` and/or ``end_tangent`` are supplied (for degree 3),
    exact first-derivative constraints ``C'(0) = L * T_start`` and/or
    ``C'(1) = L * T_end`` (where ``L`` is the total chord length) are enforced
    via Piegl & Tiller §9.2.2 so near-tangent corners do not overshoot.
    """
    count = len(points)
    parameters = _chord_parameters(points)
    t_start = _unit(start_tangent) if start_tangent is not None and degree == 3 else None
    t_end = _unit(end_tangent) if end_tangent is not None and degree == 3 else None
    if t_start is not None or t_end is not None:
        clamped = _interpolate_cubic_with_tangents(
            points, parameters, t_start, t_end
        )
        if clamped is not None:
            return clamped
    knots = _spline_knots(parameters, degree)
    rows: list[dict[int, float]] = []
    for index, parameter in enumerate(parameters):
        span = find_span(count, degree, parameter, knots)
        start, values = basis(span, parameter, degree, knots)
        row: dict[int, float] = {}
        for offset, value in enumerate(values):
            if value != 0.0:
                row[start + offset] = value
        rows.append(row)
    solution = _solve_banded(
        rows,
        [[point[0] for point in points],
         [point[1] for point in points],
         [point[2] for point in points]],
        degree,
    )
    if solution is None:
        raise ExactSolidError(
            "edge-spline-exceeded",
            "B-spline interpolation system is singular",
        )
    return tuple((row[0], row[1], row[2]) for row in solution), tuple(knots)


def _interpolate_cubic_with_tangents(
    points: Sequence[Point],
    parameters: Sequence[float],
    t_start: Point | None,
    t_end: Point | None,
) -> tuple[tuple[Point, ...], tuple[float, ...]] | None:
    """Piegl & Tiller §9.2.2 cubic B-spline with one or two clamped end tangents."""
    count = len(points)
    if count < 2:
        return None
    total_chord = sum(_norm(_sub(b, a)) for a, b in zip(points, points[1:]))
    if not math.isfinite(total_chord) or total_chord <= 0.0:
        return None
    d_start = _scale(t_start, total_chord) if t_start is not None else None
    d_end = _scale(t_end, total_chord) if t_end is not None else None
    if d_start is not None and d_end is not None:
        if count == 2:
            knots = (0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0)
            p0 = points[0]
            p3 = points[1]
            p1 = _add(p0, _scale(d_start, 1.0 / 3.0))
            p2 = _sub(p3, _scale(d_end, 1.0 / 3.0))
            return (p0, p1, p2, p3), knots
        knots_list = [0.0] * 4 + list(parameters[1:-1]) + [1.0] * 4
        pole_count = count + 2
        p0 = points[0]
        p1 = _add(p0, _scale(d_start, knots_list[4] / 3.0))
        p_last = points[-1]
        p_prev = _sub(p_last, _scale(d_end, (1.0 - knots_list[-5]) / 3.0))
        inner = count - 2
        rows: list[dict[int, float]] = []
        rhs_x: list[float] = []
        rhs_y: list[float] = []
        rhs_z: list[float] = []
        known = {0: p0, 1: p1, count: p_prev, count + 1: p_last}
        for i in range(inner):
            u = parameters[i + 1]
            span = find_span(pole_count, 3, u, knots_list)
            start, values = basis(span, u, 3, knots_list)
            target = list(points[i + 1])
            row: dict[int, float] = {}
            for offset, value in enumerate(values):
                if value == 0.0:
                    continue
                col = start + offset
                if col in known:
                    kp = known[col]
                    target[0] -= value * kp[0]
                    target[1] -= value * kp[1]
                    target[2] -= value * kp[2]
                else:
                    row[col - 2] = value
            rows.append(row)
            rhs_x.append(target[0])
            rhs_y.append(target[1])
            rhs_z.append(target[2])
        solution = _solve_banded(rows, [rhs_x, rhs_y, rhs_z], 3)
        if solution is None:
            return None
        controls = (
            p0,
            p1,
            *((row[0], row[1], row[2]) for row in solution),
            p_prev,
            p_last,
        )
        return controls, tuple(knots_list)
    if count < 3:
        return None
    pole_count = count + 1
    if d_start is not None:
        knots_list = [0.0] * 4 + list(parameters[1:-2]) + [1.0] * 4
        p0 = points[0]
        p1 = _add(p0, _scale(d_start, knots_list[4] / 3.0))
        known = {0: p0, 1: p1}
        rows = []
        rhs_x, rhs_y, rhs_z = [], [], []
        for i in range(1, count):
            u = parameters[i]
            span = find_span(pole_count, 3, u, knots_list)
            start, values = basis(span, u, 3, knots_list)
            target = list(points[i])
            row = {}
            for offset, value in enumerate(values):
                if value == 0.0:
                    continue
                col = start + offset
                if col in known:
                    kp = known[col]
                    target[0] -= value * kp[0]
                    target[1] -= value * kp[1]
                    target[2] -= value * kp[2]
                else:
                    row[col - 2] = value
            rows.append(row)
            rhs_x.append(target[0])
            rhs_y.append(target[1])
            rhs_z.append(target[2])
        solution = _solve_banded(rows, [rhs_x, rhs_y, rhs_z], 3)
        if solution is None:
            return None
        controls = (p0, p1, *((row[0], row[1], row[2]) for row in solution))
        return controls, tuple(knots_list)
    assert d_end is not None
    knots_list = [0.0] * 4 + list(parameters[2:-1]) + [1.0] * 4
    p_last = points[-1]
    p_prev = _sub(p_last, _scale(d_end, (1.0 - knots_list[-5]) / 3.0))
    known = {count - 1: p_prev, count: p_last}
    rows = []
    rhs_x, rhs_y, rhs_z = [], [], []
    for i in range(count - 1):
        u = parameters[i]
        span = find_span(pole_count, 3, u, knots_list)
        start, values = basis(span, u, 3, knots_list)
        target = list(points[i])
        row = {}
        for offset, value in enumerate(values):
            if value == 0.0:
                continue
            col = start + offset
            if col in known:
                kp = known[col]
                target[0] -= value * kp[0]
                target[1] -= value * kp[1]
                target[2] -= value * kp[2]
            else:
                row[col] = value
        rows.append(row)
        rhs_x.append(target[0])
        rhs_y.append(target[1])
        rhs_z.append(target[2])
    solution = _solve_banded(rows, [rhs_x, rhs_y, rhs_z], 3)
    if solution is None:
        return None
    controls = (*((row[0], row[1], row[2]) for row in solution), p_prev, p_last)
    return controls, tuple(knots_list)


def _endpoint_tangents(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    chain_points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    adjacent_start_tangents: Sequence[Point] = (),
    adjacent_end_tangents: Sequence[Point] = (),
) -> tuple[Point | None, Point | None]:
    """Compute exact unit endpoint tangents from ``n_a x n_b`` or adjacent analytic edges."""
    if len(chain_points) < 2:
        return None, None
    start_chord = _unit(_sub(_point(chain_points[1]), v_start))
    end_chord = _unit(_sub(v_end, _point(chain_points[-2])))

    def resolve(
        vertex: Point,
        chord: Point | None,
        adjacent: Sequence[Point],
    ) -> Point | None:
        if chord is None:
            return None
        _, n_a = _signed_distance_gradient(surface_a, vertex)
        _, n_b = _signed_distance_gradient(surface_b, vertex)
        cross = _cross(n_a, n_b)
        if _norm(cross) > 0.1:
            candidate = _unit(cross)
            if candidate is not None:
                if _dot(candidate, chord) < 0.0:
                    candidate = _scale(candidate, -1.0)
                if _dot(candidate, chord) >= 0.85:
                    return candidate
        # Near-tangent corner: pick an aligned adjacent analytic edge direction.
        best: Point | None = None
        best_align = 0.96
        for raw_dir in adjacent:
            unit_dir = _unit(raw_dir)
            if unit_dir is None:
                continue
            align = _dot(unit_dir, chord)
            if align < 0.0:
                unit_dir = _scale(unit_dir, -1.0)
                align = -align
            if align > best_align:
                best_align = align
                best = unit_dir
        return best

    return (
        resolve(v_start, start_chord, adjacent_start_tangents),
        resolve(v_end, end_chord, adjacent_end_tangents),
    )


def _edge_analytic_tangent(
    curve: EdgeCurveGeometry, point: Point
) -> Point | None:
    """Exact unit tangent of an analytic ``LINE``/``CIRCLE``/``ELLIPSE`` at ``point``."""
    if curve.kind == "LINE":
        return _unit(curve.direction) if curve.direction is not None else None
    if curve.kind == "CIRCLE":
        if curve.center is None or curve.axis is None:
            return None
        radial = _sub(point, curve.center)
        return _unit(_cross(curve.axis, radial))
    if curve.kind == "ELLIPSE":
        if (
            curve.center is None
            or curve.axis is None
            or curve.reference is None
            or curve.semi_axis_1 is None
            or curve.semi_axis_2 is None
        ):
            return None
        theta = _angular_parameter(
            point,
            curve.center,
            curve.axis,
            curve.reference,
            curve.semi_axis_1,
            curve.semi_axis_2,
        )
        second = _cross(curve.axis, curve.reference)
        tangent = _add(
            _scale(curve.reference, -curve.semi_axis_1 * math.sin(theta)),
            _scale(second, curve.semi_axis_2 * math.cos(theta)),
        )
        return _unit(tangent)
    return None


def _evaluate_spline(
    control_points: Sequence[Point],
    degree: int,
    knots: Sequence[float],
    parameter: float,
) -> Point:
    span = find_span(len(control_points), degree, parameter, knots)
    start, values = basis(span, parameter, degree, knots)
    point = (0.0, 0.0, 0.0)
    for offset, value in enumerate(values):
        if value == 0.0:
            continue
        control = control_points[start + offset]
        point = _add(point, _scale(control, value))
    return point


def _surface_distance(point: Point, surface: FaceSurface) -> float:
    value, _ = _signed_distance_gradient(surface, point)
    return abs(value)


def _spline_surface_tolerance(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    endpoints: Sequence[Point],
) -> float:
    """The surface distance the projected spline can actually reach.

    Every ``EDGE_CURVE`` is anchored to its two ``VERTEX_POINT``s, and
    the dyn-18 corner policy accepts a decoded seed inside the incident
    faces' declared fit envelope.  A spline through such a vertex cannot
    be closer to the fitted surfaces than the vertex itself; grading it
    against the fixed ``5e-5`` mm bound asks the edge to beat the
    surface-fit accuracy that produced the vertex.  The bound is the
    measured endpoint residual, floored by the pre-registered tolerance
    (never a flat relaxation).
    """
    measured = 0.0
    for point in endpoints:
        for surface in (surface_a, surface_b):
            measured = max(measured, _surface_distance(point, surface))
    return max(SPLINE_SURFACE_TOLERANCE_MM, measured)


def _relaxed_spline_tolerance(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    tight_mm: float,
) -> float:
    """The fallback spline bound, or ``tight_mm`` when none is allowed.

    Cylinder/cylinder and plane/cylinder pairs are deliberately excluded:
    their exact line/circle/ellipse branches are the faithful edge, and a
    two-point projected chain that missed those branches is
    underdetermined.  Every other pair may fall back to the
    pre-registered ``1e-3 mm`` rule-3 budget after the tight attempt
    failed.
    """
    entities = {surface_a.entity, surface_b.entity}
    if entities in (
        {"CYLINDRICAL_SURFACE"},
        {"PLANE", "CYLINDRICAL_SURFACE"},
    ):
        # Both pairs have exact line/circle/ellipse branches.  Falling
        # through to a projected spline means the decoded chain does not
        # follow one conic, so a relaxed bound is not trustworthy (the
        # measured rule-3 volume errors are 0.42/0.005 on this family).
        return tight_mm
    return max(tight_mm, RELAXED_SPLINE_TOLERANCE_MM)


def _interpolating_curve(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    chain_points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    *,
    adjacent_start_tangents: Sequence[Point] = (),
    adjacent_end_tangents: Sequence[Point] = (),
) -> EdgeCurveGeometry:
    """:func:`_chain_curve`, and once more with a dense chain when that fails."""
    try:
        return _chain_curve(
            surface_a,
            surface_b,
            chain_points,
            v_start,
            v_end,
            adjacent_start_tangents=adjacent_start_tangents,
            adjacent_end_tangents=adjacent_end_tangents,
        )
    except ExactSolidError as error:
        if error.refusal != "edge-spline-exceeded":
            raise
        chain = _dense_chain(
            surface_a, surface_b, [v_start, *chain_points[1:-1], v_end]
        )
        if chain is None:
            raise
        return _chain_curve(
            surface_a,
            surface_b,
            chain,
            v_start,
            v_end,
            adjacent_start_tangents=adjacent_start_tangents,
            adjacent_end_tangents=adjacent_end_tangents,
        )


#: Whether an edge between two tangent faces has to pass its vertices.
_KEEP_TANGENT_EDGES = contextvars.ContextVar("keep_tangent_edges", default=False)
#: Decoded stored 3D curves (e.g. StoredCurve) offered as lookup/seed fallback
#: when intersection projection stalls or B-spline refinement fails to converge.
_STORED_CURVES: contextvars.ContextVar[tuple[Any, ...]] = contextvars.ContextVar(
    "stored_curves", default=()
)


@contextlib.contextmanager
def with_stored_curves(curves: Sequence[Any]) -> Iterator[None]:
    """Provide stored 3D curves to ``_interpolating_curve_impl`` inside this block."""
    token = _STORED_CURVES.set(tuple(curves))
    try:
        yield
    finally:
        _STORED_CURVES.reset(token)


@contextlib.contextmanager
def keep_tangent_edges(keep: bool = True) -> Iterator[None]:
    """Edges between two tangent faces pass their vertices inside this block.

    Off by default: such an edge can cross its neighbour, and two exact Dev
    parts were lost with it (#1291).  It is for a part that nothing else writes.
    """
    token = _KEEP_TANGENT_EDGES.set(keep)
    try:
        yield
    finally:
        _KEEP_TANGENT_EDGES.reset(token)


#: Two faces are tangent when the sine of the angle between them is under this.
_TANGENT_SINE = 1e-3
#: Rounds of new points in a dense chain, and the sag that needs one more point.
_DENSE_ROUNDS = 5
_DENSE_SAG = 0.02


def _dense_chain(
    surface_a: FaceSurface, surface_b: FaceSurface, points: Sequence[Point]
) -> list[Point] | None:
    """The chain with more points of ``S1 cap S2`` where it bends (#1238).

    Where two surfaces are almost tangent, the edge turns back close to itself,
    and a cubic through few vertices swings to the other branch.  A chord does
    not, so each new point comes from the middle of a chord.  ``None`` when one
    leaves its segment, or when the chain needs no point.
    """
    chain = [_point(point) for point in points]
    for _round in range(_DENSE_ROUNDS):
        dense = [chain[0]]
        for left, right in itertools.pairwise(chain):
            length = _norm(_sub(right, left))
            middle = _scale(_add(left, right), 0.5)
            try:
                found = _project_to_intersection(
                    middle, surface_a, surface_b, trust_radius_mm=0.25 * length
                )
            except ExactSolidError:
                return None
            sag = _norm(_sub(found, middle))
            if sag > 0.5 * length:
                return None
            if sag > _DENSE_SAG * length:
                dense.append(found)
            dense.append(right)
        if len(dense) == len(chain) or len(dense) > _SPLINE_MAX_DATA_POINTS // 2:
            break
        chain = dense
    return chain if len(chain) > len(points) else None


def _chain_curve(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    chain_points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    *,
    adjacent_start_tangents: Sequence[Point] = (),
    adjacent_end_tangents: Sequence[Point] = (),
) -> EdgeCurveGeometry:
    """Cubic interpolating B-spline projected onto ``S1 cap S2``.

    The tight, fit-aware bound is attempted first so an edge that already
    converted keeps its exact geometry.  Only when that fails is the
    capped fallback tried, and never past the rule-3 fidelity budget.
    """
    tight = _spline_surface_tolerance(surface_a, surface_b, (v_start, v_end))
    relaxed = _relaxed_spline_tolerance(surface_a, surface_b, tight)
    edge = (surface_a, surface_b, chain_points, v_start, v_end)
    start_tangent: Point | None = None
    end_tangent: Point | None = None
    if adjacent_start_tangents or adjacent_end_tangents:
        start_tangent, end_tangent = _endpoint_tangents(
            surface_a,
            surface_b,
            chain_points,
            v_start,
            v_end,
            adjacent_start_tangents=adjacent_start_tangents,
            adjacent_end_tangents=adjacent_end_tangents,
        )
    curve = None
    try:
        curve = _interpolating_curve_impl(
            *edge,
            tolerance=tight,
            start_tangent=start_tangent,
            end_tangent=end_tangent,
        )
        if not _KEEP_TANGENT_EDGES.get() or not _slides_off(
            curve, surface_a, surface_b, chain_points, tight
        ):
            return curve
    except ExactSolidError as error:
        if error.refusal != "edge-spline-exceeded":
            raise
        if relaxed <= tight:
            if (
                start_tangent is None
                and end_tangent is None
                and len(chain_points) > 4
                and surface_a.provenance == "decoded"
                and surface_b.provenance == "decoded"
            ):
                start_tangent, end_tangent = _endpoint_tangents(
                    surface_a,
                    surface_b,
                    chain_points,
                    v_start,
                    v_end,
                )
                if start_tangent is not None or end_tangent is not None:
                    with contextlib.suppress(ExactSolidError):
                        clamped_curve = _interpolating_curve_impl(
                            *edge,
                            tolerance=tight,
                            start_tangent=start_tangent,
                            end_tangent=end_tangent,
                        )
                        if not _KEEP_TANGENT_EDGES.get() or not _slides_off(
                            clamped_curve, surface_a, surface_b, chain_points, tight
                        ):
                            return clamped_curve
            raise
    # A line of a patch that holds the tight bound is a better edge than
    # any curve that needs the relaxed one, and it costs far less.
    line = _parameter_line_edge(*edge, tight)
    if line is not None:
        return line
    if _KEEP_TANGENT_EDGES.get() and _are_tangent(
        surface_a, surface_b, chain_points[len(chain_points) // 2]
    ):
        with contextlib.suppress(ExactSolidError):
            return _interpolating_curve_impl(
                *edge,
                tolerance=tight,
                hold=True,
                start_tangent=start_tangent,
                end_tangent=end_tangent,
            )
    if curve is not None:
        return curve
    try:
        return _interpolating_curve_impl(
            *edge,
            tolerance=relaxed,
            start_tangent=start_tangent,
            end_tangent=end_tangent,
        )
    except ExactSolidError as error:
        if (
            error.refusal == "edge-spline-exceeded"
            and start_tangent is None
            and end_tangent is None
            and len(chain_points) > 4
            and surface_a.provenance == "decoded"
            and surface_b.provenance == "decoded"
        ):
            start_tangent, end_tangent = _endpoint_tangents(
                surface_a,
                surface_b,
                chain_points,
                v_start,
                v_end,
            )
            if start_tangent is not None or end_tangent is not None:
                return _interpolating_curve_impl(
                    *edge,
                    tolerance=relaxed,
                    start_tangent=start_tangent,
                    end_tangent=end_tangent,
                )
        raise


def _are_tangent(
    surface_a: FaceSurface, surface_b: FaceSurface, point: Sequence[float]
) -> bool:
    normals = [
        _signed_distance_gradient(surface, _point(point))[1]
        for surface in (surface_a, surface_b)
    ]
    return _norm(_cross(*normals)) <= _TANGENT_SINE


def _slides_off(
    curve: EdgeCurveGeometry,
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    chain_points: Sequence[Point],
    tolerance: float,
) -> bool:
    """Whether a curve between two tangent faces misses a vertex of its chain.

    Across the edge the two faces are the same surface there, so a projected
    point can slide to the side and the curve still is on both of them (#1238).
    """
    inner = chain_points[1:-1] or [_middle(chain_points[0], chain_points[-1])]
    if not _are_tangent(surface_a, surface_b, inner[len(inner) // 2]):
        return False
    line = {
        "degree": curve.degree,
        "knots": expand_knots(curve.knots, curve.multiplicities),
        "control_points": curve.control_points,
    }
    return any(
        _line_parameter(line, point)[1] > tolerance
        for point in inner
        if _is_on_both(point, surface_a, surface_b, tolerance)
    )


def _middle(left: Sequence[float], right: Sequence[float]) -> Point:
    return _scale(_add(_point(left), _point(right)), 0.5)


def _is_on_both(
    point: Point, surface_a: FaceSurface, surface_b: FaceSurface, tolerance: float
) -> bool:
    limit = min(tolerance, SPLINE_SURFACE_TOLERANCE_MM)
    return all(
        _surface_distance(point, surface) <= limit for surface in (surface_a, surface_b)
    )


def _spline_knots_for_controls(
    parameters: Sequence[float], control_count: int, degree: int
) -> list[float]:
    """Clamped knots for a least-squares fit with ``control_count`` poles.

    The internal knots follow the data density, with a minimum gap so a
    cluster of adaptive samples cannot collapse a knot span into the
    ill-conditioned regime the least-squares fallback exists to avoid.
    """
    count = len(parameters)
    if control_count >= count:
        return _spline_knots(parameters, degree)
    selected = [
        parameters[min(count - 1, round(index * (count - 1) / (control_count - 1)))]
        for index in range(control_count)
    ]
    minimum_gap = 1e-3 / max(control_count - 1, 1)
    for index in range(1, control_count):
        if selected[index] <= selected[index - 1] + minimum_gap:
            selected[index] = selected[index - 1] + minimum_gap
    if selected[-1] > 1.0:
        selected = [value / selected[-1] for value in selected]
    return _spline_knots(selected, degree)


def _least_squares_spline(
    points: Sequence[Point],
    control_count: int,
    degree: int = 3,
    parameters: Sequence[float] | None = None,
) -> tuple[tuple[Point, ...], tuple[float, ...], int] | None:
    """Oversampled least-squares cubic B-spline fit of ``points``.

    ``control_count`` is kept below the data count, so the normal
    equations stay overdetermined even when consecutive chord
    parameters are nearly duplicated; that is what stops the
    interpolation solve from oscillating.  A tiny diagonal damping is
    added only when the banded solve is singular.
    """
    count = len(points)
    poles = max(degree + 1, min(control_count, count))
    if parameters is None:
        parameters = _chord_parameters(points)
    knots = _spline_knots_for_controls(parameters, poles, degree)
    rows: list[dict[int, float]] = [{} for _ in range(poles)]
    rhs = [[0.0] * poles for _ in range(3)]
    for point, parameter in zip(points, parameters):
        span = find_span(poles, degree, parameter, knots)
        start, values = basis(span, parameter, degree, knots)
        indices = [start + offset for offset in range(degree + 1)]
        for left, value_left in zip(indices, values):
            if value_left == 0.0:
                continue
            for right, value_right in zip(indices, values):
                if value_right == 0.0:
                    continue
                rows[left][right] = (
                    rows[left].get(right, 0.0) + value_left * value_right
                )
            for component in range(3):
                rhs[component][left] += value_left * point[component]
    trace = sum(rows[index].get(index, 0.0) for index in range(poles))
    for scale in (1e-14, 1e-10, 1e-6, 1e-2):
        regularized = [dict(row) for row in rows]
        damping = max(1e-18, scale * trace / poles)
        for index in range(poles):
            regularized[index][index] = (
                regularized[index].get(index, 0.0) + damping
            )
        solution = _solve_banded(regularized, rhs, degree)
        if solution is not None:
            return (
                tuple((row[0], row[1], row[2]) for row in solution),
                tuple(knots),
                poles,
            )
    return None


def _spline_segment_deviations(
    control: Sequence[Point],
    knots: Sequence[float],
    parameters: Sequence[float],
    surface_a: FaceSurface,
    surface_b: FaceSurface,
) -> list[tuple[int, float, float]]:
    """``(segment, worst_mm, parameter_of_worst)`` for every chord span."""
    deviations: list[tuple[int, float, float]] = []
    for segment in range(len(parameters) - 1):
        start = parameters[segment]
        span = parameters[segment + 1] - start
        worst = 0.0
        worst_parameter = start + 0.5 * span
        for fraction in (0.2, 0.4, 0.6, 0.8):
            parameter = start + fraction * span
            sample = _evaluate_spline(control, 3, knots, parameter)
            deviation = max(
                _surface_distance(sample, surface_a),
                _surface_distance(sample, surface_b),
            )
            if deviation > worst:
                worst = deviation
                worst_parameter = parameter
        deviations.append((segment, worst, worst_parameter))
    return deviations


def _segment_curvature_weights(cleaned: Sequence[Point]) -> list[float]:
    """Curvature weight per chord span from discrete turning angles."""
    count = len(cleaned) - 1
    if count <= 0:
        return []
    chords = [
        _unit(_sub(cleaned[index + 1], cleaned[index]))
        for index in range(count)
    ]
    weights: list[float] = []
    for index in range(count):
        turn = 0.0
        current = chords[index]
        if current is not None:
            if index > 0 and chords[index - 1] is not None:
                turn = max(turn, 1.0 - _dot(chords[index - 1], current))
            if index + 1 < count and chords[index + 1] is not None:
                turn = max(turn, 1.0 - _dot(current, chords[index + 1]))
        weights.append(1.0 + 4.0 * max(0.0, turn))
    return weights


def _adaptive_interpolation_refit(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    cleaned: list[Point],
    tolerance: float,
    *,
    start_tangent: Point | None = None,
    end_tangent: Point | None = None,
) -> tuple[tuple[Point, ...], tuple[float, ...], float] | None:
    """D2.1/D2.2/D2.5: worst-k, history and max-deviation insertion.

    A second interpolating pass that differs from the legacy loop in the
    three places the census showed it wastes its ten passes: it inserts
    only the worst ``k`` spans, inserts at the parameter of maximum
    deviation (not the span midpoint), and stops inserting when the
    error stops halving.  It never accepts a curve above ``tolerance``.
    """
    use_enhanced = start_tangent is not None or end_tangent is not None
    max_passes = 24 if use_enhanced else 20
    history: list[float] = []
    for _pass in range(max_passes):
        parameters = _chord_parameters(cleaned)
        if start_tangent is None and end_tangent is None:
            control, knots = _interpolate_spline(cleaned, 3)
        else:
            control, knots = _interpolate_spline(
                cleaned,
                3,
                start_tangent=start_tangent,
                end_tangent=end_tangent,
            )
        deviations = _spline_segment_deviations(
            control, knots, parameters, surface_a, surface_b
        )
        worst = max((value for _segment, value, _t in deviations), default=0.0)
        if worst <= tolerance:
            return control, knots, worst
        improved = len(history) < 1 or worst < history[-1]
        if use_enhanced:
            stalled = len(history) >= 3 and worst > 0.75 * history[-3]
        else:
            stalled = len(history) >= 2 and worst > 0.5 * history[-2]
        history.append(worst)
        if stalled and not improved:
            # The interpolation cannot make progress with more data;
            # hand over to the least-squares refit instead of spending
            # the remaining passes on the same oscillation.
            break
        remaining = _SPLINE_MAX_DATA_POINTS - len(cleaned)
        if remaining <= 0:
            break
        exceeded = sum(1 for _seg, dev, _t in deviations if dev > tolerance) > remaining
        weights = (
            _segment_curvature_weights(cleaned)
            if (use_enhanced or exceeded)
            else None
        )
        scored: list[tuple[float, int, float]] = []
        for segment, deviation, parameter in deviations:
            if deviation <= tolerance:
                continue
            chord = _norm(_sub(cleaned[segment + 1], cleaned[segment]))
            weight = weights[segment] if weights is not None else 1.0
            score = (deviation * weight) / max(chord, 1e-12)
            scored.append((score, segment, parameter))
        if not scored:
            break
        scored.sort(reverse=True)
        divisor = 6 if use_enhanced else 8
        budget = min(remaining, max(1, len(cleaned) // divisor))
        insertions: list[tuple[int, Point]] = []
        for _score, segment, parameter in scored[:budget]:
            raw = _evaluate_spline(control, 3, knots, parameter)
            left = cleaned[segment]
            right = cleaned[segment + 1]
            chord = _norm(_sub(right, left))
            _value, gradient_a, gradient_b, _a, _b = _projection_residual(
                left, surface_a, surface_b
            )
            tangent = _unit(_cross(gradient_a, gradient_b))
            seed = raw
            if tangent is not None:
                if _dot(tangent, _sub(right, left)) < 0.0:
                    tangent = _scale(tangent, -1.0)
                seed = _add(left, _scale(tangent, 0.5 * chord))
            try:
                refined = _project_to_intersection(
                    raw,
                    surface_a,
                    surface_b,
                    tolerance_mm=tolerance,
                    seed=seed,
                    trust_radius_mm=max(
                        0.75 * chord, surface_a.max_mm, surface_b.max_mm
                    ),
                )
            except ExactSolidError:
                continue
            minimum_gap = max(1e-7, 1e-6 * chord)
            if (
                _norm(_sub(refined, left)) <= minimum_gap
                or _norm(_sub(refined, right)) <= minimum_gap
            ):
                continue
            insertions.append((segment + 1, refined))
        if not insertions:
            break
        insertions.sort(key=lambda item: item[0])
        for position, point in reversed(insertions):
            cleaned.insert(position, point)
    return None


def _adaptive_projected_spline(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    points: Sequence[Point],
    tolerance: float,
    *,
    start_tangent: Point | None = None,
    end_tangent: Point | None = None,
) -> tuple[tuple[Point, ...], tuple[float, ...], float] | None:
    """D2 adaptive fallback: worst-k interpolation, then oversampled LS.

    Runs only after the legacy interpolating refit gave up, so every
    edge that already converted keeps its exact geometry.  The
    least-squares arm keeps at least one more sample than control poles
    and stops at the hard ``_SPLINE_MAX_DATA_POINTS`` resource cap.
    """
    cleaned = list(points)
    if len(cleaned) < 4:
        return None
    interpolated = _adaptive_interpolation_refit(
        surface_a,
        surface_b,
        cleaned,
        tolerance,
        start_tangent=start_tangent,
        end_tangent=end_tangent,
    )
    if interpolated is not None:
        return interpolated
    if start_tangent is not None or end_tangent is not None:
        # Also allow unconstrained adaptive interpolation if tangent clamping over-constrained.
        unclamped = _adaptive_interpolation_refit(
            surface_a, surface_b, list(points), tolerance
        )
        if unclamped is not None:
            return unclamped
    if not 4 <= len(cleaned) <= _SPLINE_MAX_DATA_POINTS:
        return None
    parameters = _chord_parameters(cleaned)
    counts = sorted(
        {
            max(4, min(len(cleaned) - 1, count))
            for count in (
                len(cleaned) // 2,
                (3 * len(cleaned)) // 4,
                len(cleaned) - 1,
            )
        }
    )
    for control_count in counts:
        fitted = _least_squares_spline(
            cleaned, control_count, 3, parameters=parameters
        )
        if fitted is None:
            continue
        control, knots, _poles = fitted
        deviations = _spline_segment_deviations(
            control, knots, parameters, surface_a, surface_b
        )
        worst = max((value for _segment, value, _t in deviations), default=0.0)
        if worst <= tolerance:
            return control, knots, worst
    return None


#: Number of consecutive non-improving refinement passes before declaring a stall.
_REFINEMENT_STALL_PASSES = 3
#: Minimum relative improvement per pass to reset the stall counter.
_REFINEMENT_STALL_RATIO = 0.95


def _stored_curve_domain(curve: Any) -> tuple[float, float] | None:
    """Return the usable parameter range ``(t_low, t_high)`` of a stored 3D curve."""
    used = getattr(curve, "used", None)
    if used is not None and len(used) == 2:
        low, high = float(used[0]), float(used[1])
        if math.isfinite(low) and math.isfinite(high) and low < high:
            return low, high
    knots = getattr(curve, "knots", None)
    if knots is not None and len(knots) >= 2:
        low, high = float(knots[0]), float(knots[-1])
        if math.isfinite(low) and math.isfinite(high) and low < high:
            return low, high
    return None


def _stored_curve_bbox_hit(
    curve: Any, points: Sequence[Point], margin: float
) -> bool:
    """Fast control-point bbox reject when ``curve.poles`` is available."""
    poles = getattr(curve, "poles", None) or getattr(curve, "control_points", None)
    if not poles:
        return True
    low = [min(float(p[i]) for p in poles) - margin for i in range(3)]
    high = [max(float(p[i]) for p in poles) + margin for i in range(3)]
    return all(
        low[0] <= p[0] <= high[0]
        and low[1] <= p[1] <= high[1]
        and low[2] <= p[2] <= high[2]
        for p in points
    )


def _nearest_param_on_curve(
    curve: Any,
    target: Point,
    t_low: float,
    t_high: float,
    *,
    samples: int = 32,
) -> tuple[float, float]:
    """Coarse-to-fine nearest parameter on ``curve`` in ``[t_low, t_high]``."""
    evaluate = curve.evaluate
    best_t = t_low
    best_d = math.inf
    step = (t_high - t_low) / samples
    for i in range(samples + 1):
        t = t_low + i * step
        pt = evaluate(t)
        d = _norm(_sub(pt, target))
        if d < best_d:
            best_d = d
            best_t = t
    # Golden-section refinement around the best coarse sample.
    left = max(t_low, best_t - step)
    right = min(t_high, best_t + step)
    phi = 0.5 * (math.sqrt(5.0) - 1.0)
    c = right - phi * (right - left)
    d_pt = left + phi * (right - left)
    fc = _norm(_sub(evaluate(c), target))
    fd = _norm(_sub(evaluate(d_pt), target))
    for _ in range(28):
        if fc < fd:
            right = d_pt
            d_pt = c
            fd = fc
            c = right - phi * (right - left)
            fc = _norm(_sub(evaluate(c), target))
        else:
            left = c
            c = d_pt
            fc = fd
            d_pt = left + phi * (right - left)
            fd = _norm(_sub(evaluate(d_pt), target))
    t_mid = 0.5 * (left + right)
    d_mid = _norm(_sub(evaluate(t_mid), target))
    if d_mid < best_d:
        return t_mid, d_mid
    return best_t, best_d


def _stored_curve_edge(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    chain_points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    stored_curves: Sequence[Any],
    *,
    tolerance: float,
) -> EdgeCurveGeometry | None:
    """Recover a stalled intersection edge by lookup and seeding from ``stored_curves``.

    Every accepted curve is strictly verified against both ``surface_a`` and
    ``surface_b`` within ``tolerance`` at segment quarter-points (fail-closed).
    """
    if not stored_curves:
        return None
    closed = _norm(_sub(v_start, v_end)) <= 1e-9
    check_points = [v_start, *(_point(p) for p in chain_points[1:-1]), v_end]
    endpoint_tol = max(tolerance * 2.0, EDGE_REFIT_TOLERANCE_MM, 1e-3)
    chain_tol = max(
        tolerance * 4.0,
        surface_a.max_mm + surface_b.max_mm + 2e-3,
    )
    bbox_margin = max(chain_tol * 2.0, 1e-2)
    for curve in stored_curves:
        evaluate = getattr(curve, "evaluate", None)
        if evaluate is None:
            continue
        domain = _stored_curve_domain(curve)
        if domain is None:
            continue
        if not _stored_curve_bbox_hit(curve, check_points, bbox_margin):
            continue
        t_low, t_high = domain
        try:
            if closed:
                if _norm(_sub(evaluate(t_low), evaluate(t_high))) > endpoint_tol:
                    continue
                t_start, d_start = _nearest_param_on_curve(
                    curve, v_start, t_low, t_high
                )
                if d_start > endpoint_tol:
                    continue
                t_a, t_b = t_low, t_high
                seg_lo, seg_hi = t_low, t_high
            else:
                t_start, d_start = _nearest_param_on_curve(
                    curve, v_start, t_low, t_high
                )
                if d_start > endpoint_tol:
                    continue
                t_end, d_end = _nearest_param_on_curve(
                    curve, v_end, t_low, t_high
                )
                if d_end > endpoint_tol or abs(t_end - t_start) <= 1e-9:
                    continue
                t_a, t_b = t_start, t_end
                seg_lo, seg_hi = min(t_a, t_b), max(t_a, t_b)
            # Confirm interior chain vertices lie near this curve span.
            interior_ok = True
            interior_ts: list[float] = []
            for pt in check_points[1:-1]:
                t_pt, dist = _nearest_param_on_curve(
                    curve, pt, seg_lo, seg_hi, samples=16
                )
                if dist > chain_tol:
                    interior_ok = False
                    break
                interior_ts.append(t_pt)
            if not interior_ok:
                continue
            # Build seeded sample points along [t_a, t_b] including curve knots.
            knots = getattr(curve, "knots", ())
            interior_knots = [
                float(k) for k in knots if seg_lo + 1e-9 < float(k) < seg_hi - 1e-9
            ]
            n_uniform = max(8, len(check_points) * 2)
            if closed:
                # One vertex closes the edge, so only the chain says which way
                # round it goes; refuse a chain that does not go once around.
                span = t_high - t_low
                walk = [t_start, *interior_ts, t_start]
                turn = sum(math.remainder(b - a, span) for a, b in zip(walk, walk[1:]))
                if abs(abs(turn) - span) > 1e-6 * span:
                    continue
                step = math.copysign(span, turn)
                sample_ts = [
                    t_low + ((t_start - t_low + step * i / n_uniform) % span)
                    for i in range(n_uniform + 1)
                ]
            else:
                sample_ts = [
                    t_a + (t_b - t_a) * i / n_uniform for i in range(n_uniform + 1)
                ]
                if interior_knots:
                    if t_a > t_b:
                        interior_knots.reverse()
                    merged = sorted(
                        set(sample_ts + interior_knots), reverse=(t_a > t_b)
                    )
                    if len(merged) <= _SPLINE_MAX_DATA_POINTS // 2:
                        sample_ts = merged
            seeded: list[Point] = [v_start]
            for t in sample_ts[1:-1]:
                pt = _point(evaluate(t))
                if not all(math.isfinite(c) for c in pt):
                    seeded = []
                    break
                dist_ab = max(
                    _surface_distance(pt, surface_a),
                    _surface_distance(pt, surface_b),
                )
                if dist_ab > 0.5 * tolerance:
                    try:
                        pt = _project_to_intersection(
                            pt,
                            surface_a,
                            surface_b,
                            tolerance_mm=tolerance,
                            seed=pt,
                            trust_radius_mm=max(tolerance * 2.0, 1e-3),
                        )
                    except ExactSolidError:
                        if dist_ab > tolerance:
                            seeded = []
                            break
                if _norm(_sub(pt, seeded[-1])) > 1e-9:
                    seeded.append(pt)
            if not seeded:
                continue
            if _norm(_sub(v_end, seeded[-1])) > 1e-9 or closed:
                seeded.append(v_end)
            if len(seeded) < 4:
                continue
            control, knot_vec = _interpolate_spline(seeded, 3)
            parameters = _chord_parameters(seeded)
            worst = 0.0
            valid = True
            for segment in range(len(seeded) - 1):
                for fraction in (0.25, 0.5, 0.75):
                    parameter = parameters[segment] + fraction * (
                        parameters[segment + 1] - parameters[segment]
                    )
                    sample = _evaluate_spline(control, 3, knot_vec, parameter)
                    for surface in (surface_a, surface_b):
                        worst = max(worst, _surface_distance(sample, surface))
                        if worst > tolerance:
                            valid = False
                            break
                    if not valid:
                        break
                if not valid:
                    break
            if not valid:
                continue
            multiplicities: list[int] = []
            distinct: list[float] = []
            for value in knot_vec:
                if distinct and abs(value - distinct[-1]) <= 1e-12:
                    multiplicities[-1] += 1
                else:
                    distinct.append(value)
                    multiplicities.append(1)
            return EdgeCurveGeometry(
                kind="B_SPLINE",
                start=v_start,
                end=v_end,
                closed=closed,
                same_sense=True,
                control_points=control,
                degree=3,
                knots=tuple(distinct),
                multiplicities=tuple(multiplicities),
                max_deviation_mm=worst,
            )
        except TimeoutError:
            # The runner's per-part cap must end the part, not only this curve.
            raise
        except Exception:  # noqa: BLE001 - candidate curve rejected fail-closed
            continue
    return None


def _interpolating_curve_impl(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    chain_points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    *,
    tolerance: float,
    hold: bool = False,
    start_tangent: Point | None = None,
    end_tangent: Point | None = None,
    stored_curves: Sequence[Any] = (),
) -> EdgeCurveGeometry:
    """One projected-spline attempt at a fixed surface-distance bound.

    With ``hold``, a vertex, or the middle of a chain of two, stays where it is
    when it is on both surfaces.
    """
    closed = _norm(_sub(v_start, v_end)) <= 1e-9
    active_stored = stored_curves if stored_curves else _STORED_CURVES.get()
    initial_cleaned: list[Point] | None = None
    control: tuple[Point, ...] = ()
    knots: tuple[float, ...] = ()
    worst = 0.0
    use_local_subdivision = False
    max_passes = 10
    try:
        projected: list[Point] = []
        previous_raw: Point | None = None
        previous_projected: Point | None = None
        for position, point in enumerate(chain_points):
            raw = _point(point)
            if position == 0:
                projected.append(v_start)
            elif position == len(chain_points) - 1:
                projected.append(v_end)
            elif hold and _is_on_both(raw, surface_a, surface_b, tolerance):
                projected.append(raw)
            else:
                try:
                    projected.append(
                        _project_to_intersection(
                            raw, surface_a, surface_b, tolerance_mm=tolerance
                        )
                    )
                except ExactSolidError:
                    if previous_raw is None or previous_projected is None:
                        raise
                    # Continuation: the corrector starts from the previous
                    # projected point plus the raw chain displacement, so it
                    # stays on the same intersection branch instead of
                    # re-solving from a point that may sit near another one.
                    seed = _add(previous_projected, _sub(raw, previous_raw))
                    trust = max(
                        _norm(_sub(raw, previous_raw)),
                        surface_a.max_mm,
                        surface_b.max_mm,
                    )
                    projected.append(
                        _project_to_intersection(
                            raw,
                            surface_a,
                            surface_b,
                            tolerance_mm=tolerance,
                            seed=seed,
                            trust_radius_mm=trust,
                        )
                    )
            previous_raw = raw
            previous_projected = projected[-1]
        # Collapse consecutive duplicates while preserving the exact endpoints.
        cleaned: list[Point] = [projected[0]]
        for point in projected[1:]:
            if _norm(_sub(point, cleaned[-1])) > 1e-9:
                cleaned.append(point)
            elif point is projected[-1] and closed:
                cleaned.append(point)
        while len(cleaned) < 4:
            left, right = cleaned[0], cleaned[1]
            segment_length = _norm(_sub(right, left))
            raw = _scale(_add(left, right), 0.5)
            if hold and _is_on_both(raw, surface_a, surface_b, tolerance):
                cleaned.insert(1, raw)
                continue
            trust = max(segment_length, surface_a.max_mm, surface_b.max_mm)
            try:
                middle = _project_to_intersection(
                    raw, surface_a, surface_b, tolerance_mm=tolerance
                )
            except ExactSolidError:
                middle = _project_to_intersection(
                    raw,
                    surface_a,
                    surface_b,
                    tolerance_mm=tolerance,
                    trust_radius_mm=trust,
                )
            cleaned.insert(1, middle)
        initial_cleaned = list(cleaned)
        has_tangent_clamp = start_tangent is not None or end_tangent is not None
        max_passes = 10
        parameters: list[float] = []
        prev_worst = math.inf
        prev_flagged = len(cleaned)
        stalled_passes = 0
        for pass_index in range(max_passes):
            parameters = _chord_parameters(cleaned)
            if start_tangent is None and end_tangent is None:
                control, knots = _interpolate_spline(cleaned, 3)
            else:
                control, knots = _interpolate_spline(
                    cleaned,
                    3,
                    start_tangent=start_tangent,
                    end_tangent=end_tangent,
                )
            worst = 0.0
            flagged: list[tuple[int, float, float]] = []
            for segment in range(len(cleaned) - 1):
                segment_worst = 0.0
                start_param = parameters[segment]
                span = parameters[segment + 1] - start_param
                worst_param = start_param + 0.5 * span
                for fraction in (0.25, 0.5, 0.75):
                    parameter = start_param + fraction * span
                    sample = _evaluate_spline(control, 3, knots, parameter)
                    deviation = max(
                        _surface_distance(sample, surface_a),
                        _surface_distance(sample, surface_b),
                    )
                    if deviation > segment_worst:
                        segment_worst = deviation
                        worst_param = parameter
                worst = max(worst, segment_worst)
                if segment_worst > tolerance:
                    flagged.append((segment, segment_worst, worst_param))
            if worst <= tolerance:
                break
            if (
                prev_worst < math.inf
                and worst >= _REFINEMENT_STALL_RATIO * prev_worst
                and len(flagged) >= prev_flagged
            ):
                stalled_passes += 1
            else:
                stalled_passes = 0
            prev_worst = min(prev_worst, worst)
            prev_flagged = min(prev_flagged, len(flagged))
            if stalled_passes >= _REFINEMENT_STALL_PASSES:
                raise ExactSolidError(
                    "edge-spline-exceeded",
                    f"projected B-spline refinement stalled at {worst:.6g} mm "
                    f"after {pass_index + 1} passes",
                )
            remaining = _SPLINE_MAX_DATA_POINTS - len(cleaned)
            if not flagged or remaining <= 0:
                raise ExactSolidError(
                    "edge-spline-exceeded",
                    f"projected B-spline cannot reach {tolerance:g} mm "
                    f"(at least {worst:.6g} mm)",
                )
            budget_constrained = len(flagged) > remaining
            use_local_subdivision = budget_constrained or has_tangent_clamp
            weights = _segment_curvature_weights(cleaned) if use_local_subdivision else None
            if budget_constrained:
                assert weights is not None
                flagged.sort(
                    key=lambda item: item[1] * weights[item[0]], reverse=True
                )
                selected = sorted(flagged[:remaining], key=lambda item: item[0])
            else:
                selected = flagged
            extra_budget = remaining - len(selected)
            insertions: list[tuple[int, Point]] = []
            for segment, segment_worst, worst_param in selected:
                start_param = parameters[segment]
                end_param = parameters[segment + 1]
                segment_length = _norm(
                    _sub(cleaned[segment + 1], cleaned[segment])
                )
                minimum_gap = max(1e-7, 1e-6 * segment_length)
                # Local span subdivision: split high-curvature / high-error spans
                # at two interior points only when budget-constrained or clamped.
                if (
                    use_local_subdivision
                    and weights is not None
                    and extra_budget > 0
                    and weights[segment] > 1.2
                    and segment_worst > 4.0 * tolerance
                ):
                    target_params = [
                        start_param + (end_param - start_param) / 3.0,
                        start_param + 2.0 * (end_param - start_param) / 3.0,
                    ]
                    extra_budget -= 1
                elif use_local_subdivision:
                    target_params = [worst_param]
                else:
                    target_params = [0.5 * (start_param + end_param)]
                local_points: list[Point] = []
                for target_param in target_params:
                    raw = _evaluate_spline(control, 3, knots, target_param)
                    try:
                        refined = _project_to_intersection(
                            raw, surface_a, surface_b, tolerance_mm=tolerance
                        )
                    except ExactSolidError:
                        refined = _project_to_intersection(
                            raw,
                            surface_a,
                            surface_b,
                            tolerance_mm=tolerance,
                            trust_radius_mm=max(
                                segment_length,
                                surface_a.max_mm,
                                surface_b.max_mm,
                            ),
                        )
                    if (
                        _norm(_sub(refined, cleaned[segment])) <= minimum_gap
                        or _norm(_sub(refined, cleaned[segment + 1])) <= minimum_gap
                        or any(
                            _norm(_sub(refined, existing)) <= minimum_gap
                            for existing in local_points
                        )
                    ):
                        continue
                    local_points.append(refined)
                for refined in local_points:
                    insertions.append((segment + 1, refined))
            if not insertions:
                raise ExactSolidError(
                    "edge-spline-exceeded",
                    "projected B-spline refinement stagnated",
                )
            for position, point in reversed(insertions):
                cleaned.insert(position, point)
        else:
            raise ExactSolidError(
                "edge-spline-exceeded",
                "projected B-spline refinement did not converge "
                f"(at least {worst:.6g} mm after {max_passes} passes)",
            )
        if not control:
            raise ExactSolidError(
                "edge-spline-exceeded",
                "no projected B-spline control points",
            )
    except ExactSolidError as error:
        if error.refusal != "edge-spline-exceeded":
            raise
        adaptive = (
            _adaptive_projected_spline(
                surface_a,
                surface_b,
                initial_cleaned,
                tolerance,
                start_tangent=start_tangent,
                end_tangent=end_tangent,
            )
            if initial_cleaned is not None
            else None
        )
        if adaptive is not None:
            control, knots, worst = adaptive
        else:
            if active_stored:
                from_store = _stored_curve_edge(
                    surface_a,
                    surface_b,
                    chain_points,
                    v_start,
                    v_end,
                    active_stored,
                    tolerance=tolerance,
                )
                if from_store is not None:
                    return from_store
            raise
    multiplicities: list[int] = []
    distinct: list[float] = []
    for value in knots:
        if distinct and abs(value - distinct[-1]) <= 1e-12:
            multiplicities[-1] += 1
        else:
            distinct.append(value)
            multiplicities.append(1)
    return EdgeCurveGeometry(
        kind="B_SPLINE",
        start=v_start,
        end=v_end,
        closed=closed,
        same_sense=True,
        control_points=control,
        degree=3,
        knots=tuple(distinct),
        multiplicities=tuple(multiplicities),
        max_deviation_mm=worst,
    )


def _angular_parameter(
    point: Sequence[float],
    center: Sequence[float],
    axis: Sequence[float],
    reference: Sequence[float],
    semi_axis_1: float | None = None,
    semi_axis_2: float | None = None,
) -> float:
    """The conic parameter of ``point`` (circle angle or ellipse anomaly).

    An ellipse point is ``center + a cos(t) reference + b sin(t) second``;
    ``atan2(v, u)`` is the parametric angle only when ``a == b``.  For an
    ellipse the major axis of a near-tangent plane/cylinder can be
    ``10^5`` times the minor axis, so using the raw angle collapses the
    short arc and the whole long way round the ellipse; the eccentric
    anomaly ``atan2(v / b, u / a)`` is the actual curve parameter.
    """
    planar = _sub(point, center)
    second = _cross(axis, reference)
    u = _dot(planar, reference)
    v = _dot(planar, second)
    if (
        semi_axis_1 is not None
        and semi_axis_2 is not None
        and semi_axis_1 > 0.0
        and semi_axis_2 > 0.0
    ):
        return math.atan2(v / semi_axis_2, u / semi_axis_1)
    return math.atan2(v, u)


def _unwrapped_angles(angles: Sequence[float]) -> list[float]:
    """Unwrap a conic-parameter sequence across the ``+/- pi`` branch cut.

    Consecutive differences are taken in ``(-pi, pi]``, so a chain that
    crosses the curve's reference direction keeps its true short span
    instead of wrapping to ``~2 pi`` (which made the emitter take the
    long arc of a near-degenerate ellipse).
    """
    if not angles:
        return []
    unwrapped = [float(angles[0])]
    for angle in angles[1:]:
        delta = math.remainder(float(angle) - unwrapped[-1], 2.0 * math.pi)
        unwrapped.append(unwrapped[-1] + delta)
    return unwrapped


def _arc_sense_and_cover(angles: Sequence[float]) -> bool | None:
    """Return the arc sense covering an open chain, or ``None``.

    ``True`` means increasing conic parameter runs from the first to the
    last point, ``False`` decreasing.  ``None`` means the chain exceeds a
    full turn or its interior leaves the endpoint span: no single conic
    arc represents it, so the caller falls back to the projected spline.
    """
    if len(angles) < 2:
        return True
    unwrapped = _unwrapped_angles(angles)
    span = unwrapped[-1] - unwrapped[0]
    if abs(span) <= 2.0 * math.pi + 1e-6:
        lower = min(0.0, span) - 1e-6
        upper = max(0.0, span) + 1e-6
        if all(lower <= value - unwrapped[0] <= upper for value in unwrapped[1:-1]):
            return span >= 0.0
    return None


def _wrap_angle(value: float) -> float:
    wrapped = math.fmod(value, 2.0 * math.pi)
    if wrapped < 0.0:
        wrapped += 2.0 * math.pi
    return wrapped


def _choose_arc_sense(
    start_angle: float,
    end_angle: float,
    interior: Sequence[float],
) -> bool:
    """True when increasing conic parameter covers the chain interior."""
    span = _wrap_angle(end_angle - start_angle)
    if span <= 1e-12:
        return True
    tolerance = 1e-9
    forward = 0
    backward = 0
    for angle in interior:
        offset = _wrap_angle(angle - start_angle)
        if offset <= span + tolerance:
            forward += 1
        else:
            backward += 1
    return forward >= backward


def _arc_covers(
    start_angle: float,
    end_angle: float,
    interior: Sequence[float],
    same_sense: bool,
) -> bool:
    """Every interior chain point must fall on the selected conic arc."""
    span = (
        _wrap_angle(end_angle - start_angle)
        if same_sense
        else _wrap_angle(start_angle - end_angle)
    )
    tolerance = 1e-6
    for angle in interior:
        offset = (
            _wrap_angle(angle - start_angle)
            if same_sense
            else _wrap_angle(start_angle - angle)
        )
        if offset > span + tolerance:
            return False
    return True


#: A plane/cylinder ellipse wider than this many millimetres is a
#: near-tangent fit artifact, not a usable conic: its centre is far
#: outside the part and a chain vertex can sit millimetres past its
#: tip while remaining inside both surface-fit envelopes.  Such an
#: "ellipse" is the tangent line plus a hairpin of the order of the fit
#: error; the line is the faithful edge.
DEGENERATE_ELLIPSE_MIN_MM = 1.0e3

#: ... and it must also be this much longer than its minor axis.
DEGENERATE_ELLIPSE_RATIO = 1.0e3


def _sampled_line_on_surfaces(
    start: Point,
    end: Point,
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    samples: int = 16,
) -> float:
    """The worst surface distance along the ``start -> end`` chord.

    A curved intersection that is only sampled at two vertices (a
    decoded edge chain) can be impossible to distinguish from a chord;
    this measurement is what makes accepting the chord safe.  The
    caller compares it with the declared fit envelope of the pair.
    """
    chord = _sub(end, start)
    worst = 0.0
    for step in range(samples + 1):
        point = _add(start, _scale(chord, step / samples))
        worst = max(
            worst,
            _surface_distance(point, surface_a),
            _surface_distance(point, surface_b),
        )
    return worst


def _conic_intersection(
    plane: FaceSurface, cylinder: FaceSurface
) -> tuple[str, Point, Point, Point, float, float]:
    """Return ``(kind, center, axis, reference, semi_1, semi_2)``."""
    normal, offset = _plane_equation(plane)
    origin, axis, radius = _cylinder_equation(cylinder)
    cosine = _dot(normal, axis)
    if abs(cosine) < 1e-6:
        return "LINE", origin, axis, _ref_direction(axis), 0.0, 0.0
    denominator = cosine
    distance = (offset - _dot(normal, origin)) / denominator
    center = _add(origin, _scale(axis, distance))
    if abs(cosine) >= 1.0 - 1e-6:
        return "CIRCLE", center, axis, _ref_direction(axis), radius, radius
    major = _unit(_sub(axis, _scale(normal, cosine)))
    if major is None:
        raise ExactSolidError(
            "unsupported-surface",
            "oblique plane/cylinder intersection has no major axis",
        )
    factor = abs(cosine)
    return "ELLIPSE", center, normal, major, radius / factor, radius


def _parallel_cylinder_lines(
    surface_a: FaceSurface, surface_b: FaceSurface
) -> list[tuple[Point, Point]] | None:
    """The exact ``S1 cap S2`` lines of two parallel cylinders.

    Parallel cylinders are translation invariant along their common
    axis, so their intersection is the intersection of two circles in
    the perpendicular plane: zero, one (tangent) or two lines.  A
    Gauss-Newton projection across a *tangent* pair is singular (the
    two surface gradients coincide), which is why the generic spline
    fallback stalls there; the lines are exact and cheap.

    ``None`` means the pair is not parallel, is coaxial, or the circles
    miss each other by more than the declared fit envelope.
    """
    origin_a, axis_a, radius_a = _cylinder_equation(surface_a)
    origin_b, axis_b, radius_b = _cylinder_equation(surface_b)
    if _dot(axis_a, axis_b) < 0.0:
        axis_b = _scale(axis_b, -1.0)
    axis = _unit(_add(axis_a, axis_b))
    if axis is None:
        return None
    if _norm(_sub(axis_b, _scale(axis, _dot(axis, axis_b)))) > 1e-3:
        return None
    delta = _sub(origin_b, origin_a)
    radial = _sub(delta, _scale(axis, _dot(delta, axis)))
    distance = _norm(radial)
    if not math.isfinite(distance) or distance <= 1e-12:
        return None
    normal = _scale(radial, 1.0 / distance)
    second = _cross(axis, normal)
    offset = (
        radius_a * radius_a - radius_b * radius_b + distance * distance
    ) / (2.0 * distance)
    squared = radius_a * radius_a - offset * offset
    allowance = 2.0 * max(surface_a.max_mm, surface_b.max_mm) + 1e-6
    base = _add(origin_a, _scale(normal, offset))
    if squared < 0.0:
        # The fitted cylinders miss each other by ``miss``: the tangent
        # line still lies within that miss of both surfaces.  ``height``
        # itself is ``sqrt(2 R miss)`` (millimetres for a micron miss),
        # so the gap, not the height, decides whether this is a fit
        # artifact of a CAD tangency.
        miss = min(
            abs(distance - (radius_a + radius_b)),
            abs(distance - abs(radius_a - radius_b)),
        )
        if miss > allowance:
            return None
        # The contact point is on the near side for external tangency
        # and on the far side when the other cylinder is the larger
        # (internally tangent) one; pick it by the measured residual to
        # the second surface instead of assuming a side.
        contact = min(
            (
                _add(origin_a, _scale(normal, sign * radius_a))
                for sign in (1.0, -1.0)
            ),
            key=lambda point: abs(
                _norm(_radial_vector(point, origin_b, axis_b)) - radius_b
            ),
        )
        return [(contact, axis)]
    height = math.sqrt(squared)
    if height <= 1e-12:
        return [(base, axis)]
    return [
        (_add(base, _scale(second, height)), axis),
        (_sub(base, _scale(second, height)), axis),
    ]


def _verify_conic(
    points: Sequence[Point],
    kind: str,
    center: Point,
    axis: Point,
    reference: Point,
    semi_1: float,
    semi_2: float,
    tolerance: float,
) -> bool:
    second = _cross(axis, reference)
    for point in points:
        planar = _sub(point, center)
        axial = _dot(planar, axis)
        if abs(axial) > tolerance:
            return False
        u = _dot(planar, reference)
        v = _dot(planar, second)
        if kind == "CIRCLE":
            if abs(math.hypot(u, v) - semi_1) > tolerance:
                return False
        else:
            value = (u / semi_1) ** 2 + (v / semi_2) ** 2
            if abs(value - 1.0) > max(1e-9, tolerance / min(semi_1, semi_2)):
                return False
    return True


def _axisymmetric_equation(
    surface: FaceSurface,
) -> tuple[Point, Point, float, float]:
    """``(origin, axis, radius, semi_angle)``; a cylinder has angle 0."""
    if surface.entity == "CONICAL_SURFACE":
        origin, axis, radius, semi_angle = _cone_equation(surface)
        return origin, axis, radius, semi_angle
    origin, axis, radius = _cylinder_equation(surface)
    return origin, axis, radius, 0.0


def _coaxial_cone_geometry(
    surface_a: FaceSurface, surface_b: FaceSurface
) -> tuple | None:
    """The single circle of two coaxial cones/cylinders, or ``None``.

    In the common meridian frame both surfaces are ``rho = intercept +
    slope * h`` (a cylinder is slope 0); a cone/cone or cone/cylinder
    pair with different slopes meets at exactly one height, hence one
    circle.  Equal slopes mean the surfaces are parallel in ``(h, rho)``
    and the intersection is empty or coincident (not an edge).
    """
    origin_a, axis_a, radius_a, semi_a = _axisymmetric_equation(surface_a)
    origin_b, axis_b, radius_b, semi_b = _axisymmetric_equation(surface_b)
    if abs(_dot(axis_a, axis_b)) < 1.0 - 1e-6:
        return None
    delta = _sub(origin_b, origin_a)
    perpendicular = _sub(delta, _scale(axis_a, _dot(delta, axis_a)))
    if _norm(perpendicular) > 1e-3:
        return None
    if surface_a.entity == surface_b.entity == "CYLINDRICAL_SURFACE":
        return None
    slopes: list[float] = []
    intercepts: list[float] = []
    for origin, axis, radius, semi_angle in (
        (origin_a, axis_a, radius_a, semi_a),
        (origin_b, axis_b, radius_b, semi_b),
    ):
        sign = 1.0 if _dot(axis, axis_a) >= 0.0 else -1.0
        # ``shift`` is measured along this surface's own signed axis, so
        # it already carries the direction: ``radius + shift * tangent``
        # is the intercept of ``rho(h_a)`` in the ``origin_a`` frame.
        # Applying ``sign`` again mirrors opposite-facing cones.
        shift = _dot(_sub(origin_a, origin), axis)
        tangent = math.tan(semi_angle)
        slopes.append(sign * tangent)
        intercepts.append(radius + shift * tangent)
    if abs(slopes[0] - slopes[1]) <= 1e-12:
        return None
    height = (intercepts[1] - intercepts[0]) / (slopes[0] - slopes[1])
    circle_radius = intercepts[0] + slopes[0] * height
    if not math.isfinite(circle_radius) or circle_radius < 1e-9:
        return None
    center = _add(origin_a, _scale(axis_a, height))
    return (
        "CIRCLE",
        center,
        axis_a,
        _ref_direction(axis_a),
        circle_radius,
        circle_radius,
        (),
    )


def _plane_cone_geometry(plane: FaceSurface, cone: FaceSurface) -> tuple | None:
    """Line/circle/ellipse of a plane/cone intersection, or ``None``.

    A plane through the apex gives up to two generatrix lines; an oblique
    plane gives an ellipse only when it does not cut the second nappe.
    Parabola and hyperbola return ``None`` so the caller uses the
    fit-aware projected B-spline.
    """
    normal, offset = _plane_equation(plane)
    origin, axis, radius, semi_angle = _cone_equation(cone)
    cosine = math.cos(semi_angle)
    sine = math.sin(semi_angle)
    tangent = math.tan(semi_angle)
    apex = _sub(origin, _scale(axis, radius / tangent))
    plane_normal_dot = _dot(normal, axis)
    in_plane_normal = math.sqrt(max(0.0, 1.0 - plane_normal_dot * plane_normal_dot))
    apex_offset = offset - _dot(normal, apex)
    if abs(apex_offset) <= 1e-9:
        if in_plane_normal <= 1e-12:
            return None
        radial_normal = _sub(normal, _scale(axis, plane_normal_dot))
        radial_dir = _unit(radial_normal)
        second_dir = _unit(_cross(axis, normal))
        if radial_dir is None or second_dir is None:
            return None
        value = -plane_normal_dot * cosine / (sine * in_plane_normal)
        if abs(value) > 1.0 + 1e-12:
            return None
        value = max(-1.0, min(1.0, value))
        root = math.sqrt(max(0.0, 1.0 - value * value))
        directions: list[Point] = []
        for sign in (1.0, -1.0):
            radial = _add(
                _scale(radial_dir, value), _scale(second_dir, sign * root)
            )
            generator = _add(_scale(axis, cosine), _scale(radial, sine))
            unit = _unit(generator)
            if unit is not None:
                directions.append(unit)
        if not directions:
            return None
        return ("LINE", apex, None, None, 0.0, 0.0, tuple(directions))
    if abs(plane_normal_dot) > 1.0 - 1e-6:
        height = apex_offset / plane_normal_dot
        if height < -1e-9:
            return None
        circle_radius = max(0.0, height * tangent)
        center = _add(apex, _scale(axis, height))
        return (
            "CIRCLE",
            center,
            axis,
            _ref_direction(axis),
            circle_radius,
            circle_radius,
            (),
        )
    discriminant = plane_normal_dot * plane_normal_dot - sine * sine
    if (
        abs(plane_normal_dot) > sine + 1e-4
        and discriminant > 1e-12
        and apex_offset * plane_normal_dot > 0.0
    ):
        if in_plane_normal <= 1e-12:
            return None
        in_plane_axis = _unit(_sub(axis, _scale(normal, plane_normal_dot)))
        if in_plane_axis is None:
            return None
        center_offset = (
            apex_offset * plane_normal_dot * in_plane_normal / discriminant
        )
        center = _add(
            _add(apex, _scale(normal, apex_offset)),
            _scale(in_plane_axis, center_offset),
        )
        major = abs(apex_offset) * sine * cosine / discriminant
        minor = abs(apex_offset) * sine / math.sqrt(discriminant)
        major_dir = in_plane_axis
        if major < minor:
            major, minor = minor, major
            alternate = _unit(_cross(normal, in_plane_axis))
            if alternate is not None:
                major_dir = alternate
        return ("ELLIPSE", center, normal, major_dir, major, minor, ())
    return None


def _analytic_cone_edge(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    closed: bool,
) -> EdgeCurveGeometry | None:
    """The analytic line/circle/ellipse of a cone pair, or ``None``.

    Plane/cone has the closed line/circle/ellipse branches; coaxial
    cone/cylinder and cone/cone pairs meet in one circle; every other
    pair stays on the fit-aware projected-B-spline path.
    """
    entities = {surface_a.entity, surface_b.entity}
    if entities == {"PLANE", "CONICAL_SURFACE"}:
        plane, cone = (
            (surface_a, surface_b)
            if surface_a.entity == "PLANE"
            else (surface_b, surface_a)
        )
        geometry = _plane_cone_geometry(plane, cone)
    elif "CONICAL_SURFACE" in entities and entities <= {
        "CONICAL_SURFACE",
        "CYLINDRICAL_SURFACE",
    }:
        geometry = _coaxial_cone_geometry(surface_a, surface_b)
    else:
        return None
    if geometry is None:
        return None
    tolerance = max(
        ANALYTIC_EDGE_TOLERANCE_MM,
        surface_a.max_mm + surface_b.max_mm + EDGE_REFIT_TOLERANCE_MM,
    )
    kind, center, axis, reference, semi_1, semi_2, directions = geometry
    if kind == "LINE":
        if closed:
            return None
        best: tuple[float, Point] | None = None
        for direction in directions:
            worst = 0.0
            for point in points:
                offset = _sub(point, center)
                perpendicular = _sub(
                    offset, _scale(direction, _dot(offset, direction))
                )
                worst = max(worst, _norm(perpendicular))
            if worst <= tolerance and (
                best is None or worst < best[0]
            ):
                best = (worst, direction)
        if best is None:
            return None
        chord = _unit(_sub(v_end, v_start))
        if chord is None:
            return None
        return EdgeCurveGeometry(
            kind="LINE",
            start=v_start,
            end=v_end,
            closed=False,
            direction=chord,
        )
    if axis is None or reference is None or semi_1 <= 0.0 or semi_2 <= 0.0:
        return None
    if not _verify_conic(
        points,
        kind,
        center,
        axis,
        reference,
        semi_1,
        semi_2,
        tolerance,
    ):
        return None
    same_sense = True
    if not closed:
        ellipse = kind == "ELLIPSE"
        angles = [
            _angular_parameter(
                point,
                center,
                axis,
                reference,
                semi_1 if ellipse else None,
                semi_2 if ellipse else None,
            )
            for point in points
        ]
        covered = _arc_sense_and_cover(angles)
        if covered is None:
            return None
        same_sense = covered
    return EdgeCurveGeometry(
        kind=kind,
        start=v_start,
        end=v_end,
        closed=closed,
        same_sense=same_sense,
        center=center,
        axis=axis,
        reference=reference,
        semi_axis_1=semi_1,
        semi_axis_2=semi_2,
    )


def _periodic_analytic_edge(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    closed: bool,
) -> EdgeCurveGeometry | None:
    """Analytic line/circle/ellipse for a sphere or torus pair.

    Reuses the dyn-10 :func:`intersect_analytic_pair` branches
    (plane/sphere, plane/torus and the coaxial quadrics) and verifies
    every mesh chain vertex against the emitted conic.  A Villarceau
    plane cut or any other quartic intersection is left to the
    fit-aware projected B-spline fallback, never approximated by an
    unrelated analytic curve.
    """
    if not (
        {"SPHERICAL_SURFACE", "TOROIDAL_SURFACE"}
        & {surface_a.entity, surface_b.entity}
    ):
        return None
    tolerance = max(
        ANALYTIC_EDGE_TOLERANCE_MM,
        surface_a.max_mm + surface_b.max_mm + EDGE_REFIT_TOLERANCE_MM,
    )
    try:
        curve = _intersect_analytic_pair(
            surface_a,
            surface_b,
            points,
            tol_mm=tolerance,
            bspline_tol_mm=SPLINE_SURFACE_TOLERANCE_MM,
        )
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if curve is None or curve.entity not in {"LINE", "CIRCLE", "ELLIPSE"}:
        return None
    if curve.entity == "LINE":
        origin = tuple(float(value) for value in curve.params["origin"])
        direction = _unit(
            tuple(float(value) for value in curve.params["direction"])
        )
        if direction is None or closed:
            return None
        for point in points:
            offset = _sub(point, origin)
            perpendicular = _sub(
                offset, _scale(direction, _dot(offset, direction))
            )
            if _norm(perpendicular) > tolerance:
                return None
        chord = _unit(_sub(v_end, v_start))
        if chord is None:
            return None
        return EdgeCurveGeometry(
            kind="LINE",
            start=v_start,
            end=v_end,
            closed=False,
            direction=chord,
        )
    center = tuple(float(value) for value in curve.params["center"])
    axis = _unit(tuple(float(value) for value in curve.params["axis"]))
    if axis is None:
        return None
    if curve.entity == "CIRCLE":
        reference = _ref_direction(axis)
        semi_1 = semi_2 = float(curve.params["radius"])
    else:
        reference = _unit(
            tuple(float(value) for value in curve.params["major_dir"])
        )
        if reference is None:
            return None
        semi_1 = float(curve.params["major_radius"])
        semi_2 = float(curve.params["minor_radius"])
    if semi_1 <= 0.0 or semi_2 <= 0.0:
        return None
    if not _verify_conic(
        points,
        curve.entity,
        center,
        axis,
        reference,
        semi_1,
        semi_2,
        tolerance,
    ):
        return None
    same_sense = True
    if not closed:
        ellipse = curve.entity == "ELLIPSE"
        angles = [
            _angular_parameter(
                point,
                center,
                axis,
                reference,
                semi_1 if ellipse else None,
                semi_2 if ellipse else None,
            )
            for point in points
        ]
        covered = _arc_sense_and_cover(angles)
        if covered is None:
            return None
        same_sense = covered
    return EdgeCurveGeometry(
        kind=curve.entity,
        start=v_start,
        end=v_end,
        closed=closed,
        same_sense=same_sense,
        center=center,
        axis=axis,
        reference=reference,
        semi_axis_1=semi_1,
        semi_axis_2=semi_2,
    )


def _with_closed_conic_sense(
    curve: EdgeCurveGeometry, points: Sequence[Point]
) -> EdgeCurveGeometry:
    """Give a full circle or ellipse the direction in which its chain runs.

    The start and the end of a closed edge are one vertex, so the vertices
    do not say which way round it goes.  Where such an edge is a whole wire,
    OCCT turns the wire itself.  In a wire with other edges it cannot, and it
    turns the arcs instead: the face then covers the wrong side of them.
    """
    if not curve.closed or curve.kind not in {"CIRCLE", "ELLIPSE"}:
        return curve
    if curve.center is None or curve.axis is None or curve.reference is None:
        return curve
    ellipse = curve.kind == "ELLIPSE"
    angles = [
        _angular_parameter(
            point,
            curve.center,
            curve.axis,
            curve.reference,
            curve.semi_axis_1 if ellipse else None,
            curve.semi_axis_2 if ellipse else None,
        )
        for point in points
    ]
    unwrapped = _unwrapped_angles(angles)
    turn = unwrapped[-1] - unwrapped[0] if len(unwrapped) >= 4 else 0.0
    if abs(abs(turn) - 2.0 * math.pi) > 1e-3:
        # The points do not go once around: they do not say the direction.
        return curve
    return dataclasses.replace(curve, same_sense=turn > 0.0)


def _build_edge_curve(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    chain_points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    store_circles: Sequence[tuple[Sequence[float], float]] = (),
    *,
    adjacent_start_tangents: Sequence[Point] = (),
    adjacent_end_tangents: Sequence[Point] = (),
) -> EdgeCurveGeometry:
    """Build one edge curve, falling back to a decoded store circle.

    The surface-intersection ladder of :func:`_build_edge_curve_ladder`
    runs first and unchanged.  Only when it refuses with
    ``edge-spline-exceeded`` are the part's decoded store circles
    (``(center, radius)`` pairs of the ``33 37``/``33 33`` records, N-448)
    tried as the edge geometry (:func:`_store_circle_edge`); with no
    verified circle the original refusal is raised again.  An edge the
    ladder already builds therefore keeps its exact geometry.
    """
    try:
        return _with_closed_conic_sense(
            _build_edge_curve_ladder(
                surface_a,
                surface_b,
                chain_points,
                v_start,
                v_end,
                adjacent_start_tangents=adjacent_start_tangents,
                adjacent_end_tangents=adjacent_end_tangents,
            ),
            chain_points,
        )
    except ExactSolidError as error:
        if error.refusal != "edge-spline-exceeded":
            raise
        curve = _parameter_line_edge(
            surface_a, surface_b, chain_points, v_start, v_end
        )
        if curve is None and store_circles:
            curve = _store_circle_edge(
                surface_a, surface_b, chain_points, v_start, v_end, store_circles
            )
        if curve is None:
            raise
        return curve


def _is_extrusion(surface: FaceSurface) -> bool:
    """Whether a patch is one curve moved along a straight line."""
    params = surface.params
    if params.get("u_degree") != 1 or len(params["control_points"]) != 2:
        return False
    low, high = params["control_points"]
    move = _sub(high[0], low[0])
    return all(_norm(_sub(_sub(b, a), move)) <= 1e-9 for a, b in zip(low, high))


def _parameter_lines(params: dict, point: Point) -> Iterator[dict]:
    """The two parameter lines of a B-spline patch through ``point``.

    A line of constant ``u`` is the B-spline of the control rows weighted
    by the basis values at that ``u``; a border is the case where only one
    row counts, and a point within 1e-5 of the range of it is on it, because the
    search stops that near.  A rational patch, such as half a tube, has lines whose
    weights are all equal; those are plain B-splines.  The others keep their
    ``weights``: across a tube or a fillet they are arcs.
    """
    grid = params["control_points"]
    weights = params.get("weights") or [[1.0] * len(row) for row in grid]
    u, v = _spline_surface_nearest(params, point, span_seeds=True)[:2]
    lanes = (
        ("u", u, "v", grid, weights),
        ("v", v, "u", tuple(zip(*grid)), tuple(zip(*weights))),
    )
    for fixed, value, free, rows, row_weights in lanes:
        order = params[f"{free}_degree"] + 1
        ends = params[f"{free}_multiplicities"]
        if ends[0] != order or ends[-1] != order:
            continue
        degree = params[f"{fixed}_degree"]
        knots = expand_knots(params[f"{fixed}_knots"], params[f"{fixed}_multiplicities"])
        for end in (knots[degree], knots[-degree - 1]):
            if abs(value - end) <= 1e-5 * (knots[-degree - 1] - knots[degree]):
                value = end
        span = find_span(len(rows), degree, value, knots)
        start, values = basis(span, value, degree, knots)
        used = range(start, span + 1)
        line_weights = [
            sum(part * row_weights[row][column] for part, row in zip(values, used))
            for column in range(len(rows[0]))
        ]
        plain = max(line_weights) - min(line_weights) <= 1e-12 * max(line_weights)
        yield {
            "weights": None if plain else line_weights,
            "degree": order - 1,
            "knots": expand_knots(params[f"{free}_knots"], ends),
            "control_points": [
                tuple(
                    sum(
                        part * row_weights[row][column] * rows[row][column][axis]
                        for part, row in zip(values, used)
                    )
                    / line_weights[column]
                    for axis in range(3)
                )
                for column in range(len(rows[0]))
            ],
        }


def _line_circle(line: dict) -> tuple[Point, Point] | None:
    """Centre and axis of a rational parameter line that is an arc, or ``None``."""
    degree, knots = line["degree"], line["knots"]
    weights = line["weights"]
    scaled = [_scale(p, w) for p, w in zip(line["control_points"], weights)]
    denominator = [(w, 0.0, 0.0) for w in weights]
    points = []
    for step in range(9):
        value = knots[0] + (knots[-1] - knots[0]) * step / 9.0
        weight = _evaluate_spline(denominator, degree, knots, value)[0]
        points.append(
            _scale(_evaluate_spline(scaled, degree, knots, value), 1.0 / weight)
        )
    first = _sub(points[3], points[0])
    second = _sub(points[6], points[0])
    normal = _cross(first, second)
    squared = _dot(normal, normal)
    axis = _unit(normal)
    if axis is None or squared <= 0.0:
        return None
    center = _add(
        points[0],
        _scale(
            _add(
                _scale(_cross(second, normal), _dot(first, first)),
                _scale(_cross(normal, first), _dot(second, second)),
            ),
            0.5 / squared,
        ),
    )
    radius = _norm(_sub(points[0], center))
    if any(
        _conic_endpoint_gap_circle(center, axis, radius, point) > 1e-9 * max(1.0, radius)
        for point in points
    ):
        return None
    return center, axis


def _insert_knot(
    control: list[Point], degree: int, knots: list[float], value: float
) -> tuple[list[Point], list[float]]:
    """Boehm knot insertion: one more knot, the same curve."""
    span = find_span(len(control), degree, value, knots)
    points = control[: span - degree + 1]
    for index in range(span - degree + 1, span + 1):
        width = knots[index + degree] - knots[index]
        ratio = (value - knots[index]) / width if width > 0.0 else 0.0
        points.append(
            _add(_scale(control[index - 1], 1.0 - ratio), _scale(control[index], ratio))
        )
    points.extend(control[span:])
    return points, [*knots[: span + 1], value, *knots[span + 1 :]]


def _trimmed_line(
    line: dict, low: float, high: float
) -> tuple[list[Point], list[float]]:
    """The part of a clamped curve between two parameters, clamped again."""
    degree = line["degree"]
    control, knots = list(line["control_points"]), list(line["knots"])
    for value in (low, high):
        if value in (knots[0], knots[-1]):
            continue
        while knots.count(value) < degree:
            control, knots = _insert_knot(control, degree, knots, value)
    first = 0 if low == knots[0] else knots.index(low) - 1
    last = (
        len(control)
        if high == knots[-1]
        else len(knots) - 1 - knots[::-1].index(high) - degree + 1
    )
    control = control[first:last]
    inner = [value for value in knots if low < value < high]
    return control, [low] * (degree + 1) + inner + [high] * (degree + 1)


def _line_parameter(line: dict, point: Point) -> tuple[float, float]:
    """The nearest parameter of a parameter line and its distance."""
    degree, knots = line["degree"], line["knots"]
    control = line["control_points"]

    def distance(value: float) -> float:
        return _norm(_sub(_evaluate_spline(control, degree, knots, value), point))

    spans = sorted(set(knots))
    grid = [
        low + (high - low) * step / LINE_SCAN_STEPS
        for low, high in itertools.pairwise(spans)
        for step in range(LINE_SCAN_STEPS)
    ] + [spans[-1]]
    best = min(range(len(grid)), key=lambda index: distance(grid[index]))
    low, high = grid[max(best - 1, 0)], grid[min(best + 1, len(grid) - 1)]
    ratio = 0.5 * (math.sqrt(5.0) - 1.0)
    for _ in range(80):
        if high - low <= 1e-12 * max(1.0, abs(low), abs(high)):
            break
        left, right = high - ratio * (high - low), low + ratio * (high - low)
        if distance(left) <= distance(right):
            high = right
        else:
            low = left
    value = min((grid[best], low, high, 0.5 * (low + high)), key=distance)
    # A vertex on a knot takes the knot itself, not a value beside it.
    knot = min(spans, key=lambda item: abs(item - value))
    if abs(knot - value) <= 1e-9 * (spans[-1] - spans[0]):
        value = knot
    return value, distance(value)


#: Scan steps per knot span when a chain vertex is placed on a parameter line.
LINE_SCAN_STEPS = 4


def _parameter_line_edge(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    chain_points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    tolerance: float | None = None,
    circles_only: bool = False,
) -> EdgeCurveGeometry | None:
    """The edge read from a parameter line of a B-spline patch, or ``None``.

    Two patches that continue each other smoothly, or two faces cut from
    one patch, are tangent along the edge, so ``S1 cap S2`` has no stable
    solution there and the projected spline drifts away.  Such an edge is
    a line of constant ``u`` or ``v``, often the border, and its B-spline
    comes from the control points: no intersection is needed.

    A line is accepted only when every chain vertex is on it, in order,
    and samples between the vertices are on both surfaces, all within
    ``tolerance``: by default the relaxed bound that the projected spline
    already has for this pair.
    """
    closed = _norm(_sub(v_start, v_end)) <= 1e-9
    if tolerance is None:
        tolerance = _relaxed_spline_tolerance(
            surface_a,
            surface_b,
            _spline_surface_tolerance(surface_a, surface_b, (v_start, v_end)),
        )
    points = [v_start, *(_point(point) for point in chain_points[1:-1]), v_end]
    for surface, other in ((surface_a, surface_b), (surface_b, surface_a)):
        if surface.entity != "B_SPLINE_SURFACE_WITH_KNOTS":
            continue
        for line in _parameter_lines(surface.params, points[len(points) // 2]):
            if line["weights"] is not None:
                circle = _line_circle(line)
                curve = circle and _anchored_store_circle(
                    surface_a, surface_b, points, v_start, v_end, closed,
                    *circle, tolerance,
                )
            elif closed or circles_only:
                continue
            else:
                curve = _line_curve(line, other, points, tolerance)
            if curve is not None:
                return curve
    return None


def _seed_on_surfaces(
    surfaces: Sequence[FaceSurface], seed: Point, residual_limit: float
) -> bool:
    """Whether a refused corner is on its surfaces after all (#1206).

    The refit measures with the coarse scan.  When that scan ends on the
    far side of a tube, the residual of a corner of the file is the
    diameter and the refit moves the corner across.  A refused corner is
    therefore measured again with :func:`_reseeded_distance`, against the
    same limit, and stays where the file has it when it passes.
    """
    return all(
        min(
            abs(_signed_distance_gradient(surface, seed)[0]),
            _reseeded_distance(seed, surface),
        )
        <= residual_limit
        for surface in surfaces
    )


def _reseeded_distance(point: Point, surface: FaceSurface) -> float:
    """Distance to a patch from one seed per knot span (N-476).

    On a long tube the coarse scan can end on the far side and report the
    diameter.  Any point of the patch bounds the distance from above, so
    the smaller of the two readings is the better one.
    """
    if surface.entity != "B_SPLINE_SURFACE_WITH_KNOTS":
        return math.inf
    return _spline_surface_nearest(surface.params, point, span_seeds=True)[3]


def _ring_parameters(
    line: dict, points: Sequence[Point], parameters: list[float], tolerance: float
) -> list[float] | None:
    """The parameters of a chain on a line that closes, or ``None``.

    The seam has two parameters, and the nearest one is a matter of rounding.
    An end on the seam takes the one that leaves every step of the chain at
    no more than half of the ring: a step the long way round is not the edge.
    """
    knots, control = line["knots"], line["control_points"]
    spans = sorted(set(knots))
    stops = [
        low + (high - low) * step / RING_LENGTH_STEPS
        for low, high in itertools.pairwise(spans)
        for step in range(RING_LENGTH_STEPS)
    ] + [spans[-1]]
    samples = [_evaluate_spline(control, line["degree"], knots, stop) for stop in stops]
    lengths = [0.0]
    for before, after in itertools.pairwise(samples):
        lengths.append(lengths[-1] + _norm(_sub(after, before)))

    def length(value: float) -> float:
        index = min(max(bisect.bisect_right(stops, value), 1), len(stops) - 1)
        low, high = stops[index - 1], stops[index]
        share = (value - low) / (high - low)
        return lengths[index - 1] + share * (lengths[index] - lengths[index - 1])

    def choices(point: Point, value: float) -> tuple[float, ...]:
        on_seam = _norm(_sub(point, control[0])) <= tolerance
        return (knots[0], knots[-1]) if on_seam else (value,)

    for first in choices(points[0], parameters[0]):
        for last in choices(points[-1], parameters[-1]):
            chain = [first, *parameters[1:-1], last]
            along = [length(value) for value in chain]
            steps = [after - before for before, after in itertools.pairwise(along)]
            if (min(steps) > 0.0 or max(steps) < 0.0) and (
                max(map(abs, steps)) <= 0.5 * lengths[-1]
            ):
                return chain
    return None


#: Chords per knot span when the length along a closed line is measured.
RING_LENGTH_STEPS = 16


def _line_curve(
    line: dict,
    other: FaceSurface,
    points: Sequence[Point],
    tolerance: float,
) -> EdgeCurveGeometry | None:
    """The part of a parameter line between two vertices, on the ``other`` face.

    The line is on its own patch by construction.  To measure that again is
    slow, and it is wrong beside a border that is one point: there the search
    for the nearest parameters stops early.
    """
    parameters: list[float] = []
    for point in points:
        value, distance = _line_parameter(line, point)
        if distance > tolerance:
            return None
        parameters.append(value)
    if _norm(_sub(line["control_points"][0], line["control_points"][-1])) <= tolerance:
        parameters = _ring_parameters(line, points, parameters, tolerance)
        if parameters is None:
            return None
    if parameters[0] > parameters[-1]:
        # The curve runs from start to end, so the line turns around.
        total = line["knots"][0] + line["knots"][-1]
        line = {
            "degree": line["degree"],
            "knots": [total - value for value in reversed(line["knots"])],
            "control_points": line["control_points"][::-1],
        }
        parameters = [total - value for value in parameters]
    if any(after <= before for before, after in itertools.pairwise(parameters)):
        return None
    degree = line["degree"]
    control, knots = _trimmed_line(line, parameters[0], parameters[-1])
    # The edge must end on its two vertices, which are within the bound.
    control[0], control[-1] = points[0], points[-1]
    worst = 0.0
    stops = sorted({*parameters, *knots})
    for low, high in itertools.pairwise(stops):
        for fraction in (0.25, 0.5, 0.75, 1.0):
            sample = _evaluate_spline(
                control, degree, knots, low + fraction * (high - low)
            )
            distance = _surface_distance(sample, other)
            if distance > tolerance:
                distance = _reseeded_distance(sample, other)
            worst = max(worst, distance)
            if not worst <= tolerance:
                return None
    distinct = sorted(set(knots))
    return EdgeCurveGeometry(
        kind="B_SPLINE",
        start=points[0],
        end=points[-1],
        closed=False,
        same_sense=True,
        control_points=tuple(control),
        degree=degree,
        knots=tuple(distinct),
        multiplicities=tuple(knots.count(value) for value in distinct),
        max_deviation_mm=worst,
    )


#: Samples per edge used to check that a store-circle arc stays on both
#: incident surfaces (the arc is checked, not only the chain vertices).
STORE_CIRCLE_ARC_SAMPLES = 16

#: A store circle is a candidate only when every chain vertex is this
#: close to its sphere ``|p - c| = r`` before any refinement (the decoded
#: records are f32; the refined circle is then checked at the analytic
#: edge tolerance of the pair).
STORE_CIRCLE_MATCH_MM = 1.0e-3


def _store_circle_normals(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    center: Point,
    points: Sequence[Point],
) -> list[Point]:
    """Candidate circle normals, in a fixed order.

    A plane's normal and a cylinder's or cone's axis first (the circle
    of a planar or coaxial edge is perpendicular to them), then the
    normal of the plane through the circle centre and the two chain
    points that span it best.
    """
    normals: list[Point] = []
    for surface in (surface_a, surface_b):
        try:
            if surface.entity == "PLANE":
                normals.append(_plane_equation(surface)[0])
            elif surface.entity in {"CYLINDRICAL_SURFACE", "CONICAL_SURFACE"}:
                normals.append(_axisymmetric_equation(surface)[1])
        except ExactSolidError:
            continue
    best: tuple[float, Point] | None = None
    for i in range(len(points)):
        for j in range(i + 1, len(points)):
            cross = _cross(_sub(points[i], center), _sub(points[j], center))
            length = _norm(cross)
            if best is None or length > best[0]:
                best = (length, cross)
    if best is not None and best[0] > 1e-12:
        unit = _unit(best[1])
        if unit is not None:
            normals.append(unit)
    return normals


def _store_circle_edge(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    chain_points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    store_circles: Sequence[tuple[Sequence[float], float]],
) -> EdgeCurveGeometry | None:
    """A ``CIRCLE`` edge from a decoded store circle, or ``None``.

    A store circle (centre, radius) is a candidate when every chain
    vertex lies within :data:`STORE_CIRCLE_MATCH_MM` of its sphere.  For
    each candidate normal the circle is re-anchored exactly on the edge:
    the centre moves along the normal into the plane of ``v_start`` and
    then, for an open edge, onto the in-plane bisector of the two
    vertices, so both ``VERTEX_POINT``s sit on the emitted conic (the
    :data:`ANALYTIC_EDGE_ANCHOR_TOLERANCE_MM` law).  The circle is
    accepted only when every chain vertex is on it within the pair's
    analytic tolerance, the vertices cover one arc, and
    :data:`STORE_CIRCLE_ARC_SAMPLES` samples of that arc lie on both
    surfaces within the same tolerance.  Candidates are tried by
    increasing sphere deviation, then store order; the first that passes
    wins.
    """
    points = tuple(_point(point) for point in chain_points)
    if len(points) < 2:
        return None
    closed = _norm(_sub(v_start, v_end)) <= 1e-9
    if closed and len(points) < 3:
        return None
    tolerance = max(
        ANALYTIC_EDGE_TOLERANCE_MM,
        surface_a.max_mm + surface_b.max_mm + EDGE_REFIT_TOLERANCE_MM,
    )
    ranked: list[tuple[float, int, Point, float]] = []
    for order, (center_value, radius_value) in enumerate(store_circles):
        center = _point(center_value)
        radius = abs(float(radius_value))
        if not radius > 0.0 or not math.isfinite(radius):
            continue
        deviation = max(abs(_norm(_sub(point, center)) - radius) for point in points)
        if deviation <= STORE_CIRCLE_MATCH_MM:
            ranked.append((deviation, order, center, radius))
    ranked.sort(key=lambda item: (item[0], item[1]))
    for _deviation, _order, store_center, _radius in ranked:
        for normal in _store_circle_normals(surface_a, surface_b, store_center, points):
            curve = _anchored_store_circle(
                surface_a,
                surface_b,
                points,
                v_start,
                v_end,
                closed,
                store_center,
                normal,
                tolerance,
            )
            if curve is not None:
                return curve
    return None


def _anchored_store_circle(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    closed: bool,
    store_center: Point,
    normal: Point,
    tolerance: float,
) -> EdgeCurveGeometry | None:
    center = _add(store_center, _scale(normal, _dot(_sub(v_start, store_center), normal)))
    if abs(_dot(_sub(v_end, center), normal)) > ANALYTIC_EDGE_ANCHOR_TOLERANCE_MM:
        return None
    if not closed:
        chord = _sub(v_end, v_start)
        bisector = _unit(_cross(normal, chord))
        if bisector is None:
            return None
        midpoint = _scale(_add(v_start, v_end), 0.5)
        center = _add(midpoint, _scale(bisector, _dot(_sub(center, midpoint), bisector)))
    radius = _norm(_sub(v_start, center))
    if not radius > 0.0:
        return None
    reference = _unit(_sub(v_start, center))
    if reference is None:
        return None
    if _conic_endpoint_gap_circle(center, normal, radius, v_end) > (
        ANALYTIC_EDGE_ANCHOR_TOLERANCE_MM
    ):
        return None
    if not _verify_conic(
        points, "CIRCLE", center, normal, reference, radius, radius, tolerance
    ):
        return None
    angles = [
        _angular_parameter(point, center, normal, reference) for point in points
    ]
    same_sense = True
    if closed:
        unwrapped = _unwrapped_angles(angles)
        span = unwrapped[-1] - unwrapped[0]
        if abs(abs(span) - 2.0 * math.pi) > 1e-3:
            return None
        same_sense = span > 0.0
        start_angle, sweep = 0.0, 2.0 * math.pi
    else:
        covered = _arc_sense_and_cover(angles)
        if covered is None:
            return None
        same_sense = covered
        unwrapped = _unwrapped_angles(angles)
        sweep = abs(unwrapped[-1] - unwrapped[0])
        start_angle = 0.0
    second = _cross(normal, reference)
    sign = 1.0 if same_sense else -1.0
    for step in range(STORE_CIRCLE_ARC_SAMPLES + 1):
        theta = start_angle + sign * sweep * step / STORE_CIRCLE_ARC_SAMPLES
        sample = _add(
            center,
            _add(
                _scale(reference, radius * math.cos(theta)),
                _scale(second, radius * math.sin(theta)),
            ),
        )
        if (
            _surface_distance(sample, surface_a) > tolerance
            or _surface_distance(sample, surface_b) > tolerance
        ):
            return None
    return EdgeCurveGeometry(
        kind="CIRCLE",
        start=v_start,
        end=v_end,
        closed=closed,
        same_sense=same_sense,
        center=center,
        axis=normal,
        reference=reference,
        semi_axis_1=radius,
        semi_axis_2=radius,
    )


def _conic_endpoint_gap_circle(
    center: Point, axis: Point, radius: float, point: Point
) -> float:
    offset = _sub(point, center)
    axial = _dot(offset, axis)
    radial = _norm(_sub(offset, _scale(axis, axial)))
    return math.hypot(radial - radius, axial)


def _build_edge_curve_ladder(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    chain_points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    *,
    adjacent_start_tangents: Sequence[Point] = (),
    adjacent_end_tangents: Sequence[Point] = (),
) -> EdgeCurveGeometry:
    """Build one edge curve anchored to its two ``VERTEX_POINT``s.

    The analytic branch is taken first.  A conic that misses either
    emitted endpoint is replaced by the projected B-spline through the
    same chain: the STEP reader trims a conic by projecting the vertices
    onto it, so an off-conic vertex leaves the adjacent pcurve ends
    apart and the kernel reads the wire as open even when the
    ``EDGE_LOOP`` is closed.  The projected spline cannot close every
    edge (a two-point near-tangent chain is underdetermined); when it
    refuses, the analytic curve is kept so this change can only add
    anchored edges, never turn an emitted part into a refusal.
    """
    curve = _build_edge_curve_analytic(
        surface_a,
        surface_b,
        chain_points,
        v_start,
        v_end,
        adjacent_start_tangents=adjacent_start_tangents,
        adjacent_end_tangents=adjacent_end_tangents,
    )
    if curve.kind not in {"CIRCLE", "ELLIPSE"} or curve.closed:
        return curve
    start_gap = _conic_endpoint_gap(curve, v_start)
    end_gap = _conic_endpoint_gap(curve, v_end)
    if start_gap <= CONIC_ANCHOR_EPS_MM and end_gap <= CONIC_ANCHOR_EPS_MM:
        return curve
    anchored = _reanchor_conic(
        curve, v_start, v_end, chain_points, surface_a, surface_b
    )
    if (
        anchored is not None
        # A miss the kernel cannot see is not worth a move it can see: off
        # the axis of its cylinder, a circle loses its exact pcurve.
        and not max(start_gap, end_gap)
        <= KERNEL_CONFUSION_MM
        < math.dist(curve.center, anchored.center)
        and all(
            _conic_endpoint_gap(anchored, vertex)
            <= ANALYTIC_EDGE_ANCHOR_TOLERANCE_MM
            for vertex in (v_start, v_end)
        )
    ):
        return anchored
    if (
        start_gap <= ANALYTIC_EDGE_ANCHOR_TOLERANCE_MM
        and end_gap <= ANALYTIC_EDGE_ANCHOR_TOLERANCE_MM
    ):
        return curve
    points = tuple(_point(point) for point in chain_points)
    try:
        return _interpolating_curve(
            surface_a,
            surface_b,
            points,
            v_start,
            v_end,
            adjacent_start_tangents=adjacent_start_tangents,
            adjacent_end_tangents=adjacent_end_tangents,
        )
    except ExactSolidError:
        return curve


def _conic_endpoint_gap(curve: EdgeCurveGeometry, point: Point) -> float:
    """Distance from ``point`` to the analytic conic of ``curve``.

    The conic is defined in the ``(reference, axis x reference)`` plane
    of its placement.  A circle has a closed-form distance; an ellipse
    is minimised over one period with a deterministic coarse scan plus
    golden-section refinement (the endpoints are examined once per
    edge, so the cost is negligible against the surface fit).
    """
    if curve.center is None or curve.axis is None or curve.reference is None:
        return math.inf
    semi_axis_1 = curve.semi_axis_1
    if semi_axis_1 is None:
        return math.inf
    semi_axis_2 = (
        curve.semi_axis_2 if curve.semi_axis_2 is not None else semi_axis_1
    )
    if semi_axis_1 <= 0.0 or semi_axis_2 <= 0.0:
        return math.inf
    second = _cross(curve.axis, curve.reference)
    offset = _sub(point, curve.center)
    axial = _dot(offset, curve.axis)
    u = _dot(offset, curve.reference)
    v = _dot(offset, second)
    if curve.kind == "CIRCLE" or semi_axis_1 == semi_axis_2:
        radial = math.hypot(u, v)
        return math.hypot(radial - semi_axis_1, axial)

    def squared(theta: float) -> float:
        dx = semi_axis_1 * math.cos(theta) - u
        dy = semi_axis_2 * math.sin(theta) - v
        return dx * dx + dy * dy

    start = math.atan2(v / semi_axis_2, u / semi_axis_1)
    step = math.pi / 32.0
    best = min(
        (start + position * step for position in range(-32, 33)),
        key=squared,
    )
    low, high = best - step, best + step
    golden = (math.sqrt(5.0) - 1.0) / 2.0
    for _ in range(60):
        left = high - golden * (high - low)
        right = low + golden * (high - low)
        if squared(left) < squared(right):
            high = right
        else:
            low = left
    return math.sqrt(squared(0.5 * (low + high)) + axial * axial)


def _reanchor_conic(
    curve: EdgeCurveGeometry,
    v_start: Point,
    v_end: Point,
    chain_points: Sequence[Point],
    surface_a: FaceSurface,
    surface_b: FaceSurface,
) -> EdgeCurveGeometry | None:
    """Translate a conic minimally so both ``VERTEX_POINT``s sit on it.

    The analytic conic is the exact intersection of the two fitted
    surfaces, so a vertex that misses it by a fraction of a micron is a
    vertex the corner refit could not place exactly on both surfaces (a
    near-tangent corner is ill-conditioned).  The STEP reader trims the
    conic by projecting the vertices onto it: when two edges meeting at a
    corner miss it on opposite sides their pcurve ends do not meet, and
    ``BRepCheck`` reads a wire that is closed in the file as
    self-intersecting (N-452).

    A circle is re-anchored the way :func:`_anchored_store_circle` does
    it: its centre slides on the in-plane perpendicular bisector of the
    two vertices, so both are exactly at the radius.  An ellipse keeps
    its shape and is translated by the damped Gauss-Newton solution of
    the two point-on-conic equations.  The moved conic is kept only when
    its arc between the vertices stays on both surfaces within the
    pair's analytic tolerance, so a conic is never pushed onto another
    intersection branch.  ``None`` keeps the caller's conic.

    The move is in the plane of the conic only: a vertex off that plane
    still misses the result, so the caller must check the endpoint gaps.
    """
    if (
        curve.kind not in {"CIRCLE", "ELLIPSE"}
        or curve.closed
        or curve.center is None
        or curve.axis is None
        or curve.reference is None
        or curve.semi_axis_1 is None
    ):
        return None
    axis = _unit(curve.axis)
    reference = _unit(curve.reference)
    semi_1 = float(curve.semi_axis_1)
    semi_2 = float(
        curve.semi_axis_2 if curve.semi_axis_2 is not None else semi_1
    )
    if (
        axis is None
        or reference is None
        or semi_1 <= 0.0
        or semi_2 <= 0.0
    ):
        return None
    second = _cross(axis, reference)
    center = _point(curve.center)
    anchors = (_point(v_start), _point(v_end))
    offsets = [
        (_dot(_sub(anchor, center), reference), _dot(_sub(anchor, center), second))
        for anchor in anchors
    ]
    shift = [0.0, 0.0]
    if curve.kind == "CIRCLE":
        chord = (offsets[1][0] - offsets[0][0], offsets[1][1] - offsets[0][1])
        length = math.hypot(*chord)
        if length > 1e-12:
            # In-plane perpendicular bisector of the two anchors.
            bisector = (-chord[1] / length, chord[0] / length)
            midpoint = (
                0.5 * (offsets[0][0] + offsets[1][0]),
                0.5 * (offsets[0][1] + offsets[1][1]),
            )
            projection = -midpoint[0] * bisector[0] - midpoint[1] * bisector[1]
            shift = [
                midpoint[0] + projection * bisector[0],
                midpoint[1] + projection * bisector[1],
            ]
        radius = math.hypot(
            offsets[0][0] - shift[0], offsets[0][1] - shift[1]
        )
        if radius <= 0.0:
            return None
    else:
        converged = False
        for _iteration in range(24):
            rows: list[tuple[float, float]] = []
            values: list[float] = []
            for u, v in offsets:
                du = u - shift[0]
                dv = v - shift[1]
                rows.append(
                    (-2.0 * du / (semi_1 * semi_1), -2.0 * dv / (semi_2 * semi_2))
                )
                values.append((du / semi_1) ** 2 + (dv / semi_2) ** 2 - 1.0)
            if max(abs(value) for value in values) <= 1e-15:
                converged = True
                break
            a11 = sum(row[0] * row[0] for row in rows) + 1e-15
            a12 = sum(row[0] * row[1] for row in rows)
            a22 = sum(row[1] * row[1] for row in rows) + 1e-15
            b1 = -sum(row[0] * value for row, value in zip(rows, values))
            b2 = -sum(row[1] * value for row, value in zip(rows, values))
            determinant = a11 * a22 - a12 * a12
            if not math.isfinite(determinant) or abs(determinant) <= 1e-300:
                return None
            step = (
                (b1 * a22 - b2 * a12) / determinant,
                (a11 * b2 - a12 * b1) / determinant,
            )
            if math.hypot(step[0], step[1]) > 1e-2:
                return None
            shift[0] += step[0]
            shift[1] += step[1]
            if math.hypot(shift[0], shift[1]) > 1e-2:
                return None
        if not converged:
            return None
        radius = semi_1
    center = _add(
        center, _add(_scale(reference, shift[0]), _scale(second, shift[1]))
    )
    first = radius if curve.kind == "CIRCLE" else semi_1
    second_axis = radius if curve.kind == "CIRCLE" else semi_2
    tolerance = max(
        ANALYTIC_EDGE_TOLERANCE_MM,
        surface_a.max_mm + surface_b.max_mm + EDGE_REFIT_TOLERANCE_MM,
    )
    if not _verify_conic(
        chain_points,
        curve.kind,
        center,
        axis,
        reference,
        first,
        second_axis,
        tolerance,
    ):
        return None
    angles = [
        _angular_parameter(point, center, axis, reference, first, second_axis)
        for point in (_point(v_start), *chain_points[1:-1], _point(v_end))
    ]
    unwrapped = _unwrapped_angles(angles)
    sweep = unwrapped[-1] - unwrapped[0]
    if abs(sweep) > 2.0 * math.pi + 1e-6:
        return None
    for sample in range(17):
        theta = unwrapped[0] + sweep * sample / 16.0
        point = _add(
            center,
            _add(
                _scale(reference, first * math.cos(theta)),
                _scale(second, second_axis * math.sin(theta)),
            ),
        )
        if (
            _surface_distance(point, surface_a) > tolerance
            or _surface_distance(point, surface_b) > tolerance
        ):
            return None
    return EdgeCurveGeometry(
        kind=curve.kind,
        start=curve.start,
        end=curve.end,
        closed=curve.closed,
        same_sense=curve.same_sense,
        center=center,
        axis=axis,
        reference=reference,
        semi_axis_1=first,
        semi_axis_2=second_axis,
    )


def _build_edge_curve_analytic(
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    chain_points: Sequence[Point],
    v_start: Point,
    v_end: Point,
    *,
    adjacent_start_tangents: Sequence[Point] = (),
    adjacent_end_tangents: Sequence[Point] = (),
) -> EdgeCurveGeometry:
    """Build the analytic (or projected B-spline) geometry of one edge.

    Supported closed forms: ``PLANE cap PLANE`` (line),
    ``PLANE cap CYLINDRICAL_SURFACE`` (circle, generatrix line or exact
    ellipse) and the general ``S1 cap S2`` cubic B-spline fallback.
    """
    points = tuple(_point(point) for point in chain_points)
    if len(points) < 2:
        raise ExactSolidError(
            "edge-spline-exceeded",
            "edge chain has fewer than two points",
        )
    closed = _norm(_sub(v_start, v_end)) <= 1e-9
    if closed and len(points) < 3:
        raise ExactSolidError(
            "edge-spline-exceeded",
            "closed edge chain has fewer than three points",
        )
    entities = {surface_a.entity, surface_b.entity}
    if "CONICAL_SURFACE" in entities:
        cone_edge = _analytic_cone_edge(
            surface_a, surface_b, points, v_start, v_end, closed
        )
        if cone_edge is not None:
            return cone_edge
    if entities & {"SPHERICAL_SURFACE", "TOROIDAL_SURFACE"}:
        periodic_edge = _periodic_analytic_edge(
            surface_a, surface_b, points, v_start, v_end, closed
        )
        if periodic_edge is not None:
            return periodic_edge
    if entities == {"PLANE", "CYLINDRICAL_SURFACE"}:
        plane, cylinder = (
            (surface_a, surface_b)
            if surface_a.entity == "PLANE"
            else (surface_b, surface_a)
        )
        kind, center, axis, reference, semi_1, semi_2 = _conic_intersection(
            plane, cylinder
        )
        tolerance = max(
            ANALYTIC_EDGE_TOLERANCE_MM,
            plane.max_mm + cylinder.max_mm + EDGE_REFIT_TOLERANCE_MM,
        )
        if (
            kind == "ELLIPSE"
            and not closed
            and semi_1 >= DEGENERATE_ELLIPSE_MIN_MM
            and semi_1 >= DEGENERATE_ELLIPSE_RATIO * semi_2
        ):
            direction = _unit(_sub(v_end, v_start))
            if direction is not None:
                worst = _sampled_line_on_surfaces(
                    v_start, v_end, surface_a, surface_b
                )
                limit = max(
                    SPLINE_SURFACE_TOLERANCE_MM,
                    plane.max_mm,
                    cylinder.max_mm,
                )
                if worst <= limit:
                    return EdgeCurveGeometry(
                        kind="LINE",
                        start=v_start,
                        end=v_end,
                        closed=False,
                        direction=direction,
                    )
        if kind == "LINE":
            direction = _unit(_sub(v_end, v_start)) if not closed else None
            if direction is None:
                direction = axis

            def on_emitted_line(point: Point) -> bool:
                offset = _sub(point, v_start)
                perpendicular = _sub(
                    offset, _scale(direction, _dot(offset, direction))
                )
                return _norm(perpendicular) <= tolerance

            # Only the two EDGE_CURVE endpoints become VERTEX_POINTs,
            # but the face trim still carries every chain vertex through
            # rule 3.  A near-tangent plane/cylinder chain that alternates
            # between the two intersection branches cannot be represented
            # by one line without losing those vertices (the measured
            # failures are 0.004-1.2 mm, above the 1e-3 mm fidelity
            # bound); such a chain falls through to the projected spline
            # and the emitter keeps refusing instead of emitting a solid
            # the metric cannot accept.
            if on_emitted_line(v_start) and on_emitted_line(v_end) and all(
                on_emitted_line(point) for point in points[1:-1]
            ):
                return EdgeCurveGeometry(
                    kind="LINE",
                    start=v_start,
                    end=v_end,
                    closed=False,
                    direction=direction,
                )
        elif _verify_conic(
            points,
            kind,
            center,
            axis,
            reference,
            semi_1,
            semi_2,
            tolerance,
        ):
            ellipse = kind == "ELLIPSE"
            angles = [
                _angular_parameter(
                    point,
                    center,
                    axis,
                    reference,
                    semi_1 if ellipse else None,
                    semi_2 if ellipse else None,
                )
                for point in points
            ]
            same_sense = True
            if not closed:
                covered = _arc_sense_and_cover(angles)
                if covered is None:
                    return _interpolating_curve(
                        surface_a,
                        surface_b,
                        points,
                        v_start,
                        v_end,
                        adjacent_start_tangents=adjacent_start_tangents,
                        adjacent_end_tangents=adjacent_end_tangents,
                    )
                same_sense = covered
            return EdgeCurveGeometry(
                kind=kind,
                start=v_start,
                end=v_end,
                closed=closed,
                same_sense=same_sense,
                center=center,
                axis=axis,
                reference=reference,
                semi_axis_1=semi_1,
                semi_axis_2=semi_2,
            )
    if entities == {"CYLINDRICAL_SURFACE"}:
        # Parallel cylinders (including the internally/externally
        # tangent pairs whose Gauss-Newton projection is singular)
        # intersect in exact lines; only the non-parallel quartic pairs
        # need the projected spline.
        candidate_lines = _parallel_cylinder_lines(surface_a, surface_b)
        direction = _unit(_sub(v_end, v_start))
        if candidate_lines and direction is not None and not closed:
            tolerance = max(
                ANALYTIC_EDGE_TOLERANCE_MM,
                surface_a.max_mm + surface_b.max_mm + EDGE_REFIT_TOLERANCE_MM,
            )

            def distance_to_line(
                line: tuple[Point, Point], point: Point
            ) -> float:
                offset = _sub(point, line[0])
                return _norm(
                    _sub(offset, _scale(line[1], _dot(offset, line[1])))
                )

            for line in candidate_lines:
                if abs(_dot(line[1], direction)) < 1.0 - 1e-6:
                    continue
                if (
                    distance_to_line(line, v_start) > tolerance
                    or distance_to_line(line, v_end) > tolerance
                ):
                    continue
                # A near-tangent parallel pair has two exact lines that
                # almost coincide; an interior sample may sit on the
                # other one.  Accept it only when the sample is itself on
                # both fitted surfaces (it is then a sample of the same
                # intersection set).  The measured rule-3 fidelity of
                # those parts stays inside the 1e-3 mm bound; the same
                # escape is deliberately not offered to the plane/
                # cylinder pair, whose branches are 0.004-1.2 mm apart.
                if all(
                    distance_to_line(line, point) <= tolerance
                    or (
                        _surface_distance(point, surface_a) <= tolerance
                        and _surface_distance(point, surface_b) <= tolerance
                    )
                    for point in points[1:-1]
                ):
                    return EdgeCurveGeometry(
                        kind="LINE",
                        start=v_start,
                        end=v_end,
                        closed=False,
                        direction=direction,
                    )
        # Nearly coaxial fitted cylinders can meet in two lines that both
        # sit a fraction of a millimetre away from the decoded chain (the
        # two fits differ by more than their radius difference).  The
        # mesh chain is the authority: fit the line to it and accept only
        # when the whole chord stays inside both fitted envelopes.  This
        # is exactly the surface accuracy rule 3 will grade; a genuinely
        # curved intersection fails the sampled check and still goes to
        # the fit-aware projected spline.
        if direction is not None and not closed:
            _origin_a, axis_a, _radius_a = _cylinder_equation(surface_a)
            _origin_b, axis_b, _radius_b = _cylinder_equation(surface_b)
            if abs(_dot(axis_a, axis_b)) >= 1.0 - 1e-6:
                worst = _sampled_line_on_surfaces(
                    v_start, v_end, surface_a, surface_b, samples=24
                )
                limit = max(
                    ANALYTIC_EDGE_TOLERANCE_MM,
                    surface_a.max_mm,
                    surface_b.max_mm,
                )
                # Keep a 2x margin: a chord that only just fits inside
                # the declared envelope is indistinguishable from the
                # near-tangent fit artifact this branch must refuse.
                if worst <= 0.5 * limit:
                    return EdgeCurveGeometry(
                        kind="LINE",
                        start=v_start,
                        end=v_end,
                        closed=False,
                        direction=direction,
                    )
    if entities == {"PLANE"}:
        direction = _unit(_sub(v_end, v_start))
        if direction is None and not closed:
            raise ExactSolidError(
                "corner-refit-exceeded",
                "plane/plane edge collapsed after refit",
            )
        if direction is not None:
            return EdgeCurveGeometry(
                kind="LINE",
                start=v_start,
                end=v_end,
                closed=False,
                direction=direction,
            )
    if "B_SPLINE_SURFACE_WITH_KNOTS" in entities:
        # The arc of a rational patch is exact, and on a fillet the patch is
        # tangent to its neighbour, where the projected spline can drift.  The
        # wall of an extrusion ends on its own lines: the profile at each
        # limit, and the straight lines at both ends of the profile (#861).
        line = _parameter_line_edge(
            surface_a,
            surface_b,
            points,
            v_start,
            v_end,
            _spline_surface_tolerance(surface_a, surface_b, (v_start, v_end)),
            circles_only=not (_is_extrusion(surface_a) or _is_extrusion(surface_b)),
        )
        if line is not None:
            return line
    return _interpolating_curve(
        surface_a,
        surface_b,
        points,
        v_start,
        v_end,
        adjacent_start_tangents=adjacent_start_tangents,
        adjacent_end_tangents=adjacent_end_tangents,
    )


# ---------------------------------------------------------------------------
# Components
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class TriangleUse:
    """A triangle plus the index of the face group that owns it."""

    group: int
    corners: Triangle


@dataclasses.dataclass(frozen=True)
class ShellFaceGroup:
    """The subset of one :class:`FaceGroup` that belongs to one component."""

    group: int
    face_id: int
    provenance: str
    triangles: tuple[Triangle, ...]
    stored_normal: tuple[float, float, float] | None = None


@dataclasses.dataclass(frozen=True)
class ShellComponent:
    """One edge-connected, closed, oriented, edge-manifold component."""

    component_id: int
    faces: tuple[ShellFaceGroup, ...]
    triangles: tuple[TriangleUse, ...]
    signed_volume: float
    vertex_indices: tuple[int, ...]
    bbox_min: Point
    bbox_max: Point

    @property
    def face_ids(self) -> tuple[int, ...]:
        return tuple(face.face_id for face in self.faces)


@dataclasses.dataclass(frozen=True)
class ExcludedComponent:
    """A component that was dropped, with the measured reason."""

    component_id: int
    reason: str
    detail: str
    triangle_count: int


@dataclasses.dataclass(frozen=True)
class SolidComponent:
    """One solid: an outer shell and zero or more cavity shells."""

    outer: ShellComponent
    voids: tuple[ShellComponent, ...] = ()


@dataclasses.dataclass(frozen=True)
class ComponentExtraction:
    """Result of :func:`extract_closed_components`."""

    solids: tuple[SolidComponent, ...]
    excluded: tuple[ExcludedComponent, ...]

    @property
    def closed_count(self) -> int:
        return len(self.solids)


def _bbox(vertices: Sequence[Point], indices: Sequence[int]) -> tuple[Point, Point]:
    xs = [vertices[index][0] for index in indices]
    ys = [vertices[index][1] for index in indices]
    zs = [vertices[index][2] for index in indices]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def _ray_triangle_distance(
    origin: Point, direction: Point, a: Point, b: Point, c: Point
) -> float | None:
    """Möller-Trumbore: ray parameter of a front/back-facing hit, or None."""
    edge1 = _sub(b, a)
    edge2 = _sub(c, a)
    h = _cross(direction, edge2)
    determinant = _dot(edge1, h)
    if abs(determinant) < 1e-14:
        return None
    inverse = 1.0 / determinant
    s = _sub(origin, a)
    u = _dot(s, h) * inverse
    if u < -1e-9 or u > 1.0 + 1e-9:
        return None
    q = _cross(s, edge1)
    v = _dot(direction, q) * inverse
    if v < -1e-9 or u + v > 1.0 + 1e-9:
        return None
    t = _dot(edge2, q) * inverse
    return t if t > 1e-9 else None


def _point_inside_shell(
    point: Point,
    vertices: Sequence[Point],
    triangles: Sequence[Triangle],
) -> bool:
    votes = 0
    for direction in _RAY_DIRECTIONS:
        direction_unit = _unit(direction)
        assert direction_unit is not None
        hits: list[float] = []
        for a, b, c in triangles:
            t = _ray_triangle_distance(
                point, direction_unit, vertices[a], vertices[b], vertices[c]
            )
            if t is not None:
                hits.append(t)
        hits.sort()
        unique = 0
        previous = None
        for value in hits:
            if previous is None or abs(value - previous) > 1e-7 * max(1.0, abs(value)):
                unique += 1
                previous = value
        if unique % 2 == 1:
            votes += 1
    return votes >= 2


def _interior_probe(
    vertices: Sequence[Point], triangles: Sequence[Triangle], volume: float
) -> Point:
    """A point just inside the closed shell, used for cavity containment."""
    for a, b, c in triangles:
        pa, pb, pc = vertices[a], vertices[b], vertices[c]
        normal = _cross(_sub(pb, pa), _sub(pc, pa))
        length = _norm(normal)
        if length == 0.0:
            continue
        normal = _scale(normal, 1.0 / length)
        centroid = (
            (pa[0] + pb[0] + pc[0]) / 3.0,
            (pa[1] + pb[1] + pc[1]) / 3.0,
            (pa[2] + pb[2] + pc[2]) / 3.0,
        )
        # Triangle winding follows the shell orientation: the solid is on
        # the opposite side of the face normal.
        inward = -1.0 if volume >= 0.0 else 1.0
        scale = max(math.sqrt(length), 1e-3)
        return (
            centroid[0] + normal[0] * inward * 1e-4 * scale,
            centroid[1] + normal[1] * inward * 1e-4 * scale,
            centroid[2] + normal[2] * inward * 1e-4 * scale,
        )
    return vertices[triangles[0][0]]


def _bbox_strictly_contains(
    outer_min: Point,
    outer_max: Point,
    inner_min: Point,
    inner_max: Point,
) -> bool:
    """Whether the axis-aligned box ``inner`` lies strictly inside ``outer``."""
    for axis in range(3):
        if inner_min[axis] <= outer_min[axis] or inner_max[axis] >= outer_max[axis]:
            return False
    return True


def _shell_contains(
    vertices: Sequence[Point],
    outer: Sequence[Triangle],
    inner: Sequence[Triangle],
    inner_volume: float,
    *,
    outer_bbox: tuple[Point, Point] | None = None,
    inner_bbox: tuple[Point, Point] | None = None,
) -> bool:
    """Whether the closed shell ``inner`` lies strictly inside the shell ``outer``."""
    outer_min, outer_max = (
        outer_bbox
        if outer_bbox is not None
        else _bbox(vertices, [corner for use in outer for corner in use])
    )
    inner_min, inner_max = (
        inner_bbox
        if inner_bbox is not None
        else _bbox(vertices, [corner for use in inner for corner in use])
    )
    if not _bbox_strictly_contains(outer_min, outer_max, inner_min, inner_max):
        return False
    return _point_inside_shell(
        _interior_probe(vertices, inner, inner_volume), vertices, outer
    )


def _component_manifold_refusal(
    uses: Mapping[tuple[int, int], Sequence[int]],
) -> tuple[str, str] | None:
    """Return ``(reason, detail)`` when the edge-use table is not closed.

    ``uses`` maps an undirected edge to the orientation signs of its
    triangle half-edges.  A closed, consistently oriented, edge-manifold
    component has exactly two uses with opposite signs.
    """
    for edge, signs in uses.items():
        if len(signs) == 1:
            return (
                "open",
                f"edge {edge} has 1 triangle use (boundary of an open sheet)",
            )
        if len(signs) != 2:
            return (
                "non-manifold",
                f"edge {edge} has {len(signs)} triangle uses (expected 2)",
            )
        if signs[0] == signs[1]:
            return (
                "not-oriented",
                f"edge {edge} has two uses with the same direction",
            )
    return None


def extract_closed_components(
    vertices: Sequence[Sequence[float]],
    face_groups: Sequence[FaceGroup],
) -> ComponentExtraction:
    """Split a triangle soup into closed manifold components and solids.

    Components are connected through shared undirected edges only, so a
    sheet attached at a vertex never drags a closed body down with it.
    Open, non-manifold and inconsistently oriented components are
    reported in ``excluded`` and never emitted.

    Cavity grouping reads the winding (ADR-0012): a negative-volume
    component inside a positive one becomes a void shell of the smallest
    containing positive shell.  Every positive shell is a solid of its
    own, also when it lies inside another one.
    """
    points = tuple(_point(vertex) for vertex in vertices)
    groups = tuple(face_groups)
    records: list[TriangleUse] = []
    for group_index, group in enumerate(groups):
        for triangle in group.triangles:
            corners = (int(triangle[0]), int(triangle[1]), int(triangle[2]))
            if len(set(corners)) != 3:
                raise ExactSolidError(
                    "face-degenerate-triangle",
                    f"face[{group.face_id}] has a triangle with repeated corners",
                )
            for corner in corners:
                if corner < 0 or corner >= len(points):
                    raise ExactSolidError(
                        "index-space-unplaceable",
                        f"face[{group.face_id}] triangle corner {corner} is "
                        f"outside the {len(points)}-vertex pool",
                    )
            records.append(TriangleUse(group_index, corners))
    if not records:
        return ComponentExtraction((), ())

    edge_uses: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for triangle_index, record in enumerate(records):
        a, b, c = record.corners
        for start, end in ((a, b), (b, c), (c, a)):
            sign = 1 if start < end else -1
            edge_uses[(min(start, end), max(start, end))].append((triangle_index, sign))

    disjoint = DisjointSet(len(records))
    for uses in edge_uses.values():
        first = uses[0][0]
        for triangle_index, _ in uses[1:]:
            disjoint.union(first, triangle_index)

    members: dict[int, list[int]] = defaultdict(list)
    for triangle_index in range(len(records)):
        members[disjoint.find(triangle_index)].append(triangle_index)

    closed: list[ShellComponent] = []
    excluded: list[ExcludedComponent] = []
    for component_id, root in enumerate(sorted(members)):
        indices = sorted(members[root])
        component_edges: dict[tuple[int, int], list[int]] = {}
        for triangle_index in indices:
            a, b, c = records[triangle_index].corners
            for start, end in ((a, b), (b, c), (c, a)):
                key = (min(start, end), max(start, end))
                component_edges.setdefault(key, []).append(1 if start < end else -1)
        refusal = _component_manifold_refusal(component_edges)
        if refusal is not None:
            reason, detail = refusal
            excluded.append(
                ExcludedComponent(component_id, reason, detail, len(indices))
            )
            continue
        triangles_by_group: dict[int, list[Triangle]] = defaultdict(list)
        for index in indices:
            record = records[index]
            triangles_by_group[record.group].append(record.corners)
        faces: list[ShellFaceGroup] = []
        for group_index in sorted(triangles_by_group):
            group = groups[group_index]
            faces.append(
                ShellFaceGroup(
                    group=group_index,
                    face_id=int(group.face_id),
                    provenance=str(group.provenance),
                    triangles=tuple(triangles_by_group[group_index]),
                    stored_normal=(
                        tuple(group.stored_normal) if group.stored_normal else None
                    ),
                )
            )
        component_triangles = tuple(records[index] for index in indices)
        vertex_indices = tuple(
            sorted(
                {
                    corner
                    for use in component_triangles
                    for corner in use.corners
                }
            )
        )
        bbox_min, bbox_max = _bbox(points, vertex_indices)
        volume = signed_volume(
            points, [use.corners for use in component_triangles]
        )
        component = ShellComponent(
            component_id=component_id,
            faces=tuple(faces),
            triangles=component_triangles,
            signed_volume=volume,
            vertex_indices=vertex_indices,
            bbox_min=bbox_min,
            bbox_max=bbox_max,
        )
        if abs(volume) <= 1e-12:
            excluded.append(
                ExcludedComponent(
                    component_id,
                    "degenerate",
                    "closed component has zero signed volume",
                    len(indices),
                )
            )
            continue
        closed.append(component)

    solids, orphans = _group_solids(closed, points)
    for component in orphans:
        excluded.append(
            ExcludedComponent(
                component.component_id,
                "void-without-outer",
                "negative-volume component is not contained in a positive shell",
                len(component.triangles),
            )
        )
    return ComponentExtraction(solids=tuple(solids), excluded=tuple(excluded))


def _group_solids(
    closed: Sequence[ShellComponent], vertices: Sequence[Point]
) -> tuple[list[SolidComponent], list[ShellComponent]]:
    """Attach void shells to their smallest containing positive shell.

    Returns the solids and the negative shells that no positive shell
    contains (reported by the caller as ``void-without-outer``).
    """
    ordered = sorted(closed, key=lambda component: (component.bbox_min, component.component_id))
    positives = [component for component in ordered if component.signed_volume > 0.0]
    voids: dict[int, list[ShellComponent]] = defaultdict(list)
    orphans: list[ShellComponent] = []
    outer_triangles_cache: dict[int, list[Triangle]] = {}
    for component in ordered:
        if component.signed_volume > 0.0:
            continue
        inner: list[Triangle] | None = None
        inner_bbox = (component.bbox_min, component.bbox_max)
        candidates: list[ShellComponent] = []
        for outer in positives:
            if not _bbox_strictly_contains(
                outer.bbox_min, outer.bbox_max, component.bbox_min, component.bbox_max
            ):
                continue
            if inner is None:
                inner = [use.corners for use in component.triangles]
            outer_triangles = outer_triangles_cache.get(outer.component_id)
            if outer_triangles is None:
                outer_triangles = [use.corners for use in outer.triangles]
                outer_triangles_cache[outer.component_id] = outer_triangles
            if _shell_contains(
                vertices,
                outer_triangles,
                inner,
                component.signed_volume,
                outer_bbox=(outer.bbox_min, outer.bbox_max),
                inner_bbox=inner_bbox,
            ):
                candidates.append(outer)
        if candidates:
            container = min(candidates, key=lambda item: item.signed_volume)
            voids[container.component_id].append(component)
        else:
            orphans.append(component)
    solids = [
        SolidComponent(outer=outer, voids=tuple(voids[outer.component_id]))
        for outer in positives
    ]
    return solids, orphans


# ---------------------------------------------------------------------------
# Face boundary loops (pinch-safe fan walk)
# ---------------------------------------------------------------------------


def _third_vertex(triangle: Triangle, edge: tuple[int, int]) -> int:
    a, b, c = triangle
    for candidate in ((a, b, c), (b, c, a), (c, a, b)):
        if candidate[0] == edge[0] and candidate[1] == edge[1]:
            return candidate[2]
    raise ExactSolidError(
        "face-loop-unclosed",
        f"half-edge {edge} is not a directed edge of triangle {triangle}",
    )


def extract_face_boundary_loops(
    triangles: Sequence[Triangle],
) -> tuple[tuple[int, ...], ...]:
    """Return the boundary cycles of one face group as vertex tuples.

    Boundary half-edges are those present in exactly one triangle of the
    group.  The successor of ``(u, v)`` is found by pivoting around
    ``v`` through the local triangle fan until the fan reaches its
    outgoing boundary half-edge.  A ``vertex -> next vertex`` map has no
    unique successor at a pinch; the fan walk follows the actual
    material sector, so disconnected lobes stay separate cycles and a
    true face pinch is the deterministic figure-eight loop.
    """
    tris = tuple(
        (int(triangle[0]), int(triangle[1]), int(triangle[2]))
        for triangle in triangles
    )
    directed: dict[tuple[int, int], int] = {}
    for triangle_index, triangle in enumerate(tris):
        if len(set(triangle)) != 3:
            raise ExactSolidError(
                "face-degenerate-triangle",
                f"triangle {triangle} has repeated corners",
            )
        a, b, c = triangle
        for edge in ((a, b), (b, c), (c, a)):
            if edge in directed:
                raise ExactSolidError(
                    "face-non-manifold",
                    f"half-edge {edge} appears in triangles "
                    f"{directed[edge]} and {triangle_index}",
                )
            directed[edge] = triangle_index

    boundary = [edge for edge in directed if (edge[1], edge[0]) not in directed]
    if not boundary:
        return ()

    successor: dict[tuple[int, int], tuple[int, int]] = {}
    for start in boundary:
        edge = start
        triangle_index = directed[edge]
        for _ in range(len(tris) + 1):
            triangle = tris[triangle_index]
            third = _third_vertex(triangle, edge)
            candidate = (edge[1], third)
            neighbor = directed.get((third, edge[1]))
            if neighbor is None:
                successor[start] = candidate
                break
            edge = (third, edge[1])
            triangle_index = neighbor
        else:
            raise ExactSolidError(
                "face-loop-unclosed",
                f"fan walk from boundary half-edge {start} did not terminate",
            )

    loops: list[tuple[int, ...]] = []
    visited: set[tuple[int, int]] = set()
    for start in boundary:
        if start in visited:
            continue
        loop: list[int] = []
        edge = start
        while edge not in visited:
            visited.add(edge)
            loop.append(edge[0])
            edge = successor[edge]
            if edge not in successor:
                raise ExactSolidError(
                    "face-loop-unclosed",
                    f"boundary walk left the successor table at {edge}",
                )
        if edge != start:
            raise ExactSolidError(
                "face-loop-unclosed",
                f"boundary walk from {start} closed on {edge}",
            )
        loops.append(tuple(loop))
    if len(visited) != len(boundary):
        raise ExactSolidError(
            "face-loop-unclosed",
            f"walk covered {len(visited)} of {len(boundary)} boundary half-edges",
        )
    return tuple(loops)


# ---------------------------------------------------------------------------
# Shell topology
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class EdgeTopology:
    """A canonical B-Rep edge: one mesh chain between two refit corners."""

    index: int
    vertices: tuple[int, ...]
    start: int
    end: int
    line_start: Point
    line_end: Point
    faces: tuple[int, int]


@dataclasses.dataclass(frozen=True)
class LoopTopology:
    """One boundary loop of a face in canonical-edge form."""

    vertices: tuple[int, ...]
    edge_uses: tuple[tuple[int, bool], ...]
    signed_area: float
    is_outer: bool


@dataclasses.dataclass(frozen=True)
class FaceTopology:
    """One analytic face with its classified loops and emitted sense."""

    index: int
    group: int
    face_id: int
    surface: FaceSurface
    same_sense: bool
    loops: tuple[LoopTopology, ...]
    mesh_normal: Point


@dataclasses.dataclass(frozen=True)
class ShellTopology:
    """Canonical topology of one closed shell."""

    faces: tuple[FaceTopology, ...]
    edges: tuple[EdgeTopology, ...]
    positions: Mapping[int, Point]
    corners: tuple[int, ...]
    max_refit_mm: float
    max_edge_deviation_mm: float
    signed_volume: float


@dataclasses.dataclass(frozen=True)
class _FaceInput:
    group: int
    face_id: int
    provenance: str
    triangles: tuple[Triangle, ...]
    surface: FaceSurface


def _as_face_inputs(
    shell_groups: Any, surfaces: Any
) -> tuple[_FaceInput, ...]:
    """Normalize ``FaceGroup``/``(index, triangles)``/component inputs."""
    surface_map = _surface_lookup(surfaces)
    groups: list[Any]
    if isinstance(shell_groups, ShellComponent):
        groups = list(shell_groups.faces)
    else:
        groups = list(shell_groups)
    inputs: list[_FaceInput] = []
    for position, group in enumerate(groups):
        if isinstance(group, ShellFaceGroup):
            group_index = group.group
            face_id = group.face_id
            triangles = group.triangles
            provenance = group.provenance
        elif isinstance(group, FaceGroup):
            group_index = position
            face_id = int(group.face_id)
            triangles = tuple(
                (int(triangle[0]), int(triangle[1]), int(triangle[2]))
                for triangle in group.triangles
            )
            provenance = str(group.provenance)
        elif isinstance(group, tuple) and len(group) == 2:
            group_index = int(group[0])
            triangles = tuple(
                (int(triangle[0]), int(triangle[1]), int(triangle[2]))
                for triangle in group[1]
            )
            face_id = group_index
            provenance = "record"
        else:
            raise ExactSolidError(
                "unsupported-surface",
                f"cannot interpret shell group {group!r}",
            )
        surface = surface_map.get(face_id)
        if surface is None:
            raise ExactSolidError(
                "unsupported-surface",
                f"face[{face_id}] has no FaceSurface entry",
            )
        inputs.append(
            _FaceInput(
                group=group_index,
                face_id=face_id,
                provenance=provenance,
                triangles=triangles,
                surface=surface,
            )
        )
    return tuple(inputs)


def _surface_lookup(surfaces: Any) -> dict[int, FaceSurface]:
    if isinstance(surfaces, Mapping):
        return {int(key): value for key, value in surfaces.items()}
    lookup: dict[int, FaceSurface] = {}
    for position, surface in enumerate(surfaces):
        if not isinstance(surface, FaceSurface):
            raise ExactSolidError(
                "unsupported-surface",
                f"surface {position} is not a FaceSurface",
            )
        face_id = getattr(surface, "face_id", position)
        lookup[int(face_id)] = surface
    return lookup


def _plane_equation(surface: FaceSurface) -> tuple[Point, float]:
    params = surface.params
    normal_value = params.get("normal") or params.get("axis")
    normal = _unit(tuple(float(component) for component in normal_value)) if normal_value else None
    if normal is None:
        raise ExactSolidError(
            "unsupported-surface",
            f"face surface {surface.entity!r} has no usable normal",
        )
    origin_value = params.get("origin") or params.get("point")
    if origin_value is not None:
        origin = tuple(float(component) for component in origin_value)
        return normal, _dot(normal, origin)
    offset = params.get("offset")
    if offset is not None:
        return normal, float(offset)
    raise ExactSolidError(
        "unsupported-surface",
        f"face surface {surface.entity!r} has neither origin nor offset",
    )


def _mesh_normal(
    vertices: Sequence[Point], triangles: Sequence[Triangle]
) -> Point:
    total = (0.0, 0.0, 0.0)
    for a, b, c in triangles:
        contribution = _cross(
            _sub(vertices[b], vertices[a]), _sub(vertices[c], vertices[a])
        )
        total = (
            total[0] + contribution[0],
            total[1] + contribution[1],
            total[2] + contribution[2],
        )
    normal = _unit(total)
    if normal is None:
        raise ExactSolidError(
            "face-degenerate-triangle",
            "face group has zero total area",
        )
    return normal


def _projected_area(
    vertices: Sequence[Point], loop: Sequence[int], normal: Point
) -> float:
    reference = _ref_direction(normal)
    frame_v = _cross(normal, reference)
    area = 0.0
    for position in range(len(loop)):
        current = vertices[loop[position]]
        following = vertices[loop[(position + 1) % len(loop)]]
        area += (
            _dot(current, reference) * _dot(following, frame_v)
            - _dot(following, reference) * _dot(current, frame_v)
        )
    return area / 2.0


def _canonical_chain(chain: Sequence[int]) -> tuple[int, ...]:
    """Orient one chain deterministically from both adjacent face uses."""
    canonical = tuple(int(vertex) for vertex in chain)
    reversed_chain = tuple(reversed(canonical))
    if canonical[0] == canonical[-1]:
        return min(canonical, reversed_chain)
    return canonical if canonical[0] <= canonical[-1] else reversed_chain


def _split_closed_chain(chain: Sequence[int]) -> list[tuple[int, ...]]:
    """Split a closed non-conic chain into two open arcs at shared cuts.

    A clamped cubic through a closed loop with coincident endpoints has a
    tangent kink at the seam; splitting the loop at two deterministic
    vertices (identical in both adjacent faces) keeps the interpolants
    open and well conditioned while remaining a valid B-Rep edge split.
    """
    sequence = [int(vertex) for vertex in chain[:-1]]
    count = len(sequence)
    if count < 4 or len(set(sequence)) != count:
        return [tuple(chain)]
    base = min(range(count), key=lambda position: sequence[position])
    rotated = sequence[base:] + sequence[:base]
    if CLOSED_CHAIN_SPLIT_DIRECTION_FREE:
        reversed_rotation = [rotated[0], *reversed(rotated[1:])]
    else:
        reversed_rotation = list(reversed(rotated))
    canonical = (
        rotated if tuple(rotated) <= tuple(reversed_rotation) else reversed_rotation
    )
    cuts = {canonical[0], canonical[count // 2]}
    if len(cuts) != 2:
        return [tuple(chain)]
    positions = [
        position for position, vertex in enumerate(sequence) if vertex in cuts
    ]
    if len(positions) != 2:
        return [tuple(chain)]
    first, second = sorted(positions)
    return [
        tuple(sequence[first:second + 1]),
        tuple(sequence[second:] + sequence[: first + 1]),
    ]


def _axisymmetric_loops(
    points: Mapping[int, Point],
    loop: Sequence[int],
    origin: Point,
    axis: Point,
) -> tuple[float, float]:
    """Return ``(winding, unwrapped_theta_h_area)`` about one axis."""
    reference = _ref_direction(axis)
    second = _cross(axis, reference)
    angles: list[float] = []
    heights: list[float] = []
    for vertex in loop:
        planar = _sub(points[vertex], origin)
        angles.append(math.atan2(_dot(planar, second), _dot(planar, reference)))
        heights.append(_dot(planar, axis))
    unwrapped = [angles[0]]
    for angle in angles[1:]:
        delta = angle - (unwrapped[-1] % (2.0 * math.pi))
        while delta > math.pi:
            delta -= 2.0 * math.pi
        while delta < -math.pi:
            delta += 2.0 * math.pi
        unwrapped.append(unwrapped[-1] + delta)
    closing = angles[0] - (unwrapped[-1] % (2.0 * math.pi))
    while closing > math.pi:
        closing -= 2.0 * math.pi
    while closing < -math.pi:
        closing += 2.0 * math.pi
    winding = unwrapped[-1] + closing - unwrapped[0]
    area = 0.0
    count = len(loop)
    for position in range(count):
        next_position = (position + 1) % count
        theta_a = unwrapped[position]
        theta_b = (
            unwrapped[next_position]
            if next_position != 0
            else unwrapped[-1] + closing
        )
        area += theta_a * heights[next_position] - theta_b * heights[position]
    return winding, area / 2.0


def _classify_axisymmetric_loops(
    loops: Sequence[LoopTopology],
    points: Mapping[int, Point],
    origin: Point,
    axis: Point,
    face_id: int,
    label: str,
) -> list[LoopTopology]:
    """Classify the bounds of a cylindrical or conical face.

    A 360-degree periodic face (two full rings, optionally with local
    lateral-hole rims) has no outer bound: every wire is a ``FACE_BOUND``
    and OpenCASCADE accepts it.  A single-loop patch (fillets, partial
    faces) keeps the outer-bound role.  Anything else falls back to the
    unwrapped ``(theta, h)`` signed area, the axisymmetric analogue of
    the planar loop frame.  A cone shares this parameterization with a
    cylinder; only the radial law differs, so the same roles apply.
    """
    if len(loops) == 1:
        return [dataclasses.replace(loops[0], is_outer=True)]
    classified: list[LoopTopology] = []
    full_rings = 0
    areas: list[float] = []
    for loop in loops:
        winding, area = _axisymmetric_loops(
            points, loop.vertices, origin, axis
        )
        if abs(abs(winding) - 2.0 * math.pi) <= 0.5:
            full_rings += 1
        areas.append(area)
        classified.append(
            dataclasses.replace(
                loop,
                signed_area=winding if abs(winding) > 1e-9 else area,
            )
        )
    if full_rings:
        ordered = sorted(classified, key=lambda loop: -abs(loop.signed_area))
        return [dataclasses.replace(loop, is_outer=False) for loop in ordered]
    outer_position = max(
        range(len(areas)),
        key=lambda position: abs(areas[position]),
    )
    signs = {
        position: (1 if areas[position] > 0.0 else -1 if areas[position] < 0.0 else 0)
        for position in range(len(areas))
    }
    outer_sign = signs[outer_position]
    for position, sign in signs.items():
        if position != outer_position and sign == outer_sign:
            raise ExactSolidError(
                "loop-role-undecided",
                f"face[{face_id}] has two loops with the same "
                f"unwrapped {label} orientation",
            )
    ordered = sorted(
        classified,
        key=lambda loop: (not loop.is_outer, -abs(loop.signed_area)),
    )
    result: list[LoopTopology] = []
    for loop in ordered:
        outer = loop is classified[outer_position]
        result.append(dataclasses.replace(loop, is_outer=outer))
    return result


def _classify_cylinder_loops(
    loops: Sequence[LoopTopology],
    points: Mapping[int, Point],
    surface: FaceSurface,
    face_id: int,
) -> list[LoopTopology]:
    origin, axis, _ = _cylinder_equation(surface)
    return _classify_axisymmetric_loops(
        loops, points, origin, axis, face_id, "cylinder"
    )


def _classify_cone_loops(
    loops: Sequence[LoopTopology],
    points: Mapping[int, Point],
    surface: FaceSurface,
    face_id: int,
) -> list[LoopTopology]:
    origin, axis, _radius, _semi_angle = _cone_equation(surface)
    return _classify_axisymmetric_loops(
        loops, points, origin, axis, face_id, "cone"
    )


def _unwrap_loop_angles(angles: Sequence[float]) -> tuple[list[float], float]:
    """Unwrap one closed loop; return the values and the closing winding."""
    if not angles:
        return [], 0.0
    unwrapped = [float(angles[0])]
    for angle in angles[1:]:
        delta = math.remainder(float(angle) - unwrapped[-1], 2.0 * math.pi)
        unwrapped.append(unwrapped[-1] + delta)
    closing = math.remainder(float(angles[0]) - unwrapped[-1], 2.0 * math.pi)
    winding = unwrapped[-1] + closing - unwrapped[0]
    return unwrapped, winding


def _sphere_uv(
    center: Point, axis: Point, reference: Point, point: Point
) -> tuple[float, float]:
    """Azimuth/latitude of ``point`` on the emitted spherical placement."""
    second = _cross(axis, reference)
    delta = _sub(point, center)
    axial = _dot(delta, axis)
    radial = _sub(delta, _scale(axis, axial))
    longitude = math.atan2(_dot(radial, second), _dot(radial, reference))
    latitude = math.atan2(axial, _norm(radial))
    return longitude, latitude


def _torus_uv(
    origin: Point,
    axis: Point,
    reference: Point,
    major: float,
    point: Point,
) -> tuple[float, float]:
    """Longitude/tube-angle of ``point`` on the emitted toroidal placement."""
    second = _cross(axis, reference)
    delta = _sub(point, origin)
    axial = _dot(delta, axis)
    radial = _sub(delta, _scale(axis, axial))
    longitude = math.atan2(_dot(radial, second), _dot(radial, reference))
    tube = math.atan2(axial, _norm(radial) - major)
    return longitude, tube


def _classify_periodic_uv_loops(
    loops: Sequence[LoopTopology],
    points: Mapping[int, Point],
    uv: Any,
    face_id: int,
    label: str,
    hole_sign: int = 0,
) -> list[LoopTopology]:
    """Classify the bounds of a doubly-periodic spherical/toroidal face.

    A closed-in-u (sphere band, torus cut by a plane) or closed-in-v
    (torus elbow between two tube circles) wire set has no outer wire in
    the parameter rectangle, exactly like the cylinder 360-degree case:
    every wire is a ``FACE_BOUND`` and OpenCASCADE accepts the face.  A
    patch open in both parameters falls back to the signed area in the
    unwrapped ``(u, v)`` frame.  A full sphere/torus face has no boundary
    wire at all; that is refused earlier with a named seam class because
    the writer cannot synthesize the closing seam.

    ``hole_sign`` is the area sign of a loop that runs around a hole.  When
    every loop has it, the face is the closed surface less those holes and
    no wire is the outer one (a ball cut by two planes).
    """
    if len(loops) == 1:
        return [dataclasses.replace(loops[0], is_outer=True)]
    full_period: list[bool] = []
    areas: list[float] = []
    for loop in loops:
        us: list[float] = []
        vs: list[float] = []
        for vertex in loop.vertices:
            u, v = uv(points[vertex])
            us.append(u)
            vs.append(v)
        unwrapped_u, winding_u = _unwrap_loop_angles(us)
        unwrapped_v, winding_v = _unwrap_loop_angles(vs)
        full = abs(abs(winding_u) - 2.0 * math.pi) <= 0.5 or (
            abs(abs(winding_v) - 2.0 * math.pi) <= 0.5
        )
        full_period.append(full)
        count = len(unwrapped_u)
        area = 0.0
        for position in range(count):
            following = (position + 1) % count
            area += (
                unwrapped_u[position] * unwrapped_v[following]
                - unwrapped_u[following] * unwrapped_v[position]
            )
        areas.append(0.5 * area)
    if any(full_period):
        return [
            dataclasses.replace(loop, is_outer=False) for loop in loops
        ]
    outer_position = max(range(len(areas)), key=lambda i: abs(areas[i]))
    signs = {
        position: (1 if areas[position] > 0.0 else -1 if areas[position] < 0.0 else 0)
        for position in range(len(areas))
    }
    if hole_sign and all(sign == hole_sign for sign in signs.values()):
        return [dataclasses.replace(loop, is_outer=False) for loop in loops]
    outer_sign = signs[outer_position]
    for position, sign in signs.items():
        if position != outer_position and sign == outer_sign:
            raise ExactSolidError(
                "loop-role-undecided",
                f"face[{face_id}] has two {label} loops with the same "
                "unwrapped (u, v) orientation",
            )
    classified = [
        dataclasses.replace(loop, signed_area=areas[position])
        for position, loop in enumerate(loops)
    ]
    ordered = sorted(
        classified,
        key=lambda loop: (not loop.is_outer, -abs(loop.signed_area)),
    )
    result: list[LoopTopology] = []
    for loop in ordered:
        outer = loop is classified[outer_position]
        result.append(dataclasses.replace(loop, is_outer=outer))
    return result


def _classify_sphere_loops(
    loops: Sequence[LoopTopology],
    points: Mapping[int, Point],
    surface: FaceSurface,
    face_id: int,
) -> list[LoopTopology]:
    center, _radius = _sphere_equation(surface)
    axis = (0.0, 0.0, 1.0)
    reference = _ref_direction(axis)
    return _classify_periodic_uv_loops(
        loops,
        points,
        lambda point: _sphere_uv(center, axis, reference, point),
        face_id,
        "sphere",
        hole_sign=-1 if surface.same_sense else 1,
    )


def _classify_torus_loops(
    loops: Sequence[LoopTopology],
    points: Mapping[int, Point],
    surface: FaceSurface,
    face_id: int,
) -> list[LoopTopology]:
    origin, axis, major, _minor = _torus_equation(surface)
    reference = _ref_direction(axis)
    return _classify_periodic_uv_loops(
        loops,
        points,
        lambda point: _torus_uv(origin, axis, reference, major, point),
        face_id,
        "torus",
    )


def _rings_of_a_tube(
    loops: Sequence[LoopTopology],
    points: Mapping[int, Point],
    surface: FaceSurface,
) -> bool:
    """Whether a loop runs right round a B-spline patch that closes on itself.

    A pipe swept along a curve is such a patch.  Like a 360-degree cylinder
    face, it has a ring at each end and no outer bound.
    """
    if surface.entity != "B_SPLINE_SURFACE_WITH_KNOTS":
        return False
    params = surface.params
    grid = params["control_points"]
    borders = (
        zip(grid[0], grid[-1]),
        ((row[0], row[-1]) for row in grid),
    )
    for position, (lane, pairs) in enumerate(zip("uv", borders)):
        if any(_norm(_sub(first, last)) > 1e-6 for first, last in pairs):
            continue
        low, high = (float(params[f"{lane}_knots"][end]) for end in (0, -1))
        turn = 2.0 * math.pi / (high - low)
        for loop in loops:
            angles = [
                turn
                * _spline_surface_nearest(params, points[vertex], span_seeds=True)[
                    position
                ]
                for vertex in loop.vertices
            ]
            if abs(_unwrap_loop_angles(angles)[1]) > math.pi:
                return True
    return False


def _check_cone_apex(points: Sequence[Point], face: _FaceInput) -> None:
    """Refuse a cone face whose apex is an interior singular vertex.

    A fan of triangles around an apex has a single circular boundary
    wire; the cone face would be finite only at a point with no seam edge
    to bound it, and OpenCASCADE rejects that face.  A cone face that
    reaches the apex through a boundary corner (two radial edges) is a
    valid patch and passes.  The fit envelope is included because the
    fitted apex and the decoded vertex carry the same residual.
    Off unless ``CONE_APEX_REFUSE_INTERIOR`` is set (N-471).
    """
    if not CONE_APEX_REFUSE_INTERIOR:
        return
    origin, axis, radius, semi_angle = _cone_equation(face.surface)
    apex = _sub(origin, _scale(axis, radius / math.tan(semi_angle)))
    tolerance = (
        CONE_APEX_TOLERANCE_MM
        + 2.0 * max(0.0, face.surface.max_mm)
    )
    near_apex = {
        int(vertex)
        for triangle in face.triangles
        for vertex in triangle
        if _norm(_sub(points[int(vertex)], apex)) <= tolerance
    }
    if not near_apex:
        return
    boundary = {
        int(vertex)
        for loop in extract_face_boundary_loops(face.triangles)
        for vertex in loop
    }
    interior = near_apex - boundary
    if interior:
        raise ExactSolidError(
            "cone-apex-degenerate",
            f"face[{face.face_id}] CONICAL_SURFACE apex vertex "
            f"{sorted(interior)} is interior to a single boundary loop; "
            "no seam edge can bound it",
        )


def _reverse_loop_topology(loop: LoopTopology) -> LoopTopology:
    """Reverse one closed loop (vertices, edge senses and signed area)."""
    return LoopTopology(
        vertices=tuple(reversed(loop.vertices)),
        edge_uses=tuple(
            (index, not forward)
            for index, forward in reversed(loop.edge_uses)
        ),
        signed_area=-loop.signed_area,
        is_outer=loop.is_outer,
    )


def _closed_sphere_topology(
    points: Sequence[Point], face: _FaceInput, face_index: int
) -> ShellTopology:
    """Topology of a shell that is one closed sphere face (N-473).

    The face has no loop of its own; ``_emit_shell`` writes its meridian
    seam loop from the surface, so the topology carries no edge or corner.
    """
    same_sense, mesh_normal = _face_orientation(
        face.surface, points, face.triangles
    )
    return ShellTopology(
        faces=(
            FaceTopology(
                index=face_index,
                group=face.group,
                face_id=face.face_id,
                surface=face.surface,
                same_sense=same_sense,
                loops=(),
                mesh_normal=mesh_normal,
            ),
        ),
        edges=(),
        positions={},
        corners=(),
        max_refit_mm=0.0,
        max_edge_deviation_mm=0.0,
        signed_volume=signed_volume(points, list(face.triangles)),
    )


def build_shell_topology(
    vertices: Sequence[Sequence[float]],
    shell_groups: Any,
    surfaces: Any,
) -> ShellTopology:
    """Build the canonical edge/vertex/loop topology of one closed shell.

    ``shell_groups`` is a :class:`ShellComponent`, a sequence of
    :class:`FaceGroup`, or a sequence of ``(group_index, triangles)``
    pairs.  ``surfaces`` maps ``face_id`` to :class:`FaceSurface` or is
    a sequence aligned with ``shell_groups``.

    Raises :class:`ExactSolidError` with a metric refusal class instead
    of returning a partially valid topology.
    """
    points = tuple(_point(vertex) for vertex in vertices)
    faces = _as_face_inputs(shell_groups, surfaces)
    if not faces:
        raise ExactSolidError("no-closed-shell", "shell has no face groups")
    for face in faces:
        if face.surface.entity == "CONICAL_SURFACE":
            _check_cone_apex(points, face)

    face_loops: list[tuple[tuple[int, ...], ...]] = []
    owner: dict[tuple[int, int], int] = {}
    for face_index, face in enumerate(faces):
        if face.surface.entity == "SPHERICAL_SURFACE":
            _sphere_equation(face.surface)
        elif face.surface.entity == "TOROIDAL_SURFACE":
            _torus_equation(face.surface)
        loops = extract_face_boundary_loops(face.triangles)
        if (
            not loops
            and SPHERE_CLOSED_SEAM
            and face.surface.entity == "SPHERICAL_SURFACE"
            and len(faces) == 1
        ):
            return _closed_sphere_topology(points, face, face_index)
        if not loops:
            if face.surface.entity == "SPHERICAL_SURFACE":
                raise ExactSolidError(
                    "sphere-pole-degenerate",
                    f"face[{face.face_id}] SPHERICAL_SURFACE covers the "
                    "closed sphere with no boundary wire; the writer "
                    "cannot synthesize a meridian seam",
                )
            if face.surface.entity == "TOROIDAL_SURFACE":
                raise ExactSolidError(
                    "torus-seam-degenerate",
                    f"face[{face.face_id}] TOROIDAL_SURFACE covers the "
                    "closed torus with no boundary wire; the writer "
                    "cannot synthesize a u/v seam",
                )
            raise ExactSolidError(
                "face-loop-unclosed",
                f"face[{face.face_id}] has no boundary loop",
            )
        for loop in loops:
            for position, start in enumerate(loop):
                end = loop[(position + 1) % len(loop)]
                owner[(start, end)] = face_index
        face_loops.append(loops)

    edge_faces: dict[tuple[int, int], tuple[int, int]] = {}
    for face_index, loops in enumerate(face_loops):
        for loop in loops:
            for position, start in enumerate(loop):
                end = loop[(position + 1) % len(loop)]
                reverse = (end, start)
                neighbor = owner.get(reverse)
                if neighbor is None:
                    raise ExactSolidError(
                        "shell-open",
                        f"face[{faces[face_index].face_id}] edge {start}->{end} "
                        "has no opposite face use",
                    )
                if neighbor == face_index:
                    raise ExactSolidError(
                        "shell-non-manifold",
                        f"face[{faces[face_index].face_id}] edge {start}->{end} "
                        "is used twice by the same face group",
                    )
                key = (min(start, end), max(start, end))
                pair = tuple(sorted((face_index, neighbor)))
                previous = edge_faces.get(key)
                if previous is not None and previous != pair:
                    raise ExactSolidError(
                        "shell-non-manifold",
                        f"edge {key} is shared by faces {previous} and {pair}",
                    )
                edge_faces[key] = pair  # type: ignore[assignment]

    vertex_faces: dict[int, set[int]] = defaultdict(set)
    for (start, end), pair in edge_faces.items():
        vertex_faces[start].update(pair)
        vertex_faces[end].update(pair)

    # Merge consecutive mesh edges of a face loop between vertices where
    # exactly the same two faces meet.  A third face is a corner and ends
    # the chain.  Plane/plane edges merge only when collinear (cp-06);
    # an edge with a curved surface merges along its whole analytic
    # intersection, including a closed 360-degree ring or a lateral-hole
    # rim that has no third-face corner anywhere.
    chain_uses: dict[tuple[tuple[int, ...], tuple[int, int]], int] = {}
    loop_chains: list[list[list[tuple[int, ...]]]] = []
    for face_index, loops in enumerate(face_loops):
        face_chains: list[list[tuple[int, ...]]] = []
        for loop in loops:
            count = len(loop)
            if count < 3:
                raise ExactSolidError(
                    "face-loop-unclosed",
                    f"face[{faces[face_index].face_id}] loop has {count} vertices",
                )
            merge: list[bool] = []
            for position in range(count):
                previous = loop[(position - 1) % count]
                current = loop[position]
                following = loop[(position + 1) % count]
                previous_key = (min(previous, current), max(previous, current))
                following_key = (min(current, following), max(current, following))
                previous_faces = edge_faces[previous_key]
                following_faces = edge_faces[following_key]
                same_faces = (
                    previous_faces == following_faces
                    and vertex_faces[current] == set(previous_faces)
                )
                curved_pair = any(
                    faces[face].surface.entity != "PLANE"
                    for face in previous_faces
                )
                collinear = False
                if same_faces and not curved_pair:
                    direction_a = _sub(points[current], points[previous])
                    direction_b = _sub(points[following], points[current])
                    cross = _cross(direction_a, direction_b)
                    collinear = _norm(cross) <= 1e-9 * max(
                        1.0, _norm(direction_a) * _norm(direction_b)
                    )
                merge.append(same_faces and (curved_pair or collinear))
            chains: list[tuple[int, ...]] = []
            if all(merge):
                break_position = min(
                    range(count), key=lambda position: (loop[position], position)
                )
                closed_loop = [
                    loop[(break_position + offset) % count] for offset in range(count)
                ]
                closed_loop.append(closed_loop[0])
                chains.append(tuple(closed_loop))
            else:
                start_position = next(
                    position for position in range(count) if not merge[position]
                )
                positions = [
                    loop[(start_position + offset) % count]
                    for offset in range(count + 1)
                ]
                chain = [positions[0]]
                for position in range(1, count + 1):
                    vertex = positions[position]
                    chain.append(vertex)
                    merge_at = merge[(start_position + position) % count]
                    if not merge_at:
                        chains.append(tuple(chain))
                        chain = [vertex]
            # A closed non-conic chain (lateral-hole rim, seam-crossing
            # window) is split at two deterministic vertices shared with
            # the adjacent face, so the cubic interpolants stay open.
            processed: list[tuple[int, ...]] = []
            for chain_vertices in chains:
                if chain_vertices[0] != chain_vertices[-1]:
                    processed.append(chain_vertices)
                    continue
                first_key = (
                    min(chain_vertices[0], chain_vertices[1]),
                    max(chain_vertices[0], chain_vertices[1]),
                )
                neighbor = edge_faces[first_key]
                other = (
                    neighbor[0] if neighbor[0] != face_index else neighbor[1]
                )
                entities = {
                    faces[face_index].surface.entity,
                    faces[other].surface.entity,
                }
                if entities in (
                    {"PLANE", "CYLINDRICAL_SURFACE"},
                    {"PLANE", "CONICAL_SURFACE"},
                ):
                    processed.append(chain_vertices)
                else:
                    processed.extend(_split_closed_chain(chain_vertices))
            chains = processed
            face_chains.append(chains)
            for chain_vertices in chains:
                first_key = (
                    min(chain_vertices[0], chain_vertices[1]),
                    max(chain_vertices[0], chain_vertices[1]),
                )
                neighbor = edge_faces[first_key]
                pair = tuple(
                    sorted(
                        (
                            face_index,
                            neighbor[0] if neighbor[0] != face_index else neighbor[1],
                        )
                    )
                )
                canonical = _canonical_chain(chain_vertices)
                key = (canonical, pair)
                chain_uses[key] = chain_uses.get(key, 0) + 1
        loop_chains.append(face_chains)

    for key, count in chain_uses.items():
        if count != 2:
            raise ExactSolidError(
                "shell-non-manifold",
                f"canonical edge {key[0]} is used by {count} face chains",
            )
    canonical_edges = sorted(chain_uses)
    edge_index = {key: index for index, key in enumerate(canonical_edges)}
    edges: list[EdgeTopology] = []
    for index, (chain, pair) in enumerate(canonical_edges):
        edges.append(
            EdgeTopology(
                index=index,
                vertices=chain,
                start=chain[0],
                end=chain[-1],
                line_start=points[chain[0]],
                line_end=points[chain[-1]],
                faces=pair,
            )
        )

    # Which faces meet at every canonical edge endpoint?
    incident: dict[int, set[int]] = defaultdict(set)
    for chain, pair in chain_uses:
        for endpoint in (chain[0], chain[-1]):
            incident[endpoint].update(pair)

    # Refit corners to the analytic intersection of their incident
    # surfaces.  Planes keep the cp-06 exact 3x3 solve; mixed corners go
    # through the dyn-10 truncated-SVD Gauss-Newton so a G1 tangent
    # corner does not slide along its ill-conditioned null direction.
    positions: dict[int, Point] = {
        index: point for index, point in enumerate(points)
    }
    corners = sorted(incident)
    max_refit = 0.0
    for corner in corners:
        face_indices = sorted(incident[corner])
        if len(face_indices) < 3:
            continue
        surfaces = [faces[face_index].surface for face_index in face_indices]
        for face_index, surface in zip(face_indices, surfaces):
            if surface.entity not in _SUPPORTED_ENTITIES:
                raise ExactSolidError(
                    "unsupported-surface",
                    f"face[{faces[face_index].face_id}] is {surface.entity!r}; "
                    "the exact emitter supports PLANE, CYLINDRICAL_SURFACE, "
                    "CONICAL_SURFACE, SPHERICAL_SURFACE and "
                    "TOROIDAL_SURFACE",
                )
        seed = points[corner]
        shift_limit = _corner_shift_limit()
        residual_limit = _corner_residual_limit(surfaces, seed)
        if all(surface.entity == "PLANE" for surface in surfaces):
            # cp-06's exact linear 3x3 path stays byte-compatible: the
            # oblique-cube precision test observes its non-zero ulp
            # refit, while Gauss-Newton would stop at the seed.
            rows: list[Point] = []
            rhs: list[float] = []
            for surface in surfaces:
                normal, offset = _plane_equation(surface)
                if any(abs(_dot(normal, row) - 1.0) < 1e-12 for row in rows):
                    continue
                rows.append(normal)
                rhs.append(offset)
            if len(rows) < 3:
                continue
            solution = _least_squares_planes(rows, rhs)
            if solution is None and _seed_on_surfaces(
                surfaces, seed, residual_limit
            ):
                # The planes are the same up to noise (one flat side cut in
                # pieces): nothing fixes a point on them better than the
                # decoded vertex, which lies on all of them.
                continue
            if solution is None:
                raise ExactSolidError(
                    "corner-refit-degenerate",
                    f"vertex {corner}: incident planes are singular",
                )
            solved = _CornerSolve(
                point=solution,
                residual_mm=max(
                    (
                        abs(_signed_distance_gradient(surface, solution)[0])
                        for surface in surfaces
                    ),
                    default=0.0,
                ),
                seed_residual_mm=max(
                    (
                        abs(_signed_distance_gradient(surface, seed)[0])
                        for surface in surfaces
                    ),
                    default=0.0,
                ),
                shift_mm=_norm(_sub(solution, seed)),
                rank=len(rows),
            )
        else:
            solved = _solve_tangent_corner(
                _solve_corner(surfaces, seed),
                surfaces,
                seed,
                shift_limit,
                residual_limit,
            )
        solution, refusal, action = _accept_corner_refit(
            solved, seed, shift_limit, residual_limit
        )
        if refusal is not None and not _seed_on_surfaces(
            surfaces, seed, residual_limit
        ):
            raise ExactSolidError(
                refusal,
                f"vertex {corner}: refit {action} "
                f"(shift {solved.shift_mm:.6g} mm, "
                f"residual {solved.residual_mm:.6g} mm; limits "
                f"{shift_limit:.6g}/{residual_limit:.6g} mm)",
            )
        displacement = _norm(_sub(solution, seed))
        if not math.isfinite(displacement):
            raise ExactSolidError(
                "corner-refit-non-finite",
                f"vertex {corner}: refit is not finite",
            )
        positions[corner] = solution
        max_refit = max(max_refit, displacement)

    # Analytic-curve endpoints that are not three-face corners (a full
    # circle's single break vertex, a split B-spline rim cut) are
    # projected onto their two incident surfaces too, so the emitted
    # EDGE_CURVE / B-spline endpoints are exactly on S1 cap S2.
    for edge in edges:
        endpoints = (edge.start,) if edge.start == edge.end else (edge.start, edge.end)
        surface_a = faces[edge.faces[0]].surface
        surface_b = faces[edge.faces[1]].surface
        if surface_a.entity == "PLANE" and surface_b.entity == "PLANE":
            continue
        for endpoint in endpoints:
            if len(incident[endpoint]) != 2:
                continue
            seed = positions[endpoint]
            projected = _project_to_intersection(seed, surface_a, surface_b)
            pair = (surface_a, surface_b)
            solved = _CornerSolve(
                point=projected,
                residual_mm=max(
                    (
                        abs(_signed_distance_gradient(surface, projected)[0])
                        for surface in pair
                    ),
                    default=0.0,
                ),
                seed_residual_mm=max(
                    (
                        abs(_signed_distance_gradient(surface, seed)[0])
                        for surface in pair
                    ),
                    default=0.0,
                ),
                shift_mm=_norm(_sub(projected, seed)),
                rank=2,
            )
            solution, refusal, action = _accept_corner_refit(
                solved,
                seed,
                _corner_shift_limit(),
                _corner_residual_limit(pair, seed),
            )
            if refusal is not None and not _seed_on_surfaces(
                pair, seed, _corner_residual_limit(pair, seed)
            ):
                raise ExactSolidError(
                    refusal,
                    f"edge anchor {endpoint}: projection {action} "
                    f"(shift {solved.shift_mm:.6g} mm, "
                    f"residual {solved.residual_mm:.6g} mm)",
                )
            positions[endpoint] = solution
            max_refit = max(max_refit, _norm(_sub(solution, seed)))

    max_edge_deviation = 0.0
    refit_edges: list[EdgeTopology] = []
    for edge in edges:
        line_start = positions[edge.start]
        line_end = positions[edge.end]
        direction = _sub(line_end, line_start)
        length = _norm(direction)
        closed = edge.start == edge.end
        planar_pair = all(
            faces[face_index].surface.entity == "PLANE" for face_index in edge.faces
        )
        if not closed and length == 0.0:
            raise ExactSolidError(
                "corner-refit-exceeded",
                f"edge {edge.index} collapsed to zero length after refit",
            )
        if planar_pair and not closed:
            for vertex in edge.vertices[1:-1]:
                point = positions[vertex]
                offset = _sub(point, line_start)
                parallel = _scale(direction, _dot(offset, direction) / (length * length))
                deviation = _norm(_sub(offset, parallel))
                max_edge_deviation = max(max_edge_deviation, deviation)
                if deviation > EDGE_REFIT_TOLERANCE_MM:
                    raise ExactSolidError(
                        "corner-refit-exceeded",
                        f"edge {edge.index} vertex {vertex} is {deviation:.6g} mm "
                        f"off the refit line (limit {EDGE_REFIT_TOLERANCE_MM:g} mm)",
                    )
        refit_edges.append(
            dataclasses.replace(
                edge,
                line_start=line_start,
                line_end=line_end,
            )
        )

    # Loop classification.  The mesh winding is the solid's outward
    # orientation; the planar face frame is built with u x v = that
    # normal, so the outer boundary has positive signed area and holes
    # negative.  A cylindrical face has no planar outer loop; its full
    # periodic rings, lateral-hole rims and partial patches are handled
    # by `_classify_cylinder_loops`.
    built_faces: list[FaceTopology] = []
    for face_index, face in enumerate(faces):
        same_sense, mesh_normal = _face_orientation(
            face.surface, points, face.triangles
        )
        # A planar bound is classified against the emitted face normal,
        # not the raw area-weighted mesh normal: on a near-degenerate
        # sliver the two can disagree because the fitted plane and the
        # tiny triangle carry different numerical area vectors.  The
        # fitted plane is the surface actually written to STEP.
        loop_normal = mesh_normal
        if (
            BSPLINE_LOOPS_BY_AREA_VECTOR
            and face.surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
        ):
            try:
                loop_normal = _mesh_normal(points, face.triangles)
            except ExactSolidError:
                loop_normal = (
                    mesh_normal if same_sense else _scale(mesh_normal, -1.0)
                )
        if face.surface.entity == "PLANE":
            plane_normal, _plane_offset = _plane_equation(face.surface)
            loop_normal = (
                plane_normal
                if same_sense
                else _scale(plane_normal, -1.0)
            )
        loop_topologies: list[LoopTopology] = []
        for chain_list in loop_chains[face_index]:
            first_chain = chain_list[0]
            loop_vertices = [first_chain[0]]
            for chain_vertices in chain_list:
                loop_vertices.extend(chain_vertices[1:])
            if loop_vertices[-1] == loop_vertices[0]:
                loop_vertices.pop()
            signed_area = _projected_area(points, loop_vertices, loop_normal)
            edge_uses: list[tuple[int, bool]] = []
            for chain_vertices in chain_list:
                first_key = (
                    min(chain_vertices[0], chain_vertices[1]),
                    max(chain_vertices[0], chain_vertices[1]),
                )
                neighbor = edge_faces[first_key]
                pair = tuple(
                    sorted(
                        (
                            face_index,
                            neighbor[0] if neighbor[0] != face_index else neighbor[1],
                        )
                    )
                )
                canonical = _canonical_chain(chain_vertices)
                key = (canonical, pair)
                edge_uses.append(
                    (edge_index[key], tuple(chain_vertices) == canonical)
                )
            loop_topologies.append(
                LoopTopology(
                    vertices=tuple(loop_vertices),
                    edge_uses=tuple(edge_uses),
                    signed_area=signed_area,
                    is_outer=False,
                )
            )
        if not loop_topologies:
            raise ExactSolidError(
                "loop-role-undecided",
                f"face[{face.face_id}] has no loop",
            )
        if (
            face.surface.entity == "PLANE"
            and max(loop.signed_area for loop in loop_topologies) <= 0.0
        ):
            # Every bound of this sliver lies on the wrong side of its
            # fitted plane normal (a refit can invert a tiny triangle).
            # Reversing the whole wire restores FACE_OUTER_BOUND's
            # positive-area contract without changing the face's
            # outward sense.
            loop_topologies = [
                _reverse_loop_topology(loop) for loop in loop_topologies
            ]
        if face.surface.entity == "CYLINDRICAL_SURFACE":
            classified = _classify_cylinder_loops(
                loop_topologies, points, face.surface, face.face_id
            )
        elif face.surface.entity == "CONICAL_SURFACE":
            classified = _classify_cone_loops(
                loop_topologies, points, face.surface, face.face_id
            )
        elif face.surface.entity == "SPHERICAL_SURFACE":
            classified = _classify_sphere_loops(
                loop_topologies,
                points,
                dataclasses.replace(face.surface, same_sense=same_sense),
                face.face_id,
            )
        elif face.surface.entity == "TOROIDAL_SURFACE":
            classified = _classify_torus_loops(
                loop_topologies, points, face.surface, face.face_id
            )
        elif face.surface.entity == "SURFACE_OF_REVOLUTION":
            params = face.surface.params
            origin = tuple(float(value) for value in params["origin"])
            axis = tuple(float(value) for value in params["axis"])
            classified = _classify_axisymmetric_loops(
                loop_topologies,
                points,
                origin,
                axis,
                face.face_id,
                "revolution",
            )

        elif len(loop_topologies) > 1 and _rings_of_a_tube(
            loop_topologies, points, face.surface
        ):
            classified = loop_topologies
        else:
            positive = [loop for loop in loop_topologies if loop.signed_area > 0.0]
            if not positive:
                raise ExactSolidError(
                    "loop-role-undecided",
                    f"face[{face.face_id}] has no positively oriented outer loop",
                )
            outer = max(positive, key=lambda loop: loop.signed_area)
            if len(positive) > 1:
                # Coplanar islands inside a hole need a second
                # FACE_OUTER_BOUND on the same face; the writer refuses
                # rather than emitting an invalid face.
                raise ExactSolidError(
                    "loop-role-undecided",
                    f"face[{face.face_id}] has {len(positive)} positive loops",
                )
            classified = []
            for loop in loop_topologies:
                if loop is outer:
                    classified.append(dataclasses.replace(loop, is_outer=True))
                elif loop.signed_area < 0.0:
                    classified.append(loop)
                else:
                    raise ExactSolidError(
                        "loop-role-undecided",
                        f"face[{face.face_id}] has a non-negative inner loop",
                    )
        classified.sort(key=lambda loop: (not loop.is_outer, -abs(loop.signed_area)))
        built_faces.append(
            FaceTopology(
                index=face_index,
                group=face.group,
                face_id=face.face_id,
                surface=face.surface,
                same_sense=same_sense,
                loops=tuple(classified),
                mesh_normal=mesh_normal,
            )
        )

    faces_sorted = tuple(sorted(built_faces, key=lambda face: face.face_id))
    volume = signed_volume(
        points,
        [triangle for face in faces for triangle in face.triangles],
    )
    return ShellTopology(
        faces=faces_sorted,
        edges=tuple(refit_edges),
        positions=positions,
        corners=tuple(corners),
        max_refit_mm=max_refit,
        max_edge_deviation_mm=max_edge_deviation,
        signed_volume=volume,
    )


# ---------------------------------------------------------------------------
# STEP writer
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class _SurfaceFrame:
    """Emitted STEP placement frame ``(origin, axis, ref_dir, second)``."""

    origin: Point
    axis: Point
    ref_dir: Point
    second: Point


def _emit_point(writer: _Writer, position: Point) -> str:
    coordinates = ",".join(_real(component) for component in position)
    return writer.add("CARTESIAN_POINT", f"CARTESIAN_POINT('',({coordinates}))")


def _emit_direction(writer: _Writer, vector: Point) -> str:
    unit = _unit(vector)
    if unit is None:
        raise ExactSolidError("corner-refit-exceeded", "zero-length STEP direction")
    coordinates = ",".join(_real(component) for component in unit)
    return writer.add("DIRECTION", f"DIRECTION('',({coordinates}))")


def _emit_placement(
    writer: _Writer,
    origin: Point,
    axis: Point,
    reference: Point | None = None,
) -> str:
    """Emit an ``AXIS2_PLACEMENT_3D``.

    The reference direction is free for a PLANE or CYLINDRICAL_SURFACE,
    but an ``ELLIPSE`` is parameterized from its placement's X axis: its
    major axis.  Passing the conic reference here is what keeps the
    emitted ellipse the one the chain vertices lie on (a near-tangent
    plane/cylinder can have a ``10^5``-mm major axis, so an arbitrary
    reference frame put every vertex far off the emitted ellipse and
    inflated whole solids).
    """
    point_ref = _emit_point(writer, origin)
    axis_ref = _emit_direction(writer, axis)
    if reference is None:
        reference_unit = _ref_direction(axis)
    else:
        axis_unit = _unit(axis)
        if axis_unit is None:
            raise ExactSolidError(
                "corner-refit-exceeded", "zero-length placement axis"
            )
        reference_unit = _unit(
            _sub(reference, _scale(axis_unit, _dot(axis_unit, reference)))
        )
        if reference_unit is None:
            raise ExactSolidError(
                "corner-refit-exceeded", "zero-length conic reference direction"
            )
    reference_ref = _emit_direction(writer, reference_unit)
    return writer.add(
        "AXIS2_PLACEMENT_3D",
        f"AXIS2_PLACEMENT_3D('',{point_ref},{axis_ref},{reference_ref})",
    )


def _emit_revolution_profile(
    writer: _Writer,
    profile: Mapping[str, Any],
    origin: Point,
    axis: Point,
    reference: Point | None = None,
) -> str:
    """Emit the meridian generatrix in world coordinates."""
    if reference is None:
        reference_unit = _ref_direction(axis)
    else:
        projected = _sub(reference, _scale(axis, _dot(reference, axis)))
        reference_unit = _unit(projected) or _ref_direction(axis)
    kind = profile.get("kind")
    if kind == "line":
        local_origin = profile["origin"]
        local_direction = profile["direction"]
        start = _add(
            _add(origin, _scale(axis, float(local_origin[0]))),
            _scale(reference_unit, float(local_origin[1])),
        )
        direction = _add(
            _scale(axis, float(local_direction[0])),
            _scale(reference_unit, float(local_direction[1])),
        )
        length = _norm(direction)
        unit_direction = _unit(direction)
        if unit_direction is None or length <= 0.0:
            raise ExactSolidError(
                "revolution-profile-degenerate",
                "revolution line profile has a zero direction",
            )
        point_ref = _emit_point(writer, start)
        direction_ref = _emit_direction(writer, unit_direction)
        vector_ref = writer.add(
            "VECTOR", f"VECTOR('',{direction_ref},{_real(length)})"
        )
        return writer.add("LINE", f"LINE('',{point_ref},{vector_ref})")
    if kind == "circle":
        local_center = profile["center"]
        radius = float(profile["radius"])
        center = _add(
            _add(origin, _scale(axis, float(local_center[0]))),
            _scale(reference_unit, float(local_center[1])),
        )
        normal = _unit(_cross(axis, reference_unit))
        if normal is None:
            raise ExactSolidError(
                "revolution-profile-degenerate",
                "revolution profile plane is degenerate",
            )
        placement = _emit_placement(writer, center, normal, reference_unit)
        return writer.add(
            "CIRCLE", f"CIRCLE('',{placement},{_real(radius)})"
        )
    if kind == "bspline":
        points = _profile_world_control_points(
            profile, origin, axis, reference=reference_unit
        )
        point_refs = [_emit_point(writer, point) for point in points]
        multiplicities = ",".join(
            str(int(value)) for value in profile["multiplicities"]
        )
        knots = ",".join(_real(float(value)) for value in profile["knots"])
        return writer.add(
            "B_SPLINE_CURVE_WITH_KNOTS",
            f"B_SPLINE_CURVE_WITH_KNOTS('',{int(profile['degree'])},"
            f"({','.join(point_refs)}),.UNSPECIFIED.,.F.,.F.,"
            f"({multiplicities}),({knots}),.UNSPECIFIED.)",
        )
    raise ExactSolidError(
        "revolution-profile-degenerate",
        f"unsupported revolution profile kind {kind!r}",
    )


_SURFACE_FORM_ENUM = {
    "planar": ".PLANAR.",
    "cylindrical": ".CYLINDRICAL.",
    "conical": ".CONICAL.",
    "spherical": ".SPHERICAL.",
    "toroidal": ".TOROIDAL.",
    "general": ".UNSPECIFIED.",
    "unspecified": ".UNSPECIFIED.",
}


def _emit_axis1_placement(
    writer: _Writer, origin: Point, axis: Point
) -> str:
    """Emit the ``AXIS1_PLACEMENT`` STEP requires for a revolution axis."""
    point_ref = _emit_point(writer, origin)
    axis_ref = _emit_direction(writer, axis)
    return writer.add(
        "AXIS1_PLACEMENT",
        f"AXIS1_PLACEMENT('',{point_ref},{axis_ref})",
    )


def _largest_angular_gap(
    intervals: Sequence[tuple[float, float]],
) -> tuple[float, float]:
    """Return ``(gap_width, gap_midpoint_rad)`` on ``[0, 2*pi)``."""
    two_pi = 2.0 * math.pi
    if not intervals:
        return two_pi, 0.0
    ordered = sorted(
        (max(0.0, a), min(two_pi, b)) for a, b in intervals if b > a
    )
    if not ordered:
        return two_pi, 0.0
    merged: list[tuple[float, float]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end + 1e-12:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    best_width = -1.0
    best_mid = 0.0
    for index in range(len(merged)):
        cur_end = merged[index][1]
        next_start = (
            merged[index + 1][0]
            if index + 1 < len(merged)
            else merged[0][0] + two_pi
        )
        width = next_start - cur_end
        if width > best_width:
            best_width = width
            best_mid = (cur_end + 0.5 * width) % two_pi
    return max(0.0, best_width), best_mid


def _angle_in_intervals(
    angle: float,
    intervals: Sequence[tuple[float, float]],
    margin: float = 1e-4,
) -> bool:
    two_pi = 2.0 * math.pi
    normalized = angle % two_pi
    for start, end in intervals:
        if start - margin <= normalized <= end + margin:
            return True
        if start - margin < 0.0 and normalized >= start - margin + two_pi:
            return True
        if end + margin > two_pi and normalized <= end + margin - two_pi:
            return True
    return False


def _seam_reference(
    face: FaceTopology,
    topology: ShellTopology,
    sphere_axis: Point | None = None,
) -> Point | None:
    """The placement X axis that aligns a periodic surface's seam safely.

    For ``CYLINDRICAL_SURFACE``, preserves the N-454 / #1282 policy: a closed
    edge's vertex takes the seam, a 2-edge rim with other loops puts the seam
    farthest from the other loops, and a face whose largest loop has 2 edges
    keeps the default axis.

    For ``CONICAL_SURFACE``, ``TOROIDAL_SURFACE``, ``SPHERICAL_SURFACE``, and
    ``SURFACE_OF_REVOLUTION``, chooses a radial X axis in the largest angular
    gap that does not slice interior wire loops (or all loops when the face is
    a partial angular sector).
    """
    entity = face.surface.entity
    if entity == "CYLINDRICAL_SURFACE":
        if max(map(len, (loop.edge_uses for loop in face.loops)), default=0) == 2:
            return None
        origin, axis, _radius = _cylinder_equation(face.surface)

        def radial(vertex: int) -> Point | None:
            offset = _sub(topology.positions[vertex], origin)
            return _unit(_sub(offset, _scale(axis, _dot(offset, axis))))

        for loop in face.loops:
            if len(loop.edge_uses) == 1:
                return radial(topology.edges[loop.edge_uses[0][0]].vertices[0])
        ring = next((loop for loop in face.loops if len(loop.edge_uses) == 2), None)
        if ring is None or len(face.loops) == 1:
            return None
        ends = [topology.edges[index].start for index, _forward in ring.edge_uses]
        ends += [topology.edges[index].end for index, _forward in ring.edge_uses]
        others = [
            radial(corner)
            for loop in face.loops
            if loop is not ring
            for index, _forward in loop.edge_uses
            for corner in (topology.edges[index].start, topology.edges[index].end)
        ]
        return max(
            (radial(vertex) for vertex in dict.fromkeys(ends)),
            key=lambda seam: min(_norm(_sub(seam, other)) for other in others),
        )

    if entity not in {
        "CONICAL_SURFACE",
        "TOROIDAL_SURFACE",
        "SPHERICAL_SURFACE",
        "SURFACE_OF_REVOLUTION",
    } or not face.loops:
        return None

    if entity == "CONICAL_SURFACE":
        origin, axis, _radius, _semi_angle = _cone_equation(face.surface)
    elif entity == "TOROIDAL_SURFACE":
        origin, axis, _major, _minor = _torus_equation(face.surface)
    elif entity == "SPHERICAL_SURFACE":
        origin, _radius = _sphere_equation(face.surface)
        axis = sphere_axis if sphere_axis is not None else _sphere_axis(face, topology)
    else:
        params = face.surface.params
        origin = tuple(float(value) for value in params["origin"])
        axis_unit = _unit(tuple(float(value) for value in params["axis"]))
        if axis_unit is None:
            return None
        axis = axis_unit

    x_ref = _ref_direction(axis)
    y_ref = _cross(axis, x_ref)
    two_pi = 2.0 * math.pi

    def vertex_angle(vertex: int) -> float | None:
        offset = _sub(topology.positions[vertex], origin)
        perp = _sub(offset, _scale(axis, _dot(offset, axis)))
        if _norm(perp) <= 1e-9:
            return None
        return math.atan2(_dot(perp, y_ref), _dot(perp, x_ref)) % two_pi

    all_intervals: list[tuple[float, float]] = []
    interior_intervals: list[tuple[float, float]] = []
    closed_loop_angles: list[float] = []
    has_short_edge = False
    has_axis_vertex = False
    has_large_step = False

    for loop in face.loops:
        target_lists = (
            (all_intervals,) if loop.is_outer else (all_intervals, interior_intervals)
        )
        if len(loop.edge_uses) == 1:
            first_vertex = topology.edges[loop.edge_uses[0][0]].vertices[0]
            angle = vertex_angle(first_vertex)
            if angle is not None:
                closed_loop_angles.append(angle)
        for edge_index, _forward in loop.edge_uses:
            chain = topology.edges[edge_index].vertices
            if len(chain) <= 2:
                has_short_edge = True
            prev_angle: float | None = None
            for vertex in chain:
                angle = vertex_angle(vertex)
                if angle is None:
                    has_axis_vertex = True
                    prev_angle = None
                    continue
                if prev_angle is not None:
                    diff = (angle - prev_angle + math.pi) % two_pi - math.pi
                    if abs(diff) > 0.75 * math.pi:
                        has_large_step = True
                    a = prev_angle
                    b = prev_angle + diff
                    low, high = (a, b) if a <= b else (b, a)
                    if low < 0.0:
                        for bucket in target_lists:
                            bucket.append((low + two_pi, two_pi))
                            bucket.append((0.0, high))
                    elif high > two_pi:
                        for bucket in target_lists:
                            bucket.append((low, two_pi))
                            bucket.append((0.0, high - two_pi))
                    else:
                        for bucket in target_lists:
                            bucket.append((low, high))
                prev_angle = angle

    gap_all, mid_all = _largest_angular_gap(all_intervals)
    chosen: float | None = None
    if interior_intervals:
        if (
            gap_all > 0.05
            and not has_short_edge
            and not has_axis_vertex
            and not has_large_step
        ):
            if _angle_in_intervals(0.0, all_intervals, margin=1e-3):
                chosen = mid_all
        elif _angle_in_intervals(0.0, interior_intervals, margin=1e-3):
            for angle in closed_loop_angles:
                if not _angle_in_intervals(angle, interior_intervals, margin=1e-4):
                    chosen = angle
                    break
            if chosen is None:
                gap_inner, mid_inner = _largest_angular_gap(interior_intervals)
                if gap_inner > 1e-4:
                    chosen = mid_inner
    elif (
        not has_short_edge
        and not has_axis_vertex
        and not has_large_step
        and not (len(face.loops) == 1 and len(face.loops[0].edge_uses) <= 2)
    ):
        if gap_all > 0.05 and _angle_in_intervals(0.0, all_intervals, margin=1e-3):
            chosen = mid_all
        elif closed_loop_angles and _angle_in_intervals(
            0.0, all_intervals, margin=1e-3
        ):
            chosen = closed_loop_angles[0]

    if chosen is None:
        return None
    return _unit(
        _add(_scale(x_ref, math.cos(chosen)), _scale(y_ref, math.sin(chosen)))
    )


def _segment_distance(point: Point, start: Point, end: Point) -> float:
    span = _sub(end, start)
    length = _dot(span, span)
    share = _dot(_sub(point, start), span) / length if length > 0.0 else 0.0
    return _norm(_sub(point, _add(start, _scale(span, min(1.0, max(0.0, share))))))


def _sphere_axis(face: FaceTopology, topology: ShellTopology) -> Point:
    """The placement axis of a sphere: +Z, unless a loop runs near its poles.

    Any axis gives the same sphere, but OCCT can fill the wrong side of a loop
    that crosses a pole.  Then the axis with its poles farthest from the loops
    is used.
    """

    if face.surface.entity != "SPHERICAL_SURFACE" or not face.loops:
        return SPHERE_AXES[0]
    center, radius = _sphere_equation(face.surface)
    chains = [
        [topology.positions[vertex] for vertex in (*loop.vertices, loop.vertices[0])]
        for loop in face.loops
    ]

    def clearance(axis: Point) -> float:
        poles = (_add(center, _scale(axis, sign * radius)) for sign in (1.0, -1.0))
        return min(
            _segment_distance(pole, start, end)
            for pole in poles
            for chain in chains
            for start, end in itertools.pairwise(chain)
        )

    if clearance(SPHERE_AXES[0]) > SPHERE_POLE_CLEARANCE * radius:
        return SPHERE_AXES[0]
    return max(SPHERE_AXES, key=clearance)


def _surface_frame(
    surface: FaceSurface,
    seam: Point | None = None,
    sphere_axis: Point = SPHERE_AXES[0],
) -> _SurfaceFrame:
    """Compute the exact ``(origin, axis, ref_dir, second)`` frame emitted by ``_emit_surface``."""

    def make_frame(origin: Point, axis: Point, ref: Point | None) -> _SurfaceFrame:
        axis_unit = _unit(axis) or (0.0, 0.0, 1.0)
        if ref is None:
            ref_unit = _ref_direction(axis_unit)
        else:
            projected = _sub(ref, _scale(axis_unit, _dot(axis_unit, ref)))
            ref_unit = _unit(projected) or _ref_direction(axis_unit)
        return _SurfaceFrame(
            origin=origin,
            axis=axis_unit,
            ref_dir=ref_unit,
            second=_cross(axis_unit, ref_unit),
        )

    if surface.entity == "PLANE":
        normal, offset = _plane_equation(surface)
        return make_frame(_scale(normal, offset), normal, None)
    if surface.entity == "CYLINDRICAL_SURFACE":
        origin, axis, _radius = _cylinder_equation(surface)
        return make_frame(origin, axis, seam)
    if surface.entity == "CONICAL_SURFACE":
        origin, axis, radius, semi_angle = _cone_equation(surface)
        if radius <= 0.0:
            shift = 1.0 / math.tan(semi_angle)
            origin = _add(origin, _scale(axis, shift))
        return make_frame(origin, axis, seam)
    if surface.entity == "SPHERICAL_SURFACE":
        center, _radius = _sphere_equation(surface)
        return make_frame(center, sphere_axis, seam)
    if surface.entity == "TOROIDAL_SURFACE":
        origin, axis, _major, _minor = _torus_equation(surface)
        return make_frame(origin, axis, seam)
    if surface.entity == "SURFACE_OF_REVOLUTION":
        params = surface.params
        origin = tuple(float(value) for value in params["origin"])
        axis = tuple(float(value) for value in params["axis"])
        return make_frame(origin, axis, seam)
    return _SurfaceFrame(
        origin=(0.0, 0.0, 0.0),
        axis=(0.0, 0.0, 1.0),
        ref_dir=(1.0, 0.0, 0.0),
        second=(0.0, 1.0, 0.0),
    )


def _emit_surface(
    writer: _Writer,
    surface: FaceSurface,
    seam: Point | None = None,
    sphere_axis: Point = SPHERE_AXES[0],
) -> str:
    """Emit the surface of one ``ADVANCED_FACE``.

    ``seam`` is the placement X axis of a periodic surface (``None``: the default).
    """
    if surface.entity == "PLANE":
        normal, offset = _plane_equation(surface)
        # STEP's PLANE passes through the AXIS2_PLACEMENT_3D location;
        # ``n . x = offset`` gives ``offset * n`` as that point.  Using
        # ``-offset * n`` (the convention for ``n . x + d = 0``) would
        # move every face by twice its signed distance from the origin.
        origin = _scale(normal, offset)
        placement = _emit_placement(writer, origin, normal)
        return writer.add("PLANE", f"PLANE('',{placement})")
    if surface.entity == "CYLINDRICAL_SURFACE":
        origin, axis, radius = _cylinder_equation(surface)
        placement = _emit_placement(writer, origin, axis, seam)
        return writer.add(
            "CYLINDRICAL_SURFACE",
            f"CYLINDRICAL_SURFACE('',{placement},{_real(radius)})",
        )
    if surface.entity == "CONICAL_SURFACE":
        origin, axis, radius, semi_angle = _cone_equation(surface)
        if radius <= 0.0:
            # AP214's radius is a positive length; a fitted apex origin
            # (radius exactly zero) is the same infinite cone seen from
            # one reference plane farther along the axis.
            shift = 1.0 / math.tan(semi_angle)
            origin = _add(origin, _scale(axis, shift))
            radius = 1.0
        placement = _emit_placement(writer, origin, axis, seam)
        return writer.add(
            "CONICAL_SURFACE",
            f"CONICAL_SURFACE('',{placement},{_real(radius)},"
            f"{_real(semi_angle)})",
        )
    if surface.entity == "SPHERICAL_SURFACE":
        center, radius = _sphere_equation(surface)
        # Any placement axis is a valid sphere parameterization.
        placement = _emit_placement(writer, center, sphere_axis, seam)
        return writer.add(
            "SPHERICAL_SURFACE",
            f"SPHERICAL_SURFACE('',{placement},{_real(radius)})",
        )
    if surface.entity == "TOROIDAL_SURFACE":
        origin, axis, major, minor = _torus_equation(surface)
        placement = _emit_placement(writer, origin, axis, seam)
        return writer.add(
            "TOROIDAL_SURFACE",
            f"TOROIDAL_SURFACE('',{placement},{_real(major)},"
            f"{_real(minor)})",
        )
    if surface.entity == "SURFACE_OF_REVOLUTION":
        params = surface.params
        origin = tuple(float(value) for value in params["origin"])
        axis = tuple(float(value) for value in params["axis"])
        profile = params["profile"]
        placement = _emit_axis1_placement(writer, origin, axis)
        curve = _emit_revolution_profile(
            writer, profile, origin, axis, reference=seam
        )
        # Part 21 lists the inherited ``swept_curve`` before the
        # subtype's own ``axis_position`` (the order CATIA writes).
        return writer.add(
            "SURFACE_OF_REVOLUTION",
            f"SURFACE_OF_REVOLUTION('',{curve},{placement})",
        )
    if surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
        params = surface.params
        u_degree = int(params["u_degree"])
        v_degree = int(params["v_degree"])
        grid = [
            [_emit_point(writer, tuple(float(value) for value in point)) for point in row]
            for row in params["control_points"]
        ]
        grid_text = "(" + ",".join(
            "(" + ",".join(point for point in row) + ")" for row in grid
        ) + ")"
        u_mults = "(" + ",".join(
            str(int(value)) for value in params["u_multiplicities"]
        ) + ")"
        v_mults = "(" + ",".join(
            str(int(value)) for value in params["v_multiplicities"]
        ) + ")"
        u_knots = "(" + ",".join(
            _real(float(value)) for value in params["u_knots"]
        ) + ")"
        v_knots = "(" + ",".join(
            _real(float(value)) for value in params["v_knots"]
        ) + ")"
        form_name = params.get("surface_form")
        form = _SURFACE_FORM_ENUM.get(
            str(form_name).lower() if form_name else "", ".UNSPECIFIED."
        )
        u_closed = ".T." if params.get("u_closed") else ".F."
        v_closed = ".T." if params.get("v_closed") else ".F."
        weights = params.get("weights")
        if weights is None:
            return writer.add(
                "B_SPLINE_SURFACE_WITH_KNOTS",
                f"B_SPLINE_SURFACE_WITH_KNOTS('',{u_degree},{v_degree},"
                f"{grid_text},{form},{u_closed},{v_closed},.F.,"
                f"{u_mults},{v_mults},{u_knots},{v_knots},.UNSPECIFIED.)",
            )
        weights_text = "(" + ",".join(
            "(" + ",".join(_real(float(value)) for value in row) + ")"
            for row in weights
        ) + ")"
        return writer.add(
            "B_SPLINE_SURFACE_WITH_KNOTS",
            "( BOUNDED_SURFACE() "
            f"B_SPLINE_SURFACE({u_degree},{v_degree},{grid_text},"
            f"{form},{u_closed},{v_closed},.F.) "
            f"B_SPLINE_SURFACE_WITH_KNOTS({u_mults},{v_mults},"
            f"{u_knots},{v_knots},.UNSPECIFIED.) "
            "GEOMETRIC_REPRESENTATION_ITEM() "
            f"RATIONAL_B_SPLINE_SURFACE({weights_text}) "
            "REPRESENTATION_ITEM('') SURFACE() )",
        )
    raise ExactSolidError(
        "unsupported-surface",
        f"{surface.entity!r}: the exact emitter supports PLANE, "
        "CYLINDRICAL_SURFACE, CONICAL_SURFACE, SPHERICAL_SURFACE and "
        "TOROIDAL_SURFACE",
    )


def _emit_curve_geometry(
    writer: _Writer, curve: EdgeCurveGeometry
) -> str:
    """Emit the 3D curve of an ``EDGE_CURVE`` (no pcurves)."""
    if curve.kind == "LINE":
        if curve.direction is None:
            raise ExactSolidError(
                "corner-refit-exceeded", "line edge has no direction"
            )
        length = _norm(_sub(curve.end, curve.start))
        if length <= 0.0:
            raise ExactSolidError(
                "corner-refit-exceeded", "line edge has zero length"
            )
        direction_ref = _emit_direction(writer, curve.direction)
        vector_ref = writer.add(
            "VECTOR", f"VECTOR('',{direction_ref},{_real(length)})"
        )
        point_ref = _emit_point(writer, curve.start)
        return writer.add("LINE", f"LINE('',{point_ref},{vector_ref})")
    if curve.kind in {"CIRCLE", "ELLIPSE"}:
        if (
            curve.center is None
            or curve.axis is None
            or curve.reference is None
            or curve.semi_axis_1 is None
        ):
            raise ExactSolidError(
                "corner-refit-exceeded", f"{curve.kind} edge is incomplete"
            )
        # An ELLIPSE is parameterized from the placement's X axis; use
        # its major direction so the emitted conic is the chain's one.
        placement = _emit_placement(
            writer, curve.center, curve.axis, curve.reference
        )
        if curve.kind == "CIRCLE":
            return writer.add(
                "CIRCLE",
                f"CIRCLE('',{placement},{_real(curve.semi_axis_1)})",
            )
        if curve.semi_axis_2 is None:
            raise ExactSolidError(
                "corner-refit-exceeded", "ELLIPSE edge has no minor axis"
            )
        return writer.add(
            "ELLIPSE",
            f"ELLIPSE('',{placement},{_real(curve.semi_axis_1)},"
            f"{_real(curve.semi_axis_2)})",
        )
    if curve.kind == "B_SPLINE":
        point_refs = [
            _emit_point(writer, point) for point in curve.control_points
        ]
        multiplicities = ",".join(
            str(int(value)) for value in curve.multiplicities
        )
        knots = ",".join(_real(value) for value in curve.knots)
        return writer.add(
            "B_SPLINE_CURVE_WITH_KNOTS",
            f"B_SPLINE_CURVE_WITH_KNOTS('',{curve.degree},"
            f"({','.join(point_refs)}),.UNSPECIFIED.,.F.,.F.,"
            f"({multiplicities}),({knots}),.UNSPECIFIED.)",
        )
    raise ExactSolidError(
        "edge-spline-exceeded",
        f"{curve.kind}: no edge curve emitter",
    )


def _surface_periods(
    surface: FaceSurface,
) -> tuple[float | None, float | None, float, float]:
    """Return ``(u_period, v_period, u_min, v_min)`` for ``surface``."""
    two_pi = 2.0 * math.pi
    if surface.entity in {
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
    }:
        return two_pi, None, 0.0, 0.0
    if surface.entity == "SURFACE_OF_REVOLUTION":
        profile = surface.params.get("profile", {})
        if isinstance(profile, Mapping) and profile.get("kind") == "circle":
            return two_pi, two_pi, 0.0, 0.0
        return two_pi, None, 0.0, 0.0
    if surface.entity == "TOROIDAL_SURFACE":
        return two_pi, two_pi, 0.0, 0.0
    if surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
        params = surface.params
        u_knots = params["u_knots"]
        v_knots = params["v_knots"]
        u_min = float(u_knots[0])
        v_min = float(v_knots[0])
        u_period = float(u_knots[-1]) - u_min if params.get("u_closed") else None
        v_period = float(v_knots[-1]) - v_min if params.get("v_closed") else None
        return u_period, v_period, u_min, v_min
    return None, None, 0.0, 0.0


def _bspline_has_unmarked_seam(params: Mapping[str, Any]) -> bool:
    """True when a B-spline has coinciding opposite borders without closed flag."""
    grid = params.get("control_points")
    if not grid or len(grid) < 2 or len(grid[0]) < 2:
        return False
    nu = len(grid)
    nv = len(grid[0])
    if not params.get("u_closed"):
        indices = (0, nv // 2, nv - 1)
        if all(
            _norm(
                _sub(
                    tuple(float(c) for c in grid[0][j]),
                    tuple(float(c) for c in grid[-1][j]),
                )
            )
            <= 1e-4
            for j in indices
        ):
            return True
    if not params.get("v_closed"):
        indices = (0, nu // 2, nu - 1)
        if all(
            _norm(
                _sub(
                    tuple(float(c) for c in grid[i][0]),
                    tuple(float(c) for c in grid[i][-1]),
                )
            )
            <= 1e-4
            for i in indices
        ):
            return True
    return False


def _surface_uv_bspline_warm(
    params: dict[str, Any],
    point: Point,
    seed_uv: tuple[float, float] | None = None,
    tol_mm: float = 1e-4,
) -> tuple[float, float]:
    """Fast warm-started Gauss-Newton UV projection onto a B-spline surface."""
    u_knots = params["u_knots"]
    v_knots = params["v_knots"]
    u_lo, u_hi = float(u_knots[0]), float(u_knots[-1])
    v_lo, v_hi = float(v_knots[0]), float(v_knots[-1])
    accept_mm = max(1e-5, tol_mm)
    if seed_uv is not None:
        u = min(u_hi, max(u_lo, float(seed_uv[0])))
        v = min(v_hi, max(v_lo, float(seed_uv[1])))
        sample = _spline_surface_evaluate(params, u, v)
        dist = _norm(_sub(sample, point))
        damping = 1e-6
        converged = dist <= 1e-9
        for _ in range(8):
            if dist <= 1e-9:
                converged = True
                break
            su, sv = _spline_surface_derivatives(params, u, v)
            delta = _sub(sample, point)
            a = _dot(su, su) * (1.0 + damping)
            b = _dot(su, sv)
            c = _dot(sv, sv) * (1.0 + damping)
            f1 = _dot(delta, su)
            f2 = _dot(delta, sv)
            det = a * c - b * b
            if det <= 1e-30:
                break
            du = -(f1 * c - f2 * b) / det
            dv = -(f2 * a - f1 * b) / det
            u_next = min(u_hi, max(u_lo, u + du))
            v_next = min(v_hi, max(v_lo, v + dv))
            next_sample = _spline_surface_evaluate(params, u_next, v_next)
            next_dist = _norm(_sub(next_sample, point))
            if next_dist < dist:
                step = abs(u_next - u) + abs(v_next - v)
                u, v, sample, dist = u_next, v_next, next_sample, next_dist
                damping = max(damping * 0.1, 1e-12)
                if step <= 1e-9:
                    converged = True
                    break
            else:
                damping *= 10.0
                if damping > 1e4:
                    converged = True
                    break
        if dist <= accept_mm or (converged and dist <= 2.0 * accept_mm):
            return u, v
    u, v, _pt, dist = _spline_surface_nearest(params, point, span_seeds=False)
    if dist > max(1e-4, tol_mm):
        u, v = _spline_surface_nearest(params, point, span_seeds=True)[:2]
    return float(u), float(v)


def _surface_uv(
    surface: FaceSurface,
    frame: _SurfaceFrame,
    point: Point,
    *,
    seed_uv: tuple[float, float] | None = None,
    tol_mm: float = 1e-4,
) -> tuple[float, float]:
    """Inverse ISO-10303-42 / OCCT surface parameterization ``(u, v)`` of ``point``."""
    two_pi = 2.0 * math.pi
    delta = _sub(point, frame.origin)
    x = _dot(delta, frame.ref_dir)
    y = _dot(delta, frame.second)
    z = _dot(delta, frame.axis)
    if surface.entity == "PLANE":
        return x, y
    if surface.entity == "CYLINDRICAL_SURFACE":
        return math.atan2(y, x) % two_pi, z
    if surface.entity == "CONICAL_SURFACE":
        _origin, _axis, _radius, semi_angle = _cone_equation(surface)
        return math.atan2(y, x) % two_pi, z / math.cos(semi_angle)
    if surface.entity == "SPHERICAL_SURFACE":
        _center, radius = _sphere_equation(surface)
        sine = max(-1.0, min(1.0, z / radius)) if radius > 0.0 else 0.0
        return math.atan2(y, x) % two_pi, math.asin(sine)
    if surface.entity == "TOROIDAL_SURFACE":
        _origin, _axis, major, _minor = _torus_equation(surface)
        u = math.atan2(y, x) % two_pi
        rho = math.hypot(x, y)
        v = math.atan2(z, rho - major) % two_pi
        return u, v
    if surface.entity == "SURFACE_OF_REVOLUTION":
        from catpart.brep.revolution import profile_nearest as _profile_nearest

        u = math.atan2(y, x) % two_pi
        rho = math.hypot(x, y)
        profile = surface.params["profile"]
        if profile.get("kind") == "circle":
            center = profile["center"]
            delta_h = z - float(center[0])
            delta_r = rho - float(center[1])
            v = math.atan2(-delta_h, delta_r) % two_pi
            return u, v
        v, _pt, _tan, _dist = _profile_nearest(profile, z, rho)
        return u, float(v)
    if surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
        return _surface_uv_bspline_warm(
            surface.params,
            point,
            seed_uv=seed_uv,
            tol_mm=max(tol_mm, surface.max_mm),
        )
    return 0.0, 0.0


def _surface_evaluate_uv(
    surface: FaceSurface,
    frame: _SurfaceFrame,
    u: float,
    v: float,
) -> Point:
    """Evaluate ISO-10303-42 / OCCT surface ``S(u, v)`` in world coordinates."""
    if surface.entity == "PLANE":
        return _add(
            frame.origin,
            _add(_scale(frame.ref_dir, u), _scale(frame.second, v)),
        )
    radial = _add(_scale(frame.ref_dir, math.cos(u)), _scale(frame.second, math.sin(u)))
    if surface.entity == "CYLINDRICAL_SURFACE":
        _origin, _axis, radius = _cylinder_equation(surface)
        return _add(
            frame.origin,
            _add(_scale(radial, radius), _scale(frame.axis, v)),
        )
    if surface.entity == "CONICAL_SURFACE":
        _origin, _axis, radius, semi_angle = _cone_equation(surface)
        if radius <= 0.0:
            radius = 1.0
        r = radius + v * math.sin(semi_angle)
        z = v * math.cos(semi_angle)
        return _add(frame.origin, _add(_scale(radial, r), _scale(frame.axis, z)))
    if surface.entity == "SPHERICAL_SURFACE":
        _center, radius = _sphere_equation(surface)
        return _add(
            frame.origin,
            _add(
                _scale(radial, radius * math.cos(v)),
                _scale(frame.axis, radius * math.sin(v)),
            ),
        )
    if surface.entity == "TOROIDAL_SURFACE":
        _origin, _axis, major, minor = _torus_equation(surface)
        r = major + minor * math.cos(v)
        z = minor * math.sin(v)
        return _add(frame.origin, _add(_scale(radial, r), _scale(frame.axis, z)))
    if surface.entity == "SURFACE_OF_REVOLUTION":
        profile = surface.params["profile"]
        kind = profile.get("kind")
        if kind == "circle":
            center = profile["center"]
            radius = float(profile["radius"])
            height = float(center[0]) - radius * math.sin(v)
            rad = float(center[1]) + radius * math.cos(v)
        elif kind == "line":
            orig = profile["origin"]
            direction = profile["direction"]
            dh = float(direction[0])
            dr = float(direction[1])
            length = math.hypot(dh, dr)
            if length > 1e-15:
                height = float(orig[0]) + v * (dh / length)
                rad = float(orig[1]) + v * (dr / length)
            else:
                height, rad = float(orig[0]), float(orig[1])
        else:
            height, rad = _profile_evaluate(profile, v)
        return _add(
            frame.origin,
            _add(_scale(frame.axis, height), _scale(radial, rad)),
        )
    if surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
        return _spline_surface_evaluate(surface.params, u, v)
    return frame.origin


def _unwrap_uv_chain(
    uv_points: Sequence[tuple[float, float]],
    u_period: float | None = None,
    v_period: float | None = None,
    *,
    u_min: float = 0.0,
    v_min: float = 0.0,
    anchor: tuple[float, float] | None = None,
) -> list[tuple[float, float]]:
    """Seam-aware 2D parameter unwrapper for periodic surfaces and closed B-splines."""
    if not uv_points:
        return []
    result: list[tuple[float, float]] = [(float(uv_points[0][0]), float(uv_points[0][1]))]
    for raw_u, raw_v in uv_points[1:]:
        u = float(raw_u)
        v = float(raw_v)
        prev_u, prev_v = result[-1]
        if u_period is not None and u_period > 0.0:
            u += round((prev_u - u) / u_period) * u_period
        if v_period is not None and v_period > 0.0:
            v += round((prev_v - v) / v_period) * v_period
        result.append((u, v))
    u_shift = 0.0
    v_shift = 0.0
    if u_period is not None and u_period > 0.0:
        if anchor is not None:
            u_shift = round((anchor[0] - result[0][0]) / u_period) * u_period
        else:
            mid_u = 0.5 * (min(p[0] for p in result) + max(p[0] for p in result))
            u_shift = -math.floor((mid_u - u_min) / u_period) * u_period
    if v_period is not None and v_period > 0.0:
        if anchor is not None:
            v_shift = round((anchor[1] - result[0][1]) / v_period) * v_period
        else:
            mid_v = 0.5 * (min(p[1] for p in result) + max(p[1] for p in result))
            v_shift = -math.floor((mid_v - v_min) / v_period) * v_period
    if u_shift != 0.0 or v_shift != 0.0:
        result = [(u + u_shift, v + v_shift) for u, v in result]
    return result


def _curve_parameter_domain(
    curve: EdgeCurveGeometry,
) -> tuple[float, float, Any]:
    """Return ``(t_first, t_last, eval_3d)`` matching the emitted STEP 3D curve."""
    if curve.kind == "LINE":
        delta = _sub(curve.end, curve.start)
        length = _norm(delta)
        direction = (
            _unit(curve.direction)
            if curve.direction is not None
            else (_unit(delta) or (1.0, 0.0, 0.0))
        )
        if direction is None:
            direction = (1.0, 0.0, 0.0)
        if _dot(direction, delta) < 0.0:
            return (
                -length,
                0.0,
                lambda t: _add(curve.start, _scale(direction, t)),
            )
        return (
            0.0,
            length,
            lambda t: _add(curve.start, _scale(direction, t)),
        )
    if curve.kind in {"CIRCLE", "ELLIPSE"}:
        assert curve.center is not None
        assert curve.axis is not None
        assert curve.reference is not None
        assert curve.semi_axis_1 is not None
        a = curve.semi_axis_1
        b = curve.semi_axis_2 if curve.semi_axis_2 is not None else a
        center = curve.center
        ref = curve.reference
        second = _cross(curve.axis, ref)
        two_pi = 2.0 * math.pi

        def snap_angle(point: Point) -> float:
            angle = (
                _angular_parameter(
                    point,
                    center,
                    curve.axis,
                    ref,
                    a if curve.kind == "ELLIPSE" else None,
                    b if curve.kind == "ELLIPSE" else None,
                )
                % two_pi
            )
            if angle >= two_pi - 1e-12 or angle < 0.0:
                return 0.0
            return angle

        if curve.closed:
            t_v = snap_angle(curve.start)
            t_first, t_last = t_v, t_v + two_pi
        else:
            t_a = snap_angle(curve.start)
            t_b = snap_angle(curve.end)
            if curve.same_sense:
                t_first = t_a
                t_last = t_b + (two_pi if t_b <= t_a else 0.0)
            else:
                t_first = t_b
                t_last = t_a + (two_pi if t_a <= t_b else 0.0)
        return (
            t_first,
            t_last,
            lambda t: _add(
                center,
                _add(_scale(ref, a * math.cos(t)), _scale(second, b * math.sin(t))),
            ),
        )
    if curve.kind == "B_SPLINE":
        expanded = expand_knots(curve.knots, curve.multiplicities)
        t_first = float(curve.knots[0])
        t_last = float(curve.knots[-1])
        return (
            t_first,
            t_last,
            lambda t: _evaluate_spline(
                curve.control_points, curve.degree, expanded, t
            ),
        )
    raise ExactSolidError(
        "edge-spline-exceeded", f"{curve.kind}: unsupported pcurve domain"
    )


def _needs_pcurves(
    curve: EdgeCurveGeometry,
    surface_a: FaceSurface,
    frame_a: _SurfaceFrame,
    surface_b: FaceSurface,
    frame_b: _SurfaceFrame,
) -> bool:
    """Selective policy: emit PCURVEs on seams, B-spline/torus/sphere, and cylinder ellipses."""
    if curve.closed and curve.kind == "CIRCLE":
        return False
    for surface in (surface_a, surface_b):
        if surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS" and _bspline_has_unmarked_seam(
            surface.params
        ):
            return False
    always_pcurve = {
        "B_SPLINE_SURFACE_WITH_KNOTS",
        "TOROIDAL_SURFACE",
        "SPHERICAL_SURFACE",
    }
    if surface_a.entity in always_pcurve or surface_b.entity in always_pcurve:
        return True
    if curve.kind == "ELLIPSE" and (
        surface_a.entity == "CYLINDRICAL_SURFACE"
        or surface_b.entity == "CYLINDRICAL_SURFACE"
    ):
        return True
    for surface, frame in ((surface_a, frame_a), (surface_b, frame_b)):
        u_period, v_period, u_min, v_min = _surface_periods(surface)
        if u_period is None and v_period is None:
            continue
        t0, t1, eval_3d = _curve_parameter_domain(curve)
        n_check = 3 if curve.kind == "LINE" else 5
        samples = [
            eval_3d(t0 + (t1 - t0) * i / float(n_check - 1)) for i in range(n_check)
        ]
        raw_uvs = [_surface_uv(surface, frame, point) for point in samples]
        unwrapped = _unwrap_uv_chain(
            raw_uvs, u_period, v_period, u_min=u_min, v_min=v_min
        )
        if u_period is not None and u_period > 0.0:
            us = [p[0] for p in unwrapped]
            on_seam = all(
                min(abs(u - u_min), abs(u - (u_min + u_period))) <= 1e-4
                for u in us
            )
            crosses_seam = math.floor((min(us) - u_min) / u_period) != math.floor(
                (max(us) - u_min) / u_period
            )
            if on_seam or crosses_seam:
                return True
        if v_period is not None and v_period > 0.0:
            vs = [p[1] for p in unwrapped]
            on_seam = all(
                min(abs(v - v_min), abs(v - (v_min + v_period))) <= 1e-4
                for v in vs
            )
            crosses_seam = math.floor((min(vs) - v_min) / v_period) != math.floor(
                (max(vs) - v_min) / v_period
            )
            if on_seam or crosses_seam:
                return True
    return False


def _interpolate_spline_2d(
    uv_points: Sequence[tuple[float, float]],
    parameters: Sequence[float],
    degree: int = 3,
) -> tuple[tuple[tuple[float, float], ...], tuple[float, ...], tuple[int, ...]] | None:
    """Clamped 2D B-spline interpolating ``uv_points`` at exact ``parameters``."""
    count = len(uv_points)
    if count < degree + 1:
        return None
    t_min = float(parameters[0])
    t_max = float(parameters[-1])
    if not math.isfinite(t_min) or not math.isfinite(t_max) or t_max <= t_min:
        return None
    knots = [t_min] * (degree + 1)
    for index in range(1, count - degree):
        knots.append(sum(parameters[index : index + degree]) / float(degree))
    knots.extend([t_max] * (degree + 1))
    rows: list[dict[int, float]] = []
    for parameter in parameters:
        span = find_span(count, degree, parameter, knots)
        start, values = basis(span, parameter, degree, knots)
        row: dict[int, float] = {}
        for offset, value in enumerate(values):
            if value != 0.0:
                row[start + offset] = value
        rows.append(row)
    solution = _solve_banded(
        rows,
        [
            [point[0] for point in uv_points],
            [point[1] for point in uv_points],
            [0.0] * count,
        ],
        degree,
    )
    if solution is None:
        return None
    controls = tuple((row[0], row[1]) for row in solution)
    distinct: list[float] = []
    mults: list[int] = []
    for value in knots:
        if distinct and abs(value - distinct[-1]) <= 1e-12:
            mults[-1] += 1
        else:
            distinct.append(value)
            mults.append(1)
    return controls, tuple(distinct), tuple(mults)


def _emit_point_2d(writer: _Writer, uv: tuple[float, float]) -> str:
    return writer.add(
        "CARTESIAN_POINT",
        f"CARTESIAN_POINT('',({_real(uv[0])},{_real(uv[1])}))",
    )


_PcurveFit = tuple[
    tuple[tuple[float, float], ...],
    tuple[float, ...],
    tuple[int, ...],
]


def _fit_pcurve_2d(
    curve: EdgeCurveGeometry,
    surface: FaceSurface,
    frame: _SurfaceFrame,
    anchor: tuple[float, float] | None = None,
    *,
    uv_cache: dict[tuple[float, float, float], tuple[float, float]] | None = None,
) -> _PcurveFit | None:
    """Fit a validated 2D B-spline pcurve on ``(surface, frame)`` or return ``None``."""
    is_bspline_surf = surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    if is_bspline_surf and _bspline_has_unmarked_seam(surface.params):
        return None
    t0, t1, eval_3d = _curve_parameter_domain(curve)
    span = t1 - t0
    if not math.isfinite(span) or span <= 1e-15:
        return None
    u_period, v_period, u_min, v_min = _surface_periods(surface)
    if curve.kind == "LINE":
        base_count = 9
    elif curve.kind == "B_SPLINE":
        base_count = max(9, min(17, len(curve.control_points) + 1))
    else:
        base_count = 13
    max_samples = 33 if is_bspline_surf else 65
    base_err = max(surface.max_mm, curve.max_deviation_mm)
    tolerance = min(RELAXED_SPLINE_TOLERANCE_MM, max(2e-4, 2.0 * base_err))
    target_tolerance = min(tolerance, max(5e-5, base_err))

    if is_bspline_surf:
        u_knots = surface.params["u_knots"]
        v_knots = surface.params["v_knots"]
        bs_u_lo, bs_u_hi = float(u_knots[0]), float(u_knots[-1])
        bs_v_lo, bs_v_hi = float(v_knots[0]), float(v_knots[-1])
        bs_u_closed = bool(surface.params.get("u_closed"))
        bs_v_closed = bool(surface.params.get("v_closed"))
        bs_u_span = max(bs_u_hi - bs_u_lo, 1e-9)
        bs_v_span = max(bs_v_hi - bs_v_lo, 1e-9)
    else:
        bs_u_lo = bs_u_hi = bs_v_lo = bs_v_hi = 0.0
        bs_u_closed = bs_v_closed = True
        bs_u_span = bs_v_span = 1.0

    def uv_out_of_bounds(u: float, v: float) -> bool:
        if not math.isfinite(u) or not math.isfinite(v):
            return True
        if is_bspline_surf:
            if not bs_u_closed and (u < bs_u_lo - 1e-6 or u > bs_u_hi + 1e-6):
                return True
            if not bs_v_closed and (v < bs_v_lo - 1e-6 or v > bs_v_hi + 1e-6):
                return True
        return False

    def has_singularity(raw_uvs: Sequence[tuple[float, float]]) -> bool:
        if surface.entity == "SPHERICAL_SURFACE":
            half_pi = 0.5 * math.pi
            return any(abs(abs(v) - half_pi) <= 1e-4 for _u, v in raw_uvs)
        if surface.entity == "CONICAL_SURFACE":
            _origin, _axis, radius, semi_angle = _cone_equation(surface)
            if radius <= 0.0:
                radius = 1.0
            sin_a = math.sin(semi_angle)
            return any(radius + v * sin_a <= 1e-4 for _u, v in raw_uvs)
        if surface.entity == "TOROIDAL_SURFACE":
            _origin, _axis, major, minor = _torus_equation(surface)
            if major <= minor + 1e-4:
                return True
            return any(major + minor * math.cos(v) <= 1e-4 for _u, v in raw_uvs)
        return False

    def has_uv_jump(unwrapped: Sequence[tuple[float, float]]) -> bool:
        if not is_bspline_surf or len(unwrapped) < 2:
            return False
        for (u0, v0), (u1, v1) in zip(unwrapped, unwrapped[1:]):
            if not bs_u_closed and abs(u1 - u0) > 0.35 * bs_u_span:
                return True
            if not bs_v_closed and abs(v1 - v0) > 0.35 * bs_v_span:
                return True
        return False

    def sample_initial(
        count: int,
    ) -> tuple[list[float], list[Point], list[tuple[float, float]], list[tuple[float, float]]] | None:
        params = [t0 + span * i / float(count - 1) for i in range(count)]
        points_3d = [eval_3d(t) for t in params]
        raw_uvs: list[tuple[float, float]] = []
        for idx, point in enumerate(points_3d):
            if is_bspline_surf:
                cached = uv_cache.get(point) if uv_cache is not None else None
                if cached is not None:
                    raw_uvs.append(cached)
                    continue
                if idx > 0:
                    if idx >= 2:
                        seed = (
                            2.0 * raw_uvs[-1][0] - raw_uvs[-2][0],
                            2.0 * raw_uvs[-1][1] - raw_uvs[-2][1],
                        )
                    else:
                        seed = raw_uvs[-1]
                    uv = _surface_uv(
                        surface, frame, point, seed_uv=seed, tol_mm=tolerance
                    )
                else:
                    uv = _surface_uv(surface, frame, point, tol_mm=tolerance)
                if uv_cache is not None and (idx == 0 or idx == count - 1):
                    uv_cache[point] = uv
                raw_uvs.append(uv)
            else:
                raw_uvs.append(
                    _surface_uv(surface, frame, point, tol_mm=tolerance)
                )
        if has_singularity(raw_uvs):
            return None
        unwrapped = _unwrap_uv_chain(
            raw_uvs,
            u_period,
            v_period,
            u_min=u_min,
            v_min=v_min,
            anchor=anchor,
        )
        if any(uv_out_of_bounds(u, v) for u, v in unwrapped) or has_uv_jump(unwrapped):
            return None
        return params, points_3d, raw_uvs, unwrapped

    def refine_samples(
        old_params: list[float],
        old_points: list[Point],
        old_raw: list[tuple[float, float]],
    ) -> tuple[list[float], list[Point], list[tuple[float, float]], list[tuple[float, float]]] | None:
        new_params: list[float] = []
        new_points: list[Point] = []
        new_raw: list[tuple[float, float]] = []
        for i in range(len(old_params) - 1):
            new_params.append(old_params[i])
            new_points.append(old_points[i])
            new_raw.append(old_raw[i])
            t_mid = 0.5 * (old_params[i] + old_params[i + 1])
            pt_mid = eval_3d(t_mid)
            seed_mid = (
                (
                    0.5 * (old_raw[i][0] + old_raw[i + 1][0]),
                    0.5 * (old_raw[i][1] + old_raw[i + 1][1]),
                )
                if is_bspline_surf
                else None
            )
            uv_mid = _surface_uv(
                surface, frame, pt_mid, seed_uv=seed_mid, tol_mm=tolerance
            )
            new_params.append(t_mid)
            new_points.append(pt_mid)
            new_raw.append(uv_mid)
        new_params.append(old_params[-1])
        new_points.append(old_points[-1])
        new_raw.append(old_raw[-1])
        if has_singularity(new_raw):
            return None
        unwrapped = _unwrap_uv_chain(
            new_raw,
            u_period,
            v_period,
            u_min=u_min,
            v_min=v_min,
            anchor=anchor,
        )
        if any(uv_out_of_bounds(u, v) for u, v in unwrapped) or has_uv_jump(unwrapped):
            return None
        return new_params, new_points, new_raw, unwrapped

    sampled = sample_initial(base_count)
    if sampled is None:
        return None
    params, points_3d, raw_uvs, uvs = sampled

    # Check for exact linear UV path (e.g. plane lines, cylinder circles/generatrices).
    du = uvs[-1][0] - uvs[0][0]
    dv = uvs[-1][1] - uvs[0][1]
    dist_uv = math.hypot(du, dv)
    if dist_uv > 1e-12:
        linear_err = max(
            math.hypot(
                uvs[i][0] - (uvs[0][0] + du * (params[i] - t0) / span),
                uvs[i][1] - (uvs[0][1] + dv * (params[i] - t0) / span),
            )
            for i in range(len(params))
        )
        if linear_err <= 1e-9:
            worst_lin = 0.0
            lin_ok = True
            for i in range(len(params)):
                p_surf = _surface_evaluate_uv(surface, frame, uvs[i][0], uvs[i][1])
                worst_lin = max(worst_lin, _norm(_sub(p_surf, points_3d[i])))
                if worst_lin > tolerance:
                    lin_ok = False
                    break
            if lin_ok:
                for i in range(len(params) - 1):
                    t_mid = 0.5 * (params[i] + params[i + 1])
                    frac = (t_mid - t0) / span
                    u_mid = uvs[0][0] + du * frac
                    v_mid = uvs[0][1] + dv * frac
                    if uv_out_of_bounds(u_mid, v_mid):
                        lin_ok = False
                        break
                    p_surf = _surface_evaluate_uv(surface, frame, u_mid, v_mid)
                    worst_lin = max(worst_lin, _norm(_sub(p_surf, eval_3d(t_mid))))
                    if worst_lin > tolerance:
                        lin_ok = False
                        break
            if lin_ok and worst_lin <= tolerance:
                p0 = uvs[0]
                p1 = (uvs[0][0] + du / 3.0, uvs[0][1] + dv / 3.0)
                p2 = (uvs[0][0] + 2.0 * du / 3.0, uvs[0][1] + 2.0 * dv / 3.0)
                p3 = uvs[-1]
                return (p0, p1, p2, p3), (t0, t1), (4, 4)

    # General case: clamped 2D cubic B-spline parameterized on exact [t0, t1].
    fitted: _PcurveFit | None = None
    worst_3d = math.inf
    for _attempt in range(3):
        candidate = _interpolate_spline_2d(uvs, params, degree=3)
        if candidate is None:
            return None
        controls, distinct_knots, mults = candidate
        u_vals = [pt[0] for pt in uvs]
        v_vals = [pt[1] for pt in uvs]
        u_margin = 0.25 * max(max(u_vals) - min(u_vals), 1e-3) + 1e-2
        v_margin = 0.25 * max(max(v_vals) - min(v_vals), 1e-3) + 1e-2
        u_lo_box, u_hi_box = min(u_vals) - u_margin, max(u_vals) + u_margin
        v_lo_box, v_hi_box = min(v_vals) - v_margin, max(v_vals) + v_margin
        controls_ok = all(
            not uv_out_of_bounds(cu, cv)
            and u_lo_box <= cu <= u_hi_box
            and v_lo_box <= cv <= v_hi_box
            for cu, cv in controls
        )
        expanded = expand_knots(distinct_knots, mults)
        worst_3d = 0.0
        if controls_ok:
            for i in range(len(params)):
                p_surf = _surface_evaluate_uv(surface, frame, uvs[i][0], uvs[i][1])
                worst_3d = max(worst_3d, _norm(_sub(p_surf, points_3d[i])))
            if worst_3d > tolerance:
                # Data points themselves do not lie on the surface within tolerance;
                # subdividing further cannot improve the surface residual.
                return None
            for i in range(len(params) - 1):
                t_mid = 0.5 * (params[i] + params[i + 1])
                span_idx = find_span(len(controls), 3, t_mid, expanded)
                start_idx, basis_vals = basis(span_idx, t_mid, 3, expanded)
                u_mid = sum(
                    controls[start_idx + off][0] * val
                    for off, val in enumerate(basis_vals)
                )
                v_mid = sum(
                    controls[start_idx + off][1] * val
                    for off, val in enumerate(basis_vals)
                )
                if uv_out_of_bounds(u_mid, v_mid):
                    controls_ok = False
                    worst_3d = math.inf
                    break
                p_surf = _surface_evaluate_uv(surface, frame, u_mid, v_mid)
                worst_3d = max(worst_3d, _norm(_sub(p_surf, eval_3d(t_mid))))
                if worst_3d > tolerance and len(params) >= max_samples:
                    break
        else:
            worst_3d = math.inf
        fitted = candidate if controls_ok else None
        if controls_ok and worst_3d <= target_tolerance:
            break
        if len(params) >= max_samples or _attempt >= 2:
            break
        resampled = refine_samples(params, points_3d, raw_uvs)
        if resampled is None:
            return None
        params, points_3d, raw_uvs, uvs = resampled

    if fitted is None or worst_3d > tolerance:
        return None
    return fitted


def _write_pcurve_2d_curve(writer: _Writer, fitted: _PcurveFit) -> str:
    controls, distinct_knots, mults = fitted
    point_refs = [_emit_point_2d(writer, pt) for pt in controls]
    mult_text = ",".join(str(int(value)) for value in mults)
    knot_text = ",".join(_real(value) for value in distinct_knots)
    return writer.add(
        "B_SPLINE_CURVE_WITH_KNOTS",
        f"B_SPLINE_CURVE_WITH_KNOTS('',3,({','.join(point_refs)}),"
        f".UNSPECIFIED.,.F.,.F.,({mult_text}),({knot_text}),.UNSPECIFIED.)",
    )


def _emit_pcurve_2d_curve(
    writer: _Writer,
    curve: EdgeCurveGeometry,
    surface: FaceSurface,
    frame: _SurfaceFrame,
    anchor: tuple[float, float] | None = None,
) -> str | None:
    """Fit and emit the 2D curve of a ``PCURVE`` on ``(surface, frame)``."""
    fitted = _fit_pcurve_2d(curve, surface, frame, anchor)
    if fitted is None:
        return None
    return _write_pcurve_2d_curve(writer, fitted)


def _emit_pcurve(
    writer: _Writer,
    surface_ref: str,
    curve_2d_ref: str,
) -> str:
    context_ref = writer.context_2d()
    def_repr = writer.add(
        "DEFINITIONAL_REPRESENTATION",
        f"DEFINITIONAL_REPRESENTATION('',({curve_2d_ref}),{context_ref})",
    )
    return writer.add("PCURVE", f"PCURVE('',{surface_ref},{def_repr})")


def _emit_edge_curve(
    writer: _Writer,
    edge: EdgeTopology,
    curve: EdgeCurveGeometry,
    vertex_refs: Mapping[int, str],
    *,
    surface_pair: tuple[
        tuple[str, FaceSurface, _SurfaceFrame, tuple[float, float] | None],
        tuple[str, FaceSurface, _SurfaceFrame, tuple[float, float] | None],
    ]
    | None = None,
    prefitted_pcurves: tuple[_PcurveFit, _PcurveFit] | None = None,
    allow_pcurves: bool = True,
) -> str:
    geometry_ref = _emit_curve_geometry(writer, curve)
    if (
        allow_pcurves
        and surface_pair is not None
        and edge.faces[0] != edge.faces[1]
    ):
        (ref_a, surf_a, frame_a, anchor_a), (ref_b, surf_b, frame_b, anchor_b) = (
            surface_pair
        )
        fit_pair = prefitted_pcurves
        if fit_pair is None and _needs_pcurves(curve, surf_a, frame_a, surf_b, frame_b):
            fit_a = _fit_pcurve_2d(curve, surf_a, frame_a, anchor_a)
            fit_b = (
                _fit_pcurve_2d(curve, surf_b, frame_b, anchor_b)
                if fit_a is not None
                else None
            )
            if fit_a is not None and fit_b is not None:
                fit_pair = (fit_a, fit_b)
        if fit_pair is not None:
            c2d_a = _write_pcurve_2d_curve(writer, fit_pair[0])
            c2d_b = _write_pcurve_2d_curve(writer, fit_pair[1])
            pcurve_a = _emit_pcurve(writer, ref_a, c2d_a)
            pcurve_b = _emit_pcurve(writer, ref_b, c2d_b)
            geometry_ref = writer.add(
                "SURFACE_CURVE",
                f"SURFACE_CURVE('',{geometry_ref},({pcurve_a},{pcurve_b}),.CURVE_3D.)",
            )
    sense = ".T." if curve.same_sense else ".F."
    return writer.add(
        "EDGE_CURVE",
        f"EDGE_CURVE('',{vertex_refs[edge.start]},{vertex_refs[edge.end]},"
        f"{geometry_ref},{sense})",
    )


def _audit_shell_wires(topology: ShellTopology) -> None:
    """Refuse a shell whose loops or edge uses cannot close.

    ``build_shell_topology`` assembles each face loop by concatenating
    mesh chains in traversal order; this audit re-walks the *emitted*
    loop uses before a single entity is written.  It is deterministic
    and reads only the in-memory topology: every canonical edge must be
    used exactly twice with one forward and one reverse sense, and every
    loop's oriented edges must chain end-to-start and return to their
    first vertex.  A failure raises the named, fail-closed
    ``shell-wire-unclosed`` refusal instead of writing a ``CLOSED_SHELL``
    the kernel has to reject.
    """
    uses: dict[int, list[bool]] = defaultdict(list)
    for face in topology.faces:
        for loop in face.loops:
            ring: list[int] = []
            for edge_index, forward in loop.edge_uses:
                edge = topology.edges[edge_index]
                uses[edge_index].append(forward)
                chain = edge.vertices if forward else tuple(reversed(edge.vertices))
                if ring and ring[-1] != chain[0]:
                    raise ExactSolidError(
                        "shell-wire-unclosed",
                        f"face[{face.face_id}] loop edge {edge_index} starts "
                        f"at vertex {chain[0]}, not at the previous vertex "
                        f"{ring[-1]}",
                    )
                ring.extend(chain if not ring else chain[1:])
            if not ring or ring[0] != ring[-1]:
                raise ExactSolidError(
                    "shell-wire-unclosed",
                    f"face[{face.face_id}] loop is open at vertex "
                    f"{ring[0] if ring else '?'}",
                )
            if tuple(ring[:-1]) != loop.vertices:
                raise ExactSolidError(
                    "shell-wire-unclosed",
                    f"face[{face.face_id}] loop traversal does not match its "
                    f"{len(loop.vertices)} declared vertices",
                )
    for edge_index, senses in uses.items():
        if len(senses) != 2 or senses.count(True) != 1:
            raise ExactSolidError(
                "shell-wire-unclosed",
                f"edge {edge_index} is used {len(senses)} times with "
                f"{senses.count(True)} forward senses; every canonical edge "
                "needs exactly two uses, one forward and one reverse",
            )


def _emit_sphere_seam_bound(writer: _Writer, surface: FaceSurface) -> str:
    """The meridian seam loop of a closed sphere face (N-473).

    ``_emit_surface`` places a sphere on +Z with +X as its reference, so
    its u = 0 seam is the half circle in the XZ plane through +X.  The
    circle's axis is -Y, which runs it from the south pole (t = -pi/2)
    through +X (t = 0) to the north pole (t = pi/2).
    """
    center, radius = _sphere_equation(surface)
    south = _emit_point(writer, (center[0], center[1], center[2] - radius))
    north = _emit_point(writer, (center[0], center[1], center[2] + radius))
    south_ref = writer.add("VERTEX_POINT", f"VERTEX_POINT('',{south})")
    north_ref = writer.add("VERTEX_POINT", f"VERTEX_POINT('',{north})")
    placement = _emit_placement(
        writer, center, (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)
    )
    circle = writer.add("CIRCLE", f"CIRCLE('',{placement},{_real(radius)})")
    edge = writer.add(
        "EDGE_CURVE",
        f"EDGE_CURVE('',{south_ref},{north_ref},{circle},.T.)",
    )
    forward = writer.add("ORIENTED_EDGE", f"ORIENTED_EDGE('',*,*,{edge},.T.)")
    backward = writer.add("ORIENTED_EDGE", f"ORIENTED_EDGE('',*,*,{edge},.F.)")
    loop = writer.add("EDGE_LOOP", f"EDGE_LOOP('',({forward},{backward}))")
    return writer.add("FACE_OUTER_BOUND", f"FACE_OUTER_BOUND('',{loop},.T.)")


def _rims_through_touching_vertices(
    topology: ShellTopology, curves: Sequence[EdgeCurveGeometry]
) -> list[EdgeCurveGeometry]:
    """Give a full circle that touches a straight edge its exact radius.

    A hole can touch the straight border of its flat face at one point, the
    vertex of the circle.  The fitted radius is off by some 1e-8 mm; when that
    is too long, the circle crosses the border twice and the face is invalid.
    The radius is then the distance from the center to the vertex.
    """
    lines: dict[int, list[Point]] = {}
    for edge, curve in zip(topology.edges, curves):
        if curve.kind == "LINE":
            for corner in (edge.start, edge.end):
                lines.setdefault(corner, []).append(curve.direction)
    result = list(curves)
    for position, (edge, curve) in enumerate(zip(topology.edges, curves)):
        if curve.kind != "CIRCLE" or not curve.closed or edge.start not in lines:
            continue
        spoke = _sub(topology.positions[edge.start], curve.center)
        reach = _norm(spoke)
        if 0.0 < abs(curve.semi_axis_1 - reach) <= RIM_TOUCH_MM and any(
            abs(_dot(direction, spoke)) <= RIM_TOUCH_MM
            and abs(_dot(direction, curve.axis)) <= RIM_TOUCH_MM
            for direction in lines[edge.start]
        ):
            result[position] = dataclasses.replace(
                curve, semi_axis_1=reach, semi_axis_2=reach
            )
    return result


def _emit_shell(
    writer: _Writer,
    topology: ShellTopology,
    store_circles: Sequence[tuple[Sequence[float], float]] = (),
) -> str:
    _audit_shell_wires(topology)
    face_by_index = {face.index: face for face in topology.faces}

    # First pass: collect analytic edge tangents at corners so near-tangent
    # B-spline edges can clamp to adjacent analytic circle/line/ellipse tangents.
    corner_tangents: dict[int, list[Point]] = defaultdict(list)
    initial_curves: list[EdgeCurveGeometry] = []
    for edge in topology.edges:
        surfaces = [face_by_index[index].surface for index in edge.faces]
        chain_points = [topology.positions[vertex] for vertex in edge.vertices]
        curve = _build_edge_curve(
            surfaces[0],
            surfaces[1],
            chain_points,
            topology.positions[edge.start],
            topology.positions[edge.end],
            store_circles,
        )
        initial_curves.append(curve)
        if curve.kind in {"LINE", "CIRCLE", "ELLIPSE"}:
            for corner in (edge.start, edge.end):
                tangent = _edge_analytic_tangent(curve, topology.positions[corner])
                if tangent is not None:
                    corner_tangents[corner].append(tangent)

    curves: list[EdgeCurveGeometry] = []
    for edge, curve in zip(topology.edges, initial_curves):
        if curve.kind == "B_SPLINE" and (
            corner_tangents.get(edge.start) or corner_tangents.get(edge.end)
        ):
            surfaces = [face_by_index[index].surface for index in edge.faces]
            chain_points = [topology.positions[vertex] for vertex in edge.vertices]
            v_start = topology.positions[edge.start]
            v_end = topology.positions[edge.end]
            if _are_tangent(surfaces[0], surfaces[1], v_start) or _are_tangent(
                surfaces[0], surfaces[1], v_end
            ):
                adj_start = corner_tangents.get(edge.start, ())
                adj_end = corner_tangents.get(edge.end, ())
                t_s, t_e = _endpoint_tangents(
                    surfaces[0],
                    surfaces[1],
                    chain_points,
                    v_start,
                    v_end,
                    adjacent_start_tangents=adj_start,
                    adjacent_end_tangents=adj_end,
                )
                if t_s is not None or t_e is not None:
                    with contextlib.suppress(ExactSolidError):
                        candidate = _build_edge_curve(
                            surfaces[0],
                            surfaces[1],
                            chain_points,
                            v_start,
                            v_end,
                            store_circles,
                            adjacent_start_tangents=adj_start,
                            adjacent_end_tangents=adj_end,
                        )
                        if candidate.kind != "B_SPLINE":
                            curve = candidate
                        elif candidate.max_deviation_mm <= curve.max_deviation_mm + 1e-6:
                            orig_len = sum(
                                _norm(_sub(b, a))
                                for a, b in zip(
                                    curve.control_points, curve.control_points[1:]
                                )
                            )
                            cand_len = sum(
                                _norm(_sub(b, a))
                                for a, b in zip(
                                    candidate.control_points,
                                    candidate.control_points[1:],
                                )
                            )
                            if orig_len <= 0.0 or cand_len <= 1.05 * orig_len:
                                _, _, eval_orig = _curve_parameter_domain(curve)
                                _, _, eval_cand = _curve_parameter_domain(candidate)
                                orig_t0, orig_t1 = float(curve.knots[0]), float(curve.knots[-1])
                                cand_t0, cand_t1 = float(candidate.knots[0]), float(candidate.knots[-1])
                                max_shift = max(
                                    _norm(
                                        _sub(
                                            eval_cand(cand_t0 + (cand_t1 - cand_t0) * frac),
                                            eval_orig(orig_t0 + (orig_t1 - orig_t0) * frac),
                                        )
                                    )
                                    for frac in (0.125, 0.25, 0.5, 0.75, 0.875)
                                )
                                if max_shift <= max(5e-4, 2.0 * curve.max_deviation_mm):
                                    curve = candidate
        curves.append(curve)

    curves = _rims_through_touching_vertices(topology, curves)

    # Emit surfaces first so PCURVEs can reference each face's basis surface
    # and use the exact emitted placement frame.
    surface_refs: dict[int, str] = {}
    surface_frames: dict[int, _SurfaceFrame] = {}
    for face in topology.faces:
        sphere_axis = _sphere_axis(face, topology)
        seam = _seam_reference(face, topology, sphere_axis=sphere_axis)
        surface_frames[face.index] = _surface_frame(
            face.surface, seam, sphere_axis
        )
        surface_refs[face.index] = _emit_surface(
            writer,
            face.surface,
            seam,
            sphere_axis,
        )

    # Pre-screen candidate pcurve edges so we only compute UV anchors on
    # periodic faces that actually have at least one edge needing pcurves.
    candidate_pcurve_edges: set[int] = set()
    faces_with_pcurves: set[int] = set()
    for edge_index, (edge, curve) in enumerate(zip(topology.edges, curves)):
        face_a_idx, face_b_idx = edge.faces[0], edge.faces[1]
        if face_a_idx == face_b_idx:
            continue
        face_a = face_by_index[face_a_idx]
        face_b = face_by_index[face_b_idx]
        if _needs_pcurves(
            curve,
            face_a.surface,
            surface_frames[face_a_idx],
            face_b.surface,
            surface_frames[face_b_idx],
        ):
            candidate_pcurve_edges.add(edge_index)
            faces_with_pcurves.add(face_a_idx)
            faces_with_pcurves.add(face_b_idx)

    # Compute per-(face, edge) UV anchors along each loop so consecutive
    # pcurve endpoints agree in UV space on periodic faces.
    pcurve_anchors: dict[tuple[int, int], tuple[float, float]] = {}
    blocked_pcurve_edges: set[int] = set()
    for face in topology.faces:
        if face.index not in faces_with_pcurves:
            continue
        u_period, v_period, u_min, v_min = _surface_periods(face.surface)
        if u_period is None and v_period is None:
            continue
        frame = surface_frames[face.index]
        is_bs = face.surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
        face_ref_uv: tuple[float, float] | None = None
        for loop in face.loops:
            loop_uv: tuple[float, float] | None = None
            loop_start_uv: tuple[float, float] | None = None
            loop_entries: list[tuple[int, tuple[float, float]]] = []
            for edge_index, forward in loop.edge_uses:
                curve = curves[edge_index]
                t0, t1, eval_3d = _curve_parameter_domain(curve)
                raw_pts: list[tuple[float, float]] = []
                for i in range(9):
                    pt = eval_3d(t0 + (t1 - t0) * i / 8.0)
                    seed = raw_pts[-1] if (is_bs and raw_pts) else None
                    raw_pts.append(_surface_uv(face.surface, frame, pt, seed_uv=seed))
                raw_start = raw_pts[0]
                raw_end = raw_pts[-1]
                step_uvs = _unwrap_uv_chain(
                    raw_pts,
                    u_period,
                    v_period,
                    u_min=u_min,
                    v_min=v_min,
                    anchor=face_ref_uv if loop_uv is None else None,
                )
                delta_u = step_uvs[-1][0] - step_uvs[0][0]
                delta_v = step_uvs[-1][1] - step_uvs[0][1]
                along_t = forward == curve.same_sense
                if loop_uv is None:
                    start_t0 = step_uvs[0]
                    loop_start_uv = step_uvs[0] if along_t else step_uvs[-1]
                    loop_uv = step_uvs[-1] if along_t else step_uvs[0]
                    if face_ref_uv is None:
                        face_ref_uv = loop_start_uv
                else:
                    if along_t:
                        aligned = _unwrap_uv_chain(
                            [raw_start],
                            u_period,
                            v_period,
                            u_min=u_min,
                            v_min=v_min,
                            anchor=loop_uv,
                        )[0]
                        start_t0 = aligned
                        loop_uv = (aligned[0] + delta_u, aligned[1] + delta_v)
                    else:
                        aligned_end = _unwrap_uv_chain(
                            [raw_end],
                            u_period,
                            v_period,
                            u_min=u_min,
                            v_min=v_min,
                            anchor=loop_uv,
                        )[0]
                        start_t0 = (
                            aligned_end[0] - delta_u,
                            aligned_end[1] - delta_v,
                        )
                        loop_uv = start_t0
                loop_entries.append((edge_index, start_t0))
            # Verify loop UV closure (allowing exact +/- period wrap for full-circle loops).
            loop_valid = True
            if loop_start_uv is not None and loop_uv is not None:
                err_u = abs(loop_uv[0] - loop_start_uv[0])
                err_v = abs(loop_uv[1] - loop_start_uv[1])
                if u_period is not None and u_period > 0.0:
                    rem_u = abs(err_u - round(err_u / u_period) * u_period)
                    if rem_u > 1e-2:
                        loop_valid = False
                elif err_u > 1e-2:
                    loop_valid = False
                if v_period is not None and v_period > 0.0:
                    rem_v = abs(err_v - round(err_v / v_period) * v_period)
                    if rem_v > 1e-2:
                        loop_valid = False
                elif err_v > 1e-2:
                    loop_valid = False
            if loop_valid:
                for edge_index, start_t0 in loop_entries:
                    pcurve_anchors.setdefault((face.index, edge_index), start_t0)
            else:
                for edge_index, _start_t0 in loop_entries:
                    blocked_pcurve_edges.add(edge_index)

    # Pre-fit candidate pcurves and enforce periodic + B-spline loop UV continuity/coherence.
    bspline_uv_caches: dict[int, dict[tuple[float, float, float], tuple[float, float]]] = {}
    prefitted_edge_pcurves: dict[int, tuple[_PcurveFit, _PcurveFit]] = {}
    for edge_index in candidate_pcurve_edges:
        if edge_index in blocked_pcurve_edges:
            continue
        edge = topology.edges[edge_index]
        curve = curves[edge_index]
        face_a_idx, face_b_idx = edge.faces[0], edge.faces[1]
        face_a = face_by_index[face_a_idx]
        face_b = face_by_index[face_b_idx]
        frame_a = surface_frames[face_a_idx]
        frame_b = surface_frames[face_b_idx]
        cache_a = (
            bspline_uv_caches.setdefault(face_a_idx, {})
            if face_a.surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
            else None
        )
        cache_b = (
            bspline_uv_caches.setdefault(face_b_idx, {})
            if face_b.surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
            else None
        )
        fit_a = _fit_pcurve_2d(
            curve,
            face_a.surface,
            frame_a,
            pcurve_anchors.get((face_a_idx, edge_index)),
            uv_cache=cache_a,
        )
        fit_b = (
            _fit_pcurve_2d(
                curve,
                face_b.surface,
                frame_b,
                pcurve_anchors.get((face_b_idx, edge_index)),
                uv_cache=cache_b,
            )
            if fit_a is not None
            else None
        )
        if fit_a is not None and fit_b is not None:
            prefitted_edge_pcurves[edge_index] = (fit_a, fit_b)

    # Fixed-point pass: ensure no periodic or B-spline loop has mixed/partial
    # pcurves, conflicting multi-loop UV periods, or discontinuous 2D UV endpoints.
    changed = True
    while changed and prefitted_edge_pcurves:
        changed = False
        for face in topology.faces:
            u_period, v_period, u_min, v_min = _surface_periods(face.surface)
            is_bspline_face = face.surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
            is_periodic_face = u_period is not None or v_period is not None
            if not is_periodic_face and not is_bspline_face:
                continue
            has_unpcurved_loop = is_periodic_face and any(
                all(ei not in prefitted_edge_pcurves for ei, _fwd in lp.edge_uses)
                for lp in face.loops
            )
            for loop in face.loops:
                edge_indices = [ei for ei, _fwd in loop.edge_uses]
                if len(edge_indices) <= 1:
                    continue
                present = [ei for ei in edge_indices if ei in prefitted_edge_pcurves]
                if not present:
                    continue
                missing = [ei for ei in edge_indices if ei not in prefitted_edge_pcurves]
                if missing:
                    need_full_loop = is_bspline_face
                    if not need_full_loop and is_periodic_face:
                        for ei in present:
                            fit_pair = prefitted_edge_pcurves[ei]
                            edge = topology.edges[ei]
                            fit = (
                                fit_pair[0]
                                if edge.faces[0] == face.index
                                else fit_pair[1]
                            )
                            for cu, cv in fit[0]:
                                if u_period is not None and (
                                    cu <= u_min + 1e-2
                                    or cu >= u_min + u_period - 1e-2
                                ):
                                    need_full_loop = True
                                    break
                                if v_period is not None and (
                                    cv <= v_min + 1e-2
                                    or cv >= v_min + v_period - 1e-2
                                ):
                                    need_full_loop = True
                                    break
                            if need_full_loop:
                                break
                    if need_full_loop:
                        extra_fits: dict[int, tuple[_PcurveFit, _PcurveFit]] = {}
                        all_filled = True
                        for ei in missing:
                            if ei in blocked_pcurve_edges:
                                all_filled = False
                                break
                            edge = topology.edges[ei]
                            fa_idx, fb_idx = edge.faces[0], edge.faces[1]
                            if fa_idx == fb_idx:
                                all_filled = False
                                break
                            fa = face_by_index[fa_idx]
                            fb = face_by_index[fb_idx]
                            ca = (
                                bspline_uv_caches.setdefault(fa_idx, {})
                                if fa.surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
                                else None
                            )
                            cb = (
                                bspline_uv_caches.setdefault(fb_idx, {})
                                if fb.surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
                                else None
                            )
                            f_a = _fit_pcurve_2d(
                                curves[ei],
                                fa.surface,
                                surface_frames[fa_idx],
                                pcurve_anchors.get((fa_idx, ei)),
                                uv_cache=ca,
                            )
                            f_b = (
                                _fit_pcurve_2d(
                                    curves[ei],
                                    fb.surface,
                                    surface_frames[fb_idx],
                                    pcurve_anchors.get((fb_idx, ei)),
                                    uv_cache=cb,
                                )
                                if f_a is not None
                                else None
                            )
                            if f_a is None or f_b is None:
                                all_filled = False
                                break
                            extra_fits[ei] = (f_a, f_b)
                        if all_filled:
                            prefitted_edge_pcurves.update(extra_fits)
                            missing = []
                            changed = True
                        else:
                            for ei in present:
                                prefitted_edge_pcurves.pop(ei, None)
                                blocked_pcurve_edges.add(ei)
                            changed = True
                            continue
                # On a periodic face with a sibling unpcurved loop (e.g. closed CIRCLE),
                # avoid emitting pcurves shifted outside the base period band.
                if has_unpcurved_loop:
                    shifted_outside = False
                    for ei in present:
                        fit_pair = prefitted_edge_pcurves.get(ei)
                        if fit_pair is None:
                            continue
                        edge = topology.edges[ei]
                        fit = fit_pair[0] if edge.faces[0] == face.index else fit_pair[1]
                        for cu, cv in fit[0]:
                            if u_period is not None and (
                                cu < u_min - 1e-2 or cu > u_min + u_period + 1e-2
                            ):
                                shifted_outside = True
                                break
                            if v_period is not None and (
                                cv < v_min - 1e-2 or cv > v_min + v_period + 1e-2
                            ):
                                shifted_outside = True
                                break
                        if shifted_outside:
                            break
                    if shifted_outside:
                        for ei in edge_indices:
                            prefitted_edge_pcurves.pop(ei, None)
                            blocked_pcurve_edges.add(ei)
                        changed = True
                        continue
                # Verify consecutive fitted pcurve endpoints meet cleanly in UV space.
                if not missing:
                    uv_continuous = True
                    prev_end_uv: tuple[float, float] | None = None
                    first_start_uv: tuple[float, float] | None = None
                    for ei, fwd in loop.edge_uses:
                        fit_pair = prefitted_edge_pcurves[ei]
                        edge = topology.edges[ei]
                        controls = (
                            fit_pair[0][0]
                            if edge.faces[0] == face.index
                            else fit_pair[1][0]
                        )
                        along_t = fwd == curves[ei].same_sense
                        s_uv = controls[0] if along_t else controls[-1]
                        e_uv = controls[-1] if along_t else controls[0]
                        if first_start_uv is None:
                            first_start_uv = s_uv
                        elif prev_end_uv is not None:
                            du = abs(s_uv[0] - prev_end_uv[0])
                            dv = abs(s_uv[1] - prev_end_uv[1])
                            if du > 1e-2 or dv > 1e-2:
                                uv_continuous = False
                                break
                        prev_end_uv = e_uv
                    if (
                        uv_continuous
                        and first_start_uv is not None
                        and prev_end_uv is not None
                    ):
                        err_u = abs(prev_end_uv[0] - first_start_uv[0])
                        err_v = abs(prev_end_uv[1] - first_start_uv[1])
                        if u_period is not None and u_period > 0.0:
                            if abs(err_u - round(err_u / u_period) * u_period) > 1e-2:
                                uv_continuous = False
                        elif err_u > 1e-2:
                            uv_continuous = False
                        if v_period is not None and v_period > 0.0:
                            if abs(err_v - round(err_v / v_period) * v_period) > 1e-2:
                                uv_continuous = False
                        elif err_v > 1e-2:
                            uv_continuous = False
                    if not uv_continuous:
                        for ei in edge_indices:
                            prefitted_edge_pcurves.pop(ei, None)
                            blocked_pcurve_edges.add(ei)
                        changed = True

    vertex_refs: dict[int, str] = {}
    for corner in sorted(topology.positions):
        if corner not in topology.corners:
            continue
        point_ref = _emit_point(writer, topology.positions[corner])
        vertex_refs[corner] = writer.add(
            "VERTEX_POINT", f"VERTEX_POINT('',{point_ref})"
        )
    edge_refs: list[str] = []
    for edge_index, (edge, curve) in enumerate(zip(topology.edges, curves)):
        face_a_idx, face_b_idx = edge.faces[0], edge.faces[1]
        face_a = face_by_index[face_a_idx]
        face_b = face_by_index[face_b_idx]
        prefit = prefitted_edge_pcurves.get(edge_index)
        edge_refs.append(
            _emit_edge_curve(
                writer,
                edge,
                curve,
                vertex_refs,
                surface_pair=(
                    (
                        surface_refs[face_a_idx],
                        face_a.surface,
                        surface_frames[face_a_idx],
                        pcurve_anchors.get((face_a_idx, edge_index)),
                    ),
                    (
                        surface_refs[face_b_idx],
                        face_b.surface,
                        surface_frames[face_b_idx],
                        pcurve_anchors.get((face_b_idx, edge_index)),
                    ),
                ),
                prefitted_pcurves=prefit,
                allow_pcurves=prefit is not None,
            )
        )

    face_refs: list[str] = []
    for face in topology.faces:
        surface_ref = surface_refs[face.index]
        bounds: list[str] = []
        if not face.loops and face.surface.entity == "SPHERICAL_SURFACE":
            bounds.append(_emit_sphere_seam_bound(writer, face.surface))
        for loop in face.loops:
            oriented_refs: list[str] = []
            for edge_index, forward in loop.edge_uses:
                sense = ".T." if forward else ".F."
                oriented_refs.append(
                    writer.add(
                        "ORIENTED_EDGE",
                        f"ORIENTED_EDGE('',*,*,{edge_refs[edge_index]},{sense})",
                    )
                )
            loop_ref = writer.add(
                "EDGE_LOOP", f"EDGE_LOOP('',({','.join(oriented_refs)}))"
            )
            bound_kind = "FACE_OUTER_BOUND" if loop.is_outer else "FACE_BOUND"
            bounds.append(
                writer.add(
                    bound_kind,
                    f"{bound_kind}('',{loop_ref},.T.)",
                )
            )
        provenance = face.surface.provenance
        name = (
            f"face[{face.face_id}] {provenance} "
            f"rms={face.surface.rms_mm:.6g} max={face.surface.max_mm:.6g}"
        )
        sense = ".T." if face.same_sense else ".F."
        face_refs.append(
            writer.add(
                "ADVANCED_FACE",
                f"ADVANCED_FACE('{_step_string(name)}',"
                f"({','.join(bounds)}),{surface_ref},{sense})",
            )
        )
    return writer.add(
        "CLOSED_SHELL", f"CLOSED_SHELL('',({','.join(face_refs)}))"
    )


def _make_export(
    *,
    text: str,
    entity_counts: Mapping[str, int],
    annotations: Sequence[str],
    refusal: str | None,
    faces: Sequence[FaceSurface] = (),
    shell_count: int = 0,
    chord_vol_tol_rel: float = 1e-6,
) -> ExactStepExport:
    return ExactStepExport(
        step_text=text,
        faces=() if refusal is not None else tuple(faces),
        shell_count=0 if refusal is not None else shell_count,
        chord_vol_tol_rel=chord_vol_tol_rel,
        refusal=refusal,
        metadata={
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "entity_counts": dict(entity_counts),
            "annotations": tuple(annotations),
        },
    )


def _refused(
    refusal: str,
    detail: str,
    annotations: Sequence[str] = (),
) -> ExactStepExport:
    return _make_export(
        text="",
        entity_counts={},
        annotations=tuple(annotations) + (detail,),
        refusal=refusal,
    )


def _validate_surface_fit(
    points: Sequence[Point],
    face: ShellFaceGroup,
    surface: FaceSurface,
) -> None:
    """Refuse a curved surface that does not contain its decoded vertices.

    Runs the entity-specific equation pre-check before measuring the worst
    vertex residual against ``EDGE_REFIT_TOLERANCE_MM + 2 * max_mm``.
    Cylinders measure radial distance inline from ``(origin, axis, radius)``
    so vertices on the axis do not trip ``corner-refit-degenerate``, and
    decoded B-splines use span-seeded projection when
    ``BSPLINE_NEAREST_SPAN_SEEDS`` is enabled (N-476).
    """
    entity = surface.entity
    cylinder_eq: tuple[Point, Point, float] | None = None
    if entity == "CYLINDRICAL_SURFACE":
        cylinder_eq = _cylinder_equation(surface)
    elif entity == "CONICAL_SURFACE":
        _cone_equation(surface)
    elif entity == "SPHERICAL_SURFACE":
        _sphere_equation(surface)
    elif entity == "TOROIDAL_SURFACE":
        _torus_equation(surface)

    tolerance = EDGE_REFIT_TOLERANCE_MM + 2.0 * max(0.0, surface.max_mm)
    span_seeded = (
        BSPLINE_NEAREST_SPAN_SEEDS
        and entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    )
    worst = 0.0
    # Triangles share their vertices: measure each one once, in mesh order.
    for vertex in dict.fromkeys(v for triangle in face.triangles for v in triangle):
        point = points[vertex]
        if cylinder_eq is not None:
            origin, axis, radius = cylinder_eq
            planar = _sub(point, origin)
            radial = _norm(_sub(planar, _scale(axis, _dot(planar, axis))))
            distance = abs(radial - radius)
        elif span_seeded:
            signed_distance, _gradient = _bspline_signed_distance_gradient(
                surface.params, point, span_seeds=True
            )
            distance = abs(signed_distance)
        else:
            distance = _surface_distance(point, surface)
        worst = max(worst, distance)
    if worst > tolerance:
        raise ExactSolidError(
            "unsupported-surface",
            f"face[{face.face_id}] {entity} does not contain "
            f"its decoded vertices (max residual {worst:.6g} mm, "
            f"tolerance {tolerance:.6g} mm)",
        )


_validate_curved_fit = _validate_surface_fit


def _profile_curvature(profile: Mapping[str, Any]) -> float:
    """Maximum meridian curvature of a revolution profile."""
    kind = profile.get("kind")
    if kind == "line":
        return 0.0
    if kind == "circle":
        radius = float(profile["radius"])
        return 1.0 / radius if radius > 0.0 else 0.0
    samples: list[tuple[float, float]] = []
    for index in range(65):
        height, radius = _profile_evaluate(profile, index / 64.0)
        samples.append((height, radius))
    curvature = 0.0
    for index in range(1, len(samples) - 1):
        dh0 = samples[index][0] - samples[index - 1][0]
        dr0 = samples[index][1] - samples[index - 1][1]
        dh1 = samples[index + 1][0] - samples[index][0]
        dr1 = samples[index + 1][1] - samples[index][1]
        cross = dh0 * dr1 - dr0 * dh1
        scale = (dh0 * dh0 + dr0 * dr0) ** 1.5
        if scale > 1e-18:
            curvature = max(curvature, abs(cross) / scale)
    return curvature


def _bspline_graph_hessian(
    params: Mapping[str, Any],
) -> tuple[float, float, float, float, float] | None:
    """Physical Hessian and gradient of a fitted graph at the patch centre."""
    frame = params.get("frame") if params.get("weights") is None else None
    if not isinstance(frame, Mapping):
        return None
    origin = tuple(float(value) for value in frame["origin"])
    normal = tuple(float(value) for value in frame["normal"])
    u_span = max(1e-9, float(frame["u_span"]))
    v_span = max(1e-9, float(frame["v_span"]))
    u_center = float(frame["u_min"]) / u_span + 0.5
    v_center = float(frame["v_min"]) / v_span + 0.5
    step = 0.02

    def height(uu: float, vv: float) -> float:
        sample = _spline_surface_evaluate(params, uu, vv)
        return _dot(_sub(sample, origin), normal)

    values = {
        "c": height(u_center, v_center),
        "u+": height(u_center + step, v_center),
        "u-": height(u_center - step, v_center),
        "v+": height(u_center, v_center + step),
        "v-": height(u_center, v_center - step),
        "uv": height(u_center + step, v_center + step),
        "u-v-": height(u_center - step, v_center - step),
        "u+v-": height(u_center + step, v_center - step),
        "u-v+": height(u_center - step, v_center + step),
    }
    z_uu = (
        values["u+"] - 2.0 * values["c"] + values["u-"]
    ) / (step * step * u_span * u_span)
    z_vv = (
        values["v+"] - 2.0 * values["c"] + values["v-"]
    ) / (step * step * v_span * v_span)
    z_uv = (
        values["uv"] - values["u+v-"] - values["u-v+"] + values["u-v-"]
    ) / (4.0 * step * step * u_span * v_span)
    z_u = (values["u+"] - values["u-"]) / (2.0 * step * u_span)
    z_v = (values["v+"] - values["v-"]) / (2.0 * step * v_span)
    return z_uu, z_vv, z_uv, z_u, z_v


def _surface_curvature_bound(
    surface: FaceSurface, points: Sequence[Point]
) -> float:
    """A conservative maximum normal curvature for the chord bound.

    The bound is only used to declare a volume-error envelope; it is not
    part of the exactness claim.  A fitted B-spline carries its graph
    frame, so the Hessian is evaluated in that frame; a revolution uses
    the meridian profile curvature plus the azimuthal ``1/r``.  Anything
    that cannot be measured falls back to half the inverse bbox
    diagonal.
    """
    diagonal = 1.0
    if points:
        low = [min(point[index] for point in points) for index in range(3)]
        high = [max(point[index] for point in points) for index in range(3)]
        diagonal = max(1e-3, _norm(_sub(high, low)))
    if surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
        frame = surface.params.get("frame")
        if isinstance(frame, Mapping):
            origin = tuple(float(value) for value in frame["origin"])
            normal = tuple(float(value) for value in frame["normal"])
            u_span = max(1e-9, float(frame["u_span"]))
            v_span = max(1e-9, float(frame["v_span"]))
            u_min = float(frame["u_min"])
            v_min = float(frame["v_min"])
            u = 0.5
            v = 0.5

            def height(uu: float, vv: float) -> float:
                sample = _spline_surface_evaluate(
                    surface.params,
                    u_min / u_span + uu,
                    v_min / v_span + vv,
                )
                return _dot(_sub(sample, origin), normal)

            step = 0.02
            values = {
                "c": height(u, v),
                "u+": height(u + step, v),
                "u-": height(u - step, v),
                "v+": height(u, v + step),
                "v-": height(u, v - step),
                "uv": height(u + step, v + step),
                "u-v-": height(u - step, v - step),
                "u+v-": height(u + step, v - step),
                "u-v+": height(u - step, v + step),
            }
            z_uu = (
                values["u+"] - 2.0 * values["c"] + values["u-"]
            ) / (step * step * u_span * u_span)
            z_vv = (
                values["v+"] - 2.0 * values["c"] + values["v-"]
            ) / (step * step * v_span * v_span)
            z_uv = (
                values["uv"] - values["u+v-"] - values["u-v+"] + values["u-v-"]
            ) / (4.0 * step * step * u_span * v_span)
            z_u = (values["u+"] - values["u-"]) / (2.0 * step * u_span)
            z_v = (values["v+"] - values["v-"]) / (2.0 * step * v_span)
            denominator = (1.0 + z_u * z_u + z_v * z_v) ** 1.5
            curvature = max(
                abs(z_uu), abs(z_vv), 2.0 * abs(z_uv)
            ) / max(denominator, 1e-12)
            if math.isfinite(curvature) and curvature > 0.0:
                return curvature
        return 2.0 / diagonal
    if surface.entity == "SURFACE_OF_REVOLUTION":
        params = surface.params
        profile = params["profile"]
        heights: list[float] = []
        radii: list[float] = []
        # Sample the profile densely enough to estimate its curvature.
        for index in range(65):
            parameter = index / 64.0
            kind = profile["kind"]
            if kind == "line":
                height = float(profile["origin"][0]) + parameter * float(
                    profile["direction"][0]
                )
                radius = float(profile["origin"][1]) + parameter * float(
                    profile["direction"][1]
                )
            elif kind == "circle":
                center = profile["center"]
                circle_radius = float(profile["radius"])
                height = float(center[0]) + circle_radius * math.sin(parameter)
                radius = float(center[1]) + circle_radius * math.cos(parameter)
            else:
                from catpart.brep.spline_geometry import (
                    curve_evaluate_2d as _curve_evaluate_2d,
                )

                height, radius = _curve_evaluate_2d(
                    {
                        "degree": int(profile["degree"]),
                        "control_points": [
                            (float(point[0]), float(point[1]))
                            for point in profile["control_points"]
                        ],
                        "knots": profile["knots"],
                        "multiplicities": profile["multiplicities"],
                    },
                    parameter,
                )
            heights.append(height)
            radii.append(radius)
        curvature = 0.0
        for index in range(1, len(heights) - 1):
            dh0 = heights[index] - heights[index - 1]
            dr0 = radii[index] - radii[index - 1]
            dh1 = heights[index + 1] - heights[index]
            dr1 = radii[index + 1] - radii[index]
            cross = dh0 * dr1 - dr0 * dh1
            scale = (dh0 * dh0 + dr0 * dr0) ** 1.5
            if scale > 1e-18:
                curvature = max(curvature, abs(cross) / scale)
        positive = [radius for radius in radii if radius > 1e-6]
        if positive:
            curvature = max(curvature, 1.0 / min(positive))
        if curvature > 0.0:
            return curvature
        return 2.0 / diagonal
    return 2.0 / diagonal


def _chord_volume_tolerance(
    solids: Sequence[SolidComponent],
    points: Sequence[Point],
    surface_map: Mapping[int, FaceSurface],
) -> float:
    """Honest relative volume bound for the faceted-vs-exact quadrics.

    The bound sums ``area * (chord sagitta + 2 * vertex residual)`` over
    the lateral triangles and doubles it for safety, and never drops
    below the ``1e-4`` chord floor the validator expects on curved
    solids.  Cylinders and cones share the angular sagitta
    ``rho * (1 - cos(span/2))``; a cone uses the largest radial distance
    of the triangle because its radius grows along the axis.
    """
    bound = 0.0
    mesh_volume = 0.0
    has_curved = False
    for solid in solids:
        shells = (solid.outer, *solid.voids)
        mesh_volume += sum(shell.signed_volume for shell in shells)
        for shell in shells:
            for face in shell.faces:
                surface = surface_map.get(int(face.face_id))
                if surface is None or surface.entity not in {
                    "CYLINDRICAL_SURFACE",
                    "CONICAL_SURFACE",
                    "SPHERICAL_SURFACE",
                    "TOROIDAL_SURFACE",
                    "SURFACE_OF_REVOLUTION",
                    "B_SPLINE_SURFACE_WITH_KNOTS",
                }:
                    continue
                has_curved = True
                if surface.entity in {
                    "SPHERICAL_SURFACE",
                    "TOROIDAL_SURFACE",
                }:
                    residual = 0.0
                    for triangle in face.triangles:
                        for vertex in triangle:
                            residual = max(
                                residual,
                                abs(_surface_distance(points[vertex], surface)),
                            )
                    if surface.entity == "SPHERICAL_SURFACE":
                        _center, radius = _sphere_equation(surface)
                        curvature = 1.0 / radius
                        cap = 2.0 * radius
                    else:
                        _origin, _axis, major, minor = _torus_equation(surface)
                        # The tightest normal/geodesic curvature of a ring
                        # torus is at the inner equator or around the tube.
                        curvature = max(
                            1.0 / minor, 1.0 / max(major - minor, minor)
                        )
                        cap = 2.0 * minor
                    for triangle in face.triangles:
                        a, b, c = (
                            points[triangle[0]],
                            points[triangle[1]],
                            points[triangle[2]],
                        )
                        cross = _cross(_sub(b, a), _sub(c, a))
                        area = 0.5 * _norm(cross)
                        if area == 0.0:
                            continue
                        side_a = _norm(_sub(b, c))
                        side_b = _norm(_sub(c, a))
                        side_c = _norm(_sub(a, b))
                        circumradius = (
                            side_a * side_b * side_c / (2.0 * _norm(cross))
                            if _norm(cross) > 0.0
                            else 0.0
                        )
                        sagitta = min(
                            cap, curvature * circumradius * circumradius
                        )
                        bound += area * (sagitta + 2.0 * residual)
                    continue
                if surface.entity == "SURFACE_OF_REVOLUTION":
                    residual = 0.0
                    for triangle in face.triangles:
                        for vertex in triangle:
                            residual = max(
                                residual,
                                abs(_surface_distance(points[vertex], surface)),
                            )
                    params = surface.params
                    origin = tuple(float(value) for value in params["origin"])
                    axis = tuple(float(value) for value in params["axis"])
                    reference = _ref_direction(axis)
                    second = _cross(axis, reference)
                    meridian_curvature = _profile_curvature(params["profile"])
                    for triangle in face.triangles:
                        a, b, c = (
                            points[triangle[0]],
                            points[triangle[1]],
                            points[triangle[2]],
                        )
                        cross = _cross(_sub(b, a), _sub(c, a))
                        area = 0.5 * _norm(cross)
                        if area == 0.0:
                            continue
                        radial_units: list[Point] = []
                        radii: list[float] = []
                        angles: list[float] = []
                        for point in (a, b, c):
                            height, radius, radial = _meridian_coordinates(
                                point, origin, axis
                            )
                            del height
                            radii.append(radius)
                            if radial is not None:
                                radial_units.append(radial)
                            planar = _sub(point, origin)
                            angles.append(
                                math.atan2(
                                    _dot(planar, second),
                                    _dot(planar, reference),
                                )
                            )
                        angular_span = 0.0
                        for left in range(3):
                            for right in range(left + 1, 3):
                                difference = abs(
                                    _wrap_angle(angles[left] - angles[right])
                                )
                                angular_span = max(
                                    angular_span,
                                    min(
                                        difference,
                                        2.0 * math.pi - difference,
                                    ),
                                )
                        radial_unit = (
                            radial_units[0]
                            if radial_units
                            else reference
                        )
                        meridian_span = 0.0
                        for edge in (
                            _sub(b, a),
                            _sub(c, b),
                            _sub(a, c),
                        ):
                            meridian_span = max(
                                meridian_span,
                                math.hypot(
                                    _dot(edge, axis),
                                    _dot(edge, radial_unit),
                                ),
                            )
                        sagitta = max(radii) * (
                            1.0
                            - math.cos(0.5 * min(angular_span, math.pi))
                        )
                        sagitta += meridian_curvature * (
                            0.5 * meridian_span
                        ) ** 2
                        bound += area * (sagitta + 2.0 * residual)
                    continue
                if surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
                    residual = 0.0
                    for triangle in face.triangles:
                        for vertex in triangle:
                            residual = max(
                                residual,
                                abs(_surface_distance(points[vertex], surface)),
                            )
                    frame = surface.params.get("frame")
                    hessian = _bspline_graph_hessian(surface.params)
                    if isinstance(frame, Mapping) and hessian is not None:
                        u_dir = tuple(float(value) for value in frame["u_dir"])
                        v_dir = tuple(float(value) for value in frame["v_dir"])
                        z_uu, z_vv, z_uv, z_u, z_v = hessian
                        denominator = (
                            1.0 + z_u * z_u + z_v * z_v
                        ) ** 1.5
                        k_uu = abs(z_uu) / denominator
                        k_vv = abs(z_vv) / denominator
                        k_uv = abs(z_uv) / denominator
                        for triangle in face.triangles:
                            a, b, c = (
                                points[triangle[0]],
                                points[triangle[1]],
                                points[triangle[2]],
                            )
                            cross = _cross(_sub(b, a), _sub(c, a))
                            area = 0.5 * _norm(cross)
                            if area == 0.0:
                                continue
                            u_values = [
                                _dot(point, u_dir) for point in (a, b, c)
                            ]
                            v_values = [
                                _dot(point, v_dir) for point in (a, b, c)
                            ]
                            du = max(u_values) - min(u_values)
                            dv = max(v_values) - min(v_values)
                            sagitta = (
                                k_uu * (0.5 * du) ** 2
                                + k_vv * (0.5 * dv) ** 2
                                + k_uv * 0.5 * du * dv
                            )
                            bound += area * (sagitta + 2.0 * residual)
                        continue
                    curvature = _surface_curvature_bound(surface, points)
                    for triangle in face.triangles:
                        a, b, c = (
                            points[triangle[0]],
                            points[triangle[1]],
                            points[triangle[2]],
                        )
                        cross = _cross(_sub(b, a), _sub(c, a))
                        area = 0.5 * _norm(cross)
                        if area == 0.0:
                            continue
                        longest = max(
                            _norm(_sub(b, c)),
                            _norm(_sub(c, a)),
                            _norm(_sub(a, b)),
                        )
                        sagitta = curvature * (0.5 * longest) ** 2
                        bound += area * (sagitta + 2.0 * residual)
                    continue
                if surface.entity == "CYLINDRICAL_SURFACE":
                    origin, axis, radius = _cylinder_equation(surface)
                    reference = _ref_direction(axis)
                    second = _cross(axis, reference)
                    residual = 0.0
                    for triangle in face.triangles:
                        for vertex in triangle:
                            planar = _sub(points[vertex], origin)
                            radial = _norm(
                                _sub(planar, _scale(axis, _dot(planar, axis)))
                            )
                            residual = max(residual, abs(radial - radius))
                    for triangle in face.triangles:
                        a, b, c = (
                            points[triangle[0]],
                            points[triangle[1]],
                            points[triangle[2]],
                        )
                        area = 0.5 * _norm(_cross(_sub(b, a), _sub(c, a)))
                        if area == 0.0:
                            continue
                        angles = []
                        for point in (a, b, c):
                            planar = _radial_vector(point, origin, axis)
                            angles.append(
                                math.atan2(
                                    _dot(planar, second),
                                    _dot(planar, reference),
                                )
                            )
                        angular_span = 0.0
                        for left in range(3):
                            for right in range(left + 1, 3):
                                difference = abs(
                                    _wrap_angle(angles[left] - angles[right])
                                )
                                angular_span = max(
                                    angular_span,
                                    min(difference, 2.0 * math.pi - difference),
                                )
                        sagitta = radius * (
                            1.0 - math.cos(0.5 * min(angular_span, math.pi))
                        )
                        bound += area * (sagitta + 2.0 * residual)
                    continue
                origin, axis, _radius, _semi_angle = _cone_equation(surface)
                reference = _ref_direction(axis)
                second = _cross(axis, reference)
                residual = 0.0
                radial_by_vertex: dict[int, float] = {}
                for triangle in face.triangles:
                    for vertex in triangle:
                        planar = _sub(points[vertex], origin)
                        radial = _norm(
                            _sub(planar, _scale(axis, _dot(planar, axis)))
                        )
                        radial_by_vertex[vertex] = radial
                        residual = max(
                            residual,
                            _surface_distance(points[vertex], surface),
                        )
                for triangle in face.triangles:
                    a, b, c = (
                        points[triangle[0]],
                        points[triangle[1]],
                        points[triangle[2]],
                    )
                    area = 0.5 * _norm(_cross(_sub(b, a), _sub(c, a)))
                    if area == 0.0:
                        continue
                    angles = []
                    for point in (a, b, c):
                        planar = _radial_vector(point, origin, axis)
                        angles.append(
                            math.atan2(
                                _dot(planar, second),
                                _dot(planar, reference),
                            )
                        )
                    angular_span = 0.0
                    for left in range(3):
                        for right in range(left + 1, 3):
                            difference = abs(
                                _wrap_angle(angles[left] - angles[right])
                            )
                            angular_span = max(
                                angular_span,
                                min(difference, 2.0 * math.pi - difference),
                            )
                    triangle_radius = max(
                        radial_by_vertex[triangle[0]],
                        radial_by_vertex[triangle[1]],
                        radial_by_vertex[triangle[2]],
                    )
                    sagitta = triangle_radius * (
                        1.0 - math.cos(0.5 * min(angular_span, math.pi))
                    )
                    bound += area * (sagitta + 2.0 * residual)
    if not has_curved:
        return 1e-6
    if mesh_volume <= 0.0:
        return max(1e-4, bound)
    return max(1e-4, 2.0 * bound / mesh_volume)


#: A planar face group whose triangle normals leave this half-angle from
#: the fitted plane is not planar enough for one ``ADVANCED_FACE``: the
#: tiny sliver facets around a rounded tessellation edge can carry
#: normals tens of degrees apart while each triangle is still an exact
#: plane.  Such a group is emitted as one face per triangle (each with
#: its own plane), which keeps every wire on its surface and the shell
#: orientation consistent.
NONPLANAR_GROUP_MIN_COS = math.cos(math.radians(5.0))


def _split_nonplanar_plane_faces(
    shell: ShellComponent,
    points: Sequence[Point],
    surface_map: Mapping[int, FaceSurface],
    next_face_id: int,
) -> tuple[list[ShellFaceGroup], dict[int, FaceSurface], int]:
    """Split a planar face group that its own triangles do not fit.

    Returns the replacement groups, a surface map containing the new
    per-triangle planes, and the next unused face id.  A group with a
    degenerate triangle, or one whose triangles already agree with the
    fitted plane, is kept verbatim.
    """
    groups: list[ShellFaceGroup] = []
    surfaces = dict(surface_map)
    for face in shell.faces:
        surface = surface_map.get(face.face_id)
        if (
            surface is None
            or surface.entity != "PLANE"
            or len(face.triangles) < 2
        ):
            groups.append(face)
            continue
        plane_normal, _offset = _plane_equation(surface)
        triangles: list[tuple[Triangle, Point]] = []
        nonplanar = False
        for triangle in face.triangles:
            a, b, c = (
                points[triangle[0]],
                points[triangle[1]],
                points[triangle[2]],
            )
            normal = _unit(_cross(_sub(b, a), _sub(c, a)))
            if normal is None:
                break
            triangles.append((triangle, normal))
            if abs(_dot(normal, plane_normal)) < NONPLANAR_GROUP_MIN_COS:
                nonplanar = True
        if not nonplanar or len(triangles) != len(face.triangles):
            groups.append(face)
            continue
        for triangle, normal in triangles:
            face_id = next_face_id
            next_face_id += 1
            surfaces[face_id] = FaceSurface(
                entity="PLANE",
                params={
                    "origin": points[triangle[0]],
                    "normal": normal,
                },
                same_sense=True,
                provenance=surface.provenance,
                rms_mm=surface.rms_mm,
                max_mm=surface.max_mm,
            )
            groups.append(
                ShellFaceGroup(
                    group=face.group,
                    face_id=face_id,
                    provenance=face.provenance,
                    triangles=(triangle,),
                    stored_normal=face.stored_normal,
                )
            )
    return groups, surfaces, next_face_id


def _render_data(
    solids: Sequence[SolidComponent],
    vertices: Sequence[Sequence[float]],
    surfaces: Any,
    *,
    length_unit: str,
    uncertainty_mm: float,
    part_name: str,
    store_circles: Sequence[tuple[Sequence[float], float]] = (),
) -> ExactStepExport:
    points = tuple(_point(vertex) for vertex in vertices)
    surface_map = _surface_lookup(surfaces)
    has_cone = False
    has_sphere = False
    has_torus = False
    has_revolution = False
    has_bspline = False
    for solid in solids:
        for shell in (solid.outer, *solid.voids):
            for face in shell.faces:
                surface = surface_map.get(int(face.face_id))
                if surface is None:
                    continue
                if surface.entity == "CYLINDRICAL_SURFACE":
                    _validate_surface_fit(points, face, surface)
                elif surface.entity == "CONICAL_SURFACE":
                    has_cone = True
                    _validate_surface_fit(points, face, surface)
                elif surface.entity == "SPHERICAL_SURFACE":
                    has_sphere = True
                    _validate_surface_fit(points, face, surface)
                elif surface.entity == "TOROIDAL_SURFACE":
                    has_torus = True
                    _validate_surface_fit(points, face, surface)
                elif surface.entity == "SURFACE_OF_REVOLUTION":
                    has_revolution = True
                    _validate_surface_fit(points, face, surface)
                elif surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
                    has_bspline = True
                    _validate_surface_fit(points, face, surface)
    chord_tol = _chord_volume_tolerance(solids, points, surface_map)
    has_curved = chord_tol > 1e-6
    writer = _Writer()
    annotations: list[str] = [
        f"units: caller-supplied {length_unit} (U2 0/108)",
        "uncertainty: "
        f"{uncertainty_mm:g} {length_unit} (caller-supplied accuracy)",
        "topology: canonical shared edges; fan-walk boundary loops; "
        f"corner refit shift limit {CORNER_REFIT_TOLERANCE_MM:g} {length_unit}",
    ]
    if has_curved:
        annotations.append(
            f"curved-surface chord volume bound: {chord_tol:.6g} (relative)"
        )

    # Product structure, always emitted even for the fallback contract.
    application_context = writer.add(
        "APPLICATION_CONTEXT", "APPLICATION_CONTEXT('automotive design')"
    )
    writer.add(
        "APPLICATION_PROTOCOL_DEFINITION",
        "APPLICATION_PROTOCOL_DEFINITION('international standard',"
        f"'automotive_design',2000,{application_context})",
    )
    product_context = writer.add(
        "PRODUCT_CONTEXT",
        f"PRODUCT_CONTEXT('',{application_context},'mechanical')",
    )
    product = writer.add(
        "PRODUCT",
        f"PRODUCT('{_step_string(part_name)}','{_step_string(part_name)}','',"
        f"({product_context}))",
    )
    formation = writer.add(
        "PRODUCT_DEFINITION_FORMATION",
        f"PRODUCT_DEFINITION_FORMATION('','',{product})",
    )
    definition_context = writer.add(
        "PRODUCT_DEFINITION_CONTEXT",
        f"PRODUCT_DEFINITION_CONTEXT('part definition',{application_context},'design')",
    )
    definition = writer.add(
        "PRODUCT_DEFINITION",
        f"PRODUCT_DEFINITION('design','',{formation},{definition_context})",
    )
    definition_shape = writer.add(
        "PRODUCT_DEFINITION_SHAPE",
        f"PRODUCT_DEFINITION_SHAPE('','',{definition})",
    )

    length_unit_ref = writer.add(
        "LENGTH_UNIT",
        "(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))",
    )
    angle_unit_ref = writer.add(
        "PLANE_ANGLE_UNIT",
        "(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))",
    )
    solid_angle_unit_ref = writer.add(
        "SOLID_ANGLE_UNIT",
        "(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())",
    )
    uncertainty_ref = writer.add(
        "UNCERTAINTY_MEASURE_WITH_UNIT",
        "UNCERTAINTY_MEASURE_WITH_UNIT("
        f"LENGTH_MEASURE({_real(uncertainty_mm, 6)}),{length_unit_ref},"
        "'distance_accuracy_value','confusion accuracy')",
    )
    representation_context = writer.add(
        "GEOMETRIC_REPRESENTATION_CONTEXT",
        "(GEOMETRIC_REPRESENTATION_CONTEXT(3)"
        f"GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({uncertainty_ref}))"
        f"GLOBAL_UNIT_ASSIGNED_CONTEXT(({length_unit_ref},{angle_unit_ref},"
        f"{solid_angle_unit_ref}))REPRESENTATION_CONTEXT('',''))",
    )

    emitted_faces: list[FaceSurface] = []
    shell_count = 0
    solid_refs: list[str] = []
    next_face_id = max(surface_map, default=-1) + 1
    for solid_index, solid in enumerate(solids):
        outer_groups, outer_surfaces, next_face_id = (
            _split_nonplanar_plane_faces(
                solid.outer, points, surface_map, next_face_id
            )
        )
        outer_topology = build_shell_topology(
            points, outer_groups, outer_surfaces
        )
        emitted_faces.extend(face.surface for face in outer_topology.faces)
        shell_refs = [_emit_shell(writer, outer_topology, store_circles)]
        shell_count += 1
        for void in solid.voids:
            void_groups, void_surfaces, next_face_id = (
                _split_nonplanar_plane_faces(
                    void, points, surface_map, next_face_id
                )
            )
            void_topology = build_shell_topology(
                points, void_groups, void_surfaces
            )
            emitted_faces.extend(face.surface for face in void_topology.faces)
            shell_refs.append(_emit_shell(writer, void_topology, store_circles))
            shell_count += 1
        if solid.voids:
            oriented = [
                writer.add(
                    "ORIENTED_CLOSED_SHELL",
                    f"ORIENTED_CLOSED_SHELL('',*,{shell_ref},.F.)",
                )
                for shell_ref in shell_refs[1:]
            ]
            solid_refs.append(
                writer.add(
                    "BREP_WITH_VOIDS",
                    f"BREP_WITH_VOIDS('',{shell_refs[0]},({','.join(oriented)}))",
                )
            )
        else:
            solid_refs.append(
                writer.add(
                    "MANIFOLD_SOLID_BREP",
                    f"MANIFOLD_SOLID_BREP('',{shell_refs[0]})",
                )
            )
        annotations.append(
            f"solid[{solid_index}]: outer={solid.outer.component_id} "
            f"voids={len(solid.voids)} "
            f"volume={outer_topology.signed_volume:.9g}"
        )
        annotations.append(
            f"solid[{solid_index}] refit max={outer_topology.max_refit_mm:.6g} mm "
            f"edge max={outer_topology.max_edge_deviation_mm:.6g} mm"
        )

    axis_ref = _emit_placement(writer, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    representation = writer.add(
        "ADVANCED_BREP_SHAPE_REPRESENTATION",
        "ADVANCED_BREP_SHAPE_REPRESENTATION('',"
        f"({','.join([*solid_refs, axis_ref])}),{representation_context})",
    )
    writer.add(
        "SHAPE_DEFINITION_REPRESENTATION",
        f"SHAPE_DEFINITION_REPRESENTATION({definition_shape},{representation})",
    )

    if has_revolution or has_bspline:
        surfaces = ["PLANE", "CYLINDRICAL_SURFACE", "CONICAL_SURFACE"]
        if has_sphere:
            surfaces.append("SPHERICAL_SURFACE")
        if has_torus:
            surfaces.append("TOROIDAL_SURFACE")
        if has_revolution:
            surfaces.append("SURFACE_OF_REVOLUTION")
        if has_bspline:
            surfaces.append("B_SPLINE_SURFACE_WITH_KNOTS")
        description = (
            f"catpart exact solid; length_unit={length_unit} is caller-supplied "
            f"(U2 0/108); {'+'.join(surfaces)} B-Rep emitted by cp-08c"
        )
    elif has_sphere or has_torus:
        quadrics = ["PLANE", "CYLINDRICAL_SURFACE", "CONICAL_SURFACE"]
        if has_sphere:
            quadrics.append("SPHERICAL_SURFACE")
        if has_torus:
            quadrics.append("TOROIDAL_SURFACE")
        description = (
            f"catpart exact solid; length_unit={length_unit} is caller-supplied "
            f"(U2 0/108); {'+'.join(quadrics)} B-Rep emitted by cp-08b"
        )
    elif has_cone:
        description = (
            f"catpart exact solid; length_unit={length_unit} is caller-supplied "
            "(U2 0/108); PLANE+CYLINDRICAL_SURFACE+CONICAL_SURFACE B-Rep "
            "emitted by cp-08a"
        )
    elif has_curved:
        description = (
            f"catpart exact solid; length_unit={length_unit} is caller-supplied "
            "(U2 0/108); PLANE+CYLINDRICAL_SURFACE B-Rep emitted by cp-07a"
        )
    else:
        description = (
            f"catpart exact solid; length_unit={length_unit} is caller-supplied "
            "(U2 0/108); PLANE-only B-Rep emitted by cp-06"
        )
    text = assemble_part21(
        description=_step_string(description),
        file_name=f"{_step_string(part_name)}.stp",
        data_lines=writer.lines,
    )
    annotations.append(
        f"faces={sum(len(solid.outer.faces) for solid in solids)} "
        f"solids={len(solids)}"
    )
    return _make_export(
        text=text,
        entity_counts=dict(writer.counts),
        annotations=tuple(annotations),
        refusal=None,
        faces=tuple(emitted_faces),
        shell_count=shell_count,
        chord_vol_tol_rel=chord_tol,
    )


def render_exact_solid_step(
    vertices: Sequence[Sequence[float]],
    face_groups: Sequence[FaceGroup],
    surfaces: Any,
    *,
    length_unit: str | None = DEFAULT_LENGTH_UNIT,
    uncertainty_mm: float = 1e-5,
    part_name: str = "catpart_exact_solid",
    store_circles: Sequence[tuple[Sequence[float], float]] = (),
    stored_curves: Sequence[Any] = (),
) -> ExactStepExport:
    """Render the closed components as one AP214 STEP text.

    ``store_circles`` — the part's decoded store circles as
    ``(center, radius)`` pairs (N-448; see
    :func:`catpart.brep.curve_index.extract_store_curves`) — are tried
    only for an edge the surface-intersection ladder refuses with
    ``edge-spline-exceeded``; the default ``()`` is the historical
    emitter.

    Fail-closed: ``length_unit=None`` refuses ``unit-undetermined``; a
    non-MM unit is not converted; a surface outside the pinned
    ``PLANE``/``CYLINDRICAL_SURFACE`` subset refuses
    ``unsupported-surface``; a mesh with no closed manifold component
    refuses ``no-closed-shell``; topology/refit/edge-curve failures
    refuse with their specific class.  A refused call never returns
    partial STEP.
    """
    if length_unit is None:
        return _refused(
            "unit-undetermined",
            "no model length unit is decoded (U2 0/108); pass "
            "length_unit='MM' explicitly",
        )
    if length_unit.upper() != _UNIT_MM:
        return _refused(
            "unit-undetermined",
            f"unit {length_unit!r} is not emitted; pass 'MM' "
            "(no unit conversion is decoded)",
        )
    if not math.isfinite(uncertainty_mm) or uncertainty_mm <= 0.0:
        return _refused(
            "unit-undetermined",
            f"uncertainty {uncertainty_mm!r} is not a positive finite length",
        )

    try:
        extraction = extract_closed_components(vertices, face_groups)
    except ExactSolidError as error:
        return _refused(error.refusal, error.detail)
    if not extraction.solids:
        details = "; ".join(
            f"component {item.component_id}: {item.reason} ({item.detail})"
            for item in extraction.excluded
        )
        return _refused(
            "no-closed-shell",
            "no closed manifold component"
            + (f": {details}" if details else " in the triangle set"),
        )
    surface_map = _surface_lookup(surfaces)
    for solid in extraction.solids:
        for shell in (solid.outer, *solid.voids):
            for face in shell.faces:
                surface = surface_map.get(int(face.face_id))
                if surface is None or surface.entity not in ALLOWED_ENTITIES:
                    return _refused(
                        "unsupported-surface",
                        f"face[{face.face_id}] has no allowed analytic surface",
                    )
                if surface.entity not in _SUPPORTED_ENTITIES:
                    return _refused(
                        "unsupported-surface",
                        f"face[{face.face_id}] is {surface.entity!r}; "
                        "the exact emitter supports PLANE, CYLINDRICAL_SURFACE, "
                        "CONICAL_SURFACE, SPHERICAL_SURFACE and "
                        "TOROIDAL_SURFACE",
                    )
    try:
        with with_stored_curves(stored_curves):
            return _render_data(
                extraction.solids,
                vertices,
                surfaces,
                length_unit=_UNIT_MM,
                uncertainty_mm=uncertainty_mm,
                part_name=part_name,
                store_circles=tuple(store_circles),
            )
    except ExactSolidError as error:
        return _refused(error.refusal, error.detail)


__all__ = [
    "ALLOWED_ENTITIES",
    "ANALYTIC_EDGE_TOLERANCE_MM",
    "CORNER_REFIT_RANK_TOL",
    "CORNER_REFIT_RESIDUAL_FLOOR_MM",
    "CORNER_REFIT_RESIDUAL_ULPS",
    "CORNER_REFIT_TOLERANCE_MM",
    "ComponentExtraction",
    "EdgeCurveGeometry",
    "EdgeTopology",
    "ExactSolidError",
    "ExactStepExport",
    "ExcludedComponent",
    "FaceGroup",
    "FaceSurface",
    "FaceTopology",
    "LoopTopology",
    "ShellComponent",
    "ShellFaceGroup",
    "SPLINE_SURFACE_TOLERANCE_MM",
    "ShellTopology",
    "SolidComponent",
    "TriangleUse",
    "build_shell_topology",
    "extract_closed_components",
    "extract_face_boundary_loops",
    "render_exact_solid_step",
]
