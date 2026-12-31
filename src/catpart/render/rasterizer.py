"""Pure-Python Z-buffer software rasterizer with per-face Lambertian shading.

Supports:
- Triangle meshes: analytical scanline x-span rasterization with depth
  interpolation and two-sided per-face Lambertian lighting (ambient + key
  + fill in camera space).
- Vertices-only meshes (0 triangles): projects vertices and plots 3x3
  depth-tested markers.
- Empty meshes (0 vertices): returns a background-only RGBA buffer.
"""

from __future__ import annotations

import array
import math
from typing import Sequence

from catpart.render.camera import CameraBasis, Vec3

# Clean neutral CAD steel-slate base color (RGB).
_BASE_COLOR = (176.0, 190.0, 206.0)
# Point-cloud fallback marker color (clearly visible on dark, light, white, and alpha=0).
_POINT_COLOR = (88, 148, 210, 255)

# Normalized directional light vectors in camera space (+X right, +Y up, +Z toward viewer).
def _unit(x: float, y: float, z: float) -> Vec3:
    length = math.sqrt(x * x + y * y + z * z)
    return (x / length, y / length, z / length)


_KEY_LIGHT = _unit(0.42, 0.54, 0.73)
_FILL_LIGHT = _unit(-0.50, -0.25, 0.45)
_AMBIENT = 0.24
_KEY_INTENSITY = 0.68
_FILL_INTENSITY = 0.18


def _shade_face_cam(
    nx: float,
    ny: float,
    nz: float,
) -> tuple[int, int, int]:
    """Compute two-sided Lambertian RGB color from a camera-space face normal."""
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length < 1e-12:
        intensity = _AMBIENT + 0.35
    else:
        inv = 1.0 / length
        ux = nx * inv
        uy = ny * inv
        uz = nz * inv
        # Two-sided shading ensures open shells / inward faces remain legible.
        if uz < 0.0:
            ux = -ux
            uy = -uy
            uz = -uz
        key = max(0.0, ux * _KEY_LIGHT[0] + uy * _KEY_LIGHT[1] + uz * _KEY_LIGHT[2])
        fill = max(0.0, ux * _FILL_LIGHT[0] + uy * _FILL_LIGHT[1] + uz * _FILL_LIGHT[2])
        intensity = min(1.0, _AMBIENT + _KEY_INTENSITY * key + _FILL_INTENSITY * fill)
    r = int(min(255, max(0, round(_BASE_COLOR[0] * intensity))))
    g = int(min(255, max(0, round(_BASE_COLOR[1] * intensity))))
    b = int(min(255, max(0, round(_BASE_COLOR[2] * intensity))))
    return (r, g, b)


def _project_vertices(
    vertices: Sequence[Vec3],
    camera: CameraBasis,
    width: int,
    height: int,
) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]]]:
    """Transform vertices to camera space and screen space ``(sx, sy, depth)``.

    Smaller ``depth`` means closer to the camera.
    """
    cx, cy, cz = camera.center
    rx, ry, rz = camera.right
    ux, uy, uz = camera.up
    dx, dy, dz = camera.direction

    half_w_px = (width - 1) * 0.5
    half_h_px = (height - 1) * 0.5
    is_ortho = camera.projection == "ortho"

    cam_coords: list[tuple[float, float, float]] = []
    screen_coords: list[tuple[float, float, float]] = []

    if is_ortho:
        inv_hw = 1.0 / max(camera.ortho_half_w, 1e-9)
        inv_hh = 1.0 / max(camera.ortho_half_h, 1e-9)
        for vx, vy, vz in vertices:
            px = vx - cx
            py = vy - cy
            pz = vz - cz
            xc = px * rx + py * ry + pz * rz
            yc = px * ux + py * uy + pz * uz
            zc = px * dx + py * dy + pz * dz
            cam_coords.append((xc, yc, zc))
            sx = (xc * inv_hw + 1.0) * half_w_px
            sy = (1.0 - yc * inv_hh) * half_h_px
            # Depth increases moving away from the camera.
            depth = -zc
            screen_coords.append((sx, sy, depth))
    else:
        dist = camera.distance
        inv_tx = 1.0 / max(camera.tan_half_fovx, 1e-9)
        inv_ty = 1.0 / max(camera.tan_half_fovy, 1e-9)
        for vx, vy, vz in vertices:
            px = vx - cx
            py = vy - cy
            pz = vz - cz
            xc = px * rx + py * ry + pz * rz
            yc = px * ux + py * uy + pz * uz
            zc = px * dx + py * dy + pz * dz
            cam_coords.append((xc, yc, zc))
            depth = dist - zc
            if depth < 1e-6:
                depth = 1e-6
            inv_d = 1.0 / depth
            ndc_x = xc * inv_d * inv_tx
            ndc_y = yc * inv_d * inv_ty
            sx = (ndc_x + 1.0) * half_w_px
            sy = (1.0 - ndc_y) * half_h_px
            # 1/depth, not depth, is affine in screen space under perspective.
            screen_coords.append((sx, sy, -inv_d))

    return cam_coords, screen_coords


def _rasterize_triangle(
    fb: bytearray,
    zbuf: array.array,
    width: int,
    height: int,
    p0: tuple[float, float, float],
    p1: tuple[float, float, float],
    p2: tuple[float, float, float],
    r: int,
    g: int,
    b: int,
) -> None:
    """Scanline-rasterize one flat-shaded triangle into ``fb`` and ``zbuf``."""
    # Sort vertices by screen Y ascending: y0 <= y1 <= y2.
    if p1[1] < p0[1]:
        p0, p1 = p1, p0
    if p2[1] < p0[1]:
        p0, p2 = p2, p0
    if p2[1] < p1[1]:
        p1, p2 = p2, p1

    x0, y0, z0 = p0
    x1, y1, z1 = p1
    x2, y2, z2 = p2

    total_h = y2 - y0
    if total_h < 1e-6:
        return

    y_start = max(0, math.ceil(y0 - 0.5))
    y_end = min(height - 1, math.floor(y2 - 0.5))
    if y_start > y_end:
        return

    inv_total_h = 1.0 / total_h
    upper_h = y1 - y0
    lower_h = y2 - y1
    inv_upper_h = (1.0 / upper_h) if upper_h > 1e-6 else 0.0
    inv_lower_h = (1.0 / lower_h) if lower_h > 1e-6 else 0.0
    w_minus_1 = width - 1

    for y in range(y_start, y_end + 1):
        yc = y + 0.5
        alpha = (yc - y0) * inv_total_h
        xa = x0 + (x2 - x0) * alpha
        za = z0 + (z2 - z0) * alpha

        if yc < y1 and upper_h > 1e-6:
            beta = (yc - y0) * inv_upper_h
            xb = x0 + (x1 - x0) * beta
            zb = z0 + (z1 - z0) * beta
        elif lower_h > 1e-6:
            beta = (yc - y1) * inv_lower_h
            xb = x1 + (x2 - x1) * beta
            zb = z1 + (z2 - z1) * beta
        else:
            continue

        if xa > xb:
            xa, xb = xb, xa
            za, zb = zb, za

        xs = math.ceil(xa - 0.5)
        xe = math.floor(xb - 0.5)
        if xs < 0:
            xs = 0
        if xe > w_minus_1:
            xe = w_minus_1
        if xs > xe:
            continue

        span = xb - xa
        if span > 1e-6:
            dz_dx = (zb - za) / span
            z = za + ((xs + 0.5) - xa) * dz_dx
        else:
            dz_dx = 0.0
            z = za

        row_base = y * width
        for x in range(xs, xe + 1):
            idx = row_base + x
            if z < zbuf[idx]:
                zbuf[idx] = z
                off = idx * 4
                fb[off] = r
                fb[off + 1] = g
                fb[off + 2] = b
                fb[off + 3] = 255
            z += dz_dx


def _rasterize_points(
    fb: bytearray,
    zbuf: array.array,
    width: int,
    height: int,
    screen_coords: Sequence[tuple[float, float, float]],
) -> None:
    """Plot 3x3 depth-tested markers for a vertices-only mesh."""
    pr, pg, pb, pa = _POINT_COLOR
    radius = 1
    for sx, sy, depth in screen_coords:
        cx = int(round(sx))
        cy = int(round(sy))
        if cx < -radius or cx >= width + radius or cy < -radius or cy >= height + radius:
            continue
        y0 = max(0, cy - radius)
        y1 = min(height - 1, cy + radius)
        x0 = max(0, cx - radius)
        x1 = min(width - 1, cx + radius)
        for y in range(y0, y1 + 1):
            row_base = y * width
            for x in range(x0, x1 + 1):
                idx = row_base + x
                if depth < zbuf[idx]:
                    zbuf[idx] = depth
                    off = idx * 4
                    fb[off] = pr
                    fb[off + 1] = pg
                    fb[off + 2] = pb
                    fb[off + 3] = pa


def rasterize_mesh(
    vertices: Sequence[Vec3],
    triangles: Sequence[tuple[int, int, int]],
    camera: CameraBasis,
    width: int,
    height: int,
    background_rgba: tuple[int, int, int, int],
) -> tuple[bytearray, str]:
    """Rasterize ``(vertices, triangles)`` into a flat RGBA ``bytearray``.

    Returns ``(rgba_pixels, render_mode)`` where ``render_mode`` is one of
    ``"triangles"``, ``"points"``, or ``"empty"``.
    """
    pixel_count = width * height
    fb = bytearray(bytes(background_rgba) * pixel_count)

    if not vertices:
        return (fb, "empty")

    zbuf = array.array("f", [float("inf")]) * pixel_count
    cam_coords, screen_coords = _project_vertices(vertices, camera, width, height)

    if not triangles:
        _rasterize_points(fb, zbuf, width, height, screen_coords)
        return (fb, "points")

    num_verts = len(vertices)
    for a, b, c in triangles:
        if a < 0 or b < 0 or c < 0 or a >= num_verts or b >= num_verts or c >= num_verts:
            continue
        p0 = screen_coords[a]
        p1 = screen_coords[b]
        p2 = screen_coords[c]
        # Skip degenerate screen-space triangles early.
        area2 = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0])
        if abs(area2) < 1e-6:
            continue
        c0 = cam_coords[a]
        c1 = cam_coords[b]
        c2 = cam_coords[c]
        ux = c1[0] - c0[0]
        uy = c1[1] - c0[1]
        uz = c1[2] - c0[2]
        wx = c2[0] - c0[0]
        wy = c2[1] - c0[1]
        wz = c2[2] - c0[2]
        nx = uy * wz - uz * wy
        ny = uz * wx - ux * wz
        nz = ux * wy - uy * wx
        r, g, b_col = _shade_face_cam(nx, ny, nz)
        _rasterize_triangle(fb, zbuf, width, height, p0, p1, p2, r, g, b_col)

    return (fb, "triangles")
