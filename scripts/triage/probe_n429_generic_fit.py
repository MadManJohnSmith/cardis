#!/usr/bin/env python3
"""Emitter arms that measure the generic B-spline fit (N-429, #855).

``refine_face_groups`` fits a generic B-spline to a face group that no
analytic surface explains, and does it before it looks for a B-spline record
of the file.  Rule 1 (ADR-0006) admits a B-spline surface only when it was
read from the bytes, so a part with one generic fit cannot be exact.

Two emitters for ``exact_step_corpus_run.py --emitter``:

* ``emit_counted``: the production emitter.  It appends one JSON line per
  part to ``$N429_STATS`` (a directory) with the calls, the hits and the
  seconds of ``fit_bspline_surface_group``.
* ``emit_no_generic``: the same emitter with the generic fit off.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import exact_step_emitter
from catpart.brep import surface_fit


def _write_stats(path: Path, stats: dict[str, Any]) -> None:
    out = os.environ.get("N429_STATS")
    if not out:
        return
    target = Path(out)
    target.mkdir(parents=True, exist_ok=True)
    with open(target / f"{os.getpid()}.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"path": str(path), **stats}) + "\n")


def emit_counted(path: Path, **kwargs: Any) -> Any:
    """The production emitter, with the generic fit counted and timed."""
    stats: dict[str, Any] = {"calls": 0, "hits": 0, "seconds": 0.0, "finished": False}
    original = surface_fit.fit_bspline_surface_group

    def counted(*args: Any, **inner: Any) -> Any:
        stats["calls"] += 1
        started = time.perf_counter()
        try:
            surface = original(*args, **inner)
        finally:
            stats["seconds"] += time.perf_counter() - started
        stats["hits"] += surface is not None
        return surface

    surface_fit.fit_bspline_surface_group = counted
    try:
        result = exact_step_emitter.emit_exact_step(path, **kwargs)
        stats["finished"] = True
        return result
    finally:
        surface_fit.fit_bspline_surface_group = original
        _write_stats(path, stats)


def emit_no_generic(path: Path, **kwargs: Any) -> Any:
    """The production emitter without the generic B-spline fit."""
    original = surface_fit.GENERIC_BSPLINE_FIT
    surface_fit.GENERIC_BSPLINE_FIT = False
    try:
        return exact_step_emitter.emit_exact_step(path, **kwargs)
    finally:
        surface_fit.GENERIC_BSPLINE_FIT = original
