"""Python-versus-WASM parity regression tests for product decoder issue #1302.

Covers all seven remaining findings in MadManJohnSmith/cardis#1302:
- #1302.1: 2-item structure pools and ``(assembly_token_count, items.len())`` ranking.
- #1302.4: R15 instance name extraction accepting any ``0x01..=0x7f`` prefix byte.
- #1302.5: No loose R15 / raw-56b transform fallbacks in ``parse_product``.
- #1302.6a: Single-document Clause-3 name-table reads fail closed to ``undecodable``.
- #1302.6b: ``position-binding-open-v5r26`` warning emitted iff an instance is ``undecodable``.
- #1302.7: Legacy-only 129-byte transform records accepted with ``d3..d6`` quaternion.
- #1302.8: Exact ``main`` stem before ``.`` or ``:`` for servo root-ref exclusion.
- #1302.9: Word-boundary rule in ``is_constraint_name`` and ``constraint_kind``.
"""

from __future__ import annotations

import base64
import json
import math
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any

import pytest

from catpart.assembly.constraints import constraint_kind
from catpart.fixtures_assembly import (
    POSITION_EXPLICIT_HEADER,
    POSITION_IDENTITY_HEADER,
    SEPARATOR_BYTE,
    _bind_position_layer,
    build_catfile,
    encode_short_item,
    encode_structure_pool_record,
    is_constraint_name,
    parse_position_matrix_records,
    read_product_structure,
    resolve_owned_assembly,
)
from tests.test_product_name_table import (
    NAME_TABLE_HEAD,
    NAME_TABLE_SCHEMA_HEAD,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
WASM_JS = REPO_ROOT / "port" / "pkg" / "port.js"
WASM_BIN = REPO_ROOT / "port" / "pkg" / "port_bg.wasm"

_NODE_RUNNER = r"""
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const [jsPath, wasmPath] = process.argv.slice(1);
const mod = await import(pathToFileURL(jsPath).href);
const wasmBytes = readFileSync(wasmPath);
mod.initSync({ module: wasmBytes });

const input = JSON.parse(readFileSync(0, "utf8"));
const results = {};
for (const [name, b64] of Object.entries(input)) {
  const bytes = Uint8Array.from(Buffer.from(b64, "base64"));
  results[name] = mod.decode_product_structure(bytes);
}
process.stdout.write(JSON.stringify(results));
"""


def _decode_wasm_batch(cases: dict[str, bytes]) -> dict[str, dict[str, Any]]:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js runtime not found on PATH")
    payload = json.dumps(
        {name: base64.b64encode(raw).decode("ascii") for name, raw in cases.items()}
    )
    proc = subprocess.run(
        [node, "--input-type=module", "-e", _NODE_RUNNER, str(WASM_JS), str(WASM_BIN)],
        input=payload,
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert proc.returncode == 0, (
        f"WASM runner failed ({proc.returncode}):\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    )
    return json.loads(proc.stdout)


def _pool_record(texts: list[str]) -> bytes:
    items = b"".join(encode_short_item(t) for t in texts)
    return encode_structure_pool_record(items)


def _explicit_position_entry(tx: float, ty: float, tz: float) -> bytes:
    stream = bytearray([0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE7])
    for value in (tx, ty, tz):
        stream.append(0xE6)
        stream.extend(struct.pack("<d", value))
    return POSITION_EXPLICIT_HEADER + b"\x8d\x81" + bytes(stream) + b"\xfe"


def _identity_position_entry() -> bytes:
    stream = bytes([0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8])
    return POSITION_IDENTITY_HEADER + b"\x8d\x81" + stream + b"\xfe"


def _legacy_only_129b_record(
    object_id: int,
    translation: tuple[float, float, float],
    quaternion: tuple[float, float, float, float],
) -> bytes:
    """129-byte record passing the legacy 3-byte magic + unit d3..d6 gate, failing frame law."""
    doubles = [*translation, *quaternion, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    return (
        b"\xb5\x13\x27\x00"
        + struct.pack("<I", object_id)
        + bytes([SEPARATOR_BYTE])
        + struct.pack("<15d", *doubles)
    )


def _name_table_doc(name: str, names: list[str], tail: bytes = b"") -> bytes:
    items = bytearray()
    for text in NAME_TABLE_HEAD:
        items += encode_short_item(text)
    items += encode_short_item(name)
    for text in NAME_TABLE_SCHEMA_HEAD:
        items += encode_short_item(text)
    for text in names:
        items += encode_short_item(text)
    items += encode_short_item("IsRoot")
    return build_catfile(payload=encode_structure_pool_record(bytes(items)) + tail, identity_name2=name)


def _normalize_instances(doc: dict[str, Any]) -> list[tuple[str, str, str]]:
    return [
        (i["part_number"], i["instance_name"], i["placement_status"])
        for i in doc["instances"]
    ]


def _warning_classes(doc: dict[str, Any]) -> list[str]:
    return [w["class"] for w in doc["warnings"]]


def test_constraint_boundary_rule_python() -> None:
    """#1302.9: real part names sharing a constraint prefix are not classified as constraints."""
    for part_name in ("Fixture.1", "Fixing_plate.2", "AngleBracket.1", "OffsetSupport.1"):
        assert not is_constraint_name(part_name), part_name
        assert constraint_kind(part_name) == "", part_name

    for cst_name, expected_kind in (
        ("Fix.1", "fix"),
        ("Fixe.75", "fix"),
        ("Fix_1.1", "fix"),
        ("Fix 2.1", "fix"),
        ("Angle.1", "angle"),
        ("Offset.103", "offset"),
        ("Coincidence.2", "coincidence"),
        ("Surface contact.1", "contact"),
    ):
        assert is_constraint_name(cst_name), cst_name
        assert constraint_kind(cst_name) == expected_kind, cst_name


def test_bind_position_layer_main_plate_placed_and_main_colon_excluded() -> None:
    """#1302.8: `main_plate.1` places normally while exact `main:1` stays root-excluded."""
    three_entries = (
        _explicit_position_entry(10.0, 0.0, 0.0)
        + _explicit_position_entry(20.0, 0.0, 0.0)
        + _explicit_position_entry(30.0, 0.0, 0.0)
    )
    three_recs = parse_position_matrix_records(three_entries)

    plate_instances = [
        {"part_number": "PartA", "instance_name": "PartA.1", "has_position_attr": True},
        {"part_number": "PartB", "instance_name": "PartB.1", "has_position_attr": True},
        {"part_number": "main_plate", "instance_name": "main_plate.1", "has_position_attr": True},
    ]
    assert _bind_position_layer(plate_instances, three_recs) == "position_stream_8d81"
    assert plate_instances[2]["placement_status"] == "placed"
    assert plate_instances[2]["transform"][:3] == [30.0, 0.0, 0.0]

    # When explicit count != positioned count (servo law: 2 explicit rows for 3 instances),
    # exact `main:1` is excluded as root ref while `main_plate.1` is not.
    two_recs = parse_position_matrix_records(
        _explicit_position_entry(10.0, 0.0, 0.0) + _explicit_position_entry(20.0, 0.0, 0.0)
    )
    servo_instances = [
        {"part_number": "ac2", "instance_name": "ac2:1", "has_position_attr": True},
        {"part_number": "ac1", "instance_name": "ac1:1", "has_position_attr": True},
        {"part_number": "main", "instance_name": "main:1", "has_position_attr": True},
    ]
    assert _bind_position_layer(servo_instances, two_recs) == "position_stream_8d81"
    assert servo_instances[0]["placement_status"] == "placed"
    assert servo_instances[1]["placement_status"] == "placed"
    assert servo_instances[2]["placement_status"] == "undecodable"
    assert servo_instances[2]["transform"] is None

    plate_mismatch = [
        {"part_number": "PartA", "instance_name": "PartA.1", "has_position_attr": True},
        {"part_number": "PartB", "instance_name": "PartB.1", "has_position_attr": True},
        {"part_number": "main_plate", "instance_name": "main_plate.1", "has_position_attr": True},
    ]
    assert _bind_position_layer(plate_mismatch, two_recs) is None


def test_walker_clause3_name_table_still_decodes_identity() -> None:
    """#1302.6a: multi-document walker (n_own present) keeps Clause-3 identity behavior."""
    root_bytes = _name_table_doc("RootAssy", ["Widget", "Bracket"], tail=_identity_position_entry())
    tree = resolve_owned_assembly("RootAssy", {"RootAssy.CATProduct": root_bytes})
    assert len(tree["instances"]) == 2
    for inst in tree["instances"]:
        assert inst["placement_status"] == "identity"


def test_python_wasm_product_decoder_parity_issue_1302() -> None:
    """End-to-end Python-vs-WASM parity across all seven remaining #1302 items."""
    q90 = (math.sqrt(0.5), 0.0, 0.0, math.sqrt(0.5))

    # #1302.1a: 2-item structure pool
    two_item_pool = build_catfile(payload=_pool_record(["ASMPRODUCT", "PRDREP"]))

    # #1302.1b: token-count ranking beats item-count ranking
    pool_more_items = _pool_record(["ASMPRODUCT", "PRDREP", "NoiseA", "NoiseB", "NoiseC"])
    pool_more_tokens = _pool_record(
        ["ASMPRODUCT", "Winner", "PRDREP", "_InstanceName", "PartX.1", "IsRoot"]
    )
    ranked_pools = build_catfile(payload=pool_more_items + pool_more_tokens)

    # #1302.4 + #1302.9: R15 ref form with non-len+1 prefix byte and Fixture.1 / Fix.1
    r15_payload = (
        b"\xfe\x0a_Position\x80"
        b"\xfe\x0bASMPRODUCT\x80"
        b"\xfe\x07PRDREP\x80"
        b"\xfe\x05PartA.1\x80"  # prefix 0x05 != len("PartA.1") + 1 (8)
        b"\xfe\x02Fixture.1\x80"  # must not be filtered as constraint
        b"\xfe\x02Fix.1\x80"  # real constraint -> filtered
    )
    r15_doc = build_catfile(payload=r15_payload)

    # #1302.5: framed product with _Position + unclassified R15 8d81 + raw 56b (no 129b)
    no_fallback_pool = _pool_record(
        ["ASMPRODUCT", "NoFallback", "PartA", "_InstanceName", "PartA.1", "_Position", "PRDREP"]
    )
    unclassified_r15 = (
        b"\x00\x00\x8d\x81"
        + bytes([0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE7])
        + b"".join(b"\xe6" + struct.pack("<d", v) for v in (99.0, 88.0, 77.0))
    )
    raw_56b = b"\xff" * 0x420 + struct.pack("<7d", 55.0, 44.0, 33.0, 1.0, 0.0, 0.0, 0.0)
    no_fallback_doc = build_catfile(payload=no_fallback_pool + unclassified_r15 + raw_56b)

    # #1302.6a + #1302.6b: single-doc Clause-3 name table (with instances and empty)
    clause3_single = _name_table_doc("Clause3Doc", ["Widget", "Bracket"], tail=_identity_position_entry())
    clause3_empty = _name_table_doc("EmptyClause3", [], tail=_identity_position_entry())

    # #1302.7: legacy-only 129-byte record (fails two-row frame law, passes d3..d6 unit gate)
    legacy_129b_pool = _pool_record(
        ["ASMPRODUCT", "Legacy129b", "PartA", "_InstanceName", "PartA.1", "_Position", "PRDREP"]
    )
    legacy_129b_doc = build_catfile(
        payload=legacy_129b_pool + _legacy_only_129b_record(77, (12.5, -3.0, 4.5), q90)
    )

    # #1302.8: last positioned instance named `main_plate.1` with 3 explicit _Position rows
    main_plate_pool = _pool_record(
        [
            "ASMPRODUCT",
            "MainPlateAssy",
            "PartA",
            "_InstanceName",
            "PartA.1",
            "_Position",
            "PartB",
            "_InstanceName",
            "PartB.1",
            "_Position",
            "main_plate",
            "_InstanceName",
            "main_plate.1",
            "_Position",
            "PRDREP",
        ]
    )
    main_plate_129b = (
        _legacy_only_129b_record(1, (1.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0))
        + _legacy_only_129b_record(2, (2.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0))
        + _legacy_only_129b_record(3, (3.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0))
    )
    main_plate_pos = (
        _explicit_position_entry(10.0, 0.0, 0.0)
        + _explicit_position_entry(20.0, 0.0, 0.0)
        + _explicit_position_entry(30.0, 0.0, 0.0)
    )
    main_plate_doc = build_catfile(payload=main_plate_pool + main_plate_129b + main_plate_pos)

    # #1302.9: Fixture.1 and AngleBracket.1 kept as instances, Fix.1 and Angle.1 filtered
    constraints_pool = _pool_record(
        [
            "ASMPRODUCT",
            "PartsAndConstraints",
            "Fixture",
            "_InstanceName",
            "Fixture.1",
            "AngleBracket",
            "_InstanceName",
            "AngleBracket.1",
            "Fix",
            "_InstanceName",
            "Fix.1",
            "Angle",
            "_InstanceName",
            "Angle.1",
            "PRDREP",
        ]
    )
    constraints_doc = build_catfile(payload=constraints_pool)

    cases = {
        "two_item_pool": two_item_pool,
        "ranked_pools": ranked_pools,
        "r15_doc": r15_doc,
        "no_fallback_doc": no_fallback_doc,
        "clause3_single": clause3_single,
        "clause3_empty": clause3_empty,
        "legacy_129b_doc": legacy_129b_doc,
        "main_plate_doc": main_plate_doc,
        "constraints_doc": constraints_doc,
    }
    wasm_docs = _decode_wasm_batch(cases)
    py_docs = {name: read_product_structure(raw) for name, raw in cases.items()}

    # Structural parity across every case
    for name in cases:
        py_doc = py_docs[name]
        ws_doc = wasm_docs[name]
        assert ws_doc["pool_form"] == py_doc["pool_form"], name
        assert ws_doc["total_instances"] == py_doc["total_instances"], name
        assert ws_doc["placed_instances"] == py_doc["placed_instances"], name
        assert ws_doc["identity_instances"] == py_doc["identity_instances"], name
        assert _normalize_instances(ws_doc) == _normalize_instances(py_doc), name
        assert _warning_classes(ws_doc) == _warning_classes(py_doc), name

    # Specific assertions for each #1302 item
    assert wasm_docs["two_item_pool"]["pool_form"] == "framed"
    assert wasm_docs["ranked_pools"]["product_name"] == "Winner"
    assert [i["instance_name"] for i in wasm_docs["r15_doc"]["instances"]] == [
        "PartA.1",
        "Fixture.1",
    ]

    # #1302.5: neither decoder binds the unclassified [99, 88, 77] or [55, 44, 33] translations
    assert wasm_docs["no_fallback_doc"]["instances"][0]["transform"] != [
        99.0,
        88.0,
        77.0,
        1.0,
        0.0,
        0.0,
        0.0,
    ]
    assert wasm_docs["no_fallback_doc"]["instances"][0]["transform"] != [
        55.0,
        44.0,
        33.0,
        1.0,
        0.0,
        0.0,
        0.0,
    ]

    # #1302.6a + #1302.6b
    assert all(
        i["placement_status"] == "undecodable" and i.get("transform") is None
        for i in wasm_docs["clause3_single"]["instances"]
    )
    assert "position-binding-open-v5r26" in _warning_classes(wasm_docs["clause3_single"])
    assert "position-binding-open-v5r26" not in _warning_classes(wasm_docs["clause3_empty"])

    # #1302.7: legacy 129b transform values match Python bit-for-bit
    assert (
        wasm_docs["legacy_129b_doc"]["instances"][0]["transform"]
        == py_docs["legacy_129b_doc"]["instances"][0]["transform"]
    )
    assert wasm_docs["legacy_129b_doc"]["instances"][0]["transform"][:3] == [12.5, -3.0, 4.5]
    assert wasm_docs["legacy_129b_doc"]["instances"][0]["transform"][3:] == pytest.approx(list(q90))

    # #1302.8: main_plate.1 is placed at [30, 0, 0] in both Python and WASM
    assert wasm_docs["main_plate_doc"]["instances"][2]["placement_status"] == "placed"
    assert wasm_docs["main_plate_doc"]["instances"][2]["transform"][:3] == [30.0, 0.0, 0.0]

    # #1302.9: Fixture.1 and AngleBracket.1 preserved; Fix.1 and Angle.1 filtered
    assert [i["instance_name"] for i in wasm_docs["constraints_doc"]["instances"]] == [
        "Fixture.1",
        "AngleBracket.1",
    ]
