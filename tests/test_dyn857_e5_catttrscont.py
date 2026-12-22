"""CI-safe checks for the dyn-857 E5-container census (#1144)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/build_dyn857_e5_catttrscont_index.py"
DATA = ROOT / "docs/evidence/data"


def _run(*arguments):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _rows(name):
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_check_accepts_committed_family():
    result = _run("--check")
    assert result.returncode == 0, result.stderr


def test_census_has_every_dev_part_once():
    rows = _rows("dyn-857-e5-catttrscont-parts.csv")
    assert len(rows) == 1381
    assert len({row["sha256"] for row in rows}) == len(rows)


def test_container_totals_match_the_parts():
    parts = _rows("dyn-857-e5-catttrscont-parts.csv")
    containers = {row["container"]: row for row in _rows("dyn-857-e5-catttrscont-containers.csv")}
    for name, column in (("CATPrtCont", "n_catprtcont"), ("CATTTRSCont", "n_catttrscont")):
        carrying = sum(1 for row in parts if int(row[column] or 0))
        assert int(containers[name]["parts"]) == carrying, name


def test_the_two_containers_never_overlap():
    parts = _rows("dyn-857-e5-catttrscont-parts.csv")
    assert not [row for row in parts if int(row["n_catprtcont"] or 0) and int(row["n_catttrscont"] or 0)]


def test_l2_ab_has_no_losses_and_each_gain_is_a_closed_mesh():
    ab = _rows("dyn-857-l2-ab.csv")
    parts = {row["sha256"]: row for row in _rows("dyn-857-e5-catttrscont-parts.csv")}
    assert ab
    assert not [row for row in ab if row["change"] == "lost"]
    for row in ab:
        if row["change"] != "gained":
            continue
        assert row["head_status"] == "pass", row["sha256"]
        assert int(parts[row["sha256"]]["mesh_after"]) > 0, row["sha256"]
        assert (parts[row["sha256"]]["closed"], parts[row["sha256"]]["oriented"]) == ("1", "1"), row["sha256"]
