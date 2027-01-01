"""Tests for the typed spec-tree decoder (dyn-19).

Corpus-free tests build synthetic bytes from the documented dyn-14
skeleton (``80 <u16> <enum> 00 e8 <u8> 07 01 e6 <f64le>``) and pin the
framing, the value decode, the fail-closed behaviour and the schema.  The
corpus-gated test compares the decoder's ``(name, value)`` sites against
``docs/evidence/data/spec-tree-parameter-values.csv`` on the dev parts of
``docs/evidence/data/spec-tree-files.csv``; it skips when the corpus root
or the manifest is absent (CI), and never opens the held-out split.
"""

from __future__ import annotations

import collections
import csv
import os
import random
import struct
from pathlib import Path

import pytest

from catpart.parametric import (
    KIND_FEATURE,
    KIND_PARAMETER,
    KIND_UNKNOWN,
    scan_spec_tree,
)
from catpart.schema import load_schema
from catpart.schema.validate import validate

REPO_ROOT = Path(__file__).resolve().parents[1]
CORPUS_ROOT = Path(os.environ.get("CATPART_CORPUS", "/home/alan/dev/catpart-corpus"))
MANIFEST = REPO_ROOT / "manifests" / "corpus-manifest.csv"
FILES_CSV = REPO_ROOT / "docs" / "evidence" / "data" / "spec-tree-files.csv"
VALUES_CSV = REPO_ROOT / "docs" / "evidence" / "data" / "spec-tree-parameter-values.csv"

#: The dominant measured prefix (dyn-14 V-02): 80 <u16> <enum> 00 e8 <u8> 07 01.
SKELETON = bytes.fromhex("80000000e8c00701")


def framed(name: str) -> bytes:
    """The framing law: length byte ``len(name) + 1`` then the name."""
    raw = name.encode("ascii")
    return bytes((len(raw) + 1,)) + raw


def value_record(value: float, prefix: bytes = SKELETON) -> bytes:
    return prefix + b"\xe6" + struct.pack("<d", value)


def parameter(name: str, value: float, prefix: bytes = SKELETON) -> bytes:
    return b"\xfe" + framed(name) + value_record(value, prefix)


# --------------------------------------------------------------------------
# framing and classification


def test_feature_item_is_confirmed():
    tree = scan_spec_tree(b"\x00\x07Sketch")
    (item,) = tree.items
    assert item.name == "Sketch"
    assert item.kind == KIND_FEATURE
    assert item.value is None and item.tag is None
    assert item.offset == 2
    assert item.confidence == "confirmed"


def test_feature_instance_suffix():
    tree = scan_spec_tree(b"\x09Sketch.1")
    assert [(i.name, i.kind) for i in tree] == [("Sketch.1", KIND_FEATURE)]


def test_unknown_name_keeps_name_with_null_value():
    tree = scan_spec_tree(b"\x09Geometry")
    (item,) = tree.items
    assert item.name == "Geometry"
    assert item.kind == KIND_UNKNOWN
    assert item.value is None
    assert item.confidence == "candidate"


def test_attribute_name_is_unknown():
    tree = scan_spec_tree(framed("_RepresentedBy"))
    (item,) = tree.items
    assert item.kind == KIND_UNKNOWN
    assert item.name == "_RepresentedBy"


# --------------------------------------------------------------------------
# widened framing (F-03, dyn-42): space, parentheses and UTF-8 names


def test_widened_space_name_in_a_table_frames():
    tree = scan_spec_tree(b"\x08Shape 1\x06_Name")
    assert [(item.name, item.kind) for item in tree] == [
        ("Shape 1", KIND_UNKNOWN),
        ("_Name", KIND_UNKNOWN),
    ]


def test_widened_non_ascii_name_frames():
    tree = scan_spec_tree(b"\x08Pi\xc3\xa8ce1\x0b_ViewsList")
    assert tree.items[0].name == "Pièce1"
    assert tree.items[0].kind == KIND_UNKNOWN


def test_widened_parenthesised_name_frames():
    tree = scan_spec_tree(b"\x15Face_generated(BCP1)\x08_Shapes")
    assert tree.items[0].name == "Face_generated(BCP1)"


def test_widened_name_needs_a_table_neighbour():
    assert scan_spec_tree(b"\x08Shape 1").items == ()


def test_widened_name_rejects_invalid_utf8():
    names = [item.name for item in scan_spec_tree(b"\x08A\xff\xffB1\x06_Name")]
    assert names == ["_Name"]


def test_widened_name_keeps_at_least_four_identifier_bytes():
    # AééB is valid UTF-8 but only two identifier bytes: binary payload.
    names = [item.name for item in scan_spec_tree(b"\x07A\xc3\xa9\xc3\xa9B\x06_Name")]
    assert names == ["_Name"]


def test_widened_name_never_starts_or_ends_with_space():
    names = [item.name for item in scan_spec_tree(b"\x09 Shape 1\x06_Name")]
    assert names == ["_Name"]


def test_widened_law_keeps_identifier_frames_bit_identical():
    tree = scan_spec_tree(b"\x07Sketch Surface\x06Pad.1")
    assert [(item.name, item.offset) for item in tree] == [
        ("Sketch", 1),
        ("Pad.1", 16),
    ]


def test_widened_parameter_name_with_space_decodes_its_value():
    data = b"\xfe\x0cHole Depth1" + value_record(2.5)
    (item,) = scan_spec_tree(data).items
    assert item.name == "Hole Depth1"
    assert item.kind == KIND_PARAMETER
    assert item.value == 2.5


def test_widened_31_byte_and_39_byte_names_frame_and_decode():
    # #1301.4: length bytes 0x20 (32 -> 31-byte name) and 0x28 (40 -> 39-byte
    # name) belong to NAME_CHARS_EXTENDED and must not be lost inside a run.
    name31_bytes = b"Surface contact assembly item 1"
    assert len(name31_bytes) == 31
    name39_bytes = b"Contact surfacique assembly item (0001)"
    assert len(name39_bytes) == 39
    utf8_31 = "Pièce principale assemblage 01".encode("utf-8")
    assert len(utf8_31) == 31
    utf8_39 = "Parallélisme assemblage pièce (00001)".encode("utf-8")
    assert len(utf8_39) == 39

    # Standalone in a name table (length byte at buffer start).
    for raw_name in (name31_bytes, name39_bytes, utf8_31, utf8_39):
        buf = bytes((len(raw_name) + 1,)) + raw_name + b"\x06_Name"
        tree = scan_spec_tree(buf)
        assert [item.name for item in tree] == [raw_name.decode("utf-8"), "_Name"]
        assert tree.items[0].offset == 1

    # Preceded by another extended name in the same run (tests in-run anchors).
    chained = (
        b"\x08Shape 1"
        + bytes((len(utf8_31) + 1,))
        + utf8_31
        + bytes((len(utf8_39) + 1,))
        + utf8_39
        + b"\x06_Name"
    )
    tree = scan_spec_tree(chained)
    assert [item.name for item in tree] == [
        "Shape 1",
        utf8_31.decode("utf-8"),
        utf8_39.decode("utf-8"),
        "_Name",
    ]

    # fe-marked 31-byte widened parameter decodes its e6 value.
    param_buf = b"\xfe" + bytes((len(name31_bytes) + 1,)) + name31_bytes + value_record(7.5)
    (param_item,) = scan_spec_tree(param_buf).items
    assert param_item.name == name31_bytes.decode("utf-8")
    assert param_item.kind == KIND_PARAMETER
    assert param_item.value == 7.5


# --------------------------------------------------------------------------
# the value record


def test_parameter_value_decoded_little_endian():
    tree = scan_spec_tree(parameter("EdgeFillet_Radius", 2.5))
    (item,) = tree.items
    assert item.name == "EdgeFillet_Radius"
    assert item.kind == KIND_PARAMETER
    assert item.tag == "e6"
    assert item.value == 2.5
    assert item.offset == 2
    assert item.confidence == "candidate"


def test_parameter_kept_for_each_skeleton_family():
    for prefix in (SKELETON, bytes.fromhex("81e9010002000401")):
        tree = scan_spec_tree(parameter("Hole_Depth", 7.0, prefix))
        assert tree.items[0].kind == KIND_PARAMETER
        assert tree.items[0].value == 7.0


def test_implausible_value_keeps_name():
    for value in (0.0, 1e30, -1e-12):
        tree = scan_spec_tree(parameter("Hole_Depth", value))
        (item,) = tree.items
        assert item.kind == KIND_UNKNOWN
        assert item.name == "Hole_Depth"
        assert item.value is None


def test_big_endian_reading_is_rejected():
    # 2.5 big-endian reads as a denormal little-endian: outside the envelope.
    data = b"\xfe" + framed("Hole_Depth") + SKELETON + b"\xe6" + struct.pack(">d", 2.5)
    (item,) = scan_spec_tree(data).items
    assert item.kind == KIND_UNKNOWN


def test_value_must_precede_next_name():
    data = (
        b"\xfe"
        + framed("Hole_Depth")
        + framed("Geometry")
        + b"\xe6"
        + struct.pack("<d", 3.0)
    )
    items = scan_spec_tree(data).items
    assert items[0].name == "Hole_Depth"
    assert items[0].kind == KIND_UNKNOWN


def test_value_window_is_bounded():
    data = (
        b"\xfe"
        + framed("Hole_Depth")
        + b"\x00" * 32
        + b"\xe6"
        + struct.pack("<d", 3.0)
    )
    (item,) = scan_spec_tree(data).items
    assert item.kind == KIND_UNKNOWN


def test_only_fe_marked_names_are_parameters():
    data = framed("Hole_Depth") + value_record(3.0)
    (item,) = scan_spec_tree(data).items
    assert item.kind == KIND_UNKNOWN


# --------------------------------------------------------------------------
# robustness


ROBUST_FIXTURE = (
    b"\x00\x07Sketch"
    + parameter("EdgeFillet_Radius", 2.5)
    + b"\x09Geometry"
    + parameter("Hole_Diameter", 5.0)
)


def test_memoryview_and_bytearray_match_bytes():
    expected = scan_spec_tree(ROBUST_FIXTURE).to_dict()
    assert scan_spec_tree(bytearray(ROBUST_FIXTURE)).to_dict() == expected
    assert scan_spec_tree(memoryview(ROBUST_FIXTURE)).to_dict() == expected


def test_idempotent_and_ordered():
    first = scan_spec_tree(ROBUST_FIXTURE)
    second = scan_spec_tree(ROBUST_FIXTURE)
    assert first == second
    offsets = [item.offset for item in first]
    assert offsets == sorted(offsets)


def test_truncated_input_never_raises():
    for cut in range(len(ROBUST_FIXTURE) + 1):
        tree = scan_spec_tree(ROBUST_FIXTURE[:cut])
        assert all(0 <= item.offset < max(cut, 1) for item in tree)


def test_seeded_random_buffers_never_raise():
    rng = random.Random(20261206)
    for _ in range(200):
        size = rng.randrange(0, 512)
        data = bytes(rng.randrange(256) for _ in range(size))
        tree = scan_spec_tree(data)
        offsets = [item.offset for item in tree]
        assert offsets == sorted(offsets)
        assert all(0 <= offset < size for offset in offsets) if size else not offsets


def test_not_bytes_like_is_an_empty_tree():
    assert scan_spec_tree(None).items == ()
    assert scan_spec_tree("not bytes").items == ()


# --------------------------------------------------------------------------
# schema


def test_output_validates_against_committed_schema():
    tree = scan_spec_tree(ROBUST_FIXTURE)
    document = tree.to_dict()
    assert document["schema_version"] == 1
    kinds = {item["kind"] for item in document["items"]}
    assert kinds == {KIND_FEATURE, KIND_PARAMETER, KIND_UNKNOWN}
    validate(document, load_schema("spec-tree-v1"))


def test_schema_rejects_a_wrong_kind():
    document = scan_spec_tree(ROBUST_FIXTURE).to_dict()
    document["items"][0]["kind"] = "guess"
    with pytest.raises(Exception):
        validate(document, load_schema("spec-tree-v1"))


# --------------------------------------------------------------------------
# corpus-gated acceptance (dev split only; never the held-out split)

_CORPUS_AVAILABLE = CORPUS_ROOT.is_dir() and MANIFEST.is_file()


def _dev_local_paths() -> dict[str, Path]:
    """sha16 -> local path for the dev split only (held-out rows are dropped)."""
    paths: dict[str, Path] = {}
    with MANIFEST.open(newline="") as fh:
        for row in csv.DictReader(fh):
            if row["split"] != "dev":
                continue
            paths[row["sha256"][:16]] = CORPUS_ROOT / row["local_path"]
    return paths


@pytest.mark.skipif(not _CORPUS_AVAILABLE, reason="corpus root or manifest absent")
def test_corpus_parameter_values_match_forensics_csv():
    local = _dev_local_paths()
    expected: dict[str, list[tuple[int, str, str]]] = collections.defaultdict(list)
    with VALUES_CSV.open(newline="") as fh:
        for row in csv.DictReader(fh):
            expected[row["sha16"]].append(
                (int(row["name_offset"]), row["name"], row["value"])
            )
    with FILES_CSV.open(newline="") as fh:
        file_rows = list(csv.DictReader(fh))

    total_expected = sum(len(rows) for rows in expected.values())
    assert total_expected == 2269
    known = {row["sha16"] for row in file_rows}
    assert set(expected) <= known

    mismatches: list[str] = []
    mismatch_count = 0
    actual_count = 0
    for row in file_rows:
        sha16 = row["sha16"]
        path = local.get(sha16)
        if path is None:
            mismatches.append(f"{sha16}: not in the dev manifest")
            continue
        data = path.read_bytes()
        tree = scan_spec_tree(data)
        del data
        actual = [
            (item.offset, item.name, f"{item.value:.12g}")
            for item in tree.parameters()
        ]
        want = expected.get(sha16, [])
        actual_count += len(actual)
        difference = collections.Counter(actual) - collections.Counter(want)
        difference += collections.Counter(want) - collections.Counter(actual)
        count = sum(difference.values())
        if count:
            mismatch_count += count
            mismatches.append(
                f"{sha16} ({row['path']}): {count} mismatched sites, "
                f"first: {sorted(difference.items())[:3]}"
            )

    assert actual_count == total_expected
    assert mismatch_count == 0, (
        f"{mismatch_count} mismatched (name, value) sites across "
        f"{len(mismatches)} files:\n" + "\n".join(mismatches[:20])
    )
