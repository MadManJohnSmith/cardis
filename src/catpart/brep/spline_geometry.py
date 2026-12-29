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

    def derivatives(self, evaluate, u: float, v: float) -> tuple[Point3, Point3]:
        u_low, u_high = self.u_low, self.u_high
        v_low, v_high = self.v_low, self.v_high
        u_step = max(1e-9, 1e-6 * (u_high - u_low))
        v_step = max(1e-9, 1e-6 * (v_high - v_low))
        u = min(u_high, max(u_low, float(u)))
        v = min(v_high, max(v_low, float(v)))
        u_before = max(u_low, u - u_step)
        u_after = min(u_high, u + u_step)
        v_before = max(v_low, v - v_step)
        v_after = min(v_high, v + v_step)
        if u_after <= u_before:
            su = (0.0, 0.0, 0.0)
        else:
            high = evaluate(u_after, v)
            low = evaluate(u_before, v)
            inverse = 1.0 / (u_after - u_before)
            su = (
                (high[0] - low[0]) * inverse,
                (high[1] - low[1]) * inverse,
                (high[2] - low[2]) * inverse,
            )
        if v_after <= v_before:
            sv = (0.0, 0.0, 0.0)
        else:
            high = evaluate(u, v_after)
            low = evaluate(u, v_before)
            inverse = 1.0 / (v_after - v_before)
            sv = (
                (high[0] - low[0]) * inverse,
                (high[1] - low[1]) * inverse,
                (high[2] - low[2]) * inverse,
            )
        return su, sv


#: Patches kept between calls: an edge alternates between two faces.
_PATCH_CACHE_SIZE = 4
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
    for index, (kept, patch) in enumerate(_patches):
        if all(a is b for a, b in zip(kept, fields)):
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
    """First partials ``(S_u, S_v)`` by central differences."""
    patch = _patch(params)
    return patch.derivatives(patch.evaluator(), u, v)


def _surface_nearest_once(
    patch: _Patch, point: Point3, u: float, v: float
) -> tuple[float, float, float]:
    u_low, u_high = patch.u_low, patch.u_high
    v_low, v_high = patch.v_low, patch.v_high
    evaluate = patch.evaluator()
    for _ in range(8):
        sample = evaluate(u, v)
        su, sv = patch.derivatives(evaluate, u, v)
        delta = _sub(sample, point)
        f1 = _dot(delta, su)
        f2 = _dot(delta, sv)
        u_step = max(1e-7, 1e-6 * (u_high - u_low))
        v_step = max(1e-7, 1e-6 * (v_high - v_low))
        u1 = min(u_high, u + u_step)
        u0 = max(u_low, u - u_step)
        v1 = min(v_high, v + v_step)
        v0 = max(v_low, v - v_step)
        if u1 <= u0 or v1 <= v0:
            break

        def equations(uu: float, vv: float) -> tuple[float, float]:
            sample_uu = evaluate(uu, vv)
            su_uu, sv_uu = patch.derivatives(evaluate, uu, vv)
            delta_uu = _sub(sample_uu, point)
            return _dot(delta_uu, su_uu), _dot(delta_uu, sv_uu)

        e_uu, e_uv = equations(u1, v)
        e_lu, e_lv = equations(u0, v)
        e_vu, e_vv = equations(u, v1)
        e_du, e_dv = equations(u, v0)
        j11 = (e_uu - e_lu) / (u1 - u0)
        j21 = (e_uv - e_lv) / (u1 - u0)
        j12 = (e_vu - e_du) / (v1 - v0)
        j22 = (e_vv - e_dv) / (v1 - v0)
        determinant = j11 * j22 - j12 * j21
        if abs(determinant) <= 1e-18:
            break
        step_u = (-f1 * j22 + f2 * j12) / determinant
        step_v = (-f2 * j11 + f1 * j21) / determinant
        max_step = 0.25 * max(u_high - u_low, v_high - v_low)
        if abs(step_u) > max_step:
            step_u = math.copysign(max_step, step_u)
        if abs(step_v) > max_step:
            step_v = math.copysign(max_step, step_v)
        u_next = min(u_high, max(u_low, u + step_u))
        v_next = min(v_high, max(v_low, v + step_v))
        if u_next == u and v_next == v:
            break  # a fixed point: every later step repeats this one
        u, v = u_next, v_next
    sample = evaluate(u, v)
    return u, v, math.sqrt(_dot(_sub(sample, point), _sub(sample, point)))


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
    evaluate = patch.evaluator()
    distance, u, v = found
    damping = 1e-3
    for _ in range(60):
        delta = _sub(evaluate(u, v), point)
        su, sv = patch.derivatives(evaluate, u, v)
        a, b, c = _dot(su, su), _dot(su, sv), _dot(sv, sv)
        f1, f2 = _dot(delta, su), _dot(delta, sv)
        # At a border, a parameter that would go out stays.
        if (u <= patch.u_low and f1 > 0.0) or (u >= patch.u_high and f1 < 0.0):
            b = f1 = 0.0
        if (v <= patch.v_low and f2 > 0.0) or (v >= patch.v_high and f2 < 0.0):
            b = f2 = 0.0
        a, c = a * (1.0 + damping), c * (1.0 + damping)
        determinant = a * c - b * b
        if determinant <= 0.0:
            break
        u_next = u - (f1 * c - f2 * b) / determinant
        v_next = v - (f2 * a - f1 * b) / determinant
        u_next = min(patch.u_high, max(patch.u_low, u_next))
        v_next = min(patch.v_high, max(patch.v_low, v_next))
        delta = _sub(evaluate(u_next, v_next), point)
        closer = math.sqrt(_dot(delta, delta))
        if closer < distance:
            done = distance - closer <= 1e-12
            distance, u, v = closer, u_next, v_next
            damping = max(damping * 0.1, 1e-12)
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
