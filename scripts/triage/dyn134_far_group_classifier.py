#!/usr/bin/env python3
"""dyn-134: what are the dyn-127 ``far-above-tolerance`` groups, mechanically?

The dyn-127 census (:file:`docs/evidence/2026-12-11-dyn-127-exact-unfitted-faces-fit.md`)
measured 2,450 still-unfitted groups in a deterministic 99-part sample of
the dyn-125 ``emitter_refused,unfitted-faces`` cohort.  1,882 of them
(76.8163%) are ``far-above-tolerance``: every production family is more
than 3x the ``1e-3 mm`` gate away, and the extended 20x20 graph net does
not close them either.  This classifier answers *what those groups are*
without touching ``src/`` and without opening the OCCT corpus lock:

* **H1 -- decoded bytes.** Every sampled part is decoded with the shipped
  :func:`catpart.geometry.surface.decode_exact_surfaces`; every far group
  is matched with the shipped
  :func:`catpart.brep.surface_fit.match_decoded_bspline_group`.  A group
  that the matcher confirms is an *exact* B-spline surface whose bytes
  exist in the file but that the production path never sees, because
  ``exact_step_emitter`` calls ``refine_face_groups`` (no
  ``decoded_surfaces`` argument) instead of ``fit_all_faces`` (which
  takes one).  The probe also records bbox hits that the shipped matcher
  rejects, a denser-seed projection retry (24x24 seeds, 48 Gauss-Newton
  steps against the same 8x8/12 production constants), and whether the
  rejected surface instead confirms an adjacent group ("surface of
  another group").
* **H2 -- mixed group.** When no single decoded surface covers every
  vertex, a deterministic greedy set cover over the bbox-hit decoded
  surfaces asks whether two or more disjoint surfaces together cover the
  whole group.  That is direct evidence of a record that merged more than
  one real surface.
* **H3 -- genuine freeform.** The dyn-127 census residual of the extended
  graph net (up to 20x20 poles, subject to ``count^2 <= n_points``) is
  joined per group; the ratio to the gate and an optimistic
  ``poles_needed ~= controls * sqrt(residual / tol)`` estimate answer
  "how far is the net, and how many poles would it need".  A bounded
  ladder probe re-fits 4..20 controls for a deterministic subset of
  groups to check that estimate empirically.
* **H4 -- underdetermined.** Groups with at most 11 unique vertices,
  below the evidence floor of torus/revolution (12) and the B-spline net
  (24), are counted and kept separate from H3.

The metric contract is untouched: ``TOL_MM = 1e-3`` and the cp-04/cp-05
guards are never relaxed.  The probe gates are instruments, not
acceptance: a group is only ever classified as decoded-confirmed when the
*shipped* matcher returns a surface inside ``TOL_MM``.

Modes::

    # census run (caller holds /tmp/catpart-corpus-run.lock, ulimit -Sv)
    dyn134_far_group_classifier.py --sample 82 --offset 0 --limit 8 \\
        --part-timeout-s 360 --resume --out-jsonl RUN.jsonl

    # deterministic CSVs from the runtime JSONL
    dyn134_far_group_classifier.py --build --parts-jsonl RUN.jsonl

    # verify the committed family against the census and its own arithmetic
    dyn134_far_group_classifier.py --check

    # synthetic self-test (no corpus)
    dyn134_far_group_classifier.py --selftest

Import discipline: module level is stdlib-only.  ``catpart`` and the
sibling emitter are imported lazily inside the analysis so ``--selftest``,
``--build`` and ``--check`` run without the corpus.

Runtime contract: Dev split only (the population is the committed dyn-125
Dev census), any held-out v2 marker is refused structurally, one JSONL
row per part flushed immediately, ``--part-timeout-s`` caps one part, and
``--resume`` only skips parts whose recorded analysis is ``ok`` (a timeout
or error is retried).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import signal
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

DEFAULT_CENSUS_GROUP_CSV = DATA / "dyn-127-unfitted-face-census.csv"
DEFAULT_CENSUS_PART_CSV = DATA / "dyn-127-unfitted-parts.csv"
DEFAULT_PARTS_CSV = DATA / "dyn-125-dev-parts.csv"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DEFAULT_OUT_DIR = (
    Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-134"
)
DEFAULT_OUT_JSONL = DEFAULT_OUT_DIR / "far-groups.jsonl"

DEFAULT_GROUP_CSV = DATA / "dyn-134-far-groups.csv"
DEFAULT_PART_CSV = DATA / "dyn-134-far-parts.csv"
DEFAULT_SUMMARY_CSV = DATA / "dyn-134-far-summary.csv"
DEFAULT_LADDER_CSV = DATA / "dyn-134-far-ladder.csv"

#: dyn-127 primary class this ticket expands.
POPULATION_CLASS = "far-above-tolerance"
#: dyn-125 taxonomy cells the population comes from (structural guard).
COHORT_STATUS = "emitter_refused"
COHORT_CAUSE = "unfitted-faces"
#: Every far-bearing part of the dyn-127 99-part census; the deterministic
#: even-spaced sample of that list is the default.
DEFAULT_SAMPLE = 82

#: Production acceptance tolerance (plan rule 3 / ``surface_fit.TOL_MM``).
TOL_MM = 1e-3
#: Instrumented gate for the family probes inherited from dyn-127; never
#: used to accept a group in this classifier.
PROBE_TOL_MM = 1.0
#: ``best_max <= factor * TOL_MM`` is the dyn-127 near-miss band.
NEAR_MISS_FACTOR = 3.0
#: H4: below the torus/revolution evidence floor (12 unique vertices).
UNDERDETERMINED_MAX_POINTS = 11
#: ``_bspline_graph_fit`` floor (``BSPLINE_SURFACE_MIN_POINTS``).
NET_MIN_POINTS = 24
#: Production graph-net control cap (``BSPLINE_SURFACE_MAX_CONTROLS``).
NET_MAX_CONTROLS = 20
#: Dense-seed projection retry: 9x the shipped 8x8 grid, 4x its iterations.
DENSE_COARSE_GRID = 24
DENSE_MAX_ITERATIONS = 48
#: Dense retry ceiling: a larger group is retried on a representative
#: subset first and only re-projected in full if the subset would confirm.
DENSE_PROBE_POINTS = 256
#: H2 union cover: every selected surface must cover at least this share.
H2_MIN_COVER_FRACTION = 0.10
#: At most this many surfaces may be selected by the greedy cover.
H2_MAX_SURFACES = 4
#: Bounded empirical ladder subset (0 disables the probe).
DEFAULT_LADDER_LIMIT = 24
LADDER_CONTROL_COUNTS = (4, 6, 8, 10, 12, 14, 16, 18, 20)
#: Structural guard: the held-out v2 split must never be opened.
HELDOUT_V2_MARKERS = ("heldout-v2", "heldout_v2")

SUBFAMILIES = (
    "h1-decoded-confirmed",
    "h1-decoded-dense-confirmed",
    "h2-mixed-decoded",
    "h4-underdetermined",
    "h3-freeform-net-close",
    "h3-freeform-net-far",
    "h3-freeform-net-unavailable",
    "h3-freeform-below-net",
    "unknown-stale",
)
EVIDENCE_KINDS = ("probed", "census", "inferred", "unknown")
H1_SCOPES = (
    "confirm",
    "dense-confirm",
    "union-confirm",
    "bbox-hit-unrelated",
    "no-bbox-hit",
    "no-bytes",
    "unknown",
)

GROUP_COLUMNS = (
    "part_id",
    "census_band",
    "local_path",
    "face_id",
    "component_id",
    "provenance",
    "in_solid",
    "n_triangles",
    "n_points",
    "bbox_diag_mm",
    "n_components",
    "n_split_components_15deg",
    "best_family",
    "best_max_mm",
    "ext_bspline_max_mm",
    "ext_bspline_controls",
    "production_fitted",
    "production_entity",
    "n_decoded_surfaces",
    "h1_scope",
    "h1_bbox_hits",
    "h1_best_max_mm",
    "h1_best_rms_mm",
    "h1_best_source",
    "h1_best_poles",
    "h1_shipped_confirm",
    "h1_dense_max_mm",
    "h1_dense_points",
    "h1_dense_confirm",
    "h1_neighbor_claimed",
    "h2_union_surfaces",
    "h2_union_min_cover",
    "h3_net_admissible",
    "h3_ext_ratio",
    "h3_poles_needed_estimate",
    "h3_estimate_kind",
    "h4_underdetermined",
    "subfamily",
    "evidence",
    "mechanism",
)
PART_COLUMNS = (
    "part_id",
    "census_band",
    "local_path",
    "analysis",
    "error",
    "n_far_groups",
    "n_far_in_solids",
    "n_groups_found",
    "n_groups_missing",
    "n_production_fitted",
    "n_decoded_surfaces",
    "decoded_families",
    "n_h1_decoded_confirmed",
    "n_h1_decoded_dense_confirmed",
    "n_h2_mixed_decoded",
    "n_h4_underdetermined",
    "n_h3_freeform_net_close",
    "n_h3_freeform_net_far",
    "n_h3_freeform_net_unavailable",
    "n_h3_freeform_below_net",
    "n_unknown",
)
LADDER_COLUMNS = (
    "part_id",
    "face_id",
    "component_id",
    "n_points",
    "controls",
    "residuals_mm",
    "observed_exponent",
    "poles_needed_observed",
)
SUMMARY_COLUMNS = ("metric", "value", "note")


# ---------------------------------------------------------------------------
# Small formatting / sampling helpers
# ---------------------------------------------------------------------------


def _fmt(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return ""
    return f"{value:.9g}"


def _ratio(numerator: int, denominator: int) -> str:
    if denominator <= 0:
        return "0.0000"
    return f"{100.0 * numerator / denominator:.4f}"


def _refuse_heldout_v2(paths: Sequence[object]) -> None:
    for path in paths:
        text = str(path).lower()
        for marker in HELDOUT_V2_MARKERS:
            if marker in text:
                raise SystemExit(f"refusing held-out v2 marker {marker!r} in {path}")


def _even_sample(rows: list[dict[str, str]], size: int) -> list[dict[str, str]]:
    """Deterministic even-spaced sample of a sha256-sorted population."""

    if size <= 0:
        return []
    ordered = sorted(rows, key=lambda record: record.get("sha256", ""))
    if size >= len(ordered):
        return ordered
    if size == 1:
        return [ordered[0]]
    last = len(ordered) - 1
    indices = sorted({round(index * last / (size - 1)) for index in range(size)})
    return [ordered[index] for index in indices]


def _sample_rows(
    census_rows: Sequence[dict[str, str]],
    sample: int,
    offset: int,
    limit: int | None,
) -> list[dict[str, str]]:
    """The deterministic part sample, as one synthetic row per part id."""

    part_ids = sorted({row["part_id"] for row in census_rows})
    sampled = _even_sample([{"sha256": part_id} for part_id in part_ids], sample)
    if offset:
        sampled = sampled[offset:]
    if limit is not None:
        sampled = sampled[:limit]
    return sampled


# ---------------------------------------------------------------------------
# CSV helpers
# ---------------------------------------------------------------------------


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise SystemExit(f"{path}: missing header")
        return list(reader)


def _write_csv(
    path: Path, columns: Sequence[str], rows: Sequence[dict[str, str]]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})


def _census_population(
    group_csv: Path, part_csv: Path
) -> tuple[list[dict[str, str]], dict[str, dict[str, str]]]:
    """The dyn-127 far population joined with its corpus metadata."""

    parts = {row["part_id"]: row for row in _read_csv(part_csv)}
    rows: list[dict[str, str]] = []
    for row in _read_csv(group_csv):
        if row.get("cls") != POPULATION_CLASS:
            continue
        meta = parts.get(row["part_id"])
        if meta is None:
            raise SystemExit(f"{group_csv}: far group without part row {row['part_id']}")
        if meta.get("status") != COHORT_STATUS or meta.get("primary_cause") != COHORT_CAUSE:
            # The dyn-127 part CSV does not carry status/cause columns; the
            # synthetic fixtures may.  Only enforce it when present.
            if meta.get("status") or meta.get("primary_cause"):
                raise SystemExit(
                    f"{group_csv}: part {row['part_id']} is not the "
                    f"{COHORT_STATUS},{COHORT_CAUSE} cohort"
                )
        joined = dict(row)
        joined["local_path"] = meta.get("local_path", row.get("local_path", ""))
        joined["census_band"] = meta.get("census_band", row.get("census_band", ""))
        _refuse_heldout_v2((joined["local_path"], joined["part_id"]))
        rows.append(joined)
    return rows, parts


def _parse_float(value: object) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = float(text)
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) else None


def _parse_int(value: object) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Per-part timeout / memory reporting
# ---------------------------------------------------------------------------


class PartTimeout(Exception):
    """SIGALRM cap for one part's analysis."""


@contextmanager
def _part_timeout(seconds: float | None) -> Iterator[None]:
    if not seconds:
        yield
        return
    previous = signal.signal(signal.SIGALRM, _raise_timeout)
    signal.setitimer(signal.ITIMER_REAL, float(seconds))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, previous)


def _raise_timeout(_signum: int, _frame: object) -> None:
    raise PartTimeout


def _rss_mb() -> float:
    try:
        with open("/proc/self/status", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except OSError:
        pass
    return 0.0


# ---------------------------------------------------------------------------
# Decoded-surface probes
# ---------------------------------------------------------------------------




def _local_basis(
    t: float, knots: Sequence[float], degree: int, count: int
) -> list[tuple[int, float]]:
    """The ``degree+1`` nonzero Cox-de Boor basis values at ``t``.

    The shipped ``geometry.surface.basis_values`` builds the full
    ``count``-length row and iterates it; the local span form touches only
    the surviving support and is what makes a 6,000-vertex projection
    finish.  The values are the same Cox-de Boor recurrence; the general
    evaluator is pinned against the shipped one by ``--selftest`` and the
    matcher still owns the acceptance decision.
    """

    if not knots or count <= 0:
        return []
    last = count - 1
    if t >= knots[min(last + 1, len(knots) - 1)]:
        span = last
    elif t <= knots[min(degree, len(knots) - 1)]:
        span = min(degree, last)
    else:
        low = degree
        high = last + 1
        span = (low + high) // 2
        while span > low and span < high and (
            t < knots[span] or t >= knots[span + 1]
        ):
            if t < knots[span]:
                high = span
            else:
                low = span
            span = (low + high) // 2
    basis = [0.0] * (degree + 1)
    basis[0] = 1.0
    left = [0.0] * (degree + 1)
    right = [0.0] * (degree + 1)
    for j in range(1, degree + 1):
        left[j] = t - knots[span + 1 - j]
        right[j] = knots[span + j] - t
        saved = 0.0
        for r in range(j):
            denominator = right[r + 1] + left[j - r]
            temp = 0.0 if denominator == 0.0 else basis[r] / denominator
            basis[r] = saved + right[r + 1] * temp
            saved = left[j - r] * temp
        basis[j] = saved
    start = span - degree
    return [
        (start + index, value)
        for index, value in enumerate(basis)
        if value != 0.0 and 0 <= start + index < count
    ]



class _DecodedView:
    """A decoded surface with its full knot vectors precomputed once.

    ``DecodedBSplineSurface.u_knot_vector`` rebuilds the vector from the
    distinct knots and multiplicities on every access, and
    ``surface_fit._decoded_evaluate`` reads it on every evaluation.  A
    6,000-vertex group at 69 evaluations per vertex therefore spends its
    time in that generator, not in the geometry.  This view exposes the
    same read-only fields (the matcher and ``_bspline_params`` read
    ``u_knots``/``u_multiplicities`` too) with the vectors computed once.
    """

    __slots__ = (
        "u_degree",
        "v_degree",
        "control_points",
        "u_knots",
        "v_knots",
        "u_multiplicities",
        "v_multiplicities",
        "u_knot_vector",
        "v_knot_vector",
        "u_domain",
        "v_domain",
        "weights",
        "bbox",
        "source_family",
        "source_offset",
    )

    def __init__(self, decoded) -> None:
        self.u_degree = int(decoded.u_degree)
        self.v_degree = int(decoded.v_degree)
        self.control_points = decoded.control_points
        self.u_knots = decoded.u_knots
        self.v_knots = decoded.v_knots
        self.u_multiplicities = decoded.u_multiplicities
        self.v_multiplicities = decoded.v_multiplicities
        self.u_knot_vector = decoded.u_knot_vector
        self.v_knot_vector = decoded.v_knot_vector
        self.u_domain = decoded.u_domain
        self.v_domain = decoded.v_domain
        self.weights = decoded.weights
        self.bbox = decoded.bbox
        self.source_family = decoded.source_family
        self.source_offset = int(decoded.source_offset)


def _fast_evaluate(
    poles: list[list[tuple[float, float, float]]],
    knots_u,
    knots_v,
    u: float,
    v: float,
    degree_u: int,
    degree_v: int,
    weights=None,
) -> tuple[float, float, float]:
    """Exact ``geometry.surface.evaluate`` over the nonzero basis support only.

    The shipped evaluator loops the full pole net and skips zero basis
    values; on a 67x6 net that is 402 inner steps per call, which turns a
    6,000-vertex group into minutes of projection.  ``basis_values`` is
    the shipped computation, so selecting its nonzero indices and keeping
    the same ``i``-then-``j`` accumulation order reproduces the shipped
    result bit for bit while touching only the ``degree+1`` poles per
    direction.  The probe patches ``surface_fit._evaluate_surface`` with
    this function and restores it afterwards.  ``--selftest`` pins the
    equality on a synthetic net.
    """

    nonzero_u = _local_basis(u, knots_u, degree_u, len(poles))
    nonzero_v = _local_basis(v, knots_v, degree_v, len(poles[0]))
    if weights is None:
        out = [0.0, 0.0, 0.0]
        for i, wi in nonzero_u:
            row = poles[i]
            for j, wj in nonzero_v:
                weight = wi * wj
                if weight == 0.0:
                    continue
                point = row[j]
                out[0] += weight * point[0]
                out[1] += weight * point[1]
                out[2] += weight * point[2]
        return (out[0], out[1], out[2])
    out = [0.0, 0.0, 0.0]
    total = 0.0
    for i, wi in nonzero_u:
        row = poles[i]
        weight_row = weights[i]
        for j, wj in nonzero_v:
            weight = wi * wj
            if weight == 0.0:
                continue
            value = weight * weight_row[j]
            point = row[j]
            out[0] += value * point[0]
            out[1] += value * point[1]
            out[2] += value * point[2]
            total += value
    if total == 0.0:
        raise ZeroDivisionError("rational surface weight sum vanished")
    return (out[0] / total, out[1] / total, out[2] / total)


def _project_surface(surface_fit, decoded, points: Sequence[Any]) -> list[float] | None:
    """Project every point on one decoded surface; ``None`` on non-finite."""

    distances: list[float] = []
    u_domain = decoded.u_domain
    v_domain = decoded.v_domain
    for point in points:
        distance, _u, _v = surface_fit._bspline_project(
            decoded, point, u_domain, v_domain
        )
        if not math.isfinite(distance):
            return None
        distances.append(float(distance))
    return distances


def _dense_distances(
    surface_fit, decoded, points: Sequence[Any]
) -> list[float] | None:
    original_grid = surface_fit.BSPLINE_COARSE_GRID
    original_iterations = surface_fit.BSPLINE_MAX_ITERATIONS
    surface_fit.BSPLINE_COARSE_GRID = DENSE_COARSE_GRID
    surface_fit.BSPLINE_MAX_ITERATIONS = DENSE_MAX_ITERATIONS
    try:
        return _project_surface(surface_fit, decoded, points)
    finally:
        surface_fit.BSPLINE_COARSE_GRID = original_grid
        surface_fit.BSPLINE_MAX_ITERATIONS = original_iterations


def _project_surface_dense(
    surface_fit, decoded, points: Sequence[Any]
) -> tuple[list[float], int] | None:
    """The same projection with a denser seed grid and more GN iterations.

    Returns ``(distances, projected_point_count)``.  Above
    :data:`DENSE_PROBE_POINTS` the first pass is a deterministic
    representative subset; only a subset that would confirm pays for the
    full-point re-projection.  A rejected subset is a lower bound on the
    full max and is recorded with its projected count.
    """

    subset = (
        points
        if len(points) <= DENSE_PROBE_POINTS
        else surface_fit._representative_subset(list(points), DENSE_PROBE_POINTS)
    )
    distances = _dense_distances(surface_fit, decoded, subset)
    if distances is None:
        return None
    if len(subset) == len(points):
        return distances, len(points)
    if max(distances) <= TOL_MM:
        full = _dense_distances(surface_fit, decoded, points)
        if full is not None:
            return full, len(points)
    return distances, len(subset)


def _surface_descriptor(decoded) -> str:
    return f"{decoded.source_family}:{len(decoded.control_points)}x{len(decoded.control_points[0])}"


def _greedy_cover(
    cover_sets: Sequence[set[int]], n_points: int
) -> tuple[int, float]:
    """Deterministic greedy cover of ``range(n_points)`` by decoded surfaces.

    Returns ``(selected_count, min_cover_fraction)``.  A cover only counts
    when it needs at least two surfaces and every selected surface covers
    at least :data:`H2_MIN_COVER_FRACTION` of the group: one surface plus a
    single outlier from a second one is an H1 projection miss, not a mixed
    group.
    """

    if n_points <= 0:
        return 0, 0.0
    uncovered = set(range(n_points))
    available = sorted(
        range(len(cover_sets)), key=lambda index: (-len(cover_sets[index]), index)
    )
    selected: list[int] = []
    while uncovered and len(selected) < H2_MAX_SURFACES:
        best_index = None
        best_gain = 0
        for index in available:
            gain = len(cover_sets[index] & uncovered)
            if gain > best_gain:
                best_gain = gain
                best_index = index
        if best_index is None:
            break
        selected.append(best_index)
        uncovered -= cover_sets[best_index]
        available.remove(best_index)
    if uncovered or len(selected) < 2:
        return 0, 0.0
    minimum = min(len(cover_sets[index]) / n_points for index in selected)
    if minimum < H2_MIN_COVER_FRACTION:
        return 0, 0.0
    return len(selected), minimum


def _poles_estimate(
    controls: int | None, residual_mm: float | None, n_points: int
) -> tuple[float | None, int, str]:
    """Optimistic pole-count estimate from a measured graph-net residual.

    A smooth least-squares B-spline approximation converges like
    ``O(control_count^-2)``; inverting that law from one measured pair
    gives the optimistic count needed to reach ``TOL_MM``.  The number is
    an *inference*, reported with its kind, and the admissibility ceiling
    is the production evidence law ``control_count^2 <= n_points``.
    """

    max_controls = min(NET_MAX_CONTROLS, math.isqrt(max(n_points, 1)))
    if n_points < NET_MIN_POINTS:
        return None, max_controls, "below-net-floor"
    if controls is None or residual_mm is None:
        return None, max_controls, "net-unavailable"
    ratio = residual_mm / TOL_MM
    if ratio <= 1.0:
        return float(controls), max_controls, "already-inside"
    estimate = float(controls) * math.sqrt(ratio)
    kind = "beyond-admissible" if estimate > max_controls else "within-admissible"
    return estimate, max_controls, kind


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def _classify_group(probe: dict[str, Any]) -> dict[str, Any]:
    """Primary sub-family plus evidence provenance and a machine mechanism.

    Priority is mechanical, not aesthetic: a shipped-matcher confirmation
    is an exact surface no matter how few vertices the group has; a dense
    projection confirmation is the same surface behind a seed miss; a
    decoded union is direct evidence of a mixed record; an underdetermined
    group is only a structural refusal once H1/H2 have been ruled out.
    """

    n_points = int(probe.get("n_points") or 0)
    ext_max = probe.get("ext_bspline_max_mm")
    controls = probe.get("ext_bspline_controls")
    estimate, max_controls, estimate_kind = _poles_estimate(
        controls, ext_max, n_points
    )
    probe["h3_poles_needed_estimate"] = estimate
    probe["h3_estimate_kind"] = estimate_kind
    probe["h3_ext_ratio"] = (
        None if ext_max is None else float(ext_max) / TOL_MM
    )
    probe["h3_net_admissible"] = int(n_points >= NET_MIN_POINTS)

    if not probe.get("found", 1):
        return {
            "subfamily": "unknown-stale",
            "evidence": "unknown",
            "mechanism": "census-group-not-reproduced-by-refine",
        }
    if probe.get("h1_shipped_confirm"):
        return {
            "subfamily": "h1-decoded-confirmed",
            "evidence": "probed",
            "mechanism": "shipped-decoded-matcher-confirms;production-does-not-pass-decoded-surfaces",
        }
    if probe.get("h1_dense_confirm"):
        return {
            "subfamily": "h1-decoded-dense-confirmed",
            "evidence": "probed",
            "mechanism": "shipped-8x8-matcher-misses;24x24-seed-projection-confirms",
        }
    if int(probe.get("h2_union_surfaces") or 0) >= 2:
        return {
            "subfamily": "h2-mixed-decoded",
            "evidence": "probed",
            "mechanism": "two-or-more-decoded-surfaces-cover-disjoint-vertices",
        }
    if n_points <= UNDERDETERMINED_MAX_POINTS:
        if probe.get("h1_bbox_hits"):
            detail = "decoded-bbox-hit-unrelated"
        elif int(probe.get("n_decoded_surfaces") or 0):
            detail = "no-decoded-bbox-hit"
        else:
            detail = "no-decoded-bytes"
        return {
            "subfamily": "h4-underdetermined",
            "evidence": "probed",
            "mechanism": f"n_points-{n_points}<=11;{detail}",
        }
    if n_points < NET_MIN_POINTS:
        return {
            "subfamily": "h3-freeform-below-net",
            "evidence": "probed",
            "mechanism": f"no-decoded-confirm;n_points-{n_points}<24-net-floor",
        }
    if ext_max is None:
        return {
            "subfamily": "h3-freeform-net-unavailable",
            "evidence": "census",
            "mechanism": "no-decoded-confirm;graph-net-refused-or-not-a-graph",
        }
    if ext_max <= NEAR_MISS_FACTOR * TOL_MM:
        return {
            "subfamily": "h3-freeform-net-close",
            "evidence": "census",
            "mechanism": (
                f"no-decoded-confirm;net-{_fmt(ext_max / TOL_MM)}x-tol;"
                f"optimistic-poles-{_fmt(estimate)}<=admissible-{max_controls}"
            ),
        }
    return {
        "subfamily": "h3-freeform-net-far",
        "evidence": "census",
        "mechanism": (
            f"no-decoded-confirm;net-{_fmt(ext_max / TOL_MM)}x-tol;"
            f"optimistic-poles-{_fmt(estimate)}>admissible-{max_controls}"
        ),
    }


# ---------------------------------------------------------------------------
# Bounded graph-net ladder (exploratory, never acceptance)
# ---------------------------------------------------------------------------


def _bspline_ladder(
    surface_fit,
    points: list[tuple[float, float, float]],
    triangles: list[tuple[tuple[float, float, float], ...]],
) -> list[dict[str, Any]]:
    """Best graph-net residual per control count for one group.

    Mirrors :func:`catpart.brep.surface_fit._bspline_graph_fit`'s contract
    (PCA graph frame, fold guard, physical Greville abscissae, sample
    stride) but walks the whole ladder and records the residual at every
    admissible count.  Only the residual is reported; this function never
    decides acceptance and is bounded to :data:`DEFAULT_LADDER_LIMIT`
    groups by the caller.
    """

    if len(points) < NET_MIN_POINTS:
        return []
    geometry = surface_fit._plane_geometry(points, triangles)
    if geometry is None:
        return []
    origin = geometry[1]
    normals = [geometry[0]]
    folded = surface_fit._projection_fold_count(points, triangles, geometry[0])
    if folded and folded * 4 <= len(triangles):
        normals.extend(
            surface_fit._unfolded_projection_normals(triangles, geometry[0])
        )
    best: dict[int, tuple[float, float]] = {}
    for normal in normals:
        frame = surface_fit._perp_basis(normal)
        if frame is None:
            continue
        u_dir, v_dir = frame
        raw_u = [surface_fit._dot(surface_fit._sub(point, origin), u_dir) for point in points]
        raw_v = [surface_fit._dot(surface_fit._sub(point, origin), v_dir) for point in points]
        raw_z = [
            surface_fit._dot(surface_fit._sub(point, origin), normal) for point in points
        ]
        folded_triangles = False
        for triangle in triangles:
            a, b, c = triangle
            ua = surface_fit._dot(surface_fit._sub(a, origin), u_dir)
            ub = surface_fit._dot(surface_fit._sub(b, origin), u_dir)
            uc = surface_fit._dot(surface_fit._sub(c, origin), u_dir)
            va = surface_fit._dot(surface_fit._sub(a, origin), v_dir)
            vb = surface_fit._dot(surface_fit._sub(b, origin), v_dir)
            vc = surface_fit._dot(surface_fit._sub(c, origin), v_dir)
            cross = (ub - ua) * (vc - va) - (uc - ua) * (vb - va)
            if cross < -surface_fit.BSPLINE_SURFACE_GRAPH_FLOOR:
                folded_triangles = True
                break
        if folded_triangles:
            continue
        u_min = min(raw_u)
        v_min = min(raw_v)
        u_span = max(raw_u) - u_min
        v_span = max(raw_v) - v_min
        if u_span <= 1e-9 or v_span <= 1e-9:
            continue
        parameters = [
            (
                (raw_u[index] - u_min) / u_span,
                (raw_v[index] - v_min) / v_span,
                raw_z[index],
            )
            for index in range(len(points))
        ]
        sample = parameters
        if len(parameters) > surface_fit.BSPLINE_SURFACE_FIT_SAMPLE:
            stride = math.ceil(
                len(parameters) / surface_fit.BSPLINE_SURFACE_FIT_SAMPLE
            )
            sample = parameters[::stride]
        for control_count in LADDER_CONTROL_COUNTS:
            if control_count > NET_MAX_CONTROLS:
                break
            if control_count * control_count > len(parameters):
                break
            fitted = surface_fit._fit_bspline_net(
                sample,
                parameters,
                control_count,
                origin,
                u_dir,
                v_dir,
                normal,
                u_min,
                v_min,
                u_span,
                v_span,
            )
            if fitted is None:
                continue
            _params, maximum, rms_mm = fitted
            previous = best.get(control_count)
            if previous is None or maximum < previous[0]:
                best[control_count] = (float(maximum), float(rms_mm))
    return [
        {"control_count": count, "max_mm": best[count][0], "rms_mm": best[count][1]}
        for count in sorted(best)
    ]


def _ladder_row(
    part_id: str, face_id: int, component_id: int, n_points: int, ladder: list[dict[str, Any]]
) -> dict[str, str]:
    controls = [str(entry["control_count"]) for entry in ladder]
    residuals = [_fmt(entry["max_mm"]) for entry in ladder]
    exponent = None
    for index in range(len(ladder) - 1, 0, -1):
        first, second = ladder[index - 1], ladder[index]
        if (
            first["max_mm"] > second["max_mm"] > 0.0
            and second["control_count"] > first["control_count"]
        ):
            exponent = (
                math.log(first["max_mm"] / second["max_mm"])
                / math.log(second["control_count"] / first["control_count"])
            )
            break
    estimate = None
    if exponent is not None and exponent > 0.2 and ladder:
        last = ladder[-1]
        ratio = last["max_mm"] / TOL_MM
        if ratio > 1.0:
            estimate = last["control_count"] * ratio ** (1.0 / exponent)
        else:
            estimate = float(last["control_count"])
    return {
        "part_id": part_id,
        "face_id": str(face_id),
        "component_id": str(component_id),
        "n_points": str(n_points),
        "controls": ";".join(controls),
        "residuals_mm": ";".join(residuals),
        "observed_exponent": _fmt(exponent),
        "poles_needed_observed": _fmt(estimate),
    }


# ---------------------------------------------------------------------------
# Per-group analysis
# ---------------------------------------------------------------------------


def _identity_from_census(row: dict[str, str]) -> dict[str, Any]:
    return {
        "face_id": int(row["face_id"]),
        "component_id": int(row["component_id"]),
        "found": 0,
        "provenance": row.get("provenance", ""),
        "in_solid": int(row.get("in_solid") or 0),
        "n_triangles": _parse_int(row.get("n_triangles")) or 0,
        "n_points": _parse_int(row.get("n_points")) or 0,
        "bbox_diag_mm": _parse_float(row.get("bbox_diag_mm")),
        "n_components": _parse_int(row.get("n_components")) or 0,
        "n_split_components_15deg": _parse_int(
            row.get("n_split_components_15deg")
        )
        or 1,
        "best_family": row.get("best_family", ""),
        "best_max_mm": _parse_float(row.get("best_max_mm")),
        "ext_bspline_max_mm": _parse_float(row.get("ext_bspline_max_mm")),
        "ext_bspline_controls": _parse_int(row.get("ext_bspline_controls")),
        "production_fitted": 0,
        "production_entity": "",
        "n_decoded_surfaces": 0,
        "h1_scope": "unknown",
        "h1_bbox_hits": 0,
        "h1_best_max_mm": None,
        "h1_best_rms_mm": None,
        "h1_best_source": "",
        "h1_best_poles": "",
        "h1_shipped_confirm": 0,
        "h1_dense_max_mm": None,
        "h1_dense_points": 0,
        "h1_dense_confirm": 0,
        "h1_neighbor_claimed": 0,
        "h2_union_surfaces": 0,
        "h2_union_min_cover": 0.0,
        "h4_underdetermined": 0,
        "decoded_families": "",
    }


def _neighbour_claim(
    surface_fit,
    surface,
    neighbour_indices: Sequence[int],
    refined: Sequence[Any],
    points: Sequence[Any],
) -> bool:
    """Does ``surface`` confirm one adjacent group instead?"""

    for neighbour in neighbour_indices:
        triangles, _refs = surface_fit._group_triangles(points, refined[neighbour])
        unique = surface_fit._unique_points(triangles)
        if len(unique) < 4:
            continue
        # Secondary cross-assignment evidence only: a deterministic subset
        # (bbox extremes plus a uniform stride) keeps a huge neighbour from
        # dominating the probe.  Acceptance never reads this.
        unique = surface_fit._representative_subset(unique, 96)
        distances = _project_surface(surface_fit, surface, unique)
        if distances is not None and max(distances) <= TOL_MM:
            return True
    return False


def analyse_group(
    surface_fit,
    points: Sequence[Any],
    group: Any,
    census_row: dict[str, str],
    *,
    decoded: Sequence[Any],
    decoded_families: str,
    fitted: dict[tuple[object, object], Any],
    adjacency: dict[int, set[int]],
    group_index: int | None,
    refined: Sequence[Any],
) -> dict[str, Any]:
    """Measure one far group and return its CSV-shaped record."""

    row = _identity_from_census(census_row)
    row["found"] = 1
    row["n_decoded_surfaces"] = len(decoded)
    row["decoded_families"] = decoded_families
    triangles, refs = surface_fit._group_triangles(points, group)
    unique = surface_fit._unique_points(triangles)
    row["n_triangles"] = len(triangles)
    row["n_points"] = len(unique)
    row["h4_underdetermined"] = int(len(unique) <= UNDERDETERMINED_MAX_POINTS)
    row["bbox_diag_mm"] = (
        surface_fit._bbox_diagonal(unique) if unique else 0.0
    )
    row["n_components"] = surface_fit._group_component_count(refs)
    split = surface_fit._split_components(
        triangles, refs, math.radians(15.0)
    )
    row["n_split_components_15deg"] = len(split) if split else 1
    row["provenance"] = group.provenance
    surface = fitted.get((group.face_id, group.component_id))
    row["production_fitted"] = int(surface is not None)
    row["production_entity"] = "" if surface is None else surface.entity

    hits = [
        candidate
        for candidate in decoded
        if surface_fit._bspline_bbox_hit(unique, candidate.bbox, TOL_MM)
    ]
    row["h1_bbox_hits"] = len(hits)
    if not decoded:
        row["h1_scope"] = "no-bytes"
    elif not hits:
        row["h1_scope"] = "no-bbox-hit"

    shipped = (
        surface_fit.match_decoded_bspline_group(points, group, decoded)
        if decoded
        else None
    )
    if shipped is not None:
        row["h1_scope"] = "confirm"
        row["h1_shipped_confirm"] = 1
        row["h1_best_max_mm"] = float(shipped.max_mm)
        row["h1_best_rms_mm"] = float(shipped.rms_mm)
        row["h1_best_source"] = "shipped-matcher"
        row.update(_classify_group(row))
        return row

    measurements: list[tuple[float, float, Any, list[float]]] = []
    for hit in hits:
        distances = _project_surface(surface_fit, hit, unique)
        if distances is None:
            continue
        measurements.append(
            (max(distances), _rms(distances), hit, distances)
        )
    measurements.sort(key=lambda entry: (entry[0], entry[2].source_offset))
    if measurements:
        best_max, best_rms, best_surface, _best_distances = measurements[0]
        row["h1_best_max_mm"] = best_max
        row["h1_best_rms_mm"] = best_rms
        row["h1_best_source"] = best_surface.source_family
        row["h1_best_poles"] = (
            f"{len(best_surface.control_points)}x"
            f"{len(best_surface.control_points[0])}"
        )
    if hits and row["h1_scope"] not in ("no-bytes", "no-bbox-hit"):
        row["h1_scope"] = "bbox-hit-unrelated"

    if measurements and row["h1_best_max_mm"] is not None:
        if row["h1_best_max_mm"] > TOL_MM:
            dense_best: float | None = None
            dense_points = 0
            for _maximum, _rms_value, candidate, _distances in measurements[:2]:
                dense = _project_surface_dense(surface_fit, candidate, unique)
                if dense is None:
                    continue
                dense_distances, projected = dense
                dense_max = max(dense_distances)
                if dense_best is None or dense_max < dense_best:
                    dense_best = dense_max
                    dense_points = projected
            if dense_best is not None:
                row["h1_dense_max_mm"] = dense_best
                row["h1_dense_points"] = dense_points
                if dense_best <= TOL_MM:
                    row["h1_dense_confirm"] = 1
                    row["h1_scope"] = "dense-confirm"
            if not row["h1_dense_confirm"]:
                neighbour_indices = sorted(adjacency.get(group_index or -1, set()))
                for _maximum, _rms_value, candidate, _distances in measurements[:2]:
                    if _neighbour_claim(
                        surface_fit,
                        candidate,
                        neighbour_indices,
                        refined,
                        points,
                    ):
                        row["h1_neighbor_claimed"] = 1
                        break

    if (
        not row["h1_shipped_confirm"]
        and not row["h1_dense_confirm"]
        and measurements
    ):
        cover_sets = [
            {index for index, distance in enumerate(distances) if distance <= TOL_MM}
            for _maximum, _rms_value, _surface, distances in measurements
        ]
        selected, minimum = _greedy_cover(cover_sets, len(unique))
        row["h2_union_surfaces"] = selected
        row["h2_union_min_cover"] = minimum
        if selected >= 2:
            row["h1_scope"] = "union-confirm"

    row.update(_classify_group(row))
    return row


def _rms(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return math.sqrt(sum(value * value for value in values) / len(values))


# ---------------------------------------------------------------------------
# Per-part analysis
# ---------------------------------------------------------------------------


def analyse_part(
    part_id: str,
    local_path: str,
    census_band: str,
    census_rows: Sequence[dict[str, str]],
    corpus_root: Path,
    ladder_keys: set[tuple[str, int, int]],
) -> dict[str, Any]:
    """Reproduce the production refine and classify every far group of a part."""

    import mmap

    from catpart.brep import surface_fit as sf
    from catpart.geometry.export import export_mesh_with_faces
    from catpart.geometry.surface import decode_exact_surfaces

    import exact_step_emitter as emitter

    path = corpus_root / local_path
    part: dict[str, Any] = {
        "part_id": part_id,
        "local_path": local_path,
        "census_band": census_band,
        "analysis": "ok",
        "error": "",
        "n_far_groups": len(census_rows),
        "n_far_in_solids": sum(int(row.get("in_solid") or 0) for row in census_rows),
        "groups": [],
        "ladder": [],
    }
    started = time.time()
    with path.open("rb") as handle:
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            _summary, vertices, triangles, groups = export_mesh_with_faces(data)
            decoded = tuple(
                _DecodedView(candidate) for candidate in decode_exact_surfaces(data)
            )
        finally:
            data.close()
    points, _flat, closed_groups, _closure = emitter._apply_shell_closure(
        vertices, triangles, groups, enabled=True, planar_caps=False
    )
    refined, fitted = sf.refine_face_groups(
        points, closed_groups, tol_mm=TOL_MM, merge_cosurface=True
    )
    adjacency = sf._group_adjacency(list(refined))
    index_by_key = {
        (group.face_id, group.component_id): index
        for index, group in enumerate(refined)
    }
    family_counts: dict[str, int] = {}
    for candidate in decoded:
        family_counts[candidate.source_family] = (
            family_counts.get(candidate.source_family, 0) + 1
        )
    decoded_families = ";".join(
        f"{family}:{count}" for family, count in sorted(family_counts.items())
    )
    original_evaluate = sf._evaluate_surface
    sf._evaluate_surface = _fast_evaluate
    try:
        _analyse_part_groups(
            part,
            census_rows,
            sf,
            points,
            refined,
            fitted,
            adjacency,
            index_by_key,
            decoded,
            decoded_families,
            ladder_keys,
            part_id,
        )
    finally:
        sf._evaluate_surface = original_evaluate
    part["wall_ms"] = round((time.time() - started) * 1000.0, 3)
    part["rss_mb"] = _rss_mb()
    return part


def _analyse_part_groups(
    part: dict[str, Any],
    census_rows: Sequence[dict[str, str]],
    sf,
    points: Sequence[Any],
    refined: Sequence[Any],
    fitted: dict[tuple[object, object], Any],
    adjacency: dict[int, set[int]],
    index_by_key: dict[tuple[object, object], int],
    decoded: Sequence[Any],
    decoded_families: str,
    ladder_keys: set[tuple[str, int, int]],
    part_id: str,
) -> None:
    for census_row in sorted(
        census_rows,
        key=lambda row: (int(row["face_id"]), int(row["component_id"])),
    ):
        key = (int(census_row["face_id"]), int(census_row["component_id"]))
        index = index_by_key.get(key)
        if index is None:
            row = _identity_from_census(census_row)
            row["n_decoded_surfaces"] = len(decoded)
            row["decoded_families"] = decoded_families
            row.update(_classify_group(row))
            part["groups"].append(row)
            continue
        row = analyse_group(
            sf,
            points,
            refined[index],
            census_row,
            decoded=decoded,
            decoded_families=decoded_families,
            fitted=fitted,
            adjacency=adjacency,
            group_index=index,
            refined=refined,
        )
        part["groups"].append(row)
        ladder_key = (part_id, key[0], key[1])
        if ladder_key in ladder_keys:
            triangles_group, _refs = sf._group_triangles(points, refined[index])
            unique = sf._unique_points(triangles_group)
            ladder = _bspline_ladder(sf, unique, triangles_group)
            if ladder:
                part["ladder"].append(
                    _ladder_row(part_id, key[0], key[1], len(unique), ladder)
                )


# ---------------------------------------------------------------------------
# Streaming run
# ---------------------------------------------------------------------------


def _resume_ids(out_jsonl: Path) -> set[str]:
    finished: set[str] = set()
    if not out_jsonl.is_file():
        return finished
    with out_jsonl.open(encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except json.JSONDecodeError:
                continue
            if record.get("analysis") == "ok" and record.get("part_id"):
                finished.add(str(record["part_id"]))
    return finished


def _ensure_import_paths() -> None:
    """The caller supplies ``PYTHONPATH``; never shadow a pinned tree."""

    try:
        import catpart  # noqa: F401
    except ModuleNotFoundError:
        sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(Path(__file__).resolve().parent))


def _ladder_selection(
    sampled_ids: set[str],
    census_rows: Sequence[dict[str, str]],
    limit: int,
) -> set[tuple[str, int, int]]:
    if limit <= 0:
        return set()
    eligible = [
        row
        for row in census_rows
        if row["part_id"] in sampled_ids
        and (_parse_int(row.get("ext_bspline_controls")) or 0) >= 4
        and (_parse_float(row.get("ext_bspline_max_mm")) or 0.0) > TOL_MM
    ]
    eligible.sort(
        key=lambda row: (
            row["part_id"],
            int(row["face_id"]),
            int(row["component_id"]),
        )
    )
    if not eligible:
        return set()
    if limit >= len(eligible):
        selected = eligible
    elif limit == 1:
        selected = [eligible[0]]
    else:
        last = len(eligible) - 1
        indices = sorted(
            {round(index * last / (limit - 1)) for index in range(limit)}
        )
        selected = [eligible[index] for index in indices]
    return {
        (row["part_id"], int(row["face_id"]), int(row["component_id"]))
        for row in selected
    }


def _run(args: argparse.Namespace) -> int:
    _ensure_import_paths()
    _refuse_heldout_v2((args.parts_csv, args.census_group_csv, args.census_part_csv,
                        args.corpus_root, args.out_jsonl))
    census_rows, parts = _census_population(
        args.census_group_csv, args.census_part_csv
    )
    sampled = _sample_rows(census_rows, args.sample, args.offset, args.limit)
    sampled_ids = {row["sha256"] for row in sampled}
    ladder_keys = _ladder_selection(sampled_ids, census_rows, args.ladder_limit)
    print(
        f"far population {len(census_rows)} groups in "
        f"{len({row['part_id'] for row in census_rows})} parts; "
        f"sample {len(sampled_ids)} parts; ladder {len(ladder_keys)} groups",
        file=sys.stderr,
    )
    rows_by_part: dict[str, list[dict[str, str]]] = {}
    for row in census_rows:
        if row["part_id"] in sampled_ids:
            rows_by_part.setdefault(row["part_id"], []).append(row)
    done = _resume_ids(args.out_jsonl) if args.resume else set()
    args.out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    processed = 0
    with args.out_jsonl.open("a", encoding="utf-8") as sink:
        for index, record in enumerate(sampled, start=1):
            part_id = record["sha256"]
            if part_id in done:
                continue
            meta = parts.get(part_id, {})
            part_started = time.time()
            try:
                with _part_timeout(args.part_timeout_s):
                    part = analyse_part(
                        part_id,
                        meta.get("local_path", ""),
                        meta.get("census_band", ""),
                        rows_by_part.get(part_id, []),
                        args.corpus_root,
                        ladder_keys,
                    )
            except PartTimeout:
                part = {
                    "part_id": part_id,
                    "local_path": meta.get("local_path", ""),
                    "census_band": meta.get("census_band", ""),
                    "analysis": "timeout",
                    "error": "part-timeout",
                    "n_far_groups": len(rows_by_part.get(part_id, [])),
                    "n_far_in_solids": sum(
                        int(row.get("in_solid") or 0)
                        for row in rows_by_part.get(part_id, [])
                    ),
                    "groups": [],
                    "ladder": [],
                }
            except Exception as exc:  # noqa: BLE001 - one bad part never aborts
                part = {
                    "part_id": part_id,
                    "local_path": meta.get("local_path", ""),
                    "census_band": meta.get("census_band", ""),
                    "analysis": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                    "n_far_groups": len(rows_by_part.get(part_id, [])),
                    "n_far_in_solids": sum(
                        int(row.get("in_solid") or 0)
                        for row in rows_by_part.get(part_id, [])
                    ),
                    "groups": [],
                    "ladder": [],
                }
            part["wall_ms"] = round((time.time() - part_started) * 1000.0, 3)
            part.setdefault("rss_mb", _rss_mb())
            sink.write(json.dumps(part, sort_keys=True) + "\n")
            sink.flush()
            processed += 1
            print(
                f"[{index}/{len(sampled)}] {part_id[:12]} {part['analysis']} "
                f"far={len(part['groups'])} ladder={len(part.get('ladder', []))} "
                f"{part['wall_ms']:.0f} ms",
                file=sys.stderr,
            )
    print(
        f"processed {processed} parts in {time.time() - started:.1f} s -> "
        f"{args.out_jsonl}",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# Deterministic CSV build
# ---------------------------------------------------------------------------


def _load_parts(jsonl: Path) -> list[dict[str, Any]]:
    """Deduplicate a resumed JSONL by part id, preferring an ``ok`` row."""

    best: dict[str, dict[str, Any]] = {}
    if not jsonl.is_file():
        raise SystemExit(f"{jsonl}: missing runtime JSONL")
    with jsonl.open(encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            record = json.loads(text)
            part_id = record.get("part_id")
            if not part_id:
                continue
            previous = best.get(part_id)
            if previous is None or (
                previous.get("analysis") != "ok"
                and record.get("analysis") == "ok"
            ):
                best[part_id] = record
    return [best[part_id] for part_id in sorted(best)]


def _group_csv_row(
    part: dict[str, Any], group: dict[str, Any]
) -> dict[str, str]:
    record = {
        "part_id": part["part_id"],
        "census_band": part.get("census_band", ""),
        "local_path": part.get("local_path", ""),
    }
    for column in GROUP_COLUMNS:
        if column in record:
            continue
        value = group.get(column)
        if isinstance(value, float):
            record[column] = _fmt(value)
        elif value is None:
            record[column] = ""
        elif isinstance(value, bool):
            record[column] = str(int(value))
        else:
            record[column] = str(value)
    return record


def _part_csv_row(part: dict[str, Any]) -> dict[str, str]:
    counts = {name: 0 for name in SUBFAMILIES}
    missing = 0
    production_fitted = 0
    for group in part.get("groups", ()):
        name = group.get("subfamily", "")
        counts[name] = counts.get(name, 0) + 1
        if name == "unknown-stale":
            missing += 1
        production_fitted += int(group.get("production_fitted") or 0)
    decoded_families = ""
    for group in part.get("groups", ()):
        if group.get("decoded_families"):
            decoded_families = str(group["decoded_families"])
            break
    return {
        "part_id": part["part_id"],
        "census_band": part.get("census_band", ""),
        "local_path": part.get("local_path", ""),
        "analysis": part.get("analysis", ""),
        "error": part.get("error", ""),
        "n_far_groups": str(part.get("n_far_groups", 0)),
        "n_far_in_solids": str(part.get("n_far_in_solids", 0)),
        "n_groups_found": str(len(part.get("groups", ())) - missing),
        "n_groups_missing": str(missing),
        "n_production_fitted": str(production_fitted),
        "n_decoded_surfaces": str(
            max(
                (int(group.get("n_decoded_surfaces") or 0)
                 for group in part.get("groups", ())),
                default=0,
            )
        ),
        "decoded_families": decoded_families,
        "n_h1_decoded_confirmed": str(counts["h1-decoded-confirmed"]),
        "n_h1_decoded_dense_confirmed": str(
            counts["h1-decoded-dense-confirmed"]
        ),
        "n_h2_mixed_decoded": str(counts["h2-mixed-decoded"]),
        "n_h4_underdetermined": str(counts["h4-underdetermined"]),
        "n_h3_freeform_net_close": str(counts["h3-freeform-net-close"]),
        "n_h3_freeform_net_far": str(counts["h3-freeform-net-far"]),
        "n_h3_freeform_net_unavailable": str(
            counts["h3-freeform-net-unavailable"]
        ),
        "n_h3_freeform_below_net": str(counts["h3-freeform-below-net"]),
        "n_unknown": str(counts["unknown-stale"]),
    }


def _summary_rows(
    parts: Sequence[dict[str, Any]],
    group_rows: Sequence[dict[str, str]],
    ladder_rows: Sequence[dict[str, str]],
    census_rows: Sequence[dict[str, str]],
    sample: int,
    offset: int,
    limit: int | None,
) -> list[dict[str, str]]:
    population_parts = len({row["part_id"] for row in census_rows})
    expected = _sample_rows(census_rows, sample, offset, limit)
    subfamilies = {name: 0 for name in SUBFAMILIES}
    subfamilies_in_solid = {name: 0 for name in SUBFAMILIES}
    scopes = {name: 0 for name in H1_SCOPES}
    evidence = {name: 0 for name in EVIDENCE_KINDS}
    in_solid = 0
    decoded_groups = 0
    missing = 0
    production_fitted = 0
    neighbour_claimed = 0
    net_admissible = 0
    beyond_admissible = 0
    h4_flag = 0
    h4_flag_in_solid = 0
    for row in group_rows:
        name = row["subfamily"]
        subfamilies[name] = subfamilies.get(name, 0) + 1
        if row["in_solid"] == "1":
            in_solid += 1
            subfamilies_in_solid[name] = subfamilies_in_solid.get(name, 0) + 1
        scope = row.get("h1_scope", "")
        scopes[scope] = scopes.get(scope, 0) + 1
        evidence[row.get("evidence", "")] = (
            evidence.get(row.get("evidence", ""), 0) + 1
        )
        decoded_groups += int(int(row.get("n_decoded_surfaces") or 0) > 0)
        missing += int(name == "unknown-stale")
        production_fitted += int(row.get("production_fitted") or 0)
        neighbour_claimed += int(row.get("h1_neighbor_claimed") or 0)
        net_admissible += int(row.get("h3_net_admissible") or 0)
        beyond_admissible += int(
            row["subfamily"].startswith("h3-")
            and row.get("h3_estimate_kind") == "beyond-admissible"
        )
        h4_value = int(row.get("h4_underdetermined") or 0)
        h4_flag += h4_value
        h4_flag_in_solid += int(h4_value == 1 and row["in_solid"] == "1")
    groups_total = len(group_rows)
    analysed = [part for part in parts if part.get("analysis") == "ok"]
    rows: list[dict[str, str]] = [
        {
            "metric": "sample_rule",
            "value": "even-spaced sha256 sample of the dyn-127 far-bearing parts",
            "note": f"--sample {sample} --offset {offset} --limit {limit}",
        },
        {
            "metric": "population_far_groups",
            "value": str(len(census_rows)),
            "note": "committed dyn-127 far-above-tolerance group rows",
        },
        {
            "metric": "population_far_parts",
            "value": str(population_parts),
            "note": "distinct parts carrying at least one far group",
        },
        {
            "metric": "population_far_in_solids",
            "value": str(sum(1 for row in census_rows if row["in_solid"] == "1")),
            "note": "far groups the emitter refusal gate inspects (dyn-127 in_solid)",
        },
        {
            "metric": "expected_sample_parts",
            "value": str(len(expected)),
            "note": "the deterministic sample the committed CSVs must cover",
        },
        {
            "metric": "sampled_parts",
            "value": str(len(parts)),
            "note": "part rows in the committed CSV",
        },
        {
            "metric": "parts_analysed_ok",
            "value": str(len(analysed)),
            "note": "part rows whose analysis completed inside the timeout",
        },
        {
            "metric": "parts_analysis_timeout",
            "value": str(sum(1 for p in parts if p.get("analysis") == "timeout")),
            "note": "SIGALRM cap; contributes no group rows",
        },
        {
            "metric": "parts_analysis_error",
            "value": str(sum(1 for p in parts if p.get("analysis") == "error")),
            "note": "analysis exception; contributes no group rows",
        },
        {
            "metric": "far_groups",
            "value": str(groups_total),
            "note": "far groups classified by this ticket",
        },
        {
            "metric": "far_groups_in_solids",
            "value": str(in_solid),
            "note": "far groups inside a closed solid (emitter gate population)",
        },
        {
            "metric": "far_groups_outside_solids",
            "value": str(groups_total - in_solid),
            "note": "far groups not reached by the emitter refusal",
        },
        {
            "metric": "groups_missing",
            "value": str(missing),
            "note": "census groups the branch refine did not reproduce",
        },
        {
            "metric": "groups_production_fitted",
            "value": str(production_fitted),
            "note": "far groups the branch production ladder now fits (drift check)",
        },
        {
            "metric": "groups_with_decoded_bytes",
            "value": str(decoded_groups),
            "note": "far groups whose part carries at least one decoded surface",
        },
        {
            "metric": "parts_with_decoded_bytes",
            "value": str(
                sum(1 for part in parts if part.get("analysis") == "ok"
                    and any(int(g.get("n_decoded_surfaces") or 0) > 0
                            for g in part.get("groups", ())))
            ),
            "note": "sampled parts with a decoded B-spline record",
        },
        {
            "metric": "acceptance_tol_mm",
            "value": f"{TOL_MM:g}",
            "note": "unchanged plan-rule-3 vertex-to-surface tolerance",
        },
        {
            "metric": "probe_tol_mm",
            "value": f"{PROBE_TOL_MM:g}",
            "note": "inherited instrument gate; never used to accept a group",
        },
        {
            "metric": "near_miss_factor",
            "value": f"{NEAR_MISS_FACTOR:g}",
            "note": "dyn-127 near-miss band and H3 close band",
        },
        {
            "metric": "underdetermined_max_points",
            "value": str(UNDERDETERMINED_MAX_POINTS),
            "note": "H4 ceiling (below the torus/revolution 12-vertex floor)",
        },
        {
            "metric": "net_min_points",
            "value": str(NET_MIN_POINTS),
            "note": "graph-net floor (BSPLINE_SURFACE_MIN_POINTS)",
        },
        {
            "metric": "dense_projection",
            "value": f"{DENSE_COARSE_GRID}x{DENSE_COARSE_GRID}",
            "note": f"seed grid; {DENSE_MAX_ITERATIONS} Gauss-Newton steps",
        },
    ]
    for name in SUBFAMILIES:
        rows.append(
            {
                "metric": f"subfamily_{name.replace('-', '_')}",
                "value": str(subfamilies.get(name, 0)),
                "note": f"{_ratio(subfamilies.get(name, 0), groups_total)}% of far groups",
            }
        )
        rows.append(
            {
                "metric": f"subfamily_{name.replace('-', '_')}_in_solid",
                "value": str(subfamilies_in_solid.get(name, 0)),
                "note": f"{_ratio(subfamilies_in_solid.get(name, 0), in_solid)}% of in-solid far groups",
            }
        )
    for name in H1_SCOPES:
        rows.append(
            {
                "metric": f"h1_scope_{name.replace('-', '_')}",
                "value": str(scopes.get(name, 0)),
                "note": "H1 decoded-surface scope of the group",
            }
        )
    for name in EVIDENCE_KINDS:
        rows.append(
            {
                "metric": f"evidence_{name}",
                "value": str(evidence.get(name, 0)),
                "note": "primary evidence provenance of the sub-family label",
            }
        )
    rows.extend(
        [
            {
                "metric": "h1_neighbor_claimed",
                "value": str(neighbour_claimed),
                "note": "bbox-hit decoded surface that confirms an adjacent group instead",
            },
            {
                "metric": "h4_underdetermined_groups",
                "value": str(h4_flag),
                "note": "far groups with n_points <= 11 (structural property, "
                "independent of the primary sub-family)",
            },
            {
                "metric": "h4_underdetermined_groups_in_solid",
                "value": str(h4_flag_in_solid),
                "note": "in-solid far groups with n_points <= 11",
            },
            {
                "metric": "h3_net_admissible",
                "value": str(net_admissible),
                "note": "groups with n_points >= 24 (graph net admissible)",
            },
            {
                "metric": "h3_estimate_beyond_admissible",
                "value": str(beyond_admissible),
                "note": "optimistic pole estimate above the count^2<=n_points ceiling",
            },
            {
                "metric": "ladder_groups",
                "value": str(len(ladder_rows)),
                "note": "bounded empirical 4..20-control ladder rows",
            },
        ]
    )
    exponents = [
        _parse_float(row.get("observed_exponent")) for row in ladder_rows
    ]
    exponents = [value for value in exponents if value is not None]
    if exponents:
        exponents.sort()
        middle = len(exponents) // 2
        median = (
            exponents[middle]
            if len(exponents) % 2
            else 0.5 * (exponents[middle - 1] + exponents[middle])
        )
        rows.append(
            {
                "metric": "ladder_exponent_median",
                "value": _fmt(median),
                "note": "observed log-log error decay (2.0 is the smooth O(c^-2) law)",
            }
        )
    estimates = [
        _parse_float(row.get("poles_needed_observed")) for row in ladder_rows
    ]
    estimates = [value for value in estimates if value is not None]
    if estimates:
        estimates.sort()
        middle = len(estimates) // 2
        median = (
            estimates[middle]
            if len(estimates) % 2
            else 0.5 * (estimates[middle - 1] + estimates[middle])
        )
        rows.append(
            {
                "metric": "ladder_poles_needed_median",
                "value": _fmt(median),
                "note": "empirical pole estimate from the observed decay",
            }
        )
    return rows


def _build(args: argparse.Namespace) -> int:
    parts = _load_parts(args.parts_jsonl)
    census_rows, _parts = _census_population(
        args.census_group_csv, args.census_part_csv
    )
    group_rows: list[dict[str, str]] = []
    ladder_rows: list[dict[str, str]] = []
    for part in parts:
        for group in part.get("groups", ()):
            group_rows.append(_group_csv_row(part, group))
        for ladder in part.get("ladder", ()):
            ladder_rows.append(dict(ladder))
    group_rows.sort(
        key=lambda row: (
            row["part_id"],
            int(row["face_id"]),
            int(row["component_id"]),
        )
    )
    ladder_rows.sort(
        key=lambda row: (
            row["part_id"],
            int(row["face_id"]),
            int(row["component_id"]),
        )
    )
    part_rows = [_part_csv_row(part) for part in parts]
    part_rows.sort(key=lambda row: row["part_id"])
    summary_rows = _summary_rows(
        parts, group_rows, ladder_rows, census_rows,
        args.sample, args.offset, args.limit,
    )
    _write_csv(args.out_group_csv, GROUP_COLUMNS, group_rows)
    _write_csv(args.out_part_csv, PART_COLUMNS, part_rows)
    _write_csv(args.out_summary_csv, SUMMARY_COLUMNS, summary_rows)
    _write_csv(args.out_ladder_csv, LADDER_COLUMNS, ladder_rows)
    print(
        f"built {len(group_rows)} group rows, {len(part_rows)} part rows, "
        f"{len(ladder_rows)} ladder rows, {len(summary_rows)} summary rows",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# Deterministic CSV checker
# ---------------------------------------------------------------------------


def _check(args: argparse.Namespace) -> int:
    errors: list[str] = []
    census_rows, _parts = _census_population(
        args.census_group_csv, args.census_part_csv
    )
    census = {
        (row["part_id"], int(row["face_id"]), int(row["component_id"])): row
        for row in census_rows
    }
    groups = _read_csv(args.out_group_csv)
    parts = _read_csv(args.out_part_csv)
    summary = {
        row["metric"]: row["value"] for row in _read_csv(args.out_summary_csv)
    }
    ladder = _read_csv(args.out_ladder_csv)
    for path, columns in (
        (args.out_group_csv, GROUP_COLUMNS),
        (args.out_part_csv, PART_COLUMNS),
        (args.out_summary_csv, SUMMARY_COLUMNS),
        (args.out_ladder_csv, LADDER_COLUMNS),
    ):
        with path.open(encoding="utf-8") as handle:
            if handle.readline().strip() != ",".join(columns):
                errors.append(f"{path}: unexpected header width")

    expected_parts = {
        row["sha256"]
        for row in _sample_rows(
            census_rows, args.sample, args.offset, args.limit
        )
    }
    committed_parts = {row["part_id"] for row in parts}
    if committed_parts != expected_parts:
        missing = sorted(expected_parts - committed_parts)
        extra = sorted(committed_parts - expected_parts)
        errors.append(
            f"part sample mismatch: missing {len(missing)} {missing[:2]}, "
            f"extra {len(extra)} {extra[:2]}"
        )
    if summary.get("parts_analysed_ok") != str(
        sum(1 for row in parts if row["analysis"] == "ok")
    ):
        errors.append("parts_analysed_ok does not recompute")
    if summary.get("parts_analysis_timeout") != "0":
        errors.append("a sampled part timed out; classification is incomplete")
    if summary.get("parts_analysis_error") != "0":
        errors.append("a sampled part errored; classification is incomplete")
    if summary.get("far_groups") != str(len(groups)):
        errors.append(
            f"far_groups {summary.get('far_groups')} != {len(groups)}"
        )
    if summary.get("sampled_parts") != str(len(parts)):
        errors.append(
            f"sampled_parts {summary.get('sampled_parts')} != {len(parts)}"
        )
    if summary.get("population_far_groups") != str(len(census_rows)):
        errors.append("population_far_groups does not recompute")
    groups_by_part: dict[str, list[dict[str, str]]] = {}
    for row in groups:
        key = (row["part_id"], int(row["face_id"]), int(row["component_id"]))
        census_row = census.get(key)
        if census_row is None:
            errors.append(f"group {key[:2]} is not a committed far census row")
            continue
        groups_by_part.setdefault(row["part_id"], []).append(row)
        if row["subfamily"] not in SUBFAMILIES:
            errors.append(f"unknown subfamily {row['subfamily']!r}")
        if row["evidence"] not in EVIDENCE_KINDS:
            errors.append(f"unknown evidence {row['evidence']!r}")
        if row["h1_scope"] not in H1_SCOPES:
            errors.append(f"unknown h1_scope {row['h1_scope']!r}")
        if row["in_solid"] not in ("0", "1"):
            errors.append("in_solid must be 0/1")
        if row["provenance"] != census_row["provenance"]:
            errors.append(f"provenance drift for {key[:2]}")
        if row["in_solid"] != census_row["in_solid"]:
            errors.append(f"in_solid drift for {key[:2]}")
        if row["n_points"] != census_row["n_points"]:
            errors.append(f"n_points drift for {key[:2]}")
        if row["n_triangles"] != census_row["n_triangles"]:
            errors.append(f"n_triangles drift for {key[:2]}")
        if row["n_components"] != census_row["n_components"]:
            errors.append(f"n_components drift for {key[:2]}")
        if (
            row["n_split_components_15deg"]
            != census_row["n_split_components_15deg"]
        ):
            errors.append(f"n_split_components_15deg drift for {key[:2]}")
        if row["best_family"] != census_row["best_family"]:
            errors.append(f"best_family drift for {key[:2]}")
        if row["best_max_mm"] != census_row["best_max_mm"]:
            errors.append(f"best_max_mm drift for {key[:2]}")
        if row["ext_bspline_max_mm"] != census_row["ext_bspline_max_mm"]:
            errors.append(f"ext_bspline_max_mm drift for {key[:2]}")
        if row["ext_bspline_controls"] != census_row["ext_bspline_controls"]:
            errors.append(f"ext_bspline_controls drift for {key[:2]}")
    if len(groups) != sum(len(rows) for rows in groups_by_part.values()):
        errors.append("some group rows are not far census rows")
    subfamilies = {name: 0 for name in SUBFAMILIES}
    subfamilies_in_solid = {name: 0 for name in SUBFAMILIES}
    scopes = {name: 0 for name in H1_SCOPES}
    evidence = {name: 0 for name in EVIDENCE_KINDS}
    for row in groups:
        name = row["subfamily"]
        subfamilies[name] = subfamilies.get(name, 0) + 1
        if row["in_solid"] == "1":
            subfamilies_in_solid[name] = subfamilies_in_solid.get(name, 0) + 1
        scopes[row["h1_scope"]] = scopes.get(row["h1_scope"], 0) + 1
        evidence[row["evidence"]] = evidence.get(row["evidence"], 0) + 1
    for name in SUBFAMILIES:
        key = f"subfamily_{name.replace('-', '_')}"
        if summary.get(key) != str(subfamilies[name]):
            errors.append(f"{key} does not recompute")
        key_solid = f"{key}_in_solid"
        if summary.get(key_solid) != str(subfamilies_in_solid[name]):
            errors.append(f"{key_solid} does not recompute")
    for name in H1_SCOPES:
        key = f"h1_scope_{name.replace('-', '_')}"
        if summary.get(key) != str(scopes[name]):
            errors.append(f"{key} does not recompute")
    for name in EVIDENCE_KINDS:
        key = f"evidence_{name}"
        if summary.get(key) != str(evidence[name]):
            errors.append(f"{key} does not recompute")
    if summary.get("far_groups_in_solids") != str(
        sum(1 for row in groups if row["in_solid"] == "1")
    ):
        errors.append("far_groups_in_solids does not recompute")
    if summary.get("groups_missing") != str(
        sum(1 for row in groups if row["subfamily"] == "unknown-stale")
    ):
        errors.append("groups_missing does not recompute")
    if summary.get("h4_underdetermined_groups") != str(
        sum(1 for row in groups if row["h4_underdetermined"] == "1")
    ):
        errors.append("h4_underdetermined_groups does not recompute")
    if summary.get("h4_underdetermined_groups_in_solid") != str(
        sum(
            1
            for row in groups
            if row["h4_underdetermined"] == "1" and row["in_solid"] == "1"
        )
    ):
        errors.append("h4_underdetermined_groups_in_solid does not recompute")
    if summary.get("ladder_groups") != str(len(ladder)):
        errors.append("ladder_groups does not recompute")
    for row in parts:
        own = groups_by_part.get(row["part_id"], [])
        if row["analysis"] == "ok" and len(own) != int(row["n_far_groups"] or 0):
            errors.append(
                f"{row['part_id'][:12]}: {len(own)} group rows != "
                f"n_far_groups {row['n_far_groups']}"
            )
        in_solids = sum(1 for item in own if item["in_solid"] == "1")
        if in_solids != int(row["n_far_in_solids"] or 0):
            errors.append(
                f"{row['part_id'][:12]}: {in_solids} in-solid rows != "
                f"n_far_in_solids {row['n_far_in_solids']}"
            )
        missing = sum(1 for item in own if item["subfamily"] == "unknown-stale")
        if row["analysis"] == "ok" and int(row["n_groups_missing"] or 0) != missing:
            errors.append(
                f"{row['part_id'][:12]}: n_groups_missing does not recompute"
            )
        if row["analysis"] not in ("ok", "timeout", "error"):
            errors.append(f"unknown analysis {row['analysis']!r}")
    for row in ladder:
        key = (row["part_id"], int(row["face_id"]), int(row["component_id"]))
        if key not in census:
            errors.append(f"ladder row for unknown group {key[:2]}")
        controls = [_parse_int(value) for value in row["controls"].split(";")]
        residuals = [
            _parse_float(value) for value in row["residuals_mm"].split(";")
        ]
        if (
            not controls
            or len(controls) != len(residuals)
            or any(value is None for value in controls)
            or any(value is None for value in residuals)
            or any(controls[index] >= controls[index + 1]
                   for index in range(len(controls) - 1))
        ):
            errors.append(f"ladder row malformed for {key[:2]}")
            continue
        exponent = _parse_float(row.get("observed_exponent"))
        if exponent is not None:
            pair = next(
                (
                    (controls[index - 1], controls[index],
                     residuals[index - 1], residuals[index])
                    for index in range(len(controls) - 1, 0, -1)
                    if residuals[index - 1] > residuals[index] > 0.0
                ),
                None,
            )
            if pair is None:
                errors.append(f"ladder exponent without a decreasing pair {key[:2]}")
            else:
                first_c, second_c, first_r, second_r = pair
                recomputed = math.log(first_r / second_r) / math.log(
                    second_c / first_c
                )
                if abs(recomputed - exponent) > 1e-6 * max(1.0, abs(exponent)):
                    errors.append(f"ladder exponent does not recompute {key[:2]}")
    if errors:
        for error in errors:
            print(f"check: FAIL - {error}", file=sys.stderr)
        return 1
    print(
        f"check: OK - {len(parts)} parts, {len(groups)} far groups, "
        f"{len(ladder)} ladder rows",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# Self-test (no corpus)
# ---------------------------------------------------------------------------


def _selftest(_args: argparse.Namespace) -> int:
    failures: list[str] = []
    rows = [{"sha256": f"{index:064x}"} for index in range(7)]
    for size in (1, 3, 7, 10):
        sampled = _even_sample(rows, size)
        if len(sampled) != min(size, len(rows)):
            failures.append(f"even_sample({size}) returned {len(sampled)}")
        if len({record["sha256"] for record in sampled}) != len(sampled):
            failures.append(f"even_sample({size}) repeated a part")
    if _even_sample(rows, 3) != _even_sample(list(reversed(rows)), 3):
        failures.append("even_sample is not order independent")
    try:
        _refuse_heldout_v2(("/tmp/heldout-v2/manifest.csv",))
    except SystemExit:
        pass
    else:
        failures.append("heldout v2 guard did not refuse")

    def probe(**overrides: Any) -> dict[str, Any]:
        base = {
            "found": 1,
            "n_points": 20,
            "n_decoded_surfaces": 0,
            "h1_bbox_hits": 0,
            "h1_shipped_confirm": 0,
            "h1_dense_confirm": 0,
            "h2_union_surfaces": 0,
            "h3_poles_needed_estimate": None,
            "h3_estimate_kind": "",
            "ext_bspline_max_mm": None,
            "ext_bspline_controls": None,
        }
        base.update(overrides)
        return base

    cases = [
        ("h1-decoded-confirmed", probe(h1_shipped_confirm=1, n_points=7)),
        ("h1-decoded-dense-confirmed", probe(h1_dense_confirm=1)),
        ("h2-mixed-decoded", probe(h2_union_surfaces=2)),
        ("h4-underdetermined", probe(n_points=7)),
        ("h3-freeform-below-net", probe(n_points=20)),
        (
            "h3-freeform-net-close",
            probe(n_points=25, ext_bspline_max_mm=0.002, ext_bspline_controls=4),
        ),
        (
            "h3-freeform-net-far",
            probe(n_points=25, ext_bspline_max_mm=0.05, ext_bspline_controls=5),
        ),
        (
            "h3-freeform-net-unavailable",
            probe(n_points=30, ext_bspline_max_mm=None),
        ),
    ]
    for expected, value in cases:
        result = _classify_group(value)
        if result["subfamily"] != expected:
            failures.append(f"classify: {expected} != {result['subfamily']}")
    stale = _classify_group(probe(found=0))
    if stale["subfamily"] != "unknown-stale":
        failures.append(f"stale classification: {stale['subfamily']}")
    if _classify_group(probe(h1_shipped_confirm=1, n_points=7))["subfamily"] == (
        "h4-underdetermined"
    ):
        failures.append("decoded confirmation did not outrank H4")

    if _greedy_cover([set(range(19)), {19}], 20) != (0, 0.0):
        failures.append("greedy cover accepted a one-outlier second surface")
    selected, minimum = _greedy_cover([{0, 1}, {2}, {1, 2}], 3)
    if selected != 2 or minimum <= 0.0:
        failures.append("greedy cover did not find the two-surface cover")
    if _greedy_cover([{0, 1, 2}], 3) != (0, 0.0):
        failures.append("greedy cover accepted a single surface")

    estimate, max_controls, kind = _poles_estimate(20, 0.05, 400)
    if max_controls != 20 or kind != "beyond-admissible" or estimate is None:
        failures.append(f"poles estimate: {estimate}, {max_controls}, {kind}")
    if _poles_estimate(None, None, 10) != (None, 3, "below-net-floor"):
        failures.append("below-net-floor estimate")
    if _poles_estimate(None, None, 30) != (None, 5, "net-unavailable"):
        failures.append("net-unavailable estimate")

    # The local-support evaluator must be bit-identical to the shipped one.
    from catpart.geometry import surface as geometry_surface

    poles = [
        [(float(i), float(j), 0.5 * i * j) for j in range(4)] for i in range(4)
    ]
    knots = [0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0]
    weights = [
        [1.0 + 0.1 * i + 0.2 * j for j in range(4)] for i in range(4)
    ]
    for params in ((0.0, 0.0), (0.0, 1.0), (1.0, 1.0), (0.3, 0.7), (0.5, 0.5)):
        for weight_matrix in (None, weights):
            expected = geometry_surface.evaluate(
                poles, knots, knots, params[0], params[1], 3, 3, weight_matrix
            )
            got = _fast_evaluate(
                poles, knots, knots, params[0], params[1], 3, 3, weight_matrix
            )
            difference = max(abs(left - right) for left, right in zip(got, expected))
            if difference > 1e-12:
                failures.append(
                    f"fast evaluator differs at {params}: {got} != {expected}"
                )

    if failures:
        for failure in failures:
            print(f"selftest: FAIL - {failure}", file=sys.stderr)
        return 1
    print("selftest: OK", file=sys.stderr)
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dyn134_far_group_classifier",
        description="dyn-134 mechanical classification of the dyn-127 far groups",
    )
    parser.add_argument("--census-group-csv", type=Path, default=DEFAULT_CENSUS_GROUP_CSV)
    parser.add_argument("--census-part-csv", type=Path, default=DEFAULT_CENSUS_PART_CSV)
    parser.add_argument("--parts-csv", type=Path, default=DEFAULT_PARTS_CSV)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--out-jsonl", type=Path, default=DEFAULT_OUT_JSONL)
    parser.add_argument("--sample", type=int, default=DEFAULT_SAMPLE)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--part-timeout-s", type=float, default=360.0)
    parser.add_argument("--ladder-limit", type=int, default=DEFAULT_LADDER_LIMIT)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--parts-jsonl", type=Path, default=DEFAULT_OUT_JSONL)
    parser.add_argument("--out-group-csv", type=Path, default=DEFAULT_GROUP_CSV)
    parser.add_argument("--out-part-csv", type=Path, default=DEFAULT_PART_CSV)
    parser.add_argument("--out-summary-csv", type=Path, default=DEFAULT_SUMMARY_CSV)
    parser.add_argument("--out-ladder-csv", type=Path, default=DEFAULT_LADDER_CSV)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.selftest:
        return _selftest(args)
    if args.check:
        return _check(args)
    if args.build:
        return _build(args)
    return _run(args)


if __name__ == "__main__":
    raise SystemExit(main())
