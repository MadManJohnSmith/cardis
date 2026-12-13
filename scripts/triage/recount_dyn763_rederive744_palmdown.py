#!/usr/bin/env python3
"""dyn-763: independent recount of dyn-744 (91 checks) from the dyn-168 CSV.

The observed values are derived only by parsing
docs/evidence/data/dyn-168-palmdown-downstream.csv.  The single transcribed
input from dyn-744 is the `expected` column of its checks CSV, used solely
as the comparison target; its `observed` column is never read.
"""
import csv
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs/evidence/data/dyn-168-palmdown-downstream.csv"
TARGET = ROOT / "docs/evidence/data/dyn-744-dyn669-recount-checks.csv"
OUT = ROOT / "docs/evidence/data/dyn-763-dyn744-recount-checks.csv"


def kv(text):
    out = {}
    for tok in text.split():
        tok = tok.strip("()")
        if "=" in tok:
            key, val = tok.split("=", 1)
            out[key] = val
    return out


def bracket_ints(text):
    m = re.search(r"\[([^\]]*)\]", text)
    if not m or not m.group(1).strip():
        return []
    return [int(x) for x in m.group(1).split(",") if x.strip()]


def as_is(value, other):
    return value if value == other else f"UNMET:{value}!={other}"


def fmt(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, (list, tuple)):
        return repr(value)
    return str(value)


def derive(rows):
    idx = {(r["stage"], r["metric"]): r for r in rows}
    groups = [(int(s), int(c)) for s, c in re.findall(
        r"@(\d+):count=(\d+)", idx[("pool-decoder", "pool_groups")]["detail"])]
    starts = [g[0] for g in groups]
    counts = [g[1] for g in groups]
    walked = sum(counts)
    global_distinct = int(idx[("mixedwrite-absorption", "distinct_pool_vertices")]["value"])

    reps = []
    for i in range(3):
        row = idx[("mixedwrite-absorption", f"rep{i}")]
        v, d = kv(row["value"]), kv(row["detail"])
        reps.append({
            "group": int(re.search(r"group@(\d+)", row["detail"]).group(1)),
            "node": int(d["node"]),
            "region_end": int(d["region_end"]),
            "writes": int(d["write_count"]),
            "law": v["law"],
            "elem": int(v["elem"]),
            "pts": int(v["pts"]),
            "distinct": int(v["distinct"]),
            "missing": int(v["missing"]),
        })

    span = kv(idx[("locator", "stdcont_0_span")]["detail"])
    body_lo, body_hi = int(span["body_lo"]), int(span["body_hi"])
    body_bytes = body_hi - body_lo

    territories = []
    for i in range(3):
        det = idx[("shadow-waiver", f"rep{i}_refs")]["detail"]
        m = re.search(r"\[(\d+),\s*(\d+)\)", det)
        territories.append((int(m.group(1)), int(m.group(2))))
    terr_total = sum(b - a for a, b in territories)

    store = idx[("store-export", "error_class")]["detail"]
    composite = idx[("composite-decode", "error_class")]["detail"]
    nom = re.search(r"(\d+) of (\d+) pool vertices are absent", store)
    nom_pair = (int(nom.group(1)), int(nom.group(2)))
    reps_groups = re.search(r"(\d+) law-decoded reps for (\d+) pool groups", store)
    walk_fail = re.search(r"element (\d+).*?(\d+) left of the declared (\d+)", store)
    raw = re.search(r"12\*(\d+)\].*?selects (\d+) of the (\d+) candidate", store)
    multiplier = int(raw.group(1))

    vrow = idx[("mixedwrite-absorption", "rep0_missing_vertex")]
    vdetail = kv(vrow["detail"])
    walk_idx = bracket_ints(vrow["value"])
    offset = bracket_ints(vdetail["occ_offsets"])[0]
    tol = float(vdetail["tol_best_rel"])
    noise = float(vdetail["NOISE_REL"])

    node_rows = [r for r in rows if r["stage"] == "mixedwrite-absorption"
                 and r["metric"].startswith("node@")]
    node_offsets = [int(r["metric"].split("@", 1)[1]) for r in node_rows]

    refs, tris, aligns = [], [], []
    for i in range(3):
        refs.append(kv(idx[("shadow-waiver", f"rep{i}_refs")]["value"]))
        tris.append(kv(idx[("shadow-waiver", f"rep{i}_triangulation")]["value"]))
        arow = idx[("shadow-waiver", f"rep{i}_alignment")]
        aligns.append((kv(arow["detail"]), kv(arow["value"])["pts_eq_pool_minus_missing"]))

    def flag(text):
        return text == "True"

    out = {}
    out["R001"] = len(rows)
    out["R002"] = len(rows) == len(idx)
    out["R003"] = len({r["stage"] for r in rows})
    out["R004"] = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    out["R005"] = idx[("file", "sha256")]["value"]
    out["R006"] = int(idx[("pool-decoder", "pool_groups")]["value"])
    out["R007"] = len(groups)
    out["R008"] = counts
    out["R009"] = walked
    out["R010"] = as_is(walked, int(idx[("pool-decoder", "pool_vertices")]["value"]))
    out["R011"] = all(a < b for a, b in zip(starts, starts[1:]))
    out["R012"] = global_distinct
    flat_detail = idx[("mixedwrite-absorption", "distinct_pool_vertices")]["detail"]
    flat = int(re.search(r"flat pool vertices (\d+)", flat_detail).group(1))
    out["R013"] = as_is(flat, walked)
    out["R014"] = walked - global_distinct

    n = 15
    for i, rep in enumerate(reps):
        out[f"R{n:03d}"] = as_is(rep["group"], starts[i])
        n += 1
        out[f"R{n:03d}"] = as_is(rep["distinct"], counts[i])
        n += 1
        out[f"R{n:03d}"] = as_is(rep["distinct"] - rep["elem"], rep["missing"])
        n += 1
        out[f"R{n:03d}"] = as_is(rep["pts"], rep["elem"])
        n += 1
        out[f"R{n:03d}"] = rep["law"]
        n += 1
        out[f"R{n:03d}"] = rep["region_end"] - rep["node"] - 4 * rep["writes"]
        n += 1

    out["R033"] = [r["missing"] for r in reps]
    out["R034"] = [r["elem"] for r in reps]
    out["R035"] = sum(r["missing"] for r in reps)
    out["R036"] = sum(r["distinct"] for r in reps) - global_distinct
    nodes = [r["node"] for r in reps]
    out["R037"] = all(a < b for a, b in zip(nodes, nodes[1:]))
    out["R038"] = node_offsets
    out["R039"] = int(idx[("mixedwrite-absorption", "token_nodes")]["value"])
    out["R040"] = sum(1 for r in node_rows if r["value"] == "undecoded")

    out["R041"] = body_bytes
    out["R042"] = as_is(int(span["body_bytes"]), body_bytes)
    region_ends = [r["region_end"] for r in reps]
    out["R043"] = as_is([a for a, _ in territories], region_ends)
    ends_rule = [nodes[1], nodes[2], body_hi]
    out["R044"] = as_is(ends_rule, [b for _, b in territories])
    out["R045"] = all(body_lo <= s < body_hi for s in starts)
    out["R046"] = terr_total
    lhs47 = (body_hi - reps[0]["region_end"]) - terr_total
    rhs47 = sum(reps[i]["region_end"] - reps[i]["node"] for i in (1, 2))
    out["R047"] = as_is(lhs47, rhs47)

    out["R048"] = nom_pair
    m2 = re.search(r"(\d+) of (\d+) pool vertices are absent", composite)
    out["R049"] = (int(m2.group(1)), int(m2.group(2)))
    out["R050"] = store == composite
    agree = nom_pair[1] == global_distinct and nom_pair[0] == out["R035"]
    out["R051"] = nom_pair if agree else f"UNMET:{nom_pair}"
    out["R052"] = (int(reps_groups.group(1)), int(reps_groups.group(2)))
    out["R053"] = (idx[("store-export", "error_class")]["value"],
                   idx[("composite-decode", "error_class")]["value"])
    out["R054"] = idx[("store-export", "verdict")]["value"]
    out["R055"] = tuple(int(walk_fail.group(i)) for i in (1, 2, 3))
    out["R056"] = (multiplier, int(raw.group(2)), int(raw.group(3)))
    out["R057"] = as_is(multiplier, reps[0]["elem"])

    out["R058"] = walk_idx
    out["R059"] = all(i < counts[0] for i in walk_idx)
    out["R060"] = round(tol / noise, 2)
    out["R061"] = tol > noise
    out["R062"] = (int(vdetail["vrec_occurrences_in_body"]),
                   int(vdetail["vrec_occurrences_in_file"]))
    out["R063"] = int(vdetail["in_decoded_reps"])
    out["R064"] = bracket_ints(vdetail.get("in_other_pool_groups", "[]"))
    out["R065"] = body_lo <= offset < body_hi
    delta = offset - starts[0]
    out["R066"] = delta
    out["R067"] = delta % 15
    out["R068"] = as_is(delta // 15, walk_idx[0] + 1) if walk_idx else "UNMET:no-idx"

    vrec = int(idx[("pool-decoder", "vertex_records_in_body")]["value"])
    out["R069"] = vrec - walked

    n = 70
    for i in range(3):
        ref, tri, (align, align_flag) = refs[i], tris[i], aligns[i]
        elem = int(ref["elem"])
        out[f"R{n:03d}"] = as_is(int(ref["max_ref"]), elem - 1)
        n += 1
        out[f"R{n:03d}"] = as_is(int(ref["distinct_refs"]), elem)
        n += 1
        out[f"R{n:03d}"] = (int(align["walk"]), int(align["pts"]), int(align["missing"]))
        n += 1
        out[f"R{n:03d}"] = flag(align_flag)
        n += 1

    out["R082"] = [int(t["triangles"]) for t in tris]
    out["R083"] = sum(int(t["triangles"]) for t in tris)
    out["R084"] = [int(t["degenerate"]) for t in tris]
    out["R085"] = [flag(t["manifold"]) for t in tris]
    out["R086"] = [flag(t["closed"]) for t in tris]
    out["R087"] = [int(t["boundary_edges"]) for t in tris]

    out["R088"] = (int(idx[("mesh", "vertex_count")]["value"]),
                   int(idx[("mesh", "triangle_count")]["value"]))
    out["R089"] = (idx[("mesh", "l2_status")]["value"],
                   idx[("mesh", "l2_failed_check")]["value"])
    out["R090"] = idx[("full-export", "verdict")]["value"]
    census = kv(idx[("fallback", "surface_scan")]["value"])
    out["R091"] = all(int(v) == 0 for v in census.values())
    return out


def main():
    with SOURCE.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    derived = derive(rows)
    with TARGET.open(newline="", encoding="utf-8") as fh:
        targets = list(csv.DictReader(fh))
    results = []
    for t in targets:
        observed = fmt(derived[t["check_id"]])
        results.append({
            "check_id": t["check_id"],
            "category": t["category"],
            "description": t["description"],
            "expected": t["expected"],
            "observed": observed,
            "result": "MATCH" if observed == t["expected"] else "MISMATCH",
        })
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=[
            "check_id", "category", "description", "expected", "observed", "result"])
        writer.writeheader()
        writer.writerows(results)
    matches = sum(1 for r in results if r["result"] == "MATCH")
    print(f"{matches}/{len(results)} checks MATCH")
    return 0 if matches == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
