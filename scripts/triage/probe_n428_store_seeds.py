#!/usr/bin/env python3
"""N-428: seed the dyn-127 near-miss face fits from decoded store circles.

dyn-127 measured that more Levenberg-Marquardt iterations do not close
the ``near-miss`` groups (``dyn-127-near-miss-lm-budget.csv``).  This
probe asks the other question the issue (#854) names: does a different
*seed*, the part's decoded store circles (``extract_store_curves``, the
N-448 index), close them?

Selection: the rows whose ``max_2000_80_mm`` lies in ``(1, 2]`` times the
metric gate of ``1e-3 mm`` (ADR-0006/0007).  The CSV's ``gate_mm`` cell is
the dyn-127 *instrumented* probe gate (``0.02 mm``, never an acceptance
gate), against which no row is above 0.22x, so the issue's "1x..2x
``gate_mm``" is read against the metric gate.

For every selected group the probe records, at one source HEAD:

* ``baseline_mm`` -- the same family fit with production seeds at the
  instrumented gate (the dyn-127 instrument, re-run here);
* ``store_exact_mm`` -- the smallest max residual of the group vertices
  against an exact cylinder/cone built from a coaxial pair of store
  circles (``infer_coaxial_pairs``), with no fitting at all;
* ``seeded_mm`` -- the family fit at the instrumented gate with the
  axes of the ``SEED_TOP`` best store pairs added as seeds and the store
  circles passed as circle records;
* ``best_mm`` and ``crosses_gate`` (``best_mm <= 1e-3``).

Only cylinders and cones have a store-circle seed; the other families
are recorded with ``seed_kind=none``.

Usage::

    probe_n428_store_seeds.py --corpus-root DIR --out-csv OUT.csv [--timeout-s 900]
"""

from __future__ import annotations

import argparse
import csv
import math
import multiprocessing as mp
import resource
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
for entry in (str(ROOT / "src"), str(TRIAGE)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

DATA = ROOT / "docs" / "evidence" / "data"
BUDGET_CSV = DATA / "dyn-127-near-miss-lm-budget.csv"
PARTS_CSV = DATA / "dyn-125-dev-parts.csv"

#: The metric's vertex gate (ADR-0006 Rule 3 / ADR-0007), unchanged.
METRIC_GATE_MM = 1e-3
#: Upper end of the issue's band, as a multiple of the metric gate.
BAND_FACTOR = 2.0
#: Store pairs whose axes seed the LM, best exact residual first.
SEED_TOP = 8
ADDRESS_SPACE_BYTES = 8 * 1024**3

COLUMNS = (
    "part_id",
    "face_id",
    "component_id",
    "family",
    "dyn127_max_mm",
    "group_found",
    "seed_kind",
    "store_circles",
    "store_pairs",
    "baseline_mm",
    "store_exact_mm",
    "seeded_mm",
    "best_mm",
    "crosses_gate",
)


def selected_rows() -> list[dict[str, str]]:
    rows = list(csv.DictReader(BUDGET_CSV.open(encoding="utf-8")))
    return [
        r
        for r in rows
        if METRIC_GATE_MM < float(r["max_2000_80_mm"]) <= BAND_FACTOR * METRIC_GATE_MM
    ]


def _fmt(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return ""
    return f"{value:.12g}"


def cylinder_residual(points, origin, axis, radius) -> float:
    worst = 0.0
    for p in points:
        d = (p[0] - origin[0], p[1] - origin[1], p[2] - origin[2])
        h = d[0] * axis[0] + d[1] * axis[1] + d[2] * axis[2]
        r = math.sqrt(max(0.0, d[0] * d[0] + d[1] * d[1] + d[2] * d[2] - h * h))
        worst = max(worst, abs(r - radius))
    return worst


def cone_residual(points, origin, axis, radius, semi_angle) -> float:
    tan_a = math.tan(semi_angle)
    cos_a = math.cos(semi_angle)
    worst = 0.0
    for p in points:
        d = (p[0] - origin[0], p[1] - origin[1], p[2] - origin[2])
        h = d[0] * axis[0] + d[1] * axis[1] + d[2] * axis[2]
        r = math.sqrt(max(0.0, d[0] * d[0] + d[1] * d[1] + d[2] * d[2] - h * h))
        worst = max(worst, abs((r - (radius + h * tan_a)) * cos_a))
    return worst


def best_mm(*values: float | None) -> float | None:
    finite = [v for v in values if v is not None and math.isfinite(v)]
    return min(finite) if finite else None


def _family_fit(sf, probe, family, points, group, axes, circles):
    """The dyn-127 instrument, with optional circle records for cylinders."""
    if family == "cylinder":
        with probe._PlaneGuardOpen(sf):
            return sf.fit_cylinder_group(
                points,
                group,
                neighbor_axes=axes,
                circles=circles,
                tol_mm=probe.PROBE_GATE_MM,
                expand_neighbor_crosses=False,
            )
    if family == "bspline":
        return probe._family_surface(sf, family, points, group, axes)
    with probe._PlaneGuardOpen(sf):
        return probe._family_surface(sf, family, points, group, axes)


def _probe_part(
    local_path: str, targets: list[tuple[int, int, str]]
) -> list[dict[str, Any]]:
    import mmap

    import exact_step_emitter as emitter
    import probe_dyn127_lm_budget as probe

    from catpart.brep import surface_fit as sf
    from catpart.brep.curve_index import extract_store_curves, infer_coaxial_pairs
    from catpart.geometry.export import export_mesh_with_faces

    with open(local_path, "rb") as handle:
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            _summary, vertices, triangles, groups = export_mesh_with_faces(data)
            store = extract_store_curves(data)
        finally:
            data.close()
    points, _flat, closed_groups, _closure = emitter._apply_shell_closure(
        vertices, triangles, groups, enabled=True, planar_caps=False
    )
    refined, fitted = sf.refine_face_groups(
        points, closed_groups, tol_mm=METRIC_GATE_MM
    )
    adjacency = sf._group_adjacency(list(refined))
    side = [fitted.get((group.face_id, group.component_id)) for group in refined]
    by_key = {
        (int(group.face_id), int(group.component_id)): index
        for index, group in enumerate(refined)
        if isinstance(group.face_id, int) and isinstance(group.component_id, int)
    }
    cyl_seeds, cone_seeds = infer_coaxial_pairs(store.circles, max_seeds=100_000)
    out: list[dict[str, Any]] = []
    for face_id, component_id, family in targets:
        row: dict[str, Any] = {
            "face_id": face_id,
            "component_id": component_id,
            "family": family,
            "store_circles": len(store.circles),
            "store_pairs": "",
            "group_found": False,
            "seed_kind": "none",
        }
        index = by_key.get((face_id, component_id))
        if index is None:
            out.append(row)
            continue
        row["group_found"] = True
        group = refined[index]
        axes = sf._neighbor_axes(adjacency.get(index, set()), side)
        tris, _refs = sf._group_triangles(points, group)
        group_points = sf._unique_points(tris)
        baseline = _family_fit(sf, probe, family, points, group, axes, ())
        row["baseline_mm"] = None if baseline is None else float(baseline.max_mm)
        scored: list[tuple[float, tuple[float, float, float]]] = []
        if family == "cylinder":
            row["seed_kind"] = "coaxial-cylinder-pair"
            for seed in cyl_seeds:
                scored.append(
                    (
                        cylinder_residual(
                            group_points, seed.origin, seed.axis, seed.radius
                        ),
                        seed.axis,
                    )
                )
        elif family == "cone":
            row["seed_kind"] = "coaxial-cone-pair"
            for seed in cone_seeds:
                scored.append(
                    (
                        cone_residual(
                            group_points,
                            seed.origin,
                            seed.axis,
                            seed.radius,
                            seed.semi_angle,
                        ),
                        seed.axis,
                    )
                )
        if row["seed_kind"] != "none":
            row["store_pairs"] = len(scored)
            scored.sort(key=lambda item: item[0])
            row["store_exact_mm"] = scored[0][0] if scored else None
            seed_axes = list(axes) + [axis for _res, axis in scored[:SEED_TOP]]
            circles = store.circles if family == "cylinder" else ()
            seeded = _family_fit(sf, probe, family, points, group, seed_axes, circles)
            row["seeded_mm"] = None if seeded is None else float(seeded.max_mm)
        out.append(row)
    return out


def _child(local_path: str, targets, conn) -> None:
    resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_SPACE_BYTES, ADDRESS_SPACE_BYTES))
    try:
        conn.send(("ok", _probe_part(local_path, targets)))
    except BaseException as exc:  # noqa: BLE001 - recorded as a probe error
        conn.send(("error", f"{type(exc).__name__}: {exc}"[:300]))
    finally:
        conn.close()


def _run(local_path: str, targets, timeout_s: float) -> tuple[str, Any]:
    ctx = mp.get_context("fork")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child, args=(local_path, targets, child))
    proc.start()
    child.close()
    result: tuple[str, Any] = ("timeout", None)
    if parent.poll(timeout_s):
        try:
            result = parent.recv()
        except EOFError:
            result = ("error", f"child exit {proc.exitcode}")
    if proc.is_alive():
        proc.kill()
    proc.join()
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--out-csv", type=Path, required=True)
    parser.add_argument("--timeout-s", type=float, default=900.0)
    args = parser.parse_args(argv)

    paths = {
        r["sha256"]: r["local_path"]
        for r in csv.DictReader(PARTS_CSV.open(encoding="utf-8"))
    }
    targets: dict[str, list[tuple[int, int, str]]] = {}
    dyn127: dict[tuple[str, int, int], str] = {}
    for r in selected_rows():
        key = (r["part_id"], int(r["face_id"]), int(r["component_id"]))
        targets.setdefault(r["part_id"], []).append((key[1], key[2], r["family"]))
        dyn127[key] = r["max_2000_80_mm"]

    args.out_csv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        for number, part_id in enumerate(sorted(targets), 1):
            started = time.monotonic()
            status, result = _run(
                str(args.corpus_root / paths[part_id]), targets[part_id], args.timeout_s
            )
            rows = (
                result
                if status == "ok"
                else [
                    {
                        "face_id": f,
                        "component_id": c,
                        "family": fam,
                        "group_found": None,
                    }
                    for f, c, fam in targets[part_id]
                ]
            )
            for row in rows:
                best = best_mm(row.get("store_exact_mm"), row.get("seeded_mm"))
                writer.writerow(
                    {
                        "part_id": part_id,
                        "face_id": row["face_id"],
                        "component_id": row["component_id"],
                        "family": row["family"],
                        "dyn127_max_mm": dyn127[
                            (part_id, row["face_id"], row["component_id"])
                        ],
                        "group_found": {True: "yes", False: "no"}.get(
                            row.get("group_found"), f"probe-{status}"
                        ),
                        "seed_kind": row.get("seed_kind", ""),
                        "store_circles": row.get("store_circles", ""),
                        "store_pairs": row.get("store_pairs", ""),
                        "baseline_mm": _fmt(row.get("baseline_mm")),
                        "store_exact_mm": _fmt(row.get("store_exact_mm")),
                        "seeded_mm": _fmt(row.get("seeded_mm")),
                        "best_mm": _fmt(best),
                        "crosses_gate": ""
                        if best is None
                        else ("yes" if best <= METRIC_GATE_MM else "no"),
                    }
                )
            handle.flush()
            print(
                f"[{number}/{len(targets)}] {part_id[:12]} {status} {len(rows)} groups "
                f"{time.monotonic() - started:.1f}s",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
