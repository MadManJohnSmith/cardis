"""Exact surface fitting over decoded face-group tessellations (cp-04/cp-05).

The fitter turns triangle soups carried by :class:`FaceGroup` records into
the analytic parameters that the exact STEP writer (``exact_solid.py``)
emits.  The unit of work is one face group: the vertices of its triangles,
with duplicated positions collapsed.

cp-04 shipped the plane and cylinder primitives.  cp-05 extends the Occam
ladder with the cone, sphere, torus and decoded B-spline matchers and adds
``fit_all_faces``, the full two-pass entry point:
planes first, then ``CYLINDRICAL_SURFACE`` -> ``CONICAL_SURFACE`` ->
``SPHERICAL_SURFACE`` -> ``TOROIDAL_SURFACE`` -> the decoded
``B_SPLINE_SURFACE_WITH_KNOTS``.  ``refine_face_groups`` keeps its cp-04
contract (planes + cylinders) unchanged; dyn-134 phase 2 adds an opt-in
final decoded pass for the groups its historical ladder leaves unfitted.

Numerical design (the corpus reaches ``|X| ~ 5000 mm`` where a naive
``x**2`` normal-equation cancellation destroys the last five digits):

- every fit runs on points CENTERED at the group centroid in ``float64``;
  only the final ``origin`` / ``radius`` are translated back;
- the plane normal is the smallest eigenvector of the area-weighted point
  covariance (Jacobi 3x3) and is oriented by the triangle winding;
- a cylinder axis is seeded from the area-squared Gram matrix
  ``G = sum c c^T`` (``c`` = triangle cross), from neighbour plane normals
  and their pairwise crosses (the 30 degree fillet rescue), and from
  decoded ``33 37`` circle records; each seed is refined by a
  five-parameter Levenberg-Marquardt fit ``(dtheta1, dtheta2, du1, du2, R)``
  with a numerically differentiated Jacobian and per-parameter damping;
- seed axes are deduplicated inside ``1e-3 rad`` and capped, neighbour
  crosses are expanded exactly once (a pre-expanded pool is never crossed
  again), and a fast Kasa 2D residual ranks the seeds so only the best few
  reach the LM;
- large groups run the LM on a deterministic representative subset (bbox
  extremes plus a uniform stride) and re-evaluate the final RMS / max on
  every unique vertex, so one outlier can never be averaged away;
- a cone seed comes from the area-weighted scatter of the triangle normals
  about their mean (its smallest eigenvector is the axis) plus neighbour
  axes; ``rho = r0 + tan(alpha) h`` is a linear regression and the six
  parameter LM minimises the exact perpendicular residual
  ``(rho - r0) cos(alpha) - h sin(alpha)``;
- a sphere starts from the exactly centered algebraic Kasa system (4x4)
  and refines ``(dx, dy, dz, dR)`` on ``||p - c|| - R``;
- a torus projects the points to ``(h, rho)``, fits a Kasa circle there
  for ``(h0, R, r)`` and refines seven parameters on
  ``sqrt((rho - R)^2 + (h - h0)^2) - r``; its axis seeds are the
  neighbour axes, their crosses, the smallest point-covariance eigenvector
  and both extreme normal-covariance eigenvectors (the normal-line
  estimator of a surface of revolution);
- a decoded B-spline is matched by an 8x8 domain scan followed by twelve
  damped Gauss-Newton ``(u, v)`` steps on ``S(u, v)`` and finite-difference
  partials; ``same_sense`` compares ``S_u x S_v`` with the winding.

A new surface is only claimed when it reproduces every unique vertex
inside ``tol_mm``, passes its closed-key ``exact_types`` contract, and
strictly beats the simpler entities it could masquerade as (a cylinder is
never a cone, a sphere is never a torus, a plane is never a quadric).

The linear stages use the compact ``_jacobi_eigen`` / ``_solve_linear``
helpers below (stdlib only, see ``tests/test_import_hygiene.py``).
"""

from __future__ import annotations

import dataclasses
import itertools
import math
from operator import mul

from catpart.geometry.mesh import DisjointSet
from catpart.geometry.surface import evaluate as _evaluate_surface
from catpart.brep.fit_linalg import (
    bbox_diagonal as _bbox_diagonal,
    centroid as _centroid,
    jacobi_eigen as _jacobi_eigen,
    max_abs as _max_abs,
    perp_basis as _perp_basis,
    position as _position,
    rms as _rms,
    triangle_cross as _triangle_cross,
)
from catpart.brep.revolution import (
    meridian_coordinates,
    profile_curve_params,
    profile_nearest,
    surface_signed_distance_gradient,
)
from catpart.brep.spatial_index import (
    DecodedSurfaceCache,
    FitStageCache,
    PartStageCache,
)
from catpart.brep.spline_geometry import (
    basis,
    basis_row,
    curve_derivative_2d,
    curve_evaluate_2d,
    find_span,
    greville_abscissae,
    is_frozen,
    open_uniform_knots,
    surface_derivatives,
    surface_nearest,
    surface_evaluate,
)

from .exact_types import (
    ALLOWED_ENTITIES,
    FACE_GROUP_PROVENANCES,
    SURFACE_PROVENANCES,
    FaceGroup,
    FaceSurface,
    validate_surface_params,
)


__all__ = [
    "ALLOWED_ENTITIES",
    "FACE_GROUP_PROVENANCES",
    "SURFACE_PROVENANCES",
    "FaceGroup",
    "FaceSurface",
    "fit_all_faces",
    "fit_cone_group",
    "fit_cylinder_group",
    "fit_bspline_surface_group",
    "fit_plane_group",
    "fit_revolution_group",
    "fit_sphere_group",
    "fit_torus_group",
    "match_decoded_bspline_group",
    "refine_face_groups",
    "validate_surface_params",
]

Point3 = tuple[float, float, float]

#: Absolute vertex-to-surface tolerance for the fitted primitives.
TOL_MM = 1e-3  # metric-constant: ADR-0006
#: A stored/decoded normal is only trusted within this angular distance.
STORED_NORMAL_ANGLE = 1e-5
#: Stored-normal residual budget: ``max(1e-4, 5e-7 * coord_mag)``, capped by TOL_MM.
STORED_NORMAL_ABS = 1e-4
STORED_NORMAL_REL = 5e-7

CYL_MIN_RADIUS = 1e-4
CYL_MAX_RADIUS_FACTOR = 50.0
CYL_PLANE_RMS_RATIO = 0.5
CYL_MIN_SPAN_RAD = 1e-3

CIRCLE_AXIS_ANGLE = 1e-4
CIRCLE_CENTER_MM = 1e-3
CIRCLE_RADIUS_MM = 1e-3

MERGE_ANGLE = 1e-4
MERGE_OFFSET_MM = 1e-3

LM_MAX_ITERATIONS = 80
LM_MAX_RETRIES = 12
LM_INITIAL_DAMPING = 1e-3
LM_MAX_DAMPING = 1e12
LM_MIN_DAMPING = 1e-12
#: Residual (mm) at which further LM iterations cannot improve a fit.
LM_EXACT_EPS = 1e-13

#: Two candidate axis seeds closer than this angle describe the same axis.
SEED_AXIS_ANGLE = 1e-3
#: Hard cap on the axis seeds one group may LM-refine (bounds the O(K^4) blowup
#: of neighbour-normal cross products on densely connected meshes).
MAX_SEEDS = 16
#: Above this many unique vertices the LM iterations run on a representative
#: subset and the final RMS / max are re-evaluated exactly on every vertex.
LARGE_GROUP_POINTS = 128
#: Size of the deterministic LM subset used for large groups.
LM_SUBSET_POINTS = 96
#: Vertices that the proof of _excludes_implicit reads at the most.
IMPLICIT_SAMPLE_POINTS = 400
#: Kasa 2D prefilter: LM-refine only the best few seeds, plus any seed whose
#: fast 2D residual is already within this factor of the tolerance.
KASA_PREFILTER_TOP = 4
KASA_PREFILTER_TOL_FACTOR = 5.0
#: A seed this exact already wins; stop trying the remaining seeds.
EARLY_EXIT_MM = 1e-6
#: A cylinder patch must show at least this many distinct azimuth directions
#: (a single flat strip with two generator lines is not a cylinder evidence).
CYL_MIN_AZIMUTH_DIRECTIONS = 3
#: Two azimuth directions closer than this are one generator line.
AZIMUTH_DEDUPE_RAD = 1e-3
#: N-474: a cylinder candidate whose area-weighted mean cosine between the
#: triangle normals and the radial direction is at or below this floor has
#: no orientation: the exact emitter's ``_face_orientation`` would refuse it
#: with ``face-degenerate-triangle``.  A genuine cylinder patch scores near
#: 1 (its facet normals are radial up to half a segment angle), so the floor
#: only separates float64 cancellation from a real sense; it is not a
#: geometric tolerance.
CYL_MIN_SENSE_AGREEMENT = 1e-9
#: A/B switch for N-474 (the "before" arm sets it false).
CYL_REJECT_UNDECIDED_SENSE = True
#: N-443: a face with this few vertices can lie on several cylinders inside
#: the tolerance (two rows of four points admit a second one about a
#: transverse axis).  An exact seed does not stop the search, and a cylinder
#: whose facet edges turn further than :data:`CYL_MAX_EDGE_TURN_DEG` about its
#: axis gives way to one whose edges do not: no tessellator draws such a chord.
CYL_AMBIGUOUS_POINTS = 16
CYL_MAX_EDGE_TURN_DEG = 90.0
#: N-443: the vertices of a file are f32, so a residual under this many f32
#: steps, or under the floor, does not tell two surfaces apart.
FILE_NOISE_STEPS = 6.0
FILE_NOISE_FLOOR_MM = 5.0e-6
#: A/B switches for N-443 (the "before" arm sets both false).
CYL_RESOLVE_AMBIGUOUS = True
WHOLE_FACE_BEFORE_SPLIT = True
#: N-443: a facet of a mesh of one curved face turns at most this far from
#: the surface normal at its own vertices.  The flats of a step can share
#: their few vertices with a cone, but they turn 90 degrees from it.  Tori that
#: the file stores reach 33 degrees here (dyn-887).
WHOLE_FACE_MAX_TURN_DEG = 45.0
#: One flat cell of a cone or a sphere has four vertices, and a few more where a
#: neighbour adds them.  A flat region with more vertices is a plane of the
#: model.  A torus is not judged by this: the strip at the top of its tube is
#: flat.
WHOLE_FACE_MAX_FLAT_POINTS = 8
#: Three rows of vertices always lie on some torus.  They count as one only
#: when both steps between them turn the same angle, within this ratio, as the
#: steps of a tessellated tube do.
WHOLE_FACE_MAX_STEP_RATIO = 1.1
#: The whole-face attempt is for coarse meshes: a larger face is only split.
WHOLE_FACE_MAX_POINTS = 512

#: Sentinel distinguishing "not precomputed" from a precomputed ``None``.
_UNSET = object()

#: One-entry (group, vertices, positions, refs) cache for _group_triangles.
_GROUP_TRIANGLES_CACHE: tuple[object, object, list, list] | None = None
#: One-entry (triangles, points) cache for _unique_points.
_UNIQUE_POINTS_CACHE: tuple[object, list] | None = None
#: One-entry (points, {(tol, torus): proof}) cache for _excludes_implicit.
_IMPLICIT_CACHE: tuple[object, dict] | None = None
#: One-entry (points, triangles, geometry) cache for _plane_geometry.
_PLANE_GEOMETRY_CACHE: tuple[object, object, object] | None = None

#: A quadric must halve the RMS of any simpler entity that fits the group.
QUADRIC_RMS_RATIO = 0.5
#: RMS noise floor for the Occam comparison.  A cylinder band's vertices
#: also lie exactly on a sphere through both rim circles; without a floor
#: the sphere's 0.0 mm RMS would "beat" the cylinder's 1e-16 mm RMS and
#: claim a more complex surface that the mesh does not distinguish.
QUADRIC_RMS_FLOOR_MM = 1e-9
#: Cone apex-half-angle guard: below this a cylinder is the honest answer.
CONE_MIN_SEMI_ANGLE = 0.005
#: LM keeps the angle strictly inside the STEP domain while it searches.
CONE_LM_ANGLE_MIN = 1e-6
CONE_LM_ANGLE_MAX = math.pi / 2.0 - 1e-6
CONE_MIN_SPAN_RAD = 1e-3
CONE_MAX_RADIUS_FACTOR = 50.0
#: Sparse groups cannot determine a quadric (an n-point set always admits a
#: (n-1)-parameter solution): demand over-determined evidence before claiming.
CONE_MIN_POINTS = 8

SPHERE_MIN_RADIUS = 1e-4
SPHERE_MAX_RADIUS_FACTOR = 20.0
#: Two independent angular spreads are required (a circle is not a sphere).
SPHERE_MIN_ANGULAR_SPREAD = 0.1
SPHERE_MIN_SPREAD_AXES = 2
SPHERE_MIN_POINTS = 8

TORUS_MIN_RADIUS = 1e-4
TORUS_MAX_RADIUS_FACTOR = 50.0
TORUS_MIN_POINTS = 12
#: A ring torus needs a real hole: ``major > minor``.  A horn torus
#: (``major == minor``) has a singular tube centre on the axis and a
#: spindle torus (``major < minor``) self-intersects; both are refused
#: by the fitter and labelled ``torus-spindle-degenerate`` by the
#: emitter.  The relative margin keeps a numerically near-horn patch out.
TORUS_MIN_RING_MARGIN = 1e-3
#: N-443: vertices closer than this along an axis are one parallel circle.
TORUS_RING_HEIGHT_MM = 1e-4
#: Parallel circles that may seed the axis position, those with most vertices.
TORUS_RING_SEEDS = 3
#: A/B switch for N-443 (the "before" arm sets it false).
TORUS_SEED_FROM_RINGS = True
#: Early residual-floor pruning for torus ring-seed fallback sweeps: if the
#: best prior primary/variable-projection candidate still has max residual
#: above both ``TORUS_RING_SKIP_TOL_FACTOR * tol_mm`` and
#: ``TORUS_RING_SKIP_DIAG_FACTOR * diagonal``, skip the ring sweep; above
#: ``TORUS_RING_CAP_TOL_FACTOR * tol_mm``, rank ring seeds by initial residual
#: and cap LM evaluations to ``TORUS_RING_MAX_EVALS``.
TORUS_RING_SKIP_TOL_FACTOR = 500.0
TORUS_RING_SKIP_DIAG_FACTOR = 0.1
TORUS_RING_CAP_TOL_FACTOR = 50.0
TORUS_RING_MAX_EVALS = 6

BSPLINE_BBOX_SLACK = 5.0
BSPLINE_COARSE_GRID = 8
BSPLINE_MAX_ITERATIONS = 12
BSPLINE_DAMPING = 1e-8
BSPLINE_GRADIENT_STEP = 1e-6

#: Dense seed retry for decoded B-splines (dyn-134 phase 2, H1b).  The
#: coarse 8x8 scan misses a group when a projection has several parameter
#: basins (a spiral-like pole net, measured at 17.95 mm on the shipped
#: scan); the retry re-runs the same point-to-surface projection with a
#: 24x24 seed grid and 48 Gauss-Newton steps.  It runs only after the
#: coarse pass rejected *every* bbox-hit surface, so a surface the coarse
#: pass already accepted is never replaced.  Acceptance is the unchanged
#: ``tol_mm`` gate and every dense match is re-verified with the shipped
#: evaluator before it is returned.
BSPLINE_DENSE_GRID = 24
BSPLINE_DENSE_MAX_ITERATIONS = 48
#: Cost bound of the retry: at most two rejected candidates and 512
#: unique vertices per group (the H1b witnesses have 239..473 points and
#: one bbox hit), a 64-point deterministic pre-check before every full
#: re-projection, and at most eight retried surfaces per fit entry-point
#: call.  Above the vertex cap, or once the budget is spent, the matcher
#: falls back to the coarse result (a refusal), so its work is bounded
#: per group and per part.
BSPLINE_DENSE_RETRY_SURFACES = 2
BSPLINE_DENSE_RETRY_MAX_POINTS = 512
BSPLINE_DENSE_SUBSET_POINTS = 64
BSPLINE_DENSE_RETRY_BUDGET = 8
#: Deterministic vertex sample size for fast-rejecting non-matching patches
#: before building/scanning a dense 24x24 grid.
BSPLINE_FAST_REJECT_POINTS = 8


# --------------------------------------------------------------------------
# Small float64 vector helpers
# --------------------------------------------------------------------------


def _dot(a: Point3, b: Point3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a: Point3, b: Point3) -> Point3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: Point3, b: Point3) -> Point3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(a: Point3, k: float) -> Point3:
    return (a[0] * k, a[1] * k, a[2] * k)


def _cross(a: Point3, b: Point3) -> Point3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a: Point3) -> float:
    return math.sqrt(_dot(a, a))


def _unit(a: Point3, *, eps: float = 0.0) -> Point3 | None:
    n = _norm(a)
    if n <= eps:
        return None
    return (a[0] / n, a[1] / n, a[2] / n)


def _point(value: object) -> Point3:
    return (float(value[0]), float(value[1]), float(value[2]))  # type: ignore[index]


def _ref_key(ref: object) -> object:
    if isinstance(ref, int) and not isinstance(ref, bool):
        return ref
    if isinstance(ref, (tuple, list)):
        return tuple(float(x) for x in ref)
    return ref


def _group_triangles(
    vertices: object, group: FaceGroup
) -> tuple[list[tuple[Point3, Point3, Point3]], list[tuple[object, ...]]]:
    """Resolve a group's triangles to positions and topology-safe edge keys.

    The fit ladder calls every family on the same immutable group, so the
    resolved lists are kept in a one-entry cache keyed by object identity.
    Holding the group and vertices in the cache keeps their ids alive, and
    a different group (the merge refits) simply replaces the entry, so
    memory stays bounded to one group.
    """

    global _GROUP_TRIANGLES_CACHE
    cached = _GROUP_TRIANGLES_CACHE
    if cached is not None and cached[0] is group and cached[1] is vertices:
        return cached[2], cached[3]
    positions: list[tuple[Point3, Point3, Point3]] = []
    refs: list[tuple[object, ...]] = []
    for triangle in group.triangles:
        if len(triangle) != 3:  # type: ignore[arg-type]
            continue
        corners = tuple(_position(vertices, ref) for ref in triangle)  # type: ignore[arg-type]
        positions.append((corners[0], corners[1], corners[2]))
        refs.append(tuple(_ref_key(ref) for ref in triangle))  # type: ignore[arg-type]
    _GROUP_TRIANGLES_CACHE = (group, vertices, positions, refs)
    return positions, refs


def _unique_points(triangles: list[tuple[Point3, Point3, Point3]]) -> list[Point3]:
    global _UNIQUE_POINTS_CACHE
    cached = _UNIQUE_POINTS_CACHE
    if cached is not None and cached[0] is triangles:
        return cached[1]
    seen: set[Point3] = set()
    points: list[Point3] = []
    for triangle in triangles:
        for point in triangle:
            if point in seen:
                continue
            seen.add(point)
            points.append(point)
    _UNIQUE_POINTS_CACHE = (triangles, points)
    return points


def _coord_magnitude(points: list[Point3]) -> float:
    return max(abs(coordinate) for p in points for coordinate in p)


def _excludes_implicit(
    points: list[Point3], tol_mm: float, *, torus: bool = False
) -> bool:
    """Whether no quadric, or no torus, is within ``tol_mm`` of every point.

    It is a proof: ``True`` means that the fit cannot pass, ``False`` says
    nothing.  Most of the time of the fits goes to freeform faces, where each
    seed runs to its end only to fail (#872).

    The points move to a ball of radius one, where ``tol_mm`` is ``delta``.
    There a cylinder, a cone and a sphere are zeros of a form ``Q = c . m`` in
    the ten monomials up to degree two; a torus needs ``r2 x``, ``r2 y``,
    ``r2 z`` and ``r2 r2`` too.  From a point ``p`` to its foot on the surface,
    where ``Q`` is zero, Taylor gives

        |Q(p)| <= delta |grad Q(p)| + K delta**2 |c|

    with ``K`` half the largest second derivative of a form with ``|c| = 1``
    in the ball.  Square it, with ``(a + b)**2 <= 1.1 a**2 + 11 b**2``, and add
    all the points: ``c' M c <= 1.1 delta**2 c' G c + 11 K**2 delta**4 c' c``,
    where ``M`` has the products of the monomials and ``G`` the ones of their
    gradients.  When ``M`` minus the right side has a Cholesky factor, no ``c``
    does that.  What holds for all the points holds for some of them, so a
    large group gives a sample.
    """

    global _IMPLICIT_CACHE
    if _IMPLICIT_CACHE is None or _IMPLICIT_CACHE[0] is not points:
        _IMPLICIT_CACHE = (points, {})
    known = _IMPLICIT_CACHE[1]
    key = (tol_mm, torus)
    if key not in known:
        if not points:
            known[key] = False
        else:
            sample = points[:: 1 + (len(points) - 1) // IMPLICIT_SAMPLE_POINTS]
            known[key] = _implicit_proof(sample, tol_mm, torus)
    return known[key]


def _implicit_proof(points: list[Point3], tol_mm: float, torus: bool) -> bool:
    if len(points) < (14 if torus else 10):
        return False
    cx, cy, cz = ((min(values) + max(values)) / 2.0 for values in zip(*points))
    size = max(math.dist(point, (cx, cy, cz)) for point in points)
    if tol_mm <= 0.0 or size <= 100.0 * tol_mm:
        return False
    delta = tol_mm / size
    # Half the root of the sum of squares of the second derivatives, rounded
    # up: 12 + 3 for the quadric, and 3 * 36 + 144 more for the torus.
    curvature = 9.0 if torus else 2.0
    forms = []
    slopes = []
    for px, py, pz in points:
        x, y, z = (px - cx) / size, (py - cy) / size, (pz - cz) / size
        form = (x * x, y * y, z * z, x * y, y * z, z * x, x, y, z, 1.0)
        along_x = (2.0 * x, 0.0, 0.0, y, 0.0, z, 1.0, 0.0, 0.0, 0.0)
        along_y = (0.0, 2.0 * y, 0.0, x, z, 0.0, 0.0, 1.0, 0.0, 0.0)
        along_z = (0.0, 0.0, 2.0 * z, 0.0, y, x, 0.0, 0.0, 1.0, 0.0)
        if torus:
            r2 = x * x + y * y + z * z
            xy, yz, zx = 2.0 * x * y, 2.0 * y * z, 2.0 * z * x
            form += (r2 * x, r2 * y, r2 * z, r2 * r2)
            along_x += (r2 + 2.0 * x * x, xy, zx, 4.0 * r2 * x)
            along_y += (xy, r2 + 2.0 * y * y, yz, 4.0 * r2 * y)
            along_z += (zx, yz, r2 + 2.0 * z * z, 4.0 * r2 * z)
        forms.append(form)
        slopes += (along_x, along_y, along_z)
    forms = list(zip(*forms))
    slopes = list(zip(*slopes))
    slack = 1.1 * delta * delta
    # The last term is far above the rounding of moments that are about one.
    floor = 11.0 * (curvature * delta * delta) ** 2 + 1e-13
    lower: list[list[float]] = []
    for i, (form, slope) in enumerate(zip(forms, slopes)):
        row: list[float] = []
        for j in range(i + 1):
            value = sum(map(mul, form, forms[j])) - slack * sum(
                map(mul, slope, slopes[j])
            )
            value /= len(points)
            if j < i:
                value -= sum(map(mul, row, lower[j]))
                row.append(value / lower[j][j])
                continue
            value -= floor + sum(map(mul, row, row))
            if value <= 1e-15:
                return False
            row.append(math.sqrt(value))
        lower.append(row)
    return True


def _representative_subset(
    points: list[Point3], limit: int = LM_SUBSET_POINTS
) -> list[Point3]:
    """A deterministic ~``limit``-point sample for the LM iterations.

    The bbox extremes are always kept (they pin the fit's scale and any
    outlier sitting on the boundary) and the rest is a uniform stride over
    the input order.  The final residual is never read from this subset:
    callers re-evaluate it on every unique vertex.
    """

    n = len(points)
    if n <= limit:
        return points
    indices: set[int] = set()
    for axis in range(3):
        indices.add(min(range(n), key=lambda index: points[index][axis]))
        indices.add(max(range(n), key=lambda index: points[index][axis]))
    stride_count = max(1, limit - len(indices))
    for step in range(stride_count):
        indices.add(round(step * (n - 1) / max(1, stride_count - 1)))
    return [points[index] for index in sorted(indices)]


def _smallest_eigenvector(matrix: list[list[float]]) -> Point3 | None:
    eigenpairs = _jacobi_eigen(matrix)
    if not eigenpairs:
        return None
    return _unit(eigenpairs[0][1], eps=0.0)


def _solve_linear(matrix: list[list[float]], rhs: list[float]) -> list[float] | None:
    """Gaussian elimination with partial pivoting (small dense systems)."""

    n = len(rhs)
    if n == 0 or len(matrix) != n:
        return None
    augmented = [list(matrix[i]) + [rhs[i]] for i in range(n)]
    scale = max(
        (abs(augmented[i][j]) for i in range(n) for j in range(n)),
        default=0.0,
    )
    floor = 1e-14 * max(scale, 1e-300)
    for column in range(n):
        pivot_row = max(range(column, n), key=lambda row: abs(augmented[row][column]))
        pivot = augmented[pivot_row][column]
        if abs(pivot) <= floor:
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


def _solve_symmetric(matrix: list[list[float]], rhs: list[float]) -> list[float] | None:
    """Cholesky solve for a small SPD system (LM normal equations).

    Falls back to :func:`_solve_linear` when the matrix is not strictly
    positive definite, so callers see exactly the elimination semantics.
    """

    n = len(rhs)
    if n == 0 or len(matrix) != n:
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
                if acc <= 0.0:
                    return _solve_linear(matrix, rhs)
                row[i] = math.sqrt(acc)
            else:
                row[j] = acc / other[j]
    y = [0.0] * n
    for i in range(n):
        row = lower[i]
        acc = rhs[i]
        for k in range(i):
            acc -= row[k] * y[k]
        y[i] = acc / row[i]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        acc = y[i]
        for k in range(i + 1, n):
            acc -= lower[k][i] * x[k]
        x[i] = acc / lower[i][i]
    return x


def _numeric_jacobian_generic(
    residual_fn,
    params: list[float],
    steps: list[float],
) -> tuple[list[list[float]], list[float]] | None:
    """Central-difference Jacobian of a scalar residual vector."""

    base = residual_fn(params)
    if base is None:
        return None
    rows = len(base)
    jacobian = [[0.0] * len(params) for _ in range(rows)]
    for column, step in enumerate(steps):
        high = list(params)
        low = list(params)
        high[column] += step
        low[column] -= step
        high_block = residual_fn(high)
        low_block = residual_fn(low)
        if high_block is None or low_block is None or len(high_block) != rows:
            return None
        inverse = 1.0 / (2.0 * step)
        for row in range(rows):
            jacobian[row][column] = (high_block[row] - low_block[row]) * inverse
    return jacobian, base


def _normal_equations(
    columns: list[list[float]], residuals: list[float]
) -> tuple[list[list[float]], list[float]]:
    """``(J^T J, J^T r)`` from the columns of ``J``."""

    n = len(columns)
    normal = [[0.0] * n for _ in range(n)]
    for i, left in enumerate(columns):
        for j in range(i, n):
            normal[i][j] = normal[j][i] = sum(map(mul, left, columns[j]))
    return normal, [sum(map(mul, column, residuals)) for column in columns]


def _levenberg_marquardt_generic(
    residual_fn,
    initial: list[float],
    steps: list[float],
    *,
    max_iterations: int = LM_MAX_ITERATIONS,
    columns_fn=None,
) -> tuple[list[float], list[float]] | None:
    """Damped Gauss-Newton / LM on an arbitrary residual vector.

    ``residual_fn`` returns ``None`` for a parameter vector outside the
    entity's domain; such a trial is treated as non-improving and the
    damping escalates exactly as a worse cost would.

    ``columns_fn`` gives the exact derivatives, one column for each
    parameter.  It walks the points once; the central differences used
    without it walk them twice for each parameter (#872, #1264).
    """

    def linearize(params: list[float], residuals: list[float] | None):
        """``(J^T J, J^T r, r)`` at ``params``."""
        if columns_fn is not None:
            if residuals is None:
                residuals = residual_fn(params)
            columns = None if residuals is None else columns_fn(params)
            if columns is None:
                return None
            return *_normal_equations(columns, residuals), residuals
        block = _numeric_jacobian_generic(residual_fn, params, steps)
        if block is None:
            return None
        rows, residuals = block
        n = len(params)
        normal = [[0.0] * n for _ in range(n)]
        gradient = [0.0] * n
        for row, residual in enumerate(residuals):
            values = rows[row]
            for i in range(n):
                gradient[i] += values[i] * residual
                for j in range(i, n):
                    normal[i][j] += values[i] * values[j]
        for i in range(n):
            for j in range(i):
                normal[i][j] = normal[j][i]
        return normal, gradient, residuals

    block = linearize(initial, None)
    if block is None:
        return None
    normal, gradient, residuals = block
    cost = math.fsum(value * value for value in residuals)
    best_max = _max_abs(residuals)
    params = list(initial)
    damping = LM_INITIAL_DAMPING
    n = len(params)
    small_improvements = 0
    oscillation_steps = 0
    for _ in range(max_iterations):
        if max((abs(value) for value in gradient), default=0.0) <= 1e-15 * max(
            cost, 1.0
        ):
            break
        param_norm = math.sqrt(sum(value * value for value in params))
        step_floor = 1e-12 * max(1.0, param_norm)
        accepted = False
        improvement = 1.0
        retries = 0
        for attempt in range(LM_MAX_RETRIES):
            damped = [list(row) for row in normal]
            for i in range(n):
                damped[i][i] += damping * (normal[i][i] + 1e-15)
            delta = _solve_symmetric(damped, [-value for value in gradient])
            if delta is None:
                damping = min(LM_MAX_DAMPING, damping * 10.0)
                continue
            if math.sqrt(sum(value * value for value in delta)) <= step_floor:
                return params, residuals
            trial = [params[i] + delta[i] for i in range(n)]
            trial_residuals = residual_fn(trial)
            if trial_residuals is None or len(trial_residuals) != len(residuals):
                damping = min(LM_MAX_DAMPING, damping * 10.0)
                continue
            trial_cost = math.fsum(value * value for value in trial_residuals)
            if trial_cost < cost:
                improvement = (cost - trial_cost) / max(cost, 1e-300)
                params = trial
                residuals = trial_residuals
                cost = trial_cost
                damping = max(LM_MIN_DAMPING, damping * 0.1)
                retries = attempt
                accepted = True
                break
            damping = min(LM_MAX_DAMPING, damping * 10.0)
        if not accepted:
            break
        current_max = _max_abs(residuals)
        if current_max <= LM_EXACT_EPS:
            break
        if improvement <= 1e-9:
            # A stalled cost can only be polished further at full Jacobian
            # price; the fit is already at its numerical floor.
            break
        if improvement <= 1e-7:
            small_improvements += 1
            if small_improvements >= 2:
                break
        else:
            small_improvements = 0
        if current_max < best_max * (1.0 - 1e-6):
            best_max = current_max
            oscillation_steps = 0
        elif retries > 0 and improvement <= 1e-4:
            oscillation_steps += 1
            if oscillation_steps >= 3:
                break
        else:
            oscillation_steps = 0
        next_block = linearize(params, residuals)
        if next_block is None:
            break
        normal, gradient, residuals = next_block
    return params, residuals


def _validated_surface(
    entity: str,
    params: dict[str, object],
    *,
    same_sense: bool,
    provenance: str,
    rms_mm: float,
    max_mm: float,
    curve_confirmed: bool = False,
) -> FaceSurface | None:
    """Construct a surface only when its closed-key contract still holds."""

    try:
        validate_surface_params(entity, params)
        return FaceSurface(
            entity=entity,
            params=params,
            same_sense=bool(same_sense),
            provenance=provenance,
            rms_mm=float(rms_mm),
            max_mm=float(max_mm),
            curve_confirmed=bool(curve_confirmed),
        )
    except (TypeError, ValueError):
        return None


def _joint_axis_score(
    triangles: list[tuple[Point3, Point3, Point3]],
    normal_at,
) -> bool:
    """Compare every triangle cross with a surface normal evaluated per point."""

    score = 0.0
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        if _norm(cross) <= 0.0:
            continue
        outward = normal_at(_scale(_add(_add(triangle[0], triangle[1]), triangle[2]), 1.0 / 3.0))
        if outward is None:
            continue
        score += _dot(cross, outward)
    return score >= 0.0


# --------------------------------------------------------------------------
# Plane fit
# --------------------------------------------------------------------------


def _plane_geometry(
    points: list[Point3], triangles: list[tuple[Point3, Point3, Point3]]
) -> tuple[Point3, Point3, float, float] | None:
    """PCA plane through the centroid: ``(normal, origin, rms, max)``."""

    global _PLANE_GEOMETRY_CACHE
    cached = _PLANE_GEOMETRY_CACHE
    if cached is not None and cached[0] is points and cached[1] is triangles:
        return cached[2]  # type: ignore[return-value]
    if len(points) < 3:
        return None
    centroid = _centroid(points)
    covariance = [[0.0, 0.0, 0.0] for _ in range(3)]
    weight_sum = 0.0
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        area = 0.5 * _norm(cross)
        if area <= 0.0:
            continue
        weight = area / 3.0
        for point in triangle:
            delta = _sub(point, centroid)
            for i in range(3):
                for j in range(i, 3):
                    covariance[i][j] += weight * delta[i] * delta[j]
        weight_sum += area
    if weight_sum <= 0.0:
        inverse_n = 1.0 / len(points)
        for point in points:
            delta = _sub(point, centroid)
            for i in range(3):
                for j in range(i, 3):
                    covariance[i][j] += inverse_n * delta[i] * delta[j]
    for i in range(3):
        for j in range(i):
            covariance[i][j] = covariance[j][i]

    normal = _smallest_eigenvector(covariance)
    if normal is None:
        return None

    winding = 0.0
    for triangle in triangles:
        winding += _dot(_triangle_cross(triangle), normal)
    if winding < 0.0:
        normal = _scale(normal, -1.0)

    offsets = [_dot(_sub(point, centroid), normal) for point in points]
    mean_offset = sum(offsets) / len(offsets)
    origin = _add(centroid, _scale(normal, mean_offset))
    residuals = [offset - mean_offset for offset in offsets]
    geometry = (normal, origin, _rms(residuals), _max_abs(residuals))
    _PLANE_GEOMETRY_CACHE = (points, triangles, geometry)
    return geometry


def _align_normal(candidate: Point3, reference: Point3) -> Point3:
    if _dot(candidate, reference) < 0.0:
        return _scale(candidate, -1.0)
    return candidate


def fit_plane_group(
    vertices: object, group: FaceGroup, *, tol_mm: float = TOL_MM
) -> FaceSurface | None:
    """Fit one face group to a plane, honoring a decoded ``stored_normal``.

    The centroid-centered PCA fit is the fallback; when ``group.stored_normal``
    is well formed, agrees with the fitted normal within
    :data:`STORED_NORMAL_ANGLE`, and reproduces every vertex within the
    stored-normal budget, the decoded normal is kept and the provenance is
    ``decoded``.  Otherwise a fitted plane is returned only when every
    vertex is within ``tol_mm``.
    """

    triangles, _refs = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    geometry = _plane_geometry(points, triangles)
    if geometry is None:
        return None
    normal, origin, rms_mm, max_mm = geometry
    centroid = _centroid(points)

    stored_normal = getattr(group, "stored_normal", None)
    if stored_normal is not None:
        stored = _unit(_point(stored_normal), eps=1e-6)
        if stored is not None:
            cosine = min(1.0, max(-1.0, abs(_dot(stored, normal))))
            angle = math.acos(cosine)
            if angle <= STORED_NORMAL_ANGLE:
                stored = _align_normal(stored, normal)
                offsets = [_dot(_sub(point, centroid), stored) for point in points]
                mean_offset = sum(offsets) / len(offsets)
                stored_origin = _add(centroid, _scale(stored, mean_offset))
                residuals = [offset - mean_offset for offset in offsets]
                stored_max = _max_abs(residuals)
                magnitude = _coord_magnitude(points)
                budget = min(
                    tol_mm,
                    max(STORED_NORMAL_ABS, STORED_NORMAL_REL * magnitude),
                )
                if stored_max <= budget:
                    return FaceSurface(
                        entity="PLANE",
                        params={"origin": stored_origin, "normal": stored},
                        same_sense=True,
                        provenance="decoded",
                        rms_mm=_rms(residuals),
                        max_mm=stored_max,
                    )

    if max_mm <= tol_mm:
        return FaceSurface(
            entity="PLANE",
            params={"origin": origin, "normal": normal},
            same_sense=True,
            provenance="fitted",
            rms_mm=rms_mm,
            max_mm=max_mm,
        )
    return None


# --------------------------------------------------------------------------
# Cylinder fit
# --------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class _CylinderFit:
    axis: Point3
    origin: Point3
    radius: float
    rms_mm: float
    max_mm: float
    span_rad: float
    same_sense: bool
    confirmed: bool
    decoded: bool


def _kasa_circle_2d(points: list[tuple[float, float]]) -> tuple[float, float, float] | None:
    """Algebraic Kasa circle fit in the centered projection plane."""

    n = float(len(points))
    if n < 3.0:
        return None
    su = sum(u for u, _v in points)
    sv = sum(v for _u, v in points)
    suu = sum(u * u for u, _v in points)
    svv = sum(v * v for _u, v in points)
    suv = sum(u * v for u, v in points)
    sss = sum((u * u + v * v) for u, v in points)
    suuu = sum(u * (u * u + v * v) for u, v in points)
    svvv = sum(v * (u * u + v * v) for u, v in points)
    matrix = [
        [suu, suv, su],
        [suv, svv, sv],
        [su, sv, n],
    ]
    solution = _solve_linear(matrix, [-suuu, -svvv, -sss])
    if solution is None:
        return None
    a, b, c = solution
    cu = -0.5 * a
    cv = -0.5 * b
    radius_squared = cu * cu + cv * cv - c
    if radius_squared <= 0.0:
        return None
    return cu, cv, math.sqrt(radius_squared)


def _cylinder_residuals(
    centered: list[Point3],
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    params: list[float],
) -> tuple[list[float], Point3, Point3] | None:
    """LM residual block for ``params = (theta1, theta2, u1, u2, radius)``.

    Arithmetic is inlined: this runs once per LM/Jacobian row and is the
    hottest loop of the whole fitter.
    """

    theta1, theta2, u1, u2, radius = params
    ax = base_axis[0] + theta1 * e1[0] + theta2 * e2[0]
    ay = base_axis[1] + theta1 * e1[1] + theta2 * e2[1]
    az = base_axis[2] + theta1 * e1[2] + theta2 * e2[2]
    length = math.sqrt(ax * ax + ay * ay + az * az)
    if length <= 0.0:
        return None
    inverse = 1.0 / length
    ax *= inverse
    ay *= inverse
    az *= inverse
    cx = u1 * e1[0] + u2 * e2[0]
    cy = u1 * e1[1] + u2 * e2[1]
    cz = u1 * e1[2] + u2 * e2[2]
    residuals: list[float] = []
    append = residuals.append
    sqrt = math.sqrt
    for px, py, pz in centered:
        dx = px - cx
        dy = py - cy
        dz = pz - cz
        axial = dx * ax + dy * ay + dz * az
        rx = dx - axial * ax
        ry = dy - axial * ay
        rz = dz - axial * az
        append(sqrt(rx * rx + ry * ry + rz * rz) - radius)
    return residuals, (ax, ay, az), (cx, cy, cz)


def _cylinder_cost(residuals: list[float]) -> float:
    return sum(value * value for value in residuals)


def _axis_frame_products(
    base_axis: Point3, e1: Point3, e2: Point3, params: list[float]
) -> tuple[Point3, float, float, float] | None:
    """``(axis, axis . e1, axis . e2, 1 / length)`` of a tilted axis.

    The first two parameters tilt the axis, ``base + t1 e1 + t2 e2`` before
    it gets length one.
    """

    ax = base_axis[0] + params[0] * e1[0] + params[1] * e2[0]
    ay = base_axis[1] + params[0] * e1[1] + params[1] * e2[1]
    az = base_axis[2] + params[0] * e1[2] + params[1] * e2[2]
    length = math.sqrt(ax * ax + ay * ay + az * az)
    if length <= 0.0:
        return None
    inverse = 1.0 / length
    axis = (ax * inverse, ay * inverse, az * inverse)
    return axis, _dot(axis, e1), _dot(axis, e2), inverse


def _axial_derivatives(
    centered: list[Point3],
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    params: list[float],
):
    """``(h, rho, w1, w2)`` of each point about the tilted axis.

    ``h`` is the height along the axis, ``rho`` the distance to it and ``w1``,
    ``w2`` the parts along ``e1`` and ``e2`` of the unit vector from the axis
    to the point.  With them ``dh/dt1 = rho w1 / L``, ``drho/dt1 = -h w1 / L``,
    ``dh/du1 = -(a . e1)`` and ``drho/du1 = -w1``.  On the axis ``rho`` has a
    corner, and ``w`` is zero there, as in a central difference.
    """

    frame = _axis_frame_products(base_axis, e1, e2, params)
    if frame is None:
        return None
    (ax, ay, az), a1, a2, inverse = frame
    u1, u2 = params[2], params[3]
    cx = u1 * e1[0] + u2 * e2[0]
    cy = u1 * e1[1] + u2 * e2[1]
    cz = u1 * e1[2] + u2 * e2[2]
    e1x, e1y, e1z = e1
    e2x, e2y, e2z = e2
    sqrt = math.sqrt
    rows = []
    append = rows.append
    for px, py, pz in centered:
        dx = px - cx
        dy = py - cy
        dz = pz - cz
        h = dx * ax + dy * ay + dz * az
        rx = dx - h * ax
        ry = dy - h * ay
        rz = dz - h * az
        rho = sqrt(rx * rx + ry * ry + rz * rz)
        scale = 1.0 / rho if rho > 0.0 else 0.0
        append(
            (
                h,
                rho,
                (rx * e1x + ry * e1y + rz * e1z) * scale,
                (rx * e2x + ry * e2y + rz * e2z) * scale,
            )
        )
    return rows, a1, a2, inverse


def _cylinder_columns(
    centered: list[Point3],
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    params: list[float],
) -> list[list[float]] | None:
    """Derivatives of :func:`_cylinder_residuals`, a column per parameter."""

    block = _axial_derivatives(centered, base_axis, e1, e2, params)
    if block is None:
        return None
    rows, _a1, _a2, inverse = block
    return [
        [-h * w1 * inverse for h, _rho, w1, _w2 in rows],
        [-h * w2 * inverse for h, _rho, _w1, w2 in rows],
        [-w1 for _h, _rho, w1, _w2 in rows],
        [-w2 for _h, _rho, _w1, w2 in rows],
        [-1.0] * len(rows),
    ]


def _levenberg_marquardt(
    centered: list[Point3],
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    initial: list[float],
    length_step: float,
) -> tuple[list[float], list[float], Point3, Point3] | None:
    """Five-parameter LM over ``(theta1, theta2, u1, u2, R)``."""

    block = _cylinder_residuals(centered, base_axis, e1, e2, initial)
    if block is None:
        return None
    residuals, axis, center = block
    cost = _cylinder_cost(residuals)
    best_max = _max_abs(residuals)
    params = list(initial)
    damping = LM_INITIAL_DAMPING
    small_improvements = 0
    oscillation_steps = 0
    for _ in range(LM_MAX_ITERATIONS):
        columns = _cylinder_columns(centered, base_axis, e1, e2, params)
        if columns is None:
            break
        normal, gradient = _normal_equations(columns, residuals)
        if max((abs(value) for value in gradient), default=0.0) <= 1e-15 * max(
            cost, 1.0
        ):
            break
        param_norm = math.sqrt(sum(value * value for value in params))
        step_floor = 1e-12 * max(1.0, param_norm)
        accepted = False
        improvement = 1.0
        retries = 0
        for attempt in range(LM_MAX_RETRIES):
            damped = [list(row) for row in normal]
            for i in range(5):
                damped[i][i] += damping * (normal[i][i] + 1e-15)
            delta = _solve_symmetric(damped, [-value for value in gradient])
            if delta is None:
                damping = min(LM_MAX_DAMPING, damping * 10.0)
                continue
            if math.sqrt(sum(value * value for value in delta)) <= step_floor:
                return params, residuals, axis, center
            trial = [params[i] + delta[i] for i in range(5)]
            trial_block = _cylinder_residuals(centered, base_axis, e1, e2, trial)
            if trial_block is None:
                damping = min(LM_MAX_DAMPING, damping * 10.0)
                continue
            trial_residuals, trial_axis, trial_center = trial_block
            trial_cost = _cylinder_cost(trial_residuals)
            if trial_cost < cost:
                improvement = (cost - trial_cost) / max(cost, 1e-300)
                params = trial
                residuals = trial_residuals
                axis = trial_axis
                center = trial_center
                cost = trial_cost
                damping = max(LM_MIN_DAMPING, damping * 0.1)
                retries = attempt
                accepted = True
                break
            damping = min(LM_MAX_DAMPING, damping * 10.0)
        if not accepted:
            break
        current_max = _max_abs(residuals)
        if current_max <= LM_EXACT_EPS:
            break
        if improvement <= 1e-9:
            break
        if improvement <= 1e-7:
            small_improvements += 1
            if small_improvements >= 2:
                break
        else:
            small_improvements = 0
        if current_max < best_max * (1.0 - 1e-6):
            best_max = current_max
            oscillation_steps = 0
        elif retries > 0 and improvement <= 1e-4:
            oscillation_steps += 1
            if oscillation_steps >= 3:
                break
        else:
            oscillation_steps = 0
    return params, residuals, axis, center


def _angular_span(centered: list[Point3], axis: Point3, center: Point3) -> float:
    frame = _perp_basis(axis)
    if frame is None:
        return 0.0
    e1, e2 = frame
    angles: list[float] = []
    for point in centered:
        delta = _sub(point, center)
        radial = _sub(delta, _scale(axis, _dot(delta, axis)))
        angles.append(math.atan2(_dot(radial, e2), _dot(radial, e1)))
    if len(angles) < 2:
        return 0.0
    angles.sort()
    gaps = [angles[i + 1] - angles[i] for i in range(len(angles) - 1)]
    wrap_gap = 2.0 * math.pi - (angles[-1] - angles[0])
    return max(0.0, 2.0 * math.pi - max(max(gaps, default=0.0), wrap_gap))


def _azimuth_direction_count(
    centered: list[Point3], axis: Point3, center: Point3
) -> int:
    """Distinct radial directions around ``axis`` (generator lines).

    A genuine cylinder patch sweeps across several azimuth directions; a
    single flat strip (or points pinned to two generator lines) does not,
    however perfectly a cylinder can interpolate it.
    """

    frame = _perp_basis(axis)
    if frame is None:
        return 0
    e1, e2 = frame
    angles: list[float] = []
    for point in centered:
        delta = _sub(point, center)
        radial = _sub(delta, _scale(axis, _dot(delta, axis)))
        if _norm(radial) <= 1e-12:
            continue
        angles.append(math.atan2(_dot(radial, e2), _dot(radial, e1)))
    if not angles:
        return 0
    angles.sort()
    clusters = 1
    for previous, current in itertools.pairwise(angles):
        if current - previous > AZIMUTH_DEDUPE_RAD:
            clusters += 1
    if len(angles) > 1 and angles[0] + 2.0 * math.pi - angles[-1] <= AZIMUTH_DEDUPE_RAD:
        clusters -= 1
    return clusters


def _same_sense(
    triangles: list[tuple[Point3, Point3, Point3]],
    axis: Point3,
    center: Point3,
    centroid: Point3,
) -> bool:
    score = 0.0
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        magnitude = _norm(cross)
        if magnitude <= 0.0:
            continue
        centroid_triangle = _scale(
            _add(_add(triangle[0], triangle[1]), triangle[2]), 1.0 / 3.0
        )
        delta = _sub(_sub(centroid_triangle, centroid), center)
        radial = _sub(delta, _scale(axis, _dot(delta, axis)))
        radial_norm = _norm(radial)
        if radial_norm <= 0.0:
            continue
        score += _dot(cross, radial) / radial_norm
    return score >= 0.0


def _sense_agreement(
    triangles: list[tuple[Point3, Point3, Point3]],
    axis: Point3,
    center: Point3,
    centroid: Point3,
) -> float:
    """Area-weighted mean cosine between facet normals and the radial.

    ``center`` is in the coordinates centered on ``centroid``.  A cylinder
    patch scores close to 1 in magnitude; a group whose facets are not
    radial about ``axis`` (for example two planar facets that only happen
    to share their vertices with a cylinder about another axis) scores 0
    and has no outward side.
    """

    score = 0.0
    total = 0.0
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        magnitude = _norm(cross)
        if magnitude <= 0.0:
            continue
        centroid_triangle = _scale(
            _add(_add(triangle[0], triangle[1]), triangle[2]), 1.0 / 3.0
        )
        delta = _sub(_sub(centroid_triangle, centroid), center)
        radial = _sub(delta, _scale(axis, _dot(delta, axis)))
        radial_norm = _norm(radial)
        if radial_norm <= 0.0:
            continue
        score += _dot(cross, radial) / radial_norm
        total += magnitude
    if total <= 0.0:
        return 0.0
    return abs(score) / total


def _kasa_projection(
    seed_axis: Point3, points: list[Point3]
) -> tuple[tuple[float, float, float], float] | None:
    """Fast O(N) Kasa circle in the plane perpendicular to ``seed_axis``.

    Returns ``((u0, v0, r0), max_residual)``; the residual orders the seed
    axes before the expensive five-parameter LM.
    """

    frame = _perp_basis(seed_axis)
    if frame is None:
        return None
    e1, e2 = frame
    projected = [(_dot(point, e1), _dot(point, e2)) for point in points]
    kasa = _kasa_circle_2d(projected)
    if kasa is None:
        return None
    u0, v0, r0 = kasa
    if r0 <= 0.0 or not math.isfinite(r0):
        return None
    max_residual = max(
        abs(math.hypot(u - u0, v - v0) - r0) for u, v in projected
    )
    return kasa, max_residual


def _cylinder_candidate(
    centered: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    seed_axis: Point3,
    centroid: Point3,
    *,
    lm_points: list[Point3] | None = None,
) -> _CylinderFit | None:
    """Refine one seed axis into a candidate cylinder in centered coordinates.

    ``lm_points`` (a representative subset for large groups) is what the LM
    iterations see; the returned ``rms_mm``/``max_mm`` are always the exact
    residuals over every point of ``centered``.
    """

    frame = _perp_basis(seed_axis)
    if frame is None:
        return None
    base_axis = _unit(seed_axis)
    if base_axis is None:
        return None
    e1, e2 = frame
    lm_points = centered if lm_points is None else lm_points
    projected = [(_dot(point, e1), _dot(point, e2)) for point in lm_points]
    kasa = _kasa_circle_2d(projected)
    if kasa is None:
        return None
    u0, v0, r0 = kasa
    if r0 <= 0.0 or not math.isfinite(r0):
        return None
    length_scale = max(1.0, abs(u0), abs(v0), r0)
    length_step = 1e-7 * length_scale
    refined = _levenberg_marquardt(
        lm_points,
        base_axis,
        e1,
        e2,
        [0.0, 0.0, u0, v0, r0],
        length_step,
    )
    if refined is None:
        return None
    params, _residuals, axis, center = refined
    radius = params[4]
    if not math.isfinite(radius) or radius <= CYL_MIN_RADIUS:
        return None
    exact_residuals: list[float] = []
    for point in centered:
        delta = _sub(point, center)
        axial = _dot(delta, axis)
        radial = _sub(delta, _scale(axis, axial))
        exact_residuals.append(_norm(radial) - radius)
    max_mm = _max_abs(exact_residuals)
    rms_mm = _rms(exact_residuals)
    span = _angular_span(centered, axis, center)
    mean_axial = sum(_dot(point, axis) for point in centered) / len(centered)
    return _CylinderFit(
        axis=axis,
        origin=_add(center, _scale(axis, mean_axial)),
        radius=radius,
        rms_mm=rms_mm,
        max_mm=max_mm,
        span_rad=span,
        same_sense=_same_sense(triangles, axis, center, centroid),
        confirmed=False,
        decoded=False,
    )


def _coerce_axis(value: object) -> Point3 | None:
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("axis", "normal", "direction"):
            if value.get(key) is not None:
                return _unit(_point(value[key]))
        return None
    params = getattr(value, "params", None)
    if isinstance(params, dict):
        for key in ("axis", "normal"):
            if params.get(key) is not None:
                return _unit(_point(params[key]))
    for attribute in ("axis", "normal"):
        candidate = getattr(value, attribute, None)
        if candidate is not None:
            return _unit(_point(candidate))
    if isinstance(value, (tuple, list)) and len(value) == 3:
        return _unit(_point(value))
    return None


def _circle_fields(
    circle: object,
) -> tuple[Point3, Point3 | None, float] | None:
    if isinstance(circle, dict):
        center = circle.get("center")
        axis = circle.get("normal") or circle.get("axis")
        radius = circle.get("radius")
    else:
        center = getattr(circle, "center", None)
        axis = getattr(circle, "normal", getattr(circle, "axis", None))
        radius = getattr(circle, "radius", None)
    if center is None or radius is None:
        return None
    try:
        center_point = _point(center)
        radius_value = float(radius)
    except (TypeError, ValueError, IndexError):
        return None
    # ``33 33`` circle records carry the radius with either sign; the
    # magnitude is the geometric radius (dev has thousands of negatives).
    radius_value = abs(radius_value)
    if not math.isfinite(radius_value) or radius_value <= 0.0:
        return None
    axis_point = _coerce_axis(axis) if axis is not None else None
    return center_point, axis_point, radius_value


def _circle_confirmation(
    circles: object,
    centroid: Point3,
    axis: Point3,
    origin: Point3,
    radius: float,
    centered: list[Point3],
    tol_mm: float,
) -> tuple[bool, bool, tuple[Point3, Point3, float] | None]:
    """``(confirmed, decoded, exact_promotion)`` against the circle records.

    All arguments are in the group-centered frame; ``centroid`` translates
    the global circle center into that frame.  Two coaxial circles of equal
    magnitude whose separation direction reproduces every vertex promote
    the exact ``(origin=c1, axis=unit(c2 - c1), radius=|r|)`` parameters.
    """

    confirmed = False
    decoded = False
    exact: tuple[Point3, Point3, float] | None = None
    matched: list[tuple[Point3, Point3 | None, float]] = []
    for circle in circles:  # type: ignore[union-attr]
        fields = _circle_fields(circle)
        if fields is None:
            continue
        center_global, circle_axis, circle_radius = fields
        center = _sub(center_global, centroid)
        if circle_axis is not None:
            cosine = min(1.0, max(-1.0, abs(_dot(axis, circle_axis))))
            if math.acos(cosine) > CIRCLE_AXIS_ANGLE:
                continue
        delta = _sub(center, origin)
        perpendicular = _sub(delta, _scale(axis, _dot(delta, axis)))
        if _norm(perpendicular) > CIRCLE_CENTER_MM:
            continue
        if abs(circle_radius - radius) > CIRCLE_RADIUS_MM:
            continue
        confirmed = True
        circle_direction = circle_axis if circle_axis is not None else axis
        residuals: list[float] = []
        for point in centered:
            delta_point = _sub(point, center)
            axial = _dot(delta_point, circle_direction)
            radial = _sub(delta_point, _scale(circle_direction, axial))
            residuals.append(_norm(radial) - circle_radius)
        if _max_abs(residuals) <= tol_mm:
            decoded = True
        matched.append((center, circle_axis, circle_radius))

    for i in range(len(matched)):
        for j in range(i + 1, len(matched)):
            center_a, axis_a, radius_a = matched[i]
            center_b, axis_b, radius_b = matched[j]
            if abs(radius_a - radius_b) > CIRCLE_RADIUS_MM:
                continue
            separation = _sub(center_b, center_a)
            if _norm(separation) <= CIRCLE_CENTER_MM:
                continue
            pair_axis = _unit(separation)
            if pair_axis is None:
                continue
            if axis_a is not None and abs(_dot(axis_a, pair_axis)) < math.cos(
                CIRCLE_AXIS_ANGLE
            ):
                continue
            if axis_b is not None and abs(_dot(axis_b, pair_axis)) < math.cos(
                CIRCLE_AXIS_ANGLE
            ):
                continue
            residuals = []
            for point in centered:
                delta = _sub(point, center_a)
                axial = _dot(delta, pair_axis)
                radial = _sub(delta, _scale(pair_axis, axial))
                residuals.append(_norm(radial) - radius_a)
            if _max_abs(residuals) > tol_mm:
                continue
            decoded = True
            if exact is None:
                exact = (center_a, pair_axis, radius_a)
    return confirmed, decoded, exact


def _file_noise_mm(points: list[Point3], tol_mm: float) -> float:
    """The largest residual that the f32 vertices of a file can explain."""

    step = math.ldexp(1.0, math.frexp(max(_coord_magnitude(points), 1e-30))[1] - 24)
    return min(tol_mm, max(FILE_NOISE_FLOOR_MM, FILE_NOISE_STEPS * step))


def _facet_sag(
    triangles: list[tuple[Point3, Point3, Point3]],
    axis: Point3,
    center: Point3,
    radius: float,
    centroid: Point3,
) -> float:
    """Largest distance from a facet edge's midpoint to the cylinder.

    A chord that turns by ``t`` about the axis has a sag of
    ``radius * (1 - cos(t / 2))``.
    """

    worst = 0.0
    for a, b, c in triangles:
        for left, right in ((a, b), (b, c), (c, a)):
            middle = _sub(_scale(_add(left, right), 0.5), centroid)
            delta = _sub(middle, center)
            radial = _sub(delta, _scale(axis, _dot(delta, axis)))
            worst = max(worst, abs(_norm(radial) - radius))
    return worst


def fit_cylinder_group(
    vertices: object,
    group: FaceGroup,
    *,
    neighbor_axes: object = (),
    circles: object = (),
    tol_mm: float = TOL_MM,
    expand_neighbor_crosses: bool = True,
) -> FaceSurface | None:
    """Fit one face group to a cylinder, with neighbor and circle seeds.

    Seed axes come from the area-squared Gram matrix of the triangle
    crosses, from ``neighbor_axes`` (crossed pairwise only when
    ``expand_neighbor_crosses`` is set: callers that already pass the
    expanded pool must disable it), and from the axes of decoded circle
    records.  Seeds are deduplicated within :data:`SEED_AXIS_ANGLE` and
    capped at :data:`MAX_SEEDS`; a fast Kasa 2D residual ranks them and
    only the best few reach the five-parameter LM.  Groups above
    :data:`LARGE_GROUP_POINTS` run the LM on a representative subset and
    are verified exactly on every vertex.  A decoded circle match can
    promote the winner to ``decoded``.  A face of at most
    :data:`CYL_AMBIGUOUS_POINTS` vertices first leaves out the cylinders whose
    facet edges turn too far (:func:`_facet_sag`), unless all of them do.
    """

    triangles, _refs = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    if len(points) < 3:
        return None
    if _excludes_implicit(points, tol_mm):
        return None
    centroid = _centroid(points)
    centered = [_sub(point, centroid) for point in points]
    lm_points = (
        _representative_subset(centered)
        if len(centered) > LARGE_GROUP_POINTS
        else centered
    )
    diagonal = _bbox_diagonal(points)
    if diagonal <= 0.0:
        return None

    plane_geometry = _plane_geometry(points, triangles)
    plane_fits = plane_geometry is not None and plane_geometry[3] <= tol_mm
    plane_rms = plane_geometry[2] if plane_geometry is not None else math.inf

    seeds: list[Point3] = []

    def add_seed(candidate: object) -> None:
        _append_axis(seeds, candidate)

    gram = [[0.0, 0.0, 0.0] for _ in range(3)]
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        for i in range(3):
            for j in range(i, 3):
                gram[i][j] += cross[i] * cross[j]
    for i in range(3):
        for j in range(i):
            gram[i][j] = gram[j][i]
    gram_axis = _smallest_eigenvector(gram)
    add_seed(gram_axis)

    for circle in circles:  # type: ignore[union-attr]
        fields = _circle_fields(circle)
        if fields is not None and fields[1] is not None:
            add_seed(fields[1])

    for entry in _expand_axis_pool(neighbor_axes, expand_neighbor_crosses):
        add_seed(entry)

    scored: list[tuple[float, Point3]] = []
    for seed in seeds:
        kasa_info = _kasa_projection(seed, lm_points)
        if kasa_info is None:
            continue
        _kasa, kasa_max = kasa_info
        scored.append((kasa_max, seed))
    scored.sort(key=lambda item: item[0])
    selected = [seed for _residual, seed in scored[:KASA_PREFILTER_TOP]]
    for kasa_max, seed in scored[KASA_PREFILTER_TOP:]:
        if kasa_max <= KASA_PREFILTER_TOL_FACTOR * tol_mm:
            selected.append(seed)

    ambiguous = CYL_RESOLVE_AMBIGUOUS and len(points) <= CYL_AMBIGUOUS_POINTS
    candidates: list[_CylinderFit] = []
    attempts = _seed_search_attempts(selected, scored)
    for seeds_attempt in attempts:
        for seed in seeds_attempt:
            candidate = _cylinder_candidate(
                centered, triangles, seed, centroid, lm_points=lm_points
            )
            if candidate is None:
                continue
            if candidate.radius > CYL_MAX_RADIUS_FACTOR * diagonal:
                continue
            if candidate.max_mm > tol_mm:
                continue
            if (
                _azimuth_direction_count(centered, candidate.axis, candidate.origin)
                < CYL_MIN_AZIMUTH_DIRECTIONS
            ):
                continue
            if plane_fits:
                if candidate.rms_mm >= CYL_PLANE_RMS_RATIO * plane_rms:
                    continue
                if candidate.span_rad <= CYL_MIN_SPAN_RAD:
                    continue
            if (
                CYL_REJECT_UNDECIDED_SENSE
                and _sense_agreement(triangles, candidate.axis, candidate.origin, centroid)
                <= CYL_MIN_SENSE_AGREEMENT
            ):
                continue
            confirmed, decoded, exact = _circle_confirmation(
                circles,
                centroid,
                candidate.axis,
                candidate.origin,
                candidate.radius,
                centered,
                tol_mm,
            )
            if exact is not None:
                exact_origin, exact_axis, exact_radius = exact
                if _dot(exact_axis, candidate.axis) < 0.0:
                    exact_axis = _scale(exact_axis, -1.0)
                exact_residuals: list[float] = []
                for point in centered:
                    delta = _sub(point, exact_origin)
                    axial = _dot(delta, exact_axis)
                    radial = _sub(delta, _scale(exact_axis, axial))
                    exact_residuals.append(_norm(radial) - exact_radius)
                candidate = dataclasses.replace(
                    candidate,
                    axis=exact_axis,
                    origin=exact_origin,
                    radius=exact_radius,
                    rms_mm=_rms(exact_residuals),
                    max_mm=_max_abs(exact_residuals),
                )
            candidate = dataclasses.replace(
                candidate, confirmed=confirmed, decoded=decoded
            )
            candidates.append(candidate)
            if decoded or (candidate.max_mm <= EARLY_EXIT_MM and not ambiguous):
                break
        if candidates:
            break

    if not candidates:
        return None
    candidates.sort(
        key=lambda candidate: (
            1 if candidate.decoded else 0,
            1 if candidate.confirmed else 0,
            -candidate.rms_mm,
            -candidate.max_mm,
        ),
        reverse=True,
    )
    winner = candidates[0]
    if ambiguous and not (winner.decoded or winner.confirmed):
        # The sag of a chord is r (1 - cos(turn / 2)).
        limit = 1.0 - math.cos(math.radians(CYL_MAX_EDGE_TURN_DEG / 2.0))
        for fit in candidates:
            sag = _facet_sag(triangles, fit.axis, fit.origin, fit.radius, centroid)
            if sag <= limit * fit.radius:
                winner = fit
                break
    return FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={
            "origin": _add(centroid, winner.origin),
            "axis": winner.axis,
            "radius": winner.radius,
        },
        same_sense=winner.same_sense,
        provenance="decoded" if winner.decoded else "fitted",
        rms_mm=winner.rms_mm,
        max_mm=winner.max_mm,
        curve_confirmed=winner.confirmed,
    )


# --------------------------------------------------------------------------
# Cone fit
# --------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class _ConeFit:
    axis: Point3
    center: Point3
    origin: Point3
    radius: float
    semi_angle: float
    rms_mm: float
    max_mm: float
    span_rad: float
    same_sense: bool


def _normal_scatter_axes(
    triangles: list[tuple[Point3, Point3, Point3]],
) -> list[Point3]:
    """Extreme eigenvectors of the area-weighted normal scatter.

    A cone's normals sit on a small circle around the axis, so their
    centered scatter has the axis as its smallest eigenvector.  The
    largest one is added as a fallback for one-sided patches, where the
    centering can rotate the basis.
    """

    weighted: list[tuple[float, Point3]] = []
    total = 0.0
    mean = [0.0, 0.0, 0.0]
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        area = 0.5 * _norm(cross)
        if area <= 0.0:
            continue
        normal = _unit(cross)
        if normal is None:
            continue
        weighted.append((area, normal))
        total += area
        for i in range(3):
            mean[i] += area * normal[i]
    if total <= 0.0:
        return []
    mean = (mean[0] / total, mean[1] / total, mean[2] / total)
    scatter = [[0.0, 0.0, 0.0] for _ in range(3)]
    for weight, normal in weighted:
        delta = _sub(normal, mean)
        for i in range(3):
            for j in range(i, 3):
                scatter[i][j] += weight * delta[i] * delta[j]
    for i in range(3):
        for j in range(i):
            scatter[i][j] = scatter[j][i]
    eigenpairs = _jacobi_eigen(scatter)
    axes: list[Point3] = []
    for _value, vector in (eigenpairs[0], eigenpairs[-1]):
        axis = _unit(vector)
        if axis is None:
            continue
        if any(abs(_dot(axis, existing)) >= 1.0 - 1e-12 for existing in axes):
            continue
        axes.append(axis)
    return axes


def _append_axis(
    axes: list[Point3], candidate: object, *, max_axes: int = MAX_SEEDS
) -> bool:
    """Append ``candidate`` unless it duplicates an axis or the cap is hit.

    Duplicates are judged at :data:`SEED_AXIS_ANGLE` (the same axis up to
    sign) so near-parallel neighbour normals do not each cost an LM run.
    """

    axis = _coerce_axis(candidate)
    if axis is None:
        return False
    cosine = math.cos(SEED_AXIS_ANGLE)
    if any(abs(_dot(axis, existing)) >= cosine for existing in axes):
        return False
    if len(axes) >= max_axes:
        return False
    axes.append(axis)
    return True


def _expand_axis_pool(entries: object, expand_crosses: bool) -> list[Point3]:
    """Normalize neighbour axes, optionally adding their pairwise crosses.

    The crosses are interleaved with the normals (n0, n1, n0xn1, n2, ...)
    so the :data:`MAX_SEEDS` cap keeps a useful mix rather than only the
    first few raw normals.  ``expand_crosses=False`` is for callers whose
    pool already went through the expansion (``_neighbor_axes``).
    """

    pool: list[Point3] = []
    normals: list[Point3] = []
    for entry in entries:  # type: ignore[union-attr]
        axis = _coerce_axis(entry)
        if axis is None:
            continue
        if any(abs(_dot(axis, existing)) >= math.cos(SEED_AXIS_ANGLE) for existing in normals):
            continue
        normals.append(axis)
        _append_axis(pool, axis)
        if expand_crosses:
            for index in range(len(normals) - 1):
                cross = _unit(_cross(normals[index], axis), eps=1e-12)
                if cross is not None:
                    _append_axis(pool, cross)
        if len(pool) >= MAX_SEEDS:
            break
    return pool


def _seed_search_attempts(
    selected: list[Point3], scored: list[tuple[float, Point3]]
) -> list[list[Point3]]:
    """The strict seed shortlist, then (only if needed) every scored seed.

    The first attempt is the cp-04/cp-05 production shortlist.  The
    second widens the *search* to the :data:`MAX_SEEDS` best scored seeds
    and runs only when the strict pass accepted no candidate; every
    candidate still has to satisfy the same ``tol_mm`` gate and the same
    geometric guards, so this fallback cannot change an already-accepted
    surface.
    """

    attempts = [list(selected)]
    deep = [seed for _score, seed in scored[:MAX_SEEDS]]
    if deep != attempts[0]:
        attempts.append(deep)
    return attempts


def _cone_geometry(
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    params: list[float],
) -> tuple[Point3, Point3, float, float] | None:
    theta1, theta2, u1, u2, radius, semi_angle = params
    if not CONE_LM_ANGLE_MIN < semi_angle < CONE_LM_ANGLE_MAX:
        return None
    axis = _unit(
        (
            base_axis[0] + theta1 * e1[0] + theta2 * e2[0],
            base_axis[1] + theta1 * e1[1] + theta2 * e2[1],
            base_axis[2] + theta1 * e1[2] + theta2 * e2[2],
        )
    )
    if axis is None:
        return None
    center = (
        u1 * e1[0] + u2 * e2[0],
        u1 * e1[1] + u2 * e2[1],
        u1 * e1[2] + u2 * e2[2],
    )
    return axis, center, radius, semi_angle


def _cone_residuals(
    centered: list[Point3],
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    params: list[float],
) -> list[float] | None:
    """Perpendicular cone residual ``(rho - r0) cos(a) - h sin(a)``."""

    geometry = _cone_geometry(base_axis, e1, e2, params)
    if geometry is None:
        return None
    axis, center, radius, semi_angle = geometry
    cosine = math.cos(semi_angle)
    sine = math.sin(semi_angle)
    ax, ay, az = axis
    cx, cy, cz = center
    residuals: list[float] = []
    append = residuals.append
    for px, py, pz in centered:
        dx = px - cx
        dy = py - cy
        dz = pz - cz
        axial = dx * ax + dy * ay + dz * az
        rx = dx - axial * ax
        ry = dy - axial * ay
        rz = dz - axial * az
        append((math.sqrt(rx * rx + ry * ry + rz * rz) - radius) * cosine - axial * sine)
    return residuals


def _cone_columns(
    centered: list[Point3],
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    params: list[float],
) -> list[list[float]] | None:
    """Derivatives of :func:`_cone_residuals`, a column per parameter."""

    block = _axial_derivatives(centered, base_axis, e1, e2, params)
    if block is None:
        return None
    rows, a1, a2, inverse = block
    radius, semi_angle = params[4], params[5]
    cosine = math.cos(semi_angle)
    sine = math.sin(semi_angle)
    return [
        [-w1 * inverse * (h * cosine + rho * sine) for h, rho, w1, _w2 in rows],
        [-w2 * inverse * (h * cosine + rho * sine) for h, rho, _w1, w2 in rows],
        [a1 * sine - w1 * cosine for _h, _rho, w1, _w2 in rows],
        [a2 * sine - w2 * cosine for _h, _rho, _w1, w2 in rows],
        [-cosine] * len(rows),
        [-(rho - radius) * sine - h * cosine for h, rho, _w1, _w2 in rows],
    ]


def _cone_seed_parameters(
    seed_axis: Point3, points: list[Point3]
) -> tuple[Point3, float, float, float] | None:
    """Linear ``rho = radius + tan(angle) h`` seed: ``(axis, angle, r0, scale)``.

    The axis sign is normalized toward increasing radius, since a seed
    eigenvector (or neighbour normal) is only defined up to sign.

    This seed assumes the fitted axis passes through the centered
    origin.  That holds for a full 360-degree band, whose centroid is on
    the axis, but not for a partial cone patch; :func:`_cone_normal_seed`
    is the primary seed and this one is the fallback.
    """

    axis_seed = _unit(seed_axis)
    if axis_seed is None:
        return None
    heights = [_dot(point, axis_seed) for point in points]
    radii = [
        _norm(_sub(point, _scale(axis_seed, height)))
        for point, height in zip(points, heights)
    ]
    mean_h = sum(heights) / len(heights)
    mean_rho = sum(radii) / len(radii)
    variance = sum((value - mean_h) ** 2 for value in heights)
    if variance <= 1e-18:
        return None
    covariance = sum(
        (height - mean_h) * (radius - mean_rho)
        for height, radius in zip(heights, radii)
    )
    slope = covariance / variance
    if not math.isfinite(slope):
        return None
    if slope < 0.0:
        axis_seed = _scale(axis_seed, -1.0)
        heights = [-height for height in heights]
        mean_h = -mean_h
        slope = -slope
    if slope <= 1e-6:
        return None
    semi_angle = math.atan(slope)
    if not CONE_LM_ANGLE_MIN < semi_angle < CONE_LM_ANGLE_MAX:
        return None
    radius = mean_rho - slope * mean_h
    length_scale = max(
        1.0,
        max(radii, default=0.0),
        max((abs(height) for height in heights), default=0.0),
    )
    return axis_seed, semi_angle, radius, length_scale


@dataclasses.dataclass(frozen=True)
class _ConeSeed:
    """A cone initialization in the centered frame (``origin = centroid``)."""

    axis: Point3
    offset: Point3
    radius: float
    semi_angle: float
    length_scale: float


def _cone_normal_seed(
    centered: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    centroid: Point3,
    seed_axis: Point3,
) -> _ConeSeed | None:
    """Seed the apex and slope from the triangle normals, then the points.

    The normal planes ``n . (p - apex) = 0`` of a cone all pass through
    its apex, so a weighted 3x3 least-squares solve gives an apex
    independent of where the patch sits relative to the centroid.  The
    same axis then turns the points into ``rho = tan(alpha) h`` around
    that apex, which is the exact one-parameter slope for a cone.  This
    is what makes a narrow cone patch (far apex, few millimetres of
    radius change) distinguishable from a cylinder, where the centroid
    seed :func:`_cone_seed_parameters` sees almost no height/radius
    covariance.
    """

    axis = _unit(seed_axis)
    if axis is None:
        return None
    weighted: list[tuple[float, Point3, Point3]] = []
    total = 0.0
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        area = 0.5 * _norm(cross)
        if area <= 0.0:
            continue
        normal = _unit(cross)
        if normal is None:
            continue
        center = _sub(_centroid(list(triangle)), centroid)
        weighted.append((area, normal, center))
        total += area
    if total <= 0.0:
        return None
    mean_abs = sum(
        weight * abs(_dot(normal, axis)) for weight, normal, _center in weighted
    ) / total
    # |n . axis| = sin(alpha): zero on a cylinder, one on a plane.
    if not (
        math.sin(CONE_MIN_SEMI_ANGLE)
        < mean_abs
        < math.sin(math.pi / 2.0 - CONE_MIN_SEMI_ANGLE)
    ):
        return None

    matrix = [[0.0, 0.0, 0.0] for _ in range(3)]
    rhs = [0.0, 0.0, 0.0]
    for weight, normal, center in weighted:
        value = _dot(normal, center)
        for i in range(3):
            rhs[i] += weight * normal[i] * value
            for j in range(3):
                matrix[i][j] += weight * normal[i] * normal[j]
    apex = _solve_symmetric(matrix, rhs)
    if apex is None:
        return None
    apex_point = (apex[0], apex[1], apex[2])
    heights = [_dot(point, axis) - _dot(apex_point, axis) for point in centered]
    if sum(heights) < 0.0:
        axis = _scale(axis, -1.0)
        heights = [-height for height in heights]
    if min(heights, default=0.0) < -1e-6 * max(
        1.0, max((abs(height) for height in heights), default=0.0)
    ):
        # Some vertices sit on the opposite nappe: not a single cone.
        return None
    radii = [
        _norm(
            _sub(
                _sub(point, apex_point),
                _scale(axis, _dot(_sub(point, apex_point), axis)),
            )
        )
        for point in centered
    ]
    denominator = sum(height * height for height in heights)
    if denominator <= 1e-18:
        return None
    slope = sum(height * radius for height, radius in zip(heights, radii)) / denominator
    if not math.isfinite(slope) or slope <= math.tan(CONE_MIN_SEMI_ANGLE):
        return None
    semi_angle = math.atan(slope)
    if not math.pi / 2.0 - CONE_MIN_SEMI_ANGLE > semi_angle > CONE_MIN_SEMI_ANGLE:
        return None
    height_at_centroid = -_dot(apex_point, axis)
    if height_at_centroid <= 0.0:
        return None
    radius = slope * height_at_centroid
    if not math.isfinite(radius) or radius < 0.0:
        return None
    perpendicular = _sub(apex_point, _scale(axis, _dot(apex_point, axis)))
    length_scale = max(
        1.0,
        max(radii, default=0.0),
        max((abs(height) for height in heights), default=0.0),
        radius,
    )
    return _ConeSeed(
        axis=axis,
        offset=perpendicular,
        radius=radius,
        semi_angle=semi_angle,
        length_scale=length_scale,
    )


def _cone_initial_params(
    seed: _ConeSeed,
) -> tuple[Point3, Point3, Point3, list[float], list[float]] | None:
    """``(axis, e1, e2, initial params, LM steps)`` for one cone seed."""
    frame = _perp_basis(seed.axis)
    if frame is None:
        return None
    e1, e2 = frame
    u1 = _dot(seed.offset, e1)
    u2 = _dot(seed.offset, e2)
    steps = [
        1e-7,
        1e-7,
        1e-7 * seed.length_scale,
        1e-7 * seed.length_scale,
        seed.length_scale,
        1e-7,
    ]
    return (
        seed.axis,
        e1,
        e2,
        [0.0, 0.0, u1, u2, seed.radius, seed.semi_angle],
        steps,
    )


def _cone_candidate(
    centered: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    seed_axis: Point3,
    centroid: Point3,
    *,
    lm_points: list[Point3] | None = None,
) -> _ConeFit | None:
    axis_seed = _unit(seed_axis)
    if axis_seed is None:
        return None
    lm_points = centered if lm_points is None else lm_points
    seeds: list[_ConeSeed] = []
    normal_seed = _cone_normal_seed(centered, triangles, centroid, axis_seed)
    if normal_seed is not None:
        seeds.append(normal_seed)
    estimate = _cone_seed_parameters(axis_seed, lm_points)
    if estimate is not None:
        fallback_axis, semi_angle, radius, length_scale = estimate
        seeds.append(
            _ConeSeed(
                axis=fallback_axis,
                offset=(0.0, 0.0, 0.0),
                radius=radius,
                semi_angle=semi_angle,
                length_scale=length_scale,
            )
        )
    best: _ConeFit | None = None
    for seed in seeds:
        prepared = _cone_initial_params(seed)
        if prepared is None:
            continue
        axis_frame, e1, e2, initial, steps = prepared
        refined = _levenberg_marquardt_generic(
            lambda params: _cone_residuals(lm_points, axis_frame, e1, e2, params),
            initial,
            steps,
            columns_fn=lambda params: _cone_columns(
                lm_points, axis_frame, e1, e2, params
            ),
        )
        if refined is None:
            continue
        params, _residuals = refined
        geometry = _cone_geometry(axis_frame, e1, e2, params)
        if geometry is None:
            continue
        axis, center, fitted_radius, fitted_angle = geometry
        if not math.isfinite(fitted_radius):
            continue
        exact_residuals = _cone_residuals(centered, axis_frame, e1, e2, params)
        if exact_residuals is None:
            continue
        max_mm = _max_abs(exact_residuals)
        rms_mm = _rms(exact_residuals)
        span = _angular_span(centered, axis, center)
        cosine = math.cos(fitted_angle)
        sine = math.sin(fitted_angle)
        center_global = _add(centroid, center)

        def outward(point: Point3) -> Point3 | None:
            delta = _sub(point, center_global)
            axial = _dot(delta, axis)
            radial = _unit(_sub(delta, _scale(axis, axial)))
            if radial is None:
                return None
            return _unit(_add(_scale(radial, cosine), _scale(axis, -sine)))

        tangent = math.tan(fitted_angle)
        if tangent <= 0.0:
            continue
        # Normalize the origin along the fitted cone axis to the orthogonal
        # projection of the centroid (h = 0 in centered coordinates), clamping
        # to the apex if that point falls behind it so the emitted radius stays
        # non-negative and invariant to seed-frame tilt.
        shift = -_dot(center, axis)
        radius_out = fitted_radius + shift * tangent
        if radius_out < 0.0:
            shift += -radius_out / tangent
            radius_out = 0.0
        candidate = _ConeFit(
            axis=axis,
            center=center,
            origin=_add(center, _scale(axis, shift)),
            radius=radius_out,
            semi_angle=fitted_angle,
            rms_mm=rms_mm,
            max_mm=max_mm,
            span_rad=span,
            same_sense=_joint_axis_score(triangles, outward),
        )
        if best is None or (candidate.rms_mm, candidate.max_mm) < (
            best.rms_mm,
            best.max_mm,
        ):
            best = candidate
    return best



def fit_cone_group(
    vertices: object,
    group: FaceGroup,
    *,
    neighbor_axes: object = (),
    tol_mm: float = TOL_MM,
    expand_neighbor_crosses: bool = True,
    _cylinder: object = _UNSET,
) -> FaceSurface | None:
    """Fit one face group to a cone, oriented toward increasing radius.

    The axis seeds are the area-weighted normal scatter's extreme
    eigenvectors plus ``neighbor_axes`` (crossed only when
    ``expand_neighbor_crosses`` is set); seeds are deduplicated and capped
    like the cylinder fitter.  Each seed is refined by a six-parameter LM
    on the exact perpendicular distance, on a representative subset for
    large groups, with the final residual verified on every vertex.  The
    group is only claimed as a cone when the semi-angle clears the
    anti-cylinder floor, every vertex is inside ``tol_mm``, and the RMS
    strictly beats any plane or cylinder that also fits (Occam's ladder).
    """

    triangles, _refs = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    if len(points) < CONE_MIN_POINTS:
        return None
    if _excludes_implicit(points, tol_mm):
        return None
    centroid = _centroid(points)
    centered = [_sub(point, centroid) for point in points]
    lm_points = (
        _representative_subset(centered)
        if len(centered) > LARGE_GROUP_POINTS
        else centered
    )
    diagonal = _bbox_diagonal(points)
    if diagonal <= 0.0:
        return None

    seeds = _normal_scatter_axes(triangles)
    for axis in _expand_axis_pool(neighbor_axes, expand_neighbor_crosses):
        _append_axis(seeds, axis)

    scored: list[tuple[float, Point3]] = []
    for seed in seeds:
        initial_seed = _cone_normal_seed(centered, triangles, centroid, seed)
        if initial_seed is None:
            estimate = _cone_seed_parameters(seed, lm_points)
            if estimate is None:
                continue
            axis_seed, semi_angle, radius, length_scale = estimate
            initial_seed = _ConeSeed(
                axis=axis_seed,
                offset=(0.0, 0.0, 0.0),
                radius=radius,
                semi_angle=semi_angle,
                length_scale=length_scale,
            )
        prepared = _cone_initial_params(initial_seed)
        if prepared is None:
            continue
        axis_seed, e1, e2, initial, _steps = prepared
        residuals = _cone_residuals(lm_points, axis_seed, e1, e2, initial)
        if residuals is None:
            continue
        scored.append((_max_abs(residuals), seed))
    scored.sort(key=lambda item: item[0])
    if not scored:
        return None
    selected: list[Point3] = []
    if scored[0][0] <= max(KASA_PREFILTER_TOL_FACTOR * tol_mm, 1e-3 * diagonal):
        # The fast cone residual is a poor LM predictor (a seed whose fast
        # residual is millimetres away can converge to a micrometre cone),
        # so this is only the cheap shortlist.  The widened attempt below
        # still runs the LM on every scored seed when this pass accepts
        # nothing, and the acceptance gate itself never moved.
        selected = [seed for _score, seed in scored[:KASA_PREFILTER_TOP]]
        for score, seed in scored[KASA_PREFILTER_TOP:]:
            if score <= KASA_PREFILTER_TOL_FACTOR * tol_mm:
                selected.append(seed)

    plane_geometry = _plane_geometry(points, triangles)
    plane_fits = plane_geometry is not None and plane_geometry[3] <= tol_mm
    plane_rms = plane_geometry[2] if plane_geometry is not None else math.inf
    if _cylinder is _UNSET:
        cylinder = fit_cylinder_group(
            vertices,
            group,
            neighbor_axes=_expand_axis_pool(neighbor_axes, expand_neighbor_crosses),
            tol_mm=tol_mm,
            expand_neighbor_crosses=False,
        )
    else:
        cylinder = _cylinder  # type: ignore[assignment]

    candidates: list[_ConeFit] = []
    for seeds_attempt in _seed_search_attempts(selected, scored):
        for seed in seeds_attempt:
            candidate = _cone_candidate(
                centered, triangles, seed, centroid, lm_points=lm_points
            )
            if candidate is None:
                continue
            if not CONE_MIN_SEMI_ANGLE < candidate.semi_angle < math.pi / 2.0 - CONE_MIN_SEMI_ANGLE:
                continue
            if not math.isfinite(candidate.radius) or candidate.radius < 0.0:
                continue
            if candidate.radius > CONE_MAX_RADIUS_FACTOR * diagonal:
                continue
            if candidate.max_mm > tol_mm:
                continue
            if candidate.span_rad <= CONE_MIN_SPAN_RAD:
                continue
            apex = _sub(
                _add(centroid, candidate.origin),
                _scale(
                    candidate.axis,
                    candidate.radius / math.tan(candidate.semi_angle),
                ),
            )
            if any(
                _dot(_sub(point, apex), candidate.axis) < -tol_mm
                for point in points
            ):
                # Every vertex must lie on the same (positive) cone nappe.
                continue
            if plane_fits and candidate.rms_mm >= QUADRIC_RMS_RATIO * plane_rms:
                continue
            if (
                cylinder is not None
                and cylinder.max_mm <= tol_mm
                and candidate.rms_mm >= QUADRIC_RMS_RATIO * cylinder.rms_mm
            ):
                continue
            candidates.append(candidate)
            if candidate.max_mm <= EARLY_EXIT_MM:
                break
        if candidates:
            break
    if not candidates:
        return None
    winner = min(candidates, key=lambda item: (item.rms_mm, item.max_mm))
    return _validated_surface(
        "CONICAL_SURFACE",
        {
            "origin": _add(centroid, winner.origin),
            "axis": winner.axis,
            "radius": winner.radius,
            "semi_angle": winner.semi_angle,
        },
        same_sense=winner.same_sense,
        provenance="fitted",
        rms_mm=winner.rms_mm,
        max_mm=winner.max_mm,
    )


# --------------------------------------------------------------------------
# Sphere fit
# --------------------------------------------------------------------------


def _kasa_sphere(points: list[Point3]) -> tuple[Point3, float] | None:
    """Algebraic sphere through the centered points (4x4 Kasa system)."""

    n = float(len(points))
    if n < 4.0:
        return None
    sxx = sum(p[0] * p[0] for p in points)
    syy = sum(p[1] * p[1] for p in points)
    szz = sum(p[2] * p[2] for p in points)
    sxy = sum(p[0] * p[1] for p in points)
    sxz = sum(p[0] * p[2] for p in points)
    syz = sum(p[1] * p[2] for p in points)
    sx = sum(p[0] for p in points)
    sy = sum(p[1] for p in points)
    sz = sum(p[2] for p in points)
    sxr = sum(p[0] * (p[0] * p[0] + p[1] * p[1] + p[2] * p[2]) for p in points)
    syr = sum(p[1] * (p[0] * p[0] + p[1] * p[1] + p[2] * p[2]) for p in points)
    szr = sum(p[2] * (p[0] * p[0] + p[1] * p[1] + p[2] * p[2]) for p in points)
    sr = sum(p[0] * p[0] + p[1] * p[1] + p[2] * p[2] for p in points)
    matrix = [
        [sxx, sxy, sxz, sx],
        [sxy, syy, syz, sy],
        [sxz, syz, szz, sz],
        [sx, sy, sz, n],
    ]
    solution = _solve_linear(matrix, [-sxr, -syr, -szr, -sr])
    if solution is None:
        return None
    d, e, f, g = solution
    center = (-0.5 * d, -0.5 * e, -0.5 * f)
    radius_squared = (
        center[0] * center[0] + center[1] * center[1] + center[2] * center[2] - g
    )
    if radius_squared <= 0.0:
        return None
    return center, math.sqrt(radius_squared)


def _sphere_residuals(
    centered: list[Point3], params: list[float]
) -> list[float] | None:
    dx, dy, dz, delta_radius = params
    radius = delta_radius
    if not math.isfinite(radius) or radius <= 0.0:
        return None
    residuals: list[float] = []
    append = residuals.append
    for px, py, pz in centered:
        ex = px - dx
        ey = py - dy
        ez = pz - dz
        append(math.sqrt(ex * ex + ey * ey + ez * ez) - radius)
    return residuals


def _sphere_spread(points: list[Point3], center: Point3) -> tuple[int, float]:
    """Angular eigenvalue count and second principal point spread.

    ``points`` and ``center`` must be in the same frame.
    """

    covariance = [[0.0, 0.0, 0.0] for _ in range(3)]
    for point in points:
        direction = _sub(point, center)
        norm = _norm(direction)
        if norm <= 0.0:
            continue
        unit = _scale(direction, 1.0 / norm)
        for i in range(3):
            for j in range(i, 3):
                covariance[i][j] += unit[i] * unit[j]
    scale = float(len(points))
    for i in range(3):
        for j in range(i, 3):
            covariance[i][j] /= scale
            covariance[j][i] = covariance[i][j]
    angular = [
        math.sqrt(max(0.0, value))
        for value, _vector in _jacobi_eigen(covariance)
    ]
    angular_axes = sum(
        1 for value in angular if value >= SPHERE_MIN_ANGULAR_SPREAD
    )
    centered = _centroid(points)
    point_covariance = [[0.0, 0.0, 0.0] for _ in range(3)]
    for point in points:
        delta = _sub(point, centered)
        for i in range(3):
            for j in range(i, 3):
                point_covariance[i][j] += delta[i] * delta[j]
    for i in range(3):
        for j in range(i):
            point_covariance[i][j] = point_covariance[j][i]
    point_spread = sorted(
        (math.sqrt(max(0.0, value)) for value, _vector in _jacobi_eigen(point_covariance)),
        reverse=True,
    )
    second = point_spread[1] if len(point_spread) > 1 else 0.0
    return angular_axes, second


def fit_sphere_group(
    vertices: object,
    group: FaceGroup,
    *,
    tol_mm: float = TOL_MM,
    _cylinder: object = _UNSET,
    _cone: object = _UNSET,
) -> FaceSurface | None:
    """Fit one face group to a sphere (algebraic seed + 4-parameter LM)."""

    triangles, _refs = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    if len(points) < SPHERE_MIN_POINTS:
        return None
    if _excludes_implicit(points, tol_mm):
        return None
    centroid = _centroid(points)
    centered = [_sub(point, centroid) for point in points]
    diagonal = _bbox_diagonal(points)
    if diagonal <= 0.0:
        return None
    kasa = _kasa_sphere(centered)
    if kasa is None:
        return None
    center_seed, radius_seed = kasa
    if not math.isfinite(radius_seed) or radius_seed <= SPHERE_MIN_RADIUS:
        return None
    steps = [
        1e-7 * max(1.0, diagonal),
        1e-7 * max(1.0, diagonal),
        1e-7 * max(1.0, diagonal),
        1e-7 * max(1.0, radius_seed),
    ]
    lm_points = (
        _representative_subset(centered)
        if len(centered) > LARGE_GROUP_POINTS
        else centered
    )

    def residuals(params: list[float]) -> list[float] | None:
        return _sphere_residuals(lm_points, params)

    refined = _levenberg_marquardt_generic(
        residuals,
        [center_seed[0], center_seed[1], center_seed[2], radius_seed],
        steps,
    )
    if refined is None:
        return None
    params, _residuals_out = refined
    center = (params[0], params[1], params[2])
    radius = params[3]
    if not math.isfinite(radius) or radius <= SPHERE_MIN_RADIUS:
        return None
    if radius > SPHERE_MAX_RADIUS_FACTOR * diagonal:
        return None
    exact_residuals = _sphere_residuals(centered, params)
    if exact_residuals is None:
        return None
    max_mm = _max_abs(exact_residuals)
    if max_mm > tol_mm:
        return None
    rms_mm = _rms(exact_residuals)
    # ``center`` is relative to the centroid, so the points must be too.
    angular_axes, second_spread = _sphere_spread(centered, center)
    if angular_axes < SPHERE_MIN_SPREAD_AXES:
        return None
    if second_spread < 0.05 * diagonal:
        return None

    plane_geometry = _plane_geometry(points, triangles)
    if plane_geometry is not None and plane_geometry[3] <= tol_mm:
        if (
            plane_geometry[2] <= QUADRIC_RMS_FLOOR_MM
            or rms_mm >= QUADRIC_RMS_RATIO * plane_geometry[2]
        ):
            return None
    cylinder = (
        fit_cylinder_group(vertices, group, tol_mm=tol_mm)
        if _cylinder is _UNSET
        else _cylinder
    )
    if cylinder is not None and cylinder.max_mm <= tol_mm:  # type: ignore[attr-defined]
        if (
            cylinder.rms_mm <= QUADRIC_RMS_FLOOR_MM  # type: ignore[attr-defined]
            or rms_mm >= QUADRIC_RMS_RATIO * cylinder.rms_mm  # type: ignore[attr-defined]
        ):
            return None
    cone = (
        fit_cone_group(vertices, group, tol_mm=tol_mm, _cylinder=cylinder)
        if _cone is _UNSET
        else _cone
    )
    if cone is not None and cone.max_mm <= tol_mm:  # type: ignore[attr-defined]
        if (
            cone.rms_mm <= QUADRIC_RMS_FLOOR_MM  # type: ignore[attr-defined]
            or rms_mm >= QUADRIC_RMS_RATIO * cone.rms_mm  # type: ignore[attr-defined]
        ):
            return None

    center_global = _add(centroid, center)

    def outward(point: Point3) -> Point3 | None:
        return _unit(_sub(point, center_global), eps=1e-12)

    return _validated_surface(
        "SPHERICAL_SURFACE",
        {"center": center_global, "radius": radius},
        same_sense=_joint_axis_score(triangles, outward),
        provenance="fitted",
        rms_mm=rms_mm,
        max_mm=max_mm,
    )


# --------------------------------------------------------------------------
# Torus fit
# --------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class _TorusFit:
    axis: Point3
    center: Point3
    major_radius: float
    minor_radius: float
    rms_mm: float
    max_mm: float
    same_sense: bool


def _torus_axis_seeds(
    centered: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    neighbor_axes: object,
    expand_neighbor_crosses: bool = True,
) -> list[Point3]:
    """Neighbour axes plus the normal-line / covariance axis estimators."""

    seeds: list[Point3] = []
    for axis in _expand_axis_pool(neighbor_axes, expand_neighbor_crosses):
        _append_axis(seeds, axis)

    # Point covariance: for a torus the axis is the direction of least
    # variance (the tube radius r against the major radius R).
    point_covariance = [[0.0, 0.0, 0.0] for _ in range(3)]
    for point in centered:
        for i in range(3):
            for j in range(i, 3):
                point_covariance[i][j] += point[i] * point[j]
    for i in range(3):
        for j in range(i):
            point_covariance[i][j] = point_covariance[j][i]
    for _value, vector in _jacobi_eigen(point_covariance):
        _append_axis(seeds, vector)

    normals = [normal for normal in _triangle_normals(triangles) if normal is not None]
    normal_covariance = [[0.0, 0.0, 0.0] for _ in range(3)]
    for normal in normals:
        for i in range(3):
            for j in range(i, 3):
                normal_covariance[i][j] += normal[i] * normal[j]
    for i in range(3):
        for j in range(i):
            normal_covariance[i][j] = normal_covariance[j][i]
    pairs = _jacobi_eigen(normal_covariance)
    for _value, vector in (pairs[0], pairs[-1]):
        _append_axis(seeds, vector)

    # Normal-line (Plücker) estimator.  On a torus p_i - r n_i lies on the
    # tube-centre circle in the major plane, so for the true minor radius
    # the rows (a_i - r b_i) share one null direction: the axis.  Sweep a
    # plausible radius band and keep the best-normalized null axes.
    if normals and len(centered) >= 6:
        mean_normal = _centroid(normals)
        diagonal = _bbox_diagonal(centered)
        if diagonal > 0.0:
            scored: list[tuple[float, Point3]] = []
            deltas = [_sub(normal, mean_normal) for normal in normals]
            for step in range(24):
                minor = diagonal * (0.02 + 0.48 * step / 23.0)
                matrix = [[0.0, 0.0, 0.0] for _ in range(3)]
                for point, delta in zip(centered, deltas):
                    row = (
                        point[0] - minor * delta[0],
                        point[1] - minor * delta[1],
                        point[2] - minor * delta[2],
                    )
                    for i in range(3):
                        for j in range(i, 3):
                            matrix[i][j] += row[i] * row[j]
                for i in range(3):
                    for j in range(i):
                        matrix[i][j] = matrix[j][i]
                values = _jacobi_eigen(matrix)
                score = values[0][0] / max(values[0][0] + values[1][0] + values[2][0], 1e-30)
                axis = _unit(values[0][1])
                if axis is not None:
                    scored.append((score, axis))
            scored.sort(key=lambda item: item[0])
            for _score, axis in scored[:3]:
                _append_axis(seeds, axis)

    # Mean cross of separated normal pairs (the same-theta cross is axial).
    if len(normals) >= 2:
        accumulator = [0.0, 0.0, 0.0]
        stride = max(1, len(normals) // 24)
        count = 0
        for i in range(0, len(normals), stride):
            for j in range(i + 1, len(normals), stride):
                cross = _cross(normals[i], normals[j])
                if _norm(cross) <= 0.2:
                    continue
                accumulator[0] += cross[0]
                accumulator[1] += cross[1]
                accumulator[2] += cross[2]
                count += 1
        if count:
            _append_axis(seeds, tuple(value / count for value in accumulator))
    return seeds


def _torus_geometry(
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    params: list[float],
) -> tuple[Point3, Point3, float, float, float] | None:
    theta1, theta2, u1, u2, h0, major, minor = params
    if major <= 0.0 or minor <= 0.0:
        return None
    axis = _unit(
        (
            base_axis[0] + theta1 * e1[0] + theta2 * e2[0],
            base_axis[1] + theta1 * e1[1] + theta2 * e2[1],
            base_axis[2] + theta1 * e1[2] + theta2 * e2[2],
        )
    )
    if axis is None:
        return None
    center = (
        u1 * e1[0] + u2 * e2[0],
        u1 * e1[1] + u2 * e2[1],
        u1 * e1[2] + u2 * e2[2],
    )
    return axis, center, h0, major, minor


def _torus_residuals(
    centered: list[Point3],
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    params: list[float],
) -> list[float] | None:
    """Tube-distance residual ``sqrt((rho - R)^2 + (h - h0)^2) - r``."""

    geometry = _torus_geometry(base_axis, e1, e2, params)
    if geometry is None:
        return None
    axis, center, h0, major, minor = geometry
    ax, ay, az = axis
    cx, cy, cz = center
    residuals: list[float] = []
    append = residuals.append
    sqrt = math.sqrt
    for px, py, pz in centered:
        dx = px - cx
        dy = py - cy
        dz = pz - cz
        axial = dx * ax + dy * ay + dz * az
        rx = dx - axial * ax
        ry = dy - axial * ay
        rz = dz - axial * az
        radial = sqrt(rx * rx + ry * ry + rz * rz) - major
        height = axial - h0
        append(sqrt(radial * radial + height * height) - minor)
    return residuals


def _torus_columns(
    centered: list[Point3],
    base_axis: Point3,
    e1: Point3,
    e2: Point3,
    params: list[float],
) -> list[list[float]] | None:
    """Derivatives of :func:`_torus_residuals`, a column per parameter."""

    block = _axial_derivatives(centered, base_axis, e1, e2, params)
    if block is None:
        return None
    rows, a1, a2, inverse = block
    _t1, _t2, _u1, _u2, h0, major, _minor = params
    hypot = math.hypot
    tilt1: list[float] = []
    tilt2: list[float] = []
    shift1: list[float] = []
    shift2: list[float] = []
    height: list[float] = []
    ring: list[float] = []
    for h, rho, w1, w2 in rows:
        radial = rho - major
        axial = h - h0
        tube = hypot(radial, axial)
        if tube > 0.0:
            radial /= tube
            axial /= tube
        else:
            radial = 0.0
            axial = 0.0
        turn = (axial * rho - radial * h) * inverse
        tilt1.append(turn * w1)
        tilt2.append(turn * w2)
        shift1.append(-radial * w1 - axial * a1)
        shift2.append(-radial * w2 - axial * a2)
        height.append(-axial)
        ring.append(-radial)
    return [tilt1, tilt2, shift1, shift2, height, ring, [-1.0] * len(rows)]


def _tube_circle_columns(
    points: list[tuple[float, float]], x0: float, y0: float
) -> list[list[float]]:
    """Derivatives of ``hypot(x - x0, y - y0) - r`` by ``x0``, ``y0`` and ``r``."""

    hypot = math.hypot
    across: list[float] = []
    along: list[float] = []
    for x, y in points:
        distance = hypot(x - x0, y - y0)
        if distance > 0.0:
            across.append((x0 - x) / distance)
            along.append((y0 - y) / distance)
        else:
            across.append(0.0)
            along.append(0.0)
    return [across, along, [-1.0] * len(points)]


def _torus_circle_score(
    seed_axis: Point3, points: list[Point3], *, refine: bool = True
) -> float | None:
    """Fast O(N) tube-circle residual in the ``(h, rho)`` plane of one seed.

    The algebraic Kasa fit is the first score; when ``refine`` is set it
    seeds a short three-parameter geometric LM, because Kasa is biased on
    short arcs and the ranking must reflect the true tube distance.
    """

    base_axis = _unit(seed_axis)
    if base_axis is None:
        return None
    projected = [
        (
            _dot(point, base_axis),
            _norm(_sub(point, _scale(base_axis, _dot(point, base_axis)))),
        )
        for point in points
    ]
    kasa = _kasa_circle_2d(projected)
    if kasa is None:
        return None
    h0, major, minor = kasa
    if not math.isfinite(major) or not math.isfinite(minor):
        return None
    if major <= TORUS_MIN_RADIUS or minor <= TORUS_MIN_RADIUS:
        return None
    if not refine:
        return max(
            abs(math.hypot(h - h0, rho - major) - minor) for h, rho in projected
        )
    length_scale = max(1.0, abs(h0), major, minor)

    def residuals(params: list[float]) -> list[float] | None:
        height, ring, tube = params
        if tube <= 0.0 or ring <= 0.0:
            return None
        return [
            math.hypot(h - height, rho - ring) - tube for h, rho in projected
        ]

    refined = _levenberg_marquardt_generic(
        residuals,
        [h0, major, minor],
        [1e-7, 1e-7 * length_scale, 1e-7 * length_scale],
        max_iterations=20,
        columns_fn=lambda params: _tube_circle_columns(
            projected, params[0], params[1]
        ),
    )
    if refined is None:
        return None
    _params, residuals_out = refined
    return _max_abs(residuals_out)


def _torus_axial_score(
    centroids: list[Point3],
    normals: list[Point3],
    axis: Point3,
    diagonal: float,
) -> float:
    """Normalized variance of the tube-centre axial coordinate.

    On a torus every ``p - r n`` lies on the tube-centre circle in one
    plane perpendicular to the axis, so ``h - r n_h`` is constant for the
    true axis and some minor radius ``r``.  The least-squares regression
    of ``h`` on ``n_h`` removes ``r`` analytically; its residual is a
    cheap, offset-independent axis score (the 2D Kasa score below is
    biased when the patch centroid is far from the axis).
    """
    if len(centroids) != len(normals) or not centroids:
        return math.inf
    heights = [_dot(point, axis) for point in centroids]
    components = [_dot(normal, axis) for normal in normals]
    mean_height = sum(heights) / len(heights)
    mean_component = sum(components) / len(components)
    variance = sum(
        (component - mean_component) ** 2 for component in components
    )
    if variance <= 1e-30:
        return math.inf
    covariance = sum(
        (component - mean_component) * (height - mean_height)
        for component, height in zip(components, heights)
    )
    slope = covariance / variance
    residual = sum(
        (height - (mean_height + slope * (component - mean_component))) ** 2
        for component, height in zip(components, heights)
    ) / len(heights)
    return math.sqrt(max(0.0, residual)) / diagonal


def _torus_candidate(
    centered: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    seed_axis: Point3,
    centroid: Point3,
    *,
    lm_points: list[Point3] | None = None,
    circle_seed: tuple[float, float, float, float, float] | None = None,
) -> _TorusFit | None:
    base_axis = _unit(seed_axis)
    if base_axis is None:
        return None
    frame = _perp_basis(base_axis)
    if frame is None:
        return None
    e1, e2 = frame
    lm_points = centered if lm_points is None else lm_points
    start: list[float]
    if circle_seed is None:
        projected = [
            (_dot(point, base_axis), _norm(_sub(point, _scale(base_axis, _dot(point, base_axis)))))
            for point in lm_points
        ]
        kasa = _kasa_circle_2d(projected)
        if kasa is None:
            return None
        h0, major, minor = kasa
        start = [0.0, 0.0, 0.0, 0.0, h0, major, minor]
    else:
        h0, major, minor, u1, u2 = circle_seed
        start = [0.0, 0.0, u1, u2, h0, major, minor]
    if not math.isfinite(major) or not math.isfinite(minor):
        return None
    if major <= TORUS_MIN_RADIUS or minor <= TORUS_MIN_RADIUS:
        return None
    length_scale = max(1.0, abs(h0), major, minor)
    steps = [
        1e-7,
        1e-7,
        1e-7 * length_scale,
        1e-7 * length_scale,
        1e-7 * length_scale,
        1e-7 * length_scale,
        1e-7 * length_scale,
    ]
    refined = _levenberg_marquardt_generic(
        lambda params: _torus_residuals(lm_points, base_axis, e1, e2, params),
        start,
        steps,
        columns_fn=lambda params: _torus_columns(
            lm_points, base_axis, e1, e2, params
        ),
    )
    if refined is None:
        return None
    params, _residuals = refined
    if circle_seed is not None:
        # The joint seven-parameter LM can walk away from a good profiled
        # seed; keep whichever reproduces the points better.
        seeded = _torus_residuals(centered, base_axis, e1, e2, start)
        refined_residuals = _torus_residuals(centered, base_axis, e1, e2, params)
        if seeded is not None and (
            refined_residuals is None
            or _max_abs(seeded) < _max_abs(refined_residuals)
        ):
            params = start
    geometry = _torus_geometry(base_axis, e1, e2, params)
    if geometry is None:
        return None
    axis, center, fitted_h0, fitted_major, fitted_minor = geometry
    exact_residuals = _torus_residuals(centered, base_axis, e1, e2, params)
    if exact_residuals is None:
        return None
    max_mm = _max_abs(exact_residuals)
    rms_mm = _rms(exact_residuals)
    center_global = _add(centroid, center)

    def outward(point: Point3) -> Point3 | None:
        delta = _sub(point, center_global)
        axial = _dot(delta, axis)
        radial = _sub(delta, _scale(axis, axial))
        radial_norm = _norm(radial)
        if radial_norm <= 0.0:
            return None
        radial_unit = _scale(radial, 1.0 / radial_norm)
        tube_center = _add(
            _add(center_global, _scale(axis, fitted_h0)),
            _scale(radial_unit, fitted_major),
        )
        return _unit(_sub(point, tube_center), eps=1e-12)

    return _TorusFit(
        axis=axis,
        center=_add(center, _scale(axis, fitted_h0)),
        major_radius=fitted_major,
        minor_radius=fitted_minor,
        rms_mm=rms_mm,
        max_mm=max_mm,
        same_sense=_joint_axis_score(triangles, outward),
    )


def _torus_tube_circle_seeds(
    centered: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    centroid: Point3,
) -> list[tuple[Point3, Point3, float, float]]:
    """Tube-centre circle candidates by scanning the normal offset.

    ``p - r n`` lies on the tube-centre circle exactly when ``r`` is the
    minor radius, so a scan over ``r`` turns the axis estimate into a plain
    plane + circle fit on the shifted points: the circle centre is on the
    axis, which fixes the line, not just its direction.  This is the seed
    used only when the ordinary axis-seed path produced no acceptable
    torus; every candidate still runs the full residual and Occam gates.
    """

    pairs: list[tuple[Point3, Point3, float]] = []
    stride = max(1, math.ceil(len(triangles) / 2000))
    for triangle in triangles[::stride]:
        cross = _triangle_cross(triangle)
        normal = _unit(cross)
        weight = 0.5 * _norm(cross)
        if normal is None or weight <= 0.0:
            continue
        triangle_centroid = _sub(
            _scale(_add(_add(triangle[0], triangle[1]), triangle[2]), 1.0 / 3.0),
            centroid,
        )
        pairs.append((triangle_centroid, normal, weight))
    stride = max(1, math.ceil(len(pairs) / 300))
    pairs = pairs[::stride]
    if len(pairs) < 6:
        return []
    diagonal = _bbox_diagonal(centered)
    if diagonal <= 0.0:
        return []
    scored: list[tuple[float, Point3, list[float], float]] = []
    fractions = (0.005, 0.01, 0.02, 0.03, 0.05, 0.08, 0.12, 0.16, 0.2, 0.25, 0.3)
    for sign in (1.0, -1.0):
        for fraction in fractions:
            radius = sign * fraction * diagonal
            shifted = [
                (_sub(point, _scale(normal, radius)), weight)
                for point, normal, weight in pairs
            ]
            total = sum(weight for _point, weight in shifted)
            center = _scale(
                (
                    sum(weight * point[0] for point, weight in shifted),
                    sum(weight * point[1] for point, weight in shifted),
                    sum(weight * point[2] for point, weight in shifted),
                ),
                1.0 / total,
            )
            covariance = [[0.0, 0.0, 0.0] for _ in range(3)]
            for point, weight in shifted:
                delta = _sub(point, center)
                for i in range(3):
                    for j in range(i, 3):
                        covariance[i][j] += weight * delta[i] * delta[j]
            for i in range(3):
                for j in range(i):
                    covariance[i][j] = covariance[j][i]
            axis = _unit(_jacobi_eigen(covariance)[0][1])
            if axis is None:
                continue
            e1, e2 = _perp_basis(axis)
            uv = [
                (_dot(_sub(point, center), e1), _dot(_sub(point, center), e2))
                for point, _weight in shifted
            ]
            circle = _kasa_circle_2d(uv)
            if circle is None or circle[2] <= 0.0:
                continue
            # Cheap algebraic score during the scan; the best few are
            # polished with a short geometric LM afterwards.
            score = _max_abs(
                [
                    math.hypot(u - circle[0], v - circle[1]) - circle[2]
                    for u, v in uv
                ]
            )
            scored.append((score, axis, list(circle), abs(radius)))
    scored.sort(key=lambda item: item[0])
    seeds: list[tuple[Point3, Point3, float, float]] = []
    for _score, axis, circle, minor in scored[:2]:
        e1, e2 = _perp_basis(axis)
        shifted = [
            (_sub(point, _scale(normal, minor)), weight)
            for point, normal, weight in pairs
        ]
        total = sum(weight for _point, weight in shifted)
        center = _scale(
            (
                sum(weight * point[0] for point, weight in shifted),
                sum(weight * point[1] for point, weight in shifted),
                sum(weight * point[2] for point, weight in shifted),
            ),
            1.0 / total,
        )
        uv = [
            (_dot(_sub(point, center), e1), _dot(_sub(point, center), e2))
            for point, _weight in shifted
        ]
        refined = _levenberg_marquardt_generic(
            lambda params, uv=uv: [
                math.hypot(u - params[0], v - params[1]) - params[2]
                for u, v in uv
            ],
            circle,
            [1e-7, 1e-7, 1e-7 * diagonal],
            max_iterations=10,
            columns_fn=lambda params, uv=uv: _tube_circle_columns(
                uv, params[0], params[1]
            ),
        )
        if refined is None:
            continue
        params, _residuals = refined
        if params[2] <= 0.0:
            continue
        origin = _add(center, _add(_scale(e1, params[0]), _scale(e2, params[1])))
        seeds.append((axis, origin, params[2], minor))
    return seeds


def _torus_ring_seeds(
    centered: list[Point3], axis: Point3
) -> list[tuple[float, float, float, float, float]]:
    """``circle_seed`` tuples whose axis goes through a parallel circle's centre.

    A mesh of a torus has rows of vertices at one height along the axis.  Each
    row is an arc about the axis, so three of its vertices place the axis even
    on a narrow bend, where the axis is far from the centroid.
    """

    frame = _perp_basis(axis)
    if frame is None:
        return []
    e1, e2 = frame
    local = sorted((_dot(p, axis), _dot(p, e1), _dot(p, e2)) for p in centered)
    rings: list[list[tuple[float, float]]] = []
    first = -math.inf
    for height, u, v in local:
        if height - first > TORUS_RING_HEIGHT_MM:
            rings.append([])
            first = height
        rings[-1].append((u, v))
    rings.sort(key=len, reverse=True)
    seeds: list[tuple[float, float, float, float, float]] = []
    for ring in rings[:TORUS_RING_SEEDS]:
        centre = _kasa_circle_2d(ring)
        if centre is None:
            continue
        u0, v0, _radius = centre
        tube = _kasa_circle_2d(
            [(height, math.hypot(u - u0, v - v0)) for height, u, v in local]
        )
        if tube is not None:
            h0, major, minor = tube
            seeds.append((h0, major, minor, u0, v0))
    return seeds


def _torus_variable_projection(
    centered: list[Point3],
    seed_axis: Point3,
    seed_origin: Point3,
) -> tuple[Point3, tuple[float, float, float, float, float]] | None:
    """Profiled tube-circle fit: outer 4-parameter LM on axis tilt + centre.

    The circle is re-solved (algebraic Kasa) inside every residual
    evaluation, so only the axis tilt and the in-plane centre are
    optimised.  This is far better conditioned than the joint
    seven-parameter LM started from a Kasa seed on a short tube arc; the
    returned circle seeds that LM afterwards.  ``seed_origin`` is the tube
    circle centre found by the offset scan and is the starting centre.
    """

    base = _unit(seed_axis)
    if base is None:
        return None
    frame = _perp_basis(base)
    if frame is None:
        return None
    e1, e2 = frame
    diagonal = max(1.0, _bbox_diagonal(centered))
    start_u1 = _dot(seed_origin, e1)
    start_u2 = _dot(seed_origin, e2)

    def axis_from(outer: list[float]) -> Point3 | None:
        return _unit(
            (
                base[0] + outer[0] * e1[0] + outer[1] * e2[0],
                base[1] + outer[0] * e1[1] + outer[1] * e2[1],
                base[2] + outer[0] * e1[2] + outer[1] * e2[2],
            )
        )

    def projected(axis: Point3, center: Point3) -> list[tuple[float, float]]:
        result: list[tuple[float, float]] = []
        for point in centered:
            delta = _sub(point, center)
            height = _dot(delta, axis)
            result.append((height, _norm(_sub(delta, _scale(axis, height)))))
        return result

    def residuals(outer: list[float]) -> list[float]:
        axis = axis_from(outer)
        if axis is None:
            return [1e9] * len(centered)
        center = (
            outer[2] * e1[0] + outer[3] * e2[0],
            outer[2] * e1[1] + outer[3] * e2[1],
            outer[2] * e1[2] + outer[3] * e2[2],
        )
        values = projected(axis, center)
        kasa = _kasa_circle_2d(values)
        if kasa is None:
            return [1e9] * len(centered)
        h0, major, minor = kasa
        if major <= TORUS_MIN_RADIUS or minor <= TORUS_MIN_RADIUS:
            return [1e9] * len(centered)
        return [math.hypot(h - h0, rho - major) - minor for h, rho in values]

    refined = _levenberg_marquardt_generic(
        residuals,
        [0.0, 0.0, start_u1, start_u2],
        [1e-7, 1e-7, 1e-7 * diagonal, 1e-7 * diagonal],
        max_iterations=12,
    )
    if refined is None:
        return None
    outer, _residuals = refined
    axis = axis_from(outer)
    if axis is None:
        return None
    center = (
        outer[2] * e1[0] + outer[3] * e2[0],
        outer[2] * e1[1] + outer[3] * e2[1],
        outer[2] * e1[2] + outer[3] * e2[2],
    )
    kasa = _kasa_circle_2d(projected(axis, center))
    if kasa is None:
        return None
    h0, major, minor = kasa
    if major <= TORUS_MIN_RADIUS or minor <= TORUS_MIN_RADIUS:
        return None
    return axis, (h0, major, minor, outer[2], outer[3])


def _torus_candidate_allowed(
    candidate: _TorusFit,
    *,
    tol_mm: float,
    diagonal: float,
    plane_fits: bool,
    plane_rms: float,
    cylinder: FaceSurface | None,
    cone: FaceSurface | None,
    sphere: FaceSurface | None,
) -> bool:
    """Every residual, scale and Occam guard for one torus candidate."""

    if candidate.max_mm > tol_mm:
        return False
    if candidate.minor_radius <= TORUS_MIN_RADIUS:
        return False
    if candidate.major_radius <= TORUS_MIN_RADIUS:
        return False
    if candidate.major_radius > TORUS_MAX_RADIUS_FACTOR * diagonal:
        return False
    # Degenerate gates: ``major -> infinity`` is a cylinder, ``major
    # -> 0`` is a sphere, and a spindle/horn torus self-intersects or
    # has a singular tube centre.  Only a genuine ring torus is
    # emitted; the emitter repeats this gate on decoded surfaces.
    if candidate.major_radius <= candidate.minor_radius * (1.0 + TORUS_MIN_RING_MARGIN):
        return False
    if candidate.minor_radius > TORUS_MAX_RADIUS_FACTOR * diagonal:
        return False
    if plane_fits and (
        plane_rms <= QUADRIC_RMS_FLOOR_MM
        or candidate.rms_mm >= QUADRIC_RMS_RATIO * plane_rms
    ):
        return False
    for simpler in (cylinder, cone, sphere):
        if (
            simpler is not None
            and simpler.max_mm <= tol_mm
            and (
                simpler.rms_mm <= QUADRIC_RMS_FLOOR_MM
                or candidate.rms_mm >= QUADRIC_RMS_RATIO * simpler.rms_mm
            )
        ):
            return False
    return True


def fit_torus_group(
    vertices: object,
    group: FaceGroup,
    *,
    neighbor_axes: object = (),
    tol_mm: float = TOL_MM,
    expand_neighbor_crosses: bool = True,
    _cylinder: object = _UNSET,
    _cone: object = _UNSET,
    _sphere: object = _UNSET,
) -> FaceSurface | None:
    """Fit one face group to a torus (Kasa circle seed + 7-parameter LM)."""

    triangles, _refs = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    if len(points) < TORUS_MIN_POINTS:
        return None
    if _excludes_implicit(points, tol_mm, torus=True):
        return None
    centroid = _centroid(points)
    centered = [_sub(point, centroid) for point in points]
    lm_points = (
        _representative_subset(centered)
        if len(centered) > LARGE_GROUP_POINTS
        else centered
    )
    diagonal = _bbox_diagonal(points)
    if diagonal <= 0.0:
        return None
    seeds = _torus_axis_seeds(
        centered, triangles, neighbor_axes, expand_neighbor_crosses
    )
    if not seeds:
        return None
    centroids = [
        (
            (a[0] + b[0] + c[0]) / 3.0,
            (a[1] + b[1] + c[1]) / 3.0,
            (a[2] + b[2] + c[2]) / 3.0,
        )
        for a, b, c in triangles
    ]
    normals = [
        normal
        for normal in _triangle_normals(triangles)
        if normal is not None
    ]
    if len(normals) != len(centroids):
        normals = []
        centroids = []
    ranked: list[tuple[float, float, Point3]] = []
    for seed in seeds:
        score = _torus_circle_score(seed, lm_points, refine=False)
        if score is None:
            continue
        axial = _torus_axial_score(centroids, normals, seed, diagonal)
        ranked.append((axial, score, seed))
    # The axial residual is offset-independent and puts the true torus
    # axis ahead of a spurious seed that happens to win the centroid-
    # biased 2D Kasa score on a narrow off-centroid patch.
    ranked.sort(key=lambda item: (item[0], item[1]))
    scored: list[tuple[float, float, Point3]] = []
    for axial, _kasa_score, seed in ranked[:6]:
        score = _torus_circle_score(seed, lm_points)
        if score is None:
            continue
        scored.append((axial, score, seed))
    if not scored:
        return None
    # An already-excellent 2D tube circle needs only its own seed refined;
    # large groups get a shorter shortlist because each LM is costlier.
    # The axial order (already offset-independent) drives the shortlist;
    # the best centroid-biased 2D seed is unioned in and any seed already
    # inside the 2D tolerance is added, so neither estimator can hide the
    # true axis on a narrow patch.
    best_2d = min(scored, key=lambda item: item[1])
    if best_2d[1] <= tol_mm:
        torus_top = 1
    elif len(centered) > LARGE_GROUP_POINTS:
        torus_top = 2
    else:
        torus_top = KASA_PREFILTER_TOP
    selected = [seed for _axial, _score, seed in scored[:torus_top]]
    selected.append(best_2d[2])
    for _axial, score, seed in scored:
        if score <= KASA_PREFILTER_TOL_FACTOR * tol_mm:
            selected.append(seed)
    unique: list[Point3] = []
    for seed in selected:
        if all(_norm(_sub(seed, kept)) > 1e-9 for kept in unique):
            unique.append(seed)
    selected = unique[: MAX_SEEDS]

    plane_geometry = _plane_geometry(points, triangles)
    plane_fits = plane_geometry is not None and plane_geometry[3] <= tol_mm
    plane_rms = plane_geometry[2] if plane_geometry is not None else math.inf
    axis_pool = _expand_axis_pool(neighbor_axes, expand_neighbor_crosses)
    cylinder = (
        fit_cylinder_group(
            vertices,
            group,
            neighbor_axes=axis_pool,
            tol_mm=tol_mm,
            expand_neighbor_crosses=False,
        )
        if _cylinder is _UNSET
        else _cylinder
    )
    cone = (
        fit_cone_group(
            vertices,
            group,
            neighbor_axes=axis_pool,
            tol_mm=tol_mm,
            expand_neighbor_crosses=False,
            _cylinder=cylinder,
        )
        if _cone is _UNSET
        else _cone
    )
    sphere = (
        fit_sphere_group(
            vertices, group, tol_mm=tol_mm, _cylinder=cylinder, _cone=cone
        )
        if _sphere is _UNSET
        else _sphere
    )

    def allowed(candidate: _TorusFit) -> bool:
        return _torus_candidate_allowed(
            candidate,
            tol_mm=tol_mm,
            diagonal=diagonal,
            plane_fits=plane_fits,
            plane_rms=plane_rms,
            cylinder=cylinder,
            cone=cone,
            sphere=sphere,
        )

    candidates: list[_TorusFit] = []
    best_prior_max = math.inf
    for seed in selected:
        candidate = _torus_candidate(
            centered, triangles, seed, centroid, lm_points=lm_points
        )
        if candidate is None:
            continue
        best_prior_max = min(best_prior_max, candidate.max_mm)
        if not allowed(candidate):
            continue
        candidates.append(candidate)
        if candidate.max_mm <= EARLY_EXIT_MM:
            break
    if not candidates:
        # Recovery only after the ordinary path failed: the tube-circle
        # scan fixes the axis line (not just its direction) and the
        # profiled circle fit is re-solved inside the outer LM, which is
        # what a short tube arc needs.  Same guards as above.
        for axis, _origin, _major, _minor in _torus_tube_circle_seeds(
            centered, triangles, centroid
        ):
            recovered = _torus_variable_projection(lm_points, axis, _origin)
            if recovered is None:
                continue
            recovered_axis, circle = recovered
            candidate = _torus_candidate(
                centered,
                triangles,
                recovered_axis,
                centroid,
                lm_points=lm_points,
                circle_seed=circle,
            )
            if candidate is None:
                continue
            best_prior_max = min(best_prior_max, candidate.max_mm)
            if not allowed(candidate):
                continue
            candidates.append(candidate)
            if candidate.max_mm <= EARLY_EXIT_MM:
                break
    skip_rings = math.isfinite(best_prior_max) and best_prior_max > max(
        TORUS_RING_SKIP_TOL_FACTOR * tol_mm,
        TORUS_RING_SKIP_DIAG_FACTOR * diagonal,
    )
    if not candidates and TORUS_SEED_FROM_RINGS and not skip_rings:
        # Both paths can miss a coarse bend, whose axis is far from the
        # centroid and whose facets are far from the tube: start again from
        # the mesh rows.
        cap_rings = (
            math.isfinite(best_prior_max)
            and best_prior_max > TORUS_RING_CAP_TOL_FACTOR * tol_mm
        )
        if cap_rings:
            scored_rings: list[
                tuple[float, Point3, tuple[float, float, float, float, float]]
            ] = []
            for seed in seeds:
                frame = _perp_basis(seed)
                if frame is None:
                    continue
                e1, e2 = frame
                for circle_seed in _torus_ring_seeds(centered, seed):
                    h0, major, minor, u1, u2 = circle_seed
                    init_res = _torus_residuals(
                        lm_points, seed, e1, e2, [0.0, 0.0, u1, u2, h0, major, minor]
                    )
                    if init_res is None:
                        continue
                    scored_rings.append((_max_abs(init_res), seed, circle_seed))
            scored_rings.sort(key=lambda item: item[0])
            for _score, seed, circle_seed in scored_rings[:TORUS_RING_MAX_EVALS]:
                candidate = _torus_candidate(
                    centered,
                    triangles,
                    seed,
                    centroid,
                    lm_points=lm_points,
                    circle_seed=circle_seed,
                )
                if candidate is not None and allowed(candidate):
                    candidates.append(candidate)
                    if candidate.max_mm <= EARLY_EXIT_MM:
                        break
        else:
            for seed in seeds:
                for circle_seed in _torus_ring_seeds(centered, seed):
                    candidate = _torus_candidate(
                        centered,
                        triangles,
                        seed,
                        centroid,
                        lm_points=lm_points,
                        circle_seed=circle_seed,
                    )
                    if candidate is not None and allowed(candidate):
                        candidates.append(candidate)
                        break
                if candidates and candidates[-1].max_mm <= EARLY_EXIT_MM:
                    break
    if not candidates:
        return None
    winner = min(candidates, key=lambda item: (item.rms_mm, item.max_mm))
    return _validated_surface(
        "TOROIDAL_SURFACE",
        {
            "origin": _add(centroid, winner.center),
            "axis": winner.axis,
            "major_radius": winner.major_radius,
            "minor_radius": winner.minor_radius,
        },
        same_sense=winner.same_sense,
        provenance="fitted",
        rms_mm=winner.rms_mm,
        max_mm=winner.max_mm,
    )


# --------------------------------------------------------------------------
# Surface of revolution (cp-08c)
# --------------------------------------------------------------------------

#: A revolution fit needs enough independent meridian rings: an n-point
#: set can always be interpolated by a curve, so demand over-determination.
REVOLUTION_MIN_POINTS = 12
#: A fitted meridian curve above this many poles is overfitting the mesh.
REVOLUTION_MAX_PROFILE_CONTROLS = 24
#: Polyline fallback (piecewise-linear profiles) has its own, wider cap.
REVOLUTION_MAX_POLYLINE_POINTS = 64
#: Axis seeds tried with the polynomial meridian model before the final fit.
REVOLUTION_MAX_AXIS_SEEDS = 6
#: The final profile must reproduce the face within this factor of tol.
REVOLUTION_PROFILE_RMS_RATIO = 1.0
#: Target a fraction of the acceptance tolerance, leaving budget for the
#: corner refit and the projected edge curves.
REVOLUTION_PROFILE_TARGET_RATIO = 0.5
#: A revolution profile whose radius goes this far below zero crosses the
#: axis inside the face: the revolved sheet self-intersects, fail closed.
REVOLUTION_AXIS_CROSS_TOL = 1e-6


def _polyfit_1d(
    xs: list[float], ys: list[float], degree: int
) -> tuple[list[float], float, float] | None:
    """Least-squares polynomial in a centered/scaled abscissa."""

    if len(xs) < degree + 1:
        return None
    shift = math.fsum(xs) / len(xs)
    span = max((abs(x - shift) for x in xs), default=0.0)
    if span <= 0.0:
        return None
    columns = [
        [((x - shift) / span) ** power for x in xs]
        for power in range(degree + 1)
    ]
    size = degree + 1
    normal = [[0.0] * size for _ in range(size)]
    rhs = [0.0] * size
    for column in range(size):
        values = columns[column]
        for row in range(size):
            normal[row][column] = math.fsum(
                values[index] * columns[row][index]
                for index in range(len(xs))
            )
        rhs[column] = math.fsum(
            values[index] * ys[index] for index in range(len(xs))
        )
    scale = max(
        (abs(normal[i][j]) for i in range(size) for j in range(size)),
        default=0.0,
    )
    if scale <= 0.0:
        return None
    for index in range(size):
        normal[index][index] += 1e-12 * scale
    solution = _solve_symmetric(normal, rhs)
    if solution is None:
        return None
    return solution, shift, span


def _polyval(coefficients: list[float], value: float) -> float:
    total = 0.0
    for coefficient in reversed(coefficients):
        total = total * value + coefficient
    return total


def _polyder(coefficients: list[float]) -> list[float]:
    return [
        power * coefficient
        for power, coefficient in enumerate(coefficients)
    ][1:]


def _axis_geometry(
    seed: Point3, base_origin: Point3, params: list[float]
) -> tuple[Point3, Point3] | None:
    frame = _perp_basis(seed)
    if frame is None:
        return None
    e1, e2 = frame
    axis = _unit(
        _add(seed, _add(_scale(e1, params[0]), _scale(e2, params[1])))
    )
    if axis is None:
        return None
    origin = _add(
        base_origin, _add(_scale(e1, params[2]), _scale(e2, params[3]))
    )
    return axis, origin


def _axis_polyline_residuals(
    points: list[Point3],
    seed: Point3,
    base_origin: Point3,
    params: list[float],
    degree: int,
) -> list[float] | None:
    geometry = _axis_geometry(seed, base_origin, params)
    if geometry is None:
        return None
    axis, origin = geometry
    heights: list[float] = []
    radii: list[float] = []
    for point in points:
        height, radius, _unit_radial = meridian_coordinates(point, origin, axis)
        heights.append(height)
        radii.append(radius)
    if max(heights) - min(heights) <= 1e-9:
        return None
    fitted = _polyfit_1d(heights, radii, degree)
    if fitted is None:
        return None
    coefficients, shift, span = fitted
    derivative = _polyder(coefficients)
    residuals: list[float] = []
    for height, radius in zip(heights, radii):
        normalized = (height - shift) / span
        value = _polyval(coefficients, normalized)
        slope = _polyval(derivative, normalized) / span
        residuals.append((radius - value) / math.sqrt(1.0 + slope * slope))
    return residuals


def _revolution_axis_seeds(
    points: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    neighbor_axes: object,
) -> list[Point3]:
    """Deterministic axis-direction seeds from covariance and normals."""

    candidates: list[Point3] = []

    centroid = _centroid(points)
    covariance = [[0.0] * 3 for _ in range(3)]
    for point in points:
        delta = _sub(point, centroid)
        for i in range(3):
            for j in range(i, 3):
                covariance[i][j] += delta[i] * delta[j]
    for i in range(3):
        for j in range(i):
            covariance[i][j] = covariance[j][i]
    for _value, vector in _jacobi_eigen(covariance):
        candidates.append(vector)

    normals = [normal for normal in _triangle_normals(triangles) if normal]
    if normals:
        mean_normal = (
            sum(normal[0] for normal in normals) / len(normals),
            sum(normal[1] for normal in normals) / len(normals),
            sum(normal[2] for normal in normals) / len(normals),
        )
        normal_covariance = [[0.0] * 3 for _ in range(3)]
        for normal in normals:
            delta = _sub(normal, mean_normal)
            for i in range(3):
                for j in range(i, 3):
                    normal_covariance[i][j] += delta[i] * delta[j]
        for i in range(3):
            for j in range(i):
                normal_covariance[i][j] = normal_covariance[j][i]
        for _value, vector in _jacobi_eigen(normal_covariance):
            candidates.append(vector)

        stride = max(1, len(normals) // 10)
        selected = normals[::stride][:10]
        for left in range(len(selected)):
            for right in range(left + 1, len(selected)):
                cross = _unit(_cross(selected[left], selected[right]))
                if cross is not None:
                    candidates.append(cross)

    for vector in (
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    ):
        candidates.append(vector)
    for axis in neighbor_axes if isinstance(neighbor_axes, (list, tuple)) else ():
        unit_axis = _unit(_point(axis))
        if unit_axis is not None:
            candidates.append(unit_axis)

    unique: list[Point3] = []
    for candidate in candidates:
        unit_candidate = _unit(candidate)
        if unit_candidate is None:
            continue
        if any(
            abs(_dot(unit_candidate, kept)) > math.cos(math.radians(2.0))
            for kept in unique
        ):
            continue
        unique.append(unit_candidate)
        if len(unique) >= REVOLUTION_MAX_AXIS_SEEDS:
            break
    return unique


def _meridian_profile_values(
    points: list[Point3], origin: Point3, axis: Point3
) -> tuple[list[float], list[float]]:
    heights: list[float] = []
    radii: list[float] = []
    for point in points:
        height, radius, _unit_radial = meridian_coordinates(point, origin, axis)
        heights.append(height)
        radii.append(radius)
    return heights, radii


def _profile_residuals(
    profile: dict, heights: list[float], radii: list[float]
) -> list[float]:
    if profile["kind"] == "bspline":
        control = profile["control_points"]
        low = float(control[0][0])
        high = float(control[-1][0])
        span = high - low if high > low else 1.0
        parameters = profile_curve_params(profile)
        residuals: list[float] = []
        for height, radius in zip(heights, radii):
            parameter = min(1.0, max(0.0, (height - low) / span))
            point = curve_evaluate_2d(parameters, parameter)
            vector = curve_derivative_2d(parameters, parameter)
            slope = vector[1] / vector[0] if abs(vector[0]) > 1e-15 else 0.0
            residuals.append(
                (radius - point[1]) / math.sqrt(1.0 + slope * slope)
            )
        return residuals
    residuals = []
    for height, radius in zip(heights, radii):
        _parameter, _q, _tangent, distance = profile_nearest(
            profile, height, radius
        )
        residuals.append(distance)
    return residuals


def _profile_min_radius(profile: dict) -> float:
    kind = profile["kind"]
    if kind == "line":
        return -math.inf
    if kind == "circle":
        return float(profile["center"][1]) - float(profile["radius"])
    parameters = profile_curve_params(profile)
    values = [
        float(curve_evaluate_2d(parameters, index / 48.0)[1])
        for index in range(49)
    ]
    return min(values)


def _fit_profile_line(
    heights: list[float], radii: list[float], tol_mm: float
) -> tuple[dict, float, float] | None:
    if len(heights) < 2:
        return None
    center_h = sum(heights) / len(heights)
    center_r = sum(radii) / len(radii)
    a = sum((height - center_h) ** 2 for height in heights)
    b = sum(
        (height - center_h) * (radius - center_r)
        for height, radius in zip(heights, radii)
    )
    c = sum((radius - center_r) ** 2 for radius in radii)
    if a + c <= 0.0:
        return None
    angle = 0.5 * math.atan2(2.0 * b, a - c)
    direction = (math.cos(angle), math.sin(angle))
    normal = (-direction[1], direction[0])
    residuals = [
        (height - center_h) * normal[0] + (radius - center_r) * normal[1]
        for height, radius in zip(heights, radii)
    ]
    maximum = _max_abs(residuals)
    if maximum > tol_mm:
        return None
    if direction[1] < 0.0:
        direction = (-direction[0], -direction[1])
    profile = {
        "kind": "line",
        "origin": [center_h, center_r],
        "direction": [direction[0], direction[1]],
    }
    return profile, maximum, _rms(residuals)


def _fit_profile_circle(
    heights: list[float], radii: list[float], tol_mm: float
) -> tuple[dict, float, float] | None:
    circle = _kasa_circle_2d(list(zip(heights, radii)))
    if circle is None:
        return None
    center_h, center_r, radius = circle
    if radius <= 1e-6:
        return None
    residuals = [
        math.hypot(height - center_h, radial - center_r) - radius
        for height, radial in zip(heights, radii)
    ]
    maximum = _max_abs(residuals)
    if maximum > tol_mm:
        return None
    if center_r - radius < -REVOLUTION_AXIS_CROSS_TOL:
        return None
    profile = {
        "kind": "circle",
        "center": [center_h, center_r],
        "radius": radius,
    }
    return profile, maximum, _rms(residuals)


def _solve_scalar_spline(
    heights: list[float],
    radii: list[float],
    degree: int,
    control_count: int,
) -> dict | None:
    if control_count < degree + 1 or len(heights) < control_count:
        return None
    low = min(heights)
    high = max(heights)
    span = high - low
    if span <= 0.0:
        return None
    knots, multiplicities = open_uniform_knots(control_count, degree)
    greville = greville_abscissae(knots, multiplicities, degree)
    control_h = [low + value * span for value in greville]
    normal = [[0.0] * control_count for _ in range(control_count)]
    rhs = [0.0] * control_count
    for height, radius in zip(heights, radii):
        parameter = (height - low) / span
        start, values, _clamped = basis_row(
            knots, multiplicities, degree, parameter
        )
        for left, left_value in enumerate(values):
            if left_value == 0.0:
                continue
            rhs[start + left] += left_value * radius
            for right, right_value in enumerate(values):
                if right_value == 0.0:
                    continue
                normal[start + left][start + right] += (
                    left_value * right_value
                )
    scale = max(
        (
            abs(normal[i][j])
            for i in range(control_count)
            for j in range(control_count)
        ),
        default=0.0,
    )
    if scale <= 0.0:
        return None
    for index in range(control_count):
        normal[index][index] += 1e-10 * scale
    solution = _solve_linear(normal, rhs)
    if solution is None:
        return None
    return {
        "kind": "bspline",
        "degree": degree,
        "control_points": [
            [control_h[index], solution[index]]
            for index in range(control_count)
        ],
        "knots": list(knots),
        "multiplicities": list(multiplicities),
    }


def _fit_profile_polyline(
    heights: list[float], radii: list[float], tol_mm: float
) -> tuple[dict, float, float] | None:
    ordered = sorted(zip(heights, radii))
    span = ordered[-1][0] - ordered[0][0]
    if span <= 0.0:
        return None
    grouping = max(1e-9, 1e-6 * span)
    nodes: list[list[float]] = []
    for height, radius in ordered:
        if nodes and height - nodes[-1][0] <= grouping:
            nodes[-1][1] += radius
            nodes[-1][2] += 1.0
        else:
            nodes.append([height, radius, 1.0])
    points = [(node[0], node[1] / node[2]) for node in nodes]
    if len(points) > REVOLUTION_MAX_POLYLINE_POINTS:
        low = points[0][0]
        high = points[-1][0]
        buckets: dict[int, list[float]] = {}
        for height, radius in zip(heights, radii):
            index = min(
                REVOLUTION_MAX_POLYLINE_POINTS - 1,
                int((height - low) / (high - low) * REVOLUTION_MAX_POLYLINE_POINTS),
            )
            buckets.setdefault(index, []).append(radius)
        points = [
            (
                low + (high - low) * (index + 0.5) / REVOLUTION_MAX_POLYLINE_POINTS,
                sum(values) / len(values),
            )
            for index, values in sorted(buckets.items())
        ]
    if len(points) < 2:
        return None
    distinct: list[tuple[float, float]] = []
    for point in points:
        if distinct and point[0] <= distinct[-1][0]:
            continue
        distinct.append(point)
    if len(distinct) < 2:
        return None
    knots = [point[0] for point in distinct]
    multiplicities = [2] + [1] * (len(distinct) - 2) + [2]
    profile = {
        "kind": "bspline",
        "degree": 1,
        "control_points": [[point[0], point[1]] for point in distinct],
        "knots": knots,
        "multiplicities": multiplicities,
    }
    residuals = _profile_residuals(profile, heights, radii)
    maximum = _max_abs(residuals)
    if maximum > tol_mm:
        return None
    if _profile_min_radius(profile) < -REVOLUTION_AXIS_CROSS_TOL:
        return None
    return profile, maximum, _rms(residuals)


def _profile_sample(
    heights: list[float], radii: list[float], limit: int = 192
) -> tuple[list[float], list[float]]:
    if len(heights) <= limit:
        return heights, radii
    stride = math.ceil(len(heights) / limit)
    return heights[::stride], radii[::stride]


def _fit_meridian_profile(
    heights: list[float], radii: list[float], tol_mm: float
) -> tuple[dict, float, float] | None:
    line = _fit_profile_line(heights, radii, tol_mm)
    if line is not None:
        return line
    circle = _fit_profile_circle(heights, radii, tol_mm)
    if circle is not None:
        return circle
    sample_h, sample_r = _profile_sample(heights, radii)
    max_controls = min(
        REVOLUTION_MAX_PROFILE_CONTROLS,
        max(4, len(sample_h) // 2),
    )
    target = tol_mm * REVOLUTION_PROFILE_TARGET_RATIO
    fallback: tuple[dict, float, float] | None = None
    for control_count in range(4, max_controls + 1):
        profile = _solve_scalar_spline(sample_h, sample_r, 3, control_count)
        if profile is None:
            continue
        sample_residuals = _profile_residuals(profile, sample_h, sample_r)
        if _max_abs(sample_residuals) > tol_mm:
            continue
        residuals = _profile_residuals(profile, heights, radii)
        maximum = _max_abs(residuals)
        if maximum > tol_mm:
            continue
        if _profile_min_radius(profile) < -REVOLUTION_AXIS_CROSS_TOL:
            continue
        candidate = (profile, maximum, _rms(residuals))
        if maximum <= target:
            return candidate
        if fallback is None:
            fallback = candidate
    if fallback is not None:
        return fallback
    return _fit_profile_polyline(heights, radii, tol_mm)


def _axis_spline_residuals(
    points: list[Point3],
    seed: Point3,
    base_origin: Point3,
    params: list[float],
) -> list[float] | None:
    geometry = _axis_geometry(seed, base_origin, params)
    if geometry is None:
        return None
    axis, origin = geometry
    heights, radii = _meridian_profile_values(points, origin, axis)
    if max(heights) - min(heights) <= 1e-9:
        return None
    control_count = min(
        REVOLUTION_MAX_PROFILE_CONTROLS,
        max(6, len(heights) // 6),
    )
    profile = _solve_scalar_spline(heights, radii, 3, control_count)
    if profile is None:
        return None
    control = profile["control_points"]
    profile_low = float(control[0][0])
    profile_span = float(control[-1][0]) - profile_low
    if profile_span <= 0.0:
        return None
    parameters = profile_curve_params(profile)
    residuals: list[float] = []
    for height, radius in zip(heights, radii):
        parameter = min(1.0, max(0.0, (height - profile_low) / profile_span))
        point = curve_evaluate_2d(parameters, parameter)
        vector = curve_derivative_2d(parameters, parameter)
        slope = vector[1] / vector[0] if abs(vector[0]) > 1e-15 else 0.0
        residuals.append(
            (radius - point[1]) / math.sqrt(1.0 + slope * slope)
        )
    return residuals


def fit_revolution_group(
    vertices: object,
    group: FaceGroup,
    *,
    neighbor_axes: object = (),
    tol_mm: float = TOL_MM,
    _plane: object = _UNSET,
    _cylinder: object = _UNSET,
    _cone: object = _UNSET,
    _sphere: object = _UNSET,
    _torus: object = _UNSET,
) -> FaceSurface | None:
    """Fit one face group to a surface of revolution.

    The axis is seeded from the point/normal covariance eigenvectors and
    pairwise normal crosses, then refined by a four-parameter
    Levenberg-Marquardt fit of the meridian profile.  The profile itself
    is chosen in Occam order: exact line, exact circle, cubic B-spline,
    then a piecewise-linear B-spline.  A fit that only exists after a
    more complex profile than the tolerance justifies is refused rather
    than overfitting the tessellation.
    """

    triangles, refs = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    if len(points) < REVOLUTION_MIN_POINTS:
        return None
    if _group_component_count(refs) != 1:
        return None

    plane = (
        fit_plane_group(vertices, group, tol_mm=tol_mm)
        if _plane is _UNSET
        else _plane
    )
    cylinder = (
        fit_cylinder_group(
            vertices,
            group,
            neighbor_axes=neighbor_axes,
            tol_mm=tol_mm,
            expand_neighbor_crosses=False,
        )
        if _cylinder is _UNSET
        else _cylinder
    )
    cone = (
        fit_cone_group(
            vertices,
            group,
            neighbor_axes=neighbor_axes,
            tol_mm=tol_mm,
            expand_neighbor_crosses=False,
            _cylinder=cylinder,
        )
        if _cone is _UNSET
        else _cone
    )
    sphere = (
        fit_sphere_group(
            vertices, group, tol_mm=tol_mm, _cylinder=cylinder, _cone=cone
        )
        if _sphere is _UNSET
        else _sphere
    )
    torus = (
        fit_torus_group(
            vertices,
            group,
            neighbor_axes=neighbor_axes,
            tol_mm=tol_mm,
            expand_neighbor_crosses=False,
            _cylinder=cylinder,
            _cone=cone,
            _sphere=sphere,
        )
        if _torus is _UNSET
        else _torus
    )
    for simpler in (plane, cylinder, cone, sphere, torus):
        if (
            simpler is not None
            and getattr(simpler, "max_mm", math.inf) <= tol_mm
        ):
            return None

    centroid = _centroid(points)
    diagonal = _bbox_diagonal(points)
    if diagonal <= 0.0:
        return None
    seeds = _revolution_axis_seeds(points, triangles, neighbor_axes)
    if not seeds:
        return None
    sample = (
        _representative_subset(points)
        if len(points) > LARGE_GROUP_POINTS
        else points
    )
    degree = min(6, max(1, len(sample) // 8))
    steps = [1e-6, 1e-6, 1e-6 * diagonal, 1e-6 * diagonal]

    ranked: list[tuple[float, Point3]] = []
    for seed in seeds:
        residuals = _axis_polyline_residuals(
            sample, seed, centroid, [0.0, 0.0, 0.0, 0.0], degree
        )
        if residuals is None:
            continue
        ranked.append((_max_abs(residuals), seed))
    ranked.sort(key=lambda item: item[0])
    best: tuple[float, Point3, list[float], Point3, Point3] | None = None
    for _score, seed in ranked[:3]:
        refined = _levenberg_marquardt_generic(
            lambda params, seed=seed: _axis_polyline_residuals(
                sample, seed, centroid, params, degree
            ),
            [0.0, 0.0, 0.0, 0.0],
            steps,
            max_iterations=12,
        )
        if refined is None:
            continue
        params, residuals = refined
        geometry = _axis_geometry(seed, centroid, params)
        if geometry is None:
            continue
        axis, origin = geometry
        score = _max_abs(residuals)
        if best is None or score < best[0]:
            best = (score, seed, list(params), axis, origin)
    if best is None:
        return None
    _score, seed, axis_params, axis, origin = best

    heights, radii = _meridian_profile_values(points, origin, axis)
    candidate = _fit_meridian_profile(heights, radii, tol_mm)
    if candidate is None or candidate[1] > tol_mm:
        refined = _levenberg_marquardt_generic(
            lambda params: _axis_spline_residuals(
                sample, seed, centroid, params
            ),
            axis_params,
            steps,
            max_iterations=10,
        )
        if refined is not None:
            refined_params, _residuals = refined
            geometry = _axis_geometry(seed, centroid, refined_params)
            if geometry is not None:
                refined_axis, refined_origin = geometry
                refined_heights, refined_radii = _meridian_profile_values(
                    points, refined_origin, refined_axis
                )
                refined_candidate = _fit_meridian_profile(
                    refined_heights, refined_radii, tol_mm
                )
                if (
                    refined_candidate is not None
                    and refined_candidate[1] <= tol_mm
                    and (
                        candidate is None
                        or refined_candidate[1] < candidate[1]
                    )
                ):
                    candidate = refined_candidate
                    origin = refined_origin
                    axis = refined_axis
                    heights = refined_heights
                    radii = refined_radii
    if candidate is None or candidate[1] > tol_mm:
        return None
    profile, maximum, rms_mm = candidate

    params: dict[str, object] = {
        "origin": origin,
        "axis": axis,
        "profile": profile,
    }

    def outward(point: Point3) -> Point3 | None:
        _value, gradient = surface_signed_distance_gradient(params, point)
        return gradient

    same_sense = _joint_axis_score(triangles, outward)
    return _validated_surface(
        "SURFACE_OF_REVOLUTION",
        params,
        same_sense=same_sense,
        provenance="fitted",
        rms_mm=rms_mm,
        max_mm=maximum,
    )


# --------------------------------------------------------------------------
# Generic bicubic B-spline patch (cp-08c)
# --------------------------------------------------------------------------

#: Enough over-determined data for a 4x4 bicubic net.
BSPLINE_SURFACE_MIN_POINTS = 24
#: Hard cap on the fitted control net (20x20 = 400 poles).  The ladder
#: only grows while the group has more unique vertices than poles, and a
#: denser net is a strictly more accurate graph of the same patch.
BSPLINE_SURFACE_MAX_CONTROLS = 20
#: Deterministic fit sample; every unique vertex still grades the result.
BSPLINE_SURFACE_FIT_SAMPLE = 1200
#: Target half the acceptance tolerance, leaving room for edges/corners.
BSPLINE_SURFACE_TARGET_RATIO = 0.5
#: A projected triangle winding this negative means the patch folds.
BSPLINE_SURFACE_GRAPH_FLOOR = 1e-12
#: A repaired projection frame must stay within this tilt of the PCA plane:
#: the repair corrects a fold, it does not re-orient the patch.
BSPLINE_UNFOLD_MAX_TILT_COS = math.cos(math.radians(45.0))


def _group_component_count(refs: list[tuple[object, ...]]) -> int:
    """Number of edge-connected triangle components in one face group."""
    disjoint = DisjointSet(len(refs))
    owners: dict[tuple[object, object], int] = {}
    for index, triangle_refs in enumerate(refs):
        for edge in _triangle_edges(triangle_refs):
            previous = owners.get(edge)
            if previous is None:
                owners[edge] = index
            else:
                disjoint.union(previous, index)
    return len({disjoint.find(index) for index in range(len(refs))})


def _bspline_patch_params(
    points: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    tol_mm: float,
) -> tuple[dict[str, object], float, float, bool] | None:
    """Fit a single bicubic graph patch over a PCA plane.

    Returns ``(params, max_mm, rms_mm, same_sense)`` or ``None`` when the
    patch folds, has too little evidence, or cannot reach the tolerance
    with the control-net cap.  Parameter coordinates are physical
    Greville abscissae, so the emitted surface is an exact graph over the
    frame plane and every later distance query is a closed-form map.

    When the PCA minimum-variance plane folds the patch (a curved sheet
    whose point spread tilts the plane away from the normal hemisphere)
    the area-weighted mean normal and the Chebyshev max-min-dot normal
    are tried in that order, and only if they project without a fold.
    Every attempt keeps the same winding guard and residual budget, so a
    genuinely folded patch is still refused.
    """

    if len(points) < BSPLINE_SURFACE_MIN_POINTS:
        return None
    geometry = _plane_geometry(points, triangles)
    if geometry is None:
        return None
    normal, origin = geometry[0], geometry[1]
    fitted = _bspline_graph_fit(points, triangles, tol_mm, normal, origin)
    if fitted is not None:
        return fitted
    folded = _projection_fold_count(points, triangles, normal)
    # Only a minority fold can be repaired: when most triangles flip, the
    # PCA plane is not describing this patch and another normal would fit a
    # different surface, not de-fold this one.
    if folded == 0 or folded * 4 > len(triangles):
        return None
    for alternate in _unfolded_projection_normals(triangles, normal):
        fitted = _bspline_graph_fit(points, triangles, tol_mm, alternate, origin)
        if fitted is not None:
            return fitted
    return None


def _bspline_graph_fit(
    points: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    tol_mm: float,
    normal: Point3,
    origin: Point3,
) -> tuple[dict[str, object], float, float, bool] | None:
    """Grow one bicubic graph net over the plane ``(origin, normal)``.

    The projected winding is checked first (a folded projection is
    refused, never approximated); the net then grows 4x4 -> 14x14 until
    the maximum perpendicular deviation reaches half the tolerance.
    """

    frame = _perp_basis(normal)
    if frame is None:
        return None
    u_dir, v_dir = frame
    raw_u = [_dot(_sub(point, origin), u_dir) for point in points]
    raw_v = [_dot(_sub(point, origin), v_dir) for point in points]
    raw_z = [_dot(_sub(point, origin), normal) for point in points]

    # The projected winding check works on positions, not indices.
    for triangle in triangles:
        a, b, c = triangle
        ua = _dot(_sub(a, origin), u_dir)
        ub = _dot(_sub(b, origin), u_dir)
        uc = _dot(_sub(c, origin), u_dir)
        va = _dot(_sub(a, origin), v_dir)
        vb = _dot(_sub(b, origin), v_dir)
        vc = _dot(_sub(c, origin), v_dir)
        cross2 = (ub - ua) * (vc - va) - (uc - ua) * (vb - va)
        if cross2 < -BSPLINE_SURFACE_GRAPH_FLOOR:
            return None

    u_min = min(raw_u)
    v_min = min(raw_v)
    u_span = max(raw_u) - u_min
    v_span = max(raw_v) - v_min
    if u_span <= 1e-9 or v_span <= 1e-9:
        return None
    parameters = [
        (
            (raw_u[index] - u_min) / u_span,
            (raw_v[index] - v_min) / v_span,
            raw_z[index],
        )
        for index in range(len(points))
    ]

    sample = parameters
    if len(parameters) > BSPLINE_SURFACE_FIT_SAMPLE:
        stride = math.ceil(len(parameters) / BSPLINE_SURFACE_FIT_SAMPLE)
        sample = parameters[::stride]
    target = tol_mm * BSPLINE_SURFACE_TARGET_RATIO
    fallback: tuple[dict[str, object], float, float, bool] | None = None
    control_counts = [4, 6, 8, 10, 12, 14, 16, 18, 20]
    for control_count in control_counts:
        if control_count > BSPLINE_SURFACE_MAX_CONTROLS:
            break
        if control_count * control_count > len(parameters):
            break
        fitted = _fit_bspline_net(
            sample,
            parameters,
            control_count,
            origin,
            u_dir,
            v_dir,
            normal,
            u_min,
            v_min,
            u_span,
            v_span,
        )
        if fitted is None:
            continue
        params, maximum, rms_mm = fitted
        if maximum > tol_mm:
            continue
        same_sense = _bspline_same_sense(params, triangles)
        candidate = (params, maximum, rms_mm, same_sense)
        if maximum <= target:
            return candidate
        if fallback is None:
            fallback = candidate
    return fallback


def _projection_fold_count(
    points: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    normal: Point3,
) -> int:
    """Triangles whose winding flips when projected along ``normal``."""

    frame = _perp_basis(normal)
    if frame is None:
        return len(triangles)
    u_dir, v_dir = frame
    origin = _centroid(points)
    folded = 0
    for triangle in triangles:
        a, b, c = triangle
        ua = _dot(_sub(a, origin), u_dir)
        ub = _dot(_sub(b, origin), u_dir)
        uc = _dot(_sub(c, origin), u_dir)
        va = _dot(_sub(a, origin), v_dir)
        vb = _dot(_sub(b, origin), v_dir)
        vc = _dot(_sub(c, origin), v_dir)
        cross2 = (ub - ua) * (vc - va) - (uc - ua) * (vb - va)
        if cross2 < -BSPLINE_SURFACE_GRAPH_FLOOR:
            folded += 1
    return folded


def _cap_circumcenter(active: list[Point3]) -> Point3 | None:
    """Center of the smallest cap through one to three boundary normals."""

    if not active:
        return None
    if len(active) == 1:
        return active[0]
    if len(active) == 2:
        return _unit(_add(active[0], active[1]))
    first, second, third = active[0], active[1], active[2]
    center = _unit(_cross(_sub(first, second), _sub(first, third)))
    if center is None:
        return None
    total = _add(_add(first, second), third)
    if _dot(center, total) < 0.0:
        center = _scale(center, -1.0)
    return center


def _enclosing_cap_normal(
    triangles: list[tuple[Point3, Point3, Point3]],
) -> Point3 | None:
    """Chebyshev (max-min-dot) normal: the smallest cap around all normals.

    Boundary normals are added to an active set one at a time and the
    circumcenter of the set re-solved, the standard smallest-enclosing-cap
    iteration.  The result is only a candidate: callers still run the
    projected winding guard, so a set spanning more than a hemisphere is
    refused rather than forced.
    """

    normals = [normal for normal in _triangle_normals(triangles) if normal is not None]
    if not normals:
        return None
    axis = _unit(_centroid(normals))
    if axis is None:
        return None
    active: list[Point3] = []
    for _ in range(8):
        worst = min(normals, key=lambda item: _dot(item, axis))
        if active and _dot(worst, axis) >= min(
            _dot(item, axis) for item in active
        ) - 1e-12:
            break
        active.append(worst)
        candidate = _cap_circumcenter(active)
        if candidate is None:
            break
        axis = candidate
    return axis


def _unfolded_projection_normals(
    triangles: list[tuple[Point3, Point3, Point3]],
    reference: Point3,
) -> list[Point3]:
    """Mean-normal and Chebyshev-normal fallbacks, aligned to ``reference``.

    A candidate is kept only when it is *strictly* unfolded: every
    non-degenerate triangle faces the same side of it
    (``dot(triangle_normal, candidate) > 0``).  The winding floor used by
    the PCA graph is looser on purpose - it must not change existing fits -
    but a repair has no such history, and an edge-on sheet (a 220 degree
    blend) is not a graph even when no triangle crosses the floor.
    """

    candidates: list[Point3] = []
    accumulator = (0.0, 0.0, 0.0)
    for triangle in triangles:
        accumulator = _add(accumulator, _triangle_cross(triangle))
    mean_normal = _unit(accumulator)
    if mean_normal is not None:
        candidates.append(mean_normal)
    cap_normal = _enclosing_cap_normal(triangles)
    if cap_normal is not None:
        candidates.append(cap_normal)
    aligned: list[Point3] = []
    for candidate in candidates:
        if _dot(candidate, reference) < 0.0:
            candidate = _scale(candidate, -1.0)
        if any(abs(_dot(candidate, kept) - 1.0) <= 1e-12 for kept in aligned):
            continue
        if abs(_dot(candidate, reference) - 1.0) <= 1e-12:
            continue
        if _dot(candidate, reference) < BSPLINE_UNFOLD_MAX_TILT_COS:
            continue
        if not _strictly_unfolded(triangles, candidate):
            continue
        aligned.append(candidate)
    return aligned


def _strictly_unfolded(
    triangles: list[tuple[Point3, Point3, Point3]], normal: Point3
) -> bool:
    """Every non-degenerate triangle faces ``normal`` (no edge-on flip)."""

    for triangle in triangles:
        cross = _triangle_cross(triangle)
        if _norm(cross) <= 0.0:
            continue
        if _dot(cross, normal) <= 0.0:
            return False
    return True


def _fit_bspline_net(
    sample: list[tuple[float, float, float]],
    all_parameters: list[tuple[float, float, float]],
    control_count: int,
    origin: Point3,
    u_dir: Point3,
    v_dir: Point3,
    normal: Point3,
    u_min: float,
    v_min: float,
    u_span: float,
    v_span: float,
) -> tuple[dict[str, object], float, float] | None:
    if len(sample) < control_count * control_count:
        return None
    degree = 3
    knots, multiplicities = open_uniform_knots(control_count, degree)
    greville = greville_abscissae(knots, multiplicities, degree)
    control_u = [u_min + value * u_span for value in greville]
    control_v = [v_min + value * v_span for value in greville]
    size = control_count * control_count
    normal_matrix = [[0.0] * size for _ in range(size)]
    rhs = [0.0] * size
    z_shift = sum(value[2] for value in sample) / len(sample)
    for u, v, z in sample:
        u_start, u_values, _u = basis_row(
            knots, multiplicities, degree, u
        )
        v_start, v_values, _v = basis_row(
            knots, multiplicities, degree, v
        )
        entries: list[tuple[int, float]] = []
        for i, u_value in enumerate(u_values):
            if u_value == 0.0:
                continue
            for j, v_value in enumerate(v_values):
                if v_value == 0.0:
                    continue
                entries.append(
                    (
                        (u_start + i) * control_count + (v_start + j),
                        u_value * v_value,
                    )
                )
        height = z - z_shift
        for left, left_value in entries:
            rhs[left] += left_value * height
            for right, right_value in entries:
                normal_matrix[left][right] += left_value * right_value
    scale = max(
        (
            abs(normal_matrix[i][j])
            for i in range(size)
            for j in range(size)
        ),
        default=0.0,
    )
    if scale <= 0.0:
        return None
    for index in range(size):
        normal_matrix[index][index] += 1e-10 * scale
    solution = _solve_linear(normal_matrix, rhs)
    if solution is None:
        return None
    control_points: list[list[Point3]] = []
    for i in range(control_count):
        row: list[Point3] = []
        for j in range(control_count):
            z = solution[i * control_count + j] + z_shift
            row.append(
                _add(
                    _add(
                        origin,
                        _scale(u_dir, control_u[i]),
                    ),
                    _add(
                        _scale(v_dir, control_v[j]),
                        _scale(normal, z),
                    ),
                )
            )
        control_points.append(row)
    params: dict[str, object] = {
        "u_degree": degree,
        "v_degree": degree,
        "control_points": control_points,
        "u_multiplicities": list(multiplicities),
        "v_multiplicities": list(multiplicities),
        "u_knots": list(knots),
        "v_knots": list(knots),
        "frame": {
            "origin": origin,
            "normal": normal,
            "u_dir": u_dir,
            "v_dir": v_dir,
            "u_min": u_min,
            "v_min": v_min,
            "u_span": u_span,
            "v_span": v_span,
        },
    }
    residuals: list[float] = []
    for u, v, z in all_parameters:
        sample_point = surface_evaluate(params, u, v)
        derivative_u, derivative_v = surface_derivatives(params, u, v)
        unit_normal = _unit(_cross(derivative_u, derivative_v))
        if unit_normal is None:
            return None
        point = (
            origin[0]
            + u_dir[0] * (u_min + u * u_span)
            + v_dir[0] * (v_min + v * v_span)
            + normal[0] * z,
            origin[1]
            + u_dir[1] * (u_min + u * u_span)
            + v_dir[1] * (v_min + v * v_span)
            + normal[1] * z,
            origin[2]
            + u_dir[2] * (u_min + u * u_span)
            + v_dir[2] * (v_min + v * v_span)
            + normal[2] * z,
        )
        residuals.append(
            abs(_dot(_sub(point, sample_point), unit_normal))
        )
    maximum = _max_abs(residuals)
    rms_mm = _rms(residuals)
    return params, maximum, rms_mm


def _bspline_same_sense(
    params: dict[str, object],
    triangles: list[tuple[Point3, Point3, Point3]],
) -> bool:
    frame = params["frame"]
    if not isinstance(frame, dict):
        return True
    origin = _point(frame["origin"])
    u_dir = _point(frame["u_dir"])
    v_dir = _point(frame["v_dir"])
    u_span = float(frame["u_span"])
    v_span = float(frame["v_span"])
    u_min = float(frame["u_min"])
    v_min = float(frame["v_min"])

    def surface_normal(point: Point3) -> Point3 | None:
        u = (_dot(_sub(point, origin), u_dir) - u_min) / u_span
        v = (_dot(_sub(point, origin), v_dir) - v_min) / v_span
        derivative_u, derivative_v = surface_derivatives(params, u, v)
        return _unit(_cross(derivative_u, derivative_v))

    positive = 0.0
    negative = 0.0
    for triangle in triangles:
        a, b, c = triangle
        centroid = (
            (a[0] + b[0] + c[0]) / 3.0,
            (a[1] + b[1] + c[1]) / 3.0,
            (a[2] + b[2] + c[2]) / 3.0,
        )
        outward = surface_normal(centroid)
        if outward is None:
            continue
        cross = _cross(_sub(b, a), _sub(c, a))
        area = 0.5 * _norm(cross)
        if area == 0.0:
            continue
        sign = _dot(_scale(cross, 1.0 / (2.0 * area)), outward)
        if sign >= 0.0:
            positive += area
        else:
            negative += area
    return positive >= negative


def fit_bspline_surface_group(
    vertices: object,
    group: FaceGroup,
    *,
    tol_mm: float = TOL_MM,
    _plane: object = _UNSET,
    _revolution: object = _UNSET,
) -> FaceSurface | None:
    """Fit a smooth free-form face to ``B_SPLINE_SURFACE_WITH_KNOTS``.

    The patch must project injectively onto its PCA plane: a folded or
    multi-patch face is refused rather than approximated by a sheet that
    misses the mesh.  A single clamped bicubic tensor patch is grown from
    4x4 to :data:`BSPLINE_SURFACE_MAX_CONTROLS` poles until the maximum
    perpendicular deviation reaches half the fit tolerance.
    """

    triangles, refs = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    if len(points) < BSPLINE_SURFACE_MIN_POINTS:
        return None
    if _group_component_count(refs) != 1:
        return None
    plane = (
        fit_plane_group(vertices, group, tol_mm=tol_mm)
        if _plane is _UNSET
        else _plane
    )
    if plane is not None and plane.max_mm <= tol_mm:
        return None
    revolution = (
        fit_revolution_group(vertices, group, tol_mm=tol_mm)
        if _revolution is _UNSET
        else _revolution
    )
    if revolution is not None and revolution.max_mm <= tol_mm:
        return None
    fitted = _bspline_patch_params(points, triangles, tol_mm)
    if fitted is None:
        return None
    params, maximum, rms_mm, same_sense = fitted
    return _validated_surface(
        "B_SPLINE_SURFACE_WITH_KNOTS",
        params,
        same_sense=same_sense,
        provenance="fitted",
        rms_mm=rms_mm,
        max_mm=maximum,
    )


# --------------------------------------------------------------------------
# Decoded B-spline match
# --------------------------------------------------------------------------


class _DecodedView:
    """A decoded surface with its knot vectors and domains materialized once.

    ``DecodedBSplineSurface.u_knot_vector`` rebuilds the tuple from the
    distinct knots and multiplicities on every access, and
    ``_decoded_evaluate`` reads it on every evaluation.  The view exposes
    the same read-only fields with those tuples computed once, so the
    shipped evaluator receives byte-identical knot vectors (its arithmetic
    is untouched) without paying the rebuild in every projection step.
    """

    __slots__ = (
        "u_degree",
        "v_degree",
        "control_points",
        "u_knots",
        "v_knots",
        "u_multiplicities",
        "v_multiplicities",
        "u_knot_vector",
        "v_knot_vector",
        "u_domain",
        "v_domain",
        "weights",
        "bbox",
        "source_family",
        "source_offset",
        "_source_id",
    )

    def __init__(self, decoded) -> None:
        self.u_degree = int(decoded.u_degree)
        self.v_degree = int(decoded.v_degree)
        self.control_points = decoded.control_points
        self.u_knots = decoded.u_knots
        self.v_knots = decoded.v_knots
        self.u_multiplicities = decoded.u_multiplicities
        self.v_multiplicities = decoded.v_multiplicities
        self.u_knot_vector = decoded.u_knot_vector
        self.v_knot_vector = decoded.v_knot_vector
        self.u_domain = decoded.u_domain
        self.v_domain = decoded.v_domain
        self.weights = decoded.weights
        self.bbox = decoded.bbox
        self.source_family = decoded.source_family
        self.source_offset = int(decoded.source_offset)
        self._source_id = id(decoded)


def _decoded_evaluate(decoded, u: float, v: float) -> Point3:
    return _evaluate_surface(
        decoded.control_points,
        decoded.u_knot_vector,
        decoded.v_knot_vector,
        u,
        v,
        decoded.u_degree,
        decoded.v_degree,
        decoded.weights,
    )


def _local_basis(
    t: float, knots: tuple[float, ...], degree: int, count: int
) -> list[tuple[int, float]]:
    """The ``degree + 1`` nonzero Cox-de Boor basis values at ``t``.

    This is the search-only evaluation backend of the decoded matcher: the
    shipped ``geometry.surface.basis_values`` builds the full ``count``
    length row, while the local span form touches only the surviving
    support.  It is the same recurrence; every accepted candidate is
    re-verified with the shipped evaluator, so this function only decides
    where to look, never whether a group passes.
    """

    if (
        not knots
        or count <= 0
        or degree < 0
        or count <= degree
        or len(knots) < count + degree + 1
    ):
        return []
    span = find_span(count, degree, t, knots)
    start, values = basis(span, t, degree, knots)
    return [
        (start + index, value)
        for index, value in enumerate(values)
        if value != 0.0 and 0 <= start + index < count
    ]


def _dense_evaluate(decoded, u: float, v: float) -> Point3:
    """Local-support evaluator used only to find dense-retry seed basins.

    The accumulation order matches the shipped ``evaluate`` (u index outer,
    v index inner, zero basis skipped), so the returned point is the same
    value up to the last bits; acceptance is re-checked with
    :func:`_decoded_evaluate`.
    """

    nonzero_u = _local_basis(
        u, decoded.u_knot_vector, decoded.u_degree, len(decoded.control_points)
    )
    nonzero_v = _local_basis(
        v, decoded.v_knot_vector, decoded.v_degree, len(decoded.control_points[0])
    )
    poles = decoded.control_points
    weights = decoded.weights
    if weights is None:
        out = [0.0, 0.0, 0.0]
        for i, wi in nonzero_u:
            row = poles[i]
            for j, wj in nonzero_v:
                weight = wi * wj
                if weight == 0.0:
                    continue
                point = row[j]
                out[0] += weight * point[0]
                out[1] += weight * point[1]
                out[2] += weight * point[2]
        return (out[0], out[1], out[2])
    out = [0.0, 0.0, 0.0]
    total = 0.0
    for i, wi in nonzero_u:
        row = poles[i]
        weight_row = weights[i]
        for j, wj in nonzero_v:
            weight = wi * wj
            if weight == 0.0:
                continue
            value = weight * weight_row[j]
            point = row[j]
            out[0] += value * point[0]
            out[1] += value * point[1]
            out[2] += value * point[2]
            total += value
    if total == 0.0:
        raise ZeroDivisionError("rational surface weight sum vanished")
    return (out[0] / total, out[1] / total, out[2] / total)


_DECODED_EVALUATE = _decoded_evaluate
_DENSE_EVALUATE = _dense_evaluate
_BSPLINE_FIELDS = (
    "u_degree", "v_degree", "control_points", "weights",
    "u_multiplicities", "v_multiplicities", "u_knots", "v_knots",
)
#: Cached domain scan grids, keyed by grid size, evaluator, domains, and field
#: identities. Strong references to fields prevent id reuse while cached.
_bspline_grid_cache: dict[
    tuple[object, ...],
    tuple[tuple, tuple[tuple[float, float, Point3], ...]],
] = {}
_BSPLINE_GRID_CACHE_SIZE = 256


def _bspline_bbox_hit(points: list[Point3], bbox, tol_mm: float) -> bool:
    slack = BSPLINE_BBOX_SLACK * tol_mm
    low = (bbox[0] - slack, bbox[2] - slack, bbox[4] - slack)
    high = (bbox[1] + slack, bbox[3] + slack, bbox[5] + slack)
    for point in points:
        for i in range(3):
            if point[i] < low[i] or point[i] > high[i]:
                return False
    return True


def _grid_samples(
    decoded, coarse_grid: int, evaluate
) -> tuple[tuple[float, float, Point3], ...]:
    """``(u, v, point)`` of the domain scan, in scan order.

    The scan does not depend on the vertex, so one tuple serves every vertex
    that is projected on the surface.
    """

    u_domain = decoded.u_domain
    v_domain = decoded.v_domain
    builtin = evaluate is _DENSE_EVALUATE or evaluate is _DECODED_EVALUATE
    cacheable = (
        builtin and isinstance(u_domain, tuple) and isinstance(v_domain, tuple)
    )
    fields: tuple | None = None
    key: tuple[object, ...] | None = None
    if cacheable:
        try:
            fields = tuple(getattr(decoded, name) for name in _BSPLINE_FIELDS)
            key = (coarse_grid, id(evaluate), u_domain, v_domain, *map(id, fields))
            known = _bspline_grid_cache.get(key)
        except (AttributeError, TypeError):
            cacheable = False
            known = None
        if known is not None:
            return known[1]

    u0, u1 = u_domain
    v0, v1 = v_domain
    span_u = max(u1 - u0, 1e-30)
    span_v = max(v1 - v0, 1e-30)
    samples_list: list[tuple[float, float, Point3]] = []
    if evaluate is _DENSE_EVALUATE and coarse_grid > 0:
        u_values = [u0 + span_u * i / (coarse_grid - 1) for i in range(coarse_grid)]
        v_values = [v0 + span_v * j / (coarse_grid - 1) for j in range(coarse_grid)]
        poles = decoded.control_points
        weights = decoded.weights
        u_knots = decoded.u_knot_vector
        v_knots = decoded.v_knot_vector
        u_degree = decoded.u_degree
        v_degree = decoded.v_degree
        u_bases = [_local_basis(u, u_knots, u_degree, len(poles)) for u in u_values]
        v_bases = [
            _local_basis(v, v_knots, v_degree, len(poles[0])) for v in v_values
        ]
        if weights is None:
            for u, nonzero_u in zip(u_values, u_bases):
                for v, nonzero_v in zip(v_values, v_bases):
                    out0 = 0.0
                    out1 = 0.0
                    out2 = 0.0
                    for i, wi in nonzero_u:
                        row = poles[i]
                        for j, wj in nonzero_v:
                            weight = wi * wj
                            if weight == 0.0:
                                continue
                            point = row[j]
                            out0 += weight * point[0]
                            out1 += weight * point[1]
                            out2 += weight * point[2]
                    samples_list.append((u, v, (out0, out1, out2)))
        else:
            for u, nonzero_u in zip(u_values, u_bases):
                for v, nonzero_v in zip(v_values, v_bases):
                    out0 = 0.0
                    out1 = 0.0
                    out2 = 0.0
                    total = 0.0
                    for i, wi in nonzero_u:
                        row = poles[i]
                        weight_row = weights[i]
                        for j, wj in nonzero_v:
                            weight = wi * wj
                            if weight == 0.0:
                                continue
                            value = weight * weight_row[j]
                            point = row[j]
                            out0 += value * point[0]
                            out1 += value * point[1]
                            out2 += value * point[2]
                            total += value
                    if total == 0.0:
                        raise ZeroDivisionError("rational surface weight sum vanished")
                    samples_list.append(
                        (u, v, (out0 / total, out1 / total, out2 / total))
                    )
    else:
        for i in range(coarse_grid):
            u = u0 + span_u * i / (coarse_grid - 1)
            for j in range(coarse_grid):
                v = v0 + span_v * j / (coarse_grid - 1)
                samples_list.append((u, v, evaluate(decoded, u, v)))

    samples = tuple(samples_list)
    if (
        cacheable
        and key is not None
        and fields is not None
        and is_frozen(fields)
        and is_frozen(u_domain)
        and is_frozen(v_domain)
    ):
        if len(_bspline_grid_cache) >= _BSPLINE_GRID_CACHE_SIZE:
            _bspline_grid_cache.clear()
        _bspline_grid_cache[key] = (fields, samples)
    return samples


def _bspline_project(
    decoded,
    point: Point3,
    u_domain: tuple[float, float],
    v_domain: tuple[float, float],
    *,
    coarse_grid: int = BSPLINE_COARSE_GRID,
    max_iterations: int = BSPLINE_MAX_ITERATIONS,
    evaluate=_decoded_evaluate,
    samples: tuple[tuple[float, float, Point3], ...]
    | list[tuple[float, float, Point3]]
    | None = None,
) -> tuple[float, float, float]:
    """Nearest ``(u, v)`` on one decoded surface for one vertex.

    A ``coarse_grid`` x ``coarse_grid`` domain scan (8x8 in production)
    seeds damped Gauss-Newton steps on the Euclidean point-to-surface
    distance; partials are central finite differences in parameter space
    and every update is clamped to the knot domain.  The dense retry
    passes 24/48 with the local-support evaluator; every other caller
    keeps the shipped defaults.  ``samples`` is the scan of the same grid
    from :func:`_grid_samples`, when the caller already has it.
    """

    u0, u1 = u_domain
    v0, v1 = v_domain
    span_u = max(u1 - u0, 1e-30)
    span_v = max(v1 - v0, 1e-30)

    best_u = u0
    best_v = v0
    best = math.inf
    if samples is None:
        samples = _grid_samples(decoded, coarse_grid, evaluate)
    px, py, pz = point
    sqrt = math.sqrt
    for u, v, (x, y, z) in samples:
        dx = x - px
        dy = y - py
        dz = z - pz
        distance = sqrt(dx * dx + dy * dy + dz * dz)
        if distance < best:
            best = distance
            best_u = u
            best_v = v

    step_u = BSPLINE_GRADIENT_STEP * span_u
    step_v = BSPLINE_GRADIENT_STEP * span_v
    damping = BSPLINE_DAMPING
    for _ in range(max_iterations):
        surface = evaluate(decoded, best_u, best_v)
        residual = _sub(surface, point)
        distance = _norm(residual)
        if distance <= 1e-13:
            break
        u_high = min(u1, best_u + step_u)
        u_low = max(u0, best_u - step_u)
        v_high = min(v1, best_v + step_v)
        v_low = max(v0, best_v - step_v)
        du = u_high - u_low
        dv = v_high - v_low
        if du <= 0.0 or dv <= 0.0:
            break
        derivative_u = _scale(
            _sub(
                evaluate(decoded, u_high, best_v),
                evaluate(decoded, u_low, best_v),
            ),
            1.0 / du,
        )
        derivative_v = _scale(
            _sub(
                evaluate(decoded, best_u, v_high),
                evaluate(decoded, best_u, v_low),
            ),
            1.0 / dv,
        )
        a = _dot(derivative_u, derivative_u)
        b = _dot(derivative_u, derivative_v)
        c = _dot(derivative_v, derivative_v)
        gu = _dot(derivative_u, residual)
        gv = _dot(derivative_v, residual)
        accepted = False
        for _attempt in range(8):
            system = [
                [a + damping * (a + 1e-15), b],
                [b, c + damping * (c + 1e-15)],
            ]
            delta = _solve_linear(system, [-gu, -gv])
            if delta is None:
                damping = min(LM_MAX_DAMPING, damping * 10.0)
                continue
            trial_u = min(u1, max(u0, best_u + delta[0]))
            trial_v = min(v1, max(v0, best_v + delta[1]))
            trial_distance = _norm(
                _sub(evaluate(decoded, trial_u, trial_v), point)
            )
            if trial_distance < distance:
                best_u, best_v, best = trial_u, trial_v, trial_distance
                damping = max(LM_MIN_DAMPING, damping * 0.1)
                accepted = True
                break
            damping = min(LM_MAX_DAMPING, damping * 10.0)
        if not accepted:
            break
    return best, best_u, best_v


def _project_decoded_points(
    decoded,
    points: list[Point3],
    *,
    coarse_grid: int,
    max_iterations: int,
    evaluate,
    reject=None,
    second_look=None,
    samples: tuple[tuple[float, float, Point3], ...]
    | list[tuple[float, float, Point3]]
    | None = None,
) -> tuple[list[float], dict[Point3, tuple[float, float]]] | None:
    """Project every point on one decoded surface; ``None`` on non-finite.

    ``second_look(point, distance)`` may give a better ``(u, v, distance)``.

    ``reject(point, distance, u, v)`` ends the walk with ``None`` at the first
    vertex for which it is true: one vertex off the surface already refuses it.
    """

    u_domain = decoded.u_domain
    v_domain = decoded.v_domain
    if samples is None:
        samples = _grid_samples(decoded, coarse_grid, evaluate)
    distances: list[float] = []
    positions: dict[Point3, tuple[float, float]] = {}
    for point in points:
        distance, u, v = _bspline_project(
            decoded,
            point,
            u_domain,
            v_domain,
            coarse_grid=coarse_grid,
            max_iterations=max_iterations,
            evaluate=evaluate,
            samples=samples,
        )
        if not math.isfinite(distance):
            return None
        if second_look is not None:
            u, v, distance = second_look(point, distance) or (u, v, distance)
        if reject is not None and reject(point, distance, u, v):
            return None
        distances.append(distance)
        positions[point] = (u, v)
    return distances, positions


def _dense_decoded_match(
    decoded,
    points: list[Point3],
    tol_mm: float,
) -> tuple[float, float, dict[Point3, tuple[float, float]]] | None:
    """One 24x24/48 dense retry, re-verified with the shipped evaluator.

    A deterministic representative subset is projected first; a rejected
    subset is a lower bound and ends the attempt, so only a plausible
    surface pays for the full re-projection.  The returned residuals are
    computed with :func:`_decoded_evaluate` at the found parameters: the
    local-support evaluator is only a search backend.
    """

    def too_far(_point: Point3, distance: float, _u: float, _v: float) -> bool:
        return distance > tol_mm

    params = _bspline_params(decoded)

    def from_each_span(point: Point3, distance: float):
        # On a tube that turns by more than half, the scan can end on the
        # wrong side.  One seed per knot span does not (N-476).
        if distance <= tol_mm:
            return None
        u, v, _on_surface, found = surface_nearest(
            params, point, span_seeds=True, descend=True
        )
        return (u, v, found) if found < distance else None

    subset = (
        points
        if len(points) <= BSPLINE_DENSE_SUBSET_POINTS
        else _representative_subset(points, BSPLINE_DENSE_SUBSET_POINTS)
    )
    samples = _grid_samples(decoded, BSPLINE_DENSE_GRID, _dense_evaluate)
    probe = _project_decoded_points(
        decoded,
        subset,
        coarse_grid=BSPLINE_DENSE_GRID,
        max_iterations=BSPLINE_DENSE_MAX_ITERATIONS,
        evaluate=_dense_evaluate,
        reject=too_far,
        second_look=from_each_span,
        samples=samples,
    )
    if probe is None:
        return None
    _, probe_positions = probe
    if len(subset) == len(points):
        positions = probe_positions
    else:
        remaining = [point for point in points if point not in probe_positions]
        rest = _project_decoded_points(
            decoded,
            remaining,
            coarse_grid=BSPLINE_DENSE_GRID,
            max_iterations=BSPLINE_DENSE_MAX_ITERATIONS,
            evaluate=_dense_evaluate,
            reject=too_far,
            second_look=from_each_span,
            samples=samples,
        )
        if rest is None:
            return None
        _, rest_positions = rest
        positions = {
            point: (
                probe_positions[point]
                if point in probe_positions
                else rest_positions[point]
            )
            for point in points
        }
    verified = _verify_decoded_positions(decoded, positions, tol_mm)
    if verified is None:
        return None
    max_mm, rms_mm = verified
    return max_mm, rms_mm, positions


def _fast_reject_decoded_match(
    decoded,
    points: list[Point3],
    tol_mm: float,
    *,
    first_bad_point: Point3 | None = None,
) -> bool:
    """Deterministic fast-reject check before running dense 24x24 projection.

    Probes a small deterministic vertex sample (starting with any vertex that
    already failed the coarse pass) via :func:`surface_nearest` with per-span
    seeds.  Returns ``True`` as soon as one sample vertex is farther than
    ``tol_mm`` from the surface, skipping the expensive 24x24 dense scan on
    non-matching patches while preserving multi-turn spring matches.
    """

    sample = (
        points
        if len(points) <= BSPLINE_FAST_REJECT_POINTS
        else _representative_subset(points, BSPLINE_FAST_REJECT_POINTS)
    )
    if first_bad_point is not None:
        probe_points = [first_bad_point, *(p for p in sample if p != first_bad_point)]
    else:
        probe_points = sample
    params = _bspline_params(decoded)
    for point in probe_points:
        _u, _v, _on_surface, distance = surface_nearest(
            params, point, span_seeds=True, descend=True
        )
        if not math.isfinite(distance) or distance > tol_mm:
            return True
    return False


def _cached_dense_decoded_match(
    view: _DecodedView,
    points: list[Point3],
    tol_mm: float,
    *,
    match_cache: DecodedSurfaceCache | None = None,
    group_key: object | None = None,
    surface_id: int | None = None,
    first_bad_point: Point3 | None = None,
) -> tuple[float, float, dict[Point3, tuple[float, float]]] | None:
    """Fast-reject and cache :func:`_dense_decoded_match` per ``(group_key, surface_id)``."""

    cache_key = (
        (group_key, surface_id)
        if match_cache is not None and group_key is not None and surface_id is not None
        else None
    )
    if cache_key is not None and cache_key in match_cache.dense_cache:
        return match_cache.dense_cache[cache_key]
    if cache_key is not None and cache_key in match_cache.fast_reject_cache:
        if match_cache.fast_reject_cache[cache_key]:
            match_cache.dense_cache[cache_key] = None
            return None
    else:
        rejected = _fast_reject_decoded_match(
            view, points, tol_mm, first_bad_point=first_bad_point
        )
        if cache_key is not None:
            match_cache.fast_reject_cache[cache_key] = rejected
        if rejected:
            if cache_key is not None:
                match_cache.dense_cache[cache_key] = None
            return None
    result = _dense_decoded_match(view, points, tol_mm)
    if cache_key is not None:
        match_cache.dense_cache[cache_key] = result
    return result


def _dense_decoded_retry(
    rejected: list[tuple[float, _DecodedView]],
    points: list[Point3],
    tol_mm: float,
    budget: list[int] | None,
) -> tuple[float, float, _DecodedView, dict[Point3, tuple[float, float]]] | None:
    """Bounded dense retry over the best coarse-rejected surfaces.

    ``rejected`` holds ``(coarse_max_mm, view)`` for every bbox-hit
    surface whose coarse projection was finite but above ``tol_mm``.  The
    retry keeps the same gate: it can only turn a refusal into a match,
    never replace an accepted surface.  Above
    :data:`BSPLINE_DENSE_RETRY_MAX_POINTS`, or once ``budget`` (a shared
    one-slot list, per fit entry-point call) is spent, it returns
    ``None``.
    """

    if len(points) > BSPLINE_DENSE_RETRY_MAX_POINTS:
        return None
    if BSPLINE_DENSE_RETRY_SURFACES <= 0:
        return None
    best = None
    for _coarse_max, view in sorted(rejected, key=lambda item: item[0])[
        :BSPLINE_DENSE_RETRY_SURFACES
    ]:
        if budget is not None:
            if budget[0] <= 0:
                break
            budget[0] -= 1
        match = _dense_decoded_match(view, points, tol_mm)
        if match is None:
            continue
        if best is None or match[0] < best[0]:
            best = (match[0], match[1], view, match[2])
    return best


#: Params of the last stored patches, by the identity of their fields. The fields
#: are kept, so that no other object gets their ids.
_bspline_params_cache: dict[tuple[int, ...], tuple[tuple, dict[str, object]]] = {}
_BSPLINE_PARAMS_CACHE_SIZE = 256


def _bspline_params(decoded) -> dict[str, object]:
    """STEP params of a stored patch: a new dict, with the same fields each time.

    A patch can match thousands of faces, and what comes after knows a net that
    it has seen by its identity.
    """
    fields = tuple(getattr(decoded, name) for name in _BSPLINE_FIELDS)
    key = tuple(map(id, fields))
    known = _bspline_params_cache.get(key)
    if known is None:
        known = fields, _new_bspline_params(decoded)
        if is_frozen(fields):
            if len(_bspline_params_cache) >= _BSPLINE_PARAMS_CACHE_SIZE:
                _bspline_params_cache.clear()
            _bspline_params_cache[key] = known
    return dict(known[1])


def _new_bspline_params(decoded) -> dict[str, object]:
    control_points = tuple(
        tuple((float(p[0]), float(p[1]), float(p[2])) for p in row)
        for row in decoded.control_points
    )
    params: dict[str, object] = {
        "u_degree": int(decoded.u_degree),
        "v_degree": int(decoded.v_degree),
        "control_points": control_points,
        "u_multiplicities": tuple(int(v) for v in decoded.u_multiplicities),
        "v_multiplicities": tuple(int(v) for v in decoded.v_multiplicities),
        "u_knots": tuple(float(v) for v in decoded.u_knots),
        "v_knots": tuple(float(v) for v in decoded.v_knots),
    }
    if decoded.weights is not None:
        params["weights"] = tuple(
            tuple(float(v) for v in row) for row in decoded.weights
        )
    return params


def _verify_decoded_positions(
    decoded,
    positions: dict[Point3, tuple[float, float]],
    tol_mm: float,
) -> tuple[float, float] | None:
    """Shipped-evaluator acceptance of a searched ``(u, v)`` per vertex.

    The local-support evaluator is only a search backend; every accepted
    decoded match is measured here with the shipped
    :func:`_decoded_evaluate` at the found parameters and must still pass
    the unchanged ``tol_mm`` gate.
    """

    distances = [
        _norm(_sub(_decoded_evaluate(decoded, u, v), point))
        for point, (u, v) in positions.items()
    ]
    max_mm = _max_abs(distances)
    if max_mm > tol_mm:
        return None
    return max_mm, _rms(distances)


#: Upper bound (mm) for classifying a rejected decoded B-spline match as a
#: chord-sag / near-miss diagnostic (covering the 2.9 to 11 um CAASDD and
#: RunCam band without relaxing the 1 um Rule 3 acceptance gate).
NEAR_MISS_MAX_MM = 2e-2


@dataclasses.dataclass(frozen=True)
class DecodedMatchDiagnostic:
    """Diagnostic record distinguishing projection misses from true near-misses.

    Never relaxes the 1 um Rule 3 acceptance gate: a ``"near_miss"`` record is
    logged while :func:`match_decoded_bspline_group` still returns ``None``.
    """

    classification: str
    coarse_max_mm: float | None
    dense_max_mm: float | None
    dense_rms_mm: float | None
    tol_mm: float
    max_edge_mm: float
    estimated_chord_sag_mm: float | None
    candidate_count: int


def _group_max_edge_mm(triangles: list[tuple[Point3, Point3, Point3]]) -> float:
    worst = 0.0
    for a, b, c in triangles:
        worst = max(
            worst,
            _norm(_sub(b, a)),
            _norm(_sub(c, b)),
            _norm(_sub(a, c)),
        )
    return worst


def _measure_near_miss_diagnostic(
    view: _DecodedView,
    coarse_max_mm: float | None,
    points: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    tol_mm: float,
    candidate_count: int,
) -> DecodedMatchDiagnostic:
    """Measure dense vertex residual and edge-midpoint chord sag on ``view``."""
    params = _bspline_params(view)
    sample_points = (
        points
        if len(points) <= BSPLINE_DENSE_RETRY_MAX_POINTS
        else _representative_subset(points, BSPLINE_DENSE_RETRY_MAX_POINTS)
    )
    distances: list[float] = []
    for point in sample_points:
        u, v, _on, _dist = surface_nearest(
            params, point, span_seeds=True, descend=True
        )
        exact_dist = _norm(_sub(_decoded_evaluate(view, u, v), point))
        if not math.isfinite(exact_dist):
            return DecodedMatchDiagnostic(
                classification="far_miss",
                coarse_max_mm=coarse_max_mm,
                dense_max_mm=None,
                dense_rms_mm=None,
                tol_mm=tol_mm,
                max_edge_mm=_group_max_edge_mm(triangles),
                estimated_chord_sag_mm=None,
                candidate_count=candidate_count,
            )
        distances.append(exact_dist)
    dense_max = _max_abs(distances)
    dense_rms = _rms(distances)
    max_edge = _group_max_edge_mm(triangles)
    # Sample up to 24 unique edge midpoints to estimate chord sag against the
    # decoded surface without altering the Rule 3 vertex gate.
    midpoints: list[Point3] = []
    seen_edges: set[tuple[Point3, Point3]] = set()
    for a, b, c in triangles:
        for p, q in ((a, b), (b, c), (c, a)):
            key = (p, q) if p <= q else (q, p)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            midpoints.append(
                (0.5 * (p[0] + q[0]), 0.5 * (p[1] + q[1]), 0.5 * (p[2] + q[2]))
            )
            if len(midpoints) >= 24:
                break
        if len(midpoints) >= 24:
            break
    sag_max: float | None = None
    if midpoints:
        sag_values = []
        for mid in midpoints:
            u, v, _on, _dist = surface_nearest(
                params, mid, span_seeds=True, descend=True
            )
            sag = _norm(_sub(_decoded_evaluate(view, u, v), mid))
            if math.isfinite(sag):
                sag_values.append(sag)
        if sag_values:
            sag_max = _max_abs(sag_values)
    classification = (
        "near_miss" if tol_mm < dense_max <= NEAR_MISS_MAX_MM else "far_miss"
    )
    return DecodedMatchDiagnostic(
        classification=classification,
        coarse_max_mm=coarse_max_mm,
        dense_max_mm=dense_max,
        dense_rms_mm=dense_rms,
        tol_mm=tol_mm,
        max_edge_mm=max_edge,
        estimated_chord_sag_mm=sag_max,
        candidate_count=candidate_count,
    )


def _decoded_bspline_same_sense(
    decoded,
    triangles: list[tuple[Point3, Point3, Point3]],
    positions: dict[Point3, tuple[float, float]],
) -> bool:
    """Compare ``S_u x S_v`` against triangle winding at projected vertices."""

    score = 0.0
    step_u = BSPLINE_GRADIENT_STEP * (decoded.u_domain[1] - decoded.u_domain[0])
    step_v = BSPLINE_GRADIENT_STEP * (decoded.v_domain[1] - decoded.v_domain[0])
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        if _norm(cross) <= 0.0:
            continue
        uv = positions.get(triangle[0])
        if uv is None:
            continue
        u, v = uv
        if step_u <= 0.0 or step_v <= 0.0:
            continue
        su = _sub(
            _decoded_evaluate(decoded, min(decoded.u_domain[1], u + step_u), v),
            _decoded_evaluate(decoded, max(decoded.u_domain[0], u - step_u), v),
        )
        sv = _sub(
            _decoded_evaluate(decoded, u, min(decoded.v_domain[1], v + step_v)),
            _decoded_evaluate(decoded, u, max(decoded.v_domain[0], v - step_v)),
        )
        normal = _unit(_cross(su, sv))
        if normal is None:
            continue
        score += _dot(cross, normal)
    return score >= 0.0


def _coarse_decoded_eval(
    view: _DecodedView,
    points: list[Point3],
    tol_mm: float,
    *,
    early_reject: bool,
    match_cache: DecodedSurfaceCache | None = None,
    group_key: object | None = None,
    surface_id: int | None = None,
) -> tuple[str, object]:
    """Run or reuse the coarse 8x8 projection of ``points`` onto ``view``."""

    cache_key = (
        (group_key, surface_id)
        if match_cache is not None and group_key is not None and surface_id is not None
        else None
    )
    if cache_key is not None:
        cached = match_cache.coarse_cache.get(cache_key)
        if cached is not None:
            status, payload = cached
            if status in ("match", "nonfinite"):
                return cached
            if status == "rejected":
                return ("dropped", None) if early_reject else cached
            if status == "dropped" and early_reject:
                return cached

    bad_point: list[Point3 | None] = [None]

    def off_surface(
        point: Point3, distance: float, u: float, v: float, view=view
    ) -> bool:
        # Same test as _verify_decoded_positions, on one vertex.
        if distance > tol_mm and (
            _norm(_sub(_decoded_evaluate(view, u, v), point)) > tol_mm
        ):
            bad_point[0] = point
            return True
        return False

    projected = _project_decoded_points(
        view,
        points,
        coarse_grid=BSPLINE_COARSE_GRID,
        max_iterations=BSPLINE_MAX_ITERATIONS,
        evaluate=_dense_evaluate,
        reject=off_surface if early_reject else None,
    )
    if projected is None:
        result: tuple[str, object] = (
            ("dropped", bad_point[0]) if early_reject else ("nonfinite", None)
        )
        if cache_key is not None:
            if not early_reject or cache_key not in match_cache.coarse_cache:
                match_cache.coarse_cache[cache_key] = result
        return result
    distances, positions = projected
    max_mm = _max_abs(distances)
    verified = _verify_decoded_positions(view, positions, tol_mm)
    if verified is None:
        result = ("rejected", max_mm)
        if cache_key is not None:
            match_cache.coarse_cache[cache_key] = result
        return ("dropped", None) if early_reject else result
    max_mm, rms_mm = verified
    result = ("match", (max_mm, rms_mm, positions))
    if cache_key is not None:
        match_cache.coarse_cache[cache_key] = result
    return result


def match_decoded_bspline_group(
    vertices: object,
    group: FaceGroup,
    decoded_surfaces: object,
    *,
    tol_mm: float = TOL_MM,
    dense_budget: list[int] | None = None,
    match_cache: DecodedSurfaceCache | None = None,
    diagnostics: list[DecodedMatchDiagnostic] | None = None,
) -> FaceSurface | None:
    """Match one face group against the decoded exact B-spline surfaces.

    Surfaces whose control-point bbox does not contain every group vertex
    (expanded by ``5 * tol_mm``) are skipped up front via an AABB spatial
    index; each survivor is projected vertex by vertex with an 8x8/12 scan
    over a local-support evaluator, and every candidate is re-measured with
    the shipped evaluator at the found parameters before it can be accepted.
    The best surface that reproduces every unique vertex inside ``tol_mm`` is
    returned with ``provenance="decoded"`` and ``same_sense`` from
    ``S_u x S_v`` against the triangle winding.

    When the coarse scan rejects every survivor, a bounded dense retry
    (:data:`BSPLINE_DENSE_GRID` seeds, :data:`BSPLINE_DENSE_MAX_ITERATIONS`
    steps) runs over the best rejected candidates; it uses the same gate
    and the same shipped-evaluator verification.  ``dense_budget`` is a
    shared one-slot list so one fit entry-point call spends at most
    :data:`BSPLINE_DENSE_RETRY_BUDGET` retried surfaces across its groups;
    ``None`` bounds a single call by the per-group constants.

    When ``diagnostics`` is provided, one :class:`DecodedMatchDiagnostic`
    is appended classifying the outcome as ``"matched"``,
    ``"projection_miss_recovered"``, ``"near_miss"``, ``"far_miss"``, or
    ``"no_candidate"`` with chord-aware residual diagnostics, without
    relaxing the ``tol_mm`` acceptance gate.
    """

    triangles, _refs = _group_triangles(vertices, group)
    points = _unique_points(triangles)
    if len(points) < 4:
        return None
    cache = (
        match_cache
        if match_cache is not None
        else DecodedSurfaceCache(tuple(decoded_surfaces), tol_mm)  # type: ignore[arg-type]
    )
    cache.keep_group(group)
    group_key = (id(vertices), id(group))
    best: tuple[float, float, object, dict[Point3, tuple[float, float]]] | None = None
    rejected: list[tuple[float, _DecodedView]] = []
    dropped: list[tuple[_DecodedView, int, Point3 | None]] = []
    candidate_count = 0
    # Only the dense retry reads how far a rejected surface is.  Without it, a
    # surface is dropped at its first vertex out of tolerance.
    dense_retry = len(points) <= BSPLINE_DENSE_RETRY_MAX_POINTS and (
        dense_budget is None or dense_budget[0] > 0
    )
    slack = BSPLINE_BBOX_SLACK * tol_mm
    for decoded in cache.candidates(points, slack):
        view = cache.get_view(decoded, _DecodedView)
        if view is None:
            continue
        candidate_count += 1
        surface_id = id(decoded)
        early_reject = not (dense_retry and best is None)
        status, payload = _coarse_decoded_eval(
            view,
            points,
            tol_mm,
            early_reject=early_reject,
            match_cache=cache,
            group_key=group_key,
            surface_id=surface_id,
        )
        if status == "dropped":
            dropped.append((view, surface_id, payload))  # type: ignore[arg-type]
            continue
        if status == "nonfinite":
            dropped.append((view, surface_id, None))
            continue
        if status == "rejected":
            rejected.append((float(payload), view))  # type: ignore[arg-type]
            continue
        max_mm, rms_mm, positions = payload  # type: ignore[misc]
        if best is None or max_mm < best[0]:
            best = (max_mm, rms_mm, view, positions)
    recovered_by_dense = False
    best_coarse_mm = min((item[0] for item in rejected), default=None)
    if best is None and rejected:
        best = _dense_decoded_retry(rejected, points, tol_mm, dense_budget)
        if best is not None:
            recovered_by_dense = True
            cache.dense_cache[(group_key, best[2]._source_id)] = (
                best[0],
                best[1],
                best[3],
            )
    if best is None and len(points) > BSPLINE_DENSE_RETRY_MAX_POINTS:
        # The coarse scan can end on the wrong turn of a spring.  A surface
        # that is not the one of the face goes out at the fast-reject sample
        # before the 24x24 dense scan runs.
        for view, surface_id, first_bad_point in dropped:
            match = _cached_dense_decoded_match(
                view,
                points,
                tol_mm,
                match_cache=cache,
                group_key=group_key,
                surface_id=surface_id,
                first_bad_point=first_bad_point,
            )
            if match is not None:
                best = (match[0], match[1], view, match[2])
                recovered_by_dense = True
                break
    if best is None:
        if diagnostics is not None:
            if rejected:
                coarse_mm, best_view = min(rejected, key=lambda item: item[0])
                diagnostics.append(
                    _measure_near_miss_diagnostic(
                        best_view,
                        coarse_mm,
                        points,
                        triangles,
                        tol_mm,
                        candidate_count,
                    )
                )
            elif dropped:
                diagnostics.append(
                    _measure_near_miss_diagnostic(
                        dropped[0][0],
                        None,
                        points,
                        triangles,
                        tol_mm,
                        candidate_count,
                    )
                )
            else:
                diagnostics.append(
                    DecodedMatchDiagnostic(
                        classification="no_candidate",
                        coarse_max_mm=None,
                        dense_max_mm=None,
                        dense_rms_mm=None,
                        tol_mm=tol_mm,
                        max_edge_mm=_group_max_edge_mm(triangles),
                        estimated_chord_sag_mm=None,
                        candidate_count=0,
                    )
                )
        return None
    max_mm, rms_mm, decoded, positions = best
    if diagnostics is not None:
        diagnostics.append(
            DecodedMatchDiagnostic(
                classification=(
                    "projection_miss_recovered" if recovered_by_dense else "matched"
                ),
                coarse_max_mm=best_coarse_mm if recovered_by_dense else max_mm,
                dense_max_mm=max_mm,
                dense_rms_mm=rms_mm,
                tol_mm=tol_mm,
                max_edge_mm=_group_max_edge_mm(triangles),
                estimated_chord_sag_mm=None,
                candidate_count=candidate_count,
            )
        )
    same_sense = _decoded_bspline_same_sense(decoded, triangles, positions)
    return _validated_surface(
        "B_SPLINE_SURFACE_WITH_KNOTS",
        _bspline_params(decoded),
        same_sense=same_sense,
        provenance="decoded",
        rms_mm=rms_mm,
        max_mm=max_mm,
    )


# --------------------------------------------------------------------------
# Group refinement: adjacency, sub-split, co-surface merge
# --------------------------------------------------------------------------


def _triangle_edges(refs: tuple[object, ...]) -> tuple[tuple[object, object], ...]:
    a, b, c = refs[0], refs[1], refs[2]
    first, second, third = repr(a), repr(b), repr(c)
    return (
        (a, b) if first <= second else (b, a),
        (b, c) if second <= third else (c, b),
        (c, a) if third <= first else (a, c),
    )


def _group_edges(group: FaceGroup) -> set[tuple[object, object]]:
    return {
        edge
        for triangle in group.triangles
        for edge in _triangle_edges(tuple(_ref_key(ref) for ref in triangle))
    }


def _group_adjacency(groups: list[FaceGroup]) -> dict[int, set[int]]:
    owners: dict[tuple[object, object], set[int]] = {}
    for index, group in enumerate(groups):
        for triangle in group.triangles:
            if len(triangle) != 3:  # type: ignore[arg-type]
                continue
            refs = tuple(_ref_key(ref) for ref in triangle)  # type: ignore[arg-type]
            for edge in _triangle_edges(refs):
                owners.setdefault(edge, set()).add(index)
    adjacency: dict[int, set[int]] = {index: set() for index in range(len(groups))}
    for edge_owners in owners.values():
        if len(edge_owners) < 2:
            continue
        ordered = sorted(edge_owners)
        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                adjacency[ordered[i]].add(ordered[j])
                adjacency[ordered[j]].add(ordered[i])
    return adjacency


def _neighbor_axes(
    neighbors: set[int], surfaces: list[FaceSurface | None]
) -> list[Point3]:
    normals: list[Point3] = []
    for neighbor in sorted(neighbors):
        surface = surfaces[neighbor]
        if surface is None or surface.entity != "PLANE":
            continue
        normal = _coerce_axis(surface)
        if normal is not None:
            normals.append(normal)
    return _expand_axis_pool(normals, True)


def _fit_all_groups(
    vertices: object,
    groups: list[FaceGroup],
    circles: object,
    tol_mm: float,
    prior: dict[int, FaceSurface | None] | None = None,
    fit_cache: FitStageCache | None = None,
) -> tuple[list[FaceSurface | None], dict[int, set[int]]]:
    surfaces: list[FaceSurface | None] = []
    reused: set[int] = set()
    for index, group in enumerate(groups):
        cached = _UNSET if prior is None else prior.get(id(group), _UNSET)
        if cached is not _UNSET:
            surfaces.append(cached)  # type: ignore[arg-type]
            reused.add(index)
        elif fit_cache is not None and id(group) in fit_cache.planes:
            surfaces.append(fit_cache.planes[id(group)])
        else:
            plane = fit_plane_group(vertices, group, tol_mm=tol_mm)
            if fit_cache is not None:
                fit_cache.keep_group(group)
                fit_cache.planes[id(group)] = plane
            surfaces.append(plane)
    adjacency = _group_adjacency(groups)
    circles_id = id(circles)
    for index, group in enumerate(groups):
        if index in reused or surfaces[index] is not None:
            continue
        axes = _neighbor_axes(adjacency[index], surfaces)
        if fit_cache is not None:
            cyl_key = (id(group), tuple(axes), circles_id)
            if cyl_key in fit_cache.cylinders:
                surfaces[index] = fit_cache.cylinders[cyl_key]
                continue
        cylinder = fit_cylinder_group(
            vertices,
            group,
            neighbor_axes=axes,
            circles=circles,
            tol_mm=tol_mm,
            expand_neighbor_crosses=False,
        )
        if fit_cache is not None:
            fit_cache.keep_group(group)
            fit_cache.cylinders[(id(group), tuple(axes), circles_id)] = cylinder
        surfaces[index] = cylinder
    return surfaces, adjacency


def _triangle_normals(
    triangles: list[tuple[Point3, Point3, Point3]]
) -> list[Point3 | None]:
    normals: list[Point3 | None] = []
    for triangle in triangles:
        cross = _triangle_cross(triangle)
        normals.append(_unit(cross, eps=0.0))
    return normals


def _split_components(
    triangles: list[tuple[Point3, Point3, Point3]],
    refs: list[tuple[object, ...]],
    split_radians: float,
) -> list[list[int]] | None:
    """Connected triangle components without crossing sharp internal edges."""

    normals = _triangle_normals(triangles)
    edge_owners: dict[tuple[object, object], list[int]] = {}
    for index, triangle_refs in enumerate(refs):
        for edge in _triangle_edges(triangle_refs):
            edge_owners.setdefault(edge, []).append(index)
    disjoint = DisjointSet(len(triangles))
    sharp = False
    for owners in edge_owners.values():
        if len(owners) < 2:
            continue
        for i in range(len(owners)):
            for j in range(i + 1, len(owners)):
                left, right = owners[i], owners[j]
                normal_left = normals[left]
                normal_right = normals[right]
                if normal_left is None or normal_right is None:
                    disjoint.union(left, right)
                    continue
                cosine = min(1.0, max(-1.0, _dot(normal_left, normal_right)))
                angle = math.acos(cosine)
                if angle <= split_radians:
                    disjoint.union(left, right)
                else:
                    sharp = True
    if not sharp:
        return None
    components: dict[int, list[int]] = {}
    for index in range(len(triangles)):
        components.setdefault(disjoint.find(index), []).append(index)
    if len(components) < 2:
        return None
    return [sorted(component) for component in components.values()]


def _next_component_id(
    component_id: object,
    suffix: int,
    counter: list[int],
    *,
    face_id: object = None,
    reserved_keys: set[tuple[object, object]] | frozenset[tuple[object, object]] | None = None,
) -> object:
    if isinstance(component_id, int) and not isinstance(component_id, bool):
        value = counter[0]
        counter[0] += 1
        if reserved_keys:
            while (face_id, value) in reserved_keys:
                value = counter[0]
                counter[0] += 1
        return value
    candidate = f"{component_id}.{suffix}"
    if reserved_keys:
        extra = 0
        while (face_id, candidate) in reserved_keys:
            extra += 1
            candidate = f"{component_id}.{suffix}.{extra}"
    return candidate


def _merge_compatible(left: FaceSurface, right: FaceSurface) -> bool:
    if left.entity != right.entity or left.same_sense != right.same_sense:
        return False
    if left.entity == "PLANE":
        left_normal = _coerce_axis(left)
        right_normal = _coerce_axis(right)
        if left_normal is None or right_normal is None:
            return False
        if _dot(left_normal, right_normal) < math.cos(MERGE_ANGLE):
            return False
        left_offset = _dot(_point(left.params["origin"]), left_normal)
        right_offset = _dot(_point(right.params["origin"]), left_normal)
        return abs(left_offset - right_offset) <= MERGE_OFFSET_MM
    if left.entity == "CYLINDRICAL_SURFACE":
        left_axis = _coerce_axis(left)
        right_axis = _coerce_axis(right)
        if left_axis is None or right_axis is None:
            return False
        if abs(_dot(left_axis, right_axis)) < math.cos(MERGE_ANGLE):
            return False
        left_radius = float(left.params["radius"])  # type: ignore[arg-type]
        right_radius = float(right.params["radius"])  # type: ignore[arg-type]
        if abs(left_radius - right_radius) > MERGE_OFFSET_MM:
            return False
        delta = _sub(_point(right.params["origin"]), _point(left.params["origin"]))
        perpendicular = _sub(delta, _scale(left_axis, _dot(delta, left_axis)))
        return _norm(perpendicular) <= MERGE_OFFSET_MM
    if left.entity == "CONICAL_SURFACE":
        left_axis = _coerce_axis(left)
        right_axis = _coerce_axis(right)
        if left_axis is None or right_axis is None:
            return False
        if abs(_dot(left_axis, right_axis)) < math.cos(MERGE_ANGLE):
            return False
        left_angle = float(left.params["semi_angle"])  # type: ignore[arg-type]
        right_angle = float(right.params["semi_angle"])  # type: ignore[arg-type]
        if abs(left_angle - right_angle) > MERGE_ANGLE:
            return False
        left_apex = _cone_apex(left, left_axis)
        right_apex = _cone_apex(right, left_axis)
        return _norm(_sub(left_apex, right_apex)) <= MERGE_OFFSET_MM
    if left.entity == "SPHERICAL_SURFACE":
        left_center = _point(left.params["center"])
        right_center = _point(right.params["center"])
        if _norm(_sub(left_center, right_center)) > MERGE_OFFSET_MM:
            return False
        left_radius = float(left.params["radius"])  # type: ignore[arg-type]
        right_radius = float(right.params["radius"])  # type: ignore[arg-type]
        return abs(left_radius - right_radius) <= MERGE_OFFSET_MM
    if left.entity == "TOROIDAL_SURFACE":
        left_axis = _coerce_axis(left)
        right_axis = _coerce_axis(right)
        if left_axis is None or right_axis is None:
            return False
        if abs(_dot(left_axis, right_axis)) < math.cos(MERGE_ANGLE):
            return False
        if (
            _norm(_sub(_point(left.params["origin"]), _point(right.params["origin"])))
            > MERGE_OFFSET_MM
        ):
            return False
        for key in ("major_radius", "minor_radius"):
            left_radius = float(left.params[key])  # type: ignore[arg-type]
            right_radius = float(right.params[key])  # type: ignore[arg-type]
            if abs(left_radius - right_radius) > MERGE_OFFSET_MM:
                return False
        return True
    if left.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
        # Only strips of one patch of the file: a fitted patch is made for
        # its own group, so two of them are never the same surface.
        return (
            left.provenance == right.provenance == "decoded"
            and left.params == right.params
        )
    return False


def _cone_apex(surface: FaceSurface, axis: Point3) -> Point3:
    """The cone apex in world coordinates (``origin`` when radius is zero)."""

    origin = _point(surface.params["origin"])
    radius = float(surface.params["radius"])  # type: ignore[arg-type]
    semi_angle = float(surface.params["semi_angle"])  # type: ignore[arg-type]
    tangent = math.tan(semi_angle)
    if tangent <= 0.0:
        return origin
    return _sub(origin, _scale(axis, radius / tangent))


def _refit_entity(
    vertices: object,
    group: FaceGroup,
    entity: str,
    *,
    neighbor_axes: object = (),
    circles: object = (),
    decoded_surfaces: object = (),
    tol_mm: float = TOL_MM,
    expand_neighbor_crosses: bool = True,
    dense_budget: list[int] | None = None,
) -> FaceSurface | None:
    """Re-fit a merged group with the entity its parts already agreed on."""

    if entity == "PLANE":
        return fit_plane_group(vertices, group, tol_mm=tol_mm)
    if entity == "CYLINDRICAL_SURFACE":
        return fit_cylinder_group(
            vertices,
            group,
            neighbor_axes=neighbor_axes,
            circles=circles,
            tol_mm=tol_mm,
            expand_neighbor_crosses=expand_neighbor_crosses,
        )
    if entity == "CONICAL_SURFACE":
        return fit_cone_group(
            vertices,
            group,
            neighbor_axes=neighbor_axes,
            tol_mm=tol_mm,
            expand_neighbor_crosses=expand_neighbor_crosses,
        )
    if entity == "SPHERICAL_SURFACE":
        return fit_sphere_group(vertices, group, tol_mm=tol_mm)
    if entity == "TOROIDAL_SURFACE":
        return fit_torus_group(
            vertices,
            group,
            neighbor_axes=neighbor_axes,
            tol_mm=tol_mm,
            expand_neighbor_crosses=expand_neighbor_crosses,
        )
    if entity == "SURFACE_OF_REVOLUTION":
        return fit_revolution_group(
            vertices,
            group,
            neighbor_axes=neighbor_axes,
            tol_mm=tol_mm,
            _plane=None,
            _cylinder=None,
            _cone=None,
            _sphere=None,
            _torus=None,
        )
    if entity == "B_SPLINE_SURFACE_WITH_KNOTS":
        return match_decoded_bspline_group(
            vertices,
            group,
            decoded_surfaces,
            tol_mm=tol_mm,
            dense_budget=dense_budget,
        )
    return None


def _merged_stored_normal(left: FaceGroup, right: FaceGroup) -> Point3 | None:
    """The shared decoded normal of two merged groups, or ``None``.

    Both normals must be present and agree (up to sign / winding) within
    :data:`STORED_NORMAL_ANGLE`; the left one is kept verbatim so the
    merged plane can still be promoted to ``provenance="decoded"``.
    """

    left_normal = getattr(left, "stored_normal", None)
    right_normal = getattr(right, "stored_normal", None)
    if left_normal is None or right_normal is None:
        return None
    left_unit = _unit(_point(left_normal))
    right_unit = _unit(_point(right_normal))
    if left_unit is None or right_unit is None:
        return None
    if abs(_dot(left_unit, right_unit)) < math.cos(STORED_NORMAL_ANGLE):
        return None
    return left_normal


#: A strip of a patch leaves it between the vertices by at most this many times
#: what the strips beside it do.  In the parts that need it (dyn-899) the
#: largest ratio is 1.9; a flat 0.5 mm under the top of a dome has 26.
STRIP_SAG_RATIO = 4.0


def _patch_sag(
    patch: FaceSurface, triangles: list[tuple[Point3, Point3, Point3]]
) -> float:
    """How far triangles leave a patch at their centre and at their edges."""
    middles = {
        _scale(_add(*sorted(pair)), 0.5)
        for a, b, c in triangles
        for pair in ((a, b), (b, c), (c, a))
    }
    middles.update(_scale(_add(_add(a, b), c), 1.0 / 3.0) for a, b, c in triangles)
    return max(
        (
            surface_nearest(patch.params, point, span_seeds=True)[3]
            for point in middles
        ),
        default=0.0,
    )


def _strip_on_patch(
    vertices: object,
    strip: FaceGroup,
    neighbor: FaceGroup,
    patch: FaceSurface,
    tol_mm: float,
    allowed_sag: float,
    neighbor_edges: set[tuple[object, object]] | None = None,
) -> tuple[FaceSurface, float] | None:
    """``patch`` for a fitted strip that is a piece of it, or ``None``.

    Three points are always on a plane, and the few points of a short strip
    are often on a cylinder, so such a strip of a stored patch gets a surface
    of its own.  It is a piece of the patch beside it when all its vertices
    are on that patch, every triangle faces the same way within
    :data:`WHOLE_FACE_MAX_TURN_DEG`, and a chord that both share leaves the
    patch: a planar face, or a cylinder along its ruling, would meet the patch
    along that straight chord.  A flat cut into a domed patch also has its rim
    on it, but between the vertices it is much farther away than the strips
    around it (:data:`STRIP_SAG_RATIO`).  The sag of those strips counts up to
    ``allowed_sag``, and the sag that was used comes back with the patch.
    ``neighbor_edges`` is ``_group_edges(neighbor)``, for a caller that has it.
    """
    least_cosine = math.cos(math.radians(WHOLE_FACE_MAX_TURN_DEG))
    triangles, _refs = _group_triangles(vertices, strip)
    near: dict[Point3, tuple[float, float]] = {}
    worst = 0.0
    for point in _unique_points(triangles):
        u, v, _on_patch, distance = surface_nearest(
            patch.params, point, span_seeds=True
        )
        if distance > tol_mm:
            return None
        near[point] = (u, v)
        worst = max(worst, distance)
    shared = _group_edges(neighbor) if neighbor_edges is None else neighbor_edges
    leaves = False
    for refs, corners in zip(strip.triangles, triangles):
        keys = tuple(_ref_key(ref) for ref in refs)
        position = dict(zip(keys, corners))
        for start, end in _triangle_edges(keys):
            middle = _scale(_add(position[start], position[end]), 0.5)
            leaves = leaves or (
                (start, end) in shared
                and surface_nearest(patch.params, middle, span_seeds=True)[3] > tol_mm
            )
        cross = _triangle_cross(corners)
        for corner in corners:
            along_u, along_v = surface_derivatives(patch.params, *near[corner])
            normal = _cross(along_u, along_v)
            facing = _dot(cross, normal) * (1.0 if patch.same_sense else -1.0)
            if not facing > least_cosine * _norm(cross) * _norm(normal):
                return None
    if not leaves:
        return None
    used = {_ref_key(ref) for refs in strip.triangles for ref in refs}
    beside, _refs = _group_triangles(vertices, neighbor)
    beside_sag = _patch_sag(
        patch,
        [
            corners
            for refs, corners in zip(neighbor.triangles, beside)
            if not used.isdisjoint(map(_ref_key, refs))
        ],
    )
    allowed_sag = min(allowed_sag, max(tol_mm, beside_sag))
    if _patch_sag(patch, triangles) > STRIP_SAG_RATIO * allowed_sag:
        return None
    claimed = dataclasses.replace(
        patch, rms_mm=max(patch.rms_mm, worst), max_mm=max(patch.max_mm, worst)
    )
    return claimed, allowed_sag


def _claim_strips(
    vertices: object,
    groups: list[FaceGroup],
    surfaces: list[FaceSurface | None],
    tol_mm: float,
) -> None:
    """Give each fitted strip of a decoded patch the patch, in place (#1206)."""

    def decoded(surface: FaceSurface | None) -> bool:
        return (
            surface is not None
            and surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
            and surface.provenance == "decoded"
        )

    if not any(decoded(surface) for surface in surfaces):
        return
    adjacency = _group_adjacency(groups)
    fitted = [
        index
        for index, surface in enumerate(surfaces)
        if surface is not None
        and surface.provenance == "fitted"
        and all(len(triangle) == 3 for triangle in groups[index].triangles)
    ]
    # A claimed strip passes on the sag it was held to, not its own, or a chain
    # of strips could multiply STRIP_SAG_RATIO at each step (#1273).
    allowed_sags: dict[int, float] = {}
    # A patch and its allowed sag never change once they are known, so a strip
    # asks each of them once.
    refused: set[tuple[int, int]] = set()
    edges: dict[int, set[tuple[object, object]]] = {}
    progress = True
    while progress:
        progress = False
        for index in list(fitted):
            for neighbor in sorted(adjacency[index]):
                if (index, neighbor) in refused or not decoded(surfaces[neighbor]):
                    continue
                if neighbor not in edges:
                    edges[neighbor] = _group_edges(groups[neighbor])
                claimed = _strip_on_patch(
                    vertices,
                    groups[index],
                    groups[neighbor],
                    surfaces[neighbor],
                    tol_mm,
                    allowed_sags.get(neighbor, math.inf),
                    edges[neighbor],
                )
                if claimed is None:
                    refused.add((index, neighbor))
                    continue
                surfaces[index], allowed_sags[index] = claimed
                fitted.remove(index)
                progress = True
                break


def _merge_groups(
    vertices: object,
    groups: list[FaceGroup],
    surfaces: list[FaceSurface | None],
    adjacency: dict[int, set[int]],
    circles: object,
    tol_mm: float,
    decoded_surfaces: object = (),
    dense_budget: list[int] | None = None,
) -> tuple[list[FaceGroup], list[FaceSurface | None], bool]:
    """Fold compatible adjacent groups, updating adjacency in O(deg).

    The merged group keeps the left slot; its neighbour set is the union of
    both old sets and every affected neighbour is relinked in place, so no
    triangle table is rescanned after an individual merge.
    """

    active = [True] * len(groups)
    changed = False
    left = 0
    while left < len(groups):
        if not active[left] or surfaces[left] is None:
            left += 1
            continue
        while True:
            left_surface = surfaces[left]
            if left_surface is None:
                break
            merged_here = False
            for right in sorted(adjacency.get(left, set())):
                if right <= left or not active[right]:
                    continue
                right_surface = surfaces[right]
                if right_surface is None:
                    continue
                if not _merge_compatible(left_surface, right_surface):
                    continue
                triangles = tuple(groups[left].triangles) + tuple(
                    groups[right].triangles
                )
                merged_group = FaceGroup(
                    face_id=groups[left].face_id,
                    component_id=groups[left].component_id,
                    triangles=triangles,
                    provenance="record-merged",
                    stored_normal=_merged_stored_normal(
                        groups[left], groups[right]
                    ),
                    source_marker=groups[left].source_marker,
                    source_offset=groups[left].source_offset,
                    rgb=groups[left].rgb,
                )
                neighbors = (
                    adjacency.get(left, set()) | adjacency.get(right, set())
                ) - {left, right}
                union_axes = _neighbor_axes(
                    {neighbor for neighbor in neighbors if active[neighbor]},
                    surfaces,
                )
                if left_surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
                    # Both strips were measured against this very patch.
                    merged_surface = dataclasses.replace(
                        left_surface,
                        rms_mm=max(left_surface.rms_mm, right_surface.rms_mm),
                        max_mm=max(left_surface.max_mm, right_surface.max_mm),
                    )
                else:
                    merged_surface = _refit_entity(
                        vertices,
                        merged_group,
                        left_surface.entity,
                        neighbor_axes=union_axes,
                        circles=circles,
                        decoded_surfaces=decoded_surfaces,
                        tol_mm=tol_mm,
                        expand_neighbor_crosses=False,
                        dense_budget=dense_budget,
                    )
                if merged_surface is None or merged_surface.max_mm > tol_mm:
                    continue
                groups[left] = merged_group
                surfaces[left] = merged_surface
                active[right] = False
                adjacency[left] = neighbors
                for neighbor in neighbors:
                    bucket = adjacency.get(neighbor)
                    if bucket is not None:
                        bucket.discard(right)
                        bucket.add(left)
                adjacency[right] = set()
                changed = True
                merged_here = True
                break
            if not merged_here:
                break
        left += 1
    if not changed:
        return groups, surfaces, False
    return (
        [group for index, group in enumerate(groups) if active[index]],
        [surface for index, surface in enumerate(surfaces) if active[index]],
        True,
    )


def _curved_normal(surface: FaceSurface, point: Point3) -> Point3 | None:
    """The outward normal of a cone, sphere or torus at ``point``."""

    params = surface.params
    if surface.entity == "SPHERICAL_SURFACE":
        return _unit(_sub(point, _point(params["center"])))
    axis = _point(params["axis"])
    delta = _sub(point, _point(params["origin"]))
    height = _dot(delta, axis)
    radial = _unit(_sub(delta, _scale(axis, height)))
    if radial is None:
        return None
    if surface.entity == "CONICAL_SURFACE":
        angle = float(params["semi_angle"])  # type: ignore[arg-type]
        return _sub(_scale(radial, math.cos(angle)), _scale(axis, math.sin(angle)))
    major = float(params["major_radius"])  # type: ignore[arg-type]
    return _unit(_sub(delta, _scale(radial, major)))


def _facets_follow(
    surface: FaceSurface, triangles: list[tuple[Point3, Point3, Point3]]
) -> bool:
    """Whether every facet is within :data:`WHOLE_FACE_MAX_TURN_DEG`.

    The sign does not count, because the sense of the face is not known yet.
    """

    limit = math.cos(math.radians(WHOLE_FACE_MAX_TURN_DEG))
    for triangle in triangles:
        facet = _unit(_triangle_cross(triangle))
        if facet is None:
            continue
        for point in triangle:
            normal = _curved_normal(surface, point)
            # The apex of a cone and the axis of a torus have no normal.
            if normal is not None and abs(_dot(facet, normal)) < limit:
                return False
    return True


def _even_tube_steps(surface: FaceSurface, points: list[Point3]) -> bool:
    """Whether a torus with three rows of vertices has two equal steps.

    With more rows the residual already checks the torus.
    """

    axis = _point(surface.params["axis"])
    origin = _point(surface.params["origin"])
    major = float(surface.params["major_radius"])  # type: ignore[arg-type]
    angles: list[float] = []
    for point in points:
        delta = _sub(point, origin)
        height = _dot(delta, axis)
        radius = _norm(_sub(delta, _scale(axis, height)))
        angles.append(math.atan2(height, radius - major))
    angles.sort()
    rows = [angles[0]]
    for angle in angles:
        if angle - rows[-1] > math.radians(1.0):
            rows.append(angle)
    if len(rows) > 1 and rows[0] + math.tau - rows[-1] <= math.radians(1.0):
        rows.pop()
    if len(rows) != 3:
        return len(rows) > 3
    steps = [rows[1] - rows[0], rows[2] - rows[1], rows[0] + math.tau - rows[2]]
    steps.sort()
    return steps[1] <= WHOLE_FACE_MAX_STEP_RATIO * steps[0]


def _is_one_curved_face(
    surface: FaceSurface,
    points: list[Point3],
    triangles: list[tuple[Point3, Point3, Point3]],
    components: list[list[int]],
    noise_mm: float,
) -> bool:
    """Whether the mesh, and not only its vertices, looks like ``surface``.

    ``components`` are the parts of the split at the sharp dihedrals.  A flat
    ring and its chamfer have all their vertices on a torus, so the vertices
    are not enough to join them.
    """

    if not _facets_follow(surface, triangles):
        return False
    if surface.entity == "TOROIDAL_SURFACE":
        return _even_tube_steps(surface, points)
    for component in components:
        part = [triangles[index] for index in component]
        corners = _unique_points(part)
        if len(corners) > WHOLE_FACE_MAX_FLAT_POINTS:
            plane = _plane_geometry(corners, part)
            if plane is not None and plane[3] <= noise_mm:
                return False
    return True


def _fit_curved_ladder(
    vertices: object,
    group: FaceGroup,
    axes: object,
    tol_mm: float,
) -> FaceSurface | None:
    """The first of cone, sphere and ring torus that reproduces the group."""

    surface = fit_cone_group(
        vertices,
        group,
        neighbor_axes=axes,
        tol_mm=tol_mm,
        expand_neighbor_crosses=False,
    )
    if surface is None:
        surface = fit_sphere_group(
            vertices, group, tol_mm=tol_mm, _cylinder=None, _cone=None
        )
    if surface is None:
        surface = fit_torus_group(
            vertices,
            group,
            neighbor_axes=axes,
            tol_mm=tol_mm,
            expand_neighbor_crosses=False,
            _cylinder=None,
            _cone=None,
            _sphere=None,
        )
    return surface


#: Sharper dihedral angles tested only on groups left unfitted after the
#: default 15-degree split (shallow creases such as ``CAAPstPad1_1.CATPart``).
ADAPTIVE_SPLIT_ANGLES_DEG: tuple[float, ...] = (10.0, 5.0, 2.0)
#: Cap on components from an adaptive angle split to prevent shattering.
ADAPTIVE_MAX_COMPONENTS = 32
#: Cap on bbox-overlapping decoded surfaces tested during adaptive partitioning.
ADAPTIVE_DECODED_PARTITION_CAP = 16


def _fit_single_candidate_group(
    vertices: object,
    group: FaceGroup,
    axes: object,
    circles: object,
    decoded_surfaces: object,
    tol_mm: float,
    rule1_only: bool,
    dense_budget: list[int] | None,
) -> FaceSurface | None:
    """Run the standard analytic + decoded ladder on one candidate group."""
    surface = fit_plane_group(vertices, group, tol_mm=tol_mm)
    if surface is not None:
        return surface
    surface = fit_cylinder_group(
        vertices, group, neighbor_axes=axes, circles=circles, tol_mm=tol_mm
    )
    if surface is not None:
        return surface
    surface = _fit_curved_ladder(vertices, group, axes, tol_mm)
    if surface is not None:
        return surface
    if not rule1_only:
        surface = fit_revolution_group(
            vertices,
            group,
            neighbor_axes=axes,
            tol_mm=tol_mm,
            _plane=None,
            _cylinder=None,
            _cone=None,
            _sphere=None,
            _torus=None,
        )
        if surface is not None:
            return surface
        surface = fit_bspline_surface_group(
            vertices,
            group,
            tol_mm=tol_mm,
            _plane=None,
            _revolution=None,
        )
        if surface is not None:
            return surface
    if decoded_surfaces:
        return match_decoded_bspline_group(
            vertices,
            group,
            decoded_surfaces,
            tol_mm=tol_mm,
            dense_budget=dense_budget,
        )
    return None


def _decoded_guided_partition(
    vertices: object,
    group: FaceGroup,
    decoded_surfaces: object,
    tol_mm: float,
    counter: list[int],
    dense_budget: list[int] | None,
    reserved_keys: set[tuple[object, object]] | frozenset[tuple[object, object]] | None = None,
) -> tuple[list[FaceGroup], list[FaceSurface]] | None:
    """Partition an unfitted multi-patch group using bbox-overlapping decoded surfaces."""
    triangles, _refs = _group_triangles(vertices, group)
    valid_triangles = [t for t in group.triangles if len(t) == 3]
    if len(triangles) < 2 or len(triangles) != len(valid_triangles):
        return None
    points = _unique_points(triangles)
    if len(points) < 4:
        return None
    g_min = [min(p[i] for p in points) - 5.0 * tol_mm for i in range(3)]
    g_max = [max(p[i] for p in points) + 5.0 * tol_mm for i in range(3)]
    views: list[tuple[object, _DecodedView]] = []
    for decoded in decoded_surfaces:  # type: ignore[union-attr]
        bbox = getattr(decoded, "bbox", None)
        if bbox is None or len(bbox) != 6:
            continue
        low = (bbox[0], bbox[2], bbox[4])
        high = (bbox[1], bbox[3], bbox[5])
        if any(high[i] < g_min[i] or low[i] > g_max[i] for i in range(3)):
            continue
        try:
            views.append((decoded, _DecodedView(decoded)))
        except (AttributeError, IndexError):
            continue
        if len(views) >= ADAPTIVE_DECODED_PARTITION_CAP:
            break
    if len(views) < 2:
        return None
    # Project each unique vertex onto every overlapping decoded surface to
    # determine which surface(s) contain each triangle within tol_mm.
    point_dists: list[dict[Point3, float]] = []
    for _raw_decoded, view in views:
        params = _bspline_params(view)
        dists: dict[Point3, float] = {}
        for point in points:
            _u, _v, _on, dist = surface_nearest(
                params, point, span_seeds=True, descend=True
            )
            dists[point] = dist
        point_dists.append(dists)
    buckets: dict[int, list[int]] = {}
    for tri_idx, tri in enumerate(triangles):
        best_surf = -1
        best_dist = math.inf
        for surf_idx, dists in enumerate(point_dists):
            tri_dist = max(dists[tri[0]], dists[tri[1]], dists[tri[2]])
            if tri_dist <= tol_mm and tri_dist < best_dist:
                best_dist = tri_dist
                best_surf = surf_idx
        if best_surf < 0:
            return None
        buckets.setdefault(best_surf, []).append(tri_idx)
    if len(buckets) < 2:
        return None
    new_groups: list[FaceGroup] = []
    new_surfaces: list[FaceSurface] = []
    suffix = 0
    for surf_idx, tri_indices in buckets.items():
        # Split into edge-connected components so disjoint patches matching the
        # same decoded surface never merge into a single multi-component face.
        edge_map: dict[tuple[int, int], list[int]] = {}
        for local_i, tri_idx in enumerate(tri_indices):
            a, b, c = valid_triangles[tri_idx]
            for u, v in ((a, b), (b, c), (c, a)):
                key = (u, v) if u < v else (v, u)
                edge_map.setdefault(key, []).append(local_i)
        neighbors: list[set[int]] = [set() for _ in tri_indices]
        for shared in edge_map.values():
            if len(shared) >= 2:
                for p in shared:
                    for q in shared:
                        if p != q:
                            neighbors[p].add(q)
        visited: set[int] = set()
        for start in range(len(tri_indices)):
            if start in visited:
                continue
            stack = [start]
            visited.add(start)
            comp: list[int] = []
            while stack:
                node = stack.pop()
                comp.append(tri_indices[node])
                for nxt in neighbors[node]:
                    if nxt not in visited:
                        visited.add(nxt)
                        stack.append(nxt)
            if len(comp) < 2:
                return None
            sub_group = FaceGroup(
                face_id=group.face_id,
                component_id=_next_component_id(
                    group.component_id,
                    suffix,
                    counter,
                    face_id=group.face_id,
                    reserved_keys=reserved_keys,
                ),
                triangles=tuple(valid_triangles[i] for i in comp),
                provenance="record-subsplit",
                stored_normal=group.stored_normal,
                source_marker=group.source_marker,
                source_offset=group.source_offset,
                rgb=group.rgb,
            )
            suffix += 1
            matched = match_decoded_bspline_group(
                vertices,
                sub_group,
                (views[surf_idx][0],),
                tol_mm=tol_mm,
                dense_budget=dense_budget,
            )
            if matched is None:
                return None
            new_groups.append(sub_group)
            new_surfaces.append(matched)
    return new_groups, new_surfaces


def _adaptive_resplit_unfitted(
    vertices: object,
    current: list[FaceGroup],
    surfaces: list[FaceSurface | None],
    circles: object,
    decoded_surfaces: object,
    tol_mm: float,
    split_angle_deg: float,
    rule1_only: bool,
    counter: list[int],
    dense_budget: list[int] | None,
    reserved_keys: set[tuple[object, object]] | frozenset[tuple[object, object]] | None = None,
) -> tuple[list[FaceGroup], list[FaceSurface | None]]:
    """Adaptive re-split and re-merge pass strictly over unfitted groups.

    Never alters or replaces any group whose surface is already fitted.
    """
    # Pass A: Re-merge over-split unfitted sibling groups sharing a face_id.
    unfitted_by_face: dict[object, list[int]] = {}
    for idx, (group, surface) in enumerate(zip(current, surfaces)):
        if surface is None:
            unfitted_by_face.setdefault(group.face_id, []).append(idx)
    merged_skip: set[int] = set()
    merged_replacements: dict[int, tuple[FaceGroup, FaceSurface]] = {}
    adjacency = _group_adjacency(current)
    for _face_id, indices in unfitted_by_face.items():
        if len(indices) < 2:
            continue
        first_group = current[indices[0]]
        combined_triangles = tuple(
            tri for idx in indices for tri in current[idx].triangles
        )
        candidate = FaceGroup(
            face_id=first_group.face_id,
            component_id=first_group.component_id,
            triangles=combined_triangles,
            provenance="record-merged",
            stored_normal=first_group.stored_normal,
            source_marker=first_group.source_marker,
            source_offset=first_group.source_offset,
            rgb=first_group.rgb,
        )
        neighbor_indices: set[int] = set()
        for idx in indices:
            neighbor_indices.update(adjacency[idx])
        neighbor_indices.difference_update(indices)
        axes = _neighbor_axes(neighbor_indices, surfaces)
        fitted_surface = _fit_single_candidate_group(
            vertices,
            candidate,
            axes,
            circles,
            decoded_surfaces,
            tol_mm,
            rule1_only,
            dense_budget,
        )
        if fitted_surface is not None:
            merged_replacements[indices[0]] = (candidate, fitted_surface)
            merged_skip.update(indices[1:])
    if merged_replacements:
        rebuilt_groups: list[FaceGroup] = []
        rebuilt_surfaces: list[FaceSurface | None] = []
        for idx, (group, surface) in enumerate(zip(current, surfaces)):
            if idx in merged_skip:
                continue
            if idx in merged_replacements:
                mg, ms = merged_replacements[idx]
                rebuilt_groups.append(mg)
                rebuilt_surfaces.append(ms)
            else:
                rebuilt_groups.append(group)
                rebuilt_surfaces.append(surface)
        current, surfaces = rebuilt_groups, rebuilt_surfaces
        if all(surface is not None for surface in surfaces):
            return current, surfaces
        adjacency = _group_adjacency(current)

    # Pass B & C: Decoded-surface-guided partitioning first (avoids shattering
    # smooth multi-patch B-splines), then sharper dihedral re-splits for
    # shallow creases on remaining unfitted groups.
    sharper_angles = tuple(
        angle for angle in ADAPTIVE_SPLIT_ANGLES_DEG if angle < split_angle_deg
    )
    out_groups: list[FaceGroup] = []
    out_surfaces: list[FaceSurface | None] = []
    for idx, (group, surface) in enumerate(zip(current, surfaces)):
        if surface is not None:
            out_groups.append(group)
            out_surfaces.append(surface)
            continue
        resolved = False
        if decoded_surfaces:
            partitioned = _decoded_guided_partition(
                vertices,
                group,
                decoded_surfaces,
                tol_mm,
                counter,
                dense_budget,
                reserved_keys=reserved_keys,
            )
            if partitioned is not None:
                out_groups.extend(partitioned[0])
                out_surfaces.extend(partitioned[1])
                resolved = True
        if not resolved:
            triangles, refs = _group_triangles(vertices, group)
            valid_triangles = [t for t in group.triangles if len(t) == 3]
            axes = _neighbor_axes(adjacency[idx], surfaces)
            for angle_deg in sharper_angles:
                components = _split_components(triangles, refs, math.radians(angle_deg))
                if (
                    components is None
                    or len(components) > ADAPTIVE_MAX_COMPONENTS
                    or any(len(component) < 2 for component in components)
                ):
                    continue
                cand_groups: list[FaceGroup] = []
                cand_surfaces: list[FaceSurface] = []
                all_fit = True
                for suffix, component in enumerate(components):
                    sub_group = FaceGroup(
                        face_id=group.face_id,
                        component_id=_next_component_id(
                            group.component_id,
                            suffix,
                            counter,
                            face_id=group.face_id,
                            reserved_keys=reserved_keys,
                        ),
                        triangles=tuple(valid_triangles[pos] for pos in component),
                        provenance="record-subsplit",
                        stored_normal=group.stored_normal,
                        source_marker=group.source_marker,
                        source_offset=group.source_offset,
                        rgb=group.rgb,
                    )
                    sub_surface = _fit_single_candidate_group(
                        vertices,
                        sub_group,
                        axes,
                        circles,
                        decoded_surfaces,
                        tol_mm,
                        rule1_only,
                        dense_budget,
                    )
                    if sub_surface is None:
                        all_fit = False
                        break
                    cand_groups.append(sub_group)
                    cand_surfaces.append(sub_surface)
                if all_fit and cand_groups:
                    out_groups.extend(cand_groups)
                    out_surfaces.extend(cand_surfaces)
                    resolved = True
                    break
        if not resolved:
            out_groups.append(group)
            out_surfaces.append(None)
    return out_groups, out_surfaces


def refine_face_groups(
    vertices: object,
    groups: object,
    *,
    circles: object = (),
    decoded_surfaces: object = (),
    tol_mm: float = TOL_MM,
    split_angle_deg: float = 15.0,
    merge_cosurface: bool = True,
    rule1_only: bool = False,
    dense_budget: list[int] | None = None,
    stage_cache: PartStageCache | None = None,
    adaptive_resplit: bool = False,
    prior_fits: dict[tuple[object, object], FaceSurface] | None = None,
    min_component_id: int | None = None,
    reserved_keys: set[tuple[object, object]] | frozenset[tuple[object, object]] | None = None,
) -> tuple[tuple[FaceGroup, ...], dict[tuple[object, object], FaceSurface | None]]:
    """Fit, record-sub-split and co-surface-merge decoded face groups.

    Pass 1 fits planes; pass 2 fits cylinders to the non-planar groups with
    neighbour-plane seeds.  A group that fits neither and contains an
    internal dihedral above ``split_angle_deg`` walks the cp-08a/cp-08b
    ladder as a whole: cone, then sphere, then ring torus (N-443).  A coarse
    mesh of one curved face has such dihedrals too, and each strip of a
    split torus fits a cone that is not in the model.  Only a group that the
    ladder leaves unfitted is partitioned along the sharp edges into
    ``record-subsplit`` components and re-fitted; what is still unfitted
    after that walks the same ladder.  A group that fits a simpler entity is
    never re-examined as a more complex one.  With
    ``merge_cosurface`` adjacent groups of the same entity that remain
    aligned after a union refit are folded into ``record-merged`` groups.

    ``decoded_surfaces`` (dyn-134 phase 2) adds one final pass on the
    groups the whole historical ladder left unfitted: the shipped
    :func:`match_decoded_bspline_group` is asked, with the unchanged
    ``tol_mm`` gate, whether one decoded exact B-spline reproduces every
    vertex.  Because the pass only fills ``None`` slots after the
    historical walk, an already accepted surface is never replaced and
    the plane/cylinder/split/co-surface decisions are byte-identical.
    ``dense_budget`` shares the bounded dense-retry allowance across the
    pass; ``None`` creates it.

    ``rule1_only`` skips the last two fits of the ladder, surface of
    revolution and generic B-spline.  Rule 1 (ADR-0006) refuses both, and a
    face that takes one of them never reaches the decoded pass (N-429).
    """

    current = list(groups)  # type: ignore[arg-type]
    fit_cache = (
        None if stage_cache is None else stage_cache.get_fit_cache(vertices, tol_mm)
    )
    initial_prior: dict[int, FaceSurface | None] | None = None
    if prior_fits:
        initial_prior = {}
        for group in current:
            cached = prior_fits.get((group.face_id, group.component_id))
            if cached is not None:
                initial_prior[id(group)] = cached
        if not initial_prior:
            initial_prior = None
    surfaces, adjacency = _fit_all_groups(
        vertices, current, circles, tol_mm, initial_prior, fit_cache=fit_cache
    )

    split_radians = math.radians(split_angle_deg)
    if WHOLE_FACE_BEFORE_SPLIT:
        for index, group in enumerate(current):
            if surfaces[index] is not None:
                continue
            triangles, refs = _group_triangles(vertices, group)
            points = _unique_points(triangles)
            if len(points) > WHOLE_FACE_MAX_POINTS:
                continue
            components = _split_components(triangles, refs, split_radians)
            if components is None:
                continue
            axes = _neighbor_axes(adjacency[index], surfaces)
            whole_key = (id(group), tuple(axes))
            if fit_cache is not None and whole_key in fit_cache.curved_ladder:
                whole = fit_cache.curved_ladder[whole_key]
            else:
                whole = _fit_curved_ladder(vertices, group, axes, tol_mm)
                if fit_cache is not None:
                    fit_cache.keep_group(group)
                    fit_cache.curved_ladder[whole_key] = whole
            if whole is not None and _is_one_curved_face(
                whole, points, triangles, components, _file_noise_mm(points, tol_mm)
            ):
                surfaces[index] = whole
    integer_ids = [
        group.component_id
        for group in current
        if isinstance(group.component_id, int)
        and not isinstance(group.component_id, bool)
    ]
    start_id = max(integer_ids, default=-1) + 1
    if min_component_id is not None and int(min_component_id) > start_id:
        start_id = int(min_component_id)
    counter = [start_id]
    split_groups: list[FaceGroup] = []
    changed = False
    for index, group in enumerate(current):
        if surfaces[index] is not None:
            split_groups.append(group)
            continue
        triangles, refs = _group_triangles(vertices, group)
        components = _split_components(triangles, refs, split_radians)
        if components is None:
            split_groups.append(group)
            continue
        changed = True
        valid_triangles = [
            triangle for triangle in group.triangles if len(triangle) == 3
        ]
        for suffix, component in enumerate(components):
            component_triangles = tuple(
                valid_triangles[position] for position in component
            )
            split_groups.append(
                FaceGroup(
                    face_id=group.face_id,
                    component_id=_next_component_id(
                        group.component_id,
                        suffix,
                        counter,
                        face_id=group.face_id,
                        reserved_keys=reserved_keys,
                    ),
                    triangles=component_triangles,
                    provenance="record-subsplit",
                    stored_normal=group.stored_normal,
                    source_marker=group.source_marker,
                    source_offset=group.source_offset,
                    rgb=group.rgb,
                )
            )
    if changed:
        prior = {
            id(group): surfaces[index]
            for index, group in enumerate(current)
            if surfaces[index] is not None
        }
        current = split_groups
        surfaces, adjacency = _fit_all_groups(
            vertices, current, circles, tol_mm, prior, fit_cache=fit_cache
        )

    for index, group in enumerate(current):
        if surfaces[index] is not None:
            continue
        axes = _neighbor_axes(adjacency[index], surfaces)
        ladder_key = (id(group), tuple(axes))
        if fit_cache is not None and ladder_key in fit_cache.curved_ladder:
            surfaces[index] = fit_cache.curved_ladder[ladder_key]
        else:
            fitted_curved = _fit_curved_ladder(vertices, group, axes, tol_mm)
            if fit_cache is not None:
                fit_cache.keep_group(group)
                fit_cache.curved_ladder[ladder_key] = fitted_curved
            surfaces[index] = fitted_curved
        if surfaces[index] is not None or rule1_only:
            continue
        surfaces[index] = fit_revolution_group(
            vertices,
            group,
            neighbor_axes=axes,
            tol_mm=tol_mm,
            _plane=None,
            _cylinder=None,
            _cone=None,
            _sphere=None,
            _torus=None,
        )
        if surfaces[index] is not None:
            continue
        surfaces[index] = fit_bspline_surface_group(
            vertices,
            group,
            tol_mm=tol_mm,
            _plane=None,
            _revolution=None,
        )

    if decoded_surfaces:
        if dense_budget is None:
            dense_budget = [BSPLINE_DENSE_RETRY_BUDGET]
        match_cache = (
            stage_cache.get_decoded_cache(decoded_surfaces, tol_mm)  # type: ignore[arg-type]
            if stage_cache is not None
            else DecodedSurfaceCache(tuple(decoded_surfaces), tol_mm)  # type: ignore[arg-type]
        )
        for index, group in enumerate(current):
            if surfaces[index] is not None:
                continue
            surfaces[index] = match_decoded_bspline_group(
                vertices,
                group,
                decoded_surfaces,
                tol_mm=tol_mm,
                dense_budget=dense_budget,
                match_cache=match_cache,
            )

    if adaptive_resplit and any(surface is None for surface in surfaces):
        if decoded_surfaces and dense_budget is None:
            dense_budget = [BSPLINE_DENSE_RETRY_BUDGET]
        current, surfaces = _adaptive_resplit_unfitted(
            vertices,
            current,
            surfaces,
            circles,
            decoded_surfaces,
            tol_mm,
            split_angle_deg,
            rule1_only,
            counter,
            dense_budget,
            reserved_keys=reserved_keys,
        )

    if merge_cosurface:
        _claim_strips(vertices, current, surfaces, tol_mm)
        progress = True
        while progress and len(current) > 1:
            adjacency = _group_adjacency(current)
            current, surfaces, progress = _merge_groups(
                vertices, current, surfaces, adjacency, circles, tol_mm
            )

    result = tuple(current)
    fitted: dict[tuple[object, object], FaceSurface | None] = {}
    for index, group in enumerate(result):
        fitted[(group.face_id, group.component_id)] = surfaces[index]
    return result, fitted


def _fit_all_faces_pass(
    vertices: object,
    groups: list[FaceGroup],
    circles: object,
    decoded_surfaces: object,
    tol_mm: float,
    prior: dict[int, FaceSurface | None] | None = None,
    dense_budget: list[int] | None = None,
) -> tuple[list[FaceSurface | None], dict[int, set[int]]]:
    """Plane pass, then the Occam ladder on every non-planar group."""

    surfaces: list[FaceSurface | None] = []
    reused: set[int] = set()
    for index, group in enumerate(groups):
        cached = _UNSET if prior is None else prior.get(id(group), _UNSET)
        if cached is not _UNSET:
            surfaces.append(cached)  # type: ignore[arg-type]
            reused.add(index)
        else:
            surfaces.append(fit_plane_group(vertices, group, tol_mm=tol_mm))
    adjacency = _group_adjacency(groups)
    for index, group in enumerate(groups):
        if index in reused or surfaces[index] is not None:
            continue
        axes = _neighbor_axes(adjacency[index], surfaces)
        cylinder = fit_cylinder_group(
            vertices,
            group,
            neighbor_axes=axes,
            circles=circles,
            tol_mm=tol_mm,
            expand_neighbor_crosses=False,
        )
        surface = cylinder
        cone: FaceSurface | None = None
        sphere: FaceSurface | None = None
        if surface is None:
            cone = fit_cone_group(
                vertices,
                group,
                neighbor_axes=axes,
                tol_mm=tol_mm,
                expand_neighbor_crosses=False,
                _cylinder=cylinder,
            )
            surface = cone
        if surface is None:
            sphere = fit_sphere_group(
                vertices, group, tol_mm=tol_mm, _cylinder=cylinder, _cone=cone
            )
            surface = sphere
        if surface is None:
            surface = fit_torus_group(
                vertices,
                group,
                neighbor_axes=axes,
                tol_mm=tol_mm,
                expand_neighbor_crosses=False,
                _cylinder=cylinder,
                _cone=cone,
                _sphere=sphere,
            )
        if surface is None:
            surface = fit_revolution_group(
                vertices,
                group,
                neighbor_axes=axes,
                tol_mm=tol_mm,
                _plane=None,
                _cylinder=cylinder,
                _cone=cone,
                _sphere=sphere,
                _torus=surface,
            )
        if surface is None:
            surface = match_decoded_bspline_group(
                vertices,
                group,
                decoded_surfaces,
                tol_mm=tol_mm,
                dense_budget=dense_budget,
            )
        if surface is None:
            surface = fit_bspline_surface_group(
                vertices,
                group,
                tol_mm=tol_mm,
                _plane=None,
                _revolution=None,
            )
        surfaces[index] = surface
    return surfaces, adjacency


def fit_all_faces(
    vertices: object,
    groups: object,
    *,
    circles: object = (),
    decoded_surfaces: object = (),
    tol_mm: float = TOL_MM,
    split_angle_deg: float = 15.0,
    merge_cosurface: bool = True,
) -> tuple[tuple[FaceGroup, ...], dict[tuple[object, object], FaceSurface | None]]:
    """Fit every decoded face group along the full Occam ladder.

    Pass 1 claims planes.  Pass 2 walks the remaining groups in order
    ``CYLINDRICAL_SURFACE``, ``CONICAL_SURFACE``, ``SPHERICAL_SURFACE``,
    ``TOROIDAL_SURFACE`` and finally the decoded
    ``B_SPLINE_SURFACE_WITH_KNOTS`` records supplied by
    :func:`catpart.geometry.surface.decode_exact_surfaces`; a group never
    moves down the ladder once a simpler entity reproduces it.

    A group that fits nothing and contains an internal dihedral above
    ``split_angle_deg`` is partitioned along the sharp edges into
    ``record-subsplit`` components and re-fitted.  With
    ``merge_cosurface`` adjacent groups of the same entity (plane,
    cylinder, cone, sphere or torus) whose union refit stays inside
    ``tol_mm`` are folded into one ``record-merged`` group.  The return
    shape matches :func:`refine_face_groups`.
    """

    current = list(groups)  # type: ignore[arg-type]
    dense_budget = [BSPLINE_DENSE_RETRY_BUDGET]
    surfaces, _adjacency = _fit_all_faces_pass(
        vertices,
        current,
        circles,
        decoded_surfaces,
        tol_mm,
        dense_budget=dense_budget,
    )

    split_radians = math.radians(split_angle_deg)
    integer_ids = [
        group.component_id
        for group in current
        if isinstance(group.component_id, int)
        and not isinstance(group.component_id, bool)
    ]
    counter = [max(integer_ids, default=-1) + 1]
    split_groups: list[FaceGroup] = []
    changed = False
    for index, group in enumerate(current):
        if surfaces[index] is not None:
            split_groups.append(group)
            continue
        triangles, refs = _group_triangles(vertices, group)
        components = _split_components(triangles, refs, split_radians)
        if components is None:
            split_groups.append(group)
            continue
        changed = True
        valid_triangles = [
            triangle for triangle in group.triangles if len(triangle) == 3
        ]
        for suffix, component in enumerate(components):
            component_triangles = tuple(
                valid_triangles[position] for position in component
            )
            split_groups.append(
                FaceGroup(
                    face_id=group.face_id,
                    component_id=_next_component_id(
                        group.component_id, suffix, counter
                    ),
                    triangles=component_triangles,
                    provenance="record-subsplit",
                    stored_normal=group.stored_normal,
                    source_marker=group.source_marker,
                    source_offset=group.source_offset,
                    rgb=group.rgb,
                )
            )
    if changed:
        prior = {
            id(group): surfaces[index]
            for index, group in enumerate(current)
            if surfaces[index] is not None
        }
        current = split_groups
        surfaces, _adjacency = _fit_all_faces_pass(
            vertices,
            current,
            circles,
            decoded_surfaces,
            tol_mm,
            prior,
            dense_budget=dense_budget,
        )

    if merge_cosurface:
        progress = True
        while progress and len(current) > 1:
            adjacency = _group_adjacency(current)
            current, surfaces, progress = _merge_groups(
                vertices,
                current,
                surfaces,
                adjacency,
                circles,
                tol_mm,
                decoded_surfaces,
                dense_budget,
            )

    result = tuple(current)
    fitted: dict[tuple[object, object], FaceSurface | None] = {}
    for index, group in enumerate(result):
        fitted[(group.face_id, group.component_id)] = surfaces[index]
    return result, fitted
