"""Tensor-product B-spline evaluation and nearest-point helpers (cp-08c).

The exact-STEP contract (``exact_types.FaceSurface``) carries a
``B_SPLINE_SURFACE_WITH_KNOTS`` as a control net plus two knot lanes.
This module is the stdlib-only evaluator shared by the fitter
(``surface_fit.py``) and the emitter (``exact_solid.py``): it evaluates a
patch and its first partials, projects a point onto a patch, and projects
onto a B-spline curve (used by a surface-of-revolution meridian profile).

Knot lanes are stored as distinct knots plus their multiplicities, exactly
like STEP's ``B_SPLINE_SURFACE_WITH_KNOTS``.  The expanded knot vector is
rebuilt on demand.  Endpoints are clamped by contract (the fitter and the
decoder both use open uniform lanes), so ``t`` outside the domain is
clamped rather than extrapolated.

The nearest-point projection uses a deterministic coarse parameter scan
followed by a Gauss-Newton refinement of the two orthogonality equations
``(S(u,v) - p) . S_u = 0`` and ``(S(u,v) - p) . S_v = 0``.  It is the
fallback for decoded patches, whose parameter frame is unknown; a fitted
patch carries a ``frame`` so the emitter uses its exact graph
parameterization instead of this search.
"""

from __future__ import annotations

import collections
import functools
import math

from catpart.brep.spline_kernels import basis_derivatives_kernel, jet_kernel

__all__ = [
    "basis",
    "basis_row",
    "curve_derivative",
    "curve_derivative_2d",
    "curve_evaluate",
    "curve_evaluate_2d",
    "curve_nearest_2d",
    "expand_knots",
    "find_span",
    "greville_abscissae",
    "open_uniform_knots",
    "surface_derivatives",
    "surface_evaluate",
    "surface_nearest",
    "surface_normal",
]

Point2 = tuple[float, float]
Point3 = tuple[float, float, float]


def _dot(a: Point3, b: Point3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a: Point3, b: Point3) -> Point3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _unit(value: Point3) -> Point3 | None:
    length = math.sqrt(_dot(value, value))
    if length <= 1e-15:
        return None
    return (value[0] / length, value[1] / length, value[2] / length)


def expand_knots(knots, multiplicities) -> tuple[float, ...]:
    """Expand distinct knots plus multiplicities into the full lane.

    Memoized on the lane's values: every surface evaluation expands both
    lanes, and a projection onto a long decoded patch evaluates it
    hundreds of times (N-476).  The result is the same tuple either way.
    """
    return _expand_knots(tuple(knots), tuple(multiplicities))


@functools.lru_cache(maxsize=256)
def _expand_knots(knots: tuple, multiplicities: tuple) -> tuple[float, ...]:
    expanded: list[float] = []
    for knot, multiplicity in zip(knots, multiplicities):
        for _ in range(int(multiplicity)):
            expanded.append(float(knot))
    return tuple(expanded)


def open_uniform_knots(
    control_count: int, degree: int
) -> tuple[tuple[float, ...], tuple[int, ...]]:
    """Clamped open uniform knots on ``[0, 1]`` for ``control_count`` poles.

    Returns ``(distinct_knots, multiplicities)``; the multiplicity sum is
    ``control_count + degree + 1`` and every interior knot has multiplicity
    one, which is the contract the STEP writer validates.
    """
    if control_count < degree + 1:
        raise ValueError("control_count must be at least degree + 1")
    interior = control_count - degree - 1
    knots = [0.0]
    multiplicities = [degree + 1]
    for index in range(1, interior + 1):
        knots.append(index / (interior + 1))
        multiplicities.append(1)
    knots.append(1.0)
    multiplicities.append(degree + 1)
    return tuple(knots), tuple(multiplicities)


def greville_abscissae(
    knots, multiplicities, degree: int
) -> tuple[float, ...]:
    """Greville abscissae of a knot lane (``control_count`` values)."""
    expanded = expand_knots(knots, multiplicities)
    control_count = len(expanded) - degree - 1
    values: list[float] = []
    for index in range(control_count):
        values.append(
            sum(expanded[index + 1 : index + degree + 1]) / float(degree)
        )
    return tuple(values)


def find_span(
    control_count: int, degree: int, parameter: float, knots
) -> int:
    """Knot span index ``i`` with ``knots[i] <= parameter < knots[i + 1]``."""
    last = control_count - 1
    if parameter >= knots[last + 1]:
        return last
    if parameter <= knots[degree]:
        return degree
    low = degree
    high = last + 1
    middle = (low + high) // 2
    while parameter < knots[middle] or parameter >= knots[middle + 1]:
        if parameter < knots[middle]:
            high = middle
        else:
            low = middle
        middle = (low + high) // 2
    return middle


def basis(
    span: int, parameter: float, degree: int, knots
) -> tuple[int, list[float]]:
    """Non-zero B-spline basis values at ``parameter`` for ``span``.

    Returns ``(span - degree, values)`` with ``len(values) == degree + 1``.
    """
    values = [0.0] * (degree + 1)
    left = [0.0] * (degree + 1)
    right = [0.0] * (degree + 1)
    values[0] = 1.0
    for order in range(1, degree + 1):
        left[order] = parameter - knots[span + 1 - order]
        right[order] = knots[span + order] - parameter
        saved = 0.0
        for index in range(order):
            denominator = right[index + 1] + left[order - index]
            temporary = values[index] / denominator if denominator else 0.0
            values[index] = saved + right[index + 1] * temporary
            saved = left[order - index] * temporary
        values[order] = saved
    return span - degree, values


def _basis_derivatives(
    span: int, parameter: float, degree: int, knots, max_order: int = 2
) -> tuple[int, list[list[float]]]:
    """Non-zero B-spline basis values and derivatives up to ``max_order``.

    Implements Algorithm A2.3 (``DersBasisFuns``) from Piegl & Tiller,
    *The NURBS Book*.  Returns ``(first_control_index, ders)`` where
    ``ders[k][j]`` is the ``k``-th derivative of basis function
    ``first_control_index + j`` for ``0 <= k <= max_order``.
    """
    p = degree
    if p == 3:
        l1 = parameter - knots[span]
        r1 = knots[span + 1] - parameter
        l2 = parameter - knots[span - 1]
        r2 = knots[span + 2] - parameter
        l3 = parameter - knots[span - 2]
        r3 = knots[span + 3] - parameter
        d1_0 = r1 + l1
        inv1 = 1.0 / d1_0 if d1_0 else 0.0
        n01 = r1 * inv1
        n11 = l1 * inv1
        d2_0 = r1 + l2
        d2_1 = r2 + l1
        t0 = n01 / d2_0 if d2_0 else 0.0
        t1 = n11 / d2_1 if d2_1 else 0.0
        n02 = r1 * t0
        n12 = l2 * t0 + r2 * t1
        n22 = l1 * t1
        d3_0 = r1 + l3
        d3_1 = r2 + l2
        d3_2 = r3 + l1
        q0 = n02 / d3_0 if d3_0 else 0.0
        q1 = n12 / d3_1 if d3_1 else 0.0
        q2 = n22 / d3_2 if d3_2 else 0.0
        b = [r1 * q0, l3 * q0 + r2 * q1, l2 * q1 + r3 * q2, l1 * q2]
        if max_order == 0:
            return span - 3, [b]
        db = [-3.0 * q0, 3.0 * (q0 - q1), 3.0 * (q1 - q2), 3.0 * q2]
        if max_order == 1:
            return span - 3, [b, db]
        s0 = -t0 / d3_0 if d3_0 else 0.0
        s1 = (t0 - t1) / d3_1 if d3_1 else 0.0
        s2 = t1 / d3_2 if d3_2 else 0.0
        d2b = [-6.0 * s0, 6.0 * (s0 - s1), 6.0 * (s1 - s2), 6.0 * s2]
        if max_order == 2:
            return span - 3, [b, db, d2b]
    return basis_derivatives_kernel(p, max_order)(span, parameter, knots)


def basis_row(
    knots, multiplicities, degree: int, parameter: float
) -> tuple[int, tuple[float, ...], float]:
    """The non-zero B-spline basis row at ``parameter``.

    Returns ``(first_control_index, values, clamped_parameter)`` where
    ``values[i]`` multiplies control point ``first_control_index + i``.
    """
    expanded = expand_knots(knots, multiplicities)
    control_count = len(expanded) - degree - 1
    low = expanded[degree]
    high = expanded[control_count]
    parameter = min(high, max(low, float(parameter)))
    span = find_span(control_count, degree, parameter, expanded)
    start, values = basis(span, parameter, degree, expanded)
    return start, tuple(values), parameter


def _curve_row(params: dict, parameter: float):
    control = params["control_points"]
    degree = int(params["degree"])
    knots = expand_knots(params["knots"], params["multiplicities"])
    control_count = len(control)
    low = knots[degree]
    high = knots[control_count]
    parameter = min(high, max(low, float(parameter)))
    span = find_span(control_count, degree, parameter, knots)
    start, values = basis(span, parameter, degree, knots)
    return start, values, knots


def curve_evaluate(params: dict, parameter: float) -> Point3:
    """Evaluate a 3D B-spline curve at ``parameter``."""
    control = params["control_points"]
    start, values, _knots = _curve_row(params, parameter)
    point = (0.0, 0.0, 0.0)
    for offset, value in enumerate(values):
        if value == 0.0:
            continue
        pole = control[start + offset]
        point = (
            point[0] + value * float(pole[0]),
            point[1] + value * float(pole[1]),
            point[2] + value * float(pole[2]),
        )
    return point


def _curve_row_generic(control, degree: int, knots, parameter: float):
    control_count = len(control)
    low = knots[degree]
    high = knots[control_count]
    parameter = min(high, max(low, float(parameter)))
    span = find_span(control_count, degree, parameter, knots)
    start, values = basis(span, parameter, degree, knots)
    return start, values, parameter


def curve_evaluate_2d(params: dict, parameter: float) -> tuple[float, float]:
    """Evaluate a 2D B-spline curve at ``parameter``."""
    control = params["control_points"]
    start, values, _knots = _curve_row(params, parameter)
    x = y = 0.0
    for offset, value in enumerate(values):
        if value == 0.0:
            continue
        pole = control[start + offset]
        x += value * float(pole[0])
        y += value * float(pole[1])
    return x, y


def curve_derivative(params: dict, parameter: float) -> Point3:
    """First derivative of a 3D B-spline curve (central difference)."""
    knots = expand_knots(params["knots"], params["multiplicities"])
    degree = int(params["degree"])
    control_count = len(params["control_points"])
    low = knots[degree]
    high = knots[control_count]
    span = high - low
    step = max(1e-9, 1e-6 * span)
    center = min(high, max(low, float(parameter)))
    left = max(low, center - step)
    right = min(high, center + step)
    if right <= left:
        return (0.0, 0.0, 0.0)
    high_point = curve_evaluate(params, right)
    low_point = curve_evaluate(params, left)
    inverse = 1.0 / (right - left)
    return (
        (high_point[0] - low_point[0]) * inverse,
        (high_point[1] - low_point[1]) * inverse,
        (high_point[2] - low_point[2]) * inverse,
    )


def curve_derivative_2d(params: dict, parameter: float) -> tuple[float, float]:
    """First derivative of a 2D B-spline curve (central difference)."""
    knots = expand_knots(params["knots"], params["multiplicities"])
    degree = int(params["degree"])
    control_count = len(params["control_points"])
    low = knots[degree]
    high = knots[control_count]
    span = high - low
    step = max(1e-9, 1e-6 * span)
    center = min(high, max(low, float(parameter)))
    left = max(low, center - step)
    right = min(high, center + step)
    if right <= left:
        return (0.0, 0.0)
    high_point = curve_evaluate_2d(params, right)
    low_point = curve_evaluate_2d(params, left)
    inverse = 1.0 / (right - left)
    return (
        (high_point[0] - low_point[0]) * inverse,
        (high_point[1] - low_point[1]) * inverse,
    )


def _curve_nearest_2d(
    control: list[Point2], degree: int, knots, parameter: float, point: Point2
) -> tuple[float, Point2, Point2, float]:
    start, values, clamped = _curve_row_generic(
        control, degree, knots, parameter
    )
    qx = qy = 0.0
    for offset, value in enumerate(values):
        pole = control[start + offset]
        qx += value * pole[0]
        qy += value * pole[1]
    distance = math.hypot(qx - point[0], qy - point[1])
    return clamped, (qx, qy), (0.0, 0.0), distance


def curve_nearest_2d(
    params: dict, point: Point2, *, samples: int = 48
) -> tuple[float, Point2, Point2, float]:
    """Nearest point on a 2D B-spline curve.

    Returns ``(parameter, point, unit_tangent, distance)``.  A coarse scan
    locates the basin, then a golden-section search on the squared distance
    refines it; the tangent is taken from the analytic control polygon
    difference at the returned parameter via a central difference.
    """
    knots = expand_knots(params["knots"], params["multiplicities"])
    degree = int(params["degree"])
    control = [
        (float(pole[0]), float(pole[1])) for pole in params["control_points"]
    ]
    control_count = len(control)
    low = knots[degree]
    high = knots[control_count]
    if not high > low:
        raise ValueError("curve domain is empty")
    count = max(8, int(samples))
    best_parameter = low
    best_distance = math.inf
    for index in range(count + 1):
        parameter = low + (high - low) * index / count
        _value, _q, _tangent, distance = _curve_nearest_2d(
            control, degree, knots, parameter, point
        )
        if distance < best_distance:
            best_distance = distance
            best_parameter = parameter
    step = (high - low) / count
    left = max(low, best_parameter - step)
    right = min(high, best_parameter + step)
    for _ in range(40):
        third = (right - left) / 3.0
        first = left + third
        second = right - third
        _v1, _q1, _t1, d1 = _curve_nearest_2d(
            control, degree, knots, first, point
        )
        _v2, _q2, _t2, d2 = _curve_nearest_2d(
            control, degree, knots, second, point
        )
        if d1 <= d2:
            right = second
        else:
            left = first
    parameter = 0.5 * (left + right)
    parameter, q, _tangent, distance = _curve_nearest_2d(
        control, degree, knots, parameter, point
    )
    step = max(1e-9, 1e-6 * (high - low))
    before = max(low, parameter - step)
    after = min(high, parameter + step)
    _v0, q_before, _t0, _d0 = _curve_nearest_2d(
        control, degree, knots, before, point
    )
    _v1, q_after, _t1, _d1 = _curve_nearest_2d(
        control, degree, knots, after, point
    )
    tx = q_after[0] - q_before[0]
    ty = q_after[1] - q_before[1]
    length = math.hypot(tx, ty)
    tangent = (tx / length, ty / length) if length > 1e-15 else (1.0, 0.0)
    return parameter, q, tangent, distance


class _Patch:
    """One B-spline patch with its knot lanes, domain and scans ready.

    A projection evaluates the same patch thousands of times.  The patch keeps
    what does not depend on the projected point: the expanded lanes, the
    domain, the samples of each coarse scan, and the projections already done
    (an edge asks again for the point where its last step ended).
    """

    __slots__ = (
        "control", "weights", "u_degree", "v_degree", "u_knots", "v_knots",
        "u_low", "u_high", "v_low", "v_high", "_cells", "_scans", "nearest",
        "_tiles",
        "_jets", "_u_ders", "_v_ders",
    )

    def __init__(self, params: dict) -> None:
        self.control = control = params["control_points"]
        self.weights = params.get("weights")
        self.u_degree = int(params["u_degree"])
        self.v_degree = int(params["v_degree"])
        self.u_knots = expand_knots(params["u_knots"], params["u_multiplicities"])
        self.v_knots = expand_knots(params["v_knots"], params["v_multiplicities"])
        self.u_low = self.u_knots[self.u_degree]
        self.u_high = self.u_knots[len(control)]
        self.v_low = self.v_knots[self.v_degree]
        self.v_high = self.v_knots[len(control[0])]
        self._cells: dict[int, list[tuple[float, ...]]] = {}
        #: Answers of :func:`surface_nearest`, by point and options.
        self.nearest: dict[tuple, tuple[float, float, Point3, float]] = {}
        self._scans: dict[tuple[int, int], list[tuple[float, float, Point3]]] = {}
        self._tiles: dict[tuple[int, int], list[tuple]] = {}
        #: Answers of :meth:`jet` and the derivative rows behind them, without
        #: and with second partials.  A projection comes back to the same
        #: parameters often: the next step of an edge starts where this ended.
        self._jets: tuple[dict, dict] = ({}, {})
        self._u_ders: tuple[dict, dict] = ({}, {})
        self._v_ders: tuple[dict, dict] = ({}, {})

    def u_row(self, u: float) -> tuple[int, list[float]]:
        u = min(self.u_high, max(self.u_low, float(u)))
        span = find_span(len(self.control), self.u_degree, u, self.u_knots)
        return basis(span, u, self.u_degree, self.u_knots)

    def v_row(self, v: float) -> tuple[int, list[float]]:
        v = min(self.v_high, max(self.v_low, float(v)))
        span = find_span(len(self.control[0]), self.v_degree, v, self.v_knots)
        return basis(span, v, self.v_degree, self.v_knots)

    def u_ders(self, u: float, max_order: int = 2) -> tuple[int, list[list[float]]]:
        u = min(self.u_high, max(self.u_low, float(u)))
        span = find_span(len(self.control), self.u_degree, u, self.u_knots)
        return _basis_derivatives(span, u, self.u_degree, self.u_knots, max_order)

    def v_ders(self, v: float, max_order: int = 2) -> tuple[int, list[list[float]]]:
        v = min(self.v_high, max(self.v_low, float(v)))
        span = find_span(len(self.control[0]), self.v_degree, v, self.v_knots)
        return _basis_derivatives(span, v, self.v_degree, self.v_knots, max_order)

    def combine(
        self, u_row: tuple[int, list[float]], v_row: tuple[int, list[float]]
    ) -> Point3:
        """The patch point of two basis rows."""
        cells = self._cells
        weights = self.weights
        u_start, u_values = u_row
        v_start, v_values = v_row
        v_stop = v_start + len(v_values)
        cubic = len(v_values) == 4
        if cubic:
            b0, b1, b2, b3 = v_values
        x = y = z = denominator = 0.0
        for i, u_value in enumerate(u_values, u_start):
            if u_value == 0.0:
                continue
            row = cells.get(i)
            if row is None:
                poles = self.control[i]
                row = cells[i] = (
                    [(p[0], p[1], p[2]) for p in poles]
                    if weights is None
                    else [(p[0], p[1], p[2], w) for p, w in zip(poles, weights[i])]
                )
            if cubic:
                # The loops below, written out for the usual degree: the same
                # sums in the same order, so the same bits.
                if weights is None:
                    (px, py, pz), (qx, qy, qz), (rx, ry, rz), (sx, sy, sz) = row[
                        v_start:v_stop
                    ]
                    e, f = u_value * b0, u_value * b1
                    g, h = u_value * b2, u_value * b3
                else:
                    (px, py, pz, pw), (qx, qy, qz, qw), (rx, ry, rz, rw), (
                        sx, sy, sz, sw,
                    ) = row[v_start:v_stop]
                    e, f = u_value * b0 * pw, u_value * b1 * qw
                    g, h = u_value * b2 * rw, u_value * b3 * sw
                    denominator = denominator + e + f + g + h
                x = x + e * px + f * qx + g * rx + h * sx
                y = y + e * py + f * qy + g * ry + h * sy
                z = z + e * pz + f * qz + g * rz + h * sz
                continue
            if weights is None:
                for v_value, (px, py, pz) in zip(v_values, row[v_start:v_stop]):
                    if v_value == 0.0:
                        continue
                    weight = u_value * v_value
                    x += weight * px
                    y += weight * py
                    z += weight * pz
            else:
                for v_value, (px, py, pz, w) in zip(v_values, row[v_start:v_stop]):
                    if v_value == 0.0:
                        continue
                    weight = u_value * v_value * w
                    denominator += weight
                    x += weight * px
                    y += weight * py
                    z += weight * pz
        if denominator > 0.0:
            return (x / denominator, y / denominator, z / denominator)
        return (x, y, z)

    def evaluator(self):
        """``evaluate(u, v)`` that remembers the rows and points it computed.

        The steps of one refinement ask for the same few parameters many
        times.  Use one evaluator per refinement, so that it stays small.
        """
        u_rows: dict[float, tuple[int, list[float]]] = {}
        v_rows: dict[float, tuple[int, list[float]]] = {}
        known: dict[tuple[float, float], Point3] = {}

        def evaluate(u: float, v: float) -> Point3:
            key = (u, v)
            found = known.get(key)
            if found is None:
                u_row = u_rows.get(u)
                if u_row is None:
                    u_row = u_rows[u] = self.u_row(u)
                v_row = v_rows.get(v)
                if v_row is None:
                    v_row = v_rows[v] = self.v_row(v)
                found = known[key] = self.combine(u_row, v_row)
            return found

        return evaluate

    def scan(self, u_count: int, v_count: int) -> list[tuple[float, float, Point3]]:
        """``(u, v, point)`` of a uniform scan of the domain, u outermost."""
        samples = self._scans.get((u_count, v_count))
        if samples is None:
            evaluate = self.evaluator()
            u_low, u_high = self.u_low, self.u_high
            v_low, v_high = self.v_low, self.v_high
            samples = []
            for i in range(u_count + 1):
                u = u_low + (u_high - u_low) * i / u_count
                for j in range(v_count + 1):
                    v = v_low + (v_high - v_low) * j / v_count
                    samples.append((u, v, evaluate(u, v)))
            self._scans[u_count, v_count] = samples
        return samples

    def jet(
        self, u: float, v: float, *, second: bool = False
    ) -> tuple[Point3, ...]:
        """Single-pass analytic surface point, first partials, and optional second partials.

        Returns ``(S, S_u, S_v)`` when ``second=False`` and
        ``(S, S_u, S_v, S_uu, S_uv, S_vv)`` when ``second=True``.
        """
        jets = self._jets[second]
        key = (u, v)
        found = jets.get(key)
        if found is not None:
            return found
        max_order = 2 if second else 1
        u_rows = self._u_ders[second]
        u_row = u_rows.get(u)
        if u_row is None:
            if len(u_rows) >= _JET_CACHE_SIZE:
                u_rows.clear()
            u_row = u_rows[u] = self.u_ders(u, max_order)
        v_rows = self._v_ders[second]
        v_row = v_rows.get(v)
        if v_row is None:
            if len(v_rows) >= _JET_CACHE_SIZE:
                v_rows.clear()
            v_row = v_rows[v] = self.v_ders(v, max_order)
        u_start, u_d = u_row
        v_start, v_d = v_row
        weights = self.weights
        kernel = jet_kernel(len(u_d[0]), len(v_d[0]), weights is not None, second)
        if len(jets) >= _JET_CACHE_SIZE:
            jets.clear()
        found = jets[key] = kernel(
            self._cells, self.control, weights, u_start, u_d, v_start, v_d
        )
        return found

    def derivatives(self, u: float, v: float) -> tuple[Point3, Point3]:
        _point, su, sv = self.jet(u, v)
        return su, sv


#: Patches kept between calls: sized for multi-face B-spline parts so face
#: switches do not evict scan grids and nearest-point caches.
_PATCH_CACHE_SIZE = 128
#: Projections and scan samples kept for patches that have left that cache.  A
#: part with more patches than the cache holds would otherwise project the same
#: points again each time it comes back to a patch.
_RETIRED_LIMIT = 600_000
#: Jets and derivative rows kept per patch, likewise.
_JET_CACHE_SIZE = 2_048
#: Projections kept per patch before the store starts again from empty.
_NEAREST_CACHE_SIZE = 20_000
_PATCH_FIELDS = (
    "control_points", "weights", "u_degree", "v_degree",
    "u_knots", "v_knots", "u_multiplicities", "v_multiplicities",
)
_patches: collections.OrderedDict[tuple[int, ...], tuple[tuple, _Patch]] = (
    collections.OrderedDict()
)
#: ``(fields, size, nearest, scans)`` of patches that left ``_patches``.
_retired: collections.OrderedDict[tuple[int, ...], tuple] = collections.OrderedDict()
_retired_size = 0


def _retire(key: tuple[int, ...], fields: tuple, patch: _Patch) -> None:
    global _retired_size
    # At least one, so that patches that kept nothing count too.
    size = max(1, len(patch.nearest) + sum(map(len, patch._scans.values())))
    _retired[key] = (fields, size, patch.nearest, patch._scans)
    _retired_size += size
    while _retired_size > _RETIRED_LIMIT:
        _retired_size -= _retired.popitem(last=False)[1][1]


def is_frozen(value) -> bool:
    if isinstance(value, tuple):
        return all(is_frozen(item) for item in value)
    return value is None or isinstance(value, (int, float))


def _patch(params: dict) -> _Patch:
    """The :class:`_Patch` of ``params``, kept while its fields are the same.

    A field counts as the same only when it is the same object, and only
    patches made of tuples are kept, so a caller that edits a list never gets
    a stale answer.
    """
    fields = tuple(params.get(name) for name in _PATCH_FIELDS)
    # An entry holds its fields, so none of these ids is used again before the
    # entry is gone.
    key = tuple(map(id, fields))
    kept = _patches.get(key)
    if kept is not None:
        _patches.move_to_end(key)
        return kept[1]
    patch = _Patch(params)
    if is_frozen(fields):
        global _retired_size
        old = _retired.pop(key, None)
        if old is not None:
            _retired_size -= old[1]
            patch.nearest, patch._scans = old[2], old[3]
        _patches[key] = (fields, patch)
        if len(_patches) > _PATCH_CACHE_SIZE:
            gone, (gone_fields, gone_patch) = _patches.popitem(last=False)
            _retire(gone, gone_fields, gone_patch)
    return patch


def surface_evaluate(params: dict, u: float, v: float) -> Point3:
    """Evaluate a tensor-product B-spline surface at ``(u, v)``.

    A rational net is evaluated in homogeneous coordinates (the weight
    grid mirrors the control grid) so decoded ``RATIONAL_B_SPLINE``
    patches keep the same distance/orientation semantics as the fitted
    non-rational ones.
    """
    patch = _patch(params)
    return patch.combine(patch.u_row(u), patch.v_row(v))


def surface_derivatives(
    params: dict, u: float, v: float
) -> tuple[Point3, Point3]:
    """Analytic first partials ``(S_u, S_v)``."""
    patch = _patch(params)
    return patch.derivatives(u, v)


def _newton_terms(
    jet: tuple[Point3, ...], point: Point3
) -> tuple[float, float, float, float, float]:
    """``(f1, f2, j11, j12, j22)`` of the two orthogonality equations.

    The dot products are written out: this runs once per Newton step.
    """
    (sx, sy, sz), (ax, ay, az), (bx, by, bz), suu, suv, svv = jet
    dx, dy, dz = sx - point[0], sy - point[1], sz - point[2]
    return (
        dx * ax + dy * ay + dz * az,
        dx * bx + dy * by + dz * bz,
        (ax * ax + ay * ay + az * az) + (dx * suu[0] + dy * suu[1] + dz * suu[2]),
        (ax * bx + ay * by + az * bz) + (dx * suv[0] + dy * suv[1] + dz * suv[2]),
        (bx * bx + by * by + bz * bz) + (dx * svv[0] + dy * svv[1] + dz * svv[2]),
    )


def _surface_nearest_once(
    patch: _Patch, point: Point3, u: float, v: float
) -> tuple[float, float, float]:
    u_low, u_high = patch.u_low, patch.u_high
    v_low, v_high = patch.v_low, patch.v_high
    u_span = u_high - u_low
    v_span = v_high - v_low
    if u_span > 0.0 and v_span > 0.0:
        max_step = 0.25 * max(u_span, v_span)
        last_step_u = math.inf
        last_step_v = math.inf
        stopped_early = False
        for _ in range(8):
            f1, f2, j11, j12, j22 = _newton_terms(
                patch.jet(u, v, second=True), point
            )
            determinant = j11 * j22 - j12 * j12
            if abs(determinant) <= 1e-18:
                stopped_early = True
                break
            step_u = (-f1 * j22 + f2 * j12) / determinant
            step_v = (-f2 * j11 + f1 * j12) / determinant
            if abs(step_u) > max_step:
                step_u = math.copysign(max_step, step_u)
            if abs(step_v) > max_step:
                step_v = math.copysign(max_step, step_v)
            u_next = min(u_high, max(u_low, u + step_u))
            v_next = min(v_high, max(v_low, v + step_v))
            if u_next == u and v_next == v:
                stopped_early = True
                break  # a fixed point: every later step repeats this one
            last_step_u = abs(u_next - u)
            last_step_v = abs(v_next - v)
            u, v = u_next, v_next
        if (
            not stopped_early
            and last_step_u < 1e-2 * u_span
            and last_step_v < 1e-2 * v_span
        ):
            # Already inside the local quadratic basin: one polish step finishes
            # the last digits without moving to a different basin.
            f1, f2, j11, j12, j22 = _newton_terms(
                patch.jet(u, v, second=True), point
            )
            determinant = j11 * j22 - j12 * j12
            if abs(determinant) > 1e-18:
                step_u = (-f1 * j22 + f2 * j12) / determinant
                step_v = (-f2 * j11 + f1 * j12) / determinant
                if abs(step_u) <= last_step_u and abs(step_v) <= last_step_v:
                    u = min(u_high, max(u_low, u + step_u))
                    v = min(v_high, max(v_low, v + step_v))
    x, y, z = patch.combine(patch.u_row(u), patch.v_row(v))
    dx, dy, dz = x - point[0], y - point[1], z - point[2]
    return u, v, math.sqrt(dx * dx + dy * dy + dz * dz)


#: Coarse-scan samples per knot span when ``surface_nearest`` is asked
#: for span seeds (N-476).
SEEDS_PER_SPAN = 2

#: With span seeds, the refinement starts from this many of the nearest
#: coarse samples and keeps the closest result (N-476).
SPAN_SEED_REFINES = 4

#: With span seeds, the per-span retry runs only when the fixed scan
#: leaves the point farther than this from the patch.  A speed gate, not
#: a tolerance: the retry keeps the closer of the two answers (N-476).
SPAN_SEED_RETRY_MM = 1.0e-4


def _domain_spans(knots: list[float], low: float, high: float) -> int:
    """Number of non-empty knot spans inside ``[low, high]``."""
    distinct = sorted({knot for knot in knots if low <= knot <= high})
    return max(1, len(distinct) - 1)


#: Scan samples per side of one tile of :func:`_nearest_samples`.
_TILE = 8


def _scan_tiles(patch: _Patch, u_count: int, v_count: int) -> list[tuple]:
    """The ``(u_count, v_count)`` scan cut into tiles, each with its box."""
    tiles = patch._tiles.get((u_count, v_count))
    if tiles is None:
        samples = patch.scan(u_count, v_count)
        width = v_count + 1
        tiles = []
        for row in range(0, u_count + 1, _TILE):
            rows = range(row, min(row + _TILE, u_count + 1))
            for column in range(0, width, _TILE):
                end = min(column + _TILE, width)
                members = [s for i in rows for s in samples[i * width + column:i * width + end]]
                xs, ys, zs = zip(*(point for _u, _v, point in members))
                box = (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))
                tiles.append((box, members))
        patch._tiles[u_count, v_count] = tiles
    return tiles


def _nearest_samples(
    patch: _Patch, point: Point3, u_count: int, v_count: int, wanted: int
) -> list[tuple[float, float, float]]:
    """The first ``wanted`` of the sorted ``(distance, u, v)`` of a scan.

    A tile whose box is farther than the ``wanted``-th sample holds none of
    them.  Rounded subtraction, squares and sums keep their order, so the
    distance to a box is never above the distance to a sample inside it.
    """
    px, py, pz = point
    order = []
    for index, ((x0, x1, y0, y1, z0, z1), _members) in enumerate(
        tiles := _scan_tiles(patch, u_count, v_count)
    ):
        dx = x0 - px if px < x0 else x1 - px if px > x1 else 0.0
        dy = y0 - py if py < y0 else y1 - py if py > y1 else 0.0
        dz = z0 - pz if pz < z0 else z1 - pz if pz > z1 else 0.0
        order.append((dx * dx + dy * dy + dz * dz, index))
    order.sort()
    nearest = [math.inf] * wanted  # squared distances, ascending
    limit = math.inf
    kept: list[tuple[float, float, float]] = []
    for bound, index in order:
        if bound > limit:
            break
        for u, v, (x, y, z) in tiles[index][1]:
            dx, dy, dz = x - px, y - py, z - pz
            square = dx * dx + dy * dy + dz * dz
            if square <= limit:
                kept.append((square, u, v))
                if square < nearest[-1]:
                    nearest[-1] = square
                    nearest.sort()
                    # Squares this close can give one square root.
                    limit = nearest[-1] * (1.0 + 1e-12)
    sqrt = math.sqrt
    return sorted((sqrt(square), u, v) for square, u, v in kept)[:wanted]


def _span_seed_nearest(
    patch: _Patch,
    point: Point3,
    found: tuple[float, float, float],
    count: int,
    descend: bool = False,
) -> tuple[float, float, float]:
    """Retry a projection from the nearest samples of a per-span scan."""
    u_spans = _domain_spans(patch.u_knots, patch.u_low, patch.u_high)
    v_spans = _domain_spans(patch.v_knots, patch.v_low, patch.v_high)
    u_count = max(count, SEEDS_PER_SPAN * u_spans)
    v_count = max(count, SEEDS_PER_SPAN * v_spans)
    seeds = _nearest_samples(patch, point, u_count, v_count, SPAN_SEED_REFINES)
    for _seed_distance, seed_u, seed_v in seeds:
        u, v, distance = _surface_nearest_once(patch, point, seed_u, seed_v)
        if distance < found[0]:
            found = (distance, u, v)
    if descend and found[0] > SPAN_SEED_RETRY_MM:
        starts = (found, *seeds)
        nearer = min(_descend(patch, point, start) for start in starts)
        # The last digits stay as they were: only another place counts.
        if nearer[0] < found[0] - SPAN_SEED_RETRY_MM:
            found = nearer
    distance, u, v = found
    return u, v, distance


def _descend(
    patch: _Patch, point: Point3, found: tuple[float, float, float]
) -> tuple[float, float, float]:
    """Damped Gauss-Newton from ``found``: each step ends closer, or there is none.

    ``_surface_nearest_once`` takes at most eight steps and limits both
    parameters by the longer side of the domain.  On a patch 0.08 by 1500 that
    can go from border to border and stop off the surface (dyn-918).
    """
    distance, u, v = found
    damping = 1e-3
    need_jet = True
    a0 = b0 = c0 = f1_0 = f2_0 = 0.0
    for _ in range(60):
        if need_jet:
            sample, su, sv = patch.jet(u, v)
            delta = _sub(sample, point)
            a0, b0, c0 = _dot(su, su), _dot(su, sv), _dot(sv, sv)
            f1_0, f2_0 = _dot(delta, su), _dot(delta, sv)
            # At a border, a parameter that would go out stays.
            if (u <= patch.u_low and f1_0 > 0.0) or (u >= patch.u_high and f1_0 < 0.0):
                b0 = f1_0 = 0.0
            if (v <= patch.v_low and f2_0 > 0.0) or (v >= patch.v_high and f2_0 < 0.0):
                b0 = f2_0 = 0.0
            need_jet = False
        a, b, c = a0 * (1.0 + damping), b0, c0 * (1.0 + damping)
        determinant = a * c - b * b
        if determinant <= 0.0:
            break
        u_next = u - (f1_0 * c - f2_0 * b) / determinant
        v_next = v - (f2_0 * a - f1_0 * b) / determinant
        u_next = min(patch.u_high, max(patch.u_low, u_next))
        v_next = min(patch.v_high, max(patch.v_low, v_next))
        next_sample = patch.combine(patch.u_row(u_next), patch.v_row(v_next))
        delta = _sub(next_sample, point)
        closer = math.sqrt(_dot(delta, delta))
        if closer < distance:
            done = distance - closer <= 1e-12
            distance, u, v = closer, u_next, v_next
            damping = max(damping * 0.1, 1e-12)
            need_jet = True
            if done:
                break
        else:
            damping *= 10.0
            if damping > 1e6:
                break
    return distance, u, v


def surface_nearest(
    params: dict,
    point: Point3,
    *,
    grid: int = 6,
    span_seeds: bool = False,
    descend: bool = False,
) -> tuple[float, float, Point3, float]:
    """Project ``point`` onto a patch.

    Returns ``(u, v, point_on_surface, distance)``.  The coarse scan is
    deterministic; the Gauss-Newton stage keeps the parameter inside the
    patch domain, so a point outside the trim still projects to the
    closest boundary parameter, never to an extrapolated sheet.

    The scan is ``grid`` steps in each direction.  On a long patch (a
    40-span harness tube) that seeds the refinement in the wrong basin
    and the point lands on the far side of the tube.  With
    ``span_seeds``, a result farther than ``SPAN_SEED_RETRY_MM`` is
    retried from the ``SPAN_SEED_REFINES`` nearest samples of a scan
    with at least ``SEEDS_PER_SPAN`` steps per knot span, and the closest
    answer is kept (N-476).  ``descend`` lets that retry go on with
    :func:`_descend`.  Only the check of a face against a stored patch asks
    for it: an edge that lands on another place of the patch can move, and
    two exact parts were lost that way (#1254).
    """
    patch = _patch(params)
    count = max(3, int(grid))
    key = (tuple(point), count, bool(span_seeds), bool(descend))
    known = patch.nearest.get(key)
    if known is not None:
        return known
    best = (math.inf, patch.u_low, patch.v_low)
    px, py, pz = point
    sqrt = math.sqrt
    for u, v, (x, y, z) in patch.scan(count, count):
        dx, dy, dz = x - px, y - py, z - pz
        distance = sqrt(dx * dx + dy * dy + dz * dz)
        if distance < best[0]:
            best = (distance, u, v)
    _distance, u, v = best
    u, v, distance = _surface_nearest_once(patch, point, u, v)
    if span_seeds and distance > SPAN_SEED_RETRY_MM:
        u, v, distance = _span_seed_nearest(patch, point, (distance, u, v), count, descend)
    result = (u, v, patch.combine(patch.u_row(u), patch.v_row(v)), distance)
    if len(patch.nearest) >= _NEAREST_CACHE_SIZE:
        patch.nearest.clear()
    patch.nearest[key] = result
    return result


#: A side of a patch is one point when it is this much shorter than the other
#: lane, and its normal is taken this share of the way to the middle.
SINGULAR_RATIO = 1e-6
SINGULAR_STEP = 1e-3


def surface_normal(params: dict, u: float, v: float) -> Point3 | None:
    """The unit normal of a patch, also on a side that is one point.

    A fillet between two walls that meet ends in a corner: its last section has
    no length.  There one of the two derivatives is rounding noise, and the
    normal is the one just inside the patch.
    """
    lanes = [params[f"{lane}_knots"] for lane in "uv"]
    derivatives = surface_derivatives(params, u, v)
    lengths = sorted(
        math.sqrt(_dot(derivative, derivative)) * (float(lane[-1]) - float(lane[0]))
        for derivative, lane in zip(derivatives, lanes)
    )
    if lengths[0] <= SINGULAR_RATIO * lengths[1]:
        u, v = (
            at + SINGULAR_STEP * (0.5 * (float(lane[0]) + float(lane[-1])) - at)
            for at, lane in zip((u, v), lanes)
        )
        derivatives = surface_derivatives(params, u, v)
    (ax, ay, az), (bx, by, bz) = derivatives
    cross = (ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx)
    length = math.sqrt(_dot(cross, cross))
    # No lower limit: with a wide knot range a good normal starts very short.
    if length == 0.0 or not math.isfinite(length):
        return None
    return (cross[0] / length, cross[1] / length, cross[2] / length)
