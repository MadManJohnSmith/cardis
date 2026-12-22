"""Dyn-125 preflight checks are corpus-free and reject unsafe resumes."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "run_exact_step_dyn125_dev.py"


def _load_preflight():
    spec = importlib.util.spec_from_file_location("dyn125_preflight_under_test", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _row(part_id: str, path: str) -> dict[str, object]:
    return {
        "part_id": part_id,
        "split": "dev",
        "rel_path": path,
        "status": "exact_ok",
        "refusal": None,
        "rule1_ok": True,
        "rule2_ok": True,
        "rule3_ok": True,
        "volume_mm3": 10.0,
        "mesh_volume_mm3": 10.0,
        "rel_volume_err": 0.0,
        "max_vertex_dist_mm": 0.0,
        "volume_tol_rel": 1e-6,
        "emit_ms": 1.0,
        "validate_ms": 2.0,
        "rss_mb": 10.0,
    }


def test_resume_validator_accepts_a_valid_manifest_prefix(tmp_path: Path):
    preflight = _load_preflight()
    manifest = [
        {"sha256": f"{i:064x}", "local_path": f"corpus/org/{i}.CATPart"}
        for i in range(2)
    ]
    output = tmp_path / "rows.jsonl"
    output.write_text(
        "".join(json.dumps(_row(row["sha256"], row["local_path"])) + "\n" for row in manifest[:1]),
        encoding="utf-8",
    )
    rows = preflight.validate_resume_jsonl(output, manifest)
    assert len(rows) == 1


def test_resume_validator_rejects_bad_json_duplicate_or_missing_tolerance(tmp_path: Path):
    preflight = _load_preflight()
    manifest = [
        {"sha256": f"{i:064x}", "local_path": f"corpus/org/{i}.CATPart"}
        for i in range(2)
    ]
    output = tmp_path / "rows.jsonl"
    first = _row(manifest[0]["sha256"], manifest[0]["local_path"])
    output.write_text("{broken}\n", encoding="utf-8")
    try:
        preflight.validate_resume_jsonl(output, manifest)
    except preflight.PreflightError as exc:
        assert "invalid JSON" in str(exc)
    else:
        raise AssertionError("invalid JSON must fail preflight")

    first["volume_tol_rel"] = None
    output.write_text(json.dumps(first) + "\n", encoding="utf-8")
    try:
        preflight.validate_resume_jsonl(output, manifest)
    except preflight.PreflightError as exc:
        assert "without a tolerance" in str(exc)
    else:
        raise AssertionError("missing Rule 3 tolerance must fail preflight")


def test_progress_log_must_match_jsonl_in_order(tmp_path: Path):
    preflight = _load_preflight()
    rows = [
        _row("a" * 64, "corpus/org/a.CATPart"),
        _row("b" * 64, "corpus/org/b.CATPart"),
    ]
    log = tmp_path / "run.log"
    log.write_text(
        "[1/2] batch 1 aaaaaaaaaaaa exact_ok\n"
        "[2/2] batch 1 bbbbbbbbbbbb exact_ok\n",
        encoding="utf-8",
    )
    preflight.validate_progress_log(log, rows)
    log.write_text(
        "[1/2] batch 1 bbbbbbbbbbbb exact_ok\n"
        "[2/2] batch 1 aaaaaaaaaaaa exact_ok\n",
        encoding="utf-8",
    )
    try:
        preflight.validate_progress_log(log, rows)
    except preflight.PreflightError as exc:
        assert "does not map 1:1" in str(exc)
    else:
        raise AssertionError("misordered progress log must fail preflight")


def test_command_is_fixed_to_dev_and_resume_mode_is_explicit(tmp_path: Path):
    preflight = _load_preflight()
    args = type(
        "Args",
        (),
        {
            "mode": "continue",
            "manifest": ROOT / "manifests" / "corpus-manifest.csv",
            "corpus_root": tmp_path,
            "out_jsonl": tmp_path / "dev-parts.jsonl",
            "run_dir": tmp_path,
            "occ_python": tmp_path / "occ-python",
        },
    )()
    command = preflight._command(args)
    assert command[2:4] == ["--split", "dev"]
    assert "--resume" in command
    assert "--limit" not in command and "--offset" not in command
    args.mode = "fresh"
    assert "--resume" not in preflight._command(args)


def test_fresh_mode_refuses_any_existing_run_artifact(tmp_path: Path):
    preflight = _load_preflight()
    args = type("Args", (), {"mode": "fresh", "run_dir": tmp_path, "out_jsonl": tmp_path / "dev-parts.jsonl"})()
    preflight._validate_output_mode(args)
    (tmp_path / "run.log").write_text("prior invocation\n", encoding="utf-8")
    try:
        preflight._validate_output_mode(args)
    except preflight.PreflightError as exc:
        assert "clean run directory" in str(exc)
    else:
        raise AssertionError("fresh mode must reject existing invocation logs")


def test_occ_python_path_keeps_venv_symlink(tmp_path: Path):
    preflight = _load_preflight()
    venv = tmp_path / "venv"
    venv.mkdir()
    python_link = venv / "python"
    python_link.symlink_to("/usr/bin/python3")
    args = preflight._parse_args(
        ["--mode", "fresh", "--occ-python", str(python_link), "--run-dir", str(tmp_path / "run")]
    )
    args.occ_python = Path(preflight.os.path.abspath(args.occ_python.expanduser()))
    assert args.occ_python == python_link
    assert args.occ_python.resolve() != args.occ_python


def test_payload_gate_checks_size_hash_and_containment(tmp_path: Path):
    preflight = _load_preflight()
    root = tmp_path / "corpus"
    payload = root / "org" / "part.CATPart"
    payload.parent.mkdir(parents=True)
    payload.write_bytes(b"dev fixture")
    row = {
        "local_path": "corpus/org/part.CATPart",
        "size_bytes": str(payload.stat().st_size),
        "sha256": preflight.sha256_file(payload),
    }
    preflight.verify_payloads(tmp_path, [row])

    row["sha256"] = "0" * 64
    try:
        preflight.verify_payloads(tmp_path, [row])
    except preflight.PreflightError as exc:
        assert "sha256 differs" in str(exc)
    else:
        raise AssertionError("payload hash drift must fail preflight")

    row.update(local_path="corpus/../outside.CATPart", sha256=preflight.sha256_file(payload))
    try:
        preflight.verify_payloads(tmp_path, [row])
    except preflight.PreflightError as exc:
        assert "unsafe Dev payload path" in str(exc)
    else:
        raise AssertionError("path escape must fail preflight")


@pytest.mark.parametrize("rel", sorted(_load_preflight().EXPECTED_SOURCE_HASHES))
def test_dyn125_source_pins_are_current(rel: str):
    preflight = _load_preflight()
    expected = preflight.EXPECTED_SOURCE_HASHES[rel]
    actual = preflight.sha256_file(ROOT / rel)
    assert actual == expected, (
        f"metric source changed: {rel}; re-pin per #837 and record why "
        "(current values: python scripts/triage/run_exact_step_dyn125_dev.py --source-hashes)"
    )


def test_source_hashes_command_lists_every_pin(capsys):
    preflight = _load_preflight()
    assert preflight.main(["--source-hashes"]) == 0
    out = capsys.readouterr().out
    for rel in preflight.EXPECTED_SOURCE_HASHES:
        assert f"{rel}  {preflight.sha256_file(ROOT / rel)}" in out


def test_mode_is_required_without_source_hashes(capsys):
    preflight = _load_preflight()
    assert preflight.main([]) == 2
    assert "--mode is required" in capsys.readouterr().err
