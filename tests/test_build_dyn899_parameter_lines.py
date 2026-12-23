"""The builder of dyn-899 sees a loss and names the refusals (#1206)."""

from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts/triage/build_dyn899_parameter_lines.py"
)
_spec = importlib.util.spec_from_file_location("dyn899", SCRIPT)
assert _spec is not None and _spec.loader is not None
dyn899 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dyn899)


def _rows(tmp_path: Path, parts: list[tuple]) -> list[dict]:
    before = tmp_path / "before.csv"
    with before.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("sha256", "local_path", "status", "refusal", "primary_cause"))
        for name, old, _new in parts:
            writer.writerow((name * 64, f"{name}.CATPart", *old, ""))
    for name, _old, new in parts:
        part = {
            "part_id": name * 64,
            "status": new[0],
            "refusal": new[1],
            "emit_ms": 1500.0,
            "n_faces": 4,
            "max_vertex_dist_mm": 1e-6,
            "rel_volume_err": 0.02,
            "volume_tol_rel": 3.0,
        }
        (tmp_path / f"{name}.jsonl").write_text(json.dumps(part) + "\n")
    shape = tmp_path / "shape"
    shape.mkdir()
    measured = {
        "mesh_to_solid_mm": 0.26,
        "solid_to_mesh_mm": 0.27,
        "control_mm": 20.0,
        "faces_without_mesh": 0,
    }
    (shape / f"{'a' * 12}.json").write_text(json.dumps(measured))
    return dyn899.build(before, tmp_path, shape)


def test_gains_losses_and_refusals_are_told_apart(tmp_path: Path) -> None:
    rows = _rows(
        tmp_path,
        [
            ("a", ("emitter_refused", "edge-spline-exceeded: 3 mm"), ("exact_ok", None)),
            ("b", ("exact_ok", ""), ("emitter_refused", "no-closed-shell")),
            ("c", ("error", "timeout: over 300s"), ("error", "timeout: over 300s")),
            ("d", ("exact_ok", ""), ("exact_ok", None)),
        ],
    )
    assert [(row["before"], row["after"]) for row in rows] == [
        ("edge-spline-exceeded", "exact_ok"),
        ("exact_ok", "no-closed-shell"),
        ("timeout", "timeout"),
        ("exact_ok", "exact_ok"),
    ]
    assert dyn899.lost(rows) == ["b" * 12]
    text = dyn899.table(rows)
    assert "| gained | 1 |" in text and "| lost | 1 |" in text
    assert "(tolerance of 1 or more) | 1 [" in text
    assert f"| `{'a' * 12}` | 0.26 | 0.27 | 20 |" in text
    assert "| `no-closed-shell` | 1 |" in text
