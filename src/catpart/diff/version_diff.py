"""Structured, fail-closed diff between two CATIA V5 documents (dyn-34).

The first AI-copilot primitive: COMPARE VERSIONS.  :func:`diff_versions`
takes two documents (any ``.CATPart``/``.CATProduct`` bytes) and returns a
schema-validated :class:`VersionDiff` that a language model can reason
over: what the *decoded* semantic layers say changed, and what did not get
explained.

Only decoders that already exist are used, and every claim is labelled
with the confidence of the dictionary entry it relies on
(``docs/format/dictionary.json``):

- **features** -- framed names of the measured feature vocabulary
  (``feature_name_framing``/``feature_type_vocabulary``, confirmed).
  Added/removed are the exact multiset difference; a *rename* is an
  inference that pairs a leftover of one side with a leftover of the
  same type token on the other (``inference``).
- **parameters** -- ``fe``-marked names with an ``e6`` little-endian
  float64 (``parameter_value``, confirmed; the parameter item itself is
  ``candidate``).  Values are compared to a relative :data:`VALUE_REL_TOL`,
  because a save also moves the last bits; the camera of the saved view
  (``viewAngle``, ``focus``, ``zoom`` back to back) is reported like any
  other parameter but marked ``saved_view``; the unit family is
  derived from the measured name suffixes of
  ``docs/evidence/data/spec-tree-parameter-vocabulary.csv``: angle names
  read in degrees (``candidate`` -- dyn-21 decided degrees, the
  dictionary keeps ``angle_units`` unknown) and dimension names in
  millimetres (``inference`` -- ``unit_system`` is a documented
  negative: the unit is carried by the name, coordinates are only
  *plausibly* mm).
- **typed values** -- the integer, string, truth, enumeration, magnitude
  and formula text values of the framed object streams
  (``scan_typed_values``, docs/format/parametric-records.md section 7),
  each named by the objects that own it (``Pad.1 > Limit.1``).  Reported
  only when both sides carry such streams.  They do not count towards
  ``explained_bytes``.
- **constraints** -- on products, the constraint-prefixed pool names
  (``assembly_constraints``, candidate).  On parts the dictionary records
  ``constraints`` as a negative: nothing is decoded, so the section stays
  empty and the bytes stay unexplained.
- **product instances** -- the committed product walk
  (``product_instance_declaration``, confirmed; the placement binding is
  candidate).  Instances match by name; a moved instance reports the
  translation delta and the rotation angle from its transform.
- **geometry** -- when a mesh exports: bbox, signed-volume, triangle and
  face-group deltas, and a per-face-group changed count from area,
  normal and centroid comparison (``inference``: the grouping is the exporter's
  candidate side channel).  No mesh is a recorded reason, never an error.

``unexplained_bytes`` is the honest remainder: the documents are aligned
with a bounded chunk-hash matcher, and a changed byte counts as
*explained* only when a semantic entry above carries a byte span covering
it (a replacement needs both sides covered; a pure insertion/deletion
needs its one side).  Everything else -- geometry records, counters,
ids, opaque containers -- stays unexplained, with at most
:data:`MAX_REGIONS` regions listed (the totals are always exact).  The
diff never claims a semantic change the decoders do not support.

:func:`summarize` renders one deterministic paragraph that only restates
fields of the document -- no interpretation, for LLM consumption.

Dev split only in the evaluation; the function itself is generic and
reads nothing from the filesystem.
"""

from __future__ import annotations

import bisect
import collections
import dataclasses
import difflib
import hashlib
import json
import math
import struct
from pathlib import Path

from catpart.containers import (
    KIND_NOT_A_CATPART,
    KIND_PRODUCT,
    KIND_UNKNOWN,
    detect_kind,
    parse_container_table,
)
from catpart.export.properties import compute_mass_properties_from_flags
from catpart.fixtures_assembly import (
    is_constraint_name,
    read_product_structure,
    scan_structure_pool,
)
from catpart.geometry import store as store_lib
from catpart.geometry.errors import ExportError
from catpart.geometry.export import export_mesh_with_faces
from catpart.parametric.spec_tree import (
    KIND_FEATURE,
    KIND_PARAMETER,
    scan_spec_tree,
)
from catpart.parametric.typed_values import TypedValues, scan_typed_values
from catpart.schema import load_schema
from catpart.schema.validate import validate
from catpart.version import UNKNOWN, detect_version

#: Committed schema of :meth:`VersionDiff.to_dict`.
SCHEMA_NAME = "version-diff-v1"
SCHEMA_VERSION = 1

CONFIDENCE_CONFIRMED = "confirmed"
CONFIDENCE_CANDIDATE = "candidate"
CONFIDENCE_INFERENCE = "inference"

#: The CATIA V5 magic (NUL-stripped form of :func:`catpart.header.parse_header`).
MAGIC = "V5_CFV2"

# ---------------------------------------------------------------------------
# bounded byte alignment


#: Minimum alignment chunk.  The chunk adapts upward so a pair of arbitrary
#: size stays at or below :data:`MAX_CHUNKS` chunks per side.
MIN_CHUNK = 64
MAX_CHUNKS = 20000
#: Equal runs shorter than this are folded into one changed region.
MERGE_GAP = 32
#: Above this many chunk-pair comparisons the matcher is not attempted and
#: the trimmed middle is reported as one coarse region (bounded runtime).
MAX_MATCHER_CELLS = 4_000_000
#: The same bound for one group of typed values, where repeated values make the
#: matcher far slower per cell.  The largest group seen on Dev holds 19.
MAX_TYPED_CELLS = 40_000
#: Cap on the listed unexplained regions (totals stay exact).
MAX_REGIONS = 64
#: Two parameter values closer than this (relative) are one value: CATIA
#: recomputes some of them on save and their last bits move.
VALUE_REL_TOL = 1e-9
#: The camera attributes, in the order the camera pool lists them
#: (``fe_value_record.camera_ids``): where the user looked, not the design.
VIEW_NAMES = ("viewAngle", "focus", "zoom")
#: A bounding-box corner that moves less than this (mm) did not move.
BBOX_MOVE_TOL = 1e-6
#: Cap on each listed typed-value list (the totals stay exact).
MAX_TYPED_ENTRIES = 500
#: Longest string and list written into a typed-value entry.
MAX_TYPED_TEXT = 2000
MAX_TYPED_ITEMS = 100
#: Cap on the per-face-group changed sample (the count stays exact).
FACE_GROUP_SAMPLE = 16


def _chunk_size(size_a: int, size_b: int) -> int:
    return max(MIN_CHUNK, -(-max(size_a, size_b) // MAX_CHUNKS))


def _chunk_hashes(data: bytes, chunk: int) -> list[bytes]:
    return [
        hashlib.blake2b(data[offset : offset + chunk], digest_size=8).digest()
        for offset in range(0, len(data), chunk)
    ]


def _changed_spans(a: bytes, b: bytes) -> list[tuple[int, int, int, int]]:
    """Changed ``(a_lo, a_hi, b_lo, b_hi)`` spans under a bounded alignment.

    Chunk-level hashing (adaptive chunk, at most :data:`MAX_CHUNKS` chunks)
    keeps the matcher linear-ish on the whole-file scale; a span is therefore
    chunk-granular and may overstate a change -- the conservative direction
    for the explained fraction (never over-claims an explanation).
    """
    if a == b:
        return []
    chunk = _chunk_size(len(a), len(b))
    hashes_a = _chunk_hashes(a, chunk)
    hashes_b = _chunk_hashes(b, chunk)
    lo = 0
    hi_a, hi_b = len(hashes_a), len(hashes_b)
    while lo < hi_a and lo < hi_b and hashes_a[lo] == hashes_b[lo]:
        lo += 1
    while hi_a > lo and hi_b > lo and hashes_a[hi_a - 1] == hashes_b[hi_b - 1]:
        hi_a -= 1
        hi_b -= 1
    if (hi_a - lo) * (hi_b - lo) > MAX_MATCHER_CELLS:
        return [(lo * chunk, hi_a * chunk, lo * chunk, hi_b * chunk)]
    matcher = difflib.SequenceMatcher(
        None, hashes_a[lo:hi_a], hashes_b[lo:hi_b], autojunk=False
    )
    spans: list[list[int]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        a_lo = min(len(a), (lo + i1) * chunk)
        a_hi = min(len(a), (lo + i2) * chunk)
        b_lo = min(len(b), (lo + j1) * chunk)
        b_hi = min(len(b), (lo + j2) * chunk)
        if spans and a_lo - spans[-1][1] < MERGE_GAP and b_lo - spans[-1][3] < MERGE_GAP:
            spans[-1][1] = max(spans[-1][1], a_hi)
            spans[-1][3] = max(spans[-1][3], b_hi)
        else:
            spans.append([a_lo, a_hi, b_lo, b_hi])
    return [tuple(span) for span in spans]  # type: ignore[misc]


def _merge_intervals(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for lo, hi in sorted(span for span in spans if span[0] < span[1]):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


class _SpanCollector:
    """Byte spans (per side) that a semantic diff entry explains."""

    def __init__(self) -> None:
        self.a: list[tuple[int, int]] = []
        self.b: list[tuple[int, int]] = []

    def add_a(self, lo: int, hi: int) -> None:
        self.a.append((lo, hi))

    def add_b(self, lo: int, hi: int) -> None:
        self.b.append((lo, hi))

    def merged(self) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
        return _merge_intervals(self.a), _merge_intervals(self.b)


def _covered(
    intervals: list[tuple[int, int]], starts: list[int], lo: int, hi: int
) -> int:
    """Bytes of ``[lo, hi)`` inside the merged ``intervals``."""
    if lo >= hi or not intervals:
        return 0
    index = bisect.bisect_right(starts, lo) - 1
    if index < 0:
        index = 0
    total = 0
    while index < len(intervals) and intervals[index][0] < hi:
        left, right = intervals[index]
        total += max(0, min(right, hi) - max(left, lo))
        index += 1
    return total


# ---------------------------------------------------------------------------
# per-side decoding


def _as_bytes(data) -> bytes:
    if isinstance(data, bytes):
        return data
    if isinstance(data, bytearray):
        return bytes(data)
    return bytes(memoryview(data))


@dataclasses.dataclass(frozen=True)
class _GroupMeasure:
    face_id: int
    component_id: int
    area: float
    normal: tuple[float, float, float]
    centroid: tuple[float, float, float]


@dataclasses.dataclass(frozen=True)
class _MeshMeasure:
    vertex_count: int
    triangle_count: int
    face_group_count: int
    bbox_min: tuple[float, float, float] | None
    bbox_max: tuple[float, float, float] | None
    volume: float | None
    groups: tuple[_GroupMeasure, ...]


@dataclasses.dataclass
class _Side:
    data: bytes
    size: int
    sha256: str
    kind: str
    detected_version: str | None
    spec_items: tuple
    product: dict | None
    product_error: str | None
    constraints: tuple[str, ...]
    mesh: _MeshMeasure | None
    mesh_error: str | None
    typed: TypedValues | None = None


def _mesh_measure(data: bytes) -> _MeshMeasure:
    summary, vertices, triangles, groups = export_mesh_with_faces(data)
    box = summary.get("bounding_box") or {}
    bbox_min = tuple(box.get("min")) if box.get("min") is not None else None
    bbox_max = tuple(box.get("max")) if box.get("max") is not None else None
    mesh_flags = summary.get("mesh") or {}
    mass_props = compute_mass_properties_from_flags(
        vertices,
        triangles,
        manifold=bool(mesh_flags.get("manifold")),
        closed=bool(mesh_flags.get("closed")),
        oriented=bool(mesh_flags.get("oriented")),
    )
    volume = mass_props["volume"] if mass_props["volume_valid"] else None
    group_measures = []
    for group in groups:
        area = 0.0
        normal = [0.0, 0.0, 0.0]
        moment = [0.0, 0.0, 0.0]
        for i, j, k in group.triangles:
            if i >= len(vertices) or j >= len(vertices) or k >= len(vertices):
                continue
            ax, ay, az = vertices[i]
            bx, by, bz = vertices[j]
            cx, cy, cz = vertices[k]
            ux, uy, uz = bx - ax, by - ay, bz - az
            vx, vy, vz = cx - ax, cy - ay, cz - az
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            part = 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz)
            area += part
            moment[0] += part * (ax + bx + cx) / 3.0
            moment[1] += part * (ay + by + cy) / 3.0
            moment[2] += part * (az + bz + cz) / 3.0
            normal[0] += nx
            normal[1] += ny
            normal[2] += nz
        norm = math.sqrt(normal[0] ** 2 + normal[1] ** 2 + normal[2] ** 2)
        unit = (
            (normal[0] / norm, normal[1] / norm, normal[2] / norm)
            if norm > 0.0
            else (0.0, 0.0, 0.0)
        )
        centroid = (
            (moment[0] / area, moment[1] / area, moment[2] / area)
            if area > 0.0
            else (0.0, 0.0, 0.0)
        )
        group_measures.append(
            _GroupMeasure(group.face_id, group.component_id, area, unit, centroid)
        )
    return _MeshMeasure(
        vertex_count=len(vertices),
        triangle_count=len(triangles),
        face_group_count=len(groups),
        bbox_min=bbox_min,  # type: ignore[arg-type]
        bbox_max=bbox_max,  # type: ignore[arg-type]
        volume=volume,
        groups=tuple(group_measures),
    )


def _scan_side(data: bytes, *, mesh: bool) -> _Side:
    digest = hashlib.sha256(data).hexdigest()
    version = detect_version(data)
    container = bool(data) and data[:8].rstrip(b"\x00") == MAGIC.encode("ascii")
    if not container:
        # The spec-tree scan is the one total decoder (it never raises and
        # only yields the measured framing law); everything container-gated
        # (product walk, constraint pool, mesh) stays off, fail-closed.
        return _Side(
            data=data,
            size=len(data),
            sha256=digest,
            kind=KIND_NOT_A_CATPART,
            detected_version=None if version == UNKNOWN else version,
            spec_items=scan_spec_tree(data).items,
            product=None,
            product_error=None,
            constraints=(),
            mesh=None,
            mesh_error=None,
            typed=_scan_typed(data),
        )
    try:
        records = parse_container_table(data)
        kind = detect_kind(records)
    except (TimeoutError, MemoryError):
        raise
    except Exception:  # a malformed table never invents a kind
        kind = KIND_UNKNOWN
    items = scan_spec_tree(data).items
    product: dict | None = None
    product_error: str | None = None
    constraints: tuple[str, ...] = ()
    if kind == KIND_PRODUCT:
        try:
            product = read_product_structure(data)
        except (TimeoutError, MemoryError):
            raise
        except Exception as exc:  # fail closed, never raise
            product_error = type(exc).__name__
        try:
            pool = scan_structure_pool(data)
        except (TimeoutError, MemoryError):
            raise
        except Exception:  # no pool means no constraint names
            pool = None
        if pool is not None:
            constraints = tuple(
                text for text in pool[2] if is_constraint_name(text)
            )
    measured: _MeshMeasure | None = None
    mesh_error: str | None = None
    if mesh:
        try:
            measured = _mesh_measure(data)
        except ExportError as exc:
            mesh_error = exc.error_class
        except (TimeoutError, MemoryError):
            raise
        except Exception as exc:  # a decoder failure is data
            mesh_error = type(exc).__name__
    return _Side(
        data=data,
        size=len(data),
        sha256=digest,
        kind=kind,
        detected_version=None if version == UNKNOWN else version,
        spec_items=items,
        product=product,
        product_error=product_error,
        constraints=constraints,
        mesh=measured,
        mesh_error=mesh_error,
        typed=_scan_typed(data),
    )


def _scan_typed(data: bytes) -> TypedValues | None:
    try:
        return scan_typed_values(data, owners=True)
    except (TimeoutError, MemoryError):
        raise
    except Exception:  # a decoder failure is data
        return None


# ---------------------------------------------------------------------------
# semantic sections


def _feature_token(name: str) -> str:
    stem = name.split(".", 1)[0]
    return stem.rstrip("0123456789") or stem


def _name_span(item) -> tuple[int, int]:
    return item.offset - 1, item.offset + len(item.name.encode("utf-8"))


def _value_span(data: bytes, item) -> tuple[int, int]:
    """The ``e6``+f64 span of a parameter item (name span when not found)."""
    start = item.offset + len(item.name.encode("utf-8"))
    needle = b"\xe6" + struct.pack("<d", item.value)
    pos = data.find(needle, start, start + 32 + len(needle))
    if pos >= 0:
        return pos, pos + len(needle)
    return _name_span(item)


def _confidence_entry(name: str, kind: str, confidence: str) -> dict:
    return {"name": name, "type": kind, "confidence": confidence}


def _diff_features(side_a: _Side, side_b: _Side, spans: _SpanCollector) -> dict:
    items_a = [item for item in side_a.spec_items if item.kind == KIND_FEATURE]
    items_b = [item for item in side_b.spec_items if item.kind == KIND_FEATURE]
    count_a = collections.Counter(item.name for item in items_a)
    count_b = collections.Counter(item.name for item in items_b)
    removed_names = sorted((count_a - count_b).elements())
    added_names = sorted((count_b - count_a).elements())
    by_item_a = {item.name: item for item in items_a}
    by_item_b = {item.name: item for item in items_b}

    leftovers_a: dict[str, list[str]] = collections.defaultdict(list)
    leftovers_b: dict[str, list[str]] = collections.defaultdict(list)
    for name in removed_names:
        leftovers_a[_feature_token(name)].append(name)
    for name in added_names:
        leftovers_b[_feature_token(name)].append(name)
    renamed = []
    still_removed: list[str] = []
    still_added: list[str] = []
    for token in sorted(set(leftovers_a) | set(leftovers_b)):
        olds = sorted(leftovers_a.get(token, []))
        news = sorted(leftovers_b.get(token, []))
        paired = min(len(olds), len(news))
        for old, new in zip(olds[:paired], news[:paired]):
            renamed.append(
                {
                    "type": token,
                    "old_name": old,
                    "new_name": new,
                    "confidence": CONFIDENCE_INFERENCE,
                }
            )
            old_item = by_item_a.get(old)
            new_item = by_item_b.get(new)
            if old_item is not None:
                spans.add_a(*_name_span(old_item))
            if new_item is not None:
                spans.add_b(*_name_span(new_item))
        still_removed.extend(olds[paired:])
        still_added.extend(news[paired:])

    for name in still_removed:
        item = by_item_a.get(name)
        if item is not None:
            spans.add_a(*_name_span(item))
    for name in still_added:
        item = by_item_b.get(name)
        if item is not None:
            spans.add_b(*_name_span(item))

    return {
        "status": "ok",
        "added": [
            _confidence_entry(name, _feature_token(name), CONFIDENCE_CONFIRMED)
            for name in still_added
        ],
        "removed": [
            _confidence_entry(name, _feature_token(name), CONFIDENCE_CONFIRMED)
            for name in still_removed
        ],
        "renamed": renamed,
    }


#: Name-suffix -> (unit, unit confidence).  The suffixes reproduce the
#: committed ``family`` column of spec-tree-parameter-vocabulary.csv; the
#: confidence is the unit's own evidence strength (dictionary entries
#: ``angle_units`` unknown, ``unit_system`` negative), never the value's.
_UNIT_SUFFIXES: tuple[tuple[str, str, str], ...] = (
    ("Angle", "deg", CONFIDENCE_CANDIDATE),
    ("Depth", "mm", CONFIDENCE_INFERENCE),
    ("Diameter", "mm", CONFIDENCE_INFERENCE),
    ("Distance", "mm", CONFIDENCE_INFERENCE),
    ("Height", "mm", CONFIDENCE_INFERENCE),
    ("Length", "mm", CONFIDENCE_INFERENCE),
    ("Offset", "mm", CONFIDENCE_INFERENCE),
    ("Radius", "mm", CONFIDENCE_INFERENCE),
    ("Thickness", "mm", CONFIDENCE_INFERENCE),
    ("Width", "mm", CONFIDENCE_INFERENCE),
)


def _unit_family(name: str) -> tuple[str | None, str | None]:
    for suffix, unit, confidence in _UNIT_SUFFIXES:
        if name.endswith(suffix):
            return unit, confidence
    return None, None


def _parameter_entry(name: str, value: float, saved_view: bool) -> dict:
    unit, unit_confidence = _unit_family(name)
    return {
        "name": name,
        "value": value,
        "unit": unit,
        "unit_confidence": unit_confidence,
        "confidence": CONFIDENCE_CANDIDATE,
        "saved_view": saved_view,
    }


def _parameter_change(name: str, old: float, new: float, saved_view: bool) -> dict:
    unit, unit_confidence = _unit_family(name)
    return {
        "name": name,
        "old": old,
        "new": new,
        "unit": unit,
        "unit_confidence": unit_confidence,
        "confidence": CONFIDENCE_CANDIDATE,
        "saved_view": saved_view,
    }


def _group_parameters(items) -> dict[str, list]:
    groups: dict[str, list] = collections.defaultdict(list)
    for item in items:
        if item.kind == KIND_PARAMETER:
            groups[item.name].append(item)
    return groups


def _view_offsets(items) -> set[int]:
    """Offsets of the camera attributes: the three names back to back.

    The position is part of the rule, so a design parameter that a user named
    ``focus`` or ``zoom`` is not taken for the camera.
    """
    size = len(VIEW_NAMES)
    return {
        item.offset
        for start in range(len(items) - size + 1)
        if tuple(item.name for item in items[start : start + size]) == VIEW_NAMES
        for item in items[start : start + size]
    }


def _value_classes(items) -> dict[float, int]:
    """A class number per value; neighbours within :data:`VALUE_REL_TOL` share it."""
    classes: dict[float, int] = {}
    first: float | None = None
    for value in sorted({item.value for item in items}):
        if first is None or not math.isclose(value, first, rel_tol=VALUE_REL_TOL):
            first = value
            number = len(classes)
        classes[value] = number
    return classes


def _align_parameters(values_a, values_b):
    """Pair the occurrences of one parameter name, equal values first.

    The occurrences are ordered byte-wise; aligning them keeps an equal
    value out of a change when an earlier occurrence was added/removed
    (an index pairing would report a spurious change).
    """
    classes = _value_classes([*values_a, *values_b])
    matcher = difflib.SequenceMatcher(
        None,
        [classes[item.value] for item in values_a],
        [classes[item.value] for item in values_b],
        autojunk=False,
    )
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        olds = values_a[i1:i2]
        news = values_b[j1:j2]
        paired = min(len(olds), len(news))
        yield from zip(olds[:paired], news[:paired])
        for item in olds[paired:]:
            yield item, None
        for item in news[paired:]:
            yield None, item


def _diff_parameters(side_a: _Side, side_b: _Side, spans: _SpanCollector) -> dict:
    groups_a = _group_parameters(side_a.spec_items)
    groups_b = _group_parameters(side_b.spec_items)
    view_a = _view_offsets(side_a.spec_items)
    view_b = _view_offsets(side_b.spec_items)
    added: list[dict] = []
    removed: list[dict] = []
    changed: list[dict] = []
    for name in sorted(set(groups_a) | set(groups_b)):
        values_a = groups_a.get(name, [])
        values_b = groups_b.get(name, [])
        for old_item, new_item in _align_parameters(values_a, values_b):
            if old_item is not None and new_item is not None:
                changed.append(
                    _parameter_change(
                        name,
                        old_item.value,
                        new_item.value,
                        old_item.offset in view_a and new_item.offset in view_b,
                    )
                )
                spans.add_a(*_value_span(side_a.data, old_item))
                spans.add_b(*_value_span(side_b.data, new_item))
            elif old_item is not None:
                removed.append(
                    _parameter_entry(name, old_item.value, old_item.offset in view_a)
                )
                spans.add_a(*_value_span(side_a.data, old_item))
            else:
                added.append(
                    _parameter_entry(name, new_item.value, new_item.offset in view_b)
                )
                spans.add_b(*_value_span(side_b.data, new_item))
    return {
        "status": "ok",
        "added": added,
        "removed": removed,
        "changed": changed,
    }


def _typed_groups(values) -> dict[tuple, list]:
    """Values by what they are: owner path, name, source, kind, stored type."""
    groups: dict[tuple, list] = collections.defaultdict(list)
    for value in values:
        resolved = value.owners is not None
        # Clip each label before joining: a damaged file can carry huge names.
        path = " > ".join(o.label[:MAX_TYPED_TEXT] for o in reversed(value.owners or ()))
        key = (path, value.name, value.source, value.kind, value.type_name or "", resolved)
        groups[key].append(value)
    return groups


def _typed_keys(values_a, values_b) -> tuple[list, list]:
    """One hashable token per value; floats within tolerance share a token."""
    floats = sorted(
        item
        for v in (*values_a, *values_b)
        for item in (v.value if isinstance(v.value, tuple) else (v.value,))
        if isinstance(item, float) and math.isfinite(item)
    )
    classes: dict[float, float] = {}
    first: float | None = None
    for number in floats:
        if first is None or not math.isclose(number, first, rel_tol=VALUE_REL_TOL):
            first = number
        classes[number] = first

    def one(item):
        # The type goes with the class so 1.0 stays apart from 1 and True.
        if isinstance(item, float):
            return ("float", classes.get(item, repr(item)))
        return (type(item).__name__, item)

    def token(v):
        if isinstance(v.value, tuple):
            return (tuple(one(item) for item in v.value), v.is_set)
        return (one(v.value), v.is_set)

    return [token(v) for v in values_a], [token(v) for v in values_b]


def _align_typed(values_a, values_b):
    """Pairs ``(old, new)`` of one group; ``None`` marks an addition or removal.

    The equal ends are trimmed first.  A middle too large for the matcher is
    paired in order, so no group costs more than :data:`MAX_TYPED_CELLS`.
    """
    keys_a, keys_b = _typed_keys(values_a, values_b)
    lo = 0
    while lo < min(len(keys_a), len(keys_b)) and keys_a[lo] == keys_b[lo]:
        lo += 1
    hi_a, hi_b = len(keys_a), len(keys_b)
    while hi_a > lo and hi_b > lo and keys_a[hi_a - 1] == keys_b[hi_b - 1]:
        hi_a, hi_b = hi_a - 1, hi_b - 1
    if (hi_a - lo) * (hi_b - lo) > MAX_TYPED_CELLS:
        opcodes = [("replace", 0, hi_a - lo, 0, hi_b - lo)]
    else:
        opcodes = difflib.SequenceMatcher(
            None, keys_a[lo:hi_a], keys_b[lo:hi_b], autojunk=False
        ).get_opcodes()
    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal":
            continue
        olds = values_a[lo + i1 : lo + i2]
        news = values_b[lo + j1 : lo + j2]
        paired = min(len(olds), len(news))
        for offset in range(paired):
            if keys_a[lo + i1 + offset] != keys_b[lo + j1 + offset]:
                yield olds[offset], news[offset]
        for old in olds[paired:]:
            yield old, None
        for new in news[paired:]:
            yield None, new


def _typed_json(value):
    if isinstance(value, str):
        return value[:MAX_TYPED_TEXT]
    if isinstance(value, tuple):
        return [_typed_json(item) for item in value[:MAX_TYPED_ITEMS]]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _diff_typed_values(side_a: _Side, side_b: _Side) -> dict:
    lists: dict[str, list] = {"added": [], "removed": [], "changed": []}
    totals = dict.fromkeys(lists, 0)
    a, b = side_a.typed, side_b.typed
    decoded = a is not None and b is not None and a.streams > 0 and b.streams > 0
    if decoded:
        groups_a = _typed_groups(a.values)
        groups_b = _typed_groups(b.values)
        # Literals first: they are the stored parameters and constraints, and
        # the cap must not drop them behind the objects' own bookkeeping.
        keys = sorted(set(groups_a) | set(groups_b), key=lambda k: (k[2] != "literal", k))
        for key in keys:
            path, name, source, kind, type_name, resolved = key
            for old, new in _align_typed(groups_a.get(key, []), groups_b.get(key, [])):
                label = "added" if old is None else "removed" if new is None else "changed"
                totals[label] += 1
                if len(lists[label]) >= MAX_TYPED_ENTRIES:
                    continue
                entry = {
                    "path": path[:MAX_TYPED_TEXT] if resolved else None,
                    "name": name[:MAX_TYPED_TEXT],
                    "source": source,
                    "kind": kind,
                    "type_name": type_name[:MAX_TYPED_TEXT] or None,
                    "confidence": CONFIDENCE_CANDIDATE,
                }
                if label == "changed":
                    entry.update(
                        old=_typed_json(old.value),
                        new=_typed_json(new.value),
                        old_set=old.is_set,
                        new_set=new.is_set,
                    )
                else:
                    one = new if old is None else old
                    entry.update(value=_typed_json(one.value), set=one.is_set)
                lists[label].append(entry)
    return {
        "status": "ok" if decoded else "negative",
        **lists,
        "totals": totals,
        "truncated": any(totals[key] > len(lists[key]) for key in lists),
    }


def _constraint_type(name: str) -> str:
    return name.split(".", 1)[0]


def _diff_constraints(side_a: _Side, side_b: _Side, spans: _SpanCollector) -> dict:
    decoded = side_a.kind == KIND_PRODUCT and side_b.kind == KIND_PRODUCT
    if not decoded:
        return {"status": "negative", "added": [], "removed": []}
    count_a = collections.Counter(side_a.constraints)
    count_b = collections.Counter(side_b.constraints)
    removed = sorted((count_a - count_b).elements())
    added = sorted((count_b - count_a).elements())
    for name in removed:
        span = _find_framed_span(side_a.data, name)
        if span is not None:
            spans.add_a(*span)
    for name in added:
        span = _find_framed_span(side_b.data, name)
        if span is not None:
            spans.add_b(*span)
    return {
        "status": "ok",
        "added": [
            _confidence_entry(name, _constraint_type(name), CONFIDENCE_CANDIDATE)
            for name in added
        ],
        "removed": [
            _confidence_entry(name, _constraint_type(name), CONFIDENCE_CANDIDATE)
            for name in removed
        ],
    }


def _find_framed_span(data: bytes, name: str) -> tuple[int, int] | None:
    raw = name.encode("ascii", "replace")
    if not 4 <= len(raw) + 1 <= 40:
        return None
    needle = bytes((len(raw) + 1,)) + raw
    pos = data.find(needle)
    if pos < 0:
        return None
    return pos, pos + len(needle)


def _tolerance_equal(left: float, right: float, *, rel: float = 1e-9) -> bool:
    return abs(left - right) <= rel * max(1.0, abs(left), abs(right))


def _rotation_delta_deg(old, new) -> float | None:
    old_q = old[3:7]
    new_q = new[3:7]
    norm_old = math.sqrt(sum(value * value for value in old_q))
    norm_new = math.sqrt(sum(value * value for value in new_q))
    if norm_old == 0.0 or norm_new == 0.0:
        return None
    dot = sum(o * n for o, n in zip(old_q, new_q)) / (norm_old * norm_new)
    dot = min(1.0, abs(dot))
    return math.degrees(2.0 * math.acos(dot))


def _diff_instances(side_a: _Side, side_b: _Side, spans: _SpanCollector) -> dict:
    if side_a.product is None or side_b.product is None:
        reason = side_a.product_error or side_b.product_error
        return {
            "status": "unavailable",
            "reason": reason,
            "added": [],
            "removed": [],
            "moved": [],
            "placement_changed": [],
        }
    grouped_a: dict[str, list] = collections.defaultdict(list)
    grouped_b: dict[str, list] = collections.defaultdict(list)
    for instance in side_a.product.get("instances") or []:
        grouped_a[instance["instance_name"]].append(instance)
    for instance in side_b.product.get("instances") or []:
        grouped_b[instance["instance_name"]].append(instance)
    added: list[dict] = []
    removed: list[dict] = []
    moved: list[dict] = []
    placement_changed: list[dict] = []
    for name in sorted(set(grouped_a) | set(grouped_b)):
        olds = grouped_a.get(name, [])
        news = grouped_b.get(name, [])
        for instance in olds[len(news) :]:
            removed.append(
                {
                    "instance_name": name,
                    "part_number": instance.get("part_number"),
                    "confidence": CONFIDENCE_CANDIDATE,
                }
            )
            span = _find_framed_span(side_a.data, name)
            if span is not None:
                spans.add_a(*span)
        for instance in news[len(olds) :]:
            added.append(
                {
                    "instance_name": name,
                    "part_number": instance.get("part_number"),
                    "confidence": CONFIDENCE_CANDIDATE,
                }
            )
            span = _find_framed_span(side_b.data, name)
            if span is not None:
                spans.add_b(*span)
        for old, new in zip(olds, news):
            old_t = old.get("transform")
            new_t = new.get("transform")
            if (
                isinstance(old_t, list)
                and isinstance(new_t, list)
                and len(old_t) == 7
                and len(new_t) == 7
                and any(
                    not _tolerance_equal(o, n) for o, n in zip(old_t, new_t)
                )
            ):
                translation = [
                    new_t[0] - old_t[0],
                    new_t[1] - old_t[1],
                    new_t[2] - old_t[2],
                ]
                if all(math.isfinite(value) for value in translation):
                    moved.append(
                        {
                            "instance_name": name,
                            "translation_delta": translation,
                            "rotation_delta_deg": _rotation_delta_deg(old_t, new_t),
                            "confidence": CONFIDENCE_CANDIDATE,
                        }
                    )
                    _explain_transform(side_a, old_t, spans, "a")
                    _explain_transform(side_b, new_t, spans, "b")
            elif old.get("placement_status") != new.get("placement_status"):
                placement_changed.append(
                    {
                        "instance_name": name,
                        "old_status": old.get("placement_status"),
                        "new_status": new.get("placement_status"),
                        "confidence": CONFIDENCE_CANDIDATE,
                    }
                )
    return {
        "status": "ok",
        "reason": None,
        "added": added,
        "removed": removed,
        "moved": moved,
        "placement_changed": placement_changed,
    }


def _explain_transform(side: _Side, transform, spans: _SpanCollector, which: str) -> None:
    """Explain a transform's translation/quaternion bytes when unambiguous."""
    data = side.data
    for values in (transform[0:3], transform[3:7]):
        needle = b"".join(struct.pack("<d", value) for value in values)
        first = data.find(needle)
        if first < 0 or data.find(needle, first + 1) >= 0:
            continue
        if which == "a":
            spans.add_a(first, first + len(needle))
        else:
            spans.add_b(first, first + len(needle))


def _diff_geometry(side_a: _Side, side_b: _Side, *, mesh: bool) -> dict:
    base = {
        "status": "unavailable",
        "reason": None,
        "mesh_a": None,
        "mesh_b": None,
        "bbox_delta": None,
        "volume_delta": None,
        "triangle_count_delta": None,
        "face_group_count_delta": None,
        "face_groups_changed": None,
        "face_groups_added": None,
        "face_groups_removed": None,
        "face_groups_changed_sample": [],
        "confidence": CONFIDENCE_CANDIDATE,
    }
    if not mesh:
        base["status"] = "skipped"
        base["reason"] = "mesh not requested"
        return base
    if side_a.data == side_b.data:
        base["status"] = "skipped"
        base["reason"] = "inputs are byte-identical"
        return base
    base["mesh_a"] = _mesh_document(side_a.mesh) if side_a.mesh is not None else None
    base["mesh_b"] = _mesh_document(side_b.mesh) if side_b.mesh is not None else None
    if side_a.mesh is None or side_b.mesh is None:
        reasons = [
            f"{label}: {side.mesh_error or 'no mesh'}"
            for label, side in (("A", side_a), ("B", side_b))
            if side.mesh is None
        ]
        base["reason"] = "; ".join(reasons)[:200]
        return base
    ma, mb = side_a.mesh, side_b.mesh
    base.update(
        status="ok",
        triangle_count_delta=mb.triangle_count - ma.triangle_count,
        face_group_count_delta=mb.face_group_count - ma.face_group_count,
    )
    if ma.bbox_min is not None and mb.bbox_min is not None:
        delta = {
            "min": [b - a for a, b in zip(ma.bbox_min, mb.bbox_min)],
            "max": [b - a for a, b in zip(ma.bbox_max, mb.bbox_max)],
            "extent": [
                (mb.bbox_max[i] - mb.bbox_min[i]) - (ma.bbox_max[i] - ma.bbox_min[i])
                for i in range(3)
            ],
        }
        if all(
            math.isfinite(value)
            for key in ("min", "max", "extent")
            for value in delta[key]
        ):
            base["bbox_delta"] = delta
    if ma.volume is not None and mb.volume is not None:
        base["volume_delta"] = _finite(mb.volume - ma.volume)
    groups_a = {(g.face_id, g.component_id): g for g in ma.groups}
    groups_b = {(g.face_id, g.component_id): g for g in mb.groups}
    changed = 0
    sample: list[dict] = []
    for key in sorted(groups_a.keys() & groups_b.keys()):
        old, new = groups_a[key], groups_b[key]
        scale = max(1.0, abs(old.area), abs(new.area))
        normal_dot = max(-1.0, min(1.0, sum(o * n for o, n in zip(old.normal, new.normal))))
        shift = math.dist(old.centroid, new.centroid)
        reach = max(1.0, *map(abs, old.centroid), *map(abs, new.centroid))
        if (
            abs(old.area - new.area) > 1e-6 * scale
            or normal_dot < 1.0 - 1e-9
            or shift > 1e-6 * reach
        ):
            changed += 1
            # A group measured from an unusable vertex has no area to state.
            if len(sample) < FACE_GROUP_SAMPLE and math.isfinite(new.area - old.area):
                sample.append(
                    {
                        "face_id": key[0],
                        "component_id": key[1],
                        "area_delta": new.area - old.area,
                        "normal_dot": normal_dot,
                        "centroid_shift": _finite(shift),
                    }
                )
    base["face_groups_changed"] = changed
    base["face_groups_added"] = len(groups_b.keys() - groups_a.keys())
    base["face_groups_removed"] = len(groups_a.keys() - groups_b.keys())
    base["face_groups_changed_sample"] = sample
    base["confidence"] = CONFIDENCE_INFERENCE
    return base


def _finite(value):
    """``value`` when it is a finite number, else ``None`` (JSON-safe)."""
    if isinstance(value, (int, float)) and math.isfinite(value):
        return value
    return None


def _finite_triple(values):
    if values is None:
        return None
    out = [_finite(value) for value in values]
    return out if all(value is not None for value in out) else None


def _mesh_document(measure: _MeshMeasure) -> dict:
    return {
        "vertex_count": measure.vertex_count,
        "triangle_count": measure.triangle_count,
        "face_group_count": measure.face_group_count,
        "bbox_min": _finite_triple(measure.bbox_min),
        "bbox_max": _finite_triple(measure.bbox_max),
        "volume": _finite(measure.volume),
    }


# ---------------------------------------------------------------------------
# unexplained bytes


def _structure_regions(data: bytes) -> list[tuple[int, int, str]]:
    """Known fixed/decoded territories of one document, for region labels."""
    regions: list[tuple[int, int, str]] = [(0, min(32, len(data)), "header")]
    try:
        blocks = store_lib.valid_blocks(data)
    except (TimeoutError, MemoryError):
        raise
    except Exception:  # a malformed table just labels less
        blocks = []
    d8 = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
    for start, name in blocks:
        if name != "CATStdCont":
            continue
        try:
            end = store_lib.probe_region(data, start, blocks, d8)
        except (TimeoutError, MemoryError):
            raise
        except Exception:
            continue
        regions.append((start, min(end, len(data)), "geometry-store"))
    return regions


def _spec_tree_spans(side: _Side) -> list[tuple[int, int]]:
    spans = [_name_span(item) for item in side.spec_items]
    for item in side.spec_items:
        if item.kind == KIND_PARAMETER:
            spans.append(_value_span(side.data, item))
    return spans


def _classify_structure(
    offset: int,
    fixed: list[tuple[int, int, str]],
    spec_spans: list[tuple[int, int]],
    trailer_start: int,
) -> str:
    for lo, hi, label in fixed:
        if lo <= offset < hi:
            return label
    for lo, hi in spec_spans:
        if lo <= offset < hi:
            return "spec-tree"
    if offset >= trailer_start:
        return "trailer"
    return "payload"


def _trailer_start(side: _Side) -> int:
    data = side.data
    marker = b"CB__END\x00"
    pos = data.rfind(marker)
    if pos >= 0:
        return pos
    return len(data)


def _diff_bytes(side_a: _Side, side_b: _Side, spans: _SpanCollector) -> dict:
    a, b = side_a.data, side_b.data
    explained_a, explained_b = spans.merged()
    starts_a = [lo for lo, _ in explained_a]
    starts_b = [lo for lo, _ in explained_b]
    changed_spans = _changed_spans(a, b)
    fixed_a = _structure_regions(a)
    spec_a = _spec_tree_spans(side_a)
    trailer_a = _trailer_start(side_a)
    total = 0
    explained = 0
    regions: list[dict] = []
    omitted = 0
    for a_lo, a_hi, b_lo, b_hi in changed_spans:
        length = max(a_hi - a_lo, b_hi - b_lo)
        if length <= 0:
            continue
        total += length
        cov_a = _covered(explained_a, starts_a, a_lo, a_hi)
        cov_b = _covered(explained_b, starts_b, b_lo, b_hi)
        if a_hi > a_lo and b_hi > b_lo:
            counted = min(cov_a, cov_b)
        elif a_hi > a_lo:
            counted = cov_a
        else:
            counted = cov_b
        explained += counted
        if counted >= length:
            continue
        if len(regions) >= MAX_REGIONS:
            omitted += 1
            continue
        regions.append(
            {
                "structure": _classify_structure(
                    a_lo if a_hi > a_lo else b_lo,
                    fixed_a,
                    spec_a,
                    trailer_a,
                ),
                "offset_a": a_lo,
                "offset_b": b_lo,
                "length": length,
                "explained": counted,
            }
        )
    unexplained = total - explained
    return {
        "changed": total,
        "explained": explained,
        "unexplained": unexplained,
        "fraction": (unexplained / total) if total else 0.0,
        "regions_listed": len(regions),
        "truncated": omitted > 0,
        "regions": regions,
    }


# ---------------------------------------------------------------------------
# the document


@dataclasses.dataclass(frozen=True)
class VersionDiff:
    """A schema-validated version-diff document.

    ``document`` is the JSON-serialisable dict described by
    ``src/catpart/schema/version-diff-v1.json``; the accessors return deep
    copies so a consumer cannot mutate the cached document.
    """

    document: dict

    def to_dict(self) -> dict:
        return json.loads(json.dumps(self.document))

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.document, indent=indent, sort_keys=False)

    def __getitem__(self, key: str):
        return self.document[key]


def _input_document(side: _Side) -> dict:
    return {
        "size": side.size,
        "sha256": side.sha256,
        "kind": side.kind,
        "detected_version": side.detected_version,
    }


def _limits(side_a: _Side, side_b: _Side, *, mesh: bool) -> list[str]:
    limits = [
        "parameters: the value slot is confirmed, the parameter record layout is candidate",
        f"parameters: values closer than {VALUE_REL_TOL:g} (relative) count as equal; a save moves the last bits",
        "typed values: framed object streams only, candidate; units are not stated and the bytes do not count as explained",
        "units: no unit is stored; degree/millimetre are name-suffix readings, not decoded fields",
        "constraints on parts: dictionary entry 'constraints' is a documented negative",
        "geometry: the mesh is the stored tessellation, not the B-Rep; volume is guarded and withheld (null) on open, non-manifold, unoriented, zero-volume, or ambiguous shells",
        "unexplained bytes: chunk-granular alignment; only spans carried by a semantic entry count as explained",
    ]
    if not mesh:
        limits.append("geometry: mesh=False, no mesh was decoded")
    if side_a.kind != KIND_PRODUCT or side_b.kind != KIND_PRODUCT:
        limits.append("product instances/constraints: decoded only when both sides are CATProducts")
    if side_a.kind == KIND_NOT_A_CATPART or side_b.kind == KIND_NOT_A_CATPART:
        limits.append(
            "not a CATIA V5 container: only the total spec-tree and typed-value scans ran; "
            "product and geometry decoders did not"
        )
    return limits


def diff_versions(a_bytes, b_bytes, *, mesh: bool = True) -> VersionDiff:
    """Diff two CATIA V5 documents and return a schema-validated document.

    Pure: no file is opened, the inputs are not mutated.  Garbage input is
    fail-closed: no decoder claims anything it cannot decode, the byte
    regions stay ``unexplained`` and every section records why it is empty.
    """
    a = _as_bytes(a_bytes)
    b = _as_bytes(b_bytes)
    return _compare(_scan_side(a, mesh=mesh), _scan_side(b, mesh=mesh), mesh=mesh)


def diff_files(path_a: Path, path_b: Path) -> tuple[VersionDiff, bytes, bytes]:
    """:func:`diff_versions` of two files, plus the bytes it compared.

    Scanning one side needs far more memory than the file itself, so the
    first file is let go while the second one is scanned and read again
    afterwards.  A path that cannot be read twice (a pipe) stays in memory.
    """
    a = path_a.read_bytes()
    side_a = _scan_side(a, mesh=True)
    reread = path_a.is_file()
    if reread:
        side_a.data = b""
        del a
    b = path_b.read_bytes()
    side_b = _scan_side(b, mesh=True)
    if reread:
        a = path_a.read_bytes()
        if hashlib.sha256(a).hexdigest() != side_a.sha256:
            raise OSError(f"{path_a}: changed while it was being compared")
        side_a.data = a
    return _compare(side_a, side_b, mesh=True), a, b


def _compare(side_a: _Side, side_b: _Side, *, mesh: bool) -> VersionDiff:
    a, b = side_a.data, side_b.data
    spans = _SpanCollector()
    features = _diff_features(side_a, side_b, spans)
    parameters = _diff_parameters(side_a, side_b, spans)
    typed_values = _diff_typed_values(side_a, side_b)
    constraints = _diff_constraints(side_a, side_b, spans)
    instances = _diff_instances(side_a, side_b, spans)
    geometry = _diff_geometry(side_a, side_b, mesh=mesh)
    byte_diff = _diff_bytes(side_a, side_b, spans)
    changed = byte_diff["changed"]
    explained = byte_diff["explained"]
    document = {
        "schema_version": SCHEMA_VERSION,
        "inputs": {"a": _input_document(side_a), "b": _input_document(side_b)},
        "file": {
            "identical": a == b,
            "changed_bytes": changed,
            "explained_bytes": explained,
            "explained_fraction": (explained / changed) if changed else 1.0,
            "unexplained_bytes": byte_diff["unexplained"],
        },
        "features": features,
        "parameters": parameters,
        "typed_values": typed_values,
        "constraints": constraints,
        "product_instances": instances,
        "geometry": geometry,
        "unexplained_bytes": {
            "total": byte_diff["unexplained"],
            "fraction": byte_diff["fraction"],
            "regions_listed": byte_diff["regions_listed"],
            "truncated": byte_diff["truncated"],
            "regions": byte_diff["regions"],
        },
        "limits": _limits(side_a, side_b, mesh=mesh),
    }
    validate(document, load_schema(SCHEMA_NAME))
    return VersionDiff(document)


# ---------------------------------------------------------------------------
# deterministic natural-language summary


def _fmt(value: float) -> str:
    if value == 0:
        return "0"
    return f"{value:.6g}"


def _short_types(entries: list[dict], key: str = "type") -> str:
    counts = collections.Counter(entry[key] for entry in entries)
    return ", ".join(f"{name} {count}" for name, count in sorted(counts.items()))


def _typed_label(entry: dict) -> str:
    return " > ".join(part for part in (entry["path"], entry["name"]) if part)


def _typed_text(value) -> str:
    if isinstance(value, float):
        return _fmt(value)
    if isinstance(value, str):
        return json.dumps(value if len(value) <= 60 else value[:57] + "...", ensure_ascii=False)
    return json.dumps(value)


def summarize(diff) -> str:
    """One deterministic paragraph restating the document's fields.

    No interpretation and no number that is not in the document: each
    sentence is emitted only when its section carries entries.
    """
    document = diff.document if isinstance(diff, VersionDiff) else diff
    inputs = document["inputs"]
    file = document["file"]
    sentences = [
        "Version diff of "
        f"{inputs['a']['kind']} {inputs['a']['size']} B vs "
        f"{inputs['b']['kind']} {inputs['b']['size']} B: "
        + ("the documents are byte-identical." if file["identical"] else
           f"{file['changed_bytes']} bytes differ, "
           f"{file['explained_bytes']} explained "
           f"({100.0 * file['explained_fraction']:.1f}%) and "
           f"{file['unexplained_bytes']} unexplained.")
    ]
    features = document["features"]
    if features["added"] or features["removed"] or features["renamed"]:
        sentences.append(
            "Features: "
            f"{len(features['added'])} added, "
            f"{len(features['removed'])} removed, "
            f"{len(features['renamed'])} renamed"
            + (
                f" (added types: {_short_types(features['added'])})."
                if features["added"]
                else "."
            )
        )
    parameters = {
        key: [entry for entry in document["parameters"][key] if not entry.get("saved_view")]
        for key in ("added", "removed", "changed")
    }
    if parameters["added"] or parameters["removed"] or parameters["changed"]:
        pieces = []
        if parameters["changed"]:
            named = ", ".join(
                f"{entry['name']} {_fmt(entry['old'])} -> {_fmt(entry['new'])}"
                for entry in parameters["changed"][:6]
            )
            more = len(parameters["changed"]) - 6
            pieces.append(
                f"{len(parameters['changed'])} changed ({named}"
                + (f", +{more} more" if more > 0 else "")
                + ")"
            )
        if parameters["added"]:
            pieces.append(f"{len(parameters['added'])} added")
        if parameters["removed"]:
            pieces.append(f"{len(parameters['removed'])} removed")
        sentences.append("Parameters: " + ", ".join(pieces) + ".")
    typed = document.get("typed_values")
    if typed and any(typed["totals"].values()):
        totals = typed["totals"]
        pieces = []
        if totals["changed"]:
            named = ", ".join(
                f"{_typed_label(entry)} {_typed_text(entry['old'])} -> {_typed_text(entry['new'])}"
                for entry in typed["changed"][:6]
            )
            more = totals["changed"] - min(6, len(typed["changed"]))
            pieces.append(
                f"{totals['changed']} changed ({named}"
                + (f", +{more} more" if more > 0 else "")
                + ")"
            )
        if totals["added"]:
            pieces.append(f"{totals['added']} added")
        if totals["removed"]:
            pieces.append(f"{totals['removed']} removed")
        sentences.append("Typed values: " + ", ".join(pieces) + ".")
    view = {
        key: sum(1 for entry in document["parameters"][key] if entry.get("saved_view"))
        for key in ("changed", "added", "removed")
    }
    if any(view.values()):
        sentences.append(
            "Saved view (camera, not the design): "
            + ", ".join(f"{count} {key}" for key, count in view.items() if count)
            + "."
        )
    constraints = document["constraints"]
    if constraints["added"] or constraints["removed"]:
        sentences.append(
            "Constraints: "
            f"{len(constraints['added'])} added, "
            f"{len(constraints['removed'])} removed."
        )
    instances = document["product_instances"]
    if instances["added"] or instances["removed"] or instances["moved"] or instances[
        "placement_changed"
    ]:
        sentences.append(
            "Product instances: "
            f"{len(instances['added'])} added, "
            f"{len(instances['removed'])} removed, "
            f"{len(instances['moved'])} moved, "
            f"{len(instances['placement_changed'])} placement-changed."
        )
    geometry = document["geometry"]
    if geometry["status"] == "ok":
        pieces = []
        if geometry["bbox_delta"] is not None:
            pieces.append(
                "bbox extent delta "
                + ", ".join(_fmt(v) for v in geometry["bbox_delta"]["extent"])
            )
            corners = {key: geometry["bbox_delta"][key] for key in ("min", "max")}
            if any(abs(v) > BBOX_MOVE_TOL for delta in corners.values() for v in delta):
                pieces.extend(
                    f"bbox {key} delta " + ", ".join(_fmt(v) for v in delta)
                    for key, delta in corners.items()
                )
        if geometry["volume_delta"] is not None:
            pieces.append(f"volume delta {_fmt(geometry['volume_delta'])}")
        if geometry["triangle_count_delta"] is not None:
            pieces.append(
                f"triangle delta {geometry['triangle_count_delta']:+d}"
            )
        if geometry["face_groups_changed"] is not None:
            pieces.append(
                f"face groups changed {geometry['face_groups_changed']} "
                f"(+{geometry['face_groups_added']} / "
                f"-{geometry['face_groups_removed']})"
            )
        sentences.append("Geometry (" + geometry["confidence"] + "): " + "; ".join(pieces) + ".")
    else:
        sentences.append(
            f"Geometry: {geometry['status']}"
            + (f" ({geometry['reason']})." if geometry["reason"] else ".")
        )
    unexplained = document["unexplained_bytes"]
    sentences.append(
        f"Unexplained regions listed: {unexplained['regions_listed']}"
        + (" (truncated)." if unexplained["truncated"] else ".")
    )
    return " ".join(sentences)
