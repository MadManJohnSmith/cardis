#!/usr/bin/env python3
"""Independent recount of dyn-776 (which recounted dyn-767).

Every observed value below is recomputed row by row from the committed
sources: the dyn-131 phase-2a status and negative-volume CSVs, crossed
against dyn-125 dev parts and dyn-52 topology refusals. The dyn-776
checks CSV (read read-only via ``git show`` from
``origin/fleet/dyn-776-dyn767-recount`` at its pinned commit, since its
PR is not merged into this base ``main`` @ 09d14457) supplies only the
expected column C001-C478 under audit; no dyn-776 aggregate feeds any
observed value. Predecessor checks CSVs in the dyn-195..dyn-767 chain
are likewise read read-only for their composition/sha gates inside
C001-C478.

Run::

    python scripts/triage/recount_dyn794_dyn776_from_phase2a_rows.py

Writes ``docs/evidence/data/dyn-794-dyn776-recount-checks.csv`` and
exits non-zero on any mismatch. CSV only: no corpus, no OCCT, no
held-out data.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
STATUS = DATA / "dyn-131-phase2a-checkfail-statuses.csv"
MEASURE = DATA / "dyn-131-phase2a-negative-volume.csv"
DEV125 = DATA / "dyn-125-dev-parts.csv"
REFUSALS52 = DATA / "topology-refusals-parts.csv"
OUT = DATA / "dyn-794-dyn776-recount-checks.csv"
ORACLE767_PATH = "docs/evidence/data/dyn-767-dyn746-recount-checks.csv"
ORACLE767_SHA = "92ef84cebf5f6b87c1ebed9026814c0f1f1721ca67419b27c6e0872fbb231cbc"
ORACLE767_REFS = ("02c64ca5d51cccd91db7c2edd62f4e9965fa8ffa",
                  "origin/fleet/dyn-767-dyn746-recount",
                  "fleet/dyn-767-dyn746-recount",
                  "origin/t3/dyn-767-dyn746-recount",
                  "t3/dyn-767-dyn746-recount")
ORACLE776_PATH = "docs/evidence/data/dyn-776-dyn767-recount-checks.csv"
ORACLE776_SHA = "3af114aa80aec93b20fc7ed5bd344a362c29dd6239b47919eccb950f656dfc44"
ORACLE776_REFS = ("ba7ff1488fc88e9a639082322aa51e01677d979c",
                  "origin/fleet/dyn-776-dyn767-recount",
                  "fleet/dyn-776-dyn767-recount",
                  "origin/t3/dyn-776-dyn767-recount",
                  "t3/dyn-776-dyn767-recount")
ORACLE746_PATH = "docs/evidence/data/dyn-746-dyn724-recount-checks.csv"
ORACLE746_SHA = "12adf5ad72a4d5d3b25375676666e460231dfe2ae713a1df31890d7d9755cfa3"
ORACLE746_REFS = ("c926b29a8ffe39177eeff8fb3d8ef863061f8fb1",
                  "origin/fleet/dyn-746-dyn724-recount",
                  "fleet/dyn-746-dyn724-recount",
                  "origin/t3/dyn-746-dyn724-recount",
                  "t3/dyn-746-dyn724-recount")
ORACLE724_PATH = "docs/evidence/data/dyn-724-dyn708-recount-checks.csv"
ORACLE724_SHA = "4febb4ec56651ecfe97fef9373407c338c5b18cb20c65dfc7bc2952b150fa77b"
ORACLE724_REFS = ("6bc663f36f2170724171769051954917f82b4e1a",
                  "origin/fleet/dyn-724-dyn708-recount",
                  "fleet/dyn-724-dyn708-recount",
                  "origin/t3/dyn-724-dyn708-recount",
                  "t3/dyn-724-dyn708-recount")
ORACLE708_PATH = "docs/evidence/data/dyn-708-dyn695-recount-checks.csv"
ORACLE708_SHA = "b00e32a17f8cc9f61122d7e088c8e847da2e2dedc0aef27de4fc7faed4c5d078"
ORACLE708_REFS = ("7f0115f87243f2b2aa39e28e48c664a013aaa16c",
                  "origin/fleet/dyn-708-dyn695-recount",
                  "fleet/dyn-708-dyn695-recount",
                  "origin/t3/dyn-708-dyn695-recount",
                  "t3/dyn-708-dyn695-recount")
ORACLE628_PATH = "docs/evidence/data/dyn-628-dyn616-recount-checks.csv"
ORACLE628_SHA = "59c2f9be302a6e7c79760157e8aefe94050070f985cc130caaad00753f87a058"
ORACLE628_REFS = ("0c1b817aaf9511bf094d87dfa0cda7086375d19c",
                  "origin/fleet/dyn-628-dyn616-recount",
                  "fleet/dyn-628-dyn616-recount",
                  "origin/t3/dyn-628-dyn616-recount",
                  "t3/dyn-628-dyn616-recount")
ORACLE643_PATH = "docs/evidence/data/dyn-643-dyn628-recount-checks.csv"
ORACLE643_SHA = "97f1b0fccb0a24d9db9f645bb0c131616e32c572c6bc2f05cdad1439f7e3c43b"
ORACLE643_REFS = ("db4e4dc86c7070a7f091c24ebcfe83b5e212cbf5",
                  "origin/fleet/dyn-643-dyn628-recount",
                  "fleet/dyn-643-dyn628-recount",
                  "origin/t3/dyn-643-dyn628-recount",
                  "t3/dyn-643-dyn628-recount")
ORACLE659_PATH = "docs/evidence/data/dyn-659-dyn643-recount-checks.csv"
ORACLE659_SHA = "de284f85ab52feec2a3ef3c6448a977f6924a7befae7f9b8107e93824e891453"
ORACLE659_REFS = ("7bcd979093907c1370e455561f7720bdb0411ede",
                  "origin/fleet/dyn-659-dyn643-recount",
                  "fleet/dyn-659-dyn643-recount",
                  "origin/t3/dyn-659-dyn643-recount",
                  "t3/dyn-659-dyn643-recount")
ORACLE616_PATH = "docs/evidence/data/dyn-616-dyn603-recount-checks.csv"
ORACLE616_SHA = "26564d30fa75bc3d15c99d186fefdcf6b0c2c69d25c7750ee4ec2503c793e5ad"
ORACLE616_REFS = ("c944b8957ad6570207e92e8f84b04d21a1cfe728",
                  "origin/fleet/dyn-616-dyn603-recount",
                  "fleet/dyn-616-dyn603-recount",
                  "origin/t3/dyn-616-dyn603-recount",
                  "t3/dyn-616-dyn603-recount")
INV = "BRepCheck_InvalidWire"
SLF = "BRepCheck_SelfIntersectingWire"
NEG_PREFIX = "75756ce67e"
ORACLE505_PATH = "docs/evidence/data/dyn-505-dyn488-recount-checks.csv"
ORACLE505_SHA = "6371f48ef218e09d66048e7fc5fb5efe3b1ba183b6a76e20f77d897598ebbca0"
ORACLE505_REFS = ("origin/fleet/dyn-505-dyn488-recount",
                  "fleet/dyn-505-dyn488-recount",
                  "origin/t3/dyn-505-dyn488-recount",
                  "t3/dyn-505-dyn488-recount", "origin/main", "main",
                  "50d08aec32361853dc87752c35a7198e58f6a540")
ORACLE535_PATH = "docs/evidence/data/dyn-535-dyn518-recount-checks.csv"
ORACLE535_SHA = "54c25cca45a390aaca2b660f68c5523ce8a30c66ff7b2bd344d2bf75c3c6a6fc"
ORACLE535_REFS = ("origin/fleet/dyn-535-dyn518-recount",
                  "fleet/dyn-535-dyn518-recount",
                  "origin/main", "main",
                  "d99f851db79364b51378bb8b412322d5e2c1ad5d")
ORACLE546_PATH = "docs/evidence/data/dyn-546-dyn535-recount-checks.csv"
ORACLE546_SHA = "b98782099c75fcd3dc42ed9fdfe974837fcc83fcc83f70117d41b5477e943207"
ORACLE546_REFS = ("origin/fleet/dyn-546-dyn535-recount",
                  "fleet/dyn-546-dyn535-recount",
                  "origin/main", "main",
                  "e42c3f866ce093e086fb43625fc4279049a9e5b4")
ORACLE558_PATH = "docs/evidence/data/dyn-558-dyn546-recount-checks.csv"
ORACLE558_SHA = "4fee4e0a2e792d264d1f954d8dd6f67c00eee9cbee3d3c9eec7c647f51a4b869"
ORACLE558_REFS = ("origin/fleet/dyn-558-dyn546-recount",
                  "fleet/dyn-558-dyn546-recount",
                  "origin/main", "main",
                  "4a45bb7358db23429b5d402811ccc05e5e9862b0")
ORACLE603_PATH = "docs/evidence/data/dyn-603-dyn588-recount-checks.csv"
ORACLE603_SHA = "98a4a683e6d072a363236cbeb28f914401cdd237952e8f1e2bb15ef8937ad3a9"
ORACLE603_REFS = ("37ba1c78f1120af96871032679f1c894b000084b",
                  "origin/fleet/dyn-603-dyn588-recount",
                  "fleet/dyn-603-dyn588-recount",
                  "origin/t3/dyn-603-dyn588-recount",
                  "t3/dyn-603-dyn588-recount")
ORACLE588_PATH = "docs/evidence/data/dyn-588-dyn577-recount-checks.csv"
ORACLE588_SHA = "60ef1d9684032cd74f8745651f6596e1adb485b9ba36de303eca00830c5dfb8b"
ORACLE588_REFS = ("9217fe44d68d3e91db7677a694e732b812f52f5a",
                  "origin/fleet/dyn-588-dyn577-recount",
                  "fleet/dyn-588-dyn577-recount",
                  "origin/t3/dyn-588-dyn577-recount",
                  "t3/dyn-588-dyn577-recount")
ORACLE577_PATH = "docs/evidence/data/dyn-577-dyn565-recount-checks.csv"
ORACLE577_SHA = "43076ffa46a36d5ff2a7c590ac0ce3f5019d6c31f47dda2f6110e7b0e2325a94"
ORACLE577_REFS = ("3b4e03f20f245ba51c161e9f0f07145a33a114b6",
                  "origin/fleet/dyn-577-dyn565-recount",
                  "fleet/dyn-577-dyn565-recount",
                  "origin/t3/dyn-577-dyn565-recount",
                  "t3/dyn-577-dyn565-recount")
ORACLE565_PATH = "docs/evidence/data/dyn-565-dyn558-recount-checks.csv"
ORACLE565_SHA = "dcbc684f398a196b8fbb56ca41209ebee9f6acb774be27d03dd63f76ccf2f1ac"
ORACLE565_REFS = ("54014bbefe5038144fc0fa7492143eda0841c9d1",
                  "origin/fleet/dyn-565-dyn558-recount",
                  "fleet/dyn-565-dyn558-recount",
                  "origin/t3/dyn-565-dyn558-recount",
                  "t3/dyn-565-dyn558-recount")
ORACLE518_PATH = "docs/evidence/data/dyn-518-dyn505-recount-checks.csv"
ORACLE518_SHA = "c0f03505042f1660a5735deb76cd00b92f0f07ec5deccb1afd34db8c5998680b"
ORACLE518_REFS = ("origin/fleet/dyn-518-dyn505-recount",
                  "fleet/dyn-518-dyn505-recount",
                  "origin/main", "main",
                  "6a0180a05fdf8aba5da0cb5f4f141ccacf774ea6")
ORACLE488_PATH = "docs/evidence/data/dyn-488-dyn480-recount-checks.csv"
ORACLE488_SHA = "18fee17657f2a08ca0a49c8369d37ffab8ea46c02dcf00873e245281c95ec05a"
ORACLE488_REFS = ("origin/fleet/dyn-488-dyn480-recount",
                  "fleet/dyn-488-dyn480-recount",
                  "origin/t3/dyn-488-dyn480-recount",
                  "t3/dyn-488-dyn480-recount", "origin/main", "main",
                  "472e236e9ba0ce64196fa60db7897f8e6993b5f1")
ORACLE480_PATH = "docs/evidence/data/dyn-480-dyn463-recount-checks.csv"
ORACLE480_REFS = ("origin/fleet/dyn-480-dyn463-recount",
                  "fleet/dyn-480-dyn463-recount",
                  "origin/t3/dyn-480-dyn463-recount",
                  "t3/dyn-480-dyn463-recount", "origin/main", "main",
                  "a2f8e7e4eb69ca376d1c3bdd649c8bcb2666fc60")
ORACLE463_PATH = "docs/evidence/data/dyn-463-dyn453-recount-checks.csv"
ORACLE463_REFS = ("origin/fleet/dyn-463-dyn453-recount",
                  "fleet/dyn-463-dyn453-recount",
                  "origin/t3/dyn-463-dyn453-recount",
                  "t3/dyn-463-dyn453-recount", "origin/main", "main",
                  "0ddcca8873f9b6bc90705dbb2434d374537f2881")


def read_rows(path):
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def body_rows(raw):
    return list(csv.reader(io.StringIO(raw.decode("utf-8"))))[1:]


def resolve(repo_path, refs):
    local = ROOT / repo_path
    if local.exists():
        return local.read_bytes()
    for ref in refs:
        got = subprocess.run(["git", "show", f"{ref}:{repo_path}"], cwd=ROOT,
                             capture_output=True, check=False)
        if got.returncode == 0 and got.stdout:
            return got.stdout
    raise SystemExit(f"not found locally or on {refs}")


def prefix_path(ticket):
    matches = sorted(DATA.glob(f"dyn-{ticket}-*-checks.csv"))
    if not matches:
        raise SystemExit(f"dyn-{ticket} checks CSV missing in tree")
    return matches[0]


def median_of(values):
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def pattern_of(row):
    toks = tuple(t.removeprefix("BRepCheck_")
                 for t in row["occt_statuses"].split(";"))
    if toks == ("InvalidWire",):
        return "InvPure"
    if toks == ("SelfIntersectingWire",):
        return "SelfPure"
    return "Mixed"


def main():
    status = read_rows(STATUS)
    measure = read_rows(MEASURE)
    dev_all = read_rows(DEV125)
    ref_all = read_rows(REFUSALS52)
    oracle708_raw = resolve(ORACLE708_PATH, ORACLE708_REFS)
    oracle746_raw = resolve(ORACLE746_PATH, ORACLE746_REFS)
    oracle767_raw = resolve(ORACLE767_PATH, ORACLE767_REFS)
    oracle776_raw = resolve(ORACLE776_PATH, ORACLE776_REFS)
    oracle724_raw = resolve(ORACLE724_PATH, ORACLE724_REFS)
    oracle643_raw = resolve(ORACLE643_PATH, ORACLE643_REFS)
    oracle659_raw = resolve(ORACLE659_PATH, ORACLE659_REFS)
    oracle628_raw = resolve(ORACLE628_PATH, ORACLE628_REFS)
    oracle616_raw = resolve(ORACLE616_PATH, ORACLE616_REFS)
    oracle603_raw = resolve(ORACLE603_PATH, ORACLE603_REFS)
    oracle588_raw = resolve(ORACLE588_PATH, ORACLE588_REFS)
    oracle577_raw = resolve(ORACLE577_PATH, ORACLE577_REFS)
    oracle565_raw = resolve(ORACLE565_PATH, ORACLE565_REFS)
    oracle558_raw = resolve(ORACLE558_PATH, ORACLE558_REFS)
    oracle546_raw = resolve(ORACLE546_PATH, ORACLE546_REFS)
    oracle535_raw = resolve(ORACLE535_PATH, ORACLE535_REFS)
    oracle518_raw = resolve(ORACLE518_PATH, ORACLE518_REFS)
    oracle505_raw = resolve(ORACLE505_PATH, ORACLE505_REFS)
    oracle488_raw = resolve(ORACLE488_PATH, ORACLE488_REFS)
    oracle = {r[0]: r for r in body_rows(oracle776_raw)}
    by_id = {r["part_id"]: r for r in status}
    dev = {r["sha256"]: r for r in dev_all}
    ref52 = {r["sha256"]: r for r in ref_all}
    neg_id = next(p for p in by_id if p.startswith(NEG_PREFIX))
    out_rows = []
    obs = {}

    def emit(cid):
        exp = oracle[cid]
        seen = str(obs[cid])
        out_rows.append([cid, exp[1], exp[2], exp[3], seen,
                         "MATCH" if exp[3] == seen else "MISMATCH"])

    def emit_new(cid, category, description, expected, observed):
        exp, seen = str(expected), str(observed)
        out_rows.append([cid, category, description, exp, seen,
                         "MATCH" if exp == seen else "MISMATCH"])

    def emit_range(first, last):
        for num in range(first, last + 1):
            emit(f"C{num:03d}")

    # C001-C004: hashes of the four primary sources, recomputed here.
    for cid, path in zip(("C001", "C002", "C003", "C004"),
                         (STATUS, MEASURE, DEV125, REFUSALS52)):
        obs[cid] = digest(path.read_bytes())
    emit_range(1, 4)

    short = [r["primary_cause"].removeprefix("BRepCheck_") for r in status]
    token_sets = [set(r["occt_statuses"].split(";")) for r in status]
    total_bad = sum(int(r["brepcheck_bad_wires"]) for r in status)
    total_seam = sum(int(r["brepcheck_seam_edges"]) for r in status)
    obs.update({
        "C005": len(status), "C006": len(by_id),
        "C007": sum(r["status"] == "validation_failed" for r in status),
        "C008": sum(r["status"] == "exact_ok" for r in status),
        "C009": sum(p == "InvalidWire" for p in short),
        "C010": sum(p == "SelfIntersectingWire" for p in short),
        "C011": ";".join(sorted({r["primary_cause"] for r in status})),
        "C012": sum(r["brepcheck_source"] == "wire-census" for r in status),
        "C013": sum("BRepCheck_CheckFail" in r["primary_cause"] + r["occt_statuses"]
                    for r in status),
        "C014": sum(r["primary_cause"] == r["occt_statuses"].split(";")[0]
                    for r in status),
        "C015": sum(t == {SLF} for t in token_sets),
        "C016": sum(t == {INV} for t in token_sets),
        "C017": sum(t == {INV, SLF} for t in token_sets),
        "C018": sum(r["rule1_ok"] == "True" for r in status),
        "C019": sum(r["rule2_ok"] == "False" for r in status),
        "C020": sum(r["rule3_ok"] == "True" for r in status),
        "C021": sum(r["rule3_ok"] == "False" for r in status),
        "C022": ";".join(r["part_id"][:10] for r in status
                         if r["rule3_ok"] == "False"),
        "C023": total_bad, "C024": total_seam,
        "C025": sum(int(r["brepcheck_bad_wires"]) > 0 for r in status),
        "C026": sum(int(r["n_solids"]) for r in status),
    })
    emit_range(5, 26)

    def rep(prefix):
        r = next(x for x in status if x["part_id"].startswith(prefix))
        return ";".join((r["brepcheck_bad_wires"], r["brepcheck_seam_edges"],
                         r["n_solids"], r["rule3_ok"]))

    obs["C027"], obs["C028"] = rep("04adbcb7d6"), rep(NEG_PREFIX)
    emit_range(27, 28)

    def refusal_rebuilt(r):
        return (f"rule2: solids={r['n_solids']} valid=False free_edges=0 "
                f"volume={r['volume_mm3']} "
                f"statuses={r['occt_statuses'].split(';')} "
                f"brepcheck=wire-census:bad_wires={r['brepcheck_bad_wires']},"
                f"seam_edges={r['brepcheck_seam_edges']}")

    obs["C029"] = sum(refusal_rebuilt(r) == r["refusal"] for r in status)
    obs["C030"] = sum(math.isclose(
        abs(float(r["volume_mm3"]) - float(r["mesh_volume_mm3"]))
        / float(r["mesh_volume_mm3"]), float(r["rel_volume_err"]),
        rel_tol=1e-12, abs_tol=1e-18) for r in status)
    emit_range(29, 30)

    group = [r for r in dev_all if r["primary_cause"] == "BRepCheck_CheckFail"]
    flag = {"1": "True", "0": "False", "True": "True", "False": "False"}
    obs.update({
        "C031": len(group), "C032": set(by_id) == {r["sha256"] for r in group},
        "C033": sum(r["occt_statuses"] == "BRepCheck_CheckFail" for r in group),
        "C034": sum((flag[dev[p]["rule1_ok"]], flag[dev[p]["rule2_ok"]],
                     flag[dev[p]["rule3_ok"]])
                    == (r["rule1_ok"], r["rule2_ok"], r["rule3_ok"])
                    for p, r in by_id.items()),
        "C035": sum(all(dev[p][k] == r[k] for k in
                        ("n_solids", "n_faces", "mesh_volume_mm3",
                         "max_vertex_dist_mm")) for p, r in by_id.items()),
        "C036": sum(dev[p]["volume_mm3"] == r["volume_mm3"]
                    for p, r in by_id.items()),
        "C037": sum(dev[p]["rel_volume_err"] == r["rel_volume_err"]
                    for p, r in by_id.items()),
        "C038": ";".join(r["part_id"][:10] for p, r in by_id.items()
                         if dev[p]["volume_mm3"] != r["volume_mm3"]),
        "C039": sum(dev[p]["local_path"].startswith("corpus/")
                    for p in by_id),
        "C040": sum("heldout" in dev[p]["local_path"].lower()
                    for p in by_id),
    })
    emit_range(31, 40)

    summary = {r["metric"]: r["value"] for r in measure
               if r["scope"] == "summary"}
    per_solid = {}
    for r in measure:
        if r["scope"] != "summary":
            per_solid.setdefault(r["scope"], {})[r["metric"]] = r["value"]
    s0, s1 = per_solid.get("solid-0", {}), per_solid.get("solid-1", {})
    obs.update({
        "C041": len(measure), "C042": len({r["part_id"] for r in measure}),
        "C043": measure[0]["part_id"] if measure else "",
        "C044": sum(r["scope"] == "summary" for r in measure),
        "C045": sum(r["scope"] == "solid-0" for r in measure),
        "C046": sum(r["scope"] == "solid-1" for r in measure),
        "C047": sum(n - 1 for n in Counter((r["scope"], r["metric"])
                                           for r in measure).values() if n > 1),
    })
    emit_range(41, 47)
    for cid, metric in zip([f"C{i:03d}" for i in range(48, 64)],
                           ("step_sha256", "step_bytes", "n_solids", "n_shells",
                            "n_faces_step", "n_faces_occt", "is_valid",
                            "total_volume_mm3", "solid_volume_sum_mm3",
                            "reversed_solid_volume_sum_mm3",
                            "total_minus_solid_sum_mm3",
                            "per_solid_negative_count", "has_voids",
                            "shared_faces", "faces_extent_gt_10mm",
                            "mesh_volume_mm3")):
        obs[cid] = summary.get(metric, "")
    emit_range(48, 63)
    solid_sum = float(s0["volume_mm3"]) + float(s1["volume_mm3"])
    obs.update({
        "C064": s0.get("volume_mm3", ""), "C065": s1.get("volume_mm3", ""),
        "C066": repr(-float(s0.get("volume_mm3", "nan"))),
        "C067": repr(-float(s1.get("volume_mm3", "nan"))),
        "C068": repr(solid_sum),
        "C069": repr(float(s0["reversed_volume_mm3"])
                     + float(s1["reversed_volume_mm3"])),
        "C070": repr(float(summary["total_volume_mm3"]) - solid_sum),
        "C071": sum(float(s["volume_mm3"]) < 0 for s in (s0, s1)),
        "C072": f"{s0.get('shell_orientation', '')};{s1.get('shell_orientation', '')}",
        "C073": f"{s0.get('solid_orientation', '')};{s1.get('solid_orientation', '')}",
        "C074": int(s0["n_shells"]) + int(s1["n_shells"]),
        "C075": int(s0["n_faces"]) + int(s1["n_faces"]),
        "C076": int(s0["faces_extent_gt_10mm"]) + int(s1["faces_extent_gt_10mm"]),
        "C077": f"{s0.get('is_valid', '')};{s1.get('is_valid', '')}",
        "C078": by_id[neg_id]["volume_mm3"],
        "C079": by_id[neg_id]["mesh_volume_mm3"],
        "C080": by_id[neg_id]["n_solids"], "C081": by_id[neg_id]["n_faces"],
    })
    emit_range(64, 81)
    exact_axes, within_all, nonexact = 0, True, []
    for ax in ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax"):
        pool = (float(s0[f"bbox_{ax}"]), float(s1[f"bbox_{ax}"]))
        union = min(pool) if ax.endswith("min") else max(pool)
        step_val = float(summary[f"step_bbox_{ax}"])
        if step_val == union:
            exact_axes += 1
        else:
            nonexact.append(ax)
        within_all &= abs(step_val - union) <= 1e-9
    obs["C082"], obs["C083"] = exact_axes, within_all
    emit_range(82, 83)
    for cid, metric in zip([f"C{i:03d}" for i in range(84, 90)],
                           ("mesh_bbox_xmin", "mesh_bbox_xmax", "step_bbox_xmin",
                            "step_bbox_xmax", "step_bbox_zmin", "step_bbox_zmax")):
        obs[cid] = summary.get(metric, "")
    emit_range(84, 89)

    family = [r for r in group
              if (r["rule1_ok"], r["rule2_ok"], r["rule3_ok"]) == ("1", "0", "1")]
    family_ids = {r["sha256"] for r in family}
    join_ids = [p for p in by_id
                if ref52.get(p, {}).get("sub_mechanism") == "occt-checkfail"]
    pid04 = next(p for p in by_id if p.startswith("04adbcb7d6"))
    pid358 = next(p for p in by_id if p.startswith("3586266398"))
    join_bad = sum(int(by_id[p]["brepcheck_bad_wires"]) for p in join_ids)
    join_seam = sum(int(by_id[p]["brepcheck_seam_edges"]) for p in join_ids)
    join52_bad = sum(int(ref52[p]["deep_bad_wires"]) for p in join_ids)
    join52_seam = sum(int(ref52[p]["deep_seam_edges"]) for p in join_ids)
    obs.update({
        "C090": len(family), "C091": family_ids == set(by_id) - {neg_id},
        "C092": family_ids <= set(by_id), "C093": len(join_ids),
        "C094": join52_bad, "C095": join52_seam,
        "C096": sum(int(ref52[p]["deep_bad_shells"]) for p in join_ids),
        "C097": set(join_ids) <= family_ids <= set(by_id),
        "C098": ";".join(p[:10] for p in by_id if p in family_ids - set(join_ids)),
        "C099": ref52[pid04]["sub_mechanism"],
        "C100": ref52[neg_id]["sub_mechanism"],
        "C101": len(join_ids),
        "C102": ";".join(r["part_id"][:10] for r in status
                         if r["part_id"] not in set(join_ids)),
        "C103": join_bad, "C104": join_seam,
        "C105": join_bad + int(by_id[pid04]["brepcheck_bad_wires"])
        + int(by_id[neg_id]["brepcheck_bad_wires"]),
        "C106": join_seam + int(by_id[pid04]["brepcheck_seam_edges"])
        + int(by_id[neg_id]["brepcheck_seam_edges"]),
        "C107": sum(by_id[p]["brepcheck_bad_wires"] == ref52[p]["deep_bad_wires"]
                    for p in join_ids),
        "C108": sum(by_id[p]["brepcheck_seam_edges"] == ref52[p]["deep_seam_edges"]
                    for p in join_ids),
        "C109": ";".join(p[:10] for p in join_ids
                         if by_id[p]["brepcheck_bad_wires"]
                         != ref52[p]["deep_bad_wires"]),
        "C110": f"{by_id[pid358]['brepcheck_bad_wires']};{ref52[pid358]['deep_bad_wires']}",
        "C111": join_bad - join52_bad,
    })
    emit_range(90, 111)

    raw195 = prefix_path(195).read_bytes()
    rows195 = body_rows(raw195)
    obs["C112"] = len(rows195)
    obs["C113"] = sum(r[3] == r[4] and r[5] == "MATCH" for r in rows195)
    obs["C114"] = digest(raw195)
    emit_range(112, 114)
    lines = {t: prefix_path(t).read_bytes().splitlines()
             for t in (206, 213, 220, 225)}
    rows213 = body_rows(prefix_path(213).read_bytes())
    obs["C115"] = (f"{len(rows213)} rows; first111==dyn206:"
                   f"{lines[213][1:112] == lines[206][1:112]}; "
                   f"tail3==provenance:{rows213[-3:] == out_rows[111:114]}")
    emit("C115")
    rows220 = body_rows(prefix_path(220).read_bytes())
    obs["C116"] = (f"{len(rows220)} rows; first114==dyn213:"
                   f"{lines[220][1:115] == lines[213][1:115]}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in rows220)}")
    emit("C116")

    for idx, cid in enumerate([f"C{j:03d}" for j in range(117, 129)]):
        r = status[idx]
        obs[cid] = ";".join((r["primary_cause"].removeprefix("BRepCheck_"),
                             r["brepcheck_bad_wires"], r["brepcheck_seam_edges"],
                             r["n_solids"], r["rule3_ok"]))
    emit_range(117, 128)

    def gate(cid, sha_cid, raw, n_rows):
        rows = body_rows(raw)
        obs[cid] = (f"{len(rows)} rows; first{n_rows}==recomputed:"
                    f"{rows == out_rows}; "
                    f"allMATCH:{all(r[5] == 'MATCH' for r in rows)}")
        emit(cid)
        obs[sha_cid] = digest(raw)
        emit(sha_cid)

    raw231 = prefix_path(231).read_bytes()
    rows231 = body_rows(raw231)
    obs["C129"] = (f"{len(rows231)} rows; first128==dyn225:"
                   f"{raw231.splitlines()[1:129] == lines[225][1:129]}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in rows231)}")
    emit("C129")
    obs["C130"] = digest(raw231)
    emit("C130")

    for cid, prefix in zip([f"C{i:03d}" for i in range(131, 141)],
                           ("2b7d5e73dd", "3586266398", "5eac5773b3", "6a53ddc2d2",
                            "998e4b3944", "9da604ebd4", "b04ed01f8a", "c0315f35c8",
                            "c93c92f909", "e4f41b6c48")):
        pid = next(p for p in by_id if p.startswith(prefix))
        obs[cid] = f"{ref52[pid]['deep_bad_wires']};{ref52[pid]['deep_seam_edges']}"
    emit_range(131, 140)

    bad_prim, seam_prim = defaultdict(int), defaultdict(int)
    bad_sol, seam_sol, faces_sol, sum_sol = (defaultdict(int) for _ in range(4))
    faces_prim, sum_prim, bad_pat, seam_pat, pat_fg = (defaultdict(int)
                                                       for _ in range(5))
    for r in status:
        b = int(r["brepcheck_bad_wires"])
        s = int(r["brepcheck_seam_edges"])
        bad_prim[r["primary_cause"]] += b
        seam_prim[r["primary_cause"]] += s
        bad_sol[r["n_solids"]] += b
        seam_sol[r["n_solids"]] += s
        faces_sol[r["n_solids"]] += int(r["n_faces"])
        sum_sol[r["n_solids"]] += b + s
        faces_prim[r["primary_cause"]] += int(r["n_faces"])
        sum_prim[r["primary_cause"]] += b + s
        bad_pat[pattern_of(r)] += b
        seam_pat[pattern_of(r)] += s
        pat_fg[pattern_of(r)] += b + s
    rel_desc = sorted(status, key=lambda r: float(r["rel_volume_err"]),
                      reverse=True)
    rel_asc = sorted(status, key=lambda r: float(r["rel_volume_err"]))

    def rel_at(k):
        return (f"{rel_desc[k]['part_id'][:10]}:{rel_desc[k]['rel_volume_err']};"
                f"{rel_asc[k]['part_id'][:10]}:{rel_asc[k]['rel_volume_err']}")

    def blk(cid, value):
        obs[cid] = value
        emit(cid)

    def full_desc(cid, key, fmt):
        blk(cid, ";".join(fmt(r) for r in sorted(status, key=key, reverse=True)))

    def subset(cid, pred):
        sel = [r for r in status if pred(r)]
        blk(cid, f"{len(sel)};" + ";".join(r["part_id"][:10] for r in sel))

    def spans(scope_map, prefix):
        return ";".join(repr(float(scope_map[f"{prefix}{ax}max"])
                             - float(scope_map[f"{prefix}{ax}min"]))
                        for ax in ("x", "y", "z"))

    def centers(scope_map, prefix):
        return ";".join(repr((float(scope_map[f"{prefix}{ax}min"])
                              + float(scope_map[f"{prefix}{ax}max"])) / 2)
                        for ax in ("x", "y", "z"))

    def gate_ticket(cid, sha_cid, ticket, n_rows):
        gate(cid, sha_cid, prefix_path(ticket).read_bytes(), n_rows)

    gate_ticket("C141", "C142", 235, 140)
    blk("C143", f"{bad_prim[INV]};{bad_prim[SLF]};{bad_prim[INV] + bad_prim[SLF]}")
    blk("C144", f"{seam_prim[INV]};{seam_prim[SLF]};{seam_prim[INV] + seam_prim[SLF]}")
    blk("C145", f"{bad_sol['1']};{bad_sol['2']};{seam_sol['1']};{seam_sol['2']}")
    blk("C146", f"{faces_sol['1'] + faces_sol['2']};{faces_sol['1']};{faces_sol['2']}")
    blk("C147", ";".join(r["part_id"][:10] for r in status
                         if int(r["brepcheck_seam_edges"]) == 0))
    js = sorted(join_ids, key=lambda p: p[:10])
    blk("C148", ";".join(str(int(by_id[p]["brepcheck_bad_wires"])
                            - int(ref52[p]["deep_bad_wires"])) for p in js)
        + "|" + ";".join(str(int(by_id[p]["brepcheck_seam_edges"])
                             - int(ref52[p]["deep_seam_edges"])) for p in js))
    blk("C149", ";".join(nonexact))
    blk("C150", f"{by_id[pid04]['volume_mm3']};{dev[pid04]['volume_mm3']}")
    gate_ticket("C151", "C152", 239, 150)
    blk("C153", f"{faces_prim[INV]};{faces_prim[SLF]};{faces_prim[INV] + faces_prim[SLF]}")
    blk("C154", f"{sum_prim[INV]};{sum_prim[SLF]};{sum_prim[INV] + sum_prim[SLF]}")
    max_bad = max(int(r["brepcheck_bad_wires"]) for r in status)
    max_seam = max(int(r["brepcheck_seam_edges"]) for r in status)
    blk("C155", ";".join(f"{r['part_id'][:10]}:{r['brepcheck_bad_wires']}"
                         for r in status if int(r["brepcheck_bad_wires"]) == max_bad)
        + ";" + ",".join(f"{r['part_id'][:10]}:{r['brepcheck_seam_edges']}"
                         for r in status if int(r["brepcheck_seam_edges"]) == max_seam))
    subset("C156", lambda r: int(r["brepcheck_bad_wires"]) >= 10)
    subset("C157", lambda r: int(r["brepcheck_seam_edges"]) >= 20)
    blk("C158", f"{rel_desc[0]['part_id'][:10]}:{rel_desc[0]['rel_volume_err']};"
                f"{rel_desc[-1]['part_id'][:10]}:{rel_desc[-1]['rel_volume_err']}")
    blk("C159", f"{repr(float(s0['volume_mm3']) - float(s1['volume_mm3']))};"
                f"{int(s0['n_faces']) - int(s1['n_faces'])};"
                f"{int(s0['faces_extent_gt_10mm']) - int(s1['faces_extent_gt_10mm'])}")
    tok_counts = Counter(t for r in status for t in r["occt_statuses"].split(";"))
    blk("C160", f"{tok_counts[INV]};{tok_counts[SLF]}")
    gate_ticket("C161", "C162", 241, 160)
    blk("C163", f"{sum_sol['1']};{sum_sol['2']};{sum_sol['1'] + sum_sol['2']}")
    fmax = max(status, key=lambda r: int(r["n_faces"]))
    fmin = min(status, key=lambda r: int(r["n_faces"]))
    blk("C164", f"{fmax['part_id'][:10]}:{fmax['n_faces']};"
                f"{fmin['part_id'][:10]}:{fmin['n_faces']}")
    subset("C165", lambda r: int(r["brepcheck_bad_wires"])
           + int(r["brepcheck_seam_edges"]) >= 20)
    blk("C166", f"{join52_bad + join52_seam};{join_bad + join_seam}")
    mesh_vol = float(summary["mesh_volume_mm3"])
    total_vol = float(summary["total_volume_mm3"])
    blk("C167", f"{repr(mesh_vol - total_vol)};{repr(abs(total_vol) / mesh_vol)}")
    cross = Counter()
    for r in status:
        cross[(r["primary_cause"], pattern_of(r))] += 1
    blk("C168", f"{cross[(INV, 'InvPure')]};{cross[(INV, 'Mixed')]};"
                f"{cross[(SLF, 'SelfPure')]}")
    full_desc("C169", lambda r: int(r["brepcheck_bad_wires"]),
              lambda r: f"{r['part_id'][:10]}:{r['brepcheck_bad_wires']}")
    blk("C170", rel_at(1))
    gate_ticket("C171", "C172", 244, 170)
    full_desc("C173", lambda r: int(r["brepcheck_seam_edges"]),
              lambda r: f"{r['part_id'][:10]}:{r['brepcheck_seam_edges']}")
    full_desc("C174", lambda r: int(r["brepcheck_bad_wires"])
              + int(r["brepcheck_seam_edges"]),
              lambda r: f"{r['part_id'][:10]}:"
                        f"{int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges'])}")
    dmax = max(status, key=lambda r: float(r["max_vertex_dist_mm"]))
    dmin = min(status, key=lambda r: float(r["max_vertex_dist_mm"]))
    blk("C175", f"{dmax['part_id'][:10]}:{dmax['max_vertex_dist_mm']};"
                f"{dmin['part_id'][:10]}:{dmin['max_vertex_dist_mm']}")
    subset("C176", lambda r: int(r["brepcheck_bad_wires"])
           + int(r["brepcheck_seam_edges"]) < 10)
    blk("C177", repr(float(s1["volume_mm3"]) / float(s0["volume_mm3"])))
    blk("C178", spans(summary, "step_bbox_"))
    join_faces = sum(int(by_id[p]["n_faces"]) for p in join_ids)
    nonjoin = [r for r in status if r["part_id"] not in set(join_ids)]
    nonjoin_faces = sum(int(r["n_faces"]) for r in nonjoin)
    blk("C179", f"{join_faces};{nonjoin_faces};{join_faces + nonjoin_faces}")
    blk("C180", rel_at(2))
    gate_ticket("C181", "C182", 247, 180)
    full_desc("C183", lambda r: float(r["max_vertex_dist_mm"]),
              lambda r: f"{r['part_id'][:10]}:{r['max_vertex_dist_mm']}")
    full_desc("C184", lambda r: int(r["n_faces"]),
              lambda r: f"{r['part_id'][:10]}:{r['n_faces']}")
    seam10 = [r for r in status if int(r["brepcheck_seam_edges"]) >= 10]
    subset("C185", lambda r: int(r["brepcheck_seam_edges"]) >= 10)
    blk("C186", spans(summary, "mesh_bbox_"))
    abs_total = abs(total_vol)
    blk("C187", f"{repr(abs(float(s0['volume_mm3'])) / abs_total)};"
                f"{repr(abs(float(s1['volume_mm3'])) / abs_total)}")
    blk("C188", f"{join_bad + join_seam};"
                f"{sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in nonjoin)};"
                f"{total_bad + total_seam}")
    blk("C189", spans(s0, "bbox_") + "|" + spans(s1, "bbox_"))
    blk("C190", rel_at(3))
    gate_ticket("C191", "C192", 250, 190)
    blk("C193", rel_at(4))
    full_desc("C194", lambda r: float(r["volume_mm3"]),
              lambda r: f"{r['part_id'][:10]}:{r['volume_mm3']}")
    blk("C195", f"{pat_fg['InvPure']};{pat_fg['Mixed']};{pat_fg['SelfPure']};"
                f"{pat_fg['InvPure'] + pat_fg['Mixed'] + pat_fg['SelfPure']}")
    subset("C196", lambda r: int(r["brepcheck_bad_wires"]) >= 5
           and int(r["brepcheck_seam_edges"]) >= 5)
    rev_sum = float(summary["reversed_solid_volume_sum_mm3"])
    blk("C197", f"{repr(abs(float(s0['volume_mm3'])) / rev_sum)};"
                f"{repr(abs(float(s1['volume_mm3'])) / rev_sum)}")
    blk("C198", centers(summary, "step_bbox_"))
    blk("C199", ";".join(f"{median_of([int(r[k]) for r in status]):g}"
                         for k in ("brepcheck_bad_wires", "brepcheck_seam_edges",
                                   "n_faces")))
    rest = [r for r in status if int(r["brepcheck_seam_edges"]) < 10]
    blk("C200", f"{sum(int(r['n_faces']) for r in seam10)};"
                f"{sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in seam10)};"
                f"{sum(int(r['n_faces']) for r in rest)};"
                f"{sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in rest)}")
    gate_ticket("C201", "C202", 254, 200)
    blk("C203", rel_at(5))
    full_desc("C204", lambda r: float(r["mesh_volume_mm3"]),
              lambda r: f"{r['part_id'][:10]}:{r['mesh_volume_mm3']}")
    blk("C205", f"{bad_pat['InvPure']};{bad_pat['Mixed']};{bad_pat['SelfPure']};"
                f"{bad_pat['InvPure'] + bad_pat['Mixed'] + bad_pat['SelfPure']}")
    blk("C206", f"{seam_pat['InvPure']};{seam_pat['Mixed']};{seam_pat['SelfPure']};"
                f"{seam_pat['InvPure'] + seam_pat['Mixed'] + seam_pat['SelfPure']}")
    subset("C207", lambda r: int(r["brepcheck_bad_wires"])
           + int(r["brepcheck_seam_edges"]) >= 30)
    blk("C208", centers(summary, "mesh_bbox_"))
    blk("C209", centers(s0, "bbox_") + "|" + centers(s1, "bbox_"))
    blk("C210", repr(median_of([float(r["rel_volume_err"]) for r in status])))
    gate_ticket("C211", "C212", 256, 210)
    blk("C213", rel_at(6))
    mesh_asc = sorted(status, key=lambda r: float(r["mesh_volume_mm3"]))
    blk("C214", ";".join(f"{r['part_id'][:10]}:{r['mesh_volume_mm3']}"
                         for r in mesh_asc))
    vol_asc = sorted(status, key=lambda r: float(r["volume_mm3"]))
    blk("C215", ";".join(f"{r['part_id'][:10]}:{r['volume_mm3']}" for r in vol_asc))
    bs_asc = sorted(status, key=lambda r: int(r["brepcheck_bad_wires"])
                    + int(r["brepcheck_seam_edges"]))
    blk("C216", ";".join(f"{r['part_id'][:10]}:"
                         f"{int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges'])}"
                         for r in bs_asc))
    blk("C217", ";".join(repr(median_of([float(r[k]) for r in status]))
                         for k in ("mesh_volume_mm3", "volume_mm3",
                                   "max_vertex_dist_mm")))
    bad_gt = [r for r in status if int(r["brepcheck_bad_wires"])
              > int(r["brepcheck_seam_edges"])]
    seam_gt = [r for r in status if int(r["brepcheck_seam_edges"])
               > int(r["brepcheck_bad_wires"])]
    blk("C218", f"{len(bad_gt)};" + ";".join(r["part_id"][:10] for r in bad_gt)
        + "|" + f"{len(seam_gt)};"
        + ";".join(r["part_id"][:10] for r in seam_gt))
    blk("C219", ";".join(repr((float(s0[f"bbox_{ax}max"]) - float(s0[f"bbox_{ax}min"]))
                              - (float(s1[f"bbox_{ax}max"]) - float(s1[f"bbox_{ax}min"])))
                         for ax in ("x", "y", "z")))
    subset("C220", lambda r: int(r["n_faces"]) >= 100)
    gate_ticket("C221", "C222", 260, 220)
    blk("C223", rel_at(7))
    vd_asc = sorted(status, key=lambda r: float(r["max_vertex_dist_mm"]))
    blk("C224", ";".join(f"{r['part_id'][:10]}:{r['max_vertex_dist_mm']}"
                         for r in vd_asc))
    faces_asc = sorted(status, key=lambda r: int(r["n_faces"]))
    blk("C225", ";".join(f"{r['part_id'][:10]}:{r['n_faces']}" for r in faces_asc))
    mm_asc = sorted(status, key=lambda r: float(r["mesh_volume_mm3"])
                    - float(r["volume_mm3"]))
    blk("C226", ";".join(f"{r['part_id'][:10]}:"
                         f"{float(r['mesh_volume_mm3']) - float(r['volume_mm3'])!r}"
                         for r in mm_asc))
    blk("C227", ";".join(repr(sum(float(r[k]) for r in status) / len(status))
                         for k in ("rel_volume_err", "max_vertex_dist_mm")))
    vol_neg = [r for r in status if float(r["volume_mm3"]) < 0]
    vol_pos = [r for r in status if float(r["volume_mm3"]) > 0]
    mesh_neg = [r for r in status if float(r["mesh_volume_mm3"]) < 0]
    blk("C228", f"{len(vol_neg)};" + ";".join(r["part_id"][:10] for r in vol_neg)
        + f"|{len(vol_pos)}|{len(mesh_neg)}")
    lt50 = [r for r in status if int(r["n_faces"]) < 50]
    blk("C229", f"{len(lt50)};" + ";".join(r["part_id"][:10] for r in lt50)
        + "|" + str(sum(int(r["n_faces"]) for r in lt50)))
    blk("C230", ";".join(repr((float(s0[f"bbox_{ax}max"]) + float(s0[f"bbox_{ax}min"])) / 2
                             - (float(s1[f"bbox_{ax}max"]) + float(s1[f"bbox_{ax}min"])) / 2)
                         for ax in ("x", "y", "z")))
    gate_ticket("C231", "C232", 263, 230)
    blk("C233", rel_at(8))
    blk("C234", f"{repr(sum(float(r['volume_mm3']) for r in status))};"
                f"{repr(sum(float(r['mesh_volume_mm3']) for r in status))}")
    bad_asc = sorted(status, key=lambda r: int(r["brepcheck_bad_wires"]))
    blk("C235", ";".join(f"{r['part_id'][:10]}:{r['brepcheck_bad_wires']}"
                         for r in bad_asc))

    def bbox_volume_text(prefix):
        vol = 1.0
        for ax in ("x", "y", "z"):
            vol *= (float(summary[f"{prefix}{ax}max"])
                    - float(summary[f"{prefix}{ax}min"]))
        return repr(vol)

    blk("C236", f"{bbox_volume_text('step_bbox_')};{bbox_volume_text('mesh_bbox_')}")
    lt5 = [r for r in status if int(r["brepcheck_bad_wires"]) < 5]
    blk("C237", f"{len(lt5)};" + ";".join(r["part_id"][:10] for r in lt5)
        + "|" + str(sum(int(r["brepcheck_bad_wires"]) for r in lt5)))
    blk("C238", f"{repr(sum(int(r['n_faces']) for r in status) / len(status))};"
                f"{repr(sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in status) / len(status))}")
    gate_ticket("C239", "C240", 267, 238)
    blk("C241", rel_at(9))
    blk("C242", f"{repr(sum(float(r['rel_volume_err']) for r in status))};"
                f"{repr(sum(float(r['max_vertex_dist_mm']) for r in status))}")
    seam_asc = sorted(status, key=lambda r: int(r["brepcheck_seam_edges"]))
    blk("C243", ";".join(f"{r['part_id'][:10]}:{r['brepcheck_seam_edges']}"
                         for r in seam_asc))

    def span_sum(prefix):
        return repr(sum(float(summary[f"{prefix}{ax}max"])
                        - float(summary[f"{prefix}{ax}min"])
                        for ax in ("x", "y", "z")))

    def solid_span_sum(scope_map):
        return repr(sum(float(scope_map[f"bbox_{ax}max"])
                        - float(scope_map[f"bbox_{ax}min"])
                        for ax in ("x", "y", "z")))

    blk("C244", f"{span_sum('step_bbox_')};{span_sum('mesh_bbox_')}")
    lt100 = [r for r in status if int(r["n_faces"]) < 100]
    blk("C245", f"{len(lt100)};" + ";".join(r["part_id"][:10] for r in lt100)
        + "|" + str(sum(int(r["n_faces"]) for r in lt100)))
    blk("C246", f"{repr(sum(float(r['volume_mm3']) for r in status) / len(status))};"
                f"{repr(sum(float(r['mesh_volume_mm3']) for r in status) / len(status))}")
    gate_ticket("C247", "C248", 332, 246)
    blk("C249", rel_at(10))
    blk("C250", f"{solid_span_sum(s0)};{solid_span_sum(s1)}")
    diffs = [float(r["mesh_volume_mm3"]) - float(r["volume_mm3"])
             for r in status]
    blk("C251", f"{repr(sum(abs(d) for d in diffs))};{repr(sum(diffs))}")
    blk("C252", ";".join(repr(
        (float(summary[f"step_bbox_{ax}min"])
         + float(summary[f"step_bbox_{ax}max"])) / 2
        - (float(summary[f"mesh_bbox_{ax}min"])
           + float(summary[f"mesh_bbox_{ax}max"])) / 2)
        for ax in ("x", "y", "z")))
    equal_bs = [r for r in status
                if int(r["brepcheck_bad_wires"])
                == int(r["brepcheck_seam_edges"])]
    blk("C253", f"{sum(int(r['n_faces']) for r in bad_gt)};"
                f"{sum(int(r['n_faces']) for r in seam_gt)};"
                f"{len(equal_bs)};"
                f"{sum(int(r['n_faces']) for r in equal_bs)}")
    surface_cols = ("n_planes", "n_cylinders", "n_cones", "n_spheres",
                    "n_tori", "n_other_surfaces")
    blk("C254", ";".join(str(sum(int(dev[r["part_id"]][k]) for r in status))
                         for k in surface_cols))
    gate_ticket("C255", "C256", 343, 254)
    blk("C257", rel_at(11))

    def solid_bbox_volume_text(scope_map):
        vol = 1.0
        for ax in ("x", "y", "z"):
            vol *= (float(scope_map[f"bbox_{ax}max"])
                    - float(scope_map[f"bbox_{ax}min"]))
        return repr(vol)

    blk("C258", f"{solid_bbox_volume_text(s0)};{solid_bbox_volume_text(s1)}")
    mesh_inv = sum(float(r["mesh_volume_mm3"]) for r in status
                   if r["primary_cause"] == INV)
    mesh_slf = sum(float(r["mesh_volume_mm3"]) for r in status
                   if r["primary_cause"] == SLF)
    blk("C259", f"{repr(mesh_inv)};{repr(mesh_slf)};"
                f"{repr(mesh_inv + mesh_slf)}")
    blk("C260", f"{repr(median_of([int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in status]))};"
                f"{repr(median_of([abs(d) for d in diffs]))}")
    abs_pairs = [(abs(d), r) for d, r in zip(diffs, status)]
    abs_max = max(abs_pairs)
    abs_min = min(abs_pairs)
    blk("C261", f"{abs_max[1]['part_id'][:10]}:{abs_max[0]!r};"
                f"{abs_min[1]['part_id'][:10]}:{abs_min[0]!r}")

    def solid_center(scope_map):
        return [(float(scope_map[f"bbox_{ax}min"])
                 + float(scope_map[f"bbox_{ax}max"])) / 2
                for ax in ("x", "y", "z")]

    center_dist = math.sqrt(sum((a - b) ** 2 for a, b in zip(
        solid_center(s0), solid_center(s1))))
    blk("C262", repr(center_dist))
    gate_ticket("C263", "C264", 357, 262)

    def sum_by_primary(col):
        inv_sum = sum(float(r[col]) for r in status
                      if r["primary_cause"] == INV)
        slf_sum = sum(float(r[col]) for r in status
                      if r["primary_cause"] == SLF)
        return (f"{repr(inv_sum)};{repr(slf_sum)};"
                f"{repr(inv_sum + slf_sum)}")

    blk("C265", sum_by_primary("volume_mm3"))
    blk("C266", sum_by_primary("max_vertex_dist_mm"))
    blk("C267", sum_by_primary("rel_volume_err"))
    step_bbox_vol = float(bbox_volume_text("step_bbox_"))
    mesh_bbox_vol = float(bbox_volume_text("mesh_bbox_"))
    blk("C268", f"{repr(step_bbox_vol - mesh_bbox_vol)};"
                f"{repr(step_bbox_vol / mesh_bbox_vol)}")
    blk("C269", repr(median_of(diffs)))
    blk("C270", repr(step_bbox_vol - (float(solid_bbox_volume_text(s0))
                                     + float(solid_bbox_volume_text(s1)))))
    gate_ticket("C271", "C272", 368, 270)

    def sum_diff_by_primary(abs_flag):
        def term(r):
            d = float(r["mesh_volume_mm3"]) - float(r["volume_mm3"])
            return abs(d) if abs_flag else d
        inv_sum = sum(term(r) for r in status
                      if r["primary_cause"] == INV)
        slf_sum = sum(term(r) for r in status
                      if r["primary_cause"] == SLF)
        return (f"{repr(inv_sum)};{repr(slf_sum)};"
                f"{repr(inv_sum + slf_sum)}")

    blk("C273", sum_diff_by_primary(False))
    blk("C274", sum_diff_by_primary(True))

    def sum_by_pattern(col):
        parts = [sum(float(r[col]) for r in status
                     if pattern_of(r) == name)
                 for name in ("InvPure", "Mixed", "SelfPure")]
        return ";".join(repr(v) for v in parts) + ";" + repr(sum(parts))

    blk("C275", sum_by_pattern("volume_mm3"))
    blk("C276", sum_by_pattern("rel_volume_err"))
    blk("C277", repr(mesh_bbox_vol - (float(solid_bbox_volume_text(s0))
                                     + float(solid_bbox_volume_text(s1)))))
    blk("C278", repr(total_vol / mesh_vol))
    gate_ticket("C279", "C280", 378, 278)
    blk("C281", sum_by_pattern("mesh_volume_mm3"))
    blk("C282", sum_by_pattern("max_vertex_dist_mm"))
    blk("C283", repr(float(solid_bbox_volume_text(s0))
                     / float(solid_bbox_volume_text(s1))))

    def bbox_diagonal(prefix):
        return math.sqrt(sum((float(summary[f"{prefix}{ax}max"])
                              - float(summary[f"{prefix}{ax}min"])) ** 2
                             for ax in ("x", "y", "z")))

    blk("C284", repr(bbox_diagonal("step_bbox_") - bbox_diagonal("mesh_bbox_")))
    blk("C285", ";".join(repr(median_of([float(r["rel_volume_err"])
                                         for r in status
                                         if r["primary_cause"] == prim]))
                         for prim in (INV, SLF)))
    prod_inv = sum(int(r["brepcheck_bad_wires"])
                   * int(r["brepcheck_seam_edges"])
                   for r in status if r["primary_cause"] == INV)
    prod_slf = sum(int(r["brepcheck_bad_wires"])
                   * int(r["brepcheck_seam_edges"])
                   for r in status if r["primary_cause"] == SLF)
    blk("C286", f"{prod_inv};{prod_slf};{prod_inv + prod_slf}")
    gate_ticket("C287", "C288", 396, 286)

    def sum_faces_by_pattern():
        parts = [sum(int(r["n_faces"]) for r in status
                     if pattern_of(r) == name)
                 for name in ("InvPure", "Mixed", "SelfPure")]
        return ";".join(str(v) for v in parts) + ";" + str(sum(parts))

    blk("C289", sum_faces_by_pattern())
    badfaces_inv = sum(int(r["brepcheck_bad_wires"]) * int(r["n_faces"])
                       for r in status if r["primary_cause"] == INV)
    badfaces_slf = sum(int(r["brepcheck_bad_wires"]) * int(r["n_faces"])
                       for r in status if r["primary_cause"] == SLF)
    blk("C290", f"{badfaces_inv};{badfaces_slf};"
                f"{badfaces_inv + badfaces_slf}")
    blk("C291", ";".join(repr(median_of([float(r["max_vertex_dist_mm"])
                                         for r in status
                                         if r["primary_cause"] == prim]))
                         for prim in (INV, SLF)))
    blk("C292", f"{bbox_diagonal('mesh_bbox_')!r};"
                f"{bbox_diagonal('step_bbox_')!r}")

    def surface_by_primary():
        groups = []
        for prim in (INV, SLF):
            groups.append(";".join(
                str(sum(int(dev[r["part_id"]][col]) for r in status
                        if r["primary_cause"] == prim))
                for col in surface_cols))
        return ";".join(groups)

    blk("C293", surface_by_primary())
    blk("C294", repr(float(solid_bbox_volume_text(s0))
                     - float(solid_bbox_volume_text(s1))))
    gate_ticket("C295", "C296", 413, 294)
    seamfaces_inv = sum(int(r["brepcheck_seam_edges"]) * int(r["n_faces"])
                        for r in status if r["primary_cause"] == INV)
    seamfaces_slf = sum(int(r["brepcheck_seam_edges"]) * int(r["n_faces"])
                        for r in status if r["primary_cause"] == SLF)
    blk("C297", f"{seamfaces_inv};{seamfaces_slf};"
                f"{seamfaces_inv + seamfaces_slf}")
    blk("C298", ";".join(repr(median_of(
        [float(r["max_vertex_dist_mm"]) for r in status
         if pattern_of(r) == name]))
        for name in ("InvPure", "Mixed", "SelfPure")))
    blk("C299", repr(bbox_diagonal("step_bbox_") / bbox_diagonal("mesh_bbox_")))

    def surface_by_pattern():
        groups = []
        for name in ("InvPure", "Mixed", "SelfPure"):
            groups.append(";".join(
                str(sum(int(dev[r["part_id"]][col]) for r in status
                        if pattern_of(r) == name))
                for col in surface_cols))
        return ";".join(groups)

    blk("C300", surface_by_pattern())
    prod_pat = [sum(int(r["brepcheck_bad_wires"])
                    * int(r["brepcheck_seam_edges"])
                    for r in status if pattern_of(r) == name)
                for name in ("InvPure", "Mixed", "SelfPure")]
    blk("C301", ";".join(str(v) for v in prod_pat) + ";" + str(sum(prod_pat)))
    bsfaces_pat = [sum((int(r["brepcheck_bad_wires"])
                        + int(r["brepcheck_seam_edges"]))
                       * int(r["n_faces"])
                       for r in status if pattern_of(r) == name)
                   for name in ("InvPure", "Mixed", "SelfPure")]
    blk("C302", ";".join(str(v) for v in bsfaces_pat)
        + ";" + str(sum(bsfaces_pat)))
    gate_ticket("C303", "C304", 435, 302)
    badfaces_pat = [sum(int(r["brepcheck_bad_wires"]) * int(r["n_faces"])
                        for r in status if pattern_of(r) == name)
                    for name in ("InvPure", "Mixed", "SelfPure")]
    blk("C305", ";".join(str(v) for v in badfaces_pat)
        + ";" + str(sum(badfaces_pat)))
    seamfaces_pat = [sum(int(r["brepcheck_seam_edges"]) * int(r["n_faces"])
                         for r in status if pattern_of(r) == name)
                     for name in ("InvPure", "Mixed", "SelfPure")]
    blk("C306", ";".join(str(v) for v in seamfaces_pat)
        + ";" + str(sum(seamfaces_pat)))
    blk("C307", ";".join(repr(median_of(
        [float(r["rel_volume_err"]) for r in status
         if pattern_of(r) == name]))
        for name in ("InvPure", "Mixed", "SelfPure")))

    def solid_diagonal(scope_map):
        return math.sqrt(sum((float(scope_map[f"bbox_{ax}max"])
                              - float(scope_map[f"bbox_{ax}min"])) ** 2
                             for ax in ("x", "y", "z")))

    blk("C308", repr(solid_diagonal(s0) / solid_diagonal(s1)))
    blk("C309", ";".join(";".join(
        str(sum(int(dev[r["part_id"]][col]) for r in status
                if r["n_solids"] == grp))
        for col in surface_cols)
        for grp in ("1", "2")))
    absdiff_pat = [sum(abs(float(r["mesh_volume_mm3"])
                           - float(r["volume_mm3"]))
                       for r in status if pattern_of(r) == name)
                   for name in ("InvPure", "Mixed", "SelfPure")]
    blk("C310", ";".join(repr(v) for v in absdiff_pat)
        + ";" + repr(sum(absdiff_pat)))
    gate_ticket("C311", "C312", 453, 310)
    vol_sol1 = sum(float(r["volume_mm3"]) for r in status
                   if r["n_solids"] == "1")
    vol_sol2 = sum(float(r["volume_mm3"]) for r in status
                   if r["n_solids"] == "2")
    blk("C313", f"{repr(vol_sol1)};{repr(vol_sol2)};"
                f"{repr(vol_sol1 + vol_sol2)}")
    dist_sol1 = sum(float(r["max_vertex_dist_mm"]) for r in status
                    if r["n_solids"] == "1")
    dist_sol2 = sum(float(r["max_vertex_dist_mm"]) for r in status
                    if r["n_solids"] == "2")
    blk("C314", f"{repr(dist_sol1)};{repr(dist_sol2)};"
                f"{repr(dist_sol1 + dist_sol2)}")
    blk("C315", ";".join(repr(median_of(
        [float(r["volume_mm3"]) for r in status
         if pattern_of(r) == name]))
        for name in ("InvPure", "Mixed", "SelfPure")))
    diff_inv = sum(int(r["brepcheck_bad_wires"])
                   - int(r["brepcheck_seam_edges"])
                   for r in status if r["primary_cause"] == INV)
    diff_slf = sum(int(r["brepcheck_bad_wires"])
                   - int(r["brepcheck_seam_edges"])
                   for r in status if r["primary_cause"] == SLF)
    blk("C316", f"{diff_inv};{diff_slf};{diff_inv + diff_slf}")
    blk("C317", ";".join(";".join(
        str(sum(int(dev[r["part_id"]][col]) for r in status
                if (int(r["brepcheck_bad_wires"]) >= 10) == grp))
        for col in surface_cols)
        for grp in (True, False)))
    blk("C318", repr(solid_diagonal(s0) - solid_diagonal(s1)))
    gate("C319", "C320", resolve(ORACLE463_PATH, ORACLE463_REFS), 318)
    rel_sol1 = sum(float(r["rel_volume_err"]) for r in status
                   if r["n_solids"] == "1")
    rel_sol2 = sum(float(r["rel_volume_err"]) for r in status
                   if r["n_solids"] == "2")
    blk("C321", f"{repr(rel_sol1)};{repr(rel_sol2)};"
                f"{repr(rel_sol1 + rel_sol2)}")
    blk("C322", f"{repr(mesh_inv)};{repr(mesh_slf)};"
                f"{repr(mesh_inv + mesh_slf)}")
    blk("C323", ";".join(repr(median_of(
        [int(r["brepcheck_bad_wires"]) for r in status
         if pattern_of(r) == name]))
        for name in ("InvPure", "Mixed", "SelfPure")))
    faces_inv = sum(int(r["n_faces"]) for r in status
                    if r["primary_cause"] == INV)
    faces_slf = sum(int(r["n_faces"]) for r in status
                    if r["primary_cause"] == SLF)
    blk("C324", f"{faces_inv};{faces_slf};{faces_inv + faces_slf}")
    blk("C325", repr(solid_diagonal(s0) + solid_diagonal(s1)))
    blk("C326", ";".join(";".join(
        str(sum(int(dev[r["part_id"]][col]) for r in status
                if (int(r["brepcheck_seam_edges"]) >= 10) == grp))
        for col in surface_cols)
        for grp in (True, False)))

    # C327/C328: dyn-488's gate over the dyn-480 CSV (composition and sha),
    # recomputed here against the first 326 rows above.
    raw480 = resolve(ORACLE480_PATH, ORACLE480_REFS)
    rows480 = body_rows(raw480)
    obs["C327"] = (f"{len(rows480)} rows; first326==recomputed:"
                   f"{rows480 == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in rows480)}")
    emit("C327")
    obs["C328"] = digest(raw480)
    emit("C328")
    # C329-C334: dyn-488's own new decompositions, recomputed here.
    blk("C329", ";".join(repr(median_of([int(r["n_faces"]) for r in status
                                         if r["primary_cause"] == prim]))
                        for prim in (INV, SLF)))
    diff_pat = [sum(int(r["brepcheck_bad_wires"])
                    - int(r["brepcheck_seam_edges"])
                    for r in status if pattern_of(r) == name)
                for name in ("InvPure", "Mixed", "SelfPure")]
    blk("C330", ";".join(str(v) for v in diff_pat) + ";" + str(sum(diff_pat)))
    blk("C331", ";".join(";".join(
        str(sum(int(dev[r["part_id"]][col]) for r in status
                if (int(r["n_faces"]) >= 100) == grp))
        for col in surface_cols)
        for grp in (True, False)))
    blk("C332", repr(bbox_diagonal("step_bbox_")
                     + bbox_diagonal("mesh_bbox_")))
    mesh_sol1 = sum(float(r["mesh_volume_mm3"]) for r in status
                    if r["n_solids"] == "1")
    mesh_sol2 = sum(float(r["mesh_volume_mm3"]) for r in status
                    if r["n_solids"] == "2")
    blk("C333", f"{repr(mesh_sol1)};{repr(mesh_sol2)};"
                f"{repr(mesh_sol1 + mesh_sol2)}")
    blk("C334", ";".join(repr(median_of(
        [int(r["brepcheck_seam_edges"]) for r in status
         if r["n_solids"] == grp]))
        for grp in ("1", "2")))

    # C335/C336: dyn-518 gate over the dyn-488 CSV, recomputed here.
    oracle488_rows = body_rows(oracle488_raw)
    obs["C335"] = (f"{len(oracle488_rows)} rows; "
                   f"first334==recomputed:{oracle488_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle488_rows)}")
    emit("C335")
    obs["C336"] = digest(oracle488_raw)
    emit("C336")

    # C337-C342: dyn-518's new decompositions, recomputed here.
    obs["C337"] = ";".join(repr(median_of(
        [int(r["brepcheck_bad_wires"]) for r in status
         if r["primary_cause"] == prim]))
        for prim in (INV, SLF))
    emit("C337")
    diff_sol = [sum(int(r["brepcheck_bad_wires"])
                    - int(r["brepcheck_seam_edges"])
                    for r in status if r["n_solids"] == grp)
                for grp in ("1", "2")]
    obs["C338"] = ";".join(str(v) for v in diff_sol) + ";" + str(sum(diff_sol))
    emit("C338")
    obs["C339"] = ";".join(";".join(
        str(sum(int(dev[r["part_id"]][col]) for r in status
                if (int(r["brepcheck_bad_wires"]) >= 20) == grp))
        for col in surface_cols)
        for grp in (True, False))
    emit("C339")
    obs["C340"] = repr(bbox_diagonal("mesh_bbox_") + solid_diagonal(s1))
    emit("C340")
    obs["C341"] = ";".join(repr(sum(
        float(r["volume_mm3"]) for r in status
        if (int(r["n_faces"]) >= 100) == grp))
        for grp in (True, False))
    emit("C341")
    obs["C342"] = ";".join(repr(median_of(
        [float(r["rel_volume_err"]) for r in status
         if r["n_solids"] == grp]))
        for grp in ("1", "2"))
    emit("C342")

    # C343/C344: dyn-518 gate over the dyn-505 CSV, recomputed here.
    oracle505_rows = body_rows(oracle505_raw)
    obs["C343"] = (f"{len(oracle505_rows)} rows; "
                   f"first342==recomputed:{oracle505_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle505_rows)}")
    emit("C343")
    obs["C344"] = digest(oracle505_raw)
    emit("C344")

    # C345-C350: dyn-518's new decompositions, recomputed here.
    obs["C345"] = ";".join(repr(sum(int(r["brepcheck_bad_wires"]) for r in status
                                    if r["primary_cause"] == prim) / 6)
                           for prim in (INV, SLF))
    emit("C345")
    obs["C346"] = ";".join(str(sum(int(r["brepcheck_seam_edges"]) for r in status
                                  if (int(r["brepcheck_bad_wires"]) >= 20) == grp))
                          for grp in (True, False))
    emit("C346")
    obs["C347"] = ";".join(repr(median_of(
        [int(r["n_faces"]) for r in status
         if r["n_solids"] == grp]))
        for grp in ("1", "2"))
    emit("C347")
    obs["C348"] = ";".join(repr(sum(
        float(r["mesh_volume_mm3"]) for r in status
        if (int(r["brepcheck_bad_wires"]) >= 20) == grp))
        for grp in (True, False))
    emit("C348")
    obs["C349"] = ";".join(";".join(
        str(sum(int(dev[r["part_id"]][col]) for r in status
                if r["rule3_ok"] == grp))
        for col in surface_cols)
        for grp in ("True", "False"))
    emit("C349")
    obs["C350"] = repr(bbox_diagonal("mesh_bbox_") + solid_diagonal(s0))
    emit("C350")

    # C351/C352: dyn-535 gate over the dyn-518 CSV, recomputed here.
    oracle518_rows = body_rows(oracle518_raw)
    obs["C351"] = (f"{len(oracle518_rows)} rows; "
                   f"first350==recomputed:{oracle518_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle518_rows)}")
    emit("C351")
    obs["C352"] = digest(oracle518_raw)
    emit("C352")

    # C353-C358: dyn-535 new decompositions, recomputed here.
    obs["C353"] = ";".join(repr(sum(int(r["brepcheck_seam_edges"])
                                    for r in status
                                    if r["primary_cause"] == prim) / 6)
                           for prim in (INV, SLF))
    emit("C353")
    obs["C354"] = ";".join(str(sum(int(r["n_faces"]) for r in status
                                   if (int(r["brepcheck_bad_wires"]) >= 20)
                                   == grp))
                           for grp in (True, False))
    emit("C354")
    obs["C355"] = ";".join(repr(median_of(
        [float(r["max_vertex_dist_mm"]) for r in status
         if r["n_solids"] == grp]))
        for grp in ("1", "2"))
    emit("C355")
    obs["C356"] = ";".join(";".join(
        str(sum(int(dev[r["part_id"]][col]) for r in status
                if (int(r["brepcheck_seam_edges"]) >= 20) == grp))
        for col in surface_cols)
        for grp in (True, False))
    emit("C356")
    obs["C357"] = repr(bbox_diagonal("step_bbox_") + solid_diagonal(s0))
    emit("C357")
    obs["C358"] = ";".join(repr(median_of(
        [float(r["volume_mm3"]) for r in status
         if r["n_solids"] == grp]))
        for grp in ("1", "2"))
    emit("C358")

    # C359/C360: dyn-558 gate over the dyn-535 CSV, recomputed here.
    oracle535_rows = body_rows(oracle535_raw)
    obs["C359"] = (f"{len(oracle535_rows)} rows; "
                   f"first358==recomputed:{oracle535_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle535_rows)}")
    emit("C359")
    obs["C360"] = digest(oracle535_raw)
    emit("C360")

    # C361-C366: dyn-546 new decompositions, recomputed here.
    obs["C361"] = ";".join(repr(sum(int(r["brepcheck_bad_wires"]) for r in status
                                    if pattern_of(r) == name)
                               / sum(1 for r in status
                                     if pattern_of(r) == name))
                           for name in ("InvPure", "Mixed", "SelfPure"))
    emit("C361")
    obs["C362"] = ";".join(repr(sum(float(r["rel_volume_err"]) for r in status
                                    if (int(r["n_faces"]) >= 100) == grp))
                           for grp in (True, False))
    emit("C362")
    obs["C363"] = ";".join(repr(median_of(
        [int(r["brepcheck_seam_edges"]) for r in status
         if pattern_of(r) == name]))
        for name in ("InvPure", "Mixed", "SelfPure"))
    emit("C363")
    obs["C364"] = ";".join(";".join(
        str(sum(int(dev[r["part_id"]][col]) for r in status
                if (int(r["n_faces"]) < 50) == grp))
        for col in surface_cols)
        for grp in (True, False))
    emit("C364")
    obs["C365"] = repr(bbox_diagonal("step_bbox_") + solid_diagonal(s1))
    emit("C365")
    obs["C366"] = ";".join(repr(sum(float(r["mesh_volume_mm3"]) for r in status
                                    if (int(r["n_faces"]) >= 100) == grp))
                           for grp in (True, False))
    emit("C366")

    # C367/C368: dyn-558 gate over the dyn-546 CSV, recomputed here.
    oracle546_rows = body_rows(oracle546_raw)
    obs["C367"] = (f"{len(oracle546_rows)} rows; "
                   f"first366==recomputed:{oracle546_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle546_rows)}")
    emit("C367")
    obs["C368"] = digest(oracle546_raw)
    emit("C368")

    # C369-C374: dyn-558 new decompositions, recomputed here.
    obs["C369"] = ";".join(str(sum(int(r["brepcheck_bad_wires"]) for r in status
                                   if (int(r["n_faces"]) >= 100) == grp))
                           for grp in (True, False))
    emit("C369")
    obs["C370"] = ";".join(repr(median_of(
        [float(r["mesh_volume_mm3"]) for r in status
         if pattern_of(r) == name]))
        for name in ("InvPure", "Mixed", "SelfPure"))
    emit("C370")
    obs["C371"] = ";".join(str(sum(int(r["brepcheck_seam_edges"]) for r in status
                                   if (int(r["n_faces"]) < 50) == grp))
                           for grp in (True, False))
    emit("C371")
    obs["C372"] = ";".join(repr(sum(float(r["max_vertex_dist_mm"]) for r in status
                                    if (int(r["n_faces"]) >= 100) == grp))
                           for grp in (True, False))
    emit("C372")
    obs["C373"] = ";".join(str(median_of(
        [int(r["brepcheck_bad_wires"])
         + int(r["brepcheck_seam_edges"]) for r in status
         if r["rule3_ok"] == grp]))
        for grp in ("True", "False"))
    emit("C373")
    obs["C374"] = ";".join(repr(sum(float(r["mesh_volume_mm3"]) for r in status
                                    if r["rule3_ok"] == grp))
                           for grp in ("True", "False"))
    emit("C374")

    # C375/C376: dyn-565 gate over the dyn-558 CSV, recomputed here.
    oracle558_rows = body_rows(oracle558_raw)
    obs["C375"] = (f"{len(oracle558_rows)} rows; "
                   f"first374==recomputed:{oracle558_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle558_rows)}")
    emit("C375")
    obs["C376"] = digest(oracle558_raw)
    emit("C376")

    # C377-C382: dyn-565 new decompositions, recomputed here.
    obs["C377"] = ";".join(repr(sum(float(r["volume_mm3"]) for r in status
                                      if (int(r["brepcheck_bad_wires"]) >= 20) == grp))
                             for grp in (True, False))
    emit("C377")
    obs["C378"] = ";".join(str(sum(int(r["brepcheck_seam_edges"]) for r in status
                                     if (int(r["n_faces"]) >= 100) == grp))
                            for grp in (True, False))
    emit("C378")
    obs["C379"] = ";".join(repr(sum(int(r["brepcheck_seam_edges"]) for r in status
                                      if pattern_of(r) == name)
                                  / sum(1 for r in status if pattern_of(r) == name))
                             for name in ("InvPure", "Mixed", "SelfPure"))
    emit("C379")
    abs_sol = [sum(abs(float(r["mesh_volume_mm3"]) - float(r["volume_mm3"]))
                   for r in status if r["n_solids"] == grp)
               for grp in ("1", "2")]
    obs["C380"] = ";".join(repr(v) for v in abs_sol) + ";" + repr(sum(abs_sol))
    emit("C380")
    obs["C381"] = ";".join(repr(median_of([int(r["n_faces"]) for r in status
                                             if pattern_of(r) == name]))
                            for name in ("InvPure", "Mixed", "SelfPure"))
    emit("C381")
    obs["C382"] = repr(bbox_diagonal("mesh_bbox_") - solid_diagonal(s0))
    emit("C382")

    # C383/C384: dyn-577 gate over the dyn-565 CSV, recomputed here.
    oracle565_rows = body_rows(oracle565_raw)
    obs["C383"] = (f"{len(oracle565_rows)} rows; "
                   f"first382==recomputed:{oracle565_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle565_rows)}")
    emit("C383")
    obs["C384"] = digest(oracle565_raw)
    emit("C384")

    # C385-C390: dyn-577 new decompositions, recomputed here.
    obs["C385"] = ";".join(repr(sum(int(r["n_faces"]) for r in status
                                      if r["primary_cause"] == prim)
                                  / sum(1 for r in status
                                        if r["primary_cause"] == prim))
                             for prim in (INV, SLF))
    emit("C385")
    obs["C386"] = ";".join(repr(sum(float(r["mesh_volume_mm3"]) for r in status
                                      if (int(r["brepcheck_seam_edges"]) >= 20) == grp))
                             for grp in (True, False))
    emit("C386")
    obs["C387"] = ";".join(repr(sum(float(r["rel_volume_err"]) for r in status
                                      if pattern_of(r) == name)
                                  / sum(1 for r in status
                                        if pattern_of(r) == name))
                             for name in ("InvPure", "Mixed", "SelfPure"))
    emit("C387")
    obs["C388"] = ";".join(repr(sum(float(r["max_vertex_dist_mm"]) for r in status
                                      if r["primary_cause"] == prim)
                                  / sum(1 for r in status
                                        if r["primary_cause"] == prim))
                             for prim in (INV, SLF))
    emit("C388")
    obs["C389"] = ";".join(str(sum(int(r["brepcheck_bad_wires"])
                                     + int(r["brepcheck_seam_edges"])
                                     for r in status
                                     if (int(r["n_faces"]) >= 100) == grp))
                             for grp in (True, False))
    emit("C389")
    obs["C390"] = repr(bbox_diagonal("step_bbox_") - solid_diagonal(s1))
    emit("C390")

    # C391/C392: dyn-577 gate (over the dyn-565 CSV), recomputed here
    # against the first 390 recomputed rows and the dyn-577 CSV sha.
    oracle577_rows = body_rows(oracle577_raw)
    obs["C391"] = (f"{len(oracle577_rows)} rows; "
                   f"first390==recomputed:{oracle577_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle577_rows)}")
    obs["C392"] = digest(oracle577_raw)
    emit_range(391, 392)

    # C393-C398: dyn-588 new decompositions, recomputed here.
    obs["C393"] = ";".join(str(sum(int(r["brepcheck_bad_wires"]) for r in status
                                   if (int(r["n_faces"]) < 50) == grp))
                           for grp in (True, False))
    obs["C394"] = ";".join(repr(median_of([float(r["volume_mm3"]) for r in status
                                           if r["primary_cause"] == prim]))
                           for prim in (INV, SLF))
    obs["C395"] = ";".join(str(sum(int(r["n_faces"]) for r in status
                                   if r["rule3_ok"] == grp))
                           for grp in ("True", "False"))
    obs["C396"] = ";".join(repr(sum(float(r["mesh_volume_mm3"]) for r in status
                                    if pattern_of(r) == name)
                                / sum(1 for r in status
                                      if pattern_of(r) == name))
                           for name in ("InvPure", "Mixed", "SelfPure"))
    obs["C397"] = ";".join(repr(median_of([float(r["max_vertex_dist_mm"])
                                           for r in status
                                           if (int(r["n_faces"]) >= 100) == grp]))
                           for grp in (True, False))
    obs["C398"] = repr(bbox_diagonal("mesh_bbox_") - solid_diagonal(s1))
    emit_range(393, 398)

    # C399/C400: dyn-603 gates over the dyn-588 CSV, recomputed here.
    oracle588_rows = body_rows(oracle588_raw)
    obs["C399"] = (f"{len(oracle588_rows)} rows; "
                   f"first398==recomputed:{oracle588_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle588_rows)}")
    obs["C400"] = digest(oracle588_raw)
    emit_range(399, 400)

    # C401-C406: dyn-603 new decompositions, recomputed here.
    obs["C401"] = ";".join(repr(sum(float(r["n_faces"]) for r in status
                                     if pattern_of(r) == name)
                                 / sum(1 for r in status
                                       if pattern_of(r) == name))
                            for name in ("InvPure", "Mixed", "SelfPure"))
    obs["C402"] = ";".join(repr(median_of(
        [float(r["mesh_volume_mm3"]) for r in status
         if r["rule3_ok"] == grp])) for grp in ("True", "False"))
    obs["C403"] = ";".join(repr(sum(float(r["brepcheck_bad_wires"])
                                    for r in status
                                    if (int(r["n_faces"]) >= 100) == grp)
                                / sum(1 for r in status
                                      if (int(r["n_faces"]) >= 100) == grp))
                            for grp in (True, False))
    obs["C404"] = ";".join(repr(sum(float(r["rel_volume_err"]) for r in status
                                     if r["n_solids"] == grp)
                                 / sum(1 for r in status
                                       if r["n_solids"] == grp))
                            for grp in ("1", "2"))
    obs["C405"] = ";".join(repr(median_of(
        [float(r["brepcheck_seam_edges"]) for r in status
         if r["primary_cause"] == prim])) for prim in (INV, SLF))
    obs["C406"] = repr(bbox_diagonal("step_bbox_") - solid_diagonal(s0))
    emit_range(401, 406)

    # C407/C408: gate over the dyn-603 CSV itself (composition and sha).
    oracle603_rows = body_rows(oracle603_raw)
    obs["C407"] = (f"{len(oracle603_rows)} rows; "
                   f"first406==recomputed:{oracle603_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle603_rows)}")
    obs["C408"] = digest(oracle603_raw)
    emit_range(407, 408)

    # C409-C414: dyn-616 decompositions, recomputed here.
    obs["C409"] = ";".join(repr(sum(float(r["mesh_volume_mm3"]) for r in status
                                     if r["primary_cause"] == prim)
                                 / sum(1 for r in status
                                       if r["primary_cause"] == prim))
                            for prim in (INV, SLF))
    obs["C410"] = ";".join(str(median_of([int(r["n_faces"]) for r in status
                                          if r["rule3_ok"] == grp]))
                           for grp in ("True", "False"))
    obs["C411"] = ";".join(repr(sum(float(r["n_faces"]) for r in status
                                     if r["n_solids"] == grp)
                                 / sum(1 for r in status
                                       if r["n_solids"] == grp))
                           for grp in ("1", "2"))
    obs["C412"] = ";".join(str(median_of([int(r["brepcheck_seam_edges"])
                                          for r in status
                                          if r["rule3_ok"] == grp]))
                           for grp in ("True", "False"))
    obs["C413"] = ";".join(repr(sum(int(r["brepcheck_bad_wires"])
                                     + int(r["brepcheck_seam_edges"])
                                     for r in status
                                     if r["primary_cause"] == prim)
                                 / sum(1 for r in status
                                       if r["primary_cause"] == prim))
                            for prim in (INV, SLF))
    obs["C414"] = repr(bbox_diagonal("step_bbox_") / solid_diagonal(s0))
    emit_range(409, 414)

    # C415/C416: gate over the dyn-616 CSV itself (composition and sha).
    oracle616_rows = body_rows(oracle616_raw)
    obs["C415"] = (f"{len(oracle616_rows)} rows; "
                   f"first414==recomputed:{oracle616_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle616_rows)}")
    obs["C416"] = digest(oracle616_raw)

    # C417-C422: dyn-628 decompositions, recomputed here.
    obs["C417"] = ";".join(repr(sum(float(r["rel_volume_err"]) for r in status
                                    if r["primary_cause"] == prim)
                                / sum(1 for r in status
                                      if r["primary_cause"] == prim))
                           for prim in (INV, SLF))
    obs["C418"] = ";".join(repr(median_of([float(r["volume_mm3"])
                                           for r in status
                                           if (int(r["n_faces"]) >= 100)
                                           == grp]))
                           for grp in (True, False))
    obs["C419"] = ";".join(repr(sum(float(r["max_vertex_dist_mm"])
                                    for r in status
                                    if r["rule3_ok"] == grp)
                                / sum(1 for r in status
                                      if r["rule3_ok"] == grp))
                           for grp in ("True", "False"))
    obs["C420"] = ";".join(str(median_of([int(r["brepcheck_bad_wires"])
                                          for r in status
                                          if r["n_solids"] == grp]))
                           for grp in ("1", "2"))
    obs["C421"] = ";".join(repr(sum(float(r["n_faces"]) for r in status
                                    if (int(r["brepcheck_bad_wires"]) >= 20)
                                    == grp)
                                / sum(1 for r in status
                                      if (int(r["brepcheck_bad_wires"]) >= 20)
                                      == grp))
                           for grp in (True, False))
    obs["C422"] = repr(bbox_diagonal("step_bbox_") / solid_diagonal(s1))
    emit_range(415, 422)

    # C423/C424: dyn-643's gate over the dyn-628 CSV, recomputed here.
    oracle628_rows = body_rows(oracle628_raw)
    obs["C423"] = (f"{len(oracle628_rows)} rows; "
                   f"first422==recomputed:{oracle628_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle628_rows)}")
    obs["C424"] = digest(oracle628_raw)
    # C425-C430: dyn-643 new decompositions, recomputed here.
    obs["C425"] = ";".join(repr(sum(float(r["brepcheck_seam_edges"])
                                    for r in status
                                    if r["n_solids"] == grp)
                                / sum(1 for r in status
                                      if r["n_solids"] == grp))
                           for grp in ("1", "2"))
    obs["C426"] = ";".join(str(median_of([int(r["brepcheck_seam_edges"])
                                          for r in status
                                          if (int(r["n_faces"]) >= 100)
                                          == grp]))
                           for grp in (True, False))
    obs["C427"] = ";".join(repr(sum(float(r["volume_mm3"]) for r in status
                                    if r["n_solids"] == grp)
                                / sum(1 for r in status
                                      if r["n_solids"] == grp))
                           for grp in ("1", "2"))
    obs["C428"] = ";".join(str(sum(int(r["brepcheck_bad_wires"])
                                   for r in status
                                   if r["rule3_ok"] == grp))
                           for grp in ("True", "False"))
    obs["C429"] = ";".join(repr(sum(float(r["brepcheck_bad_wires"])
                                    for r in status
                                    if r["n_solids"] == grp)
                                / sum(1 for r in status
                                      if r["n_solids"] == grp))
                           for grp in ("1", "2"))
    obs["C430"] = repr(bbox_diagonal("mesh_bbox_") / solid_diagonal(s0))
    emit_range(423, 430)

    # C431/C432: dyn-659's gate over the dyn-643 CSV, recomputed here.
    oracle643_rows = body_rows(oracle643_raw)
    obs["C431"] = (f"{len(oracle643_rows)} rows; "
                   f"first430==recomputed:{oracle643_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle643_rows)}")
    obs["C432"] = digest(oracle643_raw)
    # C433-C438: dyn-659 new decompositions, recomputed here.
    obs["C433"] = ";".join(repr(sum(float(r["brepcheck_seam_edges"])
                                    for r in status
                                    if r["primary_cause"] == prim)
                                / sum(1 for r in status
                                      if r["primary_cause"] == prim))
                           for prim in (INV, SLF))
    obs["C434"] = ";".join(str(median_of([int(r["brepcheck_bad_wires"])
                                          for r in status
                                          if (int(r["n_faces"]) >= 100) == grp]))
                           for grp in (True, False))
    obs["C435"] = ";".join(str(sum(int(r["brepcheck_seam_edges"])
                                   for r in status
                                   if r["rule3_ok"] == grp))
                           for grp in ("True", "False"))
    obs["C436"] = ";".join(repr(sum(int(r["n_faces"]) for r in status
                                    if r["rule3_ok"] == grp)
                                / sum(1 for r in status
                                      if r["rule3_ok"] == grp))
                           for grp in ("True", "False"))
    obs["C437"] = ";".join(repr(median_of([float(r["volume_mm3"])
                                           for r in status
                                           if r["primary_cause"] == prim]))
                           for prim in (INV, SLF))
    obs["C438"] = repr(bbox_diagonal("mesh_bbox_") / solid_diagonal(s1))
    emit_range(431, 438)

    # C439/C440: dyn-668's gate over the dyn-659 CSV, recomputed here.
    oracle659_rows = body_rows(oracle659_raw)
    obs["C439"] = (f"{len(oracle659_rows)} rows; "
                   f"first438==recomputed:{oracle659_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle659_rows)}")
    obs["C440"] = digest(oracle659_raw)
    # C441-C446: dyn-668 new decompositions, recomputed here.
    obs["C441"] = ";".join(str(median_of([int(r["brepcheck_seam_edges"])
                                          for r in status
                                          if (int(r["brepcheck_bad_wires"]) >= 20)
                                          == grp]))
                           for grp in (True, False))
    obs["C442"] = ";".join(repr(sum(float(r["volume_mm3"]) for r in status
                                    if (int(r["brepcheck_seam_edges"]) >= 20)
                                    == grp)
                                / sum(1 for r in status
                                      if (int(r["brepcheck_seam_edges"]) >= 20)
                                      == grp))
                           for grp in (True, False))
    obs["C443"] = ";".join(repr(sum(float(r["rel_volume_err"]) for r in status
                                    if (int(r["brepcheck_bad_wires"]) >= 20)
                                    == grp))
                           for grp in (True, False))
    obs["C444"] = ";".join(repr(sum(float(r["mesh_volume_mm3"]) for r in status
                                    if (int(r["n_faces"]) >= 100) == grp)
                                / sum(1 for r in status
                                      if (int(r["n_faces"]) >= 100) == grp))
                           for grp in (True, False))
    obs["C445"] = repr(sum(float(s0[f"bbox_{ax}max"]) - float(s0[f"bbox_{ax}min"])
                           for ax in ("x", "y", "z"))
                       / sum(float(s1[f"bbox_{ax}max"])
                             - float(s1[f"bbox_{ax}min"])
                             for ax in ("x", "y", "z")))
    obs["C446"] = ";".join(str(sum(int(dev[r["part_id"]]["n_planes"])
                                   for r in status
                                   if ((int(r["brepcheck_bad_wires"])
                                        + int(r["brepcheck_seam_edges"])) >= 30)
                                   == grp))
                           for grp in (True, False))
    emit_range(439, 446)

    # C447/C448: dyn-724's gate over the dyn-708 CSV, recomputed here.
    oracle708_rows = body_rows(oracle708_raw)
    obs["C447"] = (f"{len(oracle708_rows)} rows; "
                   f"first446==recomputed:{oracle708_rows[:446] == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle708_rows)}")
    obs["C448"] = digest(oracle708_raw)
    # C449-C454: dyn-724 new decompositions, recomputed here.
    obs["C449"] = ";".join(str(sum(int(dev[r["part_id"]]["n_faces"])
                                  for r in status
                                  if r["primary_cause"] == cause))
                          for cause in (INV, SLF))
    obs["C450"] = ";".join(repr(median_of([float(r["rel_volume_err"])
                                           for r in status
                                           if (int(r["brepcheck_seam_edges"]) >= 10)
                                           == grp]))
                           for grp in (True, False))
    obs["C451"] = ";".join(repr(sum(abs(float(r["mesh_volume_mm3"])
                                        - float(r["volume_mm3"]))
                                    for r in status
                                    if (int(r["brepcheck_seam_edges"]) >= 10)
                                    == grp))
                           for grp in (True, False))
    obs["C452"] = repr((float(s0["bbox_xmax"]) - float(s0["bbox_xmin"]))
                       / (float(s1["bbox_xmax"]) - float(s1["bbox_xmin"])))
    obs["C453"] = ";".join(str(sum(int(dev[r["part_id"]]["n_decoded"])
                                   for r in status
                                   if (int(r["brepcheck_bad_wires"]) >= 10)
                                   == grp))
                           for grp in (True, False))
    obs["C454"] = ";".join(repr(median_of([float(r["volume_mm3"]) for r in status
                                           if (int(r["brepcheck_bad_wires"]) >= 20)
                                           == grp]))
                           for grp in (True, False))
    emit_range(447, 454)

    # C455/C456: gate over the dyn-724 CSV itself (composition and sha).
    oracle724_rows = body_rows(oracle724_raw)
    obs["C455"] = (f"{len(oracle724_rows)} rows; "
             f"first454==recomputed:{oracle724_rows[:454] == out_rows}; "
             f"allMATCH:{all(r[5] == 'MATCH' for r in oracle724_rows)}")
    emit("C455")
    obs["C456"] = (digest(oracle724_raw))
    emit("C456")

    # C457-C462: new decompositions not published in aggregate by dyn-724.
    obs["C457"] = (";".join(str(sum(int(dev[r["part_id"]]["n_cylinders"])
                              for r in status
                              if r["primary_cause"] == cause))
                      for cause in (INV, SLF)))
    emit("C457")
    obs["C458"] = (";".join(repr(median_of([float(r["max_vertex_dist_mm"])
                                      for r in status
                                      if (int(r["brepcheck_seam_edges"]) >= 10)
                                      == grp]))
                       for grp in (True, False)))
    emit("C458")
    obs["C459"] = (repr((float(s0["bbox_ymax"]) - float(s0["bbox_ymin"]))
                  / (float(s1["bbox_ymax"]) - float(s1["bbox_ymin"]))))
    emit("C459")
    obs["C460"] = (";".join(str(sum(int(dev[r["part_id"]]["n_fitted"])
                              for r in status
                              if (int(r["brepcheck_bad_wires"]) >= 10)
                              == grp))
                       for grp in (True, False)))
    emit("C460")
    obs["C461"] = (";".join(repr(median_of([float(r["mesh_volume_mm3"])
                                      for r in status
                                      if (int(r["brepcheck_bad_wires"]) >= 20)
                                      == grp]))
                       for grp in (True, False)))
    emit("C461")
    obs["C462"] = (";".join(repr(sum(float(r["rel_volume_err"]) for r in status
                               if (int(r["brepcheck_seam_edges"]) >= 10)
                               == grp))
                       for grp in (True, False)))
    emit("C462")

    # C463/C464: gate over the dyn-746 CSV itself (composition and sha).
    oracle746_rows = body_rows(oracle746_raw)
    obs["C463"] = (f"{len(oracle746_rows)} rows; "
             f"first462==recomputed:{oracle746_rows[:462] == out_rows}; "
             f"allMATCH:{all(r[5] == 'MATCH' for r in oracle746_rows)}")
    emit("C463")
    obs["C464"] = (digest(oracle746_raw))
    emit("C464")

    # C465-C470: new decompositions not published in aggregate by dyn-746.
    obs["C465"] = (";".join(str(sum(int(dev[r["part_id"]]["n_spheres"])
                              for r in status
                              if r["primary_cause"] == cause))
                      for cause in (INV, SLF)))
    emit("C465")
    obs["C466"] = (";".join(str(median_of([int(r["n_faces"])
                                     for r in status
                                     if (int(r["brepcheck_bad_wires"]) >= 10)
                                     == grp]))
                      for grp in (True, False)))
    emit("C466")
    obs["C467"] = (";".join(str(sum(int(dev[r["part_id"]]["n_cones"])
                              for r in status
                              if (int(r["brepcheck_seam_edges"]) >= 10)
                              == grp))
                       for grp in (True, False)))
    emit("C467")
    obs["C468"] = (repr((float(s0["bbox_zmax"]) - float(s0["bbox_zmin"]))
                  / (float(s1["bbox_zmax"]) - float(s1["bbox_zmin"]))))
    emit("C468")
    obs["C469"] = (";".join(str(sum(int(r["n_faces"]) for r in status
                              if r["rule3_ok"] == grp))
                      for grp in ("True", "False")))
    emit("C469")
    obs["C470"] = (";".join(repr(median_of([float(r["max_vertex_dist_mm"])
                                      for r in status
                                      if (int(r["brepcheck_bad_wires"]) >= 20)
                                      == grp]))
                       for grp in (True, False)))
    emit("C470")

    # C471/C472: gate over the dyn-767 CSV itself (composition and sha).
    oracle767_rows = body_rows(oracle767_raw)
    obs["C471"] = (f"{len(oracle767_rows)} rows; "
             f"first470==recomputed:{oracle767_rows[:470] == out_rows}; "
             f"allMATCH:{all(r[5] == 'MATCH' for r in oracle767_rows)}")
    emit("C471")
    obs["C472"] = (digest(oracle767_raw))
    emit("C472")

    # C473-C478: new decompositions not published in aggregate by dyn-767.
    obs["C473"] = (";".join(str(sum(int(dev[r["part_id"]]["n_decoded"])
                              for r in status
                              if r["primary_cause"] == cause))
                      for cause in (INV, SLF)))
    emit("C473")
    obs["C474"] = (";".join(repr(median_of([float(r["volume_mm3"])
                                       for r in status
                                       if (int(r["brepcheck_seam_edges"]) >= 10)
                                       == grp]))
                      for grp in (True, False)))
    emit("C474")
    obs["C475"] = (";".join(repr(median_of([float(r["mesh_volume_mm3"])
                                       for r in status
                                       if (int(r["brepcheck_seam_edges"]) >= 10)
                                       == grp]))
                      for grp in (True, False)))
    emit("C475")
    obs["C476"] = (";".join(str(sum(int(dev[r["part_id"]]["n_fitted"])
                              for r in status
                              if r["primary_cause"] == cause))
                      for cause in (INV, SLF)))
    emit("C476")
    obs["C477"] = (";".join(repr(median_of([float(r["rel_volume_err"])
                                       for r in status
                                       if (int(r["n_faces"]) < 50) == grp]))
                      for grp in (True, False)))
    emit("C477")
    obs["C478"] = (repr(((float(summary["step_bbox_xmax"])
                    - float(summary["step_bbox_xmin"]))
                   * (float(summary["step_bbox_ymax"])
                      - float(summary["step_bbox_ymin"])))
                  / ((float(summary["mesh_bbox_xmax"])
                      - float(summary["mesh_bbox_xmin"]))
                     * (float(summary["mesh_bbox_ymax"])
                        - float(summary["mesh_bbox_ymin"])))))
    emit("C478")

    # C479/C480: gate over the dyn-776 CSV itself (composition and sha).
    oracle776_rows = body_rows(oracle776_raw)
    emit_new("C479", "dyn776_composition",
             "dyn-776 checks = 478 rows (first 478 == recomputed "
             "C001-C478, all MATCH)",
             "478 rows; first478==recomputed:True; allMATCH:True",
             f"{len(oracle776_rows)} rows; "
             f"first478==recomputed:{oracle776_rows == out_rows}; "
             f"allMATCH:{all(r[5] == 'MATCH' for r in oracle776_rows)}")
    emit_new("C480", "dyn776_composition", "dyn-776 checks sha256",
             ORACLE776_SHA, digest(oracle776_raw))

    # C481-C486: new decompositions not published in aggregate by dyn-776.
    emit_new("C481", "new_decomposition",
             "sum dyn-125 n_planes by primary_cause "
             "InvalidWire;SelfIntersectingWire",
             "767;462",
             ";".join(str(sum(int(dev[r["part_id"]]["n_planes"])
                              for r in status
                              if r["primary_cause"] == cause))
                      for cause in (INV, SLF)))
    emit_new("C482", "new_decomposition",
             "sum dyn-125 n_spheres by brepcheck_seam_edges>=10;"
             "brepcheck_seam_edges<10",
             "0;3",
             ";".join(str(sum(int(dev[r["part_id"]]["n_spheres"])
                              for r in status
                              if (int(r["brepcheck_seam_edges"]) >= 10)
                              == grp))
                      for grp in (True, False)))
    emit_new("C483", "new_decomposition",
             "median max_vertex_dist_mm by n_faces<50;n_faces>=50 mm",
             "1.3013231096178426e-06;4.8629515092679665e-06",
             ";".join(repr(median_of([float(r["max_vertex_dist_mm"])
                                      for r in status
                                      if (int(r["n_faces"]) < 50) == grp]))
                      for grp in (True, False)))
    emit_new("C484", "new_decomposition",
             "sum dyn-125 n_decoded by brepcheck_seam_edges>=10;"
             "brepcheck_seam_edges<10",
             "68;167",
             ";".join(str(sum(int(dev[r["part_id"]]["n_decoded"])
                              for r in status
                              if (int(r["brepcheck_seam_edges"]) >= 10)
                              == grp))
                      for grp in (True, False)))
    emit_new("C485", "new_decomposition",
             "median brepcheck_bad_wires by brepcheck_seam_edges>=10;"
             "brepcheck_seam_edges<10",
             "4;16",
             ";".join(str(median_of([int(r["brepcheck_bad_wires"])
                                     for r in status
                                     if (int(r["brepcheck_seam_edges"]) >= 10)
                                     == grp]))
                      for grp in (True, False)))
    emit_new("C486", "new_decomposition",
             "sum dyn-125 n_cylinders by brepcheck_bad_wires>=20;"
             "brepcheck_bad_wires<20",
             "107;278",
             ";".join(str(sum(int(dev[r["part_id"]]["n_cylinders"])
                              for r in status
                              if (int(r["brepcheck_bad_wires"]) >= 20)
                              == grp))
                      for grp in (True, False)))

    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["check_id", "category", "description",
                         "expected", "observed", "result"])
        writer.writerows(out_rows)
    mism = [r for r in out_rows if r[5] != "MATCH"]
    print(f"dyn-776 recount: {len(status)} parts, {total_bad} bad wires, "
          f"{total_seam} seam edges, {len(out_rows)} checks, "
          f"{len(mism)} mismatches")
    for r in mism:
        print("MISMATCH", r)
    return 1 if mism else 0


if __name__ == "__main__":
    raise SystemExit(main())
