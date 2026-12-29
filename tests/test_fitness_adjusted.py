"""The reported, NON-GATING documented-negative adjusted scalar (#801, N-102).

The adjusted scalar keeps the raw L1/L2 rates untouched and reports a second
view that credits the documented negatives from the committed evidence CSVs:
the 44 reference-plane-only parts and the 4 non-CATPart L2 stubs on Dev (48),
and the 6 non-CATPart L1 stubs (6).  It is never an input to the no-regret
gate.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from catpart.fitness.runner import _adjusted_scalars, _documented_negative_shas
from catpart.schema import load_schema
import pytest

from catpart.schema.validate import ValidationError, validate

from test_fitness_runner import (
    VALID_ROW,
    enable_l3,
    run_fitness_cli,
    write_mini_corpus,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
LAST_ACCEPTED_REPORT = (
    REPO_ROOT / "fitness" / "reports" / "20261212T020324Z-9a461f.json"
)

CENSUS_COLUMNS = ("sha256", "split", "path", "kind", "l1_status", "l2_status", "disposition")
REFERENCE_COLUMNS = ("sha256", "split", "path", "l2_status", "verdict")


def write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns))
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})


def manifest_shas(manifest_path: Path) -> dict[str, str]:
    with manifest_path.open(encoding="utf-8", newline="") as handle:
        return {
            Path(row["local_path"]).name: row["sha256"]
            for row in csv.DictReader(handle)
        }


def write_negative_evidence(repo_root: Path, shas: dict[str, str]) -> None:
    data = repo_root / "docs" / "evidence" / "data"
    write_csv(
        data / "dyn-129-census.csv",
        CENSUS_COLUMNS,
        [
            {
                "sha256": shas["dev-a.CATPart"],
                "split": "dev",
                "path": "parts/dev-a.CATPart",
                "kind": "part",
                "l1_status": "clean",
                "l2_status": "fail",
                "disposition": "reference-plane-only",
            },
            {
                "sha256": shas["dev-b.CATPart"],
                "split": "dev",
                "path": "parts/dev-b.CATPart",
                "kind": "part",
                "l1_status": "clean",
                "l2_status": "fail",
                "disposition": "store-ausente",
            },
            {
                "sha256": shas["dev-crash.CATPart"],
                "split": "dev",
                "path": "parts/dev-crash.CATPart",
                "kind": "part",
                "l1_status": "missing-invariant",
                "l2_status": "fail",
                "disposition": "stub",
            },
        ],
    )
    # dev-b is one of the census' store-ausente rows that carries the
    # reference-plane-only verdict in the second committed CSV; dev-a is
    # already a reference-plane-only census row.
    write_csv(
        data / "reference-plane-only-parts.csv",
        REFERENCE_COLUMNS,
        [
            {
                "sha256": shas["dev-a.CATPart"],
                "split": "dev",
                "path": "parts/dev-a.CATPart",
                "l2_status": "fail",
                "verdict": "reference-plane-only",
            },
            {
                "sha256": shas["dev-b.CATPart"],
                "split": "dev",
                "path": "parts/dev-b.CATPart",
                "l2_status": "fail",
                "verdict": "reference-plane-only",
            },
        ],
    )


def test_adjusted_field_credits_documented_negatives_from_committed_csv(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    write_negative_evidence(tmp_path, manifest_shas(manifest_path))
    enable_l3(tmp_path, monkeypatch)

    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err
    row = json.loads(out)
    report = json.loads(
        (tmp_path / "fitness" / row["report"]).read_text(encoding="utf-8")
    )

    # Raw scalars are untouched.
    assert row["scalars"]["L1"]["dev"] == {"rate": 2 / 3, "clean": 2, "total": 3}
    assert row["scalars"]["L2"]["dev"] == {"rate": 0.0, "pass": 0, "total": 3}

    expected = {
        "L1": {
            "dev": {"rate": 1.0, "clean": 3, "total": 3, "credited": 1},
            "held-out": {"rate": 1.0, "clean": 2, "total": 2, "credited": 0},
        },
        "L2": {
            "dev": {"rate": 1.0, "pass": 3, "total": 3, "credited": 3},
            "held-out": {"rate": 0.0, "pass": 0, "total": 2, "credited": 0},
        },
    }
    assert row["adjusted"] == expected
    assert report["adjusted"] == row["adjusted"]
    validate(row, load_schema("fitness-history-row-v0"))
    validate(report, load_schema("fitness-report-v0"))


def test_adjusted_is_null_without_committed_evidence_csv(
    tmp_path: Path, build_catpart, capsys
) -> None:
    write_mini_corpus(tmp_path, build_catpart)
    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err
    row = json.loads(out)
    assert row["adjusted"] is None
    validate(row, load_schema("fitness-history-row-v0"))


def test_adjusted_is_not_read_by_the_no_regret_gate(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    enable_l3(tmp_path, monkeypatch)
    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err
    baseline = json.loads(out)
    assert baseline["accepted"] is True
    assert baseline["adjusted"] is None

    # Same raw corpus, now with every failing part credited as a
    # documented negative: adjusted L1 and L2 both jump to 100%, but the
    # raw scalars are unchanged, so the no-regret gate must still reject
    # when only the adjusted view would rise.
    write_negative_evidence(tmp_path, manifest_shas(manifest_path))
    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err
    row = json.loads(out)
    assert row["scalars"] == baseline["scalars"]
    assert row["adjusted"]["L1"]["dev"]["rate"] == 1.0
    assert row["adjusted"]["L2"]["dev"]["rate"] == 1.0
    assert row["accepted"] is False
    assert row["no_regret"]["dev_rose"] is False


def test_committed_evidence_reproduces_the_headline_adjusted_counts() -> None:
    report = json.loads(LAST_ACCEPTED_REPORT.read_text(encoding="utf-8"))
    results = [
        (
            {
                "sha256": record["sha256"],
                "split": record["split"],
                "kind": "part" if record["l2"] is not None else "product",
            },
            record["classification"],
            record["error"],
            None,
            record["l2"],
        )
        for record in report["files"]
    ]
    documented = _documented_negative_shas(REPO_ROOT)
    assert documented is not None
    l1_negatives, l2_negatives = documented
    assert len(l1_negatives) == 6
    assert len(l2_negatives) == 75

    adjusted = _adjusted_scalars(results, documented)
    assert adjusted is not None
    assert adjusted["L1"]["dev"] == {
        "rate": 1.0,
        "clean": 1751,
        "total": 1751,
        "credited": 6,
    }
    assert adjusted["L2"]["dev"] == {
        "rate": 1355 / 1381,
        "pass": 1355,
        "total": 1381,
        "credited": 75,
    }
    assert adjusted["L1"]["held-out"] == {
        "rate": 1.0,
        "clean": 73,
        "total": 73,
        "credited": 0,
    }
    assert adjusted["L2"]["held-out"] == {
        "rate": 1.0,
        "pass": 61,
        "total": 61,
        "credited": 0,
    }
    # The raw L1/L2 of the pinned accepted run are unchanged.
    assert report["scalars"]["L1"]["dev"]["clean"] == 1745
    assert report["scalars"]["L2"]["dev"]["pass"] == 1280


def test_dyn910_negatives_bring_20261226_report_to_1372_of_1381() -> None:
    report_path = REPO_ROOT / "fitness" / "reports" / "20261226T015858Z-7b6820.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    results = [
        (
            {
                "sha256": record["sha256"],
                "split": record["split"],
                "kind": "part" if record["l2"] is not None else "product",
            },
            record["classification"],
            record["error"],
            None,
            record["l2"],
        )
        for record in report["files"]
    ]
    documented = _documented_negative_shas(REPO_ROOT)
    assert documented is not None
    adjusted = _adjusted_scalars(results, documented)
    assert adjusted is not None
    assert adjusted["L2"]["dev"] == {
        "rate": 1372 / 1381,
        "pass": 1372,
        "total": 1381,
        "credited": 75,
    }
    assert report["scalars"]["L2"]["dev"]["pass"] == 1297


def test_dyn910_csv_credits_only_negative_verdict_rows(
    tmp_path: Path, build_catpart, capsys, monkeypatch
) -> None:
    manifest_path, _ = write_mini_corpus(tmp_path, build_catpart)
    shas = manifest_shas(manifest_path)
    write_csv(
        tmp_path / "docs" / "evidence" / "data" / "dyn-910-l2-parts-left.csv",
        ("sha12", "name", "group", "verdict"),
        [
            {
                "sha12": shas["dev-a.CATPart"][:12],
                "name": "dev-a.CATPart",
                "group": "looked at again here",
                "verdict": "negative",
            },
            {
                "sha12": shas["dev-b.CATPart"][:12],
                "name": "dev-b.CATPart",
                "group": "framed B-rep (#1203)",
                "verdict": "open",
            },
        ],
    )
    enable_l3(tmp_path, monkeypatch)
    code, out, err = run_fitness_cli(tmp_path, capsys)
    assert code == 0, err
    row = json.loads(out)
    assert row["scalars"]["L2"]["dev"] == {"rate": 0.0, "pass": 0, "total": 3}
    assert row["adjusted"]["L2"]["dev"] == {
        "rate": 1 / 3,
        "pass": 1,
        "total": 3,
        "credited": 1,
    }


def test_history_row_schema_validates_adjusted_block() -> None:
    block = {
        "L1": {
            "dev": {"rate": 1.0, "clean": 3, "total": 3, "credited": 1},
            "held-out": {"rate": 1.0, "clean": 2, "total": 2, "credited": 0},
        },
        "L2": {
            "dev": {"rate": 1.0, "pass": 3, "total": 3, "credited": 3},
            "held-out": {"rate": 0.0, "pass": 0, "total": 2, "credited": 0},
        },
    }
    validate({**VALID_ROW, "adjusted": block}, load_schema("fitness-history-row-v0"))
    validate({**VALID_ROW, "adjusted": None}, load_schema("fitness-history-row-v0"))
    malformed = {
        **block,
        "L2": {
            **block["L2"],
            "dev": {**block["L2"]["dev"], "rate": 1.5},
        },
    }
    with pytest.raises(ValidationError):
        validate(
            {**VALID_ROW, "adjusted": malformed},
            load_schema("fitness-history-row-v0"),
        )
