#!/usr/bin/env python3
"""Corner-refit root-cause diagnosis for the cp-07c pilot failures (dyn-18).

The cp-07c pilot (``docs/evidence/2026-12-06-exact-step-wave3-pilot.md``)
refused 185 parts with ``corner-refit-exceeded``.  This script reproduces
the *pilot* corner solver (``exact_solid._refit_corner`` as of pilot
commit ``24f609b``) on every one of those parts, records the state at
the first failing corner, and classifies each part into one root cause:

``precision-floor``
    The pilot's fixed 1e-9 mm residual gate is below the measured
    surface-fit/arithmetic floor at that corner; the truncated-SVD
    candidate is acceptable under the fit-aware residual limit.  The
    float32 ULP is recorded per corner and reported: a scale-aware
    2e-3-vs-8-ULP allowance was A/B-tested and changed zero part
    outcomes, so the fixed contract threshold stays unchanged.
``degenerate-tangent``
    The Jacobian is rank-deficient or ill-conditioned (G1 tangent /
    near-tangent corner); a micro surface-fit residual moves the exact
    intersection by ``sqrt(2 R delta)``, orders of magnitude more than
    the residual.  The pilot's untruncated damped solve took that slide.
``bad-seed``
    Full-rank, well-conditioned Jacobian and a seed inside the fit
    envelope, yet the solver lands on a distant branch with a small
    residual: the seed selected the wrong intersection branch.
``wrong-face-set``
    An incident face does not contain the corner within its own declared
    fit envelope (its residual at the seed exceeds ``max_mm``): the
    corner was assembled from a face that does not meet it.
``real-geometry-mismatch``
    The seed itself is outside the declared fit envelope and the refit
    cannot reach it inside the measured budgets; geometry, not solver.
``other``
    Singular/non-finite solve, decode failure, or an uninstrumented
    stage.

The script deliberately carries a replica of the pilot solver instead of
calling the current ``exact_solid`` implementation: the committed CSV is
a pre-fix measurement and must stay reproducible after the fix.  It also
runs the dyn-18 policy (truncated-SVD solve + fit-aware acceptance) on
the same corner and records the predicted action, so the before/after
story is computable from one CSV.

Usage::

    python scripts/triage/diag_corner_refit.py \
        --parts-csv docs/evidence/data/exact-step-wave3-pilot-parts.csv \
        --corpus-root /home/alan/dev/catpart-corpus \
        --out docs/evidence/data/corner-refit-diag.csv
    python scripts/triage/diag_corner_refit.py --summary \
        --out docs/evidence/data/corner-refit-diag.csv
    python scripts/triage/diag_corner_refit.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from exact_step_emitter import _reindex_face_keys  # noqa: E402

from catpart.brep import exact_solid as es  # noqa: E402
from catpart.brep import quadric_intersections as qi  # noqa: E402
from catpart.brep.surface_fit import refine_face_groups  # noqa: E402
from catpart.geometry.export import export_mesh_with_faces  # noqa: E402

Point = tuple[float, float, float]

#: The pilot's fixed gates (cp-07c, exact_solid at 24f609b).
PILOT_RESIDUAL_TOL_MM = 1e-9
PILOT_SHIFT_TOL_MM = 2.0e-3

#: The dyn-18 policy constants (kept in sync with exact_solid).
RANK_TOL = 1e-2
#: Measurement-only: the pilot's large-coordinate slides reached 4.6 ULPs.
FLOAT32_ULPS = 8.0

COORDINATE_BREAK_MM = 1000.0
ROOT_CAUSES = (
    "precision-floor",
    "degenerate-tangent",
    "bad-seed",
    "wrong-face-set",
    "real-geometry-mismatch",
    "other",
)

COLUMNS = [
    "sha256",
    "ceiling_class",
    "local_path",
    "stratum",
    "has_cylinder",
    "corner",
    "stage",
    "is_first_failure",
    "legacy_gate",
    "legacy_shift_mm",
    "legacy_residual_after_mm",
    "legacy_residual_seed_mm",
    "coordinate_magnitude_mm",
    "f32_ulp_mm",
    "shift_over_ulp",
    "n_faces",
    "face_entities",
    "face_provenances",
    "face_max_mm",
    "seed_residuals_mm",
    "face_max_mms_mm",
    "jacobian_rank",
    "jacobian_condition",
    "seed_residual_max_mm",
    "residual_limit_mm",
    "shift_limit_mm",
    "seed_within_fit",
    "dyn18_action",
    "dyn18_shift_mm",
    "dyn18_residual_mm",
    "dyn18_refusal",
    "corner_class",
    "part_class",
]


# ---------------------------------------------------------------------------
# Small numeric helpers
# ---------------------------------------------------------------------------


def _f32_ulp(magnitude: float) -> float:
    magnitude = abs(magnitude)
    if magnitude == 0.0:
        return 2.0**-149
    return math.ldexp(1.0, math.frexp(magnitude)[1] - 24)


def _condition(rows: Sequence[Point]) -> tuple[int, float]:
    unique, _indices = qi._deduplicate_rows(rows)
    if not unique:
        return 0, math.inf
    eigenvalues, _ = qi._jacobi_eigh(qi._normal_equations(unique))
    largest = max(eigenvalues[0], 0.0)
    if largest <= 0.0:
        return 0, math.inf
    cutoff = RANK_TOL * RANK_TOL * largest
    kept = [value for value in eigenvalues if value > cutoff]
    if not kept:
        return 0, math.inf
    return len(kept), math.sqrt(largest / min(kept))


def _seed_state(
    surfaces: Sequence[es.FaceSurface], seed: Point
) -> tuple[list[float], int, float]:
    values: list[float] = []
    rows: list[Point] = []
    for surface in surfaces:
        value, gradient = es._signed_distance_gradient(surface, seed)
        values.append(value)
        rows.append(gradient)
    rank, condition = _condition(rows)
    return values, rank, condition


# ---------------------------------------------------------------------------
# Pilot solver replica (exact_solid._refit_corner at pilot commit 24f609b)
# ---------------------------------------------------------------------------


@dataclass
class LegacyRefit:
    point: Point
    shift_mm: float
    residual_mm: float
    seed_residual_mm: float
    gate: str | None
    failure: str | None = None
    iterations: int = 0


def legacy_refit(
    surfaces: Sequence[es.FaceSurface], seed: Point
) -> LegacyRefit:
    """Faithful copy of the cp-07c damped Gauss-Newton corner refit."""
    seed_values = [
        abs(es._signed_distance_gradient(surface, seed)[0])
        for surface in surfaces
    ]
    seed_residual = max(seed_values, default=0.0)
    point = seed
    scale = max(1.0, es._norm(point))
    residual = math.inf
    iterations = 0
    for iteration in range(es._CORNER_GN_MAX_ITERATIONS):
        iterations = iteration + 1
        values: list[float] = []
        rows: list[Point] = []
        for surface in surfaces:
            value, gradient = es._signed_distance_gradient(surface, point)
            values.append(value)
            rows.append(gradient)
        residual = max((abs(value) for value in values), default=0.0)
        if residual < es.CORNER_GN_RESIDUAL_MM:
            break
        jjt = [
            [es._dot(rows[i], rows[j]) for j in range(len(rows))]
            for i in range(len(rows))
        ]
        damping = 1e-12 * scale * scale
        step: Point | None = None
        for _attempt in range(10):
            damped = [
                [
                    jjt[i][j] + (damping if i == j else 0.0)
                    for j in range(len(rows))
                ]
                for i in range(len(rows))
            ]
            multiplier = es._solve_square(damped, values)
            if multiplier is not None:
                step = (0.0, 0.0, 0.0)
                for coefficient, row in zip(multiplier, rows):
                    step = es._sub(step, es._scale(row, coefficient))
                if all(math.isfinite(component) for component in step):
                    break
                step = None
            damping = max(damping * 10.0, 1e-18)
        if step is None:
            return LegacyRefit(
                seed, 0.0, residual, seed_residual, None, "singular", iterations
            )
        point = es._add(point, step)
        if not all(math.isfinite(component) for component in point):
            return LegacyRefit(
                seed, 0.0, residual, seed_residual, None, "non-finite", iterations
            )
        if es._norm(step) <= 1e-14:
            break
    residual = max(
        (
            abs(es._signed_distance_gradient(surface, point)[0])
            for surface in surfaces
        ),
        default=0.0,
    )
    shift = es._norm(es._sub(point, seed))
    if residual > PILOT_RESIDUAL_TOL_MM:
        gate = "residual"
    elif shift > PILOT_SHIFT_TOL_MM:
        gate = "shift"
    else:
        gate = None
    return LegacyRefit(point, shift, residual, seed_residual, gate, None, iterations)


# ---------------------------------------------------------------------------
# Per-corner record
# ---------------------------------------------------------------------------


@dataclass
class CornerRecord:
    corner: int
    stage: str
    seed: Point
    surfaces: tuple[es.FaceSurface, ...]
    legacy: LegacyRefit
    seed_values: list[float]
    rank: int
    condition: float
    dyn18_action: str
    dyn18_shift: float
    dyn18_residual: float
    dyn18_refusal: str | None
    corner_class: str
    detail: str = ""
    extras: dict[str, Any] = field(default_factory=dict)


def _classify_corner(
    record: CornerRecord,
    residual_limit: float,
    shift_limit: float,
    face_envelopes: Sequence[float],
) -> str:
    """Classify one failing corner from the recorded measurements.

    Priority is by mechanism, not by which gate happened to fire first:

    1. the dyn-18 policy itself refuses the corner -> the geometry does
       not meet inside the measured budgets (``real-geometry-mismatch``);
    2. an incident face misses the seed by more than its own declared fit
       envelope -> the corner was assembled from a face that does not
       contain it (also ``real-geometry-mismatch``);
    3. rank-deficient/ill-conditioned Jacobian -> ``degenerate-tangent``
       (the pilot's slide is ``sqrt(2 R delta)`` along the near-null
       mode; redundant coplanar faces land here too);
    4. a full-rank, well-conditioned seed inside the fit envelope that
       the solver jumps away from -> ``bad-seed``;
    5. the candidate is acceptable and the pilot's fixed floor is below
       the measured precision (float32 step or fit/arithmetic residual)
       -> ``precision-floor``;
    6. anything else -> ``other``.

    ``wrong-face-set`` is deliberately not inferred from rank alone: the
    pilot contains many legitimate 4-face overdetermined corners with
    rank 3, and a rank below the face count is normal for coplanar
    faces.  A face is only called wrong through rule 2.
    """
    legacy = record.legacy
    magnitude = max(abs(component) for component in record.seed)
    arithmetic = 32.0 * math.ulp(1.0) * max(1.0, magnitude)
    if legacy.failure is not None:
        return "other"
    if record.dyn18_action == "refused":
        return "real-geometry-mismatch"
    seed_outside = any(
        abs(value) - envelope > max(1e-8, arithmetic)
        for value, envelope in zip(record.seed_values, face_envelopes)
    )
    if seed_outside:
        return "real-geometry-mismatch"
    if record.rank < 3 or record.condition > 10.0:
        return "degenerate-tangent"
    if record.dyn18_action == "seed":
        return "bad-seed"
    if record.dyn18_action == "candidate":
        if (
            legacy.gate == "residual"
            and legacy.residual_mm <= residual_limit
            and legacy.shift_mm <= shift_limit
        ):
            return "precision-floor"
    return "other"


def _dyn18_policy(
    surfaces: Sequence[es.FaceSurface],
    seed: Point,
    solver: Any,
) -> tuple[str, float, float, str | None]:
    """Run the dyn-18 truncated-SVD solve + acceptance on one corner."""
    solved = solver(surfaces, seed)
    shift_limit = es._corner_shift_limit()
    residual_limit = es._corner_residual_limit(surfaces, seed)
    _point, refusal, action = es._accept_corner_refit(
        solved, seed, shift_limit, residual_limit
    )
    return action, solved.shift_mm, solved.residual_mm, refusal


# ---------------------------------------------------------------------------
# One part
# ---------------------------------------------------------------------------


@dataclass
class PartDiagnosis:
    sha256: str
    ceiling_class: str
    local_path: str
    records: list[CornerRecord]
    error: str | None = None


def diagnose_part(
    sha256: str, ceiling_class: str, local_path: str, corpus_root: Path
) -> PartDiagnosis:
    path = corpus_root / local_path
    try:
        data = path.read_bytes()
        _summary, vertices, _triangles, groups = export_mesh_with_faces(data)
    except Exception as error:  # noqa: BLE001 - a decode defect is data
        return PartDiagnosis(
            sha256, ceiling_class, local_path, [], f"decode: {error}"
        )

    try:
        refined, fitted = refine_face_groups(
            vertices, groups, tol_mm=1e-3, merge_cosurface=True
        )
        rewritten, surfaces, _stats = _reindex_face_keys(refined, fitted)
        extraction = es.extract_closed_components(vertices, rewritten)
    except Exception as error:  # noqa: BLE001
        return PartDiagnosis(
            sha256, ceiling_class, local_path, [], f"pipeline: {error}"
        )

    records: list[CornerRecord] = []
    planar_calls: list[tuple[list[Point], list[float], Point | None]] = []
    shell_errors: list[str] = []

    original_solve = es._solve_corner
    original_planes = es._least_squares_planes
    vertex_index_by_seed: dict[Point, int] = {}
    for index, vertex in enumerate(vertices):
        point = (float(vertex[0]), float(vertex[1]), float(vertex[2]))
        vertex_index_by_seed.setdefault(point, index)
    fallback_corner = 0

    def legacy_wrapper(
        corner_surfaces: Sequence[es.FaceSurface], seed: Point
    ) -> es._CornerSolve:
        nonlocal fallback_corner
        corner = vertex_index_by_seed.get(seed)
        if corner is None:
            corner = fallback_corner
            fallback_corner += 1
        legacy = legacy_refit(corner_surfaces, seed)
        seed_values, rank, condition = _seed_state(corner_surfaces, seed)
        action, dyn_shift, dyn_residual, dyn_refusal = _dyn18_policy(
            corner_surfaces, seed, original_solve
        )
        records.append(
            CornerRecord(
                corner=corner,
                stage="corner",
                seed=seed,
                surfaces=tuple(corner_surfaces),
                legacy=legacy,
                seed_values=seed_values,
                rank=rank,
                condition=condition,
                dyn18_action=action,
                dyn18_shift=dyn_shift,
                dyn18_residual=dyn_residual,
                dyn18_refusal=dyn_refusal,
                corner_class="other",
            )
        )
        if legacy.gate is None:
            return es._CornerSolve(
                legacy.point,
                legacy.residual_mm,
                legacy.seed_residual_mm,
                legacy.shift_mm,
                rank,
            )
        # Keep the walk alive past the pilot refusal so every corner in
        # the shell is measured: a neutral solve is accepted by the
        # current acceptance policy without moving the seed.
        return es._CornerSolve(seed, 0.0, 0.0, 0.0, rank)

    def planes_wrapper(
        rows: Sequence[Sequence[float]], rhs: Sequence[float]
    ) -> Point | None:
        solution = original_planes(rows, rhs)
        planar_calls.append(
            (
                [(float(row[0]), float(row[1]), float(row[2])) for row in rows],
                [float(value) for value in rhs],
                solution,
            )
        )
        return solution

    es._solve_corner = legacy_wrapper  # type: ignore[assignment]
    es._least_squares_planes = planes_wrapper  # type: ignore[assignment]
    try:
        for solid in extraction.solids:
            for shell in (solid.outer, *solid.voids):
                try:
                    es.build_shell_topology(vertices, shell, surfaces)
                except Exception as error:  # noqa: BLE001
                    shell_errors.append(f"{type(error).__name__}: {error}")
    finally:
        es._solve_corner = original_solve  # type: ignore[assignment]
        es._least_squares_planes = original_planes  # type: ignore[assignment]

    # The all-planar path bypasses _refit_corner; rebuild the one failing
    # corner from the last 3x3 solve and the vertex named in the refusal.
    if not any(record.legacy.gate for record in records) and planar_calls:
        planar = _planar_record_from_error(
            planar_calls, shell_errors, vertices, surfaces
        )
        if planar is not None:
            records.append(planar)

    return PartDiagnosis(
        sha256,
        ceiling_class,
        local_path,
        records,
        "; ".join(shell_errors) if shell_errors else None,
    )


def _planar_record_from_error(
    planar_calls: Sequence[tuple[list[Point], list[float], Point | None]],
    shell_errors: Sequence[str],
    vertices: Sequence[Sequence[float]],
    surfaces: dict[int, es.FaceSurface | None],
) -> CornerRecord | None:
    import re

    vertex: int | None = None
    detail = ""
    for error in shell_errors:
        match = re.search(r"vertex (\d+): refit (?:moved|refused)", error)
        if match:
            vertex = int(match.group(1))
            detail = error
            break
    if vertex is None or not planar_calls:
        return None
    rows, rhs, solution = planar_calls[-1]
    if solution is None:
        return None
    seed = tuple(float(component) for component in vertices[vertex])
    surfaces_found: list[es.FaceSurface] = []
    for normal, offset in zip(rows, rhs):
        for surface in surfaces.values():
            if surface is None or surface.entity != "PLANE":
                continue
            plane_normal, plane_offset = es._plane_equation(surface)
            if (
                abs(es._dot(plane_normal, normal) - 1.0) <= 1e-9
                and abs(plane_offset - offset) <= 1e-9
            ):
                surfaces_found.append(surface)
                break
    seed_values = [es._signed_distance_gradient(s, seed)[0] for s in surfaces_found]
    rank, condition = _condition(rows)
    shift = es._norm(es._sub(solution, seed))
    residual = max(
        (abs(es._signed_distance_gradient(s, solution)[0]) for s in surfaces_found),
        default=0.0,
    )
    legacy = LegacyRefit(solution, shift, residual, max(map(abs, seed_values), default=0.0), None)
    if residual > PILOT_RESIDUAL_TOL_MM:
        legacy.gate = "residual"
    elif shift > PILOT_SHIFT_TOL_MM:
        legacy.gate = "shift"
    else:
        legacy.gate = None
    action = "refused" if shift > es._corner_shift_limit() else "candidate"
    return CornerRecord(
        corner=vertex,
        stage="planar-corner",
        seed=seed,
        surfaces=tuple(surfaces_found),
        legacy=legacy,
        seed_values=seed_values,
        rank=rank,
        condition=condition,
        dyn18_action=action,
        dyn18_shift=shift,
        dyn18_residual=residual,
        dyn18_refusal="corner-refit-shift-exceeded" if action == "refused" else None,
        corner_class="other",
        detail=detail,
    )


# ---------------------------------------------------------------------------
# Classification (per corner, then per part from the first failure)
# ---------------------------------------------------------------------------


def classify(diagnosis: PartDiagnosis) -> PartDiagnosis:
    for record in diagnosis.records:
        residual_limit = es._corner_residual_limit(record.surfaces, record.seed)
        shift_limit = es._corner_shift_limit()
        envelopes = [surface.max_mm for surface in record.surfaces]
        record.corner_class = _classify_corner(
            record, residual_limit, shift_limit, envelopes
        )
    return diagnosis


def _first_failure(diagnosis: PartDiagnosis) -> CornerRecord | None:
    for record in diagnosis.records:
        if record.legacy.gate:
            return record
    return None


# ---------------------------------------------------------------------------
# CSV output
# ---------------------------------------------------------------------------


def _format(value: Any) -> Any:
    if isinstance(value, float):
        if not math.isfinite(value):
            return "inf" if value > 0 else "-inf"
        return f"{value:.9g}"
    return value


def rows_for(diagnosis: PartDiagnosis) -> Iterable[dict[str, Any]]:
    first = _first_failure(diagnosis)
    part_class = first.corner_class if first is not None else "other"
    for record in diagnosis.records:
        if not record.legacy.gate:
            continue
        legacy = record.legacy
        magnitude = max(abs(component) for component in record.seed)
        ulp = _f32_ulp(magnitude)
        residual_limit = es._corner_residual_limit(record.surfaces, record.seed)
        shift_limit = es._corner_shift_limit()
        entities = [surface.entity for surface in record.surfaces]
        provenances = [surface.provenance for surface in record.surfaces]
        row = {
            "sha256": diagnosis.sha256,
            "ceiling_class": diagnosis.ceiling_class,
            "local_path": diagnosis.local_path,
            "stratum": (
                ("large" if magnitude >= COORDINATE_BREAK_MM else "small")
                + ("-cyl" if "CYLINDRICAL_SURFACE" in entities else "-planar")
            ),
            "has_cylinder": int("CYLINDRICAL_SURFACE" in entities),
            "corner": record.corner,
            "stage": record.stage,
            "is_first_failure": int(record is first),
            "legacy_gate": legacy.gate or "",
            "legacy_shift_mm": legacy.shift_mm,
            "legacy_residual_after_mm": legacy.residual_mm,
            "legacy_residual_seed_mm": legacy.seed_residual_mm,
            "coordinate_magnitude_mm": magnitude,
            "f32_ulp_mm": ulp,
            "shift_over_ulp": legacy.shift_mm / ulp if ulp else math.inf,
            "n_faces": len(record.surfaces),
            "face_entities": ";".join(entities),
            "face_provenances": ";".join(provenances),
            "face_max_mm": max(
                (surface.max_mm for surface in record.surfaces), default=0.0
            ),
            "seed_residuals_mm": ";".join(
                f"{abs(value):.9g}" for value in record.seed_values
            ),
            "face_max_mms_mm": ";".join(
                f"{surface.max_mm:.9g}" for surface in record.surfaces
            ),
            "jacobian_rank": record.rank,
            "jacobian_condition": record.condition,
            "seed_residual_max_mm": max(
                (abs(value) for value in record.seed_values), default=0.0
            ),
            "residual_limit_mm": residual_limit,
            "shift_limit_mm": shift_limit,
            "seed_within_fit": int(
                max((abs(value) for value in record.seed_values), default=0.0)
                <= residual_limit
            ),
            "dyn18_action": record.dyn18_action,
            "dyn18_shift_mm": record.dyn18_shift,
            "dyn18_residual_mm": record.dyn18_residual,
            "dyn18_refusal": record.dyn18_refusal or "",
            "corner_class": record.corner_class,
            "part_class": part_class,
        }
        yield {key: _format(row[key]) for key in COLUMNS}


def run(
    parts_csv: Path,
    corpus_root: Path,
    out_csv: Path,
    limit: int | None,
) -> int:
    with parts_csv.open(newline="", encoding="utf-8") as handle:
        parts = [
            row
            for row in csv.DictReader(handle)
            if row.get("primary_cause") == "corner-refit-exceeded"
        ]
    if limit is not None:
        parts = parts[:limit]
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        for index, part in enumerate(parts):
            diagnosis = diagnose_part(
                part["sha256"],
                part["ceiling_class"],
                part["local_path"],
                corpus_root,
            )
            diagnosis = classify(diagnosis)
            first = _first_failure(diagnosis)
            if first is None:
                print(
                    f"[{index + 1}/{len(parts)}] {part['sha256'][:10]} "
                    f"no corner record ({diagnosis.error})",
                    file=sys.stderr,
                )
                continue
            for row in rows_for(diagnosis):
                writer.writerow(row)
                count += 1
            print(
                f"[{index + 1}/{len(parts)}] {part['sha256'][:10]} "
                f"{first.corner_class} gate={first.legacy.gate} "
                f"rank={first.rank} cond={first.condition:.3g} "
                f"shift={first.legacy.shift_mm:.4g} "
                f"resid={first.legacy.residual_mm:.3g} "
                f"ulp={_f32_ulp(max(abs(c) for c in first.seed)):.3g}",
                file=sys.stderr,
            )
    print(f"wrote {count} corner rows to {out_csv}", file=sys.stderr)
    return 0


# ---------------------------------------------------------------------------
# Summary (all prose numbers derive from the committed CSV)
# ---------------------------------------------------------------------------


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def summary(path: Path) -> int:
    rows = _read_rows(path)
    firsts = [row for row in rows if row["is_first_failure"] == "1"]
    print(f"parts with a failing corner: {len({row['sha256'] for row in firsts})}")
    print(f"failing corner rows: {len(rows)}")
    print("part_class counts (distinct parts, first failure):")
    for klass, count in sorted(
        Counter(row["part_class"] for row in firsts).items()
    ):
        print(f"  {klass:24s} {count}")
    print("legacy gate counts (first failure):")
    for gate, count in sorted(Counter(row["legacy_gate"] for row in firsts).items()):
        print(f"  {gate:24s} {count}")
    print("stratum counts (all failing corner rows):")
    for stratum, count in sorted(Counter(row["stratum"] for row in rows).items()):
        print(f"  {stratum:24s} {count}")
    print("first-failure rank/condition:")
    ranks = Counter(row["jacobian_rank"] for row in firsts)
    for rank, count in sorted(ranks.items()):
        print(f"  rank {rank}: {count}")
    print("first-failure dyn18 action:")
    for action, count in sorted(Counter(row["dyn18_action"] for row in firsts).items()):
        print(f"  {action:24s} {count}")
    print("first-failure classes by ceiling band:")
    bands = Counter((row["ceiling_class"], row["part_class"]) for row in firsts)
    for (band, klass), count in sorted(bands.items()):
        print(f"  {band:12s} {klass:24s} {count}")
    # The float32 measurement-floor evidence: corners whose pilot slide
    # exceeded the fixed 2e-3 mm contract, and how many float32 ULPs the
    # slide is worth.  A scale-aware allowance was A/B-tested over these
    # corners and changed zero part outcomes (the seed fallback wins).
    f32_rows = [
        row for row in rows if float(row["legacy_shift_mm"]) > 2e-3
    ]
    if f32_rows:
        ratios = [float(row["shift_over_ulp"]) for row in f32_rows]
        print(
            "corners with pilot slide > 2e-3 mm: "
            f"{len(f32_rows)} over {len({row['sha256'] for row in f32_rows})} parts; "
            f"shift/float32-ULP min {min(ratios):.3g} max {max(ratios):.3g}"
        )
        actions = Counter(row["dyn18_action"] for row in f32_rows)
        print(f"  dyn18 resolution of those slides: {dict(sorted(actions.items()))}")
    return 0


# ---------------------------------------------------------------------------
# Self-test (no corpus access)
# ---------------------------------------------------------------------------


def _selftest() -> int:
    failures: list[str] = []

    def record(
        shift: float,
        residual: float,
        seed_residual: float,
        rank: int,
        condition: float,
        gate: str | None,
        magnitude: float,
        *,
        max_mm: float = 0.0,
        failure: str | None = None,
        action: str = "candidate",
        dyn18_refusal: str | None = None,
    ) -> CornerRecord:
        surfaces = tuple(
            es.FaceSurface(
                entity="PLANE",
                params={"origin": (0.0, 0.0, 0.0), "normal": (1.0, 0.0, 0.0)},
                same_sense=True,
                provenance="decoded",
                rms_mm=0.0,
                max_mm=max_mm,
            )
            for _ in range(3)
        )
        legacy = LegacyRefit(
            point=(shift, 0.0, 0.0),
            shift_mm=shift,
            residual_mm=residual,
            seed_residual_mm=seed_residual,
            gate=gate,
            failure=failure,
        )
        return CornerRecord(
            corner=0,
            stage="corner",
            seed=(magnitude, 0.0, 0.0),
            surfaces=surfaces,
            legacy=legacy,
            seed_values=[seed_residual],
            rank=rank,
            condition=condition,
            dyn18_action=action,
            dyn18_shift=shift,
            dyn18_residual=residual,
            dyn18_refusal=dyn18_refusal,
            corner_class="other",
        )

    cases = [
        # The pilot's 1e-9 residual gate is below the fit envelope.
        (
            record(
                0.0001,
                1e-7,
                0.0,
                3,
                1.4,
                "residual",
                10_000.0,
                max_mm=1e-5,
            ),
            "precision-floor",
        ),
        # Rank-2 tangency with a micro fit residual: solver slide.
        (
            record(
                0.004,
                2e-6,
                1e-6,
                2,
                1.4,
                "residual",
                100.0,
                max_mm=1e-5,
                action="seed",
            ),
            "degenerate-tangent",
        ),
        # Full-rank jump onto another branch with a seed inside the fit.
        (
            record(
                0.01,
                0.0,
                1e-9,
                3,
                1.2,
                "shift",
                10.0,
                max_mm=1e-5,
                action="seed",
                dyn18_refusal="corner-refit-shift-exceeded",
            ),
            "bad-seed",
        ),
        # The seed itself is outside every declared fit envelope.
        (
            record(
                0.01,
                1e-3,
                1e-3,
                3,
                1.2,
                "shift",
                10.0,
                max_mm=1e-5,
                action="refused",
            ),
            "real-geometry-mismatch",
        ),
        # Singular solve stays in the honest "other" bucket.
        (
            record(
                0.0,
                1e-3,
                1e-3,
                0,
                math.inf,
                None,
                10.0,
                failure="singular",
                action="refused",
            ),
            "other",
        ),
    ]
    for case, expected in cases:
        residual_limit = es._corner_residual_limit(case.surfaces, case.seed)
        shift_limit = es._corner_shift_limit()
        envelopes = [surface.max_mm for surface in case.surfaces]
        found = _classify_corner(case, residual_limit, shift_limit, envelopes)
        if found != expected:
            failures.append(f"{expected}: got {found}")
    if failures:
        for failure in failures:
            print(f"selftest FAIL: {failure}", file=sys.stderr)
        return 1
    print(
        "selftest OK: precision-floor, degenerate-tangent, bad-seed, "
        "real-geometry-mismatch, other"
    )
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--parts-csv",
        type=Path,
        default=_REPO_ROOT / "docs/evidence/data/exact-step-wave3-pilot-parts.csv",
    )
    parser.add_argument(
        "--corpus-root", type=Path, default=Path("/home/alan/dev/catpart-corpus")
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=_REPO_ROOT / "docs/evidence/data/corner-refit-diag.csv",
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.selftest:
        return _selftest()
    if args.summary:
        return summary(args.out)
    return run(args.parts_csv, args.corpus_root, args.out, args.limit)


if __name__ == "__main__":
    sys.exit(main())
