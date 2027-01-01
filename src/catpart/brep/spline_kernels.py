"""Straight-line B-spline kernels, written out once per shape.

A nearest-point projection evaluates one patch millions of times, and in
CPython most of that time is the loop machinery around the arithmetic.
The functions here are the loops of :mod:`spline_geometry` unrolled for one
degree (or one pair of degrees): the same floating-point operations in the
same order, so the same bits.  ``tests/test_spline_kernels.py`` compares
them with the loop form.
"""

from __future__ import annotations

import functools

__all__ = ["basis_derivatives_kernel", "jet_kernel"]


def _compile(name: str, lines: list[str]):
    namespace: dict = {}
    # The source is built only from the integers of the shape.
    exec(compile("\n".join(lines), f"<{name}>", "exec"), namespace)
    return namespace["kernel"]


@functools.lru_cache(maxsize=None)
def basis_derivatives_kernel(degree: int, max_order: int):
    """``kernel(span, parameter, knots)`` for Piegl & Tiller's A2.3.

    Returns ``(span - degree, ders)`` with ``ders[k][j]`` the ``k``-th
    derivative of basis function ``span - degree + j``.  The index
    bookkeeping of the algorithm runs here, once; a name stands for each
    table cell.
    """
    p = int(degree)
    order = int(max_order)
    lines = ["def kernel(span, parameter, knots):"]
    count = 0

    def let(expression: str) -> str:
        nonlocal count
        count += 1
        name = f"t{count}"
        lines.append(f"    {name} = {expression}")
        return name

    ndu = [["0.0"] * (p + 1) for _ in range(p + 1)]
    ndu[0][0] = "1.0"
    left = ["0.0"] * (p + 1)
    right = ["0.0"] * (p + 1)
    for j in range(1, p + 1):
        left[j] = let(f"parameter - knots[span + {1 - j}]")
        right[j] = let(f"knots[span + {j}] - parameter")
        saved = "0.0"
        for r in range(j):
            denom = ndu[j][r] = let(f"{right[r + 1]} + {left[j - r]}")
            temp = let(f"{ndu[r][j - 1]} / {denom} if {denom} else 0.0")
            ndu[r][j] = let(f"{saved} + {right[r + 1]} * {temp}")
            saved = let(f"{left[j - r]} * {temp}")
        ndu[j][j] = saved

    def over(numerator: str, denom: str) -> str:
        return let(f"{numerator} / {denom} if {denom} else 0.0")

    ders = [["0.0"] * (p + 1) for _ in range(order + 1)]
    for j in range(p + 1):
        ders[0][j] = ndu[j][p]
    limit = min(order, p)
    if limit > 0:
        a = [["0.0"] * (p + 1), ["0.0"] * (p + 1)]
        for r in range(p + 1):
            s1, s2 = 0, 1
            a[0][0] = "1.0"
            for k in range(1, limit + 1):
                d = "0.0"
                rk = r - k
                pk = p - k
                if r >= k:
                    a[s2][0] = over(a[s1][0], ndu[pk + 1][rk])
                    d = f"{a[s2][0]} * {ndu[rk][pk]}"
                j1 = 1 if rk >= -1 else -rk
                j2 = k - 1 if (r - 1) <= pk else p - r
                for j in range(j1, j2 + 1):
                    a[s2][j] = over(
                        f"({a[s1][j]} - {a[s1][j - 1]})", ndu[pk + 1][rk + j]
                    )
                    d += f" + {a[s2][j]} * {ndu[rk + j][pk]}"
                if r <= pk:
                    a[s2][k] = over(f"-{a[s1][k - 1]}", ndu[pk + 1][r])
                    d += f" + {a[s2][k]} * {ndu[r][pk]}"
                ders[k][r] = let(d)
                s1, s2 = s2, s1
        factor = float(p)
        for k in range(1, limit + 1):
            ders[k] = [let(f"{name} * {factor!r}") for name in ders[k]]
            factor *= float(p - k)
    rows = ", ".join("[" + ", ".join(row) + "]" for row in ders)
    lines.append(f"    return span - {p}, [{rows}]")
    return _compile(f"basis{p}_{order}", lines)


@functools.lru_cache(maxsize=None)
def jet_kernel(u_count: int, v_count: int, rational: bool, second: bool):
    """``kernel(cells, control, weights, u_start, u_d, v_start, v_d)``.

    Returns ``(S, S_u, S_v)``, and ``(S_uu, S_uv, S_vv)`` too when
    ``second``.  ``cells`` keeps each used control row as plain tuples
    (with the weight last on a rational net), shared with the point
    evaluation of the patch.
    """
    u_count, v_count = int(u_count), int(v_count)
    orders = 3 if second else 2
    axes = "xyzw" if rational else "xyz"
    # (name of the sum, u derivative, v derivative)
    sums = [("s", 0, 0), ("su", 1, 0), ("sv", 0, 1)]
    if second:
        sums += [("suu", 2, 0), ("suv", 1, 1), ("svv", 0, 2)]
    lines = ["def kernel(cells, control, weights, u_start, u_d, v_start, v_d):"]
    add = lines.append
    for k in range(orders):
        add(f"    {', '.join(f'u{k}_{i}' for i in range(u_count))}, = u_d[{k}]")
        add(f"    {', '.join(f'v{k}_{j}' for j in range(v_count))}, = v_d[{k}]")
    for name, _u, _v in sums:
        add("    " + " = ".join(f"{name}{axis}" for axis in axes) + " = 0.0")
    poles = ", ".join(
        "(" + ", ".join(f"p{axis}{j}" for axis in axes) + ")"
        for j in range(v_count)
    )
    for i in range(u_count):
        add(f"    index = u_start + {i}")
        add("    row = cells.get(index)")
        add("    if row is None:")
        if rational:
            add("        row = cells[index] = [")
            add("            (p[0], p[1], p[2], w)")
            add("            for p, w in zip(control[index], weights[index])")
            add("        ]")
        else:
            add("        row = cells[index] = [")
            add("            (p[0], p[1], p[2]) for p in control[index]")
            add("        ]")
        add(f"    {poles}, = row[v_start:v_start + {v_count}]")
        if rational:
            for k in range(orders):
                for j in range(v_count):
                    add(f"    m{k}_{j} = v{k}_{j} * pw{j}")
        for k in range(orders):
            for axis in axes:
                if not rational:
                    terms = [f"v{k}_{j} * p{axis}{j}" for j in range(v_count)]
                elif axis == "w":
                    terms = [f"m{k}_{j}" for j in range(v_count)]
                else:
                    terms = [f"m{k}_{j} * p{axis}{j}" for j in range(v_count)]
                add(f"    r{k}{axis} = 0.0 + " + " + ".join(terms))
        for name, u_order, v_order in sums:
            for axis in axes:
                add(f"    {name}{axis} += u{u_order}_{i} * r{v_order}{axis}")

    def triple(name: str) -> str:
        return f"({name}x, {name}y, {name}z)"

    if not rational:
        add("    return " + ", ".join(triple(name) for name, _u, _v in sums))
        return _compile(f"jet{u_count}x{v_count}_{int(second)}", lines)

    # A / W: the sums above are the homogeneous ones.
    add("    if sw <= 0.0:")
    add("        zero = (0.0, 0.0, 0.0)")
    add(f"        return {triple('s')}, " + ", ".join(["zero"] * (len(sums) - 1)))
    add("    inv_w = 1.0 / sw")
    for axis in "xyz":
        add(f"    p{axis} = s{axis} * inv_w")
    for axis in "xyz":
        add(f"    du{axis} = (su{axis} - suw * p{axis}) * inv_w")
    for axis in "xyz":
        add(f"    dv{axis} = (sv{axis} - svw * p{axis}) * inv_w")
    results = [triple("p"), triple("du"), triple("dv")]
    if second:
        for axis in "xyz":
            add(
                f"    duu{axis} = (suu{axis} - 2.0 * suw * du{axis}"
                f" - suuw * p{axis}) * inv_w"
            )
            add(
                f"    duv{axis} = (suv{axis} - suw * dv{axis}"
                f" - svw * du{axis} - suvw * p{axis}) * inv_w"
            )
            add(
                f"    dvv{axis} = (svv{axis} - 2.0 * svw * dv{axis}"
                f" - svvw * p{axis}) * inv_w"
            )
        results += [triple("duu"), triple("duv"), triple("dvv")]
    add("    return " + ", ".join(results))
    return _compile(f"jet{u_count}x{v_count}r_{int(second)}", lines)
