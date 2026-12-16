"""The change-request evaluation set and its judge (N-534, #896).

Corpus-free: the committed set is valid, the YAML subset reader is strict,
and the judge, run on a real ``catpart-diff`` document of synthetic bytes,
passes exactly the outputs that make the requested change and nothing
else.  The source-file preconditions need the corpus, so they are a CLI
mode (``change_eval.py --check --corpus-root ROOT``), not a test here.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import struct
import sys
from pathlib import Path

import pytest

from catpart.diff import diff_versions

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "change_eval", ROOT / "scripts" / "agents" / "change_eval.py"
)
assert _spec and _spec.loader
ce = importlib.util.module_from_spec(_spec)
sys.modules["change_eval"] = ce
_spec.loader.exec_module(ce)


def _feature(name: str) -> bytes:
    raw = name.encode()
    return b"\x00\x00" + bytes([len(raw) + 1]) + raw + b"\x00" * 6


def _parameter(name: str, value: float) -> bytes:
    raw = name.encode()
    return (
        b"\x00\xfe" + bytes([len(raw) + 1]) + raw
        + b"\x80\x01\x00\x07\x00\xe6" + struct.pack("<d", value) + b"\x00" * 6
    )


def _doc(*chunks: bytes) -> bytes:
    return b"\x00" * 16 + b"".join(chunks)


SOURCE = _doc(_feature("Pad"), _parameter("Prism_EndLimit_Length", 20.0), _parameter("viewAngle", 13.5))
SOURCE_SHA = hashlib.sha256(SOURCE).hexdigest()
PAD_REQUEST = {
    "id": "cr-99",
    "kind": "parameter",
    "source": SOURCE_SHA[:12],
    "source_kind": "part",
    "request": "Make the pad 35 mm long instead of 20 mm.",
    "expect": {"parameters": {"changed": [{"name": "Prism_EndLimit_Length", "old": 20.0, "new": 35.0}]}},
}


def _judge(request: dict, candidate: bytes, source: bytes = SOURCE) -> list[str]:
    diff = diff_versions(source, candidate, mesh=False).to_dict()
    return ce.judge(request, diff, source_sha256=SOURCE_SHA, noise_parameters=["viewAngle"])


# --- the committed set ------------------------------------------------------


def test_committed_set_is_valid() -> None:
    text = ce.REQUESTS.read_text(encoding="utf-8")
    document = ce.load_yaml(text)
    assert ce.check_set(document, text=text) == []
    assert len(document["requests"]) == 30
    assert ce.main(["--check"]) == 0


def test_every_source_is_a_dev_row_of_the_manifest() -> None:
    manifest = ce.manifest_rows()
    for req in ce.load_set()["requests"]:
        row = manifest[req["source"]]
        assert row["split"] == "dev", req["id"]
        assert row["kind"] == req["source_kind"], req["id"]


def test_check_set_rejects_a_bad_set() -> None:
    document = ce.load_set()
    manifest = ce.manifest_rows()
    bad = copy.deepcopy(document)
    bad["requests"][0]["allow_extra"] = ["parameters.changed"]
    bad["requests"][1]["id"] = "cr-07"
    bad["requests"][2]["source_kind"] = "product"
    held_out = dict(manifest[bad["requests"][3]["source"]], split="heldout-v2")
    rows = {**manifest, bad["requests"][3]["source"]: held_out}
    errors = ce.check_set(bad, manifest=rows)
    assert any("cr-01: an unexpected parameter change always fails" in e for e in errors)
    assert any("ids must be" in e for e in errors)
    assert any("cr-03: source kind is part" in e for e in errors)
    assert any("cr-04" in e and "not a Dev file" in e for e in errors)
    bad = copy.deepcopy(document)
    bad["requests"][0]["expect"]["parameters"]["changed"][0]["typo"] = 1
    assert ce.check_set(bad)[0].startswith("schema:")


def test_check_set_rejects_a_non_canonical_file() -> None:
    text = ce.REQUESTS.read_text(encoding="utf-8")
    loose = text.replace("old: 20.0", "old:   20.0", 1)
    errors = ce.check_set(ce.load_yaml(loose), text=loose)
    assert any("canonical" in e for e in errors)


# --- the YAML subset --------------------------------------------------------


def test_yaml_subset_round_trip() -> None:
    value = {"a": "x", "b": [1, 2.5, "é"], "c": [{"d": True, "e": None}, {"f": []}], "g": {"h": -3e-07}}
    text = ce.dump_yaml(value)
    assert ce.load_yaml(text) == value
    assert ce.dump_yaml(ce.load_yaml(text)) == text


@pytest.mark.parametrize(
    "text",
    [
        "a: plain string\n",
        "a:\n\tb: 1\n",
        "a: 1\na: 2\n",
        "a: 1\n  b: 2\n",
        "a:\n",
        "- 1\nb: 2\n",
        "a: [1, 2\n",
    ],
)
def test_yaml_subset_is_strict(text: str) -> None:
    with pytest.raises(ce.YamlError):
        ce.load_yaml(text)


# --- judging real catpart-diff documents -----------------------------------


def test_the_requested_change_passes() -> None:
    candidate = _doc(_feature("Pad"), _parameter("Prism_EndLimit_Length", 35.0), _parameter("viewAngle", 14.0))
    assert _judge(PAD_REQUEST, candidate) == []


def test_a_wrong_value_fails() -> None:
    candidate = _doc(_feature("Pad"), _parameter("Prism_EndLimit_Length", 30.0), _parameter("viewAngle", 13.5))
    failures = _judge(PAD_REQUEST, candidate)
    assert any(f.startswith("parameters.changed: missing") for f in failures)


def test_an_unrequested_change_fails_unless_allowed() -> None:
    candidate = _doc(
        _feature("Pad"), _feature("EdgeFillet"),
        _parameter("Prism_EndLimit_Length", 35.0), _parameter("viewAngle", 13.5),
    )
    assert _judge(PAD_REQUEST, candidate) == ["features.added: unexpected 'EdgeFillet'"]
    allowed = dict(PAD_REQUEST, allow_extra=["features.added"])
    assert _judge(allowed, candidate) == []


def test_a_feature_type_expectation_matches_the_new_feature() -> None:
    request = {
        **PAD_REQUEST,
        "kind": "feature_add",
        "expect": {"features": {"added": [{"type": "EdgeFillet"}]}},
        "allow_extra": ["parameters.added"],
    }
    candidate = _doc(
        _feature("Pad"), _parameter("Prism_EndLimit_Length", 20.0),
        _feature("EdgeFillet"), _parameter("EdgeFillet_Radius", 2.0), _parameter("viewAngle", 13.5),
    )
    assert _judge(request, candidate) == []
    assert _judge(request, SOURCE + _feature("Chamfer")) == [
        'features.added: missing {"type": "EdgeFillet"}',
        "features.added: unexpected 'Chamfer'",
    ]


def test_an_identical_output_or_a_wrong_source_fails() -> None:
    assert "the output is identical to the source (no change)" in _judge(PAD_REQUEST, SOURCE)
    other = _doc(_feature("Pad"), _parameter("Prism_EndLimit_Length", 20.0))
    candidate = _doc(_feature("Pad"), _parameter("Prism_EndLimit_Length", 35.0))
    failures = _judge(PAD_REQUEST, candidate, source=other)
    assert "side A of the diff is not the request's source file" in failures


def test_numbers_match_within_the_tolerance() -> None:
    assert ce._field_ok(20.000000000209, 20.0)
    assert not ce._field_ok(20.001, 20.0)
    assert ce._field_ok([50.0, 1e-9, 0.0], [50.0, 0.0, 0.0])
    assert not ce._field_ok(True, 1.0)


def test_expected_entries_need_distinct_matches() -> None:
    actual = [{"name": "Hole"}]
    used, missing = ce._match(actual, [{"name": "Hole"}, {"name": "Hole"}])
    assert used == [0] and missing == [{"name": "Hole"}]


def test_judge_never_opens_a_non_dev_source(monkeypatch, tmp_path) -> None:
    request = ce.load_set()["requests"][0]
    rows = ce.manifest_rows()
    held_out = dict(rows[request["source"]], split="heldout-v2", local_path="missing/source.CATPart")
    monkeypatch.setattr(ce, "manifest_rows", lambda: {**rows, request["source"]: held_out})
    opened = []
    monkeypatch.setattr(ce, "run_diff", lambda *paths: opened.append(paths))
    candidate = tmp_path / "out.CATPart"
    candidate.write_bytes(SOURCE)
    code = ce.main(["--judge", request["id"], "--candidate", str(candidate), "--corpus-root", str(tmp_path)])
    assert code == 2 and opened == []
