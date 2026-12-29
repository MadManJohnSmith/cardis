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
