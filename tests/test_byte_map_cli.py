"""CLI wiring for the semantic byte map and diff attribution (dyn-69).

Pins the two contracts of the new opt-in flags:

- default output of ``python -m catpart.diff`` and ``catpart-describe`` is
  unchanged (byte-for-byte the pre-existing text/JSON), so the
  ``version-diff-v1`` and ``describe-v1`` consumers keep working;
- ``--byte-attribution`` / ``--byte-map`` add the dyn-65 documents with
  their exact accounting invariants intact (every byte accounted for,
  ``attributed + unexplained == changed``), in both text and JSON modes,
  and fail with the documented exit codes (1 for file errors, 2 for usage).
"""

from __future__ import annotations

import json
import struct

import pytest

from catpart.describe import describe, to_prompt
from catpart.describe.cli import main as describe_main
from catpart.diff.__main__ import main as diff_main
from catpart.diff.version_diff import diff_versions, summarize
from fixtures_gen import build_catpart, build_fixture


def _framed(name: str) -> bytes:
    raw = name.encode("ascii")
    return bytes((len(raw) + 1,)) + raw


def _parameter_part(value: float) -> bytes:
    return build_catpart(
        payload=b"\xfe" + _framed("Length") + b"\xe6" + struct.pack("<d", value)
    )


@pytest.fixture(name="pair")
def pair_fixture(tmp_path):
    a = tmp_path / "a.CATPart"
    b = tmp_path / "b.CATPart"
    a.write_bytes(_parameter_part(12.5))
    b.write_bytes(_parameter_part(13.5))
    return a, b


# ---------------------------------------------------------------------------
# default backward compatibility


def test_diff_default_output_is_unchanged(pair, capsys):
    a, b = pair
    raw_a, raw_b = a.read_bytes(), b.read_bytes()
    expected = diff_versions(raw_a, raw_b)

    assert diff_main([str(a), str(b)]) == 0
    assert capsys.readouterr().out.strip() == summarize(expected)

    assert diff_main([str(a), str(b), "--json"]) == 0
    document = json.loads(capsys.readouterr().out)
    assert document == expected.to_dict()
    assert "byte_attribution" not in document


def test_describe_default_output_is_unchanged(tmp_path, capsys):
    path = tmp_path / "doc.CATPart"
    path.write_bytes(build_fixture("part", seed=1))

    expected = describe(path, mesh=False)
    assert describe_main([str(path), "--no-mesh"]) == 0
    assert capsys.readouterr().out == to_prompt(expected, max_tokens=1024)

    assert describe_main([str(path), "--no-mesh", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == expected.to_dict()


# ---------------------------------------------------------------------------
# diff --byte-attribution


def test_byte_attribution_text(pair, capsys):
    a, b = pair
    assert diff_main([str(a), str(b), "--byte-attribution"]) == 0
    out = capsys.readouterr().out
    assert "Version diff of" in out
    assert "byte attribution:" in out
    assert "changed bytes attributed" in out
    assert "unexplained" in out
    assert "layers:" in out
    assert "containers:" in out
    assert "regions:" in out


def test_byte_attribution_json_is_deterministic_and_exact(pair, capsys):
    a, b = pair
    assert diff_main([str(a), str(b), "--byte-attribution", "--json"]) == 0
    first = capsys.readouterr().out
    assert diff_main([str(a), str(b), "--byte-attribution", "--json"]) == 0
    second = capsys.readouterr().out
    assert first == second

    document = json.loads(first)
    assert set(document) == {"version_diff", "byte_attribution"}
    assert (
        document["version_diff"]
        == diff_versions(a.read_bytes(), b.read_bytes()).to_dict()
    )
    attribution = document["byte_attribution"]
    for key in (
        "changed_bytes",
        "attributed_bytes",
        "unexplained_bytes",
        "explained_fraction",
        "by_layer",
        "by_container",
        "by_confidence",
        "regions",
    ):
        assert key in attribution
    assert (
        attribution["attributed_bytes"] + attribution["unexplained_bytes"]
        == attribution["changed_bytes"]
    )
    assert sum(attribution["by_layer"].values()) == attribution["attributed_bytes"]
    assert sum(attribution["by_container"].values()) == attribution["attributed_bytes"]
    assert sum(attribution["by_confidence"].values()) == attribution["attributed_bytes"]
    if attribution["changed_bytes"]:
        assert attribution["explained_fraction"] == pytest.approx(
            attribution["attributed_bytes"] / attribution["changed_bytes"]
        )


def test_byte_attribution_identical_documents(tmp_path, capsys):
    path = tmp_path / "same.CATPart"
    path.write_bytes(build_fixture("part", seed=2, variant="geometry"))
    assert diff_main([str(path), str(path), "--byte-attribution", "--json"]) == 0
    attribution = json.loads(capsys.readouterr().out)["byte_attribution"]
    assert attribution["identical"] is True
    assert attribution["changed_bytes"] == 0
    assert attribution["attributed_bytes"] == 0
    assert attribution["unexplained_bytes"] == 0
    assert attribution["regions"] == []


# ---------------------------------------------------------------------------
# describe --byte-map


def test_byte_map_text(tmp_path, capsys):
    path = tmp_path / "doc.CATPart"
    path.write_bytes(build_fixture("part", seed=3, variant="geometry"))
    assert describe_main([str(path), "--byte-map"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("byte map:")
    assert "mapped (" in out
    assert "unmapped" in out
    assert "layers:" in out
    assert "storage blocks:" in out


def test_byte_map_text_respects_max_tokens(tmp_path, capsys):
    path = tmp_path / "doc.CATPart"
    path.write_bytes(build_fixture("part", seed=1))
    assert describe_main([str(path), "--byte-map", "--max-tokens", "8"]) == 0
    out = capsys.readouterr().out
    assert len(out) <= 8 * 4
    assert "[truncated]" in out


def test_byte_map_json_invariants(tmp_path, capsys):
    path = tmp_path / "doc.CATPart"
    data = build_fixture("part", seed=3, variant="geometry")
    path.write_bytes(data)
    assert describe_main([str(path), "--byte-map", "--json"]) == 0
    first = capsys.readouterr().out
    assert describe_main([str(path), "--byte-map", "--json"]) == 0
    assert capsys.readouterr().out == first

    document = json.loads(first)
    for key in (
        "total_bytes",
        "mapped_bytes",
        "unmapped_bytes",
        "coverage_fraction",
        "summary",
        "spans",
    ):
        assert key in document
    assert document["total_bytes"] == len(data)
    assert document["mapped_bytes"] + document["unmapped_bytes"] == len(data)
    assert 0.0 <= document["coverage_fraction"] <= 1.0
    assert (
        document["coverage_fraction"]
        == document["summary"]["coverage"]
        == document["mapped_bytes"] / len(data)
    )
    assert sum(document["summary"]["by_layer"].values()) == len(data)
    assert document["summary"]["unmapped_bytes"] == document["unmapped_bytes"]

    position = 0
    for span in document["spans"]:
        assert span["start"] == position
        assert span["end"] > span["start"]
        for key in (
            "semantic_layer",
            "kind",
            "dictionary_id",
            "confidence",
            "children",
        ):
            assert key in span
        for child in span["children"]:
            assert span["start"] <= child["start"] < child["end"] <= span["end"]
        position = span["end"]
    assert position == len(data)


def test_byte_map_json_on_empty_file(tmp_path, capsys):
    path = tmp_path / "empty.CATPart"
    path.write_bytes(b"")
    assert describe_main([str(path), "--byte-map", "--json"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    error = json.loads(captured.err)
    assert error["error_class"] == "truncated-header"
    assert error["detail"]


# ---------------------------------------------------------------------------
# errors and usage


def test_diff_missing_file_exits_1(tmp_path, capsys):
    missing = tmp_path / "nope"
    assert diff_main([str(missing), str(missing)]) == 1
    assert "catpart-diff: error:" in capsys.readouterr().err


def test_diff_missing_file_with_byte_attribution_exits_1(tmp_path, capsys):
    missing = tmp_path / "nope"
    assert diff_main([str(missing), str(missing), "--byte-attribution"]) == 1
    assert "catpart-diff: error:" in capsys.readouterr().err


def test_describe_byte_map_unreadable_file_exits_1(tmp_path, capsys):
    assert describe_main([str(tmp_path), "--byte-map"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("catpart-describe: error:")
    assert str(tmp_path) in captured.err


def test_describe_byte_map_missing_file_exits_1(tmp_path, capsys):
    missing = tmp_path / "nope.CATPart"
    assert describe_main([str(missing), "--byte-map", "--json"]) == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error_class"] == "unreadable-file"


def test_diff_invalid_args_exit_2(pair):
    a, b = pair
    with pytest.raises(SystemExit) as caught:
        diff_main([str(a)])
    assert caught.value.code == 2
    with pytest.raises(SystemExit) as caught:
        diff_main([str(a), str(b), "--not-a-flag"])
    assert caught.value.code == 2


def test_describe_invalid_args_exit_2(tmp_path):
    path = tmp_path / "doc.CATPart"
    path.write_bytes(build_fixture("part", seed=1))
    with pytest.raises(SystemExit) as caught:
        describe_main([str(path), "--max-tokens", "0"])
    assert caught.value.code == 2
    with pytest.raises(SystemExit) as caught:
        describe_main([str(path), "--not-a-flag"])
    assert caught.value.code == 2
