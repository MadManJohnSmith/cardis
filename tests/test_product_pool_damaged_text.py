"""A damaged name in a product pool is paired as the native port pairs it."""

import struct

from catpart import fixtures_assembly as fa


def _pool(*items: bytes) -> bytes:
    body = b"".join(bytes([len(item) + 1]) + item for item in items)
    return fa._POOL_HEADER + struct.pack("<I", 6 + len(body)) + body


def _product(*items: bytes) -> dict:
    items = (b"_DescriptionInst", b"_InstanceName", b"_x", *items)
    return fa.read_product_structure(b"V5_CFV2\x00" + bytes(40) + _pool(*items) + bytes(16))


def test_a_name_with_control_bytes_is_not_an_instance():
    doc = _product(b"_InstanceName", b"_x", b"Ada\x00\x00e.2", b"_y")
    assert doc["instances"] == []


def test_a_description_block_takes_the_name_when_the_colon_form_is_damaged():
    doc = _product(b"Bar", b"_DescriptionInst", b"Bar:\x11", b"_InstanceName", b"Bar_1")
    assert [(i["part_number"], i["instance_name"]) for i in doc["instances"]] == [
        ("Bar", "Bar_1")
    ]


def test_the_instance_shapes_match_only_ascii_digits_at_the_very_end():
    assert fa.DOT_SHAPE.match("Bar.1")
    assert not fa.DOT_SHAPE.match("Bar.1\n")
    assert not fa.COLON_SHAPE.match("Bar:\u0661")


def test_a_record_inside_a_connector_record_is_skipped_as_in_the_port():
    record = (
        b"\xb5\x13\x27\x79" + struct.pack("<I", 7) + b"\x80"
        + struct.pack("<15d", 0, 0, 0, 1, *[0] * 11)
    )
    assert len(fa.parse_129b_transform_records(record)) == 1
    connector = b"\xb5\x13\x0e\x49" + bytes(4) + b"\x80" + bytes(56)
    assert fa.parse_129b_transform_records(connector + record + bytes(16), skip_connectors=True) == []
    # a whole connector record before it changes nothing
    assert len(fa.parse_129b_transform_records(connector + bytes(16) + record, skip_connectors=True)) == 1
    # the byte map reads the overlapped record, as ``claim_transform_records`` does
    assert len(fa.parse_129b_transform_records(connector + record + bytes(16))) == 1


def test_a_name_holding_a_newline_keeps_its_colon_form():
    assert fa.COLON_SHAPE.match("Ba\nr:1")
    assert fa.DOT_SHAPE.match("Ba\nr.2")
    doc = _product(b"Bar", b"_DescriptionInst", b"Ba\nr:1", b"_InstanceName", b"Bar_1")
    assert [i["instance_name"] for i in doc["instances"]] == ["Ba\nr:1"]


def test_the_undecodable_warning_counts_records_as_the_decoder_does():
    def record(object_id):
        return (
            b"\xb5\x13\x27\x79" + struct.pack("<I", object_id) + b"\x80"
            + struct.pack("<15d", 1, 2, 3, 1, *[0] * 11)
        )

    connector = b"\xb5\x13\x0e\x49" + bytes(4) + b"\x80" + bytes(56)
    items = (b"_DescriptionInst", b"_InstanceName", b"_x", b"Bar", b"_DescriptionInst",
             b"Bar:1", b"_InstanceName", b"Bar_1", b"_Position")
    doc = fa.read_product_structure(
        b"V5_CFV2\x00" + bytes(40) + _pool(*items) + bytes(16)
        + record(7) + record(8) + record(9) + connector + record(10) + bytes(16)
    )
    details = [w["detail"] for w in doc["warnings"] if w["class"] == "undecodable-placement"]
    assert details and "(3 records for 1 instances)" in details[0]


def test_a_record_with_no_instance_raises_no_undecodable_warning():
    record = (
        b"\xb5\x13\x27\x79" + struct.pack("<I", 7) + b"\x80"
        + struct.pack("<15d", 1, 2, 3, 1, *[0] * 11)
    )
    # identity rotation and zero translation in the run-length form
    position = fa.POSITION_EXPLICIT_HEADER + b"\x8d\x81" + bytes.fromhex("e7e8e8e8e7e8e8e8e7e8e8e8")
    data = b"V5_CFV2\x00" + bytes(40) + _pool(b"_DescriptionInst", b"_InstanceName", b"_x", b"_Position") + bytes(16) + record + position + bytes(16)
    assert fa.parse_position_matrix_records(data)
    assert fa.read_product_structure(data)["warnings"] == []
