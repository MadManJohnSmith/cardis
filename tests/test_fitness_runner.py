"""Seam 2 (Spec A #8, ticket #14): the ``catpart-fitness`` report/history JSON.

Tests assert only on the runner's external contract, mirroring how the
real corpus run is consumed: the history row JSON, the report JSON it
references, and the append-only ``fitness/history.jsonl`` file. The
schema files ``fitness-report-v0.json`` and ``fitness-history-row-v0.json``
are the authority for "valid", exactly as ``v0.json`` is for
``catpart-inspect`` output.

Every test builds a tiny fixture manifest plus a synthetic mini-corpus
under ``tmp_path`` (the real corpus is gitignored and absent in CI, and
the A2 fixture generator is a later ticket). Files use the
``conftest.build_catpart`` shapes; the manifest mirrors the real
``manifests/corpus-manifest.csv`` column layout with the fixture files'
real SHA-256 digests.
"""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import io
import json
from pathlib import Path

import pytest

import catpart.fitness.runner as runner_mod
from catpart.fitness import LevelScore, SplitScore, evaluate_no_regret
from catpart.fitness.history import CoverageScore
from catpart.fitness.runner import _score_export
from catpart.schema import load_schema
from catpart.schema.validate import ValidationError, validate

MANIFEST_COLUMNS = (
    "sha256",
    "kind",
    "size_bytes",
    "split",
    "reported_version",
    "detected_version",
    "repo",
    "path",
    "local_path",
    "source_url",
    "copies",
    "magic_ok",
)


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_row(name: str, split: str, data: bytes, kind: str = "part") -> dict[str, str]:
    """One manifest row in the real corpus-manifest.csv column layout."""
    return {
        "sha256": sha256_of(data),
        "kind": kind,
        "size_bytes": str(len(data)),
        "split": split,
        "reported_version": "",
        "detected_version": "unknown",
        "repo": "fixture/repo",
        "path": f"parts/{name}.CATPart",
        "local_path": f"corpus/fixture/parts/{name}.CATPart",
        "source_url": f"https://example.invalid/fixture/{name}",
        "copies": "1",
        "magic_ok": "yes",
    }


def write_manifest(root: Path, rows: list[dict[str, str]]) -> Path:
    """Write ``rows`` as the repo-layout manifest ``<root>/manifests/corpus-manifest.csv``.

    The two-level layout matters: the runner derives the repository root
    (and with it the default fitness directory and corpus root) from the
    manifest's ``manifests/`` parent, exactly as it does for the real
    manifest.
    """
    manifest_dir = root / "manifests"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / "corpus-manifest.csv"
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(MANIFEST_COLUMNS))
    writer.writeheader()
    writer.writerows(rows)
    manifest_path.write_text(buffer.getvalue(), encoding="utf-8")
    return manifest_path


def digest_of_manifest(manifest_path: Path) -> str:
    return hashlib.sha256(manifest_path.read_bytes()).hexdigest()


def history_lines(root: Path) -> list[dict]:
    """Parsed rows of ``<root>/fitness/history.jsonl``."""
    text = (root / "fitness" / "history.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def run_fitness_cli(tmp_path: Path, capsys, argv: list[str] | None = None) -> tuple[int, str, str]:
    """Invoke the ``catpart-fitness`` entry point in-process against the fixture repo."""
    from catpart.cli import main_fitness

    args = argv if argv is not None else ["--manifest", str(tmp_path / "manifests" / "corpus-manifest.csv")]
    code = main_fitness(list(args))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def main_fitness_quiet(capsys) -> tuple[int, str, str]:
    """Invoke ``catpart-fitness`` with no arguments (default paths)."""
    from catpart.cli import main_fitness

    code = main_fitness([])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def clean_bytes(build_catpart, **kwargs) -> bytes:
    """Bytes of a fixture file that parses clean under the v1 invariants.

    The v1 invariants (``catpart.fitness.invariants``) need the header
    dword below the file size, the V5_CFV2 magic, and - when the file
    ends with CB__END\\0, as the fixture does - the law-H1 chain and the
    trailer constants; the conftest fixture builds all of that
    structurally genuine. The conftest default dword (0x10000) exceeds
    these ~2 KB fixtures, so clean fixtures use a corpus-plausible 1024.
    """
    kwargs.setdefault("header_dword", 1024)
    return build_catpart(**kwargs)


# --- slice 1: first run writes the report and exactly one baseline row -----


_REAL_CLASSIFY_BUFFER = runner_mod._classify_buffer


def parser_now_reads(monkeypatch, path: Path, as_bytes: bytes) -> None:
    """Simulate a parser change: from now on ``path``'s bytes parse like ``as_bytes``.

    The file itself is left alone, because the runner does not score a
    file whose sha256 differs from its manifest row.
    """
    previous = runner_mod._classify_buffer
    target = path.read_bytes()

    def classify(data, *, file_size=None):
        if bytes(data) == target:
            return _REAL_CLASSIFY_BUFFER(as_bytes, file_size=len(as_bytes))
        return previous(data, file_size=file_size)

    monkeypatch.setattr(runner_mod, "_classify_buffer", classify)


def test_first_run_writes_report_and_single_baseline_row(
    tmp_path: Path, build_catpart, capsys
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)

    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err

    row = json.loads(out)
    validate(row, load_schema("fitness-history-row-v0"))

    lines = (tmp_path / "fitness" / "history.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == row

    report_path = tmp_path / "fitness" / row["report"]
    assert report_path.is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    validate(report, load_schema("fitness-report-v0"))

    assert row["corpus_digest"] == digest_of_manifest(manifest_path)
    assert row["accepted"] is True
    assert row["baseline_run_id"] is None
    assert row["no_regret"] == {
        "dev_rose": None,
        "held_out_fell": None,
        "reason": "baseline: no previous accepted row",
        "l2_dev_rose": None,
        "l2_dev_fell": None,
        "l2_held_out_fell": None,
    }
    assert row["scalars"]["L1"]["dev"] == {"rate": 2 / 3, "clean": 2, "total": 3}
    assert row["scalars"]["L1"]["held-out"] == {"rate": 1.0, "clean": 2, "total": 2}
    # The L2 population is the manifest's kind=part rows (all five here);
    # the fixture files carry no geometry store, so every export fails
    # classified — the honest 0-rate L2 measurement, not a null.
    assert row["scalars"]["L2"] == {
        "dev": {"rate": 0.0, "pass": 0, "total": 3},
        "held-out": {"rate": 0.0, "pass": 0, "total": 2},
    }
    # The L3 construct-coverage scalar needs the repository's committed
    # evidence tree (docs/evidence, ticket #58); this fixture repository
    # carries none, so the slot stays null — the pre-#58 shape.
    assert row["scalars"]["L3"] is None


# --- slices 2-3: classification vocabulary and per-split aggregation ------


def write_mini_corpus(tmp_path: Path, build_catpart) -> tuple[Path, dict[str, bytes]]:
    """The standard fixture corpus: 2 clean dev, 1 refusal dev, 2 clean held-out.

    Returns the manifest path and the file contents by name, so tests can
    rewrite fixture files between runs to simulate a parser change while
    the manifest (and with it the corpus digest) stays fixed.
    """
    files = {
        "dev-a": ("dev", clean_bytes(build_catpart)),
        "dev-b": (
            "dev",
            clean_bytes(
                build_catpart,
                records=(("CATPrtCont", "CATProdCont"),),
                payload=b"\x01\x02\x03\x04" * 8,
            ),
        ),
        "dev-crash": ("dev", b"V5_CFV2\x00"),  # shorter than the 32-byte header
        "ho-a": ("held-out", clean_bytes(build_catpart, payload=b"\xab\xcd\xef\x01" * 8)),
        "ho-b": (
            "held-out",
            # A product-like table: every with-table corpus file names
            # CATPrtCont (part) or CATProdCont/CATMechProdCont (product)
            # - kind law K1 - so a table with neither would not be clean.
            clean_bytes(build_catpart, records=(("CATProdCont", "CATFeatCont"),)),
        ),
    }
    rows = [manifest_row(name, split, data) for name, (split, data) in files.items()]
    for name, (_, data) in files.items():
        target = tmp_path / "corpus" / "fixture" / "parts" / f"{name}.CATPart"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return write_manifest(tmp_path, rows), dict(files)


def test_report_classifies_clean_and_non_container_files(
    tmp_path: Path, build_catpart, capsys
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err

    report = json.loads(
        (tmp_path / "fitness" / json.loads(out)["report"]).read_text(encoding="utf-8")
    )
    by_sha = {record["sha256"]: record for record in report["files"]}
    assert len(by_sha) == 5

    clean = by_sha[sha256_of(clean_bytes(build_catpart))]
    assert clean["classification"] == "clean"
    assert clean["error"] is None
    assert clean["detected_version"] == "V5R21SP0HF0"
    assert clean["container_names"][0] == "CATPrtCont"
    assert clean["kind"] == "part"
    assert clean["path"] == "parts/dev-a.CATPart"
    assert clean["split"] == "dev"

    refused = by_sha[sha256_of(b"V5_CFV2\x00")]
    assert refused["classification"] == "not-catia-container"
    assert refused["error"] == (
        "NotACatiaContainerError: not a CATIA V5 container: "
        "header needs 32 bytes, got 8"
    )
    assert refused["detected_version"] is None
    assert refused["container_names"] is None

    # The L2 seam runs independently of the L1 classification: the clean
    # part's export fails classified (fixtures carry no geometry store).
    assert clean["l2"]["status"] == "fail"
    assert clean["l2"]["error_class"] == "missing-geometry-store"
    assert clean["l2"]["failed_check"] is None
    assert refused["l2"]["error_class"] == "missing-geometry-store"
    # A failure records no summary data, the quality block included.
    assert clean["l2"]["quality"] is None
    assert refused["l2"]["quality"] is None


def test_l2_record_carries_the_exporter_quality_block() -> None:
    """The per-file ``l2`` record persists the export summary's quality
    block (audit improvement 2, docs/evidence/2026-11-29-l2-by-version-
    quality-draft.md); a summary without one records null."""
    summary = {
        "vertex_count": 3,
        "triangle_count": 1,
        "degenerate_triangle_count": 0,
        "mesh": {"manifold": True, "closed": True, "oriented": True,
                 "boundary_edge_count": 0},
        "bounding_box": {"min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 1.0]},
        "warnings": [{"class": "curve-entry-loops-exported-dup-pin",
                      "detail": "5 facet loops referenced a skip slot"}],
        "quality": {"status": "inferred", "declined": {}, "declined_total": 0},
    }
    record = _score_export(summary)
    assert record["status"] == "pass"
    assert record["quality"] == summary["quality"]

    record = _score_export({k: v for k, v in summary.items() if k != "quality"})
    assert record["quality"] is None


def test_row_and_report_carry_the_inspect_schema_version(
    tmp_path: Path, build_catpart, capsys
) -> None:
    # Spec C: "the schema version is part of every output document and
    # every history row". The row's own schema_version names the row
    # format (fitness-history-row-v0); inspect_schema_version names the
    # catpart-inspect contract the run validated against (v1 as of C1).
    write_mini_corpus(tmp_path, build_catpart)
    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err
    row = json.loads(out)
    assert row["inspect_schema_version"] == 1
    report = json.loads(
        (tmp_path / "fitness" / row["report"]).read_text(encoding="utf-8")
    )
    assert report["inspect_schema_version"] == 1


def test_missing_invariant_classification(tmp_path: Path, build_catpart, capsys) -> None:
    # The conftest default header dword (0x10000 = 65536) exceeds the ~2 KB
    # fixture size, violating the one evidenced v0 invariant
    # (header-dword-below-file-size): schema-valid output, but not clean.
    data = build_catpart()
    held_out = clean_bytes(build_catpart, payload=b"\x09\x0a\x0b\x0c" * 8)
    rows = [manifest_row("bad-dword", "dev", data), manifest_row("ho-ok", "held-out", held_out)]
    parts = tmp_path / "corpus" / "fixture" / "parts"
    parts.mkdir(parents=True, exist_ok=True)
    (parts / "bad-dword.CATPart").write_bytes(data)
    (parts / "ho-ok.CATPart").write_bytes(held_out)
    write_manifest(tmp_path, rows)

    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err
    report = json.loads(
        (tmp_path / "fitness" / json.loads(out)["report"]).read_text(encoding="utf-8")
    )
    record = report["files"][0]
    assert record["classification"] == "missing-invariant"
    assert record["error"] == (
        "header-dword-below-file-size: header_dword 65536 is not below file_size "
        f"{len(data)}"
    )
    assert record["container_names"] is not None  # the parse itself succeeded
    assert report["splits"]["dev"]["missing-invariant"] == 1
    assert report["splits"]["dev"]["rate"] == 0.0
    assert report["splits"]["dev"]["l2"] == {
        "parts": 1,
        "pass": 0,
        "fail": 1,
        "unavailable": 0,
        "rate": 0.0,
        "error_classes": {"missing-geometry-store": 1},
        "failed_checks": {},
        "components": {
            "closed": 0,
            "open_shell": 0,
            "degenerate_triangles": 0,
            "vertices_only": 0,
        },
        "coverage": {
            "parts": 0,
            "unmeasured": 0,
            "area_mm2_sum": None,
            "area_density_sum": None,
            "area_density_median": None,
            "used_vertex_fraction_median": None,
        },
    }


def test_schema_invalid_classification(tmp_path: Path, build_catpart, capsys, monkeypatch) -> None:
    # A parser regression that emits a schema-violating report (here:
    # the kind field missing from a v1 report). The committed validator
    # is the authority for this classification, so the fake output is
    # validated exactly like real output.
    write_mini_corpus(tmp_path, build_catpart)

    def broken_inspect(_data, *, file_size=None):
        return {
            "schema_version": 1,
            "magic": "V5_CFV2",
            "header_dword": 1024,
            "header_dword12": 1024,
            "ff8_at_16_24": True,
            "header_dword16": None,
            "header_dword20": None,
            "file_size": 2048,
            "detected_version": "unknown",
            "containers": [],
            "trailer": None,
            # kind missing -> violates schema v1
        }

    monkeypatch.setattr("catpart.fitness.runner.build_inspect_report_from_bytes", broken_inspect)
    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err
    report = json.loads(
        (tmp_path / "fitness" / json.loads(out)["report"]).read_text(encoding="utf-8")
    )
    classifications = {record["classification"] for record in report["files"]}
    assert classifications == {"schema-invalid"}
    assert all("kind" in record["error"] for record in report["files"])
    assert report["splits"]["dev"]["schema-invalid"] == 3
    assert report["totals"]["schema-invalid"] == 5


def test_unavailable_file_counts_against_rate(tmp_path: Path, build_catpart, capsys) -> None:
    manifest_path, files = write_mini_corpus(tmp_path, build_catpart)
    # Remove one clean dev file from disk without touching the manifest:
    # the row stays in the corpus denominator as not clean.
    missing = tmp_path / "corpus" / "fixture" / "parts" / "dev-a.CATPart"
    missing.unlink()

    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err
    report = json.loads(
        (tmp_path / "fitness" / json.loads(out)["report"]).read_text(encoding="utf-8")
    )
    unavailable = [
        record for record in report["files"] if record["classification"] == "unavailable"
    ]
    assert len(unavailable) == 1
    assert unavailable[0]["path"] == "parts/dev-a.CATPart"
    assert "missing on disk" in unavailable[0]["error"]
    assert report["splits"]["dev"] == {
        "files": 3,
        "available": 2,
        "unavailable": 1,
        "clean": 1,
        "schema-invalid": 0,
        "not-catia-container": 1,
        "crash": 0,
        "missing-invariant": 0,
        "rate": 1 / 3,
        "l2": {
            "parts": 3,
            "pass": 0,
            "fail": 2,
            "unavailable": 1,
            "rate": 0.0,
            "error_classes": {"missing-geometry-store": 2},
            "failed_checks": {},
            "components": {
                "closed": 0,
                "open_shell": 0,
                "degenerate_triangles": 0,
                "vertices_only": 0,
            },
            "coverage": {
                "parts": 0,
                "unmeasured": 0,
                "area_mm2_sum": None,
                "area_density_sum": None,
                "area_density_median": None,
                "used_vertex_fraction_median": None,
            },
        },
        # #891: reported beside the L1 counters, never gated.
        "roundtrip": {
            "files": 3,
            "roundtrip_identical": 0,
            "differs": 0,
            "refused": 2,
            "unavailable": 1,
            "rate": 0.0,
            "failures_by_structure": {"header": 1, "tail-catalog": 1},
            "error_classes": {"not-a-catia-container": 1, "uncovered-bytes": 1},
        },
    }
    assert report["totals"]["files"] == 5
    assert report["totals"]["available"] == 4
    assert report["totals"]["clean"] == 3


# --- slice 4: append-only history, one row per run -------------------------


def test_second_run_appends_exactly_one_row_and_never_rewrites(
    tmp_path: Path, build_catpart, capsys
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    code1, out1, err1 = run_fitness_cli(tmp_path, capsys)
    assert code1 == 0, err1
    first_row = json.loads(out1)
    assert first_row["accepted"] is True

    history_path = tmp_path / "fitness" / "history.jsonl"
    history_after_first = history_path.read_text(encoding="utf-8")

    # Same corpus, same parser: the Dev rate does not rise, so the run is
    # rejected — but it is still recorded, exactly one more row.
    code2, out2, err2 = run_fitness_cli(tmp_path, capsys)
    assert code2 == 0, err2
    second_row = json.loads(out2)

    lines = history_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert lines[0] == history_after_first.splitlines()[0]  # byte-identical
    assert second_row["run_id"] != first_row["run_id"]
    assert second_row["accepted"] is False
    assert second_row["baseline_run_id"] == first_row["run_id"]
    # Same corpus, same parser: L1 and L2 are both flat, so nothing rose.
    assert second_row["no_regret"] == {
        "dev_rose": False,
        "held_out_fell": False,
        "reason": "dev did not rise",
        "l2_dev_rose": False,
        "l2_dev_fell": False,
        "l2_held_out_fell": False,
    }
    assert history_path.read_text(encoding="utf-8") == "\n".join(lines) + "\n"


def test_no_regret_flags_dev_rise_with_held_out_fall_as_rejected(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    code1, out1, err1 = run_fitness_cli(tmp_path, capsys)
    assert code1 == 0, err1
    first_row = json.loads(out1)
    assert first_row["scalars"]["L1"]["dev"] == {"rate": 2 / 3, "clean": 2, "total": 3}
    assert first_row["scalars"]["L1"]["held-out"] == {"rate": 1.0, "clean": 2, "total": 2}

    parts = tmp_path / "corpus" / "fixture" / "parts"
    # Simulate a parser change (the manifest, and with it the corpus
    # digest, stays fixed): every dev file now parses clean, while one
    # held-out file no longer parses at all.
    parser_now_reads(
        monkeypatch,
        parts / "dev-crash.CATPart",
        clean_bytes(build_catpart, payload=b"\x11\x22\x33\x44" * 8),
    )
    parser_now_reads(monkeypatch, parts / "ho-a.CATPart", b"V5_CFV2\x00")

    code2, out2, err2 = run_fitness_cli(tmp_path, capsys)
    assert code2 == 0, err2
    second_row = json.loads(out2)
    assert second_row["scalars"]["L1"]["dev"] == {"rate": 1.0, "clean": 3, "total": 3}
    assert second_row["scalars"]["L1"]["held-out"] == {"rate": 0.5, "clean": 1, "total": 2}
    assert second_row["accepted"] is False
    assert second_row["no_regret"] == {
        "dev_rose": True,
        "held_out_fell": True,
        "reason": "held-out fell",
        "l2_dev_rose": False,
        "l2_dev_fell": False,
        "l2_held_out_fell": False,
    }


def test_accepted_when_dev_rises_and_held_out_stable(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    code1, out1, err1 = run_fitness_cli(tmp_path, capsys)
    assert code1 == 0, err1

    parser_now_reads(
        monkeypatch,
        tmp_path / "corpus" / "fixture" / "parts" / "dev-crash.CATPart",
        clean_bytes(build_catpart, payload=b"\x11\x22\x33\x44" * 8),
    )
    code2, out2, err2 = run_fitness_cli(tmp_path, capsys)
    assert code2 == 0, err2
    second_row = json.loads(out2)
    assert second_row["accepted"] is True
    assert second_row["no_regret"] == {
        "dev_rose": True,
        "held_out_fell": False,
        "reason": "dev rose and held-out did not fall",
        "l2_dev_rose": False,
        "l2_dev_fell": False,
        "l2_held_out_fell": False,
    }
    assert second_row["baseline_run_id"] == json.loads(out1)["run_id"]


def test_dev_fall_is_rejected(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    code1, out1, err1 = run_fitness_cli(tmp_path, capsys)
    assert code1 == 0, err1

    parser_now_reads(
        monkeypatch,
        tmp_path / "corpus" / "fixture" / "parts" / "dev-a.CATPart",
        b"V5_CFV2\x00",
    )
    code2, out2, err2 = run_fitness_cli(tmp_path, capsys)
    assert code2 == 0, err2
    second_row = json.loads(out2)
    assert second_row["accepted"] is False
    assert second_row["no_regret"]["dev_rose"] is False
    assert second_row["no_regret"]["held_out_fell"] is False


# --- slice 5: the baseline is the last ACCEPTED row ------------------------


def test_comparison_targets_the_last_accepted_row(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    _, out1, _ = run_fitness_cli(tmp_path, capsys)
    baseline_row = json.loads(out1)

    # Run 2 (rejected): one dev file stops parsing.
    parser_now_reads(
        monkeypatch,
        tmp_path / "corpus" / "fixture" / "parts" / "dev-a.CATPart",
        b"V5_CFV2\x00",
    )
    _, out2, _ = run_fitness_cli(tmp_path, capsys)
    assert json.loads(out2)["accepted"] is False

    # Run 3: the dev file is back to its run-1 state. Compared against the
    # last ACCEPTED row (run 1: dev 2/3), not against rejected run 2
    # (dev 1/3): equal dev does not rise, so run 3 is rejected too.
    parser_now_reads(
        monkeypatch,
        tmp_path / "corpus" / "fixture" / "parts" / "dev-a.CATPart",
        build_catpart(header_dword=1024),
    )
    _, out3, _ = run_fitness_cli(tmp_path, capsys)
    third_row = json.loads(out3)
    assert third_row["accepted"] is False
    assert third_row["baseline_run_id"] == baseline_row["run_id"]
    assert third_row["no_regret"]["dev_rose"] is False


# --- slice 6: a corpus change voids the comparison -------------------------


def test_corpus_digest_change_voids_comparison(
    tmp_path: Path, build_catpart, capsys
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    _, out1, _ = run_fitness_cli(tmp_path, capsys)
    first_row = json.loads(out1)
    assert first_row["accepted"] is True

    # Add a dev file and its manifest row: the manifest bytes change, so
    # the corpus digest changes and no comparison against run 1 is valid.
    added = clean_bytes(build_catpart, payload=b"\x55\x66\x77\x88" * 8)
    target = tmp_path / "corpus" / "fixture" / "parts" / "dev-added.CATPart"
    target.write_bytes(added)

    text = manifest_path.read_text(encoding="utf-8")
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(MANIFEST_COLUMNS))
    writer.writeheader()
    for row in csv.DictReader(io.StringIO(text)):
        writer.writerow(row)
    writer.writerow(manifest_row("dev-added", "dev", added))
    manifest_path.write_text(buffer.getvalue(), encoding="utf-8")

    _, out2, _ = run_fitness_cli(tmp_path, capsys)
    second_row = json.loads(out2)
    assert second_row["accepted"] is True
    assert second_row["baseline_run_id"] == first_row["run_id"]
    assert second_row["no_regret"] == {
        "dev_rose": None,
        "held_out_fell": None,
        "reason": "baseline: previous accepted row has a different corpus digest",
        "l2_dev_rose": None,
        "l2_dev_fell": None,
        "l2_held_out_fell": None,
    }


# --- the no-regret helper itself (ticket #14 names it directly) ------------


def level_scores(dev: tuple[int, int], held_out: tuple[int, int]) -> dict:
    return {
        "L1": LevelScore(
            dev=SplitScore(*dev),
            held_out=SplitScore(*held_out),
        ),
        "L2": None,
        "L3": None,
    }


def test_helper_flags_dev_rise_with_held_out_fall_as_rejected() -> None:
    verdict = evaluate_no_regret(
        level_scores((2, 3), (2, 2)),
        level_scores((3, 3), (1, 2)),
    )
    assert verdict.accepted is False
    assert verdict.dev_rose is True
    assert verdict.held_out_fell is True


def test_helper_accepts_dev_rise_with_held_out_stable() -> None:
    verdict = evaluate_no_regret(
        level_scores((2, 3), (2, 2)),
        level_scores((3, 3), (2, 2)),
    )
    assert verdict.accepted is True
    assert verdict.reason == "dev rose and held-out did not fall"


def test_helper_rejects_dev_equal_even_when_held_out_rises() -> None:
    # ADR-0001: accepted only if Dev rises. Equal Dev is not an increment.
    verdict = evaluate_no_regret(
        level_scores((2, 3), (1, 2)),
        level_scores((2, 3), (2, 2)),
    )
    assert verdict.accepted is False
    assert verdict.dev_rose is False
    assert verdict.held_out_fell is False


def test_helper_rejects_dev_fall_with_held_out_fall() -> None:
    verdict = evaluate_no_regret(
        level_scores((2, 3), (2, 2)),
        level_scores((1, 3), (1, 2)),
    )
    assert verdict.accepted is False
    assert verdict.reason == "dev did not rise and held-out fell"


def test_helper_compares_exact_fractions_not_floats() -> None:
    # 10^17 / (3 x 10^17) and (10^17 + 1) / (3 x 10^17) tie as floats but
    # differ as exact fractions; the verdict must see the rise.
    baseline_dev = SplitScore(10**17, 3 * 10**17)
    current_dev = SplitScore(10**17 + 1, 3 * 10**17)
    assert baseline_dev.rate == current_dev.rate  # float rates tie
    verdict = evaluate_no_regret(
        level_scores((10**17, 3 * 10**17), (1, 1)),
        level_scores((10**17 + 1, 3 * 10**17), (1, 1)),
    )
    assert verdict.accepted is True
    assert verdict.dev_rose is True


def test_helper_requires_a_comparable_level() -> None:
    with pytest.raises(ValueError):
        evaluate_no_regret(
            {"L1": None, "L2": None, "L3": None},
            level_scores((1, 1), (1, 1)),
        )


# --- slice 7: fail-closed behavior ------------------------------------------


def test_corrupt_history_fails_closed_and_is_never_rewritten(
    tmp_path: Path, build_catpart, capsys
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    _, out1, _ = run_fitness_cli(tmp_path, capsys)
    history_path = tmp_path / "fitness" / "history.jsonl"
    corrupted = history_path.read_text(encoding="utf-8") + "{not json\n"
    history_path.write_text(corrupted, encoding="utf-8")

    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 1
    assert out == ""
    assert "history" in err
    assert "catpart-fitness: error:" in err
    # Fail closed: the corrupt file is left untouched, no row appended.
    assert history_path.read_text(encoding="utf-8") == corrupted


def test_history_row_violating_schema_fails_closed(
    tmp_path: Path, build_catpart, capsys
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    _, out1, _ = run_fitness_cli(tmp_path, capsys)
    history_path = tmp_path / "fitness" / "history.jsonl"
    rows = history_path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(rows[0])
    tampered["accepted"] = "yes"  # not a boolean
    history_path.write_text(json.dumps(tampered) + "\n", encoding="utf-8")

    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 1
    assert "fitness-history-row-v0" in err


def test_unknown_split_value_fails_closed(tmp_path: Path, build_catpart, capsys) -> None:
    data = clean_bytes(build_catpart)
    rows = [manifest_row("only", "training", data)]  # not dev / held-out
    write_manifest(tmp_path, rows)
    target = tmp_path / "corpus" / "fixture" / "parts" / "only.CATPart"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)

    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 1
    assert out == ""
    assert "unknown split 'training'" in err


def test_duplicate_sha256_fails_closed(tmp_path: Path, build_catpart, capsys) -> None:
    data = clean_bytes(build_catpart)
    same = manifest_row("a", "dev", data)
    twin = manifest_row("b", "held-out", data)  # identical bytes, different path
    write_manifest(tmp_path, [same, twin])
    parts = tmp_path / "corpus" / "fixture" / "parts"
    parts.mkdir(parents=True, exist_ok=True)
    (parts / "a.CATPart").write_bytes(data)
    (parts / "b.CATPart").write_bytes(data)

    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 1
    assert "duplicate sha256" in err


def test_empty_split_fails_closed(tmp_path: Path, build_catpart, capsys) -> None:
    data = clean_bytes(build_catpart)
    write_manifest(tmp_path, [manifest_row("only-dev", "dev", data)])
    parts = tmp_path / "corpus" / "fixture" / "parts"
    parts.mkdir(parents=True, exist_ok=True)
    (parts / "only-dev.CATPart").write_bytes(data)

    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 1
    assert "held-out" in err


def test_missing_manifest_fails_closed(tmp_path: Path, capsys) -> None:
    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 1
    assert out == ""
    assert "cannot read corpus manifest" in err


def test_default_paths_resolve_from_the_working_directory(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    write_mini_corpus(tmp_path, build_catpart)
    monkeypatch.chdir(tmp_path)
    code, out, err = main_fitness_quiet(capsys)
    assert code == 0, err
    assert (tmp_path / "fitness" / "history.jsonl").is_file()
    assert json.loads(out)["accepted"] is True


# --- schema pins: the committed contracts reject malformed artifacts -------


VALID_ROW = {
    "schema_version": 0,
    "run_id": "20261107T120000Z-abc123",
    "timestamp": "2026-11-07T12:00:00Z",
    "tool_version": "0.1.0",
    "corpus_digest": "a" * 64,
    "accepted": True,
    "baseline_run_id": None,
    "no_regret": {"dev_rose": None, "held_out_fell": None, "reason": "baseline: no previous accepted row"},
    "scalars": {
        "L1": {
            "dev": {"rate": 0.5, "clean": 1, "total": 2},
            "held-out": {"rate": 1.0, "clean": 1, "total": 1},
        },
        "L2": None,
        "L3": None,
    },
    "report": "reports/20261107T120000Z-abc123.json",
}


def test_valid_history_row_schema_shape() -> None:
    validate(VALID_ROW, load_schema("fitness-history-row-v0"))


@pytest.mark.parametrize(
    "mutation",
    [
        lambda r: {**r, "accepted": "yes"},
        lambda r: {**r, "corpus_digest": "A" * 64},  # uppercase not allowed
        lambda r: {**r, "run_id": "20261107T120000Z"},  # missing hex suffix
        lambda r: {**r, "timestamp": "2026-11-07 12:00:00"},
        lambda r: {**r, "scalars": {**r["scalars"], "L1": {**r["scalars"]["L1"], "dev": {"rate": 1.5, "clean": 3, "total": 2}}}},
        lambda r: {**r, "scalars": {**r["scalars"], "L2": {"dev": {}}}},  # not null
        lambda r: {k: v for k, v in r.items() if k != "corpus_digest"},
        lambda r: {**r, "no_regret": {"dev_rose": None, "reason": "..."}},  # missing held_out_fell
        lambda r: {**r, "baseline_run_id": 12},
    ],
)
def test_history_row_schema_rejects_malformed_rows(mutation) -> None:
    with pytest.raises(ValidationError):
        validate(mutation(VALID_ROW), load_schema("fitness-history-row-v0"))


def test_future_fields_accepted_additively() -> None:
    # Evolution rule (schema/__init__.py): additive changes keep the version.
    validate({**VALID_ROW, "notes": "accepted by session 42"}, load_schema("fitness-history-row-v0"))


def test_inspect_schema_version_field_on_row_schema() -> None:
    # C1 adds inspect_schema_version additively to the v0 row shape.
    validate({**VALID_ROW, "inspect_schema_version": 1}, load_schema("fitness-history-row-v0"))


def test_report_schema_rejects_unknown_classification() -> None:
    with pytest.raises(ValidationError):
        validate(
            {
                "schema_version": 0,
                "run_id": "20261107T120000Z-abc123",
                "timestamp": "2026-11-07T12:00:00Z",
                "tool_version": "0.1.0",
                "manifest_path": "manifests/corpus-manifest.csv",
                "corpus_digest": "a" * 64,
                "splits": {},
                "totals": {},
                "scalars": {},
                "accepted": True,
                "baseline_run_id": None,
                "no_regret": {"dev_rose": None, "held_out_fell": None, "reason": "x"},
                "files": [
                    {
                        "sha256": "b" * 64,
                        "path": "x.CATPart",
                        "split": "dev",
                        "classification": "bogus",
                        "detected_version": None,
                        "container_names": None,
                        "error": None,
                    }
                ],
            },
            load_schema("fitness-report-v0"),
        )


# --- the L3 construct-coverage scalar (ticket #58) -------------------------

REPO_ROOT = Path(__file__).resolve().parents[1]

#: The BR6 outcome breakdown the scorer reports over the frozen denominator.
L3_BY_OUTCOME = {
    "decoded": 21,
    "documented-negative": 2,
    "documented-open": 0,
    "candidate": 0,
    "pending-merge": 0,
}


def l3_block(resolved: int = 23, total: int = 23) -> dict:
    """The L3 block as the runner records it (rate from the exact counts)."""
    by_outcome = dict(L3_BY_OUTCOME)
    by_outcome["pending-merge"] = total - resolved
    return {
        "rate": resolved / total,
        "resolved": resolved,
        "total": total,
        "by_outcome": by_outcome,
    }


@dataclasses.dataclass
class FakeL3Score:
    """The slice of ``catpart.fitness.l3.L3Score`` the runner consumes."""

    resolved: int = 23
    total: int = 23
    by_outcome: dict = dataclasses.field(
        default_factory=lambda: dict(L3_BY_OUTCOME)
    )


def enable_l3(
    tmp_path: Path, monkeypatch, *, resolved: int = 23, total: int = 23
) -> list[Path]:
    """Give the fixture repo an evidence tree and a fake L3 scorer.

    The real scorer reads the committed evidence artifacts of the
    repository holding ``docs/evidence``; a synthetic fixture repo carries
    none, so this seam both proves the root derivation (the scorer sees
    the repo root, not the cwd) and supplies the headline. Returns the
    roots the runner passed to the scorer.
    """
    (tmp_path / "docs" / "evidence").mkdir(parents=True, exist_ok=True)
    by_outcome = dict(L3_BY_OUTCOME)
    by_outcome["pending-merge"] = total - resolved
    score = FakeL3Score(resolved=resolved, total=total, by_outcome=by_outcome)
    seen: list[Path] = []

    def fake_score_l3(root):
        seen.append(Path(root))
        return score

    monkeypatch.setattr("catpart.fitness.runner.score_l3", fake_score_l3)
    return seen


def test_row_and_report_carry_the_same_l3_block(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    write_mini_corpus(tmp_path, build_catpart)
    enable_l3(tmp_path, monkeypatch, resolved=21)
    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err

    row = json.loads(out)
    assert row["scalars"]["L3"] == l3_block(21)
    validate(row, load_schema("fitness-history-row-v0"))

    report = json.loads(
        (tmp_path / "fitness" / row["report"]).read_text(encoding="utf-8")
    )
    assert report["scalars"]["L3"] == row["scalars"]["L3"]
    validate(report, load_schema("fitness-report-v0"))


def test_l3_is_scored_from_the_docs_evidence_root_not_the_cwd(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    write_mini_corpus(tmp_path, build_catpart)
    seen = enable_l3(tmp_path, monkeypatch)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err
    assert seen == [tmp_path.resolve()]
    assert json.loads(out)["scalars"]["L3"] == l3_block()


def test_repo_without_a_docs_evidence_tree_records_a_null_l3(
    tmp_path: Path, build_catpart, capsys
) -> None:
    # A manifest-only fixture repository has no committed L3 evidence at
    # all: there is nothing to score, so the row stays null (the pre-#58
    # shape). A tree that DOES carry docs/evidence fails loudly instead.
    from catpart.fitness import runner

    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    assert runner._l3_repo_root(manifest_path) is None

    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err
    assert json.loads(out)["scalars"]["L3"] is None


def test_l3_scorer_failure_aborts_before_any_artifact_is_written(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    from catpart.fitness.l3 import L3Error

    write_mini_corpus(tmp_path, build_catpart)
    enable_l3(tmp_path, monkeypatch)
    (tmp_path / "docs" / "evidence" / "data").mkdir(parents=True)

    def broken(root):
        raise L3Error(
            "frozen denominator is 24 constructs, expected 23 (BR1 freeze)"
        )

    monkeypatch.setattr("catpart.fitness.runner.score_l3", broken)
    code, out, err = run_fitness_cli(tmp_path, capsys)

    assert code == 1
    assert out == ""
    assert "frozen denominator is 24" in err
    # Fail loudly, write nothing: never a null L3 over a broken evidence tree.
    assert not (tmp_path / "fitness" / "history.jsonl").exists()
    assert not (tmp_path / "fitness" / "reports").exists()


def test_l3_introduction_accepts_a_pre_58_baseline_end_to_end(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    # Run 1 is a pre-#58 row (no evidence tree yet: L3 null, accepted as
    # the baseline). Run 2 records the scalar for the first time with L1/L2
    # flat: the introduction itself is the increment.
    write_mini_corpus(tmp_path, build_catpart)
    code1, out1, err1 = run_fitness_cli(tmp_path, capsys)
    assert code1 == 0, err1
    baseline = json.loads(out1)
    assert baseline["scalars"]["L3"] is None

    enable_l3(tmp_path, monkeypatch)
    code2, out2, err2 = run_fitness_cli(tmp_path, capsys)
    assert code2 == 0, err2
    row = json.loads(out2)

    assert row["scalars"]["L3"] == l3_block()
    assert row["accepted"] is True
    assert row["baseline_run_id"] == baseline["run_id"]
    assert row["no_regret"]["reason"] == "L3 recorded with L1/L2 intact"
    assert row["no_regret"]["dev_rose"] is False
    assert row["no_regret"]["held_out_fell"] is False


def test_l3_fall_rejects_a_run_that_rises_on_dev(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    write_mini_corpus(tmp_path, build_catpart)
    enable_l3(tmp_path, monkeypatch)
    code1, out1, err1 = run_fitness_cli(tmp_path, capsys)
    assert code1 == 0, err1
    assert json.loads(out1)["accepted"] is True

    # A parser change fixes the dev crash (L1 dev rises 2/3 -> 3/3) while
    # the construct coverage falls 23/23 -> 20/23: no-regret rejects.
    parser_now_reads(
        monkeypatch,
        tmp_path / "corpus" / "fixture" / "parts" / "dev-crash.CATPart",
        clean_bytes(build_catpart, payload=b"\x11\x22\x33\x44" * 8),
    )
    enable_l3(tmp_path, monkeypatch, resolved=20)
    code2, out2, err2 = run_fitness_cli(tmp_path, capsys)
    assert code2 == 0, err2
    row = json.loads(out2)
    assert row["accepted"] is False
    assert row["no_regret"]["dev_rose"] is True
    assert row["no_regret"]["held_out_fell"] is False
    assert row["no_regret"]["reason"] == "L3 construct coverage fell"


def test_real_repo_l3_root_and_scalar() -> None:
    # Read-only wiring proof against the committed evidence: the derived
    # root is the repository (not the cwd) and the scalar is the BR6 23/23.
    from catpart.fitness import runner

    assert runner._l3_repo_root(REPO_ROOT / "manifests" / "corpus-manifest.csv") == (
        REPO_ROOT.resolve()
    )
    assert runner._l3_scalar(REPO_ROOT) == CoverageScore(
        resolved=23, total=23, by_outcome=dict(L3_BY_OUTCOME)
    )
