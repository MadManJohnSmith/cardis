#!/usr/bin/env python3
"""Issue #83 acceptance verdict on the TR-1700 CATIA oracle (dyn-26).

Measures the real acceptance criterion
(``docs/agents/archive/exact-step-coding-plan-2026-12-06.md`` section 1, Issue
#83): **more than 50% of CATIA faces matched in at least 5 of the 9
TR-1700 reference STEPs**, using STEP files exported by *our* pipeline

    export_mesh_with_faces -> refine_face_groups -> render_exact_solid_step

(``exact_step_emitter.emit_exact_step``) for the CATParts the committed W9
join (``docs/evidence/data/catia-step-oracle-join.csv``) assigns to those
STEPs, and the oracle matcher ``step_oracle_fidelity.py`` (per-instance W9
poses, unit normalisation, optimal solid pairing) as the judge.

Two phases, both resumable:

* **Export** -- every distinct CATPart stem of the join is emitted once,
  with the corpus-run conventions (per-part ``SIGALRM`` cap, one heavy
  process at a time, the caller supplies ``ulimit``/``flock``).  Rows are
  appended to ``--out-dir/parts.jsonl`` and flushed per part; emitted STEP
  text goes to ``--out-dir/exported/<stem>.stp``.  Both stay outside git.
  A refusal (open shell, unsupported surface, spline edge, ...) is a row,
  never an abort.
* **Match** -- the 9 reference STEPs are evaluated one CATPart instance at
  a time: each oracle solid gets its own W9 pose (inverse, part frame) and
  is paired (``pair_solids``) against the exported solids its product's
  CATPart owns.  A CATPart file instantiated N times in an assembly is
  one export serving N identical instances -- the unit of our pipeline is
  the CATPart, so reuse across *instances* is the honest model, while a
  single instance is still a strict 1:1 face match.  Nothing is tuned:
  the matcher's own bands, count gate, half-cylinder equivalence and
  reason codes decide.

Outputs (committed):

* ``--per-step-csv`` (default ``docs/evidence/data/issue83-verdict-per-step.csv``)
  -- one row per reference STEP: oracle solids/faces, faces matched
  (strict and half-cylinder equivalence), percentages, Issue #83 flags,
  paired/complete solids, parts exported/failed with the failure-cause
  taxonomy, and unmatched oracle faces per surface type.
* ``--summary-csv`` (default ``docs/evidence/data/issue83-verdict-summary.csv``)
  -- long format ``section,key,count,fraction``: verdict counts, face
  totals, unmatched taxonomy by surface, reason and surface x reason,
  part-failure taxonomy and the optimistic upper bounds of adding
  B-spline / conic support (derived from the taxonomy only).

``--selftest`` exercises the aggregation and both writers on a synthetic
9-STEP fixture; it needs neither the corpus nor the oracle JSONL.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import exact_step_emitter  # noqa: E402
import step_oracle_fidelity as sof  # noqa: E402
from exact_step_corpus_run import PartTimeout, _wall_clock_cap  # noqa: E402

# ---------------------------------------------------------------------------
# Contract
# ---------------------------------------------------------------------------

PER_STEP_HEADER = [
    "step_file",
    "oracle_solids",
    "oracle_faces_total",
    "faces_matched_strict",
    "faces_matched_halfcyl",
    "pct_faces_strict",
    "pct_faces_halfcyl",
    "issue83_step_strict",
    "issue83_step_halfcyl",
    "solids_paired",
    "solids_complete_strict",
    "solids_complete_equiv",
    "parts_total",
    "parts_exported",
    "parts_failed",
    "part_failure_causes",
    "unmatched_plane",
    "unmatched_cylindrical",
    "unmatched_conical",
    "unmatched_spherical",
    "unmatched_toroidal",
    "unmatched_bspline",
    "unmatched_other",
]

SUMMARY_HEADER = ["section", "key", "count", "fraction"]

#: One row per credited oracle face (N-502): the pair the matcher credited
#: and the measured surface parameters difference.  ``distance_mm`` is
#: ``step_oracle_fidelity.compare_surfaces``'s distance (offset / radius /
#: apex / centre difference, B-spline Hausdorff), the same quantity the
#: tolerance band gates; the per-STEP p95 is its nearest-rank percentile.
MATCHED_HEADER = [
    "step_file",
    "product_name",
    "solid_eid",
    "oracle_face_index",
    "our_face_index",
    "entity",
    "credit",
    "angle_rad",
    "distance_mm",
]

#: Oracle surface entity -> per-step unmatched column.
SURFACE_COLUMNS = {
    "PLANE": "unmatched_plane",
    "CYLINDRICAL_SURFACE": "unmatched_cylindrical",
    "CONICAL_SURFACE": "unmatched_conical",
    "SPHERICAL_SURFACE": "unmatched_spherical",
    "TOROIDAL_SURFACE": "unmatched_toroidal",
    "B_SPLINE_SURFACE_WITH_KNOTS": "unmatched_bspline",
    "UNKNOWN": "unmatched_other",
}
SURFACE_ORDER = tuple(SURFACE_COLUMNS)
#: Surface families the upper bound adds support for.
CONIC_FAMILY = ("CONICAL_SURFACE", "SPHERICAL_SURFACE", "TOROIDAL_SURFACE")
BSPLINE_FAMILY = ("B_SPLINE_SURFACE_WITH_KNOTS",)

UNMATCHED_REASONS = (
    "missing_solid_export",
    "unsupported_surface_type",
    "angle_mismatch",
    "offset_or_radius_mismatch",
    "extra_or_missing_face_count",
    "frame_unaligned",
)

ISSUE83_THRESHOLD = 50.0
ISSUE83_NEED = 5

PART_STATUSES = ("exported", "refused", "error")

_HELDOUT_V2_MARKERS = ("heldout-v2", "heldout_v2")

_CAUSE_RE = re.compile(r"[^A-Za-z0-9_.-]+")


class UsageError(RuntimeError):
    """Bad CLI/config usage (exit code 2)."""


def _ensure_no_heldout_v2(*values: object) -> None:
    """Refuse any path that would open the sealed held-out v2 split."""
    for value in values:
        lowered = str(value).lower()
        for marker in _HELDOUT_V2_MARKERS:
            if marker in lowered:
                raise UsageError(
                    f"refusing {value!r}: the heldout-v2 split must never be opened"
                )


def _ensure_outside_repo(path: Path) -> None:
    """Our emitted STEPs are runtime output: never inside the checkout."""
    resolved = path.resolve()
    if resolved == ROOT or ROOT in resolved.parents:
        raise UsageError(
            f"--out-dir {path} is inside the repository checkout; our emitted "
            "STEPs stay out of git (use ~/.local/state/catpart-parser/...)"
        )


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------


def fmt_number(value: float | None) -> str:
    """Deterministic CSV float (9 significant digits, empty for None)."""
    if value is None:
        return ""
    return f"{float(value):.9g}"


def cause_label(refusal: str | None, status: str = "error") -> str:
    """Groupable failure label: at most two ``:``-separated class tokens.

    Emitter refusals embed measured values (``rule3: ...``), so only the
    class prefix is kept: the second token survives only when it is a
    single short word (``unsupported-surface:CONICAL_SURFACE``,
    ``fit-failed:ValueError``), never a message.  Every character outside
    ``[A-Za-z0-9_.-]`` is folded to ``_`` so the ``cause:count;...`` cell
    always parses.
    """
    text = str(refusal) if refusal else status
    pieces = text.split(":")
    parts = [pieces[0]]
    if len(pieces) > 1:
        second = pieces[1].strip()
        if second and len(second) <= 40 and not any(c.isspace() for c in second):
            parts.append(second)
    cleaned = []
    for piece in parts:
        token = _CAUSE_RE.sub("_", piece).strip("_")
        cleaned.append(token or "unknown")
    return ":".join(cleaned)


def parse_cause_cell(cell: str) -> Counter:
    """Parse ``cause:count;cause:count`` (empty cell -> empty counter)."""
    counts: Counter = Counter()
    if not cell:
        return counts
    for item in cell.split(";"):
        if not item:
            continue
        label, sep, number = item.rpartition(":")
        if not sep or not label:
            raise ValueError(f"malformed cause item {item!r}")
        counts[label] += int(number)
    return counts


def format_cause_cell(counts: Counter) -> str:
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return ";".join(f"{label}:{n}" for label, n in ordered)


# ---------------------------------------------------------------------------
# Export phase
# ---------------------------------------------------------------------------


def join_stems_by_step(join_rows: list[dict]) -> dict[str, list[str]]:
    """Distinct CATPart stems per STEP, in first-appearance order."""
    per_step: dict[str, list[str]] = {}
    for row in join_rows:
        step = row.get("step_file") or ""
        if not step:
            continue
        bucket = per_step.setdefault(step, [])
        seen = set(bucket)
        for stem in (row.get("catpart_stem") or "").split(";"):
            stem = stem.strip()
            if stem and stem not in seen:
                bucket.append(stem)
                seen.add(stem)
    return per_step


def all_join_stems(join_rows: list[dict]) -> list[str]:
    return sorted({stem for stems in join_stems_by_step(join_rows).values()
                   for stem in stems})


def resolve_catpart(catparts_dir: Path, stem: str) -> Path | None:
    """Exact ``<stem>.CATPart``; a unique case-insensitive hit is accepted."""
    exact = catparts_dir / f"{stem}.CATPart"
    if exact.is_file():
        return exact
    matches = [p for p in catparts_dir.glob("*.CATPart")
               if p.stem.casefold() == stem.casefold()]
    return matches[0] if len(matches) == 1 else None


def load_part_rows(path: Path) -> dict[str, dict]:
    """Last row per stem wins (``--retry-failed`` appends replacements)."""
    rows: dict[str, dict] = {}
    if not path.is_file():
        return rows
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                print(f"warning: skipping malformed parts row {line[:100]!r}",
                      file=sys.stderr)
                continue
            if row.get("stem"):
                rows[str(row["stem"])] = row
    return rows


def export_one(stem: str, path: Path, exported_dir: Path,
               timeout_s: float | None) -> dict:
    """Emit one CATPart; never raises for a part defect."""
    started = time.perf_counter()
    row = {"stem": stem, "status": "error", "refusal": None, "n_faces": 0,
           "by_surface": {}, "elapsed_ms": None, "step_name": None}
    try:
        with _wall_clock_cap(timeout_s):
            export, _vertices, _triangles = exact_step_emitter.emit_exact_step(path)
    except PartTimeout:
        row["refusal"] = f"timeout: emitter exceeded {timeout_s:g}s"
        row["elapsed_ms"] = round((time.perf_counter() - started) * 1000.0, 3)
        return row
    except Exception as exc:  # noqa: BLE001 - one part never aborts the run
        row["refusal"] = f"emitter: {type(exc).__name__}: {exc}"
        row["elapsed_ms"] = round((time.perf_counter() - started) * 1000.0, 3)
        return row
    row["elapsed_ms"] = round((time.perf_counter() - started) * 1000.0, 3)
    faces = list(getattr(export, "faces", ()) or ())
    row["n_faces"] = len(faces)
    row["by_surface"] = dict(sorted(Counter(
        str(getattr(face, "entity", "?")) for face in faces).items()))
    refusal = getattr(export, "refusal", None)
    step_text = str(getattr(export, "step_text", "") or "")
    if refusal is not None or not step_text:
        row["status"] = "refused"
        row["refusal"] = str(refusal or "render-failed:empty-step-text")
        return row
    name = f"{stem}.stp"
    exported_dir.mkdir(parents=True, exist_ok=True)
    (exported_dir / name).write_text(step_text, encoding="utf-8")
    row["status"] = "exported"
    row["step_name"] = name
    return row


def run_export(stems: list[str], catparts_dir: Path, out_dir: Path,
               timeout_s: float | None, resume: bool, retry_failed: bool,
               limit: int | None = None) -> dict[str, dict]:
    """Emit every stem once, streaming rows to ``out_dir/parts.jsonl``."""
    parts_jsonl = out_dir / "parts.jsonl"
    exported_dir = out_dir / "exported"
    rows = load_part_rows(parts_jsonl) if resume else {}
    if retry_failed:
        rows = {stem: row for stem, row in rows.items()
                if row.get("status") == "exported"}
    pending = [stem for stem in stems if stem not in rows]
    if limit is not None:
        pending = pending[:limit]
    out_dir.mkdir(parents=True, exist_ok=True)
    mode = "a" if resume else "w"
    with parts_jsonl.open(mode, encoding="utf-8") as out:
        for index, stem in enumerate(pending, start=1):
            path = resolve_catpart(catparts_dir, stem)
            if path is None:
                row = {"stem": stem, "status": "error",
                       "refusal": "catpart-not-found", "n_faces": 0,
                       "by_surface": {}, "elapsed_ms": None, "step_name": None}
            else:
                row = export_one(stem, path, exported_dir, timeout_s)
            out.write(json.dumps(row) + "\n")
            out.flush()
            rows[stem] = row
            print(f"[{index}/{len(pending)}] {stem} {row['status']} "
                  f"{row['refusal'] or ''} ({row['elapsed_ms']} ms)",
                  file=sys.stderr, flush=True)
    return rows


# ---------------------------------------------------------------------------
# Match phase
# ---------------------------------------------------------------------------


def load_exported_solids(exported_dir: Path) -> tuple[list[sof.Solid], list[str]]:
    """Parse our emitted STEPs, isolating one bad file."""
    solids: list[sof.Solid] = []
    failures: list[str] = []
    if not exported_dir.is_dir():
        return solids, failures
    for path in sorted(exported_dir.rglob("*")):
        if path.suffix.lower() not in (".stp", ".step"):
            continue
        try:
            solids.extend(sof.parse_exported_step(path))
        except Exception as exc:  # noqa: BLE001 - reported, never fatal
            failures.append(f"{path.name}: {type(exc).__name__}: {exc}")
    return solids, failures


def _surface_column(entity: str) -> str:
    return SURFACE_COLUMNS.get(entity, "unmatched_other")


def _taxonomy_entity(entity: str) -> str:
    """Oracle entity for the summary taxonomy (unknown -> ``UNKNOWN``).

    Keeps the summary surface rows exactly aligned with the per-step
    ``unmatched_*`` columns, so a checker can cross-sum both.
    """
    return entity if entity in SURFACE_COLUMNS else "UNKNOWN"


def evaluate_step_instances(
    step: str,
    oracle_solids: list[sof.Solid],
    mine: list[sof.Solid],
    transform,
    join_rows: list[dict],
    band: sof.Band = sof.STANDARD,
) -> tuple[dict, list[tuple[str, str, str]]]:
    """Match one STEP instance by instance against its CATPart exports.

    Returns the per-step row (without part statuses) and the unmatched
    ``(step, entity, reason)`` triples.  Each oracle solid is judged on its
    own pose and paired optimally against the exported solids its CATPart
    owns; instances of one CATPart share the export by construction.
    """
    allowed = sof._allowed_pairs(step, oracle_solids, mine, join_rows)
    # Per-occurrence poses: a product with as many resolved walk occurrences
    # as oracle solids carries a LIST in occurrence order, so each solid must
    # consume its own entry (dyn-73 semantics), never occurrence 0 repeated.
    per_solid = sof._per_solid_transforms(transform, oracle_solids)
    row: dict[str, object] = {
        "step_file": step,
        "oracle_solids": len(oracle_solids),
        "oracle_faces_total": sum(len(s.faces) for s in oracle_solids),
        "faces_matched_strict": 0,
        "faces_matched_halfcyl": 0,
        "solids_paired": 0,
        "solids_complete_strict": 0,
        "solids_complete_equiv": 0,
    }
    unmatched: list[tuple[str, str, str]] = []
    for oi, solid in enumerate(oracle_solids):
        pose = per_solid[oi]
        placed = sof.Solid(
            solid.step_file, solid.solid_eid, solid.solid_name,
            solid.product_name,
            [sof.transform_surface(face, pose) for face in solid.faces],
            solid.volume, solid.unit_clause,
        )
        candidate_idx = (sorted(allowed.get(oi, ())) if allowed is not None
                         else list(range(len(mine))))
        candidates = [mine[mi] for mi in candidate_idx]
        if not candidates:
            for face in placed.faces:
                unmatched.append((step, face.entity, "missing_solid_export"))
            continue
        paired = sof.pair_solids(candidates, [placed], band=band)
        pair = paired.get(0)
        if pair is None:
            for face in placed.faces:
                unmatched.append((step, face.entity, "missing_solid_export"))
            continue
        mi, match = pair
        row["solids_paired"] += 1
        row["faces_matched_strict"] += match.strict
        row["faces_matched_halfcyl"] += match.equiv
        if match.strict == len(placed.faces):
            row["solids_complete_strict"] += 1
        if match.equiv == len(placed.faces):
            row["solids_complete_equiv"] += 1
        credited = ({j for _, j in match.pairs}
                    | {j for _, j in match.halfcyl_extra})
        pairs = [(i, j, "strict") for i, j in match.pairs]
        pairs += [(i, j, "halfcyl") for i, j in match.halfcyl_extra]
        distances = row.setdefault("matched_pairs", [])
        for i, j, credit in pairs:
            diff = sof.compare_surfaces(candidates[mi].faces[i], placed.faces[j])
            distances.append(
                (step, placed.product_name, placed.solid_eid, j, i,
                 placed.faces[j].entity, credit, diff.angle, diff.distance)
            )
        for fi, face in enumerate(placed.faces):
            if fi in credited:
                continue
            reason, _detail = sof.classify_unmatched(
                face, candidates[mi].faces, band, pose.label)
            unmatched.append((step, face.entity, reason))
    return row, unmatched


def finalize_step_row(row: dict, unmatched: list[tuple[str, str, str]],
                      parts: list[dict],
                      exported_stems: set[str] | None = None) -> dict:
    """Derive percentages, flags, part statuses and unmatched columns.

    ``exported_stems`` (the ``.stp`` files actually present) is the
    authority for "exported" when given: a parts row that claims an export
    whose file is missing is a failure with cause ``export-missing``, never
    silent success.
    """
    total = int(row["oracle_faces_total"])
    strict = int(row["faces_matched_strict"])
    halfcyl = int(row["faces_matched_halfcyl"])
    row["pct_faces_strict"] = 100.0 * strict / total if total else 0.0
    row["pct_faces_halfcyl"] = 100.0 * halfcyl / total if total else 0.0
    row["issue83_step_strict"] = int(row["pct_faces_strict"] > ISSUE83_THRESHOLD)
    row["issue83_step_halfcyl"] = int(row["pct_faces_halfcyl"] > ISSUE83_THRESHOLD)
    row["parts_total"] = len(parts)
    causes: Counter = Counter()
    exported = 0
    for part in parts:
        stem = str(part.get("stem", ""))
        if exported_stems is None:
            is_exported = part.get("status") == "exported"
        else:
            is_exported = stem in exported_stems
        if is_exported:
            exported += 1
        elif part.get("status") == "exported":
            causes["export-missing"] += 1
        else:
            causes[cause_label(part.get("refusal"),
                               str(part.get("status", "error")))] += 1
    row["parts_exported"] = exported
    row["parts_failed"] = row["parts_total"] - exported
    row["part_failure_causes"] = format_cause_cell(causes)
    surface = Counter(_surface_column(entity) for _step, entity, _reason
                      in unmatched)
    for column in SURFACE_COLUMNS.values():
        row[column] = surface.get(column, 0)
    return row


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------


def _pct(matched: int, total: int) -> float:
    return 100.0 * matched / total if total else 0.0


def _steps_over_50(rows: list[dict], extra_by_step: dict[str, int] | None = None
                   ) -> int:
    count = 0
    for row in rows:
        extra = (extra_by_step or {}).get(str(row["step_file"]), 0)
        total = int(row["oracle_faces_total"])
        matched = int(row["faces_matched_halfcyl"]) + extra
        if _pct(matched, total) > ISSUE83_THRESHOLD:
            count += 1
    return count


def build_summary(
    rows: list[dict], unmatched: list[tuple[str, str, str]]
) -> list[tuple[str, str, int, float | None]]:
    """Long-format summary, every cell derivable from the written CSVs."""
    out: list[tuple[str, str, int, float | None]] = []
    total_faces = sum(int(row["oracle_faces_total"]) for row in rows)
    strict = sum(int(row["faces_matched_strict"]) for row in rows)
    halfcyl = sum(int(row["faces_matched_halfcyl"]) for row in rows)
    unmatched_total = total_faces - halfcyl
    pcts_strict = [float(row["pct_faces_strict"]) for row in rows]
    pcts_half = [float(row["pct_faces_halfcyl"]) for row in rows]
    over_strict = sum(int(row["issue83_step_strict"]) for row in rows)
    over_half = sum(int(row["issue83_step_halfcyl"]) for row in rows)

    out.append(("verdict", "steps_evaluated", len(rows), None))
    out.append(("verdict", "steps_over_50_strict", over_strict, None))
    out.append(("verdict", "steps_over_50_halfcyl", over_half, None))
    out.append(("verdict", "issue83_strict",
                int(sof.issue_83_verdict(pcts_strict, ISSUE83_THRESHOLD,
                                         ISSUE83_NEED)),
                over_strict / len(rows) if rows else None))
    out.append(("verdict", "issue83_halfcyl",
                int(sof.issue_83_verdict(pcts_half, ISSUE83_THRESHOLD,
                                         ISSUE83_NEED)),
                over_half / len(rows) if rows else None))

    out.append(("faces", "oracle_total", total_faces, None))
    out.append(("faces", "matched_strict", strict,
                strict / total_faces if total_faces else None))
    out.append(("faces", "matched_halfcyl", halfcyl,
                halfcyl / total_faces if total_faces else None))
    out.append(("faces", "unmatched_total", unmatched_total,
                unmatched_total / total_faces if total_faces else None))

    surface = Counter(_taxonomy_entity(entity) for _step, entity, _reason
                      in unmatched)
    for entity in SURFACE_ORDER:
        count = surface.get(entity, 0)
        out.append(("unmatched_surface", entity, count,
                    count / total_faces if total_faces else None))
    reason = Counter(reason for _step, _entity, reason in unmatched)
    for key in UNMATCHED_REASONS:
        count = reason.get(key, 0)
        out.append(("unmatched_reason", key, count,
                    count / unmatched_total if unmatched_total else None))
    pair = Counter((_taxonomy_entity(entity), why)
                   for _step, entity, why in unmatched)
    for entity in SURFACE_ORDER:
        for why in UNMATCHED_REASONS:
            count = pair.get((entity, why), 0)
            out.append(("unmatched_surface_reason", f"{entity}|{why}", count,
                        count / unmatched_total if unmatched_total else None))

    bspline = {str(row["step_file"]): int(row["unmatched_bspline"])
               for row in rows}
    conic = {str(row["step_file"]): sum(int(row[column]) for column in (
        "unmatched_conical", "unmatched_spherical", "unmatched_toroidal"))
        for row in rows}
    both = {step: bspline[step] + conic[step] for step in bspline}
    out.append(("upper_bound", "unmatched_bspline_faces",
                sum(bspline.values()), None))
    out.append(("upper_bound", "unmatched_conic_faces",
                sum(conic.values()), None))
    out.append(("upper_bound", "steps_over_50_if_bspline_supported",
                _steps_over_50(rows, bspline), None))
    out.append(("upper_bound", "steps_over_50_if_conic_supported",
                _steps_over_50(rows, conic), None))
    out.append(("upper_bound", "steps_over_50_if_bspline_and_conic_supported",
                _steps_over_50(rows, both), None))

    parts_total = sum(int(row["parts_total"]) for row in rows)
    parts_exported = sum(int(row["parts_exported"]) for row in rows)
    parts_failed = sum(int(row["parts_failed"]) for row in rows)
    out.append(("part", "parts_total", parts_total, None))
    out.append(("part", "parts_exported", parts_exported,
                parts_exported / parts_total if parts_total else None))
    out.append(("part", "parts_failed", parts_failed,
                parts_failed / parts_total if parts_total else None))
    failures: Counter = Counter()
    for row in rows:
        failures.update(parse_cause_cell(str(row["part_failure_causes"])))
    for label, count in sorted(failures.items(), key=lambda kv: (-kv[1], kv[0])):
        out.append(("part_failure", label, count,
                    count / parts_failed if parts_failed else None))
    return out


# ---------------------------------------------------------------------------
# CSV writers
# ---------------------------------------------------------------------------


def write_per_step_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(PER_STEP_HEADER)
        for row in rows:
            writer.writerow([
                row["step_file"], row["oracle_solids"], row["oracle_faces_total"],
                row["faces_matched_strict"], row["faces_matched_halfcyl"],
                fmt_number(row["pct_faces_strict"]),
                fmt_number(row["pct_faces_halfcyl"]),
                row["issue83_step_strict"], row["issue83_step_halfcyl"],
                row["solids_paired"], row["solids_complete_strict"],
                row["solids_complete_equiv"], row["parts_total"],
                row["parts_exported"], row["parts_failed"],
                row["part_failure_causes"],
                *[row[column] for column in SURFACE_COLUMNS.values()],
            ])


def write_summary_csv(path: Path,
                      rows: list[tuple[str, str, int, float | None]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(SUMMARY_HEADER)
        for section, key, count, fraction in rows:
            writer.writerow([section, key, count,
                             fmt_number(fraction) if fraction is not None else ""])


def write_matched_csv(path: Path, rows: list[tuple]) -> None:
    """One row per credited oracle face: the pair and its measured distance."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(MATCHED_HEADER)
        for row in rows:
            writer.writerow([
                row[0], row[1], row[2], row[3], row[4], row[5], row[6],
                fmt_number(row[7]), fmt_number(row[8]),
            ])


# ---------------------------------------------------------------------------
# Full run
# ---------------------------------------------------------------------------


def run(args: argparse.Namespace) -> int:
    w9_dir: Path = args.w9_dir
    catparts_dir: Path = args.catparts_dir or (w9_dir / "Submarine-Tr-1700-S42-Catia")
    out_dir: Path = args.out_dir
    _ensure_no_heldout_v2(w9_dir, catparts_dir, out_dir, args.oracle_jsonl,
                          args.join_csv, args.per_step_csv, args.summary_csv)
    _ensure_outside_repo(out_dir)
    if not catparts_dir.is_dir():
        raise UsageError(f"CATPart directory not found: {catparts_dir}")
    if not args.join_csv.is_file():
        raise UsageError(f"join CSV not found: {args.join_csv}")
    if not args.oracle_jsonl.is_file():
        raise UsageError(f"oracle JSONL not found: {args.oracle_jsonl}")
    with args.join_csv.open(newline="", encoding="utf-8") as handle:
        join_rows = list(csv.DictReader(handle))
    stems_by_step = join_stems_by_step(join_rows)
    stems = all_join_stems(join_rows)
    print(f"issue83: {len(stems)} CATPart stems over {len(stems_by_step)} STEPs",
          file=sys.stderr)

    if not args.skip_export:
        run_export(stems, catparts_dir, out_dir, args.part_timeout_s,
                   resume=args.resume, retry_failed=args.retry_failed,
                   limit=args.limit)
    if args.export_only:
        print(f"issue83: export-only done ({len(stems)} stems)", file=sys.stderr)
        return 0
    part_rows = load_part_rows(out_dir / "parts.jsonl")

    oracle = sof.load_oracle_jsonl(args.oracle_jsonl)
    oracle_by_step: dict[str, list[sof.Solid]] = defaultdict(list)
    for solid in oracle:
        oracle_by_step[solid.step_file].append(solid)
    mine, parse_failures = load_exported_solids(out_dir / "exported")
    for failure in parse_failures:
        print(f"warning: unparsable export {failure}", file=sys.stderr)
    assigned = sof._assign_step_files(mine, dict(oracle_by_step), join_rows)
    poses = sof.walk_poses(w9_dir, sorted(oracle_by_step))
    # The occurrence-aware walk is what lets _step_transforms hand a product
    # with N occurrences and N oracle solids one placement per solid; without
    # it every product keeps a single name-keyed pose.
    occurrences = sof.walk_occurrences(w9_dir, sorted(oracle_by_step))

    rows: list[dict] = []
    unmatched: list[tuple[str, str, str]] = []
    matched: list[tuple] = []
    exported_stems = {path.stem for path in (out_dir / "exported").glob("*.stp")}
    wanted_steps = set(args.step or ())
    for step in sorted(oracle_by_step):
        if wanted_steps and step not in wanted_steps:
            continue
        solids = oracle_by_step[step]
        transform = sof._step_transforms(step, solids, poses, occurrences)
        raw, step_unmatched = evaluate_step_instances(
            step, solids, assigned.get(step, []), transform, join_rows,
            band=sof.STANDARD)
        parts = [part_rows.get(stem, {"stem": stem, "status": "error",
                                      "refusal": "not-run"})
                 for stem in stems_by_step.get(step, [])]
        row = finalize_step_row(raw, step_unmatched, parts, exported_stems)
        matched.extend(row.pop("matched_pairs", []))
        rows.append(row)
        unmatched.extend(step_unmatched)

    write_per_step_csv(args.per_step_csv, rows)
    write_summary_csv(args.summary_csv, build_summary(rows, unmatched))
    if args.matched_csv is not None:
        write_matched_csv(args.matched_csv, matched)
    pcts = [float(row["pct_faces_halfcyl"]) for row in rows]
    print(f"issue83: {sum(1 for p in pcts if p > ISSUE83_THRESHOLD)}"
          f"/{len(rows)} STEP > 50% faces (halfcyl), verdict="
          f"{sof.issue_83_verdict(pcts, ISSUE83_THRESHOLD, ISSUE83_NEED)}",
          file=sys.stderr)
    print(f"issue83: {args.per_step_csv}")
    print(f"issue83: {args.summary_csv}")
    return 0


# ---------------------------------------------------------------------------
# Selftest: synthetic 9-STEP fixture through the aggregation and writers
# ---------------------------------------------------------------------------


def _selftest_rows() -> tuple[list[dict], list[tuple[str, str, str]]]:
    rows: list[dict] = []
    unmatched: list[tuple[str, str, str]] = []
    for index in range(9):
        step = f"STEP-{index}"
        oracle_faces = 100
        # 5 STEPs at 60% (pass), 4 at 40% (fail): Issue #83 met.
        matched = 60 if index < 5 else 40
        solid = sof.Solid(step, index, "body", f"product-{index}",
                          [sof.Surface("PLANE")] * oracle_faces)
        raw = {
            "step_file": step, "oracle_solids": 1,
            "oracle_faces_total": oracle_faces,
            "faces_matched_strict": matched - 2,
            "faces_matched_halfcyl": matched,
            "solids_paired": 1, "solids_complete_strict": 0,
            "solids_complete_equiv": 0,
        }
        step_unmatched = []
        for face_index in range(oracle_faces - matched):
            if face_index % 4 == 0:
                entity, reason = "B_SPLINE_SURFACE_WITH_KNOTS", \
                    "unsupported_surface_type"
            elif face_index % 4 == 1:
                entity, reason = "CONICAL_SURFACE", "angle_mismatch"
            elif face_index % 4 == 2:
                entity, reason = "PLANE", "offset_or_radius_mismatch"
            else:
                entity, reason = "CYLINDRICAL_SURFACE", "extra_or_missing_face_count"
            step_unmatched.append((step, entity, reason))
        parts = [
            {"stem": f"part{index}", "status": "exported", "refusal": None},
            {"stem": f"fail{index}", "status": "refused",
             "refusal": "unsupported-surface:CONICAL_SURFACE"},
        ]
        rows.append(finalize_step_row(raw, step_unmatched, parts))
        unmatched.extend(step_unmatched)
    return rows, unmatched


def run_selftest() -> int:
    rows, unmatched = _selftest_rows()
    summary = build_summary(rows, unmatched)
    with tempfile.TemporaryDirectory(prefix="issue83-selftest-") as tmp:
        per_step = Path(tmp) / "per-step.csv"
        summary_csv = Path(tmp) / "summary.csv"
        write_per_step_csv(per_step, rows)
        write_summary_csv(summary_csv, summary)
        loaded = list(csv.DictReader(per_step.open(newline="")))
        if len(loaded) != len(rows):
            raise AssertionError("selftest: per-step round trip lost rows")
        stored = {(row["section"], row["key"]): row
                  for row in csv.DictReader(summary_csv.open(newline=""))}
        over = sum(int(row["issue83_step_halfcyl"]) for row in rows)
        if int(stored[("verdict", "steps_over_50_halfcyl")]["count"]) != over:
            raise AssertionError("selftest: verdict count drift")
        if int(stored[("verdict", "issue83_halfcyl")]["count"]) != 1:
            raise AssertionError("selftest: 5/9 must meet Issue #83")
        surface = sum(int(row[column]) for row in rows
                      for column in SURFACE_COLUMNS.values())
        if surface != sum(int(row["oracle_faces_total"])
                          - int(row["faces_matched_halfcyl"]) for row in rows):
            raise AssertionError("selftest: unmatched surface sum drift")
    print("selftest ok: 9-STEP aggregation, verdict boundary, CSV round trip")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Issue #83 verdict on the TR-1700 CATIA oracle (dyn-26).",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--w9-dir", type=Path,
                        help="TR-1700 W9 snapshot (CATProducts + CATParts)")
    parser.add_argument("--catparts-dir", type=Path,
                        help="CATPart directory (default: <w9-dir>/"
                             "Submarine-Tr-1700-S42-Catia)")
    parser.add_argument("--oracle-jsonl", type=Path,
                        help="runtime oracle JSONL from step_oracle_catalog.py")
    parser.add_argument("--join-csv", type=Path,
                        default=ROOT / "docs" / "evidence" / "data"
                        / "catia-step-oracle-join.csv")
    parser.add_argument("--out-dir", type=Path,
                        help="runtime output root OUTSIDE the checkout "
                             "(parts.jsonl + exported/*.stp)")
    parser.add_argument("--per-step-csv", type=Path,
                        default=ROOT / "docs" / "evidence" / "data"
                        / "issue83-verdict-per-step.csv")
    parser.add_argument("--summary-csv", type=Path,
                        default=ROOT / "docs" / "evidence" / "data"
                        / "issue83-verdict-summary.csv")
    parser.add_argument("--matched-csv", type=Path, default=None,
                        help="optional per-credited-face CSV (pair + distance) "
                             "for the p95 distance report")
    parser.add_argument("--part-timeout-s", type=float, default=300.0,
                        help="per-part emitter wall-clock cap (0 disables)")
    parser.add_argument("--resume", action="store_true",
                        help="keep already-recorded parts rows")
    parser.add_argument("--retry-failed", action="store_true",
                        help="re-run parts whose recorded status is not exported")
    parser.add_argument("--skip-export", action="store_true",
                        help="match only what --out-dir already holds")
    parser.add_argument("--export-only", action="store_true",
                        help="export the pending CATParts and stop (for "
                             "sharded export runs; writes no verdict CSV)")
    parser.add_argument("--limit", type=int,
                        help="debug: cap the number of pending parts")
    parser.add_argument("--step", action="append",
                        help="debug: evaluate only this reference STEP "
                             "(repeatable)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.selftest:
        return run_selftest()
    missing = [name for name in ("w9_dir", "oracle_jsonl", "out_dir")
               if getattr(args, name) is None]
    if missing:
        raise UsageError("missing " + ", ".join("--" + n.replace("_", "-")
                                               for n in missing)
                         + " (or use --selftest)")
    return run(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)
