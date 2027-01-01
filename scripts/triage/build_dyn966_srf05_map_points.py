#!/usr/bin/env python3
"""dyn-966 (SRF-05): the 18 torus map points that fail the residual law.

dyn-856 and dyn-962 count 18 points where a torus form's own parameters, mapped
through the decoded torus, miss the independently located point by more than
the ADR-0007 law.  This script takes those points apart in the torus frame.
``src/`` is not changed and no limit moves.

    --run --corpus-root DIR   measure the two parts that hold them
    --check                   corpus-free: claims follow from the CSV
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
POINTS = DATA / "dyn-966-srf05-map-points.csv"
SOURCE = DATA / "dyn-962-srf05-records.csv"
COLUMNS = (
    "sha256", "torus_id", "edge_id", "form_id", "end", "truth", "major", "minor",
    "tube_quarter_turns", "quarter_gap", "map_residual", "limit", "surface_distance",
    "radial_excess", "axial_gap", "azimuth_gap_mm", "line_offset_gap", "along_line",
)


def measure(corpus_root):
    sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_dyn856_srf05_torus_0xcc_dev as base
    import n251_torus_0xcc as n251
    from catpart.geometry import e5_planar as decoder
    from catpart.stream_pieces import in_one_piece

    wanted = {
        (row["sha256"], int(row["torus_id"]))
        for row in _read(SOURCE)
        if row["map_points"] != row["map_points_exact"]
    }
    parts = {row["sha256"]: row for row in base.dev_parts()}
    out = []
    for sha in sorted({sha for sha, _ in wanted}):
        raw = (Path(corpus_root) / parts[sha]["local_path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != sha:
            raise SystemExit(f"{sha[:12]}: not the manifest file")
        records = decoder._record_index(in_one_piece(raw))
        ctx = n251.FileContext(decoder, records)
        for edge_id, (record_class, _payload) in records.items():
            if record_class != decoder.EDGE_USE:
                continue
            edge, forms = base._edge_forms(ctx, edge_id)
            if edge is None:
                continue
            _curve, v0, v1, start_id, end_id = edge
            start, stop = ctx.values(start_id), ctx.values(end_id)
            for form_id in forms:
                record = records.get(form_id)
                surface_id = ctx.form_surface(form_id)
                if record is None or record[0] != decoder.PCURVE or surface_id not in records:
                    continue
                torus_id = surface_id if records[surface_id][0] == base.TORUS else ctx.torus_id(surface_id)
                if (sha, torus_id) not in wanted or form_id not in start or form_id not in stop:
                    continue
                basis = decoder._torus_basis(records[torus_id][1])
                coeffs = decoder._pcurve96_coeffs(record[1])
                truth, source = base._independent_truth(
                    ctx, forms, form_id, start, stop, v0, v1, start_id, end_id, torus_id
                )
                if basis is None or coeffs is None or truth is None:
                    continue
                for end, values in enumerate((start, stop)):
                    row = _point(decoder, n251, basis, coeffs, values[form_id][0], truth[end])
                    if row:
                        out.append(dict(
                            row, sha256=sha, torus_id=torus_id, edge_id=edge_id,
                            form_id=form_id, end=end, truth=source,
                        ))
    out.sort(key=lambda r: (r["sha256"], r["torus_id"], r["edge_id"], r["form_id"], r["end"]))
    with POINTS.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(out)


def _point(decoder, n251, basis, coeffs, t, truth):
    """One failing point in the torus frame, or None when it passes."""
    u, v = coeffs[0] + coeffs[2] * t, coeffs[1] + coeffs[3] * t
    mapped = decoder._torus_point(basis, u, v)
    residual, limit = math.dist(mapped, truth), n251.residual_limit(truth)
    if residual <= limit:
        return None
    origin, u_axis, v_axis, w_axis, major, minor = basis
    d = [truth[i] - origin[i] for i in range(3)]
    a, b, w = (sum(d[i] * axis[i] for i in range(3)) for axis in (u_axis, v_axis, w_axis))
    radius = math.hypot(a, b)
    quarters = v / minor / (math.pi / 2)
    # The tangent line of the ring that the point lies on: one frame
    # coordinate equals +-R, the other is the distance along that line.
    along, across = sorted((abs(a), abs(b)))
    values = {
        "major": major, "minor": minor, "tube_quarter_turns": round(quarters),
        "quarter_gap": abs(quarters - round(quarters)),
        "map_residual": residual, "limit": limit,
        "surface_distance": base_distance(basis, truth),
        "radial_excess": radius - major, "axial_gap": abs(w) - minor,
        "azimuth_gap_mm": math.remainder(u / major - math.atan2(b, a), math.tau) * major,
        "line_offset_gap": across - major, "along_line": along,
    }
    return {k: v if isinstance(v, int) else f"{v:.6g}" for k, v in values.items()}


def base_distance(basis, point):
    import build_dyn856_srf05_torus_0xcc_dev as base

    return base.torus_surface_distance(basis, point)


def _read(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def totals():
    rows = _read(POINTS)

    def count(test):
        return sum(bool(test({k: _number(v) for k, v in row.items()})) for row in rows)

    return {
        "points": len(rows),
        "parts": len({r["sha256"] for r in rows}),
        "truth_sibling": sum(r["truth"] == "sibling" for r in rows),
        "truth_vertex": sum(r["truth"] == "vertex" for r in rows),
        "on_quarter_turn": count(lambda r: r["tube_quarter_turns"] in (1, 3) and r["quarter_gap"] < 1e-9),
        "residual_is_in_tube_tangent_plane": count(
            lambda r: abs(math.hypot(r["radial_excess"], r["azimuth_gap_mm"]) - r["map_residual"]) < 1e-9
        ),
        "surface_distance_is_second_order": count(
            lambda r: abs(r["radial_excess"] ** 2 / (2 * r["minor"]) - r["surface_distance"]) < 1e-11
        ),
        "outward": count(lambda r: r["radial_excess"] > 0),
        "inward": count(lambda r: r["radial_excess"] < 0),
        "in_tangent_plane": count(lambda r: abs(r["axial_gap"]) < 1e-9),
        "on_tangent_line": count(lambda r: abs(r["line_offset_gap"]) < 1e-9),
        "excess_is_line_sag": count(
            lambda r: abs(r["along_line"] ** 2 / (2 * r["major"]) - r["radial_excess"]) < 1e-9
        ),
        "surface_within_law": count(lambda r: r["surface_distance"] <= r["limit"]),
        "map_within_1um": count(lambda r: r["map_residual"] < 1e-3),
    }


def _number(text):
    try:
        return float(text)
    except ValueError:
        return text


def check():
    note = next((ROOT / "docs" / "evidence").glob("*dyn-966-*.md")).read_text(encoding="utf-8")
    bad = [f"| {key} | {value} |" for key, value in totals().items() if f"| {key} | {value} |" not in note]
    for row in bad:
        print("missing in note:", row)
    print("dyn-966:", "FAIL" if bad else "ok")
    return 1 if bad else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--corpus-root")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.run:
        measure(args.corpus_root)
        for key, value in totals().items():
            print(f"| {key} | {value} |")
        return 0
    return check()


if __name__ == "__main__":
    sys.exit(main())
