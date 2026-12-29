"""Exact ``f64`` geometric mass properties over decoded triangle meshes.

Bit-for-bit parity twin of ``port/src/geometry/properties.rs``: computes
triangle surface area, per-component signed-tetrahedron volume, and
volume-weighted centroid in IEEE-754 double precision using ``math.fsum``,
guarded by ``mesh_stats`` topological invariants and solid-angle shell
nesting analysis.
"""

from __future__ import annotations

import math


def _normalize_zero(v: float) -> float:
    return 0.0 if v == 0.0 else v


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


def _components_intersect(
    comp_a: dict,
    comp_b: dict,
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
) -> bool:
    events: list[tuple[int, bool, list[float], list[float]]] = []
    count_a = 0
    count_b = 0

    for tri_idx in comp_a["tri_indices"]:
        tmin, tmax = _tri_aabb(tri_idx, vertices, triangles)
        if _aabbs_overlap(tmin, tmax, comp_b["min"], comp_b["max"]):
            events.append((tri_idx, False, tmin, tmax))
            count_a += 1
    if count_a == 0:
        return False

    for tri_idx in comp_b["tri_indices"]:
        tmin, tmax = _tri_aabb(tri_idx, vertices, triangles)
        if _aabbs_overlap(tmin, tmax, comp_a["min"], comp_a["max"]):
            events.append((tri_idx, True, tmin, tmax))
            count_b += 1
    if count_b == 0:
        return False

    ov_ext = [
        max(0.0, min(comp_a["max"][d], comp_b["max"][d]) - max(comp_a["min"][d], comp_b["min"][d]))
        for d in range(3)
    ]
    if ov_ext[0] >= ov_ext[1] and ov_ext[0] >= ov_ext[2]:
        axis = 0
    elif ov_ext[1] >= ov_ext[0] and ov_ext[1] >= ov_ext[2]:
        axis = 1
    else:
        axis = 2

    events.sort(key=lambda ev: (ev[2][axis], ev[1], ev[0]))

    active_a: list[tuple[int, bool, list[float], list[float]]] = []
    active_b: list[tuple[int, bool, list[float], list[float]]] = []

    for ev in events:
        tri_idx, is_b, tmin, tmax = ev
        if not is_b:
            active_b = [b for b in active_b if b[3][axis] >= tmin[axis]]
            va = _tri_verts(tri_idx, vertices, triangles)
            for b_idx, _, b_min, b_max in active_b:
                if _aabbs_overlap(tmin, tmax, b_min, b_max) and _triangles_intersect_3d(
                    va, _tri_verts(b_idx, vertices, triangles)
                ):
                    return True
            active_a.append(ev)
        else:
            active_a = [a for a in active_a if a[3][axis] >= tmin[axis]]
            vb = _tri_verts(tri_idx, vertices, triangles)
            for a_idx, _, a_min, a_max in active_a:
                if _aabbs_overlap(a_min, a_max, tmin, tmax) and _triangles_intersect_3d(
                    _tri_verts(a_idx, vertices, triangles), vb
                ):
                    return True
            active_b.append(ev)

    return False


def _classify_point_in_component(
    p: tuple[float, float, float],
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
    comp_tris: list[int],
    comp_min: list[float],
    comp_max: list[float],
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

    omega_terms: list[float] = []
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

    winding = math.fsum(omega_terms) / (4.0 * math.pi)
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

    raw_area = math.fsum(area_terms)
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

        signed_vol = math.fsum(vol_terms)
        mx_sum = math.fsum(cx_terms)
        my_sum = math.fsum(cy_terms)
        mz_sum = math.fsum(cz_terms)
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
    for i in range(k):
        for j in range(i + 1, k):
            if _aabbs_overlap(
                comp_data[i]["min"],
                comp_data[i]["max"],
                comp_data[j]["min"],
                comp_data[j]["max"],
            ) and _components_intersect(comp_data[i], comp_data[j], vertices, triangles):
                return _invalid_mass_properties(surface_area, "ambiguous-shells")

    contains = [[False] * k for _ in range(k)]
    for i in range(k):
        for j in range(k):
            if i == j:
                continue
            if not _aabbs_overlap(
                comp_data[i]["min"],
                comp_data[i]["max"],
                comp_data[j]["min"],
                comp_data[j]["max"],
            ):
                continue
            saw_inside = False
            saw_outside = False
            for p in comp_data[i]["probe_points"]:
                cls = _classify_point_in_component(
                    p,
                    vertices,
                    triangles,
                    comp_data[j]["tri_indices"],
                    comp_data[j]["min"],
                    comp_data[j]["max"],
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
                if comp_data[i]["abs_vol"] >= comp_data[j][
                    "abs_vol"
                ] or not _aabb_contained_in(
                    comp_data[i]["min"],
                    comp_data[i]["max"],
                    comp_data[j]["min"],
                    comp_data[j]["max"],
                ):
                    return _invalid_mass_properties(surface_area, "ambiguous-shells")
                contains[j][i] = True

    for i in range(k):
        for j in range(i + 1, k):
            if contains[i][j] and contains[j][i]:
                return _invalid_mass_properties(surface_area, "ambiguous-shells")

    total_vol_terms: list[float] = []
    total_mx_terms: list[float] = []
    total_my_terms: list[float] = []
    total_mz_terms: list[float] = []

    for i, comp in enumerate(comp_data):
        depth = sum(1 for j in range(k) if j != i and contains[j][i])
        nest_sign = 1.0 if depth % 2 == 0 else -1.0
        total_vol_terms.append(nest_sign * comp["abs_vol"])
        total_mx_terms.append(nest_sign * comp["pos_mx"])
        total_my_terms.append(nest_sign * comp["pos_my"])
        total_mz_terms.append(nest_sign * comp["pos_mz"])

    total_vol = math.fsum(total_vol_terms)
    if not math.isfinite(total_vol) or total_vol <= 0.0:
        return _invalid_mass_properties(surface_area, "ambiguous-shells")

    mx = math.fsum(total_mx_terms) / total_vol
    my = math.fsum(total_my_terms) / total_vol
    mz = math.fsum(total_mz_terms) / total_vol
    if not (math.isfinite(mx) and math.isfinite(my) and math.isfinite(mz)):
        return _invalid_mass_properties(surface_area, "nonfinite-geometry")

    return {
        "surface_area": surface_area,
        "volume": _normalize_zero(total_vol),
        "centroid": [_normalize_zero(mx), _normalize_zero(my), _normalize_zero(mz)],
        "volume_valid": True,
        "volume_invalid_reason": None,
    }
