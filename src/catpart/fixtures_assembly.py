"""Synthetic multi-file assembly fixture generator and test harness (Spec F #45 §9.1).

Design Authority: `docs/specs/phase6-assembly-viewer-spec.md` (§9.1).
Prior Fixture Generator: `tests/fixtures_gen.py` (Phase 5 A2 fixture discipline).
Pairing Laws & Constraints: `docs/evidence/2026-11-14-p2-pool-pairing.md`,
`scripts/triage/p26_instance_binding.py`, and `port/src/product/`.

This module generates 4 distinct synthetic assembly fixtures exercising the 4 canonical
classification states defined in the declared P4 Assembly Bar:
1. `fixture_assembly_canonical`: 1 root `.CATProduct` + 3 `.CATPart` files (`Base`, `Arm`, `Bolt`).
   Exercises `Resolved & Placed` with known non-zero translation ([10.0, 20.0, 30.0]) and 90-degree rotation.
2. `fixture_assembly_identity`: 1 root `.CATProduct` with no `_Position` tokens + 2 `.CATPart` files (`Plate`, `Cover`).
   Exercises `Resolved & Identity`.
3. `fixture_assembly_partial`: 1 root `.CATProduct` declaring 4 parts (`Housing`, `Gear`, `Shaft`, `Pin`),
   but user supplies only 2 `.CATPart` files (`Housing`, `Gear`).
   Exercises `Unresolved Part` (verifies nodes are rendered in tree with warning badge, never omitted).
4. `fixture_assembly_undecodable`: 1 root `.CATProduct` carrying legacy undecodable placement tags.
   Exercises `Undecodable Placement` (verifies anti-masking invariant: rejected from identity fallback).

Packaging utilities:
- `package_to_zip`: package any fixture into a `.zip` archive bytes/file for client-side ingestion testing.
- `write_to_directory`: write fixture files to a directory structure on disk.

Python Reference Inspection & Classification:
- `read_product_structure`: decodes `.CATProduct` structure pool, instances, and transforms.
- `classify_assembly`: evaluates instance resolution against uploaded files into the 4 canonical states.
"""

from __future__ import annotations

import dataclasses
import io
import math
import os
import re
import struct
import zipfile
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from catpart.identity import parse_document_name
from catpart.version import detect_version

# --- Binary Framing Constants & Signatures -----------------------------------

MAGIC = b"V5_CFV2\x00"
CNEXTINFOS_LINE = (
    b"NOTHING-CNEXTINFOS-UpdateVersion-StreamBlock-SafeEarlyBlock-"
    b"StrongEarly&V5R21SP0HF0 built on 01-15-2014.20.00"
)
TRAILER_MARKER = b"CB__END\x00"

RECORD_F5 = 0x006C0001
RECORD_ANCHOR = 0x20810002
RECORD_TAIL = b"\x03\x00\xf7\x00\x03\x00\x00\x00"
TABLE_ID_CONTAINERS = 0x00030001

FRAME_MARK = b"\xfe\x7c"
FRAME_TAG_POOL = 0x02
_POOL_HEADER = FRAME_MARK + bytes([FRAME_TAG_POOL])

RECORD_129B_MAGIC_R20 = b"\xb5\x13\x27\x79"
RECORD_129B_MAGIC_R20_ALT = b"\xb5\x03\x27\x79"
SEPARATOR_BYTE = 0x80

#: 3-byte prefixes of the two 129-byte record magics (fast scan gate).
_129B_PREFIXES = (RECORD_129B_MAGIC_R20[:3], RECORD_129B_MAGIC_R20_ALT[:3])
_129B_HEADER_RE = re.compile(
    b"(?:"
    + b"|".join(re.escape(prefix) for prefix in _129B_PREFIXES)
    + b").{5}"
    + re.escape(bytes([SEPARATOR_BYTE])),
    re.DOTALL,
)
#: Header of the 81-byte connector point record.
_81B_HEADER_RE = re.compile(
    re.escape(b"\xb5\x13\x0e\x49") + b".{4}" + re.escape(bytes([SEPARATOR_BYTE])),
    re.DOTALL,
)
#: Historical placement-count gate: ``abs(|[d3..d6]|^2 - 1) <= 1e-9``.
#:
#: The 129-byte layer is a connector/constraint layer, not a placement layer
#: (P3PL-2): the ordinal binding count law was derived on this accidental
#: quaternion-shaped subset.  It is kept for the placement scan only, so
#: coso/servo's ``_Position`` attribution does not move (the Rust twin keeps
#: the same split in ``port/src/product/transforms.rs``).
_LEGACY_PLACEMENT_TOL = 1e-9

# `_Position` value-layer headers (P3 position-layer segmentation). The 8d81
# matrix that follows is an explicit instance position, an identity attribute
# frame (constraint/connector placeholder, never bound), or the product-root
# position (excluded).
POSITION_EXPLICIT_HEADER = b"\xe8\xf4\x07\x37"
POSITION_IDENTITY_HEADER = b"\xe9\xf4\x07\x04\x37"
POSITION_ROOT_HEADER = b"\xe8\xe0\x07\x37"
IDENTITY_TRANSFORM = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]

# W9 law R: a quaternion w this close to 1 is an identity rotation — it
# cannot witness a placement, so the shared-body refusal stands (|qw| below
# this bound is a real rotation and witnesses one).
_ROTATION_WITNESS_IDENTITY = 1.0 - 1e-9

POOL_TOKENS: tuple[str, ...] = (
    "ASMPRODUCT",
    "PRDREP",
    "PRDBAGREP",
    "_Component",
    "_PartNumber",
    "_RefProduct",
    "_InstanceName",
    "_Position",
    "CONNECTOR",
    "CONNECTION",
    "IsRoot",
    "_Version",
    "_Reps",
    "3DIC",
)
_POOL_TOKEN_BYTES: frozenset[bytes] = frozenset(t.encode("ascii") for t in POOL_TOKENS)
_MAX_WALKED_ITEMS_FACTOR = 4

CLASS_TOKENS: frozenset[str] = frozenset({
    "ASMPRODUCT",
    "PRDREP",
    "PRDBAGREP",
    "CONNECTOR",
    "CONNECTION",
    "CONNECTORSFAMILY",
    "ASMGEOMETRY",
    "PUBLISHING",
    "IsRoot",
    "ElecLogTerm",
    "ElecLogicalTermination",
    "ElecCavity",
    "AdaptativeSupport",
    "R15HEADER",
})

# V5R26 name-table pools (ticket #68). In this generation the structure pool
# body is an interned **name table**: `_InstanceName` appears once as schema
# vocabulary and the value items are the names of the components the document
# lists. No per-instance markers exist, so the pairing passes above extract
# nothing and this branch fills the gap. The gate is deliberately narrow:
# framed pool without the `CATMechProdCont` container, carrying the
# `PRDBAGREP` + `3DIC` bag schema, and only when the passes found zero
# instances (a file the existing laws already decode is never re-decided).
NAME_TABLE_HEAD_DEPTH = 22
NAME_TABLE_SCHEMA_TOKENS: frozenset[str] = frozenset({
    "ASMProduct",
    "_BagRepsList",
    "_PrdVersion",
    "_PubConnectors",
    "_AttrForLiterals",
    "_RefProduct",
    "_Disciplines",
    "PRDBAGREP",
    "3DIC",
    "_Reps",
    "_Version",
    "IsRoot",
    "PRDREP",
    "TEMP",
})
CATMECH_PROD_CONTAINER = "CATMechProdCont"

CONSTRAINT_PREFIXES: tuple[str, ...] = (
    "coincidence",
    "coïncidence",
    "cx_coincidence",
    "surface contact",
    "contact surfacique",
    "cx_surface contact",
    "offset",
    "décalage",
    "fix",
    "fixe",
    "angle",
    "contact linéique",
    "line contact",
    "contact ponctuel",
    "point contact",
    "parallelism",
    "parallélisme",
    "perpendicularity",
    "perpendicularité",
)

DOT_SHAPE = re.compile(r"^.+\.[0-9]{1,4}\Z", re.DOTALL)
COLON_SHAPE = re.compile(r"^.+:[0-9]{1,4}\Z", re.DOTALL)
USCORE_SHAPE = re.compile(r"^.+_[0-9]{1,4}\Z", re.DOTALL)
R15_ENTRY = re.compile(rb"\xfe\xfe?[\x01-\x7f]([\x20-\x7e]{3,60})\x80")
BINARY_SENTINEL = "\x00binary"
_TEXT_BYTES = bytes([0x0A, *range(0x20, 0x7F), *range(0x80, 0x100)])

KIND_RECORDS: dict[str, tuple[tuple[str, str], ...]] = {
    "part": (
        ("CATPrtCont", "CATProdCont"),
        ("CATFeatCont", "CATPrtCont"),
        ("CGMGeom", "CATContainer"),
    ),
    "product": (
        ("CATProdCont", "CATContainer"),
        ("CATMechProdCont", "CATContainer"),
    ),
}

# --- Data Structures ---------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class AssemblyFixture:
    """A synthetic multi-file assembly fixture."""

    name: str
    product_filename: str
    product_bytes: bytes
    part_files: dict[str, bytes]
    expected_classifications: dict[str, str]
    transforms: dict[str, dict[str, Any]] = dataclasses.field(default_factory=dict)
    metadata: dict[str, Any] = dataclasses.field(default_factory=dict)

    @property
    def files(self) -> dict[str, bytes]:
        """All files in the fixture: root product plus all component parts."""
        d = {self.product_filename: self.product_bytes}
        d.update(self.part_files)
        return d


# --- Container & Framing Byte Assembly Primitives ----------------------------


def ceil8(n: int) -> int:
    """Round up to the nearest multiple of 8."""
    return ((n + 7) // 8) * 8


def container_record(
    name: str,
    parent_name: str,
    *,
    stream_id: int = 1,
    weight: int = 11,
    table_id: int = TABLE_ID_CONTAINERS,
    index: int = 1,
    guid: bytes = bytes(16),
) -> bytes:
    """One container-name table record in the B1 layout (law T1/T3)."""
    names = name.encode("ascii") + b"\x00" + parent_name.encode("ascii") + b"\x00"
    area = ceil8(len(names))
    prefix = struct.pack(
        "<8I",
        stream_id,
        weight,
        table_id,
        index,
        RECORD_F5,
        2,  # f6 constant
        0,  # f7
        0,  # f8 constant
    )
    prefix += struct.pack("<2I", RECORD_ANCHOR, area // 8 + 1)
    return prefix + names + b"\x00" * (area - len(names)) + RECORD_TAIL + guid


def registration_block(tag: int = 0x4E) -> bytes:
    """Writer registration block (B1): tag + length-prefixed strings."""
    return (
        bytes([tag])
        + struct.pack("<I", 17)
        + b"DASSAULT-SYSTEMES"
        + struct.pack("<I", 5)
        + b"CATIA"
        + struct.pack("<I", 6)
        + b"041803"
    )


def storage_property_block(name1: bytes, name2: bytes = b"") -> bytes:
    """One CATStorageProperty block with the given name1/name2 (B3/C3)."""
    block = b"\x34\x12" + b"CATStorageProperty"
    block += b"\x80\x01\x00\x00\x00\x00\x22\x0c\x00\x00\x00"
    block += b"\x34\x01\x01\x00" + b"\x34\x10" + b"CATUnicodeString"
    block += b"\xa0\x02\x00\x00\x00\x00\x34" + bytes([len(name1)]) + name1 + b"\x9f"
    block += b"\xa0\x02\x00\x00\x00\x00\x34"
    block += bytes([len(name2)]) + name2 + b"\x9f"
    block += b"\x3b\x10" + bytes(16) + b"\x9f"
    return block


def catia_identity_block(name2: bytes = b"") -> bytes:
    """One CATStorageProperty identity block named CATIA (C3 phase A)."""
    return storage_property_block(b"CATIA", name2)


def build_catfile(
    *,
    records: tuple[tuple[str, str], ...] = KIND_RECORDS["product"],
    payload: bytes = b"",
    identity_name2: str | bytes | None = None,
    header_dword: int = 0x0000_0100,
    pad_before_table: int = 0x600,
) -> bytes:
    """Assemble a minimal, structurally genuine CATIA V5-shaped container file."""
    header = MAGIC[:8].ljust(8, b"\x00")
    header += struct.pack(">I", header_dword)
    header += b"\x00" * 4  # dword12 patched below
    header += b"\xff" * 8
    header += b"\x00" * 8
    assert len(header) == 32

    body = [header, b"\x00" * pad_before_table]
    for i, (name, parent_name) in enumerate(records):
        body.append(
            container_record(
                name,
                parent_name,
                stream_id=1 + 5 * i,
                index=i + 1,
                guid=struct.pack(">QQ", 0, 0x1AE0 + i),
            )
        )
    body.append(b"\x00\x00\x00\x00" + CNEXTINFOS_LINE)
    if identity_name2 is not None:
        if isinstance(identity_name2, str):
            identity_name2 = identity_name2.encode("ascii")
        body.append(catia_identity_block(identity_name2))
    body.append(payload)

    registration_offset = sum(len(part) for part in body)
    body.append(registration_block())

    data = b"".join(body)
    final_size = len(data) + 36
    dword12 = final_size - header_dword
    if not 0 <= dword12 <= 0xFFFFFFFF:
        dword12 = 0
    data = data[:12] + struct.pack(">I", dword12) + data[16:]

    trailer = (
        struct.pack(
            ">7I",
            1,
            registration_offset,
            0xE7,
            0xE7,
            0,
            0,
            dword12,
        )
        + TRAILER_MARKER
    )
    return data + trailer


# --- Pool & Transform Record Generators ---------------------------------------


def encode_short_item(text: str | bytes) -> bytes:
    """Law B SHORT item: <u8 len> <len-1 payload bytes>."""
    b = text.encode("utf-8") if isinstance(text, str) else text
    return bytes([len(b) + 1]) + b


def encode_long_item(payload: str | bytes) -> bytes:
    """00-escape LONG item: <00> <u32le n> <n payload bytes>."""
    b = payload.encode("utf-8") if isinstance(payload, str) else payload
    return b"\x00" + struct.pack("<I", len(b)) + b


def encode_structure_pool_record(
    items_payload: bytes, tb_bytes: bytes = b"\xbf"
) -> bytes:
    """Frame items payload into fe 7c 02 record satisfying the Length Law:

    ln == 6 + tb + pool_span.
    """
    tb = len(tb_bytes)
    pool_span = len(items_payload)
    ln = 6 + tb + pool_span
    return b"\xfe\x7c\x02" + struct.pack("<I", ln) + tb_bytes + items_payload


def encode_129b_transform_record(
    translation: tuple[float, float, float] | list[float],
    quaternion: tuple[float, float, float, float] | list[float],
    *,
    object_id: int = 1,
    flags: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0),
    bbox: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0),
    magic: bytes = RECORD_129B_MAGIC_R20,
) -> bytes:
    """Encode one 129-byte full transform record (Spec §2.4).

    This is the **historical quaternion-shaped** encoding: the four values
    ``d3..d6`` are the given ``quaternion`` and ``d7..d10`` are ``flags``.
    The measured record law is a two-row orthonormal frame (``A = d3..d5``,
    ``B = d6..d8``, ``d9 = d10 = 1``; see
    :func:`catpart.assembly.transforms.decode_129b_record`), so most
    quaternions written here are not valid frames.  The bytes are kept
    unchanged because existing tests pin them; the canonical decoder is what
    reads real records.

    Structure:
    - 0x00..0x04: Tag/Magic (b"\\xb5\\x13\\x27\\x79" or b"\\xb5\\x03\\x27\\x79")
    - 0x04..0x08: u32le OmbObjectTag ID
    - 0x08: Invariant separator 0x80
    - 0x09..0x21: Translation [tx, ty, tz] (3 x f64le)
    - 0x21..0x41: quaternion [qw, qx, qy, qz] (4 x f64le), w-first
    - 0x41..0x61: Flags (4 x f64le)
    - 0x61..0x81: Bounding box sentinels / extents (4 x f64le)
    """
    tx, ty, tz = translation
    qw, qx, qy, qz = quaternion
    rec = bytearray(magic[:4])
    rec += struct.pack("<I", object_id)
    rec.append(SEPARATOR_BYTE)
    rec += struct.pack("<3d", tx, ty, tz)
    rec += struct.pack("<4d", qw, qx, qy, qz)
    rec += struct.pack("<4d", *flags)
    rec += struct.pack("<4d", *bbox)
    assert len(rec) == 129
    return bytes(rec)


def encode_r15_reference_entry(name: str | bytes) -> bytes:
    """R15 legacy attribute-reference entry: fe <len> <name> 80 <5B> e8 <4B>."""
    b = name.encode("ascii") if isinstance(name, str) else name
    return (
        b"\xfe"
        + bytes([len(b) + 1])
        + b
        + b"\x80\x00\x00\x00\x00\x00\xe8\x00\x00\x00\x00"
    )


# --- Geometry Generation Helper for Component Parts ---------------------------


# --- Standalone Box Geometry Generator (Clean Manifold Box, A2 Discipline) ---

GEOMETRY_POOL_WALK = (
    (0.0, 0.0, 0.0),
    (20.0, 0.0, 0.0),
    (0.0, 100.0, 0.0),
    (20.0, 100.0, 0.0),
    (0.0, 100.0, 60.0),
    (20.0, 100.0, 60.0),
    (0.0, 0.0, 60.0),
    (20.0, 0.0, 60.0),
)

GEOMETRY_FACES = (
    (0x4A, (0.0, 0.0, -1.0), (4, 0, 6, 2)),
    (0x4A, (0.0, 1.0, 0.0), (6, 2, 7, 3)),
    (0x4A, (0.0, 0.0, 1.0), (7, 3, 5, 1)),
    (0x4A, (0.0, -1.0, 0.0), (5, 1, 4, 0)),
    (0x4C, (-1.0, 0.0, 0.0), (0, 1, 3, 2)),
    (0x4C, (1.0, 0.0, 0.0), (4, 6, 7, 5)),
)

NESTED_CB0001 = b"CATIA_V5 CB0001\x00"
NESTED_FULL_WRAP = b"\x10\x24\x04\xff\xff\x00\x00\x00"
NESTED_VREC = b"\x05\x08\x01"
NESTED_POOL_SUBKIND = b"\x01\x06"
NESTED_CATALOG_LEN = 52


def _facet_rec(marker: int, normal: tuple[float, float, float] | None, refs: tuple[int, ...]) -> bytes:
    rec = bytes([0x01, marker, 0x01, 0xFF]) + struct.pack("<I", len(refs))
    if normal is not None:
        rec += struct.pack("<fff", *normal)
    return rec + bytes([len(refs)]) + bytes(refs)


def build_box_geometry_payload() -> bytes:
    """Build a standalone CATStdCont nested store holding a 20x100x60 closed manifold box."""
    body_parts = [
        NESTED_FULL_WRAP
        + NESTED_POOL_SUBKIND
        + bytes([len(GEOMETRY_POOL_WALK)])
        + b"".join(NESTED_VREC + struct.pack("<fff", *v) for v in GEOMETRY_POOL_WALK)
    ]
    for marker, normal, refs in GEOMETRY_FACES:
        body_parts.append(_facet_rec(marker, normal, refs))
    body = b"".join(body_parts)

    catalog_len = NESTED_CATALOG_LEN
    d8n = 32 + len(body)
    header = MAGIC + struct.pack(">II", d8n, catalog_len) + b"\xff" * 8 + b"\x00" * 8
    catalog = NESTED_CB0001 + struct.pack(">7I", 1, 0, 0xE7, 0xE7, 0, 0, catalog_len) + TRAILER_MARKER
    tail126 = registration_block() + b"\x00" * (126 - 41)
    geom_store = header + body + catalog + tail126

    preamble = 250 - len(storage_property_block(b"CATStdCont", b"CATContainer"))
    return storage_property_block(b"CATStdCont", b"CATContainer") + b"\x00" * preamble + geom_store


def generate_synthetic_part(
    name: str,
    *,
    seed: int = 42,
) -> bytes:
    """Generate a genuine-shaped, geometry-bearing .CATPart file."""
    return build_catfile(
        records=KIND_RECORDS["part"],
        identity_name2=name,
        payload=build_box_geometry_payload(),
        pad_before_table=0x600 + (seed % 8) * 8,
    )


# --- The 4 Canonical Synthetic Assembly Fixtures (§9.1) -----------------------


def fixture_assembly_canonical(seed: int = 42) -> AssemblyFixture:
    """Fixture 1: 1 root `.CATProduct` + 3 `.CATPart` files (`Base`, `Arm`, `Bolt`).

    Exercises `Resolved & Placed` with known non-zero translation ([10.0, 20.0, 30.0])
    and 90-degree rotation around the Z axis.
    """
    product_name = "CanonicalAssembly"
    product_filename = f"{product_name}.CATProduct"

    # Part files with geometry
    part_names = ("Base", "Arm", "Bolt")
    part_files: dict[str, bytes] = {
        f"{pn}.CATPart": generate_synthetic_part(pn, seed=seed + i)
        for i, pn in enumerate(part_names)
    }

    # Structure pool items: Identity Triples with _Position
    items = bytearray()
    items += encode_short_item("ASMPRODUCT")
    items += encode_short_item(product_name)
    for pn in part_names:
        inst_name = f"{pn}.1"
        items += encode_short_item("_Component")
        items += encode_short_item(pn)
        items += encode_short_item("_InstanceName")
        items += encode_short_item(inst_name)
        items += encode_short_item("_Position")
    items += encode_short_item("IsRoot")

    framed_pool = encode_structure_pool_record(bytes(items))

    # Known transforms:
    # 1. Base.1: at identity origin
    t_base = (0.0, 0.0, 0.0)
    q_base = (1.0, 0.0, 0.0, 0.0)

    # 2. Arm.1: known non-zero translation [10.0, 20.0, 30.0] and 90-deg rotation around Z
    t_arm = (10.0, 20.0, 30.0)
    angle_rad = math.pi / 2.0
    qw = math.cos(angle_rad / 2.0)
    qz = math.sin(angle_rad / 2.0)
    q_arm = (qw, 0.0, 0.0, qz)

    # 3. Bolt.1: non-zero offset
    t_bolt = (10.0, 25.0, 35.0)
    q_bolt = (1.0, 0.0, 0.0, 0.0)

    transforms_meta = {
        "Base.1": {"t": list(t_base), "q": list(q_base)},
        "Arm.1": {"t": list(t_arm), "q": list(q_arm)},
        "Bolt.1": {"t": list(t_bolt), "q": list(q_bolt)},
    }

    # Encode 129-byte transform records
    recs = bytearray()
    recs += encode_129b_transform_record(t_base, q_base, object_id=101)
    recs += encode_129b_transform_record(t_arm, q_arm, object_id=102)
    recs += encode_129b_transform_record(t_bolt, q_bolt, object_id=103)

    ctor_block = (
        storage_property_block(b"CATCtorProxyCont", b"CATContainer") + bytes(recs)
    )

    product_bytes = build_catfile(
        records=KIND_RECORDS["product"],
        identity_name2=product_name,
        payload=framed_pool + ctor_block,
    )

    expected_classifications = {
        "Base.1": "placed",
        "Arm.1": "placed",
        "Bolt.1": "placed",
    }

    return AssemblyFixture(
        name="fixture_assembly_canonical",
        product_filename=product_filename,
        product_bytes=product_bytes,
        part_files=part_files,
        expected_classifications=expected_classifications,
        transforms=transforms_meta,
        metadata={"seed": seed, "binding_mode": "sequential_1to1"},
    )


def fixture_assembly_identity(seed: int = 42) -> AssemblyFixture:
    """Fixture 2: 1 root `.CATProduct` with no `_Position` tokens + 2 `.CATPart` files (`Plate`, `Cover`).

    Exercises `Resolved & Identity`. Both components exist and resolve, but the format
    carries no placement attributes, falling back legitimately to origin identity.
    """
    product_name = "IdentityAssembly"
    product_filename = f"{product_name}.CATProduct"

    part_names = ("Plate", "Cover")
    part_files: dict[str, bytes] = {
        f"{pn}.CATPart": generate_synthetic_part(pn, seed=seed + i)
        for i, pn in enumerate(part_names)
    }

    # Structure pool items: NO _Position tokens
    items = bytearray()
    items += encode_short_item("ASMPRODUCT")
    items += encode_short_item(product_name)
    for pn in part_names:
        inst_name = f"{pn}.1"
        items += encode_short_item("_Component")
        items += encode_short_item(pn)
        items += encode_short_item("_InstanceName")
        items += encode_short_item(inst_name)
    items += encode_short_item("IsRoot")

    framed_pool = encode_structure_pool_record(bytes(items))

    product_bytes = build_catfile(
        records=KIND_RECORDS["product"],
        identity_name2=product_name,
        payload=framed_pool,
    )

    expected_classifications = {
        "Plate.1": "identity",
        "Cover.1": "identity",
    }

    return AssemblyFixture(
        name="fixture_assembly_identity",
        product_filename=product_filename,
        product_bytes=product_bytes,
        part_files=part_files,
        expected_classifications=expected_classifications,
        metadata={"seed": seed, "has_position_tokens": False},
    )


def fixture_assembly_partial(seed: int = 42) -> AssemblyFixture:
    """Fixture 3: 1 root `.CATProduct` declaring 4 parts (`Housing`, `Gear`, `Shaft`, `Pin`),

    but user supplies only 2 `.CATPart` files (`Housing`, `Gear`).
    Exercises `Unresolved Part` (verifies nodes are rendered in tree with warning badge, never omitted).
    """
    product_name = "PartialAssembly"
    product_filename = f"{product_name}.CATProduct"

    declared_parts = ("Housing", "Gear", "Shaft", "Pin")
    supplied_parts = ("Housing", "Gear")

    # Only supply 2 part files
    part_files: dict[str, bytes] = {
        f"{pn}.CATPart": generate_synthetic_part(pn, seed=seed + i)
        for i, pn in enumerate(supplied_parts)
    }

    # Structure pool declares all 4 parts
    items = bytearray()
    items += encode_short_item("ASMPRODUCT")
    items += encode_short_item(product_name)
    for pn in declared_parts:
        inst_name = f"{pn}.1"
        items += encode_short_item("_Component")
        items += encode_short_item(pn)
        items += encode_short_item("_InstanceName")
        items += encode_short_item(inst_name)
        items += encode_short_item("_Position")
    items += encode_short_item("IsRoot")

    framed_pool = encode_structure_pool_record(bytes(items))

    # Transform records for all 4 declared instances
    recs = bytearray()
    recs += encode_129b_transform_record(
        (0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), object_id=201
    )
    recs += encode_129b_transform_record(
        (15.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), object_id=202
    )
    recs += encode_129b_transform_record(
        (30.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), object_id=203
    )
    recs += encode_129b_transform_record(
        (45.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), object_id=204
    )

    ctor_block = (
        storage_property_block(b"CATCtorProxyCont", b"CATContainer") + bytes(recs)
    )

    product_bytes = build_catfile(
        records=KIND_RECORDS["product"],
        identity_name2=product_name,
        payload=framed_pool + ctor_block,
    )

    expected_classifications = {
        "Housing.1": "placed",
        "Gear.1": "placed",
        "Shaft.1": "unresolved",
        "Pin.1": "unresolved",
    }

    return AssemblyFixture(
        name="fixture_assembly_partial",
        product_filename=product_filename,
        product_bytes=product_bytes,
        part_files=part_files,
        expected_classifications=expected_classifications,
        metadata={
            "seed": seed,
            "declared_parts": list(declared_parts),
            "supplied_parts": list(supplied_parts),
            "missing_parts": ["Shaft", "Pin"],
        },
    )


def fixture_assembly_undecodable(seed: int = 42) -> AssemblyFixture:
    """Fixture 4: 1 root `.CATProduct` carrying legacy undecodable placement tags.

    Exercises `Undecodable Placement` (verifies anti-masking invariant: rejected from identity fallback).
    """
    product_name = "UndecodableAssembly"
    product_filename = f"{product_name}.CATProduct"

    part_names = ("Bracket",)
    part_files: dict[str, bytes] = {
        f"{pn}.CATPart": generate_synthetic_part(pn, seed=seed) for pn in part_names
    }

    # Carrier with R15 legacy reference tags (\xfe <len> <tag> \x80 ... \xe8 ...)
    # No framed fe 7c 02 pool record, triggering R15-ref classification
    legacy_payload = bytearray()
    legacy_tags = (
        "ASMPRODUCT",
        "_PartNumber",
        "_InstanceName",
        "_Position",
        "Bracket",
        "Bracket.1",
        "Bracket.2",
    )
    for tag in legacy_tags:
        legacy_payload += encode_r15_reference_entry(tag)

    product_bytes = build_catfile(
        records=KIND_RECORDS["product"],
        identity_name2=product_name,
        payload=bytes(legacy_payload),
    )

    expected_classifications = {
        "Bracket.1": "undecodable",
        "Bracket.2": "undecodable",
    }

    return AssemblyFixture(
        name="fixture_assembly_undecodable",
        product_filename=product_filename,
        product_bytes=product_bytes,
        part_files=part_files,
        expected_classifications=expected_classifications,
        metadata={"seed": seed, "pool_form": "r15-ref", "undecodable_tags": True},
    )


# --- Packaging Utilities -----------------------------------------------------


def package_to_zip(
    fixture: AssemblyFixture | dict[str, bytes],
    out_path: str | Path | None = None,
) -> bytes:
    """Package an assembly fixture into a standard ZIP archive.

    If out_path is specified, writes the archive to disk.
    Returns the raw ZIP archive bytes in all cases.
    """
    files = fixture.files if isinstance(fixture, AssemblyFixture) else fixture
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for filename in sorted(files.keys()):
            zf.writestr(filename, files[filename])

    zip_bytes = buf.getvalue()
    if out_path is not None:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(zip_bytes)
    return zip_bytes


def write_to_directory(
    fixture: AssemblyFixture | dict[str, bytes],
    dir_path: str | Path,
) -> Path:
    """Write an assembly fixture to a directory structure on disk.

    Creates parent directories if necessary and writes each file verbatim.
    Returns the resolved Path of the directory.
    """
    files = fixture.files if isinstance(fixture, AssemblyFixture) else fixture
    p = Path(dir_path).resolve()
    p.mkdir(parents=True, exist_ok=True)
    for filename, content in files.items():
        file_path = p / filename
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_bytes(content)
    return p


# --- Python Reference Reader & Assembly Classifier ---------------------------


def is_token(t: str) -> bool:
    """Check if item text represents an attribute name token."""
    return t.startswith("_")


def is_class_token(t: str) -> bool:
    """Check if item text represents an object class anchor token."""
    return t in CLASS_TOKENS


_RELATION_TEXT = re.compile(r"^CtorToProd:|#[0-9]+_")


def is_relation_text(t: str) -> bool:
    """Relation text interned in a pool: a constraint operand path
    (``CtorToProd:...``) or a formula over ``#<n>_`` parameters."""
    return _RELATION_TEXT.search(t) is not None


def is_constraint_name(name: str) -> bool:
    """Check if name represents an assembly constraint rather than a part instance."""
    prefix = name.split(".")[0].strip().lower()
    for cst in CONSTRAINT_PREFIXES:
        if prefix == cst:
            return True
        if prefix.startswith(cst):
            trimmed = prefix[len(cst) :].lstrip(" -_")
            if trimmed and trimmed.isascii() and trimmed.isdigit():
                return True
    return False


def walk_chain(data: bytes, start: int, end: int) -> list[tuple[str, bytes]]:
    """Decode typed item chain in [start, end)."""
    items = []
    i = start
    while i < end:
        lead = data[i]
        if lead == 0x00:
            if i + 5 > end:
                return []
            str_len = struct.unpack_from("<I", data, i + 1)[0]
            if str_len == 0 or i + 5 + str_len > end:
                return []
            items.append(("L", data[i + 5 : i + 5 + str_len]))
            i += 5 + str_len
        else:
            total_len = lead
            if total_len == 0 or i + total_len > end:
                return []
            items.append(("S", data[i + 1 : i + total_len]))
            i += total_len
    return items


def _walk_chain_bounded(
    data: bytes, start: int, end: int, budget: int
) -> tuple[list[tuple[str, bytes]], int]:
    """Decode typed item chain in [start, end), consuming from ``budget``.

    Each item loop step decrements ``budget`` by 1. Returns ``([], remaining)``
    if the chain fails to tile ``[start, end)`` or exhausts ``budget``.
    """
    items: list[tuple[str, bytes]] = []
    i = start
    while i < end:
        if budget <= 0:
            return [], 0
        budget -= 1
        lead = data[i]
        if lead == 0x00:
            if i + 5 > end:
                return [], budget
            str_len = struct.unpack_from("<I", data, i + 1)[0]
            if str_len == 0 or i + 5 + str_len > end:
                return [], budget
            items.append(("L", data[i + 5 : i + 5 + str_len]))
            i += 5 + str_len
        else:
            total_len = lead
            if total_len == 0 or i + total_len > end:
                return [], budget
            items.append(("S", data[i + 1 : i + total_len]))
            i += total_len
    return items, budget


def _scan_structure_pool_candidate(
    data: bytes,
) -> tuple[int, int, int, int, int, list[str]] | None:
    """Scan framed structure pools and return the best candidate with offsets.

    Returns ``(tok_count, item_count, header_offset, payload_start,
    payload_end, texts)`` for the winning candidate, or ``None`` if no valid
    pool is present.
    """
    size = len(data)
    limit = size - 7
    if limit <= 0:
        return None
    # Match only header offsets pos < size - 7 (i.e. pos + 3 <= size - 5).
    search_end = limit + 2
    budget = size * _MAX_WALKED_ITEMS_FACTOR
    best: tuple[int, int, int, int, int, list[tuple[str, bytes]]] | None = None
    i = 0
    while i < limit and budget > 0:
        pos = data.find(_POOL_HEADER, i, search_end)
        if pos < 0:
            break
        ln = struct.unpack_from("<I", data, pos + 3)[0]
        for tb in (0, 1, 2):
            if budget <= 0:
                break
            payload_start = pos + 7 + tb
            payload_end = pos + 1 + ln
            if (
                int(ln) == 6 + tb + (payload_end - payload_start)
                and payload_end <= size
            ):
                chain, budget = _walk_chain_bounded(
                    data, payload_start, payload_end, budget
                )
                if chain:
                    tok_count = sum(
                        1 for _, payload in chain if payload in _POOL_TOKEN_BYTES
                    )
                    if tok_count >= 2:
                        item_count = len(chain)
                        if best is None or (tok_count, item_count) > (
                            best[0],
                            best[1],
                        ):
                            best = (
                                tok_count,
                                item_count,
                                pos,
                                payload_start,
                                payload_end,
                                chain,
                            )
        i = pos + 7

    if best is None:
        return None
    tok_count, item_count, pos, payload_start, payload_end, chain = best
    # a payload with control bytes is not a name (port: ``is_text_payload``)
    texts = [
        BINARY_SENTINEL if payload.translate(None, _TEXT_BYTES) else
        payload.decode("utf-8", "replace")
        for _, payload in chain
    ]
    return (tok_count, item_count, pos, payload_start, payload_end, texts)


def scan_structure_pool(data: bytes) -> tuple[int, int, list[str]] | None:
    """Scan and decode the framed structure pool if present."""
    best = _scan_structure_pool_candidate(data)
    if best is None:
        return None
    tok_count, item_count, _start, _payload_start, _payload_end, texts = best
    return (tok_count, item_count, texts)


def r15_reference_count(data: bytes) -> int:
    """Count R15 legacy attribute reference entries."""
    hits = 0
    for m in R15_ENTRY.finditer(data):
        name_bytes = m.group(1)
        name_len = len(name_bytes)
        off = m.start(1)
        if off > 0 and data[off - 1] == name_len + 1:
            try:
                name_str = name_bytes.decode("ascii")
                if name_str.startswith("_") or name_str in POOL_TOKENS:
                    hits += 1
            except UnicodeDecodeError:
                pass
    return hits


def _decode_129b_frame(raw: bytes):
    """Canonical frame decode of one 129-byte record (lazy assembly import).

    The import is local so ``catpart.fixtures_assembly`` and
    ``catpart.assembly`` can be imported in either order (``graph`` imports
    this module, and ``assembly/__init__`` imports ``graph``).
    """
    from catpart.assembly.transforms import decode_129b_record

    return decode_129b_record(raw)


def _legacy_129b_quaternion(doubles: tuple[float, ...]) -> list[float] | None:
    """The historical reading ``q = d3..d6``, or ``None`` if it is not unit.

    This is the accidental quaternion gate the placement count law was
    derived on (``abs(|q|^2 - 1) <= 1e-9``), kept verbatim.
    """
    q = doubles[3:7]
    if not all(math.isfinite(value) for value in q):
        return None
    # x * x gives inf where x ** 2 raises OverflowError; the port rejects inf
    norm2 = q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]
    if abs(norm2 - 1.0) > _LEGACY_PLACEMENT_TOL:
        return None
    return list(q)


def parse_129b_transform_records(
    data: bytes, *, skip_connectors: bool = False
) -> list[dict[str, Any]]:
    """Scan the historical 129-byte **placement** subset, decoded as frames.

    Mirrors Rust ``scan_modern_transform_records``: a record enters the
    ordinal placement count law only when its ``d3..d6`` window is a unit
    quaternion (the accidental gate the law was derived on), so coso/servo's
    ``_Position`` attribution does not move.  That gate is a count filter,
    not a validity gate: every accepted record's rotation is decoded with the
    canonical two-row frame law ``R = [A; B; A x B]`` (A = d3..d5,
    B = d6..d8 -- see :func:`catpart.assembly.transforms.decode_129b_record`),
    and ``quaternion`` is the w-first quaternion of that frame.

    The 166 dev-corpus records the historical gate drops (164 with
    ``d6 != 0`` plus 2 near-unit) are valid frames, not corrupt records;
    :func:`parse_129b_frame_records` returns the full population.  They are
    kept out of the placement law because the ordinal attribution was
    measured on the subset and the layer is a connector/constraint layer
    (P3PL-2), never because of a decode failure.

    Compatibility: a record that fails the frame law but passes the
    historical unit-quaternion gate keeps the historical ``d3..d6`` reading.
    That shape is what :func:`encode_129b_transform_record` writes (the
    synthetic fixtures), and the encoder's bytes are pinned by tests outside
    this module; on the measured dev corpus every accepted record is a valid
    frame (577/577), so the fallback never fires there.
    """
    records: list[dict[str, Any]] = []
    limit = len(data) - 129
    if limit < 0:
        return records
    # Match only header offsets pos <= limit (9-byte header ends at pos + 9 <= limit + 9).
    search_end = limit + 9
    i = 0
    match = None
    while i <= limit:
        # kept across connector skips so the scan stays linear
        if match is None or match.start() < i:
            match = _129B_HEADER_RE.search(data, i, search_end)
            if match is None:
                break
        pos = match.start()
        if skip_connectors:
            # the product decoder skips an 81-byte connector record whole
            # (port: ``scan_modern_transform_records``); the byte map does not
            connector = _81B_HEADER_RE.search(data, i, pos + 8)
            if connector is not None and connector.start() < pos:
                i = connector.start() + 81
                continue
        # the quaternion window first: it rejects almost every header match
        # (NaN fails this comparison too)
        a, b, c, d = struct.unpack_from("<4d", data, pos + 33)
        if abs(a * a + b * b + c * c + d * d - 1.0) <= _LEGACY_PLACEMENT_TOL:
            raw = data[pos : pos + 129]
            doubles = struct.unpack_from("<15d", raw, 9)
        else:
            doubles = None
        if doubles is not None and all(math.isfinite(value) for value in doubles):
            legacy = _legacy_129b_quaternion(doubles)
            if legacy is not None:
                frame = _decode_129b_frame(raw)
                records.append({
                    "object_id": struct.unpack_from("<I", raw, 4)[0],
                    "translation": list(doubles[0:3]),
                    "quaternion": (
                        list(frame.quaternion) if frame is not None else legacy
                    ),
                    "offset": pos,
                })
                i = pos + 129
                continue
        i = pos + 1
    return records


def parse_129b_frame_records(data: bytes) -> list[dict[str, Any]]:
    """Every decodable 129-byte frame record in ``data``, in byte order.

    Mirrors Rust ``scan_129b_frame_records``: the canonical frame law accepts
    all 577/577 records of the dev CATProduct corpus (508 ``b51327`` + 69
    ``b50327``), including the 166 the historical placement gate drops.
    Fail-closed: a record is returned only when
    :func:`catpart.assembly.transforms.decode_129b_record` accepts it
    (magic, separator, finite doubles, translation bound, orthonormal rows,
    ``d9 = d10 = 1``).

    This is the full-population view, not the placement law: the ordinal
    binding still uses :func:`parse_129b_transform_records`.
    """
    records: list[dict[str, Any]] = []
    limit = len(data) - 129
    if limit < 0:
        return records
    search_end = limit + 9
    i = 0
    while i <= limit:
        match = _129B_HEADER_RE.search(data, i, search_end)
        if match is None:
            break
        pos = match.start()
        frame = _decode_129b_frame(data[pos : pos + 129])
        if frame is not None:
            records.append({
                "object_id": frame.tag_id,
                "translation": list(frame.translation),
                "quaternion": list(frame.quaternion),
                "offset": pos,
            })
            i = pos + 129
            continue
        i = pos + 1
    return records


# Maximum encoded byte length of one run-length float: 1-byte 0xE6 tag + 8-byte IEEE-754 double.
_RUN_LENGTH_FLOAT_MAX_BYTES = 9


def _parse_run_length_floats(stream: bytes, count: int) -> tuple[list[float], int] | None:
    """Decode `count` run-length IEEE-754 values (e8/e7/e9/e6 tags).

    Returns the values and the consumed byte count (the raw matrix body) or
    `None` when the stream is not a well-formed run-length sequence.
    """
    vals: list[float] = []
    p = 0
    while p < len(stream) and len(vals) < count:
        tag = stream[p]
        if tag == 0xE8:
            vals.append(0.0)
            p += 1
        elif tag == 0xE7:
            vals.append(1.0)
            p += 1
        elif tag == 0xE9:
            vals.append(-1.0)
            p += 1
        elif tag == 0xE6 and p + 9 <= len(stream):
            v = struct.unpack_from("<d", stream, p + 1)[0]
            if not math.isfinite(v):
                return None
            vals.append(v)
            p += 9
        else:
            return None
    if len(vals) != count:
        return None
    return vals, p


def _det3(r: list[list[float]]) -> float:
    return (
        r[0][0] * (r[1][1] * r[2][2] - r[1][2] * r[2][1])
        - r[0][1] * (r[1][0] * r[2][2] - r[1][2] * r[2][0])
        + r[0][2] * (r[1][0] * r[2][1] - r[1][1] * r[2][0])
    )


def _is_proper_rotation(r: list[list[float]], tol: float = 1e-4) -> bool:
    def norm(u: list[float]) -> float:
        return math.sqrt(sum(x * x for x in u))

    def dot(u: list[float], v: list[float]) -> float:
        return sum(a * b for a, b in zip(u, v))

    if abs(_det3(r) - 1.0) > tol:
        return False
    if any(abs(norm(row) - 1.0) > tol for row in r):
        return False
    return all(abs(dot(r[i], r[j])) <= tol for i in range(3) for j in range(i + 1, 3))


def _mat3_to_quat(r: list[list[float]]) -> list[float]:
    m00, m01, m02 = r[0]
    m10, m11, m12 = r[1]
    m20, m21, m22 = r[2]
    tr = m00 + m11 + m22
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        qw, qx, qy, qz = 0.25 * s, (m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(max(1.0 + m00 - m11 - m22, 0.0)) * 2.0
        qw, qx, qy, qz = (m21 - m12) / s, 0.25 * s, (m01 + m10) / s, (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(max(1.0 + m11 - m00 - m22, 0.0)) * 2.0
        qw, qx, qy, qz = (m02 - m20) / s, (m01 + m10) / s, 0.25 * s, (m12 + m21) / s
    else:
        s = math.sqrt(max(1.0 + m22 - m00 - m11, 0.0)) * 2.0
        qw, qx, qy, qz = (m10 - m01) / s, (m02 + m20) / s, (m12 + m21) / s, 0.25 * s
    q_norm = math.sqrt(qw * qw + qx * qx + qy * qy + qz * qz)
    if q_norm > 1e-12:
        qw, qx, qy, qz = qw / q_norm, qx / q_norm, qy / q_norm, qz / q_norm
    if qw < 0.0:
        qw, qx, qy, qz = -qw, -qx, -qy, -qz
    return [qw, qx, qy, qz]


def parse_position_matrix_records(data: bytes) -> list[dict[str, Any]]:
    """Scan the `_Position` value layer (8d81 matrices) in document order.

    The attribute header immediately before the marker classifies the record:
    explicit (`e8 f4 07 37`), identity (`e9 f4 07 04 37`), or product-root
    (`e8 e0 07 37`, excluded).
    """
    records: list[dict[str, Any]] = []
    idx = 0
    while True:
        pos = data.find(b"\x8d\x81", idx)
        if pos < 0:
            break
        pre = data[max(0, pos - 8) : pos]
        if pre.endswith(POSITION_IDENTITY_HEADER):
            kind = "identity"
        elif pre.endswith(POSITION_EXPLICIT_HEADER):
            kind = "explicit"
        else:
            idx = pos + 2
            continue
        vals = _parse_run_length_floats(
            data[pos + 2 : pos + 2 + 12 * _RUN_LENGTH_FLOAT_MAX_BYTES],
            12,
        )
        if vals is not None:
            values, consumed = vals
            r = [values[0:3], values[3:6], values[6:9]]
            if _is_proper_rotation(r) and all(abs(x) <= 1e7 for x in values[9:12]):
                records.append({
                    "kind": kind,
                    "translation": values[9:12],
                    "quaternion": _mat3_to_quat(r),
                    "offset": pos,
                    "matrix": data[pos + 2 : pos + 2 + consumed],
                })
        idx = pos + 2
    return records


def _name_table_placement(
    records: Sequence[Mapping[str, Any]],
    n_own: int | None = None,
    shared_bodies: Collection[bytes] | None = None,
) -> dict[str, Any]:
    """Placement fields for name-table instances under the fail-closed law.

    `records` are the document's non-root `_Position` 8d81 records (each
    carrying its raw matrix body). `n_own` is `own(D)` — computable only by
    the tree walker, which holds the document set. Without it (single-document
    reads) the law stays fail-closed: `_Position` presence and the non-root
    record count coincide in 199/199 snapshot files, so zero records is a
    sound identity signal and any record is undecodable, never identity
    (anti-masking).

    With `n_own`, the S7 refinement fires: `#R == #own(D)` and every matrix
    body byte-identical makes the record-to-child permutation free (the
    subset question disappears), so the one matrix applies to every own
    child. Order-independent by construction — no ordinal law. Identity
    frames (`e9 f4 07 04 37`) are constraint/connector placeholders
    (Clause 3); a record set containing one never places.

    `shared_bodies` carries the matrix bodies that appear byte-identical in
    **two or more documents** of the walked set (W5 law C). The snapshot's
    connector frames propagate through the product references — e.g. the
    ``T = (-0.0, -2.241, 2179.457)`` body appears in 13 unrelated documents —
    and the STEP oracle places those documents' children at the parent origin
    (Z within [-88.7, +31.7] mm for VM-vela-Mast, where the matrix would put
    them at Z = +2179.457 mm). An identity-rotation shared body is therefore
    a connector frame, never an instance placement: refused records do not
    bind.

    W9 law R (rotation witness, 2026-11-22): the sharing rule is bounded by
    the body's rotation content. The MD-MTU-16V-652-MB81 STEP export carries
    per-instance transforms for MD-base-motor-01's children at Rz(180°) —
    byte-exact the rotation of the shared body ``ba2a3c4e20f91f95``
    (``T = (-4682.6207, 0, 0)`` mm) — while MB81-0001/0003, carrying the
    SAME body, have all their children at identity rotation in the same
    export, and the vela/flooding/bow extent refutations cover the
    identity-rotation shared bodies. So: a document whose records are ALL
    one shared body, count-matched to its own children, with a NON-identity
    rotation, binds the matrix to every own child (the rotation witnesses an
    instance placement; an identity rotation cannot distinguish a placement
    from a connector frame). Identity-rotation shared bodies keep the W5
    refusal, and a document whose records are ALL refused (or Clause 3
    identity frames) otherwise still decodes identity — the
    oracle-confirmed state for the W5 STEP-backed products. A document
    mixing refused records with anything else keeps the fail-closed path.
    """
    n_records = len(records)
    if n_records == 0:
        return {
            "has_position_attr": False,
            "placement_status": "identity",
            "transform": list(IDENTITY_TRANSFORM),
            "object_tag": None,
            "classification_detail": (
                "name-table enumeration: no _Position transform records "
                "(identity at origin)"
            ),
        }
    refused = [
        rec
        for rec in records
        if rec["kind"] == "explicit"
        and shared_bodies is not None
        and rec["matrix"] in shared_bodies
    ]
    clause3 = [rec for rec in records if rec["kind"] == "identity"]
    if refused or clause3:
        if shared_bodies is not None and len(refused) + len(clause3) == n_records:
            if (
                n_own is not None
                and not clause3
                and n_records == n_own
                and len({rec["matrix"] for rec in records}) == 1
                and abs(records[0]["quaternion"][0]) < _ROTATION_WITNESS_IDENTITY
            ):
                t = records[0]["translation"]
                q = records[0]["quaternion"]
                return {
                    "has_position_attr": True,
                    "placement_status": "placed",
                    "transform": [t[0], t[1], t[2], q[0], q[1], q[2], q[3]],
                    "object_tag": None,
                    "classification_detail": (
                        f"rotation-witnessed shared placement (W9 law R): {n_records} "
                        f"byte-identical _Position matrices == own children count "
                        f"({n_own}); the shared body's NON-identity rotation witnesses "
                        "an instance placement (MD-base-motor-01 oracle-confirmed at "
                        "Rz(180 deg) in MD-MTU-16V-652-MB81.stp, rotation error "
                        "0.000 deg per instance); identity-rotation shared bodies "
                        "stay refused (W5 law C)"
                    ),
                }
            rotated = [
                rec
                for rec in refused
                if abs(rec["quaternion"][0]) < _ROTATION_WITNESS_IDENTITY
            ]
            if rotated:
                # Audit 2026-11-29 (Assembly Bar clause 3): a refused shared body
                # with a NON-identity rotation witnesses an instance placement
                # (W9 law R) that the records cannot attribute here (count or
                # body mismatch). Calling it a connector frame -> identity is
                # the claim the MB81 STEP oracle refutes (MD-escape-mtu-B2YR,
                # MD-base-motor-01 x2); fail closed instead.
                return {
                    "has_position_attr": True,
                    "placement_status": "undecodable",
                    "transform": None,
                    "object_tag": None,
                    "classification_detail": (
                        f"rotation-witness refusal: {len(rotated)} of {n_records} "
                        "_Position record(s) are shared bodies with a NON-identity "
                        "rotation that witness an instance placement (W9 law R) but "
                        "cannot be attributed to this document's children "
                        f"(own children {n_own}); never shown as identity"
                    ),
                }
            return {
                "has_position_attr": True,
                "placement_status": "identity",
                "transform": list(IDENTITY_TRANSFORM),
                "object_tag": None,
                "classification_detail": (
                    f"connector-frame records: all {n_records} _Position record(s) are "
                    "non-placement frames (byte-identical across documents of the walked "
                    "set / Clause 3 identity frames); the document carries no instance "
                    "placements (W5 law C)"
                ),
            }
        return {
            "has_position_attr": True,
            "placement_status": "undecodable",
            "transform": None,
            "object_tag": None,
            "classification_detail": (
                f"connector-frame refusal blocks binding: {len(refused)} shared-body "
                f"+ {len(clause3)} identity frame(s) among {n_records} records; the "
                "remainder cannot be attributed to names (the name table carries no "
                "instance order)"
            ),
        }
    places = (
        n_own is not None
        and n_records == n_own
        and len({rec["matrix"] for rec in records}) == 1
    )
    if places:
        t = records[0]["translation"]
        q = records[0]["quaternion"]
        return {
            "has_position_attr": True,
            "placement_status": "placed",
            "transform": [t[0], t[1], t[2], q[0], q[1], q[2], q[3]],
            "object_tag": None,
            "classification_detail": (
                f"name-table placed law: {n_records} byte-identical _Position "
                f"matrices == own children count ({n_own}); the matrix applies "
                "to every own child (order-free, no ordinal law)"
            ),
        }
    return {
        "has_position_attr": True,
        "placement_status": "undecodable",
        "transform": None,
        "object_tag": None,
        "classification_detail": (
            f"name-table enumeration: {n_records} transform record(s) cannot be "
            "attributed to names (the name table carries no instance order)"
        ),
    }


def read_product_name_table(texts: Sequence[str]) -> dict[str, Any] | None:
    """Recognize a V5R26 name-table pool and return `{"self_name", "names"}`.

    This is the structural signature, not the full branch gate: the caller
    must also have enumerated zero instances with the marker passes (see
    `read_product_structure`) so a file the existing pairing laws decode is
    never re-decided.

    The body of the table is a bag: it lists the document's own children and
    the leaves of the sub-products it references. Attribution is the walker's
    job (`own_instance_names`); enumeration must not sort or reorder, because
    the table order is not an instance order (alphabetized in A1/A3, logical
    in B4/B2).
    """
    if CATMECH_PROD_CONTAINER in texts[:24]:
        return None
    head = texts[:NAME_TABLE_HEAD_DEPTH]
    has_bag_schema = any(
        text == "PRDBAGREP" and i + 1 < len(head) and head[i + 1] == "3DIC"
        for i, text in enumerate(head)
    )
    if not has_bag_schema:
        return None

    self_name: str | None = None
    for i, text in enumerate(texts):
        if text == "_PartNumber" and i + 1 < len(texts):
            candidate = texts[i + 1]
            if candidate and not is_token(candidate) and not is_class_token(candidate):
                self_name = candidate
            break

    head_end = 0
    for i, text in enumerate(texts[:NAME_TABLE_HEAD_DEPTH]):
        if is_token(text) or is_class_token(text) or text in NAME_TABLE_SCHEMA_TOKENS:
            head_end = i + 1

    names: list[str] = []
    seen: set[str] = set()
    for text in texts[head_end:]:
        if (
            not text
            or text == BINARY_SENTINEL
            or is_token(text)
            or is_class_token(text)
            or text in NAME_TABLE_SCHEMA_TOKENS
            or text == self_name
            or is_relation_text(text)
        ):
            continue
        if text in seen:
            continue
        names.append(text)
        seen.add(text)
    return {"self_name": self_name, "names": names}


def _name_table_instances(
    table: dict[str, Any],
    data: bytes,
    *,
    records: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Enumerate one record per interned name, with fail-closed placement.

    Single-document read: `own(D)` needs the document set, so the placed law
    cannot fire here and any record count stays undecodable (the tree walker
    in `resolve_owned_assembly` is what applies the refinement).
    """
    if records is None:
        records = parse_position_matrix_records(data)
    placement = _name_table_placement(records)
    instances = []
    for name in table["names"]:
        inst = {
            "instance_name": name,
            "part_number": name,
            "pairing_rule": "name_table",
        }
        inst.update(placement)
        instances.append(inst)
    return instances


def own_instance_names(
    names: Sequence[str], child_name_tables: Mapping[str, Sequence[str]]
) -> list[str]:
    """Ownership law `own(D) = names(D) − ⋃ names(P)` for the listed products P.

    `child_name_tables` maps a name to that child product's enumerated table
    (only entries that resolve to a `.CATProduct` belong in it); a name that
    resolves to a part, or to nothing, stays own. Order is preserved.
    """
    covered: set[str] = set()
    for name in names:
        child_names = child_name_tables.get(name)
        if child_names is not None:
            covered.update(child_names)
    return [name for name in names if name not in covered]


@dataclasses.dataclass
class ProductDocCache:
    """Per-build parse cache shared across product reads and ownership walks.

    Caches structure pools, parsed V5R26 name tables, `_Position` matrix
    records, and the W5 law C `shared_bodies` census for a fixed document set.
    """

    pool_cache: dict[str, tuple[int, int, list[str]] | None] = dataclasses.field(
        default_factory=dict
    )
    table_cache: dict[str, dict[str, Any] | None] = dataclasses.field(
        default_factory=dict
    )
    records_cache: dict[str, list[dict[str, Any]]] = dataclasses.field(
        default_factory=dict
    )
    shared_bodies: set[bytes] | None = None
    refused_docs_count: int | None = None
    _shared_bodies_keys: frozenset[str] | None = None

    def pool_for(
        self, key: str, data: bytes | None
    ) -> tuple[int, int, list[str]] | None:
        """Return the cached `scan_structure_pool(data)` result for `key`."""
        if key not in self.pool_cache:
            self.pool_cache[key] = (
                scan_structure_pool(data) if data is not None else None
            )
        return self.pool_cache[key]

    def table_for(self, key: str, data: bytes | None) -> dict[str, Any] | None:
        """Return the cached `read_product_name_table` result for `key`."""
        if key not in self.table_cache:
            pool = self.pool_for(key, data)
            self.table_cache[key] = (
                read_product_name_table(pool[2]) if pool is not None else None
            )
        return self.table_cache[key]

    def records_for(self, key: str, data: bytes | None) -> list[dict[str, Any]]:
        """Return the cached `parse_position_matrix_records(data)` list for `key`."""
        if key not in self.records_cache:
            self.records_cache[key] = (
                parse_position_matrix_records(data) if data is not None else []
            )
        return self.records_cache[key]


def resolve_owned_assembly(
    root: str,
    documents: Mapping[str, bytes],
    *,
    cache: ProductDocCache | None = None,
    direct_only: bool = False,
    resolve_product: Callable[[str], str | None] | None = None,
) -> dict[str, Any]:
    """Walk the V5R26 name-table tree under `root` with own(D) attribution.

    `documents` maps product stems (or bare `.CATProduct` filenames) to their
    bytes. Each document contributes only the names its listed child products
    do not account for; the walker then recurses into those children unless
    `direct_only=True`, which emits only `root`'s top-level `own(D)` rows.
    Rows are emitted in table order at each level, so the result follows the
    documents, never a guessed ordinal.

    `resolve_product` maps a name-table name to a key of `documents` (or None).
    `build_assembly_graph` passes one backed by the full part+product file
    index, so a child product that differs from its file stem in case or suffix
    is still reduced and a part name never matches an unrelated product.
    Without it the lookup is by exact key, as in the Rust port.

    When `cache` is provided, parsed structure pools, name tables, `_Position`
    records, and the W5 law C `shared_bodies` census are reused across calls.

    A document that does not carry the name-table signature contributes no
    names and its subtree is not descended: the law never invents instances.
    """
    def stem_of(key: str) -> str:
        stem = os.path.basename(key)
        if stem.lower().endswith(".catproduct"):
            stem = stem[: -len(".catproduct")]
        return stem

    docs: dict[str, bytes] = {stem_of(key): data for key, data in documents.items()}

    active_cache = cache if cache is not None else ProductDocCache()

    def records_for(name: str) -> list[dict[str, Any]]:
        """Cached non-root `_Position` records of one document."""
        return active_cache.records_for(name, docs.get(name))

    # W5 law C: matrix bodies byte-identical across two or more documents of
    # the walked set are shared connector frames (never instance placements).
    # The census covers every document of the set, not only the visited ones:
    # connector frames propagate through references across unrelated subtrees.
    docs_keys = frozenset(docs)
    if (
        active_cache.shared_bodies is None
        or active_cache._shared_bodies_keys != docs_keys
    ):
        body_docs: dict[bytes, set[str]] = {}
        for name in docs:
            for rec in records_for(name):
                body_docs.setdefault(rec["matrix"], set()).add(name)
        active_cache.shared_bodies = {
            body for body, names in body_docs.items() if len(names) >= 2
        }
        active_cache._shared_bodies_keys = docs_keys
        active_cache.refused_docs_count = None

    shared_bodies = active_cache.shared_bodies

    def resolve_doc(name: str) -> str | None:
        if resolve_product is None:
            return name if name in docs else None
        candidate = resolve_product(name)
        if candidate is None:
            return None
        # A key of `documents` may be a filename; `docs` is keyed by stem.
        key = stem_of(candidate)
        return key if key in docs else None

    def table_for(name: str) -> dict[str, Any] | None:
        return active_cache.table_for(name, docs.get(name))

    rows: list[dict[str, Any]] = []
    visiting: set[str] = set()

    def visit(name: str, depth: int, parent_index: int | None) -> None:
        table = table_for(name)
        data = docs.get(name)
        if table is None or data is None or name in visiting:
            return
        child_tables: dict[str, Sequence[str]] = {}
        for child in table["names"]:
            child_key = resolve_doc(child)
            if child_key is None or (
                resolve_product is not None and child_key == name
            ):
                continue
            child_table = table_for(child_key)
            if child_table is not None:
                child_tables[child] = child_table["names"]
        own = own_instance_names(table["names"], child_tables)
        placement = _name_table_placement(
            records_for(name), n_own=len(own), shared_bodies=shared_bodies
        )

        visiting.add(name)
        try:
            for child in own:
                child_key = resolve_doc(child)
                if resolve_product is not None and child_key == name:
                    child_key = None
                row = {
                    "instance_name": child,
                    "part_number": child,
                    "pairing_rule": "name_table",
                    "depth": depth,
                    "parent_index": parent_index,
                    "child_product": child_key,
                }
                row.update(placement)
                rows.append(row)
                index = len(rows) - 1
                if not direct_only and child_key is not None:
                    visit(child_key, depth + 1, index)
        finally:
            visiting.remove(name)

    visit(root, 0, None)
    if active_cache.refused_docs_count is None:
        active_cache.refused_docs_count = sum(
            1
            for name in docs
            if active_cache.records_cache.get(name)
            and all(
                rec["kind"] == "identity" or rec["matrix"] in shared_bodies
                for rec in active_cache.records_cache[name]
            )
        )
    n_refused_docs = active_cache.refused_docs_count
    warnings: list[dict[str, str]] = []
    if shared_bodies:
        warnings.append(
            {
                "class": "connector-frame-records-v5r26",
                "detail": (
                    f"{len(shared_bodies)} _Position matrix body(ies) appear byte-identical "
                    f"in >= 2 documents of the walked set; {n_refused_docs} document(s) "
                    "carry only such connector frames (W5 law C) and their instances "
                    "decode identity"
                ),
            }
        )
    return {
        "schema_version": 1,
        "root": root,
        "total_instances": len(rows),
        "placed_instances": sum(
            1 for row in rows if row["placement_status"] == "placed"
        ),
        "identity_instances": sum(
            1 for row in rows if row["placement_status"] == "identity"
        ),
        "undecodable_instances": sum(
            1 for row in rows if row["placement_status"] == "undecodable"
        ),
        "warnings": warnings,
        "instances": rows,
    }


def _is_root_ref_name(name: str) -> bool:
    """Return True if ``name`` has an exact ``main`` stem before ``.`` or ``:``."""
    return name.split(".", 1)[0].split(":", 1)[0] == "main"


def _bind_legacy_129b(
    instances: list[dict[str, Any]],
    records: list[dict[str, Any]],
    pool_has_position: bool,
) -> str:
    """Mirror Rust `compute_bindings`/`bind_instances` for the 129-byte layer.

    Kept as the strict path: a count mismatch marks the positioned instances
    undecodable (never identity).
    """
    if not pool_has_position:
        for inst in instances:
            inst["placement_status"] = "identity"
            inst["transform"] = list(IDENTITY_TRANSFORM)
            inst["object_tag"] = None
            inst["classification_detail"] = (
                "no _Position attribute declared in structure pool (identity at origin)"
            )
        return "unplaced"

    n_placed = sum(1 for inst in instances if inst["has_position_attr"])
    n_rec = len(records)
    if n_rec == 0:
        mode = "identity_default"
    elif n_rec == n_placed:
        mode = "sequential_1to1"
    elif n_rec == n_placed + 1:
        mode = "root_plus_sequential"
    elif n_rec == 2 and n_placed == 3 and instances and (
        _is_root_ref_name(instances[-1]["instance_name"])
        or _is_root_ref_name(instances[-1]["part_number"])
    ):
        mode = "sequential_1to1"
    else:
        mode = "undecodable"

    placed_idx = 0
    for inst in instances:
        if not inst["has_position_attr"]:
            inst["placement_status"] = "identity"
            inst["transform"] = list(IDENTITY_TRANSFORM)
            inst["object_tag"] = None
            inst["classification_detail"] = (
                "instance lacks _Position attribute (identity at origin)"
            )
            continue

        if mode == "identity_default":
            inst["placement_status"] = "placed"
            inst["transform"] = list(IDENTITY_TRANSFORM)
            inst["object_tag"] = None
            inst["classification_detail"] = (
                "CATIA default identity placement (no override records declared)"
            )
        elif mode == "sequential_1to1" and placed_idx < n_rec:
            rec = records[placed_idx]
            t, q = rec["translation"], rec["quaternion"]
            inst["placement_status"] = "placed"
            inst["transform"] = [t[0], t[1], t[2], q[0], q[1], q[2], q[3]]
            inst["object_tag"] = rec["object_id"]
            inst["classification_detail"] = None
        elif mode == "root_plus_sequential" and placed_idx + 1 < n_rec:
            rec = records[placed_idx + 1]
            t, q = rec["translation"], rec["quaternion"]
            inst["placement_status"] = "placed"
            inst["transform"] = [t[0], t[1], t[2], q[0], q[1], q[2], q[3]]
            inst["object_tag"] = rec["object_id"]
            inst["classification_detail"] = None
        else:
            inst["placement_status"] = "undecodable"
            inst["transform"] = None
            inst["object_tag"] = None
            inst["classification_detail"] = (
                f"undecodable placement: {n_rec} transform records for "
                f"{n_placed} placed instances (constraint mesh override)"
            )
        placed_idx += 1
    return mode


def _bind_position_layer(
    instances: list[dict[str, Any]], records: list[dict[str, Any]]
) -> str | None:
    """Bind instances to the `_Position` layer under a counted law.

    Mirrors Rust `port::product::binding::bind_position_layer`.
    """
    n_positioned = sum(1 for inst in instances if inst["has_position_attr"])
    if not records or n_positioned == 0:
        return None

    last = instances[-1]
    last_is_root_ref = last["has_position_attr"] and (
        _is_root_ref_name(last["instance_name"]) or _is_root_ref_name(last["part_number"])
    )
    explicit = [r for r in records if r["kind"] == "explicit"]

    exclude_last_root_ref = False
    if len(explicit) == n_positioned and len(records) == n_positioned:
        chosen = explicit
        root_ref_detail = None
    elif last_is_root_ref:
        n_bind = n_positioned - 1
        if n_bind == 0 or len(explicit) < n_bind:
            return None
        exclude_last_root_ref = True
        chosen = explicit[:n_bind]
        if len(explicit) > n_bind:
            t = explicit[n_bind]["translation"]
            root_ref_detail = (
                "root assembly reference excluded by positional precedence "
                f"(explicit row {n_bind + 1} exists: T=({t[0]:.3f}, {t[1]:.3f}, {t[2]:.3f}); "
                f"rows 1..{n_bind} bind the children)"
            )
        else:
            root_ref_detail = "root assembly reference excluded by positional precedence"
    elif len(explicit) == n_positioned:
        chosen = explicit
        root_ref_detail = None
    elif len(records) == n_positioned:
        chosen = records
        root_ref_detail = None
    else:
        return None

    cursor = 0
    last_index = len(instances) - 1
    for index, inst in enumerate(instances):
        if not inst["has_position_attr"]:
            inst["placement_status"] = "identity"
            inst["transform"] = list(IDENTITY_TRANSFORM)
            inst["object_tag"] = None
            inst["classification_detail"] = "instance lacks _Position attribute (identity at origin)"
            continue
        if exclude_last_root_ref and index == last_index:
            inst["placement_status"] = "undecodable"
            inst["transform"] = None
            inst["object_tag"] = None
            inst["classification_detail"] = root_ref_detail
            continue
        if cursor < len(chosen):
            rec = chosen[cursor]
            if rec["kind"] == "identity":
                # Identity frame: keep the ordinal position, never bind its matrix.
                inst["placement_status"] = "undecodable"
                inst["transform"] = None
                inst["object_tag"] = None
                inst["classification_detail"] = (
                    f"identity 8d81 frame at 0x{rec['offset']:x} is a "
                    "constraint/connector placeholder, not an instance _Position (Clause 3)"
                )
            else:
                t, q = rec["translation"], rec["quaternion"]
                inst["transform"] = [t[0], t[1], t[2], q[0], q[1], q[2], q[3]]
                inst["object_tag"] = None
                inst["placement_status"] = "placed"
                inst["classification_detail"] = None
        else:
            inst["placement_status"] = "undecodable"
            inst["transform"] = None
            inst["object_tag"] = None
            inst["classification_detail"] = "position layer exhausted before this instance"
        cursor += 1
    return "position_stream_8d81"


def _bind_framed_instances(
    data: bytes,
    instances: list[dict[str, Any]],
    pool_has_position: bool,
    *,
    cache: ProductDocCache | None = None,
    cache_key: str | None = None,
) -> tuple[str | None, list[dict[str, Any]]]:
    """Bind marker-enumerated instances to the counted transform layers.

    The 129-byte layer is a constraint/connector frame on dual-layer files;
    prefer the `_Position` 8d81 layer when the legacy gate would place. Count
    mismatches fail closed to undecodable.

    Returns the binding `mode` (for the warning) and the position records used
    (empty when the layer did not participate).
    """
    raw_recs = parse_129b_transform_records(data, skip_connectors=True)
    mode = None
    position_recs: list[dict[str, Any]] = []
    if raw_recs:
        n_pos = sum(1 for inst in instances if inst["has_position_attr"])
        last_is_root_ref = bool(instances) and instances[-1]["has_position_attr"] and (
            _is_root_ref_name(instances[-1]["instance_name"])
            or _is_root_ref_name(instances[-1]["part_number"])
        )
        legacy_places = (
            len(raw_recs) == n_pos
            or len(raw_recs) == n_pos + 1
            or (len(raw_recs) == 2 and n_pos == 3 and last_is_root_ref)
        )
        # the port reads the position layer only for a positioned instance
        if legacy_places and n_pos:
            if cache is not None and cache_key is not None:
                position_recs = cache.records_for(cache_key, data)
            else:
                position_recs = parse_position_matrix_records(data)
        else:
            position_recs = []
        if position_recs:
            mode = _bind_position_layer(instances, position_recs)
        if mode is not None:
            pass
        elif position_recs:
            mode = "undecodable"
            n_explicit = sum(1 for r in position_recs if r["kind"] == "explicit")
            n_identity = len(position_recs) - n_explicit
            for inst in instances:
                if not inst["has_position_attr"]:
                    continue
                inst["placement_status"] = "undecodable"
                inst["transform"] = None
                inst["object_tag"] = None
                inst["classification_detail"] = (
                    f"position layer count mismatch: {n_explicit} explicit + "
                    f"{n_identity} identity records for {n_pos} positioned instances"
                )
        elif _bind_legacy_129b(instances, raw_recs, pool_has_position) == "undecodable":
            mode = "undecodable"
    else:
        # No override records: Rust `bind_instances` with an empty slice.
        _bind_legacy_129b(instances, [], pool_has_position)
    return mode, position_recs


def read_product_structure(
    data: bytes,
    *,
    cache: ProductDocCache | None = None,
    cache_key: str | None = None,
) -> dict[str, Any]:
    """Parse a .CATProduct binary buffer into a structured document.

    Mirrors Rust `port::product::parse_product` and the ProductStructureDocument
    schema in Spec F #45 §7.1.
    """
    if not data:
        raise ValueError("empty buffer: cannot decode product structure from 0 bytes")
    if len(data) < 32:
        raise ValueError(f"buffer too short for CATIA container header: {len(data)} bytes")

    # Same version law as `inspect` and the Rust port, never a first-match scan.
    detected_version = detect_version(data)

    if cache is not None and cache_key is not None:
        pool_cand = cache.pool_for(cache_key, data)
    else:
        pool_cand = scan_structure_pool(data)
    r15_count = r15_reference_count(data)

    if pool_cand is not None:
        pool_form = "framed"
        _, _, texts = pool_cand
    elif r15_count >= 3:
        pool_form = "r15-ref"
        texts = []
    else:
        pool_form = "unframed"
        texts = []

    product_name = ""
    for i, t in enumerate(texts):
        if t == "ASMPRODUCT" and i + 1 < len(texts):
            next_t = texts[i + 1]
            if not is_token(next_t) and not is_class_token(next_t) and next_t != BINARY_SENTINEL:
                product_name = next_t
                break
    if not product_name:
        product_name = parse_document_name(data)
        if product_name is None:
            product_name = "Product"

    instances: list[dict[str, Any]] = []
    warnings: list[dict[str, str]] = []

    if pool_form == "framed":
        pool_has_position = "_Position" in texts
        n = len(texts)
        consumed = set()

        # Pass 1: explicit markers (_InstanceName and Description Blocks)
        for i in range(n):
            if texts[i] == "_InstanceName":
                # Check Description Block
                if i >= 2 and texts[i - 2] == "_DescriptionInst":
                    pn = (
                        texts[i - 3]
                        if i >= 3
                        and not is_token(texts[i - 3])
                        and not is_class_token(texts[i - 3])
                        and texts[i - 3] != BINARY_SENTINEL
                        else texts[i - 1].split(":")[0]
                    )
                    inst = texts[i - 1]
                    if (
                        not (COLON_SHAPE.match(inst) or DOT_SHAPE.match(inst))
                        and i + 1 < n
                        and not is_token(texts[i + 1])
                        and texts[i + 1].strip()
                        and texts[i + 1] != BINARY_SENTINEL
                    ):
                        inst = texts[i + 1]
                    if not is_constraint_name(inst):
                        has_pos = (i + 2 < n and texts[i + 2] == "_Position") or pool_has_position
                        instances.append({
                            "instance_name": inst,
                            "part_number": pn,
                            "pairing_rule": "desc_block",
                            "has_position_attr": has_pos,
                            "placement_status": "placed" if has_pos else "identity",
                            "transform": None,
                        })
                    consumed.add(i - 1)
                    consumed.add(i + 1)
                elif i > 0 and i + 1 < n:
                    prev_t = texts[i - 1]
                    next_t = texts[i + 1]
                    if (
                        not is_token(prev_t)
                        and not is_token(next_t)
                        and BINARY_SENTINEL not in (prev_t, next_t)
                        and not is_class_token(prev_t)
                    ):
                        if not is_constraint_name(next_t):
                            has_pos = (i + 2 < n and texts[i + 2] == "_Position") or pool_has_position
                            instances.append({
                                "instance_name": next_t,
                                "part_number": prev_t,
                                "pairing_rule": "triple",
                                "has_position_attr": has_pos,
                                "placement_status": "placed" if has_pos else "identity",
                                "transform": None,
                            })
                        consumed.add(i - 1)
                        consumed.add(i + 1)

        # Pass 2: bare pairs (dot- and colon-shaped instance names)
        for i in range(n):
            if i in consumed:
                continue
            curr = texts[i]
            is_dot = DOT_SHAPE.match(curr)
            is_colon = COLON_SHAPE.match(curr)
            if (not is_dot and not is_colon) or is_constraint_name(curr):
                continue
            if i > 0 and texts[i - 1] == "ASMPRODUCT":
                continue
            stem = curr.rsplit(".", 1)[0] if is_dot else curr.rsplit(":", 1)[0]
            if (
                i > 0
                and not is_token(texts[i - 1])
                and not is_class_token(texts[i - 1])
                and texts[i - 1] == stem
            ):
                pn = texts[i - 1]
            else:
                pn = stem
            has_pos = (i + 1 < n and texts[i + 1] == "_Position") or pool_has_position
            instances.append({
                "instance_name": curr,
                "part_number": pn,
                "pairing_rule": "bare_pair",
                "has_position_attr": has_pos,
                "placement_status": "placed" if has_pos else "identity",
                "transform": None,
            })
            consumed.add(i)
            if is_colon and i + 1 < n and USCORE_SHAPE.match(texts[i + 1]):
                consumed.add(i + 1)

        if not instances:
            if cache is not None and cache_key is not None:
                name_table = cache.table_for(cache_key, data)
            else:
                name_table = read_product_name_table(texts)
        else:
            name_table = None
        if name_table is not None:
            records = (
                cache.records_for(cache_key, data)
                if cache is not None and cache_key is not None
                else None
            )
            instances = _name_table_instances(name_table, data, records=records)
            warnings.append({
                "class": "name-table-v5r26",
                "detail": (
                    f"V5R26 name-table pool: {len(instances)} interned names "
                    "enumerated from the pool body"
                ),
            })
            if any(i["placement_status"] == "undecodable" for i in instances):
                warnings.append({
                    "class": "position-binding-open-v5r26",
                    "detail": (
                        "the document carries _Position transform records but "
                        "the name table has no instance order; placement stays "
                        "undecodable (never identity)"
                    ),
                })
        else:
            mode, position_recs = _bind_framed_instances(
                data, instances, pool_has_position,
                cache=cache, cache_key=cache_key,
            )
            if mode == "position_stream_8d81":
                warnings.append({
                    "class": "position-stream-8d81",
                    "detail": (
                        "placement bound from the _Position 8d81 layer "
                        f"({len(position_recs)} records; 129-byte layer not used)"
                    ),
                })
            elif mode == "undecodable":
                warnings.append({
                    "class": "undecodable-placement",
                    "detail": (
                        "constraint mesh override or unresolvable transform records "
                        f"({len(parse_129b_transform_records(data, skip_connectors=True))} records for "
                        f"{len(instances)} instances)"
                    ),
                })

    elif pool_form == "r15-ref":
        warnings.append({
            "class": "r15-legacy-reference-form",
            "detail": "R15 attribute-reference form detected; structure pool is unframed",
        })
        # Extract any candidate names from R15 tags
        inst_names = []
        for m in R15_ENTRY.finditer(data):
            tag_bytes = m.group(1)
            try:
                tag_str = tag_bytes.decode("ascii")
                if DOT_SHAPE.match(tag_str) and not is_constraint_name(tag_str):
                    inst_names.append(tag_str)
            except UnicodeDecodeError:
                pass
        for inst in inst_names:
            pn = inst.rsplit(".", 1)[0]
            instances.append({
                "instance_name": inst,
                "part_number": pn,
                "pairing_rule": "bare_pair",
                "has_position_attr": True,
                "placement_status": "undecodable",
                "transform": None,
                "classification_detail": "r15-legacy-reference-form",
            })
    else:
        warnings.append({
            "class": "unframed-pool",
            "detail": "no framed structure pool or R15 reference entries found",
        })

    # One record shape with the Rust port: both keys on every instance.
    for inst in instances:
        inst.setdefault("object_tag", None)
        inst.setdefault("classification_detail", None)

    placed_count = sum(1 for i in instances if i["placement_status"] == "placed")
    identity_count = sum(1 for i in instances if i["placement_status"] == "identity")
    undecodable_count = sum(1 for i in instances if i["placement_status"] == "undecodable")

    return {
        "schema_version": 1,
        "product_name": product_name,
        "detected_version": detected_version,
        "pool_form": pool_form,
        "total_instances": len(instances),
        "placed_instances": placed_count,
        "identity_instances": identity_count,
        "undecodable_instances": undecodable_count,
        "instances": instances,
        "warnings": warnings,
    }


def classify_assembly(
    product_doc: dict[str, Any],
    available_files: set[str] | list[str] | dict[str, Any],
) -> dict[str, str]:
    """Evaluate instance resolution against available files into the 4 canonical states:

    1. 'Resolved & Placed' ('placed')
    2. 'Resolved & Identity' ('identity')
    3. 'Unresolved Part' ('unresolved')
    4. 'Undecodable Placement' ('undecodable')

    Returns mapping of instance_name -> canonical state string.
    """
    if isinstance(available_files, dict):
        names = set(available_files.keys())
    else:
        names = set(available_files)

    # Normalize filenames and base stems for case-insensitive lookup
    normalized_stems = {}
    for fn in names:
        base = os.path.basename(fn)
        stem = base.rsplit(".", 1)[0]
        normalized_stems[base.lower()] = base
        normalized_stems[stem.lower()] = base

    is_r15 = product_doc.get("pool_form") == "r15-ref"

    classifications = {}
    for inst in product_doc.get("instances", []):
        inst_name = inst["instance_name"]
        pn = inst["part_number"]
        pn_lower = pn.lower()

        # Check resolution in uploaded files
        part_resolved = (
            pn_lower in normalized_stems
            or f"{pn_lower}.catpart" in normalized_stems
        )

        if not part_resolved:
            classifications[inst_name] = "unresolved"
        elif is_r15 or inst.get("placement_status") == "undecodable":
            classifications[inst_name] = "undecodable"
        elif not inst.get("has_position_attr"):
            classifications[inst_name] = "identity"
        else:
            classifications[inst_name] = "placed"

    return classifications
