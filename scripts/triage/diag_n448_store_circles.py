#!/usr/bin/env python3
"""List every ``edge-spline-exceeded`` edge of one part (N-448, issue #864).

The exact emitter refuses a part at its first failing edge.  To see all
of them, this probe wraps ``exact_solid._build_edge_curve``: a failing
edge is recorded (surface pair, chain size, refusal detail, the best
decoded store circle and whether a decoded store line matches) and
replaced by a placeholder chord so the edge loop keeps going.  The
placeholder STEP is never validated or written; only the JSON line is.

``--arm before`` calls the edge builder without store circles (the
historical ladder); ``--arm after`` passes the part's store circles, so
an edge the N-448 fallback closes is not listed.

Dev parts only (ADR-0005).  One JSON line per part is appended to
``--out``.
"""

from __future__ import annotations

import argparse
import json
import math
import mmap
import signal
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts" / "triage")]

from catpart.brep import curve_index  # noqa: E402
from catpart.brep import exact_solid  # noqa: E402

import exact_step_emitter  # noqa: E402


def _line_deviation(points, start, end) -> float:
    direction = exact_solid._unit(exact_solid._sub(end, start))
    if direction is None:
        return 0.0
    worst = 0.0
    for point in points:
        offset = exact_solid._sub(point, start)
        along = exact_solid._dot(offset, direction)
        worst = max(worst, math.sqrt(max(0.0, exact_solid._dot(offset, offset) - along * along)))
    return worst


def probe(path: Path, arm: str, timeout_s: int) -> dict:
    records: list[dict] = []
    index: dict[str, curve_index.StoreCurveIndex] = {}
    original = exact_solid._build_edge_curve

    def wrapped(surface_a, surface_b, chain, v_start, v_end, store=()):
        try:
            return original(
                surface_a, surface_b, chain, v_start, v_end,
                store if arm == "after" else (),
            )
        except exact_solid.ExactSolidError as error:
            if error.refusal != "edge-spline-exceeded":
                raise
            points = [tuple(float(c) for c in p) for p in chain]
            closed = math.dist(v_start, v_end) <= 1e-9
            store_index = index.get("index")
            best_circle = None
            store_line = None
            if store_index is not None:
                for circle in store_index.circles:
                    deviation = max(
                        abs(math.dist(p, circle.center) - circle.radius) for p in points
                    )
                    if best_circle is None or deviation < best_circle[0]:
                        best_circle = [deviation, circle.radius]
                if not closed:
                    store_line = (
                        curve_index.match_line_for_edge(store_index.lines, v_start, v_end)
                        is not None
                    )
            records.append(
                {
                    "a": surface_a.entity,
                    "b": surface_b.entity,
                    "n": len(points),
                    "closed": closed,
                    "chord": math.dist(v_start, v_end),
                    "detail": error.detail[:120],
                    "line_dev": None if closed else _line_deviation(points, v_start, v_end),
                    "store_line": store_line,
                    "best_circle": best_circle,
                }
            )
            direction = exact_solid._unit(exact_solid._sub(v_end, v_start)) or (1.0, 0.0, 0.0)
            return exact_solid.EdgeCurveGeometry(
                kind="LINE", start=v_start, end=v_end, closed=False, direction=direction
            )

    def alarm(*_args):
        raise TimeoutError(f"part exceeded {timeout_s} s")

    result: dict = {"part": str(path), "arm": arm}
    exact_solid._build_edge_curve = wrapped
    signal.signal(signal.SIGALRM, alarm)
    signal.alarm(timeout_s)
    try:
        with open(path, "rb") as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                index["index"] = curve_index.extract_store_curves(data)
            finally:
                data.close()
        result["n_lines"] = len(index["index"].lines)
        result["n_circles"] = len(index["index"].circles)
        export, _vertices, _triangles = exact_step_emitter.emit_exact_step(
            path, use_store_circles=(arm == "after")
        )
        result["refusal"] = export.refusal
    except BaseException as error:  # noqa: BLE001 - recorded, never fatal
        result["error"] = f"{type(error).__name__}: {error}"[:300]
    finally:
        signal.alarm(0)
        exact_solid._build_edge_curve = original
    result["edges"] = records
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("part", type=Path)
    parser.add_argument("--arm", choices=("before", "after"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout-s", type=int, default=600)
    args = parser.parse_args(argv)
    row = probe(args.part, args.arm, args.timeout_s)
    with args.out.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
