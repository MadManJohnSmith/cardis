"""Intrinsic-UV free-form B-spline surface fitter (dyn-53 prototype).

The cp-08c generic patch (:func:`catpart.brep.surface_fit.fit_bspline_surface_group`)
is a *graph* over one PCA plane: it refuses every face whose projection
folds over itself, which is most of dyn-31's remaining ``c_fillet_blend``
(52.25% of the ``none`` area) and much of ``d_freeform`` / ``unexplained``.
Those faces are smooth single patches that simply need a parameter chart
which respects their own topology.

This module fits the same ``B_SPLINE_SURFACE_WITH_KNOTS`` contract as a
*3D parametric* surface over an intrinsic UV chart instead of a height
field:

``spine-cylindrical``
    A centroid spine (PCA generator axis, binned centroids, arc-length
    ``u``) plus an unwrapped cross-sectional azimuth ``v``.  Rolling-ball
    fillets, variable-radius blends, channels and flanges that roll past
    90 degrees are single-valued in this chart even though they fold over
    every planar projection.

``stereographic``
    A Kasa sphere estimate followed by a stereo projection from the pole
    opposite the patch mean.  Dome/cup patches past 90 degrees are cut
    nowhere in this chart, unlike a plane graph.

``pca-normal``
    The intrinsic fallback: PCA plane coordinates.  It is the same chart
    cp-08c uses, but fitted as a 3D parametric patch, so a doubly curved
    saddle succeeds while a genuinely folded projection still fails the
    residual gate.

``ruling-strip``
    A boundary-aligned strip chart: the boundary loop is split into four
    chains at its strongest corners, the two opposite chains with the
    largest total length become the rails (``v = 0`` / ``v = 1``), the
    other two become the ends, ``u`` runs along the rails and the interior
    is the harmonic extension of those boundary values.  On a blend band
    the rails are the contact curves, so the chart follows the ruling
    direction and stays close to isometric on a strip.

The tensor-product solver is clamped bicubic with an adaptive control net
(4x4 through 16x16) and an affine-background ridge plus a normalised
Laplacian smoothing term that pins sparsely supported corner controls.
Every accepted patch is fail-closed: all unique vertices *and* all
triangle centroids / edge midpoints must be within half the caller's
tolerance, the control net and knots must be finite, the knot lanes must
be clamped ``(4, ..., 4)``, the group must be one edge-connected
component with no sharp crease or non-manifold edge, and the parameter
Jacobian must be non-degenerate and orientation-consistent with the mesh
winding.

The module is stdlib-only (``tests/test_import_hygiene.py``) and does not
modify the production ladder: ``surface_fit.py`` and ``exact_solid.py``
are untouched by this prototype.  A returned :class:`FaceSurface` is the
same closed-contract object the STEP writer consumes; fitted charts carry
no planar ``frame`` (the chart is intrinsic), so consumers fall back to
the generic nearest-parameter projection already implemented for decoded
patches.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from catpart.brep.exact_types import FaceGroup, FaceSurface, validate_surface_params
from catpart.brep.spline_geometry import (
    basis_row,
    greville_abscissae,
    open_uniform_knots,
    surface_derivatives,
)

__all__ = [
    "CONTROL_LADDER",
    "TARGET_RATIO",
    "TOL_MM",
    "Chart",
    "FreeformAttempt",
    "analyze_freeform_group",
    "fit_freeform_group",
    "harmonic_chart",
    "normal_chart",
    "ruling_strip_chart",
    "spherical_chart",
    "spine_chart",
    "stereographic_chart",
]

Point2 = tuple[float, float]
Point3 = tuple[float, float, float]
Triangle3 = tuple[Point3, Point3, Point3]

#: Same absolute vertex-to-surface tolerance as the production ladder.
TOL_MM = 1e-3
#: Every residual (vertices, centroids, midpoints) must reach half ``tol_mm``.
TARGET_RATIO = 0.5
#: Polynomial degree of the tensor-product net on both axes.
DEGREE = 3
#: Adaptive control-net ladder (poles per axis).
CONTROL_LADDER = (4, 6, 8, 10, 12, 14, 16)
#: A cubic patch needs real over-determination before a fit means anything.
MIN_POINTS = 24
#: Above this, the normal equations use a deterministic subset; every point
#: is still graded by the residual gate.
MAX_FIT_POINTS = 8000
#: Refuse larger groups cleanly rather than spend unbounded time.
MAX_UNIQUE_POINTS = 12000
#: Adjacent-triangle dihedral above this is a crease, not a smooth patch.
CREASE_ANGLE_DEG = 40.0
#: A chart coordinate with less than this normalised spread is degenerate.
MIN_CHART_SPAN = 0.02
#: The spine chart must see a real arc, and must not be a closed tube.
MIN_SPINE_ANGLE_DEG = 40.0
MAX_SPINE_ANGLE_DEG = 350.0
#: Maximum Kasa radial deviation, relative to the patch bbox diagonal.
SPHERE_FIT_REL = 1e-3
#: A cross-section Kasa circle is trusted as the local centre within this
#: relative radial deviation; otherwise the bin centroid is used.
SECTION_CIRCLE_REL = 0.25
#: Reject absurd near-flat circle fits (radius far beyond the patch size).
SECTION_RADIUS_FACTOR = 1000.0
#: Deterministic spherical directions used for spine and pole searches.
SEARCH_DIRECTIONS = 64
#: A spine candidate's sections must be this circular on average.
SPINE_CIRCULARITY_MAX = 0.03
#: How many scored spine axes become chart candidates.
MAX_SPINE_CHARTS = 3
#: A non-periodic polar chart needs an azimuth gap this large.
MAX_SPHERICAL_AZIMUTH_DEG = 350.0
#: The Tutte solve is only attempted on groups small enough to keep the
#: group budget; larger groups use the spine/spherical/plane charts.
HARMONIC_MAX_POINTS = 2500
#: SOR iterations for the harmonic disk chart (fail-closed time budget).
HARMONIC_MAX_ITERATIONS = 1200
#: Wall-clock cap for the harmonic solve; the current map is graded.
HARMONIC_TIME_BUDGET_S = 2.0
#: Over-relaxation factor for the fixed-boundary Laplace solve.
HARMONIC_SOR = 1.8
#: Stop when the largest UV update is below this.
HARMONIC_TOL = 1e-11
#: The ruling-strip chart solves its own Laplace problem; same guards.
STRIP_MAX_POINTS = 2500
STRIP_MAX_ITERATIONS = 1200
STRIP_TIME_BUDGET_S = 2.0
STRIP_SOR = 1.8
STRIP_TOL = 1e-11
#: A boundary loop shorter than this cannot define four usable chains.
STRIP_MIN_BOUNDARY = 12
#: Turning angle (degrees) that marks a boundary corner candidate.
STRIP_CORNER_DEG = 25.0
#: Ridge toward the affine background (fills unsupported corner controls).
RIDGE_REL = 1e-9
#: Normalised-Laplacian smoothing of the control net.
LAPLACIAN_REL = 2e-6
#: A patch whose local normal disagrees with more than this area share folds.
FOLD_AREA_SHARE = 0.15
#: Grid resolution of the Jacobian/fold audit.
FOLD_GRID = 7
#: Triangle sample for the per-triangle orientation audit.
MAX_FOLD_TRIANGLES = 600
#: Wall-clock guard for one group; a stalled fit refuses instead of hanging.
TIME_BUDGET_S = 20.0
#: Deterministic crease/integration epsilon relative to the bbox diagonal.
REL_EPS = 1e-12


# ---------------------------------------------------------------------------
# Public result types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Chart:
    """One intrinsic UV parameterisation aligned with its input points.

    ``parameters[i]`` is the chart coordinate of ``points[i]``; ``mapper``
    parameterises any other point of the same patch (used to grade
    triangle centroids and edge midpoints).  ``mapper`` is excluded from
    equality/repr because it is a closure.
    """

    kind: str
    parameters: tuple[Point2, ...]
    mapper: Callable[[Point3], Point2] = field(repr=False, compare=False)

    def parameter(self, point: Point3) -> Point2:
        return self.mapper(point)


@dataclass(frozen=True)
class FreeformAttempt:
    """Outcome of one fail-closed free-form attempt.

    ``surface`` is set only when every gate passed; otherwise ``refusal``
    names the first failed gate (``dyn-53`` diagnostics).  ``max_mm`` /
    ``rms_mm`` are the best residuals seen on the attempted parameters,
    including the derived (centroid/midpoint) evidence, so the evaluator
    can report how close a refused group came.
    """

    surface: FaceSurface | None
    chart: str
    controls: int
    max_mm: float
    rms_mm: float
    refusal: str | None


# ---------------------------------------------------------------------------
# Small float64 vector helpers
# ---------------------------------------------------------------------------


def _dot(a: Point3, b: Point3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a: Point3, b: Point3) -> Point3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: Point3, b: Point3) -> Point3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(a: Point3, factor: float) -> Point3:
    return (a[0] * factor, a[1] * factor, a[2] * factor)


def _cross(a: Point3, b: Point3) -> Point3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a: Point3) -> float:
    return math.sqrt(_dot(a, a))


def _unit(a: Point3, *, eps: float = 0.0) -> Point3 | None:
    length = _norm(a)
    if length <= eps:
        return None
    return (a[0] / length, a[1] / length, a[2] / length)


def _centroid(points: Sequence[Point3]) -> Point3:
    count = float(len(points))
    return (
        sum(point[0] for point in points) / count,
        sum(point[1] for point in points) / count,
        sum(point[2] for point in points) / count,
    )


def _max_abs(values: Sequence[float]) -> float:
    return max((abs(value) for value in values), default=0.0)


def _rms(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return math.sqrt(sum(value * value for value in values) / len(values))


def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, value))


# ---------------------------------------------------------------------------
# Compact dense linear algebra (stdlib only)
# ---------------------------------------------------------------------------


def _jacobi_eigen(matrix: list[list[float]]) -> list[tuple[float, Point3]]:
    """Eigenpairs of a symmetric 3x3 matrix, ascending by eigenvalue."""

    a = [list(row) for row in matrix]
    v = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    scale = abs(a[0][0]) + abs(a[1][1]) + abs(a[2][2])
    threshold = 1e-15 * max(scale, 1e-300)
    for _ in range(64):
        if abs(a[0][1]) + abs(a[0][2]) + abs(a[1][2]) <= threshold:
            break
        for p, q in ((0, 1), (0, 2), (1, 2)):
            apq = a[p][q]
            if abs(apq) <= threshold:
                continue
            theta = (a[q][q] - a[p][p]) / (2.0 * apq)
            sign = 1.0 if theta >= 0.0 else -1.0
            t = sign / (abs(theta) + math.sqrt(theta * theta + 1.0))
            c = 1.0 / math.sqrt(t * t + 1.0)
            s = t * c
            for k in range(3):
                akp, akq = a[k][p], a[k][q]
                a[k][p] = c * akp - s * akq
                a[k][q] = s * akp + c * akq
            for k in range(3):
                apk, aqk = a[p][k], a[q][k]
                a[p][k] = c * apk - s * aqk
                a[q][k] = s * apk + c * aqk
            for k in range(3):
                vkp, vkq = v[k][p], v[k][q]
                v[k][p] = c * vkp - s * vkq
                v[k][q] = s * vkp + c * vkq
    pairs = [(a[i][i], (v[0][i], v[1][i], v[2][i])) for i in range(3)]
    pairs.sort(key=lambda pair: pair[0])
    return pairs


def _solve_cholesky(
    matrix: list[list[float]], rhs: list[list[float]]
) -> list[list[float]] | None:
    """Solve an SPD system with multiple right-hand sides (Cholesky)."""

    n = len(matrix)
    if n == 0 or len(rhs) != 3 or any(len(row) != n for row in rhs):
        return None
    lower = [[0.0] * n for _ in range(n)]
    for i in range(n):
        row = lower[i]
        for j in range(i + 1):
            other = lower[j]
            acc = matrix[i][j]
            for k in range(j):
                acc -= row[k] * other[k]
            if i == j:
                if acc <= 0.0 or not math.isfinite(acc):
                    return None
                row[i] = math.sqrt(acc)
            else:
                if other[j] == 0.0:
                    return None
                row[j] = acc / other[j]
    solutions: list[list[float]] = []
    for column in range(3):
        y = [0.0] * n
        for i in range(n):
            acc = rhs[column][i]
            for k in range(i):
                acc -= lower[i][k] * y[k]
            y[i] = acc / lower[i][i]
        x = [0.0] * n
        for i in range(n - 1, -1, -1):
            acc = y[i]
            for k in range(i + 1, n):
                acc -= lower[k][i] * x[k]
            x[i] = acc / lower[i][i]
        solutions.append(x)
    return solutions


def _solve_gauss(
    matrix: list[list[float]], rhs: list[list[float]]
) -> list[list[float]] | None:
    """Gaussian elimination with partial pivoting and three right sides."""

    n = len(matrix)
    if n == 0 or len(rhs) != 3 or any(len(row) != n for row in rhs):
        return None
    augmented = [
        list(matrix[i]) + [rhs[0][i], rhs[1][i], rhs[2][i]] for i in range(n)
    ]
    scale = max(
        (abs(augmented[i][j]) for i in range(n) for j in range(n)),
        default=0.0,
    )
    floor = 1e-14 * max(scale, 1e-300)
    for column in range(n):
        pivot_row = max(
            range(column, n), key=lambda row: abs(augmented[row][column])
        )
        pivot = augmented[pivot_row][column]
        if abs(pivot) <= floor or not math.isfinite(pivot):
            return None
        if pivot_row != column:
            augmented[column], augmented[pivot_row] = (
                augmented[pivot_row],
                augmented[column],
            )
        inverse = 1.0 / pivot
        for j in range(column, n + 3):
            augmented[column][j] *= inverse
        for row in range(n):
            if row == column:
                continue
            factor = augmented[row][column]
            if factor == 0.0:
                continue
            for j in range(column, n + 3):
                augmented[row][j] -= factor * augmented[column][j]
    return [
        [augmented[i][n + column] for i in range(n)] for column in range(3)
    ]


def _solve_spd(
    matrix: list[list[float]], rhs: list[list[float]]
) -> list[list[float]] | None:
    solution = _solve_cholesky(matrix, rhs)
    if solution is not None:
        return solution
    return _solve_gauss(matrix, rhs)


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------


def _perp_basis(axis: Point3) -> tuple[Point3, Point3] | None:
    """A right-handed orthonormal pair ``(e1, e2)`` with ``e1 x e2 == axis``."""

    a = _unit(axis)
    if a is None:
        return None
    if abs(a[0]) < 0.9:
        reference: Point3 = (1.0, 0.0, 0.0)
    elif abs(a[1]) < 0.9:
        reference = (0.0, 1.0, 0.0)
    else:
        reference = (0.0, 0.0, 1.0)
    e1 = _unit(_cross(a, reference))
    if e1 is None:
        return None
    return e1, _cross(a, e1)


def _triangle_cross(triangle: Triangle3) -> Point3:
    a, b, c = triangle
    return _cross(_sub(b, a), _sub(c, a))


def _triangle_area(triangle: Triangle3) -> float:
    return 0.5 * _norm(_triangle_cross(triangle))


def _point_covariance(
    points: Sequence[Point3], triangles: Sequence[Triangle3] = ()
) -> list[list[float]]:
    """Area-weighted point covariance about the centroid."""

    centroid = _centroid(points)
    covariance = [[0.0, 0.0, 0.0] for _ in range(3)]
    total = 0.0
    if triangles:
        for triangle in triangles:
            area = _triangle_area(triangle)
            if area <= 0.0:
                continue
            weight = area / 3.0
            for point in triangle:
                delta = _sub(point, centroid)
                for i in range(3):
                    for j in range(i, 3):
                        covariance[i][j] += weight * delta[i] * delta[j]
            total += area
    if total <= 0.0:
        inverse = 1.0 / len(points)
        for point in points:
            delta = _sub(point, centroid)
            for i in range(3):
                for j in range(i, 3):
                    covariance[i][j] += inverse * delta[i] * delta[j]
    for i in range(3):
        for j in range(i):
            covariance[i][j] = covariance[j][i]
    return covariance


def _normal_covariance(
    triangles: Sequence[Triangle3],
) -> list[list[float]] | None:
    """Area-weighted covariance of unit triangle normals."""

    covariance = [[0.0, 0.0, 0.0] for _ in range(3)]
    total = 0.0
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        length = _norm(cross)
        if length <= 0.0:
            continue
        normal = _scale(cross, 1.0 / length)
        area = 0.5 * length
        for i in range(3):
            for j in range(i, 3):
                covariance[i][j] += area * normal[i] * normal[j]
        total += area
    if total <= 0.0:
        return None
    for i in range(3):
        for j in range(i):
            covariance[i][j] = covariance[j][i]
    return covariance


def _angular_cut(
    angles: Sequence[float],
) -> tuple[float, float, list[float]] | None:
    """Largest-gap unwrap for a set of azimuths.

    Returns ``(start, covered_rad, unwrapped_angles)`` where ``start`` is
    the first data azimuth after the largest gap and every unwrapped angle
    lies in ``[start, start + covered_rad]``.  A contiguous interval (not a
    branch cut centred *inside* the data) is what the tensor-product chart
    needs: wrapping to ``cut +/- pi`` would put the 360-degree seam through
    a 220-degree blend and make ``v`` discontinuous.

    A fully closed ring has no usable gap and returns ``None``.
    """

    if len(angles) < 3:
        return None
    normalized = sorted(angle % (2.0 * math.pi) for angle in angles)
    gaps = [
        (normalized[(index + 1) % len(normalized)] - normalized[index])
        % (2.0 * math.pi)
        for index in range(len(normalized))
    ]
    max_gap = max(gaps)
    if max_gap <= 1e-9:
        return None
    index = gaps.index(max_gap)
    start = normalized[(index + 1) % len(normalized)]
    wrapped = [
        start + ((angle - start) % (2.0 * math.pi)) for angle in angles
    ]
    return start, 2.0 * math.pi - max_gap, wrapped


# ---------------------------------------------------------------------------
# Intrinsic UV charts
# ---------------------------------------------------------------------------


def _normalise_parameters(
    raw: Sequence[Point2],
) -> tuple[tuple[Point2, ...], float, float, float, float] | None:
    """Affinely scale raw UV coordinates to ``[0, 1]`` per axis."""

    if len(raw) < 3:
        return None
    u_min = min(value[0] for value in raw)
    u_max = max(value[0] for value in raw)
    v_min = min(value[1] for value in raw)
    v_max = max(value[1] for value in raw)
    u_span = u_max - u_min
    v_span = v_max - v_min
    if not (
        math.isfinite(u_span)
        and math.isfinite(v_span)
        and u_span > 0.0
        and v_span > 0.0
    ):
        return None
    parameters = tuple(
        ((u - u_min) / u_span, (v - v_min) / v_span) for u, v in raw
    )
    u_values = [value[0] for value in parameters]
    v_values = [value[1] for value in parameters]
    if max(u_values) - min(u_values) < MIN_CHART_SPAN:
        return None
    if max(v_values) - min(v_values) < MIN_CHART_SPAN:
        return None
    return parameters, u_min, u_span, v_min, v_span


def normal_chart(points: Sequence[Point3]) -> Chart | None:
    """PCA-plane chart: ``(u, v)`` are coordinates in the best-fit plane."""

    if len(points) < 3:
        return None
    origin = _centroid(points)
    local = [_sub(point, origin) for point in points]
    eigenpairs = _jacobi_eigen(_point_covariance(local))
    normal = _unit(eigenpairs[0][1])
    e1 = _unit(eigenpairs[2][1])
    if normal is None or e1 is None:
        return None
    e2 = _cross(normal, e1)
    raw = [(_dot(point, e1), _dot(point, e2)) for point in local]
    normalized = _normalise_parameters(raw)
    if normalized is None:
        return None
    parameters, u_min, u_span, v_min, v_span = normalized

    def mapper(point: Point3) -> Point2:
        delta = _sub(point, origin)
        return (
            (_dot(delta, e1) - u_min) / u_span,
            (_dot(delta, e2) - v_min) / v_span,
        )

    return Chart("pca-normal", parameters, mapper)


def _section_bin_count(point_count: int) -> int:
    return max(6, min(16, int(math.sqrt(point_count / 4.0))))


def _kasa_circle_2d(
    coordinates: Sequence[Point2],
) -> tuple[float, float, float, float] | None:
    """Kasa circle through 2D cross-section samples.

    Returns ``(cy, cz, radius, max_radial_deviation)`` or ``None`` when the
    samples are collinear/degenerate.  A circular blend cross-section fits
    exactly, which is what makes the per-slice circle centre a far better
    azimuth origin than the arc centroid.
    """

    if len(coordinates) < 3:
        return None
    system = [[0.0] * 3 for _ in range(3)]
    rhs = [0.0] * 3
    for y, z in coordinates:
        row = (2.0 * y, 2.0 * z, 1.0)
        value = y * y + z * z
        for i in range(3):
            rhs[i] += row[i] * value
            for j in range(3):
                system[i][j] += row[i] * row[j]
    scale = max(
        (abs(system[i][j]) for i in range(3) for j in range(3)), default=0.0
    )
    if scale <= 0.0:
        return None
    for i in range(3):
        system[i][i] += 1e-12 * scale
    solution = _solve_gauss_single(system, rhs)
    if solution is None:
        return None
    cy, cz, constant = solution
    radius_squared = constant + cy * cy + cz * cz
    if radius_squared <= 0.0 or not math.isfinite(radius_squared):
        return None
    radius = math.sqrt(radius_squared)
    deviation = max(
        (abs(math.hypot(y - cy, z - cz) - radius) for y, z in coordinates),
        default=0.0,
    )
    return cy, cz, radius, deviation


def _section_centers(
    points: Sequence[Point3],
    axis: Point3,
    *,
    diagonal: float,
    bin_count: int,
) -> tuple[list[tuple[float, Point3]], float] | None:
    """Binned cross-section centres for one slicing axis.

    Returns ``(centres, mean_circularity)`` where ``centres`` are
    ``(mean_axial_t, 3D centre)``.  Each centre is the Kasa circle centre
    when the slice is circular enough, else the bin centroid.  The second
    value is the mean relative radial deviation over bins (0 for a perfect
    canal), used to rank candidate axes.
    """

    frame = _perp_basis(axis)
    if frame is None:
        return None
    normal, binormal = frame
    projection = [_dot(point, axis) for point in points]
    low = min(projection)
    high = max(projection)
    span = high - low
    if not math.isfinite(span) or span <= REL_EPS * max(diagonal, 1.0):
        return None
    # A tessellated lathe/blend often has points on a handful of exact
    # axial levels.  Equal-width bins can split one level across adjacent
    # bins (a one-ulp shift changes the whole chart); cluster the discrete
    # levels first and fall back to equal-width bins for continuous
    # parameterisations.
    ordered = sorted(range(len(projection)), key=lambda index: projection[index])
    tolerance = max(1e-12, 1e-6 * span)
    clusters: list[list[int]] = []
    for index in ordered:
        if not clusters or (
            projection[index] - projection[clusters[-1][-1]] > tolerance
        ):
            clusters.append([index])
        else:
            clusters[-1].append(index)
    if (
        3 <= len(clusters) <= 32
        and all(len(cluster) >= 3 for cluster in clusters)
    ):
        buckets = clusters
    else:
        buckets = [[] for _ in range(bin_count)]
        for index, value in enumerate(projection):
            position = (value - low) / span
            slot = min(
                bin_count - 1, max(0, int(position * bin_count))
            )
            buckets[slot].append(index)
    centres: list[tuple[float, Point3]] = []
    circularity: list[float] = []
    for bucket in buckets:
        if not bucket:
            continue
        mean_t = sum(projection[index] for index in bucket) / len(bucket)
        coordinates = [
            (
                _dot(points[index], normal),
                _dot(points[index], binormal),
            )
            for index in bucket
        ]
        fit = _kasa_circle_2d(coordinates)
        if (
            fit is not None
            and fit[2] > 0.0
            and fit[2] <= SECTION_RADIUS_FACTOR * max(diagonal, 1.0)
            and fit[3] <= SECTION_CIRCLE_REL * fit[2]
        ):
            cy, cz, _radius, deviation = fit
            centre = (
                mean_t * axis[0] + cy * normal[0] + cz * binormal[0],
                mean_t * axis[1] + cy * normal[1] + cz * binormal[1],
                mean_t * axis[2] + cy * normal[2] + cz * binormal[2],
            )
            circularity.append(deviation / fit[2])
        else:
            centre = _centroid([points[index] for index in bucket])
            circularity.append(1.0)
        centres.append((mean_t, centre))
    if len(centres) < 3:
        return None
    centres.sort(key=lambda item: item[0])
    return centres, sum(circularity) / len(circularity)


def _axis_circularity(
    points: Sequence[Point3], axis: Point3, *, diagonal: float
) -> float | None:
    bins = _section_bin_count(len(points))
    result = _section_centers(
        points, axis, diagonal=diagonal, bin_count=bins
    )
    if result is None:
        return None
    return result[1]


def _fibonacci_directions(count: int) -> list[Point3]:
    golden = math.pi * (3.0 - math.sqrt(5.0))
    directions: list[Point3] = []
    for index in range(count):
        z = 1.0 - 2.0 * (index + 0.5) / count
        radius = math.sqrt(max(0.0, 1.0 - z * z))
        angle = golden * index
        directions.append(
            (radius * math.cos(angle), radius * math.sin(angle), z)
        )
    return directions


def _dedupe_directions(
    directions: Sequence[Point3], *, cosine: float = 0.995
) -> list[Point3]:
    unique: list[Point3] = []
    for direction in directions:
        candidate = _unit(direction)
        if candidate is None:
            continue
        if any(abs(_dot(candidate, other)) >= cosine for other in unique):
            continue
        unique.append(candidate)
    return unique


def spine_chart(
    points: Sequence[Point3],
    triangles: Sequence[Triangle3] = (),
    *,
    axis: Point3 | None = None,
) -> Chart | None:
    """Centroid-spine arc-length ``u`` + cross-section azimuth ``v``.

    The spine is the sequence of per-slice cross-section centres (a Kasa
    circle centre when the slice is a blend arc, else its centroid), so a
    rolling-ball fillet gets its true arc angle instead of the compressed
    angle seen from the arc's area centroid.  ``u`` is the normalised arc
    length of that spine and ``v`` is the largest-gap unwrapped azimuth in
    a constant cross-section frame.
    """

    if len(points) < MIN_POINTS:
        return None
    origin = _centroid(points)
    local = [_sub(point, origin) for point in points]
    local_triangles = [
        tuple(_sub(point, origin) for point in triangle)  # type: ignore[misc]
        for triangle in triangles
    ]
    diagonal = _bbox_diagonal(local)
    if diagonal <= 0.0:
        return None
    if axis is None:
        normal_cov = (
            _normal_covariance(local_triangles) if local_triangles else None
        )
        if normal_cov is not None:
            axis = _jacobi_eigen(normal_cov)[0][1]
        else:
            axis = _jacobi_eigen(_point_covariance(local))[2][1]
    axis = _unit(axis)
    if axis is None:
        return None

    projection = [_dot(point, axis) for point in local]
    sections = _section_centers(
        local,
        axis,
        diagonal=diagonal,
        bin_count=_section_bin_count(len(local)),
    )
    if sections is None:
        return None
    centres = sections[0]

    # Suppress tessellation noise in the spine without moving its ends.
    if len(centres) >= 3:
        smoothed = [centres[0]]
        for index in range(1, len(centres) - 1):
            previous = centres[index - 1][1]
            current = centres[index][1]
            following = centres[index + 1][1]
            blended = _add(
                _add(_scale(previous, 0.25), _scale(current, 0.5)),
                _scale(following, 0.25),
            )
            smoothed.append((centres[index][0], blended))
        smoothed.append(centres[-1])
        centres = smoothed
    centre_t = [item[0] for item in centres]
    centre_p = [item[1] for item in centres]
    if any(
        right - left <= REL_EPS * max(diagonal, 1.0)
        for left, right in zip(centre_t, centre_t[1:])
    ):
        return None
    cumulative = [0.0]
    for left, right in zip(centre_p, centre_p[1:]):
        cumulative.append(cumulative[-1] + _norm(_sub(right, left)))
    total_length = cumulative[-1]
    if not math.isfinite(total_length) or total_length <= REL_EPS * max(
        diagonal, 1.0
    ):
        return None
    frame = _perp_basis(axis)
    if frame is None:
        return None
    normal, binormal = frame

    def center_at(parameter: float) -> tuple[Point3, float] | None:
        if parameter <= centre_t[0]:
            return centre_p[0], cumulative[0]
        if parameter >= centre_t[-1]:
            return centre_p[-1], cumulative[-1]
        low_index = 0
        high_index = len(centre_t) - 1
        while high_index - low_index > 1:
            middle = (low_index + high_index) // 2
            if parameter <= centre_t[middle]:
                high_index = middle
            else:
                low_index = middle
        left_t, right_t = centre_t[low_index], centre_t[high_index]
        if right_t <= left_t:
            return None
        fraction = (parameter - left_t) / (right_t - left_t)
        centre = _add(
            centre_p[low_index],
            _scale(
                _sub(centre_p[high_index], centre_p[low_index]), fraction
            ),
        )
        length = cumulative[low_index] + fraction * (
            cumulative[high_index] - cumulative[low_index]
        )
        return centre, length

    angles: list[float] = []
    lengths: list[float] = []
    for point, parameter in zip(local, projection):
        located = center_at(parameter)
        if located is None:
            return None
        centre, length = located
        radial = _sub(point, centre)
        radial = _sub(radial, _scale(axis, _dot(radial, axis)))
        if _norm(radial) <= REL_EPS * max(diagonal, 1.0):
            return None
        lengths.append(length)
        angles.append(
            math.atan2(_dot(radial, binormal), _dot(radial, normal))
        )
    cut_data = _angular_cut(angles)
    if cut_data is None:
        return None
    angle_start, covered, wrapped = cut_data
    coverage_deg = math.degrees(covered)
    if (
        coverage_deg < MIN_SPINE_ANGLE_DEG
        or coverage_deg > MAX_SPINE_ANGLE_DEG
    ):
        return None
    angle_min = min(wrapped)
    angle_span = max(wrapped) - angle_min
    if angle_span <= 0.0:
        return None
    raw = [
        (length / total_length, (angle - angle_min) / angle_span)
        for length, angle in zip(lengths, wrapped)
    ]
    normalized = _normalise_parameters(raw)
    if normalized is None:
        return None
    parameters, u_min, u_span, v_min, v_span = normalized

    def mapper(point: Point3) -> Point2:
        local_point = _sub(point, origin)
        parameter = _dot(local_point, axis)
        located = center_at(parameter)
        if located is None:
            raise ValueError("point is outside the spine domain")
        centre, length = located
        radial = _sub(local_point, centre)
        radial = _sub(radial, _scale(axis, _dot(radial, axis)))
        angle = math.atan2(_dot(radial, binormal), _dot(radial, normal))
        wrapped_angle = angle_start + (
            (angle - angle_start) % (2.0 * math.pi)
        )
        raw_u = length / total_length
        raw_v = (wrapped_angle - angle_min) / angle_span
        if raw_v < 0.0 or raw_v > 1.0:
            # A triangle centroid can sit just outside the covered arc
            # (chordal sag).  The gap is not part of the patch: snap to
            # the nearer angular boundary instead of wrapping to the far
            # end of the chart.
            angle_max = angle_min + angle_span
            to_min = (wrapped_angle - angle_min) % (2.0 * math.pi)
            to_max = (angle_max - wrapped_angle) % (2.0 * math.pi)
            to_min = min(to_min, 2.0 * math.pi - to_min)
            to_max = min(to_max, 2.0 * math.pi - to_max)
            raw_v = 0.0 if to_min <= to_max else 1.0
            return (
                (raw_u - u_min) / u_span,
                (raw_v - v_min) / v_span,
            )
        return (
            (raw_u - u_min) / u_span,
            (raw_v - v_min) / v_span,
        )

    for point, expected in zip(local, parameters):
        mapped = mapper(_add(point, origin))
        if not (
            math.isfinite(mapped[0])
            and math.isfinite(mapped[1])
            and abs(mapped[0] - expected[0]) <= 1e-9
            and abs(mapped[1] - expected[1]) <= 1e-9
        ):
            return None
    return Chart("spine-cylindrical", parameters, mapper)


def _refine_spine_axis(
    points: Sequence[Point3],
    axis: Point3,
    *,
    diagonal: float,
    iterations: int = 2,
) -> Point3:
    """Iterate axis -> cross-section centres -> centre-line direction."""

    current = axis
    best_score = _axis_circularity(points, current, diagonal=diagonal)
    for _ in range(iterations):
        sections = _section_centers(
            points,
            current,
            diagonal=diagonal,
            bin_count=_section_bin_count(len(points)),
        )
        if sections is None:
            break
        centre_points = [centre for _mean_t, centre in sections[0]]
        eigenpairs = _jacobi_eigen(_point_covariance(centre_points))
        candidate = _unit(eigenpairs[2][1])
        if candidate is None:
            break
        if _dot(candidate, current) < 0.0:
            candidate = _scale(candidate, -1.0)
        score = _axis_circularity(points, candidate, diagonal=diagonal)
        if score is None or (
            best_score is not None and score > best_score
        ):
            break
        current = candidate
        best_score = score
    return current


def _spine_candidates(
    points: Sequence[Point3], triangles: Sequence[Triangle3]
) -> list[Chart]:
    """Spine charts ranked by how circular their cross-sections are.

    A variable-radius canal is not developable, so none of the PCA axes is
    reliably its spine: the point covariance mixes the generator and the
    arc, and the normal covariance rotates when the radius changes.  Every
    independent PCA direction, their pairwise sums/differences and a
    deterministic spherical seed set are scored by the Kasa residual of
    their binned cross-sections; the best few directions are refined by the
    centre-line direction and become B-spline chart candidates.
    """

    if len(points) < MIN_POINTS:
        return []
    centroid = _centroid(points)
    local = [_sub(point, centroid) for point in points]
    local_triangles = [
        tuple(_sub(point, centroid) for point in triangle)  # type: ignore[misc]
        for triangle in triangles
    ]
    diagonal = _bbox_diagonal(local)
    if diagonal <= 0.0:
        return []
    base: list[Point3] = []
    point_eigen = _jacobi_eigen(_point_covariance(local, local_triangles))
    normal_cov = (
        _normal_covariance(local_triangles) if local_triangles else None
    )
    normal_eigen = (
        _jacobi_eigen(normal_cov) if normal_cov is not None else []
    )
    for _value, vector in point_eigen:
        candidate = _unit(vector)
        if candidate is not None:
            base.append(candidate)
    for _value, vector in normal_eigen:
        candidate = _unit(vector)
        if candidate is not None:
            base.append(candidate)
    directions = list(base)
    for index, first in enumerate(base):
        for second in base[index + 1:]:
            for sign in (1.0, -1.0):
                directions.append(
                    _unit(
                        (
                            first[0] + sign * second[0],
                            first[1] + sign * second[1],
                            first[2] + sign * second[2],
                        )
                    )
                )
    directions.extend(_fibonacci_directions(SEARCH_DIRECTIONS))
    unique = _dedupe_directions(
        [direction for direction in directions if direction is not None]
    )
    # Axis scoring is linear in the point count; a deterministic subset is
    # enough to rank directions and keeps the scan inexpensive.
    sample = local
    if len(sample) > 2000:
        stride = math.ceil(len(sample) / 2000)
        sample = sample[::stride]
    scored: list[tuple[float, Point3]] = []
    for direction in unique:
        score = _axis_circularity(sample, direction, diagonal=diagonal)
        if score is not None and score <= SPINE_CIRCULARITY_MAX:
            scored.append((score, direction))
    scored.sort(key=lambda item: item[0])
    charts: list[Chart] = []
    selected: list[Point3] = []
    for _score, direction in scored:
        refined = _refine_spine_axis(
            sample, direction, diagonal=diagonal
        )
        if any(abs(_dot(refined, other)) >= 0.995 for other in selected):
            continue
        chart = spine_chart(local, local_triangles, axis=refined)
        if chart is None:
            continue
        selected.append(refined)
        charts.append(chart)
        if len(charts) >= MAX_SPINE_CHARTS:
            break
    return charts


def _spherical_geometry(
    points: Sequence[Point3],
) -> tuple[list[Point3], Point3, float] | None:
    """Kasa sphere directions/centre for a sphere-like patch.

    ``points`` are already caller-local; the returned centre is in the same
    frame.  A radial spread above :data:`SPHERE_FIT_REL` means the patch is
    not sphere-like and the spherical charts are not forced onto it.
    """

    local = list(points)
    diagonal = _bbox_diagonal(local)
    if diagonal <= 0.0:
        return None
    system = [[0.0] * 4 for _ in range(4)]
    rhs = [0.0] * 4
    for point in local:
        row = (2.0 * point[0], 2.0 * point[1], 2.0 * point[2], 1.0)
        value = _dot(point, point)
        for i in range(4):
            rhs[i] += row[i] * value
            for j in range(4):
                system[i][j] += row[i] * row[j]
    scale = max(
        (abs(system[i][j]) for i in range(4) for j in range(4)), default=0.0
    )
    if scale <= 0.0:
        return None
    for i in range(4):
        system[i][i] += 1e-12 * scale
    solution = _solve_gauss_single(system, rhs)
    if solution is None:
        return None
    center = (solution[0], solution[1], solution[2])
    radius_squared = solution[3] + _dot(center, center)
    if radius_squared <= 0.0:
        return None
    radius = math.sqrt(radius_squared)
    directions: list[Point3] = []
    for point in local:
        radial = _sub(point, center)
        length = _norm(radial)
        if length <= REL_EPS * diagonal:
            return None
        directions.append(_scale(radial, 1.0 / length))
    deviations = [
        abs(_norm(_sub(point, center)) - radius) for point in local
    ]
    if _max_abs(deviations) > SPHERE_FIT_REL * diagonal:
        return None
    return directions, center, diagonal


def _polar_chart(
    points: Sequence[Point3],
    directions: Sequence[Point3],
    center: Point3,
    pole: Point3,
) -> Chart | None:
    """Build one spherical polar chart for a fixed pole."""

    axis = _unit(pole)
    if axis is None:
        return None
    frame = _perp_basis(axis)
    if frame is None:
        return None
    e1, e2 = frame
    polar: list[float] = []
    azimuths: list[float] = []
    for direction in directions:
        cosine = min(1.0, max(-1.0, _dot(direction, axis)))
        polar.append(math.acos(cosine))
        azimuths.append(
            math.atan2(_dot(direction, e2), _dot(direction, e1))
        )
    if min(polar) <= 1e-6:
        return None
    cut_data = _angular_cut(azimuths)
    if cut_data is None:
        return None
    azimuth_start, covered, wrapped = cut_data
    if math.degrees(covered) > MAX_SPHERICAL_AZIMUTH_DEG:
        return None
    raw = list(zip(polar, wrapped))
    normalized = _normalise_parameters(raw)
    if normalized is None:
        return None
    parameters, theta_min, theta_span, phi_min, phi_span = normalized

    def mapper(point: Point3) -> Point2:
        radial = _sub(point, center)
        length = _norm(radial)
        if length <= 1e-15:
            raise ValueError("point is outside the spherical chart")
        direction = _scale(radial, 1.0 / length)
        theta = math.acos(
            min(1.0, max(-1.0, _dot(direction, axis)))
        )
        phi = math.atan2(
            _dot(direction, e2), _dot(direction, e1)
        )
        wrapped_phi = azimuth_start + (
            (phi - azimuth_start) % (2.0 * math.pi)
        )
        raw_v = (wrapped_phi - phi_min) / phi_span
        if raw_v < 0.0 or raw_v > 1.0:
            phi_max = phi_min + phi_span
            to_min = (wrapped_phi - phi_min) % (2.0 * math.pi)
            to_max = (phi_max - wrapped_phi) % (2.0 * math.pi)
            to_min = min(to_min, 2.0 * math.pi - to_min)
            to_max = min(to_max, 2.0 * math.pi - to_max)
            raw_v = 0.0 if to_min <= to_max else 1.0
            return (
                (theta - theta_min) / theta_span,
                (raw_v - phi_min) / phi_span,
            )
        return (
            (theta - theta_min) / theta_span,
            (wrapped_phi - phi_min) / phi_span,
        )

    for point, expected in zip(points, parameters):
        mapped = mapper(point)
        if not (
            math.isfinite(mapped[0])
            and math.isfinite(mapped[1])
            and abs(mapped[0] - expected[0]) <= 1e-9
            and abs(mapped[1] - expected[1]) <= 1e-9
        ):
            return None
    return Chart("spherical-polar", parameters, mapper)


def _spherical_candidates(points: Sequence[Point3]) -> list[Chart]:
    """Pole search for the spherical polar chart (dome/cup fallback)."""

    geometry = _spherical_geometry(points)
    if geometry is None:
        return []
    directions, center, _diagonal = geometry
    mean = _unit(_centroid(directions))
    seeds: list[Point3] = []
    if mean is not None:
        seeds.extend([mean, _scale(mean, -1.0)])
    covariance = _point_covariance(directions)
    for _value, vector in _jacobi_eigen(covariance):
        candidate = _unit(vector)
        if candidate is not None:
            seeds.extend([candidate, _scale(candidate, -1.0)])
    seeds.extend(_fibonacci_directions(SEARCH_DIRECTIONS))
    unique = _dedupe_directions(seeds)

    def coverage(pole: Point3) -> float | None:
        axis = _unit(pole)
        if axis is None:
            return None
        frame = _perp_basis(axis)
        if frame is None:
            return None
        e1, e2 = frame
        azimuths: list[float] = []
        polar: list[float] = []
        for direction in directions:
            cosine = min(1.0, max(-1.0, _dot(direction, axis)))
            polar.append(math.acos(cosine))
            azimuths.append(
                math.atan2(_dot(direction, e2), _dot(direction, e1))
            )
        if min(polar) <= 1e-6:
            return None
        cut_data = _angular_cut(azimuths)
        if cut_data is None:
            return None
        if math.degrees(cut_data[1]) > MAX_SPHERICAL_AZIMUTH_DEG:
            return None
        return cut_data[1]

    scored: list[tuple[float, Point3]] = []
    for pole in unique:
        value = coverage(pole)
        if value is not None:
            scored.append((value, pole))
    scored.sort(key=lambda item: item[0])
    charts: list[Chart] = []
    selected: list[Point3] = []
    for _value, pole in scored[:2]:
        current = pole
        best = coverage(current)
        step = math.radians(15.0)
        while step >= math.radians(0.5) and best is not None:
            frame = _perp_basis(current)
            if frame is None:
                break
            e1, e2 = frame
            improved = False
            for direction in (
                e1,
                _scale(e1, -1.0),
                e2,
                _scale(e2, -1.0),
            ):
                candidate = _unit(
                    _add(current, _scale(direction, step))
                )
                if candidate is None:
                    continue
                value = coverage(candidate)
                if value is not None and value < best - 1e-9:
                    current, best = candidate, value
                    improved = True
            if not improved:
                step *= 0.5
        if any(abs(_dot(current, other)) >= 0.995 for other in selected):
            continue
        chart = _polar_chart(points, directions, center, current)
        if chart is None:
            continue
        selected.append(current)
        charts.append(chart)
    return charts


def spherical_chart(points: Sequence[Point3]) -> Chart | None:
    """First spherical polar chart for a sphere-like dome/cup patch."""

    charts = _spherical_candidates(points)
    return charts[0] if charts else None


def stereographic_chart(points: Sequence[Point3]) -> Chart | None:
    """Stereographic plane unwrap as the full-cap fallback.

    The polar chart cannot represent a cap whose azimuth closes on itself
    (a non-periodic clamped B-spline would need matched seam controls), so
    a full azimuthal dome falls back to this single-valued plane chart.
    """

    geometry = _spherical_geometry(points)
    if geometry is None:
        return None
    directions, center, diagonal = geometry
    direction_center = _unit(_centroid(directions))
    if direction_center is None:
        return None
    frame = _perp_basis(direction_center)
    if frame is None:
        return None
    e1, e2 = frame

    def project(point: Point3) -> Point2 | None:
        radial = _sub(point, center)
        length = _norm(radial)
        if length <= REL_EPS * diagonal:
            return None
        direction = _scale(radial, 1.0 / length)
        denominator = 1.0 + _dot(direction, direction_center)
        if denominator <= 0.02:
            return None
        return (
            _dot(direction, e1) / denominator,
            _dot(direction, e2) / denominator,
        )

    raw: list[Point2] = []
    for point in points:
        value = project(point)
        if value is None:
            return None
        raw.append(value)
    normalized = _normalise_parameters(raw)
    if normalized is None:
        return None
    parameters, u_min, u_span, v_min, v_span = normalized

    def mapper(point: Point3) -> Point2:
        value = project(point)
        if value is None:
            raise ValueError("point is outside the stereographic chart")
        return (
            (value[0] - u_min) / u_span,
            (value[1] - v_min) / v_span,
        )

    for point, expected in zip(points, parameters):
        mapped = mapper(point)
        if not (
            math.isfinite(mapped[0])
            and math.isfinite(mapped[1])
            and abs(mapped[0] - expected[0]) <= 1e-9
            and abs(mapped[1] - expected[1]) <= 1e-9
        ):
            return None
    return Chart("stereographic", parameters, mapper)


def harmonic_chart(
    points: Sequence[Point3], triangles: Sequence[Triangle3]
) -> Chart | None:
    """Tutte/harmonic disk chart for an arbitrary single-boundary patch.

    The boundary loop is pinned to a circle by arc length and the interior
    vertices solve the uniform-weight discrete Laplace equation (SOR).  A
    disk triangulation with a convex boundary therefore has a fold-free
    parameterization by Tutte's theorem, which gives the general fallback
    for free-form patches that are neither swept nor sphere-like.  Groups
    with zero or several boundary loops (closed tubes, multi-trimmed
    holes) are refused here; the caller's topology gate has already ruled
    out non-manifold and creased meshes.
    """

    if len(points) < MIN_POINTS or len(triangles) < 4:
        return None
    if len(points) > HARMONIC_MAX_POINTS:
        return None
    started = time.monotonic()
    index = {point: position for position, point in enumerate(points)}
    adjacency: list[set[int]] = [set() for _ in points]
    edge_counts: dict[tuple[Point3, Point3], int] = {}
    for triangle in triangles:
        try:
            corners = [index[point] for point in triangle]
        except KeyError:
            return None
        for start, end in (
            (corners[0], corners[1]),
            (corners[1], corners[2]),
            (corners[2], corners[0]),
        ):
            adjacency[start].add(end)
            adjacency[end].add(start)
        for first, second in (
            (triangle[0], triangle[1]),
            (triangle[1], triangle[2]),
            (triangle[2], triangle[0]),
        ):
            key = (first, second) if first <= second else (second, first)
            edge_counts[key] = edge_counts.get(key, 0) + 1
    boundary_edges = [edge for edge, count in edge_counts.items() if count == 1]
    if len(boundary_edges) < 3:
        return None
    boundary_adjacency: dict[int, set[int]] = {}
    for first, second in boundary_edges:
        first_index = index[first]
        second_index = index[second]
        boundary_adjacency.setdefault(first_index, set()).add(second_index)
        boundary_adjacency.setdefault(second_index, set()).add(first_index)
    if any(len(neighbours) != 2 for neighbours in boundary_adjacency.values()):
        return None
    unvisited = set(boundary_adjacency)
    loops: list[list[int]] = []
    while unvisited:
        start = min(unvisited)
        loop = [start]
        unvisited.remove(start)
        previous = -1
        current = start
        closed = False
        while True:
            following = [
                neighbour
                for neighbour in boundary_adjacency[current]
                if neighbour != previous
            ]
            if not following:
                break
            candidate = min(following)
            if candidate == start:
                closed = True
                break
            if candidate in unvisited:
                unvisited.remove(candidate)
                loop.append(candidate)
                previous, current = current, candidate
                continue
            break
        if not closed:
            return None
        loops.append(loop)
    if len(loops) != 1:
        return None
    boundary = loops[0]
    if len(boundary) < 4 or len(boundary) >= len(points):
        return None
    lengths = [
        _norm(_sub(points[boundary[index]], points[boundary[index + 1]]))
        for index in range(len(boundary) - 1)
    ]
    lengths.append(
        _norm(_sub(points[boundary[-1]], points[boundary[0]]))
    )
    total = sum(lengths)
    if not math.isfinite(total) or total <= 0.0:
        return None
    raw: list[Point2] = [None] * len(points)  # type: ignore[list-item]
    accumulated = 0.0
    for position, vertex in enumerate(boundary):
        fraction = accumulated / total
        angle = 2.0 * math.pi * fraction
        raw[vertex] = (math.cos(angle), math.sin(angle))
        accumulated += lengths[position]
    interior = [vertex for vertex, value in enumerate(raw) if value is None]
    if not interior:
        return None
    for vertex in interior:
        raw[vertex] = (0.0, 0.0)
    for iteration in range(HARMONIC_MAX_ITERATIONS):
        if (
            iteration % 100 == 99
            and time.monotonic() - started > HARMONIC_TIME_BUDGET_S
        ):
            break
        largest = 0.0
        for vertex in interior:
            neighbours = adjacency[vertex]
            if not neighbours:
                return None
            count = float(len(neighbours))
            average_u = sum(raw[other][0] for other in neighbours) / count
            average_v = sum(raw[other][1] for other in neighbours) / count
            current_u, current_v = raw[vertex]
            next_u = current_u + HARMONIC_SOR * (average_u - current_u)
            next_v = current_v + HARMONIC_SOR * (average_v - current_v)
            largest = max(
                largest,
                abs(next_u - current_u),
                abs(next_v - current_v),
            )
            raw[vertex] = (next_u, next_v)
        if largest < HARMONIC_TOL:
            break
    if any(
        not (math.isfinite(value[0]) and math.isfinite(value[1]))
        for value in raw
    ):
        return None
    normalized = _normalise_parameters(raw)
    if normalized is None:
        return None
    parameters, u_min, u_span, v_min, v_span = normalized
    vertex_uv = {
        point: parameters[position]
        for position, point in enumerate(points)
    }

    def vertex_parameter(point: Point3) -> Point2:
        try:
            return vertex_uv[point]
        except KeyError as exc:
            raise ValueError("point is not a chart vertex") from exc

    derived: dict[Point3, Point2] = {}
    seen_edges: set[tuple[Point3, Point3]] = set()
    for triangle in triangles:
        a, b, c = triangle
        uv_a = vertex_parameter(a)
        uv_b = vertex_parameter(b)
        uv_c = vertex_parameter(c)
        centroid = (
            (a[0] + b[0] + c[0]) / 3.0,
            (a[1] + b[1] + c[1]) / 3.0,
            (a[2] + b[2] + c[2]) / 3.0,
        )
        derived[centroid] = (
            (uv_a[0] + uv_b[0] + uv_c[0]) / 3.0,
            (uv_a[1] + uv_b[1] + uv_c[1]) / 3.0,
        )
        for start, end in ((a, b), (b, c), (c, a)):
            key = (start, end) if start <= end else (end, start)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            uv_start = vertex_parameter(start)
            uv_end = vertex_parameter(end)
            midpoint = (
                (start[0] + end[0]) / 2.0,
                (start[1] + end[1]) / 2.0,
                (start[2] + end[2]) / 2.0,
            )
            derived[midpoint] = (
                (uv_start[0] + uv_end[0]) / 2.0,
                (uv_start[1] + uv_end[1]) / 2.0,
            )

    def mapper(point: Point3) -> Point2:
        try:
            return vertex_uv[point]
        except KeyError:
            pass
        try:
            return derived[point]
        except KeyError as exc:
            raise ValueError("point is not inside the harmonic chart") from exc

    del u_min, u_span, v_min, v_span
    return Chart("harmonic-disk", parameters, mapper)


def _boundary_loop(triangles: Sequence[Triangle3]) -> list[Point3] | None:
    """Ordered boundary loop of a manifold-with-boundary triangle mesh.

    ``None`` unless every boundary vertex has exactly two boundary
    neighbours and the boundary is a single closed chain: the strip chart
    has no seam to open a closed tube with and no second rail for a hole.
    """

    owners = _edge_owners(triangles)
    boundary = [edge for edge, shared in owners.items() if len(shared) == 1]
    if len(boundary) < 3:
        return None
    neighbours: dict[Point3, set[Point3]] = {}
    for first, second in boundary:
        neighbours.setdefault(first, set()).add(second)
        neighbours.setdefault(second, set()).add(first)
    if any(len(item) != 2 for item in neighbours.values()):
        return None
    start = min(neighbours)
    loop = [start]
    previous: Point3 | None = None
    current = start
    while True:
        following = [item for item in neighbours[current] if item != previous]
        if not following:
            return None
        candidate = min(following)
        if candidate == start:
            break
        if candidate in loop:
            return None
        loop.append(candidate)
        previous, current = current, candidate
    if len(loop) != len(neighbours):
        return None
    return loop


def _strip_corners(loop: Sequence[Point3]) -> list[int] | None:
    """Four loop positions splitting the boundary into rails and ends.

    The strongest turning angles are the junctions where a blend band meets
    its ends; they are taken with a minimum loop separation so a finely
    tessellated corner cannot consume two slots.  A corner-free oval falls
    back to the four equal-perimeter points.
    """

    count = len(loop)
    turning: list[float] = []
    for index in range(count):
        before = _sub(loop[index], loop[index - 1])
        after = _sub(loop[(index + 1) % count], loop[index])
        length_before = _norm(before)
        length_after = _norm(after)
        if length_before <= 0.0 or length_after <= 0.0:
            turning.append(0.0)
            continue
        cosine = max(
            -1.0,
            min(1.0, _dot(before, after) / (length_before * length_after)),
        )
        turning.append(math.degrees(math.acos(cosine)))
    separation = max(2, count // 64)
    picked: list[int] = []
    for index in sorted(
        range(count), key=lambda item: turning[item], reverse=True
    ):
        if len(picked) == 4:
            break
        if turning[index] < STRIP_CORNER_DEG:
            break
        if all(
            min((index - other) % count, (other - index) % count) > separation
            for other in picked
        ):
            picked.append(index)
    if len(picked) == 4:
        return sorted(picked)
    lengths = [
        _norm(_sub(loop[(index + 1) % count], loop[index]))
        for index in range(count)
    ]
    total = sum(lengths)
    if total <= 0.0:
        return None
    targets = [0.25 * total, 0.5 * total, 0.75 * total]
    picked = [0]
    accumulated = 0.0
    for index, length in enumerate(lengths):
        accumulated += length
        while targets and accumulated >= targets[0]:
            picked.append(index)
            targets.pop(0)
    unique = sorted(set(picked))
    return unique if len(unique) == 4 else None


def _strip_harmonic(
    adjacency: Sequence[set[int]],
    boundary: dict[int, Point2],
    *,
    deadline: float,
) -> list[Point2] | None:
    """Harmonic extension of fixed boundary UV values (SOR)."""

    values: list[Point2] = [
        boundary.get(index, (0.5, 0.5)) for index in range(len(adjacency))
    ]
    interior = [
        index for index in range(len(adjacency)) if index not in boundary
    ]
    for iteration in range(STRIP_MAX_ITERATIONS):
        if iteration % 25 == 24 and time.monotonic() > deadline:
            break
        largest = 0.0
        for index in interior:
            neighbours = adjacency[index]
            if not neighbours:
                continue
            inverse = 1.0 / len(neighbours)
            average_u = sum(values[item][0] for item in neighbours) * inverse
            average_v = sum(values[item][1] for item in neighbours) * inverse
            current_u, current_v = values[index]
            next_u = current_u + STRIP_SOR * (average_u - current_u)
            next_v = current_v + STRIP_SOR * (average_v - current_v)
            values[index] = (next_u, next_v)
            largest = max(
                largest, abs(next_u - current_u), abs(next_v - current_v)
            )
        if largest < STRIP_TOL:
            break
    if any(
        not (math.isfinite(item[0]) and math.isfinite(item[1]))
        for item in values
    ):
        return None
    return values


def _closest_barycentric(
    point: Point3, a: Point3, b: Point3, c: Point3
) -> tuple[float, float, float]:
    """Barycentric coordinates of the closest point of triangle ``abc``.

    Ericson's region test: the closest point is projected into a vertex, an
    edge or the interior, and the returned weights sum to one.
    """

    ab = _sub(b, a)
    ac = _sub(c, a)
    ap = _sub(point, a)
    d1 = _dot(ab, ap)
    d2 = _dot(ac, ap)
    if d1 <= 0.0 and d2 <= 0.0:
        return 1.0, 0.0, 0.0
    bp = _sub(point, b)
    d3 = _dot(ab, bp)
    d4 = _dot(ac, bp)
    if d3 >= 0.0 and d4 <= d3:
        return 0.0, 1.0, 0.0
    vc = d1 * d4 - d3 * d2
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        fraction = d1 / (d1 - d3)
        return 1.0 - fraction, fraction, 0.0
    cp = _sub(point, c)
    d5 = _dot(ab, cp)
    d6 = _dot(ac, cp)
    if d6 >= 0.0 and d5 <= d6:
        return 0.0, 0.0, 1.0
    vb = d5 * d2 - d1 * d6
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        fraction = d2 / (d2 - d6)
        return 1.0 - fraction, 0.0, fraction
    va = d3 * d6 - d5 * d4
    if va <= 0.0 and (d4 - d3) >= 0.0 and (d5 - d6) >= 0.0:
        fraction = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        return 0.0, 1.0 - fraction, fraction
    denominator = va + vb + vc
    if denominator == 0.0:
        return 1.0, 0.0, 0.0
    inverse = 1.0 / denominator
    middle = vb * inverse
    last = vc * inverse
    return 1.0 - middle - last, middle, last


def ruling_strip_chart(
    points: Sequence[Point3], triangles: Sequence[Triangle3]
) -> Chart | None:
    """Boundary-ruling strip UV chart for a single-boundary patch.

    The boundary loop is cut at four corner positions into four chains; the
    two opposite chains with the larger total length are the *rails* and the
    other two are the *ends*.  Along rail A ``v = 0`` and along rail B
    ``v = 1``, ``u`` runs from the end before rail A to the end after it, and
    the ends blend ``v`` linearly, so the boundary assignment is a continuous
    Coons frame.  The interior UV is the harmonic extension of that frame:
    on a blend band the rails are its contact curves and the parameter lines
    follow the ruling direction, which is what a tensor-product net needs to
    stay near-isometric on a strip.

    Refused (``None``) for closed tubes, several boundary loops, groups over
    the point budget and degenerate frames.  The chart is a pure
    parameterisation: every residual, Jacobian and schema gate is still
    applied by the caller.
    """

    if len(points) < MIN_POINTS or len(points) > STRIP_MAX_POINTS:
        return None
    if len(triangles) < 4:
        return None
    loop = _boundary_loop(triangles)
    if loop is None or len(loop) < STRIP_MIN_BOUNDARY:
        return None
    corners = _strip_corners(loop)
    if corners is None:
        return None
    index = {point: position for position, point in enumerate(points)}
    try:
        loop_index = [index[point] for point in loop]
    except KeyError:
        return None
    adjacency: list[set[int]] = [set() for _ in points]
    for triangle in triangles:
        try:
            corners_index = [index[point] for point in triangle]
        except KeyError:
            return None
        for start, end in (
            (corners_index[0], corners_index[1]),
            (corners_index[1], corners_index[2]),
            (corners_index[2], corners_index[0]),
        ):
            adjacency[start].add(end)
            adjacency[end].add(start)
    if any(not neighbours for neighbours in adjacency):
        return None
    segments: list[list[int]] = []
    lengths: list[float] = []
    for position in range(4):
        start = corners[position]
        end = corners[(position + 1) % 4]
        chain = [start]
        current = start
        while current != end:
            current = (current + 1) % len(loop)
            chain.append(current)
        segments.append(chain)
        lengths.append(
            sum(
                _norm(_sub(loop[chain[step]], loop[chain[step + 1]]))
                for step in range(len(chain) - 1)
            )
        )
    if min(lengths) <= 0.0:
        return None
    if lengths[0] + lengths[2] >= lengths[1] + lengths[3]:
        rail_a, rail_b = 0, 2
    else:
        rail_a, rail_b = 1, 3
    end_after = (rail_a + 1) % 4
    boundary: dict[int, Point2] = {}
    for position, chain in enumerate(segments):
        steps = max(1, len(chain) - 1)
        for step, loop_position in enumerate(chain):
            fraction = step / steps
            if position == rail_a:
                uv = (fraction, 0.0)
            elif position == rail_b:
                uv = (1.0 - fraction, 1.0)
            elif position == end_after:
                uv = (1.0, fraction)
            else:
                uv = (0.0, 1.0 - fraction)
            boundary[loop_index[loop_position]] = uv
    values = _strip_harmonic(
        adjacency,
        boundary,
        deadline=time.monotonic() + STRIP_TIME_BUDGET_S,
    )
    if values is None:
        return None
    normalized = _normalise_parameters(values)
    if normalized is None:
        return None
    parameters = normalized[0]
    # The fold gate compares the fitted patch normal with the mesh winding,
    # so a mirrored chart would read as a 100% fold.  Flip ``v`` when the
    # chart reverses the triangles' orientation.
    signed_area = 0.0
    for a, b, c in triangles:
        ua = parameters[index[a]]
        ub = parameters[index[b]]
        uc = parameters[index[c]]
        signed_area += (ub[0] - ua[0]) * (uc[1] - ua[1]) - (
            uc[0] - ua[0]
        ) * (ub[1] - ua[1])
    if signed_area < 0.0:
        parameters = tuple((u, 1.0 - v) for u, v in parameters)
    vertex_uv = {
        point: parameters[position] for position, point in enumerate(points)
    }
    derived: dict[Point3, Point2] = {}
    seen_edges: set[tuple[Point3, Point3]] = set()
    for triangle in triangles:
        a, b, c = triangle
        uv_a = vertex_uv[a]
        uv_b = vertex_uv[b]
        uv_c = vertex_uv[c]
        centroid = (
            (a[0] + b[0] + c[0]) / 3.0,
            (a[1] + b[1] + c[1]) / 3.0,
            (a[2] + b[2] + c[2]) / 3.0,
        )
        derived[centroid] = (
            (uv_a[0] + uv_b[0] + uv_c[0]) / 3.0,
            (uv_a[1] + uv_b[1] + uv_c[1]) / 3.0,
        )
        for start, end in ((a, b), (b, c), (c, a)):
            key = (start, end) if start <= end else (end, start)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            uv_start = vertex_uv[start]
            uv_end = vertex_uv[end]
            midpoint = (
                (start[0] + end[0]) / 2.0,
                (start[1] + end[1]) / 2.0,
                (start[2] + end[2]) / 2.0,
            )
            derived[midpoint] = (
                (uv_start[0] + uv_end[0]) / 2.0,
                (uv_start[1] + uv_end[1]) / 2.0,
            )
    triangle_uv = [
        (vertex_uv[a], vertex_uv[b], vertex_uv[c]) for a, b, c in triangles
    ]

    def mapper(point: Point3) -> Point2:
        try:
            return vertex_uv[point]
        except KeyError:
            pass
        try:
            return derived[point]
        except KeyError:
            pass
        best_distance = math.inf
        best_uv = (0.5, 0.5)
        for triangle, uv in zip(triangles, triangle_uv):
            first, second, third = _closest_barycentric(point, *triangle)
            sample = (
                first * triangle[0][0]
                + second * triangle[1][0]
                + third * triangle[2][0],
                first * triangle[0][1]
                + second * triangle[1][1]
                + third * triangle[2][1],
                first * triangle[0][2]
                + second * triangle[1][2]
                + third * triangle[2][2],
            )
            distance = _norm(_sub(sample, point))
            if distance < best_distance:
                best_distance = distance
                best_uv = (
                    first * uv[0][0] + second * uv[1][0] + third * uv[2][0],
                    first * uv[0][1] + second * uv[1][1] + third * uv[2][1],
                )
        return best_uv

    return Chart("ruling-strip", parameters, mapper)


def _solve_gauss_single(
    matrix: list[list[float]], rhs: list[float]
) -> list[float] | None:
    """One-right-hand-side Gaussian elimination for the Kasa 4x4 system."""

    n = len(matrix)
    if n == 0 or len(rhs) != n:
        return None
    augmented = [list(matrix[i]) + [rhs[i]] for i in range(n)]
    scale = max(
        (abs(augmented[i][j]) for i in range(n) for j in range(n)),
        default=0.0,
    )
    floor = 1e-14 * max(scale, 1e-300)
    for column in range(n):
        pivot_row = max(
            range(column, n), key=lambda row: abs(augmented[row][column])
        )
        pivot = augmented[pivot_row][column]
        if abs(pivot) <= floor or not math.isfinite(pivot):
            return None
        if pivot_row != column:
            augmented[column], augmented[pivot_row] = (
                augmented[pivot_row],
                augmented[column],
            )
        inverse = 1.0 / pivot
        for j in range(column, n + 1):
            augmented[column][j] *= inverse
        for row in range(n):
            if row == column:
                continue
            factor = augmented[row][column]
            if factor == 0.0:
                continue
            for j in range(column, n + 1):
                augmented[row][j] -= factor * augmented[column][j]
    return [augmented[i][n] for i in range(n)]


def _bbox_diagonal(points: Sequence[Point3]) -> float:
    lows = [min(point[i] for point in points) for i in range(3)]
    highs = [max(point[i] for point in points) for i in range(3)]
    return _norm(
        (
            highs[0] - lows[0],
            highs[1] - lows[1],
            highs[2] - lows[2],
        )
    )


# ---------------------------------------------------------------------------
# Group decoding, topology and crease gate
# ---------------------------------------------------------------------------


def _position(vertices: object, ref: object) -> Point3:
    if isinstance(ref, int) and not isinstance(ref, bool):
        point = vertices[ref]  # type: ignore[index]
    else:
        point = ref
    return (float(point[0]), float(point[1]), float(point[2]))  # type: ignore[index]


def _group_triangles(
    vertices: object, group: FaceGroup
) -> list[Triangle3]:
    triangles: list[Triangle3] = []
    for triangle in group.triangles:
        if len(triangle) != 3:  # type: ignore[arg-type]
            continue
        corners = tuple(
            _position(vertices, ref) for ref in triangle  # type: ignore[arg-type]
        )
        triangles.append((corners[0], corners[1], corners[2]))
    return triangles


def _unique_points(triangles: Sequence[Triangle3]) -> list[Point3]:
    seen: set[Point3] = set()
    points: list[Point3] = []
    for triangle in triangles:
        for point in triangle:
            if point in seen:
                continue
            seen.add(point)
            points.append(point)
    return points


def _edge_owners(
    triangles: Sequence[Triangle3],
) -> dict[tuple[Point3, Point3], list[int]]:
    owners: dict[tuple[Point3, Point3], list[int]] = {}
    for index, triangle in enumerate(triangles):
        for start, end in (
            (triangle[0], triangle[1]),
            (triangle[1], triangle[2]),
            (triangle[2], triangle[0]),
        ):
            key = (start, end) if start <= end else (end, start)
            owners.setdefault(key, []).append(index)
    return owners


def _topology_gate(
    triangles: Sequence[Triangle3],
) -> tuple[str | None, float]:
    """Single component, no crease, no non-manifold edge, few degenerates.

    Returns ``(refusal_or_None, bbox_diagonal)``.
    """

    if len(triangles) < 2:
        return "few-triangles", 0.0
    points = _unique_points(triangles)
    diagonal = _bbox_diagonal(points)
    if diagonal <= 0.0:
        return "degenerate-triangles", 0.0
    area_floor = REL_EPS * diagonal * diagonal
    areas = [_triangle_area(triangle) for triangle in triangles]
    degenerate = sum(1 for area in areas if area <= area_floor)
    if degenerate * 50 > len(triangles):
        return "degenerate-triangles", diagonal
    normals: list[Point3 | None] = []
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        length = _norm(cross)
        normals.append(
            _scale(cross, 1.0 / length) if length > 0.0 else None
        )
    owners = _edge_owners(triangles)
    parent = list(range(len(triangles)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        root_left = find(left)
        root_right = find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    crease_cosine = math.cos(math.radians(CREASE_ANGLE_DEG))
    for edge, shared in owners.items():
        if len(shared) > 2:
            return "nonmanifold", diagonal
        if len(shared) == 2:
            union(shared[0], shared[1])
            first = normals[shared[0]]
            second = normals[shared[1]]
            if first is None or second is None:
                continue
            if _dot(first, second) < crease_cosine:
                return "sharp-crease", diagonal
    if len({find(index) for index in range(len(triangles))}) != 1:
        return "disconnected", diagonal
    return None, diagonal


# ---------------------------------------------------------------------------
# Tensor-product solver
# ---------------------------------------------------------------------------


ControlCounts = tuple[int, int]


def _knot_lanes(
    counts: ControlCounts,
) -> tuple[
    tuple[float, ...],
    tuple[int, ...],
    tuple[float, ...],
    tuple[int, ...],
]:
    """Clamped open-uniform knot lanes for a rectangular control net."""

    u_count, v_count = counts
    u_knots, u_multiplicities = open_uniform_knots(u_count, DEGREE)
    v_knots, v_multiplicities = open_uniform_knots(v_count, DEGREE)
    return u_knots, u_multiplicities, v_knots, v_multiplicities


def _basis_entries(
    u_knots: Sequence[float],
    u_multiplicities: Sequence[int],
    v_knots: Sequence[float],
    v_multiplicities: Sequence[int],
    v_count: int,
    u: float,
    v: float,
) -> tuple[tuple[int, float], ...]:
    """The non-zero tensor-product basis entries of one (u, v) sample."""

    u_start, u_values, _u = basis_row(
        u_knots, u_multiplicities, DEGREE, u
    )
    v_start, v_values, _v = basis_row(
        v_knots, v_multiplicities, DEGREE, v
    )
    entries: list[tuple[int, float]] = []
    for i, u_value in enumerate(u_values):
        if u_value == 0.0:
            continue
        row = (u_start + i) * v_count
        for j, v_value in enumerate(v_values):
            if v_value == 0.0:
                continue
            entries.append((row + v_start + j, u_value * v_value))
    return tuple(entries)


def _sample_rows(
    lanes: tuple[
        tuple[float, ...],
        tuple[int, ...],
        tuple[float, ...],
        tuple[int, ...],
    ],
    counts: ControlCounts,
    parameters: Sequence[Point2],
) -> list[tuple[tuple[int, float], ...]]:
    u_knots, u_multiplicities, v_knots, v_multiplicities = lanes
    v_count = counts[1]
    return [
        _basis_entries(
            u_knots,
            u_multiplicities,
            v_knots,
            v_multiplicities,
            v_count,
            u,
            v,
        )
        for u, v in parameters
    ]


def _evaluate_entries(
    controls: Sequence[Sequence[Point3]],
    v_count: int,
    entries: Sequence[tuple[int, float]],
) -> Point3:
    x = y = z = 0.0
    for index, weight in entries:
        i, j = divmod(index, v_count)
        point = controls[i][j]
        x += weight * point[0]
        y += weight * point[1]
        z += weight * point[2]
    return (x, y, z)


def _affine_background(
    parameters: Sequence[Point2], points: Sequence[Point3]
) -> tuple[Point3, Point3, Point3, float, float]:
    """Least-squares ``p(u, v) = a + b (u - um) + c (v - vm)`` background."""

    count = float(len(parameters))
    mean_u = sum(value[0] for value in parameters) / count
    mean_v = sum(value[1] for value in parameters) / count
    sxx = sxy = syy = 0.0
    sums = [0.0, 0.0, 0.0]
    sum_x = [0.0, 0.0, 0.0]
    sum_y = [0.0, 0.0, 0.0]
    for (u, v), point in zip(parameters, points):
        du = u - mean_u
        dv = v - mean_v
        sxx += du * du
        sxy += du * dv
        syy += dv * dv
        for axis in range(3):
            sums[axis] += point[axis]
            sum_x[axis] += du * point[axis]
            sum_y[axis] += dv * point[axis]
    # A centered design makes the intercept the plain mean and keeps the
    # 2x2 slope system well conditioned.
    intercept = [value / count for value in sums]
    determinant = sxx * syy - sxy * sxy
    slope_u = [0.0, 0.0, 0.0]
    slope_v = [0.0, 0.0, 0.0]
    if abs(determinant) > 1e-18 * max(sxx * syy, 1.0):
        inverse = 1.0 / determinant
        for axis in range(3):
            slope_u[axis] = (
                sum_x[axis] * syy - sum_y[axis] * sxy
            ) * inverse
            slope_v[axis] = (
                sum_y[axis] * sxx - sum_x[axis] * sxy
            ) * inverse
    return (
        (intercept[0], intercept[1], intercept[2]),
        (slope_u[0], slope_u[1], slope_u[2]),
        (slope_v[0], slope_v[1], slope_v[2]),
        mean_u,
        mean_v,
    )


def _prior_grid(
    counts: ControlCounts,
    lanes: tuple[
        tuple[float, ...],
        tuple[int, ...],
        tuple[float, ...],
        tuple[int, ...],
    ],
    background: tuple[Point3, Point3, Point3, float, float],
) -> list[Point3]:
    u_knots, u_multiplicities, v_knots, v_multiplicities = lanes
    u_abscissae = greville_abscissae(
        u_knots, u_multiplicities, DEGREE
    )
    v_abscissae = greville_abscissae(
        v_knots, v_multiplicities, DEGREE
    )
    intercept, slope_u, slope_v, mean_u, mean_v = background
    grid: list[Point3] = []
    for u in u_abscissae:
        for v in v_abscissae:
            grid.append(
                _add(
                    _add(intercept, _scale(slope_u, u - mean_u)),
                    _scale(slope_v, v - mean_v),
                )
            )
    return grid


def _regularized_net(
    lanes: tuple[
        tuple[float, ...],
        tuple[int, ...],
        tuple[float, ...],
        tuple[int, ...],
    ],
    counts: ControlCounts,
    fit_rows: Sequence[Sequence[tuple[int, float]]],
    fit_points: Sequence[Point3],
    fit_parameters: Sequence[Point2],
) -> list[list[Point3]] | None:
    """Solve one clamped cubic net with ridge + Laplacian regularisation."""

    u_count, v_count = counts
    size = u_count * v_count
    matrix = [[0.0] * size for _ in range(size)]
    rhs = [[0.0] * size for _ in range(3)]
    for entries, point in zip(fit_rows, fit_points):
        for left, left_weight in entries:
            rhs[0][left] += left_weight * point[0]
            rhs[1][left] += left_weight * point[1]
            rhs[2][left] += left_weight * point[2]
            row = matrix[left]
            for right, right_weight in entries:
                row[right] += left_weight * right_weight
    diagonal = max(
        (matrix[index][index] for index in range(size)), default=0.0
    )
    if diagonal <= 0.0 or not math.isfinite(diagonal):
        return None
    background = _affine_background(fit_parameters, fit_points)
    prior = _prior_grid(counts, lanes, background)

    ridge = RIDGE_REL * diagonal
    for index in range(size):
        matrix[index][index] += ridge
        rhs[0][index] += ridge * prior[index][0]
        rhs[1][index] += ridge * prior[index][1]
        rhs[2][index] += ridge * prior[index][2]

    laplacian = LAPLACIAN_REL * diagonal
    for i in range(u_count):
        for j in range(v_count):
            center_index = i * v_count + j
            neighbours: list[int] = []
            if i > 0:
                neighbours.append((i - 1) * v_count + j)
            if i + 1 < u_count:
                neighbours.append((i + 1) * v_count + j)
            if j > 0:
                neighbours.append(i * v_count + j - 1)
            if j + 1 < v_count:
                neighbours.append(i * v_count + j + 1)
            weights = [(center_index, 1.0)] + [
                (neighbour, -1.0 / len(neighbours))
                for neighbour in neighbours
            ]
            target = [0.0, 0.0, 0.0]
            for neighbour, weight in weights[1:]:
                for axis in range(3):
                    target[axis] += weight * prior[neighbour][axis]
            for left, left_weight in weights:
                row = matrix[left]
                for right, right_weight in weights:
                    row[right] += laplacian * left_weight * right_weight
                for axis in range(3):
                    rhs[axis][left] += (
                        laplacian * left_weight * target[axis]
                    )

    solution = _solve_spd(matrix, rhs)
    if solution is None:
        return None
    return [
        [
            (solution[0][i * v_count + j],
             solution[1][i * v_count + j],
             solution[2][i * v_count + j])
            for j in range(v_count)
        ]
        for i in range(u_count)
    ]


def _fit_rows_subset(
    parameters: Sequence[Point2],
) -> list[int]:
    """Deterministic fit subset; validation still grades every point."""

    count = len(parameters)
    if count <= MAX_FIT_POINTS:
        return list(range(count))
    indices: set[int] = set()
    for axis in range(2):
        indices.add(min(range(count), key=lambda index: parameters[index][axis]))
        indices.add(max(range(count), key=lambda index: parameters[index][axis]))
    stride_count = max(1, MAX_FIT_POINTS - len(indices))
    for step in range(stride_count):
        indices.add(round(step * (count - 1) / max(1, stride_count - 1)))
    return sorted(indices)


def _axis_control_cap(parameters: Sequence[Point2], axis: int) -> int:
    levels = {round(value[axis], 9) for value in parameters}
    return min(CONTROL_LADDER[-1], len(levels))


def _control_ladders(
    parameters: Sequence[Point2], point_count: int
) -> list[ControlCounts]:
    """Rectangular control ladders capped by each axis' independent levels.

    A tensor-product fit cannot determine more u controls than there are
    independent u parameter levels: a coarse lathe tessellation with six
    axial rings but a fine angular sweep would otherwise leave two u
    control rows unconstrained, and the least-squares net oscillates
    between the rings even while every vertex stays inside tolerance.
    Capping each axis at its distinct-level count and refining the other
    axis independently is the honest fix.
    """

    cap_u = _axis_control_cap(parameters, 0)
    cap_v = _axis_control_cap(parameters, 1)
    if cap_u < 4 or cap_v < 4:
        return []
    ladder: list[ControlCounts] = []
    for value in CONTROL_LADDER:
        pair = (min(value, cap_u), min(value, cap_v))
        if pair in ladder:
            continue
        if pair[0] * pair[1] > max(16, point_count):
            continue
        ladder.append(pair)
    return ladder


def _derived_points(
    triangles: Sequence[Triangle3],
) -> list[Point3]:
    """All triangle centroids and all unique edge midpoints."""

    derived: list[Point3] = []
    seen_edges: set[tuple[Point3, Point3]] = set()
    for triangle in triangles:
        a, b, c = triangle
        derived.append(
            (
                (a[0] + b[0] + c[0]) / 3.0,
                (a[1] + b[1] + c[1]) / 3.0,
                (a[2] + b[2] + c[2]) / 3.0,
            )
        )
        for start, end in ((a, b), (b, c), (c, a)):
            key = (start, end) if start <= end else (end, start)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            derived.append(
                (
                    (start[0] + end[0]) / 2.0,
                    (start[1] + end[1]) / 2.0,
                    (start[2] + end[2]) / 2.0,
                )
            )
    return derived


def _build_surface(
    controls: Sequence[Sequence[Point3]],
    lanes: tuple[
        tuple[float, ...],
        tuple[int, ...],
        tuple[float, ...],
        tuple[int, ...],
    ],
    *,
    origin: Point3,
    rms_mm: float,
    max_mm: float,
    same_sense: bool,
) -> FaceSurface | None:
    u_knots, u_multiplicities, v_knots, v_multiplicities = lanes
    for knots, multiplicities in (
        (u_knots, u_multiplicities),
        (v_knots, v_multiplicities),
    ):
        if (
            len(multiplicities) != len(knots)
            or not multiplicities
            or multiplicities[0] != DEGREE + 1
            or multiplicities[-1] != DEGREE + 1
        ):
            return None
        if any(value <= 0 for value in multiplicities):
            return None
        if any(not math.isfinite(float(knot)) for knot in knots):
            return None
        if any(
            right <= left for left, right in zip(knots, knots[1:])
        ):
            return None
    world: list[list[Point3]] = []
    for row in controls:
        world_row: list[Point3] = []
        for point in row:
            if not all(math.isfinite(component) for component in point):
                return None
            world_row.append(_add(point, origin))
        world.append(world_row)
    params: dict[str, Any] = {
        "u_degree": DEGREE,
        "v_degree": DEGREE,
        "control_points": world,
        "u_knots": [float(knot) for knot in u_knots],
        "v_knots": [float(knot) for knot in v_knots],
        "u_multiplicities": [int(value) for value in u_multiplicities],
        "v_multiplicities": [int(value) for value in v_multiplicities],
    }
    try:
        validate_surface_params("B_SPLINE_SURFACE_WITH_KNOTS", params)
        return FaceSurface(
            entity="B_SPLINE_SURFACE_WITH_KNOTS",
            params=params,
            same_sense=bool(same_sense),
            provenance="fitted",
            rms_mm=float(rms_mm),
            max_mm=float(max_mm),
        )
    except (TypeError, ValueError):
        return None


def _fold_gate(
    params: dict[str, Any],
    chart: Chart,
    triangles: Sequence[Triangle3],
    diagonal: float,
) -> tuple[str | None, bool]:
    """Non-zero consistent Jacobian and orientation agreement with winding.

    Returns ``(refusal, same_sense)``.
    """

    cross_norms: list[float] = []
    for i in range(FOLD_GRID):
        u = i / (FOLD_GRID - 1)
        for j in range(FOLD_GRID):
            v = j / (FOLD_GRID - 1)
            derivative_u, derivative_v = surface_derivatives(params, u, v)
            cross_norms.append(_norm(_cross(derivative_u, derivative_v)))
    median = sorted(cross_norms)[len(cross_norms) // 2]
    floor = max(1e-9, 1e-6 * median)
    if min(cross_norms) <= floor:
        return "fold", True

    sample = list(triangles)
    if len(sample) > MAX_FOLD_TRIANGLES:
        stride = math.ceil(len(sample) / MAX_FOLD_TRIANGLES)
        sample = sample[::stride]
    positive = 0.0
    negative = 0.0
    for triangle in sample:
        a, b, c = triangle
        centroid = (
            (a[0] + b[0] + c[0]) / 3.0,
            (a[1] + b[1] + c[1]) / 3.0,
            (a[2] + b[2] + c[2]) / 3.0,
        )
        try:
            u, v = chart.parameter(centroid)
        except ValueError:
            return "chart", True
        if not (math.isfinite(u) and math.isfinite(v)):
            return "chart", True
        derivative_u, derivative_v = surface_derivatives(
            params, _clamp01(u), _clamp01(v)
        )
        surface_normal = _unit(_cross(derivative_u, derivative_v))
        if surface_normal is None:
            return "fold", True
        cross = _triangle_cross(triangle)
        area = 0.5 * _norm(cross)
        if area <= REL_EPS * diagonal * diagonal:
            continue
        if _dot(cross, surface_normal) >= 0.0:
            positive += area
        else:
            negative += area
    total = positive + negative
    if total <= 0.0:
        return "degenerate-triangles", True
    if negative > FOLD_AREA_SHARE * total:
        return "fold", True
    return None, positive >= negative


def _validate_candidate(
    chart: Chart,
    controls: Sequence[Sequence[Point3]],
    counts: ControlCounts,
    local_triangles: Sequence[Triangle3],
    origin: Point3,
    unique_residuals: Sequence[float],
    target: float,
    diagonal: float,
) -> tuple[FaceSurface | None, str, float, float]:
    """Grade derived evidence, Jacobian and schema for one candidate net."""

    lanes = _knot_lanes(counts)
    u_knots, u_multiplicities, v_knots, v_multiplicities = lanes
    v_count = counts[1]
    residuals = list(unique_residuals)
    for point in _derived_points(local_triangles):
        try:
            u, v = chart.parameter(point)
        except ValueError:
            return None, "chart", _max_abs(residuals), _rms(residuals)
        if not (math.isfinite(u) and math.isfinite(v)):
            return None, "chart", _max_abs(residuals), _rms(residuals)
        entries = _basis_entries(
            u_knots,
            u_multiplicities,
            v_knots,
            v_multiplicities,
            v_count,
            _clamp01(u),
            _clamp01(v),
        )
        sample = _evaluate_entries(controls, v_count, entries)
        residuals.append(_norm(_sub(sample, point)))
    maximum = _max_abs(residuals)
    rms = _rms(residuals)
    if maximum > target:
        return None, "residual", maximum, rms

    provisional = _build_surface(
        controls,
        lanes,
        origin=origin,
        rms_mm=rms,
        max_mm=maximum,
        same_sense=True,
    )
    if provisional is None:
        return None, "schema", maximum, rms
    refusal, same_sense = _fold_gate(
        provisional.params, chart, local_triangles, diagonal
    )
    if refusal is not None:
        return None, refusal, maximum, rms
    surface = _build_surface(
        controls,
        lanes,
        origin=origin,
        rms_mm=rms,
        max_mm=maximum,
        same_sense=same_sense,
    )
    if surface is None:
        return None, "schema", maximum, rms
    return surface, "", maximum, rms


# ---------------------------------------------------------------------------
# Public fitting entry points
# ---------------------------------------------------------------------------


def _attempt(
    surface: FaceSurface | None,
    chart: str,
    controls: int,
    maximum: float,
    rms: float,
    refusal: str | None,
) -> FreeformAttempt:
    return FreeformAttempt(
        surface=surface,
        chart=chart,
        controls=controls,
        max_mm=maximum,
        rms_mm=rms,
        refusal=refusal,
    )


def _fit_chart(
    chart: Chart,
    local_points: Sequence[Point3],
    local_triangles: Sequence[Triangle3],
    origin: Point3,
    target: float,
    diagonal: float,
    deadline: float,
) -> tuple[FreeformAttempt, float, float]:
    """Run the control ladder on one chart.

    Returns ``(best_attempt, best_max, best_rms)``; the attempt is a
    success exactly when ``surface`` is set.
    """

    parameters = chart.parameters
    fit_indices = _fit_rows_subset(parameters)
    fit_points = [local_points[index] for index in fit_indices]
    fit_parameters = [parameters[index] for index in fit_indices]
    best = _attempt(None, chart.kind, 0, math.inf, math.inf, "residual")
    best_max = math.inf
    best_rms = math.inf
    for counts in _control_ladders(parameters, len(local_points)):
        if time.monotonic() > deadline:
            best = _attempt(
                None, chart.kind, 0, best_max, best_rms,
                "over-budget",
            )
            break
        lanes = _knot_lanes(counts)
        fit_rows = _sample_rows(lanes, counts, fit_parameters)
        controls = _regularized_net(
            lanes,
            counts,
            fit_rows,
            fit_points,
            fit_parameters,
        )
        if controls is None:
            continue
        unique_rows = _sample_rows(lanes, counts, parameters)
        residuals = [
            _norm(
                _sub(
                    _evaluate_entries(controls, counts[1], row),
                    point,
                )
            )
            for row, point in zip(unique_rows, local_points)
        ]
        total_controls = counts[0] * counts[1]
        maximum = _max_abs(residuals)
        rms = _rms(residuals)
        if maximum < best_max:
            best_max = maximum
            best_rms = rms
            best = _attempt(
                None, chart.kind, total_controls, maximum, rms, "residual"
            )
        if maximum <= target:
            surface, refusal, maximum, rms = _validate_candidate(
                chart,
                controls,
                counts,
                local_triangles,
                origin,
                residuals,
                target,
                diagonal,
            )
            if surface is not None:
                return (
                    _attempt(
                        surface,
                        chart.kind,
                        total_controls,
                        maximum,
                        rms,
                        None,
                    ),
                    maximum,
                    rms,
                )
            if maximum <= best_max:
                best = _attempt(
                    None,
                    chart.kind,
                    total_controls,
                    maximum,
                    rms,
                    refusal,
                )
                best_max = maximum
                best_rms = rms
    return best, best_max, best_rms


def analyze_freeform_group(
    vertices: object,
    group: FaceGroup,
    *,
    tol_mm: float = TOL_MM,
    time_budget_s: float = TIME_BUDGET_S,
) -> FreeformAttempt:
    """Fail-closed free-form attempt for one decoded face group.

    The returned ``FaceSurface`` (when present) has already passed every
    gate described in the module docstring.  A refusal carries the best
    residual observed, which is honest evidence rather than a silent
    fallback.
    """

    started = time.monotonic()
    deadline = started + max(0.1, float(time_budget_s))
    if not (math.isfinite(tol_mm) and tol_mm > 0.0):
        return _attempt(None, "", 0, math.inf, math.inf, "tolerance")
    target = tol_mm * TARGET_RATIO
    triangles = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    if len(points) < MIN_POINTS:
        return _attempt(None, "", 0, math.inf, math.inf, "few-points")
    if len(points) > MAX_UNIQUE_POINTS:
        return _attempt(None, "", 0, math.inf, math.inf, "over-budget")
    refusal, diagonal = _topology_gate(triangles)
    if refusal is not None:
        return _attempt(None, "", 0, math.inf, math.inf, refusal)
    origin = _centroid(points)
    local_points = [_sub(point, origin) for point in points]
    local_triangles = [
        tuple(_sub(point, origin) for point in triangle)  # type: ignore[misc]
        for triangle in triangles
    ]

    charts: list[Chart] = []
    try:
        charts.extend(_spine_candidates(local_points, local_triangles))
        strip = ruling_strip_chart(local_points, local_triangles)
        if strip is not None:
            charts.append(strip)
        spherical = _spherical_candidates(local_points)
        charts.extend(spherical)
        if not spherical:
            stereographic = stereographic_chart(local_points)
            if stereographic is not None:
                charts.append(stereographic)
        harmonic = harmonic_chart(local_points, local_triangles)
        if harmonic is not None:
            charts.append(harmonic)
        planar = normal_chart(local_points)
        if planar is not None:
            charts.append(planar)
    except (ArithmeticError, ValueError):
        return _attempt(None, "", 0, math.inf, math.inf, "chart")
    if not charts:
        return _attempt(None, "", 0, math.inf, math.inf, "no-chart")

    probes: list[tuple[float, int, Chart]] = []
    for order, chart in enumerate(charts):
        if time.monotonic() > deadline:
            break
        ladder = _control_ladders(chart.parameters, len(local_points))
        if not ladder:
            continue
        counts = ladder[0]
        lanes = _knot_lanes(counts)
        fit_indices = _fit_rows_subset(chart.parameters)
        fit_parameters = [chart.parameters[index] for index in fit_indices]
        fit_points = [local_points[index] for index in fit_indices]
        rows = _sample_rows(lanes, counts, fit_parameters)
        controls = _regularized_net(
            lanes, counts, rows, fit_points, fit_parameters
        )
        if controls is None:
            continue
        all_rows = _sample_rows(lanes, counts, chart.parameters)
        maximum = _max_abs(
            [
                _norm(
                    _sub(
                        _evaluate_entries(controls, counts[1], row), point
                    )
                )
                for row, point in zip(all_rows, local_points)
            ]
        )
        probes.append((maximum, order, chart))
    if not probes:
        return _attempt(None, "", 0, math.inf, math.inf, "over-budget")
    probes.sort(key=lambda item: (item[0], item[1]))

    best = _attempt(None, "", 0, math.inf, math.inf, "no-chart")
    for _maximum, _order, chart in probes:
        attempt, _maximum, _rms = _fit_chart(
            chart,
            local_points,
            local_triangles,
            origin,
            target,
            diagonal,
            deadline,
        )
        if attempt.surface is not None:
            return attempt
        if attempt.max_mm < best.max_mm:
            best = attempt
        if time.monotonic() > deadline:
            return _attempt(
                None,
                attempt.chart,
                attempt.controls,
                best.max_mm,
                best.rms_mm,
                "over-budget",
            )
    return best


def fit_freeform_group(
    vertices: object,
    group: FaceGroup,
    *,
    tol_mm: float = TOL_MM,
    time_budget_s: float = TIME_BUDGET_S,
) -> FaceSurface | None:
    """The fitted patch, or ``None`` when any fail-closed gate refuses."""

    return analyze_freeform_group(
        vertices, group, tol_mm=tol_mm, time_budget_s=time_budget_s
    ).surface
