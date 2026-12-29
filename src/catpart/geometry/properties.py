"""Exact ``f64`` geometric mass properties over decoded triangle meshes.

Bit-for-bit parity twin of ``port/src/geometry/properties.rs``: computes
triangle surface area, signed-tetrahedron volume, and volume-weighted centroid
in IEEE-754 double precision using ``math.fsum``, guarded by ``mesh_stats``
topological invariants.
"""

from __future__ import annotations

import math


def _normalize_zero(v: float) -> float:
    return 0.0 if v == 0.0 else v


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
        return {
            "surface_area": surface_area,
            "volume": None,
            "centroid": None,
            "volume_valid": False,
            "volume_invalid_reason": invalid_reason,
        }

    vol_terms: list[float] = []
    cx_terms: list[float] = []
    cy_terms: list[float] = []
    cz_terms: list[float] = []

    for a, b, c in triangles:
        if a < 0 or a >= n_verts or b < 0 or b >= n_verts or c < 0 or c >= n_verts:
            continue
        ax, ay, az = vertices[a]
        bx, by, bz = vertices[b]
        cx, cy, cz = vertices[c]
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
    if not math.isfinite(signed_vol) or signed_vol == 0.0:
        return {
            "surface_area": surface_area,
            "volume": None,
            "centroid": None,
            "volume_valid": False,
            "volume_invalid_reason": "zero-volume",
        }

    mx = math.fsum(cx_terms) / signed_vol
    my = math.fsum(cy_terms) / signed_vol
    mz = math.fsum(cz_terms) / signed_vol
    if not (math.isfinite(mx) and math.isfinite(my) and math.isfinite(mz)):
        return {
            "surface_area": surface_area,
            "volume": None,
            "centroid": None,
            "volume_valid": False,
            "volume_invalid_reason": "nonfinite-geometry",
        }

    return {
        "surface_area": surface_area,
        "volume": _normalize_zero(abs(signed_vol)),
        "centroid": [_normalize_zero(mx), _normalize_zero(my), _normalize_zero(mz)],
        "volume_valid": True,
        "volume_invalid_reason": None,
    }
