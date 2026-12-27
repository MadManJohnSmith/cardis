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


def _strip_comments(text: str) -> str:
    """Remove ``/* ... */`` comments while preserving string literals.

    STEP strings escape a quote as ``''`` and a backslash as ``\\``,
    so the scanner must honor both to know where a literal ends.
    """
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "/" and text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        if ch == "'":
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "'":
                    if text.startswith("''", j):
                        j += 2
                        continue
                    break
                j += 1
            out.append(text[i:min(j + 1, n)])
            i = j + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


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
    n = len(cleaned)
    i = 0
    in_string = False
    while i < n:
        ch = cleaned[i]
        if in_string:
            if ch == "\\":
                i += 2
                continue
            if ch == "'":
                if cleaned.startswith("''", i):
                    i += 2
                    continue
                in_string = False
            i += 1
            continue
        if ch == "'":
            in_string = True
        elif ch == ";":
            seg = cleaned[start:i]
            m = re.match(r"\s*#(\d+)\s*=\s*(.*?)\s*\Z", seg, re.S)
            if m:
                rec_id = int(m.group(1))
                body = m.group(2)
                records[rec_id] = _StepRecord(names=_entity_names(body), body=body)
            start = i + 1
        i += 1
    return records


def _entity_names(body: str) -> tuple[str, ...]:
    """Entity name(s) of a record body: simple ``NAME(...)`` or complex."""
    stripped = body.lstrip()
    if stripped.startswith("("):
        names: list[str] = []

        def visit_complex(depth: int, token: str, i: int, j: int) -> None:
            nxt = body[j:j + 2].lstrip()
            if depth == 1 and token[0].isalpha() and nxt.startswith("("):
                names.append(token)

        _string_aware_scan(stripped, visit_complex)
        return tuple(names)
    m = re.match(r"^\s*([A-Za-z_][A-Za-z_0-9]*)\s*\(", body)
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

#: Only analytic curved faces with at least this many trim edges get the
#: untrimmed-face fast path (gated by :func:`_validate_accel`).
_MIN_ACCEL_EDGES = 2

#: B-spline UV grid bounds for conservative sub-patch AABB partitioning.
_BSPLINE_MIN_GRID = 4
_BSPLINE_MAX_GRID = 8

#: Maximum probes per leaf in the face AABB BVH.
_BVH_LEAF_SIZE = 4

#: Number of evenly spaced vertices evaluated first so ``worst`` rises
#: near the global maximum before scanning the remaining vertices.
_WARMUP_VERTEX_COUNT = 32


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
    ``3`` sphere, ``4`` torus, ``5`` cone (``0`` means "no closed form").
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
    if kind == 5:  # cone: apex + unit axis + cos(semi_angle), sin(semi_angle)
        ax, ay, az, dx, dy, dz, cos_theta, sin_theta = params
        vx, vy, vz = x - ax, y - ay, z - az
        axial = vx * dx + vy * dy + vz * dz
        radial2 = vx * vx + vy * vy + vz * vz - axial * axial
        radial = math.sqrt(radial2) if radial2 > 0.0 else 0.0
        return abs(radial * cos_theta - abs(axial) * sin_theta)
    return 0.0


def _surface_analytic(face: Any) -> tuple[int, tuple[float, ...]]:
    """Closed-form parameters for the face's underlying primitive."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import (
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
        semi_angle = abs(cone.SemiAngle())
        if 0.0 < semi_angle < math.pi * 0.5:
            apex = cone.Apex()
            direction = cone.Axis().Direction()
            cone_params = (
                apex.X(), apex.Y(), apex.Z(),
                direction.X(), direction.Y(), direction.Z(),
                math.cos(semi_angle), math.sin(semi_angle),
            )
            if all(math.isfinite(value) for value in cone_params):
                return (5, cone_params)
    return (0, ())


def _closest_point_on_shape(dist: Any) -> Any:
    """Point at the minimum solution of a completed ``DistShapeShape``."""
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
    return dist.PointOnShape2(best_index)


def _into_range(value: float, first: float, last: float, period: float) -> float:
    """The turn of a periodic parameter that is in ``[first, last]``, or nearest to it."""
    value = first + (value - first) % period
    if value - last > first - (value - period):
        value -= period
    return value


class _FaceProbe:
    """Per-face bounds plus optional exact untrimmed/B-spline accelerator."""

    __slots__ = (
        "face", "box", "kind", "params", "cost", "edges", "edge_boxes",
        "accel", "surface_analysis", "uv_bounds", "tolerance",
        "bspline_patches",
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
        bspline_patches: tuple[
            tuple[float, float, float, float, tuple[float, float, float, float, float, float]],
            ...,
        ] = (),
    ) -> None:
        self.face = face
        self.box = box
        self.kind = kind
        self.params = params
        self.cost = len(edges)
        self.edges = edges
        self.edge_boxes = edge_boxes
        self.accel = accel
        self.surface_analysis = surface_analysis
        self.uv_bounds = uv_bounds
        self.tolerance = tolerance
        self.bspline_patches = bspline_patches

    def lower_bound(self, point: tuple[float, float, float]) -> float:
        lower = _point_to_aabb_lower_bound(point, self.box) - _BND_BOX_SAFETY_MM
        if self.kind:
            analytic = _surface_lower_bound(self.kind, self.params, point) - 1e-9
            if analytic > lower:
                lower = analytic
        elif self.bspline_patches:
            sub_min = math.inf
            for _ua, _ub, _va, _vb, sub_box in self.bspline_patches:
                d = _point_to_aabb_lower_bound(point, sub_box)
                if d < sub_min:
                    sub_min = d
                    if sub_min == 0.0:
                        break
            sub_lower = sub_min - _BND_BOX_SAFETY_MM
            if sub_lower > lower:
                lower = sub_lower
        return lower if lower > 0.0 else 0.0

    def _classified_inside_uv(self, u: float, v: float) -> bool:
        from OCP.BRepClass import BRepClass_FaceClassifier
        from OCP.gp import gp_Pnt2d
        from OCP.TopAbs import TopAbs_IN

        surface = self.surface_analysis.Surface()
        u0, u1, v0, v1 = self.uv_bounds
        if surface.IsUPeriodic() and surface.UPeriod() > 0.0:
            u = _into_range(u, u0, u1, surface.UPeriod())
        if surface.IsVPeriodic() and surface.VPeriod() > 0.0:
            v = _into_range(v, v0, v1, surface.VPeriod())
        classifier = BRepClass_FaceClassifier(
            self.face, gp_Pnt2d(u, v), self.tolerance, True
        )
        return classifier.State() == TopAbs_IN

    def _classified_inside(self, point: Any) -> bool:
        uv = self.surface_analysis.ValueOfUV(point, self.tolerance)
        return self._classified_inside_uv(uv.X(), uv.Y())

    def _near_boundary(self, point: Any) -> bool:
        """True when ``point`` is on/within the ambiguity band of the trim."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.gp import gp_Pnt

        coord = (point.X(), point.Y(), point.Z())
        vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*coord)).Vertex()
        for edge, box in zip(self.edges, self.edge_boxes):
            if _point_to_aabb_lower_bound(coord, box) > _ACCEL_AMBIG_MM:
                continue
            try:
                distance = BRepExtrema_DistShapeShape(vertex, edge)
            except Exception:  # pragma: no cover - defensive, binding/GEOM edge
                return True
            if distance.IsDone() and distance.Value() <= _ACCEL_AMBIG_MM:
                return True
        return False

    def _boundary_distance(self, vertex: Any, point, best: float) -> float:
        """Exact distance to the face boundary (its trim edges)."""
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape

        candidates: list[tuple[float, Any]] = []
        for edge, box in zip(self.edges, self.edge_boxes):
            lower = _point_to_aabb_lower_bound(point, box)
            if lower < best:
                candidates.append((lower, edge))
        candidates.sort(key=lambda item: item[0])
        result = best
        for lower, edge in candidates:
            if lower >= result:
                break
            distance = BRepExtrema_DistShapeShape(vertex, edge)
            if distance.IsDone() and distance.Value() < result:
                result = distance.Value()
        return result

    def _authoritative(self, vertex: Any) -> float:
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape

        distance = BRepExtrema_DistShapeShape(vertex, self.face)
        if not distance.IsDone():
            raise RuntimeError("DistShapeShape not done")
        return distance.Value()

    def _bspline_project(
        self,
        point: tuple[float, float, float],
        u_init: float,
        v_init: float,
    ) -> tuple[float, float, Any, float] | None:
        """Project ``point`` onto the B-spline surface from a UV seed."""
        from OCP.gp import gp_Pnt, gp_Pnt2d

        if self.surface_analysis is None:
            return None
        surface = self.surface_analysis.Surface()
        pnt = gp_Pnt(*point)
        uv = self.surface_analysis.NextValueOfUV(
            gp_Pnt2d(u_init, v_init), pnt, self.tolerance
        )
        u, v = uv.X(), uv.Y()
        if not (math.isfinite(u) and math.isfinite(v)):
            return None
        u0, u1, v0, v1 = self.uv_bounds
        if surface.IsUPeriodic() and surface.UPeriod() > 0.0:
            u = _into_range(u, u0, u1, surface.UPeriod())
        if surface.IsVPeriodic() and surface.VPeriod() > 0.0:
            v = _into_range(v, v0, v1, surface.VPeriod())
        tol_uv = max(self.tolerance, 1e-7)
        if u < u0 - tol_uv or u > u1 + tol_uv or v < v0 - tol_uv or v > v1 + tol_uv:
            return None
        u = min(max(u, u0), u1)
        v = min(max(v, v0), v1)
        closest = surface.Value(u, v)
        dist = math.dist(point, (closest.X(), closest.Y(), closest.Z()))
        if not math.isfinite(dist):
            return None
        return (u, v, closest, dist)

    def _near_periodic_seam(self, u: float, v: float) -> bool:
        surface = self.surface_analysis.Surface()
        u0, u1, v0, v1 = self.uv_bounds
        if surface.IsUPeriodic() and min(abs(u - u0), abs(u - u1)) <= _ACCEL_AMBIG_MM:
            return True
        if surface.IsVPeriodic() and min(abs(v - v0), abs(v - v1)) <= _ACCEL_AMBIG_MM:
            return True
        return False

    def _bspline_face_distance(
        self,
        vertex: Any,
        point: tuple[float, float, float],
        best: float,
        stop_at: float,
    ) -> float:
        """Exact B-spline face distance using sub-patch AABBs + projection.

        Any verified point on the trimmed face (strictly interior via
        ``BRepClass_FaceClassifier`` and away from trim/seam, or on a trim
        edge) gives an exact upper bound ``true_dist <= d``.  When
        ``d <= stop_at`` or ``d <= 1e-10`` that bound is exact for Rule 3;
        otherwise we fall back to authoritative ``BRepExtrema_DistShapeShape``
        so no distance is ever approximated.
        """
        candidates: list[tuple[float, float, float, float, float]] = []
        for ua, ub, va, vb, sub_box in self.bspline_patches:
            sub_lb = _point_to_aabb_lower_bound(point, sub_box) - _BND_BOX_SAFETY_MM
            if sub_lb < best:
                candidates.append((sub_lb if sub_lb > 0.0 else 0.0, ua, ub, va, vb))
        if not candidates:
            return best
        candidates.sort(key=lambda item: item[0])
        threshold = stop_at if stop_at > 1e-10 else 1e-10

        # Try seeded projection on the nearest candidate sub-patch(es).
        for sub_lb, ua, ub, va, vb in candidates[:2]:
            if sub_lb > threshold:
                break
            projected = self._bspline_project(point, 0.5 * (ua + ub), 0.5 * (va + vb))
            if projected is None:
                continue
            u, v, closest, dist = projected
            if dist <= threshold and not self._near_periodic_seam(u, v):
                if self._classified_inside_uv(u, v) and not self._near_boundary(closest):
                    return dist

        # Trim edges are subsets of the face: any edge distance <= threshold
        # proves dist(vertex, face) <= threshold without running global extrema.
        if self.edges and candidates[0][0] <= threshold:
            edge_cap = min(best, threshold + 1e-12)
            boundary = self._boundary_distance(vertex, point, edge_cap)
            if boundary <= threshold:
                return boundary

        return self._authoritative(vertex)

    def face_distance(
        self, vertex: Any, point, best: float, stop_at: float = 0.0
    ) -> float:
        """Exact distance from ``vertex`` to this face, or ``best`` if pruned."""
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape

        if self.bspline_patches and self.surface_analysis is not None:
            return self._bspline_face_distance(vertex, point, best, stop_at)
        if self.accel is not None:
            accelerant = BRepExtrema_DistShapeShape(vertex, self.accel)
            if not accelerant.IsDone():
                return self._authoritative(vertex)
            accelerated = accelerant.Value()
            if accelerated >= best:
                return best
            closest = _closest_point_on_shape(accelerant)
            if self._classified_inside(closest):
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


def _validate_accel(probe: _FaceProbe) -> bool:
    """Empirically pin the fast path to the authoritative face query.

    Coverage: the untrimmed face must contain the original trim
    boundary.  Numerical: the composed exact value (untrimmed distance
    for an interior closest point, trim-edge minimum otherwise) must
    equal ``BRepExtrema_DistShapeShape(vertex, face)`` on sampled
    boundary/interior points.  Any disagreement disables the fast path
    for this face, never changes the authoritative result.
    """
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    if probe.accel is None or not probe.edges:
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
        for sample in samples:
            cover = BRepExtrema_DistShapeShape(sample, probe.accel)
            if not cover.IsDone() or cover.Value() > _ACCEL_COVER_TOL_MM:
                return False
        # Boundary samples exercise the trim-edge branch against the
        # authoritative face query.
        from OCP.BRep import BRep_Tool

        for sample in samples[:4]:
            authority = BRepExtrema_DistShapeShape(sample, probe.face)
            accelerated = BRepExtrema_DistShapeShape(sample, probe.accel)
            if not (authority.IsDone() and accelerated.IsDone()):
                return False
            closest = _closest_point_on_shape(accelerated)
            if probe._classified_inside(closest) and not probe._near_boundary(closest):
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
        for fraction_u, fraction_v in ((0.5, 0.5), (0.25, 0.75), (0.75, 0.25)):
            point = surface.Value(
                u0 + (u1 - u0) * fraction_u, v0 + (v1 - v0) * fraction_v
            )
            from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex

            vertex = BRepBuilderAPI_MakeVertex(point).Vertex()
            accelerated = BRepExtrema_DistShapeShape(vertex, probe.accel)
            if not accelerated.IsDone():
                return False
            closest = _closest_point_on_shape(accelerated)
            if not probe._classified_inside(closest):
                continue
            if probe._near_boundary(closest):
                continue
            authority = BRepExtrema_DistShapeShape(vertex, probe.face)
            if not authority.IsDone():
                return False
            if abs(accelerated.Value() - authority.Value()) > 1e-9:
                return False
            checked += 1
        return checked > 0
    except Exception:  # noqa: BLE001 - acceleration is optional
        return False


def _build_bspline_patches(
    face: Any,
    uv_bounds: tuple[float, float, float, float],
    tolerance: float,
) -> tuple[
    tuple[float, float, float, float, tuple[float, float, float, float, float, float]],
    ...,
]:
    """Partition a B-spline face's UV domain into conservative AABB sub-patches."""
    from OCP.Bnd import Bnd_Box
    from OCP.BndLib import BndLib_AddSurface
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_BSplineSurface
    from OCP.GeomAdaptor import GeomAdaptor_Surface

    try:
        adaptor = BRepAdaptor_Surface(face, True)
        if adaptor.GetType() != GeomAbs_BSplineSurface:
            return ()
        u0, u1, v0, v1 = uv_bounds
        if not all(math.isfinite(value) for value in (u0, u1, v0, v1)):
            return ()
        if u1 <= u0 or v1 <= v0:
            return ()
        surface = BRep_Tool.Surface_s(face)
        if surface.IsUPeriodic() and surface.UPeriod() > 0.0:
            if u1 - u0 > surface.UPeriod() + _ACCEL_COVER_TOL_MM:
                return ()
        if surface.IsVPeriodic() and surface.VPeriod() > 0.0:
            if v1 - v0 > surface.VPeriod() + _ACCEL_COVER_TOL_MM:
                return ()

        bspline = adaptor.BSpline()
        nu = min(max(bspline.NbUKnots(), _BSPLINE_MIN_GRID), _BSPLINE_MAX_GRID)
        nv = min(max(bspline.NbVKnots(), _BSPLINE_MIN_GRID), _BSPLINE_MAX_GRID)
        surf_adaptor = GeomAdaptor_Surface(surface)
        box_tol = max(tolerance, 1e-6)
        patches: list[
            tuple[float, float, float, float, tuple[float, float, float, float, float, float]]
        ] = []
        du = (u1 - u0) / nu
        dv = (v1 - v0) / nv
        for iu in range(nu):
            ua = u0 + du * iu
            ub = u1 if iu == nu - 1 else u0 + du * (iu + 1)
            for iv in range(nv):
                va = v0 + dv * iv
                vb = v1 if iv == nv - 1 else v0 + dv * (iv + 1)
                sub_box = Bnd_Box()
                BndLib_AddSurface.Add_s(surf_adaptor, ua, ub, va, vb, box_tol, sub_box)
                if sub_box.IsVoid():
                    return ()
                bounds = (
                    sub_box.GetXMin(), sub_box.GetYMin(), sub_box.GetZMin(),
                    sub_box.GetXMax(), sub_box.GetYMax(), sub_box.GetZMax(),
                )
                if not all(math.isfinite(value) for value in bounds):
                    return ()
                patches.append((ua, ub, va, vb, bounds))
        return tuple(patches)
    except Exception:  # noqa: BLE001 - acceleration is optional
        return ()


def _validate_bspline_accel(probe: _FaceProbe) -> bool:
    """Empirically pin B-spline sub-patch acceleration to the authoritative query."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    if not probe.bspline_patches or probe.surface_analysis is None:
        return False
    try:
        # Coverage check: sampled trim-edge points must lie inside the union
        # of sub-patch AABBs (within _ACCEL_COVER_TOL_MM).
        samples: list[Any] = []
        if probe.edges:
            step = max(len(probe.edges) // 4, 1)
            for edge in probe.edges[::step]:
                samples.extend(_sample_edge_points(edge))
                if len(samples) >= 12:
                    break
        for sample in samples:
            pnt = BRep_Tool.Pnt_s(sample)
            coord = (pnt.X(), pnt.Y(), pnt.Z())
            min_sub = min(
                _point_to_aabb_lower_bound(coord, sub_box)
                for _ua, _ub, _va, _vb, sub_box in probe.bspline_patches
            )
            if min_sub > _ACCEL_COVER_TOL_MM:
                return False

        # Interior self-test: verify seeded projection + face classification
        # agrees with authoritative BRepExtrema_DistShapeShape within 1e-9 mm.
        u0, u1, v0, v1 = probe.uv_bounds
        surface = probe.surface_analysis.Surface()
        checked = 0
        for fu, fv in ((0.5, 0.5), (0.25, 0.75), (0.75, 0.25)):
            u_s = u0 + (u1 - u0) * fu
            v_s = v0 + (v1 - v0) * fv
            point = surface.Value(u_s, v_s)
            coord = (point.X(), point.Y(), point.Z())
            projected = probe._bspline_project(coord, u_s, v_s)
            if projected is None:
                continue
            u_p, v_p, closest, dist = projected
            if probe._near_periodic_seam(u_p, v_p):
                continue
            if not probe._classified_inside_uv(u_p, v_p):
                continue
            if probe._near_boundary(closest):
                continue
            vertex = BRepBuilderAPI_MakeVertex(point).Vertex()
            authority = BRepExtrema_DistShapeShape(vertex, probe.face)
            if not authority.IsDone():
                return False
            if abs(dist - authority.Value()) > 1e-9:
                return False
            checked += 1
        return checked > 0
    except Exception:  # noqa: BLE001 - acceleration is optional
        return False


class _FaceBVH:
    """Stdlib-only binary AABB BVH over ``_FaceProbe`` bounding boxes.

    Uses a compact flat-array layout (leaf size :data:`_BVH_LEAF_SIZE`)
    and best-first min-heap traversal with conservative AABB pruning
    (subtracting :data:`_BND_BOX_SAFETY_MM`).
    """

    __slots__ = (
        "probes", "root_box",
        "_x0", "_y0", "_z0", "_x1", "_y1", "_z1",
        "_left", "_right", "_leaves",
    )

    def __init__(self, probes: list[_FaceProbe]) -> None:
        self.probes = probes
        self._x0: list[float] = []
        self._y0: list[float] = []
        self._z0: list[float] = []
        self._x1: list[float] = []
        self._y1: list[float] = []
        self._z1: list[float] = []
        self._left: list[int] = []
        self._right: list[int] = []
        self._leaves: list[tuple[int, ...]] = []

        if not probes:
            self.root_box = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
            return

        boxes = [probe.box for probe in probes]
        cx = [0.5 * (b[0] + b[3]) for b in boxes]
        cy = [0.5 * (b[1] + b[4]) for b in boxes]
        cz = [0.5 * (b[2] + b[5]) for b in boxes]
        self._build(list(range(len(probes))), boxes, cx, cy, cz)
        self.root_box = (
            self._x0[0], self._y0[0], self._z0[0],
            self._x1[0], self._y1[0], self._z1[0],
        )

    def _build(
        self,
        indices: list[int],
        boxes: list[tuple[float, float, float, float, float, float]],
        cx: list[float],
        cy: list[float],
        cz: list[float],
    ) -> int:
        node_id = len(self._left)
        first = boxes[indices[0]]
        x0, y0, z0, x1, y1, z1 = first
        for idx in indices[1:]:
            bx0, by0, bz0, bx1, by1, bz1 = boxes[idx]
            if bx0 < x0:
                x0 = bx0
            if by0 < y0:
                y0 = by0
            if bz0 < z0:
                z0 = bz0
            if bx1 > x1:
                x1 = bx1
            if by1 > y1:
                y1 = by1
            if bz1 > z1:
                z1 = bz1
        self._x0.append(x0)
        self._y0.append(y0)
        self._z0.append(z0)
        self._x1.append(x1)
        self._y1.append(y1)
        self._z1.append(z1)

        if len(indices) <= _BVH_LEAF_SIZE:
            leaf_id = len(self._leaves)
            self._leaves.append(tuple(indices))
            self._left.append(-1 - leaf_id)
            self._right.append(-1)
            return node_id

        self._left.append(0)
        self._right.append(0)

        # Centroid extent along each axis; midpoint split on the longest axis,
        # falling back to an even index split for degenerate/coplanar boxes.
        cxmin = cxmax = cx[indices[0]]
        cymin = cymax = cy[indices[0]]
        czmin = czmax = cz[indices[0]]
        for idx in indices[1:]:
            vx = cx[idx]
            vy = cy[idx]
            vz = cz[idx]
            if vx < cxmin:
                cxmin = vx
            elif vx > cxmax:
                cxmax = vx
            if vy < cymin:
                cymin = vy
            elif vy > cymax:
                cymax = vy
            if vz < czmin:
                czmin = vz
            elif vz > czmax:
                czmax = vz

        ex = cxmax - cxmin
        ey = cymax - cymin
        ez = czmax - czmin
        if ex >= ey and ex >= ez:
            extent = ex
            mid_val = 0.5 * (cxmin + cxmax)
            centers = cx
        elif ey >= ez:
            extent = ey
            mid_val = 0.5 * (cymin + cymax)
            centers = cy
        else:
            extent = ez
            mid_val = 0.5 * (czmin + czmax)
            centers = cz

        if extent > 0.0:
            left_indices = [idx for idx in indices if centers[idx] <= mid_val]
            right_indices = [idx for idx in indices if centers[idx] > mid_val]
            if not left_indices or not right_indices:
                half = len(indices) // 2
                left_indices = indices[:half]
                right_indices = indices[half:]
        else:
            half = len(indices) // 2
            left_indices = indices[:half]
            right_indices = indices[half:]

        self._left[node_id] = self._build(left_indices, boxes, cx, cy, cz)
        self._right[node_id] = self._build(right_indices, boxes, cx, cy, cz)
        return node_id

    def query_distance(
        self,
        point: tuple[float, float, float],
        eval_probe: Any,
        stop_at: float = 0.0,
    ) -> float:
        """Best-first min-heap traversal returning the exact min face distance.

        ``eval_probe(probe, best, stop_at)`` evaluates an exact probe distance.
        Nodes are pruned whenever their conservative AABB lower bound minus
        :data:`_BND_BOX_SAFETY_MM` is ``>= best``.  Equal lower bounds break
        ties by ``(probe.cost, probe_index)``, matching the unindexed sort.
        """
        if not self._left:
            return math.inf

        px, py, pz = point
        x0s = self._x0
        y0s = self._y0
        z0s = self._z0
        x1s = self._x1
        y1s = self._y1
        z1s = self._z1
        lefts = self._left
        rights = self._right
        leaves = self._leaves
        probes = self.probes
        safety = _BND_BOX_SAFETY_MM
        sqrt = math.sqrt
        heappush = heapq.heappush
        heappop = heapq.heappop

        # Compute root lower bound.
        dx = x0s[0] - px if px < x0s[0] else (px - x1s[0] if px > x1s[0] else 0.0)
        dy = y0s[0] - py if py < y0s[0] else (py - y1s[0] if py > y1s[0] else 0.0)
        dz = z0s[0] - pz if pz < z0s[0] else (pz - z1s[0] if pz > z1s[0] else 0.0)
        root_lb = sqrt(dx * dx + dy * dy + dz * dz) - safety
        if root_lb < 0.0:
            root_lb = 0.0

        # Heap entries:
        #   internal/leaf BVH node: (node_lb, -1, node_id)
        #   face probe:             (probe_lb, probe.cost, probe_index)
        # Internal nodes use tag -1 (< any probe.cost >= 0) so all nodes at
        # a given lower bound expand before any probe at that lower bound is
        # evaluated, preserving exact (lower_bound, cost, index) tie-breaking.
        heap: list[tuple[float, int, int]] = [(root_lb, -1, 0)]
        best = math.inf
        best_plus_safety_sq = math.inf

        while heap:
            lb, tag, idx = heappop(heap)
            if lb >= best:
                break
            if tag < 0:
                left = lefts[idx]
                if left < 0:
                    for probe_idx in leaves[-1 - left]:
                        probe = probes[probe_idx]
                        probe_lb = probe.lower_bound(point)
                        if probe_lb < best:
                            heappush(heap, (probe_lb, probe.cost, probe_idx))
                else:
                    for child in (left, rights[idx]):
                        cdx = (
                            x0s[child] - px
                            if px < x0s[child]
                            else (px - x1s[child] if px > x1s[child] else 0.0)
                        )
                        cdy = (
                            y0s[child] - py
                            if py < y0s[child]
                            else (py - y1s[child] if py > y1s[child] else 0.0)
                        )
                        cdz = (
                            z0s[child] - pz
                            if pz < z0s[child]
                            else (pz - z1s[child] if pz > z1s[child] else 0.0)
                        )
                        d2 = cdx * cdx + cdy * cdy + cdz * cdz
                        if d2 < best_plus_safety_sq:
                            clb = sqrt(d2) - safety
                            if clb < 0.0:
                                clb = 0.0
                            if clb < best:
                                heappush(heap, (clb, -1, child))
            else:
                value = eval_probe(probes[idx], best, stop_at)
                if value < best:
                    best = value
                    if best <= stop_at or best == 0.0:
                        break
                    limit = best + safety
                    best_plus_safety_sq = limit * limit
        return best


class _FaceProbes(list):
    """``list[_FaceProbe]`` carrying its prebuilt :class:`_FaceBVH`."""

    def __init__(self, probes: list[_FaceProbe], bvh: _FaceBVH) -> None:
        super().__init__(probes)
        self.bvh = bvh


def _prepare_face_probes(faces: list[Any]) -> list[_FaceProbe] | None:
    """Build exact-distance probes and their AABB BVH; ``None`` means fallback."""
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

            edges = []
            explorer = TopExp_Explorer(face, TopAbs_EDGE)
            while explorer.More():
                edges.append(TopoDS.Edge(explorer.Current()))
                explorer.Next()
            edge_boxes = []
            for edge in edges:
                edge_box = Bnd_Box()
                BRepBndLib.Add_s(edge, edge_box, False)
                edge_boxes.append(
                    (
                        edge_box.GetXMin(), edge_box.GetYMin(), edge_box.GetZMin(),
                        edge_box.GetXMax(), edge_box.GetYMax(), edge_box.GetZMax(),
                    )
                )
            accel = None
            surface_analysis = None
            bspline_patches: tuple[Any, ...] = ()
            uv_bounds = BRepTools.UVBounds_s(face)
            tolerance = BRep_Tool.Tolerance_s(face)
            if len(edges) >= _MIN_ACCEL_EDGES and kind in (2, 3, 4, 5):
                candidate = _build_accel_face(face)
                if candidate is not None:
                    surface = BRep_Tool.Surface_s(face)
                    surface_analysis = ShapeAnalysis_Surface(surface)
                    probe = _FaceProbe(
                        face, bounds, kind, params, edges, edge_boxes,
                        candidate, surface_analysis, uv_bounds, tolerance,
                    )
                    if _validate_accel(probe):
                        accel = candidate
            elif kind == 0:
                candidate_patches = _build_bspline_patches(face, uv_bounds, tolerance)
                if candidate_patches:
                    surface = BRep_Tool.Surface_s(face)
                    surface_analysis = ShapeAnalysis_Surface(surface)
                    probe = _FaceProbe(
                        face, bounds, kind, params, edges, edge_boxes,
                        None, surface_analysis, uv_bounds, tolerance,
                        bspline_patches=candidate_patches,
                    )
                    if _validate_bspline_accel(probe):
                        bspline_patches = candidate_patches
            use_analysis = accel is not None or bool(bspline_patches)
            probes.append(
                _FaceProbe(
                    face, bounds, kind, params, edges, edge_boxes,
                    accel, surface_analysis if use_analysis else None,
                    uv_bounds, tolerance,
                    bspline_patches=bspline_patches,
                )
            )
        return _FaceProbes(probes, _FaceBVH(probes))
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


def _order_vertices_for_bvh(
    unique: list[tuple[tuple[float, float, float], int]],
    root_box: tuple[float, float, float, float, float, float],
) -> list[tuple[tuple[float, float, float], int]]:
    """O(V) deterministic ordering: out-of-box vertices + strided warm-up first."""
    n = len(unique)
    if n <= 1:
        return unique
    outside: list[tuple[float, int, tuple[tuple[float, float, float], int]]] = []
    inside: list[tuple[tuple[float, float, float], int]] = []
    for idx, item in enumerate(unique):
        lb = _point_to_aabb_lower_bound(item[0], root_box)
        if lb > 0.0:
            outside.append((-lb, idx, item))
        else:
            inside.append(item)
    ordered: list[tuple[tuple[float, float, float], int]] = []
    if outside:
        outside.sort()
        ordered.extend(entry[2] for entry in outside)
    if len(inside) > _WARMUP_VERTEX_COUNT:
        step = max(len(inside) // _WARMUP_VERTEX_COUNT, 1)
        warmup_indices = set(range(0, len(inside), step))
        ordered.extend(inside[i] for i in range(0, len(inside), step))
        ordered.extend(
            item for i, item in enumerate(inside) if i not in warmup_indices
        )
    else:
        ordered.extend(inside)
    return ordered


def _max_vertex_face_distance(
    vertices: list[list[float]],
    faces: list[Any],
    faces_compound: Any,
) -> float:
    """Exact maximum vertex-to-faces distance, accelerated but identical.

    Returns the same value as looping
    ``BRepExtrema_DistShapeShape(vertex, faces_compound)`` over every
    supplied vertex.  Any acceleration setup or per-face failure falls
    back to the compound query, so the result is always authoritative.
    """
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.gp import gp_Pnt

    unique = _dedupe_vertex_coords(vertices)
    probes = _prepare_face_probes(faces)
    if probes is None:
        return _naive_vertex_face_distance(unique, faces_compound)

    bvh = probes.bvh if isinstance(probes, _FaceProbes) else _FaceBVH(probes)
    ordered = _order_vertices_for_bvh(unique, bvh.root_box)

    worst = 0.0
    for coord, first_index in ordered:
        try:
            vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*coord)).Vertex()
            best = bvh.query_distance(
                coord,
                lambda probe, current_best, stop_at: probe.face_distance(
                    vertex, coord, current_best, stop_at=stop_at
                ),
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

    # Free-bound census: on a valid solid both compounds are empty; an
    # open shell leaves its boundary wires here (open *and* closed
    # loops of free edges both count).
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

    # Volumes: total and per-solid (each individual solid must be > 0).
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    volume_mm3 = props.Mass()
    per_solid_volumes: list[float] = []
    for solid in solid_ids:
        sprops = GProp_GProps()
        BRepGProp.VolumeProperties_s(solid, sprops)
        per_solid_volumes.append(sprops.Mass())

    if not is_valid and not statuses:
        statuses.append("BRepCheck_CheckFail")

    # Rule 3: distance of EVERY vertex against the faces compound —
    # never the filled solid, whose interior distance is 0.0.
    max_vertex_dist_mm = None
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
        max_vertex_dist_mm = _max_vertex_face_distance(
            vertices, faces, faces_compound
        )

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
        self._last_failure_kind: str | None = None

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
        self._last_failure_kind = None
        if self._proc is None:
            self._spawn()
        assert self._proc is not None and self._stdin_fd is not None
        try:
            os.write(self._stdin_fd, (json.dumps(payload) + "\n").encode("utf-8"))
        except (BrokenPipeError, OSError):
            self._last_failure_kind = "worker_crash"
            return None
        try:
            line = self._resp_q.get(timeout=timeout_s)
        except queue.Empty:
            self._last_failure_kind = "worker_timeout"
            return None
        if line is None:
            self._last_failure_kind = "worker_crash"
            return None
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            self._last_failure_kind = "worker_crash"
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
        # Timeout or crash: sample RSS before killing and restarting so
        # telemetry records the failing worker rather than the idle respawn.
        failure_kind = self._last_failure_kind or "worker_crash"
        pre_kill_rss_mb = self._worker_rss_mb()
        detail = "".join(self._stderr_tail).strip()
        self._kill_worker()
        self._spawn()
        if failure_kind == "worker_timeout":
            error_msg = (
                f"worker_timeout: worker restart after {self.timeout_s:g}s timeout; "
                f"stderr tail: {detail or '<none>'}"
            )
        else:
            error_msg = (
                f"worker_crash: worker restart after crash/exit; "
                f"stderr tail: {detail or '<none>'}"
            )
        return {
            "worker_pid": None,
            "error": error_msg,
            "error_kind": failure_kind,
            "worker_rss_mb": pre_kill_rss_mb,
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
        if diagnostics is not None:
            if resp.get("worker_rss_mb") is not None:
                diagnostics["worker_rss_mb"] = resp["worker_rss_mb"]
            if resp.get("error_kind"):
                diagnostics["error_kind"] = resp["error_kind"]
        error_text = str(resp["error"])
        refusal = (
            error_text
            if error_text.startswith(("worker_timeout", "worker_crash"))
            else f"worker: {error_text}"
        )
        return build(
            rule1_ok=True, rule2_ok=False, rule3_ok=False,
            n_faces=rule1.n_faces, by_surface=rule1.by_surface,
            by_provenance=rule1.by_provenance,
            refusal=refusal,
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
