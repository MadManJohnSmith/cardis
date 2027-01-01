#!/usr/bin/env python3
"""dyn-961: why the one Dev ``edge-spline-exceeded`` part of dyn-939 is refused.

Runs the emitter on part ``40d765c7896d`` and records, for each of its four
attempts, the faces by provenance and size and the refusal.  A fifth row gives
the attempt the third one with face 77 moved onto the decoded surface that its
vertices are nearest to (an experiment, not a change of the emitter).  Two more
rows give the two nearest stored or decoded surfaces to face 77.  The last
row gives face 77 the nearest decoded B-spline (also an experiment; the matcher
asks at least four points and this face has three) and runs the OCCT metric.

    python scripts/triage/build_dyn961_edge_spline_close.py --part <M2.5_Nut.CATPart> --occ-python <python with OCP>
    python scripts/triage/build_dyn961_edge_spline_close.py --check
"""

from __future__ import annotations

import argparse
import collections
import csv
import dataclasses
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))
OUT = ROOT / "docs/evidence/data/dyn-961-edge-spline.csv"
COLUMNS = ("kind", "label", "faces", "decoded", "fitted_le5", "fitted_gt5", "refusal", "distance_mm", "face", "neighbour_face", "vertex", "surfaces_searched", "detail")
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-961-edge-spline-close.md"


def _row(**values: object) -> dict[str, str]:
    return {name: str(values.get(name, "")) for name in COLUMNS}


def _vertices(group) -> set[int]:
    return {v for triangle in group.triangles for v in triangle}


def _move_face_77(X, verts, groups, fitted):
    """Give face 77's triangle to the neighbour face 35 and its surface."""
    groups, fitted = list(groups), dict(fitted)
    lone = next((g for g in groups if g.face_id == 77), None)
    if lone is None:
        return tuple(groups), fitted
    for index, other in enumerate(groups):
        surface = fitted.get((other.face_id, other.component_id))
        if other.face_id != 35 or surface is None or surface.provenance != "decoded":
            continue
        if max(X._surface_distance(X._point(verts[v]), surface) for v in _vertices(lone)) <= 1e-3:
            groups[index] = dataclasses.replace(other, triangles=tuple(other.triangles) + tuple(lone.triangles))
            fitted.pop((lone.face_id, lone.component_id))
            return tuple(g for g in groups if g is not lone), fitted
    return tuple(groups), fitted


def measure(part: Path, occ_python: str) -> list[dict[str, str]]:
    import exact_step_emitter as emitter

    from catpart.brep import exact_solid as X
    from catpart.brep.surface_fit import _bspline_params

    real_refine, real_emit = emitter.refine_with_stored_surfaces, emitter._emit_from_groups
    rows: list[dict[str, str]] = []
    last: dict = {}
    move = {"on": False, "own": False}
    lone_surface: list = []
    exports: list = []

    def refine(verts, groups, stored, fn, **kwargs):
        refined, fitted, count = real_refine(verts, groups, stored, fn, **kwargs)
        if move["on"] and kwargs.get("patches_first"):
            refined, fitted = _move_face_77(X, verts, refined, fitted)
        if move["own"] and kwargs.get("patches_first"):
            fitted = dict(fitted)
            for group in refined:
                if group.face_id == 77:
                    key = (group.face_id, group.component_id)
                    fitted[key] = dataclasses.replace(lone_surface[0], same_sense=fitted[key].same_sense)
        last.update(verts=verts, groups=groups, stored=stored, kwargs=kwargs, refined=refined, fitted=fitted)
        return refined, fitted, count

    def emit(**options):
        export, triangles = real_emit(**options)
        exports.append((export, triangles))
        sizes: collections.Counter = collections.Counter()
        for group in last["refined"]:
            surface = last["fitted"].get((group.face_id, group.component_id))
            kind = surface.provenance if surface else "none"
            sizes[kind, len(_vertices(group)) <= 5] += 1
        rows.append(_row(
            kind="attempt",
            label=("moved-face-77" if move["on"] else "emitter")
            + (" patches-first" if options.get("patches_first") else "")
            + (" stored" if options.get("stored_surfaces") is not None else " ladder"),
            faces=len(last["refined"]),
            decoded=sizes["decoded", True] + sizes["decoded", False],
            fitted_le5=sizes["fitted", True],
            fitted_gt5=sizes["fitted", False],
            refusal=export.refusal or "",
            detail="; ".join(export.metadata.get("annotations", [])),
        ))
        return export, triangles

    emitter.refine_with_stored_surfaces, emitter._emit_from_groups = refine, emit
    try:
        emitter.emit_exact_step(part)
        lone = [g for g in last["groups"] if g.face_id == 77]
        points = sorted(set().union(*(_vertices(g) for g in lone)))
        distances = []
        for record in [*(last["stored"] or ()), *last["kwargs"]["decoded_surfaces"]]:
            entity = getattr(record, "entity", "B_SPLINE_SURFACE_WITH_KNOTS")
            params = getattr(record, "params", None) or _bspline_params(record)
            surface = X.FaceSurface(entity, params, same_sense=True, provenance="decoded", rms_mm=0, max_mm=0)
            distance = max(X._surface_distance(X._point(last["verts"][v]), surface) for v in points)
            distances.append((distance, entity, len(distances), surface))
        distances.sort(key=lambda item: (item[0], item[2]))
        move["on"] = True
        before = len(rows)
        emitter.emit_exact_step(part)
        moved = [r for r in rows[before:] if "patches-first" in r["label"]]
        rows[before:] = moved[:1]
        nearest = next(d for d in distances if d[1] == "B_SPLINE_SURFACE_WITH_KNOTS")
        lone_surface.append(dataclasses.replace(nearest[3], max_mm=nearest[0], rms_mm=nearest[0]))
        move.update(on=False, own=True)
        before = len(rows)
        emitter.emit_exact_step(part)
        del rows[before:]
        export, triangles = exports[-1]
        last_triangles = [tuple(t) for t in triangles]
        result = emitter._validate_export(export, last["verts"], last_triangles, occ_python)
    finally:
        emitter.refine_with_stored_surfaces, emitter._emit_from_groups = real_refine, real_emit
    rows.append(_row(
        kind="validated", label="face 77 on its nearest decoded B-spline", faces=result.get("n_faces", ""),
        refusal="rule3" if result.get("rule3_ok") is False else (result.get("refusal") or ""),
        detail=(f"rule1_ok={result.get('rule1_ok')} rule2_ok={result.get('rule2_ok')} rule3_ok={result.get('rule3_ok')} "
                f"volume_mm3={result.get('volume_mm3'):.6g} mesh_volume_mm3={result.get('mesh_volume_mm3'):.6g} "
                f"rel_volume_err={result.get('rel_volume_err'):.4g} volume_tol_rel={result.get('volume_tol_rel'):g}"),
    ))
    for row in rows:
        if row["label"].startswith("moved-face-77"):
            row.update(face="77", neighbour_face="35", vertex=row["detail"].split("vertex ")[1].split(":")[0])
        elif row["kind"] == "validated":
            row.update(face="77")
    for rank, (distance, entity, _, _) in enumerate(distances[:2], 1):
        rows.append(_row(kind="surface", label=f"nearest {rank} to face 77 of {len(distances)}: {entity}",
                         distance_mm=f"{distance:.6g}", face="77", surfaces_searched=len(distances)))
    return rows


def check() -> int:
    with OUT.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    note = NOTE.read_text(encoding="utf-8")
    attempts = [r for r in rows if r["kind"] == "attempt"]
    surfaces = [r for r in rows if r["kind"] == "surface"]
    problems = []
    if len(attempts) != 5 or len(surfaces) != 2:
        problems.append("expected 5 attempts and 2 surfaces")
    for r in attempts:
        cells = f"| {r['faces']} | {r['decoded']} | {r['fitted_le5']} | {r['fitted_gt5']} | `{r['refusal']}` |"
        if cells not in note:
            problems.append(f"note lacks {cells}")
    for r in surfaces:
        if r["distance_mm"] not in note:
            problems.append(f"note lacks {r['distance_mm']}")
    for r in rows:
        if r["kind"] == "validated" and r["detail"].split("rel_volume_err=")[1].split()[0] not in note:
            problems.append("note lacks the volume error")
    for problem in problems:
        print("dyn-961:", problem)
    if not problems:
        print("dyn-961: ok")
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", type=Path)
    parser.add_argument("--occ-python", default=sys.executable)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check()
    if not args.part:
        parser.error("--part or --check")
    rows = measure(args.part, args.occ_python)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
