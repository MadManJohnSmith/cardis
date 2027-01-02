"""``inspect`` reports a record's ``index`` field as stored, so a damaged 0
must still satisfy the published v1 schema."""

from __future__ import annotations

from catpart import cli
from catpart.schema import load_schema
from catpart.schema.validate import validate
from fixtures_gen import build_fixture


def test_inspect_of_a_zeroed_record_index_satisfies_v1() -> None:
    data = bytearray(build_fixture("part"))
    first = cli.build_inspect_report_from_bytes(bytes(data), file_size=len(data))[
        "containers"
    ][0]
    name_at = data.index(
        first["name"].encode() + b"\0" + first["parent_name"].encode() + b"\0"
    )
    data[name_at - 40 + 12 : name_at - 40 + 16] = bytes(4)
    report = cli.build_inspect_report_from_bytes(bytes(data), file_size=len(data))
    assert report["containers"][0]["index"] == 0
    validate(report, load_schema("v1"))
