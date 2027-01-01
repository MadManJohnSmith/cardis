"""The reported, NON-GATING round-trip rate (#891, N-522).

Pinned contracts:

- one file is identical, differs or refused, with the writer's structure and
  error class; an unexpected exception is classed, never raised; nothing is
  written on disk;
- the runner reports a record per manifest row (products too) and
  ``roundtrip_identical`` per split, and the report validates;
- it never gates: a second run whose round-trip rate rises, falls or cannot
  be measured gets the scalars, ``accepted`` and ``no_regret`` of the control,
  and the history row carries no such key.

Corpus-free: synthetic fixtures only.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from catpart import rewrite, trailer
from catpart.fitness.roundtrip import measure_file, split_block, unavailable
from catpart.fitness.runner import run_fitness
from catpart.schema import load_schema
from catpart.schema.validate import validate
from test_fitness_runner import manifest_row, write_manifest, write_mini_corpus
from test_rewrite import build_document

REPORT_SCHEMA = load_schema("fitness-report-v0")

IDENTICAL = {"status": "identical", "structure": None, "error_class": None, "error": None}
REFUSED = {
    "status": "refused",
    "structure": rewrite.STRUCT_TAIL,
    "error_class": rewrite.ERROR_UNCOVERED,
    "error": "7 bytes in 1 gaps; first [64, 71)",
}


def run(root: Path) -> tuple[dict, dict]:
    row = run_fitness(root / "manifests" / "corpus-manifest.csv", include_exact_step=False)
    report = json.loads((root / "fitness" / row["report"]).read_text(encoding="utf-8"))
    return row, report


# --- one file -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "status", "structure", "error_class"),
    [
        (build_document(), "identical", None, None),
        (build_document(drop=("Indexe",)), "refused", "tail-catalog", "uncovered-bytes"),
        (
            build_document(drop=("Cont_0_1ae0_6991af79_dba",)),
            "refused",
            "geometry-stream",
            "uncovered-bytes",
        ),
        (b"<html>" + bytes(90), "refused", "header", "not-a-catia-container"),
        (b"", "refused", "header", "not-a-catia-container"),
    ],
    ids=["identical", "tail-catalog", "geometry-stream", "not-catia", "empty"],
)
def test_measure_file(tmp_path: Path, data, status, structure, error_class) -> None:
    path = tmp_path / "doc.CATPart"
    path.write_bytes(data)
    record = measure_file(path)
    assert (record["status"], record["structure"], record["error_class"]) == (
        status,
        structure,
        error_class,
    )
    assert (record["error"] is None) == (status == "identical")
    # The input is untouched and no output is left beside it.
    assert path.read_bytes() == data
    assert list(tmp_path.iterdir()) == [path]


def test_other_bytes_are_differs_with_the_structure(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "doc.CATPart"
    path.write_bytes(build_document())
    monkeypatch.setattr(
        rewrite, "serialise_trailer", lambda _info: bytes(trailer.TRAILER_SIZE)
    )
    record = measure_file(path)
    assert record["status"] == "differs"
    assert record["structure"] == "trailer-registration"
    assert record["error_class"] == "round-trip-mismatch"


def test_failures_outside_the_contract_are_classed(tmp_path: Path, monkeypatch) -> None:
    missing = measure_file(tmp_path / "missing.CATPart")
    assert (missing["status"], missing["error_class"]) == ("refused", "io-error")

    def broken(_data):
        raise IndexError("boom")

    path = tmp_path / "doc.CATPart"
    path.write_bytes(build_document())
    monkeypatch.setattr(rewrite, "plan_rewrite", broken)
    assert measure_file(path) == {
        "status": "refused",
        "structure": None,
        "error_class": "rewrite-crash",
        "error": "IndexError: boom",
    }


# --- the split aggregate ----------------------------------------------------------


def test_split_block_counts_and_classes() -> None:
    crash = {**REFUSED, "structure": None, "error_class": "rewrite-crash"}
    differs = {
        **REFUSED,
        "status": "differs",
        "structure": rewrite.STRUCT_TABLE,
        "error_class": rewrite.ERROR_MISMATCH,
    }
    records = [IDENTICAL, IDENTICAL, REFUSED, REFUSED, crash, differs, unavailable("gone")]
    assert split_block([*records, IDENTICAL]) == {
        "files": 8,
        "roundtrip_identical": 3,
        "differs": 1,
        "refused": 3,
        "unavailable": 1,
        "rate": 3 / 8,
        "failures_by_structure": {"container-table": 1, "tail-catalog": 2, "unclassified": 1},
        "error_classes": {"rewrite-crash": 1, "round-trip-mismatch": 1, "uncovered-bytes": 2},
    }
    assert split_block([])["rate"] is None


# --- the runner: reported on every row, never gated -----------------------------------


def test_runner_reports_the_rate_of_both_kinds(tmp_path: Path) -> None:
    # The manifest wants unique digests: the product differs in a carried byte.
    product = bytearray(build_document())
    product[40] = 0x01
    files = {
        "same": ("dev", "part", build_document()),
        "same-product": ("dev", "product", bytes(product)),
        "gap": ("dev", "part", build_document(drop=("Indexe",))),
        "absent": ("dev", "part", None),
        "ho": ("held-out", "part", build_document(drop=("GesToler",))),
    }
    rows = []
    for name, (split, kind, data) in files.items():
        entry = manifest_row(name, split, data if data is not None else b"absent", kind)
        rows.append(entry)
        if data is not None:
            path = tmp_path / entry["local_path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    write_manifest(tmp_path, rows)
    row, report = run(tmp_path)

    validate(report, REPORT_SCHEMA)
    assert report["splits"]["dev"]["roundtrip"] == {
        "files": 4,
        "roundtrip_identical": 2,
        "differs": 0,
        "refused": 1,
        "unavailable": 1,
        "rate": 0.5,
        "failures_by_structure": {"tail-catalog": 1},
        "error_classes": {"uncovered-bytes": 1},
    }
    assert report["splits"]["held-out"]["roundtrip"]["roundtrip_identical"] == 0
    assert [record["roundtrip"]["status"] for record in report["files"]] == [
        "identical",
        "identical",
        "refused",
        "unavailable",
        "refused",
    ]
    assert "roundtrip" not in json.dumps(row)

    # A report emitted before the field still validates.
    old = copy.deepcopy(report)
    for block in old["splits"].values():
        del block["roundtrip"]
    for record in old["files"]:
        del record["roundtrip"]
    validate(old, REPORT_SCHEMA)


@pytest.mark.parametrize("l1_rises", [False, True], ids=["flat", "l1-rises"])
@pytest.mark.parametrize(
    ("first", "second"),
    [(REFUSED, IDENTICAL), (IDENTICAL, REFUSED), (IDENTICAL, None)],
    ids=["rises", "falls", "missing"],
)
def test_roundtrip_never_gates(
    tmp_path: Path, build_catpart, monkeypatch, first, second, l1_rises
) -> None:
    # Two runs over the same manifest; between them only the round-trip rate
    # moves (and, with ``l1_rises``, one Dev file appears on disk). The
    # verdict must be the control's, where the rate stays put.
    def two_runs(root: Path, before: dict, after: dict | None) -> tuple[dict, dict]:
        write_mini_corpus(root, build_catpart)
        dev_path = root / "corpus" / "fixture" / "parts" / "dev-a.CATPart"
        data = dev_path.read_bytes()
        if l1_rises:
            dev_path.unlink()
        fake(before)
        run(root)
        dev_path.write_bytes(data)
        fake(after)
        return run(root)

    def fake(record: dict | None) -> None:
        outcome = record if record is not None else unavailable("not measured")
        monkeypatch.setattr(
            "catpart.fitness.runner.measure_roundtrip_buffer", lambda _data: dict(outcome)
        )

    row, report = two_runs(tmp_path / "variant", first, second)
    control_row, _ = two_runs(tmp_path / "control", first, first)

    for key in ("accepted", "no_regret", "scalars", "adjusted"):
        assert row[key] == control_row[key]
    # The control is a real verdict: a flat run is rejected, an L1 rise accepted.
    assert row["accepted"] is l1_rises
    assert "roundtrip" not in json.dumps(row)
    validate(report, REPORT_SCHEMA)
    head = {key: value for key, value in report.items() if key not in ("splits", "files", "manifest_path")}
    assert "roundtrip" not in json.dumps(head)
    block = report["splits"]["dev"]["roundtrip"]
    assert block["roundtrip_identical"] == (block["files"] if second is IDENTICAL else 0)
