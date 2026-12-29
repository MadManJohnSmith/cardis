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

import functools
import math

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
    ndu = [[0.0] * (p + 1) for _ in range(p + 1)]
    ndu[0][0] = 1.0
    left = [0.0] * (p + 1)
    right = [0.0] * (p + 1)
    for j in range(1, p + 1):
        left[j] = parameter - knots[span + 1 - j]
        right[j] = knots[span + j] - parameter
        saved = 0.0
        for r in range(j):
            denom = right[r + 1] + left[j - r]
            ndu[j][r] = denom
            temp = ndu[r][j - 1] / denom if denom else 0.0
            ndu[r][j] = saved + right[r + 1] * temp
            saved = left[j - r] * temp
        ndu[j][j] = saved

    ders = [[0.0] * (p + 1) for _ in range(max_order + 1)]
    for j in range(p + 1):
        ders[0][j] = ndu[j][p]

    limit = min(max_order, p)
    if limit > 0:
        a = [[0.0] * (p + 1), [0.0] * (p + 1)]
        for r in range(p + 1):
            s1 = 0
            s2 = 1
            a[0][0] = 1.0
            for k in range(1, limit + 1):
                d = 0.0
                rk = r - k
                pk = p - k
                if r >= k:
                    denom = ndu[pk + 1][rk]
                    a[s2][0] = a[s1][0] / denom if denom else 0.0
                    d = a[s2][0] * ndu[rk][pk]
                j1 = 1 if rk >= -1 else -rk
                j2 = k - 1 if (r - 1) <= pk else p - r
                for j in range(j1, j2 + 1):
                    denom = ndu[pk + 1][rk + j]
                    a[s2][j] = (a[s1][j] - a[s1][j - 1]) / denom if denom else 0.0
                    d += a[s2][j] * ndu[rk + j][pk]
                if r <= pk:
                    denom = ndu[pk + 1][r]
                    a[s2][k] = -a[s1][k - 1] / denom if denom else 0.0
                    d += a[s2][k] * ndu[r][pk]
                ders[k][r] = d
                s1, s2 = s2, s1

        factor = float(p)
        for k in range(1, limit + 1):
            row = ders[k]
            for j in range(p + 1):
                row[j] *= factor
            factor *= float(p - k)

    return span - p, ders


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
        span = _find_span(len(self.control), self.u_degree, u, self.u_knots)
        return _basis_derivatives(span, u, self.u_degree, self.u_knots, max_order)

    def v_ders(self, v: float, max_order: int = 2) -> tuple[int, list[list[float]]]:
        v = min(self.v_high, max(self.v_low, float(v)))
        span = _find_span(len(self.control[0]), self.v_degree, v, self.v_knots)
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
        max_order = 2 if second else 1
        u_start, u_d = self.u_ders(u, max_order)
        v_start, v_d = self.v_ders(v, max_order)
        u0, u1 = u_d[0], u_d[1]
        v0, v1 = v_d[0], v_d[1]
        v_stop = v_start + len(v0)
        cells = self._cells
        weights = self.weights

        if weights is None:
            sx = sy = sz = 0.0
            ux = uy = uz = 0.0
            vx = vy = vz = 0.0
            if second:
                u2, v2 = u_d[2], v_d[2]
                uux = uuy = uuz = 0.0
                uvx = uvy = uvz = 0.0
                vvx = vvy = vvz = 0.0
                for idx, (nu, nu1, nu2) in enumerate(zip(u0, u1, u2), u_start):
                    row = cells.get(idx)
                    if row is None:
                        row = cells[idx] = [
                            (p[0], p[1], p[2]) for p in self.control[idx]
                        ]
                    r0x = r0y = r0z = 0.0
                    r1x = r1y = r1z = 0.0
                    r2x = r2y = r2z = 0.0
                    for mv0, mv1, mv2, (px, py, pz) in zip(
                        v0, v1, v2, row[v_start:v_stop]
                    ):
                        r0x += mv0 * px
                        r0y += mv0 * py
                        r0z += mv0 * pz
                        r1x += mv1 * px
                        r1y += mv1 * py
                        r1z += mv1 * pz
                        r2x += mv2 * px
                        r2y += mv2 * py
                        r2z += mv2 * pz
                    sx += nu * r0x
                    sy += nu * r0y
                    sz += nu * r0z
                    ux += nu1 * r0x
                    uy += nu1 * r0y
                    uz += nu1 * r0z
                    vx += nu * r1x
                    vy += nu * r1y
                    vz += nu * r1z
                    uux += nu2 * r0x
                    uuy += nu2 * r0y
                    uuz += nu2 * r0z
                    uvx += nu1 * r1x
                    uvy += nu1 * r1y
                    uvz += nu1 * r1z
                    vvx += nu * r2x
                    vvy += nu * r2y
                    vvz += nu * r2z
                return (
                    (sx, sy, sz),
                    (ux, uy, uz),
                    (vx, vy, vz),
                    (uux, uuy, uuz),
                    (uvx, uvy, uvz),
                    (vvx, vvy, vvz),
                )
            for idx, (nu, nu1) in enumerate(zip(u0, u1), u_start):
                row = cells.get(idx)
                if row is None:
                    row = cells[idx] = [
                        (p[0], p[1], p[2]) for p in self.control[idx]
                    ]
                r0x = r0y = r0z = 0.0
                r1x = r1y = r1z = 0.0
                for mv0, mv1, (px, py, pz) in zip(v0, v1, row[v_start:v_stop]):
                    r0x += mv0 * px
                    r0y += mv0 * py
                    r0z += mv0 * pz
                    r1x += mv1 * px
                    r1y += mv1 * py
                    r1z += mv1 * pz
                sx += nu * r0x
                sy += nu * r0y
                sz += nu * r0z
                ux += nu1 * r0x
                uy += nu1 * r0y
                uz += nu1 * r0z
                vx += nu * r1x
                vy += nu * r1y
                vz += nu * r1z
            return (sx, sy, sz), (ux, uy, uz), (vx, vy, vz)

        # Rational (weighted homogeneous) surface: A(u, v) / W(u, v).
        ax = ay = az = w = 0.0
        aux = auy = auz = wu = 0.0
        avx = avy = avz = wv = 0.0
        if second:
            u2, v2 = u_d[2], v_d[2]
            auux = auuy = auuz = wuu = 0.0
            auvx = auvy = auvz = wuv = 0.0
            avvx = avvy = avvz = wvv = 0.0
            for idx, (nu, nu1, nu2) in enumerate(zip(u0, u1, u2), u_start):
                row = cells.get(idx)
                if row is None:
                    row = cells[idx] = [
                        (p[0], p[1], p[2], pw)
                        for p, pw in zip(self.control[idx], weights[idx])
                    ]
                r0x = r0y = r0z = r0w = 0.0
                r1x = r1y = r1z = r1w = 0.0
                r2x = r2y = r2z = r2w = 0.0
                for mv0, mv1, mv2, (px, py, pz, pw) in zip(
                    v0, v1, v2, row[v_start:v_stop]
                ):
                    m0w = mv0 * pw
                    m1w = mv1 * pw
                    m2w = mv2 * pw
                    r0x += m0w * px
                    r0y += m0w * py
                    r0z += m0w * pz
                    r0w += m0w
                    r1x += m1w * px
                    r1y += m1w * py
                    r1z += m1w * pz
                    r1w += m1w
                    r2x += m2w * px
                    r2y += m2w * py
                    r2z += m2w * pz
                    r2w += m2w
                ax += nu * r0x
                ay += nu * r0y
                az += nu * r0z
                w += nu * r0w
                aux += nu1 * r0x
                auy += nu1 * r0y
                auz += nu1 * r0z
                wu += nu1 * r0w
                avx += nu * r1x
                avy += nu * r1y
                avz += nu * r1z
                wv += nu * r1w
                auux += nu2 * r0x
                auuy += nu2 * r0y
                auuz += nu2 * r0z
                wuu += nu2 * r0w
                auvx += nu1 * r1x
                auvy += nu1 * r1y
                auvz += nu1 * r1z
                wuv += nu1 * r1w
                avvx += nu * r2x
                avvy += nu * r2y
                avvz += nu * r2z
                wvv += nu * r2w
            if w <= 0.0:
                zero = (0.0, 0.0, 0.0)
                return (ax, ay, az), zero, zero, zero, zero, zero
            inv_w = 1.0 / w
            sx, sy, sz = ax * inv_w, ay * inv_w, az * inv_w
            sux = (aux - wu * sx) * inv_w
            suy = (auy - wu * sy) * inv_w
            suz = (auz - wu * sz) * inv_w
            svx = (avx - wv * sx) * inv_w
            svy = (avy - wv * sy) * inv_w
            svz = (avz - wv * sz) * inv_w
            suux = (auux - 2.0 * wu * sux - wuu * sx) * inv_w
            suuy = (auuy - 2.0 * wu * suy - wuu * sy) * inv_w
            suuz = (auuz - 2.0 * wu * suz - wuu * sz) * inv_w
            suvx = (auvx - wu * svx - wv * sux - wuv * sx) * inv_w
            suvy = (auvy - wu * svy - wv * suy - wuv * sy) * inv_w
            suvz = (auvz - wu * svz - wv * suz - wuv * sz) * inv_w
            svvx = (avvx - 2.0 * wv * svx - wvv * sx) * inv_w
            svvy = (avvy - 2.0 * wv * svy - wvv * sy) * inv_w
            svvz = (avvz - 2.0 * wv * svz - wvv * sz) * inv_w
            return (
                (sx, sy, sz),
                (sux, suy, suz),
                (svx, svy, svz),
                (suux, suuy, suuz),
                (suvx, suvy, suvz),
                (svvx, svvy, svvz),
            )

        for idx, (nu, nu1) in enumerate(zip(u0, u1), u_start):
            row = cells.get(idx)
            if row is None:
                row = cells[idx] = [
                    (p[0], p[1], p[2], pw)
                    for p, pw in zip(self.control[idx], weights[idx])
                ]
            r0x = r0y = r0z = r0w = 0.0
            r1x = r1y = r1z = r1w = 0.0
            for mv0, mv1, (px, py, pz, pw) in zip(v0, v1, row[v_start:v_stop]):
                m0w = mv0 * pw
                m1w = mv1 * pw
                r0x += m0w * px
                r0y += m0w * py
                r0z += m0w * pz
                r0w += m0w
                r1x += m1w * px
                r1y += m1w * py
                r1z += m1w * pz
                r1w += m1w
            ax += nu * r0x
            ay += nu * r0y
            az += nu * r0z
            w += nu * r0w
            aux += nu1 * r0x
            auy += nu1 * r0y
            auz += nu1 * r0z
            wu += nu1 * r0w
            avx += nu * r1x
            avy += nu * r1y
            avz += nu * r1z
            wv += nu * r1w
        if w <= 0.0:
            zero = (0.0, 0.0, 0.0)
            return (ax, ay, az), zero, zero
        inv_w = 1.0 / w
        sx, sy, sz = ax * inv_w, ay * inv_w, az * inv_w
        return (
            (sx, sy, sz),
            ((aux - wu * sx) * inv_w, (auy - wu * sy) * inv_w, (auz - wu * sz) * inv_w),
            ((avx - wv * sx) * inv_w, (avy - wv * sy) * inv_w, (avz - wv * sz) * inv_w),
        )

    def derivatives(self, u: float, v: float) -> tuple[Point3, Point3]:
        _point, su, sv = self.jet(u, v)
        return su, sv


#: Patches kept between calls: sized for multi-face B-spline parts so face
#: switches do not evict scan grids and nearest-point caches.
_PATCH_CACHE_SIZE = 128
#: Projections kept per patch before the store starts again from empty.
_NEAREST_CACHE_SIZE = 20_000
_PATCH_FIELDS = (
    "control_points", "weights", "u_degree", "v_degree",
    "u_knots", "v_knots", "u_multiplicities", "v_multiplicities",
)
_patches: list[tuple[tuple, _Patch]] = []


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
    first = fields[0]
    for index, (kept, patch) in enumerate(_patches):
        if kept[0] is first and all(a is b for a, b in zip(kept, fields)):
            if index:
                _patches.insert(0, _patches.pop(index))
            return patch
    patch = _Patch(params)
    if is_frozen(fields):
        _patches.insert(0, (fields, patch))
        del _patches[_PATCH_CACHE_SIZE:]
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
            sample, su, sv, suu, suv, svv = patch.jet(u, v, second=True)
            delta = _sub(sample, point)
            f1 = _dot(delta, su)
            f2 = _dot(delta, sv)
            j11 = _dot(su, su) + _dot(delta, suu)
            j12 = _dot(su, sv) + _dot(delta, suv)
            j22 = _dot(sv, sv) + _dot(delta, svv)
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
            sample, su, sv, suu, suv, svv = patch.jet(u, v, second=True)
            delta = _sub(sample, point)
            f1 = _dot(delta, su)
            f2 = _dot(delta, sv)
            j11 = _dot(su, su) + _dot(delta, suu)
            j12 = _dot(su, sv) + _dot(delta, suv)
            j22 = _dot(sv, sv) + _dot(delta, svv)
            determinant = j11 * j22 - j12 * j12
            if abs(determinant) > 1e-18:
                step_u = (-f1 * j22 + f2 * j12) / determinant
                step_v = (-f2 * j11 + f1 * j12) / determinant
                if abs(step_u) <= last_step_u and abs(step_v) <= last_step_v:
                    u = min(u_high, max(u_low, u + step_u))
                    v = min(v_high, max(v_low, v + step_v))
    sample = patch.combine(patch.u_row(u), patch.v_row(v))
    delta = _sub(sample, point)
    return u, v, math.sqrt(_dot(delta, delta))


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
    seeds: list[tuple[float, float, float]] = []
    for u, v, sample in patch.scan(u_count, v_count):
        delta = _sub(sample, point)
        seeds.append((math.sqrt(_dot(delta, delta)), u, v))
    seeds.sort()
    for _seed_distance, seed_u, seed_v in seeds[:SPAN_SEED_REFINES]:
        u, v, distance = _surface_nearest_once(patch, point, seed_u, seed_v)
        if distance < found[0]:
            found = (distance, u, v)
    if descend and found[0] > SPAN_SEED_RETRY_MM:
        starts = (found, *seeds[:SPAN_SEED_REFINES])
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
    for u, v, sample in patch.scan(count, count):
        delta = _sub(sample, point)
        distance = math.sqrt(_dot(delta, delta))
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
