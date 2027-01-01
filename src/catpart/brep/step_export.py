"""STEP (ISO 10303-21) export of a BR6 topology graph.

Contract: ``docs/agents/br6-graph-design.md`` §4. ``render_step`` returns
text so byte stability and every negative fixture are testable without
the filesystem; ``write_step`` is the only filesystem path.

The emitted subset is pinned (§4.1): ``MANIFOLD_SOLID_BREP``,
``CLOSED_SHELL``, ``ADVANCED_FACE``, ``FACE_OUTER_BOUND``, ``EDGE_LOOP``,
``ORIENTED_EDGE``, ``EDGE_CURVE``, ``LINE``, ``VECTOR``,
``CARTESIAN_POINT``, ``VERTEX_POINT``, ``DIRECTION``,
``AXIS2_PLACEMENT_3D``, ``PLANE``, ``CYLINDRICAL_SURFACE``, the
context/units chain (``GEOMETRIC_REPRESENTATION_CONTEXT(3)``,
``GLOBAL_UNIT_ASSIGNED_CONTEXT``, ``LENGTH_UNIT``, ``SI_UNIT``,
``CONVERSION_BASED_UNIT``, ``UNCERTAINTY_MEASURE_WITH_UNIT``) and
``BREP_WITH_VOIDS`` under §4.4. There is no product structure: the file
is the contract's B-rep subset, never a schema-valid AP214 part. The
first ``FILE_DESCRIPTION`` line names this module's contract and the face
mode so no consumer reads a faceted shell as an exact B-rep.

Face modes (§4.3):

- ``facet`` (the default): one ``ADVANCED_FACE`` per decoded triangle,
  ``PLANE`` through its three points, three-edge loop; the face name
  carries ``derived_from face[k]``. Complete over any closed shell this
  graph can represent — and the only mode with measurable corpus
  coverage.
- ``exact``: one ``ADVANCED_FACE`` per graph face, which requires a
  single closed-cycle loop — in practice a ``0x4c`` ring with ``ty == 1``
  (BR2-15 is a *loop* count, not a face count) — and a PLANE decided from
  the record's stored normal. A ``CYLINDRICAL_SURFACE`` is unreachable in
  this mode (a ring's surface is the record plane), so it is refused as
  ``unsupported-surface``. Expected corpus success: 0/76 closed shells,
  published before the run (design §4.3).

Strictness (§4.6): ``strict=True`` raises
``catpart.geometry.errors.ExportError(error_class, detail)`` on the first
refusal; ``strict=False`` returns a ``StepExport`` with empty text and
the full ``refused`` tuple. Nothing is ever written for a refused graph
(``write_step`` raises in both cases).

Fail-closed units (§4.5): no measured model unit exists (U2 0/108), so
``length_unit=None`` refuses ``unit-undetermined``; a caller-supplied SI
prefix (``MM``/``CM``/``M``) is emitted and annotated as caller-supplied.
"""

from __future__ import annotations

import dataclasses
import hashlib
import math
from collections import Counter, defaultdict
from operator import attrgetter
from pathlib import Path

from catpart.brep.graph import (
    ARC_BODY_LUMP,
    ARC_FACE_LOOP,
    ARC_LUMP_SHELL,
    ARC_LOOP_EDGE,
    ARC_SHELL_FACE,
    NODE_BODY,
    NODE_FACE,
    NODE_LUMP,
    NODE_LOOP,
    NODE_SHELL,
    NODE_VERTEX,
    INDEX_COMPOSITE,
    BodyGraph,
    EdgeData,
    FaceData,
    Node,
    NodeId,
    ShellData,
    SurfaceReading,
    VertexData,
    Violation,
    check_invariants,
)
from catpart.brep.shell import SHELL_CLOSED, SHELL_NON_MANIFOLD, SHELL_OPEN
from catpart.brep.step_entities import (
    StepEntityArena,
    StepEntityError,
    _UNIT_ENTITIES,
)
from catpart.brep.step_format import (
    format_step_real as _real,  # noqa: F401 - pinned by test_step_real_format_is_pinned
)
from catpart.geometry.errors import ExportError

SUPPORTED_ENTITIES = frozenset(
    {
        "MANIFOLD_SOLID_BREP",
        "BREP_WITH_VOIDS",
        "CLOSED_SHELL",
        "ADVANCED_FACE",
        "FACE_OUTER_BOUND",
        "EDGE_LOOP",
        "ORIENTED_EDGE",
        "EDGE_CURVE",
        "LINE",
        "VECTOR",
        "CARTESIAN_POINT",
        "VERTEX_POINT",
        "DIRECTION",
        "AXIS2_PLACEMENT_3D",
        "PLANE",
        "CYLINDRICAL_SURFACE",
        "GEOMETRIC_REPRESENTATION_CONTEXT",
        "GLOBAL_UNIT_ASSIGNED_CONTEXT",
        "LENGTH_UNIT",
        "SI_UNIT",
        "CONVERSION_BASED_UNIT",
        "UNCERTAINTY_MEASURE_WITH_UNIT",
    }
)

#: Export refusal classes (design §4.6). ``CONVERSION_BASED_UNIT`` is
#: supported but only reachable for a non-SI caller unit; the shipped
#: path converts no unit (U2 0/108).
STEP_REFUSAL_CLASSES = frozenset(
    {
        "index-space-unplaceable",
        "face-unplaced",
        "shell-open",
        "shell-non-manifold",
        "shell-not-oriented",
        "shell-not-brep-paired",
        "loop-role-undecided",
        "surface-unbound",
        "unsupported-surface",
        "surface-disagreement",
        "lump-undecoded",
        "lump-assumed",
        "unknown-node",
        "provenance-incomplete",
        "vertex-not-shared",
        "unit-undetermined",
        "shell-role-undecided",
        "body-no-shell",
        "face-count-variant",
        "face-family-unread",
    }
)

#: Graph-structure refusals surfaced from §5's construction guarantees;
#: the export class list does not rename them.
STRUCTURE_REFUSAL_CLASSES = frozenset({"no-orphan", "determinism", "arc-kind-table"})

REFUSAL_CLASSES = STEP_REFUSAL_CLASSES | STRUCTURE_REFUSAL_CLASSES

VIOLATION_REFUSALS = {
    # Both are loop-segment laws (F7): the shell's decoded loop boundary is
    # not a B-rep-paired, consistently-oriented boundary. shell-not-oriented
    # is reserved for the TRIANGLE winding law (ShellData.oriented, BR6S-16).
    "edge-use-pair": "shell-not-brep-paired",
    "orientation": "shell-not-brep-paired",
    "provenance-complete": "provenance-incomplete",
    "index-space-homogeneous": "index-space-unplaceable",
    "no-guess": "unknown-node",
    "no-orphan": "no-orphan",
    "determinism": "determinism",
    "arc-kind-table": "arc-kind-table",
}

#: Strict-raise order: the most specific cause first.
REFUSAL_ORDER = (
    "index-space-unplaceable",
    "lump-undecoded",
    "body-no-shell",
    "unknown-node",
    "provenance-incomplete",
    "face-family-unread",
    "face-count-variant",
    "face-unplaced",
    "shell-open",
    "shell-non-manifold",
    "shell-not-oriented",
    "shell-not-brep-paired",
    "vertex-not-shared",
    "surface-disagreement",
    "surface-unbound",
    "unsupported-surface",
    "loop-role-undecided",
    "shell-role-undecided",
    "lump-assumed",
    "unit-undetermined",
    "no-orphan",
    "determinism",
    "arc-kind-table",
)
_REFUSAL_RANK = {name: i for i, name in enumerate(REFUSAL_ORDER)}

#: Pool coordinates are f32: 9 significant digits round-trip exactly.
POOL_DIGITS = 9
#: Derived values (placements, radii) are doubles: 12 digits, no more.
DERIVED_DIGITS = 12

_SURFACE_ENTITIES = ("PLANE", "CYLINDRICAL_SURFACE")


@dataclasses.dataclass(frozen=True)
class StepOptions:
    schema: str = "AP214"
    face_mode: str = "facet"
    strict: bool = True
    outer_shell: NodeId | None = None
    length_unit: str | None = None
    accept_assumed_lump: bool = False


@dataclasses.dataclass(frozen=True)
class StepHeader:
    """Caller-supplied ``FILE_NAME`` fields (never the wall clock)."""

    name: str = ""
    time_stamp: str = ""


@dataclasses.dataclass(frozen=True)
class StepExport:
    text: str
    sha256: str
    entity_counts: dict[str, int]
    annotations: tuple[str, ...]
    refused: tuple[Violation, ...]


def _normalize(vector: tuple[float, float, float]) -> tuple[float, float, float] | None:
    norm = math.sqrt(sum(component * component for component in vector))
    if norm == 0.0:
        return None
    return tuple(component / norm for component in vector)  # type: ignore[return-value]


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


@dataclasses.dataclass
class _ShellTopology:
    """The arc view of one closed shell (looked up once, never re-derived)."""

    faces: list[NodeId]
    loops: dict[NodeId, list[NodeId]]
    loop_edges: dict[NodeId, list[tuple[bool | None, NodeId]]]
    edges: dict[NodeId, tuple[int, int]]  # edge -> (vertex start, vertex end)
    vertices: dict[int, tuple[float, float, float]]  # vertex index -> position
    vertex_of_rank: dict[int, int]


_INDEXED_CHILD_ARCS = frozenset(
    {
        ARC_BODY_LUMP,
        ARC_LUMP_SHELL,
        ARC_SHELL_FACE,
        ARC_FACE_LOOP,
    }
)
_NODE_ID_SORT_KEY = attrgetter("kind", "index")


@dataclasses.dataclass
class _GraphIndex:
    """Single-pass O(N + A) node and arc adjacency index for one export."""

    nodes: dict[NodeId, Node]
    vertex_data: dict[int, VertexData]
    children: dict[tuple[str, NodeId], list[NodeId]]
    loop_edges: dict[NodeId, list[tuple[bool | None, NodeId]]]

    @classmethod
    def build(cls, graph: BodyGraph) -> _GraphIndex:
        nodes: dict[NodeId, Node] = {}
        vertex_data: dict[int, VertexData] = {}
        for node in graph.nodes:
            node_id = node.id
            nodes[node_id] = node
            if node_id.kind == NODE_VERTEX and isinstance(node.data, VertexData):
                vertex_data[node_id.index] = node.data
        children: dict[tuple[str, NodeId], list[NodeId]] = defaultdict(list)
        loop_edges: dict[NodeId, list[tuple[bool | None, NodeId]]] = defaultdict(list)
        for arc in graph.arcs:
            kind = arc.kind
            if kind == ARC_LOOP_EDGE:
                loop_edges[arc.parent].append((arc.orientation, arc.child))
            elif kind in _INDEXED_CHILD_ARCS:
                children[(kind, arc.parent)].append(arc.child)
        return cls(
            nodes=nodes,
            vertex_data=vertex_data,
            children=dict(children),
            loop_edges=dict(loop_edges),
        )

    def children_of(self, kind: str, parent: NodeId) -> list[NodeId]:
        if kind == ARC_LOOP_EDGE:
            return [child for _orientation, child in self.loop_edges.get(parent, ())]
        return self.children.get((kind, parent), [])


def _topology(
    graph: BodyGraph,
    shell: NodeId,
    index: _GraphIndex | None = None,
) -> _ShellTopology:
    if index is None:
        index = _GraphIndex.build(graph)
    nodes = index.nodes
    vertex_data = index.vertex_data
    faces = list(index.children_of(ARC_SHELL_FACE, shell))
    loops: dict[NodeId, list[NodeId]] = {}
    loop_edges: dict[NodeId, list[tuple[bool | None, NodeId]]] = {}
    edges: dict[NodeId, tuple[int, int]] = {}
    vertices: dict[int, tuple[float, float, float]] = {}
    vertex_of_rank: dict[int, int] = {}
    for face in faces:
        loops[face] = list(index.children_of(ARC_FACE_LOOP, face))
    for face_loops in loops.values():
        for loop in face_loops:
            loop_edges[loop] = list(index.loop_edges.get(loop, ()))
    # Sorted, not a set iteration: NodeId hashes over str are salted per
    # process (PYTHONHASHSEED), and this order drives vertex/edge emission and
    # the instance numbering.
    wanted_edges = sorted(
        {edge for uses in loop_edges.values() for _orientation, edge in uses},
        key=_NODE_ID_SORT_KEY,
    )
    for edge in wanted_edges:
        node = nodes.get(edge)
        if node is None or not isinstance(node.data, EdgeData):
            continue
        start = node.data.start
        end = node.data.end
        edges[edge] = (start, end)
        if start not in vertices:
            vdata = vertex_data.get(start)
            if vdata is not None:
                vertices[start] = vdata.position
                vertex_of_rank[vdata.rank] = start
        if end not in vertices:
            vdata = vertex_data.get(end)
            if vdata is not None:
                vertices[end] = vdata.position
                vertex_of_rank[vdata.rank] = end
    return _ShellTopology(
        faces=faces,
        loops=loops,
        loop_edges=loop_edges,
        edges=edges,
        vertices=vertices,
        vertex_of_rank=vertex_of_rank,
    )


def _refusals(
    graph: BodyGraph,
    options: StepOptions,
    *,
    index: _GraphIndex | None = None,
    topologies: dict[NodeId, _ShellTopology] | None = None,
) -> list[Violation]:
    if index is None:
        index = _GraphIndex.build(graph)
    refused: list[Violation] = []

    if graph.index_space == INDEX_COMPOSITE:
        refused.append(
            Violation(
                "index-space-unplaceable",
                None,
                "composite-element space is unplaceable (BR6S-08/BR6S-23); "
                "the element numbering is never remapped onto pool ranks",
            )
        )

    for violation in check_invariants(graph):
        if options.face_mode == "facet" and violation.code in ("edge-use-pair", "orientation"):
            # Loop-segment laws are exact-mode laws; facet mode emits the
            # decoded triangle topology and checks it through the shell's
            # triangle closure (SHELL_CLOSED / ShellData.oriented).
            continue
        refused.append(
            Violation(
                VIOLATION_REFUSALS[violation.code],
                violation.node,
                violation.detail,
                violation.arc,
            )
        )

    if options.length_unit is None:
        refused.append(
            Violation(
                "unit-undetermined",
                None,
                "no model length unit is decoded (U2 0/108); pass "
                "StepOptions(length_unit=...) — never assume one",
            )
        )
    elif options.length_unit.upper() not in _UNIT_ENTITIES:
        refused.append(
            Violation(
                "unit-undetermined",
                None,
                f"unit {options.length_unit!r} has no emitted SI entity; "
                "only MM/CM/M are supported (no conversion is decoded)",
            )
        )

    bodies = [node for node in graph.nodes if node.id.kind == NODE_BODY]
    if not bodies:
        refused.append(
            Violation("body-no-shell", None, "no body node (no validated store)")
        )
    for body in bodies:
        lumps = index.children_of(ARC_BODY_LUMP, body.id)
        has_shell = any(index.children_of(ARC_LUMP_SHELL, lump) for lump in lumps)
        if not has_shell:
            refused.append(
                Violation(
                    "body-no-shell",
                    body.id,
                    "no shell attached: the store places no closed component "
                    "(BR6S-10/BR6S-12; parent of a shell is a required body)",
                )
            )

    if graph.status == "lump-undecoded":
        refused.append(
            Violation(
                "lump-undecoded",
                None,
                "GraphPolicy.derive_single_lump=False: no lump subtree (BR5-06a)",
            )
        )
    if not options.accept_assumed_lump:
        for node in graph.nodes:
            if node.id.kind == NODE_LUMP and node.provenance.export_label == "assumed":
                refused.append(
                    Violation(
                        "lump-assumed",
                        node.id,
                        "lump cardinality is an assumption (BR5-06a is a "
                        "detector negative); pass accept_assumed_lump=True to "
                        "export it anyway",
                    )
                )

    for node in graph.nodes:
        if node.provenance.export_label == "unknown" or node.status == "unknown":
            refused.append(
                Violation("unknown-node", node.id, "an unknown node never reaches a file")
            )

    if graph.completeness.excluded_faces:
        refused.append(
            Violation(
                "face-family-unread",
                None,
                f"{graph.completeness.excluded_faces} component record(s) carry "
                "a marker with no FaceNode producer (0x41/0x42, no 12B "
                "normal); the shell would be incomplete",
            )
        )

    closed: list[NodeId] = []
    for node in graph.nodes:
        if node.id.kind != NODE_SHELL or not isinstance(node.data, ShellData):
            continue
        shell = node.data
        if shell.status == SHELL_OPEN:
            refused.append(
                Violation("shell-open", node.id, "open component (BR6S-14) is not a shell")
            )
        elif shell.status == SHELL_NON_MANIFOLD:
            refused.append(
                Violation(
                    "shell-non-manifold",
                    node.id,
                    "an edge is used more than twice (BR6S-15)",
                )
            )
        else:
            closed.append(node.id)
            if not shell.oriented:
                refused.append(
                    Violation(
                        "shell-not-oriented",
                        node.id,
                        "shell is closed but inconsistently wound (BR6S-16)",
                    )
                )
        topology = _topology(graph, node.id, index=index)
        if topologies is not None:
            topologies[node.id] = topology
        incident: Counter[int] = Counter()
        for start, end in topology.edges.values():
            incident[start] += 1
            incident[end] += 1
        for vertex_index in sorted(topology.vertices):
            if incident[vertex_index] < 2:
                refused.append(
                    Violation(
                        "vertex-not-shared",
                        NodeId(NODE_VERTEX, vertex_index),
                        "a vertex reachable by fewer than two edges cannot be a "
                        "shared B-rep vertex",
                    )
                )

    if options.outer_shell is not None:
        if options.outer_shell not in closed:
            refused.append(
                Violation(
                    "shell-role-undecided",
                    options.outer_shell,
                    "outer_shell is not one of the closed shell nodes",
                )
            )
    elif len(closed) > 1:
        refused.append(
            Violation(
                "shell-role-undecided",
                None,
                f"{len(closed)} closed shells; positive signed volume does not "
                "identify a cavity (BR6S-17/18) — pass StepOptions(outer_shell=...)",
            )
        )

    for node in graph.nodes:
        if node.id.kind != NODE_FACE or not isinstance(node.data, FaceData):
            continue
        face = node.data
        if node.status in ("unplaced", "degenerate"):
            refused.append(
                Violation("face-unplaced", node.id, f"face status {node.status!r}")
            )
        if face.count_variant:
            refused.append(
                Violation(
                    "face-count-variant",
                    node.id,
                    "loop delimitation is not established (BR2-07d); the face "
                    "record cannot be represented",
                )
            )
        if face.loop_count > 1:
            refused.append(
                Violation(
                    "loop-role-undecided",
                    node.id,
                    f"{face.loop_count} loops on one face: no byte marks outer "
                    "vs inner (BR2 §3, BR2-09); refused in both face modes",
                )
            )
        if options.face_mode == "facet":
            if not face.triangles:
                refused.append(
                    Violation(
                        "face-unplaced",
                        node.id,
                        "facet mode needs at least one decoded triangle",
                    )
                )
            continue
        if face.loop_count == 0:
            refused.append(
                Violation("face-unplaced", node.id, "a face without a loop has no boundary")
            )
            continue
        if face.oriented is None:
            refused.append(
                Violation(
                    "shell-not-oriented",
                    node.id,
                    "exact mode needs a winding reading; this face has none",
                )
            )
        for loop in index.children_of(ARC_FACE_LOOP, node.id):
            loop_node = index.nodes.get(loop)
            if loop_node is None or loop_node.id.kind != NODE_LOOP:
                continue
            if getattr(loop_node.data, "closed_cycle", None) is not True:
                refused.append(
                    Violation(
                        "loop-role-undecided",
                        loop,
                        "exact mode needs a closed-cycle boundary loop; this "
                        "loop is a strip segment (BR2-16), not a boundary cycle",
                    )
                )
        if face.surface is None:
            if face.surface_disagreement:
                refused.append(
                    Violation(
                        "surface-disagreement",
                        node.id,
                        f"loops fit disagreeing surfaces {list(face.surface_labels)} "
                        "(BR4 §4)",
                    )
                )
            elif "pencil-noncyl" in face.surface_labels:
                refused.append(
                    Violation(
                        "unsupported-surface",
                        node.id,
                        "pencil-noncyl strip fit: no supported B-rep surface "
                        "(BR4 §3)",
                    )
                )
            else:
                refused.append(
                    Violation(
                        "surface-unbound",
                        node.id,
                        f"no face-level surface decision ({list(face.surface_labels) or 'ring plane failed'}); "
                        "cone/sphere fits stay loop readings (BR4 §4)",
                    )
                )
            continue
        surface = face.surface
        if surface.entity not in _SURFACE_ENTITIES:
            refused.append(
                Violation(
                    "unsupported-surface",
                    node.id,
                    f"{surface.entity} has no emitter (BR5-03a/b, BR4 §3)",
                )
            )
        elif surface.entity == "CYLINDRICAL_SURFACE":
            refused.append(
                Violation(
                    "unsupported-surface",
                    node.id,
                    "CYLINDRICAL_SURFACE is unreachable in exact mode: exact "
                    "needs a 0x4c ring and a ring's surface is the record "
                    "plane (design §4.3)",
                )
            )
        elif not _surface_emittable(surface):
            refused.append(
                Violation(
                    "unsupported-surface",
                    node.id,
                    f"{surface.entity} reading lacks its required fields",
                )
            )

    def key(violation: Violation):
        node = violation.node
        return (
            _REFUSAL_RANK.get(violation.code, len(REFUSAL_ORDER)),
            "" if node is None else node.kind,
            -1 if node is None else node.index,
            violation.detail,
        )

    unique = {
        (violation.code, violation.node, violation.arc, violation.detail): violation
        for violation in refused
    }
    return sorted(unique.values(), key=key)


def _surface_emittable(surface: SurfaceReading) -> bool:
    if surface.entity == "PLANE":
        return surface.normal is not None and surface.offset is not None
    if surface.entity == "CYLINDRICAL_SURFACE":
        return surface.axis is not None and surface.axis_point is not None and surface.radius is not None
    return False


def _add_surface(arena: StepEntityArena, surface: SurfaceReading) -> int:
    if surface.entity == "PLANE":
        normal = _normalize(tuple(surface.normal))
        if normal is None:
            raise ExportError(
                "unsupported-surface",
                "zero-length direction while emitting STEP (design §4.1)",
            )
        offset = surface.offset
        point = tuple(-offset * component for component in normal)
        try:
            return arena.plane(point, normal, point_digits=DERIVED_DIGITS)
        except (StepEntityError, ValueError) as exc:
            raise ExportError("unsupported-surface", str(exc)) from exc
    if surface.entity == "CYLINDRICAL_SURFACE":
        axis = _normalize(tuple(surface.axis))
        if axis is None:
            raise ExportError(
                "unsupported-surface",
                "zero-length direction while emitting STEP (design §4.1)",
            )
        try:
            return arena.cylindrical_surface(
                surface.axis_point, axis, surface.radius, point_digits=DERIVED_DIGITS
            )
        except (StepEntityError, ValueError) as exc:
            raise ExportError("unsupported-surface", str(exc)) from exc
    raise ExportError(
        "unsupported-surface",
        f"{surface.entity}: no emitter in the pinned subset (design §4.1)",
    )


def _add_edge(
    arena: StepEntityArena,
    start,
    end,
    start_point_ref: int,
    start_vertex_ref: int,
    end_vertex_ref: int,
) -> int:
    delta = _sub(end, start)
    direction = _normalize(delta)
    if direction is None:
        raise ExportError("face-unplaced", "zero-length edge segment (design §4.1)")
    length = math.sqrt(sum(component * component for component in delta))
    try:
        line_ref = arena.line(start_point_ref, direction, length)
        return arena.edge_curve(start_vertex_ref, end_vertex_ref, line_ref)
    except StepEntityError as exc:
        raise ExportError("face-unplaced", str(exc)) from exc


def _add_vertices(
    arena: StepEntityArena,
    topology: _ShellTopology,
    vertex_refs: dict[int, int],
    point_refs: dict[int, int],
) -> None:
    for vertex_index in sorted(topology.vertices):
        point_ref = arena.cartesian_point(topology.vertices[vertex_index])
        point_refs[vertex_index] = point_ref
        vertex_refs[vertex_index] = arena.vertex_point(point_ref)


def _add_exact_shell(
    arena: StepEntityArena,
    graph: BodyGraph,
    topology: _ShellTopology,
    *,
    nodes: dict[NodeId, Node] | None = None,
) -> int:
    if nodes is None:
        nodes = {node.id: node for node in graph.nodes}
    vertex_refs: dict[int, int] = {}
    point_refs: dict[int, int] = {}
    _add_vertices(arena, topology, vertex_refs, point_refs)
    edge_refs: dict[NodeId, int] = {}
    for edge, (start, end) in topology.edges.items():
        edge_refs[edge] = _add_edge(
            arena,
            topology.vertices[start],
            topology.vertices[end],
            point_refs[start],
            vertex_refs[start],
            vertex_refs[end],
        )
    face_refs: list[int] = []
    for face in topology.faces:
        face_node = nodes[face]
        face_data = face_node.data
        loops = topology.loops.get(face, [])
        oriented_refs = [
            arena.oriented_edge(edge_refs[edge], orientation)
            for loop in loops
            for orientation, edge in topology.loop_edges.get(loop, [])
        ]
        loop_ref = arena.edge_loop(oriented_refs)
        bound_ref = arena.face_outer_bound(loop_ref, orientation=True)
        surface_ref = _add_surface(arena, face_data.surface)
        face_refs.append(
            arena.advanced_face(
                None,
                None,
                (bound_ref,),
                surface_ref,
                same_sense=bool(face_data.oriented),
                name="",
            )
        )
    return arena.closed_shell(face_refs)


def _add_facet_shell(
    arena: StepEntityArena,
    graph: BodyGraph,
    topology: _ShellTopology,
    *,
    nodes: dict[NodeId, Node] | None = None,
) -> int:
    if nodes is None:
        nodes = {node.id: node for node in graph.nodes}
    vertex_refs: dict[int, int] = {}
    point_refs: dict[int, int] = {}
    _add_vertices(arena, topology, vertex_refs, point_refs)
    face_refs: list[int] = []
    for face in topology.faces:
        face_node = nodes[face]
        face_data = face_node.data
        for triangle_index, triangle in enumerate(face_data.triangles):
            try:
                indices = [topology.vertex_of_rank[rank] for rank in triangle]
            except KeyError as exc:
                raise ExportError(
                    "face-unplaced",
                    f"triangle corner {exc.args[0]!r} has no vertex node in "
                    f"face {face.kind}[{face.index}] (design §4.3)",
                ) from exc
            positions = [topology.vertices[index] for index in indices]
            normal = _normalize(
                _cross(_sub(positions[1], positions[0]), _sub(positions[2], positions[0]))
            )
            if normal is None:
                raise ExportError(
                    "face-unplaced",
                    f"degenerate triangle in face {face.kind}[{face.index}] (design §4.3)",
                )
            try:
                surface_ref = arena.plane(positions[0], normal)
            except (StepEntityError, ValueError) as exc:
                raise ExportError("face-unplaced", str(exc)) from exc
            oriented_refs = []
            for corner in range(3):
                a = corner
                b = (corner + 1) % 3
                edge_ref = _add_edge(
                    arena,
                    positions[a],
                    positions[b],
                    point_refs[indices[a]],
                    vertex_refs[indices[a]],
                    vertex_refs[indices[b]],
                )
                oriented_refs.append(arena.oriented_edge(edge_ref, True))
            loop_ref = arena.edge_loop(oriented_refs)
            bound_ref = arena.face_outer_bound(loop_ref, orientation=True)
            name = f"facet[{triangle_index}] derived_from {face.kind}[{face.index}]"
            face_refs.append(
                arena.advanced_face(
                    None,
                    None,
                    (bound_ref,),
                    surface_ref,
                    same_sense=True,
                    name=name,
                )
            )
    return arena.closed_shell(face_refs)


def _description(options: StepOptions) -> str:
    if options.face_mode == "facet":
        return (
            "BR6 topology graph (docs/agents/br6-graph-design.md §4.5); "
            "face mode facet; decoded-triangle tessellation, not an exact B-rep"
        )
    return (
        "BR6 topology graph (docs/agents/br6-graph-design.md §4.5); "
        "face mode exact; edges are tessellation loop segments, not exact "
        "B-rep curves"
    )


def _render(
    graph: BodyGraph,
    options: StepOptions,
    header: StepHeader,
    *,
    index: _GraphIndex | None = None,
    topologies: dict[NodeId, _ShellTopology] | None = None,
) -> StepExport:
    if index is None:
        index = _GraphIndex.build(graph)
    annotations = list(graph.annotations)
    unit = options.length_unit.upper()
    arena = StepEntityArena(
        header.name,
        length_unit=unit,
        point_digits=POOL_DIGITS,
        derived_digits=DERIVED_DIGITS,
        intern=False,
    )
    arena.comment(
        f"UNIT: caller-supplied {unit}; no model unit system decoded (U2 0/108)"
    )
    arena.emit_subset_context()
    annotations.append(
        f"units: caller-supplied {unit} (no measured model unit); "
        "uncertainty 1.E-7 in that unit"
    )
    annotations.append(
        "plane placement location -d*n is derived from the record plane equation (BR2-10)"
    )
    if options.face_mode == "exact":
        annotations.append(
            "exact mode: edges are loop segments of the decoded loops, never "
            "B-rep curves (BR3 §4)"
        )
    if (
        graph.completeness.excluded_faces
        or graph.completeness.excluded_shells
        or graph.completeness.face_unplaced
        or graph.completeness.unknown
    ):
        annotations.append(
            "unsupported: "
            f"excluded_faces={graph.completeness.excluded_faces}, "
            f"excluded_shells={graph.completeness.excluded_shells}, "
            f"face_unplaced={graph.completeness.face_unplaced}, "
            f"unknown={graph.completeness.unknown} record(s) are not represented"
        )

    closed = [
        node.id
        for node in graph.nodes
        if node.id.kind == NODE_SHELL
        and isinstance(node.data, ShellData)
        and node.data.status == SHELL_CLOSED
    ]
    outer = options.outer_shell if options.outer_shell is not None else closed[0]
    voids = [shell for shell in closed if shell != outer]
    shell_refs: dict[NodeId, int] = {}
    for shell in closed:
        topology = (
            topologies[shell]
            if topologies is not None and shell in topologies
            else _topology(graph, shell, index=index)
        )
        if options.face_mode == "exact":
            shell_refs[shell] = _add_exact_shell(arena, graph, topology, nodes=index.nodes)
        else:
            shell_refs[shell] = _add_facet_shell(arena, graph, topology, nodes=index.nodes)
    if voids:
        arena.brep_with_voids(
            shell_refs[outer],
            (shell_refs[shell] for shell in voids),
            oriented_voids=False,
        )
    else:
        arena.manifold_solid_brep(shell_refs[outer])

    text = arena.render(
        description=_description(options),
        file_name=header.name,
        time_stamp=header.time_stamp,
        schema=options.schema,
        product_structure=False,
        preprocessor="catpart brep graph",
        originating_system="catpart",
        compact=True,
    )
    return StepExport(
        text=text,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        entity_counts=arena.counts(),
        annotations=tuple(annotations),
        refused=(),
    )


def render_step(
    graph: BodyGraph,
    *,
    options: StepOptions = StepOptions(),
    header: StepHeader | None = None,
) -> StepExport:
    """Render the graph's closed shells as an ISO 10303-21 text.

    ``strict=True`` (the default) raises ``ExportError`` on the first
    refusal; ``strict=False`` returns an empty-text export carrying the
    full ``refused`` tuple. A refused graph never yields text.
    """
    if options.schema not in ("AP203", "AP214"):
        raise ValueError(f"schema {options.schema!r}: expected 'AP203' or 'AP214'")
    if options.face_mode not in ("exact", "facet"):
        raise ValueError(f"face_mode {options.face_mode!r}: expected 'exact' or 'facet'")
    index = _GraphIndex.build(graph)
    topologies: dict[NodeId, _ShellTopology] = {}
    refused = _refusals(graph, options, index=index, topologies=topologies)
    if refused:
        if options.strict:
            raise ExportError(refused[0].code, refused[0].detail)
        return StepExport(
            text="",
            sha256=hashlib.sha256(b"").hexdigest(),
            entity_counts={},
            annotations=tuple(graph.annotations),
            refused=tuple(refused),
        )
    return _render(
        graph,
        options,
        header or StepHeader(),
        index=index,
        topologies=topologies,
    )


def write_step(
    graph: BodyGraph,
    path,
    *,
    options: StepOptions = StepOptions(),
    header: StepHeader | None = None,
) -> StepExport:
    """Render then write ``path`` (nothing is written for a refused graph)."""
    export = render_step(graph, options=options, header=header)
    try:
        Path(path).write_text(export.text, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise ExportError("io-error", f"{path}: {exc}") from exc
    return export
