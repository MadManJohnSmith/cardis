"""Each ``--json`` output against its published schema."""

from __future__ import annotations

import json

import pytest

from catpart import cli, edit
from catpart.describe.cli import main as describe_main
from catpart.diff.__main__ import main as diff_main
from catpart.schema import load_schema
from catpart.schema.validate import validate
from fixtures_gen import build_fixture
from test_edit import _part as build_typed_part
from test_rewrite import build_document


def _strict(text: str):
    def refuse(constant):
        raise ValueError(f"not JSON: {constant}")

    return json.loads(text, parse_constant=refuse)


def _check(text: str, name: str):
    document = _strict(text)
    validate(document, load_schema(name))
    return document


@pytest.fixture
def part(tmp_path):
    path = tmp_path / "part.CATPart"
    path.write_bytes(build_fixture("part", variant="geometry"))
    return path


def test_properties(part, capsys):
    assert cli.main_properties([str(part)]) == 0
    _check(capsys.readouterr().out, "properties-v1")


def test_byte_map(part, capsys):
    assert describe_main([str(part), "--byte-map", "--json"]) == 0
    document = _check(capsys.readouterr().out, "byte-map-v0")
    assert document["spans"]


def test_diff_sections_and_attribution(part, tmp_path, capsys):
    other = tmp_path / "other.CATPart"
    other.write_bytes(build_fixture("part"))
    for b in (part, other):
        assert diff_main([str(part), str(b), "--json", "--sections", "--byte-attribution"]) == 0
        document = _strict(capsys.readouterr().out)
        validate(document["version_diff"], load_schema("version-diff-v1"))
        validate(document["sections"], load_schema("diff-sections-v0"))
        validate(document["byte_attribution"], load_schema("byte-attribution-v0"))


def test_rewrite(tmp_path, capsys):
    source = tmp_path / "doc.CATPart"
    source.write_bytes(build_document())
    assert cli.main_rewrite([str(source), "-o", str(tmp_path / "copy.CATPart")]) == 0
    _check(capsys.readouterr().out, "rewrite-summary-v0")


def test_edit_slot_list_and_summary(tmp_path, capsys):
    source = tmp_path / "typed.CATPart"
    source.write_bytes(build_typed_part())
    assert edit.main([str(source)]) == 0
    (slot,) = _check(capsys.readouterr().out, "edit-slots-v1")["slots"]
    out = str(tmp_path / "edited.CATPart")
    assert edit.main([str(source), "--set", f"{slot['slot_id']}=8", "-o", out]) == 0
    _check(capsys.readouterr().out, "edit-summary-v1")


def test_error_lines(tmp_path, capsys):
    bad = tmp_path / "bad.CATPart"
    bad.write_bytes(b"x" * 64)
    for run in (
        lambda: cli.main_properties([str(bad)]),
        lambda: cli.main_rewrite([str(bad), "-o", str(tmp_path / "out")]),
        lambda: edit.main([str(bad)]),
        lambda: describe_main([str(tmp_path / "absent"), "--byte-map", "--json"]),
    ):
        assert run() == 1
        _check(capsys.readouterr().err.splitlines()[-1], "error-line-v1")
