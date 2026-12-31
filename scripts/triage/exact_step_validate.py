"""Independent OpenCASCADE validator for exact STEP solids (cp-00).

Implements the pre-registered metric of
``docs/agents/archive/exact-step-coding-plan-2026-12-06.md`` §1 on one ``.stp``:

1. **Rule 1 — lexical/provenance (pure Python).**  Every
   ``ADVANCED_FACE`` must be named ``face[<id>] (decoded|fitted)
   rms=<x> max=<y>`` with ASCII ids and finite non-negative
   decimal/exponent residuals, and reference a surface in
   ``catpart.brep.exact_types.METRIC_ALLOWED_ENTITIES`` (the §1 list;
   complex entities ``B_SPLINE_SURFACE_WITH_KNOTS`` +
   ``RATIONAL_B_SPLINE_SURFACE`` count as the former).  A
   ``B_SPLINE_SURFACE_WITH_KNOTS`` face must carry ``decoded``
   provenance.  ``SURFACE_OF_REVOLUTION`` is supported by the exporter
   but is not metric-eligible.  Facet/derived_from output is refused.
2. **Rule 2 — kernel validity.**  A persistent worker process
   (:class:`PersistentOCCTValidator`, one cold-start per batch, 10-20x
   faster than per-part spawns) runs ``STEPControl_Reader`` ->
   ``BRepCheck_Analyzer`` -> ``ShapeAnalysis_FreeBounds`` ->
   ``BRepGProp`` and returns the raw kernel facts.
3. **Rule 3 — fidelity to the bytes.**  Every tessellation vertex must
   sit within ``1e-3 mm`` of the solid's *faces* (never the filled
   solid: ``BRepExtrema`` against ``TopAbs_SOLID`` reports 0.0 for
   interior points and masks inward displacement), and the solid
   volume must match the signed mesh volume within ``1e-6`` relative
   (all-planar solids) or the declared chord tolerance (curved faces).
   Rule 3 is fail-closed: a worker response without a usable mesh
   volume (or without the vertex-distance field when vertices were
   supplied) is a refusal, never a pass.  The mesh volume is the signed
   divergence-theorem value: an inward-wound mesh is negative and the
   positivity gate refuses it, never ``abs()``-ed into a pass.

Modes::

    exact_step_validate.py --step PART.stp [--vertices-json V.json]
                           [--chord-tol 1e-4] [--occ-python PATH] [--json]
    exact_step_validate.py --batch-jsonl IN.jsonl --out-jsonl OUT.jsonl
    exact_step_validate.py --worker          # spawned by the parent only
    exact_step_validate.py --selftest        # stdlib-only, exit 0 everywhere

Import discipline: module level is stdlib-only so the ``--worker``
branch can run under the dedicated OCCT venv (Python 3.12, no
``catpart`` installed); ``catpart.brep.exact_types`` is imported
lazily by the parent-side functions only, and OCP only inside the
worker.  Known OCP 8.0.1.1 binding limitation: ``BRepCheck_Result.
Status()`` returns an unregistered ``NCollection_List``, so the worker
first attempts the analyzer's own status lists and, when the conversion
fails, measures the failing face wires and seam edges instead.  The
status list stays reporting-only: synthesized names map onto real
``BRepCheck_Status`` enum members and ``BRepCheck_Analyzer.IsValid()``
remains the validity authority.
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # runtime imports of catpart stay lazy (worker has none)
    from catpart.brep.exact_types import SolidValidation

# The contract module is imported lazily (see module docstring): the
# worker process runs under the OCCT venv where `catpart` is absent.

#: Default dedicated OCCT venv interpreter (created by the cp-00
#: preflight; see docs/agents/archive/exact-step-coding-plan-2026-12-06.md §0).
DEFAULT_OCC_PYTHON = Path.home() / ".local" / "share" / "catpart-occ" / "bin" / "python"

#: Rule 3: every tessellation vertex must sit this close to a face.
MAX_VERTEX_DIST_MM = 1e-3  # metric-constant: ADR-0006

#: Rule 3: relative volume tolerance for all-planar solids.
PLANE_VOLUME_TOL_REL = 1e-6  # metric-constant: ADR-0006

#: ``ADVANCED_FACE`` provenance name.  The id and the numeric tokens are
#: ASCII-only and the pattern is anchored with ``\Z`` (not ``$``, which
#: also matches before a trailing newline).  The tokens themselves are
#: checked by :func:`_metric_number`, not by this pattern.
FACE_NAME_RE = re.compile(  # metric-constant: ADR-0006
    r"^face\[([0-9]+)\] (decoded|fitted) rms=(\S+) max=(\S+)\Z"
)

#: One ASCII decimal/exponent token: optional ``+``, digits with an
#: optional fraction, and an optional ``e``/``E`` exponent.  No sign
#: before the mantissa (negative values are never metric residuals), no
#: Unicode digits, no whitespace.
_NUMBER_TOKEN_RE = re.compile(  # metric-constant: ADR-0006
    r"\+?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z"
)


def _metric_number(token: str) -> float | None:
    """Parse one ``rms=``/``max=`` token, or ``None`` when ineligible.

    A metric residual is a finite, non-negative ASCII decimal/exponent
    value.  Malformed tokens, Unicode digits, negative values and
    overflow to infinity all return ``None``.
    """
    if _NUMBER_TOKEN_RE.fullmatch(token) is None:
        return None
    value = float(token)
    if not math.isfinite(value) or value < 0.0:
        return None
    return value


# ---------------------------------------------------------------------------
# Rule 1: lexical / provenance parsing (pure Python, no kernel)
# ---------------------------------------------------------------------------


@dataclass
class Rule1Outcome:
    """Lexical layer result: counts, provenances, refusal reason."""

    ok: bool
    n_faces: int
    by_surface: dict[str, int] = field(default_factory=dict)
    by_provenance: dict[str, int] = field(default_factory=dict)
    refusal: str | None = None


@dataclass
class _StepRecord:
    names: tuple[str, ...]
    body: str


#: STEP string literal (honoring ``\.`` and ``''`` escapes) or ``/* ... */``
#: comment (including an unterminated comment at EOF).
_COMMENT_OR_STRING_RE = re.compile(
    r"'(?:\\.|''|[^'\\])*'?|(/\*.*?(?:\*/|\Z))", re.S
)

#: STEP string literal or statement-terminating ``;`` outside strings.
_STMT_TOKEN_RE = re.compile(r"'(?:\\.|''|[^'\\])*'?|(;)", re.S)

#: One ``#id = BODY`` statement (between statement terminators).
_STEP_RECORD_RE = re.compile(r"\s*#(\d+)\s*=\s*(.*)", re.S)

#: Simple entity head ``NAME(`` at the start of a trimmed record body.
_SIMPLE_ENTITY_RE = re.compile(r"([A-Za-z_][A-Za-z_0-9]*)\s*\(")


def _strip_comments(text: str) -> str:
    """Remove ``/* ... */`` comments while preserving string literals.

    STEP strings escape a quote as ``''`` and a backslash as ``\\``,
    so the scanner must honor both to know where a literal ends.
    """
    if "/*" not in text:
        return text
    parts: list[str] = []
    pos = 0
    for match in _COMMENT_OR_STRING_RE.finditer(text):
        if match.group(1) is not None:
            parts.append(text[pos:match.start()])
            pos = match.end()
    if pos == 0:
        return text
    parts.append(text[pos:])
    return "".join(parts)


def _string_aware_scan(body: str, visit) -> None:
    """Call ``visit(depth, token)`` for identifiers/refs outside strings.

    ``depth`` is the paren nesting depth at the token.  Used to collect
    entity names (identifier followed by ``(``) and ``#id`` references
    without ever looking inside a string literal.
    """
    i = 0
    n = len(body)
    depth = 0
    while i < n:
        ch = body[i]
        if ch == "'":
            j = i + 1
            while j < n:
                if body[j] == "\\":
                    j += 2
                    continue
                if body[j] == "'":
                    if body.startswith("''", j):
                        j += 2
                        continue
                    break
                j += 1
            i = j + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch.isalpha() or ch == "_":
            j = i
            while j < n and (body[j].isalnum() or body[j] == "_"):
                j += 1
            visit(depth, body[i:j], i, j)
            i = j
            continue
        elif ch == "#":
            j = i + 1
            while j < n and body[j].isdigit():
                j += 1
            if j > i + 1:
                visit(depth, body[i:j], i, j)
            i = j
            continue
        i += 1


def parse_step_records(text: str) -> dict[int, _StepRecord]:
    """Parse ``#id = BODY;`` records, multi-line and string-safe.

    Returns id -> record; ``record.names`` holds the entity name(s)
    (one for simple records, several for complex ``( A(...)B(...) )``
    entities).
    """
    cleaned = _strip_comments(text)
    records: dict[int, _StepRecord] = {}
    start = 0
    record_match = _STEP_RECORD_RE.match
    for token in _STMT_TOKEN_RE.finditer(cleaned):
        if token.group(1) is None:
            continue
        end = token.start()
        m = record_match(cleaned, start, end)
        if m is not None:
            rec_id = int(m.group(1))
            body = m.group(2).rstrip()
            records[rec_id] = _StepRecord(names=_entity_names(body), body=body)
        start = token.end()
    return records


def _entity_names(body: str) -> tuple[str, ...]:
    """Entity name(s) of a record body: simple ``NAME(...)`` or complex."""
    stripped = body.lstrip()
    if stripped.startswith("("):
        names: list[str] = []

        def visit_complex(depth: int, token: str, i: int, j: int) -> None:
            nxt = stripped[j:j + 2].lstrip()
            if depth == 1 and token[0].isalpha() and nxt.startswith("("):
                names.append(token)

        _string_aware_scan(stripped, visit_complex)
        return tuple(names)
    m = _SIMPLE_ENTITY_RE.match(stripped)
    return (m.group(1),) if m else ()


def _split_top_args(argtext: str) -> list[str]:
    """Split ``a,b,(c,d),'s,x'`` on top-level commas, string-safe."""
    args: list[str] = []
    depth = 0
    cur: list[str] = []
    i = 0
    n = len(argtext)
    while i < n:
        ch = argtext[i]
        if ch == "'":
            j = i + 1
            while j < n:
                if argtext[j] == "\\":
                    j += 2
                    continue
                if argtext[j] == "'":
                    if argtext.startswith("''", j):
                        j += 2
                        continue
                    break
                j += 1
            cur.append(argtext[i:min(j + 1, n)])
            i = j + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            args.append("".join(cur).strip())
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    tail = "".join(cur).strip()
    if tail:
        args.append(tail)
    return args


def _unquote(literal: str) -> str:
    """STEP string literal -> Python string (``''`` -> ``'``)."""
    if literal.startswith("'") and literal.endswith("'"):
        return literal[1:-1].replace("''", "'")
    return literal


def _advanced_faces(records: dict[int, _StepRecord]) -> list[dict[str, Any]]:
    """Structured view of every ADVANCED_FACE record."""
    faces: list[dict[str, Any]] = []
    for rec_id, record in records.items():
        if "ADVANCED_FACE" not in record.names:
            continue
        open_paren = record.body.index("(")
        close_paren = record.body.rindex(")")
        args = _split_top_args(record.body[open_paren + 1:close_paren])
        if len(args) != 4:
            continue
        name = _unquote(args[0]) if args[0].startswith("'") else ""
        bound_ids = [int(x) for x in re.findall(r"#(\d+)", args[1])]
        surf_refs = [int(x) for x in re.findall(r"#(\d+)", args[2])]
        sense = args[3].strip() == ".T."
        faces.append(
            {
                "record_id": rec_id,
                "name": name,
                "bound_ids": bound_ids,
                "surface_ref": surf_refs[0] if surf_refs else None,
                "same_sense": sense,
            }
        )
    return faces


def analyze_rule1(text: str) -> Rule1Outcome:
    """Rule 1 of plan §1: names, surface vocabulary, facet refusal."""
    records = parse_step_records(text)
    faces = _advanced_faces(records)

    def surface_entity(ref: int | None) -> str | None:
        if ref is None or ref not in records:
            return None
        names = records[ref].names
        if "B_SPLINE_SURFACE_WITH_KNOTS" in names:
            return "B_SPLINE_SURFACE_WITH_KNOTS"
        return names[0] if names else None

    by_surface: dict[str, int] = {}
    by_provenance: dict[str, int] = {}
    for face in faces:
        name = face["name"]
        low = name.lower()
        if "facet" in low or "derived_from" in low:
            return Rule1Outcome(
                ok=False,
                n_faces=len(faces),
                refusal=f"rule1: facet/derived_from output refused "
                f"(face name {name!r} is not an exact provenance name)",
            )
        match = FACE_NAME_RE.match(name)
        if match is None:
            return Rule1Outcome(
                ok=False,
                n_faces=len(faces),
                refusal=f"rule1: ADVANCED_FACE name {name!r} does not match "
                "'face[<id>] (decoded|fitted) rms=<x> max=<y>'",
            )
        for token_label, token in (("rms", match.group(3)), ("max", match.group(4))):
            if _metric_number(token) is None:
                return Rule1Outcome(
                    ok=False,
                    n_faces=len(faces),
                    refusal=f"rule1: ADVANCED_FACE name {name!r} has {token_label}="
                    f"{token!r}, not a finite non-negative ASCII decimal/exponent number",
                )
        entity = surface_entity(face["surface_ref"])
        if entity is None:
            return Rule1Outcome(
                ok=False,
                n_faces=len(faces),
                refusal=f"rule1: face {name!r} references a missing surface entity",
            )
        if entity not in METRIC_ENTITIES_SET:
            return Rule1Outcome(
                ok=False,
                n_faces=len(faces),
                refusal=f"rule1: surface entity {entity!r} (face {name!r}) is not "
                "eligible under the pre-registered metric (plan §1 lists PLANE, "
                "CYLINDRICAL_SURFACE, CONICAL_SURFACE, SPHERICAL_SURFACE, "
                "TOROIDAL_SURFACE and decoded B_SPLINE_SURFACE_WITH_KNOTS)",
            )
        provenance = match.group(2)
        if entity == "B_SPLINE_SURFACE_WITH_KNOTS" and provenance != "decoded":
            return Rule1Outcome(
                ok=False,
                n_faces=len(faces),
                refusal=f"rule1: B_SPLINE_SURFACE_WITH_KNOTS face {name!r} has "
                f"provenance {provenance!r}; plan §1 admits only byte-decoded "
                "B-spline surfaces",
            )
        by_surface[entity] = by_surface.get(entity, 0) + 1
        by_provenance[provenance] = by_provenance.get(provenance, 0) + 1

    if not faces:
        return Rule1Outcome(
            ok=False, n_faces=0, refusal="rule1: no ADVANCED_FACE entities found"
        )
    return Rule1Outcome(ok=True, n_faces=len(faces), by_surface=by_surface,
                        by_provenance=by_provenance)


# exact_types.METRIC_ALLOWED_ENTITIES mirrored locally: the worker branch
# cannot import catpart, and the lexical layer must work under the OCCT
# venv too.  This is the pre-registered §1 list, deliberately narrower than
# the exporter's supported set (which also admits SURFACE_OF_REVOLUTION).
METRIC_ENTITIES_SET = frozenset(
    {
        "PLANE",
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
        "B_SPLINE_SURFACE_WITH_KNOTS",
    }
)


# Rule 3 exact-distance acceleration.
#
# The naive loop runs one ``BRepExtrema_DistShapeShape(vertex, faces)``
# per tessellation vertex: O(V x F) exact queries plus a fresh compound
# traversal for every vertex.  The helpers below keep the result
# bit-for-bit identical to that reference while doing far fewer exact
# queries:
#
# * exact coordinate deduplication (equal coordinates have equal
#   distances by definition);
# * a branch-and-bound over faces using conservative lower bounds
#   (face AABB plus closed-form distance to the underlying primitive
#   surface), so a face is only queried when it can still beat the best
#   exact distance found for the vertex;
# * a validated untrimmed-face fast path for faces with many trim
#   edges: the distance to the untrimmed face is an exact lower bound,
#   and when its closest point is strictly inside the original trim it
#   is also the exact face distance.  For a closest point outside the
#   trim the exact face distance is the minimum distance to the trim
#   edges.  Ambiguous points (near the trim boundary) always fall back
#   to the authoritative face query.
#
# Every lower bound is conservative: the AABB is enlarged by the shape
# tolerance and a safety margin; the primitive-surface distance is a
# lower bound on the trimmed face because the face is a subset of the
# surface.  Pruning a face therefore never changes the exact minimum.

#: Safety margin (mm) subtracted from every AABB lower bound.  Widening
#: a lower bound can only add exact queries, never change a distance.
_BND_BOX_SAFETY_MM = 1e-6

#: A face closest point nearer than this (mm) to the trim boundary is
#: ambiguous and always uses the authoritative face query.
_ACCEL_AMBIG_MM = 1e-5

#: Untrimmed-face coverage self-test tolerance (mm).
_ACCEL_COVER_TOL_MM = 1e-5

#: Only faces with at least this many trim edges get the fast path.
_MIN_ACCEL_EDGES = 12

#: Degeneracy threshold (mm) for closed-form torus projection (axis/tube/poles).
_TORUS_DEGEN_TOL_MM = 1e-6

#: Upper bound on the (vertices x faces) work spent ordering vertices by
#: their best lower bound.  Above this budget vertices keep input order.
_WORST_FIRST_BUDGET = 5_000_000

#: Maximum UV-patch convex-hull sub-boxes emitted per B-spline face.
_MAX_BSPLINE_SUBBOXES = 32

#: Minimum UV spans per axis when subdividing a B-spline copy for sub-boxes.
_MIN_BSPLINE_SPANS = 4

#: Default leaf size for the AABB BVH.
_BVH_LEAF_SIZE = 4

#: Minimum BVH entries required before using BVH traversal instead of linear scan.
_BVH_MIN_ENTRIES = 16

#: Only expand B-spline sub-boxes into the BVH when their total volume is
#: strictly tighter than this fraction of the trimmed face AABB volume.
_BSPLINE_SUBBOX_VOL_RATIO = 0.5


def _dedupe_vertex_coords(
    vertices: list[list[float]],
) -> list[tuple[tuple[float, float, float], int]]:
    """Exact-coordinate deduplication, preserving first-occurrence order.

    Returns ``[(coord, first_index), ...]``.  Two vertices with identical
    ``(x, y, z)`` floats necessarily have identical distance to the same
    faces, so evaluating one representative is exact.  Short/invalid
    vertex records still raise the same ``IndexError`` as the naive loop.
    """
    seen: dict[tuple[float, float, float], int] = {}
    for index, xyz in enumerate(vertices):
        coord = (float(xyz[0]), float(xyz[1]), float(xyz[2]))
        if coord not in seen:
            seen[coord] = index
    return [(coord, first_index) for coord, first_index in seen.items()]


def _point_to_aabb_lower_bound(
    point: tuple[float, float, float],
    bounds: tuple[float, float, float, float, float, float],
) -> float:
    """Distance from ``point`` to an axis-aligned box.

    ``bounds`` is ``(xmin, ymin, zmin, xmax, ymax, zmax)``.  For any face
    ``F`` contained in the box this is ``<= dist(point, F)``; callers
    subtract :data:`_BND_BOX_SAFETY_MM` before pruning.
    """
    x, y, z = point
    xmin, ymin, zmin, xmax, ymax, zmax = bounds
    dx = xmin - x if x < xmin else (x - xmax if x > xmax else 0.0)
    dy = ymin - y if y < ymin else (y - ymax if y > ymax else 0.0)
    dz = zmin - z if z < zmin else (z - zmax if z > zmax else 0.0)
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _surface_lower_bound(
    kind: int,
    params: tuple[float, ...],
    point: tuple[float, float, float],
) -> float:
    """Distance from ``point`` to an unbounded primitive surface.

    The trimmed face is a subset of the primitive surface, so this is a
    conservative lower bound.  ``kind``: ``1`` plane, ``2`` cylinder,
    ``3`` sphere, ``4`` torus, ``5`` cone (``0`` or ``6`` means "no
    closed form").
    """
    x, y, z = point
    if kind == 1:  # plane through (ox, oy, oz) with unit normal (nx, ny, nz)
        ox, oy, oz, nx, ny, nz = params
        return abs((x - ox) * nx + (y - oy) * ny + (z - oz) * nz)
    if kind == 2:  # cylinder: axis location/direction + radius
        ox, oy, oz, dx, dy, dz, radius = params
        vx, vy, vz = x - ox, y - oy, z - oz
        axial = vx * dx + vy * dy + vz * dz
        radial2 = vx * vx + vy * vy + vz * vz - axial * axial
        radial = math.sqrt(radial2) if radial2 > 0.0 else 0.0
        return abs(radial - radius)
    if kind == 3:  # sphere: center + radius
        ox, oy, oz, radius = params
        dx, dy, dz = x - ox, y - oy, z - oz
        return abs(math.sqrt(dx * dx + dy * dy + dz * dz) - radius)
    if kind == 4:  # torus: axis location/direction + major/minor radii
        ox, oy, oz, ax, ay, az, major, minor = params
        vx, vy, vz = x - ox, y - oy, z - oz
        axial = vx * ax + vy * ay + vz * az
        radial2 = vx * vx + vy * vy + vz * vz - axial * axial
        radial = math.sqrt(radial2) if radial2 > 0.0 else 0.0
        dr = radial - major
        return abs(math.sqrt(dr * dr + axial * axial) - minor)
    if kind == 5:  # unbounded double cone: apex, unit axis, cos/sin(half-angle)
        ax, ay, az, dx, dy, dz, cos_a, sin_a = params
        vx, vy, vz = x - ax, y - ay, z - az
        axial = abs(vx * dx + vy * dy + vz * dz)
        radial2 = vx * vx + vy * vy + vz * vz - axial * axial
        radial = math.sqrt(radial2) if radial2 > 0.0 else 0.0
        return abs(radial * cos_a - axial * sin_a)
    return 0.0


def _surface_analytic(face: Any) -> tuple[int, tuple[float, ...]]:
    """Closed-form parameters for the face's underlying primitive."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import (
        GeomAbs_BSplineSurface,
        GeomAbs_Cone,
        GeomAbs_Cylinder,
        GeomAbs_Plane,
        GeomAbs_Sphere,
        GeomAbs_Torus,
    )

    adaptor = BRepAdaptor_Surface(face, True)
    surface_type = adaptor.GetType()
    if surface_type == GeomAbs_Plane:
        plane = adaptor.Plane()
        location = plane.Location()
        normal = plane.Axis().Direction()
        return (
            1,
            (
                location.X(), location.Y(), location.Z(),
                normal.X(), normal.Y(), normal.Z(),
            ),
        )
    if surface_type == GeomAbs_Cylinder:
        cylinder = adaptor.Cylinder()
        axis = cylinder.Axis()
        location = axis.Location()
        direction = axis.Direction()
        return (
            2,
            (
                location.X(), location.Y(), location.Z(),
                direction.X(), direction.Y(), direction.Z(),
                cylinder.Radius(),
            ),
        )
    if surface_type == GeomAbs_Sphere:
        sphere = adaptor.Sphere()
        location = sphere.Location()
        return (3, (location.X(), location.Y(), location.Z(), sphere.Radius()))
    if surface_type == GeomAbs_Torus:
        torus = adaptor.Torus()
        axis = torus.Axis()
        location = axis.Location()
        direction = axis.Direction()
        return (
            4,
            (
                location.X(), location.Y(), location.Z(),
                direction.X(), direction.Y(), direction.Z(),
                torus.MajorRadius(), torus.MinorRadius(),
            ),
        )
    if surface_type == GeomAbs_Cone:
        cone = adaptor.Cone()
        apex = cone.Apex()
        direction = cone.Axis().Direction()
        half_angle = abs(cone.SemiAngle())
        if math.isfinite(half_angle) and all(
            math.isfinite(v)
            for v in (
                apex.X(), apex.Y(), apex.Z(),
                direction.X(), direction.Y(), direction.Z(),
            )
        ):
            return (
                5,
                (
                    apex.X(), apex.Y(), apex.Z(),
                    direction.X(), direction.Y(), direction.Z(),
                    math.cos(half_angle), math.sin(half_angle),
                ),
            )
    if surface_type == GeomAbs_BSplineSurface:
        return (6, ())
    return (0, ())


def _torus_frame(face: Any) -> tuple[float, ...] | None:
    """Local ``(O, X, Y, Z, R, r)`` frame for a ring torus face, or ``None``."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Torus

    try:
        adaptor = BRepAdaptor_Surface(face, True)
        if adaptor.GetType() != GeomAbs_Torus:
            return None
        torus = adaptor.Torus()
        major = torus.MajorRadius()
        minor = torus.MinorRadius()
        if (
            not math.isfinite(major)
            or not math.isfinite(minor)
            or minor <= _TORUS_DEGEN_TOL_MM
            or major <= minor + _TORUS_DEGEN_TOL_MM
        ):
            return None
        pos = torus.Position()
        loc = pos.Location()
        xd = pos.XDirection()
        yd = pos.YDirection()
        zd = pos.Direction()
        frame = (
            loc.X(), loc.Y(), loc.Z(),
            xd.X(), xd.Y(), xd.Z(),
            yd.X(), yd.Y(), yd.Z(),
            zd.X(), zd.Y(), zd.Z(),
            major, minor,
        )
        if not all(math.isfinite(v) for v in frame):
            return None
        return frame
    except Exception:  # noqa: BLE001 - acceleration is optional
        return None


def _torus_project(
    frame: tuple[float, ...],
    point: tuple[float, float, float],
) -> tuple[float, tuple[float, float, float], float, float] | None:
    """Closed-form projection onto an unbounded ring torus.

    Returns ``(distance, closest_xyz, u, v)`` or ``None`` when ``point`` is
    near the torus axis, tube centerline, poles, or non-finite (fail closed).
    """
    ox, oy, oz, xx, xy, xz, yx, yy, yz, zx, zy, zz, major, minor = frame
    x, y, z = point
    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
        return None
    if minor <= _TORUS_DEGEN_TOL_MM or major <= minor + _TORUS_DEGEN_TOL_MM:
        return None
    dx = x - ox
    dy = y - oy
    dz = z - oz
    px = dx * xx + dy * xy + dz * xz
    py = dx * yx + dy * yy + dz * yz
    pz = dx * zx + dy * zy + dz * zz
    rho = math.hypot(px, py)
    if rho <= _TORUS_DEGEN_TOL_MM:
        return None
    dr = rho - major
    tube_dist = math.hypot(dr, pz)
    if tube_dist <= _TORUS_DEGEN_TOL_MM:
        return None
    cos_v = dr / tube_dist
    sin_v = pz / tube_dist
    rad = major + minor * cos_v
    if rad <= _TORUS_DEGEN_TOL_MM:
        return None
    u = math.atan2(py, px)
    v = math.atan2(pz, dr)
    scale = rad / rho
    cx = ox + scale * (px * xx + py * yx) + (minor * sin_v) * zx
    cy = oy + scale * (px * xy + py * yy) + (minor * sin_v) * zy
    cz = oz + scale * (px * xz + py * yz) + (minor * sin_v) * zz
    dist = abs(tube_dist - minor)
    if not (
        math.isfinite(dist)
        and math.isfinite(cx)
        and math.isfinite(cy)
        and math.isfinite(cz)
        and math.isfinite(u)
        and math.isfinite(v)
    ):
        return None
    return dist, (cx, cy, cz), u, v


def _bspline_sub_boxes(
    face: Any,
    pad_mm: float = 0.0,
    clip_box: tuple[float, float, float, float, float, float] | None = None,
) -> tuple[tuple[float, float, float, float, float, float], ...]:
    """Conservative UV-patch convex-hull AABBs for a B-spline face.

    Uses the strong convex-hull property of NURBS/B-splines with strictly
    positive weights: every point on knot span ``(a, b)`` is a convex
    combination of its ``(p + 1) x (q + 1)`` active control poles, so the
    padded AABB of those poles is a guaranteed conservative enclosure.
    Returns ``()`` on any ambiguity or non-positive weight (fail closed).
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_BSplineSurface

    try:
        adaptor = BRepAdaptor_Surface(face, True)
        if adaptor.GetType() != GeomAbs_BSplineSurface:
            return ()
        bs = adaptor.BSpline().Copy()
        if bs.IsUPeriodic():
            bs.SetUNotPeriodic()
        if bs.IsVPeriodic():
            bs.SetVNotPeriodic()
        if bs.IsURational() or bs.IsVRational():
            for i in range(1, bs.NbUPoles() + 1):
                for j in range(1, bs.NbVPoles() + 1):
                    w = bs.Weight(i, j)
                    if not math.isfinite(w) or w <= 0.0:
                        return ()

        u0, u1, v0, v1 = bs.Bounds()
        if not all(math.isfinite(v) for v in (u0, u1, v0, v1)):
            return ()
        if bs.NbUKnots() - 1 < _MIN_BSPLINE_SPANS and u1 > u0:
            for k in range(1, _MIN_BSPLINE_SPANS):
                bs.InsertUKnot(
                    u0 + (u1 - u0) * k / _MIN_BSPLINE_SPANS, 1, 1e-9, False
                )
        if bs.NbVKnots() - 1 < _MIN_BSPLINE_SPANS and v1 > v0:
            for k in range(1, _MIN_BSPLINE_SPANS):
                bs.InsertVKnot(
                    v0 + (v1 - v0) * k / _MIN_BSPLINE_SPANS, 1, 1e-9, False
                )

        p = bs.UDegree()
        q = bs.VDegree()
        nu = bs.NbUPoles()
        nv = bs.NbVPoles()
        uk = bs.UKnotSequence()
        vk = bs.VKnotSequence()
        if uk.Length() < nu + p + 1 or vk.Length() < nv + q + 1:
            return ()

        u_spans = [
            (k - p, k)
            for k in range(p + 1, nu + 1)
            if uk.Value(k + 1) > uk.Value(k)
        ]
        v_spans = [
            (k - q, k)
            for k in range(q + 1, nv + 1)
            if vk.Value(k + 1) > vk.Value(k)
        ]
        if not u_spans or not v_spans:
            return ()

        # Merge adjacent spans when the grid exceeds _MAX_BSPLINE_SUBBOXES.
        while len(u_spans) * len(v_spans) > _MAX_BSPLINE_SUBBOXES:
            if len(u_spans) >= len(v_spans) and len(u_spans) > 1:
                u_spans = [
                    (u_spans[i][0], u_spans[min(i + 1, len(u_spans) - 1)][1])
                    for i in range(0, len(u_spans), 2)
                ]
            elif len(v_spans) > 1:
                v_spans = [
                    (v_spans[j][0], v_spans[min(j + 1, len(v_spans) - 1)][1])
                    for j in range(0, len(v_spans), 2)
                ]
            else:
                break

        poles_xyz: list[list[tuple[float, float, float]]] = []
        for i in range(1, nu + 1):
            row_pts: list[tuple[float, float, float]] = []
            for j in range(1, nv + 1):
                pole = bs.Pole(i, j)
                row_pts.append((pole.X(), pole.Y(), pole.Z()))
            poles_xyz.append(row_pts)
        pad = max(float(pad_mm), 0.0)
        boxes: list[tuple[float, float, float, float, float, float]] = []
        for i0, i1 in u_spans:
            for j0, j1 in v_spans:
                xmin = ymin = zmin = math.inf
                xmax = ymax = zmax = -math.inf
                for i in range(i0 - 1, i1):
                    row = poles_xyz[i]
                    for j in range(j0 - 1, j1):
                        px, py, pz = row[j]
                        if px < xmin:
                            xmin = px
                        if px > xmax:
                            xmax = px
                        if py < ymin:
                            ymin = py
                        if py > ymax:
                            ymax = py
                        if pz < zmin:
                            zmin = pz
                        if pz > zmax:
                            zmax = pz
                x0, y0, z0 = xmin - pad, ymin - pad, zmin - pad
                x1, y1, z1 = xmax + pad, ymax + pad, zmax + pad
                if clip_box is not None:
                    if clip_box[0] > x0:
                        x0 = clip_box[0]
                    if clip_box[1] > y0:
                        y0 = clip_box[1]
                    if clip_box[2] > z0:
                        z0 = clip_box[2]
                    if clip_box[3] < x1:
                        x1 = clip_box[3]
                    if clip_box[4] < y1:
                        y1 = clip_box[4]
                    if clip_box[5] < z1:
                        z1 = clip_box[5]
                    if x0 > x1 or y0 > y1 or z0 > z1:
                        continue
                box = (x0, y0, z0, x1, y1, z1)
                if not all(math.isfinite(v) for v in box):
                    return ()
                boxes.append(box)
        return tuple(boxes)
    except Exception:  # noqa: BLE001 - conservative fallback to face AABB
        return ()


class _BVHNode:
    """Binary AABB bounding volume hierarchy node (pure Python)."""

    __slots__ = ("box", "left", "right", "items")

    def __init__(
        self,
        box: tuple[float, float, float, float, float, float],
        left: "_BVHNode | None" = None,
        right: "_BVHNode | None" = None,
        items: tuple[tuple[tuple[float, float, float, float, float, float], int], ...] = (),
    ) -> None:
        self.box = box
        self.left = left
        self.right = right
        self.items = items


def _union_aabb(
    entries: list[tuple[tuple[float, float, float, float, float, float], int]],
) -> tuple[float, float, float, float, float, float]:
    xmin = ymin = zmin = math.inf
    xmax = ymax = zmax = -math.inf
    for box, _ in entries:
        if box[0] < xmin:
            xmin = box[0]
        if box[1] < ymin:
            ymin = box[1]
        if box[2] < zmin:
            zmin = box[2]
        if box[3] > xmax:
            xmax = box[3]
        if box[4] > ymax:
            ymax = box[4]
        if box[5] > zmax:
            zmax = box[5]
    return (xmin, ymin, zmin, xmax, ymax, zmax)


def _build_bvh(
    entries: list[tuple[tuple[float, float, float, float, float, float], int]],
    leaf_size: int = _BVH_LEAF_SIZE,
) -> _BVHNode | None:
    """Build a top-down median-split AABB BVH over ``(box, index)`` entries."""
    if not entries:
        return None
    box = _union_aabb(entries)
    if len(entries) <= leaf_size:
        return _BVHNode(box=box, items=tuple(entries))

    # Split along the longest axis of entry centroids.
    cxmin = cymin = czmin = math.inf
    cxmax = cymax = czmax = -math.inf
    for b, _ in entries:
        cx = b[0] + b[3]
        cy = b[1] + b[4]
        cz = b[2] + b[5]
        if cx < cxmin:
            cxmin = cx
        if cx > cxmax:
            cxmax = cx
        if cy < cymin:
            cymin = cy
        if cy > cymax:
            cymax = cy
        if cz < czmin:
            czmin = cz
        if cz > czmax:
            czmax = cz
    ext_x = cxmax - cxmin
    ext_y = cymax - cymin
    ext_z = czmax - czmin
    if ext_x >= ext_y and ext_x >= ext_z:
        axis = 0
    elif ext_y >= ext_z:
        axis = 1
    else:
        axis = 2
    axis_hi = axis + 3
    ordered = sorted(entries, key=lambda item: item[0][axis] + item[0][axis_hi])
    mid = len(ordered) // 2
    left = _build_bvh(ordered[:mid], leaf_size=leaf_size)
    right = _build_bvh(ordered[mid:], leaf_size=leaf_size)
    return _BVHNode(box=box, left=left, right=right)


def _bvh_best_first_distance(
    root: _BVHNode,
    point: tuple[float, float, float],
    eval_item: Any,
    item_lower_bound: Any | None = None,
    item_cost: Any | None = None,
    safety_mm: float = _BND_BOX_SAFETY_MM,
    stop_at: float = 0.0,
    initial_best: float = math.inf,
) -> float:
    """Best-first branch-and-bound distance over a BVH.

    Pops nodes and candidate items in non-decreasing order of conservative
    lower bound, terminating as soon as the next lower bound reaches the
    current best distance or ``best <= stop_at``.  Pure Python so unit
    tests can verify pruning without OCCT.
    """
    best = initial_best
    root_lb = _point_to_aabb_lower_bound(point, root.box) - safety_mm
    if root_lb < 0.0:
        root_lb = 0.0
    if root_lb >= best:
        return best
    heap: list[tuple[float, int, int, Any]] = [(root_lb, 0, 0, root)]
    counter = 1
    visited: set[int] = set()
    heappop = heapq.heappop
    heappush = heapq.heappush

    while heap:
        lb, is_item, _, payload = heappop(heap)
        if lb >= best:
            break
        if is_item:
            if payload in visited:
                continue
            visited.add(payload)
            value = eval_item(payload, best)
            if value < best:
                best = value
                if best <= stop_at or best == 0.0:
                    break
            continue

        node: _BVHNode = payload
        if node.items:
            for entry_box, idx in node.items:
                if idx in visited:
                    continue
                if item_lower_bound is not None:
                    plb = item_lower_bound(idx, entry_box)
                else:
                    plb = _point_to_aabb_lower_bound(point, entry_box) - safety_mm
                    if plb < 0.0:
                        plb = 0.0
                if plb < best:
                    cost = item_cost(idx) if item_cost is not None else 0
                    heappush(heap, (plb, 1, cost, idx))
        else:
            left = node.left
            if left is not None:
                llb = _point_to_aabb_lower_bound(point, left.box) - safety_mm
                if llb < 0.0:
                    llb = 0.0
                if llb < best:
                    heappush(heap, (llb, 0, counter, left))
                    counter += 1
            right = node.right
            if right is not None:
                rlb = _point_to_aabb_lower_bound(point, right.box) - safety_mm
                if rlb < 0.0:
                    rlb = 0.0
                if rlb < best:
                    heappush(heap, (rlb, 0, counter, right))
                    counter += 1
    return best


def _bvh_any_within(
    root: _BVHNode,
    point: tuple[float, float, float],
    limit: float,
    predicate: Any,
) -> bool:
    """Return True if any BVH item within AABB distance ``limit`` satisfies ``predicate(idx)``."""
    if _point_to_aabb_lower_bound(point, root.box) > limit:
        return False
    stack: list[_BVHNode] = [root]
    while stack:
        node = stack.pop()
        if node.items:
            for entry_box, idx in node.items:
                if _point_to_aabb_lower_bound(point, entry_box) <= limit:
                    if predicate(idx):
                        return True
        else:
            left = node.left
            if left is not None and _point_to_aabb_lower_bound(point, left.box) <= limit:
                stack.append(left)
            right = node.right
            if right is not None and _point_to_aabb_lower_bound(point, right.box) <= limit:
                stack.append(right)
    return False


def _closest_solution_on_shape(dist: Any) -> tuple[Any, tuple[float, float] | None]:
    """Minimum-solution point on shape 2 plus optional ``(u, v)`` when inside a face."""
    from OCP.BRepExtrema import BRepExtrema_IsInFace

    best_index = 1
    best_sq: float | None = None
    for index in range(1, dist.NbSolution() + 1):
        first = dist.PointOnShape1(index)
        second = dist.PointOnShape2(index)
        sq = (
            (first.X() - second.X()) ** 2
            + (first.Y() - second.Y()) ** 2
            + (first.Z() - second.Z()) ** 2
        )
        if best_sq is None or sq < best_sq:
            best_sq = sq
            best_index = index
    point = dist.PointOnShape2(best_index)
    uv: tuple[float, float] | None = None
    if dist.SupportTypeShape2(best_index) == BRepExtrema_IsInFace:
        try:
            u, v = dist.ParOnFaceS2(best_index)
            if math.isfinite(u) and math.isfinite(v):
                uv = (u, v)
        except Exception:  # noqa: BLE001 - fall back to ValueOfUV
            uv = None
    return point, uv


def _closest_point_on_shape(dist: Any) -> Any:
    """Point at the minimum solution of a completed ``DistShapeShape``."""
    point, _ = _closest_solution_on_shape(dist)
    return point


def _into_range(value: float, first: float, last: float, period: float) -> float:
    """The turn of a periodic parameter that is in ``[first, last]``, or nearest to it."""
    value = first + (value - first) % period
    if value - last > first - (value - period):
        value -= period
    return value


class _FaceProbe:
    """Per-face bounds plus optional exact untrimmed-face / torus accelerator."""

    __slots__ = (
        "face", "box", "kind", "params", "cost", "edges", "edge_boxes",
        "edge_bvh", "accel", "surface_analysis", "fclass", "u_period",
        "v_period", "uv_bounds", "tolerance", "sub_boxes", "torus_frame",
    )

    def __init__(
        self,
        face: Any,
        box: tuple[float, float, float, float, float, float],
        kind: int,
        params: tuple[float, ...],
        edges: list[Any],
        edge_boxes: list[tuple[float, float, float, float, float, float]],
        accel: Any | None,
        surface_analysis: Any | None,
        uv_bounds: tuple[float, float, float, float],
        tolerance: float,
        sub_boxes: tuple[tuple[float, float, float, float, float, float], ...] = (),
        *,
        edge_bvh: _BVHNode | None = None,
        fclass: Any | None = None,
        u_period: float = 0.0,
        v_period: float = 0.0,
        torus_frame: tuple[float, ...] | None = None,
        cost: int | None = None,
    ) -> None:
        self.face = face
        self.box = box
        self.kind = kind
        self.params = params
        self.cost = (
            cost if cost is not None else len(edges) + (1000 if kind == 6 else 0)
        )
        self.edges = edges
        self.edge_boxes = edge_boxes
        if edge_bvh is not None:
            self.edge_bvh = edge_bvh
        elif edge_boxes:
            self.edge_bvh = _build_bvh([(b, i) for i, b in enumerate(edge_boxes)])
        else:
            self.edge_bvh = None
        self.accel = accel
        self.surface_analysis = surface_analysis
        self.fclass = fclass
        self.u_period = u_period
        self.v_period = v_period
        self.uv_bounds = uv_bounds
        self.tolerance = tolerance
        self.sub_boxes = sub_boxes
        self.torus_frame = torus_frame

    def lower_bound(self, point: tuple[float, float, float]) -> float:
        lower = _point_to_aabb_lower_bound(point, self.box) - _BND_BOX_SAFETY_MM
        if self.params:
            analytic = _surface_lower_bound(self.kind, self.params, point) - 1e-9
            if analytic > lower:
                lower = analytic
        return lower if lower > 0.0 else 0.0

    def _classified_inside_uv(self, u: float, v: float) -> bool:
        from OCP.gp import gp_Pnt2d
        from OCP.TopAbs import TopAbs_IN

        u0, u1, v0, v1 = self.uv_bounds
        if self.u_period > 0.0:
            u = _into_range(u, u0, u1, self.u_period)
        if self.v_period > 0.0:
            v = _into_range(v, v0, v1, self.v_period)
        if self.fclass is not None:
            return (
                self.fclass.Classify(gp_Pnt2d(u, v), self.tolerance, True)
                == TopAbs_IN
            )
        from OCP.BRepClass import BRepClass_FaceClassifier

        classifier = BRepClass_FaceClassifier(
            self.face, gp_Pnt2d(u, v), self.tolerance, True
        )
        return classifier.State() == TopAbs_IN

    def _classified_inside(
        self, point: Any, uv: tuple[float, float] | None = None
    ) -> bool:
        if uv is not None:
            return self._classified_inside_uv(uv[0], uv[1])
        uv_pnt = self.surface_analysis.ValueOfUV(point, self.tolerance)
        return self._classified_inside_uv(uv_pnt.X(), uv_pnt.Y())

    def _near_boundary_coord(self, coord: tuple[float, float, float]) -> bool:
        """True when ``coord`` is on/within the ambiguity band of the trim."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.gp import gp_Pnt

        if self.edge_bvh is None:
            return bool(self.edges)
        vertex_box: list[Any] = []

        def _edge_is_near(index: int) -> bool:
            if not vertex_box:
                vertex_box.append(BRepBuilderAPI_MakeVertex(gp_Pnt(*coord)).Vertex())
            try:
                distance = BRepExtrema_DistShapeShape(vertex_box[0], self.edges[index])
            except Exception:  # pragma: no cover - defensive, binding/GEOM edge
                return True
            if not distance.IsDone() or distance.Value() <= _ACCEL_AMBIG_MM:
                return True
            return False

        return _bvh_any_within(
            self.edge_bvh,
            coord,
            _ACCEL_AMBIG_MM + _BND_BOX_SAFETY_MM,
            _edge_is_near,
        )

    def _near_boundary(self, point: Any) -> bool:
        """True when ``point`` is on/within the ambiguity band of the trim."""
        return self._near_boundary_coord((point.X(), point.Y(), point.Z()))

    def _boundary_distance(self, vertex: Any, point, best: float) -> float:
        """Exact distance to the face boundary (its trim edges)."""
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape

        if self.edge_bvh is None:
            return math.inf

        def _eval_edge(index: int, _current_best: float) -> float:
            distance = BRepExtrema_DistShapeShape(vertex, self.edges[index])
            if not distance.IsDone():
                raise RuntimeError("edge DistShapeShape not done")
            return distance.Value()

        try:
            return _bvh_best_first_distance(
                self.edge_bvh,
                point,
                eval_item=_eval_edge,
                safety_mm=_BND_BOX_SAFETY_MM,
                initial_best=best,
            )
        except Exception:  # noqa: BLE001 - fail closed to _authoritative
            return math.inf

    def _authoritative(self, vertex: Any) -> float:
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape

        distance = BRepExtrema_DistShapeShape(vertex, self.face)
        if not distance.IsDone():
            raise RuntimeError("DistShapeShape not done")
        return distance.Value()

    def face_distance(self, vertex: Any, point, best: float) -> float:
        """Exact distance from ``vertex`` to this face, or ``best`` if pruned."""
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape

        if self.torus_frame is not None:
            proj = _torus_project(self.torus_frame, point)
            if proj is None:
                return self._authoritative(vertex)
            dist, closest_xyz, u, v = proj
            if dist >= best:
                return best
            if self._classified_inside_uv(u, v):
                if self._near_boundary_coord(closest_xyz):
                    return self._authoritative(vertex)
                return dist
            boundary = self._boundary_distance(vertex, point, best)
            if boundary < math.inf:
                return boundary
            return self._authoritative(vertex)

        if self.accel is not None:
            accelerant = BRepExtrema_DistShapeShape(vertex, self.accel)
            if not accelerant.IsDone():
                return self._authoritative(vertex)
            accelerated = accelerant.Value()
            if accelerated >= best:
                return best
            closest, uv = _closest_solution_on_shape(accelerant)
            if self._classified_inside(closest, uv):
                if self._near_boundary(closest):
                    return self._authoritative(vertex)
                return accelerated
            boundary = self._boundary_distance(vertex, point, best)
            if boundary < math.inf:
                return boundary
        return self._authoritative(vertex)


def _build_accel_face(face: Any) -> Any | None:
    """Untrimmed face covering the face's UV rectangle, or ``None``."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepTools import BRepTools

    try:
        surface = BRep_Tool.Surface_s(face)
        tolerance = BRep_Tool.Tolerance_s(face)
        u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
        if not all(math.isfinite(value) for value in (u0, u1, v0, v1)):
            return None
        if surface.IsUPeriodic() and surface.UPeriod() > 0.0:
            if u1 - u0 > surface.UPeriod() + _ACCEL_COVER_TOL_MM:
                return None
        if surface.IsVPeriodic() and surface.VPeriod() > 0.0:
            if v1 - v0 > surface.VPeriod() + _ACCEL_COVER_TOL_MM:
                return None
        maker = BRepBuilderAPI_MakeFace(surface, u0, u1, v0, v1, tolerance)
        return maker.Face() if maker.IsDone() else None
    except Exception:  # noqa: BLE001 - acceleration is optional
        return None


def _sample_edge_points(edge: Any, count: int = 3) -> list[Any]:
    """Evenly spaced points along an edge (as vertices)."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex

    try:
        curve = BRepAdaptor_Curve(edge)
        first = curve.FirstParameter()
        last = curve.LastParameter()
        points = []
        for index in range(count):
            parameter = first + (last - first) * index / max(count - 1, 1)
            point = curve.Value(parameter)
            points.append(BRepBuilderAPI_MakeVertex(point).Vertex())
        return points
    except Exception:  # noqa: BLE001 - acceleration is optional
        return []


_INTERIOR_UV_FRACTIONS = (
    (0.5, 0.5),
    (0.25, 0.75),
    (0.75, 0.25),
    (0.25, 0.25),
    (0.75, 0.75),
    (0.15, 0.5),
    (0.85, 0.5),
    (0.5, 0.15),
    (0.5, 0.85),
)


def _validate_accel(probe: _FaceProbe) -> bool:
    """Empirically pin the fast path to the authoritative face query.

    Coverage: the untrimmed face (or closed-form torus) must contain the
    original trim boundary.  Numerical: the composed exact value (interior
    distance for an interior closest point, trim-edge minimum otherwise)
    must equal ``BRepExtrema_DistShapeShape(vertex, face)`` on sampled
    boundary/interior points.  Any disagreement disables the fast path
    for this face, never changes the authoritative result.
    """
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt

    if (probe.accel is None and probe.torus_frame is None) or not probe.edges:
        return False
    if probe.edge_bvh is None:
        return False
    samples: list[Any] = []
    step = max(len(probe.edges) // 4, 1)
    for edge in probe.edges[::step]:
        samples.extend(_sample_edge_points(edge))
        if len(samples) >= 12:
            break
    if not samples:
        return False
    try:
        if probe.torus_frame is not None:
            for sample in samples:
                pnt = BRep_Tool.Pnt_s(sample)
                proj = _torus_project(
                    probe.torus_frame, (pnt.X(), pnt.Y(), pnt.Z())
                )
                if proj is None or proj[0] > _ACCEL_COVER_TOL_MM:
                    return False
            for sample in samples[:4]:
                authority = BRepExtrema_DistShapeShape(sample, probe.face)
                if not authority.IsDone():
                    return False
                pnt = BRep_Tool.Pnt_s(sample)
                coord = (pnt.X(), pnt.Y(), pnt.Z())
                composed = probe.face_distance(sample, coord, math.inf)
                if composed == math.inf or abs(composed - authority.Value()) > 1e-9:
                    return False
            u0, u1, v0, v1 = probe.uv_bounds
            adaptor = BRepAdaptor_Surface(probe.face, True)
            checked = 0
            for fraction_u, fraction_v in _INTERIOR_UV_FRACTIONS:
                u_val = u0 + (u1 - u0) * fraction_u
                v_val = v0 + (v1 - v0) * fraction_v
                point = adaptor.Value(u_val, v_val)
                coord = (point.X(), point.Y(), point.Z())
                proj = _torus_project(probe.torus_frame, coord)
                if proj is None:
                    continue
                dist, closest_xyz, pu, pv = proj
                if not probe._classified_inside_uv(pu, pv):
                    continue
                if probe._near_boundary_coord(closest_xyz):
                    continue
                vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*coord)).Vertex()
                authority = BRepExtrema_DistShapeShape(vertex, probe.face)
                if not authority.IsDone():
                    return False
                if abs(dist - authority.Value()) > 1e-9:
                    return False
                checked += 1
                if checked >= 3:
                    break
            return checked > 0

        for sample in samples:
            cover = BRepExtrema_DistShapeShape(sample, probe.accel)
            if not cover.IsDone() or cover.Value() > _ACCEL_COVER_TOL_MM:
                return False
        # Boundary samples exercise the trim-edge branch against the
        # authoritative face query.
        for sample in samples[:4]:
            authority = BRepExtrema_DistShapeShape(sample, probe.face)
            accelerated = BRepExtrema_DistShapeShape(sample, probe.accel)
            if not (authority.IsDone() and accelerated.IsDone()):
                return False
            closest, uv = _closest_solution_on_shape(accelerated)
            if probe._classified_inside(closest, uv) and not probe._near_boundary(closest):
                composed = accelerated.Value()
            else:
                pnt = BRep_Tool.Pnt_s(sample)
                composed = probe._boundary_distance(
                    sample, (pnt.X(), pnt.Y(), pnt.Z()), math.inf
                )
            if composed == math.inf or abs(composed - authority.Value()) > 1e-9:
                return False
        # Interior samples: only probe points whose surface projection is
        # safely inside and away from the trim boundary.
        u0, u1, v0, v1 = probe.uv_bounds
        surface = probe.surface_analysis.Surface()
        checked = 0
        for fraction_u, fraction_v in _INTERIOR_UV_FRACTIONS:
            point = surface.Value(
                u0 + (u1 - u0) * fraction_u, v0 + (v1 - v0) * fraction_v
            )
            vertex = BRepBuilderAPI_MakeVertex(point).Vertex()
            accelerated = BRepExtrema_DistShapeShape(vertex, probe.accel)
            if not accelerated.IsDone():
                return False
            closest, uv = _closest_solution_on_shape(accelerated)
            if not probe._classified_inside(closest, uv):
                continue
            if probe._near_boundary(closest):
                continue
            authority = BRepExtrema_DistShapeShape(vertex, probe.face)
            if not authority.IsDone():
                return False
            if abs(accelerated.Value() - authority.Value()) > 1e-9:
                return False
            checked += 1
            if checked >= 3:
                break
        return checked > 0
    except Exception:  # noqa: BLE001 - acceleration is optional
        return False


def _build_face_classifier(face: Any) -> Any | None:
    """Cached 2D face classifier via ``BRepTopAdaptor_TopolTool``, or ``None``."""
    try:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.BRepTopAdaptor import BRepTopAdaptor_TopolTool

        return BRepTopAdaptor_TopolTool(BRepAdaptor_Surface(face, True))
    except Exception:  # noqa: BLE001 - fall back to BRepClass_FaceClassifier
        return None


def _prepare_face_probes(faces: list[Any]) -> list[_FaceProbe] | None:
    """Build exact-distance probes; ``None`` means use the safe fallback."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRep import BRep_Tool
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepTools import BRepTools
    from OCP.ShapeAnalysis import ShapeAnalysis_Surface
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    probes: list[_FaceProbe] = []
    try:
        for face in faces:
            box = Bnd_Box()
            BRepBndLib.Add_s(face, box, False)
            bounds = (
                box.GetXMin(), box.GetYMin(), box.GetZMin(),
                box.GetXMax(), box.GetYMax(), box.GetZMax(),
            )
            if not all(math.isfinite(value) for value in bounds):
                return None
            kind, params = _surface_analytic(face)

            # PLANE (kind == 1) and unsupported surfaces (kind == 0) never use
            # edge boxes, UV bounds, sub-boxes, or untrimmed/analytic accel.
            if kind in (0, 1):
                probes.append(
                    _FaceProbe(
                        face, bounds, kind, params, [], [],
                        None, None, (0.0, 0.0, 0.0, 0.0), 0.0,
                        cost=0,
                    )
                )
                continue

            edges: list[Any] = []
            explorer = TopExp_Explorer(face, TopAbs_EDGE)
            while explorer.More():
                edges.append(TopoDS.Edge(explorer.Current()))
                explorer.Next()
            n_edges = len(edges)

            # B-splines (kind == 6) never use untrimmed-face acceleration:
            # when the untrimmed global closest point lies outside the trim,
            # a wavy B-spline can still have a closer local minimum inside
            # the trim than any boundary edge, so boundary fallback is not
            # guaranteed identical to the authoritative trimmed-face query.
            use_torus_accel = kind == 4 and n_edges > 0
            use_untrimmed_accel = (
                (n_edges >= _MIN_ACCEL_EDGES and kind in (2, 3))
                or (n_edges >= _MIN_ACCEL_EDGES * 3 and kind == 5)
            )
            need_accel = use_torus_accel or use_untrimmed_accel

            # Non-accelerated analytic faces skip edge bboxes, edge tolerances,
            # and UVBounds_s.
            if not need_accel and kind != 6:
                probes.append(
                    _FaceProbe(
                        face, bounds, kind, params, [], [],
                        None, None, (0.0, 0.0, 0.0, 0.0), 0.0,
                        cost=n_edges,
                    )
                )
                continue

            tolerance = BRep_Tool.Tolerance_s(face)
            max_edge_tol = 0.0
            edge_boxes: list[tuple[float, float, float, float, float, float]] = []
            if kind == 6:
                for edge in edges:
                    edge_tol = BRep_Tool.Tolerance_s(edge)
                    if math.isfinite(edge_tol) and edge_tol > max_edge_tol:
                        max_edge_tol = edge_tol
            sub_boxes = (
                _bspline_sub_boxes(
                    face, pad_mm=max(tolerance, max_edge_tol), clip_box=bounds
                )
                if kind == 6
                else ()
            )

            if not need_accel:
                probes.append(
                    _FaceProbe(
                        face, bounds, kind, params, [], [],
                        None, None, (0.0, 0.0, 0.0, 0.0), tolerance,
                        sub_boxes=sub_boxes,
                        cost=n_edges + 1000,
                    )
                )
                continue

            for edge in edges:
                edge_box = Bnd_Box()
                BRepBndLib.Add_s(edge, edge_box, False)
                eb = (
                    edge_box.GetXMin(), edge_box.GetYMin(), edge_box.GetZMin(),
                    edge_box.GetXMax(), edge_box.GetYMax(), edge_box.GetZMax(),
                )
                if not all(math.isfinite(value) for value in eb):
                    edge_boxes = []
                    break
                edge_boxes.append(eb)

            edge_bvh = (
                _build_bvh([(b, i) for i, b in enumerate(edge_boxes)])
                if edge_boxes
                else None
            )
            uv_bounds = BRepTools.UVBounds_s(face)
            accel = None
            torus_frame = None
            surface_analysis = None
            fclass = None
            u_period = 0.0
            v_period = 0.0

            if edge_bvh is not None and all(math.isfinite(v) for v in uv_bounds):
                if use_torus_accel:
                    candidate_frame = _torus_frame(face)
                    if candidate_frame is not None:
                        fclass_cand = _build_face_classifier(face)
                        probe = _FaceProbe(
                            face, bounds, kind, params, edges, edge_boxes,
                            None, None, uv_bounds, tolerance,
                            edge_bvh=edge_bvh,
                            fclass=fclass_cand,
                            u_period=2.0 * math.pi,
                            v_period=2.0 * math.pi,
                            torus_frame=candidate_frame,
                            cost=n_edges,
                        )
                        if _validate_accel(probe):
                            torus_frame = candidate_frame
                            fclass = fclass_cand
                            u_period = 2.0 * math.pi
                            v_period = 2.0 * math.pi
                elif use_untrimmed_accel:
                    candidate = _build_accel_face(face)
                    if candidate is not None:
                        surface = BRep_Tool.Surface_s(face)
                        surface_analysis_cand = ShapeAnalysis_Surface(surface)
                        u_per = (
                            surface.UPeriod()
                            if surface.IsUPeriodic() and surface.UPeriod() > 0.0
                            else 0.0
                        )
                        v_per = (
                            surface.VPeriod()
                            if surface.IsVPeriodic() and surface.VPeriod() > 0.0
                            else 0.0
                        )
                        fclass_cand = _build_face_classifier(face)
                        probe = _FaceProbe(
                            face, bounds, kind, params, edges, edge_boxes,
                            candidate, surface_analysis_cand, uv_bounds, tolerance,
                            sub_boxes=sub_boxes,
                            edge_bvh=edge_bvh,
                            fclass=fclass_cand,
                            u_period=u_per,
                            v_period=v_per,
                            cost=n_edges,
                        )
                        if _validate_accel(probe):
                            accel = candidate
                            surface_analysis = surface_analysis_cand
                            fclass = fclass_cand
                            u_period = u_per
                            v_period = v_per

            accelerated = accel is not None or torus_frame is not None
            probes.append(
                _FaceProbe(
                    face, bounds, kind, params,
                    edges if accelerated else [],
                    edge_boxes if accelerated else [],
                    accel, surface_analysis, uv_bounds, tolerance,
                    sub_boxes=sub_boxes,
                    edge_bvh=edge_bvh if accelerated else None,
                    fclass=fclass,
                    u_period=u_period,
                    v_period=v_period,
                    torus_frame=torus_frame,
                    cost=n_edges,
                )
            )
        return probes
    except Exception:  # noqa: BLE001 - acceleration is optional
        return None


def _naive_vertex_face_distance(
    unique: list[tuple[tuple[float, float, float], int]],
    faces_compound: Any,
) -> float:
    """Reference loop: one exact compound query per distinct coordinate."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt

    worst = 0.0
    for coord, first_index in unique:
        vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*coord)).Vertex()
        distance = BRepExtrema_DistShapeShape(vertex, faces_compound)
        if not distance.IsDone():
            raise RuntimeError(f"DistShapeShape not done for vertex {first_index}")
        if distance.Value() > worst:
            worst = distance.Value()
    return worst


def _max_vertex_face_distance(
    vertices: list[list[float]],
    faces: list[Any],
    faces_compound: Any,
    *,
    timings: dict[str, float] | None = None,
) -> float:
    """Exact maximum vertex-to-faces distance, accelerated but identical.

    Returns the same value as looping
    ``BRepExtrema_DistShapeShape(vertex, faces_compound)`` over every
    supplied vertex.  Any acceleration setup or per-face failure falls
    back to the compound query, so the result is always authoritative.
    """
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.gp import gp_Pnt

    setup_started = time.perf_counter()
    unique = _dedupe_vertex_coords(vertices)
    probes = _prepare_face_probes(faces)
    if probes is None:
        if timings is not None:
            timings["probe_setup_ms"] = (time.perf_counter() - setup_started) * 1000.0
        dist_started = time.perf_counter()
        result = _naive_vertex_face_distance(unique, faces_compound)
        if timings is not None:
            timings["distance_ms"] = (time.perf_counter() - dist_started) * 1000.0
        return result

    def _aabb_volume(box: tuple[float, float, float, float, float, float]) -> float:
        dx = box[3] - box[0]
        dy = box[4] - box[1]
        dz = box[5] - box[2]
        return dx * dy * dz if dx > 0.0 and dy > 0.0 and dz > 0.0 else 0.0

    bvh_entries: list[
        tuple[tuple[float, float, float, float, float, float], int]
    ] = []
    expanded_sub_boxes: list[bool] = [False] * len(probes)
    for index, probe in enumerate(probes):
        use_sub = False
        if len(probes) > 1 and len(probe.sub_boxes) > 1:
            face_vol = _aabb_volume(probe.box)
            if face_vol > 0.0:
                sub_vol = sum(_aabb_volume(sb) for sb in probe.sub_boxes)
                if sub_vol < face_vol * _BSPLINE_SUBBOX_VOL_RATIO:
                    use_sub = True
        if use_sub:
            expanded_sub_boxes[index] = True
            for sub_box in probe.sub_boxes:
                bvh_entries.append((sub_box, index))
        else:
            bvh_entries.append((probe.box, index))
    use_bvh = len(bvh_entries) > _BVH_MIN_ENTRIES
    bvh = _build_bvh(bvh_entries) if use_bvh else None
    if use_bvh and bvh is None:
        if timings is not None:
            timings["probe_setup_ms"] = (time.perf_counter() - setup_started) * 1000.0
        dist_started = time.perf_counter()
        result = _naive_vertex_face_distance(unique, faces_compound)
        if timings is not None:
            timings["distance_ms"] = (time.perf_counter() - dist_started) * 1000.0
        return result

    worst = 0.0
    if len(unique) * len(probes) <= _WORST_FIRST_BUDGET:
        indexed = list(enumerate(unique))
        indexed.sort(
            key=lambda item: -min(probe.lower_bound(item[1][0]) for probe in probes)
        )
        ordered = [item[1] for item in indexed]
    else:
        ordered = unique

    if timings is not None:
        timings["probe_setup_ms"] = (time.perf_counter() - setup_started) * 1000.0
    dist_started = time.perf_counter()

    def _cost(index: int) -> int:
        return probes[index].cost

    for coord, first_index in ordered:
        try:
            vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*coord)).Vertex()
            if bvh is None:
                lower_bounds = [probe.lower_bound(coord) for probe in probes]
                order = sorted(
                    range(len(probes)),
                    key=lambda index: (lower_bounds[index], probes[index].cost),
                )
                best = math.inf
                for index in order:
                    if lower_bounds[index] >= best:
                        break
                    value = probes[index].face_distance(vertex, coord, best)
                    if value < best:
                        best = value
                        if best <= worst or best == 0.0:
                            break
            else:
                def _item_lb(
                    index: int,
                    entry_box: tuple[float, float, float, float, float, float],
                    _coord: tuple[float, float, float] = coord,
                ) -> float:
                    if expanded_sub_boxes[index]:
                        lb = _point_to_aabb_lower_bound(_coord, entry_box) - _BND_BOX_SAFETY_MM
                        return lb if lb > 0.0 else 0.0
                    return probes[index].lower_bound(_coord)

                def _eval_probe(
                    index: int,
                    current_best: float,
                    _vertex: Any = vertex,
                    _coord: tuple[float, float, float] = coord,
                ) -> float:
                    return probes[index].face_distance(_vertex, _coord, current_best)

                best = _bvh_best_first_distance(
                    bvh,
                    coord,
                    eval_item=_eval_probe,
                    item_lower_bound=_item_lb,
                    item_cost=_cost,
                    stop_at=worst,
                )
            if best == math.inf:
                best = _naive_vertex_face_distance(
                    [(coord, first_index)], faces_compound
                )
        except Exception:  # noqa: BLE001 - exact fallback, never a guess
            best = _naive_vertex_face_distance([(coord, first_index)], faces_compound)
        if best > worst:
            worst = best
    if timings is not None:
        timings["distance_ms"] = (time.perf_counter() - dist_started) * 1000.0
    return worst


# ---------------------------------------------------------------------------
# Rule 3 signed mesh volume (pure Python; worker and parent both use it)
# ---------------------------------------------------------------------------


def _signed_mesh_volume_mm3(
    vertices: list[list[float]], triangles: list[list[int]]
) -> float:
    """Signed mesh volume via the divergence theorem (tetrahedron sum).

    The sign is the winding: positive for an outward-wound closed mesh,
    negative for an inward-wound one.  Never take ``abs()`` here: Rule
    3's positivity gate is what refuses an inverted mesh.
    """
    signed = 0.0
    for triangle in triangles:
        a, b, c = (
            vertices[int(triangle[0])],
            vertices[int(triangle[1])],
            vertices[int(triangle[2])],
        )
        signed += (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
    return signed / 6.0


def _effective_mesh_volume_mm3(
    mesh_volume_mm3: float | None,
    vertices: list[list[float]] | None,
    triangles: list[list[int]] | None,
) -> float | None:
    """Caller-supplied mesh volume, else the signed computed one.

    A supplied value wins unchanged; the divergence-theorem fallback is
    only used when the caller omitted the volume (dyn-119/dyn-123
    contract), and it keeps its sign so an inward mesh cannot pass.
    """
    if mesh_volume_mm3 is not None:
        return mesh_volume_mm3
    if triangles and vertices:
        return _signed_mesh_volume_mm3(vertices, triangles)
    return None


# ---------------------------------------------------------------------------
# OCCT worker branch (stdlib + OCP only; spawned by the parent)
# ---------------------------------------------------------------------------


def _brepcheck_status_name(status: Any) -> str | None:
    """Map one analyzer status (enum member or int) to its enum name.

    Only real ``BRepCheck_*`` members are reported; ``BRepCheck_NoError``
    is not a diagnostic and an unregistered binding value is dropped rather
    than stringified into the status list.
    """
    name = getattr(status, "name", None)
    if not isinstance(name, str):
        if isinstance(status, int):
            try:
                from OCP.BRepCheck import BRepCheck_Status

                name = BRepCheck_Status(status).name
            except Exception:  # noqa: BLE001 - no OCP/unknown value
                return None
        else:
            name = str(status).rsplit(".", 1)[-1]
    if name == "BRepCheck_NoError" or not name.startswith("BRepCheck_"):
        return None
    return name


def _analyzer_status_names(analyzer: Any, shape: Any) -> tuple[list[str], bool]:
    """Read the analyzer's own ``Status()`` lists, if the binding exposes them.

    Returns ``(names, read_ok)``.  ``read_ok`` is false when OCP 8.0.1.1's
    unregistered ``NCollection_List<BRepCheck_Status>`` conversion fires;
    callers then use the measured wire census instead.  The per-subshape
    scan only runs for an invalid shape and stops at the first conversion
    failure.
    """
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer

    def read(result: Any, subshape: Any | None = None) -> list[str] | None:
        try:
            raw = result.Status() if subshape is None else result.StatusOnShape(subshape)
            values = list(raw)
        except Exception:  # noqa: BLE001 - binding limitation
            return None
        names: list[str] = []
        for value in values:
            name = _brepcheck_status_name(value)
            if name is not None:
                names.append(name)
        return names

    try:
        top = analyzer.Result(shape)
    except Exception:  # noqa: BLE001 - binding limitation
        return [], False
    top_names = read(top)
    if top_names is None:
        return [], False

    names = list(top_names)
    for kind in (TopAbs_SHELL, TopAbs_FACE, TopAbs_EDGE):
        explorer = TopExp_Explorer(shape, kind)
        while explorer.More():
            subshape = explorer.Current()
            try:
                if not analyzer.IsValid(subshape):
                    sub_names = read(analyzer.Result(subshape), subshape)
                    if sub_names is None:
                        return sorted(set(names)), True
                    names.extend(sub_names)
            except Exception:  # noqa: BLE001 - one bad subshape is not fatal
                pass
            explorer.Next()
    return sorted(set(names)), True


def _wire_status_names(
    order_bad: bool, self_intersection: bool, small: bool
) -> list[str]:
    """Real ``BRepCheck_Status`` names for the measured wire defects."""
    names: list[str] = []
    if self_intersection:
        names.append("BRepCheck_SelfIntersectingWire")
    if order_bad or small:
        names.append("BRepCheck_InvalidWire")
    return names


def _wire_census(shape: Any) -> tuple[list[dict[str, Any]], int, int, str]:
    """Per-face wire/seam census when the analyzer status list is unreadable.

    Returns ``(bad_wires, bad_wire_count, seam_edges, source)``.  The
    detail list is capped at 30 rows; the count is not.  ``CheckOrder`` and
    ``CheckSmall`` map to ``BRepCheck_InvalidWire`` and
    ``CheckSelfIntersection`` to ``BRepCheck_SelfIntersectingWire``; both
    are real enum members, named from a measured check rather than guessed.
    """
    from OCP.BRep import BRep_Tool
    from OCP.ShapeAnalysis import ShapeAnalysis_Wire
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_WIRE
    from OCP.TopoDS import TopoDS
    from OCP.TopExp import TopExp_Explorer

    bad_wires: list[dict[str, Any]] = []
    bad_wire_count = 0
    seam_edges = 0
    face_index = 0
    face_exp = TopExp_Explorer(shape, TopAbs_FACE)
    try:
        while face_exp.More():
            face = TopoDS.Face(face_exp.Current())
            wire_index = 0
            wire_exp = TopExp_Explorer(face, TopAbs_WIRE)
            while wire_exp.More():
                wire = TopoDS.Wire(wire_exp.Current())
                edge_count = 0
                edge_exp = TopExp_Explorer(wire, TopAbs_EDGE)
                while edge_exp.More():
                    edge = TopoDS.Edge(edge_exp.Current())
                    edge_count += 1
                    if BRep_Tool.IsClosed_s(edge):
                        seam_edges += 1
                    edge_exp.Next()
                try:
                    checker = ShapeAnalysis_Wire(wire, face, 1e-6)
                    order_bad = bool(checker.CheckOrder(True, True))
                    self_intersection = bool(checker.CheckSelfIntersection())
                    small = bool(checker.CheckSmall(1e-6))
                except Exception:  # noqa: BLE001 - binding variability
                    order_bad = self_intersection = small = False
                if order_bad or self_intersection or small:
                    bad_wire_count += 1
                    if len(bad_wires) < 30:
                        wire_statuses = _wire_status_names(
                            order_bad, self_intersection, small
                        )
                        bad_wires.append(
                            {
                                "face": face_index,
                                "wire": wire_index,
                                "edges": edge_count,
                                "order_bad": order_bad,
                                "self_intersection": self_intersection,
                                "small": small,
                                "statuses": wire_statuses,
                            }
                        )
                wire_index += 1
                wire_exp.Next()
            face_index += 1
            face_exp.Next()
    except Exception:  # noqa: BLE001 - keep the partial census
        return bad_wires, bad_wire_count, seam_edges, "unavailable"
    return bad_wires, bad_wire_count, seam_edges, "wire-census"


def _worker_handle(req: dict[str, Any]) -> dict[str, Any]:
    """One validation request inside the worker process."""
    started = time.perf_counter()
    try:
        result = _occt_facts(
            step_path=req["step_path"],
            vertices=req.get("vertices"),
            triangles=req.get("triangles"),
            mesh_volume_mm3=req.get("mesh_volume_mm3"),
        )
    except Exception as exc:  # noqa: BLE001 - reported, never raised across the pipe
        return {"worker_pid": os.getpid(), "error": f"{type(exc).__name__}: {exc}"}
    result["worker_pid"] = os.getpid()
    result["elapsed_ms"] = (time.perf_counter() - started) * 1000.0
    return result


def _occt_facts(
    step_path: str,
    vertices: list[list[float]] | None,
    triangles: list[list[int]] | None,
    mesh_volume_mm3: float | None,
) -> dict[str, Any]:
    from OCP.BRep import BRep_Builder
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.TopAbs import (
        TopAbs_EDGE,
        TopAbs_FACE,
        TopAbs_SHELL,
        TopAbs_SOLID,
        TopAbs_WIRE,
    )
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS, TopoDS_Compound
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    from OCP.STEPControl import STEPControl_Reader

    stage_t0 = time.perf_counter()
    reader = STEPControl_Reader()
    if reader.ReadFile(str(step_path)) != IFSelect_RetDone:
        raise RuntimeError(f"STEPControl_Reader.ReadFile failed on {step_path}")
    if reader.TransferRoots() <= 0:
        raise RuntimeError("TransferRoots transferred no roots")
    shape = reader.OneShape()

    statuses: list[str] = []

    solid_ids: list[Any] = []
    exp = TopExp_Explorer(shape, TopAbs_SOLID)
    while exp.More():
        solid_ids.append(exp.Current())
        exp.Next()
    n_solids = len(solid_ids)
    read_ms = (time.perf_counter() - stage_t0) * 1000.0

    stage_t0 = time.perf_counter()
    analyzer = BRepCheck_Analyzer(shape)
    is_valid = analyzer.IsValid()

    # Exact analyzer status names when the binding can read them; otherwise
    # the measured wire/seam census below supplies the per-part evidence.
    # This is reporting only: ``is_valid`` stays the Rule-2 authority.
    brepcheck_statuses: list[str] = []
    brepcheck_source = "not-run"
    brepcheck_bad_wires = 0
    brepcheck_seam_edges = 0
    brepcheck_wires: list[dict[str, Any]] = []
    if not is_valid:
        analyzer_names, analyzer_read_ok = _analyzer_status_names(analyzer, shape)
        if analyzer_read_ok and analyzer_names:
            brepcheck_statuses = analyzer_names
            brepcheck_source = "analyzer"
            statuses.extend(analyzer_names)
        else:
            (
                brepcheck_wires,
                brepcheck_bad_wires,
                brepcheck_seam_edges,
                brepcheck_source,
            ) = _wire_census(shape)
            for wire in brepcheck_wires:
                statuses.extend(wire["statuses"])

    # Shell-level diagnostics (see module docstring on the binding
    # limitation): these synthesize real BRepCheck_Status names.
    exp = TopExp_Explorer(shape, TopAbs_SHELL)
    while exp.More():
        shell = TopoDS.Shell(exp.Current())
        face_exp = TopExp_Explorer(shell, TopAbs_FACE)
        n_shell_faces = 0
        while face_exp.More():
            n_shell_faces += 1
            face_exp.Next()
        if n_shell_faces == 0:
            statuses.append("BRepCheck_EmptyShell")
        try:
            from OCP.ShapeAnalysis import ShapeAnalysis_Shell

            sa = ShapeAnalysis_Shell()
            # alsofree=False: free edges (open shells) are reported by
            # the free-bound census, not as orientation faults.
            sa.CheckOrientedShells(shell, False, False)
            if sa.HasBadEdges():
                statuses.append("BRepCheck_UnorientableShape")
        except Exception:  # binding variability: analyzer stays the authority
            pass
        exp.Next()
    brepcheck_ms = (time.perf_counter() - stage_t0) * 1000.0

    # Free-bound census: on a valid solid both compounds are empty; an
    # open shell leaves its boundary wires here (open *and* closed
    # loops of free edges both count).
    stage_t0 = time.perf_counter()
    free_edges = 0
    try:
        fb = ShapeAnalysis_FreeBounds(shape, False, False, False)
        for wires_compound in (fb.GetOpenWires(), fb.GetClosedWires()):
            wire_exp = TopExp_Explorer(wires_compound, TopAbs_WIRE)
            while wire_exp.More():
                wire = wire_exp.Current()
                edge_exp = TopExp_Explorer(wire, TopAbs_EDGE)
                n_wire_edges = 0
                while edge_exp.More():
                    n_wire_edges += 1
                    edge_exp.Next()
                free_edges += n_wire_edges
                if n_wire_edges == 1:
                    statuses.append("BRepCheck_FreeEdge")
                wire_exp.Next()
        open_wire_exp = TopExp_Explorer(fb.GetOpenWires(), TopAbs_WIRE)
        if open_wire_exp.More():
            statuses.append("BRepCheck_NotClosed")
    except Exception as exc:
        raise RuntimeError(f"ShapeAnalysis_FreeBounds failed: {exc}") from exc
    free_bounds_ms = (time.perf_counter() - stage_t0) * 1000.0

    # Volumes: total and per-solid (each individual solid must be > 0).
    # When there is a single solid containing all faces of ``shape``, reuse
    # ``volume_mm3`` to avoid integrating the same faces twice.
    stage_t0 = time.perf_counter()
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    volume_mm3 = props.Mass()
    per_solid_volumes: list[float] = []
    if len(solid_ids) == 1:
        shape_faces = 0
        fexp = TopExp_Explorer(shape, TopAbs_FACE)
        while fexp.More():
            shape_faces += 1
            fexp.Next()
        solid_faces = 0
        sfexp = TopExp_Explorer(solid_ids[0], TopAbs_FACE)
        while sfexp.More():
            solid_faces += 1
            sfexp.Next()
        if shape_faces == solid_faces:
            per_solid_volumes.append(volume_mm3)
        else:
            sprops = GProp_GProps()
            BRepGProp.VolumeProperties_s(solid_ids[0], sprops)
            per_solid_volumes.append(sprops.Mass())
    else:
        for solid in solid_ids:
            sprops = GProp_GProps()
            BRepGProp.VolumeProperties_s(solid, sprops)
            per_solid_volumes.append(sprops.Mass())
    volume_ms = (time.perf_counter() - stage_t0) * 1000.0

    if not is_valid and not statuses:
        statuses.append("BRepCheck_CheckFail")

    # Rule 3: distance of EVERY vertex against the faces compound —
    # never the filled solid, whose interior distance is 0.0.
    max_vertex_dist_mm = None
    probe_setup_ms = 0.0
    distance_ms = 0.0
    if vertices:
        faces_compound = TopoDS_Compound()
        builder = BRep_Builder()
        builder.MakeCompound(faces_compound)
        faces: list[Any] = []
        face_exp = TopExp_Explorer(shape, TopAbs_FACE)
        while face_exp.More():
            face = TopoDS.Face(face_exp.Current())
            faces.append(face)
            builder.Add(faces_compound, face)
            face_exp.Next()
        if not faces:
            raise RuntimeError("shape carries no TopAbs_FACE for fidelity distance")
        dist_timings: dict[str, float] = {}
        max_vertex_dist_mm = _max_vertex_face_distance(
            vertices, faces, faces_compound, timings=dist_timings
        )
        probe_setup_ms = dist_timings.get("probe_setup_ms", 0.0)
        distance_ms = dist_timings.get("distance_ms", 0.0)

    # Signed mesh volume from the triangulation (divergence theorem),
    # unless the caller supplied an explicit mesh volume.  The computed
    # sign is preserved: Rule 3 rejects a non-positive mesh volume, so an
    # inward-wound mesh is a refusal, never a pass.
    eff_mesh_volume = _effective_mesh_volume_mm3(
        mesh_volume_mm3, vertices, triangles
    )

    return {
        "n_solids": n_solids,
        "is_valid": is_valid,
        "free_edges": free_edges,
        "volume_mm3": volume_mm3,
        "per_solid_volumes": per_solid_volumes,
        "occt_statuses": tuple(sorted(set(statuses))),
        "brepcheck_statuses": tuple(sorted(set(brepcheck_statuses))),
        "brepcheck_source": brepcheck_source,
        "brepcheck_bad_wires": brepcheck_bad_wires,
        "brepcheck_seam_edges": brepcheck_seam_edges,
        "brepcheck_wires": tuple(brepcheck_wires),
        "max_vertex_dist_mm": max_vertex_dist_mm,
        "mesh_volume_mm3": eff_mesh_volume,
        "read_ms": read_ms,
        "brepcheck_ms": brepcheck_ms,
        "free_bounds_ms": free_bounds_ms,
        "volume_ms": volume_ms,
        "probe_setup_ms": probe_setup_ms,
        "distance_ms": distance_ms,
        "error": None,
    }


def run_worker() -> int:
    """JSON-lines worker loop: one request line in, one response out."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            _emit({"worker_pid": os.getpid(), "error": f"bad request json: {exc}"})
            continue
        if req.get("op") == "ping":
            _emit({"worker_pid": os.getpid(), "pong": True, "error": None})
            continue
        _emit(_worker_handle(req))
    return 0


def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


# ---------------------------------------------------------------------------
# Parent side: persistent worker protocol
# ---------------------------------------------------------------------------


class PersistentOCCTValidator:
    """Keeps one OCCT worker alive across a whole validation batch.

    The worker is spawned as ``<occ-python> -u <this script> --worker``
    and speaks JSON lines (one request -> one response, flushed).  The
    validator restarts it automatically on RSS overrun (checked before
    each request via ``/proc``), per-item timeout or crash, converting
    the failed item into an error response instead of dropping the
    batch.  Requests are strictly sequential (one in flight).
    """

    def __init__(
        self,
        occ_python: str | os.PathLike[str] | None = None,
        max_worker_rss_mb: float = 2048.0,
        timeout_s: float = 60.0,
    ) -> None:
        self.occ_python = _resolve_occ_python(occ_python)
        self.max_worker_rss_mb = max_worker_rss_mb
        self.timeout_s = timeout_s
        self._proc: subprocess.Popen[str] | None = None
        self._stdin_fd: int | None = None
        self._resp_q: queue.Queue[str | None] = queue.Queue()
        self._stderr_tail: deque[str] = deque(maxlen=8)
        self._reader: threading.Thread | None = None
        self._drainer: threading.Thread | None = None
        self._last_failure: str | None = None

    # -- lifecycle ---------------------------------------------------------

    def __enter__(self) -> "PersistentOCCTValidator":
        if self._proc is None:
            self._spawn()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc is not None else None

    def _spawn(self) -> None:
        script = str(Path(__file__).resolve())
        self._proc = subprocess.Popen(
            [str(self.occ_python), "-u", script, "--worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        # Requests go through os.write on the raw fd: the TextIOWrapper
        # buffer would re-raise BrokenPipeError at GC time after a dead
        # worker, and an unflushed wrapper is never our problem.
        self._stdin_fd = self._proc.stdin.fileno()
        self._resp_q = queue.Queue()
        self._stderr_tail.clear()
        self._reader = threading.Thread(
            target=self._pump_stdout, args=(self._proc, self._resp_q), daemon=True
        )
        self._drainer = threading.Thread(
            target=self._pump_stderr, args=(self._proc,), daemon=True
        )
        self._reader.start()
        self._drainer.start()
        # Readiness ping: fail fast on a broken interpreter, never on
        # the first real item (the worker imports OCP lazily, so the
        # ping is answered immediately even before OCP loads).
        pong = self._request({"op": "ping"}, timeout_s=max(30.0, self.timeout_s))
        if pong is None or pong.get("error"):
            detail = "".join(self._stderr_tail).strip()
            raise RuntimeError(f"OCCT worker failed readiness ping: {detail or 'no response'}")

    def _pump_stdout(self, proc: subprocess.Popen[str], out: queue.Queue[str | None]) -> None:
        try:
            for line in proc.stdout:
                out.put(line)
        finally:
            out.put(None)

    def _pump_stderr(self, proc: subprocess.Popen[str]) -> None:
        try:
            for line in proc.stderr:
                self._stderr_tail.append(line)
        except Exception:
            pass

    def close(self) -> None:
        proc, self._proc = self._proc, None
        self._stdin_fd = None
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)

    # -- protocol ----------------------------------------------------------

    def _worker_rss_mb(self) -> float | None:
        if self._proc is None:
            return None
        try:
            with open(f"/proc/{self._proc.pid}/status", encoding="ascii") as fh:
                for line in fh:
                    if line.startswith("VmRSS:"):
                        return float(line.split()[1]) / 1024.0
        except OSError:
            return None  # non-Linux host: RSS policing unavailable
        return None

    def _kill_worker(self) -> None:
        proc = self._proc
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        self._proc = None

    def _request(self, payload: dict[str, Any], timeout_s: float) -> dict[str, Any] | None:
        self._last_failure = None
        if self._proc is None:
            self._spawn()
        assert self._proc is not None and self._stdin_fd is not None
        try:
            os.write(self._stdin_fd, (json.dumps(payload) + "\n").encode("utf-8"))
        except (BrokenPipeError, OSError):
            self._last_failure = "worker_crash"
            self._kill_worker()
            return None
        try:
            line = self._resp_q.get(timeout=timeout_s)
        except queue.Empty:
            if self._proc is not None and self._proc.poll() is not None:
                self._last_failure = "worker_crash"
            else:
                self._last_failure = "worker_timeout"
            return None
        if line is None:
            self._last_failure = "worker_crash"
            return None
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            self._last_failure = "worker_crash"
            return None

    def validate(
        self,
        step_path: str | os.PathLike[str],
        vertices: list[list[float]] | None = None,
        triangles: list[list[int]] | None = None,
        mesh_volume_mm3: float | None = None,
    ) -> dict[str, Any]:
        """One kernel validation; never raises for operational failures.

        Restart-worthy failures (RSS overrun, timeout, crash) are
        absorbed: the item comes back as ``{"error": ...}`` and the
        next call finds a fresh worker.
        """
        if self._proc is not None and self.max_worker_rss_mb > 0:
            rss = self._worker_rss_mb()
            if rss is not None and rss > self.max_worker_rss_mb:
                self._kill_worker()
        request = {
            "op": "validate",
            "step_path": str(step_path),
            "vertices": vertices,
            "triangles": triangles,
            "mesh_volume_mm3": mesh_volume_mm3,
        }
        resp = self._request(request, timeout_s=self.timeout_s)
        if resp is not None:
            return resp
        # Timeout or crash: kill whatever remains and restart so the
        # next item gets a clean worker.
        failure = self._last_failure or "worker_crash"
        exit_code = self._proc.poll() if self._proc is not None else None
        detail = "".join(self._stderr_tail).strip()
        self._kill_worker()
        self._spawn()
        if failure == "worker_timeout":
            return {
                "worker_pid": None,
                "error_kind": "worker_timeout",
                "error": (
                    f"worker_timeout: worker restart after timeout ({self.timeout_s:g}s); "
                    f"stderr tail: {detail or '<none>'}"
                ),
            }
        exit_suffix = f" (exit {exit_code})" if exit_code is not None else ""
        return {
            "worker_pid": None,
            "error_kind": "worker_crash",
            "error": (
                f"worker_crash: worker restart after crash{exit_suffix}; "
                f"stderr tail: {detail or '<none>'}"
            ),
        }


def _resolve_occ_python(explicit: str | os.PathLike[str] | None) -> Path:
    if explicit is not None:
        path = Path(explicit).expanduser()
    else:
        env = os.environ.get("CATPART_OCC_PYTHON")
        path = Path(env).expanduser() if env else DEFAULT_OCC_PYTHON
    if not path.is_file():
        raise RuntimeError(
            f"OCCT venv python not found at {path}; create it with "
            "`uv venv -p 3.12 ~/.local/share/catpart-occ && uv pip install "
            "--python ~/.local/share/catpart-occ/bin/python cadquery-ocp` "
            "or pass --occ-python / CATPART_OCC_PYTHON"
        )
    return path


# ---------------------------------------------------------------------------
# Parent side: full metric orchestration
# ---------------------------------------------------------------------------


def _brepcheck_diagnostics(resp: dict[str, Any]) -> dict[str, Any]:
    """Normalize the worker's reporting-only diagnostics for JSON output."""
    statuses: list[str] = []
    for status in resp.get("brepcheck_statuses") or ():
        name = _brepcheck_status_name(status)
        if name is not None:
            statuses.append(name)
    wires: list[dict[str, Any]] = []
    for wire in resp.get("brepcheck_wires") or ():
        if isinstance(wire, dict):
            wires.append(
                {
                    "face": int(wire.get("face") or 0),
                    "wire": int(wire.get("wire") or 0),
                    "edges": int(wire.get("edges") or 0),
                    "order_bad": bool(wire.get("order_bad")),
                    "self_intersection": bool(wire.get("self_intersection")),
                    "small": bool(wire.get("small")),
                    "statuses": [
                        name
                        for status in wire.get("statuses") or ()
                        if (name := _brepcheck_status_name(status)) is not None
                    ],
                }
            )
    per_solid: list[float] = []
    for value in resp.get("per_solid_volumes") or ():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            per_solid.append(number)
    return {
        "brepcheck_statuses": tuple(sorted(set(statuses))),
        "brepcheck_source": str(resp.get("brepcheck_source") or ""),
        "brepcheck_bad_wires": int(resp.get("brepcheck_bad_wires") or 0),
        "brepcheck_seam_edges": int(resp.get("brepcheck_seam_edges") or 0),
        "brepcheck_wires": tuple(wires),
        "per_solid_volumes": tuple(per_solid),
    }


def _brepcheck_refusal_suffix(resp: dict[str, Any]) -> str:
    """One compact measurement suffix, or empty when the worker is old."""
    source = str(resp.get("brepcheck_source") or "")
    if source == "wire-census":
        return (
            f" brepcheck=wire-census:bad_wires="
            f"{int(resp.get('brepcheck_bad_wires') or 0)},seam_edges="
            f"{int(resp.get('brepcheck_seam_edges') or 0)}"
        )
    if source in {"analyzer", "unavailable"}:
        return f" brepcheck={source}"
    return ""


def validate_exact_step(
    validator: PersistentOCCTValidator | None,
    step_path: str | os.PathLike[str],
    vertices: list[list[float]] | None = None,
    triangles: list[list[int]] | None = None,
    mesh_volume_mm3: float | None = None,
    expected_solids: int | None = None,
    chord_tol: float = 1e-4,
    allow_missing_rule3: bool = False,
    diagnostics: dict[str, Any] | None = None,
) -> SolidValidation:
    """Run the pre-registered metric (plan §1) on one STEP file.

    ``validator=None`` short-circuits rules 2/3 with a refusal so the
    lexical rule stays testable without the OCCT venv.

    ``diagnostics`` is an optional out-parameter for the runner: it
    receives the worker's reporting-only BRepCheck names and wire/seam
    counts.  It never changes a rule verdict.

    Rule 3 is fail-closed: a passing rule 2 is not enough.  By default
    the worker must report a complete fidelity comparison (a finite,
    positive mesh volume and the solid volume, plus max vertex distance
    when vertices were supplied).  ``allow_missing_rule3=True`` is the
    explicit legacy escape hatch for export-only callers that have no
    mesh at all; it only skips the checks whose inputs are absent.
    """
    from catpart.brep.exact_types import SolidValidation

    started = time.perf_counter()

    def build(**kwargs: Any) -> SolidValidation:
        kwargs.setdefault("n_solids", 0)
        kwargs.setdefault("n_faces", 0)
        kwargs.setdefault("by_surface", {})
        kwargs.setdefault("by_provenance", {})
        kwargs.setdefault("is_valid", False)
        kwargs.setdefault("free_edges", 0)
        kwargs.setdefault("volume_mm3", None)
        kwargs.setdefault("mesh_volume_mm3", None)
        kwargs.setdefault("rel_volume_err", None)
        kwargs.setdefault("max_vertex_dist_mm", None)
        kwargs.setdefault("volume_tol_rel", None)
        return SolidValidation(
            ok=bool(kwargs.get("rule1_ok") and kwargs.get("rule2_ok") and kwargs.get("rule3_ok")
                    and not kwargs.get("refusal")),
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            **kwargs,
        )

    try:
        text = Path(step_path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return build(
            rule1_ok=False, rule2_ok=False, rule3_ok=False,
            refusal=f"read failed: {exc}",
        )

    rule1 = analyze_rule1(text)
    if not rule1.ok:
        return build(
            rule1_ok=False, rule2_ok=False, rule3_ok=False,
            n_faces=rule1.n_faces, by_surface=rule1.by_surface,
            by_provenance=rule1.by_provenance, refusal=rule1.refusal,
        )

    if validator is None:
        return build(
            rule1_ok=True, rule2_ok=False, rule3_ok=False,
            n_faces=rule1.n_faces, by_surface=rule1.by_surface,
            by_provenance=rule1.by_provenance,
            refusal="rule2/3 skipped: no OCCT validator configured",
        )

    resp = validator.validate(
        step_path,
        vertices=vertices,
        triangles=triangles,
        mesh_volume_mm3=mesh_volume_mm3,
    )
    if resp.get("error"):
        return build(
            rule1_ok=True, rule2_ok=False, rule3_ok=False,
            n_faces=rule1.n_faces, by_surface=rule1.by_surface,
            by_provenance=rule1.by_provenance,
            refusal=f"worker: {resp['error']}",
        )

    specifics = _brepcheck_diagnostics(resp)
    if diagnostics is not None:
        diagnostics.update(specifics)
    refusal_suffix = _brepcheck_refusal_suffix(resp)

    n_solids = int(resp.get("n_solids") or 0)
    is_valid = bool(resp.get("is_valid"))
    free_edges = int(resp.get("free_edges") or 0)
    volume_mm3 = resp.get("volume_mm3")
    per_solid = resp.get("per_solid_volumes") or []
    statuses = tuple(resp.get("occt_statuses") or ())

    rule2_ok = (
        n_solids >= 1
        and (expected_solids is None or n_solids == expected_solids)
        and is_valid
        and free_edges == 0
        and volume_mm3 is not None
        and volume_mm3 > 0
        and all(v > 0 for v in per_solid)
    )

    # Rule 3 thresholds: exact planar tolerance for all-planar solids,
    # declared chord tolerance when any curved surface is present.
    all_planar = set(rule1.by_surface) <= {"PLANE"}
    volume_tol = PLANE_VOLUME_TOL_REL if all_planar else chord_tol
    mesh_volume = resp.get("mesh_volume_mm3")
    max_dist = resp.get("max_vertex_dist_mm")

    # Rule 3 is fail-closed.  The legacy export-only caller opts in with
    # ``allow_missing_rule3=True``; even then, a supplied input makes the
    # matching comparison mandatory (vertices -> distance, triangles or
    # mesh volume -> volume), so a zero/negative/NaN volume can never pass.
    require_volume = (
        not allow_missing_rule3
        or mesh_volume_mm3 is not None
        or triangles is not None
    )
    vol_ok = True
    rel_volume_err = None
    if require_volume:
        if (
            mesh_volume is None
            or not math.isfinite(mesh_volume)
            or mesh_volume <= 0.0
            or volume_mm3 is None
            or not math.isfinite(volume_mm3)
        ):
            vol_ok = False
        else:
            rel_volume_err = abs(volume_mm3 - mesh_volume) / mesh_volume
            vol_ok = rel_volume_err <= volume_tol

    dist_ok = True
    if not allow_missing_rule3 or vertices is not None:
        dist_ok = bool(vertices) and (
            max_dist is not None
            and math.isfinite(max_dist)
            and max_dist <= MAX_VERTEX_DIST_MM
        )
    rule3_ok = dist_ok and vol_ok

    refusal = None
    if not rule2_ok:
        refusal = (
            f"rule2: solids={n_solids} valid={is_valid} free_edges={free_edges} "
            f"volume={volume_mm3} statuses={list(statuses)}{refusal_suffix}"
        )
    elif not rule3_ok:
        refusal = (
            f"rule3: max_vertex_dist_mm={max_dist} rel_volume_err={rel_volume_err} "
            f"(tol volume={volume_tol}, dist={MAX_VERTEX_DIST_MM})"
        )

    return build(
        rule1_ok=True,
        rule2_ok=rule2_ok,
        rule3_ok=rule3_ok,
        n_solids=n_solids,
        n_faces=rule1.n_faces,
        by_surface=rule1.by_surface,
        by_provenance=rule1.by_provenance,
        is_valid=is_valid,
        free_edges=free_edges,
        volume_mm3=volume_mm3,
        mesh_volume_mm3=mesh_volume,
        rel_volume_err=rel_volume_err,
        max_vertex_dist_mm=max_dist,
        # The tolerance the metric actually applied (planar 1e-6, otherwise
        # the declared chord tolerance).  Persisted for audit; None when
        # Rule 3 did not run.
        volume_tol_rel=volume_tol if require_volume else None,
        occt_statuses=statuses,
        refusal=refusal,
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _load_vertices_json(path: str) -> tuple[list[list[float]], list[list[int]], float | None]:
    """Vertices JSON: a bare vertex list or a dict with the full spec."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data, [], None
    if isinstance(data, dict):
        return (
            data.get("vertices") or [],
            data.get("triangles") or [],
            data.get("mesh_volume_mm3"),
        )
    raise ValueError(f"vertices JSON must be a list or dict, got {type(data).__name__}")


def _run_single(args: argparse.Namespace) -> int:
    vertices: list[list[float]] | None = None
    triangles: list[list[int]] | None = None
    mesh_volume_mm3: float | None = None
    if args.vertices_json:
        vertices, triangles, mesh_volume_mm3 = _load_vertices_json(args.vertices_json)

    validator: PersistentOCCTValidator | None = None
    if not args.no_occt:
        validator = PersistentOCCTValidator(
            occ_python=args.occ_python,
            max_worker_rss_mb=args.max_worker_rss_mb,
            timeout_s=args.timeout_s,
        )
    try:
        result = validate_exact_step(
            validator,
            args.step,
            vertices=vertices,
            triangles=triangles,
            mesh_volume_mm3=mesh_volume_mm3,
            chord_tol=args.chord_tol,
        )
    finally:
        if validator is not None:
            validator.close()

    if args.json:
        print(json.dumps(result.to_dict()))
    else:
        print(f"step: {args.step}")
        print(f"ok: {result.ok} (rule1={result.rule1_ok} rule2={result.rule2_ok} "
              f"rule3={result.rule3_ok})")
        print(f"faces: {result.n_faces}  by_surface: {result.by_surface}")
        print(f"solids: {result.n_solids}  valid: {result.is_valid}  "
              f"free_edges: {result.free_edges}")
        print(f"volume_mm3: {result.volume_mm3}  mesh: {result.mesh_volume_mm3}  "
              f"rel_err: {result.rel_volume_err}")
        print(f"max_vertex_dist_mm: {result.max_vertex_dist_mm}")
        print(f"statuses: {list(result.occt_statuses)}")
        if result.refusal:
            print(f"refusal: {result.refusal}")
    return 0 if result.ok else 1


def _run_batch(args: argparse.Namespace) -> int:
    with PersistentOCCTValidator(
        occ_python=args.occ_python,
        max_worker_rss_mb=args.max_worker_rss_mb,
        timeout_s=args.timeout_s,
    ) as validator:
        n_ok = 0
        n_total = 0
        out_path = Path(args.out_jsonl)
        with Path(args.batch_jsonl).open(encoding="utf-8") as fin, \
                out_path.open("w", encoding="utf-8") as fout:
            for line_no, line in enumerate(fin):
                line = line.strip()
                if not line:
                    continue
                item = json.loads(line)
                n_total += 1
                try:
                    result = validate_exact_step(
                        validator,
                        item["step"],
                        vertices=item.get("vertices"),
                        triangles=item.get("triangles"),
                        mesh_volume_mm3=item.get("mesh_volume_mm3"),
                        expected_solids=item.get("expected_solids"),
                        chord_tol=float(item.get("chord_tol", args.chord_tol)),
                    ).to_dict()
                except Exception as exc:  # noqa: BLE001 - batch must survive any item
                    result = {
                        "ok": False,
                        "rule1_ok": False,
                        "rule2_ok": False,
                        "rule3_ok": False,
                        "n_solids": 0,
                        "n_faces": 0,
                        "by_surface": {},
                        "by_provenance": {},
                        "is_valid": False,
                        "free_edges": 0,
                        "volume_mm3": None,
                        "mesh_volume_mm3": None,
                        "rel_volume_err": None,
                        "max_vertex_dist_mm": None,
                        "occt_statuses": [],
                        "refusal": f"batch item crashed: {type(exc).__name__}: {exc}",
                        "elapsed_ms": 0.0,
                    }
                result["id"] = item.get("id", line_no)
                fout.write(json.dumps(result) + "\n")
                fout.flush()
                n_ok += bool(result.get("ok"))
                print(f"[{n_total}] id={result['id']} ok={result['ok']} "
                      f"{result.get('refusal') or ''}", file=sys.stderr)
    print(f"batch done: {n_ok}/{n_total} exact")
    return 0


def _selftest_step() -> str:
    """Lexically exact (geometrically bogus) mini-cube for rule 1."""
    header = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('selftest'),'2;1');
FILE_NAME('selftest','2026-12-06T00:00:00',('catpart'),('catpart'),
  'exact_step_validate','exact_step_validate','');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));
ENDSEC;
DATA;
"""
    entities = [
        "#1 = ADVANCED_FACE('face[0] decoded rms=0 max=0',(#10),#20,.T.);",
        "#2 = ADVANCED_FACE('face[1] decoded rms=0 max=0',(#10),#21,.T.);",
        "#3 = ADVANCED_FACE('face[2] fitted rms=0.001 max=0.002',(#10),#20,.T.);",
        "#4 = ADVANCED_FACE('face[3] decoded rms=0 max=0',(#10),#21,.T.);",
        "#5 = ADVANCED_FACE('face[4] decoded rms=0 max=0',(#10),#20,.T.);",
        "#6 = ADVANCED_FACE('face[5] decoded rms=0 max=0',(#10),#21,.T.);",
        "#10 = FACE_OUTER_BOUND('',#30,.T.);",
        "#20 = PLANE('',#40);",
        "#21 = CYLINDRICAL_SURFACE('',#40,5.);",
        "#30 = EDGE_LOOP('',(#31,#32));",
        "#31 = ORIENTED_EDGE('',*,*,#33,.T.);",
        "#32 = ORIENTED_EDGE('',*,*,#33,.F.);",
        "#33 = EDGE_CURVE('',#34,#34,#35,.T.);",
        "#34 = VERTEX_POINT('',#36);",
        "#35 = CIRCLE('',#40,3.);",
        "#36 = CARTESIAN_POINT('',(0.,0.,0.));",
        "#40 = AXIS2_PLACEMENT_3D('',#36,#37,#38);",
        "#37 = DIRECTION('',(0.,0.,1.));",
        "#38 = DIRECTION('',(1.,0.,0.));",
        # A complex entity: decoded B-spline + rational counterpart.
        "#50 = ( B_SPLINE_SURFACE_WITH_KNOTS('',2,((1.,2.,3.),(4.,5.,6.)),"
        "UNSPECIFIED.,.F.,.F.,2) RATIONAL_B_SPLINE_SURFACE(((1.,1.,1.)),((1.,1.,1.)),"
        "((1.,1.,1.)),(1.,1.,1.)) );",
        "#51 = ADVANCED_FACE('face[6] decoded rms=0 max=0',(#10),#50,.T.);",
        # Multi-line record across a line break, string containing ';'.
        "#52 = ADVANCED_FACE('face[7] decoded rms=0.5 max=0.25',(#10),#53,.F.);\n"
        "#53 = PLANE('',#40);",
    ]
    footer = "\nENDSEC;\nEND-ISO-10303-21;\n"
    return header + "\n".join(entities) + footer


def _run_selftest() -> int:
    failures: list[str] = []

    outcome = analyze_rule1(_selftest_step())
    expected_surface = {
        "PLANE": 4,  # faces 0, 2, 4 and the multi-line #52 -> PLANE #53
        "CYLINDRICAL_SURFACE": 3,  # faces 1, 3, 5
        "B_SPLINE_SURFACE_WITH_KNOTS": 1,  # face 6 via complex entity #50
    }
    if outcome.n_faces != 8:
        failures.append(f"n_faces: got {outcome.n_faces}, want 8")
    if outcome.by_surface != expected_surface:
        failures.append(f"by_surface: got {outcome.by_surface}, want {expected_surface}")
    if outcome.by_provenance != {"decoded": 7, "fitted": 1}:
        failures.append(f"by_provenance: got {outcome.by_provenance}")
    if not outcome.ok or outcome.refusal:
        failures.append(f"unexpected refusal: {outcome.refusal}")

    facet_text = _selftest_step().replace(
        "face[0] decoded rms=0 max=0", "face[0] derived_from facet rms=0 max=0"
    )
    facet = analyze_rule1(facet_text)
    if facet.ok or "facet" not in (facet.refusal or ""):
        failures.append(f"facet refusal missing: ok={facet.ok} refusal={facet.refusal}")

    bad_name = analyze_rule1(
        _selftest_step().replace("face[1] decoded rms=0 max=0", "walrus")
    )
    if bad_name.ok or "does not match" not in (bad_name.refusal or ""):
        failures.append(f"bad-name refusal missing: {bad_name.refusal}")

    if failures:
        for failure in failures:
            print(f"selftest FAIL: {failure}", file=sys.stderr)
        return 1
    print("selftest OK: rule1 counts, facet refusal, name-pattern refusal, "
          "complex entity, multi-line record")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Independent OCCT validator for exact STEP solids "
        "(pre-registered metric, plan 2026-12-06 §1)"
    )
    ap.add_argument("--step", help="single mode: STEP file to validate")
    ap.add_argument("--vertices-json", help="mesh fidelity input: bare vertex list "
                    "or {'vertices', 'triangles', 'mesh_volume_mm3'}")
    ap.add_argument("--chord-tol", type=float, default=1e-4,
                    help="relative volume tolerance for curved-face solids (default 1e-4)")
    ap.add_argument("--occ-python", help="OCCT venv interpreter (default: "
                    "$CATPART_OCC_PYTHON or ~/.local/share/catpart-occ/bin/python)")
    ap.add_argument("--json", action="store_true", help="single mode: emit SolidValidation JSON")
    ap.add_argument("--batch-jsonl", help="batch mode: input items JSONL")
    ap.add_argument("--out-jsonl", help="batch mode: results JSONL")
    ap.add_argument("--worker", action="store_true",
                    help="run as the persistent OCCT worker (spawned by the parent)")
    ap.add_argument("--selftest", action="store_true",
                    help="stdlib-only lexical self-test, no OCCT required")
    ap.add_argument("--max-worker-rss-mb", type=float, default=2048.0,
                    help="restart the worker when its RSS exceeds this (default 2048)")
    ap.add_argument("--timeout-s", type=float, default=60.0,
                    help="per-item worker timeout in seconds (default 60)")
    ap.add_argument("--no-occt", action="store_true",
                    help="single mode: rules 2/3 refused; lexical rule only")
    args = ap.parse_args(argv)

    if args.worker:
        return run_worker()
    if args.selftest:
        return _run_selftest()
    if args.batch_jsonl or args.out_jsonl:
        if not (args.batch_jsonl and args.out_jsonl):
            ap.error("--batch-jsonl and --out-jsonl go together")
        return _run_batch(args)
    if args.step:
        return _run_single(args)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
