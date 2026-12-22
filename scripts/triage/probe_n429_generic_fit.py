#!/usr/bin/env python3
"""Emitter arm that measures the two fits Rule 1 refuses (N-429, #855).

Until N-429 the exact exporter fitted a surface of revolution, and then a
generic B-spline, to a face group that no other analytic surface explains,
before it looked for a B-spline record of the file.  Rule 1 (ADR-0006) admits
neither, so a part with one such face cannot be exact.

``emit_with_both_fits`` is the exporter with the two fits back on, for
``exact_step_corpus_run.py --emitter``.  It appends one JSON line per part to
``$N429_STATS`` (a directory) with the calls, the hits and the seconds of each
fit.  The production emitter is the other arm.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import exact_step_emitter
from catpart.brep import surface_fit

FITS = {"revolution": "fit_revolution_group", "bspline": "fit_bspline_surface_group"}


def _write_stats(path: Path, stats: dict[str, Any]) -> None:
    out = os.environ.get("N429_STATS")
    if not out:
        return
    target = Path(out)
    target.mkdir(parents=True, exist_ok=True)
    with open(target / f"{os.getpid()}.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"path": str(path), **stats}) + "\n")


def emit_with_both_fits(path: Path, **kwargs: Any) -> Any:
    """The exporter before N-429, with the two fits counted and timed."""
    stats: dict[str, Any] = {
        f"{name}_{field}": 0 for name in FITS for field in ("calls", "hits", "seconds")
    }
    real = {name: getattr(surface_fit, function) for name, function in FITS.items()}
    refine = exact_step_emitter.refine_face_groups

    def counted(name: str) -> Any:
        def fit(*args: Any, **inner: Any) -> Any:
            stats[f"{name}_calls"] += 1
            started = time.perf_counter()
            try:
                surface = real[name](*args, **inner)
            finally:
                stats[f"{name}_seconds"] += time.perf_counter() - started
            stats[f"{name}_hits"] += surface is not None
            return surface

        return fit

    def refine_with_both(*args: Any, **inner: Any) -> Any:
        return refine(*args, **{**inner, "rule1_only": False})

    for name, function in FITS.items():
        setattr(surface_fit, function, counted(name))
    exact_step_emitter.refine_face_groups = refine_with_both
    try:
        return exact_step_emitter.emit_exact_step(path, **kwargs)
    finally:
        for name, function in FITS.items():
            setattr(surface_fit, function, real[name])
        exact_step_emitter.refine_face_groups = refine
        _write_stats(path, stats)
