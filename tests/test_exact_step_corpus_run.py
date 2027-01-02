"""cp-07b: exact_step_corpus_run.py harness tests (CI-safe).

No real corpus, no OCCT: every in-process run injects a scripted
emitter and a scripted worker-facts validator through
``CorpusRunConfig``.  The CLI paths run as subprocesses, mirroring
``test_step_oracle_catalog``.  The heldout-v2 structural guard is
exercised against a ``tmp_path`` file *named* like the v2 manifest —
the real ``manifests/heldout-v2-manifest.csv`` is never opened.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "triage" / "exact_step_corpus_run.py"

_RUNNER_MODULE = None


def _load_runner():
    global _RUNNER_MODULE
    if _RUNNER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "exact_step_corpus_run_under_test", RUNNER
        )
        module = importlib.util.module_from_spec(spec)
        # Registered before exec: dataclasses resolve annotations through
        # sys.modules[cls.__module__] during class creation.
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _RUNNER_MODULE = module
    return _RUNNER_MODULE


# ---------------------------------------------------------------------------
# Scripted corpus plumbing (duck-typed: no catpart, no OCCT)
# ---------------------------------------------------------------------------


class _FakeFace:
    def __init__(self, entity="PLANE", provenance="fitted", rms_mm=0.0, max_mm=0.0):
        self.entity = entity
        self.provenance = provenance
        self.rms_mm = rms_mm
        self.max_mm = max_mm


class _FakeExport:
    """Duck-typed ExactStepExport (the runner reads attributes only)."""

    def __init__(self, step_text, faces=(), refusal=None, chord_vol_tol_rel=1e-6):
        self.step_text = step_text
        self.faces = tuple(faces)
        self.refusal = refusal
        self.chord_vol_tol_rel = chord_vol_tol_rel


class _ScriptedValidator:
    """Worker-facts-level fake: PersistentOCCTValidator's request shape."""

    def __init__(self, respond):
        self.respond = respond
        self.calls = []
        self.closed = False

    def validate(
        self,
        step_path,
        vertices=None,
        triangles=None,
        mesh_volume_mm3=None,
    ):
        self.calls.append(
            {
                "step_path": str(step_path),
                "vertices": vertices,
                "triangles": triangles,
                "mesh_volume_mm3": mesh_volume_mm3,
            }
        )
        text = Path(step_path).read_text(encoding="utf-8")
        return self.respond(text, mesh_volume_mm3)

    def close(self):
        self.closed = True


def _marker_for(stem: str) -> str:
    return f"@@marker:{stem}@@"


def _write_mini_corpus(tmp_path, stems):
    """Manifest + dummy part files; returns (config, corpus paths)."""
    module = _load_runner()
    corpus_root = tmp_path / "corpus"
    corpus_root.mkdir(parents=True, exist_ok=True)
    manifest = tmp_path / "manifest.csv"
    header = (
        "sha256,kind,size_bytes,split,reported_version,detected_version,repo,"
        "path,local_path,source_url,copies,magic_ok"
    )
    lines = [header]
    for index, stem in enumerate(stems):
        rel_path = f"corpus/{stem}.CATPart"
        (corpus_root / f"{stem}.CATPart").write_bytes(b"stub\n")
        lines.append(
            f"{index:064x},part,4,dev,,V5R19SP0HF0,mini/repo,"
            f"mini/{stem}.CATPart,{rel_path},https://example.invalid/{stem},1,yes"
        )
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    cfg = module.CorpusRunConfig(
        manifest=manifest,
        corpus_root=corpus_root,
        split="dev",
        out_jsonl=tmp_path / "out.jsonl",
        progress=False,
    )
    return cfg, corpus_root


def _scripted_emitter(refuse_on=None, fail_on=None, tuple_form=True):
    """Emitter scripted per part stem: ok / refusal / exception."""

    def emit(path):
        stem = path.stem
        if fail_on is not None and stem == fail_on:
            raise ValueError(f"boom {stem}")
        if refuse_on is not None and stem == refuse_on:
            return _FakeExport(step_text="", refusal="no-closed-shell")
        # Positively oriented tetrahedron (mesh volume +1/6 > 0).
        vertices = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        triangles = [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]
        export = _FakeExport(
            step_text=(
                f"ISO-10303-21;\n/* {_marker_for(stem)} */\nHEADER;\nENDSEC;\nDATA;\n"
                "#1 = ADVANCED_FACE('face[0] fitted rms=0 max=0',(#10),#20,.T.);\n"
                "#2 = ADVANCED_FACE('face[1] fitted rms=0 max=0',(#10),#20,.T.);\n"
                "#10 = FACE_OUTER_BOUND('',#30,.T.);\n"
                "#20 = PLANE('',#40);\n"
                "#30 = EDGE_LOOP('',());\n"
                "#40 = AXIS2_PLACEMENT_3D('',#41,#42,#43);\n"
                "#41 = CARTESIAN_POINT('',(0.,0.,0.));\n"
                "#42 = DIRECTION('',(0.,0.,1.));\n"
                "#43 = DIRECTION('',(1.,0.,0.));\n"
                "ENDSEC;\nEND-ISO-10303-21;\n"
            ),
            faces=tuple(_FakeFace() for _ in range(2)),
        )
        if tuple_form:
            return (export, vertices, triangles)
        return export

    return emit


def _ok_facts(mesh_volume_mm3, measured=None):
    """Worker facts: ``measured`` is the kernel solid volume; the
    ``mesh_volume_mm3`` field only echoes what the runner supplied."""
    if measured is None:
        measured = mesh_volume_mm3
    return {
        "n_solids": 1,
        "is_valid": True,
        "free_edges": 0,
        "volume_mm3": measured,
        "per_solid_volumes": [measured],
        "occt_statuses": [],
        "mesh_volume_mm3": mesh_volume_mm3,
        "max_vertex_dist_mm": 0.0,
    }


def _respond_ok(text, mesh_volume_mm3):
    # A real OCCT worker measures the solid volume itself, so the
    # kernel facts stay positive even when the runner supplies no mesh
    # volume (export-only emitters).
    measured = mesh_volume_mm3 if mesh_volume_mm3 is not None else 1.0 / 6.0
    return _ok_facts(mesh_volume_mm3, measured)


def _make_validator(respond):
    """Factory recording every instance for per-batch assertions."""
    instances = []

    def factory():
        validator = _ScriptedValidator(respond)
        instances.append(validator)
        return validator

    return factory, instances


def _read_rows(out_jsonl):
    return [
        json.loads(line)
        for line in out_jsonl.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _run_cli(*args):
    return subprocess.run(
        [sys.executable, str(RUNNER), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


# ---------------------------------------------------------------------------
# Selftest (the synthetic mini-corpus lives inside the runner)
# ---------------------------------------------------------------------------


def test_cli_selftest():
    proc = _run_cli("--selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


# ---------------------------------------------------------------------------
# Streaming + resume
# ---------------------------------------------------------------------------


def test_streaming_resume_is_idempotent(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1", "p2", "p3"])
    factory, instances = _make_validator(_respond_ok)
    run = module.run_corpus

    summary1 = run(module.replace(cfg, limit=2, emitter=_scripted_emitter(),
                                 validator_factory=factory))
    rows = _read_rows(cfg.out_jsonl)
    assert [row["rel_path"] for row in rows] == [
        "corpus/p1.CATPart",
        "corpus/p2.CATPart",
    ]
    assert [row["status"] for row in rows] == ["exact_ok", "exact_ok"]
    assert summary1["parts_total"] == 2
    assert len(instances) == 1 and instances[0].closed

    resume_cfg = module.replace(cfg, limit=3, resume=True,
                               emitter=_scripted_emitter(),
                               validator_factory=factory)
    summary2 = run(resume_cfg)
    rows = _read_rows(cfg.out_jsonl)
    assert len(rows) == 3
    assert len({row["part_id"] for row in rows}) == 3
    assert [row["rel_path"] for row in rows[-1:]] == ["corpus/p3.CATPart"]
    assert summary2["parts_total"] == 3
    assert abs(summary2["exact_ok_rate"] - 1.0) < 1e-9
    assert len(instances) == 2

    run(resume_cfg)
    assert len(_read_rows(cfg.out_jsonl)) == 3
    assert len(instances) == 2, "a fully resumed run must not spawn a batch validator"


def test_validator_factory_runs_once_per_batch(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["b1", "b2", "b3", "b4", "b5"])
    factory, instances = _make_validator(_respond_ok)
    module.run_corpus(
        module.replace(
            cfg,
            batch_size=2,
            emitter=_scripted_emitter(),
            validator_factory=factory,
        )
    )
    assert [len(item.calls) for item in instances] == [2, 2, 1]
    assert all(item.closed for item in instances)


def test_out_jsonl_without_resume_is_refused(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1"])
    cfg.out_jsonl.write_text("stale\n", encoding="utf-8")
    with pytest.raises(module.UsageError, match="--resume"):
        module.run_corpus(
            module.replace(cfg, emitter=_scripted_emitter(),
                           validator_factory=_make_validator(_respond_ok)[0])
        )


# ---------------------------------------------------------------------------
# Failure isolation
# ---------------------------------------------------------------------------


def test_emitter_exception_does_not_abort_the_batch(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1", "p2", "p3"])
    factory, instances = _make_validator(_respond_ok)
    summary = module.run_corpus(
        module.replace(cfg, emitter=_scripted_emitter(fail_on="p2"),
                       validator_factory=factory)
    )
    rows = _read_rows(cfg.out_jsonl)
    assert [row["status"] for row in rows] == ["exact_ok", "error", "exact_ok"]
    assert "ValueError" in rows[1]["refusal"]
    assert summary["by_status"]["error"] == 1
    assert len(instances) == 1, "one batch, one validator despite the emitter error"


def test_part_timeout_is_a_taxonomy_cause(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["slow", "fast"])
    ok_emitter = _scripted_emitter()

    def emit(path):
        if path.stem == "slow":
            time.sleep(5.0)
        return ok_emitter(path)

    taxonomy_csv = tmp_path / "taxonomy.csv"
    module.run_corpus(
        module.replace(
            cfg,
            emitter=emit,
            part_timeout_s=0.1,
            taxonomy_csv=taxonomy_csv,
            validator_factory=_make_validator(_respond_ok)[0],
        )
    )
    rows = _read_rows(cfg.out_jsonl)
    assert [row["status"] for row in rows] == ["error", "exact_ok"]
    assert rows[0]["refusal"] == "timeout: emitter exceeded 0.1s"
    with taxonomy_csv.open(newline="", encoding="utf-8") as handle:
        taxonomy = list(csv.reader(handle))
    assert ("error", "timeout", "1") in [tuple(row[:3]) for row in taxonomy[1:]]


def test_a_step_that_may_fail_does_not_end_the_part_timeout(tmp_path, monkeypatch):
    """#1288: the closing of the shells catches every ``Exception``."""
    from catpart.brep import shell_closure
    from catpart.brep.exact_types import FaceGroup

    vertices = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    group = FaceGroup(face_id=0, component_id=0, triangles=((0, 1, 2),), provenance="record")
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["slow"])
    ok_emitter = _scripted_emitter()
    monkeypatch.setattr(
        shell_closure, "_close_shells_inner", lambda *_args, **_options: time.sleep(5.0)
    )

    def emit(path):
        shell_closure.close_shells(vertices, [group])
        return ok_emitter(path)

    module.run_corpus(
        module.replace(
            cfg,
            emitter=emit,
            part_timeout_s=0.1,
            validator_factory=_make_validator(_respond_ok)[0],
        )
    )
    (row,) = _read_rows(cfg.out_jsonl)
    assert row["refusal"] == "timeout: emitter exceeded 0.1s"
    assert row["emit_ms"] < 2000.0


def test_rule3_failure_row_and_taxonomy_cause(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1"])

    def respond(text, mesh_volume_mm3):
        facts = _ok_facts(mesh_volume_mm3)
        facts["max_vertex_dist_mm"] = 0.5
        return facts

    module.run_corpus(
        module.replace(cfg, emitter=_scripted_emitter(),
                       validator_factory=_make_validator(respond)[0])
    )
    row = _read_rows(cfg.out_jsonl)[0]
    assert row["status"] == "validation_failed"
    assert row["refusal"].startswith("rule3:")
    assert row["max_vertex_dist_mm"] == 0.5
    assert row["rule3_ok"] is False and row["rule2_ok"] is True


def test_validation_failed_row_carries_occt_status(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1"])

    def respond(text, mesh_volume_mm3):
        facts = _ok_facts(mesh_volume_mm3)
        facts["is_valid"] = False
        facts["occt_statuses"] = ["BRepCheck_UnorientableShape"]
        return facts

    module.run_corpus(
        module.replace(cfg, emitter=_scripted_emitter(),
                       validator_factory=_make_validator(respond)[0])
    )
    row = _read_rows(cfg.out_jsonl)[0]
    assert row["status"] == "validation_failed"
    assert row["occt_statuses"] == ["BRepCheck_UnorientableShape"]


def test_validation_failed_row_carries_brepcheck_census(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1"])
    taxonomy = tmp_path / "taxonomy.csv"

    def respond(text, mesh_volume_mm3):
        facts = _ok_facts(mesh_volume_mm3)
        facts["n_solids"] = 2
        facts["is_valid"] = False
        facts["volume_mm3"] = -5.0
        facts["per_solid_volumes"] = [-2.0, -3.0]
        facts["occt_statuses"] = ["BRepCheck_InvalidWire"]
        facts["brepcheck_statuses"] = []
        facts["brepcheck_source"] = "wire-census"
        facts["brepcheck_bad_wires"] = 7
        facts["brepcheck_seam_edges"] = 4
        facts["brepcheck_wires"] = [
            {
                "face": 2,
                "wire": 0,
                "edges": 5,
                "order_bad": True,
                "self_intersection": False,
                "small": False,
                "statuses": ["BRepCheck_InvalidWire"],
            }
        ]
        return facts

    module.run_corpus(
        module.replace(
            cfg,
            emitter=_scripted_emitter(),
            validator_factory=_make_validator(respond)[0],
            taxonomy_csv=taxonomy,
        )
    )
    row = _read_rows(cfg.out_jsonl)[0]
    assert row["status"] == "validation_failed"
    assert row["brepcheck_source"] == "wire-census"
    assert row["brepcheck_bad_wires"] == 7
    assert row["brepcheck_seam_edges"] == 4
    assert row["brepcheck_wires"][0]["face"] == 2
    assert row["per_solid_volumes"] == [-2.0, -3.0]
    assert "brepcheck=wire-census:bad_wires=7,seam_edges=4" in row["refusal"]
    with taxonomy.open(newline="", encoding="utf-8") as handle:
        table = list(csv.reader(handle))
    assert ("validation_failed", "BRepCheck_InvalidWire", "1") in [
        tuple(row[:3]) for row in table[1:]
    ]


def test_export_only_emitter_skips_rule3_numbers(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1"])
    module.run_corpus(
        module.replace(
            cfg,
            emitter=_scripted_emitter(tuple_form=False),
            validator_factory=_make_validator(_respond_ok)[0],
        )
    )
    row = _read_rows(cfg.out_jsonl)[0]
    assert row["status"] == "exact_ok"
    assert row["mesh_volume_mm3"] is None
    assert row["rel_volume_err"] is None


def test_tuple_emitter_with_zero_mesh_volume_is_refused(tmp_path):
    """Only the export-only form opts out; a tuple with a 0.0 mesh fails."""
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1"])

    def respond_zero(text, mesh_volume_mm3):
        return _ok_facts(0.0, measured=1.0 / 6.0)

    module.run_corpus(
        module.replace(
            cfg,
            emitter=_scripted_emitter(),
            validator_factory=_make_validator(respond_zero)[0],
        )
    )
    row = _read_rows(cfg.out_jsonl)[0]
    assert row["status"] == "validation_failed"
    assert row["rule3_ok"] is False and row["rel_volume_err"] is None
    assert row["refusal"].startswith("rule3:")


def test_tuple_emitter_without_mesh_is_refused(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1"])

    def export_only_tuple(path):
        return _scripted_emitter()(path)[0], None, None

    module.run_corpus(
        module.replace(
            cfg,
            emitter=export_only_tuple,
            validator_factory=_make_validator(_respond_ok)[0],
        )
    )
    row = _read_rows(cfg.out_jsonl)[0]
    assert row["status"] == "validation_failed"
    assert row["rule3_ok"] is False
    assert row["refusal"].startswith("rule3:")


def test_fallback_metric_export_only_skips_rule3(tmp_path):
    """The runner-side fallback mirrors the delegated metric's opt-out."""
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1"])
    module.run_corpus(
        module.replace(
            cfg,
            emitter=_scripted_emitter(tuple_form=False),
            validator_factory=_make_validator(_respond_ok)[0],
            validate_module=None,
        )
    )
    row = _read_rows(cfg.out_jsonl)[0]
    assert row["status"] == "exact_ok"
    assert row["mesh_volume_mm3"] is None
    assert row["rel_volume_err"] is None


# ---------------------------------------------------------------------------
# Manifest filtering
# ---------------------------------------------------------------------------


def test_manifest_filters_split_and_kind(tmp_path):
    module = _load_runner()
    corpus_root = tmp_path / "corpus"
    corpus_root.mkdir(parents=True)
    manifest = tmp_path / "manifest.csv"
    header = (
        "sha256,kind,size_bytes,split,reported_version,detected_version,repo,"
        "path,local_path,source_url,copies,magic_ok"
    )
    rows = [
        f"{i:064x},{kind},4,{split},,V5R19SP0HF0,mini/repo,mini/x.CATPart,"
        f"corpus/{stem}.CATPart,https://example.invalid/,1,yes"
        for i, (stem, kind, split) in enumerate(
            [
                ("keep1", "part", "dev"),
                ("skip-product", "product", "dev"),
                ("skip-heldout", "part", "held-out"),
                ("keep2", "part", "dev"),
            ]
        )
    ]
    for stem in ("keep1", "keep2", "skip-product", "skip-heldout"):
        (corpus_root / f"{stem}.CATPart").write_bytes(b"stub\n")
    manifest.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    cfg = module.CorpusRunConfig(
        manifest=manifest,
        corpus_root=corpus_root,
        split="dev",
        out_jsonl=tmp_path / "out.jsonl",
        emitter=_scripted_emitter(),
        validator_factory=_make_validator(_respond_ok)[0],
        progress=False,
    )
    module.run_corpus(cfg)
    kept = [Path(row["rel_path"]).stem for row in _read_rows(cfg.out_jsonl)]
    assert kept == ["keep1", "keep2"]


# ---------------------------------------------------------------------------
# Taxonomy CSV + summary JSON
# ---------------------------------------------------------------------------


def test_taxonomy_csv_arithmetic(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["ok1", "ok2", "refused", "bad"])

    def respond(text, mesh_volume_mm3):
        if _marker_for("bad") in text:
            facts = _ok_facts(mesh_volume_mm3)
            facts["is_valid"] = False
            facts["occt_statuses"] = ["BRepCheck_UnorientableShape"]
            return facts
        return _ok_facts(mesh_volume_mm3)

    taxonomy_csv = tmp_path / "taxonomy.csv"
    module.run_corpus(
        module.replace(
            cfg,
            emitter=_scripted_emitter(refuse_on="refused"),
            validator_factory=_make_validator(respond)[0],
            taxonomy_csv=taxonomy_csv,
        )
    )
    with taxonomy_csv.open(newline="", encoding="utf-8") as handle:
        table = list(csv.reader(handle))
    assert table[0] == ["status", "primary_cause", "count", "pct", "sample_part_ids"]
    got = [(row[0], row[1], int(row[2]), float(row[3])) for row in table[1:]]
    # Sorted by count descending; ties broken by (status, primary_cause).
    assert got == [
        ("exact_ok", "exact_ok", 2, 50.0),
        ("emitter_refused", "no-closed-shell", 1, 25.0),
        ("validation_failed", "BRepCheck_UnorientableShape", 1, 25.0),
    ]
    assert sum(item[2] for item in got) == 4
    for row, source in zip(table[1:], got):
        assert abs(source[3] - source[2] / 4 * 100.0) < 1e-4
        assert all(part_id for part_id in row[4].split(";"))


def test_summary_json_content(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1", "p2"])
    summary_json = tmp_path / "summary.json"
    summary = module.run_corpus(
        module.replace(cfg, emitter=_scripted_emitter(),
                       validator_factory=_make_validator(_respond_ok)[0],
                       summary_json=summary_json)
    )
    stored = json.loads(summary_json.read_text(encoding="utf-8"))
    assert stored == summary
    assert stored["parts_total"] == 2
    assert stored["by_status"]["exact_ok"] == 2
    assert stored["rates"]["exact_ok"] == 1.0
    assert stored["by_surface"] == {"PLANE": 4}
    assert stored["by_provenance"] == {"fitted": 4}
    assert stored["config"]["split"] == "dev"
    assert stored["wall_ms"] > 0


# ---------------------------------------------------------------------------
# Structural guard (heldout-v2 must never be opened)
# ---------------------------------------------------------------------------


def test_guard_rejects_heldout_v2_markers():
    module = _load_runner()
    for probe in ("heldout-v2", "heldout_v2", "/data/heldout_v2_backup/m.csv"):
        with pytest.raises(module.GuardRefused):
            module._ensure_no_heldout_v2(probe)
    with pytest.raises(module.GuardRefused):
        module._ensure_split_allowed("heldout-v2")
    with pytest.raises(module.GuardRefused):
        module._ensure_split_allowed("heldout_v2")
    assert module._ensure_split_allowed("dev") == "dev"
    assert module._ensure_split_allowed("heldout-v1") == "held-out"


def test_cli_rejects_heldout_v2_split(tmp_path):
    out_jsonl = tmp_path / "out.jsonl"
    proc = _run_cli("--split", "heldout-v2", "--out-jsonl", str(out_jsonl))
    assert proc.returncode == 2
    assert "structural guard" in proc.stderr


def test_cli_rejects_heldout_v2_manifest_path(tmp_path):
    # A tmp_path file *named* like the v2 manifest: the guard must fire
    # before the filesystem is ever touched (the real heldout-v2
    # manifest is never referenced by these tests).
    decoy = tmp_path / "heldout-v2-manifest.csv"
    decoy.write_text("sha256,kind,size_bytes,split,reported_version,"
                     "detected_version,repo,path,local_path,source_url,copies,magic_ok\n",
                     encoding="utf-8")
    out_jsonl = tmp_path / "out.jsonl"
    proc = _run_cli("--manifest", str(decoy), "--out-jsonl", str(out_jsonl))
    assert proc.returncode == 2
    assert "structural guard" in proc.stderr


# ---------------------------------------------------------------------------
# CLI usage errors
# ---------------------------------------------------------------------------


def test_cli_requires_out_jsonl():
    proc = _run_cli()
    assert proc.returncode == 2
    assert "--out-jsonl" in proc.stderr


def test_cli_rejects_negative_part_timeout(tmp_path):
    proc = _run_cli(
        "--out-jsonl", str(tmp_path / "out.jsonl"), "--part-timeout-s", "-1"
    )
    assert proc.returncode == 2
    assert "--part-timeout-s" in proc.stderr


def test_cli_rejects_multiple_workers(tmp_path):
    module = _load_runner()
    out_jsonl = tmp_path / "out.jsonl"
    proc = _run_cli("--workers", "4", "--out-jsonl", str(out_jsonl))
    assert proc.returncode == 2
    assert "sequential" in proc.stderr
    cfg, _ = _write_mini_corpus(tmp_path / "w", ["p1"])
    with pytest.raises(module.UsageError, match="sequential"):
        module.run_corpus(
            module.replace(cfg, workers=4, emitter=_scripted_emitter(),
                           validator_factory=_make_validator(_respond_ok)[0])
        )


# ---------------------------------------------------------------------------
# Delegation to the cp-00 metric module
# ---------------------------------------------------------------------------


class _StubValidation:
    def __init__(self, payload):
        self._payload = payload

    def to_dict(self):
        return dict(self._payload)


def test_delegation_normalizes_solid_validation(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1", "p2"])
    factory, instances = _make_validator(_respond_ok)
    calls = []

    def stub(validator, step_path, vertices=None, triangles=None,
             mesh_volume_mm3=None, chord_tol=1e-4,
             allow_missing_rule3=False):
        calls.append(
            {
                "validator": validator,
                "step_path": step_path,
                "vertices": vertices,
                "mesh_volume_mm3": mesh_volume_mm3,
                "chord_tol": chord_tol,
                "allow_missing_rule3": allow_missing_rule3,
            }
        )
        payload = {
            "ok": True,
            "rule1_ok": True,
            "rule2_ok": True,
            "rule3_ok": True,
            "n_solids": 1,
            "n_faces": 2,
            "by_surface": {"PLANE": 2},
            "by_provenance": {"fitted": 2},
            "is_valid": True,
            "free_edges": 0,
            "volume_mm3": mesh_volume_mm3,
            "mesh_volume_mm3": mesh_volume_mm3,
            "rel_volume_err": 0.0,
            "max_vertex_dist_mm": 0.0,
            "occt_statuses": ["BRepCheck_NoError"],
            "refusal": None,
            "elapsed_ms": 5.0,
        }
        return _StubValidation(payload)

    stub_module = SimpleNamespace(validate_exact_step=stub)
    summary = module.run_corpus(
        module.replace(cfg, emitter=_scripted_emitter(),
                       validator_factory=factory, validate_module=stub_module)
    )
    assert len(calls) == 2
    assert calls[0]["validator"] is instances[0]
    assert calls[0]["mesh_volume_mm3"] is not None
    assert calls[0]["chord_tol"] == pytest.approx(1e-6)
    assert calls[0]["allow_missing_rule3"] is False
    rows = _read_rows(cfg.out_jsonl)
    assert [row["status"] for row in rows] == ["exact_ok", "exact_ok"]
    assert rows[0]["occt_statuses"] == ["BRepCheck_NoError"]
    assert rows[0]["validate_ms"] == 5.0
    assert rows[0]["n_faces"] == 2
    assert summary["by_surface"] == {"PLANE": 4}

    def failing_stub(validator, step_path, **kwargs):
        payload = {
            "ok": False,
            "rule1_ok": True,
            "rule2_ok": False,
            "rule3_ok": False,
            "n_solids": 0,
            "n_faces": 2,
            "by_surface": {},
            "by_provenance": {},
            "is_valid": False,
            "free_edges": 2,
            "volume_mm3": None,
            "mesh_volume_mm3": None,
            "rel_volume_err": None,
            "max_vertex_dist_mm": None,
            "occt_statuses": [],
            "refusal": "rule2: solids=0 valid=False free_edges=2 "
                       "volume=None statuses=[]",
            "elapsed_ms": 1.0,
        }
        return _StubValidation(payload)

    cfg2, _ = _write_mini_corpus(tmp_path / "second", ["q1"])
    module.run_corpus(
        module.replace(
            cfg2,
            emitter=_scripted_emitter(),
            validator_factory=_make_validator(_respond_ok)[0],
            validate_module=SimpleNamespace(validate_exact_step=failing_stub),
        )
    )
    row = _read_rows(cfg2.out_jsonl)[0]
    assert row["status"] == "validation_failed"
    assert row["refusal"].startswith("rule2:")


def test_delegation_passes_brepcheck_diagnostics(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1"])

    def stub(validator, step_path, vertices=None, triangles=None,
             mesh_volume_mm3=None, chord_tol=1e-4,
             allow_missing_rule3=False, diagnostics=None):
        if diagnostics is not None:
            diagnostics.update(
                {
                    "brepcheck_statuses": (),
                    "brepcheck_source": "wire-census",
                    "brepcheck_bad_wires": 9,
                    "brepcheck_seam_edges": 2,
                    "brepcheck_wires": (),
                    "per_solid_volumes": (-1.0, -2.0),
                }
            )
        return _StubValidation(
            {
                "ok": False,
                "rule1_ok": True,
                "rule2_ok": False,
                "rule3_ok": False,
                "n_solids": 2,
                "n_faces": 2,
                "by_surface": {"PLANE": 2},
                "by_provenance": {"fitted": 2},
                "is_valid": False,
                "free_edges": 0,
                "volume_mm3": -3.0,
                "mesh_volume_mm3": 1.0,
                "rel_volume_err": None,
                "max_vertex_dist_mm": None,
                "occt_statuses": ["BRepCheck_InvalidWire"],
                "refusal": "rule2: solids=2 valid=False",
                "elapsed_ms": 1.0,
            }
        )

    module.run_corpus(
        module.replace(
            cfg,
            emitter=_scripted_emitter(),
            validator_factory=_make_validator(_respond_ok)[0],
            validate_module=SimpleNamespace(validate_exact_step=stub),
        )
    )
    row = _read_rows(cfg.out_jsonl)[0]
    assert row["status"] == "validation_failed"
    assert row["brepcheck_source"] == "wire-census"
    assert row["brepcheck_bad_wires"] == 9
    assert row["brepcheck_seam_edges"] == 2
    assert row["per_solid_volumes"] == [-1.0, -2.0]


def test_runner_serializes_the_applied_planar_volume_tolerance(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1"])
    module.run_corpus(
        module.replace(cfg, emitter=_scripted_emitter(),
                       validator_factory=_make_validator(_respond_ok)[0])
    )
    row = _read_rows(cfg.out_jsonl)[0]
    assert row["status"] == "exact_ok"
    assert row["volume_tol_rel"] == 1e-6


def test_runner_serializes_the_applied_curved_volume_tolerance(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1"])

    def emit(path):
        vertices = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        triangles = [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]
        export = _FakeExport(
            step_text=(
                "ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\n"
                "#1 = ADVANCED_FACE('face[0] fitted rms=0 max=0',(#10),#20,.T.);\n"
                "#10 = FACE_OUTER_BOUND('',#30,.T.);\n"
                "#20 = CYLINDRICAL_SURFACE('',#40,5.);\n"
                "#30 = EDGE_LOOP('',());\n"
                "#40 = AXIS2_PLACEMENT_3D('',#41,#42,#43);\n"
                "#41 = CARTESIAN_POINT('',(0.,0.,0.));\n"
                "#42 = DIRECTION('',(0.,0.,1.));\n"
                "#43 = DIRECTION('',(1.,0.,0.));\n"
                "ENDSEC;\nEND-ISO-10303-21;\n"
            ),
            faces=(_FakeFace(entity="CYLINDRICAL_SURFACE"),),
            chord_vol_tol_rel=1e-3,
        )
        return export, vertices, triangles

    module.run_corpus(
        module.replace(cfg, emitter=emit,
                       validator_factory=_make_validator(_respond_ok)[0])
    )
    row = _read_rows(cfg.out_jsonl)[0]
    assert row["volume_tol_rel"] == 1e-3


def test_validator_timeout_s_cli_and_default_factory(tmp_path):
    module = _load_runner()
    # CLI rejects non-positive validator timeouts.
    for bad in ("0", "-5"):
        proc = _run_cli(
            "--out-jsonl", str(tmp_path / "out.jsonl"), "--validator-timeout-s", bad
        )
        assert proc.returncode == 2
        assert "--validator-timeout-s" in proc.stderr

    # _config_from_args captures --validator-timeout-s.
    args = module._build_parser().parse_args(
        ["--out-jsonl", str(tmp_path / "out.jsonl"), "--validator-timeout-s", "120"]
    )
    cfg = module._config_from_args(args)
    assert cfg.validator_timeout_s == 120.0

    # _default_validator_factory passes timeout_s into PersistentOCCTValidator.
    captured = {}

    class _FakePersistent:
        def __init__(self, occ_python, timeout_s=60.0):
            captured["occ_python"] = occ_python
            captured["timeout_s"] = timeout_s

    factory = module._default_validator_factory(
        Path("/fake/python"),
        SimpleNamespace(PersistentOCCTValidator=_FakePersistent),
        timeout_s=180.0,
    )
    factory()
    assert captured == {"occ_python": "/fake/python", "timeout_s": 180.0}

    # Summary JSON records validator_timeout_s.
    mini_cfg, _ = _write_mini_corpus(tmp_path / "run", ["p1"])
    summary = module.run_corpus(
        module.replace(
            mini_cfg,
            validator_timeout_s=90.0,
            emitter=_scripted_emitter(),
            validator_factory=_make_validator(_respond_ok)[0],
        )
    )
    assert summary["config"]["validator_timeout_s"] == 90.0


def test_primary_cause_separates_worker_timeout_from_worker_crash(tmp_path):
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["slow", "crash"])
    taxonomy_csv = tmp_path / "taxonomy.csv"

    def respond(text, mesh_volume_mm3):
        if _marker_for("slow") in text:
            return {
                "worker_pid": None,
                "error_kind": "worker_timeout",
                "error": "worker_timeout: worker restart after timeout (60s); stderr tail: <none>",
            }
        return {
            "worker_pid": None,
            "error_kind": "worker_crash",
            "error": "worker_crash: worker restart after crash (exit -9); stderr tail: <none>",
        }

    module.run_corpus(
        module.replace(
            cfg,
            emitter=_scripted_emitter(),
            validator_factory=_make_validator(respond)[0],
            taxonomy_csv=taxonomy_csv,
        )
    )
    with taxonomy_csv.open(newline="", encoding="utf-8") as handle:
        table = list(csv.reader(handle))
    causes = {(row[0], row[1], int(row[2])) for row in table[1:]}
    assert ("validation_failed", "worker_timeout", 1) in causes
    assert ("validation_failed", "worker_crash", 1) in causes


def test_validation_fallback_recovers_rule2_rule3_and_worker_timeout(tmp_path):
    """Rule 2, Rule 3, and worker-timeout failures fall back to stored/framed solids
    while keeping original mesh inputs for Rule 3."""
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["r2_part", "r3_part", "wt_part"])

    orig_vertices = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    orig_triangles = [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]

    def _step(marker):
        return (
            f"ISO-10303-21;\n/* {marker} */\nHEADER;\nENDSEC;\nDATA;\n"
            "#1 = ADVANCED_FACE('face[0] fitted rms=0 max=0',(#10),#20,.T.);\n"
            "#10 = FACE_OUTER_BOUND('',#30,.T.);\n"
            "#20 = PLANE('',#40);\n"
            "#30 = EDGE_LOOP('',());\n"
            "#40 = AXIS2_PLACEMENT_3D('',#41,#42,#43);\n"
            "#41 = CARTESIAN_POINT('',(0.,0.,0.));\n"
            "#42 = DIRECTION('',(0.,0.,1.));\n"
            "#43 = DIRECTION('',(1.,0.,0.));\n"
            "ENDSEC;\nEND-ISO-10303-21;\n"
        )

    def primary_emitter(path):
        return (
            _FakeExport(step_text=_step(f"primary:{path.stem}"), faces=(_FakeFace(),)),
            orig_vertices,
            orig_triangles,
        )

    fallback_calls = []

    def fallback_emitter(path):
        fallback_calls.append(path.stem)
        export = _FakeExport(
            step_text=_step(f"fallback:{path.stem}"),
            faces=(_FakeFace(provenance="decoded"),),
        )
        export.metadata = {"road": "stored_solids"}
        return export, orig_vertices, orig_triangles

    def respond(text, mesh_volume_mm3):
        if "fallback:" in text:
            return _ok_facts(mesh_volume_mm3)
        if "primary:r2_part" in text:
            facts = _ok_facts(mesh_volume_mm3)
            facts["is_valid"] = False
            facts["occt_statuses"] = ["BRepCheck_InvalidWire"]
            return facts
        if "primary:r3_part" in text:
            facts = _ok_facts(mesh_volume_mm3)
            facts["max_vertex_dist_mm"] = 5.0
            return facts
        if "primary:wt_part" in text:
            return {"worker_pid": None, "error": "worker restart after timeout/crash; stderr tail: <none>"}
        return _ok_facts(mesh_volume_mm3)

    factory, instances = _make_validator(respond)
    summary = module.run_corpus(
        module.replace(
            cfg,
            emitter=primary_emitter,
            fallback_emitter=fallback_emitter,
            validator_factory=factory,
        )
    )

    rows = _read_rows(cfg.out_jsonl)
    assert [row["status"] for row in rows] == ["exact_ok", "exact_ok", "exact_ok"]
    assert summary["by_status"]["exact_ok"] == 3
    assert fallback_calls == ["r2_part", "r3_part", "wt_part"]
    # Every fallback validation received the original mesh vertices, triangles, and volume.
    calls = instances[0].calls
    assert len(calls) == 6
    for fb_call in calls[1::2]:
        assert fb_call["vertices"] == orig_vertices
        assert fb_call["triangles"] == orig_triangles
        assert abs(fb_call["mesh_volume_mm3"] - 1.0 / 6.0) < 1e-12


def test_validation_fallback_skips_rule1_and_stored_road_and_preserves_primary_failure(tmp_path):
    """Fallback does not run on Rule 1 failure or already-stored solids, and
    preserves primary failure diagnostics if fallback validation also fails."""
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["r1_part", "already_stored", "both_fail"])

    orig_vertices = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    orig_triangles = [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]

    def primary_emitter(path):
        stem = path.stem
        if stem == "r1_part":
            export = _FakeExport(step_text="ISO-10303-21;\nEND-ISO-10303-21;\n", faces=())
        else:
            export = _FakeExport(
                step_text=(
                    f"ISO-10303-21;\n/* primary:{stem} */\nHEADER;\nENDSEC;\nDATA;\n"
                    "#1 = ADVANCED_FACE('face[0] fitted rms=0 max=0',(#10),#20,.T.);\n"
                    "#10 = FACE_OUTER_BOUND('',#30,.T.);\n"
                    "#20 = PLANE('',#40);\n"
                    "#30 = EDGE_LOOP('',());\n"
                    "#40 = AXIS2_PLACEMENT_3D('',#41,#42,#43);\n"
                    "#41 = CARTESIAN_POINT('',(0.,0.,0.));\n"
                    "#42 = DIRECTION('',(0.,0.,1.));\n"
                    "#43 = DIRECTION('',(1.,0.,0.));\n"
                    "ENDSEC;\nEND-ISO-10303-21;\n"
                ),
                faces=(_FakeFace(),),
            )
            if stem == "already_stored":
                export.metadata = {"road": "stored_solids"}
        return export, orig_vertices, orig_triangles

    fallback_calls = []

    def fallback_emitter(path):
        fallback_calls.append(path.stem)
        return (
            _FakeExport(
                step_text=(
                    f"ISO-10303-21;\n/* fallback:{path.stem} */\nHEADER;\nENDSEC;\nDATA;\n"
                    "#1 = ADVANCED_FACE('face[0] decoded rms=0 max=0',(#10),#20,.T.);\n"
                    "#10 = FACE_OUTER_BOUND('',#30,.T.);\n"
                    "#20 = PLANE('',#40);\n"
                    "#30 = EDGE_LOOP('',());\n"
                    "#40 = AXIS2_PLACEMENT_3D('',#41,#42,#43);\n"
                    "#41 = CARTESIAN_POINT('',(0.,0.,0.));\n"
                    "#42 = DIRECTION('',(0.,0.,1.));\n"
                    "#43 = DIRECTION('',(1.,0.,0.));\n"
                    "ENDSEC;\nEND-ISO-10303-21;\n"
                ),
                faces=(_FakeFace(provenance="decoded"),),
            ),
            orig_vertices,
            orig_triangles,
        )

    def respond(text, mesh_volume_mm3):
        facts = _ok_facts(mesh_volume_mm3)
        facts["is_valid"] = False
        facts["occt_statuses"] = (
            ["BRepCheck_UnorientableShape"] if "primary:" in text else ["BRepCheck_InvalidWire"]
        )
        return facts

    factory, _instances = _make_validator(respond)
    module.run_corpus(
        module.replace(
            cfg,
            emitter=primary_emitter,
            fallback_emitter=fallback_emitter,
            validator_factory=factory,
        )
    )

    rows = _read_rows(cfg.out_jsonl)
    assert [row["status"] for row in rows] == [
        "validation_failed",
        "validation_failed",
        "validation_failed",
    ]
    assert fallback_calls == ["both_fail"]
    # Primary diagnostics preserved when fallback also fails.
    assert rows[2]["occt_statuses"] == ["BRepCheck_UnorientableShape"]


def _mesh_and_stored_solid(tmp_path, metadata, road, fallback_ok):
    """The row of a part that has a fitted mesh solid and a stored one, and the calls."""
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["part"])
    vertices = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    triangles = [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]
    called = []

    def _export(provenance, extra):
        export = _FakeExport(
            step_text=(
                f"ISO-10303-21;\n/* {provenance} */\nHEADER;\nENDSEC;\nDATA;\n"
                f"#1 = ADVANCED_FACE('face[0] {provenance} rms=0 max=0',(#10),#20,.T.);\n"
                "#10 = FACE_OUTER_BOUND('',#30,.T.);\n"
                "#20 = PLANE('',#40);\n"
                "#30 = EDGE_LOOP('',());\n"
                "#40 = AXIS2_PLACEMENT_3D('',#41,#42,#43);\n"
                "#41 = CARTESIAN_POINT('',(0.,0.,0.));\n"
                "#42 = DIRECTION('',(0.,0.,1.));\n"
                "#43 = DIRECTION('',(1.,0.,0.));\n"
                "ENDSEC;\nEND-ISO-10303-21;\n"
            ),
            faces=(_FakeFace(provenance=provenance),),
        )
        export.metadata = extra
        return export, vertices, triangles

    def fallback_emitter(path):
        called.append(path.stem)
        return _export("decoded", {"road": road})

    def respond(text, mesh_volume_mm3):
        facts = _ok_facts(mesh_volume_mm3)
        if "/* decoded */" in text and not fallback_ok:
            facts["is_valid"] = False
            facts["occt_statuses"] = ["BRepCheck_InvalidWire"]
        return facts

    factory, _instances = _make_validator(respond)
    module.run_corpus(
        module.replace(
            cfg,
            emitter=lambda _path: _export("fitted", metadata),
            fallback_emitter=fallback_emitter,
            validator_factory=factory,
        )
    )

    (row,) = _read_rows(cfg.out_jsonl)
    return row, called


@pytest.mark.parametrize(
    ("metadata", "road", "fallback_ok", "calls", "kept"),
    [
        ({"edges_on_patch": 1, "far_edges": 0}, "stored_solids", True, 1, "decoded"),
        ({"edges_on_patch": 0, "far_edges": 2}, "framed_solids", True, 1, "decoded"),
        ({"edges_on_patch": 1, "far_edges": 0}, "stored_solids", False, 1, "fitted"),
        ({"edges_on_patch": 1, "far_edges": 0}, None, True, 1, "fitted"),
        ({}, "stored_solids", True, 0, "fitted"),
    ],
)
def test_a_solid_whose_edges_left_a_face_yields_to_the_stored_one(
    tmp_path, metadata, road, fallback_ok, calls, kept
):
    """#1895: the stored solid wins only when it validates; the part stays exact."""
    row, called = _mesh_and_stored_solid(tmp_path, metadata, road, fallback_ok)
    assert row["status"] == "exact_ok"
    assert len(called) == calls
    assert row["by_provenance"] == {kept: 1}


@pytest.mark.parametrize(
    ("mesh", "stored", "road", "fallback_ok", "calls", "kept"),
    [
        ((1, 1), (0, 0), "stored_solids", True, 1, "decoded"),
        ((0, 3), (0, 0), "framed_solids", True, 1, "decoded"),
        ((2, 9), (2, 9), "stored_solids", True, 1, "decoded"),
        ((1, 1), (0, 0), "stored_solids", False, 1, "fitted"),
        ((1, 9), (2, 2), "stored_solids", True, 1, "fitted"),
        ((1, 1), (0, 0), None, True, 1, "fitted"),
        ((1, 1), ValueError, "stored_solids", True, 1, "fitted"),
        ((0, 0), (0, 0), "stored_solids", True, 0, "fitted"),
        (ValueError, (0, 0), "stored_solids", True, 0, "fitted"),
    ],
)
def test_a_solid_whose_edges_touch_yields_to_a_stored_one_that_has_no_more(
    tmp_path, monkeypatch, mesh, stored, road, fallback_ok, calls, kept
):
    """#1853: the part stays exact, also when the search cannot read a solid."""

    def count(text):
        found = mesh if "/* fitted */" in text else stored
        if found is ValueError:
            raise found
        return found

    monkeypatch.setattr("catpart.brep.solid_contacts.count_contacts", count)
    row, called = _mesh_and_stored_solid(tmp_path, {}, road, fallback_ok)
    assert row["status"] == "exact_ok"
    assert len(called) == calls
    assert row["by_provenance"] == {kept: 1}


def test_runner_leaves_a_loose_open_sheet_out_of_the_rule3_volume(tmp_path):
    # A 10 mm box and, apart from it, one triangle that closes nothing (D2).
    module = _load_runner()
    cfg, _ = _write_mini_corpus(tmp_path, ["p1"])
    vertices = [[10.0 * x, 10.0 * y, 10.0 * z] for x in (0, 1) for y in (0, 1) for z in (0, 1)]
    triangles = []
    for face in "0132 4675 0451 2376 0264 1573".split():
        a, b, c, d = map(int, face)
        triangles += [[a, b, c], [a, c, d]]
    vertices += [[40.0, 0.0, 0.0], [50.0, 0.0, 0.0], [40.0, 10.0, 5.0]]
    triangles.append([8, 9, 10])
    plain = _scripted_emitter()

    def emit(path):
        return (plain(path)[0], vertices, triangles)

    factory, instances = _make_validator(_respond_ok)
    module.run_corpus(module.replace(cfg, emitter=emit, validator_factory=factory))
    row = _read_rows(cfg.out_jsonl)[0]
    assert instances[0].calls[0]["mesh_volume_mm3"] == pytest.approx(1000.0)
    assert row["open_sheets_omitted"] == 1
