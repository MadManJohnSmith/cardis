"""Independent recount (dyn-792) of dyn-757's 91 PalmDown checks.

Reads only the committed dyn-168 downstream CSV. The expected column
of dyn-757's checks CSV is the sole transcribed input (embedded
below as the comparison target); no dyn-757 script was read or
reused and no observed value is copied.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "evidence" / "data" / "dyn-168-palmdown-downstream.csv"
DEFAULT_OUT = (
    ROOT / "docs" / "evidence" / "data" / "dyn-792-dyn757-recount-checks.csv"
)

CHECKS: list[tuple[str, str, str, str]] = [
    ("R001", "source", "data rows", "42"),
    ("R002", "source", "keys unique (rows == keys)", "True"),
    ("R003", "source", "stages present", "11"),
    (
        "R004",
        "source",
        "source CSV sha256",
        "3c9534512110e134e2bfcbb778ac78984a05771b85e002b7d70fc56e89bb7183",
    ),
    (
        "R005",
        "source",
        "corpus file sha256 cell",
        "bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0",
    ),
    ("R006", "pool", "declared pool_groups value", "3"),
    ("R007", "pool", "parsed group count", "3"),
    ("R008", "pool", "group counts", "[64539, 14490, 14493]"),
    ("R009", "pool", "walked vertices (sum of counts)", "93522"),
    ("R010", "pool", "walked equals pool_vertices cell", "93522"),
    ("R011", "pool", "group starts strictly ascending", "True"),
    ("R012", "pool", "global distinct", "93518"),
    ("R013", "pool", "flat (with duplicates) equals walked", "93522"),
    ("R014", "pool", "walked - distinct (duplicate slots)", "4"),
    ("R015", "rep", "rep0 group start equals pool group 0", "219163446"),
    ("R016", "rep", "rep0 distinct equals group count", "64539"),
    ("R017", "rep", "rep0 distinct - elem equals missing", "1"),
    ("R018", "rep", "rep0 pts equals elem", "64538"),
    ("R019", "rep", "rep0 law", "flat"),
    ("R020", "rep", "rep0 region_end - node - 4*writes", "48"),
    ("R021", "rep", "rep1 group start equals pool group 1", "231423721"),
    ("R022", "rep", "rep1 distinct equals group count", "14490"),
    ("R023", "rep", "rep1 distinct - elem equals missing", "0"),
    ("R024", "rep", "rep1 pts equals elem", "14490"),
    ("R025", "rep", "rep1 law", "flat"),
    ("R026", "rep", "rep1 region_end - node - 4*writes", "48"),
    ("R027", "rep", "rep2 group start equals pool group 2", "235316307"),
    ("R028", "rep", "rep2 distinct equals group count", "14493"),
    ("R029", "rep", "rep2 distinct - elem equals missing", "0"),
    ("R030", "rep", "rep2 pts equals elem", "14493"),
    ("R031", "rep", "rep2 law", "flat"),
    ("R032", "rep", "rep2 region_end - node - 4*writes", "48"),
    ("R033", "rep", "missing per rep", "[1, 0, 0]"),
    ("R034", "rep", "elem per rep", "[64538, 14490, 14493]"),
    ("R035", "rep", "total missing", "1"),
    ("R036", "rep", "sum of per-rep distinct - global distinct", "4"),
    ("R037", "rep", "nodes strictly ascending", "True"),
    (
        "R038",
        "rep",
        "token node offsets",
        "[213136390, 213136540, 213136690]",
    ),
    ("R039", "rep", "token_nodes value", "6"),
    ("R040", "rep", "token node rows all undecoded", "3"),
    ("R041", "span", "body_bytes = body_hi - body_lo", "24685851"),
    ("R042", "span", "body_bytes value", "24685851"),
    (
        "R043",
        "span",
        "territory starts equal rep region_end",
        "[213911908, 230209445, 234100969]",
    ),
    (
        "R044",
        "span",
        "territory ends (rep0, rep1 at next node; rep2 at body_hi)",
        "[230035517, 233927005, 237822102]",
    ),
    ("R045", "span", "pool starts inside body", "True"),
    ("R046", "span", "territories total", "23562302"),
    (
        "R047",
        "span",
        "(body_hi - rep0 region_end) - territories = rep1+rep2 region sizes",
        "347892",
    ),
    ("R048", "raise", "store-export N of M", "(1, 93518)"),
    ("R049", "raise", "composite-decode N of M", "(1, 93518)"),
    ("R050", "raise", "store/composite raise texts identical", "True"),
    (
        "R051",
        "raise",
        "N of M agree with global distinct and missing",
        "(1, 93518)",
    ),
    ("R052", "raise", "reps decoded / pool groups in text", "(3, 3)"),
    (
        "R053",
        "raise",
        "error_class values",
        "('undecoded-variant', 'undecoded-variant')",
    ),
    ("R054", "raise", "store-export verdict", "raised"),
    (
        "R055",
        "raise",
        "table walk fails at element/words-left/declared",
        "(109, 4, 194)",
    ),
    (
        "R056",
        "raise",
        "raw-array law multiplier / selected / candidates",
        "(64538, 0, 9)",
    ),
    ("R057", "raise", "multiplier equals rep0 elem", "64538"),
    ("R058", "vertex", "missing walk indices", "[64404]"),
    ("R059", "vertex", "index below rep0 group count", "True"),
    ("R060", "vertex", "tolerance multiple of NOISE_REL (2 dp)", "2.15"),
    ("R061", "vertex", "tolerance above NOISE_REL", "True"),
    ("R062", "vertex", "occurrences in body / file", "(1, 1)"),
    ("R063", "vertex", "hits in decoded reps", "0"),
    ("R064", "vertex", "hits in other pool groups", "[]"),
    ("R065", "vertex", "record offset inside body", "True"),
    ("R066", "vertex", "record offset - group0 start", "966075"),
    ("R067", "vertex", "(offset - start) mod 15", "0"),
    (
        "R068",
        "vertex",
        "(offset - start) / 15 equals walk index + 1",
        "64405",
    ),
    ("R069", "vertex", "vertex records in body - walked", "8"),
    ("R070", "shadow", "rep0 max_ref = elem - 1", "64537"),
    ("R071", "shadow", "rep0 distinct_refs = elem", "64538"),
    ("R072", "shadow", "rep0 alignment walk/pts/missing", "(64539, 64538, 1)"),
    ("R073", "shadow", "rep0 pts == walk - missing flag", "False"),
    ("R074", "shadow", "rep1 max_ref = elem - 1", "14489"),
    ("R075", "shadow", "rep1 distinct_refs = elem", "14490"),
    ("R076", "shadow", "rep1 alignment walk/pts/missing", "(14490, 14490, 0)"),
    ("R077", "shadow", "rep1 pts == walk - missing flag", "False"),
    ("R078", "shadow", "rep2 max_ref = elem - 1", "14492"),
    ("R079", "shadow", "rep2 distinct_refs = elem", "14493"),
    ("R080", "shadow", "rep2 alignment walk/pts/missing", "(14493, 14493, 0)"),
    ("R081", "shadow", "rep2 pts == walk - missing flag", "False"),
    ("R082", "shadow", "triangles per rep", "[129208, 28992, 28997]"),
    ("R083", "shadow", "triangles total", "187197"),
    ("R084", "shadow", "degenerate per rep", "[1, 0, 0]"),
    ("R085", "shadow", "manifold per rep", "[False, True, True]"),
    ("R086", "shadow", "closed per rep", "[False, True, False]"),
    ("R087", "shadow", "boundary edges per rep", "[0, 0, 3]"),
    ("R088", "tail", "mesh vertex / triangle counts", "(0, 0)"),
    ("R089", "tail", "l2 status / failed check", "('fail', 'empty-mesh')"),
    ("R090", "tail", "full-export verdict", "exported"),
    ("R091", "tail", "fallback census numeric fields all zero", "True"),
]


def tokens(text: str) -> dict[str, str]:
    return dict(re.findall(r"(\w+)=([^\s;]+)", text))


def bracket(text: str) -> list[str]:
    match = re.search(r"\[([^\]]*?)[\]\)]", text)
    if match is None:
        raise ValueError(f"no bracket list in {text!r}")
    inner = match.group(1).strip()
    if not inner:
        return []
    return [part.strip() for part in inner.split(",") if part.strip()]


def guarded(value: object, ok: bool) -> str:
    return str(value) if ok else f"UNMET:{value}"


def derive(rows: list[dict[str, str]]) -> dict[str, str]:
    by: dict[tuple[str, str], dict[str, str]] = {}
    for row in rows:
        by[(row["stage"], row["metric"])] = row

    def cell(stage: str, metric: str) -> dict[str, str]:
        return by[(stage, metric)]

    out: dict[str, str] = {}
    out["R001"] = str(len(rows))
    keys = [(r["stage"], r["metric"]) for r in rows]
    out["R002"] = str(len(keys) == len(set(keys)))
    out["R003"] = str(len({r["stage"] for r in rows}))
    out["R004"] = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    out["R005"] = cell("file", "sha256")["value"]

    groups_text = cell("pool-decoder", "pool_groups")["detail"]
    starts = [int(s) for s in re.findall(r"@(\d+):count=", groups_text)]
    counts = [int(c) for c in re.findall(r"@\d+:count=(\d+)", groups_text)]
    out["R006"] = cell("pool-decoder", "pool_groups")["value"]
    out["R007"] = str(len(counts))
    out["R008"] = str(counts)
    walked = sum(counts)
    out["R009"] = str(walked)
    pool_cell = int(cell("pool-decoder", "pool_vertices")["value"])
    out["R010"] = guarded(walked, walked == pool_cell)
    out["R011"] = str(all(b > a for a, b in zip(starts, starts[1:], strict=False)))
    distinct_global = int(cell("mixedwrite-absorption", "distinct_pool_vertices")["value"])
    out["R012"] = str(distinct_global)
    flat_match = re.search(
        r"flat pool vertices (\d+)",
        cell("mixedwrite-absorption", "distinct_pool_vertices")["detail"],
    )
    flat = int(flat_match.group(1)) if flat_match else -1
    out["R013"] = guarded(flat, flat == walked)
    out["R014"] = str(walked - distinct_global)

    reps: list[dict[str, object]] = []
    for i in range(3):
        row = cell("mixedwrite-absorption", f"rep{i}")
        vt = tokens(row["value"])
        dt = tokens(row["detail"])
        gmatch = re.search(r"group@(\d+)", row["detail"])
        reps.append(
            {
                "law": vt["law"],
                "elem": int(vt["elem"]),
                "pts": int(vt["pts"]),
                "distinct": int(vt["distinct"]),
                "missing": int(vt["missing"]),
                "group": int(gmatch.group(1)) if gmatch else -1,
                "node": int(dt["node"]),
                "region_end": int(dt["region_end"]),
                "writes": int(dt["write_count"]),
            }
        )

    base = 15
    for i in range(3):
        rep = reps[i]
        rid = base + i * 6
        out[f"R{rid:03d}"] = guarded(rep["group"], rep["group"] == starts[i])
        out[f"R{rid + 1:03d}"] = guarded(rep["distinct"], rep["distinct"] == counts[i])
        gap = rep["distinct"] - rep["elem"]  # type: ignore[operator]
        out[f"R{rid + 2:03d}"] = guarded(gap, gap == rep["missing"])
        out[f"R{rid + 3:03d}"] = guarded(rep["pts"], rep["pts"] == rep["elem"])
        out[f"R{rid + 4:03d}"] = str(rep["law"])
        span48 = rep["region_end"] - rep["node"] - 4 * rep["writes"]  # type: ignore[operator]
        out[f"R{rid + 5:03d}"] = str(span48)

    out["R033"] = str([r["missing"] for r in reps])
    out["R034"] = str([r["elem"] for r in reps])
    total_missing = sum(r["missing"] for r in reps)  # type: ignore[arg-type]
    out["R035"] = str(total_missing)
    sum_distinct = sum(r["distinct"] for r in reps)  # type: ignore[arg-type]
    out["R036"] = str(sum_distinct - distinct_global)
    nodes = [r["node"] for r in reps]
    out["R037"] = str(all(b > a for a, b in zip(nodes, nodes[1:], strict=False)))

    token_rows = [
        r for r in rows if r["metric"].startswith("node@")
    ]
    offsets = [int(r["metric"].split("@", 1)[1]) for r in token_rows]
    out["R038"] = guarded(offsets, len(offsets) == 3)
    out["R039"] = cell("mixedwrite-absorption", "token_nodes")["value"]
    out["R040"] = str(sum(1 for r in token_rows if r["value"] == "undecoded"))

    span_tok = tokens(cell("locator", "stdcont_0_span")["detail"])
    body_lo = int(span_tok["body_lo"])
    body_hi = int(span_tok["body_hi"])
    body_bytes_tok = int(span_tok["body_bytes"])
    body_diff = body_hi - body_lo
    out["R041"] = guarded(body_diff, body_diff == body_bytes_tok)
    out["R042"] = str(body_bytes_tok)

    territories: list[tuple[int, int]] = []
    for i in range(3):
        refs_detail = cell("shadow-waiver", f"rep{i}_refs")["detail"]
        pair = [int(x) for x in bracket(refs_detail)]
        territories.append((pair[0], pair[1]))
    terr_starts = [t[0] for t in territories]
    terr_ends = [t[1] for t in territories]
    region_ends = [r["region_end"] for r in reps]
    out["R043"] = guarded(terr_starts, terr_starts == region_ends)
    ends_ok = (
        terr_ends[0] == reps[1]["node"]
        and terr_ends[1] == reps[2]["node"]
        and terr_ends[2] == body_hi
    )
    out["R044"] = guarded(terr_ends, ends_ok)
    out["R045"] = str(all(body_lo <= s < body_hi for s in starts))
    terr_total = sum(b - a for a, b in territories)
    out["R046"] = str(terr_total)
    lhs47 = (body_hi - region_ends[0]) - terr_total
    region_sizes = sum(reps[i]["region_end"] - reps[i]["node"] for i in (1, 2))  # type: ignore[operator]
    out["R047"] = guarded(lhs47, lhs47 == region_sizes)

    store_detail = cell("store-export", "error_class")["detail"]
    comp_detail = cell("composite-decode", "error_class")["detail"]

    def n_of_m(text: str) -> tuple[int, int] | None:
        m = re.search(r"(\d+) of (\d+) pool vertices are absent", text)
        return (int(m.group(1)), int(m.group(2))) if m else None

    store_nm = n_of_m(store_detail)
    comp_nm = n_of_m(comp_detail)
    out["R048"] = str(store_nm)
    out["R049"] = str(comp_nm)
    out["R050"] = str(store_detail == comp_detail)
    agree_ok = store_nm == (total_missing, distinct_global)
    out["R051"] = guarded(store_nm, agree_ok)
    reps_match = re.search(
        r"\((\d+) law-decoded reps for (\d+) pool groups", store_detail
    )
    reps_tuple = (
        (int(reps_match.group(1)), int(reps_match.group(2))) if reps_match else None
    )
    out["R052"] = str(reps_tuple)
    out["R053"] = str(
        (
            cell("store-export", "error_class")["value"],
            cell("composite-decode", "error_class")["value"],
        )
    )
    out["R054"] = cell("store-export", "verdict")["value"]
    tmatch = re.search(
        r"at element (\d+).*?needs 3 f32 words, (\d+) left of the declared (\d+)",
        store_detail,
    )
    table_tuple = (
        (int(tmatch.group(1)), int(tmatch.group(2)), int(tmatch.group(3)))
        if tmatch
        else None
    )
    out["R055"] = str(table_tuple)
    rmatch = re.search(
        r"payload\[start \+ 12\*(\d+)\].*?selects (\d+) of the (\d+) candidate starts",
        store_detail,
    )
    raw_tuple = (
        (int(rmatch.group(1)), int(rmatch.group(2)), int(rmatch.group(3)))
        if rmatch
        else None
    )
    out["R056"] = str(raw_tuple)
    mult_ok = raw_tuple is not None and raw_tuple[0] == reps[0]["elem"]
    out["R057"] = guarded(raw_tuple[0] if raw_tuple else None, mult_ok)

    missing_row = cell("mixedwrite-absorption", "rep0_missing_vertex")
    walk_indices = [int(x) for x in bracket(missing_row["value"])]
    out["R058"] = str(walk_indices)
    out["R059"] = str(all(idx < counts[0] for idx in walk_indices))
    vdetail = missing_row["detail"]
    vtok = tokens(vdetail)
    tol_match = re.search(r"\(NOISE_REL=([0-9.eE+-]+)\)", vdetail)
    tol = Decimal(vtok["tol_best_rel"])
    noise = Decimal(tol_match.group(1)) if tol_match else Decimal(0)
    multiple = (tol / noise).quantize(Decimal("0.01")) if noise else Decimal(0)
    out["R060"] = format(multiple, "f")
    out["R061"] = str(tol > noise)
    out["R062"] = str(
        (int(vtok["vrec_occurrences_in_body"]), int(vtok["vrec_occurrences_in_file"]))
    )
    out["R063"] = vtok["in_decoded_reps"]
    out["R064"] = str(bracket(vdetail.split("in_other_pool_groups=", 1)[1]))
    occ = [int(x) for x in bracket(vtok["occ_offsets"])]
    occ0 = occ[0] if occ else -1
    out["R065"] = str(body_lo <= occ0 < body_hi)
    delta = occ0 - starts[0]
    out["R066"] = str(delta)
    out["R067"] = str(delta % 15)
    quotient = delta // 15
    walk_ok = bool(walk_indices) and quotient == walk_indices[0] + 1
    out["R068"] = guarded(quotient, walk_ok)
    vrec_body = int(cell("pool-decoder", "vertex_records_in_body")["value"])
    out["R069"] = str(vrec_body - walked)

    for i in range(3):
        rid = 70 + i * 4
        refs = tokens(cell("shadow-waiver", f"rep{i}_refs")["value"])
        align_row = cell("shadow-waiver", f"rep{i}_alignment")
        align_tok = tokens(align_row["detail"])
        out[f"R{rid:03d}"] = guarded(
            int(refs["max_ref"]), int(refs["max_ref"]) == int(refs["elem"]) - 1
        )
        out[f"R{rid + 1:03d}"] = guarded(
            int(refs["distinct_refs"]),
            int(refs["distinct_refs"]) == int(refs["elem"]),
        )
        align_tuple = (
            int(align_tok["walk"]),
            int(align_tok["pts"]),
            int(align_tok["missing"]),
        )
        align_ok = (
            align_tuple[0] == reps[i]["distinct"]
            and align_tuple[1] == reps[i]["pts"]
            and align_tuple[2] == reps[i]["missing"]
        )
        out[f"R{rid + 2:03d}"] = guarded(align_tuple, align_ok)
        out[f"R{rid + 3:03d}"] = tokens(align_row["value"])[
            "pts_eq_pool_minus_missing"
        ]

    tri_rows = [
        tokens(cell("shadow-waiver", f"rep{i}_triangulation")["value"])
        for i in range(3)
    ]
    tri_counts = [int(t["triangles"]) for t in tri_rows]
    out["R082"] = str(tri_counts)
    out["R083"] = str(sum(tri_counts))
    out["R084"] = str([int(t["degenerate"]) for t in tri_rows])
    out["R085"] = str([t["manifold"] == "True" for t in tri_rows])
    out["R086"] = str([t["closed"] == "True" for t in tri_rows])
    out["R087"] = str([int(t["boundary_edges"]) for t in tri_rows])

    out["R088"] = str(
        (
            int(cell("mesh", "vertex_count")["value"]),
            int(cell("mesh", "triangle_count")["value"]),
        )
    )
    out["R089"] = str(
        (cell("mesh", "l2_status")["value"], cell("mesh", "l2_failed_check")["value"])
    )
    out["R090"] = cell("full-export", "verdict")["value"]
    fallback_tok = tokens(cell("fallback", "surface_scan")["value"])
    out["R091"] = str(all(int(v) == 0 for v in fallback_tok.values()))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    with SOURCE.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    observed = derive(rows)
    results: list[dict[str, str]] = []
    for check_id, category, description, expected in CHECKS:
        got = observed.get(check_id, "MISSING")
        results.append(
            {
                "check_id": check_id,
                "category": category,
                "description": description,
                "expected": expected,
                "observed": got,
                "result": "MATCH" if got == expected else "MISMATCH",
            }
        )
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "check_id",
                "category",
                "description",
                "expected",
                "observed",
                "result",
            ],
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(results)
    matches = sum(1 for r in results if r["result"] == "MATCH")
    print(f"{matches}/{len(results)} checks MATCH")
    return 0 if matches == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
