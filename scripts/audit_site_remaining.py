#!/usr/bin/env python3
"""dyn-175: second-pass numeric audit of the public site (read-only).

dyn-160 audited ``site/exact-step.html`` and the L1/L2/L3 headline of
``site/index.html`` and marked the remaining figures OUTSIDE_REQUESTED_EVIDENCE.
This script recomputes those remaining figures from committed artifacts only
(fitness reports/history, evidence CSVs, committed site assets, the manifest) and
cross-checks prose figures against the committed evidence notes. It edits no
file under ``site/``; it only writes ``docs/evidence/data/dyn-175-checks.csv``.

Held-out v2 artifacts are never opened.

Statuses
    PASS              independent recount from a committed machine-readable artifact
    PASS_DOC          figure found verbatim in a committed evidence note (file:line)
    FAIL              site figure disagrees with the recount / the source (Hallazgo)
    UNSUBSTANTIATED   no committed artifact states or reproduces the figure
    NOT_DERIVABLE     needs data that is not committed (external snapshot)
    SKIPPED_HELD_OUT_V2  deliberately not audited

Exit code 1 when any check is FAIL.
"""

from __future__ import annotations

import collections
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-175-checks.csv"
LATEST = "20261212T020324Z-9a461f"

CHECKS: list[dict] = []


def rel(p: Path) -> str:
    return str(p.relative_to(ROOT))


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def line_of(path: Path, needle: str) -> int | None:
    if not path.exists():
        return None
    for i, line in enumerate(read(path).splitlines(), 1):
        if needle in line:
            return i
    return None


def site_loc(name: str, needle: str) -> str:
    n = line_of(SITE / name, needle)
    return f"site/{name}:{n}" if n else f"site/{name}:?"


def doc_loc(relpath: str, needle: str) -> str | None:
    p = ROOT / relpath
    n = line_of(p, needle)
    return f"{relpath}:{n}" if n else None


def add(cid, area, loc, claim, site_value, recount, source, status, note=""):
    CHECKS.append(
        dict(check_id=cid, area=area, site_file_line=loc, claim=claim,
             site_value=str(site_value), recomputed_or_source_value=str(recount),
             source=source, status=status, note=note)
    )


def eq(cid, area, loc, claim, site_value, recount, source, note=""):
    add(cid, area, loc, claim, site_value, recount, source,
        "PASS" if str(site_value) == str(recount) else "FAIL", note)


def doc(cid, area, loc, claim, site_value, relpath, needle, note="", missing="UNSUBSTANTIATED"):
    where = doc_loc(relpath, needle)
    if where:
        add(cid, area, loc, claim, site_value, f"found: {needle}", where, "PASS_DOC", note)
    else:
        add(cid, area, loc, claim, site_value, f"not found: {needle}", relpath, missing, note)


def pct(n, d, nd=2):
    return f"{100 * n / d:.{nd}f}"


def load_report(run_id: str) -> dict:
    return json.loads(read(ROOT / "fitness" / "reports" / f"{run_id}.json"))


def l2_pop(report: dict, split="dev"):
    return [f for f in report["files"] if f["split"] == split and f.get("l2")]


def bucket(version):
    m = re.match(r"V5R(\d+)SP", version or "")
    if not m:
        return "nomarker"
    n = int(m.group(1))
    if 19 <= n <= 21:
        return "R19-R21"
    if 15 <= n <= 18:
        return "R15-R18"
    if n in (23, 24):
        return "R23-R24"
    return "R25+"


def version_table(report: dict) -> dict:
    t: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for f in l2_pop(report):
        k = bucket(f["detected_version"])
        t[k]["parts"] += 1
        if f["l2"]["status"] == "pass":
            t[k]["pass"] += 1
            t[k][f["l2"]["quality"]["status"]] += 1
        else:
            t[k]["nomesh"] += 1
    return t


def cells(tr: str) -> list[str]:
    return [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]


def table_rows(html: str, table_id: str) -> list[list[str]]:
    m = re.search(rf'<table[^>]*id="{table_id}".*?</table>', html, re.S)
    return [cells(r) for r in re.findall(r"<tr.*?</tr>", m.group(0), re.S)][1:]


def num(s: str) -> int:
    return int(re.search(r"[\d,]+", s).group(0).replace(",", ""))


# --------------------------------------------------------------------------- #
# index.html: L2 quality table, versions, declined/dup-pin, notes
# --------------------------------------------------------------------------- #

def audit_index() -> None:
    html = read(SITE / "index.html")
    rep = load_report(LATEST)
    pop = l2_pop(rep)
    total = len(pop)
    assert total == 1381

    # --- quality classes (recount from per-file quality blocks) -----------------
    cls = collections.Counter()
    for f in pop:
        l2 = f["l2"]
        if l2["status"] != "pass":
            cls["fail"] += 1
            continue
        q = l2["quality"]
        declined = q["declined_total"] > 0
        dup = q["dup_pin_loops"] > 0
        cls[("declined+dup" if declined and dup else "declined" if declined
             else "dup" if dup else "clean")] += 1
    rows = table_rows(html, "l2-quality")
    order = ["clean", "declined", "dup", "declined+dup", "fail"]
    for key, row in zip(order, rows):
        n = num(row[1])
        loc = site_loc("index.html", row[0][:25])
        src = f"fitness/reports/{LATEST}.json files[].l2.quality (dev, l2 population)"
        eq(f"IDX-Q-{key}", "index:l2-quality", loc, f"{row[0]} parts", n, cls[key], src)
        eq(f"IDX-Q-{key}-share", "index:l2-quality", loc, f"{row[0]} share", row[2].rstrip('%'),
           pct(cls[key], total, 1), src)
    eq("IDX-Q-sum", "index:l2-quality", site_loc("index.html", 'id="l2-quality"'),
       "classes sum to Dev population", sum(num(r[1]) for r in rows), total, src)
    eq("IDX-Q-run", "index:l2-quality", site_loc("index.html", "Dev, 1,381 parts, accepted run"),
       "accepted run named by the table", re.search(r"accepted run <code>([^<]+)", html).group(1),
       rep["run_id"], f"fitness/history.jsonl latest accepted row == {LATEST}")

    pas = [f for f in pop if f["l2"]["status"] == "pass"]
    dec = sum(f["l2"]["quality"]["declined_total"] > 0 for f in pas)
    dup = sum(f["l2"]["quality"]["dup_pin_loops"] > 0 for f in pas)
    m = re.search(r"Overlapping counts: (\d+) passing parts declined geometry and (\d+) depend", html)
    eq("IDX-DECLINED-85", "index:l2-quality", site_loc("index.html", "Overlapping counts"),
       "passing parts that declined geometry (overlapping count)", m.group(1), dec,
       f"fitness/reports/{LATEST}.json quality.declined_total>0")
    eq("IDX-DUPPIN-740", "index:l2-quality", site_loc("index.html", "Overlapping counts"),
       "passing parts that depend on dup-pin", m.group(2), dup,
       f"fitness/reports/{LATEST}.json quality.dup_pin_loops>0")

    # --- by-version table: per-cell recount + which run it really is ------------
    vt_rows = table_rows(html, "l2-versions")
    keys = ["R19-R21", "R15-R18", "nomarker", "R23-R24", "R25+"]
    t_now = version_table(rep)
    site_vals = {}
    for key, row in zip(keys, vt_rows):
        site_vals[key] = dict(parts=num(row[1]), **{"pass": num(row[2])}, passpct=re.search(r"\(([\d.]+)%\)", row[2]).group(1),
                              complete=num(row[3]), partial=num(row[4]), inferred=num(row[5]),
                              pinf=num(row[6]), nomesh=num(row[7]))
    colmap = [("parts", "parts"), ("pass", "pass"), ("complete", "complete"), ("partial", "partial"),
              ("inferred", "inferred"), ("pinf", "partial+inferred"), ("nomesh", "nomesh")]
    for key, row in zip(keys, vt_rows):
        loc = site_loc("index.html", row[0][:22])
        for sk, ck in colmap:
            eq(f"IDX-V-{key}-{sk}", "index:l2-versions", loc, f"{row[0]} / {sk}", site_vals[key][sk],
               t_now[key][ck], f"fitness/reports/{LATEST}.json (dev l2 population, detected_version bucket)")
        p = t_now[key]["pass"]
        eq(f"IDX-V-{key}-passpct", "index:l2-versions", loc, f"{row[0]} / pass rate",
           float(site_vals[key]["passpct"]), float(pct(p, t_now[key]["parts"], 1)),
           f"fitness/reports/{LATEST}.json")
    # which committed run reproduces the printed table?
    best = None
    for p in sorted((ROOT / "fitness" / "reports").glob("*.json")):
        r = json.loads(read(p))
        if not r.get("accepted") or not l2_pop(r) or not l2_pop(r)[0]["l2"].get("quality"):
            continue
        tt = version_table(r)
        bad = sum(site_vals[k][sk] != tt[k][ck] for k in keys for sk, ck in colmap)
        if best is None or bad < best[0]:
            best = (bad, r["run_id"], sum(tt[k]["pass"] for k in keys))
    add("IDX-V-PROVENANCE", "index:l2-versions", site_loc("index.html", 'id="l2-versions"'),
        "run that reproduces the printed by-version table",
        f"table pass total {sum(site_vals[k]['pass'] for k in keys)}",
        f"closest accepted run {best[1]} ({best[0]} cell mismatches, pass total {best[2]}); "
        f"latest accepted run {LATEST} has pass total {rep['scalars']['L2']['dev']['pass']}",
        "fitness/reports/*.json (accepted runs that persist l2.quality)",
        "PASS" if best[0] == 0 and best[1] == LATEST else "FAIL",
        "the table names no run and is not the run named 17 lines above; README.md:145-152 carries the current table")
    eq("IDX-V-passtotal", "index:l2-versions", site_loc("index.html", 'id="l2-versions"'),
       "sum of the Pass column vs the L2 headline numerator",
       sum(site_vals[k]["pass"] for k in keys), rep["scalars"]["L2"]["dev"]["pass"],
       f"fitness/reports/{LATEST}.json scalars.L2.dev.pass; site/index.html headline 1,280")

    # --- version blind spot / R18 / no-marker prose -----------------------------
    hi = [f for f in rep["files"] if re.match(r"V5R(2[5-9]|3\d)", f.get("detected_version") or "")]
    hi_parts_dev = [f for f in hi if f["split"] == "dev" and f.get("l2")]
    hi_held = [f for f in hi if f["split"] == "held-out"]
    loc = site_loc("index.html", "Version blind spot")
    eq("IDX-V-R25-parts", "index:versions-prose", loc, "R25-R32 parts in Dev", 5, len(hi_parts_dev),
       f"fitness/reports/{LATEST}.json")
    eq("IDX-V-R25-files", "index:versions-prose", loc, "R25-R32 files in Dev (parts + products)", 6,
       len([f for f in hi if f["split"] == "dev"]), f"fitness/reports/{LATEST}.json")
    eq("IDX-V-R25-heldout", "index:versions-prose", loc, "R25-R32 files in held-out", 0, len(hi_held),
       f"fitness/reports/{LATEST}.json (held-out v1 only)")
    eq("IDX-V-R33-35", "index:versions-prose", loc, "R33-R35 files in any split", 0,
       len([f for f in rep["files"] if re.match(r"V5R3[3-9]", f.get("detected_version") or "")]),
       f"fitness/reports/{LATEST}.json")
    r18 = [f for f in pop if (f["detected_version"] or "").startswith("V5R18")]
    r18p = sum(f["l2"]["status"] == "pass" for f in r18)
    eq("IDX-R18-count", "index:versions-prose", loc, "R18 passes / parts", "14/29", f"{r18p}/{len(r18)}",
       f"fitness/reports/{LATEST}.json")
    eq("IDX-R18-rate", "index:versions-prose", loc, "R18 pass rate", "48.3", pct(r18p, len(r18), 1),
       f"fitness/reports/{LATEST}.json")
    # the pass-rate figures quoted in the "When NOT to use this" list
    nm = [f for f in pop if bucket(f["detected_version"]) == "nomarker"]
    nm_pass = sum(f["l2"]["status"] == "pass" for f in nm)
    loc = site_loc("index.html", "pass 68.3%")
    eq("IDX-NOMARKER-240", "index:when-not", loc, "files with no version marker (denominator)", 240, len(nm),
       f"fitness/reports/{LATEST}.json")
    eq("IDX-NOMARKER-rate", "index:when-not", loc, "no-marker pass rate quoted in the list",
       "68.3", pct(nm_pass, len(nm), 1),
       f"fitness/reports/{LATEST}.json ({nm_pass}/{len(nm)}); table row on the same page prints 73.3, README.md:151 prints 78.3",
       "68.3% = 164/240 is the 2026-11-29 run 6b280b value")
    pre = [f for f in nm if re.match(r"V5R(8|9|1[0-4])$", f["detected_version"] or "")]
    add("IDX-NOMARKER-154", "index:when-not", loc, "no-marker parts that carry only V5R8-R14 tokens", 154,
        f"{len(pre)} parts with detected_version V5R8..V5R14 in the current report (byte-scan table: 154)",
        "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md:207 (byte scan) vs fitness report detected_version",
        "PASS_DOC" if doc_loc("docs/evidence/2026-11-29-phase4-fidelity-and-laws.md", "| only V5R8–R14 | 154 |") else "UNSUBSTANTIATED",
        "154 is the 2026-11-29 byte-scan count; the current detector labels 156 (different method), so the two are not directly comparable")

    # --- declined: 84 vs 85 vs 53 ----------------------------------------------
    loc = site_loc("index.html", "84 passing Dev parts")
    m = re.search(r"(\d+) passing Dev parts declined geometry \((\d+) with measurable", html)
    eq("IDX-WHEN-declined", "index:when-not", loc, "passing Dev parts that declined geometry",
       m.group(1), dec, f"fitness/reports/{LATEST}.json quality.declined_total>0",
       "same page prints 85 in the overlapping-counts sentence; README.md:122 prints 84 and README.md:119 prints 85")
    fint = list(csv.DictReader((DATA / "phase4-f-int.csv").open(newline="", encoding="utf-8")))
    mm = [c for c in fint[0] if c.endswith("_mm2") and c != "exported_mm2"]
    meas = sum(1 for r in fint if r["split"] == "dev" and any(float(r[c]) > 0 for c in mm))
    eq("IDX-WHEN-measurable", "index:when-not", loc, "declined parts with measurable declined area",
       m.group(2), meas, "docs/evidence/data/phase4-f-int.csv (dev rows with any *_mm2 > 0)",
       "tally is from the 2026-11-29 F_int audit; not recomputed on the current decoder (the page says so at index.html:111)")
    sha_decl = {r["sha256"] for r in fint if r["split"] == "dev" and any(float(r[c]) > 0 for c in mm)}
    still = sum(1 for f in pas if f["sha256"] in sha_decl and f["l2"]["quality"]["declined_total"] > 0)
    eq("IDX-WHEN-measurable-subset", "index:when-not", loc,
       "every F_int measurable part is still among the declined passing parts", meas, still,
       f"fitness/reports/{LATEST}.json joined to phase4-f-int.csv by sha256")

    # --- external references, dup-pin ablation ----------------------------------
    abl = "docs/evidence/2026-11-29-phase3-dup-pin-ablation.md"
    loc = site_loc("index.html", "Only two external references")
    doc("IDX-EXT-audi-0.02", "index:external-refs", loc, "Audi net missing area 0.02%", "0.02%", abl, "11,446 mm² (0.02%)")
    doc("IDX-EXT-ducati-0.00", "index:external-refs", loc, "Ducati net missing area 0.00%", "0.00%", abl, "1 mm² (0.00%)")
    doc("IDX-EXT-1mm", "index:external-refs", loc, "both complete to within 1 mm", "1 mm",
        "docs/evidence/audit-honesty.md", "sin vértices a más de 1 mm")
    doc("IDX-EXT-audi-21.54", "index:external-refs", loc, "Audi missing area with dup-pin off", "21.54%", abl, "9.92 M mm² (21.54%)")
    doc("IDX-EXT-ducati-6.56", "index:external-refs", loc, "Ducati missing area with dup-pin off", "6.56%", abl, "125,834 mm² (6.56%)")
    ab = list(csv.DictReader((DATA / "phase3-dup-pin-ablation-l2.csv").open(newline="", encoding="utf-8")))
    both = [r for r in ab if r["split"] == "dev" and r["l2_baseline"] == "pass" and r["l2_ablated"] == "pass"]
    tb = sum(int(r["triangles_baseline"]) for r in both)
    ta = sum(int(r["triangles_ablated"]) for r in both)
    eq("IDX-EXT-28.2", "index:external-refs", loc, "dup-pin carries this share of the triangles of Dev parts that use it",
       "28.2", f"{100 * (tb - ta) / tb:.1f}",
       "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev rows passing in both runs: triangles_baseline vs _ablated)")
    doc("IDX-EXT-two-refs", "index:external-refs", loc, "only two external references are the same tessellation",
        "two (Audi R8, Ducati Motor)", abl, "Audi R8 and Ducati Motor are the two pairs whose reference is the same")

    # --- held-out population statement ------------------------------------------
    man = list(csv.DictReader((ROOT / "manifests" / "corpus-manifest.csv").open(newline="", encoding="utf-8")))
    ho = [m for m in man if m["split"] == "held-out"]
    repos = sorted({m["repo"] for m in ho})
    loc = site_loc("index.html", "one repository (Guilherme115/Motor-V6")
    eq("IDX-HO-repo", "index:held-out", loc, "held-out v1 is one repository", "Guilherme115/Motor-V6",
       "; ".join(repos), "manifests/corpus-manifest.csv split=held-out repo column")
    hov = collections.Counter(re.match(r"V5(R\d+)", f["detected_version"] or "").group(1) for f in rep["files"] if f["split"] == "held-out" and f.get("l2"))
    eq("IDX-HO-versions", "index:held-out", loc, "held-out parts are R20/R21 only", "R20,R21",
       ",".join(sorted(hov)), f"fitness/reports/{LATEST}.json held-out l2 population: {dict(hov)}")

    # --- assemblies --------------------------------------------------------------
    w9 = "docs/evidence/2026-11-22-w9-step-assemblies.md"
    loc = site_loc("index.html", "STEP-refuted identities")
    doc("IDX-ASM-3to0", "index:assemblies", loc, "STEP-refuted identities 3 -> 0 (2026-11-29)", "3 -> 0", w9,
        "| STEP-rotated instances shown as identity (`refuted_identity`) | 3 | **0** |")
    doc("IDX-ASM-20", "index:assemblies", loc, "instances moved identity -> undecodable (all MB81)", 20, w9,
        "| rows changed | — | 20, all in MD-MTU-16V-652-MB81 |")
    doc("IDX-ASM-17", "index:assemblies", loc, "sibling instances whose STEP placement is identity", 17, w9,
        "Cost (fact): 17 sibling instances")
    doc("IDX-ASM-date", "index:assemblies", loc, "correction date 2026-11-29", "2026-11-29", w9,
        "## Correction (2026-11-29, honesty audit")
    doc("IDX-ASM-P4-date", "index:assemblies", loc, "P4 bar met on the 2026-11-16 acceptance set", "2026-11-16",
        "docs/evidence/2026-11-16-phase6-assembly-viewer-completion.md", "**Date**: 2026-11-16")
    add("IDX-ASM-100", "index:assemblies", loc, "Phase 6 Assemblies tile prints 100%", "100%",
        "no committed numerator/denominator: the P4 bar quotes '100% agreement ... on the framed population (253)' "
        "(2026-11-14-p4-assembly-bar.md:24-27) and the acceptance suite is 4 synthetic fixtures; no corpus-level assembly rate is committed",
        "docs/evidence/2026-11-14-p4-assembly-bar.md; docs/evidence/2026-11-16-p3-v6-acceptance-review.md",
        "UNSUBSTANTIATED", "qualitative 'bar met' is supported; the bare 100% is not a measured corpus rate")

    # --- S42 preview + viewer claims ----------------------------------------------
    asm = json.loads(read(SITE / "viewer" / "assets" / "s42" / "assembly.json"))
    loc = site_loc("index.html", "756 reachable unique S42")
    eq("IDX-S42-instances", "index:s42", loc, "hosted S42 meshes", 756, len(asm["instances"]),
       "site/viewer/assets/s42/assembly.json instances")
    mesh_ids = {(i["mesh_url"], i["mesh_offset"], i["mesh_sha256"]) for i in asm["instances"]}
    eq("IDX-S42-unique", "index:s42", loc, "unique meshes among the 756 instances", 756, len(mesh_ids),
       "site/viewer/assets/s42/assembly.json instances[].(mesh_url, mesh_offset, mesh_sha256)")
    eq("IDX-S42-source", "index:s42", loc, "source inventory 757 files, 1 excluded", "757/1",
       f"{asm['source_file_count']}/{len(asm['excluded_parts'])}", "site/viewer/assets/s42/assembly.json")
    import hashlib
    base = SITE / "viewer" / "assets" / "s42"
    bad = [mp["url"] for mp in asm["mesh_packs"]
           if hashlib.sha256((base / mp["url"]).read_bytes()).hexdigest() != mp["sha256"]]
    eq("IDX-S42-packs-sha", "index:s42", loc, "4 committed mesh packs hash to the manifest sha256", 0,
       len(bad), "site/viewer/assets/s42/meshes/*.meshpack sha256")
    eq("IDX-S42-bytes", "index:s42", loc, "55,466,004 uncompressed / 19,676,841 compressed mesh bytes", "55466004/19676841",
       f"{sum(m['uncompressed_bytes'] for m in asm['mesh_packs'])}/{sum(m['compressed_bytes'] for m in asm['mesh_packs'])}",
       "site/viewer/assets/s42/assembly.json mesh_packs; docs/evidence/2026-12-11-s42-web-mesh-preview.md:41-42")
    doc("IDX-S42-note", "index:s42", loc, "756 reachable unique parts", 756,
        "docs/evidence/2026-12-11-s42-web-mesh-preview.md", "The generated package has 756 meshes, 4 packs")
    vjs = read(SITE / "viewer" / "viewer.js")
    m = re.search(r"const CREASE_ANGLE_DEG = (\d+);", vjs)
    eq("IDX-CREASE-28", "index:viewer", site_loc("index.html", "28° crease"), "crease shading angle", 28, m.group(1),
       f"site/viewer/viewer.js:{line_of(SITE / 'viewer' / 'viewer.js', 'const CREASE_ANGLE_DEG')}")

    # --- phase 7 baseline + grind span ------------------------------------------
    doc("IDX-L3-0of1442", "index:l3", site_loc("index.html", "0/1,442 exact STEP solids"),
        "Phase 7 close-out measured 0/1,442 exact STEP solids", "0/1,442",
        "docs/evidence/2026-11-18-phase7-close.md", "exact mode: 0/1,442")
    hist = [json.loads(ln) for ln in read(ROOT / "fitness" / "history.jsonl").splitlines()]
    acc = [h for h in hist if h["accepted"]]
    days = sorted({h["timestamp"][:10] for h in acc})
    add("IDX-GRIND-3days", "index:chart", site_loc("index.html", "3 days of the #34 grind"),
        "chart heading: '3 days of the #34 grind'", "3 days",
        f"accepted history spans {days[0]}..{days[-1]} ({len(days)} distinct run dates, "
        f"{(__import__('datetime').date.fromisoformat(days[-1]) - __import__('datetime').date.fromisoformat(days[0])).days} elapsed days); "
        "grind.html:19-22 says Phase 4 closed 'in four days'",
        "fitness/history.jsonl timestamps (accepted rows)", "FAIL",
        "the chart plots the full accepted history; '3 days' matches only the 2026-11-10..11-13 Phase 4 window and contradicts grind.html")
    doc("IDX-ADR4", "index:status", site_loc("index.html", "ADR-0004, amended 2026-11-29"),
        "ADR-0004 amended 2026-11-29", "2026-11-29", "docs/adr/0004-terminal-state-web-viewer.md", "2026-11-29",
        missing="UNSUBSTANTIATED")
    add("IDX-BASELINE-B", "index:baseline-b", site_loc("index.html", 'id="baseline-b"'),
        "Baseline B (held-out v2) figures: 319/319, 292/319, 26 owners, band counts, 3/783 census", "-",
        "not opened", "-", "SKIPPED_HELD_OUT_V2", "held-out v2 is out of scope for this audit")


# --------------------------------------------------------------------------- #
# grind.html + grind-data.js (the parts dyn-146 did not recompute)
# --------------------------------------------------------------------------- #

def audit_grind() -> None:
    s = read(SITE / "grind-data.js")
    d = json.loads(re.search(r"=\s*(\{.*\});?\s*$", s, re.S).group(1))
    gloc = "site/grind-data.js:1"
    hist = {json.loads(ln)["run_id"]: json.loads(ln) for ln in read(ROOT / "fitness" / "history.jsonl").splitlines()}

    def rep(rid):
        return load_report(rid)

    def rate(r, split="dev"):
        e = r["scalars"]["L2"][split]
        return e["pass"], e["total"]

    # timeline: every referenced commit exists
    import subprocess
    commits = sorted({e["commit"] for e in d["timeline"] if e.get("commit")})
    missing = [c for c in commits if subprocess.run(["git", "cat-file", "-e", c + "^{commit}"],
                                                    cwd=ROOT, capture_output=True).returncode]
    eq("GRD-COMMITS", "grind:timeline", gloc, f"all {len(commits)} timeline commit hashes exist", 0,
       len(missing), "git cat-file -e <hash>^{commit}", f"missing: {missing}" if missing else "")

    # marathon (2026-11-24) card vs run 38c46d
    M = d["marathon"]
    r = rep("20261124T125633Z-38c46d")
    p, t = rate(r)
    eq("GRD-MARATHON-dev", "grind:marathon", gloc, "marathon dev pass/total", f"{M['dev']['pass']}/{M['dev']['total']}", f"{p}/{t}",
       "fitness/reports/20261124T125633Z-38c46d.json")
    eq("GRD-MARATHON-dev-pct", "grind:marathon", gloc, "marathon dev pct", M["dev"]["pct"], pct(p, t, 2).rstrip("0").rstrip("."),
       "fitness/reports/20261124T125633Z-38c46d.json")
    hp, ht = rate(r, "held-out")
    eq("GRD-MARATHON-ho", "grind:marathon", gloc, "marathon held-out", f"{M['held_out']['pass']}/{M['held_out']['total']} ({M['held_out']['pct']})",
       f"{hp}/{ht} ({pct(hp, ht)})", "fitness/reports/20261124T125633Z-38c46d.json")
    nm = r["splits"]["dev"]["l2"]["failed_checks"].get("not-manifold", 0)
    eq("GRD-MARATHON-notmanifold", "grind:marathon", gloc, "marathon not-manifold", M["not_manifold"], nm,
       "fitness/reports/20261124T125633Z-38c46d.json splits.dev.l2.failed_checks")
    doc("GRD-MARATHON-sub", "grind:marathon", gloc, "Submarino 742/757 (98.02%)", "742/757 (98.02)",
        "docs/evidence/2026-11-23-unified-4bit-facets.md", "**742 / 757 (98.02 %)**", missing="NOT_DERIVABLE",
        note="external 757-part snapshot; the corpus is not committed")
    eq("GRD-MARATHON-sub-arith", "grind:marathon", gloc, "742/757 arithmetic", M["submarino"]["pct"], pct(742, 757), "arithmetic")
    eq("GRD-OPENRATE-arith", "grind:marathon", gloc, "open rate 1,413/1,442", "97.99", pct(1413, 1442), "arithmetic on the cited counts")
    # per-part join 38c46d -> c85026 (W26)
    a = {f["sha256"]: f["l2"]["status"] for f in rep("20261124T125633Z-38c46d")["files"] if f.get("l2")}
    b = {f["sha256"]: f["l2"]["status"] for f in rep("20261125T161156Z-c85026")["files"] if f.get("l2")}
    f2p = sum(a[k] != "pass" and b[k] == "pass" for k in a if k in b)
    p2f = sum(a[k] == "pass" and b[k] != "pass" for k in a if k in b)
    W = d["w26"]
    r = rep("20261125T161156Z-c85026")
    p, t = rate(r)
    eq("GRD-W26-dev", "grind:w26", gloc, "W26 dev pass/total", f"{W['dev']['pass']}/{W['dev']['total']} ({W['dev']['pct']})",
       f"{p}/{t} ({pct(p, t, 2).rstrip('0').rstrip('.')})", "fitness/reports/20261125T161156Z-c85026.json")
    hp, ht = rate(r, "held-out")
    eq("GRD-W26-ho", "grind:w26", gloc, "W26 held-out", f"{W['held_out']['pass']}/{W['held_out']['total']}", f"{hp}/{ht}",
       "fitness/reports/20261125T161156Z-c85026.json")
    eq("GRD-W26-f2p", "grind:w26", gloc, "80 fail->pass, 0 pass->fail vs 38c46d", "80/0", f"{f2p}/{p2f}",
       "per-part join of fitness/reports/20261124T125633Z-38c46d.json and 20261125T161156Z-c85026.json")
    fc = r["splits"]["dev"]["l2"]
    eq("GRD-W26-failures", "grind:w26", gloc, "134 dev failures = 105 empty-mesh + 19 missing + 10 empty store",
       "134=105+19+10", f"{fc['fail']}={fc['failed_checks'].get('empty-mesh')}+{fc['error_classes'].get('missing-geometry-store')}+{fc['error_classes'].get('empty-geometry-store')}",
       "fitness/reports/20261125T161156Z-c85026.json")
    eq("GRD-W26-notmanifold", "grind:w26", gloc, "W26 not-manifold", W["not_manifold"], fc["failed_checks"].get("not-manifold", 0),
       "fitness/reports/20261125T161156Z-c85026.json")
    w26 = list(csv.DictReader((DATA / "w26-seebody-census-claims.csv").open(newline="", encoding="utf-8")))
    new_tri = sum(int(x["triangle_count"]) for x in w26 if x["failed_check"] == "pass")
    eq("GRD-W26-triangles", "grind:w26", gloc, "31,887 new triangles on the 80 recovered parts", "31887", new_tri,
       "docs/evidence/data/w26-seebody-census-claims.csv (rows with failed_check=pass)")
    eq("GRD-OPENRATE-W26", "grind:w26", gloc, "1,304+109+29 = 1,442", 1442, 1304 + 109 + 29, "arithmetic")

    # 2026-11-10 baseline census card
    C = d["classes"]["baseline_census"]
    r = rep("20261110T172440Z-3ea53d")
    tot = collections.Counter()
    for sp in ("dev", "held-out"):
        e = r["splits"][sp]["l2"]
        for k, v in e["error_classes"].items():
            tot[k] += v
        tot["pass"] += e["pass"]
    for row in C["rows"]:
        eq(f"GRD-CENSUS-{row['class']}", "grind:baseline-census", gloc, f"2026-11-10 census {row['class']}", row["n"],
           tot[row["class"]], "fitness/reports/20261110T172440Z-3ea53d.json splits.*.l2 (dev + held-out)")
    eq("GRD-CENSUS-pop", "grind:baseline-census", gloc, "census population", C["population"], sum(x["n"] for x in C["rows"]),
       "sum of the card rows; manifest dev+held-out parts = 1,442")
    comp = r["splits"]["dev"]["l2"]["components"]
    eq("GRD-CENSUS-pass-note", "grind:baseline-census", gloc, "76 pass = 66 closed + 10 open", "66+10",
       f"{comp['closed']}+{comp['open_shell']}", "fitness/reports/20261110T172440Z-3ea53d.json components")

    # fail-closed partition card
    F = d["classes"]["fail_closed_stores"]
    rows = F["rows"]
    html = read(SITE / "grind.html")
    m = re.search(r"The (\d+) fail-closed stores, partitioned", html)
    total = sum(x["n"] for x in rows)
    fc_part = sum(x["n"] for x in rows[:3])
    ex_part = sum(x["n"] for x in rows[3:])
    eq("GRD-FC-heading", "grind:fail-closed", site_loc("grind.html", "fail-closed stores, partitioned"),
       "card heading count vs the sum of its own rows", m.group(1), total,
       "site/grind-data.js classes.fail_closed_stores.rows",
       f"rows sum to {total} ({fc_part} fail-closed + {ex_part} exported-but-failing, per the card's own source line); "
       "93 is the stage-6/7 population (docs/evidence/data/mixedwrite-reps-claims.csv MW*, scope '93 fail-closed stores')")
    eq("GRD-FC-269-117", "grind:fail-closed", gloc, "source line: 269 fail-closed + 117 exported-but-failing", "269+117",
       f"{fc_part}+{ex_part}", "site/grind-data.js classes.fail_closed_stores.rows")
    mw = list(csv.DictReader((DATA / "mixedwrite-reps-claims.csv").open(newline="", encoding="utf-8")))
    n93 = sum("93 fail-closed stores" in r_["scope"] for r_ in mw)
    add("GRD-FC-93-source", "grind:fail-closed", gloc, "the 93-store partition exists in committed evidence", 93,
        f"{n93} claim rows in mixedwrite-reps-claims.csv with scope '93 fail-closed stores'",
        "docs/evidence/data/mixedwrite-reps-claims.csv", "PASS" if n93 >= 10 else "FAIL")
    # timeline text figures that are derivable
    eq("GRD-TL19-rate", "grind:timeline", gloc, "entry 2026-11-21 post-v1.0: 1,137/1,381 = 82.33%", "82.33", pct(1137, 1381), "arithmetic")
    eq("GRD-TL19-run", "grind:timeline", gloc, "1,137 is the count of the accepted 20261121T022927Z-cfb51d row", 1137,
       hist["20261121T022927Z-cfb51d"]["scalars"]["L2"]["dev"]["pass"], "fitness/history.jsonl")
    eq("GRD-TL22-arith", "grind:timeline", gloc, "2026-11-22 edc4f45: 1,146/1,375 = 83.35%", "83.35", pct(1146, 1375), "arithmetic")
    eq("GRD-TL22-row", "grind:timeline", gloc, "'denominator 1,381, 82.40%' = last accepted row d2c9ff 1,138/1,381", "82.40",
       f"{hist['20261121T103944Z-d2c9ff']['scalars']['L2']['dev']['pct'] if 'pct' in hist['20261121T103944Z-d2c9ff']['scalars']['L2']['dev'] else pct(1138, 1381)}", "fitness/history.jsonl")
    eq("GRD-TL26-arith", "grind:timeline", gloc, "Submarino 722 -> 742 / 757 = 95.38% -> 98.02%", "95.38->98.02",
       f"{pct(722, 757)}->{pct(742, 757)}", "arithmetic")
    for cid, claim, needle, relp in [
        ("GRD-TL26-doc", "722/757 -> 742/757 (95.38% -> 98.02%)", "| L2 pass | 722 / 757 (95.38 %) | **742 / 757 (98.02 %)** |",
         "docs/evidence/2026-11-23-unified-4bit-facets.md"),
        ("GRD-TL9-doc", "multi-container hypothesis refuted 0/93", "0/93", "docs/evidence/2026-11-12-multipart-container.md"),
        ("GRD-TL13-doc", "subnode-index lever dead, pinnable population 0", "0 pinnable", "docs/evidence/data/mixedwrite-reps-claims.csv"),
    ]:
        doc(cid, "grind:timeline", gloc, claim, claim, relp, needle, missing="NOT_DERIVABLE" if "Submarino" in claim or "722" in claim else "UNSUBSTANTIATED")

    nodes = "docs/evidence/2026-11-10-node-streams.md"
    add("GRD-TL3b-big-form", "grind:timeline", gloc, "stage 3b: big form 0/654 -> 464/650 (2026-11-11 entry)", "464/650",
        f"{doc_loc(nodes, '465/661 big-form stores decode end-to-end')} says 465/661 decode end-to-end (0/654 before); "
        f"{doc_loc(nodes, 'big 464/654')} says 464/654 through the export seam",
        nodes, "FAIL" if not doc_loc(nodes, "464/650") else "PASS_DOC",
        "no committed note contains 464/650: the numerator 464 matches the seam figure, the denominator 650 matches neither 654 nor 661")
    doc("GRD-TL22-703", "grind:timeline", gloc, "Submarino 703/757 (92.87%, not-manifold 20) measured 2026-11-22",
        "703/757 (92.87)", "docs/evidence/2026-11-25-unsynthesized-findings.md", "Submarino 703/757 (92.87 %, `not-manifold` 20)",
        missing="NOT_DERIVABLE", note="the same note records that 703/757 and 742/757 are two different snapshots with no dated reconciliation")
    batch = [
        ("GRD-TL12-4rows", "stage 10: exactly 4 of 1,442 rows differ", "exactly 4 of 1,442", "docs/evidence/2026-11-12-stage10-curve-entry-impl.md"),
        ("GRD-TL10-ceiling", "stage 8 ceiling <= +60 exports ~ +32 L2 passes", "+32 L2 gate passes", "docs/evidence/2026-11-12-mixedwrite-reps.md"),
        ("GRD-TL16-55of84", "stage 14: 55/84 empty-mesh carry no parseable facet content", "55/84 stores carry NO parseable facet", "docs/evidence/2026-11-13-stage14-export-failures.md"),
        ("GRD-TL18-7480", "Phase 4 closed at 74.80% (1,033/1,381)", "L2 dev 1,033/1,381 = 74.80%", "docs/evidence/2026-11-13-phase4-close.md"),
        ("GRD-TL19-fast", "14.9x fast engine", "14.9x", "docs/evidence/2026-11-22-w7-speed-oracle.md"),
        ("GRD-TL21-100of100", "0x50 counter-table framing closes 100/100 carriers", "100/100", "docs/evidence/2026-11-22-face-gp-counter-table.md"),
        ("GRD-TL24-knurling", "false 0x41: 13/275 knurling, 5/87 Audi, 17/943 Motor", "13/275", "docs/evidence/2026-11-23-unified-4bit-facets.md"),
        ("GRD-TL24-motor", "Motor false 0x41 17/943", "17/943", "docs/evidence/2026-11-23-unified-4bit-facets.md"),
        ("GRD-TL24-audi-ratio", "Audi area_ratio 0.9997526", "0.9997526", "docs/evidence/2026-11-23-unified-4bit-facets.md"),
        ("GRD-TL24-hausdorff", "Hausdorff 0.0006945 / 0.0000850 mm", "0.0006945", "docs/evidence/2026-11-23-unified-4bit-facets.md"),
        ("GRD-TL25-tris", "First_Back_Shell 8,278 / backshell_M 9,142 triangles", "8,278", "docs/evidence/2026-11-22-e5-member-filter.md"),
        ("GRD-TL26-17720", "two regressed parts export 17,720 and 14,962 triangles", "**17,720**", "docs/evidence/2026-11-23-unified-4bit-facets.md"),
        ("GRD-TL27-31887", "W26: 31,887 triangles", "| triangles | 31,887 |", "docs/evidence/2026-11-24-seebody-compact-face-gp.md"),
        ("GRD-TL28-6602", "acc-Cont-Lft multi-region reading: 6,602 triangles", "6,602 triangles", "docs/evidence/2026-11-25-acc-cont-lft-single-rep.md"),
        ("GRD-TL29-LOO", "W6 geometric head LOO 0.775", "LOO 0.775", "docs/evidence/2026-11-25-unsynthesized-findings.md"),
        ("GRD-TL30-open", "open rate 1,413/1,442 = 97.99%", "1,413/1,442 = 97.99%", "docs/evidence/2026-11-22-feature-tree.md"),
        ("GRD-TL21-259nodes", "00 00 00 01 container: 259 nodes, 127 files, 100% decode", "259 nodes", "docs/evidence"),
        ("GRD-TL20-275to40", "multi-region second chance: Submarino 448 -> 683, not-manifold 275 -> 40", "275 -> 40", "docs/evidence"),
        ("GRD-TL6-35", "stage 4a-residue: raw-array law cracks 35", "cracks 35", "docs/evidence"),
    ]
    for cid, claim, needle, relp in batch:
        if relp == "docs/evidence":
            hit = [str(q.relative_to(ROOT)) for q in sorted((ROOT / relp).glob("*.md"))
                   if "dyn-175" not in q.name and needle in read(q)]
            add(cid, "grind:timeline", gloc, claim, claim, f"needle '{needle}' in {hit[:2] or 'no docs/evidence/*.md'}",
                "docs/evidence/*.md (verbatim needle search)", "PASS_DOC" if hit else "UNSUBSTANTIATED",
                "" if hit else "verbatim needle search over committed evidence notes; the figure may be stated in other words, but no committed note was found")
        else:
            doc(cid, "grind:timeline", gloc, claim, claim, relp, needle, note="verbatim needle in the committed note")
    dev_parts = [f for f in rep(LATEST)["files"] if f["split"] == "dev" and f["kind"] == "part"]
    eq("GRD-TL22-1375", "grind:timeline", gloc, "1,375 = Dev files of kind=part (fast-engine denominator)", 1375, len(dev_parts),
       f"fitness/reports/{LATEST}.json files[] split=dev kind=part")
    # dyn-146 headline sentences in grind.html
    loc = site_loc("grind.html", "historical #34 grind reached")
    r6 = rep("20261129T192008Z-6b280b")
    p6, t6 = rate(r6)
    eq("GRD-HEAD-9044", "grind:headline", loc, "historical grind reached 90.44% (1,249/1,381) on 2026-11-29",
       "90.44% (1,249/1,381)", f"{pct(p6, t6)}% ({p6:,}/{t6:,})", "fitness/reports/20261129T192008Z-6b280b.json")
    a = {f["sha256"]: f for f in rep("20261125T161156Z-c85026")["files"] if f.get("l2")}
    b = {f["sha256"]: f for f in r6["files"] if f.get("l2")}
    gain = sum(a[k]["l2"]["status"] != "pass" and b[k]["l2"]["status"] == "pass" for k in a)
    loss = sum(a[k]["l2"]["status"] == "pass" and b[k]["l2"]["status"] != "pass" for k in a)
    eq("GRD-HEAD-W28", "grind:headline", loc, "W28 +2 parts, 0 pass->fail (c85026 -> 6b280b)", "2/0", f"{gain}/{loss}",
       "per-part join of fitness/reports/20261125T161156Z-c85026.json and 20261129T192008Z-6b280b.json")
    doc("GRD-HEAD-W28-13", "grind:headline", loc, "W28 changed 13 parts", 13, "docs/evidence/2026-11-29-w28-evaluation.md",
        "W28 changes **13 parts")
    doc("GRD-HEAD-W26-80", "grind:headline", loc, "W26 compact see-body route +80 parts", 80, "docs/evidence/audit-honesty.md",
        "| `20261125T161156Z-c85026` (`d93393e`, W26) | 80 |")
    add("GRD-HEAD-marathon-sub", "grind:headline", loc, "2026-11-22 marathon: Submarino 58.92% -> 92.87%", "58.92% -> 92.87%",
        "no committed Submarino report; 703/757 = 92.87% is arithmetic-consistent but 58.92% (= 446/757) is not stated anywhere in committed evidence",
        "-", "NOT_DERIVABLE",
        "external 757-part snapshot (the corpus is not committed)")
    eq("GRD-HEAD-arith-703", "grind:headline", loc, "703/757 = 92.87%", "92.87", pct(703, 757), "arithmetic")
    a = {f["sha256"]: f for f in rep("20261129T192008Z-6b280b")["files"] if f.get("l2") and f["split"] == "dev"}
    b = {f["sha256"]: f for f in rep(LATEST)["files"] if f.get("l2") and f["split"] == "dev"}
    gains = sum(a[k]["l2"]["status"] != "pass" and b[k]["l2"]["status"] == "pass" for k in a)
    losses = sum(a[k]["l2"]["status"] == "pass" and b[k]["l2"]["status"] != "pass" for k in a)
    ho_a = {f["sha256"]: f for f in rep("20261129T192008Z-6b280b")["files"] if f["split"] == "held-out" and f.get("l2")}
    ho_b = {f["sha256"]: f for f in rep(LATEST)["files"] if f["split"] == "held-out" and f.get("l2")}
    ho_g = sum(ho_a[k]["l2"]["status"] != "pass" and ho_b[k]["l2"]["status"] == "pass" for k in ho_a)
    eq("GRD-HEAD-gains", "grind:headline", site_loc("grind.html", "31 Dev gains"), "31 Dev gains, 4 held-out gains, no losses since 6b280b",
       "31/4/0", f"{gains}/{ho_g}/{losses}", "per-part join of 6b280b and the latest accepted report")


# --------------------------------------------------------------------------- #
# evidence-data/, gallery-data.js, exact-step.html
# --------------------------------------------------------------------------- #

def audit_evidence() -> None:
    manifest = json.loads(read(SITE / "evidence-data" / "manifest.json"))
    for i, t in enumerate(manifest["tables"]):
        tab_rel = f"site/{t['data']}"
        tab = json.loads(read(SITE / t["data"]))
        with (ROOT / t["source"]).open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        cols = list(rows[0].keys())
        bad = sum(
            not isinstance(b, list)
            or len(b) != len(cols)
            or any(str(a[c]) != str(b[k]) for k, c in enumerate(cols))
            for a, b in zip(rows, tab["rows"])
        )
        ok = (
            cols == tab["columns"]
            and cols == t["columns"]
            and len(rows) == len(tab["rows"])
            and t.get("row_count") == len(rows)
            and bad == 0
        )
        add(f"EVD-MIRROR-{i + 1:02d}", "evidence-data", f"{tab_rel}:1", f"table '{t['title']}' mirrors its CSV",
            f"{len(tab['rows'])} rows, {len(tab['columns'])} cols", f"{len(rows)} rows, {len(cols)} cols, {bad} differing rows",
            t["source"], "PASS" if ok else "FAIL")

    def csvrows(n):
        return list(csv.DictReader((DATA / n).open(newline="", encoding="utf-8")))

    w = csvrows("w26-seebody-census-claims.csv")
    loc = "site/evidence-data/manifest.json:1 (W26 note)"
    eq("EVD-W26-189", "evidence-data", loc, "189 empty-mesh rows of the 2026-11-24 accepted run", 189, len(w), "w26-seebody-census-claims.csv")
    eq("EVD-W26-80-109", "evidence-data", loc, "80 now pass, 109 remain empty-mesh", "80/109",
       f"{sum(x['failed_check'] == 'pass' for x in w)}/{sum(x['failed_check'] == 'empty-mesh' for x in w)}", "w26-seebody-census-claims.csv failed_check")
    eq("EVD-W26-0err", "evidence-data", loc, "0 errors", 0, sum(x["outcome"] != "export" for x in w), "w26-seebody-census-claims.csv outcome")
    p, t = load_report("20261125T161156Z-c85026")["scalars"]["L2"]["dev"]["pass"], 1381
    eq("EVD-W26-rate", "evidence-data", loc, "accepted 2026-11-25 run: dev 1,247/1,381 (90.30%)", "1,247/1,381 (90.30%)",
       f"{p:,}/{t:,} ({pct(p, t)}%)", "fitness/reports/20261125T161156Z-c85026.json")
    sp = csvrows("stage11-subnode-population.csv")
    eq("EVD-S11-rows", "evidence-data", "site/evidence-data/manifest.json:1 (stage-11 note)", "population rows (310 non-composite + 12 composite)", 322, len(sp),
       "stage11-subnode-population.csv")
    eq("EVD-S11-pinnable", "evidence-data", "site/evidence-data/manifest.json:1 (stage-11 note)", "0 pinnable", 0,
       sum(int(x["uncovered_pinnable"]) for x in sp if x["uncovered_pinnable"]), "stage11-subnode-population.csv uncovered_pinnable")
    eq("EVD-S11-310", "evidence-data", "site/evidence-data/manifest.json:1 (stage-12 note)", "310 non-composite fail-closed stores", 310,
       sum(x["classification"] == "no-composite-store" for x in sp), "stage11-subnode-population.csv classification")
    s12 = csvrows("stage12-noncomposite-claims.csv")
    sc3 = next(x for x in s12 if x["claim"] == "SC3-recovery-classes")
    eq("EVD-S12-12", "evidence-data", "site/evidence-data/manifest.json:1 (stage-12 note)", "locator extension +12", "12 pass",
       re.search(r"(\d+) pass", sc3["rate"]).group(0), "stage12-noncomposite-claims.csv SC3")
    s13 = csvrows("stage13-elementspace-claims.csv")
    se9 = next(x for x in s13 if x["claim"] == "SE9")
    eq("EVD-S13-128of131", "evidence-data", "site/evidence-data/manifest.json:1 (stage-13 note)", "no-pool: 128/131 zero facet records", "128/131",
       se9["rate"], "stage13-elementspace-claims.csv SE9")
    mw = csvrows("mixedwrite-reps-claims.csv")
    mw16 = next(x for x in mw if x["claim"].startswith("MW16"))
    eq("EVD-MW16", "evidence-data", "site/evidence-data/manifest.json:1 (mixed-write note)", "MW16: 0 pinnable", "0 pinnable",
       re.search(r"0 pinnable", mw16["rate"]).group(0), "mixedwrite-reps-claims.csv MW16")
    # the notes' own rows: list-node sums
    r11 = collections.Counter(x["split"] for x in sp)
    add("EVD-S11-split", "evidence-data", "site/evidence-data/manifest.json:1", "stage-11 population split (informational)", "-",
        dict(r11), "stage11-subnode-population.csv", "PASS", "no site figure; recorded for reproducibility")


def audit_gallery() -> None:
    s = read(SITE / "gallery-data.js")
    d = json.loads(re.search(r"=\s*(\{.*\});?\s*$", s, re.S).group(1))
    for i, m in enumerate(d["meshes"], 1):
        sm = m["summary"]
        vs, ts = m["vertices"], m["triangles"]
        lo = [min(v[k] for v in vs) for k in range(3)]
        hi = [max(v[k] for v in vs) for k in range(3)]
        got = f"v={len(vs)} t={len(ts)} bbox={[round(x, 3) for x in lo]}..{[round(x, 3) for x in hi]}"
        if sm:
            want = f"v={sm['vertex_count']} t={sm['triangle_count']} bbox={sm['bounding_box']['min']}..{sm['bounding_box']['max']}"
            ok = (len(vs) == sm["vertex_count"] and len(ts) == sm["triangle_count"]
                  and [round(x, 3) for x in lo] == [round(x, 3) for x in sm["bounding_box"]["min"]]
                  and [round(x, 3) for x in hi] == [round(x, 3) for x in sm["bounding_box"]["max"]])
            src = "site/gallery-data.js meshes[].summary vs vertices/triangles"
            note = "internal consistency only; the embedded arrays were not regenerated from the corpus-free fixture"
        else:
            obj = sorted(DATA.glob("facet-soup-*.obj"))[0]
            lines = read(obj).splitlines()
            nv = sum(ln.startswith("v ") for ln in lines)
            nf = sum(ln.startswith("f ") for ln in lines)
            want = f"v={nv} t={nf} (OBJ)"
            ok = (len(vs) == nv and len(ts) == nf)
            src = rel(obj)
            note = "the G3 precedent mesh carries no summary; compared against the committed OBJ"
        add(f"GAL-MESH-{i}", "gallery-data", "site/gallery-data.js:1", f"mesh '{m['label']}': embedded arrays match the declared counts",
            want, got, src, "PASS" if ok else "FAIL", note)
    ins = re.search(r"window\.INSPECT_SAMPLE = (\{.*?\});\s*$", read(SITE / "gallery.html"), re.S | re.M)
    if ins:
        j = json.loads(ins.group(1))
        add("GAL-INSPECT", "gallery", site_loc("gallery.html", "window.INSPECT_SAMPLE"), "inspect sample is schema v1 with a size and version",
            f"schema_version={j['schema_version']} file_size={j['file_size']} version={j['detected_version']}", "same JSON", "site/gallery.html", "PASS",
            "internal; not regenerated")


def audit_exact_step_extra() -> None:
    import subprocess
    log = subprocess.run(["git", "log", "--oneline", "-300"], cwd=ROOT, capture_output=True, text=True).stdout
    for pr, tag in (("185", "dyn-80"), ("187", "dyn-77/dyn-81"), ("189", "dyn-121"), ("188", "dyn-123")):
        loc = site_loc("exact-step.html", f"#{pr} ·")
        hit = [ln for ln in log.splitlines() if f"(#{pr})" in ln]
        add(f"EXS-PR-{pr}", "exact-step:changes", loc, f"PR #{pr} merged to main ({tag})", f"#{pr} {tag}",
            hit[0] if hit else "not in git log -300", "git log (main history)", "PASS" if hit else "UNSUBSTANTIATED")
    eq("EXS-WAVE5-502", "exact-step", site_loc("exact-step.html", "Wave 5 was"), "Wave 5 502/1,381 (36.35%)", "502/1381=36.35",
       f"502/1381={pct(502, 1381)}", "arithmetic (dyn-160 verified the source row)")


def main() -> int:
    audit_index()
    audit_grind()
    audit_evidence()
    audit_gallery()
    audit_exact_step_extra()
    fields = ["check_id", "area", "site_file_line", "claim", "site_value", "recomputed_or_source_value", "source", "status", "note"]
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(CHECKS)
    c = collections.Counter(x["status"] for x in CHECKS)
    print(f"{len(CHECKS)} checks: " + ", ".join(f"{k}={v}" for k, v in sorted(c.items())), file=sys.stderr)
    for x in CHECKS:
        if x["status"] == "FAIL":
            print(f"FAIL {x['check_id']}: site={x['site_value']} recount={x['recomputed_or_source_value']} @ {x['site_file_line']}", file=sys.stderr)
    return 1 if c.get("FAIL") else 0


if __name__ == "__main__":
    raise SystemExit(main())
