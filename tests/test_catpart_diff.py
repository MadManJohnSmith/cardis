"""``catpart-diff`` (N-533): the D1 prototype's sections, merged into the package.

``scripts/triage/catpart_diff.py`` now lives in ``catpart.diff.sections``
and runs as ``catpart-diff A B --sections``; the console script is the
same :func:`catpart.diff.__main__.main` as ``python -m catpart.diff``.
"""

from __future__ import annotations

import importlib
import json
import math
import random
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from catpart.diff import SECTIONS_SCHEMA, diff_sections, sections_text
from catpart.diff import sections as sections_mod
from catpart.diff.__main__ import main
from fixtures_gen import build_catpart, build_fixture

ROOT = Path(__file__).resolve().parents[1]


def _write(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_self_diff_reports_no_changes():
    part = build_fixture("part", seed=3, variant="geometry", document_name="self.CATPart")
    rep = diff_sections(part, part)
    assert rep["schema"] == SECTIONS_SCHEMA

    name = rep["document_name"]
    assert name["status"] == "ok"
    assert name["a"] == name["b"] == "self.CATPart"
    assert name["changed"] is False

    cont = rep["containers"]
    assert cont["status"] == "ok"
    assert cont["added"] == [] and cont["removed"] == [] and cont["changed"] == {}
    assert cont["count_a"] == cont["count_b"] > 0

    geo = rep["mesh"]
    assert geo["status"] == "ok"
    assert all(entry["changed"] is False for entry in geo["diff"].values())
    assert geo["a"]["mesh_closed"] is True
    assert geo["distance"]["a_to_b"] == {"max": 0.0, "mean": 0.0}
    assert geo["distance"]["b_to_a"] == {"max": 0.0, "mean": 0.0}


def test_changed_name_and_open_shell_are_reported():
    a = build_fixture("part", seed=3, variant="geometry", document_name="A.CATPart")
    b = build_fixture("part", seed=3, variant="geometry-open-shell", document_name="B.CATPart")
    rep = diff_sections(a, b)

    assert rep["document_name"] == {
        "status": "ok", "a": "A.CATPart", "b": "B.CATPart", "changed": True,
    }
    geo = rep["mesh"]
    assert geo["status"] == "ok"
    assert geo["diff"]["triangle_count"] == {"a": 12, "b": 10, "changed": True}
    assert geo["diff"]["area"]["changed"] is True
    assert geo["diff"]["mesh_closed"] == {"a": True, "b": False, "changed": True}
    assert geo["b"]["boundary_edges"] > 0


def test_part_against_product_lists_container_changes_and_declined_mesh():
    part = build_fixture("part", seed=3, variant="geometry")
    product = build_fixture("product", seed=3)
    rep = diff_sections(part, product)

    cont = rep["containers"]
    assert cont["status"] == "ok"
    assert "CATPrtCont" in cont["removed"]
    assert "CATProdCont" in cont["added"]
    assert cont["added"] == sorted(cont["added"])

    geo = rep["mesh"]
    assert geo["status"] == "reason"
    assert geo["reason"].startswith("section skipped: B: mesh declined by the exporter: ")


def test_not_a_container_is_a_reason_never_an_error():
    part = build_fixture("part", seed=3, variant="geometry")
    rep = diff_sections(b"not a catia file", part)
    for key in ("document_name", "containers", "mesh"):
        assert rep[key] == {
            "status": "reason",
            "reason": "section skipped: A: not a CATIA V5 container",
        }
    text = sections_text(rep)
    assert text.count("skipped") == 3


def test_nearest_stats_matches_brute_force():
    rng = random.Random(533)
    cloud_a = [(rng.uniform(-5, 5), rng.uniform(-5, 5), rng.uniform(0, 1)) for _ in range(300)]
    # Far apart and flat along one axis: the sweep must still be exact.
    cloud_b = [(rng.uniform(40, 41), 2.0, rng.uniform(-3, 3)) for _ in range(250)]
    for queries, targets in ((cloud_a, cloud_b), (cloud_b, cloud_a), (cloud_a, cloud_a)):
        dists = [min(math.dist(q, t) for t in targets) for q in queries]
        got_max, got_mean = sections_mod._nearest_stats(queries, targets)
        assert got_max == pytest.approx(max(dists), abs=1e-12)
        assert got_mean == pytest.approx(sum(dists) / len(dists), abs=1e-12)


def test_sample_is_a_deterministic_bounded_stride():
    points = [(float(i), 0.0, 0.0) for i in range(5000)]
    sample = sections_mod._sample(points, cap=100)
    assert len(sample) == 100
    assert sample[0] == points[0] and sample[-1] == points[-1]
    assert sample == sections_mod._sample(points, cap=100)
    assert sections_mod._sample(points[:7], cap=100) == points[:7]


def test_cli_json_default_is_version_diff_v1(tmp_path, capsys):
    part = build_fixture("part", seed=3, variant="geometry")
    a = _write(tmp_path, "a.CATPart", part)
    b = _write(tmp_path, "b.CATPart", part)
    assert main([str(a), str(b), "--json"]) == 0
    document = json.loads(capsys.readouterr().out)
    assert document["schema_version"] == 1
    assert document["file"]["identical"] is True
    assert "sections" not in document


def test_cli_json_sections_wraps_both_documents(tmp_path, capsys):
    a = _write(tmp_path, "a.CATPart", build_fixture("part", seed=3, variant="geometry"))
    b = _write(
        tmp_path, "b.CATPart", build_fixture("part", seed=3, variant="geometry-open-shell")
    )
    assert main([str(a), str(b), "--json", "--sections"]) == 0
    document = json.loads(capsys.readouterr().out)
    assert set(document) == {"version_diff", "sections"}
    assert document["version_diff"]["schema_version"] == 1
    assert document["sections"]["schema"] == SECTIONS_SCHEMA
    assert document["sections"]["mesh"]["diff"]["mesh_closed"]["changed"] is True


def test_cli_text_sections_lines(tmp_path, capsys):
    part = build_fixture("part", seed=3, variant="geometry")
    a = _write(tmp_path, "a.CATPart", part)
    assert main([str(a), str(a), "--sections"]) == 0
    out = capsys.readouterr().out
    assert "containers: A=3 B=3" in out
    assert "mesh distance" in out


def test_console_script_is_declared():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    target = project["project"]["scripts"]["catpart-diff"]
    module_name, func_name = target.split(":")
    assert getattr(importlib.import_module(module_name), func_name) is main


def test_cli_subprocess_json(tmp_path):
    # The console script runs this same main; `-m` needs no install.
    path = _write(tmp_path, "box.CATPart", build_fixture("part", seed=3, variant="geometry"))
    proc = subprocess.run(
        [sys.executable, "-m", "catpart.diff", str(path), str(path), "--json", "--sections"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    document = json.loads(proc.stdout)
    assert document["version_diff"]["file"]["identical"] is True
    assert document["sections"]["containers"]["changed"] == {}


def test_non_finite_vertex_gives_valid_json(monkeypatch):
    # A damaged part can decode one vertex as NaN: no NaN may reach the JSON.
    vertices = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, float("nan"))]
    monkeypatch.setattr(
        sections_mod, "_export_data", lambda data: ({}, vertices, [(0, 1, 2)])
    )
    blob = build_catpart()
    mesh = sections_mod.section_mesh(blob, blob)
    json.dumps(mesh, allow_nan=False)
    assert "area" not in mesh["a"]
    assert "not finite" in mesh["a"]["area_note"]
    assert mesh["distance"]["a_to_b"] == {"max": 0.0, "mean": 0.0}
