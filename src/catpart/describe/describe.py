"""Structured, honest description of one CATIA V5 document (dyn-35).

The AI-copilot primitive: one JSON-serialisable :class:`Description` of a
``.CATPart``/``.CATProduct`` assembled only from decoders this project
already trusts, with every claim labelled by its ``source`` (which
decoder) and its ``confidence``.  Nothing here invents semantics: a
section that cannot be decoded is ``null`` and its reason is recorded in
``absent``; gaps the file cannot close are listed in ``known_unknowns``.

Sources, one per section:

- **file facts** -- :mod:`catpart.header`, :mod:`catpart.containers`
  (kind law K1), :mod:`catpart.identity`, :mod:`catpart.version`,
  :mod:`catpart.trailer`;
- **features / parameters** -- :func:`catpart.parametric.scan_spec_tree`
  (dyn-14/dyn-19: the framing law is confirmed, the value slot is
  confirmed within the candidate record family; no unit and no
  parent/child link is decoded -- both documented negatives);
- **constraints** -- assembly constraint names from the framed pool
  (:func:`catpart.fixtures_assembly.is_constraint_name`); their targets
  are a documented negative, so ``operands`` stays empty with
  ``operands_known: false``;
- **product instances** -- :func:`catpart.fixtures_assembly.read_product_structure`
  (instance names and ``_Position`` poses ``[tx,ty,tz,qw,qx,qy,qz]``,
  fail-closed: an undecodable placement is never silently identity);
- **geometry inventory** -- :func:`catpart.geometry.export.export_mesh_with_faces`
  (bbox, area, closed shell) plus :func:`catpart.brep.surface_fit.fit_all_faces`
  (one fitted plane/cylinder/cone/sphere/torus/B-spline per face group and
  its RMS/max residual in mm);
- **exact STEP status** -- only when ``exact=True``:
  :func:`scripts.triage.exact_step_emitter.emit_exact_step` loaded by path
  (``scripts/triage`` is not a package), reporting ``valid`` or the named
  ``refusal``; the module is optional and its absence is a recorded reason;
- **known unknowns** -- the ``negative``/``unknown`` entries of
  ``docs/format/dictionary.json`` (kept in :data:`KNOWN_UNKNOWN_ENTRIES`
  and checked against the dictionary by the tests) plus byte accounting
  from the header/tail region/trailer: everything else is undecoded
  territory, so its fraction is reported, not hidden.

Fail-closed contract: garbage or truncated input raises
:class:`DescribeError` with a machine-readable ``error_class``; every
decoder is guarded so an unexpected defect nulls one section and lands in
``errors`` instead of escaping.  The returned document is validated
against the committed ``describe-v1`` schema before it leaves
:func:`describe`.

Units: lengths are millimetres *by assumption* (the unit system is a
documented negative -- no unit field exists in the decoded territories),
angles are degrees with the dyn-21 decision recorded as ``candidate``
(16/16 angle names degree-feasible, 0 radian-only, 1 ambiguous).
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import math
import mmap
import sys
import tempfile
from pathlib import Path

from catpart.brep.surface_fit import fit_all_faces
from catpart.containers import (
    KIND_PART,
    KIND_PRODUCT,
    detect_kind,
    parse_container_table,
)
from catpart.export.properties import compute_mass_properties_from_flags
from catpart.fixtures_assembly import (
    DOT_SHAPE,
    is_constraint_name,
    read_product_structure,
)
from catpart.geometry.errors import ExportError
from catpart.geometry.export import export_mesh_with_faces
from catpart.geometry.mesh import bounding_box
from catpart.header import HEADER_SIZE, parse_header
from catpart.identity import parse_document_name
from catpart.parametric.spec_tree import (
    FEATURE_TYPES,
    KIND_FEATURE,
    KIND_PARAMETER,
    scan_spec_tree,
)
from catpart.schema import load_schema
from catpart.schema.validate import validate
from catpart.trailer import TRAILER_SIZE, parse_trailer
from catpart.version import detect_version

#: Version of the JSON document :meth:`Description.to_dict` emits; the
#: committed schema is ``src/catpart/schema/describe-v1.json``.
SCHEMA_VERSION = 1

#: The confidence vocabulary of this document.  ``confirmed`` and
#: ``candidate`` are the dyn-14 house labels, ``inference`` is an explicit
#: interpretation of measured bytes (never a decoded fact), ``assumption``
#: is a reading with no decoded evidence at all (the millimetre unit),
#: ``negative``/``unknown`` are the dictionary's known-gap labels.
CONFIDENCE_CONFIRMED = "confirmed"
CONFIDENCE_CANDIDATE = "candidate"
CONFIDENCE_INFERENCE = "inference"
CONFIDENCE_ASSUMPTION = "assumption"
CONFIDENCE_NEGATIVE = "negative"
CONFIDENCE_UNKNOWN = "unknown"

CONFIDENCES = (
    CONFIDENCE_CONFIRMED,
    CONFIDENCE_CANDIDATE,
    CONFIDENCE_INFERENCE,
    CONFIDENCE_ASSUMPTION,
    CONFIDENCE_NEGATIVE,
    CONFIDENCE_UNKNOWN,
)

#: One decoder name per source, so every claim in the document says which
#: code produced it.
SOURCE_HEADER = "catpart.header.parse_header"
SOURCE_CONTAINERS = "catpart.containers.parse_container_table"
SOURCE_KIND = "catpart.containers.detect_kind (kind law K1)"
SOURCE_IDENTITY = "catpart.identity.parse_document_name"
SOURCE_VERSION = "catpart.version.detect_version"
SOURCE_TRAILER = "catpart.trailer.parse_trailer"
SOURCE_SPEC_TREE = "catpart.parametric.spec_tree.scan_spec_tree"
SOURCE_CONSTRAINTS = "catpart.parametric.spec_tree + catpart.fixtures_assembly.is_constraint_name"
SOURCE_PRODUCT = "catpart.fixtures_assembly.read_product_structure"
SOURCE_MESH = "catpart.geometry.export.export_mesh_with_faces"
SOURCE_BBOX = SOURCE_MESH + " + catpart.geometry.mesh.bounding_box"
SOURCE_AREA = SOURCE_MESH + " + catpart.export.properties.compute_mass_properties_from_flags"
SOURCE_VOLUME = SOURCE_MESH + " + catpart.export.properties.compute_mass_properties_from_flags"
SOURCE_SURFACES = "catpart.brep.surface_fit.fit_all_faces"
SOURCE_MESH_STATS = SOURCE_MESH + " (mesh invariant block)"
SOURCE_DICTIONARY = "docs/format/dictionary.json"
SOURCE_EXACT = "scripts/triage/exact_step_emitter.emit_exact_step"

#: Feature-history reason shared by every feature item: the type names are
#: measured but what each type's record owns is not decoded.
FEATURE_KIND_REASON = (
    "feature-type semantics are not decoded (dictionary entry "
    "feature_type_semantics: candidate); the kind is name-derived, not a decoded record layout"
)

#: Parameter reason for a missing unit: the record stores no unit.
PARAMETER_UNIT_REASON = (
    "no unit is stored in the parameter record (dictionary entry "
    "unit_system: negative; angle_units: dyn-21 decides degrees)"
)

#: Parameter reason for a missing owning feature: no link is decoded.
PARAMETER_FEATURE_REASON = (
    "no parent/child feature link is decoded (dictionary entry "
    "feature_dependency_graph: negative; 0 feature-to-feature edges)"
)

#: Constraint reason: the related instances are not identified.
CONSTRAINT_OPERANDS_REASON = (
    "constraint target ids are a documented negative (dictionary entry "
    "constraint_target_ids: 0 e8/e9 ids resolve to an instance, AP ids are "
    "many-to-many)"
)

#: Cap on the number of list items carried in one description.  A CATPart
#: can carry half a million framed names (dyn-14: 539,329 on the dev
#: split); an AI prompt needs the inventory, not every repetition.  The
#: ``total`` field always reports the full count and ``truncated`` says
#: whether items were dropped.
MAX_ITEMS = 1000

#: Known gaps of the format dictionary (the ``negative``/``unknown``
#: entries), ranked like ``docs/format/DICTIONARY.md``: what blocks the
#: AI-copilot goal first, then the rest alphabetically.  ``id``,
#: ``layer`` and ``confidence`` mirror the dictionary entry; the tests
#: check every id still exists there with the same confidence.
KNOWN_UNKNOWN_ENTRIES: tuple[dict, ...] = (
    {
        "id": "feature_dependency_graph",
        "layer": "feature-history/spec-tree",
        "confidence": CONFIDENCE_NEGATIVE,
        "detail": (
            "the parent/child feature graph is a measured negative: 0 "
            "feature-instance->feature-instance edges among 4,087 "
            "name-to-name edges; acyclic-one-parent acceptance 6/113 = "
            "5.3% against a 90% bar"
        ),
    },
    {
        "id": "angle_units",
        "layer": "metadata",
        "confidence": CONFIDENCE_UNKNOWN,
        "detail": (
            "the angle unit is not stored in the record; dyn-21 decides "
            "degrees (16/16 angle names degree-feasible, 0 radian-only, 1 "
            "ambiguous), so the degree reading is a decision, not a field"
        ),
    },
    {
        "id": "constraint_target_ids",
        "layer": "parameters",
        "confidence": CONFIDENCE_NEGATIVE,
        "detail": (
            "the instances a constraint relates are not identified by an "
            "id token: e8/e9 ids resolve to 0 instance records and the 132 "
            "shared AP ids are many-to-many on 28 products"
        ),
    },
    {
        "id": "catcgrcont",
        "layer": "display/attributes",
        "confidence": CONFIDENCE_NEGATIVE,
        "detail": (
            "the graphical-representation container carries no bulk "
            "payload (max 31,982 B, median ~265 B); it is not where the "
            "tessellation lives"
        ),
    },
    {
        "id": "constraints",
        "layer": "parameters",
        "confidence": CONFIDENCE_NEGATIVE,
        "detail": (
            "geometric constraints inside sketches (coincidence, distance, "
            "angle) are not decoded at all; parametric editing at the "
            "design-intent level is blocked"
        ),
    },
    {
        "id": "facet_open_families",
        "layer": "unknown",
        "confidence": CONFIDENCE_UNKNOWN,
        "detail": (
            "facet families 0x44, the 5-byte 0x4b/0x4e variant and the "
            "no-normal 0x41 have measured byte laws but unproven geometric "
            "meaning"
        ),
    },
    {
        "id": "offset_constraint_distance",
        "layer": "parameters",
        "confidence": CONFIDENCE_NEGATIVE,
        "detail": (
            "the numeric distance of an Offset constraint is not an "
            "adjacent f64: 204 Offset occurrences, 7 carry an e6 value, 0 "
            "match a placement distance"
        ),
    },
    {
        "id": "osmx_header",
        "layer": "unknown",
        "confidence": CONFIDENCE_UNKNOWN,
        "detail": (
            "OSMX stream headers are treated as region boundaries but "
            "whether every match is a real stream header is unproven"
        ),
    },
    {
        "id": "spec_tree_structure",
        "layer": "feature-history/spec-tree",
        "confidence": CONFIDENCE_NEGATIVE,
        "detail": (
            "the full specification-tree structure is not decoded: framed "
            "names are readable in two layouts but the parent/child feature "
            "graph is a measured negative"
        ),
    },
    {
        "id": "tail_open_fields",
        "layer": "unknown",
        "confidence": CONFIDENCE_UNKNOWN,
        "detail": (
            "open tail-catalog fields: the count high byte, file-dependent "
            "header bytes, the 0x55 tag generation and the entry-0 quantum "
            "driver"
        ),
    },
    {
        "id": "u32le_subformat",
        "layer": "unknown",
        "confidence": CONFIDENCE_UNKNOWN,
        "detail": (
            "the u32le attribute-string sub-format is dominant but its own "
            "grammar is unproven, so stream string lengths cannot be fully "
            "trusted"
        ),
    },
    {
        "id": "unit_system",
        "layer": "metadata",
        "confidence": CONFIDENCE_NEGATIVE,
        "detail": (
            "the model unit system (length/mass/angle) is a documented "
            "negative: no unit-system structure exists in the decoded "
            "territories; millimetres are an assumption, not a decoded fact"
        ),
    },
    {
        "id": "unnamed_stream_bulk",
        "layer": "unknown",
        "confidence": CONFIDENCE_UNKNOWN,
        "detail": (
            "the unnamed stream bulk (up to 172 MB per file) is high "
            "entropy but record-structured; its codec and record semantics "
            "are open"
        ),
    },
)


class DescribeError(Exception):
    """Classified failure of :func:`describe` (machine-readable class).

    ``error_class`` is a kebab-case label (``unreadable-file``,
    ``truncated-header``, ``not-a-catia-container``, ...) and ``detail``
    is the one-line human explanation.  The CLI turns it into a JSON
    ``{"error_class": ..., "detail": ...}`` line on stderr.
    """

    def __init__(self, error_class: str, detail: str):
        super().__init__(f"{error_class}: {detail}")
        self.error_class = error_class
        self.detail = detail


@dataclasses.dataclass(frozen=True)
class Description:
    """One schema-validated, JSON-serialisable description document.

    ``to_dict`` returns the plain JSON value (the schema contract),
    ``to_json`` its serialisation.  The class is a thin wrapper so the
    API has a named return type without hiding the data.
    """

    data: dict

    def to_dict(self) -> dict:
        return self.data

    def to_json(self, *, indent: int | None = 2) -> str:
        return json.dumps(self.data, indent=indent)

    def __getitem__(self, key: str):
        return self.data[key]

    def __contains__(self, key: object) -> bool:
        return key in self.data


# ---------------------------------------------------------------------------
# input handling


def _load_input(path_or_bytes):
    """Return ``(buffer, path_or_none, closer_or_none)`` for the input.

    Bytes-like input is used as-is; a path is memory-mapped so a 375 MB
    part never has to be read into RAM.  Raises :class:`DescribeError`
    (``unreadable-file``) for paths that cannot be opened or empty files
    that cannot be mapped.
    """
    if isinstance(path_or_bytes, (bytes, bytearray, memoryview)):
        return bytes(path_or_bytes), None, None
    path = Path(path_or_bytes)
    try:
        size = path.stat().st_size
        if size == 0:
            raise DescribeError(
                "truncated-header",
                f"{path}: empty file (the 32-byte header is the smallest documented structure)",
            )
        handle = open(path, "rb")
    except DescribeError:
        raise
    except OSError as exc:
        raise DescribeError("unreadable-file", f"{path}: {exc}") from exc
    try:
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
    except (OSError, ValueError) as exc:
        handle.close()
        raise DescribeError("unreadable-file", f"{path}: {exc}") from exc
    handle.close()
    return data, path, data.close


# ---------------------------------------------------------------------------
# small guards


def _error_class(exc: BaseException) -> str:
    """The machine-readable class of one guarded decoder failure."""
    if isinstance(exc, ExportError):
        return exc.error_class
    if isinstance(exc, DescribeError):
        return exc.error_class
    return "decoder-error"


def _guard(errors: list[dict], section: str, decoder, default):
    """Run ``decoder``; on any failure record it and return ``default``.

    The decoders are third-party to this module (each fail-closed on its
    own), but a defect must never escape the describer: one broken
    section is data (``errors`` + a null section), not a crash.
    """
    try:
        return decoder()
    except Exception as exc:  # one broken section is data, not a crash
        errors.append(
            {
                "section": section,
                "error_class": _error_class(exc),
                "detail": f"{type(exc).__name__}: {exc}"[:500],
            }
        )
        return default


def _round_float(value: float) -> float:
    """Keep JSON floats finite and byte-stable (no locale, no -0.0)."""
    number = float(value)
    if not math.isfinite(number):
        return 0.0
    if number == 0.0:
        return 0.0
    return round(number, 9)


def _vector(values) -> list[float]:
    return [_round_float(component) for component in values]


# ---------------------------------------------------------------------------
# feature / parameter / constraint assembly


def _feature_type_token(name: str) -> str:
    """The measured vocabulary token of a feature name (``Pad1`` -> ``Pad``)."""
    stem = name.split(".")[0]
    for feature_type in sorted(FEATURE_TYPES, key=len, reverse=True):
        if stem.startswith(feature_type):
            return feature_type
    return stem.rstrip("0123456789") or stem


#: Conservative parameter-name suffix families.  This is an explicit
#: inference (``unit_family_confidence: inference``), never decoded
#: semantics: the record stores no unit.
_ANGLE_NAME_PARTS = ("angle", "theta", "phi")
_LENGTH_NAME_PARTS = (
    "diameter",
    "radius",
    "length",
    "distance",
    "thickness",
    "depth",
    "width",
    "height",
    "offset",
    "pitch",
    "clearance",
)


def _unit_family(name: str) -> tuple[str | None, str | None]:
    """``(family, basis)`` inferred from the parameter name, or ``(None, None)``."""
    lowered = name.lower()
    if any(part in lowered for part in _ANGLE_NAME_PARTS):
        return "angle", f"parameter name {name!r} contains an angle word (inference)"
    if any(part in lowered for part in _LENGTH_NAME_PARTS):
        return "length", f"parameter name {name!r} contains a length word (inference)"
    return None, None


def _capped(items: list, build) -> dict:
    """The capped list block shared by every inventory section."""
    shown = items[:MAX_ITEMS]
    return {
        "total": len(items),
        "shown": len(shown),
        "truncated": len(items) > len(shown),
        "items": [build(item) for item in shown],
    }


def _features_block(tree) -> dict:
    items = [item for item in tree if item.kind == KIND_FEATURE]
    block = _capped(
        items,
        lambda item: {
            "name": item.name,
            "type_token": _feature_type_token(item.name),
            "kind": None,
            "kind_reason": FEATURE_KIND_REASON,
            "offset": item.offset,
            "confidence": item.confidence,
            "source": SOURCE_SPEC_TREE,
        },
    )
    block["source"] = SOURCE_SPEC_TREE
    block["confidence"] = CONFIDENCE_CONFIRMED
    return block


def _parameters_block(tree) -> dict:
    items = [item for item in tree if item.kind == KIND_PARAMETER]

    def build(item) -> dict:
        family, basis = _unit_family(item.name)
        return {
            "name": item.name,
            "value": _round_float(item.value),
            "unit_family": family,
            "unit_family_confidence": CONFIDENCE_INFERENCE if family else None,
            "unit_family_source": basis,
            "unit_reason": PARAMETER_UNIT_REASON if family is None else None,
            "feature": None,
            "feature_reason": PARAMETER_FEATURE_REASON,
            "offset": item.offset,
            "confidence": item.confidence,
            "source": SOURCE_SPEC_TREE,
        }

    block = _capped(items, build)
    block["source"] = SOURCE_SPEC_TREE
    block["confidence"] = CONFIDENCE_CANDIDATE
    return block


def _constraints_block(tree, kind: str) -> dict:
    if kind == KIND_PRODUCT:
        items = [
            item
            for item in tree
            if DOT_SHAPE.match(item.name) and is_constraint_name(item.name)
        ]
    else:
        items = []
    block = _capped(
        items,
        lambda item: {
            "name": item.name,
            "kind": item.name.split(".")[0],
            "kind_confidence": CONFIDENCE_CANDIDATE,
            "kind_source": "constraint name prefix (catpart.fixtures_assembly.CONSTRAINT_PREFIXES)",
            "operands": [],
            "operands_known": False,
            "operands_reason": CONSTRAINT_OPERANDS_REASON,
            "offset": item.offset,
            "confidence": CONFIDENCE_CANDIDATE,
            "source": SOURCE_CONSTRAINTS,
        },
    )
    block["operands_known"] = False
    block["operands_reason"] = CONSTRAINT_OPERANDS_REASON
    if kind != KIND_PRODUCT:
        block["decode_reason"] = (
            "assembly constraint names are product-pool vocabulary; sketch "
            "constraints inside parts are not decoded at all (dictionary "
            "entry constraints: negative)"
        )
    block["source"] = SOURCE_CONSTRAINTS
    block["confidence"] = CONFIDENCE_CANDIDATE
    return block


def _instance_item(inst: dict) -> dict:
    """One assembly instance under the anti-masking rule.

    ``pose`` is the W9 ``[tx,ty,tz,qw,qx,qy,qz]`` list or ``None``.  An
    instance whose placement record was never bound keeps its pose null
    and is relabelled ``undecodable`` -- a claimed ``placed`` without a
    pose would silently place it at the origin.
    """
    pose = inst.get("transform")
    status = inst.get("placement_status")
    reason = inst.get("classification_detail")
    if pose is None and status == "placed":
        status = "undecodable"
        reason = reason or (
            "the placement record was not bound to this instance; a pose "
            "is never invented (anti-masking rule)"
        )
    if pose is None and not reason:
        reason = (
            "no pose was decoded for this instance; the placement is not "
            "claimed (anti-masking rule)"
        )
    return {
        "name": inst.get("instance_name"),
        "part_number": inst.get("part_number"),
        "pose": None if pose is None else _vector(pose),
        "pose_status": status,
        "pose_confidence": (
            CONFIDENCE_CONFIRMED if status == "identity" else CONFIDENCE_CANDIDATE
        ),
        "pose_reason": reason if pose is None else None,
        "pairing_rule": inst.get("pairing_rule"),
        "source": SOURCE_PRODUCT,
    }


def _instances_block(kind: str, data, errors: list[dict]) -> dict:
    block = {
        "total": 0,
        "shown": 0,
        "truncated": False,
        "items": [],
        "source": SOURCE_PRODUCT,
        "confidence": CONFIDENCE_CANDIDATE,
    }
    if kind != KIND_PRODUCT:
        block["reason"] = f"not a product file (kind={kind!r}): no assembly instances"
        return block
    structure = _guard(errors, "instances", lambda: read_product_structure(data), None)
    if structure is None:
        block["reason"] = "product structure decoder failed (see errors)"
        return block
    instances = structure.get("instances", [])
    normalized = [_instance_item(inst) for inst in instances]
    block.update(_capped(normalized, lambda item: item))
    block["product_name"] = structure.get("product_name")
    block["pool_form"] = structure.get("pool_form")
    # Counts are recomputed from the normalized items, never copied from the
    # walker: a label is only worth its pose (the anti-masking rule).
    block["placed"] = sum(1 for item in normalized if item["pose_status"] == "placed")
    block["identity"] = sum(1 for item in normalized if item["pose_status"] == "identity")
    block["undecodable"] = sum(
        1 for item in normalized if item["pose_status"] == "undecodable"
    )
    block["warnings"] = [
        {"class": warning.get("class"), "detail": warning.get("detail")}
        for warning in structure.get("warnings", [])
    ]
    reported = (
        structure.get("placed_instances"),
        structure.get("identity_instances"),
        structure.get("undecodable_instances"),
    )
    if reported != (block["placed"], block["identity"], block["undecodable"]):
        block["warnings"].append(
            {
                "class": "placement-label-without-pose",
                "detail": (
                    "the product walker reported "
                    f"placed/identity/undecodable={reported} but the items carry "
                    f"{block['placed']}/{block['identity']}/{block['undecodable']} "
                    "with a pose; a placement label without a pose is not trusted"
                ),
            }
        )
    return block


# ---------------------------------------------------------------------------
# geometry inventory


def _surface_family(entity) -> str:
    return str(entity) if entity else "unfitted"


def _geometry_block(vertices, groups, summary) -> dict:
    fitted_groups, surfaces = fit_all_faces(vertices, groups)

    families: dict[str, int] = {}
    residuals: dict[str, list[tuple[float, float]]] = {}
    for group in fitted_groups:
        key = (group.face_id, group.component_id)
        surface = surfaces.get(key)
        family = _surface_family(None if surface is None else surface.entity)
        families[family] = families.get(family, 0) + 1
        if surface is not None:
            residuals.setdefault(family, []).append(
                (float(surface.rms_mm), float(surface.max_mm))
            )

    fit_residuals = {
        family: {
            "count": len(values),
            "rms_mm_max": _round_float(max(rms for rms, _ in values)),
            "max_mm_max": _round_float(max(peak for _, peak in values)),
        }
        for family, values in sorted(residuals.items())
    }

    mesh_stats = summary.get("mesh") or {}
    return {
        "mesh": {
            "vertex_count": summary.get("vertex_count"),
            "triangle_count": summary.get("triangle_count"),
            "manifold": mesh_stats.get("manifold"),
            "closed": mesh_stats.get("closed"),
            "oriented": mesh_stats.get("oriented"),
            "boundary_edge_count": mesh_stats.get("boundary_edge_count"),
            "warnings": [
                warning.get("class") for warning in summary.get("warnings", [])
            ],
            "source": SOURCE_MESH_STATS,
            "confidence": CONFIDENCE_CANDIDATE,
        },
        "face_groups": {
            "raw_total": len(groups),
            "total": len(fitted_groups),
            "by_family": dict(sorted(families.items())),
            "unfitted": families.get("unfitted", 0),
            "fit_residuals": fit_residuals,
            "source": SOURCE_SURFACES,
            "confidence": CONFIDENCE_CANDIDATE,
        },
        "closed_shell": mesh_stats.get("closed"),
        "source": f"{SOURCE_MESH} + {SOURCE_SURFACES}",
        "confidence": CONFIDENCE_CANDIDATE,
    }


# ---------------------------------------------------------------------------
# exact STEP status

_EXACT_EMITTER = None


def _exact_step_emitter():
    """Load ``scripts/triage/exact_step_emitter.py`` by path, or ``None``.

    ``scripts/triage`` is not a package (see the emitter's own module
    docstring), so the optional exact arm is loaded with an explicit
    file location rooted at this checkout.  A wheel without the scripts
    simply has no exact arm -- recorded as a reason, never an error.
    """
    global _EXACT_EMITTER
    if _EXACT_EMITTER is not None:
        return _EXACT_EMITTER or None
    repo_root = Path(__file__).resolve().parents[3]
    script = repo_root / "scripts" / "triage" / "exact_step_emitter.py"
    if not script.is_file():
        _EXACT_EMITTER = False
        return None
    spec = importlib.util.spec_from_file_location(
        "_catpart_describe_exact_step_emitter", script
    )
    if spec is None or spec.loader is None:
        _EXACT_EMITTER = False
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    _EXACT_EMITTER = module
    return module


def exact_step_available() -> bool:
    """Return True when the repository-only exact STEP emitter is available."""
    return _exact_step_emitter() is not None


def _exact_step_block(path_or_bytes, path) -> dict:
    """The exact STEP status: ``valid`` or a named ``refusal``."""
    emitter = _exact_step_emitter()
    if emitter is None:
        return {
            "status": None,
            "refusal": None,
            "reason": (
                "exact STEP evaluation requires a CARDIS source checkout "
                "(scripts/triage/exact_step_emitter.py is not bundled in wheel installs)"
            ),
            "source": SOURCE_EXACT,
            "confidence": CONFIDENCE_CANDIDATE,
        }
    temporary = None
    try:
        if path is None:
            handle = tempfile.NamedTemporaryFile(
                suffix=".CATPart", delete=False, dir=tempfile.gettempdir()
            )
            handle.write(bytes(path_or_bytes))
            handle.close()
            temporary = Path(handle.name)
            target = temporary
        else:
            target = path
        export, _vertices, _triangles = emitter.emit_exact_step(target)
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass
    metadata = dict(export.metadata)
    return {
        "status": "valid" if export.refusal is None else "refusal",
        "refusal": export.refusal,
        "shell_count": export.shell_count,
        "face_count": len(export.faces),
        "step_bytes": len(export.step_text.encode("utf-8")),
        "metadata": metadata,
        "source": SOURCE_EXACT,
        "confidence": CONFIDENCE_CANDIDATE,
    }


# ---------------------------------------------------------------------------
# known unknowns and byte accounting


def _merge_ranges(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _byte_accounting(size: int, info, has_trailer: bool) -> dict:
    """Bytes claimed by the decoded outer structures vs the rest.

    Accounted: the 32-byte header, the CATIA_V5 tail-catalog region
    (header dword8/dword12, law H1) when it lies inside the file, and the
    36-byte trailer when present.  Every other byte is undecoded
    territory -- the honest denominator of the known-unknown fractions.
    """
    ranges: list[tuple[int, int]] = [(0, min(HEADER_SIZE, size))]
    tail_start = int(info.header_dword)
    tail_length = int(info.header_dword12)
    if (
        tail_length > 0
        and 0 <= tail_start <= size
        and tail_start + tail_length <= size
    ):
        ranges.append((tail_start, tail_start + tail_length))
    if has_trailer and size >= TRAILER_SIZE:
        ranges.append((size - TRAILER_SIZE, size))
    merged = _merge_ranges(ranges)
    accounted = sum(end - start for start, end in merged)
    unaccounted = max(0, size - accounted)
    trailer_start = size - TRAILER_SIZE if has_trailer and size >= TRAILER_SIZE else size
    header_bytes = min(HEADER_SIZE, size)
    tail_bytes = 0
    trailer_bytes = 0
    for start, end in merged:
        header_overlap = max(0, min(end, header_bytes) - start)
        trailer_overlap = max(0, end - max(start, trailer_start))
        tail_bytes += max(0, (end - start) - header_overlap - trailer_overlap)
    if trailer_start < size:
        trailer_bytes = TRAILER_SIZE
    return {
        "header_bytes": header_bytes,
        "tail_catalog_bytes": tail_bytes,
        "trailer_bytes": trailer_bytes,
        "accounted_bytes": accounted,
        "unaccounted_bytes": unaccounted,
        "unaccounted_byte_fraction": (
            0.0 if size == 0 else _round_float(unaccounted / size)
        ),
    }


def _known_unknowns_block(accounting: dict) -> dict:
    unaccounted = accounting["unaccounted_byte_fraction"]
    items = []
    for entry in KNOWN_UNKNOWN_ENTRIES:
        measurable = entry["id"] == "unnamed_stream_bulk"
        items.append(
            {
                "id": entry["id"],
                "layer": entry["layer"],
                "confidence": entry["confidence"],
                "detail": entry["detail"],
                "byte_fraction": unaccounted if measurable else None,
                "byte_fraction_reason": (
                    "the unaccounted byte fraction (stream territory claimed "
                    "by no decoded outer structure)"
                    if measurable
                    else "no measured byte span is committed for this layer"
                ),
            }
        )
    return {
        "unaccounted_bytes": accounting["unaccounted_bytes"],
        "unaccounted_byte_fraction": unaccounted,
        "accounted_bytes": {
            "header": accounting["header_bytes"],
            "tail_catalog": accounting["tail_catalog_bytes"],
            "trailer": accounting["trailer_bytes"],
        },
        "items": items,
        "source": SOURCE_DICTIONARY + " gaps + header/tail/trailer byte accounting",
        "confidence": CONFIDENCE_CONFIRMED,
    }


# ---------------------------------------------------------------------------
# the entry point


def _describe(data, *, path, mesh: bool, exact: bool) -> Description:
    size = len(data)
    if size < HEADER_SIZE:
        raise DescribeError(
            "truncated-header",
            f"not a CATIA V5 container: header needs {HEADER_SIZE} bytes, got {size}",
        )
    try:
        info = parse_header(data[:HEADER_SIZE])
    except ValueError as exc:
        raise DescribeError("malformed-header", str(exc)) from exc
    if info.magic != "V5_CFV2":
        raise DescribeError(
            "not-a-catia-container",
            f"magic {info.magic!r} != 'V5_CFV2' (the CATIA V5 outer header)",
        )

    errors: list[dict] = []
    absent: dict[str, str] = {}

    records = _guard(errors, "containers", lambda: parse_container_table(data), [])
    kind = detect_kind(records)
    version = _guard(errors, "version", lambda: detect_version(data), None)
    document_name = _guard(errors, "identity", lambda: parse_document_name(data), None)
    trailer = _guard(errors, "trailer", lambda: parse_trailer(data), None)

    file_block = {
        "document_name": document_name,
        "path": None if path is None else str(path),
        "size_bytes": size,
        "kind": kind,
        "kind_confidence": (
            CONFIDENCE_CONFIRMED if kind in (KIND_PART, KIND_PRODUCT) else CONFIDENCE_CANDIDATE
        ),
        "kind_source": SOURCE_KIND,
        "detected_version": version,
        "magic": info.magic,
        "container_count": len(records),
        "container_names": [record.name for record in records],
        "has_trailer": trailer is not None,
        "source": (
            f"{SOURCE_HEADER} + {SOURCE_CONTAINERS} + {SOURCE_IDENTITY} + "
            f"{SOURCE_VERSION} + {SOURCE_TRAILER}"
        ),
        "confidence": CONFIDENCE_CONFIRMED,
    }

    units = {
        "length": {
            "unit": "mm",
            "confidence": CONFIDENCE_ASSUMPTION,
            "source": (
                f"{SOURCE_DICTIONARY} entry unit_system (negative): no unit "
                "field exists in the decoded territories; coordinates are "
                "plausible millimetres"
            ),
        },
        "angle": {
            "unit": "degrees",
            "confidence": CONFIDENCE_CANDIDATE,
            "source": (
                "docs/evidence/2026-12-07-spec-tree-value-oracle.md (dyn-21): "
                "16/16 angle names degree-feasible, 0 radian-only, 1 ambiguous"
            ),
        },
    }

    tree = scan_spec_tree(data)

    bbox = None
    volume = None
    area = None
    geometry = None
    if not mesh:
        absent["bbox"] = "mesh=False: tessellation not exported"
        absent["volume"] = "mesh=False: tessellation not exported"
        absent["area"] = "mesh=False: tessellation not exported"
        absent["geometry"] = "mesh=False: tessellation not exported"
    else:
        mesh_result = _guard(
            errors,
            "mesh",
            lambda: export_mesh_with_faces(data),
            None,
        )
        if mesh_result is None:
            absent["bbox"] = "mesh export refused (see errors)"
            absent["volume"] = "mesh export refused (see errors)"
            absent["area"] = "mesh export refused (see errors)"
            absent["geometry"] = "mesh export refused (see errors)"
        else:
            summary, vertices, triangles, groups = mesh_result
            if not vertices and not triangles:
                reason = (
                    "the mesh export produced no vertices or triangles "
                    "(no tessellation geometry in this file)"
                )
                absent["bbox"] = reason
                absent["volume"] = reason
                absent["area"] = reason
                absent["geometry"] = reason
            else:
                if vertices:
                    bbox_min, bbox_max = bounding_box(vertices)
                    bbox = {
                        "min": _vector(bbox_min),
                        "max": _vector(bbox_max),
                        "unit": "mm",
                        "source": SOURCE_BBOX,
                        "confidence": CONFIDENCE_CANDIDATE,
                    }
                else:
                    absent["bbox"] = "no tessellation vertices were exported"
                if triangles:
                    mesh_flags = summary.get("mesh") or {}
                    mass_props = compute_mass_properties_from_flags(
                        vertices,
                        triangles,
                        manifold=bool(mesh_flags.get("manifold")),
                        closed=bool(mesh_flags.get("closed")),
                        oriented=bool(mesh_flags.get("oriented")),
                    )
                    area = {
                        "value": _round_float(mass_props["surface_area"]),
                        "unit": "mm2",
                        "source": SOURCE_AREA,
                        "confidence": CONFIDENCE_CANDIDATE,
                    }
                    if mass_props["volume_valid"]:
                        volume = {
                            "value": _round_float(mass_props["volume"]),
                            "unit": "mm3",
                            "source": SOURCE_VOLUME,
                            "confidence": CONFIDENCE_CANDIDATE,
                        }
                    else:
                        reason = mass_props["volume_invalid_reason"] or "invalid-mesh"
                        absent["volume"] = f"volume withheld: {reason}"
                else:
                    absent["area"] = "no triangles were exported"
                    absent["volume"] = "no triangles were exported"
                geometry = _guard(
                    errors,
                    "geometry",
                    lambda: _geometry_block(vertices, groups, summary),
                    None,
                )
                if geometry is None:
                    absent["geometry"] = "surface fitting failed (see errors)"

    exact_step = None
    if not exact:
        absent["exact_step"] = "exact=False: exact STEP status not requested"
    else:
        exact_step = _guard(
            errors,
            "exact_step",
            lambda: _exact_step_block(data, path),
            None,
        )
        if exact_step is None:
            absent["exact_step"] = "exact STEP arm failed (see errors)"

    accounting = _byte_accounting(size, info, trailer is not None)
    document = {
        "schema_version": SCHEMA_VERSION,
        "file": file_block,
        "units": units,
        "bbox": bbox,
        "volume": volume,
        "area": area,
        "features": _features_block(tree),
        "parameters": _parameters_block(tree),
        "constraints": _constraints_block(tree, kind),
        "instances": _instances_block(kind, data, errors),
        "geometry": geometry,
        "exact_step": exact_step,
        "known_unknowns": _known_unknowns_block(accounting),
        "errors": errors,
        "absent": absent,
    }
    try:
        validate(document, load_schema("describe-v1"))
    except Exception as exc:  # a contract breach is a classified failure
        raise DescribeError(
            "schema-validation-failed",
            f"{type(exc).__name__}: {exc}",
        ) from exc
    return Description(document)


def describe(path_or_bytes, *, mesh: bool = True, exact: bool = False) -> Description:
    """Describe one CATPart/CATProduct as a schema-validated object.

    ``path_or_bytes`` is a filesystem path or the file content itself.
    With ``mesh=True`` (the default) the tessellation is exported and the
    geometry inventory (bbox, area, volume, face-group surface families
    with fit residuals, closed shell) is filled; ``mesh=False`` skips it.
    With ``exact=True`` the optional exact STEP arm is attempted and its
    ``valid``/``refusal`` status recorded.

    Raises :class:`DescribeError` for unreadable, truncated or non-CATIA
    input; every other decoder failure is recorded inside the returned
    document (``errors`` + a null section with its reason in ``absent``).
    """
    data, path, closer = _load_input(path_or_bytes)
    try:
        return _describe(data, path=path, mesh=mesh, exact=exact)
    finally:
        if closer is not None:
            closer()


# ---------------------------------------------------------------------------
# prompt rendering


#: Shrink ladder for :func:`to_prompt`: (features, parameters, constraints,
#: instances, known unknowns, keep geometry detail).  The first level that
#: fits the token budget wins, so the rendering is deterministic.
_PROMPT_LEVELS = (
    (12, 12, 8, 12, 14, True),
    (8, 8, 5, 8, 14, True),
    (5, 5, 3, 5, 10, True),
    (3, 3, 2, 3, 6, False),
    (1, 1, 1, 1, 3, False),
    (0, 0, 0, 0, 1, False),
)

#: Confidence markers used by :func:`to_prompt`.
_MARKERS = {
    CONFIDENCE_CONFIRMED: "!",
    CONFIDENCE_CANDIDATE: "?",
    CONFIDENCE_INFERENCE: "~",
    CONFIDENCE_ASSUMPTION: "=",
    CONFIDENCE_NEGATIVE: "x",
    CONFIDENCE_UNKNOWN: "?",
}


def _marker(confidence) -> str:
    return f"[{_MARKERS.get(confidence, '?')}]"


def _short(value, limit: int = 160) -> str:
    text = str(value).replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _render_prompt(document: dict, level) -> str:
    feature_cap, parameter_cap, constraint_cap, instance_cap, unknown_cap, geometry_detail = level
    lines: list[str] = []
    file_block = document["file"]
    kind = file_block["kind"]
    label = {"part": "CATPart", "product": "CATProduct"}.get(kind, "CATIA document")
    name = file_block.get("document_name") or file_block.get("path") or "<bytes>"
    version = file_block.get("detected_version") or "unknown"
    lines.append(
        f"{label} {name} size={file_block['size_bytes']}B "
        f"kind={kind}{_marker(file_block['kind_confidence'])} version={version}"
    )

    units = document["units"]
    lines.append(
        f"units length={units['length']['unit']}{_marker(units['length']['confidence'])} "
        f"angle={units['angle']['unit']}{_marker(units['angle']['confidence'])}"
    )

    if document["bbox"] is not None:
        bbox = document["bbox"]
        lines.append(
            "bbox "
            f"[{', '.join(f'{v:g}' for v in bbox['min'])}].."
            f"[{', '.join(f'{v:g}' for v in bbox['max'])}] mm"
        )
    if document["area"] is not None:
        if document["volume"] is not None:
            lines.append(
                f"area={document['area']['value']:.6g} mm2 "
                f"volume={document['volume']['value']:.6g} mm3{_marker(CONFIDENCE_CANDIDATE)}"
            )
        else:
            vol_reason = _short(document["absent"].get("volume", "not available"))
            lines.append(
                f"area={document['area']['value']:.6g} mm2 "
                f"volume=null ({vol_reason})"
            )
    if document["bbox"] is None:
        lines.append(f"bbox: null ({_short(document['absent'].get('bbox', 'not available'))})")

    features = document["features"]
    type_counts: dict[str, int] = {}
    for item in features["items"]:
        type_counts[item["type_token"]] = type_counts.get(item["type_token"], 0) + 1
    if features["total"]:
        counts = ", ".join(
            f"{token} x{count}" for token, count in sorted(type_counts.items())
        )
        sample = " ".join(item["name"] for item in features["items"][:feature_cap])
        lines.append(
            f"features {features['total']}{_marker(features['confidence'])}: {counts}"
            + (f" | {sample}" if sample else "")
            + (" ..." if features["total"] > feature_cap else "")
        )
    else:
        lines.append("features 0: none decoded")

    parameters = document["parameters"]
    if parameters["total"]:
        rendered = []
        for item in parameters["items"][:parameter_cap]:
            unit = item["unit_family"] or "unit?"
            rendered.append(
                f"{item['name']}={item['value']:g}({unit}){_marker(item['confidence'])}"
            )
        lines.append(
            f"parameters {parameters['total']}: "
            + ", ".join(rendered)
            + (" ..." if parameters["total"] > parameter_cap else "")
        )
    else:
        lines.append("parameters 0: none decoded")

    constraints = document["constraints"]
    if constraints["total"]:
        rendered = [
            f"{item['name']}({item['kind']}, operands unknown)"
            for item in constraints["items"][:constraint_cap]
        ]
        lines.append(
            f"constraints {constraints['total']}: "
            + ", ".join(rendered)
            + (" ..." if constraints["total"] > constraint_cap else "")
        )
    else:
        lines.append(
            f"constraints 0: none decoded (operands_known={str(constraints['operands_known']).lower()})"
        )

    instances = document["instances"]
    if instances["total"]:
        rendered = []
        for item in instances["items"][:instance_cap]:
            pose = item["pose"]
            pose_text = "pose=undecodable" if pose is None else f"pose={pose}"
            rendered.append(
                f"{item['name']}->{item['part_number']} {pose_text} "
                f"({item['pose_status']})"
            )
        lines.append(
            f"instances {instances['total']}: "
            + "; ".join(rendered)
            + ("; ..." if instances["total"] > instance_cap else "")
        )
    else:
        lines.append("instances 0: no assembly instances")

    geometry = document["geometry"]
    if geometry is None:
        lines.append(
            f"geometry: null ({_short(document['absent'].get('geometry', 'not available'))})"
        )
    else:
        face_groups = geometry["face_groups"]
        families = ", ".join(
            f"{family} x{count}"
            for family, count in face_groups["by_family"].items()
        )
        closed = geometry["closed_shell"]
        closed_text = "unknown" if closed is None else ("yes" if closed else "no")
        line = (
            f"geometry: {face_groups['total']} face groups ({families}) "
            f"closed-shell={closed_text}"
        )
        if geometry_detail and face_groups["fit_residuals"]:
            residuals = "; ".join(
                f"{family} rms<={value['rms_mm_max']:.3g}mm"
                for family, value in face_groups["fit_residuals"].items()
            )
            line += f" | fit {residuals}"
        lines.append(line)

    exact_step = document["exact_step"]
    if exact_step is None:
        lines.append(
            f"exact step: null ({_short(document['absent'].get('exact_step', 'not requested'))})"
        )
    elif exact_step["status"] == "valid":
        lines.append(
            f"exact step: valid{_marker(exact_step['confidence'])} "
            f"({exact_step['shell_count']} shells, {exact_step['face_count']} faces)"
        )
    elif exact_step["status"] is None:
        lines.append(
            f"exact step: unavailable ({_short(exact_step.get('reason') or 'source checkout required')})"
        )
    else:
        lines.append(
            f"exact step: refusal{_marker(exact_step['confidence'])} "
            f"({_short(exact_step['refusal'])})"
        )

    unknowns = document["known_unknowns"]
    shown = unknowns["items"][:unknown_cap]
    lines.append(
        f"known unknowns {len(unknowns['items'])} "
        f"(undecoded byte fraction {unknowns['unaccounted_byte_fraction']:.3f}): "
        + ", ".join(f"{item['id']}{_marker(item['confidence'])}" for item in shown)
        + ("" if len(shown) == len(unknowns["items"]) else ", ...")
    )
    lines.append("markers: [!] confirmed [?] candidate [~] inference [=] assumption [x] negative/unknown")
    return "\n".join(lines) + "\n"


def to_prompt(description, max_tokens: int = 1024) -> str:
    """Render one description as compact, deterministic prompt text.

    ``description`` is a :class:`Description` or its plain dict.
    ``max_tokens`` bounds the rendering with the documented heuristic of
    one token per four characters: the inventory caps are lowered along
    :data:`_PROMPT_LEVELS` until the text fits, and a final hard cut keeps
    the contract for absurdly small budgets.  Ordering is stable (byte
    order from the document, sorted family keys), so equal inputs always
    render equal text.
    """
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1:
        raise ValueError(f"max_tokens: expected a positive int, got {max_tokens!r}")
    document = (
        description.to_dict() if isinstance(description, Description) else description
    )
    if not isinstance(document, dict):
        raise TypeError("description: expected a Description or its dict")
    budget = max_tokens * 4
    for level in _PROMPT_LEVELS:
        text = _render_prompt(document, level)
        if len(text) <= budget:
            return text
    text = _render_prompt(document, _PROMPT_LEVELS[-1])
    if len(text) > budget:
        text = text[: max(0, budget - 16)].rstrip() + "\n[truncated]\n"
    return text
