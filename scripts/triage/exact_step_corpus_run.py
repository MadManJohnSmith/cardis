"""Streaming corpus runner for exact STEP solids (cp-07b).

Feeds ``manifests/corpus-manifest.csv`` parts through an injected exact
emitter and the cp-00 pre-registered metric (plan
``docs/agents/archive/exact-step-coding-plan-2026-12-06.md`` §1), one JSONL row
per part, flushed immediately so a crash/OOM never loses finished work.

Contract:

* **Emitter**: ``--emitter MODULE:FUNC`` — a callable
  ``(path: Path) -> ExactStepExport`` or
  ``(path: Path) -> tuple[ExactStepExport, vertices, triangles]``.
  The tuple form enables the rule-3 fidelity checks (the runner signs
  the mesh volume from the triangles); the export-only form skips them
  and is the only branch that opts into ``allow_missing_rule3``.  Every
  tuple emitter stays strictly fail-closed: a zero/absent/malformed
  mesh volume or missing vertices refuses rule 3 instead of passing.
  Any emitter exception becomes an ``error`` row and never aborts the
  batch.  ``--part-timeout-s`` (default 300, ``0`` disables) caps the
  emitter's wall clock with ``SIGALRM``; a capped part becomes an
  ``error`` row whose ``primary_cause`` is ``timeout``.  cp-07c wires
  the real ``exact_solid`` pipeline here.
* **Validator**: one ``PersistentOCCTValidator`` per ``--batch-size``
  parts (fresh worker per batch caps RSS growth).  When
  ``scripts/triage/exact_step_validate.py`` (cp-00) *and*
  ``catpart.brep.exact_types`` are both importable, per-part validation
  delegates to ``validate_exact_step`` — the authoritative metric.
  Otherwise the runner uses its own documented fallback metric: rule 1
  approximated from emitter metadata, rules 2/3 derived from the worker
  response with cp-00's exact thresholds and refusal formats.  Tests
  and ``--selftest`` inject a ``validator_factory`` and never touch
  OCCT.  A real corpus run without cp-00 fails fast at the default
  factory instead of silently validating nothing.
* **BRepCheck reporting**: a ``validation_failed`` row carries
  ``brepcheck_statuses`` (the analyzer's own names when the binding can
  read them), ``brepcheck_source``, ``brepcheck_bad_wires``,
  ``brepcheck_seam_edges``, the first 30 ``brepcheck_wires`` details and
  ``per_solid_volumes``.  The fallback source is a measured
  ``ShapeAnalysis_Wire``/seam census; the status list remains reporting
  only and never changes a rule verdict.  ``exact_ok`` rows keep their
  previous shape.
* **Split hygiene**: ``--split {dev,heldout-v1}`` (``heldout-v1``
  selects manifest rows with ``split == "held-out"``).  A structural
  guard refuses any ``--split``/``--manifest``/``--corpus-root``
  containing ``heldout-v2``/``heldout_v2`` with exit code 2; the v2
  manifest must never be opened.
* **Resume**: ``--resume`` reads the existing ``--out-jsonl``, skips
  already-recorded ``part_id`` values and appends; re-running a fully
  processed slice is a no-op (idempotent).  ``part_id`` is the manifest
  ``sha256`` column, so a part appearing twice in the manifest is
  validated once per resumed run.
* **Artifacts**: ``--taxonomy-csv`` (``status,primary_cause,count,pct,
  sample_part_ids``, sorted by count descending) and ``--summary-json``
  (totals, per-status rates, aggregated ``by_surface``/``by_provenance``,
  timing/RSS extremes) are aggregated from the *complete* ``--out-jsonl``
  at the end of the run, so resumed runs produce whole-run artifacts.

``primary_cause`` priority: the emitter refusal label first, then the
first ``occt_status`` (real kernel diagnostics), then the leading token
of a rule/worker refusal (``rule2``/``rule3``/``worker``/``read``),
then the first failed rule.  cp-00's rule refusals embed measured
values per part, so they are normalized to their class prefix to keep
the taxonomy groupable; the literal refusal string stays in the JSONL
row for forensics (cp-07d).  ``error`` rows carry the exception class
as the cause and the full message in ``refusal``.

Modes::

    exact_step_corpus_run.py --out-jsonl OUT.jsonl [--emitter M:F ...]
    exact_step_corpus_run.py --selftest   # stdlib + catpart only, exit 0

Import discipline: module level is stdlib-only.  ``catpart`` is
imported lazily by the selftest (which renders real cp-06 boxes), and
the cp-00 validator module is loaded lazily via importlib because
``scripts/triage`` is not a package.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import inspect
import json
import math
import re
import signal
import sys
import tempfile
import threading
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterator

#: Structural guard markers: any CLI path or split containing them is
#: refused before the filesystem is touched.  Held-out v2 stays sealed.
_HELDOUT_V2_MARKERS = ("heldout-v2", "heldout_v2")

#: CLI split -> manifest ``split`` column value.  The held-out v1 rows
#: are tagged ``held-out`` in the manifest; ``heldout-v2`` is not a
#: legal CLI value at all (the guard refuses it).
SPLIT_MANIFEST_VALUES = {"dev": "dev", "heldout-v1": "held-out"}

#: Row status values in summary order.
STATUS_ORDER = ("exact_ok", "emitter_refused", "validation_failed", "error")

#: Exact surface entities (cp-00 contract; duplicated here only for the
#: fallback rule-1 approximation when exact_types is absent).
_FALLBACK_ALLOWED_ENTITIES = frozenset(
    {
        "PLANE",
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
        "SURFACE_OF_REVOLUTION",
        "B_SPLINE_SURFACE_WITH_KNOTS",
    }
)

#: Surface-fit provenances legal in ADVANCED_FACE names (cp-00).
_FALLBACK_SURFACE_PROVENANCES = frozenset({"decoded", "fitted"})

#: Rule 3 thresholds (cp-00 exact values).
_FALLBACK_MAX_VERTEX_DIST_MM = 1e-3
_FALLBACK_PLANE_VOLUME_TOL_REL = 1e-6
_FALLBACK_MAX_CHORD_VOLUME_TOL_REL = 0.25

#: Default dedicated OCCT venv interpreter (cp-00 preflight).
DEFAULT_OCC_PYTHON = Path.home() / ".local" / "share" / "catpart-occ" / "bin" / "python"

#: Sample part ids kept per taxonomy row.
_TAXONOMY_SAMPLE_LIMIT = 5

_UNSET = object()

_MANIFEST_REQUIRED_COLUMNS = ("sha256", "kind", "split", "local_path")


class GuardRefused(RuntimeError):
    """A structural guard refused the invocation (exit code 2)."""


class UsageError(RuntimeError):
    """Bad CLI/config usage (exit code 2)."""


class PartTimeout(BaseException):
    """The emitter exceeded the per-part wall-clock cap.

    Not an ``Exception``: a step that is allowed to fail, such as the closing
    of the shells, catches those.  The alarm comes once, so a part whose alarm
    ended there went on with no cap (#1288).
    """


def _ensure_no_heldout_v2(*values: object) -> None:
    """Refuse any value that would open the held-out v2 split."""
    for value in values:
        text = str(value)
        lowered = text.lower()
        for marker in _HELDOUT_V2_MARKERS:
            if marker in lowered:
                raise GuardRefused(
                    f"structural guard: refusing {text!r}: the heldout-v2 "
                    "split must never be opened (cp-07b ticket)"
                )


def _ensure_split_allowed(split: str) -> str:
    """Validate the CLI split and return the manifest column value."""
    _ensure_no_heldout_v2(split)
    if split not in SPLIT_MANIFEST_VALUES:
        raise UsageError(
            f"--split must be one of {sorted(SPLIT_MANIFEST_VALUES)}, got {split!r}"
        )
    return SPLIT_MANIFEST_VALUES[split]


# ---------------------------------------------------------------------------
# cp-00 validator module (lazy, importlib: scripts/triage is no package)
# ---------------------------------------------------------------------------


def _load_validator_module() -> Any | None:
    """Load the sibling cp-00 ``exact_step_validate.py``, or ``None``.

    ``None`` simply means the module has not merged into this tree yet;
    the runner stays usable with an injected ``validator_factory`` and
    its own fallback metric.
    """
    candidate = Path(__file__).resolve().parent / "exact_step_validate.py"
    if not candidate.is_file():
        return None
    existing = sys.modules.get("exact_step_validate")
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location("exact_step_validate", candidate)
    if spec is None or spec.loader is None:  # pragma: no cover - loader quirk
        return None
    module = importlib.util.module_from_spec(spec)
    # Registered before exec: dataclasses resolve annotations through
    # sys.modules[cls.__module__] during class creation.
    sys.modules["exact_step_validate"] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        # The module is stdlib-only at import time; any failure means
        # the tree is broken in a way the runner must not paper over
        # silently for real runs, but tests may still inject factories.
        sys.modules.pop("exact_step_validate", None)
        return None
    return module


def _exact_types_available() -> bool:
    try:
        import catpart.brep.exact_types  # noqa: F401 - probe only
    except ImportError:
        return False
    return True


def _resolve_validate_mode(validate_module: Any) -> tuple[Any, bool]:
    """Decide delegation vs fallback for per-part validation.

    An explicitly provided module (tests) is trusted as-is; the
    auto-loaded cp-00 module additionally requires
    ``catpart.brep.exact_types`` so the metric is only delegated when
    the authoritative SolidValidation contract is present.
    """
    if validate_module is not _UNSET:
        module = validate_module
        delegate = module is not None and callable(
            getattr(module, "validate_exact_step", None)
        )
    else:
        module = _load_validator_module()
        delegate = (
            module is not None
            and callable(getattr(module, "validate_exact_step", None))
            and _exact_types_available()
        )
    return module, delegate


def _default_validator_factory(
    occ_python: Path,
    validate_module: Any,
    timeout_s: float = 60.0,
) -> Callable[[], Any]:
    """Real-run factory: cp-00's PersistentOCCTValidator, or fail fast."""
    if validate_module is not None and hasattr(validate_module, "PersistentOCCTValidator"):
        occ = str(occ_python)
        return lambda: validate_module.PersistentOCCTValidator(
            occ_python=occ, timeout_s=timeout_s
        )
    raise UsageError(
        "no OCCT validator available: scripts/triage/exact_step_validate.py "
        "(cp-00) is not importable in this tree, so a real corpus run would "
        "have nothing to validate with; pass an injected validator_factory "
        "(tests) or use --selftest"
    )


# ---------------------------------------------------------------------------
# Emitter plumbing
# ---------------------------------------------------------------------------


def _resolve_emitter(emitter_spec: str | None) -> Callable[[Path], Any]:
    if not emitter_spec:
        raise UsageError(
            "no emitter configured; pass --emitter MODULE:FUNC where FUNC is "
            "(path: Path) -> ExactStepExport or -> (export, vertices, triangles)"
        )
    module_name, sep, func_name = emitter_spec.rpartition(":")
    if not sep or not module_name or not func_name:
        raise UsageError(f"--emitter must be MODULE:FUNC, got {emitter_spec!r}")
    try:
        module = __import__(module_name, fromlist=[func_name])
    except ImportError as exc:
        raise UsageError(f"--emitter module {module_name!r} is not importable: {exc}") from exc
    func = getattr(module, func_name, None)
    if not callable(func):
        raise UsageError(f"--emitter {emitter_spec!r}: {func_name!r} is not callable")
    return func


@contextmanager
def _wall_clock_cap(seconds: float | None) -> Iterator[None]:
    """Raise :class:`PartTimeout` after ``seconds`` on the main thread.

    The emitter is pure Python (``surface_fit`` LM loops), so ``SIGALRM``
    interrupts it at a bytecode boundary without a subprocess copy of the
    mesh.  A ``None``/non-positive cap, a non-main thread (tests may call
    ``run_corpus`` from workers) or a platform without ``SIGALRM`` simply
    runs without a cap.
    """
    if (
        not seconds
        or seconds <= 0
        or not hasattr(signal, "SIGALRM")
        or threading.current_thread() is not threading.main_thread()
    ):
        yield
        return

    def _raise(_signum: int, _frame: Any) -> None:
        raise PartTimeout(f"emitter exceeded {seconds:g}s")

    previous_handler = signal.signal(signal.SIGALRM, _raise)
    previous_timer = signal.setitimer(signal.ITIMER_REAL, float(seconds))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, *previous_timer)
        signal.signal(signal.SIGALRM, previous_handler)


def _split_emitter_result(result: Any) -> tuple[Any, list[list[float]] | None, list[list[int]] | None]:
    """Normalize the emitter result to ``(export, vertices, triangles)``."""
    if isinstance(result, tuple):
        if len(result) != 3:
            raise ValueError(
                "emitter tuple must be (export, vertices, triangles), "
                f"got {len(result)} items"
            )
        export, vertices, triangles = result
    else:
        export, vertices, triangles = result, None, None
    if vertices is not None:
        vertices = [[float(c) for c in vertex] for vertex in vertices]
    if triangles is not None:
        triangles = [[int(i) for i in triangle] for triangle in triangles]
    return export, vertices, triangles


def _signed_mesh_volume_mm3(
    vertices: list[list[float]], triangles: list[list[int]]
) -> float | None:
    """Signed mesh volume via tetrahedron decomposition (divergence law)."""
    total = 0.0
    for triangle in triangles:
        a, b, c = triangle
        try:
            va, vb, vc = vertices[a], vertices[b], vertices[c]
        except IndexError as exc:
            raise ValueError(f"triangle {triangle} references a missing vertex") from exc
        total += (
            va[0] * (vb[1] * vc[2] - vb[2] * vc[1])
            - va[1] * (vb[0] * vc[2] - vb[2] * vc[0])
            + va[2] * (vb[0] * vc[1] - vb[1] * vc[0])
        )
    return total / 6.0


def _rule3_mesh_volume_mm3(
    vertices: list[list[float]], triangles: list[list[int]]
) -> tuple[float | None, int]:
    """Volume Rule 3 compares, and the loose open sheets left out of it (D2)."""
    module = _load_validator_module()
    split = getattr(module, "_split_loose_sheets", None)
    omitted = 0
    if split is not None:
        _signed_mesh_volume_mm3(vertices, triangles)  # same index errors
        triangles, omitted = split(vertices, triangles)
    return _signed_mesh_volume_mm3(vertices, triangles), omitted


# ---------------------------------------------------------------------------
# Per-part validation metric (delegation to cp-00, or fallback)
# ---------------------------------------------------------------------------


def _json_num(value: Any) -> float | None:
    """JSON-safe finite float, or None."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _rule1_from_faces(faces: list[Any]) -> str | None:
    """Fallback rule 1: emitter metadata approximation of cp-00's lexical rule.

    Superseded by ``analyze_rule1`` (true lexical parsing of the STEP
    text) whenever the cp-00 module is importable; this keeps the
    runner honest before cp-00 merges without duplicating its parser.
    """
    if not faces:
        return "rule1: export carries no faces"
    for position, face in enumerate(faces):
        entity = getattr(face, "entity", None)
        provenance = getattr(face, "provenance", None)
        if entity not in _FALLBACK_ALLOWED_ENTITIES:
            return f"rule1: face[{position}] entity {entity!r} is not an allowed surface"
        if provenance not in _FALLBACK_SURFACE_PROVENANCES:
            return f"rule1: face[{position}] provenance {provenance!r} is not decoded/fitted"
        for label in ("rms_mm", "max_mm"):
            value = _json_num(getattr(face, label, None))
            if value is None or value < 0.0:
                return f"rule1: face[{position}] {label} is not a non-negative number"
    return None


def _counts_from_faces(faces: list[Any]) -> tuple[dict[str, int], dict[str, int]]:
    by_surface = dict(sorted(Counter(str(getattr(face, "entity", "?")) for face in faces).items()))
    by_provenance = dict(
        sorted(Counter(str(getattr(face, "provenance", "?")) for face in faces).items())
    )
    return by_surface, by_provenance


#: Reporting-only worker facts copied onto a ``validation_failed`` row.
_DIAGNOSTIC_ROW_FIELDS = (
    "brepcheck_statuses",
    "brepcheck_source",
    "brepcheck_bad_wires",
    "brepcheck_seam_edges",
    "brepcheck_wires",
    "per_solid_volumes",
)


def _brepcheck_row_fields(response: dict[str, Any]) -> dict[str, Any]:
    """Normalize the worker's BRepCheck/wire diagnostics for the JSONL row."""
    statuses = [
        str(status)
        for status in (response.get("brepcheck_statuses") or ())
        if str(status)
    ]
    wires = [
        dict(wire)
        for wire in (response.get("brepcheck_wires") or ())
        if isinstance(wire, dict)
    ]
    per_solid = [
        number
        for value in (response.get("per_solid_volumes") or ())
        if (number := _json_num(value)) is not None
    ]
    source = str(response.get("brepcheck_source") or "")
    bad_wires = int(response.get("brepcheck_bad_wires") or 0)
    seam_edges = int(response.get("brepcheck_seam_edges") or 0)
    fields: dict[str, Any] = {}
    if statuses:
        fields["brepcheck_statuses"] = statuses
    if source:
        fields["brepcheck_source"] = source
    if source or statuses or bad_wires or seam_edges:
        fields["brepcheck_bad_wires"] = bad_wires
        fields["brepcheck_seam_edges"] = seam_edges
    if wires:
        fields["brepcheck_wires"] = wires
    if per_solid:
        fields["per_solid_volumes"] = per_solid
    return fields


def _brepcheck_refusal_suffix(response: dict[str, Any]) -> str:
    """One compact measurement suffix, or empty when the worker is old."""
    source = str(response.get("brepcheck_source") or "")
    if source == "wire-census":
        return (
            f" brepcheck=wire-census:bad_wires="
            f"{int(response.get('brepcheck_bad_wires') or 0)},seam_edges="
            f"{int(response.get('brepcheck_seam_edges') or 0)}"
        )
    if source in {"analyzer", "unavailable"}:
        return f" brepcheck={source}"
    return ""


def _fallback_metric(
    export: Any,
    validator: Any,
    step_path: Path,
    vertices: list[list[float]] | None,
    triangles: list[list[int]] | None,
    mesh_volume_mm3: float | None,
    allow_missing_rule3: bool = False,
) -> dict[str, Any]:
    """Derive the cp-00 metric from a worker-facts response.

    Mirrors ``validate_exact_step``'s rule 2/3 arithmetic (thresholds,
    refusal formats) so rows are forensically identical before and
    after cp-00 merges.
    """
    faces = list(getattr(export, "faces", ()) or [])
    by_surface, by_provenance = _counts_from_faces(faces)
    base = {
        "rule1_ok": True,
        "rule2_ok": False,
        "rule3_ok": False,
        "n_solids": None,
        "n_faces": len(faces),
        "by_surface": by_surface,
        "by_provenance": by_provenance,
        "volume_mm3": None,
        "mesh_volume_mm3": None,
        "rel_volume_err": None,
        "max_vertex_dist_mm": None,
        "volume_tol_rel": None,
        "occt_statuses": [],
        "validate_ms": None,
    }

    rule1_refusal = _rule1_from_faces(faces)
    if rule1_refusal is not None:
        return {**base, "rule1_ok": False, "ok": False, "refusal": rule1_refusal}

    started = time.perf_counter()
    try:
        response = validator.validate(
            str(step_path),
            vertices=vertices,
            triangles=triangles,
            mesh_volume_mm3=mesh_volume_mm3,
        )
    except Exception as exc:  # noqa: BLE001 - isolated per part
        return {
            **base,
            "ok": False,
            "refusal": f"validator: {type(exc).__name__}: {exc}",
            "validate_ms": (time.perf_counter() - started) * 1000.0,
        }
    validate_ms = (time.perf_counter() - started) * 1000.0

    if not isinstance(response, dict):
        return {**base, "ok": False, "validate_ms": validate_ms,
                "refusal": "validator: worker response is not a dict"}
    if response.get("error"):
        return {
            **base,
            "ok": False,
            "validate_ms": validate_ms,
            "refusal": f"worker: {response['error']}",
        }

    n_solids = int(response.get("n_solids") or 0)
    is_valid = bool(response.get("is_valid"))
    free_edges = int(response.get("free_edges") or 0)
    volume_mm3 = _json_num(response.get("volume_mm3"))
    per_solid = [_json_num(value) for value in (response.get("per_solid_volumes") or [])]
    statuses = [str(status) for status in (response.get("occt_statuses") or [])]
    mesh_volume = _json_num(response.get("mesh_volume_mm3"))
    max_dist = _json_num(response.get("max_vertex_dist_mm"))

    rule2_ok = bool(
        n_solids >= 1
        and is_valid
        and free_edges == 0
        and volume_mm3 is not None
        and volume_mm3 > 0
        and all(volume is not None and volume > 0 for volume in per_solid)
        and "BRepCheck_UnorientableShape" not in statuses
    )

    all_planar = set(by_surface) <= {"PLANE"}
    raw_declared = getattr(export, "chord_vol_tol_rel", None)
    if all_planar:
        volume_tol: float | None = _FALLBACK_PLANE_VOLUME_TOL_REL
    elif raw_declared is None:
        volume_tol = 1e-4
    else:
        declared = _json_num(raw_declared)
        if declared is None or declared <= 0.0 or declared >= 1.0:
            volume_tol = None
        else:
            volume_tol = min(declared, _FALLBACK_MAX_CHORD_VOLUME_TOL_REL)
    require_volume = (
        not allow_missing_rule3
        or mesh_volume_mm3 is not None
        or triangles is not None
    )
    vol_ok = True
    rel_volume_err = None
    if require_volume:
        if (
            volume_tol is None
            or mesh_volume is None
            or not math.isfinite(mesh_volume)
            or mesh_volume <= 0.0
            or volume_mm3 is None
            or not math.isfinite(volume_mm3)
        ):
            vol_ok = False
        else:
            rel_volume_err = abs(volume_mm3 - mesh_volume) / mesh_volume
            vol_ok = rel_volume_err <= volume_tol

    dist_ok = True
    if not allow_missing_rule3 or vertices is not None:
        dist_ok = bool(vertices) and (
            max_dist is not None
            and math.isfinite(max_dist)
            and max_dist <= _FALLBACK_MAX_VERTEX_DIST_MM
        )
    rule3_ok = dist_ok and vol_ok

    refusal = None
    diagnostic_suffix = _brepcheck_refusal_suffix(response)
    if not rule2_ok:
        refusal = (
            f"rule2: solids={n_solids} valid={is_valid} free_edges={free_edges} "
            f"volume={volume_mm3} statuses={statuses}{diagnostic_suffix}"
        )
    elif not rule3_ok:
        refusal = (
            f"rule3: max_vertex_dist_mm={max_dist} rel_volume_err={rel_volume_err} "
            f"(tol volume={volume_tol}, dist={_FALLBACK_MAX_VERTEX_DIST_MM})"
        )

    return {
        **base,
        "rule2_ok": rule2_ok,
        "rule3_ok": rule3_ok,
        "n_solids": n_solids,
        "volume_mm3": volume_mm3,
        "mesh_volume_mm3": mesh_volume,
        "rel_volume_err": _json_num(rel_volume_err),
        "max_vertex_dist_mm": max_dist,
        "volume_tol_rel": volume_tol if require_volume else None,
        "occt_statuses": statuses,
        "validate_ms": validate_ms,
        "refusal": refusal,
        "ok": rule2_ok and rule3_ok,
        **_brepcheck_row_fields(response),
    }


def _metric_from_solid_validation(validation: Any) -> dict[str, Any]:
    """Normalize cp-00's SolidValidation (or any to_dict carrier)."""
    if hasattr(validation, "to_dict"):
        data = validation.to_dict()
    else:
        data = dict(validation)
    return {
        "ok": bool(data.get("ok")),
        "refusal": data.get("refusal"),
        "occt_statuses": [str(status) for status in (data.get("occt_statuses") or [])],
        "rule1_ok": bool(data.get("rule1_ok")),
        "rule2_ok": bool(data.get("rule2_ok")),
        "rule3_ok": bool(data.get("rule3_ok")),
        "n_solids": data.get("n_solids"),
        "n_faces": data.get("n_faces"),
        "by_surface": dict(data.get("by_surface") or {}),
        "by_provenance": dict(data.get("by_provenance") or {}),
        "volume_mm3": _json_num(data.get("volume_mm3")),
        "mesh_volume_mm3": _json_num(data.get("mesh_volume_mm3")),
        "rel_volume_err": _json_num(data.get("rel_volume_err")),
        "max_vertex_dist_mm": _json_num(data.get("max_vertex_dist_mm")),
        "volume_tol_rel": _json_num(data.get("volume_tol_rel")),
        "validate_ms": _json_num(data.get("elapsed_ms")),
    }


def _delegate_metric(
    validate_module: Any,
    validator: Any,
    step_path: Path,
    vertices: list[list[float]] | None,
    triangles: list[list[int]] | None,
    mesh_volume_mm3: float | None,
    chord_tol: float,
    allow_missing_rule3: bool = False,
) -> dict[str, Any]:
    diagnostics: dict[str, Any] = {}
    try:
        parameters = inspect.signature(validate_module.validate_exact_step).parameters
    except (TypeError, ValueError):  # pragma: no cover - exotic callables
        parameters = {}
    kwargs: dict[str, Any] = {
        "vertices": vertices,
        "triangles": triangles,
        "mesh_volume_mm3": mesh_volume_mm3,
        "chord_tol": chord_tol,
        "allow_missing_rule3": allow_missing_rule3,
    }
    if "diagnostics" in parameters:
        kwargs["diagnostics"] = diagnostics
    validation = validate_module.validate_exact_step(validator, str(step_path), **kwargs)
    metric = _metric_from_solid_validation(validation)
    metric.update(_brepcheck_row_fields(diagnostics))
    return metric


def _read_worker_rss_mb(validator: Any) -> float | None:
    """Worker RSS in MiB when the validator exposes cp-00's probe."""
    probe = getattr(validator, "_worker_rss_mb", None)
    if callable(probe):
        try:
            return _json_num(probe())
        except Exception:  # noqa: BLE001 - RSS is best-effort
            return None
    return None


# ---------------------------------------------------------------------------
# JSONL rows
# ---------------------------------------------------------------------------


def _empty_row(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "part_id": item["part_id"],
        "split": item["split"],
        "rel_path": item["rel_path"],
        "status": "error",
        "refusal": None,
        "occt_statuses": [],
        "rule1_ok": None,
        "rule2_ok": None,
        "rule3_ok": None,
        "n_solids": None,
        "n_faces": None,
        "by_surface": {},
        "by_provenance": {},
        "volume_mm3": None,
        "mesh_volume_mm3": None,
        "rel_volume_err": None,
        "max_vertex_dist_mm": None,
        "volume_tol_rel": None,
        "emit_ms": None,
        "validate_ms": None,
        "rss_mb": None,
    }


def _sanitized_step_name(part_id: str, index: int) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", part_id)[:48]
    return f"{index:06d}-{cleaned or 'part'}"


def _is_stored_road(export: Any) -> bool:
    """Whether an export is the solid that the file stores."""
    metadata = getattr(export, "metadata", None)
    return isinstance(metadata, dict) and metadata.get("road") in (
        "stored_solids",
        "framed_solids",
    )


def _has_far_edges(export: Any) -> bool:
    """Whether the writer built an edge that left its own face (#1895)."""
    metadata = getattr(export, "metadata", None)
    return isinstance(metadata, dict) and bool(
        metadata.get("edges_on_patch") or metadata.get("far_edges")
    )


def _contacts(export: Any) -> tuple[int, int] | None:
    """How many edges of a written solid touch or cross (#1853).

    ``None`` for a STEP text that the search cannot read: the count only chooses
    between two solids that pass the rules, and must not cost a part.
    """
    try:
        from catpart.brep.solid_contacts import count_contacts

        return count_contacts(str(getattr(export, "step_text", "")))
    except Exception:  # noqa: BLE001 - the part keeps the solid that it has
        return None


def _is_better_solid(export: Any, stored: Any) -> bool:
    """Whether the stored solid may replace a mesh solid that passes the rules."""
    if not _is_stored_road(stored):
        return False
    if _has_far_edges(export):
        return True
    before, after = _contacts(export), _contacts(stored)
    return before is not None and after is not None and after <= before


def _should_try_stored_solid_fallback(export: Any, metric: dict[str, Any]) -> bool:
    """Whether to retry via stored/framed solids.

    The mesh road failed, or its solid has far edges or edges that touch.
    """
    if metric.get("ok"):
        return _has_far_edges(export) or (
            not _is_stored_road(export) and any(_contacts(export) or ())
        )
    if _is_stored_road(export):
        return False
    if metric.get("rule1_ok") is False:
        return False
    refusal = str(metric.get("refusal") or "")
    if refusal.startswith("rule2/3 skipped:"):
        return False
    return bool(
        metric.get("rule2_ok") is False
        or metric.get("rule3_ok") is False
        or refusal.startswith("worker:")
    )


def _run_validation(
    export: Any,
    validator: Any,
    validate_module: Any,
    delegate: bool,
    step_path: Path,
    vertices: list[list[float]] | None,
    triangles: list[list[int]] | None,
    mesh_volume: float | None,
    chord_tol: float,
    *,
    allow_missing_rule3: bool,
) -> dict[str, Any]:
    if delegate:
        return _delegate_metric(
            validate_module,
            validator,
            step_path,
            vertices,
            triangles,
            mesh_volume,
            chord_tol,
            allow_missing_rule3=allow_missing_rule3,
        )
    return _fallback_metric(
        export,
        validator,
        step_path,
        vertices,
        triangles,
        mesh_volume,
        allow_missing_rule3=allow_missing_rule3,
    )


def _process_part(
    item: dict[str, Any],
    index: int,
    emitter: Callable[[Path], Any],
    validator: Any,
    validate_module: Any,
    delegate: bool,
    corpus_root: Path,
    tmp_root: Path,
    part_timeout_s: float | None = None,
    fallback_emitter: Callable[[Path], Any] | None = None,
) -> dict[str, Any]:
    """Run emitter + metric for one part; never raises."""
    row = _empty_row(item)
    started = time.perf_counter()
    try:
        with _wall_clock_cap(part_timeout_s):
            result = emitter(corpus_root / item["rel_path"])
    except PartTimeout:
        row["refusal"] = f"timeout: emitter exceeded {part_timeout_s:g}s"
        row["emit_ms"] = round((time.perf_counter() - started) * 1000.0, 3)
        return row
    except Exception as exc:  # noqa: BLE001 - emitter isolation per part
        row["refusal"] = f"emitter: {type(exc).__name__}: {exc}"
        row["emit_ms"] = round((time.perf_counter() - started) * 1000.0, 3)
        return row
    row["emit_ms"] = round((time.perf_counter() - started) * 1000.0, 3)

    try:
        export, vertices, triangles = _split_emitter_result(result)
    except Exception as exc:  # noqa: BLE001
        row["refusal"] = f"emitter: {type(exc).__name__}: {exc}"
        return row

    faces = list(getattr(export, "faces", ()) or [])
    row["n_faces"] = len(faces)
    row["by_surface"], row["by_provenance"] = _counts_from_faces(faces)

    refusal = getattr(export, "refusal", None)
    if refusal:
        row["status"] = "emitter_refused"
        row["refusal"] = str(refusal)
        return row

    try:
        step_text = str(getattr(export, "step_text", ""))
        if not step_text:
            raise ValueError("emitter returned an empty step_text without a refusal")
        step_path = tmp_root / f"{_sanitized_step_name(item['part_id'], index)}.stp"
        step_path.write_text(step_text, encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        row["refusal"] = f"step write: {type(exc).__name__}: {exc}"
        return row

    try:
        mesh_volume, open_sheets = (
            _rule3_mesh_volume_mm3(vertices, triangles)
            if vertices is not None and triangles is not None
            else (None, 0)
        )
    except Exception as exc:  # noqa: BLE001
        row["refusal"] = f"mesh volume: {type(exc).__name__}: {exc}"
        return row
    row["mesh_volume_mm3"] = _json_num(mesh_volume)
    row["open_sheets_omitted"] = open_sheets

    declared_tol = _json_num(getattr(export, "chord_vol_tol_rel", None))
    chord_tol = declared_tol if declared_tol and declared_tol > 0.0 else 1e-4
    # The legacy bare-export form has no mesh to compare against: rule 3
    # numbers are legitimately absent.  The tuple form (even when it
    # carries empty/None mesh arrays) stays strictly fail-closed.
    allow_missing_rule3 = (
        not isinstance(result, tuple) and vertices is None and triangles is None
    )

    try:
        metric = _run_validation(
            export,
            validator,
            validate_module,
            delegate,
            step_path,
            vertices,
            triangles,
            mesh_volume,
            chord_tol,
            allow_missing_rule3=allow_missing_rule3,
        )
    except Exception as exc:  # noqa: BLE001 - metric machinery isolation
        row["refusal"] = f"validator: {type(exc).__name__}: {exc}"
        return row

    if fallback_emitter is not None and _should_try_stored_solid_fallback(export, metric):
        fb_started = time.perf_counter()
        try:
            with _wall_clock_cap(part_timeout_s):
                fb_result = fallback_emitter(corpus_root / item["rel_path"])
            fb_emit_ms = (time.perf_counter() - fb_started) * 1000.0
            fb_export, fb_vertices, fb_triangles = _split_emitter_result(fb_result)
        except (PartTimeout, Exception):  # noqa: BLE001 - keep primary failure
            fb_export = None
            fb_vertices = None
            fb_triangles = None
            fb_emit_ms = 0.0
            fb_result = None
        if metric.get("ok") and not _is_better_solid(export, fb_export):
            fb_export = None
        if (
            fb_export is not None
            and getattr(fb_export, "refusal", None) is None
            and str(getattr(fb_export, "step_text", ""))
        ):
            try:
                fb_step_text = str(getattr(fb_export, "step_text", ""))
                fb_step_path = (
                    tmp_root
                    / f"{_sanitized_step_name(item['part_id'], index)}-fallback.stp"
                )
                fb_step_path.write_text(fb_step_text, encoding="utf-8")
                fb_verts = fb_vertices if fb_vertices is not None else vertices
                fb_tris = fb_triangles if fb_triangles is not None else triangles
                fb_mesh_volume, fb_open_sheets = (
                    _rule3_mesh_volume_mm3(fb_verts, fb_tris)
                    if fb_verts is not None and fb_tris is not None
                    else (mesh_volume, open_sheets)
                )
                fb_declared_tol = _json_num(
                    getattr(fb_export, "chord_vol_tol_rel", None)
                )
                fb_chord_tol = (
                    fb_declared_tol
                    if fb_declared_tol and fb_declared_tol > 0.0
                    else 1e-4
                )
                fb_allow_missing_rule3 = (
                    not isinstance(fb_result, tuple)
                    and fb_verts is None
                    and fb_tris is None
                )
                fb_metric = _run_validation(
                    fb_export,
                    validator,
                    validate_module,
                    delegate,
                    fb_step_path,
                    fb_verts,
                    fb_tris,
                    fb_mesh_volume,
                    fb_chord_tol,
                    allow_missing_rule3=fb_allow_missing_rule3,
                )
            except Exception:  # noqa: BLE001 - keep primary failure
                fb_metric = None
            if fb_metric is not None and fb_metric.get("ok"):
                primary_validate_ms = _json_num(metric.get("validate_ms")) or 0.0
                fb_validate_ms = _json_num(fb_metric.get("validate_ms")) or 0.0
                fb_metric = {
                    **fb_metric,
                    "validate_ms": primary_validate_ms + fb_validate_ms,
                }
                fb_faces = list(getattr(fb_export, "faces", ()) or [])
                row["n_faces"] = len(fb_faces)
                row["by_surface"], row["by_provenance"] = _counts_from_faces(fb_faces)
                row["mesh_volume_mm3"] = _json_num(fb_mesh_volume)
                row["open_sheets_omitted"] = fb_open_sheets
                row["emit_ms"] = round((row["emit_ms"] or 0.0) + fb_emit_ms, 3)
                metric = fb_metric

    row["status"] = "exact_ok" if metric["ok"] else "validation_failed"
    # mesh_volume_mm3 keeps the runner-side signed value (what the
    # emitter supplied); the metric's echo adds nothing new.
    for key in (
        "refusal",
        "occt_statuses",
        "rule1_ok",
        "rule2_ok",
        "rule3_ok",
        "n_solids",
        "n_faces",
        "by_surface",
        "by_provenance",
        "volume_mm3",
        "rel_volume_err",
        "max_vertex_dist_mm",
        "volume_tol_rel",
    ):
        if key in metric and metric[key] is not None:
            row[key] = metric[key]
    if row["status"] == "validation_failed":
        for key in _DIAGNOSTIC_ROW_FIELDS:
            if key in metric:
                row[key] = metric[key]
    row["validate_ms"] = (
        round(_json_num(metric.get("validate_ms")), 3)
        if metric.get("validate_ms") is not None
        else None
    )
    rss = _read_worker_rss_mb(validator)
    row["rss_mb"] = round(rss, 1) if rss is not None else None
    return row


# ---------------------------------------------------------------------------
# Manifest slicing, resume, batching
# ---------------------------------------------------------------------------


def _read_manifest_slice(cfg: "CorpusRunConfig") -> list[dict[str, Any]]:
    manifest_split = _ensure_split_allowed(cfg.split)
    selected: list[dict[str, Any]] = []
    with cfg.manifest.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = set(reader.fieldnames or ())
        missing = [name for name in _MANIFEST_REQUIRED_COLUMNS if name not in fieldnames]
        if missing:
            raise UsageError(
                f"manifest {cfg.manifest} lacks required columns {sorted(missing)}"
            )
        for line_number, record in enumerate(reader, start=2):
            if record.get("split") != manifest_split:
                continue
            if record.get("kind") != "part":
                continue
            part_id = (record.get("sha256") or "").strip()
            rel_path = (record.get("local_path") or "").strip()
            if not part_id or not rel_path:
                raise UsageError(
                    f"manifest {cfg.manifest} line {line_number}: empty sha256/local_path"
                )
            selected.append({"part_id": part_id, "rel_path": rel_path, "split": cfg.split})
    if cfg.offset:
        selected = selected[cfg.offset:]
    if cfg.limit is not None:
        selected = selected[: cfg.limit]
    return selected


def _read_resume_ids(out_jsonl: Path) -> set[str]:
    done: set[str] = set()
    if not out_jsonl.is_file():
        return done
    with out_jsonl.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                print(
                    f"warning: resume skipping malformed JSONL line: {line[:120]!r}",
                    file=sys.stderr,
                )
                continue
            part_id = record.get("part_id")
            if part_id:
                done.add(str(part_id))
    return done


def _batches(items: list[dict[str, Any]], size: int) -> Iterator[list[dict[str, Any]]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


@dataclass
class CorpusRunConfig:
    """One corpus run; CLI flags map 1:1, tests may inject callables."""

    manifest: Path = Path("manifests/corpus-manifest.csv")
    corpus_root: Path = Path("/home/alan/dev/catpart-corpus")
    split: str = "dev"
    limit: int | None = None
    offset: int = 0
    resume: bool = False
    out_jsonl: Path | None = None
    taxonomy_csv: Path | None = None
    summary_json: Path | None = None
    occ_python: Path = DEFAULT_OCC_PYTHON
    batch_size: int = 25
    workers: int = 1
    part_timeout_s: float | None = 300.0
    validator_timeout_s: float = 60.0
    emitter_spec: str | None = None
    emitter: Callable[[Path], Any] | None = None
    fallback_emitter: Callable[[Path], Any] | None = None
    validator_factory: Callable[[], Any] | None = None
    validate_module: Any = _UNSET
    progress: bool = True
    guard_extra: tuple[str, ...] = field(default_factory=tuple)


def run_corpus(cfg: CorpusRunConfig) -> dict[str, Any]:
    """Stream the manifest slice to ``out_jsonl`` and aggregate artifacts."""
    _ensure_no_heldout_v2(cfg.split, cfg.manifest, cfg.corpus_root, *cfg.guard_extra)
    if cfg.workers != 1:
        raise UsageError(
            f"--workers must be 1 (the persistent OCCT worker is strictly "
            f"sequential), got {cfg.workers}"
        )
    if cfg.batch_size < 1:
        raise UsageError(f"--batch-size must be >= 1, got {cfg.batch_size}")
    if cfg.part_timeout_s is not None and cfg.part_timeout_s < 0:
        raise UsageError(f"--part-timeout-s must be >= 0, got {cfg.part_timeout_s}")
    if not math.isfinite(cfg.validator_timeout_s) or cfg.validator_timeout_s <= 0:
        raise UsageError(
            f"--validator-timeout-s must be > 0, got {cfg.validator_timeout_s}"
        )
    if cfg.out_jsonl is None:
        raise UsageError("--out-jsonl is required (streaming rows need a sink)")
    if not cfg.manifest.is_file():
        raise UsageError(f"manifest not found: {cfg.manifest}")
    if not cfg.corpus_root.is_dir():
        raise UsageError(f"corpus root not found: {cfg.corpus_root}")

    if cfg.out_jsonl.exists() and not cfg.resume:
        raise UsageError(
            f"--out-jsonl {cfg.out_jsonl} already exists; pass --resume to "
            "continue it or remove it first"
        )

    slice_rows = _read_manifest_slice(cfg)
    done_ids = _read_resume_ids(cfg.out_jsonl) if cfg.resume else set()
    pending = [item for item in slice_rows if item["part_id"] not in done_ids]

    emitter = cfg.emitter or _resolve_emitter(cfg.emitter_spec)
    fallback_emitter = (
        cfg.fallback_emitter
        if cfg.fallback_emitter is not None
        else getattr(emitter, "stored_solid_fallback", None)
    )
    validate_module, delegate = _resolve_validate_mode(cfg.validate_module)
    if cfg.validator_factory is not None:
        validator_factory = cfg.validator_factory
    else:
        validator_factory = _default_validator_factory(
            cfg.occ_python, validate_module, timeout_s=cfg.validator_timeout_s
        )

    wall_started = time.perf_counter()
    processed = 0
    with tempfile.TemporaryDirectory(prefix="exact-step-run-") as tmp:
        tmp_root = Path(tmp)
        with cfg.out_jsonl.open("a", encoding="utf-8") as out:
            for batch_number, batch in enumerate(_batches(pending, cfg.batch_size), start=1):
                validator = validator_factory()
                try:
                    for item in batch:
                        row = _process_part(
                            item,
                            processed,
                            emitter,
                            validator,
                            validate_module,
                            delegate,
                            cfg.corpus_root,
                            tmp_root,
                            cfg.part_timeout_s,
                            fallback_emitter=fallback_emitter,
                        )
                        out.write(json.dumps(row) + "\n")
                        out.flush()
                        processed += 1
                        if cfg.progress:
                            print(
                                f"[{processed}/{len(pending)}] batch {batch_number} "
                                f"{row['part_id'][:12]} {row['status']} "
                                f"{row['refusal'] or ''}".rstrip(),
                                file=sys.stderr,
                            )
                finally:
                    close = getattr(validator, "close", None)
                    if callable(close):
                        close()

    summary = _aggregate(cfg, time.perf_counter() - wall_started)
    if cfg.taxonomy_csv is not None:
        _write_taxonomy_csv(cfg.taxonomy_csv, cfg.out_jsonl)
    if cfg.summary_json is not None:
        cfg.summary_json.write_text(
            json.dumps(summary, indent=2, sort_keys=False) + "\n", encoding="utf-8"
        )
    return summary


# ---------------------------------------------------------------------------
# Aggregation artifacts
# ---------------------------------------------------------------------------


def _load_rows(out_jsonl: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with out_jsonl.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                print(
                    f"warning: aggregation skipping malformed JSONL line: {line[:120]!r}",
                    file=sys.stderr,
                )
    return rows


def _primary_cause(row: dict[str, Any]) -> str:
    status = row.get("status", "error")
    refusal = row.get("refusal")
    if status == "emitter_refused":
        return str(refusal or "unknown-refusal")
    if status == "error":
        message = str(refusal or "unknown-error")
        return message.split(":", 1)[0].strip() or "unknown-error"
    statuses = row.get("occt_statuses") or []
    if statuses:
        return str(statuses[0])
    if refusal:
        text = str(refusal)
        if text.startswith("read failed"):
            return "read_failed"
        if text.startswith(("worker_timeout:", "worker: worker_timeout:")):
            return "worker_timeout"
        if text.startswith(("worker_crash:", "worker: worker_crash:")):
            return "worker_crash"
        for prefix in ("rule1", "rule2", "rule3", "worker"):
            if text.startswith(prefix):
                return prefix
        return text
    if row.get("rule1_ok") is False:
        return "rule1"
    if row.get("rule2_ok") is False:
        return "rule2"
    if row.get("rule3_ok") is False:
        return "rule3"
    return status


def _times(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"sum_ms": None, "mean_ms": None, "max_ms": None}
    return {
        "sum_ms": round(sum(values), 3),
        "mean_ms": round(sum(values) / len(values), 3),
        "max_ms": round(max(values), 3),
    }


def _aggregate(cfg: CorpusRunConfig, wall_s: float) -> dict[str, Any]:
    rows = _load_rows(cfg.out_jsonl)
    total = len(rows)
    by_status = Counter(row.get("status", "error") for row in rows)
    by_surface: Counter[str] = Counter()
    by_provenance: Counter[str] = Counter()
    emit_values: list[float] = []
    validate_values: list[float] = []
    rss_values: list[float] = []
    for row in rows:
        for surface, count in (row.get("by_surface") or {}).items():
            by_surface[str(surface)] += int(count)
        for provenance, count in (row.get("by_provenance") or {}).items():
            by_provenance[str(provenance)] += int(count)
        if row.get("emit_ms") is not None:
            emit_values.append(float(row["emit_ms"]))
        if row.get("validate_ms") is not None:
            validate_values.append(float(row["validate_ms"]))
        if row.get("rss_mb") is not None:
            rss_values.append(float(row["rss_mb"]))
    rates = {
        status: (by_status.get(status, 0) / total if total else 0.0)
        for status in STATUS_ORDER
    }
    return {
        "parts_total": total,
        "by_status": {status: by_status.get(status, 0) for status in STATUS_ORDER},
        "rates": rates,
        "exact_ok_rate": rates["exact_ok"],
        "by_surface": dict(sorted(by_surface.items())),
        "by_provenance": dict(sorted(by_provenance.items())),
        "emit_ms": _times(emit_values),
        "validate_ms": _times(validate_values),
        "rss_mb_max": round(max(rss_values), 1) if rss_values else None,
        "wall_ms": round(wall_s * 1000.0, 3),
        "config": {
            "split": cfg.split,
            "manifest": str(cfg.manifest),
            "corpus_root": str(cfg.corpus_root),
            "batch_size": cfg.batch_size,
            "resume": cfg.resume,
            "part_timeout_s": cfg.part_timeout_s,
            "validator_timeout_s": cfg.validator_timeout_s,
        },
    }


def _write_taxonomy_csv(taxonomy_csv: Path, out_jsonl: Path) -> None:
    rows = _load_rows(out_jsonl)
    total = len(rows)
    counts: Counter[tuple[str, str]] = Counter()
    samples: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        key = (str(row.get("status", "error")), _primary_cause(row))
        counts[key] += 1
        bucket = samples.setdefault(key, [])
        if len(bucket) < _TAXONOMY_SAMPLE_LIMIT:
            bucket.append(str(row.get("part_id", "")))
    taxonomy_csv.parent.mkdir(parents=True, exist_ok=True)
    with taxonomy_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["status", "primary_cause", "count", "pct", "sample_part_ids"])
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1]))
        for (status, cause), count in ordered:
            pct = (count / total * 100.0) if total else 0.0
            writer.writerow(
                [
                    status,
                    cause,
                    count,
                    f"{pct:.4f}",
                    ";".join(samples[(status, cause)]),
                ]
            )


# ---------------------------------------------------------------------------
# Selftest: synthetic 5-part mini corpus, no real files, no OCCT
# ---------------------------------------------------------------------------


_SELFTEST_HEADER = (
    "sha256,kind,size_bytes,split,reported_version,detected_version,repo,path,"
    "local_path,source_url,copies,magic_ok"
)


def _selftest_box(scale: float, origin: tuple[float, float, float]) -> tuple[
    list[list[float]], list[Any], list[Any]
]:
    """A unit-cube-style solid: 8 vertices, 6 planar faces, 12 triangles."""
    from catpart.brep.exact_solid import FaceGroup, FaceSurface

    corners = [
        (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0), (1.0, 0.0, 1.0), (1.0, 1.0, 1.0), (0.0, 1.0, 1.0),
    ]
    vertices = [
        [origin[0] + scale * x, origin[1] + scale * y, origin[2] + scale * z]
        for x, y, z in corners
    ]
    face_specs = [
        ((0.0, 0.0, -1.0), (0, 2, 1), (0, 3, 2)),
        ((0.0, 0.0, 1.0), (4, 5, 6), (4, 6, 7)),
        ((0.0, -1.0, 0.0), (0, 1, 5), (0, 5, 4)),
        ((0.0, 1.0, 0.0), (2, 3, 7), (2, 7, 6)),
        ((-1.0, 0.0, 0.0), (0, 4, 7), (0, 7, 3)),
        ((1.0, 0.0, 0.0), (1, 2, 6), (1, 6, 5)),
    ]
    groups: list[Any] = []
    surfaces: list[Any] = []
    for face_id, (normal, tri_a, tri_b) in enumerate(face_specs):
        face_origin = vertices[tri_a[0]]
        groups.append(
            FaceGroup(
                face_id=face_id,
                component_id=0,
                triangles=(tri_a, tri_b),
                provenance="record",
            )
        )
        surfaces.append(
            FaceSurface(
                entity="PLANE",
                params={"normal": list(normal), "origin": list(face_origin)},
                same_sense=True,
                provenance="fitted",
                rms_mm=0.0,
                max_mm=0.0,
            )
        )
    return vertices, groups, surfaces


def _selftest_make_emitter():
    """Scripted emitter: 2 exact boxes, 1 refusal, 2 validator-fail parts."""
    from catpart.brep.exact_solid import FaceGroup, FaceSurface, render_exact_solid_step

    def emit(path: Path) -> Any:
        stem = path.stem
        if stem == "part3":
            # A single open triangle: render must refuse no-closed-shell.
            vertices = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
            group = FaceGroup(
                face_id=0, component_id=0, triangles=((0, 1, 2),), provenance="record"
            )
            surface = FaceSurface(
                entity="PLANE",
                params={"normal": [0.0, 0.0, 1.0], "origin": [0.0, 0.0, 0.0]},
                same_sense=True,
                provenance="decoded",
                rms_mm=0.0,
                max_mm=0.0,
            )
            return render_exact_solid_step(
                vertices, [group], [surface], part_name="selftest-refused"
            )
        if stem == "part1":
            vertices, groups, surfaces = _selftest_box(1.0, (0.0, 0.0, 0.0))
            return (
                render_exact_solid_step(
                    vertices, groups, surfaces, part_name="selftest-ok1"
                ),
                vertices,
                [[int(i) for i in tri] for group in groups for tri in group.triangles],
            )
        if stem == "part2":
            vertices, groups, surfaces = _selftest_box(2.0, (10.0, 0.0, 0.0))
            return (
                render_exact_solid_step(
                    vertices, groups, surfaces, part_name="selftest-ok2"
                ),
                vertices,
                [[int(i) for i in tri] for group in groups for tri in group.triangles],
            )
        if stem in ("part4", "part5"):
            markers = {"part4": "selftest-unorientable", "part5": "selftest-rule3"}
            vertices, groups, surfaces = _selftest_box(1.5, (0.0, 5.0, 0.0))
            return (
                render_exact_solid_step(
                    vertices, groups, surfaces, part_name=markers[stem]
                ),
                vertices,
                [[int(i) for i in tri] for group in groups for tri in group.triangles],
            )
        raise ValueError(f"selftest emitter has no script for {path.name}")

    return emit


class _SelftestValidator:
    """Worker-facts-level fake of PersistentOCCTValidator, keyed by marker."""

    instances = 0
    closed = 0

    def __init__(self) -> None:
        _SelftestValidator.instances += 1

    def validate(
        self,
        step_path: Any,
        vertices: list[list[float]] | None = None,
        triangles: list[list[int]] | None = None,
        mesh_volume_mm3: float | None = None,
    ) -> dict[str, Any]:
        text = Path(step_path).read_text(encoding="utf-8")
        facts = {
            "n_solids": 1,
            "is_valid": True,
            "free_edges": 0,
            "volume_mm3": mesh_volume_mm3,
            "per_solid_volumes": [mesh_volume_mm3],
            "occt_statuses": [],
            "mesh_volume_mm3": mesh_volume_mm3,
            "max_vertex_dist_mm": 0.0,
        }
        if "selftest-unorientable" in text:
            facts["is_valid"] = False
            facts["occt_statuses"] = ["BRepCheck_UnorientableShape"]
        elif "selftest-rule3" in text:
            facts["max_vertex_dist_mm"] = 0.5
        return facts

    def close(self) -> None:
        _SelftestValidator.closed += 1


def _selftest_write_corpus(corpus_root: Path, manifest: Path) -> None:
    (corpus_root / "corpus" / "selftest").mkdir(parents=True, exist_ok=True)
    lines = [_SELFTEST_HEADER]
    for index in range(1, 6):
        rel_path = f"corpus/selftest/part{index}.CATPart"
        (corpus_root / rel_path).write_bytes(b"selftest-bytes\n")
        lines.append(
            f"{index:064x},part,14,dev,,V5R19SP0HF0,selftest/repo,"
            f"selftest/part{index}.CATPart,{rel_path},https://example.invalid/{index},1,yes"
        )
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _selftest_read_rows(out_jsonl: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in out_jsonl.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _selftest_check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(f"selftest: {message}")


def _run_selftest() -> int:
    """Synthetic end-to-end pass: streaming, resume, taxonomy, guard."""
    with tempfile.TemporaryDirectory(prefix="exact-step-selftest-") as tmp:
        root = Path(tmp)
        corpus_root = root / "corpus"
        manifest = root / "manifest.csv"
        out_jsonl = root / "out.jsonl"
        taxonomy_csv = root / "taxonomy.csv"
        summary_json = root / "summary.json"
        _selftest_write_corpus(corpus_root, manifest)

        def factory() -> _SelftestValidator:
            return _SelftestValidator()

        base_cfg = CorpusRunConfig(
            manifest=manifest,
            corpus_root=corpus_root,
            split="dev",
            out_jsonl=out_jsonl,
            taxonomy_csv=taxonomy_csv,
            summary_json=summary_json,
            batch_size=25,
            emitter=_selftest_make_emitter(),
            validator_factory=factory,
            progress=False,
        )

        # Run 1: first three parts stream out immediately.
        summary1 = run_corpus(replace(base_cfg, limit=3))
        rows1 = _selftest_read_rows(out_jsonl)
        _selftest_check(len(rows1) == 3, f"run 1 wrote {len(rows1)} rows, want 3")
        _selftest_check(
            [row["status"] for row in rows1]
            == ["exact_ok", "exact_ok", "emitter_refused"],
            f"run 1 statuses {[row['status'] for row in rows1]}",
        )
        _selftest_check(
            rows1[2]["refusal"] == "no-closed-shell",
            f"run 1 refusal {rows1[2]['refusal']!r}",
        )
        _selftest_check(summary1["parts_total"] == 3, "run 1 summary total")
        _selftest_check(_SelftestValidator.instances == 1, "run 1 validator instances")

        # Run 2: --resume adds the remaining two parts, no duplicates.
        resume_cfg = replace(base_cfg, limit=5, resume=True)
        summary2 = run_corpus(resume_cfg)
        rows2 = _selftest_read_rows(out_jsonl)
        ids = [row["part_id"] for row in rows2]
        _selftest_check(len(rows2) == 5, f"resume wrote {len(rows2)} rows, want 5")
        _selftest_check(len(set(ids)) == 5, "resume duplicated part ids")
        _selftest_check(
            [row["status"] for row in rows2[3:]] == ["validation_failed", "validation_failed"],
            f"resume statuses {[row['status'] for row in rows2[3:]]}",
        )
        _selftest_check(
            rows2[3]["occt_statuses"] == ["BRepCheck_UnorientableShape"],
            f"unorientable statuses {rows2[3]['occt_statuses']}",
        )
        _selftest_check(
            str(rows2[4]["refusal"]).startswith("rule3:"),
            f"rule3 refusal {rows2[4]['refusal']!r}",
        )
        _selftest_check(
            _SelftestValidator.instances == 2, "resume spawned one extra validator"
        )
        _selftest_check(summary2["parts_total"] == 5, "whole-run summary total")
        _selftest_check(abs(summary2["exact_ok_rate"] - 0.4) < 1e-9, "exact_ok_rate 0.4")

        # Run 3: fully resumed slice -> no new rows (idempotent).
        run_corpus(resume_cfg)
        _selftest_check(len(_selftest_read_rows(out_jsonl)) == 5, "resume not idempotent")
        _selftest_check(_SelftestValidator.instances == 2, "idempotent resume ran no batch")

        # Taxonomy CSV: exact arithmetic over 5 parts.
        with taxonomy_csv.open(newline="", encoding="utf-8") as handle:
            table = list(csv.reader(handle))
        _selftest_check(
            table[0] == ["status", "primary_cause", "count", "pct", "sample_part_ids"],
            f"taxonomy header {table[0]}",
        )
        expected = [
            ("exact_ok", "exact_ok", 2),
            ("emitter_refused", "no-closed-shell", 1),
            ("validation_failed", "BRepCheck_UnorientableShape", 1),
            ("validation_failed", "rule3", 1),
        ]
        _selftest_check(
            [(row[0], row[1], int(row[2])) for row in table[1:]] == expected,
            f"taxonomy rows {table[1:]}",
        )
        for row in table[1:]:
            _selftest_check(
                abs(float(row[3]) - int(row[2]) / 5 * 100.0) < 1e-4,
                f"taxonomy pct {row}",
            )
        samples = table[1][4].split(";")
        _selftest_check(
            sorted(samples) == sorted(row["part_id"] for row in rows2[:2]),
            "taxonomy sample ids",
        )

        # Summary JSON artifacts.  Four rendered boxes contribute 6 PLANE
        # faces each; the refused part contributes none.
        stored = json.loads(summary_json.read_text(encoding="utf-8"))
        _selftest_check(stored["by_status"]["exact_ok"] == 2, "summary by_status")
        _selftest_check(
            stored["by_surface"] == {"PLANE": 24},
            f"summary by_surface {stored['by_surface']}",
        )
        _selftest_check(stored["by_provenance"] == {"fitted": 24}, "summary by_provenance")

        # Structural guard: heldout-v2 must be refused everywhere.
        for probe in ("heldout-v2", "heldout_v2"):
            try:
                _ensure_no_heldout_v2(probe)
            except GuardRefused:
                pass
            else:
                raise AssertionError(f"selftest: guard accepted {probe!r}")
        try:
            _ensure_split_allowed("heldout-v2")
        except GuardRefused:
            pass
        else:
            raise AssertionError("selftest: split guard accepted heldout-v2")
        _selftest_check(_ensure_split_allowed("dev") == "dev", "split map dev")
        _selftest_check(
            _ensure_split_allowed("heldout-v1") == "held-out", "split map heldout-v1"
        )

    print("selftest ok")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError(f"expected >= 0, got {value}")
    return value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Streaming exact-STEP corpus runner (cp-07b)."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("manifests/corpus-manifest.csv"),
        help="manifest CSV (default: manifests/corpus-manifest.csv)",
    )
    parser.add_argument(
        "--corpus-root",
        type=Path,
        default=Path("/home/alan/dev/catpart-corpus"),
        help="root the manifest local_path column resolves against",
    )
    parser.add_argument(
        "--split",
        default="dev",
        help="dev or heldout-v1 (heldout-v2 is structurally refused)",
    )
    parser.add_argument("--limit", type=_positive_int, default=None, help="max parts this run may consider")
    parser.add_argument("--offset", type=_positive_int, default=0, help="skip the first N selected parts")
    parser.add_argument(
        "--resume",
        action="store_true",
        help="append to --out-jsonl, skipping already-recorded part ids",
    )
    parser.add_argument("--out-jsonl", type=Path, default=None, help="streaming JSONL sink (required)")
    parser.add_argument("--taxonomy-csv", type=Path, default=None, help="taxonomy CSV artifact")
    parser.add_argument("--summary-json", type=Path, default=None, help="summary JSON artifact")
    parser.add_argument(
        "--occ-python",
        type=Path,
        default=DEFAULT_OCC_PYTHON,
        help="dedicated OCCT venv interpreter for the cp-00 worker",
    )
    parser.add_argument("--batch-size", type=_positive_int, default=25, help="parts per validator batch")
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="must be 1: the persistent OCCT worker is strictly sequential",
    )
    parser.add_argument(
        "--part-timeout-s",
        type=float,
        default=300.0,
        help="per-part emitter wall-clock cap in seconds (0 disables; default 300)",
    )
    parser.add_argument(
        "--validator-timeout-s",
        type=float,
        default=60.0,
        help="per-part OCCT validator worker timeout in seconds (default 60)",
    )
    parser.add_argument(
        "--emitter",
        default=None,
        help="MODULE:FUNC returning ExactStepExport or (export, vertices, triangles)",
    )
    parser.add_argument("--selftest", action="store_true", help="synthetic end-to-end pass, exit 0")
    return parser


def _config_from_args(args: argparse.Namespace) -> CorpusRunConfig:
    return CorpusRunConfig(
        manifest=args.manifest,
        corpus_root=args.corpus_root,
        split=args.split,
        limit=args.limit,
        offset=args.offset,
        resume=args.resume,
        out_jsonl=args.out_jsonl,
        taxonomy_csv=args.taxonomy_csv,
        summary_json=args.summary_json,
        occ_python=args.occ_python,
        batch_size=args.batch_size,
        workers=args.workers,
        part_timeout_s=args.part_timeout_s if args.part_timeout_s != 0 else None,
        validator_timeout_s=args.validator_timeout_s,
        emitter_spec=args.emitter,
    )


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.selftest:
            return _run_selftest()
        summary = run_corpus(_config_from_args(args))
    except (GuardRefused, UsageError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    exact_ok = summary["by_status"].get("exact_ok", 0)
    print(
        f"exact_step_corpus_run: {summary['parts_total']} parts, "
        f"exact_ok={exact_ok} ({summary['exact_ok_rate']:.4f})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
