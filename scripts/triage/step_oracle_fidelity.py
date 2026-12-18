#!/usr/bin/env python3
"""cp-10: CATIA TR-1700 face/solid fidelity matcher for exact STEP exports.

Compares the faces of a STEP file exported by this project against the
native CATIA oracle catalog produced by ``cp-01``
(``step_oracle_catalog.py`` -> ``oracle_solids.jsonl``), per product and
per solid, and reports the two pre-registered fidelity figures
(``docs/agents/archive/exact-step-coding-plan-2026-12-06.md`` section 1):

* ``matched_strict_1to1``: strict bipartite 1:1 face matching, one of our
  faces against one CATIA face, by surface type and geometric parameters.
* ``matched_halfcyl_equiv``: the same matching plus the CATIA half-cylinder
  equivalence. CATIA often exports a 360-degree cylinder as two 180-degree
  half faces; when our exporter emits one full ``CYLINDRICAL_SURFACE``, a
  group of CATIA faces is credited only if they share the same
  ``(origin, axis, radius)`` inside the tolerance band, their angular spans
  tile exactly 360 degrees with no overlap (any group size >= 2), they share
  one axial range, and the full face is not already serving another group.
  Both numbers are always reported side by side, never collapsed into one.

Two tolerance bands are evaluated:

* ``tight``: axis/normal angle <= 1e-6 rad, distance/radius <= 1e-3 mm.
* ``standard``: angle <= 1e-4 rad, distance/radius <= 1e-3 mm (the band
  that absorbs f32 tessellation precision around X = -4682 mm).

Frames. The CATIA oracle coordinates are compared after a per-product
transform. The per-STEP raw->mm scale is ``JOIN_SCALES`` from
``p32_w9_step_oracle_join.py`` (1.0, 1000.0, or ``None``). ``None`` means
the W5/W9 convention gives no absolute-frame check (outlier-polluted
cloud or foreign frame); the row is then explicitly labelled
``local_frame_unit_<unit>`` and its unit is normalised to mm from the
STEP's declared ``SI_UNIT`` prefix (finest prefix wins when the writer
declares several; ``CONVERSION_BASED_UNIT('METRE', ...)`` counts as a
metre). With ``--w9-dir`` the W9 walk (``resolve_owned_assembly``) gives
each product instance its own pose ``[tx,ty,tz,qw,qx,qy,qz]``; because
CATIA's export bakes the placement into the solid coordinates, the oracle
is mapped back into the part frame with the INVERSE pose
(``instance_transform``), rotation and translation. Products without a
walk pose keep the declared scale with identity pose, explicitly labelled
``*_identity_rotation``. The core API takes any ``Transform``, which is
what the selftest exercises (90-degree rotation + translation + 1000x).

Solid pairing (P0-4) never runs a greedy pass: oracle and exported solids
are indexed by product (from the join) and by a signature/bbox bucket,
and each bucket is solved with an optimal Hungarian assignment
(``_hungarian``, stdlib, deterministic). Face descriptors are normalised
once at load. ``--report`` prints the effect table on the real join
without needing exported STEPs.

Unmatched CATIA faces are classified as one of: ``missing_solid_export``,
``unsupported_surface_type``, ``angle_mismatch``,
``offset_or_radius_mismatch``, ``extra_or_missing_face_count`` or
``frame_unaligned``.

The Issue #83 verdict is evaluated from the per-STEP percentages:
``issue_83_pass = (count(step with pct > 50) >= 5)`` out of the nine STEP
exports. Exactly 50.0 percent does not pass.

CLI::

    .venv/bin/python scripts/triage/step_oracle_fidelity.py \\
        --oracle-jsonl ~/.local/state/catpart-parser/exact-step/oracle_solids.jsonl \\
        --join-csv docs/evidence/data/catia-step-oracle-join.csv \\
        --exported-dir <dir with our .stp exports> \\
        --out-csv docs/evidence/data/catia-step-fidelity.csv \\
        --unmatched-csv docs/evidence/data/catia-step-fidelity-unmatched.csv

``--selftest`` runs the synthetic positive/negative battery in memory plus
a tiny in-tmp STEP parse; it needs neither ``w9-sub`` nor the oracle JSONL.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import p30_step_oracle as p30  # noqa: E402
import p32_w9_step_oracle_join as p32  # noqa: E402
import step_oracle_catalog as catalog  # noqa: E402

_ENT_RE = p30._ENT_RE
_COMPLEX_RE = p30._COMPLEX_RE
_split_top = p30._split_top
_ref = p30._ref
_str = p30._str
_floats = p30._floats

ANALYTIC_SURFACES = catalog.ANALYTIC_SURFACES
BSPLINE_SURFACE = catalog.BSPLINE_SURFACE
SUPPORTED_ENTITIES = frozenset(ANALYTIC_SURFACES) | {BSPLINE_SURFACE}

PLANE = "PLANE"
CYLINDER = "CYLINDRICAL_SURFACE"
CONE = "CONICAL_SURFACE"
SPHERE = "SPHERICAL_SURFACE"
TORUS = "TOROIDAL_SURFACE"


# ---------------------------------------------------------------------------
# Small vector helpers (plain tuples, float64)
# ---------------------------------------------------------------------------

def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a) -> float:
    return math.sqrt(_dot(a, a))


def _sub(a, b) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b) -> tuple[float, float, float]:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, s: float) -> tuple[float, float, float]:
    return (a[0] * s, a[1] * s, a[2] * s)


def _neg(a) -> tuple[float, float, float]:
    return (-a[0], -a[1], -a[2])


def _normalize(a) -> tuple[float, float, float]:
    n = _norm(a)
    if n == 0.0:
        return (0.0, 0.0, 1.0)
    return (a[0] / n, a[1] / n, a[2] / n)


def _axis_angle(a, b) -> float:
    """Sign-agnostic angle between two axes/normals, radians."""
    c = max(-1.0, min(1.0, abs(_dot(_normalize(a), _normalize(b)))))
    return math.acos(c)


def _point_axis_distance(p, origin, axis) -> float:
    d = _sub(p, origin)
    a = _normalize(axis)
    perp = _sub(d, _mul(a, _dot(d, a)))
    return _norm(perp)


def _line_line_distance(o1, a1, o2, a2) -> float:
    """Perpendicular distance between two (infinite) axes."""
    a1 = _normalize(a1)
    a2 = _normalize(a2)
    cross = _cross(a1, a2)
    n = _norm(cross)
    d = _sub(o2, o1)
    if n > 1e-9:
        return abs(_dot(d, cross)) / n
    return _point_axis_distance(o2, o1, a1)


# ---------------------------------------------------------------------------
# Tolerance bands and transforms
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Band:
    name: str
    angle: float
    distance: float


TIGHT = Band("tight", 1e-6, 1e-3)
STANDARD = Band("standard", 1e-4, 1e-3)
BANDS = (TIGHT, STANDARD)

#: Extent comparisons are lengths in mm: f32 exports lose ~5e-4 mm at
#: X = -4682 mm, so 0.01 mm absorbs the noise without merging real patches.
_EXTENT_TOL_MM = 1e-2
#: Angular coverage tolerance for half-cylinder complementarity, degrees.
_EXTENT_TOL_DEG = 0.05

_IDENTITY3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


@dataclass(frozen=True)
class Transform:
    """Rigid placement + uniform raw->mm scale for one product instance.

    A point maps as ``t + scale * R @ p``: the scale converts the CATIA
    export's raw units to mm (``JOIN_SCALES``), ``R``/``t`` are the W9 law-R
    instance placement in mm. Axes rotate, radii scale.

    ``identity_pose`` marks a transform that carries no instance placement
    (only the unit scale): its oracle faces stay in the export's own frame,
    so a large residual there is a frame problem, not a geometry one.
    """

    rotation: tuple = _IDENTITY3
    translation: tuple = (0.0, 0.0, 0.0)
    scale: float = 1.0
    label: str = "identity"

    @property
    def identity_pose(self) -> bool:
        return (self.rotation == _IDENTITY3
                and self.translation == (0.0, 0.0, 0.0))

    def point(self, p):
        r = self.rotation
        s = self.scale
        return (
            self.translation[0] + s * (r[0][0] * p[0] + r[0][1] * p[1] + r[0][2] * p[2]),
            self.translation[1] + s * (r[1][0] * p[0] + r[1][1] * p[1] + r[1][2] * p[2]),
            self.translation[2] + s * (r[2][0] * p[0] + r[2][1] * p[1] + r[2][2] * p[2]),
        )

    def direction(self, d):
        r = self.rotation
        return _normalize((
            r[0][0] * d[0] + r[0][1] * d[1] + r[0][2] * d[2],
            r[1][0] * d[0] + r[1][1] * d[1] + r[1][2] * d[2],
            r[2][0] * d[0] + r[2][1] * d[1] + r[2][2] * d[2],
        ))

    def radius(self, value: float) -> float:
        return abs(self.scale) * value


def rotation_deg(axis: str, degrees: float) -> tuple:
    """Right-handed rotation matrix about ``x``/``y``/``z`` (selftest/tests)."""
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    if axis == "x":
        return ((1.0, 0.0, 0.0), (0.0, c, -s), (0.0, s, c))
    if axis == "y":
        return ((c, 0.0, s), (0.0, 1.0, 0.0), (-s, 0.0, c))
    return ((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0))


#: mm per SI metre prefix (STEP ``SI_UNIT(<prefix>,.METRE.)``).
_SI_PREFIX_MM: dict[str, tuple[float, str]] = {
    "": (1000.0, "metre"),
    "EXA": (1e21, "exa"),
    "PETA": (1e18, "peta"),
    "TERA": (1e15, "tera"),
    "GIGA": (1e12, "giga"),
    "MEGA": (1e9, "mega"),
    "KILO": (1e6, "kilo"),
    "HECTO": (1e5, "hecto"),
    "DECA": (1e4, "deca"),
    "DECI": (100.0, "deci"),
    "CENTI": (10.0, "centi"),
    "MILLI": (1.0, "milli"),
    "MICRO": (1e-3, "micro"),
    "NANO": (1e-6, "nano"),
    "PICO": (1e-9, "pico"),
    "FEMTO": (1e-12, "femto"),
    "ATTO": (1e-15, "atto"),
}
_SI_UNIT_RE = re.compile(r"SI_UNIT\(\s*([^,)]*)\s*,\s*\.METRE\.\s*\)")
_CONVERSION_UNIT_RE = re.compile(r"CONVERSION_BASED_UNIT\(\s*'([^']*)'")


def declared_unit_scale(unit_clause: str) -> tuple[float, str]:
    """mm per declared STEP length unit, with a short label.

    The CATIA writer's clauses are inconsistent (one file can declare both
    ``.CENTI.`` and ``.MILLI.`` metre), so the rule is explicit and
    deterministic: the **finest** declared metre prefix wins (the smallest
    mm factor). A coarser unit can only inflate distances, and a local-frame
    comparison must never manufacture a mismatch from a unit guess. A
    ``CONVERSION_BASED_UNIT('METRE', ...)` (or no length clause at all)
    falls back to a metre -> 1000 mm, labelled ``metre-conversion`` /
    ``undeclared``.
    """
    factors: list[tuple[float, str]] = []
    for match in _SI_UNIT_RE.finditer(unit_clause or ""):
        prefix = match.group(1).strip().strip(".")
        if prefix == "$":  # no prefix: the base metre
            prefix = ""
        factor, name = _SI_PREFIX_MM.get(prefix, (1.0, f"unknown-{prefix}"))
        factors.append((factor, name))
    if not factors:
        for match in _CONVERSION_UNIT_RE.finditer(unit_clause or ""):
            if match.group(1).strip().upper() == "METRE":
                factors.append((1000.0, "metre-conversion"))
    if not factors:
        return 1.0, "undeclared"
    factor, name = min(factors)
    if len({f for f, _ in factors}) > 1:
        name = f"{name}_mixed"
    return factor, name


def quat_rotation(q) -> tuple:
    """3x3 rotation matrix from a W9 quaternion ``(qw, qx, qy, qz)``."""
    w, x, y, z = q
    n = math.sqrt(w * w + x * x + y * y + z * z) or 1.0
    w, x, y, z = w / n, x / n, y / n, z / n
    return (
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    )


def _transpose(r: tuple) -> tuple:
    return tuple(tuple(r[j][i] for j in range(3)) for i in range(3))


def _mat_vec(r: tuple, v) -> tuple:
    return (r[0][0] * v[0] + r[0][1] * v[1] + r[0][2] * v[2],
            r[1][0] * v[0] + r[1][1] * v[1] + r[1][2] * v[2],
            r[2][0] * v[0] + r[2][1] * v[1] + r[2][2] * v[2])


def step_transform(step_file: str, product: str = "",
                   instance: tuple | None = None,
                   unit_clause: str = "") -> Transform:
    """W9 transform for one STEP export: law-R rotation + ``JOIN_SCALES``.

    ``scale None`` is the W5/W9 "no absolute frame" convention: the
    comparison stays in the local frame and is labelled ``local_frame``;
    its unit is still normalised to mm from the STEP's declared length unit
    (``declared_unit_scale``), never silently assumed to be 1.0.
    ``instance`` is an optional ``(rotation, translation_mm)`` pair from the
    W9 walk / an exported assembly instance, in the export's own frame
    (forward placement).
    """
    scale = p32.JOIN_SCALES.get(step_file)
    rot, t = (instance if instance is not None else (_IDENTITY3, (0.0, 0.0, 0.0)))
    if scale is None:
        unit_scale, unit_name = declared_unit_scale(unit_clause)
        return Transform(rot, t, unit_scale, f"local_frame_unit_{unit_name}")
    label = f"w9_scale_{scale:g}"
    if instance is None:
        label += "_identity_rotation"
    return Transform(rot, t, float(scale), label)


def instance_transform(pose: tuple, scale: float,
                       label: str = "w9_instance") -> Transform:
    """Map already-placed oracle geometry back to the part frame.

    CATIA's STEP export stores each solid's geometry in the assembly frame
    (the per-instance placement is baked into the coordinates), while our
    exported CATPart solids are in the part's local frame. For a pose
    ``g = t + R @ l`` (mm, W9 walk) and a raw->mm scale ``s``, the oracle
    point ``p`` (raw units, already placed) maps to the local frame as
    ``l = R^T @ (s * p - t)`` -- i.e. ``Transform(R^T, -R^T t, s)``.

    ``pose`` is ``(rotation, translation_mm)``; ``rotation`` is the W9 3x3
    placement matrix (local -> assembly).
    """
    rotation, translation = pose
    rt = _transpose(rotation)
    t = _mat_vec(rt, translation)
    return Transform(rt, (-t[0], -t[1], -t[2]), float(scale), label)


# ---------------------------------------------------------------------------
# Surfaces
# ---------------------------------------------------------------------------

@dataclass
class Surface:
    entity: str
    params: dict = field(default_factory=dict)
    full_360: bool = False
    face_id: int | None = None
    poles: tuple = ()
    #: axial extent along the face axis, relative to ``origin`` (mm).
    axial: tuple[float, float] | None = None
    #: covered angular interval as ``(start_deg, span_deg)`` in the
    #: canonical basis derived from the axis (0 < span <= 360).
    angular: tuple[float, float] | None = None


_PARAM_KEYS = {
    PLANE: ("origin", "normal"),
    CYLINDER: ("origin", "axis", "radius"),
    CONE: ("origin", "axis", "radius", "semi_angle"),
    SPHERE: ("center", "radius"),
    TORUS: ("origin", "axis", "major_radius", "minor_radius"),
    BSPLINE_SURFACE: ("u_degree", "v_degree", "u_multiplicities",
                      "v_multiplicities", "u_knots", "v_knots"),
}


def _surface_from_params(entity: str, src: dict) -> Surface:
    if entity not in SUPPORTED_ENTITIES:
        return Surface(entity or "UNKNOWN", {})
    params = {k: src[k] for k in _PARAM_KEYS.get(entity, ()) if k in src}
    # one descriptor precompute: unit normal/axis kept for every comparison
    for key in ("normal", "axis"):
        if key in params:
            params[key] = _normalize(params[key])
    return Surface(entity, params)


def surface_from_oracle(face: dict) -> Surface:
    """One ``faces[]`` entry of ``oracle_solids.jsonl``."""
    surface = _surface_from_params(str(face.get("entity", "UNKNOWN")), face)
    if "axial_range" in face:
        surface.axial = tuple(face["axial_range"])
    if "angular_range" in face:
        surface.angular = tuple(face["angular_range"])
    return surface


def plane(origin, normal) -> Surface:
    return Surface(PLANE, {"origin": tuple(origin), "normal": _normalize(normal)})


def cylinder(origin, axis, radius, full_360: bool = False,
             axial=None, angular=None) -> Surface:
    return Surface(CYLINDER, {"origin": tuple(origin),
                              "axis": _normalize(axis),
                              "radius": float(radius)},
                   full_360=full_360,
                   axial=(tuple(axial) if axial is not None else None),
                   angular=(tuple(angular) if angular is not None else None))


def cone(origin, axis, radius, semi_angle) -> Surface:
    return Surface(CONE, {"origin": tuple(origin), "axis": _normalize(axis),
                          "radius": float(radius),
                          "semi_angle": float(semi_angle)})


def sphere(center, radius) -> Surface:
    return Surface(SPHERE, {"center": tuple(center), "radius": float(radius)})


def torus(origin, axis, major_radius, minor_radius) -> Surface:
    return Surface(TORUS, {"origin": tuple(origin), "axis": _normalize(axis),
                           "major_radius": float(major_radius),
                           "minor_radius": float(minor_radius)})


def bspline(u_degree, v_degree, u_knots, v_knots,
            u_multiplicities, v_multiplicities, poles=()) -> Surface:
    return Surface(BSPLINE_SURFACE, {
        "u_degree": int(u_degree), "v_degree": int(v_degree),
        "u_knots": [float(x) for x in u_knots],
        "v_knots": [float(x) for x in v_knots],
        "u_multiplicities": [int(x) for x in u_multiplicities],
        "v_multiplicities": [int(x) for x in v_multiplicities],
    }, poles=tuple(tuple(p) for p in poles))


def transform_surface(s: Surface, t: Transform) -> Surface:
    """Apply a ``Transform`` to a CATIA surface (raw frame -> our frame)."""
    e = s.entity
    p = s.params
    if e in (PLANE, CYLINDER, CONE, TORUS):
        q = {"origin": t.point(p["origin"])}
        if e == PLANE:
            q["normal"] = t.direction(p["normal"])
        else:
            q["axis"] = t.direction(p["axis"])
        if e == CYLINDER:
            q["radius"] = t.radius(p["radius"])
        elif e == CONE:
            q["radius"] = t.radius(p["radius"])
            q["semi_angle"] = p["semi_angle"]
        elif e == TORUS:
            q["major_radius"] = t.radius(p["major_radius"])
            q["minor_radius"] = t.radius(p["minor_radius"])
        return Surface(e, q, s.full_360, s.face_id, s.poles,
                       _scaled_axial(s, t), s.angular)
    if e == SPHERE:
        return Surface(e, {"center": t.point(p["center"]),
                           "radius": t.radius(p["radius"])},
                       s.full_360, s.face_id, s.poles)
    if e == BSPLINE_SURFACE:
        poles = tuple(t.point(x) for x in s.poles) if s.poles else ()
        return Surface(e, dict(p), s.full_360, s.face_id, poles)
    return Surface(e, dict(p), s.full_360, s.face_id, s.poles)


def _scaled_axial(s: Surface, t: Transform):
    """Axial extent after a uniform scale (rotations preserve it)."""
    if s.axial is None:
        return None
    return (s.axial[0] * t.scale, s.axial[1] * t.scale)


@dataclass(frozen=True)
class SurfaceDiff:
    same_type: bool
    angle: float
    distance: float
    note: str = ""


def _infinite(note: str = "") -> SurfaceDiff:
    return SurfaceDiff(False, math.inf, math.inf, note)


def _distinct_knots(knots, multiplicities) -> list[tuple[float, int]]:
    """``(knot, multiplicity)`` with repeated values collapsed."""
    out: list[tuple[float, int]] = []
    for knot, mult in zip(knots, multiplicities):
        if mult <= 0:
            continue
        if out and abs(knot - out[-1][0]) <= 1e-9:
            out[-1] = (out[-1][0], max(out[-1][1], int(mult)))
        else:
            out.append((float(knot), int(mult)))
    return out


def _knots_compatible(knots_a, mult_a, knots_b, mult_b,
                      tol: float = 1e-6) -> tuple[bool, float]:
    """Knot agreement that tolerates knot insertion.

    The same surface can be written with extra knots (insertion) or one
    more repetition at an existing knot, so: every distinct knot must have a
    partner on the other side within the band, matched multiplicities differ
    by at most one, and an unmatched knot must be simple (a genuinely
    inserted knot, not a doubled one).
    """
    da = _distinct_knots(knots_a, mult_a)
    db = _distinct_knots(knots_b, mult_b)
    if not da or not db:
        return (not da and not db), 0.0
    distance = 0.0
    used: set[int] = set()
    for k1, m1 in da:
        j = min(range(len(db)), key=lambda j: (abs(db[j][0] - k1), j))
        used.add(j)
        delta = abs(db[j][0] - k1)
        distance = max(distance, delta)
        if delta <= tol and abs(m1 - db[j][1]) > 1:
            return False, math.inf
    for j, (_k2, m2) in enumerate(db):
        if j in used:
            continue
        if m2 > 1:  # only a simple inserted knot may be unmatched
            return False, math.inf
    return True, distance


def compare_surfaces(a: Surface, b: Surface) -> SurfaceDiff:
    """Type + parameter difference between two surfaces (symmetric)."""
    if a.entity != b.entity or a.entity not in SUPPORTED_ENTITIES:
        return _infinite(f"{a.entity} vs {b.entity}")
    pa, pb = a.params, b.params
    e = a.entity
    if e == PLANE:
        n1, n2 = pa["normal"], pb["normal"]
        angle = _axis_angle(n1, n2)
        if _dot(n1, n2) < 0:
            n2 = _neg(n2)
        distance = abs(_dot(n1, pa["origin"]) - _dot(n2, pb["origin"]))
        return SurfaceDiff(True, angle, distance)
    if e == CYLINDER:
        angle = _axis_angle(pa["axis"], pb["axis"])
        perp = _line_line_distance(pa["origin"], pa["axis"],
                                   pb["origin"], pb["axis"])
        dr = abs(pa["radius"] - pb["radius"])
        note = f"axis_perp={perp:.6g} dr={dr:.6g}"
        if a.axial is not None and b.axial is not None:
            # coaxial patches of equal radius only match when their axial
            # ranges overlap (P1-7): a disjoint patch is a different face.
            ia = _absolute_axial(a)
            ib = _absolute_axial(b)
            if _dot(pa["axis"], pb["axis"]) < 0:
                ib = (-ib[1], -ib[0])
            if max(ia[0], ib[0]) > min(ia[1], ib[1]) + _EXTENT_TOL_MM:
                return SurfaceDiff(
                    True, angle, math.inf,
                    note + f" axial_disjoint {ia[0]:.6g}..{ia[1]:.6g} vs "
                           f"{ib[0]:.6g}..{ib[1]:.6g}")
        return SurfaceDiff(True, angle, max(perp, dr), note)
    if e == CONE:
        sa, sb = pa["semi_angle"], pb["semi_angle"]
        angle = max(_axis_angle(pa["axis"], pb["axis"]), abs(sa - sb))
        apex_a = _add(pa["origin"], _mul(pa["axis"],
                                        -pa["radius"] / math.tan(sa)))
        apex_b = _add(pb["origin"], _mul(pb["axis"],
                                        -pb["radius"] / math.tan(sb)))
        dv = _norm(_sub(apex_a, apex_b))
        dr = abs(pa["radius"] - pb["radius"])
        return SurfaceDiff(True, angle, max(dv, dr),
                           f"apex={dv:.6g} dr={dr:.6g}")
    if e == SPHERE:
        dc = _norm(_sub(pa["center"], pb["center"]))
        dr = abs(pa["radius"] - pb["radius"])
        return SurfaceDiff(True, 0.0, max(dc, dr))
    if e == TORUS:
        angle = _axis_angle(pa["axis"], pb["axis"])
        do = _norm(_sub(pa["origin"], pb["origin"]))
        dmaj = abs(pa["major_radius"] - pb["major_radius"])
        dmin = abs(pa["minor_radius"] - pb["minor_radius"])
        return SurfaceDiff(True, angle, max(do, dmaj, dmin))
    # B-spline: degrees must agree; distinct knots and the domain must agree
    # within the band; multiplicities may differ by knot insertion (+1).
    if (pa["u_degree"], pa["v_degree"]) != (pb["u_degree"], pb["v_degree"]):
        return SurfaceDiff(True, math.inf, math.inf, "degree")
    distance = 0.0
    for axis in ("u", "v"):
        ok, knot_distance = _knots_compatible(
            pa[f"{axis}_knots"], pa[f"{axis}_multiplicities"],
            pb[f"{axis}_knots"], pb[f"{axis}_multiplicities"])
        if not ok:
            return SurfaceDiff(True, math.inf, math.inf,
                               f"{axis}_knots")
        distance = max(distance, knot_distance)
    if a.poles and b.poles:
        # bidirectional Hausdorff: neither side may hide an outlier
        hausdorff = max(
            max(min(_norm(_sub(x, y)) for y in b.poles) for x in a.poles),
            max(min(_norm(_sub(y, x)) for x in a.poles) for y in b.poles),
        )
        distance = max(distance, hausdorff)
    return SurfaceDiff(True, 0.0, distance)


def _absolute_axial(s: Surface) -> tuple[float, float]:
    """Axial interval in absolute coordinates along the face axis."""
    o, a = s.params["origin"], s.params["axis"]
    base = o[0] * a[0] + o[1] * a[1] + o[2] * a[2]
    return (base + s.axial[0], base + s.axial[1])


def _within(diff: SurfaceDiff, band: Band) -> bool:
    return (diff.same_type and diff.angle <= band.angle
            and diff.distance <= band.distance)


# ---------------------------------------------------------------------------
# Bipartite face matching
# ---------------------------------------------------------------------------

def _max_matching(adjacency: list[list[int]], n_right: int) -> list[tuple[int, int]]:
    """Kuhn's augmenting-path maximum bipartite matching."""
    match_right = [-1] * n_right

    def try_assign(u: int, seen: list[bool]) -> bool:
        for v in adjacency[u]:
            if seen[v]:
                continue
            seen[v] = True
            if match_right[v] == -1 or try_assign(match_right[v], seen):
                match_right[v] = u
                return True
        return False

    for u in range(len(adjacency)):
        try_assign(u, [False] * n_right)
    return [(u, v) for v, u in enumerate(match_right) if u != -1]


@dataclass
class FaceMatch:
    pairs: list[tuple[int, int]] = field(default_factory=list)
    halfcyl_extra: list[tuple[int, int]] = field(default_factory=list)

    @property
    def strict(self) -> int:
        return len(self.pairs)

    @property
    def equiv(self) -> int:
        credited = {j for _, j in self.pairs}
        credited |= {j for _, j in self.halfcyl_extra}
        return len(credited)


def match_faces(ours: list[Surface], oracle: list[Surface], band: Band,
                halfcyl: bool = False) -> FaceMatch:
    """Maximum-cardinality 1:1 matching, then optional half-cylinder credit."""
    adjacency: list[list[int]] = []
    scores: dict[tuple[int, int], float] = {}
    # entity bucketing: compare_surfaces can only match equal entities, so
    # the cross-type pairs are never evaluated.
    oracle_by_entity: dict[str, list[int]] = defaultdict(list)
    for j, c in enumerate(oracle):
        oracle_by_entity[c.entity].append(j)
    for i, o in enumerate(ours):
        row = []
        for j in oracle_by_entity.get(o.entity, ()):
            d = compare_surfaces(o, oracle[j])
            if not _within(d, band):
                continue
            score = d.angle / band.angle + d.distance / band.distance
            scores[(i, j)] = score
            row.append(j)
        row.sort(key=lambda j: scores[(i, j)])
        adjacency.append(row)
    limit = sys.getrecursionlimit()
    if len(ours) + 50 > limit:
        sys.setrecursionlimit(len(ours) + 50)
    try:
        pairs = _max_matching(adjacency, len(oracle))
    finally:
        sys.setrecursionlimit(limit)
    result = FaceMatch(pairs=sorted(pairs, key=lambda p: (p[1], p[0])))
    if halfcyl:
        _half_cylinder_credit(result, ours, oracle, band)
    return result


def _tiles_full_circle(intervals: list[tuple[float, float]],
                       tol: float = _EXTENT_TOL_DEG) -> bool:
    """True when ``(start, span)`` intervals cover exactly 360 deg."""
    pieces: list[tuple[float, float]] = []
    for start, span in intervals:
        s = start % 360.0
        e = s + span
        if e <= 360.0:
            pieces.append((s, e))
        else:
            pieces.append((s, 360.0))
            pieces.append((0.0, e - 360.0))
    if not pieces:
        return False
    pieces.sort()
    cur_s, cur_e = pieces[0]
    if cur_s > tol:
        return False
    for s, e in pieces[1:]:
        if s > cur_e + tol:   # gap
            return False
        if s < cur_e - tol:   # overlap: two faces cover the same arc
            return False
        cur_e = max(cur_e, e)
    return abs(cur_e - cur_s - 360.0) <= tol


def _half_cylinder_credit(result: FaceMatch, ours: list[Surface],
                          oracle: list[Surface], band: Band) -> None:
    """Credit a full-360 exported face only against a complementary group.

    A group of CATIA half-cylinders is credited only when every member is
    co-cylindrical with the group's first face, the members' angular spans
    tile exactly 360 degrees with no overlap (groups of >= 3 included), all
    members share one axial range, and the exported 360 face is not already
    consumed by a strict pair or another equivalence credit (P1-6).
    """
    credited = {j for _, j in result.pairs}
    # "consumed" = already serving as a half-cylinder source: a strict pair is
    # exactly what the equivalence completes, so it does not consume it.
    used_source = {i for i, _ in result.halfcyl_extra}
    groups: list[list[int]] = []
    for j, face in enumerate(oracle):
        if face.entity != CYLINDER or face.full_360:
            continue
        for group in groups:
            if _within(compare_surfaces(oracle[group[0]], face), band):
                group.append(j)
                break
        else:
            groups.append([j])
    for group in groups:
        if len(group) < 2 or all(k in credited for k in group):
            continue
        if any(oracle[k].angular is None for k in group):
            continue
        if not _tiles_full_circle([oracle[k].angular for k in group]):
            continue
        axials = [_absolute_axial(oracle[k]) for k in group
                  if oracle[k].axial is not None]
        if len(axials) != len(group):
            continue
        # the halves must share ONE axial range, not merely overlap
        if (max(x[0] for x in axials) > min(x[0] for x in axials)
                + _EXTENT_TOL_MM
                or max(x[1] for x in axials) > min(x[1] for x in axials)
                + _EXTENT_TOL_MM):
            continue
        source = None
        for i, mine in enumerate(ours):
            if i in used_source or mine.entity != CYLINDER or not mine.full_360:
                continue
            if not _within(compare_surfaces(mine, oracle[group[0]]), band):
                continue
            source = i
            break
        if source is None:
            continue
        for k in group:
            if k not in credited:
                result.halfcyl_extra.append((source, k))
                credited.add(k)
        used_source.add(source)


# ---------------------------------------------------------------------------
# Solids and oracle loading
# ---------------------------------------------------------------------------

@dataclass
class Solid:
    step_file: str
    solid_eid: int | None
    solid_name: str
    product_name: str
    faces: list[Surface]
    volume: float | None = None
    unit_clause: str = ""


def load_oracle_jsonl(path: Path) -> list[Solid]:
    solids = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            volume = None
            raw = row.get("occt_volume") or ""
            if row.get("occt_volume_status") == "ok":
                try:
                    volume = float(raw)
                except ValueError:
                    volume = None
            solids.append(Solid(
                step_file=row["step_file"],
                solid_eid=row.get("solid_eid"),
                solid_name=row.get("solid_name", ""),
                product_name=row.get("product_name", ""),
                faces=[surface_from_oracle(f) for f in row.get("faces", [])],
                volume=volume,
                unit_clause=row.get("unit_clause", ""),
            ))
    return solids


# ---------------------------------------------------------------------------
# Exported STEP reader (reuses the catalog's streaming/record helpers)
# ---------------------------------------------------------------------------

_EXPORTED_OF_INTEREST = {
    "CARTESIAN_POINT", "DIRECTION", "AXIS2_PLACEMENT_3D", "ADVANCED_FACE",
    "FACE_OUTER_BOUND", "FACE_BOUND", "EDGE_LOOP", "ORIENTED_EDGE",
    "EDGE_CURVE", "CIRCLE", "VERTEX_POINT", "CLOSED_SHELL", "OPEN_SHELL",
    "MANIFOLD_SOLID_BREP", "BREP_WITH_VOIDS",
    "ADVANCED_BREP_SHAPE_REPRESENTATION", "SHAPE_REPRESENTATION",
    "SHAPE_DEFINITION_REPRESENTATION", "PRODUCT_DEFINITION_SHAPE",
    "PRODUCT_DEFINITION", "PRODUCT_DEFINITION_FORMATION",
    "PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE", "PRODUCT",
    "NEXT_ASSEMBLY_USAGE_OCCURRENCE", "SHAPE_REPRESENTATION_RELATIONSHIP",
    "REPRESENTATION_RELATIONSHIP",
} | set(ANALYTIC_SURFACES) | {BSPLINE_SURFACE}


def parse_exported_step(path: Path) -> list[Solid]:
    """Stream one of our exported STEP files into per-solid surface lists.

    Mirrors ``step_oracle_catalog.catalog_step`` for the face parameters,
    product ownership and the 360-degree cylinder detector, and adds the
    B-spline control points (needed for the pole-distance check).
    """
    points: dict[int, tuple] = {}
    directions: dict[int, tuple] = {}
    placements: dict[int, tuple] = {}
    surfaces: dict[int, tuple] = {}
    bsplines: dict[int, dict] = {}
    bspline_poles: dict[int, list[int]] = {}
    faces: dict[int, tuple] = {}
    bounds: dict[int, int] = {}
    loops: dict[int, list] = {}
    oriented: dict[int, tuple] = {}
    edge_curves: dict[int, tuple] = {}
    circles: dict[int, int] = {}
    vertices: dict[int, int] = {}
    shells: dict[int, list] = {}
    solids: dict[int, dict] = {}
    absr: dict[int, list] = {}
    shape_reps: dict[int, list] = {}
    repr_rel: dict[int, tuple] = {}
    sdr: list[tuple] = []
    pds_def: dict[int, int] = {}
    pd_form: dict[int, int] = {}
    formations: dict[int, int] = {}
    products: dict[int, str] = {}
    nauos: dict[int, tuple] = {}

    for rec in catalog.iter_records(path):
        m = _ENT_RE.match(rec)
        if m is not None:
            eid = int(m.group(1))
            etype = m.group(2).decode()
            if etype not in _EXPORTED_OF_INTEREST:
                continue
            args = _split_top(m.group(3))
            if etype == "CARTESIAN_POINT":
                v = catalog._vec(args[1])
                if v is not None:
                    points[eid] = (v[0], v[1], v[2])
            elif etype == "DIRECTION":
                v = catalog._vec(args[1])
                if v is not None:
                    directions[eid] = _normalize((v[0], v[1], v[2]))
            elif etype == "AXIS2_PLACEMENT_3D":
                placements[eid] = (
                    _ref(args[1]) if len(args) > 1 else None,
                    _ref(args[2]) if len(args) > 2 else None,
                    _ref(args[3]) if len(args) > 3 else None,
                )
            elif etype in ANALYTIC_SURFACES:
                surfaces[eid] = (etype, _ref(args[1]),
                                 tuple(catalog._num(a) for a in args[2:]))
            elif etype == BSPLINE_SURFACE:
                surfaces[eid] = (etype, None, ())
                bsplines[eid] = {
                    "u_degree": int(catalog._num(args[1]) or 0),
                    "v_degree": int(catalog._num(args[2]) or 0),
                    "u_multiplicities": [int(catalog._num(x) or 0) for x in
                                         _split_top(args[8].strip(b"() "))],
                    "v_multiplicities": [int(catalog._num(x) or 0) for x in
                                         _split_top(args[9].strip(b"() "))],
                    "u_knots": [catalog._num(x) for x in
                                _split_top(args[10].strip(b"() "))],
                    "v_knots": [catalog._num(x) for x in
                                _split_top(args[11].strip(b"() "))],
                }
                bspline_poles[eid] = [
                    int(x) for x in re.findall(rb"#(\d+)", args[3])
                ]
            elif etype == "ADVANCED_FACE":
                face_bounds = [
                    r for r in (_ref(x) for x in
                                args[1].strip(b"() ").split(b","))
                    if r is not None
                ]
                faces[eid] = (_ref(args[2]), face_bounds)
            elif etype in ("FACE_OUTER_BOUND", "FACE_BOUND"):
                bounds[eid] = _ref(args[1])
            elif etype == "EDGE_LOOP":
                loops[eid] = [r for r in (_ref(x) for x in
                                          args[1].strip(b"() ").split(b","))
                              if r is not None]
            elif etype == "ORIENTED_EDGE":
                oriented[eid] = (_ref(args[3]),
                                 len(args) > 4 and args[4].strip() == b".T.")
            elif etype == "EDGE_CURVE":
                edge_curves[eid] = (_ref(args[1]), _ref(args[2]), _ref(args[3]),
                                    len(args) > 4 and args[4].strip() == b".T.")
            elif etype == "CIRCLE":
                circles[eid] = _ref(args[1])
            elif etype == "VERTEX_POINT":
                vertices[eid] = _ref(args[1])
            elif etype in ("CLOSED_SHELL", "OPEN_SHELL"):
                shells[eid] = [r for r in (_ref(x) for x in
                                           args[1].strip(b"() ").split(b","))
                               if r is not None]
            elif etype == "MANIFOLD_SOLID_BREP":
                solids[eid] = {"type": etype, "name": _str(args[0]),
                               "shells": [_ref(args[1])]}
            elif etype == "BREP_WITH_VOIDS":
                voids = [r for r in (_ref(x) for x in
                                     args[2].strip(b"() ").split(b","))
                         if r is not None]
                solids[eid] = {"type": etype, "name": _str(args[0]),
                               "shells": [_ref(args[1])] + voids}
            elif etype in ("ADVANCED_BREP_SHAPE_REPRESENTATION",
                           "SHAPE_REPRESENTATION"):
                items = [r for r in (_ref(x) for x in
                                     args[1].strip(b"() ").split(b","))
                         if r is not None]
                if etype == "ADVANCED_BREP_SHAPE_REPRESENTATION":
                    absr[eid] = items
                else:
                    shape_reps[eid] = items
            elif etype == "SHAPE_DEFINITION_REPRESENTATION":
                sdr.append((_ref(args[0]), _ref(args[1])))
            elif etype == "PRODUCT_DEFINITION_SHAPE":
                pds_def[eid] = _ref(args[2])
            elif etype == "PRODUCT_DEFINITION":
                pd_form[eid] = _ref(args[2])
            elif etype in ("PRODUCT_DEFINITION_FORMATION",
                           "PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE"):
                formations[eid] = _ref(args[2])
            elif etype == "PRODUCT":
                products[eid] = _str(args[0])
            elif etype == "NEXT_ASSEMBLY_USAGE_OCCURRENCE":
                nauos[eid] = (
                    _str(args[1]) if len(args) > 1 else "",
                    _ref(args[3]) if len(args) > 3 else None,
                    _ref(args[4]) if len(args) > 4 else None,
                )
            elif etype in ("SHAPE_REPRESENTATION_RELATIONSHIP",
                           "REPRESENTATION_RELATIONSHIP"):
                if len(args) >= 4:
                    repr_rel[eid] = (_ref(args[2]), _ref(args[3]))
        else:
            cm = _COMPLEX_RE.match(rec)
            if cm is None:
                continue
            for etype, inner in catalog._split_subblocks(cm.group(2)):
                if etype == "REPRESENTATION_RELATIONSHIP":
                    args = _split_top(inner)
                    if len(args) >= 4:
                        repr_rel[int(cm.group(1))] = (_ref(args[2]),
                                                     _ref(args[3]))

    def origin_axis(pid):
        # AXIS2_PLACEMENT_3D(name, location, axis, ref_direction)
        loc_ref, axis_ref, _ref_ref = placements.get(
            pid, (None, None, None))
        origin = points.get(loc_ref, (0.0, 0.0, 0.0))
        axis = directions.get(axis_ref, (0.0, 0.0, 1.0))
        return origin, axis

    def product_of_pd(pd: int | None) -> str | None:
        if pd is not None and pd in nauos:
            pd = nauos[pd][2]
        f = pd_form.get(pd) if pd is not None else None
        prod = formations.get(f) if f is not None else None
        return products.get(prod) if prod is not None else None

    rep_product: dict[int, str] = {}
    for definition, rep in sdr:
        if rep is None or definition is None:
            continue
        name = product_of_pd(pds_def.get(definition))
        if name:
            rep_product.setdefault(rep, name)
    for _ in range(8):
        changed = False
        for r1, r2 in repr_rel.values():
            for a, b in ((r1, r2), (r2, r1)):
                if a in rep_product and b is not None and b not in rep_product:
                    rep_product[b] = rep_product[a]
                    changed = True
        if not changed:
            break
    solid_product: dict[int, str] = {}
    for rep, items in list(absr.items()) + list(shape_reps.items()):
        name = rep_product.get(rep)
        if not name:
            continue
        for item in items:
            if item in solids:
                solid_product.setdefault(item, name)

    def face_surface(sid: int) -> Surface:
        ent = surfaces.get(sid)
        if ent is None:
            return Surface("UNKNOWN", {})
        etype, pid, vals = ent
        if etype == BSPLINE_SURFACE:
            info = dict(bsplines[sid])
            poles = tuple(points[r] for r in bspline_poles.get(sid, ())
                          if r in points)
            return Surface(etype, info, poles=poles)
        origin, axis = origin_axis(pid)
        if etype == PLANE:
            return Surface(etype, {"origin": origin, "normal": axis})
        if etype == CYLINDER:
            return Surface(etype, {"origin": origin, "axis": axis,
                                   "radius": vals[0]})
        if etype == CONE:
            return Surface(etype, {"origin": origin, "axis": axis,
                                   "radius": vals[0],
                                   "semi_angle": vals[1]})
        if etype == SPHERE:
            return Surface(etype, {"center": origin, "radius": vals[0]})
        if etype == TORUS:
            return Surface(etype, {"origin": origin, "axis": axis,
                                   "major_radius": vals[0],
                                   "minor_radius": vals[1]})
        return Surface(etype, {})

    def face_is_full_cylinder(fid: int) -> bool:
        circle_edges = []
        for b in faces[fid][1]:
            for oe in loops.get(bounds.get(b), ()):
                ec = edge_curves.get(oriented.get(oe, (None, None))[0])
                if ec is not None and ec[2] in circles:
                    circle_edges.append((ec[0], ec[1]))
        if any(v1 == v2 for v1, v2 in circle_edges):
            return True
        pair_counts = Counter(frozenset((v1, v2)) for v1, v2 in circle_edges)
        return any(n >= 2 for n in pair_counts.values())

    out: list[Solid] = []
    for eid, solid in solids.items():
        face_ids = []
        for sh in solid["shells"]:
            face_ids.extend(shells.get(sh, ()))
        faces_out = []
        for fid in face_ids:
            face = faces.get(fid)
            if face is None:
                continue
            surface = face_surface(face[0])
            surface.face_id = fid
            surface.full_360 = (surface.entity == CYLINDER
                                and face_is_full_cylinder(fid))
            if surface.entity == CYLINDER:
                axial, angular = catalog.cylinder_face_extent(
                    fid, surface.params["origin"], surface.params["axis"],
                    faces=faces, bounds=bounds, loops=loops,
                    oriented=oriented, edge_curves=edge_curves,
                    circles=circles, placements=placements, points=points,
                    directions=directions, vertices=vertices)
                surface.axial = axial
                surface.angular = angular
            faces_out.append(surface)
        out.append(Solid(
            step_file=path.stem,
            solid_eid=eid,
            solid_name=solid["name"],
            product_name=solid_product.get(eid, ""),
            faces=faces_out,
        ))
    return out


def load_exported_dir(directory: Path) -> list[Solid]:
    solids: list[Solid] = []
    if not directory.exists():
        return solids
    for path in sorted(directory.rglob("*")):
        if path.suffix.lower() not in (".stp", ".step"):
            continue
        solids.extend(parse_exported_step(path))
    return solids


# ---------------------------------------------------------------------------
# Solid pairing + per-STEP evaluation
# ---------------------------------------------------------------------------

def logical_counts(faces: list[Surface]) -> Counter:
    """Entity counts with CATIA's split cylinder halves collapsed by pairs."""
    counts = Counter(f.entity for f in faces)
    halves = counts.pop(CYLINDER, 0)
    if halves:
        counts[CYLINDER] = (halves + 1) // 2
    return counts


def _counts_compatible(mine: Solid, oracle: Solid) -> bool:
    """Symmetric face-signature gate (P1-9).

    Counts are logical (two CATIA half cylinders == one full cylinder).
    Rule, applied identically in both directions:

    * total face counts differ by at most ``max(1, 10% of the larger)``;
    * per surface entity, the count difference is at most
      ``max(1, ceil(25% of the larger))`` -- one extra/missing face of a
      type is always tolerated, broader disagreement is not, and an entity
      present on one side only obeys the same bound.

    The old rule was asymmetric (only ``mine <= oracle`` per entity) and
    let a pair through at half the face count; both are gone.
    """
    mine_counts = logical_counts(mine.faces)
    oracle_counts = logical_counts(oracle.faces)
    nm = sum(mine_counts.values())
    no = sum(oracle_counts.values())
    if abs(nm - no) > max(1, max(nm, no) // 10):
        return False
    for entity in set(mine_counts) | set(oracle_counts):
        cm = mine_counts.get(entity, 0)
        co = oracle_counts.get(entity, 0)
        if abs(cm - co) > max(1, math.ceil(0.25 * max(cm, co))):
            return False
    return True


def solid_signature(solid: Solid) -> tuple:
    """Coarse pairing key: logical entity multiset.

    CATIA may export one 360-degree cylinder as two 180-degree faces while
    ours is one face, so ``ceil(n_cyl / 2)`` is the logical cylinder count.
    Solids with different keys are never compared; the face-count gate
    (``_counts_compatible``) still filters inside a key.
    """
    counts = logical_counts(solid.faces)
    return (sum(counts.values()), tuple(sorted(counts.items())))


_BBOX_CELL = 1.0  # mm: adjacent cells are searched, so >1 mm drift splits


def _face_bbox(face: Surface) -> tuple[tuple, tuple]:
    """Conservative per-face bbox from the surface parameters."""
    p = face.params
    e = face.entity
    if e == PLANE:
        o = p["origin"]
        return o, o
    if e == SPHERE:
        c, r = p["center"], p["radius"]
    elif e == TORUS:
        c, r = p["origin"], p["major_radius"] + p["minor_radius"]
    elif e in (CYLINDER, CONE):
        c, r = p["origin"], abs(p["radius"])
        if e == CONE:
            try:  # origin-to-apex distance bounds the cone's axial reach
                r += abs(p["radius"] / math.tan(p["semi_angle"]))
            except (ZeroDivisionError, OverflowError):
                pass
    elif face.poles:
        xs = [q[0] for q in face.poles]
        ys = [q[1] for q in face.poles]
        zs = [q[2] for q in face.poles]
        return ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))
    else:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    return ((c[0] - r, c[1] - r, c[2] - r), (c[0] + r, c[1] + r, c[2] + r))


def solid_bbox(solid: Solid) -> tuple[tuple, tuple] | None:
    """Conservative solid bbox: a pose-invariant pairing bucket key."""
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    for face in solid.faces:
        flo, fhi = _face_bbox(face)
        for i in range(3):
            lo[i] = min(lo[i], flo[i])
            hi[i] = max(hi[i], fhi[i])
    if lo[0] is math.inf:
        return None
    return tuple(lo), tuple(hi)


def _bbox_key(bbox: tuple[tuple, tuple] | None,
              cell: float = _BBOX_CELL) -> tuple:
    if bbox is None:
        return ()
    return tuple(math.floor(v / cell) for v in (*bbox[0], *bbox[1]))


def _hungarian(cost: list[list[float]]) -> list[int]:
    """Minimum-cost assignment for a ``rows <= cols`` matrix (JV shortest
    augmenting path, O(rows^2 * cols), stdlib only).

    Returns ``row -> column``. Ties resolve deterministically: rows and
    columns are scanned in ascending index order.
    """
    n = len(cost)
    if n == 0:
        return []
    m = len(cost[0])
    assert m >= n, (n, m)
    inf = float("inf")
    u = [0.0] * (n + 1)
    v = [0.0] * (m + 1)
    p = [0] * (m + 1)
    way = [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [inf] * (m + 1)
        used = [False] * (m + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = inf
            j1 = -1
            row = cost[i0 - 1]
            for j in range(1, m + 1):
                if used[j]:
                    continue
                cur = row[j - 1] - u[i0] - v[j]
                if cur < minv[j]:
                    minv[j] = cur
                    way[j] = j0
                if minv[j] < delta:
                    delta = minv[j]
                    j1 = j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    assigned = [-1] * n
    for j in range(1, m + 1):
        if p[j]:
            assigned[p[j] - 1] = j - 1
    return assigned


#: Above this many estimated face comparisons in one bucket the exact face
#: match is replaced by the coarse descriptor overlap as the assignment
#: cost (still Hungarian, still deterministic), and the exact match runs
#: only on the assignment. ``sum(|oracle faces|) * sum(|mine faces|)`` is
#: exactly the number of face pairs the exact cost would compare.
_MAX_EXACT_COMPARES = 2_000_000
#: Above this many cells the bucket is split again on a finer bbox grid
#: (bounded work; documented as per-sub-bucket optimality).
_MAX_HUNGARIAN_CELLS = 1024
_MAX_SPLIT_DEPTH = 3

#: Per-parameter quantisation of the coarse face descriptor (mm / rad).
_COARSE_QUANT = {"origin": 0.1, "center": 0.1, "normal": 1e-3, "axis": 1e-3,
                 "radius": 1e-2, "major_radius": 1e-2, "minor_radius": 1e-2,
                 "semi_angle": 1e-4}


def coarse_face_key(face: Surface) -> tuple:
    """Cheap, f32-noise tolerant face descriptor for oversized buckets."""
    items = []
    for name in sorted(face.params):
        value = face.params[name]
        quant = _COARSE_QUANT.get(name)
        if quant is None:
            continue
        if isinstance(value, (list, tuple)):
            items.append((name, tuple(round(v / quant) for v in value)))
        else:
            items.append((name, round(value / quant)))
    return (face.entity, tuple(items))


def _pair_bucket(oracle_idx: list[int], mine_idx: list[int],
                 oracle: list[Solid], mine: list[Solid], band: Band,
                 allowed, cache: dict[tuple[int, int], FaceMatch],
                 paired: dict[int, tuple[int, FaceMatch]],
                 used_mine: set[int],
                 coarse: dict[int, Counter] | None = None) -> None:
    """Optimal assignment of one ``(signature, component)`` bucket.

    Cost is lexicographic in integers: maximise matched faces, then
    minimise the face-count difference. Dummy columns (cost 0) let a row
    stay unpaired, so no zero-match assignment is forced. In a bucket
    larger than ``_MAX_EXACT_CELLS`` the cost is the coarse descriptor
    overlap and the exact face match is computed only for the assignment.
    """
    oracle_idx = [oi for oi in oracle_idx if oi not in paired]
    mine_idx = [mi for mi in mine_idx if mi not in used_mine]
    if not oracle_idx or not mine_idx:
        return
    if allowed is not None:
        oracle_idx = [oi for oi in oracle_idx
                      if any(mi in allowed.get(oi, ()) for mi in mine_idx)]
        mine_idx = [mi for mi in mine_idx
                    if any(mi in allowed.get(oi, ()) for oi in oracle_idx)]
    if not oracle_idx or not mine_idx:
        return
    transpose = len(oracle_idx) > len(mine_idx)
    rows = mine_idx if transpose else oracle_idx
    cols = oracle_idx if transpose else mine_idx
    max_faces = max((len(oracle[i].faces) for i in oracle_idx), default=1)
    max_faces = max(max_faces, max((len(mine[i].faces) for i in mine_idx),
                                   default=1))
    stride = max_faces + 1
    exact = (sum(len(oracle[i].faces) for i in oracle_idx)
             * sum(len(mine[i].faces) for i in mine_idx)) <= _MAX_EXACT_COMPARES
    if coarse is None:
        coarse = {}

    def coarse_counter(solid: Solid) -> Counter:
        key = id(solid)
        got = coarse.get(key)
        if got is None:
            got = Counter(coarse_face_key(f) for f in solid.faces)
            coarse[key] = got
        return got

    cost: list[list[float]] = []
    for row in rows:
        line = []
        for col in cols:
            oi, mi = (col, row) if transpose else (row, col)
            if allowed is not None and mi not in allowed.get(oi, ()):
                line.append(1.0)  # forbidden, but dummies still cost 0
                continue
            if not _counts_compatible(mine[mi], oracle[oi]):
                line.append(1.0)
                continue
            nf = abs(len(mine[mi].faces) - len(oracle[oi].faces))
            if not exact:
                overlap = sum(
                    (coarse_counter(oracle[oi])
                     & coarse_counter(mine[mi])).values())
                line.append(-(overlap * stride) + nf)
                continue
            key = (oi, mi)
            fm = cache.get(key)
            if fm is None:
                fm = match_faces(mine[mi].faces, oracle[oi].faces, band,
                                 halfcyl=True)
                cache[key] = fm
            line.append(-(fm.equiv * stride) + nf)
        cost.append(line + [0.0] * len(rows))  # one dummy column per row
    assignment = _hungarian(cost)
    for r, c in enumerate(assignment):
        if c < 0 or c >= len(cols):
            continue
        oi, mi = (cols[c], rows[r]) if transpose else (rows[r], cols[c])
        if allowed is not None and mi not in allowed.get(oi, ()):
            continue
        key = (oi, mi)
        fm = cache.get(key)
        if fm is None:
            if not exact and not (coarse_counter(oracle[oi])
                                  & coarse_counter(mine[mi])):
                continue  # coarse descriptors disjoint: no exact match either
            fm = match_faces(mine[mi].faces, oracle[oi].faces, band,
                             halfcyl=True)
            cache[key] = fm
        if fm.equiv == 0:
            continue
        paired[oi] = (mi, fm)
        used_mine.add(mi)


def pair_solids(mine: list[Solid], oracle: list[Solid],
                band: Band = STANDARD,
                allowed: dict[int, set[int]] | None = None,
                ) -> dict[int, tuple[int, FaceMatch]]:
    """Optimal solid-to-solid pairing inside signature buckets.

    ``allowed`` optionally restricts oracle ``oi`` to mine indices that the
    W9 join says own its CATPart; without it every pair is a candidate.
    Each bucket is solved with ``_hungarian`` (optimal, deterministic),
    never greedily. Returns ``{oracle_index: (mine_index, FaceMatch)}``.
    """
    paired: dict[int, tuple[int, FaceMatch]] = {}
    used_mine: set[int] = set()
    cache: dict[tuple[int, int], FaceMatch] = {}
    coarse: dict[int, Counter] = {}
    mine_buckets: dict[tuple, list[int]] = defaultdict(list)
    for mi, solid in enumerate(mine):
        mine_buckets[(solid_signature(solid), _bbox_key(solid_bbox(solid)))
                     ].append(mi)
    oracle_buckets: dict[tuple, list[int]] = defaultdict(list)
    for oi, solid in enumerate(oracle):
        oracle_buckets[(solid_signature(solid), _bbox_key(solid_bbox(solid)))
                       ].append(oi)
    offsets = [(dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
               for dz in (-1, 0, 1)]

    def solve(oracle_idx: list[int], mine_idx: list[int], depth: int) -> None:
        if not oracle_idx or not mine_idx:
            return
        if (len(oracle_idx) * len(mine_idx) <= _MAX_HUNGARIAN_CELLS
                or depth >= _MAX_SPLIT_DEPTH):
            _pair_bucket(oracle_idx, mine_idx, oracle, mine, band, allowed,
                         cache, paired, used_mine, coarse)
            return
        # Split on a finer bbox grid: bounded assignment matrices, each
        # sub-bucket still solved optimally (documented bounded fallback).
        cell = _BBOX_CELL / 8 ** (depth + 1)
        oracle_groups: dict[tuple, list[int]] = defaultdict(list)
        for oi in oracle_idx:
            bbox = solid_bbox(oracle[oi])
            oracle_groups[_bbox_key(bbox, cell)].append(oi)
        mine_groups: dict[tuple, list[int]] = defaultdict(list)
        for mi in mine_idx:
            bbox = solid_bbox(mine[mi])
            mine_groups[_bbox_key(bbox, cell)].append(mi)
        for key in sorted(oracle_groups):
            solve(oracle_groups[key], mine_groups.get(key, []), depth + 1)

    for key in sorted(oracle_buckets):
        signature, cell = key
        mine_idx: list[int] = []
        seen: set[int] = set()
        for dx, dy, dz in offsets:  # adjacent cells absorb f32 bbox noise
            shift = (dx, dy, dz, dx, dy, dz)
            for mi in mine_buckets.get(
                    (signature, tuple(c + d for c, d in zip(cell, shift))), ()):
                if mi not in seen:
                    seen.add(mi)
                    mine_idx.append(mi)
        solve(oracle_buckets[key], mine_idx, 0)
    # Second chance for solids the exact signature split apart: only when
    # the leftover block is small enough that the O(n^2) gate stays cheap.
    leftover_o = [oi for oi in range(len(oracle)) if oi not in paired]
    leftover_m = [mi for mi in range(len(mine)) if mi not in used_mine]
    if leftover_o and leftover_m and len(leftover_o) * len(leftover_m) <= 4096:
        _pair_bucket(leftover_o, leftover_m, oracle, mine, band,
                     allowed, cache, paired, used_mine, coarse)
    return paired


@dataclass
class StepResult:
    step_file: str
    frame: str
    join_scale: str
    n_oracle_solids: int = 0
    n_exported_solids: int = 0
    n_solids_paired: int = 0
    n_solids_complete_strict: int = 0
    n_solids_complete_equiv: int = 0
    n_oracle_faces: int = 0
    n_exported_faces: int = 0
    matched_strict_tight: int = 0
    matched_strict_1to1: int = 0
    matched_halfcyl_equiv: int = 0
    oracle_volume: float | None = None
    exported_volume: float | None = None
    volume_status: str = "n/a"

    @property
    def pct_faces_strict(self) -> float:
        return 100.0 * self.matched_strict_1to1 / self.n_oracle_faces \
            if self.n_oracle_faces else 0.0

    @property
    def pct_faces_halfcyl(self) -> float:
        return 100.0 * self.matched_halfcyl_equiv / self.n_oracle_faces \
            if self.n_oracle_faces else 0.0

    @property
    def pct_solids_complete_strict(self) -> float:
        return 100.0 * self.n_solids_complete_strict / self.n_oracle_solids \
            if self.n_oracle_solids else 0.0

    @property
    def pct_solids_complete_equiv(self) -> float:
        return 100.0 * self.n_solids_complete_equiv / self.n_oracle_solids \
            if self.n_oracle_solids else 0.0

    @property
    def volume_rel_error(self) -> float | None:
        if not self.oracle_volume or self.exported_volume is None:
            return None
        return abs(self.exported_volume - self.oracle_volume) / abs(
            self.oracle_volume)


def is_identity_pose_label(frame: str) -> bool:
    """True when ``frame`` labels a transform with no instance placement.

    Covers the ``local_frame`` family (no absolute frame at all) and every
    ``*_identity_rotation``/``*_no_pose`` fallback: a large residual there
    is a frame problem, not a geometry one.
    """
    return (frame == "local_frame"
            or frame.startswith("local_frame_unit_")
            or frame.endswith("_identity_rotation")
            or frame.endswith("_no_pose"))


def classify_unmatched(face: Surface, our_faces: list[Surface], band: Band,
                       frame: str) -> tuple[str, str]:
    """Reason code for one CATIA face that got no pair under ``band``."""
    if face.entity not in SUPPORTED_ENTITIES:
        return "unsupported_surface_type", face.entity
    best: SurfaceDiff | None = None
    for mine in our_faces:
        diff = compare_surfaces(face, mine)
        if not diff.same_type:
            continue
        if best is None or (diff.angle, diff.distance) < (best.angle,
                                                         best.distance):
            best = diff
    if best is None:
        return "extra_or_missing_face_count", "no same-type face in solid"
    detail = " ".join(part for part in (
        f"angle={best.angle:.6g}", f"dist={best.distance:.6g}", best.note
    ) if part)
    if best.angle > band.angle:
        return "angle_mismatch", detail
    if best.distance > band.distance:
        if is_identity_pose_label(frame) and best.distance > 1.0:
            return "frame_unaligned", detail
        return "offset_or_radius_mismatch", detail
    return "extra_or_missing_face_count", detail


def issue_83_verdict(percentages: list[float], threshold: float = 50.0,
                     need: int = 5) -> bool:
    """Issue #83: ``> threshold`` percent on at least ``need`` STEP files."""
    return sum(1 for p in percentages if p > threshold) >= need


def transform_for(transform: Transform | dict[str, Transform],
                  product: str, occurrence: int = 0) -> Transform:
    """The per-product transform when a mapping is given, else the one.

    A list value means the product's occurrences were resolved one by one;
    ``occurrence`` selects the solid's own placement. An out-of-range or
    absent entry is the labelled identity fallback, never another solid's
    pose.
    """
    if isinstance(transform, dict):
        value = transform.get(product)
        if isinstance(value, list):
            if 0 <= occurrence < len(value):
                return value[occurrence]
            return Transform(label="identity_no_pose")
        if value is not None:
            return value
        return Transform(label="identity_no_pose")
    return transform


def _per_solid_transforms(transform: Transform | dict[str, Transform],
                          solids: list[Solid]) -> list[Transform]:
    """Resolve one transform per solid, counting occurrences per product."""
    seen: dict[str, int] = defaultdict(int)
    out: list[Transform] = []
    for solid in solids:
        occurrence = seen[solid.product_name]
        seen[solid.product_name] += 1
        out.append(transform_for(transform, solid.product_name, occurrence))
    return out


def _label_summary(labels: list[str]) -> str:
    distinct = sorted(set(labels))
    if not distinct:
        return "none"
    return distinct[0] if len(distinct) == 1 else "mixed:" + ";".join(distinct)


def evaluate_step(step_file: str, oracle: list[Solid], exported: list[Solid],
                  transform: Transform | dict[str, Transform],
                  band: Band = STANDARD,
                  allowed: dict[int, set[int]] | None = None) -> tuple[
                      StepResult, list[list]]:
    """Match one STEP file's oracle solids against our exported solids.

    ``transform`` is one ``Transform`` for the whole STEP or a
    ``{product_name: Transform}`` mapping -- an assembly gives each product
    instance its own pose, so a single pose cannot represent it (P0-3).
    """
    per_solid = _per_solid_transforms(transform, oracle)
    # Bring each CATIA solid into our export frame: its own product instance
    # pose (P0-3) plus the per-STEP unit scale. Identity-pose fallbacks are
    # labelled and never silently trusted.
    placed = [
        Solid(s.step_file, s.solid_eid, s.solid_name, s.product_name,
              [transform_surface(f, t) for f in s.faces], s.volume,
              s.unit_clause)
        for s, t in zip(oracle, per_solid)
    ]
    result = StepResult(
        step_file=step_file,
        frame=_label_summary([t.label for t in per_solid]),
        join_scale=(";".join(sorted({f"{t.scale:g}" for t in per_solid}))
                    or "None"),
        n_oracle_solids=len(oracle),
        n_exported_solids=len(exported),
        n_oracle_faces=sum(len(s.faces) for s in oracle),
        n_exported_faces=sum(len(s.faces) for s in exported),
    )
    if any(s.volume for s in oracle):
        # The oracle OCCT volume is in the export's raw units; the per-solid
        # scale brings it to mm, so the volume scales with its cube.
        result.oracle_volume = sum(
            s.volume * abs(t.scale) ** 3
            for s, t in zip(oracle, per_solid) if s.volume)
    paired = pair_solids(exported, placed, band, allowed)
    result.n_solids_paired = len(paired)
    unmatched: list[list] = []
    for oi, solid in enumerate(placed):
        pair = paired.get(oi)
        if pair is None:
            for fi, face in enumerate(solid.faces):
                unmatched.append([
                    step_file, solid.product_name, solid.solid_eid, fi,
                    face.entity, "missing_solid_export",
                    "no exported solid paired to this CATIA solid",
                ])
            continue
        mi, fm = pair
        ours = exported[mi].faces
        tight = match_faces(ours, solid.faces, TIGHT)
        result.matched_strict_tight += tight.strict
        result.matched_strict_1to1 += fm.strict
        result.matched_halfcyl_equiv += fm.equiv
        if fm.strict == len(solid.faces):
            result.n_solids_complete_strict += 1
        if fm.equiv == len(solid.faces):
            result.n_solids_complete_equiv += 1
        credited = {j for _, j in fm.pairs}
        credited |= {j for _, j in fm.halfcyl_extra}
        for fi, face in enumerate(solid.faces):
            if fi in credited:
                continue
            reason, detail = classify_unmatched(
                face, ours, band, per_solid[oi].label)
            unmatched.append([
                step_file, solid.product_name, solid.solid_eid, fi,
                face.entity, reason, detail,
            ])
        if solid.volume and exported[mi].volume:
            result.exported_volume = (
                (result.exported_volume or 0.0) + exported[mi].volume)
    return result, unmatched


# ---------------------------------------------------------------------------
# CSV output
# ---------------------------------------------------------------------------

OUT_HEADER = [
    "step_file", "frame", "join_scale", "n_oracle_solids",
    "n_exported_solids", "n_solids_paired", "n_solids_complete_strict",
    "n_solids_complete_equiv", "n_oracle_faces", "n_exported_faces",
    "matched_strict_tight", "matched_strict_1to1", "matched_halfcyl_equiv",
    "pct_faces_strict", "pct_faces_halfcyl", "pct_solids_complete_strict",
    "pct_solids_complete_equiv", "issue83_step_strict",
    "issue83_step_halfcyl", "oracle_volume", "exported_volume",
    "volume_rel_error", "volume_status",
]

UNMATCHED_HEADER = [
    "step_file", "product_name", "solid_eid", "face_index", "entity",
    "unmatched_reason", "detail",
]


def _fmt(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.9g}"
    return str(value)


def result_row(r: StepResult) -> list:
    return [
        r.step_file, r.frame, r.join_scale, r.n_oracle_solids,
        r.n_exported_solids, r.n_solids_paired, r.n_solids_complete_strict,
        r.n_solids_complete_equiv, r.n_oracle_faces, r.n_exported_faces,
        r.matched_strict_tight, r.matched_strict_1to1,
        r.matched_halfcyl_equiv, _fmt(r.pct_faces_strict),
        _fmt(r.pct_faces_halfcyl), _fmt(r.pct_solids_complete_strict),
        _fmt(r.pct_solids_complete_equiv),
        int(r.pct_faces_strict > 50.0), int(r.pct_faces_halfcyl > 50.0),
        _fmt(r.oracle_volume), _fmt(r.exported_volume),
        _fmt(r.volume_rel_error), r.volume_status,
    ]


def total_row(results: list[StepResult]) -> list:
    n_oracle_faces = sum(r.n_oracle_faces for r in results)
    n_oracle_solids = sum(r.n_oracle_solids for r in results)
    strict = sum(r.matched_strict_1to1 for r in results)
    equiv = sum(r.matched_halfcyl_equiv for r in results)
    complete_strict = sum(r.n_solids_complete_strict for r in results)
    complete_equiv = sum(r.n_solids_complete_equiv for r in results)
    pcts_strict = [r.pct_faces_strict for r in results]
    pcts_equiv = [r.pct_faces_halfcyl for r in results]
    oracle_volume = sum(r.oracle_volume for r in results if r.oracle_volume)
    exported_volume = sum(r.exported_volume for r in results
                          if r.exported_volume is not None)
    return [
        "TOTAL", "mixed", "mixed",
        n_oracle_solids, sum(r.n_exported_solids for r in results),
        sum(r.n_solids_paired for r in results), complete_strict,
        complete_equiv, n_oracle_faces,
        sum(r.n_exported_faces for r in results),
        sum(r.matched_strict_tight for r in results), strict, equiv,
        _fmt(100.0 * strict / n_oracle_faces if n_oracle_faces else 0.0),
        _fmt(100.0 * equiv / n_oracle_faces if n_oracle_faces else 0.0),
        _fmt(100.0 * complete_strict / n_oracle_solids
             if n_oracle_solids else 0.0),
        _fmt(100.0 * complete_equiv / n_oracle_solids
             if n_oracle_solids else 0.0),
        int(issue_83_verdict(pcts_strict)),
        int(issue_83_verdict(pcts_equiv)),
        _fmt(oracle_volume or None),
        _fmt(exported_volume if exported_volume else None),
        "", "mixed",
    ]


# ---------------------------------------------------------------------------
# CLI run
# ---------------------------------------------------------------------------

def _stem_variant(exported_stem: str, join_stem: str) -> bool:
    """True when one stem is the other plus a CATIA suffix (-YL/-YR/-G/...)."""
    if exported_stem == join_stem:
        return True
    for sep in ("-", "_"):
        if (exported_stem.startswith(join_stem + sep)
                or join_stem.startswith(exported_stem + sep)):
            return True
    return False


def _assign_step_files(exported: list[Solid], oracle_by_step: dict[str, list[Solid]],
                       join_rows: list[dict]) -> dict[str, list[Solid]]:
    """Assign each exported solid to every STEP file that owns its CATPart.

    The W9 join maps each ``(step_file, product_name)`` row to the CATPart
    stem(s) found for that product (``;``-joined). A CATPart is routinely
    shared by several STEP exports, so all owners are kept rather than
    dropping the solid as ambiguous. A CATPart whose stem is itself a STEP
    stem is an explicit override and wins. CATIA suffixes the join does not
    list (``-YL``/``-YR``/``-G``/...) fall back to separator-delimited prefix
    matching. Solids with no owner are dropped with a printed warning.
    """
    stem_steps: dict[str, set[str]] = defaultdict(set)
    product_steps: dict[str, set[str]] = defaultdict(set)
    for row in join_rows:
        step = row.get("step_file")
        if not step:
            continue
        if row.get("product_name"):
            product_steps[row["product_name"]].add(step)
        for stem in (row.get("catpart_stem") or "").split(";"):
            stem = stem.strip()
            if stem:
                stem_steps[stem].add(step)
    assigned: dict[str, list[Solid]] = defaultdict(list)
    for solid in exported:
        if solid.step_file in oracle_by_step:
            assigned[solid.step_file].append(solid)
            continue
        owners = set(stem_steps.get(solid.step_file, ()))
        if not owners:
            owners = {step for stem, steps in stem_steps.items()
                      if _stem_variant(solid.step_file, stem)
                      for step in steps}
        if not owners:
            owners = set(product_steps.get(solid.product_name, ()))
        if owners:
            for step in sorted(owners):
                assigned[step].append(solid)
        else:
            print(f"  drop {solid.step_file}/{solid.product_name}: "
                  f"no owning STEP in the join", file=sys.stderr)
    return assigned


def aggregate_stem_volumes(step_stems: dict[str, set[str]],
                           stem_volumes: dict[str, tuple[str, float | None]]
                           ) -> dict[str, tuple[str, float | None]]:
    """One OCCT volume status per STEP, summing its distinct CATPart exports.

    ``step_stems`` holds a SET per STEP, so a CATPart shared by several
    products of the same STEP is counted once; several distinct CATParts are
    summed (never overwritten by stem). Any missing/failed stem makes the
    STEP's volume partial instead of silently dropping the failed terms.
    """
    out: dict[str, tuple[str, float | None]] = {}
    for step, stems in step_stems.items():
        vols = [stem_volumes.get(stem, ("missing_export", None))
                for stem in sorted(stems)]
        if len(vols) == 1:
            out[step] = vols[0]
        elif vols and all(status == "ok" and value is not None
                          for status, value in vols):
            out[step] = ("ok", sum(v for _, v in vols))
        else:
            out[step] = next(
                ((status, None) for status, _ in vols if status != "ok"),
                ("partial_volume", None))
    return out


def _occt_volume(path: Path) -> tuple[str, float | None]:
    """Opportunistic OCCT volume of one exported STEP (never blocks)."""
    occt_python = Path.home() / ".local/share/catpart-occ/bin/python"
    status, value = catalog.occt_volume(path, occt_python, 120, 200_000_000)
    if status != "ok" or not value:
        return status, None
    try:
        return status, float(value)
    except ValueError:
        return "occt_unreadable", None


def _walk_rows(w9_dir: Path,
               steps) -> dict[str, list[tuple[str, dict]]]:
    """Walk rows with a unique instance path, in walk order.

    ``resolve_owned_assembly`` emits one row per occurrence and links it to
    its parent by ``parent_index``. The path (root -> ... -> instance) is the
    only identity that stays unique when several occurrences share one
    ``instance_name``; the row order is the document/table order and is
    deterministic.
    """
    import catpart.fixtures_assembly as fa

    docs = {p.stem: p.read_bytes() for p in sorted(w9_dir.rglob("*.CATProduct"))}
    walked: dict[str, list[tuple[str, dict]]] = {}
    for step in steps:
        root = p32.JOIN_ROOTS.get(step)
        if root is None or root not in docs:
            continue
        rows = fa.resolve_owned_assembly(root, docs)["instances"]
        paths: list[str] = []
        for i in range(len(rows)):
            chain: list[str] = []
            seen: set[int] = set()
            j: int | None = i
            while j is not None and j not in seen:
                seen.add(j)
                chain.append(rows[j]["instance_name"])
                j = rows[j].get("parent_index")
            paths.append("/".join(reversed(chain)))
        walked[step] = list(zip(paths, rows))
    return walked


def walk_occurrences(w9_dir: Path,
                     steps) -> dict[str, list[dict]]:
    """Every placed occurrence ``{step_file: [occurrence, ...]}``.

    An occurrence is ``{"path", "instance_name", "pose"}`` with ``pose`` the
    forward W9 placement ``(R, t_mm)``. Duplicate instance names are kept as
    separate occurrences because their paths differ; rows without a
    transform are dropped (the caller falls back explicitly).
    """
    occurrences: dict[str, list[dict]] = {}
    for step, rows in _walk_rows(w9_dir, steps).items():
        per: list[dict] = []
        for path, row in rows:
            t = row.get("transform")
            if not t:
                continue
            per.append({
                "path": path,
                "instance_name": row["instance_name"],
                "pose": (quat_rotation(t[3:7]), (t[0], t[1], t[2])),
            })
        occurrences[step] = per
    return occurrences


def walk_poses(w9_dir: Path,
               steps) -> dict[str, dict[str, tuple]]:
    """Per-instance W9 poses ``{step_file: {instance_name: (R, t_mm)}}``.

    The walk's law-R placement is the forward pose ``assembly = t + R @
    local``; duplicate instance names keep the first walk row (document and
    table order are deterministic). Products the walk cannot place are
    absent, so the caller falls back to the declared scale with identity
    pose and labels that frame explicitly. ``walk_occurrences`` keeps the
    duplicates that this name-keyed view collapses.
    """
    poses: dict[str, dict[str, tuple]] = {}
    for step, rows in _walk_rows(w9_dir, steps).items():
        per: dict[str, tuple] = {}
        for _path, row in rows:
            t = row.get("transform")
            if not t:
                continue
            per.setdefault(row["instance_name"],
                           (quat_rotation(t[3:7]), (t[0], t[1], t[2])))
        poses[step] = per
    return poses


def _allowed_pairs(step: str, oracle_solids: list[Solid],
                   mine: list[Solid], join_rows: list[dict]
                   ) -> dict[int, set[int]] | None:
    """Oracle -> exported candidate indices from the W9 join ownership.

    A product's CATPart stem(s) name the exported solids it can pair with;
    the product name itself is kept as a fallback for rows the join could
    not resolve to a stem. ``None`` when the join has no row for the STEP
    (legacy geometric pairing only).
    """
    stems_by_product: dict[str, set[str]] = defaultdict(set)
    for row in join_rows:
        if row.get("step_file") != step:
            continue
        for stem in (row.get("catpart_stem") or "").split(";"):
            if stem.strip():
                stems_by_product[row.get("product_name", "")].add(stem.strip())
    if not stems_by_product:
        return None
    allowed: dict[int, set[int]] = {}
    for oi, solid in enumerate(oracle_solids):
        stems = stems_by_product.get(solid.product_name, set())
        allowed[oi] = {
            mi for mi, m in enumerate(mine)
            if m.step_file in stems or m.product_name == solid.product_name
        }
    return allowed


_OCCURRENCE_SUFFIX_RE = re.compile(r"^(?P<base>.*)\.(?P<index>\d+)$")


def _occurrences_by_product(occurrences: list[dict],
                            products: set[str]) -> dict[str, list[dict]]:
    """Group occurrences under the oracle product they instantiate.

    A CATIA occurrence is named after its product (``Nut-Z04``) or after the
    product plus a numeric occurrence suffix (``Nut-Z04.1``); the suffix is
    the only convention the walk carries, so an exact product name wins and
    ``.<n>`` is stripped only when the base is a known product. Anything
    else stays ungrouped instead of being guessed onto a product.
    """
    groups: dict[str, list[dict]] = {product: [] for product in products}
    for occurrence in occurrences:
        name = occurrence["instance_name"]
        if name in groups:
            groups[name].append(occurrence)
            continue
        match = _OCCURRENCE_SUFFIX_RE.match(name)
        if match and match.group("base") in groups:
            groups[match.group("base")].append(occurrence)
    return groups


#: A solid may take an occurrence's placement only when their centroids are
#: this close (mm); anything farther is a different instance, never a pose.
_MAX_OCCURRENCE_DISTANCE_MM = 1.0


def _face_anchor(face: Surface) -> tuple | None:
    """A representative point of one surface (origin, center or pole mean)."""
    for key in ("origin", "center"):
        if key in face.params:
            return face.params[key]
    if face.poles:
        n = len(face.poles)
        return tuple(sum(pole[i] for pole in face.poles) / n
                     for i in range(3))
    return None


def solid_centroid(solid: Solid) -> tuple | None:
    """Mean anchor of a solid's faces: a unit-agnostic placement proxy."""
    anchors = [a for a in (_face_anchor(face) for face in solid.faces)
               if a is not None]
    if not anchors:
        return None
    n = len(anchors)
    return tuple(sum(a[i] for a in anchors) / n for i in range(3))


def _assignment_by_placement(
    solid_points: list[tuple],
    occurrence_points: list[tuple],
    max_distance: float = _MAX_OCCURRENCE_DISTANCE_MM,
) -> dict[int, int]:
    """Minimum-distance solid -> occurrence assignment, far pairs rejected.

    ``_hungarian`` minimises the total centroid distance; a pair farther
    than ``max_distance`` is forbidden (large finite cost) and dropped even
    when the solver had no alternative, so an unmatched solid is never
    handed another solid's pose. Ties resolve by ascending index.
    """
    if not solid_points or not occurrence_points:
        return {}
    transpose = len(solid_points) > len(occurrence_points)
    rows = occurrence_points if transpose else solid_points
    cols = solid_points if transpose else occurrence_points
    forbidden = max_distance * (len(cols) + 1)
    cost: list[list[float]] = []
    for row in rows:
        line = []
        for col in cols:
            distance = _norm(_sub(row, col))
            line.append(distance if distance <= max_distance else forbidden)
        cost.append(line)
    out: dict[int, int] = {}
    for row, col in enumerate(_hungarian(cost)):
        if col < 0:
            continue
        solid_index, occurrence_index = ((col, row) if transpose
                                         else (row, col))
        if _norm(_sub(solid_points[solid_index],
                      occurrence_points[occurrence_index])) <= max_distance:
            out[solid_index] = occurrence_index
    return out


def _placement_transforms(group_solids: list[Solid], occurrences: list[dict],
                          base: Transform, label: str) -> list[Transform]:
    """Bounded per-solid occurrence assignment for an ambiguous product.

    The walk resolved more than one occurrence but not exactly as many as
    the oracle solids, so a count-order zip would guess. Each solid is
    assigned by centroid distance (Hungarian); only pairs within
    ``_MAX_OCCURRENCE_DISTANCE_MM`` keep a real pose, every unmatched solid
    stays a labelled identity (countable by its ``_no_pose`` label), never
    another solid's placement.
    """
    poses = [instance_transform(occurrence["pose"], base.scale, label)
             for occurrence in occurrences]
    points = [solid_centroid(solid) for solid in group_solids]
    valid = [index for index, point in enumerate(points) if point is not None]
    assignment = _assignment_by_placement(
        [base.point(points[index]) for index in valid],
        # oracle solids are already placed, so compare against the forward
        # occurrence translation, not the inverse transform applied below
        [occurrence["pose"][1] for occurrence in occurrences])
    out = [Transform(scale=base.scale,
                     label=f"unassigned_occurrence_{base.label}_no_pose")
           for _ in group_solids]
    for solid_index, occurrence_index in assignment.items():
        out[valid[solid_index]] = poses[occurrence_index]
    return out


def _step_transforms(step: str, solids: list[Solid],
                     poses: dict[str, dict[str, tuple]],
                     occurrences: dict[str, list[dict]] | None = None
                     ) -> Transform | dict[str, Transform]:
    """One transform for a single-frame STEP, a per-product map otherwise.

    When several occurrences of one product can be resolved unambiguously
    (their count equals that product's oracle solid count), the map value is
    a LIST in occurrence order so each solid gets its own placement. When the
    count differs, each solid is assigned to an occurrence by centroid
    distance (Hungarian, pairs above 1 mm rejected): assigned solids get that
    occurrence's pose, the rest keep a labelled identity -- never another
    solid's placement. A single occurrence keeps the existing per-product
    pose.
    """
    unit_clause = next((s.unit_clause for s in solids if s.unit_clause), "")
    base = step_transform(step, unit_clause=unit_clause)
    per = poses.get(step) or {}
    products = {s.product_name for s in solids}
    groups = _occurrences_by_product(occurrences.get(step, []), products) \
        if occurrences is not None else {p: [] for p in products}
    if not any(p in per for p in products) \
            and not any(len(g) > 1 for g in groups.values()):
        return base
    solid_counts = Counter(s.product_name for s in solids)
    transforms: dict[str, Transform | list[Transform]] = {}
    for product in products:
        pose = per.get(product)
        group = groups.get(product, [])
        label = (f"w9_instance_{base.label}"
                 if base.label.startswith("local_frame")
                 else f"w9_instance_scale_{base.scale:g}")
        if len(group) > 1 and len(group) == solid_counts.get(product, 0):
            transforms[product] = [
                instance_transform(occurrence["pose"], base.scale, label)
                for occurrence in group
            ]
        elif len(group) > 1:
            transforms[product] = _placement_transforms(
                [solid for solid in solids
                 if solid.product_name == product],
                group, base, label)
        elif pose is not None:
            transforms[product] = instance_transform(pose, base.scale, label)
        else:
            transforms[product] = base
    return transforms


def run(oracle_jsonl: Path, join_csv: Path, exported_dir: Path,
        out_csv: Path, unmatched_csv: Path,
        w9_dir: Path | None = None) -> int:
    oracle = load_oracle_jsonl(oracle_jsonl)
    oracle_by_step: dict[str, list[Solid]] = defaultdict(list)
    for solid in oracle:
        oracle_by_step[solid.step_file].append(solid)
    with join_csv.open(newline="", encoding="utf-8") as fh:
        join_rows = list(csv.DictReader(fh))
    exported = load_exported_dir(exported_dir)
    assigned = _assign_step_files(exported, oracle_by_step, join_rows)
    step_stems: dict[str, set[str]] = defaultdict(set)
    for step, solids in assigned.items():
        for solid in solids:
            step_stems[step].add(solid.step_file)
    wanted_stems = {stem for stems in step_stems.values() for stem in stems}
    stem_volumes: dict[str, tuple[str, float | None]] = {}
    for path in sorted(exported_dir.rglob("*")):
        if path.suffix.lower() in (".stp", ".step") and path.stem in wanted_stems:
            stem_volumes[path.stem] = _occt_volume(path)
    exported_volumes = aggregate_stem_volumes(step_stems, stem_volumes)
    poses = walk_poses(w9_dir, sorted(oracle_by_step)) if w9_dir else {}
    occurrences = (walk_occurrences(w9_dir, sorted(oracle_by_step))
                   if w9_dir else {})
    results: list[StepResult] = []
    all_unmatched: list[list] = []
    for step in sorted(oracle_by_step):
        transform = _step_transforms(step, oracle_by_step[step], poses,
                                     occurrences)
        mine = assigned.get(step, [])
        allowed = _allowed_pairs(step, oracle_by_step[step], mine, join_rows)
        result, unmatched = evaluate_step(
            step, oracle_by_step[step], mine, transform, allowed=allowed)
        if step in exported_volumes:
            status, volume = exported_volumes[step]
            result.volume_status = status
            result.exported_volume = volume
        results.append(result)
        all_unmatched.extend(unmatched)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(OUT_HEADER)
        for r in results:
            w.writerow(result_row(r))
        w.writerow(total_row(results))
    unmatched_csv.parent.mkdir(parents=True, exist_ok=True)
    with unmatched_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(UNMATCHED_HEADER)
        w.writerows(all_unmatched)
    pcts_strict = [r.pct_faces_strict for r in results]
    pcts_equiv = [r.pct_faces_halfcyl for r in results]
    print(f"fidelity: {len(results)} STEP, "
          f"{sum(r.n_oracle_faces for r in results)} oracle faces")
    print(f"  strict_1to1  {sum(r.matched_strict_1to1 for r in results)} "
          f"({len([p for p in pcts_strict if p > 50])}/9 STEP > 50%, "
          f"issue83={issue_83_verdict(pcts_strict)})")
    print(f"  halfcyl_equiv {sum(r.matched_halfcyl_equiv for r in results)} "
          f"({len([p for p in pcts_equiv if p > 50])}/9 STEP > 50%, "
          f"issue83={issue_83_verdict(pcts_equiv)})")
    print(f"  {out_csv}")
    print(f"  {unmatched_csv}")
    return 0


# ---------------------------------------------------------------------------
# Offline report (evidence note; no exported STEPs needed)
# ---------------------------------------------------------------------------

def _legacy_counts_compatible(mine: Solid, oracle: Solid) -> bool:
    """The pre-P1-9 asymmetric gate, kept only as the report baseline."""
    if abs(len(mine.faces) - len(oracle.faces)) > max(2, len(oracle.faces) // 2):
        return False
    mine_counts = Counter(f.entity for f in mine.faces)
    oracle_counts = Counter(f.entity for f in oracle.faces)
    for entity, n in mine_counts.items():
        if n > oracle_counts.get(entity, 0):
            return False
    return True


def _grouped_pair_count(solids: list[Solid], predicate) -> int:
    """Pairs (i, j) of solids passing ``predicate``, computed by counts group."""
    groups: dict[tuple, int] = Counter(
        (len(s.faces), tuple(sorted(Counter(f.entity for f in s.faces).items())))
        for s in solids)
    keys = list(groups)
    total = 0
    for i, k1 in enumerate(keys):
        n1, c1 = k1
        for k2 in keys[i:]:
            n2, c2 = k2
            if not predicate(n1, dict(c1), n2, dict(c2)):
                continue
            total += groups[k1] * groups[k2] if k1 == k2 \
                else 2 * groups[k1] * groups[k2]
    return total


def _scale_bbox(bbox: tuple[tuple, tuple] | None,
                scale: float) -> tuple[tuple, tuple] | None:
    if bbox is None:
        return None
    lo, hi = bbox
    return (tuple(v * scale for v in lo), tuple(v * scale for v in hi))


def _component_pairs(step: str, solids: list[Solid],
                     join_rows: list[dict]) -> int:
    """Bucket pairs when products sharing a CATPart form one component.

    Mirrors the production candidate construction: exported solids are
    indexed by CATPart stem, so two oracle products that share a stem can
    compete for the same exported solids.
    """
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for row in join_rows:
        if row.get("step_file") != step:
            continue
        product = row.get("product_name", "")
        find(product)
        for stem in (row.get("catpart_stem") or "").split(";"):
            if stem.strip():
                union(product, stem.strip())
    components: dict[str, list[Solid]] = defaultdict(list)
    for solid in solids:
        components[find(solid.product_name)].append(solid)
    total = 0
    for group in components.values():
        buckets = Counter((solid_signature(s), _bbox_key(solid_bbox(s)))
                          for s in group)
        total += sum(n * n for n in buckets.values())
    return total


def report(oracle_jsonl: Path, join_csv: Path,
           w9_dir: Path | None = None) -> int:
    """Print the P0-3/P0-4/P1-5/P1-6/P1-9 effect table on the real join.

    The exported side does not exist yet, so the oracle is used as its own
    counterpart: ``pairs_legacy`` is the old asymmetric gate over all solid
    pairs of a STEP, ``pairs_new_gate`` the symmetric stricter gate,
    ``pairs_bucketed`` after the signature/bbox partition, and
    ``pairs_component`` when products sharing a CATPart are grouped the way
    the exported side will be indexed.
    """
    oracle = load_oracle_jsonl(oracle_jsonl)
    by_step: dict[str, list[Solid]] = defaultdict(list)
    for solid in oracle:
        by_step[solid.step_file].append(solid)
    with join_csv.open(newline="", encoding="utf-8") as fh:
        join_rows = list(csv.DictReader(fh))
    poses = walk_poses(w9_dir, sorted(by_step)) if w9_dir else {}
    print("step_file,n_solids,n_faces,declared_unit,unit_scale,join_scale,"
          "pairs_legacy,pairs_new_gate,pairs_bucketed,pairs_component,"
          "buckets,max_bucket,products_with_pose,products_rotated,"
          "products_translated,solids_with_pose,pose_checked,"
          "pose_inverse_complete,pose_identity_complete,halfcyl_groups,"
          "halfcyl_360")
    for step, solids in sorted(by_step.items()):
        unit_clause = next((s.unit_clause for s in solids if s.unit_clause), "")
        unit_scale, unit_name = declared_unit_scale(unit_clause)
        join_scale = p32.JOIN_SCALES.get(step)
        legacy = _grouped_pair_count(
            solids, lambda nm, cm, no, co: _legacy_counts_compatible(
                _counts_proxy(cm), _counts_proxy(co)))
        new_gate = _grouped_pair_count(solids, _counts_predicate)
        buckets: Counter = Counter(
            (solid_signature(s), _bbox_key(solid_bbox(s))) for s in solids)
        bucketed = sum(n * n for n in buckets.values())
        component = _component_pairs(step, solids, join_rows)
        step_poses = poses.get(step, {})
        rotated = {name for name, (_r, _t) in step_poses.items()
                   if _r != _IDENTITY3}
        translated = {name for name, (_r, t) in step_poses.items()
                      if t != (0.0, 0.0, 0.0)}
        solids_with_pose = sum(1 for s in solids
                               if s.product_name in step_poses)
        # Direction witness: a posed solid mapped back must land on the same
        # geometry at identity elsewhere in the STEP (bbox proxy, cheap and
        # independent of face splits). The inverse and the forward pose are
        # both counted; only the correct one can coincide.
        scale = join_scale if join_scale is not None else unit_scale
        by_signature: dict[tuple, list[int]] = defaultdict(list)
        for si, solid in enumerate(solids):
            by_signature[solid_signature(solid)].append(si)
        raw_bboxes = [solid_bbox(s) for s in solids]
        mm_bboxes = [_scale_bbox(b, scale) for b in raw_bboxes]
        mm_faces: dict[int, list[Surface]] = {}
        pose_checked = inverse_peer = identity_peer = 0
        for oi, solid in enumerate(solids):
            pose = step_poses.get(solid.product_name)
            if pose is None or pose == (_IDENTITY3, (0.0, 0.0, 0.0)):
                continue
            bbox = raw_bboxes[oi]
            peers = [pj for pj in by_signature[solid_signature(solid)]
                     if pj != oi and mm_bboxes[pj] is not None
                     and solids[pj].product_name != solid.product_name]
            if bbox is None or not peers or pose_checked >= 64:
                continue
            if len(solid.faces) ** 2 * len(peers) > 2_000_000:
                continue
            pose_checked += 1
            unit = Transform(scale=scale)
            for direction, which in (
                    (instance_transform(pose, scale), "inverse"),
                    (unit, "identity")):
                mapped = [transform_surface(f, direction) for f in solid.faces]
                done = False
                for pj in peers[:16]:
                    peer = mm_faces.get(pj)
                    if peer is None:
                        peer = [transform_surface(f, unit)
                                for f in solids[pj].faces]
                        mm_faces[pj] = peer
                    if match_faces(mapped, peer,
                                   STANDARD).strict == len(solid.faces):
                        done = True
                        break
                if done:
                    if which == "inverse":
                        inverse_peer += 1
                    else:
                        identity_peer += 1
        halfcyl_groups = halfcyl_360 = 0
        for solid in solids:
            cyl = [f for f in solid.faces if f.entity == CYLINDER
                   and not f.full_360]
            local_groups: list[list] = []
            for face in cyl:
                for group in local_groups:
                    if _within(compare_surfaces(group[0], face), STANDARD):
                        group.append(face)
                        break
                else:
                    local_groups.append([face])
            for group in local_groups:
                if len(group) < 2:
                    continue
                halfcyl_groups += 1
                if (all(g.angular is not None for g in group)
                        and _tiles_full_circle([g.angular for g in group])):
                    halfcyl_360 += 1
        print(f"{step},{len(solids)},{sum(len(s.faces) for s in solids)},"
              f"{unit_name},{unit_scale:g},"
              f"{'None' if join_scale is None else f'{join_scale:g}'},"
              f"{legacy},{new_gate},{bucketed},{component},{len(buckets)},"
              f"{max(buckets.values())},{len(step_poses)},{len(rotated)},"
              f"{len(translated)},{solids_with_pose},{pose_checked},"
              f"{inverse_peer},{identity_peer},"
              f"{halfcyl_groups},{halfcyl_360}")
    return 0


def _counts_proxy(counts: dict) -> Solid:
    """A Solid shell carrying only the counts (for the report predicates)."""
    faces: list[Surface] = []
    for entity, n in counts.items():
        faces.extend(Surface(entity) for _ in range(n))
    return Solid("", 0, "", "", faces)


def _counts_predicate(_nm: int, cm: dict, _no: int, co: dict) -> bool:
    return _counts_compatible(_counts_proxy(cm), _counts_proxy(co))


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------

_SELFTEST_STEP = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('selftest'),'1');
FILE_NAME('selftest.stp','2026-12-06',(' '),(' '),' ',' ',' ');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));
ENDSEC;
DATA;
#1=PRODUCT('Widget','Widget','',());
#2=PRODUCT_DEFINITION_FORMATION('','',#1);
#3=PRODUCT_DEFINITION('Widget','Widget',#2,#4);
#4=PRODUCT_DEFINITION_CONTEXT('',#5,'design');
#5=APPLICATION_CONTEXT('');
#6=PRODUCT_DEFINITION_SHAPE('NONE','NONE',#3);
#7=SHAPE_DEFINITION_REPRESENTATION(#6,#8);
#8=SHAPE_REPRESENTATION('Widget',(#9),#30);
#9=ADVANCED_BREP_SHAPE_REPRESENTATION('',(#100),#30);
#10=(REPRESENTATION_RELATIONSHIP('','',#8,#9)SHAPE_REPRESENTATION_RELATIONSHIP());
#30=(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#31))GLOBAL_UNIT_ASSIGNED_CONTEXT((#32))REPRESENTATION_CONTEXT('NONE','WORKSPACE'));
#31=UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.0E-05),#32,'','');
#32=(NAMED_UNIT(#33)LENGTH_UNIT()SI_UNIT(.MILLI.,.METRE.));
#33=DIMENSIONAL_EXPONENTS(1.0,0.0,0.0,0.0,0.0,0.0,0.0);
#40=CARTESIAN_POINT('',(3.0,-2.0,5.0));
#41=DIRECTION('',(0.0,1.0,0.0));
#42=DIRECTION('',(1.0,0.0,0.0));
#43=AXIS2_PLACEMENT_3D('',#40,#41,#42);
#44=CARTESIAN_POINT('',(10.0,0.0,0.0));
#45=AXIS2_PLACEMENT_3D('',#44,#41,#42);
#50=PLANE('',#43);
#51=PLANE('',#45);
#70=EDGE_LOOP('',());
#71=FACE_OUTER_BOUND('',#70,.T.);
#100=MANIFOLD_SOLID_BREP('box',#101);
#101=CLOSED_SHELL('',(#102,#103));
#102=ADVANCED_FACE('',(#71),#50,.T.);
#103=ADVANCED_FACE('',(#71),#51,.T.);
ENDSEC;
END-ISO-10303-21;
"""


def _cube_faces(lo, hi) -> list[Surface]:
    """Six axis-aligned planes of an axis-aligned box."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    faces = [
        plane(((x0 + x1) / 2, (y0 + y1) / 2, z0), (0, 0, -1)),
        plane(((x0 + x1) / 2, (y0 + y1) / 2, z1), (0, 0, 1)),
        plane((x0, (y0 + y1) / 2, (z0 + z1) / 2), (-1, 0, 0)),
        plane((x1, (y0 + y1) / 2, (z0 + z1) / 2), (1, 0, 0)),
        plane(((x0 + x1) / 2, y0, (z0 + z1) / 2), (0, -1, 0)),
        plane(((x0 + x1) / 2, y1, (z0 + z1) / 2), (0, 1, 0)),
    ]
    return faces


def selftest() -> int:
    # --- transformed cube: 90 deg about Z + translation + 1000x scale ---
    t = Transform(rotation_deg("z", 90.0), (100.0, -250.0, 30.0), 1000.0,
                  "selftest")
    raw_cube = _cube_faces((0.0, 0.0, 0.0), (0.002, 0.002, 0.002))
    # raw (0,0,0)->(100,-250,30), raw x->+y, raw y->-x, so mm box is
    # x in [98,100], y in [-250,-248], z in [30,32].
    our_cube = _cube_faces((98.0, -250.0, 30.0), (100.0, -248.0, 32.0))
    placed = [transform_surface(f, t) for f in raw_cube]
    fm = match_faces(our_cube, placed, STANDARD)
    assert fm.strict == 6, fm
    # one face left out: the price of a missing face is reported, not hidden
    fm_missing = match_faces(our_cube[:5], placed, STANDARD)
    assert fm_missing.strict == 5, fm_missing

    # --- 1x360 cylinder vs CATIA pair of 2x180 ---
    full = cylinder((0.0, 0.0, 0.0), (0, 0, 1), 5.0, full_360=True,
                    axial=(0.0, 10.0))
    half_a = cylinder((0.0, 0.0, 0.0), (0, 0, 1), 5.0,
                      axial=(0.0, 10.0), angular=(0.0, 180.0))
    half_b = cylinder((0.0, 0.0, 0.0), (0, 0, 1), 5.0,
                      axial=(0.0, 10.0), angular=(180.0, 180.0))
    eq = match_faces([full], [half_a, half_b], STANDARD, halfcyl=True)
    assert eq.strict == 1, eq  # strict 1:1 can only credit one CATIA face
    assert eq.equiv == 2, eq  # the half-cylinder equivalence credits both
    assert eq.equiv - eq.strict == 1

    # --- cone, sphere, torus, B-spline positives ---
    for a, b in [
        (cone((1, 2, 3), (0, 0, 1), 4.0, 0.5),
         cone((1, 2, 3), (0, 0, 1), 4.0, 0.5)),
        (sphere((1, 2, 3), 7.0), sphere((1, 2, 3), 7.0)),
        (torus((1, 2, 3), (0, 1, 0), 10.0, 2.0),
         torus((1, 2, 3), (0, 1, 0), 10.0, 2.0)),
        (bspline(2, 2, [0, 0, 1, 1], [0, 0, 1, 1], [3, 1], [3, 1],
                 [(0, 0, 0), (1, 0, 1), (0, 1, 2), (1, 1, 0)]),
         bspline(2, 2, [0, 0, 1, 1], [0, 0, 1, 1], [3, 1], [3, 1],
                 [(0, 0, 0), (1, 0, 1), (0, 1, 2), (1, 1, 0)])),
    ]:
        d = compare_surfaces(a, b)
        assert _within(d, STANDARD), (a.entity, d)

    # --- three discriminating negatives ---
    skew = plane((0, 0, 0), (math.sin(1e-2), math.cos(1e-2), 0.0))
    d = compare_surfaces(skew, plane((0, 0, 0), (0, 1, 0)))
    assert d.angle > STANDARD.angle and not _within(d, STANDARD), d
    d = compare_surfaces(cylinder((0, 0, 0), (0, 0, 1), 5.05),
                         cylinder((0, 0, 0), (0, 0, 1), 5.0))
    assert d.distance > STANDARD.distance and not _within(d, STANDARD), d
    d = compare_surfaces(plane((0, 0, 0), (0, 0, 1)),
                         cylinder((0, 0, 0), (0, 0, 1), 5.0))
    assert not d.same_type and not _within(d, STANDARD), d

    # --- Issue #83 verdict boundaries ---
    assert issue_83_verdict([51.0] * 4 + [0.0] * 5) is False
    assert issue_83_verdict([51.0] * 5 + [0.0] * 4) is True
    assert issue_83_verdict([50.0] * 5 + [51.0] * 4) is False
    assert issue_83_verdict([50.0] * 5 + [50.1] * 4) is False
    assert issue_83_verdict([50.0] * 4 + [50.1] * 5) is True
    assert issue_83_verdict([50.0] * 9) is False

    # --- tiny STEP parse round trip ---
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "Widget.stp"
        path.write_text(_SELFTEST_STEP, encoding="utf-8")
        solids = parse_exported_step(path)
    assert len(solids) == 1, solids
    assert solids[0].product_name == "Widget", solids[0]
    assert len(solids[0].faces) == 2, solids[0].faces
    assert {f.entity for f in solids[0].faces} == {PLANE}
    assert {(tuple(f.params["origin"]), tuple(f.params["normal"]))
            for f in solids[0].faces} == {
        ((3.0, -2.0, 5.0), (0.0, 1.0, 0.0)),
        ((10.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    }, solids[0].faces

    print("selftest ok: transformed cube, 1x360 vs 2x180, cone/sphere/"
          "torus/bspline, 3 negatives, issue83 boundaries, STEP parse")
    return 0


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--report", action="store_true",
                    help="print the matching-effect table on the real join "
                         "(no exported STEPs needed)")
    ap.add_argument("--oracle-jsonl", type=Path)
    ap.add_argument("--join-csv", type=Path)
    ap.add_argument("--exported-dir", type=Path)
    ap.add_argument("--out-csv", type=Path)
    ap.add_argument("--unmatched-csv", type=Path)
    ap.add_argument("--w9-dir", type=Path,
                    help="W9 CATProduct snapshot: per-product instance poses "
                         "(absent: declared scale + identity pose)")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.report:
        if args.oracle_jsonl is None or args.join_csv is None:
            ap.error("--report needs --oracle-jsonl and --join-csv")
        return report(args.oracle_jsonl, args.join_csv, args.w9_dir)
    missing = [name for name in ("oracle_jsonl", "join_csv", "exported_dir",
                                 "out_csv", "unmatched_csv")
               if getattr(args, name) is None]
    if missing:
        ap.error("missing " + ", ".join("--" + m.replace("_", "-")
                                       for m in missing)
                 + " (or use --selftest)")
    return run(args.oracle_jsonl, args.join_csv, args.exported_dir,
               args.out_csv, args.unmatched_csv, args.w9_dir)


if __name__ == "__main__":
    sys.exit(main())
