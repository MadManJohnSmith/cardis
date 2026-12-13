"""dyn-757: independent recount of dyn-744's PalmDown 91-check verdict.

The asserted column is transcribed from dyn-744's checks CSV as the
comparison target only. Every observed value is re-derived here by
parsing the committed dyn-168 PalmDown downstream CSV with a parser
written for this recount; dyn-744's script is neither read nor reused.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "evidence" / "data" / "dyn-168-palmdown-downstream.csv"
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-757-dyn744-recount-checks.csv"

TABLE: list[tuple[str, str, str, str]] = [
    ("R001", "source", "data rows", "42"),
    ("R002", "source", "keys unique (rows == keys)", "True"),
    ("R003", "source", "stages present", "11"),
    ("R004", "source", "source CSV sha256", "3c9534512110e134e2bfcbb778ac78984a05771b85e002b7d70fc56e89bb7183"),
    ("R005", "source", "corpus file sha256 cell", "bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0"),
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
    ("R038", "rep", "token node offsets", "[213136390, 213136540, 213136690]"),
    ("R039", "rep", "token_nodes value", "6"),
    ("R040", "rep", "token node rows all undecoded", "3"),
    ("R041", "span", "body_bytes = body_hi - body_lo", "24685851"),
    ("R042", "span", "body_bytes value", "24685851"),
    ("R043", "span", "territory starts equal rep region_end", "[213911908, 230209445, 234100969]"),
    ("R044", "span", "territory ends (rep0, rep1 at next node; rep2 at body_hi)", "[230035517, 233927005, 237822102]"),
    ("R045", "span", "pool starts inside body", "True"),
    ("R046", "span", "territories total", "23562302"),
    ("R047", "span", "(body_hi - rep0 region_end) - territories = rep1+rep2 region sizes", "347892"),
    ("R048", "raise", "store-export N of M", "(1, 93518)"),
    ("R049", "raise", "composite-decode N of M", "(1, 93518)"),
    ("R050", "raise", "store/composite raise texts identical", "True"),
    ("R051", "raise", "N of M agree with global distinct and missing", "(1, 93518)"),
    ("R052", "raise", "reps decoded / pool groups in text", "(3, 3)"),
    ("R053", "raise", "error_class values", "('undecoded-variant', 'undecoded-variant')"),
    ("R054", "raise", "store-export verdict", "raised"),
    ("R055", "raise", "table walk fails at element/words-left/declared", "(109, 4, 194)"),
    ("R056", "raise", "raw-array law multiplier / selected / candidates", "(64538, 0, 9)"),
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
    ("R068", "vertex", "(offset - start) / 15 equals walk index + 1", "64405"),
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
    return dict(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([^\s;,\)]+)", text))


def bracket_ints(text: str) -> list[int]:
    match = re.search(r"\[([^\]]*)\]", text)
    if match is None:
        raise ValueError(f"no bracket list in {text!r}")
    body = match.group(1).strip()
    return [int(part) for part in body.split(",")] if body else []


def as_bool(token: str) -> bool:
    return token == "True"


def checked(value: object, ok: bool) -> object:
    return value if ok else f"UNMET:{value}"


def derive(rows: list[dict[str, str]]) -> dict[str, str]:
    by_key = {(row["stage"], row["metric"]): row for row in rows}

    def val(stage: str, metric: str) -> str:
        return by_key[(stage, metric)]["value"]

    def det(stage: str, metric: str) -> str:
        return by_key[(stage, metric)]["detail"]

    pool_detail = det("pool-decoder", "pool_groups")
    groups = [(int(a), int(b)) for a, b in re.findall(r"@(\d+):count=(\d+)", pool_detail)]
    starts = [g[0] for g in groups]
    counts = [g[1] for g in groups]
    walked = sum(counts)
    global_distinct = int(val("mixedwrite-absorption", "distinct_pool_vertices"))
    flat_match = re.search(r"flat pool vertices (\d+)", det("mixedwrite-absorption", "distinct_pool_vertices"))
    flat_value = int(flat_match.group(1)) if flat_match else -1

    reps = []
    for i in range(3):
        rep_value = tokens(val("mixedwrite-absorption", f"rep{i}"))
        rep_detail = tokens(det("mixedwrite-absorption", f"rep{i}"))
        group_match = re.search(r"group@(\d+)", det("mixedwrite-absorption", f"rep{i}"))
        reps.append(
            {
                "law": rep_value["law"],
                "elem": int(rep_value["elem"]),
                "pts": int(rep_value["pts"]),
                "distinct": int(rep_value["distinct"]),
                "missing": int(rep_value["missing"]),
                "group": int(group_match.group(1)) if group_match else -1,
                "node": int(rep_detail["node"]),
                "region_end": int(rep_detail["region_end"]),
                "writes": int(rep_detail["write_count"]),
            }
        )

    token_rows = [row for row in rows if row["metric"].startswith("node@")]
    token_offsets = [int(row["metric"].split("@", 1)[1]) for row in token_rows]

    span = tokens(det("locator", "stdcont_0_span"))
    body_lo = int(span["body_lo"])
    body_hi = int(span["body_hi"])
    body_bytes = body_hi - body_lo

    territories = []
    for i in range(3):
        terr = re.search(r"territory=\[(\d+),\s*(\d+)\)", det("shadow-waiver", f"rep{i}_refs"))
        if terr is None:
            raise ValueError(f"no territory for rep{i}")
        territories.append((int(terr.group(1)), int(terr.group(2))))
    terr_starts = [t[0] for t in territories]
    terr_ends = [t[1] for t in territories]
    terr_total = sum(end - start for start, end in territories)
    region_sizes_12 = sum(reps[i]["region_end"] - reps[i]["node"] for i in (1, 2))
    lhs47 = (body_hi - reps[0]["region_end"]) - terr_total

    store_detail = det("store-export", "error_class")
    comp_detail = det("composite-decode", "error_class")

    def nm_of(detail_text: str) -> tuple[int, int]:
        m = re.search(r"(\d+) of (\d+) pool vertices", detail_text)
        if m is None:
            raise ValueError("no N of M in raise text")
        return int(m.group(1)), int(m.group(2))

    store_nm = nm_of(store_detail)
    comp_nm = nm_of(comp_detail)
    reps_match = re.search(r"(\d+) law-decoded reps for (\d+) pool groups", store_detail)
    reps_pair = (int(reps_match.group(1)), int(reps_match.group(2))) if reps_match else (-1, -1)
    table_match = re.search(r"element (\d+) \(shape 0 needs 3 f32 words, (\d+) left of the declared (\d+)\)", store_detail)
    table_pair = tuple(int(table_match.group(i)) for i in (1, 2, 3)) if table_match else (-1, -1, -1)
    mult_match = re.search(r"12\*(\d+)\].*?selects (\d+) of the (\d+) candidate", store_detail)
    mult_pair = tuple(int(mult_match.group(i)) for i in (1, 2, 3)) if mult_match else (-1, -1, -1)

    miss_value = val("mixedwrite-absorption", "rep0_missing_vertex")
    miss_detail = det("mixedwrite-absorption", "rep0_missing_vertex")
    miss_tokens = tokens(miss_detail)
    walk_indices = bracket_ints(miss_value)
    tol_best = float(miss_tokens["tol_best_rel"])
    noise_rel = float(miss_tokens["NOISE_REL"])
    occ_match = re.search(r"occ_offsets=\[(\d+)\]", miss_detail)
    occ_offset = int(occ_match.group(1)) if occ_match else -1
    offset_delta = occ_offset - starts[0]
    quotient = offset_delta // 15 if offset_delta >= 0 else -1

    shadow = []
    for i in range(3):
        refs = tokens(val("shadow-waiver", f"rep{i}_refs"))
        align_detail = tokens(det("shadow-waiver", f"rep{i}_alignment"))
        align_flag = tokens(val("shadow-waiver", f"rep{i}_alignment"))["pts_eq_pool_minus_missing"]
        tri = tokens(val("shadow-waiver", f"rep{i}_triangulation"))
        shadow.append(
            {
                "max_ref": int(refs["max_ref"]),
                "refs_elem": int(refs["elem"]),
                "distinct_refs": int(refs["distinct_refs"]),
                "walk": int(align_detail["walk"]),
                "pts": int(align_detail["pts"]),
                "missing": int(align_detail["missing"]),
                "flag": align_flag,
                "triangles": int(tri["triangles"]),
                "degenerate": int(tri["degenerate"]),
                "manifold": as_bool(tri["manifold"]),
                "closed": as_bool(tri["closed"]),
                "boundary": int(tri["boundary_edges"]),
            }
        )

    observed: dict[str, str] = {}
    observed["R001"] = str(len(rows))
    observed["R002"] = str(len(rows) == len(by_key))
    observed["R003"] = str(len({row["stage"] for row in rows}))
    observed["R004"] = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    observed["R005"] = val("file", "sha256")
    observed["R006"] = val("pool-decoder", "pool_groups")
    observed["R007"] = str(len(groups))
    observed["R008"] = str(counts)
    observed["R009"] = str(walked)
    observed["R010"] = str(checked(walked, walked == int(val("pool-decoder", "pool_vertices"))))
    observed["R011"] = str(all(b > a for a, b in zip(starts, starts[1:], strict=False)))
    observed["R012"] = str(global_distinct)
    observed["R013"] = str(checked(walked, flat_value == walked))
    observed["R014"] = str(walked - global_distinct)

    for i, rep in enumerate(reps):
        base = 15 + 6 * i
        observed[f"R{base:03d}"] = str(checked(rep["group"], rep["group"] == starts[i]))
        observed[f"R{base + 1:03d}"] = str(checked(rep["distinct"], rep["distinct"] == counts[i]))
        diff = rep["distinct"] - rep["elem"]
        observed[f"R{base + 2:03d}"] = str(checked(diff, diff == rep["missing"]))
        observed[f"R{base + 3:03d}"] = str(checked(rep["pts"], rep["pts"] == rep["elem"]))
        observed[f"R{base + 4:03d}"] = rep["law"]
        observed[f"R{base + 5:03d}"] = str(rep["region_end"] - rep["node"] - 4 * rep["writes"])

    missing_list = [rep["missing"] for rep in reps]
    elem_list = [rep["elem"] for rep in reps]
    nodes = [rep["node"] for rep in reps]
    observed["R033"] = str(missing_list)
    observed["R034"] = str(elem_list)
    observed["R035"] = str(sum(missing_list))
    observed["R036"] = str(sum(rep["distinct"] for rep in reps) - global_distinct)
    observed["R037"] = str(all(b > a for a, b in zip(nodes, nodes[1:], strict=False)))
    observed["R038"] = str(token_offsets)
    observed["R039"] = val("mixedwrite-absorption", "token_nodes")
    observed["R040"] = str(sum(1 for row in token_rows if row["value"] == "undecoded"))

    observed["R041"] = str(body_bytes)
    observed["R042"] = str(checked(body_bytes, int(span["body_bytes"]) == body_bytes))
    region_ends = [rep["region_end"] for rep in reps]
    observed["R043"] = str(checked(terr_starts, terr_starts == region_ends))
    ends_ok = terr_ends[0] == reps[1]["node"] and terr_ends[1] == reps[2]["node"] and terr_ends[2] == body_hi
    observed["R044"] = str(checked(terr_ends, ends_ok))
    observed["R045"] = str(all(body_lo <= s < body_hi for s in starts))
    observed["R046"] = str(terr_total)
    observed["R047"] = str(checked(lhs47, lhs47 == region_sizes_12))

    observed["R048"] = str(store_nm)
    observed["R049"] = str(comp_nm)
    observed["R050"] = str(store_detail == comp_detail)
    total_missing = sum(missing_list)
    observed["R051"] = str(checked(store_nm, store_nm == (total_missing, global_distinct)))
    observed["R052"] = str(reps_pair)
    observed["R053"] = str((val("store-export", "error_class"), val("composite-decode", "error_class")))
    observed["R054"] = val("store-export", "verdict")
    observed["R055"] = str(table_pair)
    observed["R056"] = str(mult_pair)
    observed["R057"] = str(checked(mult_pair[0], mult_pair[0] == reps[0]["elem"]))

    observed["R058"] = str(walk_indices)
    observed["R059"] = str(all(idx < counts[0] for idx in walk_indices))
    observed["R060"] = f"{tol_best / noise_rel:.2f}"
    observed["R061"] = str(tol_best > noise_rel)
    observed["R062"] = str((int(miss_tokens["vrec_occurrences_in_body"]), int(miss_tokens["vrec_occurrences_in_file"])))
    observed["R063"] = miss_tokens["in_decoded_reps"]
    observed["R064"] = str(bracket_ints(miss_detail.split("in_other_pool_groups=", 1)[1]))
    observed["R065"] = str(body_lo <= occ_offset < body_hi)
    observed["R066"] = str(offset_delta)
    observed["R067"] = str(offset_delta % 15)
    observed["R068"] = str(checked(quotient, bool(walk_indices) and quotient == walk_indices[0] + 1))
    observed["R069"] = str(int(val("pool-decoder", "vertex_records_in_body")) - walked)

    for i, entry in enumerate(shadow):
        base = 70 + 4 * i
        observed[f"R{base:03d}"] = str(checked(entry["max_ref"], entry["max_ref"] == entry["refs_elem"] - 1))
        observed[f"R{base + 1:03d}"] = str(checked(entry["distinct_refs"], entry["distinct_refs"] == entry["refs_elem"]))
        observed[f"R{base + 2:03d}"] = str((entry["walk"], entry["pts"], entry["missing"]))
        observed[f"R{base + 3:03d}"] = entry["flag"]

    observed["R082"] = str([entry["triangles"] for entry in shadow])
    observed["R083"] = str(sum(entry["triangles"] for entry in shadow))
    observed["R084"] = str([entry["degenerate"] for entry in shadow])
    observed["R085"] = str([entry["manifold"] for entry in shadow])
    observed["R086"] = str([entry["closed"] for entry in shadow])
    observed["R087"] = str([entry["boundary"] for entry in shadow])
    observed["R088"] = str((int(val("mesh", "vertex_count")), int(val("mesh", "triangle_count"))))
    observed["R089"] = str((val("mesh", "l2_status"), val("mesh", "l2_failed_check")))
    observed["R090"] = val("full-export", "verdict")
    fallback_tokens = tokens(val("fallback", "surface_scan"))
    observed["R091"] = str(all(value == "0" for value in fallback_tokens.values()))
    return observed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    with SOURCE.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    observed = derive(rows)
    matched = 0
    out_rows = []
    for check_id, category, description, expected in TABLE:
        obs = observed[check_id]
        result = "MATCH" if obs == expected else "MISMATCH"
        matched += result == "MATCH"
        out_rows.append(
            {
                "check_id": check_id,
                "category": category,
                "description": description,
                "expected": expected,
                "observed": obs,
                "result": result,
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["check_id", "category", "description", "expected", "observed", "result"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(out_rows)
    print(f"{matched}/91 checks MATCH")
    return 0 if matched == 91 else 1


if __name__ == "__main__":
    sys.exit(main())
