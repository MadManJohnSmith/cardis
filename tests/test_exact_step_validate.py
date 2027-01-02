"""Golden AP214 fixtures + validator tests for exact STEP solids (cp-00).

Covers the three cp-00 deliverables:

- ``catpart.brep.exact_types``: closed data-contract validation (stdlib
  constraint is pinned separately by ``test_import_hygiene.py``).
- Rule 1 of the pre-registered metric (plan 2026-12-06 §1): lexical
  parse + provenance names, runnable everywhere (no kernel needed).
- Rules 2/3: the eight golden AP214 fixtures (4 positive, 4 negative)
  built inline as STEP strings — never committed ``.stp`` files — plus
  the persistent OCCT worker behavior, all gated on the dedicated OCCT
  venv so CI (no OCCT) stays green while ``gallifrey`` runs 0 skipped.

Fixture note (verified against OCP 8.0.1.1, see the inverted-face
test's docstring): OpenCASCADE's STEP reader re-derives face
orientation from shell closure and silently heals *any* single
``ADVANCED_FACE.same_sense`` flip — simple, loop, bound and solid-wide
flips all read back as a valid +1000 mm3 cube. The blueprint's
negative fixture 4 therefore materializes the inversion as a
winding-breaking corner swap (with the flipped ``same_sense`` kept in
the STEP text), which the kernel reports as 0 solids + free edges.

Builder conventions (mirroring OCCT's own STEP output):
``EDGE_CURVE`` over plain 3D ``LINE``/``CIRCLE`` (no pcurves), full
circles as closed edges sharing one ``VERTEX_POINT``, cylinder side
wires carry the seam edge twice, ``LINE`` geometry sits inside a
``VECTOR('', dir, 1.)``.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_validate.py"

_spec = importlib.util.spec_from_file_location("exact_step_validate", SCRIPT)
esv = importlib.util.module_from_spec(_spec)
sys.modules["exact_step_validate"] = esv  # dataclasses resolves __module__ via sys.modules
_spec.loader.exec_module(esv)

from catpart.brep.exact_types import (  # noqa: E402
    ALLOWED_ENTITIES,
    MAX_CHORD_VOLUME_TOL_REL,
    METRIC_ALLOWED_ENTITIES,
    ExactStepExport,
    FaceGroup,
    FaceSurface,
    SolidValidation,
    validate_surface_params,
)


def occ_available() -> bool:
    """True when the dedicated OCCT venv interpreter is usable."""
    try:
        esv._resolve_occ_python(None)
    except RuntimeError:
        return False
    return True


OCC = occ_available()
requires_occt = pytest.mark.skipif(not occ_available(), reason="OCCT venv not installed")


# ---------------------------------------------------------------------------
# Minimal AP214 STEP builder (inline fixtures; no committed .stp files)
# ---------------------------------------------------------------------------

R9 = 9


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _unit(v):
    m = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    return (v[0] / m, v[1] / m, v[2] / m)


def _rnd(x):
    return (round(float(x[0]), R9), round(float(x[1]), R9), round(float(x[2]), R9))


def _fmt(v):
    return f"({float(v[0])!r},{float(v[1])!r},{float(v[2])!r})"


class StepBuilder:
    """Emits AP214 DATA-section records with shared topology tables."""

    def __init__(self, product_name: str) -> None:
        self.name = product_name
        self.lines: list[str] = []
        self.id = 0
        self._vertex_cache: dict[tuple, int] = {}

    def add(self, body: str) -> int:
        self.id += 1
        self.lines.append(f"#{self.id} = {body};")
        return self.id

    def point(self, xyz) -> int:
        return self.add(f"CARTESIAN_POINT('',{_fmt(xyz)})")

    def direction(self, vec) -> int:
        return self.add(f"DIRECTION('',{_fmt(_unit(vec))})")

    def vertex(self, xyz) -> int:
        key = _rnd(xyz)
        if key not in self._vertex_cache:
            p = self.point(key)
            self._vertex_cache[key] = self.add(f"VERTEX_POINT('',#{p})")
        return self._vertex_cache[key]

    def axis2(self, origin, axis, ref_dir) -> int:
        p, z, x = self.point(origin), self.direction(axis), self.direction(ref_dir)
        return self.add(f"AXIS2_PLACEMENT_3D('',#{p},#{z},#{x})")

    def plane(self, origin, axis, ref_dir) -> int:
        return self.add(f"PLANE('',#{self.axis2(origin, axis, ref_dir)})")

    def cylinder(self, origin, axis, ref_dir, radius) -> int:
        return self.add(
            f"CYLINDRICAL_SURFACE('',#{self.axis2(origin, axis, ref_dir)},{radius!r})"
        )

    def line_edge(self, a, b) -> tuple[int, tuple]:
        va, vb = self.vertex(a), self.vertex(b)
        p, d = self.point(a), self.direction(_sub(b, a))
        vec = self.add(f"VECTOR('',#{d},1.)")
        line = self.add(f"LINE('',#{p},#{vec})")
        edge = self.add(f"EDGE_CURVE('',#{va},#{vb},#{line},.T.)")
        return edge, _rnd(a)

    def circle_edge(self, center, axis, ref_dir, radius, vertex_xyz) -> tuple[int, tuple]:
        vv = self.vertex(vertex_xyz)
        circ = self.add(f"CIRCLE('',#{self.axis2(center, axis, ref_dir)},{radius!r})")
        edge = self.add(f"EDGE_CURVE('',#{vv},#{vv},#{circ},.T.)")
        return edge, _rnd(vertex_xyz)

    def loop(self, oriented_edges) -> int:
        refs = ",".join(f"#{e}" for e in oriented_edges)
        return self.add(f"EDGE_LOOP('',({refs}))")

    def oriented_edge(self, edge, sense: bool) -> int:
        flag = ".T." if sense else ".F."
        return self.add(f"ORIENTED_EDGE('',*,*,#{edge},{flag})")

    def outer_bound(self, loop) -> int:
        return self.add(f"FACE_OUTER_BOUND('',#{loop},.T.)")

    def inner_bound(self, loop) -> int:
        return self.add(f"FACE_BOUND('',#{loop},.T.)")

    def face(self, name, bounds, surface, same_sense: bool) -> int:
        refs = ",".join(f"#{b}" for b in bounds)
        sense = ".T." if same_sense else ".F."
        return self.add(f"ADVANCED_FACE('{name}',({refs}),#{surface},{sense})")


class EdgeRegistry:
    """One shared EDGE_CURVE per undirected vertex pair (B-rep writer law)."""

    def __init__(self, builder: StepBuilder) -> None:
        self.b = builder
        self.edges: dict[tuple, tuple[int, tuple]] = {}

    def line(self, a, c) -> tuple[int, tuple]:
        key = tuple(sorted((_rnd(a), _rnd(c))))
        if key not in self.edges:
            self.edges[key] = self.b.line_edge(a, c)
        return self.edges[key]

    def oriented(self, a, c) -> int:
        edge, start = self.line(a, c)
        return self.b.oriented_edge(edge, start == _rnd(a))


def quad_loop(b: StepBuilder, edges: EdgeRegistry, corners) -> int:
    oes = [edges.oriented(a, c) for a, c in zip(corners, corners[1:] + corners[:1])]
    return b.loop(oes)


def planar_face(b: StepBuilder, edges: EdgeRegistry, corners, normal, name,
                inner_loops=()) -> int:
    plane = b.plane(corners[0], normal, _sub(corners[1], corners[0]))
    bounds = [b.outer_bound(quad_loop(b, edges, corners))]
    bounds += [b.inner_bound(loop) for loop in inner_loops]
    return b.face(name, bounds, plane, True)


def render(b: StepBuilder, face_ids: list[int]) -> str:
    """Product skeleton + units + uncertainty around the collected faces."""
    ctx = b.add(
        "APPLICATION_CONTEXT('core data for automotive mechanical design processes')"
    )
    pctx = b.add(f"PRODUCT_CONTEXT('',#{ctx},'mechanical')")
    prod = b.add(f"PRODUCT('{b.name}','{b.name}','',(#{pctx}))")
    form = b.add(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")
    pdctx = b.add(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{ctx},'design')")
    pdef = b.add(f"PRODUCT_DEFINITION('design','',#{form},#{pdctx})")
    pds = b.add(f"PRODUCT_DEFINITION_SHAPE('','',#{pdef})")
    o = b.axis2((0, 0, 0), (0, 0, 1), (1, 0, 0))
    shell = b.add(f"CLOSED_SHELL('',({','.join(f'#{f}' for f in face_ids)}))")
    msb = b.add(f"MANIFOLD_SOLID_BREP('',#{shell})")
    lu = b.add("( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.) )")
    au = b.add("( NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($,.RADIAN.) )")
    sau = b.add("( NAMED_UNIT(*) SI_UNIT($,.STERADIAN.) SOLID_ANGLE_UNIT() )")
    unc = b.add(
        f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-07),#{lu},"
        "'distance_accuracy_value','confusion accuracy')"
    )
    gctx = b.add(
        "( GEOMETRIC_REPRESENTATION_CONTEXT(3) "
        f"GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc})) "
        f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{lu},#{au},#{sau})) "
        "REPRESENTATION_CONTEXT('Context #1','3D Context with UNIT and UNCERTAINTY') )"
    )
    absr = b.add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',(#{o},#{msb}),#{gctx})")
    b.add(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{absr})")
    b.add(
        f"APPLICATION_PROTOCOL_DEFINITION('international standard',"
        f"'automotive_design',2000,#{ctx})"
    )
    b.add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,#{prod})")
    header = (
        "ISO-10303-21;\nHEADER;\n"
        f"FILE_DESCRIPTION(('{b.name} exact fixture'),'2;1');\n"
        f"FILE_NAME('{b.name}','2026-12-06T00:00:00',('catpart'),('catpart'),"
        "'cp-00 fixture builder','cp-00 fixture builder','');\n"
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\n"
        "ENDSEC;\nDATA;\n"
    )
    return header + "\n".join(b.lines) + "\nENDSEC;\nEND-ISO-10303-21;\n"


def face_name(i: int, prov: str = "decoded") -> str:
    return f"face[{i}] {prov} rms=0 max=0"


CUBE_FACES = [
    ("z0", ((0, 0, 0), (0, 10, 0), (10, 10, 0), (10, 0, 0)), (0, 0, -1)),
    ("z1", ((0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)), (0, 0, 1)),
    ("x0", ((0, 0, 0), (0, 0, 10), (0, 10, 10), (0, 10, 0)), (-1, 0, 0)),
    ("x1", ((10, 0, 0), (10, 10, 0), (10, 10, 10), (10, 0, 10)), (1, 0, 0)),
    ("y0", ((0, 0, 0), (10, 0, 0), (10, 0, 10), (0, 0, 10)), (0, -1, 0)),
    ("y1", ((0, 10, 0), (0, 10, 10), (10, 10, 10), (10, 10, 0)), (0, 1, 0)),
]


def _build_cube(name: str, drop: str | None = None, facet: bool = False,
                twist_x1: bool = False, flip_x1_same_sense: bool = False) -> str:
    b = StepBuilder(name)
    edges = EdgeRegistry(b)
    ids, tags = [], []
    for i, (tag, corners, normal) in enumerate(CUBE_FACES):
        if tag == drop:
            continue
        nm = "face[0] derived_from facet rms=0 max=0" if (facet and i == 0) \
            else face_name(len(ids))
        cs = list(corners)
        if twist_x1 and tag == "x1":
            cs = [cs[0], cs[2], cs[1], cs[3]]  # winding-breaking swap
        ids.append(planar_face(b, edges, cs, normal, nm))
        tags.append(tag)
    text = render(b, ids)
    if flip_x1_same_sense:
        target = ids[tags.index("x1")]
        lines = []
        for line in text.split("\n"):
            if line.startswith(f"#{target} = ADVANCED_FACE"):
                line = line.replace(",.T.);", ",.F.);")
            lines.append(line)
        text = "\n".join(lines)
    return text


def cube_step() -> str:
    """Fixture P1: exact cube, six PLANE faces."""
    return _build_cube("cube")


def open_cube_step() -> str:
    """Fixture N1: cube missing its z=0 face (five faces)."""
    return _build_cube("cube_open", drop="z0")


def facet_cube_step() -> str:
    """Fixture N3: facet/derived_from output instead of exact provenance."""
    return _build_cube("cube_facet", facet=True)


def inverted_face_cube_step() -> str:
    """Fixture N4: one inverted face (``same_sense`` flipped in the STEP).

    The inversion is materialized with a winding-breaking corner swap
    because OCP 8.0.1.1 heals any pure ``same_sense`` flip (see module
    docstring); the kernel-visible defect is 0 solids + free edges.
    """
    return _build_cube("cube_inverted", twist_x1=True, flip_x1_same_sense=True)


def cylinder_step(name: str = "cyl", radius: float = 5.0, height: float = 20.0) -> str:
    """Fixture P3: 360-deg cylinder, two CIRCLE loops + seam, 2 plane caps."""
    b = StepBuilder(name)
    vb, vt = (radius, 0.0, 0.0), (radius, 0.0, height)
    top_circle, _ = b.circle_edge((0, 0, height), (0, 0, 1), (1, 0, 0), radius, vt)
    bot_circle, _ = b.circle_edge((0, 0, 0), (0, 0, 1), (1, 0, 0), radius, vb)
    seam, _ = b.line_edge(vb, vt)
    loop = b.loop([
        b.oriented_edge(top_circle, False),
        b.oriented_edge(seam, False),      # top -> bottom
        b.oriented_edge(bot_circle, True),
        b.oriented_edge(seam, True),       # bottom -> top
    ])
    surf = b.cylinder((0, 0, 0), (0, 0, 1), (1, 0, 0), radius)
    ids = [b.face(face_name(0), [b.outer_bound(loop)], surf, True)]
    tplane = b.plane((0, 0, height), (0, 0, 1), (1, 0, 0))
    tloop = b.loop([b.oriented_edge(top_circle, True)])
    ids.append(b.face(face_name(1), [b.outer_bound(tloop)], tplane, True))
    bplane = b.plane((0, 0, 0), (0, 0, 1), (1, 0, 0))
    bloop = b.loop([b.oriented_edge(bot_circle, False)])
    ids.append(b.face(face_name(2), [b.outer_bound(bloop)], bplane, False))
    return render(b, ids)


def plate_square_hole_step(name: str = "plate_square", L: float = 100.0,
                           W: float = 60.0, H: float = 10.0,
                           hw: float = 20.0, hh: float = 20.0) -> str:
    """Fixture P2: plate with a square through-hole, ten PLANE faces."""
    cx, cy = L / 2, W / 2
    x0, x1 = cx - hw / 2, cx + hw / 2
    y0, y1 = cy - hh / 2, cy + hh / 2
    b = StepBuilder(name)
    edges = EdgeRegistry(b)
    ids = []
    ids.append(planar_face(b, edges, [(0, 0, 0), (0, 0, H), (0, W, H), (0, W, 0)],
                           (-1, 0, 0), face_name(len(ids))))
    ids.append(planar_face(b, edges, [(L, 0, 0), (L, W, 0), (L, W, H), (L, 0, H)],
                           (1, 0, 0), face_name(len(ids))))
    ids.append(planar_face(b, edges, [(0, 0, 0), (L, 0, 0), (L, 0, H), (0, 0, H)],
                           (0, -1, 0), face_name(len(ids))))
    ids.append(planar_face(b, edges, [(0, W, 0), (0, W, H), (L, W, H), (L, W, 0)],
                           (0, 1, 0), face_name(len(ids))))
    ids.append(planar_face(b, edges, [(x0, y0, 0), (x0, y1, 0), (x0, y1, H), (x0, y0, H)],
                           (1, 0, 0), face_name(len(ids))))
    ids.append(planar_face(b, edges, [(x1, y1, 0), (x1, y0, 0), (x1, y0, H), (x1, y1, H)],
                           (-1, 0, 0), face_name(len(ids))))
    ids.append(planar_face(b, edges, [(x0, y0, 0), (x0, y0, H), (x1, y0, H), (x1, y0, 0)],
                           (0, 1, 0), face_name(len(ids))))
    ids.append(planar_face(b, edges, [(x1, y1, 0), (x1, y1, H), (x0, y1, H), (x0, y1, 0)],
                           (0, -1, 0), face_name(len(ids))))
    top_inner = quad_loop(b, edges, [(x0, y0, H), (x0, y1, H), (x1, y1, H), (x1, y0, H)])
    ids.append(planar_face(b, edges, [(0, 0, H), (L, 0, H), (L, W, H), (0, W, H)],
                           (0, 0, 1), face_name(len(ids)), inner_loops=[top_inner]))
    bot_inner = quad_loop(b, edges, [(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)])
    ids.append(planar_face(b, edges, [(0, 0, 0), (0, W, 0), (L, W, 0), (L, 0, 0)],
                           (0, 0, -1), face_name(len(ids)), inner_loops=[bot_inner]))
    return render(b, ids)


def plate_round_hole_step(name: str = "plate_round", L: float = 100.0,
                          W: float = 60.0, H: float = 10.0, radius: float = 8.0) -> str:
    """Fixture P4: plate with a round through-hole.

    The hole lateral face carries ``CYLINDRICAL_SURFACE`` with
    ``same_sense=.F.``; both caps are PLANE with a circular
    ``FACE_BOUND`` inside the outer rectangle bound.
    """
    cx, cy = L / 2, W / 2
    b = StepBuilder(name)
    edges = EdgeRegistry(b)
    ids = []
    vbot, vtop = (cx + radius, cy, 0.0), (cx + radius, cy, H)
    bot_circle, _ = b.circle_edge((cx, cy, 0), (0, 0, 1), (1, 0, 0), radius, vbot)
    top_circle, _ = b.circle_edge((cx, cy, H), (0, 0, 1), (1, 0, 0), radius, vtop)
    seam, _ = b.line_edge(vbot, vtop)
    oes = [
        b.oriented_edge(top_circle, True),
        b.oriented_edge(seam, False),
        b.oriented_edge(bot_circle, False),
        b.oriented_edge(seam, True),
    ]
    surf = b.cylinder((cx, cy, 0), (0, 0, 1), (1, 0, 0), radius)
    ids.append(b.face(face_name(0), [b.outer_bound(b.loop(oes))], surf, False))
    ids.append(planar_face(b, edges, [(0, 0, 0), (0, 0, H), (0, W, H), (0, W, 0)],
                           (-1, 0, 0), face_name(len(ids))))
    ids.append(planar_face(b, edges, [(L, 0, 0), (L, W, 0), (L, W, H), (L, 0, H)],
                           (1, 0, 0), face_name(len(ids))))
    ids.append(planar_face(b, edges, [(0, 0, 0), (L, 0, 0), (L, 0, H), (0, 0, H)],
                           (0, -1, 0), face_name(len(ids))))
    ids.append(planar_face(b, edges, [(0, W, 0), (0, W, H), (L, W, H), (L, W, 0)],
                           (0, 1, 0), face_name(len(ids))))
    top_inner = b.loop([b.oriented_edge(top_circle, False)])  # CW around +z
    ids.append(planar_face(b, edges, [(0, 0, H), (L, 0, H), (L, W, H), (0, W, H)],
                           (0, 0, 1), face_name(len(ids)), inner_loops=[top_inner]))
    bot_inner = b.loop([b.oriented_edge(bot_circle, True)])   # CW around -z
    ids.append(planar_face(b, edges, [(0, 0, 0), (0, W, 0), (L, W, 0), (L, 0, 0)],
                           (0, 0, -1), face_name(len(ids)), inner_loops=[bot_inner]))
    return render(b, ids)


# ---------------------------------------------------------------------------
# Synthetic tessellation (vertices on the exact surfaces by construction)
# ---------------------------------------------------------------------------


def cube_mesh(size: float = 10.0) -> tuple[list[list[float]], list[list[int]]]:
    s = size
    verts = [
        [0, 0, 0], [s, 0, 0], [s, s, 0], [0, s, 0],
        [0, 0, s], [s, 0, s], [s, s, s], [0, s, s],
    ]
    tris = [
        # z=0 (outward -z)
        [0, 3, 2], [0, 2, 1],
        # z=s
        [4, 5, 6], [4, 6, 7],
        # x=0
        [0, 4, 7], [0, 7, 3],
        # x=s
        [1, 2, 6], [1, 6, 5],
        # y=0
        [0, 1, 5], [0, 5, 4],
        # y=s
        [3, 7, 6], [3, 6, 2],
    ]
    return verts, tris


def displaced_cube_mesh(size: float = 10.0, delta: float = 0.01):
    """Cube mesh with one corner pushed inward along the -x,-y,-z diagonal.

    The corner vertex belongs to three faces; a single-axis displacement
    would stay on the other two planes and be genuinely 0 mm from the
    face set. The diagonal leaves every containing face, so the rule-3
    surface distance is delta*sqrt(3) ~= 0.0173 mm.
    """
    verts, tris = cube_mesh(size)
    verts[6] = [verts[6][0] - delta, verts[6][1] - delta, verts[6][2] - delta]
    return verts, tris


def plate_square_hole_vertices(
    L: float = 100.0, W: float = 60.0, H: float = 10.0,
    hw: float = 20.0, hh: float = 20.0,
) -> list[list[float]]:
    """Vertices on the P2 solid: outer walls and square-hole walls."""
    cx, cy = L / 2, W / 2
    x0, x1 = cx - hw / 2, cx + hw / 2
    y0, y1 = cy - hh / 2, cy + hh / 2
    ring = [
        (0.0, 0.0), (L, 0.0), (L, W), (0.0, W),
        (x0, y0), (x1, y0), (x1, y1), (x0, y1),
    ]
    return [[x, y, z] for z in (0.0, H) for x, y in ring]


def plate_round_hole_vertices(
    L: float = 100.0, W: float = 60.0, H: float = 10.0,
    radius: float = 8.0, n: int = 32,
) -> list[list[float]]:
    """Vertices on the P4 solid: outer walls and the round-hole wall."""
    cx, cy = L / 2, W / 2
    ring = [
        (0.0, 0.0), (L, 0.0), (L, W), (0.0, W),
        *[
            (cx + radius * math.cos(2.0 * math.pi * i / n),
             cy + radius * math.sin(2.0 * math.pi * i / n))
            for i in range(n)
        ],
    ]
    return [[x, y, z] for z in (0.0, H) for x, y in ring]


def cylinder_mesh(radius: float = 5.0, height: float = 20.0, n: int = 1440):
    """Ring vertices sit exactly on the cylinder; caps are center fans."""
    verts: list[list[float]] = []
    tris: list[list[int]] = []
    bottom0 = len(verts)
    for i in range(n):
        a = 2 * math.pi * i / n
        verts.append([radius * math.cos(a), radius * math.sin(a), 0.0])
    top0 = len(verts)
    for i in range(n):
        a = 2 * math.pi * i / n
        verts.append([radius * math.cos(a), radius * math.sin(a), height])
    bc = len(verts)
    verts.append([0.0, 0.0, 0.0])
    tc = len(verts)
    verts.append([0.0, 0.0, height])
    for i in range(n):
        j = (i + 1) % n
        tris.append([bc, j, i])                      # bottom cap (outward -z)
        tris.append([tc, top0 + i, top0 + j])        # top cap
        tris.append([bottom0 + i, bottom0 + j, top0 + j])
        tris.append([bottom0 + i, top0 + j, top0 + i])
    return verts, tris


# ---------------------------------------------------------------------------
# Rule 3 signed mesh volume (CI-safe; the kernel facts come from a stub)
# ---------------------------------------------------------------------------


class _FactsValidator:
    """Stub worker: the rule-3 arithmetic is the unit, not the kernel."""

    def __init__(self, solid_volume: float = 1000.0) -> None:
        self.solid_volume = solid_volume

    def validate(self, step_path, vertices=None, triangles=None, mesh_volume_mm3=None):
        return {
            "n_solids": 1,
            "is_valid": True,
            "free_edges": 0,
            "volume_mm3": self.solid_volume,
            "per_solid_volumes": [self.solid_volume],
            "occt_statuses": [],
            "max_edge_face_dist_mm": 0.0,
            "max_vertex_dist_mm": 0.0,
            "mesh_volume_mm3": esv._effective_mesh_volume_mm3(
                mesh_volume_mm3, vertices, triangles
            ),
            "error": None,
        }


def inward_cube_mesh(size: float = 10.0):
    """The closed cube mesh with every triangle's winding reversed (V < 0)."""
    vertices, triangles = cube_mesh(size)
    return vertices, [list(reversed(triangle)) for triangle in triangles]


def _validate_with_facts(tmp_path: Path, step_text: str, mesh, mesh_volume=None):
    step = tmp_path / "facts.step"
    step.write_text(step_text, encoding="utf-8")
    vertices, triangles = mesh
    return esv.validate_exact_step(
        _FactsValidator(), step, vertices=vertices, triangles=triangles,
        mesh_volume_mm3=mesh_volume,
    )


def test_signed_mesh_volume_fallback_keeps_winding_sign() -> None:
    """The computed fallback is signed; an explicit volume still wins."""
    vertices, triangles = cube_mesh()
    assert esv._signed_mesh_volume_mm3(vertices, triangles) == pytest.approx(1000.0)
    inward_vertices, inward_triangles = inward_cube_mesh()
    assert esv._signed_mesh_volume_mm3(
        inward_vertices, inward_triangles
    ) == pytest.approx(-1000.0)
    assert esv._effective_mesh_volume_mm3(
        None, inward_vertices, inward_triangles
    ) == pytest.approx(-1000.0)
    assert esv._effective_mesh_volume_mm3(-7.0, vertices, triangles) == -7.0
    assert esv._effective_mesh_volume_mm3(None, None, None) is None
    assert esv._effective_mesh_volume_mm3(None, inward_vertices, []) is None


def test_rule3_records_the_applied_volume_tolerance(tmp_path: Path) -> None:
    planar = _validate_with_facts(tmp_path, cube_step(), cube_mesh())
    assert planar.volume_tol_rel == esv.PLANE_VOLUME_TOL_REL == 1e-6
    curved = _validate_with_facts(tmp_path, cylinder_step(), cylinder_mesh())
    assert "CYLINDRICAL_SURFACE" in curved.by_surface
    assert curved.volume_tol_rel == 1e-4


def test_rule3_accepts_outward_mesh_without_supplied_volume(tmp_path: Path) -> None:
    result = _validate_with_facts(tmp_path, cube_step(), cube_mesh())
    assert result.rule1_ok and result.rule2_ok and result.rule3_ok
    assert result.ok and result.refusal is None
    assert result.mesh_volume_mm3 == pytest.approx(1000.0)
    assert result.rel_volume_err == pytest.approx(0.0)


def test_rule3_rejects_inward_mesh_without_supplied_volume(tmp_path: Path) -> None:
    result = _validate_with_facts(tmp_path, cube_step(), inward_cube_mesh())
    assert result.rule1_ok and result.rule2_ok
    assert result.mesh_volume_mm3 == pytest.approx(-1000.0)
    # abs() would have manufactured a passing +1000 mm3 mesh volume.
    assert abs(result.mesh_volume_mm3) == pytest.approx(1000.0)
    assert not result.rule3_ok and not result.ok
    assert result.refusal is not None and result.refusal.startswith("rule3:")


def test_brepcheck_status_names_are_real_enum_members() -> None:
    class _Status:
        def __init__(self, name: str) -> None:
            self.name = name

    assert esv._brepcheck_status_name(_Status("BRepCheck_NotClosed")) == \
        "BRepCheck_NotClosed"
    assert esv._brepcheck_status_name("BRepCheck_Status.BRepCheck_FreeEdge") == \
        "BRepCheck_FreeEdge"
    assert esv._brepcheck_status_name(_Status("BRepCheck_NoError")) is None
    assert esv._brepcheck_status_name("not-a-status") is None
    assert esv._wire_status_names(False, False, False) == []
    assert esv._wire_status_names(False, True, False) == [
        "BRepCheck_SelfIntersectingWire"
    ]
    assert esv._wire_status_names(True, False, False) == ["BRepCheck_InvalidWire"]
    assert esv._wire_status_names(False, False, True) == ["BRepCheck_InvalidWire"]
    assert esv._wire_status_names(True, True, True) == [
        "BRepCheck_SelfIntersectingWire",
        "BRepCheck_InvalidWire",
    ]


def test_brepcheck_diagnostics_are_normalized_and_compact() -> None:
    facts = {
        "brepcheck_statuses": (
            "BRepCheck_NotClosed",
            "BRepCheck_NoError",
            "not-a-status",
        ),
        "brepcheck_source": "wire-census",
        "brepcheck_bad_wires": 2,
        "brepcheck_seam_edges": 3,
        "brepcheck_wires": (
            {
                "face": 1,
                "wire": 0,
                "edges": 4,
                "order_bad": False,
                "self_intersection": True,
                "small": False,
                "statuses": ["BRepCheck_SelfIntersectingWire", "BRepCheck_NoError"],
            },
        ),
        "per_solid_volumes": (-2.5, 1.5, "not-a-number"),
    }
    diagnostics = esv._brepcheck_diagnostics(facts)
    assert diagnostics["brepcheck_statuses"] == ("BRepCheck_NotClosed",)
    assert diagnostics["brepcheck_source"] == "wire-census"
    assert diagnostics["brepcheck_bad_wires"] == 2
    assert diagnostics["brepcheck_seam_edges"] == 3
    assert diagnostics["brepcheck_wires"][0]["statuses"] == [
        "BRepCheck_SelfIntersectingWire"
    ]
    assert diagnostics["per_solid_volumes"] == (-2.5, 1.5)
    assert esv._brepcheck_refusal_suffix(facts) == (
        " brepcheck=wire-census:bad_wires=2,seam_edges=3"
    )
    assert esv._brepcheck_refusal_suffix({}) == ""


def test_validate_exact_step_receives_diagnostics_without_verdict_change(
    tmp_path: Path,
) -> None:
    class _DiagnosticFacts:
        def validate(self, step_path, vertices=None, triangles=None,
                     mesh_volume_mm3=None):
            return {
                "n_solids": 2,
                "is_valid": False,
                "free_edges": 0,
                "volume_mm3": -5.0,
                "per_solid_volumes": [-2.0, -3.0],
                "occt_statuses": ["BRepCheck_InvalidWire"],
                "brepcheck_statuses": [],
                "brepcheck_source": "wire-census",
                "brepcheck_bad_wires": 2,
                "brepcheck_seam_edges": 3,
                "brepcheck_wires": (),
                "max_edge_face_dist_mm": 0.0,
                "max_vertex_dist_mm": 0.0,
                "mesh_volume_mm3": 1000.0,
                "error": None,
            }

    step = _write(tmp_path, "diagnostics.step", cube_step())
    diagnostics: dict[str, object] = {}
    result = esv.validate_exact_step(
        _DiagnosticFacts(),
        step,
        vertices=cube_mesh()[0],
        triangles=cube_mesh()[1],
        diagnostics=diagnostics,
    )
    assert not result.ok and not result.rule2_ok
    assert result.rule1_ok
    assert result.occt_statuses == ("BRepCheck_InvalidWire",)
    assert result.refusal is not None
    assert "brepcheck=wire-census:bad_wires=2,seam_edges=3" in result.refusal
    assert diagnostics["brepcheck_statuses"] == ()
    assert diagnostics["brepcheck_source"] == "wire-census"
    assert diagnostics["brepcheck_bad_wires"] == 2
    assert diagnostics["brepcheck_seam_edges"] == 3
    assert diagnostics["per_solid_volumes"] == (-2.0, -3.0)


# ---------------------------------------------------------------------------
# exact_types unit tests (always run, no OCCT)
# ---------------------------------------------------------------------------


def _plane_params(**overrides):
    params = {"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)}
    params.update(overrides)
    return params


def test_allowed_and_provenance_constants() -> None:
    # ALLOWED_ENTITIES is the exporter-support contract: revolution is
    # emittable.  METRIC_ALLOWED_ENTITIES is the narrower pre-registered
    # §1 metric list and must not contain it.
    assert ALLOWED_ENTITIES == frozenset({
        "PLANE", "CYLINDRICAL_SURFACE", "CONICAL_SURFACE", "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE", "SURFACE_OF_REVOLUTION",
        "B_SPLINE_SURFACE_WITH_KNOTS",
    })
    assert METRIC_ALLOWED_ENTITIES == frozenset({
        "PLANE", "CYLINDRICAL_SURFACE", "CONICAL_SURFACE", "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE", "B_SPLINE_SURFACE_WITH_KNOTS",
    })
    assert esv.METRIC_ENTITIES_SET == METRIC_ALLOWED_ENTITIES
    assert FaceGroup(
        face_id=0, component_id=1, triangles=((0, 1, 2),), provenance="record-merged"
    ).provenance == "record-merged"
    with pytest.raises(ValueError):
        FaceGroup(face_id=0, component_id=1, triangles=((0, 1, 2),), provenance="guess")
    with pytest.raises(ValueError):
        FaceGroup(face_id=0, component_id=1, triangles=((0, 1),), provenance="record")
    with pytest.raises(ValueError):
        FaceGroup(face_id=0, component_id=1, triangles=((0, 1, 2),), provenance="record",
                  rgb=(300, 0, 0))


def test_face_surface_validation() -> None:
    fs = FaceSurface("PLANE", _plane_params(), True, "decoded", 0.0, 0.0)
    assert fs.entity == "PLANE"
    with pytest.raises(ValueError):
        FaceSurface("BEZIER_SURFACE", _plane_params(), True, "decoded", 0.0, 0.0)
    with pytest.raises(ValueError):
        FaceSurface("PLANE", _plane_params(), True, "guessed", 0.0, 0.0)
    with pytest.raises(ValueError):
        FaceSurface("PLANE", _plane_params(), True, "decoded", -1.0, 0.0)
    with pytest.raises(ValueError):
        FaceSurface("PLANE", _plane_params(normal=(2.0, 0.0, 0.0)), True, "decoded", 0.0, 0.0)
    with pytest.raises(ValueError):
        FaceSurface("PLANE", {"origin": (0, 0, 0)}, True, "decoded", 0.0, 0.0)


def test_validate_surface_params_schemas() -> None:
    validate_surface_params("PLANE", _plane_params(ref_dir=(1.0, 0.0, 0.0)))
    validate_surface_params("CYLINDRICAL_SURFACE",
                            {"origin": (0, 0, 0), "axis": (0, 0, 1), "radius": 5.0})
    with pytest.raises(ValueError):
        validate_surface_params("CYLINDRICAL_SURFACE",
                                {"origin": (0, 0, 0), "axis": (0, 0, 1), "radius": 0.0})
    validate_surface_params("CONICAL_SURFACE", {"origin": (0, 0, 0), "axis": (0, 0, 1),
                                                "radius": 0.0,
                                                "semi_angle": math.pi / 4})
    with pytest.raises(ValueError):
        validate_surface_params("CONICAL_SURFACE", {"origin": (0, 0, 0), "axis": (0, 0, 1),
                                                    "radius": 0.0,
                                                    "semi_angle": math.pi / 2})
    validate_surface_params("SPHERICAL_SURFACE", {"center": (1, 2, 3), "radius": 2.0})
    with pytest.raises(ValueError):
        validate_surface_params("SPHERICAL_SURFACE", {"center": (1, 2, 3), "radius": -2.0})
    validate_surface_params("TOROIDAL_SURFACE", {"origin": (0, 0, 0), "axis": (0, 0, 1),
                                                 "major_radius": 5.0, "minor_radius": 1.0})
    with pytest.raises(ValueError):
        validate_surface_params("TOROIDAL_SURFACE", {"origin": (0, 0, 0), "axis": (0, 0, 2),
                                                     "major_radius": 5.0, "minor_radius": 1.0})
    # unknown and missing keys are both contract violations
    with pytest.raises(ValueError):
        validate_surface_params("PLANE", _plane_params(bogus=1))
    with pytest.raises(ValueError):
        validate_surface_params("PLANE", {"origin": (0, 0, 0)})


def _spline_params():
    pts = [[(float(u), float(v), 0.0) for v in range(3)] for u in range(3)]
    return {
        "u_degree": 2, "v_degree": 2,
        "control_points": pts,
        "u_multiplicities": [3, 3], "v_multiplicities": [3, 3],
        "u_knots": [0.0, 1.0], "v_knots": [0.0, 1.0],
        "weights": [[1.0] * 3 for _ in range(3)],
        "u_closed": False, "v_closed": False, "surface_form": "planar",
    }


def test_validate_surface_params_b_spline() -> None:
    validate_surface_params("B_SPLINE_SURFACE_WITH_KNOTS", _spline_params())
    bad = _spline_params()
    bad["u_multiplicities"] = [2, 3]  # sum(5) != 3 + 2 + 1
    with pytest.raises(ValueError):
        validate_surface_params("B_SPLINE_SURFACE_WITH_KNOTS", bad)
    bad = _spline_params()
    bad["u_knots"] = [1.0, 0.0]  # decreasing
    with pytest.raises(ValueError):
        validate_surface_params("B_SPLINE_SURFACE_WITH_KNOTS", bad)
    bad = _spline_params()
    bad["weights"] = [[1.0, 1.0, 0.0] for _ in range(3)]  # non-positive weight
    with pytest.raises(ValueError):
        validate_surface_params("B_SPLINE_SURFACE_WITH_KNOTS", bad)


def test_exact_step_export_contract() -> None:
    ex = ExactStepExport("<STEP/>", faces=(), shell_count=1)
    assert ex.chord_vol_tol_rel == 1e-6
    with pytest.raises(ValueError):
        ExactStepExport("<STEP/>", refusal="gave up", faces=(
            FaceSurface("PLANE", _plane_params(), True, "decoded", 0.0, 0.0),
        ))
    with pytest.raises(ValueError):
        ExactStepExport("<STEP/>", chord_vol_tol_rel=0.0)


@pytest.mark.parametrize(
    "bad_tol",
    [0.0, -1e-4, 1.0, 1.5, float("nan"), float("inf"), float("-inf"), True],
)
def test_exact_step_export_rejects_vacuous_or_non_finite_chord_tol(bad_tol) -> None:
    with pytest.raises(ValueError):
        ExactStepExport("<STEP/>", chord_vol_tol_rel=bad_tol)


def test_max_chord_volume_tol_rel_contract() -> None:
    assert 0.0 < esv.MAX_CHORD_VOLUME_TOL_REL < 1.0
    assert esv.MAX_CHORD_VOLUME_TOL_REL == MAX_CHORD_VOLUME_TOL_REL
    ex = ExactStepExport("<STEP/>", chord_vol_tol_rel=MAX_CHORD_VOLUME_TOL_REL)
    assert ex.chord_vol_tol_rel == MAX_CHORD_VOLUME_TOL_REL


class _StubValidator:
    """In-memory OCCT validator stub for corpus-free Rule 2/3 unit tests."""

    def __init__(self, response: dict[str, object]) -> None:
        self._response = dict(response)

    def validate(self, step_path, **kwargs):
        return dict(self._response)


@pytest.mark.parametrize(
    ("distance", "ok"),
    [
        (0.0, True),
        (0.001, True),
        # A step of 0.001 mm in a file, read back from its decimal text.
        (0.0010000000011, True),
        (0.0010001, False),
        (float("nan"), False),
        (float("inf"), False),
        # A worker that does not report it is not a pass.
        (None, False),
    ],
)
def test_rule2_limits_the_distance_from_an_edge_to_its_face(tmp_path, distance, ok) -> None:
    step = _write(tmp_path, "cube.step", cube_step())
    verts, tris = cube_mesh()
    facts = _FactsValidator().validate(step, vertices=verts, triangles=tris)
    v = esv.validate_exact_step(
        _StubValidator({**facts, "max_edge_face_dist_mm": distance}),
        step,
        vertices=verts,
        triangles=tris,
    )
    assert (v.rule2_ok, v.ok) == (ok, ok)
    assert v.rule3_ok is True
    assert ok or (v.refusal.startswith("rule2:") and "max_edge_face_dist_mm=" in v.refusal)


def test_rule2_rejects_unorientable_shape_even_when_is_valid(tmp_path) -> None:
    step = _write(tmp_path, "cube.step", cube_step())
    verts, tris = cube_mesh()
    stub = _StubValidator(
        {
            "n_solids": 1,
            "is_valid": True,
            "free_edges": 0,
            "volume_mm3": 1000.0,
            "per_solid_volumes": [1000.0],
            "mesh_volume_mm3": 1000.0,
            "max_edge_face_dist_mm": 0.0,
            "max_vertex_dist_mm": 0.0,
            "occt_statuses": ["BRepCheck_UnorientableShape"],
        }
    )
    v = esv.validate_exact_step(stub, step, vertices=verts, triangles=tris)
    assert v.rule1_ok is True
    assert v.rule2_ok is False
    assert v.ok is False
    assert v.occt_statuses == ("BRepCheck_UnorientableShape",)
    assert v.refusal is not None
    assert v.refusal.startswith("rule2:")
    assert "BRepCheck_UnorientableShape" in v.refusal


@pytest.mark.parametrize(
    "bad_tol",
    [1.0, 2.5, float("nan"), float("inf"), 0.0, -0.1, True],
)
def test_rule3_rejects_vacuous_or_non_finite_chord_tol(tmp_path, bad_tol) -> None:
    step = _write(tmp_path, "cyl.step", cylinder_step())
    verts, tris = cylinder_mesh()
    stub = _StubValidator(
        {
            "n_solids": 1,
            "is_valid": True,
            "free_edges": 0,
            "volume_mm3": 1000.0,
            "per_solid_volumes": [1000.0],
            "mesh_volume_mm3": 1000.0,
            "max_edge_face_dist_mm": 0.0,
            "max_vertex_dist_mm": 0.0,
            "occt_statuses": [],
        }
    )
    v = esv.validate_exact_step(
        stub, step, vertices=verts, triangles=tris, chord_tol=bad_tol
    )
    assert v.rule1_ok is True
    assert v.rule2_ok is True
    assert v.rule3_ok is False
    assert v.ok is False
    assert v.volume_tol_rel is None
    assert v.refusal is not None and v.refusal.startswith("rule3:")


def test_rule3_caps_chord_tol_at_max_ceiling(tmp_path) -> None:
    step = _write(tmp_path, "cyl.step", cylinder_step())
    verts, tris = cylinder_mesh()
    ceiling = esv.MAX_CHORD_VOLUME_TOL_REL
    # Declared tolerance above ceiling (but < 1.0) must be clamped to ceiling.
    above_ceiling = min(0.95, ceiling + 0.35)
    # Volume error strictly between ceiling and above_ceiling must FAIL.
    failing_err = ceiling + 0.05
    stub_fail = _StubValidator(
        {
            "n_solids": 1,
            "is_valid": True,
            "free_edges": 0,
            "volume_mm3": 1000.0 * (1.0 + failing_err),
            "per_solid_volumes": [1000.0 * (1.0 + failing_err)],
            "mesh_volume_mm3": 1000.0,
            "max_edge_face_dist_mm": 0.0,
            "max_vertex_dist_mm": 0.0,
            "occt_statuses": [],
        }
    )
    v_fail = esv.validate_exact_step(
        stub_fail, step, vertices=verts, triangles=tris, chord_tol=above_ceiling
    )
    assert v_fail.rule2_ok is True
    assert v_fail.rule3_ok is False
    assert v_fail.ok is False
    assert v_fail.volume_tol_rel == ceiling

    # Volume error below ceiling must PASS with volume_tol_rel == ceiling.
    passing_err = ceiling * 0.5
    stub_pass = _StubValidator(
        {
            "n_solids": 1,
            "is_valid": True,
            "free_edges": 0,
            "volume_mm3": 1000.0 * (1.0 + passing_err),
            "per_solid_volumes": [1000.0 * (1.0 + passing_err)],
            "mesh_volume_mm3": 1000.0,
            "max_edge_face_dist_mm": 0.0,
            "max_vertex_dist_mm": 0.0,
            "occt_statuses": [],
        }
    )
    v_pass = esv.validate_exact_step(
        stub_pass, step, vertices=verts, triangles=tris, chord_tol=above_ceiling
    )
    assert v_pass.ok is True
    assert v_pass.rule3_ok is True
    assert v_pass.volume_tol_rel == ceiling


def test_solid_validation_round_trip() -> None:
    v = SolidValidation(
        ok=True, rule1_ok=True, rule2_ok=True, rule3_ok=True,
        n_solids=1, n_faces=6, by_surface={"PLANE": 6}, by_provenance={"decoded": 6},
        is_valid=True, free_edges=0, volume_mm3=1000.0, mesh_volume_mm3=1000.0,
        rel_volume_err=1e-16, max_vertex_dist_mm=0.0,
        occt_statuses=(), refusal=None, elapsed_ms=12.5,
    )
    assert v.volume_tol_rel is None
    assert SolidValidation.from_dict(json.loads(json.dumps(v.to_dict()))) == v
    with_tol = SolidValidation(
        ok=False, rule1_ok=True, rule2_ok=True, rule3_ok=False,
        n_solids=1, n_faces=3, by_surface={"CYLINDRICAL_SURFACE": 1},
        by_provenance={"fitted": 3}, is_valid=True, free_edges=0,
        volume_mm3=1.0, mesh_volume_mm3=2.0, rel_volume_err=0.5,
        max_vertex_dist_mm=0.0, volume_tol_rel=1e-3,
    )
    assert SolidValidation.from_dict(with_tol.to_dict()) == with_tol
    legacy = with_tol.to_dict()
    del legacy["volume_tol_rel"]
    assert SolidValidation.from_dict(legacy).volume_tol_rel is None
    empty = SolidValidation(
        ok=False, rule1_ok=False, rule2_ok=False, rule3_ok=False,
        n_solids=0, n_faces=0, by_surface={}, by_provenance={},
        is_valid=False, free_edges=0, volume_mm3=None, mesh_volume_mm3=None,
        rel_volume_err=None, max_vertex_dist_mm=None,
    )
    assert SolidValidation.from_dict(empty.to_dict()) == empty
    with pytest.raises(ValueError):
        SolidValidation.from_dict({"ok": True})


# ---------------------------------------------------------------------------
# Rule 1 (lexical) — runs everywhere, no OCCT
# ---------------------------------------------------------------------------


def test_rule1_positive_cube_lexical() -> None:
    outcome = esv.analyze_rule1(cube_step())
    assert outcome.ok and outcome.refusal is None
    assert outcome.n_faces == 6
    assert outcome.by_surface == {"PLANE": 6}
    assert outcome.by_provenance == {"decoded": 6}


def test_rule1_complex_bspline_and_multiline_records() -> None:
    outcome = esv.analyze_rule1(esv._selftest_step())
    assert outcome.ok
    assert outcome.by_surface["B_SPLINE_SURFACE_WITH_KNOTS"] == 1
    assert outcome.by_provenance == {"decoded": 7, "fitted": 1}


def test_rule1_refusals() -> None:
    facet = esv.analyze_rule1(facet_cube_step())
    assert not facet.ok
    assert "facet" in (facet.refusal or "") and "derived_from" in (facet.refusal or "")
    bogus = cube_step().replace("face[3] decoded rms=0 max=0", "walrus")
    bad_name = esv.analyze_rule1(bogus)
    assert not bad_name.ok and "does not match" in (bad_name.refusal or "")
    alien = cube_step().replace("PLANE('',", "BEZIER_SURFACE('',", 1)
    alien = alien.replace("face[0] decoded rms=0 max=0", "face[0] fitted rms=0 max=0")
    non_exact = esv.analyze_rule1(alien)
    assert not non_exact.ok and "BEZIER_SURFACE" in (non_exact.refusal or "")


def test_rule1_revolution_is_supported_but_not_metric_eligible() -> None:
    """The exporter supports revolution; §1 does not admit it to the metric."""
    text = cube_step().replace("PLANE('',", "SURFACE_OF_REVOLUTION('',", 1)
    outcome = esv.analyze_rule1(text)
    assert not outcome.ok
    assert "SURFACE_OF_REVOLUTION" in (outcome.refusal or "")
    assert "pre-registered metric" in (outcome.refusal or "")
    # A non-B-spline metric surface keeps both provenances legal.
    for provenance in ("decoded", "fitted"):
        face = text.replace("face[0] decoded", f"face[0] {provenance}")
        face = face.replace("SURFACE_OF_REVOLUTION('',", "PLANE('',", 1)
        assert esv.analyze_rule1(face).ok


def test_rule1_bspline_requires_decoded_provenance() -> None:
    text = esv._selftest_step()
    assert esv.analyze_rule1(text).ok
    fitted = text.replace("face[6] decoded", "face[6] fitted")
    outcome = esv.analyze_rule1(fitted)
    assert not outcome.ok
    assert "B_SPLINE_SURFACE_WITH_KNOTS" in (outcome.refusal or "")
    assert "decoded" in (outcome.refusal or "")


@pytest.mark.parametrize(
    "token",
    ["0", "0.001", ".5", "5.", "1.5e-3", "2E+4", "+3.0", "1e-999"],
)
def test_rule1_metric_number_accepts_ascii_decimals(token: str) -> None:
    assert esv._metric_number(token) is not None


@pytest.mark.parametrize(
    "token",
    [
        "", " 1", "1 ", "1e", "1.2.3", "nan", "inf", "-0", "-1", "1e999",
        "\u0661", "0x10", "0\n",
    ],
)
def test_rule1_metric_number_rejects_ineligible_tokens(token: str) -> None:
    assert esv._metric_number(token) is None


@pytest.mark.parametrize("token", ["-1", "1e999", "\u0661", "1e"])
def test_rule1_rejects_bad_rms_max_in_face_name(token: str) -> None:
    text = cube_step().replace("face[3] decoded rms=0 max=0",
                               f"face[3] decoded rms={token} max=0")
    outcome = esv.analyze_rule1(text)
    assert not outcome.ok
    assert "rms" in (outcome.refusal or "")


def test_rule1_rejects_unicode_face_id_and_trailing_newline() -> None:
    unicode_id = cube_step().replace("face[3]", "face[\u0663]")
    outcome = esv.analyze_rule1(unicode_id)
    assert not outcome.ok and "does not match" in (outcome.refusal or "")
    assert esv.FACE_NAME_RE.match("face[0] decoded rms=0 max=0\n") is None


# ---------------------------------------------------------------------------
# Golden fixtures against OCCT (rules 1-3) — gallifrey: 0 skipped
# ---------------------------------------------------------------------------


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _validate(tmp_path: Path, text: str, mesh=None, mesh_volume=None):
    """Full metric through a live persistent worker."""
    step = _write(tmp_path, "part.step", text)
    vertices, triangles = mesh if mesh else (None, None)
    with esv.PersistentOCCTValidator() as validator:
        return esv.validate_exact_step(
            validator, step, vertices=vertices, triangles=triangles,
            mesh_volume_mm3=mesh_volume,
        )


@requires_occt
def test_positive_cube_exact(tmp_path) -> None:
    v = _validate(tmp_path, cube_step(), mesh=cube_mesh())
    assert v.ok and v.refusal is None
    assert v.rule1_ok and v.rule2_ok and v.rule3_ok
    assert v.n_faces == 6 and v.by_surface == {"PLANE": 6}
    assert v.n_solids == 1 and v.is_valid and v.free_edges == 0
    assert v.occt_statuses == ()
    assert v.volume_mm3 == pytest.approx(1000.0, rel=1e-9)
    assert v.mesh_volume_mm3 == pytest.approx(1000.0, rel=1e-9)
    assert v.rel_volume_err <= 1e-6
    assert v.max_vertex_dist_mm <= 1e-3


@requires_occt
def test_positive_plate_square_hole(tmp_path) -> None:
    v = _validate(
        tmp_path,
        plate_square_hole_step(),
        mesh=(plate_square_hole_vertices(), None),
        mesh_volume=56000.0,
    )
    assert v.ok and v.refusal is None
    assert v.n_faces == 10 and v.by_surface == {"PLANE": 10}
    assert v.n_solids == 1 and v.is_valid and v.free_edges == 0
    assert v.volume_mm3 == pytest.approx(56000.0, rel=1e-9)
    assert v.rel_volume_err <= 1e-6  # all-planar solid
    assert v.max_vertex_dist_mm is not None and v.max_vertex_dist_mm <= 1e-3


@requires_occt
def test_positive_cylinder(tmp_path) -> None:
    v = _validate(tmp_path, cylinder_step(), mesh=cylinder_mesh())
    assert v.ok and v.refusal is None
    assert v.n_faces == 3
    assert v.by_surface == {"CYLINDRICAL_SURFACE": 1, "PLANE": 2}
    assert v.n_solids == 1 and v.is_valid and v.free_edges == 0
    assert v.volume_mm3 == pytest.approx(math.pi * 25.0 * 20.0, rel=1e-9)
    # curved solid: declared chord tolerance applies, not the 1e-6 plane tol
    assert v.rel_volume_err <= 1e-4
    assert v.max_vertex_dist_mm <= 1e-3


@requires_occt
def test_positive_plate_round_hole(tmp_path) -> None:
    expected_volume = 100.0 * 60.0 * 10.0 - math.pi * 64.0 * 10.0
    v = _validate(
        tmp_path,
        plate_round_hole_step(),
        mesh=(plate_round_hole_vertices(), None),
        mesh_volume=expected_volume,
    )
    assert v.ok and v.refusal is None
    assert v.n_faces == 7
    assert v.by_surface == {"CYLINDRICAL_SURFACE": 1, "PLANE": 6}
    assert v.n_solids == 1 and v.is_valid and v.free_edges == 0
    assert v.volume_mm3 == pytest.approx(expected_volume, rel=1e-9)
    assert v.rel_volume_err <= 1e-4  # curved solid: chord tolerance
    assert v.max_vertex_dist_mm is not None and v.max_vertex_dist_mm <= 1e-3


def test_positive_plate_round_hole_same_sense_false() -> None:
    """The hole lateral ADVANCED_FACE must carry same_sense=.F. literally."""
    text = plate_round_hole_step()
    face_line = next(line for line in text.split("\n") if "ADVANCED_FACE('face[0]" in line)
    assert face_line.endswith(",.F.);")


@requires_occt
def test_negative_open_cube(tmp_path) -> None:
    v = _validate(tmp_path, open_cube_step())
    assert not v.ok and v.rule1_ok
    assert not v.rule2_ok
    assert v.n_solids == 0
    assert v.free_edges == 4
    assert v.refusal and "rule2" in v.refusal


@requires_occt
def test_negative_displaced_vertex(tmp_path) -> None:
    verts, _tris = displaced_cube_mesh(delta=0.01)
    v = _validate(tmp_path, cube_step(), mesh=(verts, None), mesh_volume=1000.0)
    assert v.rule1_ok and v.rule2_ok
    assert not v.rule3_ok
    assert v.max_vertex_dist_mm is not None and v.max_vertex_dist_mm >= 0.009
    assert not v.ok


@requires_occt
def test_negative_facet_mode(tmp_path) -> None:
    v = _validate(tmp_path, facet_cube_step())
    assert not v.ok
    assert not v.rule1_ok
    assert v.rule2_ok is False and v.rule3_ok is False
    assert "facet" in (v.refusal or "")


@requires_occt
def test_negative_inverted_face(tmp_path) -> None:
    """One inverted face must fail rule 2 (kernel-visible defect).

    Pure ``same_sense`` flips are healed by OCP 8.0.1.1 (verified for
    cube faces, loop senses, bound senses, cylinder lateral and the
    fully inverted solid), so the fixture materializes the inversion
    as a winding-breaking swap while keeping the flipped
    ``same_sense`` in the STEP text; OCCT then reports no solid and
    free edges.
    """
    v = _validate(tmp_path, inverted_face_cube_step())
    assert v.rule1_ok
    assert not v.rule2_ok
    assert v.n_solids == 0
    assert v.free_edges > 0
    assert not v.ok


@requires_occt
def test_negative_broken_loop_records_brepcheck_census(tmp_path) -> None:
    """An invalid shape carries the measured fallback, not a guessed status."""
    text = cube_step()
    loop = re.search(r"EDGE_LOOP\('',\(([^)]*)\)\)", text)
    assert loop is not None
    refs = re.findall(r"#\d+", loop.group(1))
    broken = text.replace(loop.group(1), ",".join(refs[1:]), 1)
    step = _write(tmp_path, "broken-wire.step", broken)
    diagnostics: dict[str, object] = {}
    with esv.PersistentOCCTValidator() as validator:
        v = esv.validate_exact_step(validator, step, diagnostics=diagnostics)
    assert not v.ok and not v.rule2_ok
    assert v.rule1_ok
    assert diagnostics["brepcheck_source"] == "wire-census"
    assert diagnostics["brepcheck_bad_wires"] == 0
    assert diagnostics["brepcheck_seam_edges"] == 0
    assert v.refusal is not None
    assert "brepcheck=wire-census:bad_wires=0,seam_edges=0" in v.refusal
    assert v.occt_statuses
    assert all(status.startswith("BRepCheck_") for status in v.occt_statuses)


# ---------------------------------------------------------------------------
# Persistent worker behavior (OCCT-gated)
# ---------------------------------------------------------------------------


@requires_occt
def test_worker_pid_persistence_and_recovery(tmp_path) -> None:
    step = _write(tmp_path, "cube.step", cube_step())
    verts, tris = cube_mesh()
    with esv.PersistentOCCTValidator() as validator:
        pid_first = validator.pid
        v1 = esv.validate_exact_step(validator, step, vertices=verts, triangles=tris)
        pid_after_first = validator.pid
        v2 = esv.validate_exact_step(validator, step, vertices=verts, triangles=tris)
        assert v1.ok and v2.ok
        assert pid_after_first == pid_first  # same worker reused across items
        # crash the worker behind the validator's back: the in-flight item
        # comes back as a refusal, the next one recovers on a fresh worker
        os.kill(pid_after_first, 9)
        time.sleep(0.2)
        v3 = esv.validate_exact_step(validator, step, vertices=verts, triangles=tris)
        assert not v3.ok
        assert v3.refusal and "restart" in v3.refusal
        v4 = esv.validate_exact_step(validator, step, vertices=verts, triangles=tris)
        assert v4.ok
        assert validator.pid != pid_after_first  # clean restart


@requires_occt
def test_worker_rss_restart(tmp_path) -> None:
    step = _write(tmp_path, "cube.step", cube_step())
    verts, tris = cube_mesh()
    with esv.PersistentOCCTValidator(max_worker_rss_mb=1.0) as validator:
        v1 = esv.validate_exact_step(validator, step, vertices=verts, triangles=tris)
        pid1 = validator.pid
        v2 = esv.validate_exact_step(validator, step, vertices=verts, triangles=tris)
        assert v1.ok and v2.ok
        # the loaded worker always exceeds 1 MB RSS -> restarted in between
        assert validator.pid != pid1


@requires_occt
def test_worker_timeout_recovers(tmp_path) -> None:
    step = _write(tmp_path, "cube.step", cube_step())
    verts, tris = cube_mesh()
    with esv.PersistentOCCTValidator(timeout_s=0.001) as validator:
        v1 = esv.validate_exact_step(validator, step, vertices=verts, triangles=tris)
        assert not v1.ok
        assert v1.refusal and "restart" in v1.refusal
        validator.timeout_s = 60.0
        v2 = esv.validate_exact_step(validator, step, vertices=verts, triangles=tris)
        assert v2.ok


@requires_occt
def test_worker_timeout_and_crash_refusals_are_distinct(tmp_path) -> None:
    step = _write(tmp_path, "cube.step", cube_step())
    verts, tris = cube_mesh()
    with esv.PersistentOCCTValidator(timeout_s=0.001) as validator:
        v_timeout = esv.validate_exact_step(validator, step, vertices=verts, triangles=tris)
        assert not v_timeout.ok
        assert v_timeout.refusal and "worker_timeout:" in v_timeout.refusal
        assert "worker_crash:" not in v_timeout.refusal

        validator.timeout_s = 60.0
        os.kill(validator.pid, 9)
        time.sleep(0.2)
        v_crash = esv.validate_exact_step(validator, step, vertices=verts, triangles=tris)
        assert not v_crash.ok
        assert v_crash.refusal and "worker_crash:" in v_crash.refusal
        assert "worker_timeout:" not in v_crash.refusal


# ---------------------------------------------------------------------------
# CLI modes (OCCT-gated except --selftest)
# ---------------------------------------------------------------------------


def _run_script(*args: str, timeout: int = 240) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *args],
        capture_output=True, text=True, timeout=timeout, cwd=REPO_ROOT,
    )


def test_selftest_always_runs() -> None:
    """stdlib-only lexical self-test: green in CI without OCCT too."""
    proc = _run_script("--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest OK" in proc.stdout


@requires_occt
def test_single_mode_json(tmp_path) -> None:
    step = _write(tmp_path, "cube.step", cube_step())
    verts_path = tmp_path / "verts.json"
    verts, tris = cube_mesh()
    verts_path.write_text(json.dumps({"vertices": verts, "triangles": tris}),
                          encoding="utf-8")
    proc = _run_script("--step", str(step), "--vertices-json", str(verts_path), "--json")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    result = json.loads(proc.stdout)
    assert result["ok"] is True and result["n_solids"] == 1


@requires_occt
def test_single_mode_reports_failure_exit_code(tmp_path) -> None:
    step = _write(tmp_path, "open.step", open_cube_step())
    proc = _run_script("--step", str(step))
    assert proc.returncode == 1
    assert "rule2" in proc.stdout


@requires_occt
def test_batch_mode_jsonl(tmp_path) -> None:
    batch = tmp_path / "batch.jsonl"
    out = tmp_path / "out.jsonl"
    cverts, ctris = cube_mesh()
    items = [
        {"id": "cube", "step": str(_write(tmp_path, "c.step", cube_step())),
         "vertices": cverts, "triangles": ctris},
        {"id": "open", "step": str(_write(tmp_path, "o.step", open_cube_step()))},
        {"id": "facet", "step": str(_write(tmp_path, "f.step", facet_cube_step()))},
        {"id": "expected", "step": str(_write(tmp_path, "e.step", cube_step())),
         "vertices": cverts, "triangles": ctris, "expected_solids": 1},
        {"id": "mismatch", "step": str(_write(tmp_path, "m.step", cube_step())),
         "expected_solids": 2},
    ]
    batch.write_text("\n".join(json.dumps(i) for i in items) + "\n", encoding="utf-8")
    proc = _run_script("--batch-jsonl", str(batch), "--out-jsonl", str(out))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 5
    by_id = {row["id"]: row for row in rows}
    assert by_id["cube"]["ok"] is True
    assert by_id["open"]["ok"] is False and by_id["open"]["n_solids"] == 0
    assert by_id["facet"]["ok"] is False and "facet" in by_id["facet"]["refusal"]
    assert by_id["expected"]["ok"] is True
    assert by_id["mismatch"]["ok"] is False and by_id["mismatch"]["n_solids"] == 1


@requires_occt
def test_dyn939_occt_classifier_finds_a_solid_inside_another() -> None:
    triage = Path(__file__).resolve().parents[1] / "scripts" / "triage"
    if str(triage) not in sys.path:
        sys.path.insert(0, str(triage))
    import dyn939_nested_solids
    import exact_step_emitter

    outer, _, outer_groups = exact_step_emitter._box_geometry(
        (0.0, 0.0, 0.0), (10.0, 10.0, 10.0), face_id_offset=0, component_id=0
    )
    inner, _, inner_groups = exact_step_emitter._box_geometry(
        (3.0, 3.0, 3.0), (2.0, 2.0, 2.0), face_id_offset=10, component_id=1
    )
    offset = len(outer)
    groups = list(outer_groups) + [
        dataclasses.replace(
            g, triangles=tuple(tuple(i + offset for i in t) for t in g.triangles)
        )
        for g in inner_groups
    ]
    export, _ = exact_step_emitter._emit_from_groups(
        list(outer) + list(inner), [t for g in groups for t in g.triangles], groups
    )
    assert export.refusal is None

    assert dyn939_nested_solids.occt_nested_pairs(export.step_text) == [(1, 0, 1.0)]


def _box(origin: float, first: int) -> tuple[list[list[float]], list[list[int]]]:
    vertices = [
        [origin + 10.0 * x, 10.0 * y, 10.0 * z]
        for x in (0, 1)
        for y in (0, 1)
        for z in (0, 1)
    ]
    faces = "0132 4675 0451 2376 0264 1573".split()
    triangles = []
    for a, b, c, d in ([first + int(i) for i in face] for face in faces):
        triangles += [[a, b, c], [a, c, d]]
    return vertices, triangles


def test_loose_open_sheet_is_left_out_of_rule3_volume() -> None:
    vertices, triangles = _box(0.0, 0)
    sheet = [[50.0, 0.0, 5.0], [60.0, 0.0, 5.0], [60.0, 10.0, 5.0]]
    with_sheet = (vertices + sheet, triangles + [[8, 9, 10]])
    assert esv._signed_mesh_volume_mm3(*with_sheet) != pytest.approx(1000.0)
    assert esv._effective_mesh_volume_mm3(None, *with_sheet) == pytest.approx(1000.0)
    assert esv._split_loose_sheets(*with_sheet) == (triangles, 1)


def test_closed_shells_and_fully_open_meshes_keep_their_volume() -> None:
    vertices, triangles = _box(0.0, 0)
    other_vertices, other_triangles = _box(20.0, 8)
    both = (vertices + other_vertices, triangles + other_triangles)
    assert esv._split_loose_sheets(*both) == (both[1], 0)
    assert esv._effective_mesh_volume_mm3(None, *both) == pytest.approx(2000.0)
    cracked = triangles[1:]
    assert esv._split_loose_sheets(vertices, cracked) == (cracked, 0)


def test_points_with_equal_coordinates_join_a_shell() -> None:
    vertices, triangles = _box(0.0, 0)
    a, b, c = triangles[0]
    unwelded = vertices + [list(vertices[a])]
    triangles = [[8, b, c], *triangles[1:]]
    assert esv._split_loose_sheets(unwelded, triangles) == (triangles, 0)


_PATCH_DISTANCE_SCRIPT = """
import importlib.util, sys
spec = importlib.util.spec_from_file_location("esv", sys.argv[1])
esv = importlib.util.module_from_spec(spec)
sys.modules["esv"] = esv
spec.loader.exec_module(esv)
from OCP.Geom import Geom_BezierSurface
from OCP.GeomConvert import GeomConvert
from OCP.collections import Array2_gp_Pnt
from OCP.gp import gp_Pnt
poles = Array2_gp_Pnt(1, 2, 1, 2)
for i in (1, 2):
    for j in (1, 2):
        poles.SetValue(i, j, gp_Pnt(i - 1.0, j - 1.0, 0.0))
patch = GeomConvert.SurfaceToBSplineSurface_s(Geom_BezierSurface(poles))
for x, z in ((0.5, 0.25), (1.3, 0.4)):
    print(esv._nearest_surface_distance(gp_Pnt(x, 0.5, z), patch))
"""


@requires_occt
def test_the_distance_to_a_patch_counts_the_part_past_its_border() -> None:
    # Along the normal of the patch the second point is only 0.4 mm away: that
    # reading let an edge go 19.6 mm from its face (#1895).
    run = subprocess.run(
        [str(esv._resolve_occ_python(None)), "-c", _PATCH_DISTANCE_SCRIPT, str(SCRIPT)],
        capture_output=True, text=True, timeout=120, check=True,
    )
    assert [float(line) for line in run.stdout.split()] == pytest.approx([0.25, 0.5])
