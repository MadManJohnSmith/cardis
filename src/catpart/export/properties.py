"""Exact ``f64`` geometric mass properties over decoded triangle meshes.

Bit-for-bit parity twin of ``port/src/geometry/properties.rs``: computes
triangle surface area, per-component signed-tetrahedron volume, and
volume-weighted centroid in IEEE-754 double precision using ``math.fsum``,
guarded by ``mesh_stats`` topological invariants and solid-angle shell
nesting analysis.
"""

from __future__ import annotations

import math
from operator import itemgetter


def _normalize_zero(v: float) -> float:
    return 0.0 if v == 0.0 else v


def _fsum(terms) -> float:
    """``math.fsum`` that answers NaN, not an exception, when the sum leaves
    the float range (a damaged part can hold a vertex near 1e200), so the
    finiteness checks of the callers refuse it."""
    try:
        return math.fsum(terms)
    except (OverflowError, ValueError):
        return math.nan


def _invalid_mass_properties(surface_area: float, reason: str) -> dict:
    return {
        "surface_area": surface_area,
        "volume": None,
        "centroid": None,
        "volume_valid": False,
        "volume_invalid_reason": reason,
    }


def _edge_key(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a <= b else (b, a)


def _uf_find(parent: list[int], x: int) -> int:
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def _uf_union(parent: list[int], a: int, b: int) -> None:
    ra = _uf_find(parent, a)
    rb = _uf_find(parent, b)
    if ra != rb:
        if ra < rb:
            parent[rb] = ra
        else:
            parent[ra] = rb


def _connected_components(triangles: list[tuple[int, int, int]]) -> list[list[int]]:
    n = len(triangles)
    parent = list(range(n))
    edge_first_tri: dict[tuple[int, int], int] = {}

    for idx, (a, b, c) in enumerate(triangles):
        for key in (_edge_key(a, b), _edge_key(b, c), _edge_key(c, a)):
            prev = edge_first_tri.get(key)
            if prev is not None:
                _uf_union(parent, idx, prev)
            else:
                edge_first_tri[key] = idx

    root_to_comp: dict[int, int] = {}
    components: list[list[int]] = []
    for idx in range(n):
        root = _uf_find(parent, idx)
        comp_idx = root_to_comp.get(root)
        if comp_idx is None:
            comp_idx = len(components)
            root_to_comp[root] = comp_idx
            components.append([])
        components[comp_idx].append(idx)
    return components


def _aabbs_overlap(
    a_min: list[float], a_max: list[float], b_min: list[float], b_max: list[float]
) -> bool:
    return (
        a_min[0] <= b_max[0]
        and b_min[0] <= a_max[0]
        and a_min[1] <= b_max[1]
        and b_min[1] <= a_max[1]
        and a_min[2] <= b_max[2]
        and b_min[2] <= a_max[2]
    )


def _aabb_contained_in(
    inner_min: list[float],
    inner_max: list[float],
    outer_min: list[float],
    outer_max: list[float],
) -> bool:
    return (
        inner_min[0] >= outer_min[0]
        and inner_max[0] <= outer_max[0]
        and inner_min[1] >= outer_min[1]
        and inner_max[1] <= outer_max[1]
        and inner_min[2] >= outer_min[2]
        and inner_max[2] <= outer_max[2]
    )


def _sub3(
    a: tuple[float, float, float], b: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot3(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross3(
    a: tuple[float, float, float], b: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm3(a: tuple[float, float, float]) -> float:
    return math.sqrt(_dot3(a, a))


def _cross2(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _point_on_segment_2d(
    a: tuple[float, float],
    b: tuple[float, float],
    p: tuple[float, float],
    tol_dist: float,
    tol_area: float,
) -> bool:
    if abs(_cross2(a, b, p)) > tol_area:
        return False
    return (
        p[0] >= min(a[0], b[0]) - tol_dist
        and p[0] <= max(a[0], b[0]) + tol_dist
        and p[1] >= min(a[1], b[1]) - tol_dist
        and p[1] <= max(a[1], b[1]) + tol_dist
    )


def _point_in_triangle_2d(
    p: tuple[float, float],
    tri: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
    tol_dist: float,
    tol_area: float,
) -> bool:
    area2 = abs(_cross2(tri[0], tri[1], tri[2]))
    if area2 <= tol_area:
        return (
            _point_on_segment_2d(tri[0], tri[1], p, tol_dist, tol_area)
            or _point_on_segment_2d(tri[1], tri[2], p, tol_dist, tol_area)
            or _point_on_segment_2d(tri[2], tri[0], p, tol_dist, tol_area)
        )
    c0 = _cross2(tri[0], tri[1], p)
    c1 = _cross2(tri[1], tri[2], p)
    c2 = _cross2(tri[2], tri[0], p)
    has_neg = c0 < -tol_area or c1 < -tol_area or c2 < -tol_area
    has_pos = c0 > tol_area or c1 > tol_area or c2 > tol_area
    return not (has_neg and has_pos)


def _segments_intersect_2d(
    p1: tuple[float, float],
    p2: tuple[float, float],
    q1: tuple[float, float],
    q2: tuple[float, float],
    tol_dist: float,
    tol_area: float,
) -> bool:
    o1 = _cross2(p1, p2, q1)
    o2 = _cross2(p1, p2, q2)
    o3 = _cross2(q1, q2, p1)
    o4 = _cross2(q1, q2, p2)

    if ((o1 > tol_area and o2 < -tol_area) or (o1 < -tol_area and o2 > tol_area)) and (
        (o3 > tol_area and o4 < -tol_area) or (o3 < -tol_area and o4 > tol_area)
    ):
        return True
    if abs(o1) <= tol_area and _point_on_segment_2d(p1, p2, q1, tol_dist, tol_area):
        return True
    if abs(o2) <= tol_area and _point_on_segment_2d(p1, p2, q2, tol_dist, tol_area):
        return True
    if abs(o3) <= tol_area and _point_on_segment_2d(q1, q2, p1, tol_dist, tol_area):
        return True
    if abs(o4) <= tol_area and _point_on_segment_2d(q1, q2, p2, tol_dist, tol_area):
        return True
    return False


def _triangles_intersect_2d(
    p: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
    q: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
    tol_dist: float,
    tol_area: float,
) -> bool:
    for pt in p:
        if _point_in_triangle_2d(pt, q, tol_dist, tol_area):
            return True
    for qt in q:
        if _point_in_triangle_2d(qt, p, tol_dist, tol_area):
            return True
    edges = ((0, 1), (1, 2), (2, 0))
    for i0, i1 in edges:
        for j0, j1 in edges:
            if _segments_intersect_2d(p[i0], p[i1], q[j0], q[j1], tol_dist, tol_area):
                return True
    return False


def _plane_line_interval(
    verts: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ],
    dists: tuple[float, float, float],
    axis: int,
) -> tuple[float, float] | None:
    t_min = math.inf
    t_max = -math.inf
    for i, j in ((0, 1), (1, 2), (2, 0)):
        di = dists[i]
        dj = dists[j]
        if di == 0.0:
            p = verts[i][axis]
            if p < t_min:
                t_min = p
            if p > t_max:
                t_max = p
        if dj == 0.0:
            p = verts[j][axis]
            if p < t_min:
                t_min = p
            if p > t_max:
                t_max = p
        if (di > 0.0 and dj < 0.0) or (di < 0.0 and dj > 0.0):
            alpha = di / (di - dj)
            p = verts[i][axis] + alpha * (verts[j][axis] - verts[i][axis])
            if p < t_min:
                t_min = p
            if p > t_max:
                t_max = p
    if t_min <= t_max:
        return (t_min, t_max)
    return None


def _triangles_intersect_3d(
    a: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ],
    b: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ],
) -> bool:
    eps = 1e-12
    scale = 1.0
    for v in (*a, *b):
        scale = max(scale, abs(v[0]), abs(v[1]), abs(v[2]))

    n1 = _cross3(_sub3(a[1], a[0]), _sub3(a[2], a[0]))
    n1_len = _norm3(n1)
    n2 = _cross3(_sub3(b[1], b[0]), _sub3(b[2], b[0]))
    n2_len = _norm3(n2)
    if n1_len <= eps * scale * scale or n2_len <= eps * scale * scale:
        return True

    tol1 = eps * n1_len * scale
    d2_0 = _dot3(n1, _sub3(b[0], a[0]))
    d2_1 = _dot3(n1, _sub3(b[1], a[0]))
    d2_2 = _dot3(n1, _sub3(b[2], a[0]))
    s2 = (
        0.0 if abs(d2_0) <= tol1 else d2_0,
        0.0 if abs(d2_1) <= tol1 else d2_1,
        0.0 if abs(d2_2) <= tol1 else d2_2,
    )
    if (s2[0] > 0.0 and s2[1] > 0.0 and s2[2] > 0.0) or (
        s2[0] < 0.0 and s2[1] < 0.0 and s2[2] < 0.0
    ):
        return False

    tol2 = eps * n2_len * scale
    d1_0 = _dot3(n2, _sub3(a[0], b[0]))
    d1_1 = _dot3(n2, _sub3(a[1], b[0]))
    d1_2 = _dot3(n2, _sub3(a[2], b[0]))
    s1 = (
        0.0 if abs(d1_0) <= tol2 else d1_0,
        0.0 if abs(d1_1) <= tol2 else d1_1,
        0.0 if abs(d1_2) <= tol2 else d1_2,
    )
    if (s1[0] > 0.0 and s1[1] > 0.0 and s1[2] > 0.0) or (
        s1[0] < 0.0 and s1[1] < 0.0 and s1[2] < 0.0
    ):
        return False

    direction = _cross3(n1, n2)
    dir_len = _norm3(direction)
    coplanar = (
        (s2[0] == 0.0 and s2[1] == 0.0 and s2[2] == 0.0)
        or (s1[0] == 0.0 and s1[1] == 0.0 and s1[2] == 0.0)
        or dir_len <= eps * n1_len * n2_len
    )
    if coplanar:
        ax = abs(n1[0])
        ay = abs(n1[1])
        az = abs(n1[2])
        if ax >= ay and ax >= az:
            u, v_ax = 1, 2
        elif ay >= ax and ay >= az:
            u, v_ax = 0, 2
        else:
            u, v_ax = 0, 1
        p2 = (
            (a[0][u], a[0][v_ax]),
            (a[1][u], a[1][v_ax]),
            (a[2][u], a[2][v_ax]),
        )
        q2 = (
            (b[0][u], b[0][v_ax]),
            (b[1][u], b[1][v_ax]),
            (b[2][u], b[2][v_ax]),
        )
        return _triangles_intersect_2d(p2, q2, eps * scale, eps * scale * scale)

    dx = abs(direction[0])
    dy = abs(direction[1])
    dz = abs(direction[2])
    if dx >= dy and dx >= dz:
        axis = 0
    elif dy >= dx and dy >= dz:
        axis = 1
    else:
        axis = 2

    iv1 = _plane_line_interval(a, s1, axis)
    if iv1 is None:
        return False
    iv2 = _plane_line_interval(b, s2, axis)
    if iv2 is None:
        return False
    tol_t = eps * scale
    return iv1[0] <= iv2[1] + tol_t and iv2[0] <= iv1[1] + tol_t


def _tri_aabb(
    tri_idx: int,
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
) -> tuple[list[float], list[float]]:
    ia, ib, ic = triangles[tri_idx]
    ax, ay, az = vertices[ia]
    bx, by, bz = vertices[ib]
    cx, cy, cz = vertices[ic]
    return (
        [min(ax, bx, cx), min(ay, by, cy), min(az, bz, cz)],
        [max(ax, bx, cx), max(ay, by, cy), max(az, bz, cz)],
    )


def _tri_verts(
    tri_idx: int,
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
) -> tuple[
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
]:
    ia, ib, ic = triangles[tri_idx]
    return (vertices[ia], vertices[ib], vertices[ic])


_BVH_LEAF_SIZE = 8
_BVH_SORT_KEYS = (itemgetter(3, 0), itemgetter(4, 0), itemgetter(5, 0))

# TriEntry: (tri_idx, min_xyz, max_xyz, cx, cy, cz)
_TriEntry = tuple[int, list[float], list[float], float, float, float]
# BvhNode: (min_xyz, max_xyz, first, right, count)
# count > 0 -> leaf covering tris[first : first + count]
# count == 0 -> internal node with children nodes[first] and nodes[right]
_BvhNode = tuple[list[float], list[float], int, int, int]


def _aabb_extent_sum(b_min: list[float], b_max: list[float]) -> float:
    return (b_max[0] - b_min[0]) + (b_max[1] - b_min[1]) + (b_max[2] - b_min[2])


def _build_bvh(
    tri_indices: list[int],
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
) -> tuple[list[_BvhNode], list[_TriEntry]]:
    n = len(tri_indices)
    if n == 0:
        return [], []

    tris: list[_TriEntry] = []
    for tri_idx in tri_indices:
        tmin, tmax = _tri_aabb(tri_idx, vertices, triangles)
        cx = tmin[0] + 0.5 * (tmax[0] - tmin[0])
        cy = tmin[1] + 0.5 * (tmax[1] - tmin[1])
        cz = tmin[2] + 0.5 * (tmax[2] - tmin[2])
        tris.append((tri_idx, tmin, tmax, cx, cy, cz))

    placeholder: _BvhNode = ([0.0, 0.0, 0.0], [0.0, 0.0, 0.0], 0, 0, 0)
    nodes: list[_BvhNode] = [placeholder]
    stack: list[tuple[int, int, int]] = [(0, 0, n)]

    while stack:
        node_idx, start, end = stack.pop()
        nmin0 = nmin1 = nmin2 = math.inf
        nmax0 = nmax1 = nmax2 = -math.inf
        cmin0 = cmin1 = cmin2 = math.inf
        cmax0 = cmax1 = cmax2 = -math.inf

        for idx in range(start, end):
            _, tmin, tmax, cx, cy, cz = tris[idx]
            if tmin[0] < nmin0:
                nmin0 = tmin[0]
            if tmin[1] < nmin1:
                nmin1 = tmin[1]
            if tmin[2] < nmin2:
                nmin2 = tmin[2]
            if tmax[0] > nmax0:
                nmax0 = tmax[0]
            if tmax[1] > nmax1:
                nmax1 = tmax[1]
            if tmax[2] > nmax2:
                nmax2 = tmax[2]
            if cx < cmin0:
                cmin0 = cx
            if cy < cmin1:
                cmin1 = cy
            if cz < cmin2:
                cmin2 = cz
            if cx > cmax0:
                cmax0 = cx
            if cy > cmax1:
                cmax1 = cy
            if cz > cmax2:
                cmax2 = cz

        nmin = [nmin0, nmin1, nmin2]
        nmax = [nmax0, nmax1, nmax2]
        length = end - start
        if length <= _BVH_LEAF_SIZE:
            nodes[node_idx] = (nmin, nmax, start, 0, length)
            continue

        cext0 = cmax0 - cmin0
        cext1 = cmax1 - cmin1
        cext2 = cmax2 - cmin2
        if cext0 >= cext1 and cext0 >= cext2:
            axis = 0
        elif cext1 >= cext0 and cext1 >= cext2:
            axis = 1
        else:
            axis = 2

        # Median split: a midpoint split recurses once per triangle on graded spacing.
        sub = tris[start:end]
        sub.sort(key=_BVH_SORT_KEYS[axis])
        tris[start:end] = sub
        mid = start + length // 2

        left_idx = len(nodes)
        nodes.append(placeholder)
        right_idx = len(nodes)
        nodes.append(placeholder)
        nodes[node_idx] = (nmin, nmax, left_idx, right_idx, 0)

        stack.append((right_idx, mid, end))
        stack.append((left_idx, start, mid))

    return nodes, tris


def _components_intersect(
    bvh_a: tuple[list[_BvhNode], list[_TriEntry]],
    bvh_b: tuple[list[_BvhNode], list[_TriEntry]],
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
) -> bool:
    nodes_a, tris_a = bvh_a
    nodes_b, tris_b = bvh_b
    if not nodes_a or not nodes_b:
        return False
    if not _aabbs_overlap(nodes_a[0][0], nodes_a[0][1], nodes_b[0][0], nodes_b[0][1]):
        return False

    stack: list[tuple[int, int]] = [(0, 0)]
    while stack:
        ia, ib = stack.pop()
        na_min, na_max, na_first, na_right, na_count = nodes_a[ia]
        nb_min, nb_max, nb_first, nb_right, nb_count = nodes_b[ib]

        if na_count > 0 and nb_count > 0:
            for a_i in range(na_first, na_first + na_count):
                ta_idx, ta_min, ta_max, _, _, _ = tris_a[a_i]
                if not _aabbs_overlap(ta_min, ta_max, nb_min, nb_max):
                    continue
                va = None
                for b_i in range(nb_first, nb_first + nb_count):
                    tb_idx, tb_min, tb_max, _, _, _ = tris_b[b_i]
                    if _aabbs_overlap(ta_min, ta_max, tb_min, tb_max):
                        if va is None:
                            va = _tri_verts(ta_idx, vertices, triangles)
                        if _triangles_intersect_3d(va, _tri_verts(tb_idx, vertices, triangles)):
                            return True
            continue

        if na_count > 0:
            descend_a = False
        elif nb_count > 0:
            descend_a = True
        else:
            descend_a = _aabb_extent_sum(na_min, na_max) >= _aabb_extent_sum(nb_min, nb_max)

        if descend_a:
            ra_min, ra_max, _, _, _ = nodes_a[na_right]
            if _aabbs_overlap(ra_min, ra_max, nb_min, nb_max):
                stack.append((na_right, ib))
            la_min, la_max, _, _, _ = nodes_a[na_first]
            if _aabbs_overlap(la_min, la_max, nb_min, nb_max):
                stack.append((na_first, ib))
        else:
            rb_min, rb_max, _, _, _ = nodes_b[nb_right]
            if _aabbs_overlap(na_min, na_max, rb_min, rb_max):
                stack.append((ia, nb_right))
            lb_min, lb_max, _, _, _ = nodes_b[nb_first]
            if _aabbs_overlap(na_min, na_max, lb_min, lb_max):
                stack.append((ia, nb_first))

    return False


def _classify_point_in_component(
    p: tuple[float, float, float],
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
    comp_tris: list[int],
    comp_min: list[float],
    comp_max: list[float],
    omega_terms: list[float],
) -> str:
    px, py, pz = p
    if (
        px < comp_min[0]
        or px > comp_max[0]
        or py < comp_min[1]
        or py > comp_max[1]
        or pz < comp_min[2]
        or pz > comp_max[2]
    ):
        return "outside"

    omega_terms.clear()
    for tri_idx in comp_tris:
        ia, ib, ic = triangles[tri_idx]
        vax, vay, vaz = vertices[ia]
        vbx, vby, vbz = vertices[ib]
        vcx, vcy, vcz = vertices[ic]

        ax = vax - px
        ay = vay - py
        az = vaz - pz
        bx = vbx - px
        by = vby - py
        bz = vbz - pz
        cx = vcx - px
        cy = vcy - py
        cz = vcz - pz

        ra = math.sqrt(ax * ax + ay * ay + az * az)
        rb = math.sqrt(bx * bx + by * by + bz * bz)
        rc = math.sqrt(cx * cx + cy * cy + cz * cz)
        if ra == 0.0 or rb == 0.0 or rc == 0.0:
            return "boundary"

        num = (
            ax * (by * cz - bz * cy)
            + ay * (bz * cx - bx * cz)
            + az * (bx * cy - by * cx)
        )
        ab = ax * bx + ay * by + az * bz
        bc = bx * cx + by * cy + bz * cz
        ca = cx * ax + cy * ay + cz * az
        denom = ra * rb * rc + ab * rc + bc * ra + ca * rb

        if abs(num) <= 1e-12 * ra * rb * rc and denom <= 0.0:
            return "boundary"
        omega_terms.append(2.0 * math.atan2(num, denom))

    winding = _fsum(omega_terms) / (4.0 * math.pi)
    if not math.isfinite(winding):
        return "boundary"
    aw = abs(winding)
    if aw < 1e-3:
        return "outside"
    if abs(aw - 1.0) < 1e-3:
        return "inside"
    return "boundary"


def compute_mass_properties_from_flags(
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
    *,
    manifold: bool,
    closed: bool,
    oriented: bool,
) -> dict:
    """Compute mass properties dict matching ``port::geometry::properties::MassProperties``."""
    n_verts = len(vertices)
    area_terms: list[float] = []
    for a, b, c in triangles:
        if a < 0 or a >= n_verts or b < 0 or b >= n_verts or c < 0 or c >= n_verts:
            continue
        ax, ay, az = vertices[a]
        bx, by, bz = vertices[b]
        cx, cy, cz = vertices[c]
        ux = bx - ax
        uy = by - ay
        uz = bz - az
        vx = cx - ax
        vy = cy - ay
        vz = cz - az
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        area = 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz)
        if math.isfinite(area):
            area_terms.append(area)

    raw_area = _fsum(area_terms)
    surface_area = _normalize_zero(raw_area) if math.isfinite(raw_area) else 0.0

    invalid_reason: str | None
    if not triangles:
        invalid_reason = "empty-mesh"
    elif not manifold:
        invalid_reason = "not-manifold"
    elif not closed:
        invalid_reason = "open-shell"
    elif not oriented:
        invalid_reason = "not-oriented"
    else:
        invalid_reason = None

    if invalid_reason is not None:
        return _invalid_mass_properties(surface_area, invalid_reason)

    raw_components = _connected_components(triangles)
    comp_data: list[dict] = []

    for tri_indices in raw_components:
        vol_terms: list[float] = []
        cx_terms: list[float] = []
        cy_terms: list[float] = []
        cz_terms: list[float] = []

        c_min = [math.inf, math.inf, math.inf]
        c_max = [-math.inf, -math.inf, -math.inf]
        extremal_tris = [tri_indices[0]] * 6

        for tri_idx in tri_indices:
            a, b, c = triangles[tri_idx]
            if a < 0 or a >= n_verts or b < 0 or b >= n_verts or c < 0 or c >= n_verts:
                return _invalid_mass_properties(surface_area, "nonfinite-geometry")
            ax, ay, az = vertices[a]
            bx, by, bz = vertices[b]
            cx, cy, cz = vertices[c]
            if not (
                math.isfinite(ax)
                and math.isfinite(ay)
                and math.isfinite(az)
                and math.isfinite(bx)
                and math.isfinite(by)
                and math.isfinite(bz)
                and math.isfinite(cx)
                and math.isfinite(cy)
                and math.isfinite(cz)
            ):
                return _invalid_mass_properties(surface_area, "nonfinite-geometry")

            for px, py, pz in ((ax, ay, az), (bx, by, bz), (cx, cy, cz)):
                if px < c_min[0]:
                    c_min[0] = px
                    extremal_tris[0] = tri_idx
                if px > c_max[0]:
                    c_max[0] = px
                    extremal_tris[1] = tri_idx
                if py < c_min[1]:
                    c_min[1] = py
                    extremal_tris[2] = tri_idx
                if py > c_max[1]:
                    c_max[1] = py
                    extremal_tris[3] = tri_idx
                if pz < c_min[2]:
                    c_min[2] = pz
                    extremal_tris[4] = tri_idx
                if pz > c_max[2]:
                    c_max[2] = pz
                    extremal_tris[5] = tri_idx

            v6 = (
                ax * (by * cz - bz * cy)
                + ay * (bz * cx - bx * cz)
                + az * (bx * cy - by * cx)
            )
            v = v6 / 6.0
            vol_terms.append(v)
            cx_terms.append(v * (ax + bx + cx) / 4.0)
            cy_terms.append(v * (ay + by + cy) / 4.0)
            cz_terms.append(v * (az + bz + cz) / 4.0)

        signed_vol = _fsum(vol_terms)
        mx_sum = _fsum(cx_terms)
        my_sum = _fsum(cy_terms)
        mz_sum = _fsum(cz_terms)
        if not (
            math.isfinite(signed_vol)
            and math.isfinite(mx_sum)
            and math.isfinite(my_sum)
            and math.isfinite(mz_sum)
        ):
            return _invalid_mass_properties(surface_area, "nonfinite-geometry")
        if signed_vol == 0.0:
            return _invalid_mass_properties(surface_area, "zero-volume")

        orient_sign = 1.0 if signed_vol > 0.0 else -1.0
        unique_probe_tris = [tri_indices[0]]
        for t_idx in extremal_tris:
            if t_idx not in unique_probe_tris:
                unique_probe_tris.append(t_idx)
        probe_points: list[tuple[float, float, float]] = []
        for t_idx in unique_probe_tris:
            a, b, c = triangles[t_idx]
            ax, ay, az = vertices[a]
            bx, by, bz = vertices[b]
            cx, cy, cz = vertices[c]
            probe_points.append(
                (
                    (ax + bx + cx) / 3.0,
                    (ay + by + cy) / 3.0,
                    (az + bz + cz) / 3.0,
                )
            )

        comp_data.append(
            {
                "tri_indices": tri_indices,
                "abs_vol": abs(signed_vol),
                "pos_mx": orient_sign * mx_sum,
                "pos_my": orient_sign * my_sum,
                "pos_mz": orient_sign * mz_sum,
                "min": c_min,
                "max": c_max,
                "probe_points": probe_points,
            }
        )

    if len(comp_data) == 1:
        c = comp_data[0]
        mx = c["pos_mx"] / c["abs_vol"]
        my = c["pos_my"] / c["abs_vol"]
        mz = c["pos_mz"] / c["abs_vol"]
        if not (math.isfinite(mx) and math.isfinite(my) and math.isfinite(mz)):
            return _invalid_mass_properties(surface_area, "nonfinite-geometry")
        return {
            "surface_area": surface_area,
            "volume": _normalize_zero(c["abs_vol"]),
            "centroid": [_normalize_zero(mx), _normalize_zero(my), _normalize_zero(mz)],
            "volume_valid": True,
            "volume_invalid_reason": None,
        }

    k = len(comp_data)
    bvhs: list[tuple[list[_BvhNode], list[_TriEntry]] | None] = [None] * k
    for i in range(k):
        for j in range(i + 1, k):
            if _aabbs_overlap(
                comp_data[i]["min"],
                comp_data[i]["max"],
                comp_data[j]["min"],
                comp_data[j]["max"],
            ):
                bvh_i = bvhs[i]
                if bvh_i is None:
                    bvh_i = _build_bvh(comp_data[i]["tri_indices"], vertices, triangles)
                    bvhs[i] = bvh_i
                bvh_j = bvhs[j]
                if bvh_j is None:
                    bvh_j = _build_bvh(comp_data[j]["tri_indices"], vertices, triangles)
                    bvhs[j] = bvh_j
                if _components_intersect(bvh_i, bvh_j, vertices, triangles):
                    return _invalid_mass_properties(surface_area, "ambiguous-shells")

    depth = [0] * k
    omega_terms: list[float] = []

    for i, comp_i in enumerate(comp_data):
        for j, comp_j in enumerate(comp_data):
            if i == j or not _aabb_contained_in(
                comp_i["min"],
                comp_i["max"],
                comp_j["min"],
                comp_j["max"],
            ):
                continue
            saw_inside = False
            saw_outside = False
            for p in comp_i["probe_points"]:
                cls = _classify_point_in_component(
                    p,
                    vertices,
                    triangles,
                    comp_j["tri_indices"],
                    comp_j["min"],
                    comp_j["max"],
                    omega_terms,
                )
                if cls == "inside":
                    saw_inside = True
                elif cls == "outside":
                    saw_outside = True
                else:
                    return _invalid_mass_properties(surface_area, "ambiguous-shells")
            if saw_inside and saw_outside:
                return _invalid_mass_properties(surface_area, "ambiguous-shells")
            if saw_inside:
                # A volume sum that lost its precision cannot order the shells.
                if comp_i["abs_vol"] >= comp_j["abs_vol"]:
                    return _invalid_mass_properties(surface_area, "ambiguous-shells")
                depth[i] += 1

    total_vol_terms: list[float] = []
    total_mx_terms: list[float] = []
    total_my_terms: list[float] = []
    total_mz_terms: list[float] = []

    for i, comp in enumerate(comp_data):
        nest_sign = 1.0 if depth[i] % 2 == 0 else -1.0
        total_vol_terms.append(nest_sign * comp["abs_vol"])
        total_mx_terms.append(nest_sign * comp["pos_mx"])
        total_my_terms.append(nest_sign * comp["pos_my"])
        total_mz_terms.append(nest_sign * comp["pos_mz"])

    total_vol = _fsum(total_vol_terms)
    if not math.isfinite(total_vol) or total_vol <= 0.0:
        return _invalid_mass_properties(surface_area, "ambiguous-shells")

    mx = _fsum(total_mx_terms) / total_vol
    my = _fsum(total_my_terms) / total_vol
    mz = _fsum(total_mz_terms) / total_vol
    if not (math.isfinite(mx) and math.isfinite(my) and math.isfinite(mz)):
        return _invalid_mass_properties(surface_area, "nonfinite-geometry")

    return {
        "surface_area": surface_area,
        "volume": _normalize_zero(total_vol),
        "centroid": [_normalize_zero(mx), _normalize_zero(my), _normalize_zero(mz)],
        "volume_valid": True,
        "volume_invalid_reason": None,
    }
