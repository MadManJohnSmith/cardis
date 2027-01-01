"""Timing for the scaling guards, steady on a loaded machine (#1644).

Best of several alternating samples, garbage collector off, CPU time of this
thread: collector passes grow with the whole test process, and wall time
inflates a long sample more than a short one when other processes preempt it.
Windows keeps wall time: its thread clock ticks every 16 ms.
"""

from __future__ import annotations

import gc
import sys
import time
from collections.abc import Callable
from typing import Any

_CLOCK = time.perf_counter if sys.platform == "win32" else time.thread_time


def best_seconds(
    *calls: Callable[[], Any], repeats: int = 5
) -> tuple[list[float], list[Any]]:
    """Best time and last result of each call, sampled in turn."""
    best = [float("inf")] * len(calls)
    results: list[Any] = [None] * len(calls)
    collecting = gc.isenabled()
    try:
        for _ in range(repeats):
            for index, call in enumerate(calls):
                gc.collect()
                gc.disable()
                start = _CLOCK()
                results[index] = call()
                best[index] = min(best[index], _CLOCK() - start)
                gc.enable()
    finally:
        if collecting:
            gc.enable()
        else:
            gc.disable()
    return best, results
