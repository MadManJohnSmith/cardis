"""CATIA camera presets, background/resolution parsing, and projection math.

Camera presets match ``site/viewer/cadviews.js`` (CATIA coordinate axes:
Z up, Y depth) and background/resolution constants match
``site/viewer/display_snapshot.js``.
"""

from __future__ import annotations

import dataclasses
import math
import re

DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 720
MAX_RENDER_DIM = 4096
DEFAULT_FOV_DEG = 45.0
FRAME_FIT_MARGIN = 1.15

VIEW_NAMES: tuple[str, ...] = (
    "iso",
    "front",
    "back",
    "top",
    "bottom",
    "left",
    "right",
)

PROJECTION_NAMES: tuple[str, ...] = ("perspective", "ortho")

# Standard CATIA views in CATIA's coordinate axes (matching site/viewer/cadviews.js).
# ``dir`` points from model center toward the camera; ``up`` is screen-up.
CATIA_VIEW_PRESETS: dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]] = {
    "iso": ((1.0, 1.0, 1.0), (0.0, 0.0, 1.0)),
    "front": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    "back": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "bottom": ((0.0, 0.0, -1.0), (0.0, -1.0, 0.0)),
    "left": ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "right": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
}

# Background presets matching site/viewer/display_snapshot.js.
BACKGROUND_PRESETS: dict[str, str] = {
    "dark": "#111214",
    "light": "#f2efe8",
    "white": "#ffffff",
}

_RES_RE = re.compile(r"^\s*(\d+)\s*[xX]\s*(\d+)\s*$")
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")

Vec3 = tuple[float, float, float]


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(v: Vec3) -> float:
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def normalize(v: Vec3, *, label: str = "vector") -> Vec3:
    """Return unit-length vector, raising :class:`ValueError` on zero/non-finite."""
    if not all(math.isfinite(c) for c in v):
        raise ValueError(f"{label} must contain finite numbers, got {v!r}")
    length = _norm(v)
    if math.isinf(length):
        # Squaring overflowed: rescale by the largest component first.
        largest = max(abs(c) for c in v)
        v = (v[0] / largest, v[1] / largest, v[2] / largest)
        length = _norm(v)
    if length < 1e-12:
        raise ValueError(f"{label} must be non-zero")
    return (v[0] / length, v[1] / length, v[2] / length)


def parse_resolution(value: str) -> tuple[int, int]:
    """Parse ``<width>x<height>`` capped at :data:`MAX_RENDER_DIM` (4096x4096)."""
    match = _RES_RE.match(value)
    if not match:
        raise ValueError(
            f"invalid resolution {value!r}; expected <width>x<height> (e.g. 1280x720)"
        )
    width = int(match.group(1))
    height = int(match.group(2))
    if width < 1 or height < 1:
        raise ValueError(
            f"resolution dimensions must be >= 1, got {width}x{height}"
        )
    if width > MAX_RENDER_DIM or height > MAX_RENDER_DIM:
        raise ValueError(
            f"resolution {width}x{height} exceeds maximum {MAX_RENDER_DIM}x{MAX_RENDER_DIM}"
        )
    return (width, height)


def parse_vec3(value: str, *, label: str = "vector") -> Vec3:
    """Parse a comma-separated 3D vector ``x,y,z`` into a non-zero float triple."""
    parts = [part.strip() for part in value.split(",")]
    if len(parts) != 3:
        raise ValueError(
            f"invalid {label} {value!r}; expected 3 comma-separated numbers (x,y,z)"
        )
    try:
        vec = (float(parts[0]), float(parts[1]), float(parts[2]))
    except ValueError as exc:
        raise ValueError(
            f"invalid {label} {value!r}; expected 3 comma-separated numbers (x,y,z)"
        ) from exc
    normalize(vec, label=label)
    return vec


def parse_background(
    value: str,
    *,
    transparent: bool = False,
) -> tuple[str | None, tuple[int, int, int, int]]:
    """Resolve ``--background`` and ``--no-background`` to ``(hex_or_none, rgba)``."""
    if transparent:
        return (None, (0, 0, 0, 0))
    lowered = value.strip().lower()
    if lowered in BACKGROUND_PRESETS:
        hex_str = BACKGROUND_PRESETS[lowered]
    else:
        match = _HEX_RE.match(lowered)
        if not match:
            presets = ", ".join(BACKGROUND_PRESETS)
            raise ValueError(
                f"invalid background {value!r}; expected one of ({presets}) or a 6-digit hex color (#rrggbb)"
            )
        hex_str = f"#{match.group(1).lower()}"
    r = int(hex_str[1:3], 16)
    g = int(hex_str[3:5], 16)
    b = int(hex_str[5:7], 16)
    return (hex_str, (r, g, b, 255))


def _fallback_up(direction: Vec3) -> Vec3:
    """Pick a deterministic up vector not parallel to ``direction``."""
    for candidate in ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)):
        if abs(_dot(direction, candidate)) < 0.99:
            return candidate
    return (0.0, 1.0, 0.0)


@dataclasses.dataclass(frozen=True)
class CameraBasis:
    """Orthonormal right-handed camera basis and fitted projection parameters."""

    center: Vec3
    direction: Vec3  # unit vector from center toward camera
    right: Vec3      # unit screen-right vector
    up: Vec3         # unit screen-up vector (orthogonalized to direction)
    projection: str  # "perspective" | "ortho"
    distance: float  # camera distance from center along direction (perspective)
    tan_half_fovy: float
    tan_half_fovx: float
    ortho_half_w: float
    ortho_half_h: float


def resolve_camera_vectors(
    view: str = "iso",
    camera_direction: Vec3 | None = None,
    up: Vec3 | None = None,
) -> tuple[str | None, Vec3, Vec3]:
    """Resolve view preset or custom ``(camera_direction, up)`` into orthonormalized vectors.

    Returns ``(resolved_view_name_or_none, unit_dir, unit_up)``.
    """
    if view not in CATIA_VIEW_PRESETS:
        valid = ", ".join(VIEW_NAMES)
        raise ValueError(f"unknown view {view!r}; expected one of: {valid}")

    preset_dir, preset_up = CATIA_VIEW_PRESETS[view]
    if camera_direction is not None:
        unit_dir = normalize(camera_direction, label="camera-direction")
        resolved_view: str | None = None
        if up is not None:
            raw_up = normalize(up, label="up")
            if _norm(_cross(unit_dir, raw_up)) < 1e-6:
                raise ValueError("camera-direction and up vectors must not be collinear")
        else:
            raw_up = _fallback_up(unit_dir)
    else:
        unit_dir = normalize(preset_dir, label="view direction")
        if up is not None:
            raw_up = normalize(up, label="up")
            if _norm(_cross(unit_dir, raw_up)) < 1e-6:
                raise ValueError(
                    f"up vector {up!r} is collinear with view {view!r} direction"
                )
            resolved_view = None
        else:
            raw_up = normalize(preset_up, label="view up")
            resolved_view = view

    # Forward looks from camera toward center: forward = -unit_dir.
    # right = normalize(cross(forward, raw_up)) = normalize(cross(raw_up, unit_dir))
    right = normalize(_cross(raw_up, unit_dir), label="camera right")
    ortho_up = normalize(_cross(unit_dir, right), label="camera up")
    return (resolved_view, unit_dir, ortho_up)


def fit_camera(
    vertices: list[Vec3] | tuple[Vec3, ...],
    width: int,
    height: int,
    *,
    view: str = "iso",
    camera_direction: Vec3 | None = None,
    up: Vec3 | None = None,
    projection: str = "perspective",
    fov_deg: float = DEFAULT_FOV_DEG,
    margin: float = FRAME_FIT_MARGIN,
) -> tuple[str | None, CameraBasis]:
    """Fit a perspective or orthographic camera tightly around ``vertices``."""
    if projection not in PROJECTION_NAMES:
        valid = ", ".join(PROJECTION_NAMES)
        raise ValueError(f"unknown projection {projection!r}; expected one of: {valid}")

    resolved_view, unit_dir, ortho_up = resolve_camera_vectors(
        view=view,
        camera_direction=camera_direction,
        up=up,
    )
    right = normalize(_cross(ortho_up, unit_dir), label="camera right")
    aspect = max(width / max(height, 1), 1e-6)
    tan_half_fovy = math.tan(math.radians(fov_deg * 0.5))
    tan_half_fovx = tan_half_fovy * aspect

    if not vertices:
        basis = CameraBasis(
            center=(0.0, 0.0, 0.0),
            direction=unit_dir,
            right=right,
            up=ortho_up,
            projection=projection,
            distance=2.0,
            tan_half_fovy=tan_half_fovy,
            tan_half_fovx=tan_half_fovx,
            ortho_half_w=aspect,
            ortho_half_h=1.0,
        )
        return (resolved_view, basis)

    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    for x, y, z in vertices:
        if x < min_x:
            min_x = x
        if y < min_y:
            min_y = y
        if z < min_z:
            min_z = z
        if x > max_x:
            max_x = x
        if y > max_y:
            max_y = y
        if z > max_z:
            max_z = z

    cx = (min_x + max_x) * 0.5
    cy = (min_y + max_y) * 0.5
    cz = (min_z + max_z) * 0.5

    rx, ry, rz = right
    ux, uy, uz = ortho_up
    dx, dy, dz = unit_dir

    max_abs_x = 0.0
    max_abs_y = 0.0
    max_z_cam = float("-inf")
    min_dist = 0.0

    for vx, vy, vz in vertices:
        px = vx - cx
        py = vy - cy
        pz = vz - cz
        xc = px * rx + py * ry + pz * rz
        yc = px * ux + py * uy + pz * uz
        zc = px * dx + py * dy + pz * dz
        ax = abs(xc)
        ay = abs(yc)
        if ax > max_abs_x:
            max_abs_x = ax
        if ay > max_abs_y:
            max_abs_y = ay
        if zc > max_z_cam:
            max_z_cam = zc
        req = zc + max(ax / tan_half_fovx, ay / tan_half_fovy) * margin
        if req > min_dist:
            min_dist = req

    # Handle single-point / degenerate meshes cleanly.
    if max_abs_x < 1e-6 and max_abs_y < 1e-6:
        ortho_half_h = 1.0
        ortho_half_w = aspect
        distance = max(max_z_cam + 2.0, 2.0)
    else:
        ortho_half_h = max(max_abs_y, max_abs_x / aspect) * margin
        ortho_half_w = ortho_half_h * aspect
        # Ensure camera is strictly in front of the nearest vertex.
        distance = max(min_dist, max_z_cam + max(ortho_half_h, 1e-3))

    basis = CameraBasis(
        center=(cx, cy, cz),
        direction=unit_dir,
        right=right,
        up=ortho_up,
        projection=projection,
        distance=distance,
        tan_half_fovy=tan_half_fovy,
        tan_half_fovx=tan_half_fovx,
        ortho_half_w=ortho_half_w,
        ortho_half_h=ortho_half_h,
    )
    return (resolved_view, basis)
