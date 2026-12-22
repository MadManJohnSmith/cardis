#!/usr/bin/env python3
"""N-426: dense graph-net ladder on the 35 ``h3-freeform-net-close`` groups.

The dyn-134 diagnosis (§8.4) defines two bounded attempts for the close
band: walk the B-spline graph net to ``floor(sqrt(n_points))`` (attempt 1),
and only if a group crosses add the tighter ``BSPLINE_SURFACE_TARGET_RATIO``
target (attempt 2).  The first note on this ticket reported a fit-level
result with no committed script; this script is the reproduction.

For one group it mirrors :func:`catpart.brep.surface_fit._bspline_graph_fit`
(PCA graph frame, fold guard, physical Greville abscissae, fit sample
stride) but walks EVERY integer control count ``4..min(20, isqrt(n_points))``
and records the residual at each count.  It never decides acceptance: the
production matcher still owns that gate.

Modes::

    # one work unit per group, fanned out by the caller (see the note)
    n426_h3_close_band.py --group SHA256:FACE:COMPONENT \\
        --out-jsonl-dir .runtime/n426/groups
    n426_h3_close_band.py --list
    n426_h3_close_band.py --build --jsonl-dir .runtime/n426/groups \\
        --out-csv docs/evidence/data/n426-h3-close-band.csv
    n426_h3_close_band.py --check

Runtime contract: Dev split only (any held-out v2 path marker is refused),
``--timeout-s`` caps one group, and a timeout/error is written as a row
with its status instead of being dropped.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
sys.path.insert(0, str(Path(__file__).resolve().parent))

import dyn134_far_group_classifier as classifier  # noqa: E402

SUBFAMILY = "h3-freeform-net-close"
DEFAULT_GROUP_CSV = DATA / "dyn-134-far-groups.csv"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DEFAULT_CSV = DATA / "n426-h3-close-band.csv"
DEFAULT_TIMEOUT_S = 3600.0

#: Production acceptance gate (``surface_fit.TOL_MM``); a group crosses
#: attempt 1 when the dense-ladder minimum is at or below it.
TOL_MM = 1e-3
#: Attempt 2 target ratio, read from the production constant when catpart
#: is importable and recorded here as the issue's definition otherwise.
TARGET_RATIO = 0.5

COLUMNS = (
    "part_id",
    "face_id",
    "component_id",
    "n_points",
    "ext_bspline_max_mm",
    "max_admissible_controls",
    "dense_min_res_mm",
    "dense_best_controls",
    "attempt1_cross_1e3",
    "attempt2_cross_0.5e3",
    "improved_over_ext",
    "residuals_mm",
    "elapsed_s",
    "status",
)

STATUSES = ("measured", "timeout", "error", "missing", "no-fit", "unmeasured")

TIMING_COLUMNS = (
    "part_id",
    "off_runs",
    "off_statuses",
    "off_median_emit_ms",
    "on_runs",
    "on_statuses",
    "on_median_emit_ms",
    "delta_ms",
    "ratio",
)


# ---------------------------------------------------------------------------
# Census helpers
# ---------------------------------------------------------------------------


def close_rows(path: Path) -> list[dict[str, str]]:
    """The 35 close-band census rows, in committed order."""

    rows = [
        row
        for row in classifier._read_csv(path)
        if row.get("subfamily") == SUBFAMILY
    ]
    for row in rows:
        classifier._refuse_heldout_v2((row.get("local_path", ""), row.get("part_id", "")))
    return rows


def group_spec(row: dict[str, str]) -> str:
    return f"{row['part_id']}:{row['face_id']}:{row['component_id']}"


def parse_spec(spec: str) -> tuple[str, int, int]:
    try:
        part_id, face_id, component_id = spec.split(":")
        return part_id, int(face_id), int(component_id)
    except ValueError as exc:
        raise SystemExit(f"group spec must be SHA256:FACE:COMPONENT, got {spec!r}") from exc


def key_of(row: dict[str, str]) -> tuple[str, int, int]:
    return (row["part_id"], int(row["face_id"]), int(row["component_id"]))


def _census_by_key(rows: Sequence[dict[str, str]]) -> dict[tuple[str, int, int], dict[str, str]]:
    return {key_of(row): row for row in rows}


def _target_ratio() -> float:
    try:
        from catpart.brep import surface_fit

        return float(surface_fit.BSPLINE_SURFACE_TARGET_RATIO)
    except Exception:  # noqa: BLE001 - build/check run without the corpus env
        return TARGET_RATIO


def _fmt(value: float | None) -> str:
    return "" if value is None else f"{value:.9g}"


# ---------------------------------------------------------------------------
# One group
# ---------------------------------------------------------------------------


def _load_refined(local_path: str, corpus_root: Path, with_decoded: bool = False):
    """The refine of one part: ``(surface_fit, points, refined, decoded)``.

    ``with_decoded`` mirrors production (:func:`exact_step_emitter.emit_exact_step`):
    the part's exact B-spline records are decoded while the bytes are mapped
    and forwarded to :func:`refine_face_groups`.  The dense-ladder mode keeps
    the historical no-decoded refine so it reproduces the dyn-134 census path.
    """

    import mmap

    classifier._ensure_import_paths()
    from catpart.brep import surface_fit as sf
    from catpart.geometry.export import export_mesh_with_faces

    import exact_step_emitter as emitter

    path = corpus_root / local_path
    decoded: tuple[Any, ...] = ()
    with path.open("rb") as handle:
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            _summary, vertices, triangles, groups = export_mesh_with_faces(data)
            if with_decoded:
                from catpart.geometry.surface import decode_exact_surfaces

                decoded = tuple(
                    classifier._DecodedView(candidate)
                    for candidate in decode_exact_surfaces(data)
                )
        finally:
            data.close()
    points, _flat, closed_groups, _closure = emitter._apply_shell_closure(
        vertices, triangles, groups, enabled=True, planar_caps=False
    )
    refined, fitted = sf.refine_face_groups(
        points,
        closed_groups,
        decoded_surfaces=decoded,
        tol_mm=TOL_MM,
        merge_cosurface=True,
    )
    return sf, points, refined, fitted, decoded


def measure_group(
    spec: str,
    census: dict[tuple[str, int, int], dict[str, str]],
    corpus_root: Path,
    timeout_s: float,
) -> dict[str, Any]:
    """Dense-ladder measurement of one group; never raises."""

    part_id, face_id, component_id = parse_spec(spec)
    census_row = census.get((part_id, face_id, component_id))
    record: dict[str, Any] = {
        "part_id": part_id,
        "face_id": face_id,
        "component_id": component_id,
        "n_points": "",
        "ext_bspline_max_mm": "",
        "max_admissible_controls": "",
        "dense_min_res_mm": "",
        "dense_best_controls": "",
        "attempt1_cross_1e3": "",
        "attempt2_cross_0.5e3": "",
        "residuals_mm": "",
        "elapsed_s": "",
        "status": "error",
        "error": "",
    }
    if census_row is None or census_row.get("subfamily") != SUBFAMILY:
        record["error"] = "not-a-close-group"
        return record
    record["ext_bspline_max_mm"] = census_row.get("ext_bspline_max_mm", "")
    started = time.perf_counter()
    try:
        with classifier._part_timeout(timeout_s):
            sf, points, refined, _fitted, _decoded = _load_refined(
                census_row["local_path"], corpus_root
            )
            index_by_key = {
                (group.face_id, group.component_id): index
                for index, group in enumerate(refined)
            }
            index = index_by_key.get((face_id, component_id))
            if index is None:
                record["status"] = "missing"
                record["error"] = "group-not-in-refine"
            else:
                triangles, _refs = sf._group_triangles(points, refined[index])
                unique = sf._unique_points(triangles)
                record["n_points"] = len(unique)
                ceiling = min(sf.BSPLINE_SURFACE_MAX_CONTROLS, math.isqrt(len(unique)))
                record["max_admissible_controls"] = ceiling
                counts = tuple(range(4, ceiling + 1))
                ladder = classifier._bspline_ladder(sf, unique, triangles, counts)
                if not ladder:
                    record["status"] = "no-fit"
                    record["error"] = "no-admissible-control-count-fitted"
                else:
                    best = min(
                        ladder, key=lambda entry: (entry["max_mm"], entry["control_count"])
                    )
                    target = _target_ratio() * TOL_MM
                    record["dense_min_res_mm"] = _fmt(best["max_mm"])
                    record["dense_best_controls"] = best["control_count"]
                    record["attempt1_cross_1e3"] = best["max_mm"] <= TOL_MM
                    record["attempt2_cross_0.5e3"] = best["max_mm"] <= target
                    record["residuals_mm"] = ";".join(
                        f"{entry['control_count']}:{_fmt(entry['max_mm'])}"
                        for entry in ladder
                    )
                    record["status"] = "measured"
    except classifier.PartTimeout:
        record["status"] = "timeout"
        record["error"] = f"group exceeded {timeout_s:g}s"
    except Exception as exc:  # noqa: BLE001 - one bad group never aborts the fan-out
        record["status"] = "error"
        record["error"] = f"{type(exc).__name__}: {exc}"
    record["elapsed_s"] = round(time.perf_counter() - started, 3)
    return record


# ---------------------------------------------------------------------------
# Decoded-surface probe (the only B-spline provenance Rule 1 admits)
# ---------------------------------------------------------------------------

DECODED_PART_COLUMNS = (
    "part_id",
    "status",
    "group_count",
    "fitted_count",
    "unfitted_count",
    "decoded_surface_count",
    "unfitted_decoded_bbox_hit",
    "close_groups",
    "close_unfitted",
    "exact_ready",
    "elapsed_s",
)
DECODED_GROUP_COLUMNS = (
    "part_id",
    "face_id",
    "component_id",
    "fitted",
    "n_points",
    "decoded_hits",
    "bbox_hit",
    "has_decoded",
    "shipped_confirm",
    "shipped_max_mm",
    "best_max_mm",
    "best_rms_mm",
    "best_source",
    "best_poles",
    "dense_max_mm",
    "dense_points",
    "dense_confirm",
)


def _decoded_group_probe(sf, points, group, decoded) -> dict[str, Any]:
    """Project one group on its bbox-hit decoded surfaces (instrument only).

    The shipped matcher's own verdict is recorded first; then every
    bbox-hit surface is projected over all unique vertices and the best
    one is retried with the classifier's 24x24 dense seed.  Nothing here
    accepts a group: only ``shipped_confirm`` is a production decision.
    """

    triangles, _refs = sf._group_triangles(points, group)
    unique = sf._unique_points(triangles)
    hits = [
        candidate
        for candidate in decoded
        if sf._bspline_bbox_hit(unique, candidate.bbox, TOL_MM)
    ]
    record: dict[str, Any] = {
        "n_points": len(unique),
        "decoded_hits": len(hits),
        "bbox_hit": int(bool(hits)),
        "shipped_confirm": 0,
        "shipped_max_mm": "",
        "best_max_mm": "",
        "best_rms_mm": "",
        "best_source": "",
        "best_poles": "",
        "dense_max_mm": "",
        "dense_points": "",
        "dense_confirm": 0,
    }
    original = sf._evaluate_surface
    sf._evaluate_surface = classifier._fast_evaluate
    try:
        shipped = (
            sf.match_decoded_bspline_group(points, group, decoded) if decoded else None
        )
        if shipped is not None:
            record["shipped_confirm"] = 1
            record["shipped_max_mm"] = _fmt(float(shipped.max_mm))
        measurements: list[tuple[float, float, Any]] = []
        for hit in hits:
            distances = classifier._project_surface(sf, hit, unique)
            if distances is None:
                continue
            measurements.append((max(distances), classifier._rms(distances), hit))
        measurements.sort(key=lambda entry: (entry[0], entry[2].source_offset))
        if measurements:
            best_max, best_rms, best_surface = measurements[0]
            record["best_max_mm"] = _fmt(best_max)
            record["best_rms_mm"] = _fmt(best_rms)
            record["best_source"] = best_surface.source_family
            record["best_poles"] = (
                f"{len(best_surface.control_points)}x"
                f"{len(best_surface.control_points[0])}"
            )
            dense = classifier._project_surface_dense(sf, best_surface, unique)
            if dense is not None:
                dense_distances, projected = dense
                dense_max = max(dense_distances)
                record["dense_max_mm"] = _fmt(dense_max)
                record["dense_points"] = projected
                record["dense_confirm"] = int(dense_max <= TOL_MM)
    finally:
        sf._evaluate_surface = original
    return record


def probe_decoded_part(
    part_id: str,
    census_rows: Sequence[dict[str, str]],
    corpus_root: Path,
    timeout_s: float,
) -> dict[str, Any]:
    """Completeness of one part under the production decoded refine.

    Mirrors ``emit_exact_step``'s refine call (decoded surfaces forwarded),
    then counts fitted/unfitted groups and details every close-band group of
    the part.  ``exact_ready`` is necessary, never sufficient: the OCCT
    rules decide the metric.
    """

    record: dict[str, Any] = {
        "part_id": part_id,
        "local_path": census_rows[0]["local_path"],
        "status": "error",
        "error": "",
        "group_count": "",
        "fitted_count": "",
        "unfitted_count": "",
        "decoded_surface_count": "",
        "unfitted_decoded_bbox_hit": "",
        "close_groups": len(census_rows),
        "close_unfitted": "",
        "exact_ready": "",
        "elapsed_s": "",
        "groups": [],
    }
    started = time.perf_counter()
    try:
        with classifier._part_timeout(timeout_s):
            sf, points, refined, fitted, decoded = _load_refined(
                census_rows[0]["local_path"], corpus_root, with_decoded=True
            )
            index_by_key = {
                (group.face_id, group.component_id): index
                for index, group in enumerate(refined)
            }
            unfitted = [
                group
                for group in refined
                if fitted.get((group.face_id, group.component_id)) is None
            ]
            record["group_count"] = len(refined)
            record["fitted_count"] = len(refined) - len(unfitted)
            record["unfitted_count"] = len(unfitted)
            record["decoded_surface_count"] = len(decoded)
            hits = 0
            for group in unfitted:
                triangles, _refs = sf._group_triangles(points, group)
                unique = sf._unique_points(triangles)
                if any(
                    sf._bspline_bbox_hit(unique, candidate.bbox, TOL_MM)
                    for candidate in decoded
                ):
                    hits += 1
            record["unfitted_decoded_bbox_hit"] = hits
            close_unfitted = 0
            for row in census_rows:
                key = (int(row["face_id"]), int(row["component_id"]))
                side = fitted.get(key)
                detail: dict[str, Any] = {
                    "face_id": key[0],
                    "component_id": key[1],
                    "fitted": int(side is not None),
                }
                index = index_by_key.get(key)
                if index is None or side is not None:
                    detail.update(
                        {column: "" for column in DECODED_GROUP_COLUMNS[4:]}
                    )
                else:
                    close_unfitted += 1
                    detail.update(
                        _decoded_group_probe(sf, points, refined[index], decoded)
                    )
                record["groups"].append(detail)
            record["close_unfitted"] = close_unfitted
            record["exact_ready"] = int(not unfitted)
            record["status"] = "ok"
    except classifier.PartTimeout:
        record["status"] = "timeout"
        record["error"] = f"part exceeded {timeout_s:g}s"
    except Exception as exc:  # noqa: BLE001 - one bad part never aborts the fan-out
        record["status"] = "error"
        record["error"] = f"{type(exc).__name__}: {exc}"
    record["elapsed_s"] = round(time.perf_counter() - started, 3)
    return record


def build_decoded(
    jsonl_dir: Path, out_parts_csv: Path, out_groups_csv: Path
) -> dict[str, Any]:
    part_rows: list[dict[str, str]] = []
    group_rows: list[dict[str, str]] = []
    for path in sorted(jsonl_dir.glob("decoded-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            part_rows.append(
                {
                    column: str(record.get(column, ""))
                    for column in DECODED_PART_COLUMNS
                }
            )
            for detail in record.get("groups", []):
                merged = dict(detail)
                merged["part_id"] = record["part_id"]
                merged["bbox_hit"] = int(int(merged.get("decoded_hits") or 0) > 0)
                merged["has_decoded"] = int(
                    int(record.get("decoded_surface_count") or 0) > 0
                )
                group_rows.append(
                    {
                        column: str(merged.get(column, ""))
                        for column in DECODED_GROUP_COLUMNS
                    }
                )
    part_rows.sort(key=lambda row: row["part_id"])
    group_rows.sort(
        key=lambda row: (row["part_id"], int(row["face_id"]), int(row["component_id"]))
    )
    classifier._write_csv(out_parts_csv, DECODED_PART_COLUMNS, part_rows)
    classifier._write_csv(out_groups_csv, DECODED_GROUP_COLUMNS, group_rows)
    return {
        "parts": len(part_rows),
        "groups": len(group_rows),
        "exact_ready": sum(row.get("exact_ready") == "1" for row in part_rows),
        "group_shipped_confirm": sum(
            row.get("shipped_confirm") == "1" for row in group_rows
        ),
        "group_dense_confirm": sum(
            row.get("dense_confirm") == "1" for row in group_rows
        ),
        "statuses": {
            status: sum(row.get("status") == status for row in part_rows)
            for status in ("ok", "timeout", "error")
            if any(row.get("status") == status for row in part_rows)
        },
    }


def check_decoded(parts_csv: Path, groups_csv: Path) -> int:
    """Validate the decoded probe CSVs' coverage and internal arithmetic."""

    problems: list[str] = []
    parts = classifier._read_csv(parts_csv)
    groups = classifier._read_csv(groups_csv)
    census = close_rows(DEFAULT_GROUP_CSV)
    expected_parts = sorted({row["part_id"] for row in census})
    if [row["part_id"] for row in parts] != expected_parts:
        problems.append("decoded part rows do not cover the 13 census parts")
    expected_groups = sorted(key_of(row) for row in census)
    got_groups = sorted(
        (row["part_id"], int(row["face_id"]), int(row["component_id"]))
        for row in groups
    )
    if got_groups != expected_groups:
        problems.append("decoded group rows do not cover the 35 close groups")
    for row in parts:
        key = row["part_id"][:12]
        if row.get("status") != "ok":
            continue
        try:
            fitted = int(row["fitted_count"])
            unfitted = int(row["unfitted_count"])
            total = int(row["group_count"])
            ready = int(row["exact_ready"])
            close = int(row["close_groups"])
            close_unfitted = int(row["close_unfitted"])
        except ValueError:
            problems.append(f"{key}: unparseable decoded part row")
            continue
        if fitted + unfitted != total:
            problems.append(f"{key}: fitted + unfitted != group_count")
        if ready != int(unfitted == 0):
            problems.append(f"{key}: exact_ready disagrees with unfitted_count")
        if not 0 <= close_unfitted <= close:
            problems.append(f"{key}: close_unfitted outside 0..close_groups")
    for row in groups:
        key = (row["part_id"][:12], row["face_id"], row["component_id"])
        if row.get("shipped_confirm") == "1" and not row.get("shipped_max_mm"):
            problems.append(f"{key}: shipped_confirm without a residual")
        if row.get("dense_confirm") == "1":
            try:
                if float(row["dense_max_mm"]) > TOL_MM:
                    problems.append(f"{key}: dense_confirm above the gate")
            except ValueError:
                problems.append(f"{key}: dense_confirm without a residual")
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print("PASS")
    return 0


# ---------------------------------------------------------------------------
# Build / check
# ---------------------------------------------------------------------------


def _jsonl_records(jsonl_dir: Path) -> dict[tuple[str, int, int], dict[str, Any]]:
    records: dict[tuple[str, int, int], dict[str, Any]] = {}
    for path in sorted(jsonl_dir.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            key = (str(record["part_id"]), int(record["face_id"]), int(record["component_id"]))
            if key in records:
                raise SystemExit(f"duplicate group record {key} (in {path})")
            records[key] = record
    return records


def build(
    group_csv: Path,
    jsonl_dir: Path,
    out_csv: Path,
) -> dict[str, Any]:
    census = close_rows(group_csv)
    records = _jsonl_records(jsonl_dir)
    known = {key_of(row) for row in census}
    extra = sorted(set(records) - known)
    if extra:
        raise SystemExit(f"jsonl has non-close groups: {extra[:3]}")
    rows: list[dict[str, str]] = []
    for row in census:
        record = records.get(key_of(row), {})
        merged = {column: str(record.get(column, "")) for column in COLUMNS}
        merged["part_id"] = row["part_id"]
        merged["face_id"] = row["face_id"]
        merged["component_id"] = row["component_id"]
        if not record:
            merged["status"] = "unmeasured"
        if merged["dense_min_res_mm"] and merged["ext_bspline_max_mm"]:
            merged["improved_over_ext"] = int(
                float(merged["dense_min_res_mm"])
                < float(merged["ext_bspline_max_mm"])
            )
        rows.append(merged)
    classifier._write_csv(out_csv, COLUMNS, rows)
    summary = _summary(rows)
    return summary


def _summary(rows: Sequence[dict[str, str]]) -> dict[str, Any]:
    measured = [row for row in rows if row.get("status") == "measured"]
    return {
        "rows": len(rows),
        "measured": len(measured),
        "attempt1": sum(row.get("attempt1_cross_1e3") == "True" for row in measured),
        "attempt2": sum(row.get("attempt2_cross_0.5e3") == "True" for row in measured),
        "statuses": {
            status: sum(row.get("status") == status for row in rows)
            for status in STATUSES
            if any(row.get("status") == status for row in rows)
        },
    }


def _parse_crossing(value: str) -> bool | None:
    if value == "True":
        return True
    if value == "False":
        return False
    return None


def check(group_csv: Path, csv_path: Path) -> int:
    """Validate key coverage and the CSV's internal arithmetic.  0 = pass."""

    problems: list[str] = []
    census = close_rows(group_csv)
    raw = csv_path.read_text(encoding="utf-8").splitlines()
    header = raw[0].split(",") if raw else []
    if tuple(header) != COLUMNS:
        problems.append(f"header is {header}, expected {list(COLUMNS)}")
    rows = classifier._read_csv(csv_path)
    expected = [key_of(row) for row in census]
    got = [(row.get("part_id", ""), int(row.get("face_id") or -1), int(row.get("component_id") or -1)) for row in rows]
    if got != expected:
        problems.append(
            f"row keys differ from the census close groups: {len(got)} rows vs {len(expected)}"
        )
    target = _target_ratio() * TOL_MM
    for row in rows:
        key = (row["part_id"], row["face_id"], row["component_id"])
        status = row.get("status", "")
        if status not in STATUSES:
            problems.append(f"{key}: unknown status {status!r}")
            continue
        if status != "measured":
            if row.get("dense_min_res_mm") or row.get("dense_best_controls"):
                problems.append(f"{key}: non-measured row carries dense values")
            continue
        try:
            minimum = float(row["dense_min_res_mm"])
            controls = int(row["dense_best_controls"])
            ceiling = int(row["max_admissible_controls"])
        except ValueError:
            problems.append(f"{key}: unparseable measured row")
            continue
        if not 4 <= controls <= min(20, ceiling):
            problems.append(f"{key}: best control count {controls} outside 4..{ceiling}")
        if _parse_crossing(row["attempt1_cross_1e3"]) != (minimum <= TOL_MM):
            problems.append(f"{key}: attempt1 flag disagrees with {minimum}")
        if _parse_crossing(row["attempt2_cross_0.5e3"]) != (minimum <= target):
            problems.append(f"{key}: attempt2 flag disagrees with {minimum} <= {target}")
        residuals = [token.split(":", 1) for token in row["residuals_mm"].split(";") if token]
        try:
            parsed = {int(count): float(value) for count, value in residuals}
        except ValueError:
            problems.append(f"{key}: unparseable residuals")
            continue
        if parsed and abs(min(parsed.values()) - minimum) > 1e-12:
            problems.append(f"{key}: dense_min is not the ladder minimum")
        if parsed and controls not in parsed:
            problems.append(f"{key}: best control count missing from the ladder")
        if row.get("ext_bspline_max_mm"):
            expected = int(minimum < float(row["ext_bspline_max_mm"]))
            if row.get("improved_over_ext") != str(expected):
                problems.append(f"{key}: improved_over_ext disagrees with the residuals")
    summary = _summary(rows)
    print(json.dumps(summary, sort_keys=True))
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print("PASS")
    return 0


def _median(values: Sequence[float]) -> float | None:
    ordered = sorted(values)
    size = len(ordered)
    if not size:
        return None
    middle = size // 2
    if size % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def timing(arms: Sequence[str], out_csv: Path) -> dict[str, Any]:
    """Paired per-part emit time from ``NAME:DIR`` runs of ``parts.jsonl``.

    ``DIR`` is one cohort run directory (``.runtime/<arm>``); repeat the
    same name for several runs and the median is taken over them.  The
    output is wide (off vs on per part) so every median and ratio is a CSV
    cell, not prose arithmetic.
    """

    runs: dict[str, list[dict[str, dict[str, Any]]]] = {}
    for spec in arms:
        name, separator, directory = spec.partition(":")
        if not separator or not name or not directory:
            raise SystemExit(f"--arm must be NAME:DIR, got {spec!r}")
        path = Path(directory) / "parts.jsonl"
        if not path.is_file():
            raise SystemExit(f"missing {path}")
        records = {
            str(record["part_id"]): record
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
            for record in (json.loads(line),)
        }
        runs.setdefault(name, []).append(records)
    off_runs = runs.get("off", [])
    on_runs = runs.get("on", [])
    if not off_runs or not on_runs:
        raise SystemExit("timing needs at least one off and one on arm")
    shared = set(off_runs[0])
    for records in off_runs[1:] + on_runs:
        shared &= set(records)
    rows: list[dict[str, str]] = []
    for part_id in sorted(shared):
        off = [records[part_id] for records in off_runs]
        on = [records[part_id] for records in on_runs]
        off_emit = [float(row["emit_ms"]) for row in off if row.get("emit_ms") is not None]
        on_emit = [float(row["emit_ms"]) for row in on if row.get("emit_ms") is not None]
        off_median = _median(off_emit)
        on_median = _median(on_emit)
        delta = (
            None
            if off_median is None or on_median is None
            else on_median - off_median
        )
        ratio = (
            None
            if not off_median or on_median is None
            else on_median / off_median
        )
        rows.append(
            {
                "part_id": part_id,
                "off_runs": len(off_runs),
                "off_statuses": ";".join(str(row.get("status", "")) for row in off),
                "off_median_emit_ms": "" if off_median is None else f"{off_median:.3f}",
                "on_runs": len(on_runs),
                "on_statuses": ";".join(str(row.get("status", "")) for row in on),
                "on_median_emit_ms": "" if on_median is None else f"{on_median:.3f}",
                "delta_ms": "" if delta is None else f"{delta:.3f}",
                "ratio": "" if ratio is None else f"{ratio:.4f}",
            }
        )
    classifier._write_csv(out_csv, TIMING_COLUMNS, rows)
    ratios = [float(row["ratio"]) for row in rows if row["ratio"]]
    return {
        "rows": len(rows),
        "off_runs": len(off_runs),
        "on_runs": len(on_runs),
        "median_ratio": None if not ratios else round(_median(ratios), 4),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--group-csv", type=Path, default=DEFAULT_GROUP_CSV)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--timeout-s", type=float, default=DEFAULT_TIMEOUT_S)
    parser.add_argument("--list", action="store_true", help="print one group spec per line")
    parser.add_argument(
        "--list-parts", action="store_true", help="print the distinct part ids"
    )
    parser.add_argument("--group", help="SHA256:FACE:COMPONENT to measure")
    parser.add_argument(
        "--decoded-part",
        metavar="SHA256",
        help="probe one part's decoded refine and close-band groups",
    )
    parser.add_argument("--out-jsonl-dir", type=Path)
    parser.add_argument("--build", action="store_true", help="merge JSONL records into the CSV")
    parser.add_argument(
        "--build-decoded",
        action="store_true",
        help="merge decoded-probe JSONL records into the two decoded CSVs",
    )
    parser.add_argument("--jsonl-dir", type=Path)
    parser.add_argument("--out-csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument(
        "--out-parts-csv", type=Path, default=DATA / "n426-decoded-parts.csv"
    )
    parser.add_argument(
        "--out-groups-csv", type=Path, default=DATA / "n426-decoded-groups.csv"
    )
    parser.add_argument("--check", action="store_true", help="validate the committed CSV")
    parser.add_argument(
        "--check-decoded", action="store_true", help="validate the decoded probe CSVs"
    )
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument(
        "--timing",
        action="store_true",
        help="build the paired off/on emit-time CSV from cohort run dirs",
    )
    parser.add_argument(
        "--arm",
        action="append",
        default=[],
        metavar="NAME:DIR",
        help="off:DIR or on:DIR cohort run directory (repeat for repeats)",
    )
    parser.add_argument(
        "--out-timing-csv", type=Path, default=DATA / "n426-h3-emit-timing.csv"
    )
    args = parser.parse_args(argv)

    census = close_rows(args.group_csv)
    if args.timing:
        print(
            json.dumps(timing(args.arm, args.out_timing_csv), sort_keys=True)
        )
        return 0
    if args.list:
        for row in census:
            print(group_spec(row))
        return 0
    if args.list_parts:
        for part_id in sorted({row["part_id"] for row in census}):
            print(part_id)
        return 0
    if args.decoded_part:
        if args.out_jsonl_dir is None:
            parser.error("--decoded-part needs --out-jsonl-dir")
        rows = [row for row in census if row["part_id"] == args.decoded_part]
        if not rows:
            parser.error(f"{args.decoded_part} owns no close-band group")
        record = probe_decoded_part(
            args.decoded_part, rows, args.corpus_root, args.timeout_s
        )
        args.out_jsonl_dir.mkdir(parents=True, exist_ok=True)
        path = args.out_jsonl_dir / f"decoded-{args.decoded_part[:12]}.jsonl"
        path.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
        print(
            json.dumps(
                {
                    "part_id": record["part_id"][:12],
                    "status": record["status"],
                    "unfitted_count": record["unfitted_count"],
                    "exact_ready": record["exact_ready"],
                    "elapsed_s": record["elapsed_s"],
                },
                sort_keys=True,
            )
        )
        return 0 if record["status"] == "ok" else 2
    if args.group:
        if args.out_jsonl_dir is None:
            parser.error("--group needs --out-jsonl-dir")
        record = measure_group(
            args.group, _census_by_key(census), args.corpus_root, args.timeout_s
        )
        args.out_jsonl_dir.mkdir(parents=True, exist_ok=True)
        name = f"{record['part_id'][:12]}-{record['face_id']}-{record['component_id']}.jsonl"
        with (args.out_jsonl_dir / name).open("w", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
        print(json.dumps(record, sort_keys=True))
        return 0 if record["status"] == "measured" else 2
    if args.build:
        if args.jsonl_dir is None:
            parser.error("--build needs --jsonl-dir")
        print(json.dumps(build(args.group_csv, args.jsonl_dir, args.out_csv), sort_keys=True))
        return 0
    if args.build_decoded:
        if args.jsonl_dir is None:
            parser.error("--build-decoded needs --jsonl-dir")
        print(
            json.dumps(
                build_decoded(
                    args.jsonl_dir, args.out_parts_csv, args.out_groups_csv
                ),
                sort_keys=True,
            )
        )
        return 0
    if args.check:
        return check(args.group_csv, args.csv)
    if args.check_decoded:
        return check_decoded(args.out_parts_csv, args.out_groups_csv)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
