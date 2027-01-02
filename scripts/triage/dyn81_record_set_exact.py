#!/usr/bin/env python3
"""dyn-81: strictly opt-in exact STEP probe of the dyn-77 record-set cohort.

Runs the 92 pre-registered record-set components (32/32/28 from the three
dyn-76 products) plus the two fixed controls of
``dyn77_record_set_components.py::_control_rows`` (one previously exact,
one historically refused) through the EXISTING exact pipeline:

* components: ``catpart.geometry.export.export_record_set_components`` ->
  ``exact_step_emitter._emit_from_groups`` (the same topology renderer the
  corpus emitter uses, including ``refine_face_groups`` and
  ``render_exact_solid_step``);
* controls: the baseline ``exact_step_emitter.emit_exact_step`` path;
* every emitted STEP: ``exact_step_corpus_run._process_part`` with the
  authoritative ``exact_step_validate.validate_exact_step`` metric (plan
  §1 rules 1-3) and one sequential ``PersistentOCCTValidator``.

No rule is forked or weakened.  The only adapter is the in-memory
component emitter: the corpus runner's contract is file based, while a
record-set component is already a decoded mesh with its own local
point/face id space.  ``_emit_from_groups`` is exactly that in-memory half.

Shell-set integrity (dyn-86): ``extract_closed_components`` infers cavity
containment only from the shells present in the SAME call, so a unit must
never split a cavity shell from its containing outer.  The unit here is
one complete record set: all of its closed shells go through one
``_emit_from_groups`` call, and ``_reindex_face_keys`` hands the renderer a
``Mapping[int, FaceSurface]`` that preserves the original face ids when
they are unique (they are local to the component).  A cross-set containment
guard refuses the run rather than probe an isolated shell.

Writes one committed detail CSV row per candidate/control plus a summary
CSV recomputed from those rows.  Emitted STEP files and the raw runner
JSONL stay in the runtime directory
(``~/.local/state/catpart-parser/coding-plan/runs/dyn-81`` by default),
never in the repository.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import dyn77_record_set_components as dyn77  # noqa: E402
import exact_step_corpus_run as corpus_run  # noqa: E402
import exact_step_emitter as emitter  # noqa: E402
from catpart.geometry import export  # noqa: E402

CATPART_DIR = (
    Path.home()
    / ".local/state/catpart-parser/w9-sub"
    / "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20"
    / "Submarine-Tr-1700-S42-Catia"
)
CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DATA = ROOT / "docs/evidence/data"
DEFAULT_OUT_CSV = DATA / "dyn81-record-set-exact.csv"
DEFAULT_SUMMARY_CSV = DATA / "dyn81-record-set-exact-summary.csv"
DEFAULT_WORK_DIR = (
    Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-81"
)

PARTS = ("Nut-Z04", "Nut-Z04B", "MD-Div-nut-Midd")

#: One row per candidate/control.  Every figure is measured by the run;
#: nothing is hand-entered.
FIELDS = (
    "cohort_role",
    "catpart_stem",
    "component_id",
    "source_sha256",
    "source_scope",
    "status",
    "exact_ok",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
    "occt_status",
    "solid_count",
    "face_count",
    "surface_counts",
    "provenance_counts",
    "volume_tol_rel",
    "refusal",
    "volume_mm3",
    "mesh_volume_mm3",
    "volume_minus_mesh_mm3",
    "rel_volume_err",
    "max_vertex_dist_mm",
    "emit_ms",
    "validate_ms",
)

#: One row per (cohort_role, catpart_stem).  Every column is a count or a
#: sorted ``key=count`` census, so the checker can recompute it from FIELDS
#: detail rows without float rounding ambiguity.
SUMMARY_FIELDS = (
    "cohort_role",
    "catpart_stem",
    "rows",
    "exact_ok",
    "emitter_refused",
    "validation_failed",
    "error",
    "rule1_ok_rows",
    "rule2_ok_rows",
    "rule3_ok_rows",
    "rule1_fail_rows",
    "rule2_fail_rows",
    "rule3_fail_rows",
    "refusal_rows",
    "solid_count",
    "face_count",
    "surface_counts",
    "provenance_counts",
)

#: Allowed source scopes.  Held-out v1/v2 are never part of this probe.
SOURCE_SCOPES = ("dev", "tr1700-oracle")

STATUS_VALUES = ("exact_ok", "emitter_refused", "validation_failed", "error")


# ---------------------------------------------------------------------------
# Adapter: one record-set component -> the existing exact pipeline
# ---------------------------------------------------------------------------


def _assert_local_identity(component, vertices, triangles) -> None:
    """Fail closed unless local vertex/face ids keep their original meaning.

    ``_reindex_face_keys`` is identity when no ``face_id`` is split across
    several ``component_id`` values; a collision would renumber faces and
    make the face-id -> surface mapping non-original.  This diagnostic
    refuses that case instead of silently probing a renumbered solid, and
    it rejects any triangle outside the component's own vertex pool.
    """
    for triangle in triangles:
        if len(set(triangle)) != 3:
            raise RuntimeError(f"degenerate triangle {triangle!r}")
        for index in triangle:
            if index < 0 or index >= len(vertices):
                raise RuntimeError(
                    f"triangle {triangle!r} leaves the {len(vertices)}-vertex pool"
                )
    by_face: dict[int, set[int]] = {}
    for group in component.face_groups:
        by_face.setdefault(int(group.face_id), set()).add(group.component_id)
    colliding = {face: comps for face, comps in by_face.items() if len(comps) > 1}
    if colliding:
        raise RuntimeError(
            f"face id(s) {sorted(colliding)} split across components; the "
            "original face-id -> surface mapping would be renumbered"
        )


def _component_export(component):
    """Emit one dyn-77 component with the existing in-memory exact half.

    The component keeps its OWN local point ids and face ids; nothing is
    merged into a global namespace.  Returns the corpus-runner tuple
    ``(ExactStepExport, vertices, triangles)``.
    """
    vertices = [tuple(float(value) for value in point) for point in component.points]
    triangles = [
        tuple(int(index) for index in triangle) for triangle in component.triangles
    ]
    _assert_local_identity(component, vertices, triangles)
    export_step, final_triangles = emitter._emit_from_groups(
        vertices,
        triangles,
        component.face_groups,
        require_identity_face_ids=True,
    )
    return export_step, vertices, final_triangles


# ---------------------------------------------------------------------------
# Cohort construction (dyn-77 pre-registration, not re-selected)
# ---------------------------------------------------------------------------


def _control_specs():
    """The two fixed controls, via the dyn-77 selection rule itself."""
    exact, refused = dyn77._control_rows()
    return (
        ("previously-exact-control", exact),
        ("refused-control", refused),
    )


def _require_sha256(path: Path, expected_sha: str, label: str) -> None:
    actual_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual_sha != expected_sha:
        raise RuntimeError(
            f"control hash mismatch for {label}: "
            f"{actual_sha} != {expected_sha}"
        )


def _verified_control_path(control, corpus_root: Path = CORPUS_ROOT) -> Path:
    """Return a control path only when its bytes match the registered hash."""
    path = corpus_root / control["local_path"]
    _require_sha256(path, control["sha256"], control["local_path"])
    return path


def _bbox_contains(outer_min, outer_max, inner_min, inner_max) -> bool:
    """Whether ``inner`` lies inside ``outer`` on every axis (strict on one)."""
    inside = all(
        outer_min[axis] <= inner_min[axis] and inner_max[axis] <= outer_max[axis]
        for axis in range(3)
    )
    strict = any(
        outer_min[axis] < inner_min[axis] or inner_max[axis] < outer_max[axis]
        for axis in range(3)
    )
    return inside and strict


def _assert_no_cross_set_containment(stem: str, components) -> None:
    """Refuse a probe that would split a cavity shell from its outer.

    ``_group_solids`` only pairs a void with its container when both
    shells are in the same ``extract_closed_components`` call.  Each
    record set is one call, so a shell nested in ANOTHER record set's
    shell would be probed in isolation (the dyn-86 gap).  Disjoint
    bounding boxes prove no such containment; an overlap stops the run
    instead of guessing.
    """
    for left in range(len(components)):
        for right in range(left + 1, len(components)):
            first, second = components[left], components[right]
            for outer, inner in ((first, second), (second, first)):
                if _bbox_contains(
                    outer.bbox_min, outer.bbox_max, inner.bbox_min, inner.bbox_max
                ):
                    raise RuntimeError(
                        f"adapter gap: {stem} record set {inner.component_id} is "
                        f"bbox-contained in record set {outer.component_id}; a "
                        "cavity shell must not be split from its outer"
                    )


def _build_items() -> tuple[list[dict], dict]:
    """Candidate/control descriptors plus the emitter registry."""
    items: list[dict] = []
    registry: dict[str, tuple[str, object]] = {}

    for stem in PARTS:
        path = CATPART_DIR / f"{stem}.CATPart"
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        result = export.export_record_set_components(data)
        _assert_no_cross_set_containment(stem, result.components)
        for component in result.components:
            rel_path = f"candidates/{stem}/record-set-{component.component_id}.CATPart"
            registry[rel_path] = ("component", component)
            items.append(
                {
                    "part_id": f"{stem}#record-set-{component.component_id}",
                    "rel_path": rel_path,
                    "cohort_role": "dyn76-record-sets",
                    "catpart_stem": stem,
                    "component_id": str(component.component_id),
                    "source_sha256": sha,
                    "source_scope": "tr1700-oracle",
                }
            )

    for role, control in _control_specs():
        path = _verified_control_path(control)
        rel_path = f"controls/{role}.CATPart"
        registry[rel_path] = ("baseline", (path, control["sha256"]))
        items.append(
            {
                "part_id": f"{role}:{control['sha256']}",
                "rel_path": rel_path,
                "cohort_role": role,
                "catpart_stem": Path(control["local_path"]).stem,
                "component_id": "baseline",
                "source_sha256": control["sha256"],
                "source_scope": "dev",
            }
        )
    return items, registry


def _make_emitter(registry: dict, corpus_root: Path, captured: dict):
    """Emitter over the registry; stashes each export for tolerance capture."""

    def emit(path: Path):
        rel_path = path.relative_to(corpus_root).as_posix()
        kind, payload = registry[rel_path]
        if kind == "component":
            result = _component_export(payload)
        else:
            control_path, expected_sha = payload
            _require_sha256(control_path, expected_sha, rel_path)
            result = emitter.emit_exact_step(control_path)
        captured[rel_path] = result[0]
        return result

    return emit


# ---------------------------------------------------------------------------
# Row mapping (measured runner row -> committed CSV row)
# ---------------------------------------------------------------------------


def _fmt(value, digits: int = 6) -> str:
    if value is None:
        return ""
    return f"{float(value):.{digits}f}"


def _fmt_sci(value) -> str:
    if value is None:
        return ""
    return f"{float(value):.9e}"


def _counts(values: dict | None) -> str:
    return ";".join(f"{key}={int(count)}" for key, count in sorted((values or {}).items()))


def _occt_status(row: dict) -> str:
    statuses = row.get("occt_statuses") or []
    if statuses:
        return ";".join(str(status) for status in statuses)
    status = row.get("status")
    if status in ("emitter_refused", "error"):
        return "not_run"
    if row.get("rule2_ok"):
        return "ok"
    return "invalid"


def _flag(value) -> str:
    """Tri-state gate column: ``1``/``0`` for a measured bool, else empty."""
    if value is None:
        return ""
    return "1" if bool(value) else "0"


def _row(meta: dict, runner_row: dict, export_step) -> dict:
    volume = runner_row.get("volume_mm3")
    mesh = runner_row.get("mesh_volume_mm3")
    if volume is None or mesh is None:
        delta = None
    else:
        delta = float(volume) - float(mesh)
    rule1 = runner_row.get("rule1_ok")
    rule2 = runner_row.get("rule2_ok")
    rule3 = runner_row.get("rule3_ok")
    # The registered metric is exactly rule1 AND rule2 AND rule3 with no
    # refusal (plan §1).  Stored from the gates, never from the label.
    exact_ok = int(
        rule1 is True and rule2 is True and rule3 is True and not runner_row.get("refusal")
    )
    return {
        "cohort_role": meta["cohort_role"],
        "catpart_stem": meta["catpart_stem"],
        "component_id": meta["component_id"],
        "source_sha256": meta["source_sha256"],
        "source_scope": meta["source_scope"],
        "status": runner_row["status"],
        "exact_ok": exact_ok,
        "rule1_ok": _flag(rule1),
        "rule2_ok": _flag(rule2),
        "rule3_ok": _flag(rule3),
        "occt_status": _occt_status(runner_row),
        "solid_count": int(runner_row.get("n_solids") or 0),
        "face_count": int(runner_row.get("n_faces") or 0),
        "surface_counts": _counts(runner_row.get("by_surface")),
        "provenance_counts": _counts(runner_row.get("by_provenance")),
        "volume_tol_rel": _fmt_sci(getattr(export_step, "chord_vol_tol_rel", None)),
        "refusal": runner_row.get("refusal") or "",
        "volume_mm3": _fmt(volume, 9),
        "mesh_volume_mm3": _fmt(mesh, 9),
        "volume_minus_mesh_mm3": _fmt(delta, 9),
        "rel_volume_err": _fmt_sci(runner_row.get("rel_volume_err")),
        "max_vertex_dist_mm": _fmt_sci(runner_row.get("max_vertex_dist_mm")),
        "emit_ms": _fmt(runner_row.get("emit_ms"), 3),
        "validate_ms": _fmt(runner_row.get("validate_ms"), 3),
    }


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------


def _summary_rows(rows: list[dict]) -> list[dict]:
    """Aggregate detail rows into the committed summary counts."""
    buckets: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        buckets.setdefault((row["cohort_role"], row["catpart_stem"]), []).append(row)
    summary: list[dict] = []
    for (role, stem), group in sorted(buckets.items()):
        surface: dict[str, int] = {}
        provenance: dict[str, int] = {}
        for row in group:
            for key, count in _parse_counts(row["surface_counts"]).items():
                surface[key] = surface.get(key, 0) + count
            for key, count in _parse_counts(row["provenance_counts"]).items():
                provenance[key] = provenance.get(key, 0) + count
        statuses = [row["status"] for row in group]
        summary.append(
            {
                "cohort_role": role,
                "catpart_stem": stem,
                "rows": len(group),
                "exact_ok": sum(int(row["exact_ok"]) for row in group),
                "emitter_refused": statuses.count("emitter_refused"),
                "validation_failed": statuses.count("validation_failed"),
                "error": statuses.count("error"),
                "rule1_ok_rows": sum(row["rule1_ok"] == "1" for row in group),
                "rule2_ok_rows": sum(row["rule2_ok"] == "1" for row in group),
                "rule3_ok_rows": sum(row["rule3_ok"] == "1" for row in group),
                "rule1_fail_rows": sum(row["rule1_ok"] == "0" for row in group),
                "rule2_fail_rows": sum(row["rule2_ok"] == "0" for row in group),
                "rule3_fail_rows": sum(row["rule3_ok"] == "0" for row in group),
                "refusal_rows": sum(bool(row["refusal"]) for row in group),
                "solid_count": sum(int(row["solid_count"]) for row in group),
                "face_count": sum(int(row["face_count"]) for row in group),
                "surface_counts": _counts(surface),
                "provenance_counts": _counts(provenance),
            }
        )
    return summary


def _parse_counts(text: str) -> dict[str, int]:
    result: dict[str, int] = {}
    if not text:
        return result
    for item in text.split(";"):
        key, _, value = item.partition("=")
        result[key] = int(value)
    return result


def build(
    *,
    occ_python: Path | None = None,
    work_dir: Path = DEFAULT_WORK_DIR,
    out_csv: Path = DEFAULT_OUT_CSV,
    summary_csv: Path = DEFAULT_SUMMARY_CSV,
) -> list[dict]:
    """Probe the fixed cohort and write the committed CSVs."""
    work_dir.mkdir(parents=True, exist_ok=True)
    step_dir = work_dir / "step"
    step_dir.mkdir(parents=True, exist_ok=True)

    items, registry = _build_items()
    captured: dict = {}
    emit = _make_emitter(registry, work_dir, captured)

    validate_module, delegate = corpus_run._resolve_validate_mode(corpus_run._UNSET)
    validator = corpus_run._default_validator_factory(
        occ_python or corpus_run.DEFAULT_OCC_PYTHON, validate_module
    )()

    rows: list[dict] = []
    runner_rows: list[dict] = []
    try:
        for index, item in enumerate(items):
            runner_row = corpus_run._process_part(
                {"part_id": item["part_id"], "split": "dev", "rel_path": item["rel_path"]},
                index,
                emit,
                validator,
                validate_module,
                delegate,
                work_dir,
                step_dir,
            )
            export_step = captured.get(item["rel_path"])
            row = _row(item, runner_row, export_step)
            rows.append(row)
            runner_rows.append({**runner_row, **item})
    finally:
        close = getattr(validator, "close", None)
        if callable(close):
            close()

    with (work_dir / "dyn81-rows.jsonl").open("w", encoding="utf-8") as handle:
        for runner_row in runner_rows:
            handle.write(json.dumps(runner_row) + "\n")
    _write_csv(out_csv, rows)
    _write_csv(summary_csv, _summary_rows(rows), fieldnames=SUMMARY_FIELDS)
    return rows


def _write_csv(
    path: Path, rows: list[dict], *, fieldnames: tuple[str, ...] = FIELDS
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------------------
# Selftest (no corpus, no OCCT)
# ---------------------------------------------------------------------------


class _FakeValidator:
    """Worker-facts-level fake: exact box volume, no kernel."""

    def validate(
        self,
        step_path,
        vertices=None,
        triangles=None,
        mesh_volume_mm3=None,
    ) -> dict:
        text = Path(step_path).read_text(encoding="utf-8")
        facts = {
            "n_solids": 1,
            "is_valid": True,
            "free_edges": 0,
            "volume_mm3": mesh_volume_mm3,
            "per_solid_volumes": [mesh_volume_mm3],
            "occt_statuses": [],
            "mesh_volume_mm3": mesh_volume_mm3,
            "max_edge_face_dist_mm": 0.0,
            "max_vertex_dist_mm": 0.0,
        }
        if "dyn81-selftest-rule3" in text:
            facts["max_vertex_dist_mm"] = 0.5
        return facts

    def close(self) -> None:
        pass


def _cavity_parts():
    """An outer box plus a reversed contained box: one shell set.

    The inner shell is reversed (negative signed volume), exactly the case
    ``_group_solids`` must see together with its outer (dyn-86).
    """
    outer_v, _, outer_g = emitter._box_geometry()
    inner_v, _, inner_g = emitter._box_geometry(
        origin=(4.0, 4.0, 4.0), size=(2.0, 2.0, 2.0), face_id_offset=6
    )
    offset = len(outer_v)
    points = tuple(outer_v) + tuple(inner_v)
    groups = tuple(outer_g) + tuple(
        emitter.FaceGroup(
            face_id=group.face_id,
            component_id=0,
            triangles=tuple(
                (a, c, b)
                for a, b, c in (
                    (x[0] + offset, x[1] + offset, x[2] + offset)
                    for x in group.triangles
                )
            ),
            provenance=group.provenance,
        )
        for group in inner_g
    )
    return points, groups


def _run_selftest() -> int:
    failures: list[str] = []
    vertices, triangles, groups = emitter._box_geometry()
    component = SimpleNamespace(
        component_id=0,
        points=tuple(vertices),
        triangles=tuple(triangles),
        face_groups=tuple(groups),
    )
    export_step, _verts, _tris = _component_export(component)
    if export_step.refusal is not None:
        failures.append(f"box component refused: {export_step.refusal}")
    elif len(export_step.faces) != 6:
        failures.append(f"box faces: got {len(export_step.faces)}, want 6")

    validate_module, delegate = corpus_run._resolve_validate_mode(corpus_run._UNSET)
    captured = {}

    def emit(path: Path):
        captured[path.name] = export_step
        return export_step, _verts, _tris

    with tempfile.TemporaryDirectory(prefix="dyn81-selftest-") as tmp:
        root = Path(tmp)
        row = corpus_run._process_part(
            {"part_id": "selftest-box", "split": "dev", "rel_path": "box.CATPart"},
            0,
            emit,
            _FakeValidator(),
            validate_module,
            delegate,
            root,
            root,
        )
    if row["status"] != "exact_ok":
        failures.append(f"box status: {row['status']} ({row.get('refusal')})")
    mapped = _row(
        {
            "cohort_role": "selftest",
            "catpart_stem": "box",
            "component_id": "0",
            "source_sha256": "0" * 64,
            "source_scope": "dev",
        },
        row,
        export_step,
    )
    if mapped["exact_ok"] != 1:
        failures.append("mapped exact_ok")
    if abs(float(mapped["volume_minus_mesh_mm3"])) > 1e-6:
        failures.append("volume-minus-mesh arithmetic")

    # dyn-86: a cavity shell must be grouped with its outer in the SAME
    # call.  An outer box plus a reversed inner box is one solid + void,
    # never two solids.
    from catpart.brep.exact_solid import extract_closed_components

    extraction = extract_closed_components(*_cavity_parts())
    if len(extraction.solids) != 1:
        failures.append(
            f"cavity grouping: got {len(extraction.solids)} solids, want 1 "
            "(the inner shell must stay a void of its outer)"
        )
    elif len(extraction.solids[0].voids) != 1:
        failures.append(
            f"cavity grouping: got {len(extraction.solids[0].voids)} voids, want 1"
        )

    # A non-closed component refuses through the same path.
    open_component = SimpleNamespace(
        component_id=1,
        points=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        triangles=((0, 1, 2),),
        face_groups=(
            emitter.FaceGroup(
                face_id=0,
                component_id=0,
                triangles=((0, 1, 2),),
                provenance="record",
            ),
        ),
    )
    open_export, _ov, _ot = _component_export(open_component)
    if open_export.refusal is None:
        failures.append("open component did not refuse")

    if failures:
        for failure in failures:
            print(f"selftest FAIL: {failure}", file=sys.stderr)
        return 1
    print("selftest ok: component adapter, runner metric, refusal, CSV arithmetic")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--occ-python", type=Path, default=None)
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    parser.add_argument("--out-csv", type=Path, default=DEFAULT_OUT_CSV)
    parser.add_argument("--summary-csv", type=Path, default=DEFAULT_SUMMARY_CSV)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return _run_selftest()
    rows = build(
        occ_python=args.occ_python,
        work_dir=args.work_dir,
        out_csv=args.out_csv,
        summary_csv=args.summary_csv,
    )
    exact = sum(row["exact_ok"] for row in rows)
    print(
        f"dyn81: {len(rows)} rows, exact_ok={exact}, "
        f"csv={args.out_csv}, summary={args.summary_csv}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
