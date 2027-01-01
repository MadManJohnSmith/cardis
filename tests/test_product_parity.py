"""Corpus-free Python <-> Native Rust <-> Shipped WASM product parity tests (#1302).

Covers all seven open divergences from GitHub issue #1302:
- #1302.1: structure pool ranking by (assembly_token_count, items.len()) and chains < 3 items
- #1302.4: no Rust-only scan_r15_matrix_streams / scan_raw_56b_records fallbacks
- #1302.5: scan_modern_transform_records keeps legacy unit-quaternion records when frame law fails
- #1302.6: Clause-3 identity frames stay fail-closed Undecodable without shared_bodies;
           position-binding-open-v5r26 warning fires only when an instance is undecodable
- #1302.7: extract_r15_instance_names accepts any 0x01..=0x7f prefix byte
- #1302.8: exact explicit.len() == n_positioned check precedes the "main" root-reference heuristic
- #1302.9: is_constraint_name matches whole constraint stems (or stem + optional boundary + digits)

In the Python-only CI `tests` job (no Rust/Node), the Python regression tests
always run while the native Rust and WASM bridges skip cleanly unless
``PRODUCT_PARITY_REQUIRE=1`` is set (as in the CI `port` job).
"""

from __future__ import annotations

import json
import math
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from catpart.fixtures_assembly import (
    IDENTITY_TRANSFORM,
    POSITION_EXPLICIT_HEADER,
    POSITION_IDENTITY_HEADER,
    POSITION_ROOT_HEADER,
    SEPARATOR_BYTE,
    _bind_position_layer,
    _name_table_placement,
    build_catfile,
    encode_129b_transform_record,
    encode_short_item,
    encode_structure_pool_record,
    fixture_assembly_canonical,
    fixture_assembly_identity,
    is_constraint_name,
    parse_position_matrix_records,
    read_product_structure,
    resolve_owned_assembly,
)
from catpart.version import detect_version

REPO_ROOT = Path(__file__).resolve().parents[1]
PORT_DIR = REPO_ROOT / "port"
TOOLCHAIN_FILE = PORT_DIR / "rust-toolchain.toml"
WORKER = REPO_ROOT / "scripts" / "wasm_product_parity_worker.mjs"
PARITY_SCRIPT = REPO_ROOT / "scripts" / "wasm_product_parity.py"

sys.path.insert(0, str(REPO_ROOT / "scripts"))
from wasm_product_parity import compare, python_row  # noqa: E402


# ---------------------------------------------------------------------------
# Synthetic binary builders


def _pool_bytes(items: list[str]) -> bytes:
    return b"".join(encode_short_item(s) for s in items)


def _identity_stream() -> bytes:
    return bytes([0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8])


def _translated_stream(tx: float, ty: float, tz: float) -> bytes:
    out = bytearray([0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE7])
    for value in (tx, ty, tz):
        out.append(0xE6)
        out.extend(struct.pack("<d", value))
    return bytes(out)


def _pos_entry(header: bytes, stream: bytes) -> bytes:
    return header + b"\x8d\x81" + stream + b"\xfe"


def _frame_129b_record(tag_id: int, translation: tuple[float, float, float]) -> bytes:
    """Valid canonical two-row 129-byte frame record (identity rotation)."""
    buf = bytearray(b"\xb5\x13\x27\x79")
    buf.extend(struct.pack("<I", tag_id))
    buf.append(SEPARATOR_BYTE)
    doubles = [
        translation[0],
        translation[1],
        translation[2],
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        1.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
    ]
    buf.extend(struct.pack("<15d", *doubles))
    return bytes(buf)


def _legacy_129b_record(
    tag_id: int,
    translation: tuple[float, float, float],
    quaternion: tuple[float, float, float, float],
    magic4: bytes = b"\xb5\x13\x27\x00",
) -> bytes:
    """129-byte record with legacy d3..d6 unit quaternion that fails frame law."""
    buf = bytearray(magic4)
    buf.extend(struct.pack("<I", tag_id))
    buf.append(SEPARATOR_BYTE)
    doubles = [
        translation[0],
        translation[1],
        translation[2],
        quaternion[0],
        quaternion[1],
        quaternion[2],
        quaternion[3],
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
    ]
    buf.extend(struct.pack("<15d", *doubles))
    return bytes(buf)


def _name_table_product(
    name: str,
    names: list[str],
    entries: bytes = b"",
) -> bytes:
    items = [
        "CATCatalogManager",
        "catalogManager",
        "catalogLinks",
        "",
        "ASMPRODUCT",
        "ASMProduct",
        "_ViewsList",
        "_Connectors",
        "_RepresentedBy",
        "_Component",
        "_PartNumber",
        name,
        "_BagRepsList",
        "_PrdVersion",
        "_PubConnectors",
        "_AttrForLiterals",
        "_RefProduct",
        "_Disciplines",
        "PRDBAGREP",
        "3DIC",
        "_Reps",
        "_InstanceName",
        *names,
        "IsRoot",
    ]
    payload = encode_structure_pool_record(_pool_bytes(items)) + entries
    return build_catfile(payload=payload, identity_name2=name)


def _build_1302_fixtures() -> dict[str, bytes]:
    """Build synthetic .CATProduct fixtures covering all seven #1302 items plus baselines."""
    fixtures: dict[str, bytes] = {}

    # 1. #1302.1a: Two framed pools — first has more items, second has more assembly tokens.
    pool_long_low = encode_structure_pool_record(
        _pool_bytes(["ASMPRODUCT", "WrongPool", "PRDREP", "NoiseA", "NoiseB", "NoiseC", "NoiseD"])
    )
    pool_short_high = encode_structure_pool_record(
        _pool_bytes([
            "ASMPRODUCT",
            "WinningPool",
            "_PartNumber",
            "Plate",
            "_InstanceName",
            "Plate.1",
            "PRDREP",
        ])
    )
    fixtures["1302_1_pool_ranking"] = build_catfile(
        payload=pool_long_low + pool_short_high,
        identity_name2="WinningPool",
    )

    # 2. #1302.1b: Minimal 2-item tiled structure pool (shorter than 3 items).
    pool_two_items = encode_structure_pool_record(_pool_bytes(["ASMPRODUCT", "PRDREP"]))
    fixtures["1302_1_two_item_pool"] = build_catfile(
        payload=pool_two_items,
        identity_name2="TwoItemPool",
    )

    # 3. #1302.4: Framed product with _Position, NO 129b records, but an unclassified
    #    8d 81 root matrix and a raw 56-byte transform window after 0x400.
    pool_no_fallback = encode_structure_pool_record(
        _pool_bytes([
            "ASMPRODUCT",
            "NoFallback",
            "_PartNumber",
            "PartA",
            "_InstanceName",
            "PartA.1",
            "_Position",
            "PRDREP",
        ])
    )
    unclassified_8d81 = _pos_entry(POSITION_ROOT_HEADER, _translated_stream(99.0, 88.0, 77.0))
    raw_56b = struct.pack("<7d", 50.0, 60.0, 70.0, 1.0, 0.0, 0.0, 0.0)
    fixtures["1302_4_no_rust_only_fallbacks"] = build_catfile(
        payload=pool_no_fallback + unclassified_8d81 + (b"\x00" * 0x420) + raw_56b,
        identity_name2="NoFallback",
    )

    # 4. #1302.5: Legacy unit-quaternion 129b record that fails the 2-row frame law.
    pool_legacy_129b = encode_structure_pool_record(
        _pool_bytes([
            "ASMPRODUCT",
            "Legacy129b",
            "_PartNumber",
            "Arm",
            "_InstanceName",
            "Arm.1",
            "_Position",
            "PRDREP",
        ])
    )
    q90 = (math.sqrt(0.5), 0.0, 0.0, math.sqrt(0.5))
    fixtures["1302_5_legacy_129b_quat"] = build_catfile(
        payload=pool_legacy_129b + _legacy_129b_record(77, (10.0, 20.0, 30.0), q90),
        identity_name2="Legacy129b",
    )

    # 5. #1302.6a: Name-table document with ONLY Clause-3 identity frame(s) (single-doc read).
    fixtures["1302_6_name_table_clause3_only"] = _name_table_product(
        "Clause3Only",
        ["Widget", "Bracket"],
        entries=_pos_entry(POSITION_IDENTITY_HEADER, _identity_stream()),
    )

    # 6. #1302.6b: Name-table document with ZERO interned names + _Position record
    #    (must NOT emit position-binding-open-v5r26).
    fixtures["1302_6_name_table_empty_no_warning"] = _name_table_product(
        "EmptyTable",
        [],
        entries=_pos_entry(POSITION_EXPLICIT_HEADER, _translated_stream(12.5, 0.0, 14.4)),
    )

    # 7. #1302.7: R15 reference-form document with non-(len+1) prefix bytes.
    r15_payload = (
        b"\xfe\x0a_Position\x80"
        b"\xfe\x0bASMPRODUCT\x80"
        b"\xfe\x07PRDREP\x80"
        b"\xfe\x2aBracket.1\x80"
        b"\xfe\xfe\x01Fixture.1\x80"
    )
    fixtures["1302_7_r15_any_prefix_byte"] = build_catfile(
        payload=r15_payload,
        identity_name2="R15Assy",
    )

    # 8. #1302.8a: Exact explicit count with trailing `main_shaft.1` part (must place all 3).
    pool_main_part = encode_structure_pool_record(
        _pool_bytes([
            "ASMPRODUCT",
            "ShaftAssy",
            "_PartNumber",
            "Base",
            "_InstanceName",
            "Base.1",
            "_Position",
            "_PartNumber",
            "Arm",
            "_InstanceName",
            "Arm.1",
            "_Position",
            "_PartNumber",
            "main_shaft",
            "_InstanceName",
            "main_shaft.1",
            "_Position",
            "PRDREP",
        ])
    )
    three_129b = b"".join(_frame_129b_record(10 + i, (float(i), 0.0, 0.0)) for i in range(3))
    three_pos = b"".join(
        _pos_entry(POSITION_EXPLICIT_HEADER, _translated_stream(float(i + 1), 0.0, 0.0))
        for i in range(3)
    )
    fixtures["1302_8_exact_count_main_part"] = build_catfile(
        payload=pool_main_part + three_129b + three_pos,
        identity_name2="ShaftAssy",
    )

    # 9. #1302.8b: Servo shape (2 explicit + 1 explicit + 1 identity for [ac2:1, ac1:1, main:1])
    #    — preserves root-reference exclusion when record count != n_positioned.
    pool_servo = encode_structure_pool_record(
        _pool_bytes([
            "ASMPRODUCT",
            "ServoAssy",
            "_PartNumber",
            "ac2",
            "_InstanceName",
            "ac2.1",
            "_Position",
            "_PartNumber",
            "ac1",
            "_InstanceName",
            "ac1.1",
            "_Position",
            "_PartNumber",
            "main",
            "_InstanceName",
            "main.1",
            "_Position",
            "PRDREP",
        ])
    )
    two_129b = b"".join(_frame_129b_record(20 + i, (float(i), 0.0, 0.0)) for i in range(2))
    servo_pos = (
        _pos_entry(POSITION_EXPLICIT_HEADER, _translated_stream(0.0, 0.0, -22.9))
        + _pos_entry(POSITION_EXPLICIT_HEADER, _translated_stream(43.2, 51.3, 0.0))
        + _pos_entry(POSITION_EXPLICIT_HEADER, _translated_stream(43.2, 51.3, -1.7))
        + _pos_entry(POSITION_IDENTITY_HEADER, _identity_stream())
    )
    fixtures["1302_8_servo_root_ref_preserved"] = build_catfile(
        payload=pool_servo + two_129b + servo_pos,
        identity_name2="ServoAssy",
    )

    # 10. #1302.9: Real parts whose names begin with constraint words + real constraints.
    pool_constraints = encode_structure_pool_record(
        _pool_bytes([
            "ASMPRODUCT",
            "PartsNotConstraints",
            "_PartNumber",
            "Fixture",
            "_InstanceName",
            "Fixture.1",
            "_PartNumber",
            "Fixing_plate",
            "_InstanceName",
            "Fixing_plate.2",
            "_PartNumber",
            "AngleBracket",
            "_InstanceName",
            "AngleBracket.1",
            "_PartNumber",
            "Offset_arm",
            "_InstanceName",
            "Offset_arm.1",
            "_PartNumber",
            "Fix",
            "_InstanceName",
            "Fix.1",
            "_PartNumber",
            "Offset",
            "_InstanceName",
            "Offset 2.1",
            "PRDREP",
        ])
    )
    fixtures["1302_9_constraint_stem_boundary"] = build_catfile(
        payload=pool_constraints,
        identity_name2="PartsNotConstraints",
    )

    # 11. Baseline canonical & identity synthetic assemblies + unframed + short/empty.
    fixtures["baseline_canonical"] = fixture_assembly_canonical().product_bytes
    fixtures["baseline_identity"] = fixture_assembly_identity().product_bytes
    fixtures["baseline_unframed"] = build_catfile(payload=b"\x00" * 64, identity_name2="Unframed")
    fixtures["baseline_short"] = b"V5_CFV2\x00short"
    fixtures["baseline_empty"] = b""

    return fixtures


# ---------------------------------------------------------------------------
# Python regression tests for #1302


def test_1302_6_clause3_single_doc_fail_closed_and_walker_law_c() -> None:
    clause3_bytes = _pos_entry(POSITION_IDENTITY_HEADER, _identity_stream())
    records = parse_position_matrix_records(clause3_bytes)
    assert len(records) == 1 and records[0]["kind"] == "identity"

    # Single-document read (shared_bodies=None) stays fail-closed undecodable.
    single = _name_table_placement(records, n_own=None, shared_bodies=None)
    assert single["placement_status"] == "undecodable"
    assert single["transform"] is None

    # Tree walker (shared_bodies=set()) applies W5 law C -> identity.
    walked = _name_table_placement(records, n_own=1, shared_bodies=set())
    assert walked["placement_status"] == "identity"
    assert walked["transform"] == IDENTITY_TRANSFORM

    # End-to-end single-doc read vs owned walk on synthetic name-table product.
    data = _name_table_product("Clause3Only", ["Widget"], entries=clause3_bytes)
    doc = read_product_structure(data)
    assert doc["instances"][0]["placement_status"] == "undecodable"
    assert doc["instances"][0]["transform"] is None
    assert any(w["class"] == "position-binding-open-v5r26" for w in doc["warnings"])

    tree = resolve_owned_assembly("Clause3Only", {"Clause3Only": data})
    assert tree["instances"][0]["placement_status"] == "identity"
    assert tree["instances"][0]["transform"] == IDENTITY_TRANSFORM


def test_1302_8_exact_count_places_main_shaft_while_preserving_servo() -> None:
    instances = [
        {
            "instance_name": name,
            "part_number": name.split(".")[0],
            "pairing_rule": "triple",
            "has_position_attr": True,
            "placement_status": "placed",
            "transform": None,
            "object_tag": None,
            "classification_detail": None,
        }
        for name in ("Base.1", "Arm.1", "main_shaft.1")
    ]
    data = b"".join(
        _pos_entry(POSITION_EXPLICIT_HEADER, _translated_stream(float(i + 1), 0.0, 0.0))
        for i in range(3)
    )
    mode = _bind_position_layer(instances, parse_position_matrix_records(data))
    assert mode == "position_stream_8d81"
    assert instances[2]["placement_status"] == "placed"
    assert instances[2]["transform"][:3] == [3.0, 0.0, 0.0]


def test_1302_9_constraint_name_whole_stem_matching() -> None:
    for part in ("Fixture.1", "Fixing_plate.2", "AngleBracket.1", "Offset_arm.1", "Offset arm.1"):
        assert not is_constraint_name(part), part
    for cst in ("Fix.1", "Fixe.75", "Fix1.1", "Fix 2.1", "Offset_1.1", "Surface contact.1"):
        assert is_constraint_name(cst), cst


def test_1302_5_encode_129b_transform_record_decodes_in_python() -> None:
    pool = encode_structure_pool_record(
        _pool_bytes([
            "ASMPRODUCT",
            "LegacyEnc",
            "_PartNumber",
            "Part1",
            "_InstanceName",
            "Part1.1",
            "_Position",
            "PRDREP",
        ])
    )
    rec = encode_129b_transform_record(
        translation=(10.0, 20.0, 30.0),
        quaternion=(math.sqrt(0.5), 0.0, 0.0, math.sqrt(0.5)),
        object_id=7,
    )
    doc = read_product_structure(build_catfile(payload=pool + rec, identity_name2="LegacyEnc"))
    assert doc["placed_instances"] == 1
    assert doc["instances"][0]["transform"][:3] == [10.0, 20.0, 30.0]


def test_wasm_product_parity_script_refuses_held_out_split(tmp_path: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(PARITY_SCRIPT),
            "--split",
            "held-out",
            "--out",
            str(tmp_path / "out.json"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert "ADR-0005" in proc.stderr


# ---------------------------------------------------------------------------
# Harness discovery (mirrors tests/test_byte_map_rust_parity.py)


def _pinned_channel() -> str | None:
    if not TOOLCHAIN_FILE.is_file():
        return None
    for line in TOOLCHAIN_FILE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("channel"):
            _, _, value = stripped.partition("=")
            return value.strip().strip('"')
    return None


def _rust_unavailable() -> str | None:
    if shutil.which("cargo") is None:
        return "cargo is not on PATH"
    pinned = _pinned_channel()
    rustup = shutil.which("rustup")
    if rustup is None or pinned is None:
        return None
    proc = subprocess.run([rustup, "toolchain", "list"], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return f"rustup toolchain list failed: {proc.stderr.strip()}"
    installed = {line.split()[0].split("-")[0] for line in proc.stdout.splitlines() if line.strip()}
    if pinned not in installed:
        return f"pinned Rust toolchain {pinned} is not installed"
    return None


def _require_parity() -> bool:
    return os.environ.get("PRODUCT_PARITY_REQUIRE") == "1"


# ---------------------------------------------------------------------------
# Python <-> Native Rust <-> Shipped WASM parity


def test_shipped_wasm_pkg_copies_are_byte_identical() -> None:
    pkg_a = (REPO_ROOT / "port" / "pkg" / "port_bg.wasm").read_bytes()
    pkg_b = (REPO_ROOT / "site" / "viewer" / "pkg" / "port_bg.wasm").read_bytes()
    assert pkg_a == pkg_b, "port/pkg/port_bg.wasm and site/viewer/pkg/port_bg.wasm diverged"


def test_python_native_rust_product_parity(tmp_path: Path) -> None:
    reason = _rust_unavailable()
    if reason is not None:
        if _require_parity():
            pytest.fail(f"PRODUCT_PARITY_REQUIRE=1 but native Rust unavailable: {reason}")
        pytest.skip(reason)

    fixtures = _build_1302_fixtures()
    for name, raw in fixtures.items():
        (tmp_path / f"{name}.bin").write_bytes(raw)

    env = os.environ.copy()
    env["PRODUCT_PARITY_DIR"] = str(tmp_path)
    proc = subprocess.run(
        [
            "cargo",
            "test",
            "--locked",
            "--test",
            "product_parity",
            "dump_products_for_parity",
            "--",
            "--exact",
            "--nocapture",
        ],
        cwd=PORT_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"cargo product_parity failed:\n{proc.stdout}\n{proc.stderr}"

    mismatches: dict[str, tuple[str, Any, Any]] = {}
    for name in sorted(fixtures):
        py = python_row(tmp_path / f"{name}.bin")
        rs = json.loads((tmp_path / f"{name}.json").read_text(encoding="utf-8"))
        outcome = compare(py, rs)
        if outcome != "match":
            mismatches[name] = (outcome, py, rs)
    assert not mismatches, f"Python vs Native Rust mismatches: {json.dumps(mismatches, indent=2)}"


def test_python_shipped_wasm_product_parity(tmp_path: Path) -> None:
    if shutil.which("node") is None:
        if _require_parity():
            pytest.fail("PRODUCT_PARITY_REQUIRE=1 but node is not on PATH")
        pytest.skip("node is not on PATH")

    fixtures = _build_1302_fixtures()
    paths: list[Path] = []
    for name in sorted(fixtures):
        path = tmp_path / f"{name}.CATProduct"
        path.write_bytes(fixtures[name])
        paths.append(path)

    proc = subprocess.run(
        ["node", str(WORKER)],
        input="\n".join(str(p) for p in paths) + "\n",
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"wasm_product_parity_worker failed:\n{proc.stderr}"

    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == len(paths)

    mismatches: dict[str, tuple[str, Any, Any]] = {}
    for path, line in zip(paths, lines, strict=True):
        py = python_row(path)
        wa = json.loads(line)
        outcome = compare(py, wa)
        if outcome != "match":
            mismatches[path.stem] = (outcome, py, wa)
    assert not mismatches, f"Python vs Shipped WASM mismatches: {json.dumps(mismatches, indent=2)}"


def test_product_name_and_version_follow_the_shared_laws() -> None:
    """No `ASMPRODUCT` successor: the identity block names the product, as in Rust."""
    data = build_catfile(identity_name2="Root.CATProduct")
    data = data.replace(b"NOTHING-", b"V5R99SP9-", 1)
    document = read_product_structure(data)
    assert document["product_name"] == "Root.CATProduct"
    assert document["detected_version"] == detect_version(data) != "V5R99SP9"


def test_zero_override_records_place_instances_at_the_identity_as_in_rust() -> None:
    items = b"".join(
        encode_short_item(text)
        for text in ("ASMPRODUCT", "Product1", "Part001", "_InstanceName", "Part001.1", "_Position")
    )
    data = build_catfile(payload=encode_structure_pool_record(items + encode_short_item("PRDREP")))
    (instance,) = read_product_structure(data)["instances"]
    assert instance["placement_status"] == "placed"
    assert instance["transform"] == [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]
    assert instance["classification_detail"] == (
        "CATIA default identity placement (no override records declared)"
    )
    assert instance["object_tag"] is None
