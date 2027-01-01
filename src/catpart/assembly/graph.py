"""Assembly graph: products, parts, instances, constraints and versions.

The graph is a JSON document (schema ``assembly-graph-v1``) built from one
``.CATProduct`` entry point:

- **nodes** are the product and part *files* reached from the root, each
  with its local bbox (parts, when the mesh exports), its world-space bbox
  (union over every occurrence, composed through the instance transforms)
  and its instance count;
- **edges** are the instance relations decoded by the committed product
  walk (``fixtures_assembly.read_product_structure`` for one document,
  ``resolve_owned_assembly`` for the V5R26 name-table ownership law).  Each
  edge carries the instance name, the referenced part number, a row-major
  4x4 transform in mm, the transform source label and the placement
  status.  An undecodable placement keeps the edge with a null transform --
  never an invented identity;
- **constraints** are attached to the product that carries them, typed by
  the measured vocabulary (:mod:`catpart.assembly.constraints`), with
  adjacent numeric parameters labelled ``candidate`` and ``operands``
  explicitly null (documented negative);
- **cycles** are back references in the product tree, recorded and cut;
- **unresolved** references are listed explicitly (missing file, ambiguous
  file, shared CATPart, empty-mesh part, undecodable placement, cycle,
  unreadable file, depth/expansion limit) -- an instance is never dropped
  silently;
- **instance_counts** is the multiplicity of every node in the flattened
  assembly (a part used N times appears N times).

Composition follows the W9 convention ``assembly = t + R @ local`` in
millimetres (:mod:`catpart.assembly.transforms`).

Two version operations live here too:

- :func:`flatten` -- the leaves of the graph as ``(part, world transform)``
  records, one per occurrence path;
- :func:`diff_graphs` -- a deterministic structured diff of two graphs:
  instances added/removed/moved (with the pose delta), parts replaced and
  constraint changes.

Everything is deterministic (sorted file index, document order preserved,
nodes and records sorted on output) and fail-closed: a malformed placement
or an undecodable part is a labelled unresolved record, never a silent
identity or a dropped instance.

CLI: ``python -m catpart.assembly FILE [--json]``.
"""

from __future__ import annotations

import collections
import copy
import dataclasses
import json
import math
import mmap
import struct
from pathlib import Path
from typing import Any

import catpart.fixtures_assembly as fa
from catpart.assembly.constraints import (
    DICTIONARY_ID,
    OFFSET_DICTIONARY_ID,
    TARGETS_DICTIONARY_ID,
    constraint_kind,
    constraint_unit,
    operands_reason,
)
from catpart.assembly.resolve import (
    EXACT,
    IDENTITY_SCAN_BYTES,
    Resolver,
    identity_names,
)
from catpart.assembly.transforms import (
    IDENTITY,
    matmul,
    pose_delta,
    pose_to_matrix,
    transform_bbox,
    union_bbox,
)
from catpart.geometry.errors import ExportError
from catpart.geometry.export import export_mesh_with_faces
from catpart.parametric.spec_tree import extended_names, framed_names
from catpart.schema import load_schema
from catpart.schema.validate import validate as _validate_schema

#: Version of the committed schema (``src/catpart/schema/assembly-graph-v1.json``).
SCHEMA_VERSION = 1
SCHEMA_NAME = "assembly-graph-v1"

#: Product-tree depth bound (a corpus cycle is cut by the visiting set first).
DEFAULT_MAX_DEPTH = 64
#: Occurrence bound of the flattened expansion (shared subassemblies expand
#: per occurrence; a pathological DAG stops here with a labelled limit).
MAX_OCCURRENCES = 200_000
#: A pose delta is "moved" above these thresholds (floating-point noise).
POSE_EPS_MM = 1e-6
POSE_EPS_DEG = 1e-6
#: Adjacent numeric parameter window after a constraint name, bounded by the
#: next framed name (dyn-22's +/-256 B context).
PARAMETER_WINDOW = 256
#: At most this many adjacent values per constraint record.
MAX_PARAMETERS = 4

NODE_PRODUCT = "product"
NODE_PART = "part"

#: Unresolved-reference taxonomy.  ``shared-part`` is not a failure: the part
#: is reachable from several parents and stays in the graph (instance counts
#: carry the multiplicity); the record makes the sharing visible.
UNRESOLVED_KINDS = (
    "missing-file",
    "ambiguous-file",
    "shared-part",
    "empty-mesh",
    "undecodable-placement",
    "cycle-reference",
    "unreadable-file",
    "walk-error",
    "depth-limit",
    "expansion-limit",
)


class AssemblyGraphError(Exception):
    """A graph could not be built or does not satisfy its schema."""


@dataclasses.dataclass(frozen=True)
class AssemblyGraph:
    """A validated assembly-graph document.

    ``document`` is the plain JSON value (``to_dict`` returns a copy), so the
    graph is JSON-serialisable by construction and every consumer can treat
    it as data.
    """

    document: dict[str, Any]

    @classmethod
    def from_dict(cls, document: dict[str, Any], *, check: bool = True) -> AssemblyGraph:
        """Wrap ``document``, validating it against the committed schema."""
        if check:
            validate_assembly_graph(document)
        return cls(copy.deepcopy(document))

    def to_dict(self) -> dict[str, Any]:
        """A copy of the JSON document."""
        return copy.deepcopy(self.document)

    def to_json(self, *, indent: int = 2) -> str:
        """Deterministic JSON text (sorted keys, no NaN/Infinity)."""
        return json.dumps(
            self.document, indent=indent, sort_keys=True, allow_nan=False
        ) + "\n"

    @property
    def root(self) -> str:
        return self.document["root"]

    @property
    def nodes(self) -> list[dict]:
        return self.document["nodes"]

    @property
    def edges(self) -> list[dict]:
        return self.document["edges"]

    @property
    def constraints(self) -> list[dict]:
        return self.document["constraints"]

    @property
    def cycles(self) -> list[dict]:
        return self.document["cycles"]

    @property
    def unresolved(self) -> list[dict]:
        return self.document["unresolved"]

    @property
    def instance_counts(self) -> list[dict]:
        return self.document["instance_counts"]

    @property
    def stats(self) -> dict:
        return self.document["stats"]


def validate_assembly_graph(document: dict[str, Any]) -> None:
    """Validate ``document`` against ``assembly-graph-v1`` (raises on failure).

    Raises :class:`AssemblyGraphError` wrapping the schema/validation error so
    callers see one fail-closed surface.
    """
    from catpart.schema.validate import SchemaError, ValidationError

    try:
        _validate_schema(document, load_schema(SCHEMA_NAME))
    except (SchemaError, ValidationError) as exc:
        raise AssemblyGraphError(f"assembly-graph-v1: {exc}") from exc


# ---------------------------------------------------------------------------
# File resolution
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class _Candidate:
    path: Path
    kind: str  # NODE_PRODUCT | NODE_PART


@dataclasses.dataclass(frozen=True)
class _Resolution:
    status: str  # "resolved" | "missing-file" | "ambiguous-file"
    candidate: _Candidate | None = None
    detail: str = ""


class _FileIndex:
    """Case-insensitive stem index of the products and parts under one root.

    The scan is sorted, so the candidate lists (and the ambiguity verdicts)
    are deterministic.  Resolution is exact-stem first; a mismatch goes
    through the documented normalisation ladder of
    :mod:`catpart.assembly.resolve`, which resolves only a unique candidate
    and never guesses.  With ``identity`` the ladder is followed by the
    opt-in identity tier (dyn-56), whose document index is read lazily.
    """

    def __init__(self, root: Path, *, max_stage: int = 4,
                 identity: bool = False) -> None:
        self.root = root
        self.by_stem: dict[str, list[_Candidate]] = collections.defaultdict(list)
        paths: list[str] = []
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            suffix = path.suffix.lower()
            if suffix == ".catproduct":
                kind = NODE_PRODUCT
            elif suffix == ".catpart":
                kind = NODE_PART
            else:
                continue
            self.by_stem[path.stem.lower()].append(_Candidate(path, kind))
            paths.append(path.relative_to(root).as_posix())
        self.paths = paths
        self._resolver = Resolver(
            paths,
            max_stage=max_stage,
            identity_loader=self._identity_names if identity else None,
        )

    def _identity_names(self) -> dict[str, list[str]]:
        """Attested identity names of every indexed document, by relative path.

        One bounded prefix read per file (:data:`IDENTITY_SCAN_BYTES`): the
        identity block and the root property records live at the head of the
        container, so a full-file scan is never needed.
        """
        mapping: dict[str, list[str]] = {}
        for rel in self.paths:
            try:
                with open(self.root / rel, "rb") as fh:
                    data = fh.read(IDENTITY_SCAN_BYTES)
            except OSError:
                continue
            names = identity_names(data)
            if names:
                mapping[rel] = names
        return mapping

    def rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def resolve(self, reference: str) -> _Resolution:
        resolution = self._resolver.resolve(reference)
        if resolution.candidate is not None:
            path = self.root / resolution.candidate
            kind = NODE_PRODUCT if path.suffix.lower() == ".catproduct" else NODE_PART
            detail = (
                ""
                if resolution.status == EXACT
                else f"normalised by {resolution.rule}: "
                     f"{reference!r} -> {resolution.candidate!r}"
            )
            return _Resolution("resolved", _Candidate(path, kind), detail)
        status = (
            "ambiguous-file" if resolution.status == "ambiguous" else "missing-file"
        )
        return _Resolution(status, detail=resolution.detail)


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------


def _node_id(kind: str, rel: str) -> str:
    return f"{kind}:{rel}"


def _bbox_dict(raw: dict | None) -> dict | None:
    if not raw:
        return None
    return {"min": [float(v) for v in raw["min"]], "max": [float(v) for v in raw["max"]]}


class _Builder:
    """One graph build: the walk, the nodes/edges, and the derived bboxes."""

    def __init__(self, index: _FileIndex, *, resolve_parts: bool, max_depth: int) -> None:
        self.index = index
        self.resolve_parts = resolve_parts
        self.max_depth = max_depth
        self.nodes: dict[str, dict] = {}
        self.edges: list[dict] = []
        self.constraints: list[dict] = []
        self.unresolved: list[dict] = []
        self.cycles: list[dict] = []
        self.out_edges: dict[str, list[dict]] = collections.defaultdict(list)
        self.in_edges: dict[str, list[dict]] = collections.defaultdict(list)
        self._edge_seq = 0
        self._part_cache: dict[str, dict] = {}
        self._product_docs: dict[str, bytes] | None = None
        self._parse_cache = fa.ProductDocCache()
        self._owned_rows_cache: dict[str, list[dict] | None] = {}
        self._constraint_seq: dict[tuple[str, str], int] = collections.Counter()
        self._cycle_keys: set[tuple[str, ...]] = set()
        self._local_cache: dict[str, dict | None] = {}
        self._occurrences: collections.Counter = collections.Counter()
        self._world: dict[str, dict | None] = {}
        self._expansion_limited = False
        self._walked: set[str] = set()
        self.root_id = ""

    # -- nodes and edges ---------------------------------------------------

    def _add_node(self, node_id: str, kind: str, name: str, file_kind: str,
                  rel: str, depth: int) -> dict:
        node = self.nodes.get(node_id)
        if node is None:
            node = {
                "id": node_id,
                "kind": kind,
                "name": name,
                "file": rel,
                "file_kind": file_kind,
                "depth": depth,
                "instances": 0,
                "bbox": None,
                "world_bbox": None,
                "mesh": None,
                "warnings": [],
            }
            self.nodes[node_id] = node
        return node

    def _add_edge(self, parent_id: str, child_id: str | None, instance_name: str,
                  part_number: str, placement_status: str, transform: list | None,
                  transform_source: str, depth: int, *, cycle: bool = False) -> dict:
        matrix = None
        if transform is not None:
            try:
                matrix = list(pose_to_matrix(transform))
            except ValueError:
                matrix = None
                transform_source = transform_source + ":invalid"
        self._edge_seq += 1
        edge = {
            "id": f"edge:{self._edge_seq:06d}",
            "parent": parent_id,
            "child": child_id,
            "instance_name": instance_name,
            "part_number": part_number,
            "placement_status": placement_status,
            "transform": matrix,
            "transform_source": transform_source,
            "scale": 1.0,
            "unit": "mm",
            "depth": depth,
            "cycle": cycle,
        }
        self.edges.append(edge)
        self.out_edges[parent_id].append(edge)
        if child_id is not None:
            self.in_edges[child_id].append(edge)
        return edge

    def _add_unresolved(self, kind: str, parent: str | None, reference: str,
                        detail: str) -> None:
        self.unresolved.append(
            {"kind": kind, "parent": parent, "reference": reference, "detail": detail}
        )

    # -- product documents -------------------------------------------------

    def _docs(self) -> dict[str, bytes]:
        """Every unambiguous CATProduct under the search root, by stem.

        This is the document set of the W9 ownership walk
        (``resolve_owned_assembly``): its connector-frame census spans every
        document of the set, so the set must be complete to reproduce the
        committed poses.  Ambiguous stems (two products with one stem) are
        left out; a reference to them is already reported ``ambiguous-file``.
        """
        if self._product_docs is None:
            docs: dict[str, bytes] = {}
            for _stem_lower, candidates in sorted(self.index.by_stem.items()):
                products = [c for c in candidates if c.kind == NODE_PRODUCT]
                if len(products) != 1:
                    continue
                path = products[0].path
                try:
                    docs[path.stem] = path.read_bytes()
                except OSError:
                    continue
            self._product_docs = docs
        return self._product_docs

    def _product_cache_key(self, node_id: str, path: Path) -> str:
        """Stem key matching `_docs()` for unambiguous products, else `node_id`."""
        products = [
            c for c in self.index.by_stem.get(path.stem.lower(), [])
            if c.kind == NODE_PRODUCT
        ]
        if len(products) == 1 and products[0].path == path:
            return path.stem
        return node_id

    def _resolve_child_product(self, name: str) -> str | None:
        """Resolve `name` through the full file index, returning its product
        stem only when it resolves uniquely to an unambiguous CATProduct."""
        resolution = self.index.resolve(name)
        if (
            resolution.status != "resolved"
            or resolution.candidate is None
            or resolution.candidate.kind != NODE_PRODUCT
        ):
            return None
        path = resolution.candidate.path
        products = [
            c for c in self.index.by_stem.get(path.stem.lower(), [])
            if c.kind == NODE_PRODUCT
        ]
        if len(products) == 1 and products[0].path == path:
            return path.stem
        return None

    def _owned_rows(self, path: Path) -> list[dict] | None:
        """The name-table walk rows of one product, or None if it does not walk."""
        stem = path.stem
        if stem in self._owned_rows_cache:
            return self._owned_rows_cache[stem]
        docs = self._docs()
        rows: list[dict] | None = None
        if stem in docs:
            try:
                rows = fa.resolve_owned_assembly(
                    stem,
                    docs,
                    cache=self._parse_cache,
                    direct_only=True,
                    resolve_product=self._resolve_child_product,
                )["instances"]
            except Exception as exc:  # a malformed product must not stop the graph
                self._add_unresolved(
                    "walk-error", _node_id(NODE_PRODUCT, self.index.rel(path)),
                    stem, f"{type(exc).__name__}: {exc}"[:200],
                )
        self._owned_rows_cache[stem] = rows
        return rows

    # -- parts -------------------------------------------------------------

    def _decode_part(self, path: Path) -> dict:
        """Mesh summary of one CATPart: bbox + status, cached per build."""
        key = str(path)
        if key in self._part_cache:
            return self._part_cache[key]
        result: dict[str, Any]
        try:
            with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
                summary = export_mesh_with_faces(data)[0]
        except ExportError as exc:
            result = {
                "status": "empty",
                "detail": f"{exc.error_class}: {exc.detail}"[:300],
            }
        except MemoryError:
            raise
        except Exception as exc:  # one broken part never aborts the assembly
            result = {
                "status": "unreadable",
                "detail": f"{type(exc).__name__}: {exc}"[:300],
            }
        else:
            bbox = _bbox_dict(summary.get("bounding_box"))
            vertices = int(summary.get("vertex_count") or 0)
            triangles = int(summary.get("triangle_count") or 0)
            if bbox is None or vertices == 0:
                result = {
                    "status": "empty",
                    "detail": (
                        f"mesh export produced {vertices} vertices / "
                        f"{triangles} triangles; no bounding box"
                    ),
                }
            else:
                result = {
                    "status": "triangles" if triangles else "vertices-only",
                    "vertices": vertices,
                    "triangles": triangles,
                    "bbox": bbox,
                }
        self._part_cache[key] = result
        return result

    def _add_part(self, node_id: str, path: Path, depth: int) -> None:
        node = self._add_node(
            node_id, NODE_PART, path.stem, "CATPart", self.index.rel(path), depth
        )
        if not self.resolve_parts:
            if node["mesh"] is None:
                node["mesh"] = {
                    "status": "not-resolved", "vertices": 0, "triangles": 0,
                    "source": "resolve-parts-disabled",
                }
            return
        decoded = self._decode_part(path)
        status = decoded["status"]
        if status in ("triangles", "vertices-only"):
            node["bbox"] = decoded["bbox"]
            node["mesh"] = {
                "status": status,
                "vertices": decoded["vertices"],
                "triangles": decoded["triangles"],
                "source": "mesh-export",
            }
        else:
            kind = "empty-mesh" if status == "empty" else "unreadable-file"
            node["mesh"] = {
                "status": status,
                "vertices": 0,
                "triangles": 0,
                "source": decoded["detail"],
            }
            self._add_unresolved(kind, node_id, path.stem, decoded["detail"])

    # -- constraints -------------------------------------------------------

    def _collect_constraints(self, node_id: str, data: bytes) -> None:
        names = list(framed_names(data))
        merged: list[tuple[int, int, str]] = [
            (offset, length, run.decode("ascii", "replace"))
            for offset, length, run in names
        ]
        extended = list(extended_names(data, names))
        if extended:
            merged.extend(
                (offset, length, text)
                for offset, length, _run, text in extended
            )
            merged.sort(key=lambda entry: entry[0])
        for index, (offset, length, name) in enumerate(merged):
            kind = constraint_kind(name) if fa.DOT_SHAPE.match(name) else ""
            if not kind:
                continue
            end = offset + length - 1
            limit = (
                merged[index + 1][0]
                if index + 1 < len(merged)
                else len(data)
            )
            limit = min(len(data), max(limit, end), end + PARAMETER_WINDOW)
            parameters = self._adjacent_parameters(data, end, limit, kind)
            occurrence = self._constraint_seq[(node_id, name)]
            self._constraint_seq[(node_id, name)] += 1
            self.constraints.append({
                "product": node_id,
                "name": name,
                "kind": kind,
                "occurrence": occurrence,
                "offset": offset,
                "parameters": parameters,
                "operands": None,
                "operands_reason": operands_reason(),
                "dictionary_id": DICTIONARY_ID,
                "targets_dictionary_id": TARGETS_DICTIONARY_ID,
                "offset_dictionary_id": OFFSET_DICTIONARY_ID,
                "confidence": "candidate",
            })

    @staticmethod
    def _adjacent_parameters(data: bytes, start: int, limit: int, kind: str) -> list[dict]:
        """Plausible ``e6 <f64le>`` values in ``[start, limit)``, bounded and deduped."""
        parameters: list[dict] = []
        seen: set[int] = set()
        pos = data.find(b"\xe6", start, limit)
        while pos >= 0 and len(parameters) < MAX_PARAMETERS:
            if pos not in seen and pos + 9 <= limit:
                value = struct.unpack_from("<d", data, pos + 1)[0]
                if math.isfinite(value) and 1e-9 < abs(value) < 1e7:
                    seen.add(pos)
                    parameters.append({
                        "name": "value",
                        "value": value,
                        "unit": constraint_unit(kind),
                        "source": "e6-f64-adjacent",
                        "confidence": "candidate",
                    })
            pos = data.find(b"\xe6", pos + 1, limit)
        return parameters

    # -- the walk ----------------------------------------------------------

    def build(self, root_path: Path) -> str:
        rel = self.index.rel(root_path)
        self.root_id = _node_id(NODE_PRODUCT, rel)
        self._add_node(self.root_id, NODE_PRODUCT, root_path.stem, "CATProduct", rel, 0)
        self._walk_product(self.root_id, root_path, 0, ())
        return self.root_id

    def _walk_product(self, node_id: str, path: Path, depth: int,
                      stack: tuple[str, ...]) -> None:
        node = self.nodes[node_id]
        if node_id in self._walked:
            return
        if depth > self.max_depth:
            self._add_unresolved(
                "depth-limit", node_id, path.stem, f"depth {depth} > {self.max_depth}"
            )
            return
        self._walked.add(node_id)
        visiting = stack + (node_id,)
        cache_key = self._product_cache_key(node_id, path)
        if self._product_docs is not None and cache_key in self._product_docs:
            data = self._product_docs[cache_key]
        else:
            try:
                data = path.read_bytes()
            except OSError as exc:
                self._add_unresolved(
                    "unreadable-file", node_id, path.stem,
                    f"{type(exc).__name__}: {exc}"[:200],
                )
                return
        parsed_ok = False
        try:
            document = fa.read_product_structure(
                data, cache=self._parse_cache, cache_key=cache_key
            )
            instances = document["instances"]
            warnings = document.get("warnings", [])
            parsed_ok = True
        except Exception as exc:  # a malformed product stays a node
            instances = []
            warnings = [{
                "class": "walk-error",
                "detail": f"{type(exc).__name__}: {exc}"[:200],
            }]
            self._add_unresolved(
                "walk-error", node_id, path.stem,
                f"{type(exc).__name__}: {exc}"[:200],
            )
        for warning in warnings:
            node["warnings"].append(
                {"class": str(warning.get("class", "")),
                 "detail": str(warning.get("detail", ""))[:400]}
            )

        if parsed_ok:
            name_table = self._parse_cache.table_for(cache_key, data)
            if name_table is not None:
                rows = self._owned_rows(path)
                if rows is not None:
                    # Only this document's own children: own(D) attribution is
                    # applied by the walker; deeper rows belong to child products.
                    instances = [row for row in rows if row.get("parent_index") is None]

        self._collect_constraints(node_id, data)
        for inst in instances:
            self._add_instance(node_id, inst, depth, visiting)

    def _add_instance(self, parent_id: str, inst: dict, depth: int,
                      visiting: tuple[str, ...]) -> None:
        instance_name = str(inst.get("instance_name") or "")
        part_number = str(inst.get("part_number") or "")
        placement = str(inst.get("placement_status") or "undecodable")
        transform = inst.get("transform")
        source = f"walk:{inst.get('pairing_rule') or 'unknown'}:{placement}"

        resolution = self.index.resolve(part_number)
        child_id: str | None = None
        if resolution.status == "resolved" and resolution.candidate is not None:
            candidate = resolution.candidate
            rel = self.index.rel(candidate.path)
            if candidate.kind == NODE_PRODUCT:
                child_id = _node_id(NODE_PRODUCT, rel)
                self._add_node(
                    child_id, NODE_PRODUCT, candidate.path.stem, "CATProduct", rel,
                    depth + 1,
                )
                cycle = child_id in visiting
                self._add_edge(
                    parent_id, child_id, instance_name, part_number, placement,
                    transform, source, depth + 1, cycle=cycle,
                )
                if cycle:
                    self._record_cycle(visiting, child_id)
                    self._add_unresolved(
                        "cycle-reference", parent_id, instance_name,
                        f"{child_id} is already on the walk stack",
                    )
                else:
                    self._walk_product(child_id, candidate.path, depth + 1, visiting)
            else:
                child_id = _node_id(NODE_PART, rel)
                self._add_edge(
                    parent_id, child_id, instance_name, part_number, placement,
                    transform, source, depth + 1,
                )
                self._add_part(child_id, candidate.path, depth + 1)
        else:
            self._add_edge(
                parent_id, None, instance_name, part_number, placement,
                transform, source, depth + 1,
            )
            self._add_unresolved(
                resolution.status, parent_id, instance_name or part_number,
                resolution.detail or f"part number {part_number!r} not found",
            )

        if transform is None:
            self._add_unresolved(
                "undecodable-placement", parent_id, instance_name,
                f"placement {placement!r}: no transform was decoded "
                "(never an identity fallback)",
            )

    def _record_cycle(self, visiting: tuple[str, ...], child_id: str) -> None:
        start = visiting.index(child_id)
        nodes = tuple(visiting[start:] + (child_id,))
        key = _canonical_cycle(nodes)
        if key in self._cycle_keys:
            return
        self._cycle_keys.add(key)
        self.cycles.append({"nodes": list(nodes)})

    # -- derived quantities ------------------------------------------------

    def _local_bbox(self, node_id: str, visiting: frozenset[str] = frozenset()) -> dict | None:
        node = self.nodes[node_id]
        if node["kind"] == NODE_PART:
            return node["bbox"]
        if node_id in self._local_cache:
            return self._local_cache[node_id]
        if node_id in visiting:  # cycle back edge: cut
            return None
        total: dict | None = None
        for edge in self.out_edges.get(node_id, []):
            if edge["cycle"] or edge["transform"] is None or edge["child"] is None:
                continue
            child_bbox = self._local_bbox(edge["child"], visiting | {node_id})
            total = union_bbox(total, transform_bbox(edge["transform"], child_bbox))
        self._local_cache[node_id] = total
        return total

    def _expand(self) -> None:
        count = 0

        def visit(node_id: str, world: tuple | None, visiting: frozenset[str]) -> None:
            nonlocal count
            count += 1
            if count > MAX_OCCURRENCES:
                self._expansion_limited = True
                return
            self._occurrences[node_id] += 1
            local = self._local_bbox(node_id)
            if world is not None and local is not None:
                self._world[node_id] = union_bbox(
                    self._world.get(node_id), transform_bbox(world, local)
                )
            for edge in self.out_edges.get(node_id, []):
                if edge["cycle"] or edge["child"] is None:
                    continue
                child = edge["child"]
                if child in visiting:
                    continue
                child_world = (
                    matmul(world, edge["transform"])
                    if world is not None and edge["transform"] is not None
                    else None
                )
                visit(child, child_world, visiting | {child})

        visit(self.root_id, IDENTITY, frozenset({self.root_id}))
        if self._expansion_limited:
            self._add_unresolved(
                "expansion-limit", self.root_id, self.nodes[self.root_id]["name"],
                f"flattened expansion exceeded {MAX_OCCURRENCES} occurrences; "
                "the remaining branches are cut",
            )

    def _shared_part_records(self) -> None:
        for child_id in sorted(self.in_edges):
            node = self.nodes[child_id]
            if node["kind"] != NODE_PART:
                continue
            parents = sorted({edge["parent"] for edge in self.in_edges[child_id]})
            if len(parents) < 2:
                continue
            first = parents[0]
            for parent in parents[1:]:
                self._add_unresolved(
                    "shared-part", parent, node["name"],
                    f"{child_id} is also referenced from {first}; the part node "
                    "is kept once and every instance is counted",
                )

    # -- the document ------------------------------------------------------

    def document(self, source: dict) -> dict:
        self._expand()
        self._shared_part_records()
        for node_id, node in self.nodes.items():
            node["instances"] = self._occurrences.get(node_id, 0)
            node["world_bbox"] = self._world.get(node_id)
            node["warnings"].sort(key=lambda w: (w["class"], w["detail"]))
        nodes = [self.nodes[node_id] for node_id in sorted(self.nodes)]
        edges = sorted(
            self.edges,
            key=lambda e: (e["parent"], e["depth"], e["instance_name"],
                           e["child"] or "", e["id"]),
        )
        constraints = sorted(
            self.constraints,
            key=lambda c: (c["product"], c["offset"], c["name"]),
        )
        unresolved_sorted = sorted(
            self.unresolved,
            key=lambda u: (u["kind"], u["parent"] or "", u["reference"], u["detail"]),
        )
        seen_unresolved: set[tuple] = set()
        unresolved: list[dict] = []
        for record in unresolved_sorted:
            key = (record["kind"], record["parent"], record["reference"], record["detail"])
            if key in seen_unresolved:
                continue
            seen_unresolved.add(key)
            unresolved.append(record)
        cycles = sorted(self.cycles, key=lambda c: tuple(c["nodes"]))
        counts = [
            {"node": node_id, "count": self._occurrences[node_id]}
            for node_id in sorted(self._occurrences)
        ]
        stats = {
            "nodes": len(nodes),
            "products": sum(1 for n in nodes if n["kind"] == NODE_PRODUCT),
            "parts": sum(1 for n in nodes if n["kind"] == NODE_PART),
            "edges": len(edges),
            "leaves": sum(1 for n in nodes if n["kind"] == NODE_PART
                          and n["instances"] > 0),
            "instance_total": sum(self._occurrences.values()),
            "constraints": len(constraints),
            "cycles": len(cycles),
            "unresolved": len(unresolved),
        }
        return {
            "schema_version": SCHEMA_VERSION,
            "root": self.root_id,
            "source": source,
            "nodes": nodes,
            "edges": edges,
            "constraints": constraints,
            "cycles": cycles,
            "unresolved": unresolved,
            "instance_counts": counts,
            "stats": stats,
        }


def _canonical_cycle(nodes: tuple[str, ...]) -> tuple[str, ...]:
    """Rotation-canonical cycle key (the smallest rotation, direction kept)."""
    body = nodes[:-1] if len(nodes) > 1 and nodes[0] == nodes[-1] else nodes
    if not body:
        return nodes
    rotations = [body[i:] + body[:i] for i in range(len(body))]
    return min(rotations)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _catpart_assembly_error_detail(path: Path) -> str:
    """Return plain-language guidance for ``.CATPart`` assembly graph attempts."""
    return (
        f"{path.name} is a .CATPart part file, which contains part geometry "
        "rather than an assembly structure; run `cardis inspect` to inspect "
        "the part or `cardis export` to export its mesh instead"
    )


def build_assembly_graph(
    product_path: str | Path,
    *,
    resolve_parts: bool = True,
    max_depth: int = DEFAULT_MAX_DEPTH,
    resolution: str = "normalised",
) -> AssemblyGraph:
    """Build the assembly graph of one ``.CATProduct``.

    ``product_path`` is the root product; every product and part whose stem
    matches a reference is resolved from the root's directory subtree
    (case-insensitive, exact stem, ambiguity is an explicit unresolved
    record).  With ``resolve_parts`` false the part meshes are not decoded
    (no bbox), which keeps the walk cheap for structure-only questions.

    ``resolution`` selects the file-resolution ladder of
    :mod:`catpart.assembly.resolve`: ``"normalised"`` (default) applies the
    documented normalisation stages and resolves only a unique candidate;
    ``"exact"`` reproduces the pre-dyn-46 stem-exact behaviour (used by the
    triage evaluation to measure before/after on the same walk); ``"identity"``
    is the normalised ladder followed by the opt-in identity tier (the CATIA
    identity-block document name and the root PartNumber/document name of the
    specification tree), which also resolves only a unique candidate.

    Raises :class:`InputValidationError` when ``product_path`` is unreadable,
    truncated, not a CATIA V5 container, or a ``.CATPart`` file
    (``unsupported-part-file``), ``ValueError`` for an invalid ``resolution``
    or negative ``max_depth``, and :class:`AssemblyGraphError` when the built
    document violates the committed schema.
    """
    if resolution not in ("exact", "normalised", "identity"):
        raise ValueError(
            "resolution must be 'exact', 'normalised' or 'identity', "
            f"got {resolution!r}"
        )
    if isinstance(max_depth, bool) or not isinstance(max_depth, int) or max_depth < 0:
        raise ValueError(f"max_depth must be a non-negative integer, got {max_depth!r}")
    root = Path(product_path)
    from catpart._cli_contract import (
        ERROR_UNSUPPORTED_PART,
        InputValidationError,
        is_catpart_file,
        validate_catia_file,
    )

    validate_catia_file(root)
    if is_catpart_file(root):
        raise InputValidationError(
            ERROR_UNSUPPORTED_PART,
            _catpart_assembly_error_detail(root),
        )
    index = _FileIndex(
        root.parent,
        max_stage=0 if resolution == "exact" else 4,
        identity=resolution == "identity",
    )
    builder = _Builder(index, resolve_parts=resolve_parts, max_depth=max_depth)
    builder.build(root)
    source = {
        "product_path": str(root),
        "search_root": str(index.root),
        "resolve_parts": resolve_parts,
        "max_depth": max_depth,
    }
    document = builder.document(source)
    try:
        validate_assembly_graph(document)
    except AssemblyGraphError:
        raise
    return AssemblyGraph(document)


def flatten(graph: AssemblyGraph) -> list[dict]:
    """The leaves of ``graph`` as ``(part, world transform)`` records.

    One record per occurrence path, sorted by path:

    ``{"part": <node id>, "part_name": str, "instance_path": str,
    "instance_names": [str, ...], "world_transform": [16 floats],
    "world_bbox": {"min": [...], "max": [...]} | null}``

    ``instance_names`` is the root-relative chain of instance names, with a
    ``#N`` suffix only when siblings repeat a name (so paths are unique).
    ``world_transform`` is null when the placement on the path is
    undecodable: the instance is still a leaf (never dropped), only its pose
    is unknown.  Unresolved children (no file) contribute no leaf -- they are
    in the graph's ``unresolved`` list instead.
    """
    nodes = {node["id"]: node for node in graph.nodes}
    out: dict[str, list[dict]] = collections.defaultdict(list)
    for edge in graph.edges:
        out[edge["parent"]].append(edge)
    leaves: list[dict] = []
    count = 0

    def visit(node_id: str, world: tuple | None, path: tuple[str, ...],
              visiting: frozenset[str]) -> None:
        nonlocal count
        count += 1
        if count > MAX_OCCURRENCES:
            return
        siblings: collections.Counter = collections.Counter()
        for edge in out.get(node_id, []):
            if count > MAX_OCCURRENCES:
                return
            name = edge["instance_name"]
            siblings[name] += 1
            label = name if siblings[name] == 1 else f"{name}#{siblings[name]}"
            if edge["cycle"] or edge["child"] is None:
                continue
            child = nodes[edge["child"]]
            child_world = (
                matmul(world, edge["transform"])
                if world is not None and edge["transform"] is not None
                else None
            )
            child_path = path + (label,)
            if child["kind"] == NODE_PART:
                count += 1
                if count > MAX_OCCURRENCES:
                    return
                leaves.append({
                    "part": child["id"],
                    "part_name": child["name"],
                    "instance_path": "/".join(child_path),
                    "instance_names": list(child_path),
                    "world_transform": None if child_world is None else list(child_world),
                    "world_bbox": transform_bbox(child_world, child["bbox"])
                    if child_world is not None else None,
                })
            elif child["id"] not in visiting:
                visit(child["id"], child_world, child_path,
                      visiting | {child["id"]})

    visit(graph.root, IDENTITY, (), frozenset({graph.root}))
    leaves.sort(key=lambda leaf: tuple(leaf["instance_names"]))
    return leaves


def _constraint_map(graph: AssemblyGraph) -> dict[tuple[str, str, int], dict]:
    """Constraints keyed by ``(product, name, occurrence)``."""
    return {
        (c["product"], c["name"], c["occurrence"]): c
        for c in graph.constraints
    }


def diff_graphs(a: AssemblyGraph, b: AssemblyGraph) -> dict:
    """Structured deterministic diff of two assembly graphs (a -> b).

    Returns a JSON-serialisable record:

    - ``instances``: ``added`` / ``removed`` (flatten records) and ``moved``
      (same instance path and part, pose delta with ``distance_mm`` and
      ``rotation_deg``);
    - ``parts_replaced``: same instance path, different part name;
    - ``constraints``: ``added`` / ``removed`` / ``changed`` (kind or
      parameters), keyed by product + name + occurrence;
    - ``nodes``: node ids only in ``a`` / only in ``b``;
    - ``summary``: the counts and ``identical``.
    """
    leaves_a = {tuple(leaf["instance_names"]): leaf for leaf in flatten(a)}
    leaves_b = {tuple(leaf["instance_names"]): leaf for leaf in flatten(b)}
    keys_a, keys_b = set(leaves_a), set(leaves_b)
    added = [leaves_b[key] for key in sorted(keys_b - keys_a)]
    removed = [leaves_a[key] for key in sorted(keys_a - keys_b)]
    moved: list[dict] = []
    replaced: list[dict] = []
    for key in sorted(keys_a & keys_b):
        old, new = leaves_a[key], leaves_b[key]
        if old["part_name"] != new["part_name"]:
            replaced.append({
                "instance_path": "/".join(key),
                "from": old["part_name"],
                "to": new["part_name"],
                "from_part": old["part"],
                "to_part": new["part"],
            })
            continue
        delta = (
            pose_delta(old["world_transform"], new["world_transform"])
            if old["world_transform"] is not None
            and new["world_transform"] is not None
            else None
        )
        if delta is None:
            if old["world_transform"] != new["world_transform"]:
                moved.append({
                    "instance_path": "/".join(key),
                    "part": new["part"],
                    "from": old["world_transform"],
                    "to": new["world_transform"],
                    "translation_delta": None,
                    "distance_mm": None,
                    "rotation_deg": None,
                })
        elif delta["distance_mm"] > POSE_EPS_MM or delta["rotation_deg"] > POSE_EPS_DEG:
            moved.append({
                "instance_path": "/".join(key),
                "part": new["part"],
                "from": old["world_transform"],
                "to": new["world_transform"],
                "translation_delta": delta["translation"],
                "distance_mm": delta["distance_mm"],
                "rotation_deg": delta["rotation_deg"],
            })
    constraints_a = _constraint_map(a)
    constraints_b = _constraint_map(b)
    c_added = [
        constraints_b[key] for key in sorted(set(constraints_b) - set(constraints_a))
    ]
    c_removed = [
        constraints_a[key] for key in sorted(set(constraints_a) - set(constraints_b))
    ]
    c_changed: list[dict] = []
    for key in sorted(set(constraints_a) & set(constraints_b)):
        old, new = constraints_a[key], constraints_b[key]
        if old["kind"] != new["kind"] or old["parameters"] != new["parameters"]:
            c_changed.append({
                "product": key[0],
                "name": key[1],
                "occurrence": key[2],
                "kind": [old["kind"], new["kind"]],
                "parameters": [old["parameters"], new["parameters"]],
            })
    nodes_a = {node["id"] for node in a.nodes}
    nodes_b = {node["id"] for node in b.nodes}
    summary = {
        "instances_added": len(added),
        "instances_removed": len(removed),
        "instances_moved": len(moved),
        "parts_replaced": len(replaced),
        "constraints_added": len(c_added),
        "constraints_removed": len(c_removed),
        "constraints_changed": len(c_changed),
        "nodes_added": len(nodes_b - nodes_a),
        "nodes_removed": len(nodes_a - nodes_b),
    }
    summary["identical"] = not any(
        value for key, value in summary.items() if key != "identical"
    )
    return {
        "root": [a.root, b.root],
        "instances": {"added": added, "removed": removed, "moved": moved},
        "parts_replaced": replaced,
        "constraints": {
            "added": c_added, "removed": c_removed, "changed": c_changed,
        },
        "nodes": {
            "added": sorted(nodes_b - nodes_a),
            "removed": sorted(nodes_a - nodes_b),
        },
        "summary": summary,
    }


def summarize(graph: AssemblyGraph) -> dict:
    """A compact, JSON-serialisable summary of one graph (CLI human output)."""
    kinds = collections.Counter(record["kind"] for record in graph.unresolved)
    leaves = flatten(graph)
    return {
        "root": graph.root,
        "nodes": graph.stats["nodes"],
        "products": graph.stats["products"],
        "parts": graph.stats["parts"],
        "edges": graph.stats["edges"],
        "leaves": len(leaves),
        "leaves_with_bbox": sum(1 for leaf in leaves if leaf["world_bbox"]),
        "instance_total": graph.stats["instance_total"],
        "constraints": graph.stats["constraints"],
        "cycles": graph.stats["cycles"],
        "unresolved": dict(sorted(kinds.items())),
    }


__all__ = [
    "AssemblyGraph",
    "AssemblyGraphError",
    "DEFAULT_MAX_DEPTH",
    "MAX_OCCURRENCES",
    "SCHEMA_NAME",
    "SCHEMA_VERSION",
    "build_assembly_graph",
    "diff_graphs",
    "flatten",
    "summarize",
    "validate_assembly_graph",
]
