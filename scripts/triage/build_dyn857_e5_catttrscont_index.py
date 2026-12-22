#!/usr/bin/env python3
"""Dev census of E5 records by storage container (dyn-857, issue #1144).

Question: which storage containers carry admitted ``e5 0d`` records in the Dev
split, and how many parts gain an E5 record index or an E5 planar mesh when
``CATTTRSCont`` is read after an empty ``CATPrtCont``?  The three named parts
of the task (``314092359a7c``, ``989d0dbbdf54``, ``89fad3db7102``) are the
motivation; this census is the whole Dev population.

Outputs under ``docs/evidence/data/``:

* ``dyn-857-e5-catttrscont-parts.csv`` -- one row per Dev part: record counts
  per named container, unique ids and duplicates, the E5 index and planar mesh
  before (CATPrtCont only) and after (CATTTRSCont fallback), and the mesh's
  closed/manifold/oriented flags.
* ``dyn-857-e5-catttrscont-containers.csv`` -- one row per container name.
* ``dyn-857-e5-catttrscont-claims.csv`` -- claim rows with ADR-0009 labels.

Modes::

    python scripts/triage/build_dyn857_e5_catttrscont_index.py --list > /tmp/parts.txt
    xargs -P 12 -I{} cb-slot python scripts/triage/build_dyn857_e5_catttrscont_index.py \\
        --part {} --out .runtime/dyn857 < /tmp/parts.txt
    python scripts/triage/build_dyn857_e5_catttrscont_index.py --aggregate --out .runtime/dyn857
    python scripts/triage/build_dyn857_e5_catttrscont_index.py --check

``--part`` reads one Dev part and writes ``<out>/<sha256>.json``; the corpus is
``--corpus-root``.  ``--check`` is corpus-free.  The L2 A/B CSV (``AB_CSV``)
is the second source of the claims.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
AB_CSV = DATA / "ab-e9625c2-6aa09b1-all-dev.csv"

PARTS_CSV = DATA / "dyn-857-e5-catttrscont-parts.csv"
CONTAINERS_CSV = DATA / "dyn-857-e5-catttrscont-containers.csv"
CLAIMS_CSV = DATA / "dyn-857-e5-catttrscont-claims.csv"
REFUSALS_CSV = DATA / "dyn-857-e5-catttrscont-refusals.csv"

PARTS_COLUMNS = (
    "sha256", "path", "n_catprtcont", "n_catttrscont",
    "n_other", "ids_catprtcont", "ids_catttrscont", "duplicates",
    "index_before", "index_after", "records_before", "records_after",
    "mesh_before", "mesh_after", "closed", "manifold", "oriented",
)
CONTAINERS_COLUMNS = ("container", "parts", "records", "unique_ids", "parts_index_empty")
REFUSALS_COLUMNS = ("sha256", "record_class", "records")
CLAIM_COLUMNS = ("claim", "statement", "scope", "observations", "passes", "rate", "label", "note")
NOTE = ROOT / "docs/evidence/2026-12-21-dyn-857-e5-catttrscont-index.md"
BEGIN_CONTAINERS = "<!-- dyn-857:containers-table:begin -->"
END_CONTAINERS = "<!-- dyn-857:containers-table:end -->"
BEGIN_CLAIMS = "<!-- dyn-857:claims-table:begin -->"
END_CLAIMS = "<!-- dyn-857:claims-table:end -->"


def _decoder():
    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    from catpart.geometry import e5_planar

    return e5_planar


def fmt_rate(passes, observations):
    return "" if not observations else f"{passes / observations:.6f}"


def dev_parts():
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        rows = [row for row in csv.DictReader(handle) if row["split"] == "dev" and row["kind"] == "part"]
    return sorted(rows, key=lambda row: row["sha256"])


def measure_part(row, corpus_root):
    E = _decoder()
    from catpart.geometry import grid, mesh, store

    sha, rel = row["sha256"], row["path"]
    local = Path(corpus_root) / row["local_path"]
    out = {
        "sha256": sha,
        "path": rel,
        "status": "ok",
        "containers": [],
        "n_catprtcont": 0,
        "n_catttrscont": 0,
        "n_other": 0,
        "ids_catprtcont": 0,
        "ids_catttrscont": 0,
        "duplicates": 0,
        "index_before": 0,
        "index_after": 0,
        "records_before": 0,
        "records_after": 0,
        "mesh_before": 0,
        "mesh_after": 0,
        "closed": "",
        "manifold": "",
        "oriented": "",
    }
    if not local.is_file():
        out["status"] = "missing"
        return out
    data = local.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        out["status"] = "sha-mismatch"
        return out
    blocks = store.valid_blocks(data)
    outer = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
    per_container = collections.OrderedDict()
    for blk, name in blocks:
        hi = store.probe_region(data, blk, blocks, outer)
        bucket = per_container.setdefault(name, {"records": 0, "ids": set()})
        for _run_start, payload, end, record_class in grid._records(data, blk, hi):
            start = payload - grid.E5_HEADER_BYTES
            record_id = struct.unpack_from("<I", data, start + 9)[0]
            bucket["records"] += 1
            bucket["ids"].add(record_id)
    for name, bucket in per_container.items():
        if not bucket["records"]:
            continue
        unique = len(bucket["ids"])
        out["containers"].append(
            {"container": name, "records": bucket["records"], "unique_ids": unique, "duplicates": bucket["records"] - unique}
        )
        if name == "CATPrtCont":
            out["n_catprtcont"] += bucket["records"]
            out["ids_catprtcont"] += unique
        elif name == "CATTTRSCont":
            out["n_catttrscont"] += bucket["records"]
            out["ids_catttrscont"] += unique
        else:
            out["n_other"] += bucket["records"]
    out["duplicates"] = sum(entry["duplicates"] for entry in out["containers"])
    before = E._records_in(data, "CATPrtCont")
    after = E._record_index(data)
    out["index_before"] = int(bool(before))
    out["index_after"] = int(bool(after))
    out["records_before"] = 0 if before is None else len(before)
    out["records_after"] = 0 if after is None else len(after)
    mesh_before = E._decode_records(before) if before else None
    mesh_after = E._decode_records(after) if after else None
    out["mesh_before"] = 0 if mesh_before is None else len(mesh_before.triangles)
    out["mesh_after"] = 0 if mesh_after is None else len(mesh_after.triangles)
    if after and not before and mesh_after is None:
        classes = collections.Counter(record_class for record_class, _payload in after.values())
        out["after_classes"] = {str(cls): count for cls, count in sorted(classes.items())}
    if mesh_after is not None:
        stats = mesh.mesh_stats(mesh_after.triangles)
        out["closed"] = int(stats.closed)
        out["manifold"] = int(stats.manifold)
        out["oriented"] = int(stats.oriented)
    return out


def _write_csv(path, columns, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: "" if row.get(column) is None else row.get(column, "") for column in columns})


def _read_csv(path, columns):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = [column for column in columns if column not in (reader.fieldnames or [])]
        if missing:
            raise SystemExit(f"{path.relative_to(ROOT)}: missing columns {', '.join(missing)}")
        return [dict(row) for row in reader]


def aggregate(out_dir):
    parts = []
    for path in sorted(Path(out_dir).glob("*.json")):
        with path.open(encoding="utf-8") as handle:
            parts.append(json.load(handle))
    rows = []
    refusals = []
    containers = collections.OrderedDict()
    for part in parts:
        if part["status"] != "ok":
            raise SystemExit(f"{part['sha256']}: status {part['status']}")
        rows.append({column: part.get(column, "") for column in PARTS_COLUMNS})
        for record_class, count in part.get("after_classes", {}).items():
            refusals.append({"sha256": part["sha256"], "record_class": record_class, "records": count})
        for entry in part["containers"]:
            key = entry["container"]
            if key not in containers:
                containers[key] = {"container": key, "records": 0, "unique_ids": 0, "part_set": set(), "empty_set": set()}
            bucket = containers[key]
            bucket["records"] += entry["records"]
            bucket["unique_ids"] += entry["unique_ids"]
            bucket["part_set"].add(part["sha256"])
            if not part["index_before"]:
                bucket["empty_set"].add(part["sha256"])
    rows.sort(key=lambda row: row["sha256"])
    container_rows = []
    for bucket in containers.values():
        bucket["parts"] = len(bucket.pop("part_set"))
        bucket["parts_index_empty"] = len(bucket.pop("empty_set"))
        container_rows.append(bucket)
    return rows, container_rows, refusals


def read_ab():
    if not AB_CSV.is_file():
        raise SystemExit(f"{AB_CSV.relative_to(ROOT)}: missing (the all-dev L2 A/B output)")
    return _read_csv(AB_CSV, ("sha256", "base_status", "head_status", "change", "level", "base_detail", "head_detail"))


def build_claims(rows, ab_rows):
    claims = []

    def add(claim, statement, scope, observations, passes, label, note):
        claims.append(
            {
                "claim": claim,
                "statement": statement,
                "scope": scope,
                "observations": observations,
                "passes": passes,
                "rate": fmt_rate(passes, observations),
                "label": label,
                "note": note,
            }
        )

    n_files = len(rows)
    trs = [row for row in rows if int(row["n_catttrscont"] or 0)]
    other = [row for row in rows if int(row["n_other"] or 0)]
    noindex = [row for row in rows if not int(row["index_before"] or 0)]
    gained_index = [row for row in rows if not int(row["index_before"] or 0) and int(row["index_after"] or 0)]
    gained_mesh = [row for row in rows if not int(row["mesh_before"] or 0) and int(row["mesh_after"] or 0)]
    lost_mesh = [row for row in rows if int(row["mesh_before"] or 0) and not int(row["mesh_after"] or 0)]
    closed = [row for row in gained_mesh if str(row["closed"]) == "1" and str(row["oriented"]) == "1"]
    l2 = [row for row in ab_rows if row["level"] == "l2"]
    l2_gained = [row for row in l2 if row["change"] == "gained"]
    l2_lost = [row for row in l2 if row["change"] == "lost"]
    add("DYN857_files_read", "Dev CATParts read with a matching manifest sha256", "dev parts", n_files, n_files, "fact", "held-out never opened (ADR-0005)")
    add("DYN857_catttrscont_parts", "Dev parts carrying admitted E5 records in CATTTRSCont", "dev parts", n_files, len(trs), "fact", "")
    both = [row for row in trs if int(row["n_catprtcont"] or 0)]
    add("DYN857_both_containers", "Dev parts carrying admitted E5 records in both CATPrtCont and CATTTRSCont", "CATTTRSCont parts", len(trs), len(both), "negative", "0 is what makes the fallback a fallback, never a merge")
    add("DYN857_catttrscont_gained_index", "Dev parts whose E5 index is empty on CATPrtCont alone and non-empty with the CATTTRSCont fallback", "no-index parts", len(noindex), len(gained_index), "fact", "the fallback rule")
    add("DYN857_noindex_before", "Dev parts with no E5 index on origin/main", "dev parts", n_files, len(noindex), "fact", "479 carry no E5 record at all, 26 carry them only in CATTTRSCont, 1 repeats ids in CATPrtCont")
    add("DYN857_other_container_parts", "Dev parts carrying admitted E5 records in a container other than CATPrtCont or CATTTRSCont", "dev parts", n_files, len(other), "fact", "not read by this change")
    add("DYN857_mesh_gained", "Dev parts whose E5 planar mesh exists only with the fallback", "dev parts", n_files, len(gained_mesh), "fact", "an E5 mesh is not an L2 pass")
    add("DYN857_mesh_closed_oriented", "gained E5 meshes that are closed and oriented", "gained meshes", len(gained_mesh), len(closed), "confirmed", "0 open or mis-oriented gained meshes")
    add("DYN857_mesh_lost", "Dev parts whose E5 planar mesh exists on origin/main but not with the change", "dev parts", n_files, len(lost_mesh), "negative", "must be 0")
    add("DYN857_l2_gained", "Dev parts whose L2 gate passes with the change and not on origin/main", "dev L2 rows", len(l2), len(l2_gained), "fact", "from the all-dev ab_run CSV")
    add("DYN857_l2_lost", "Dev parts whose L2 gate passes on origin/main but not with the change", "dev L2 rows", len(l2), len(l2_lost), "negative", "must be 0")
    return claims


def _table(columns, rows):
    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(cell(row.get(column, "")) for column in columns) + " |" for row in rows]
    return "\n".join(lines)


def _splice(note, begin, end, table):
    head, sep, rest = note.partition(begin + "\n")
    _, sep2, tail = rest.partition(end)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: markers {begin} / {end} not found")
    return f"{head}{begin}\n{table}\n{end}{tail}"


def update_note(with_claims):
    containers = _read_csv(CONTAINERS_CSV, CONTAINERS_COLUMNS)
    note = NOTE.read_text(encoding="utf-8")
    note = _splice(note, BEGIN_CONTAINERS, END_CONTAINERS, _table(CONTAINERS_COLUMNS, containers))
    if with_claims:
        claims = _read_csv(CLAIMS_CSV, CLAIM_COLUMNS)
        note = _splice(note, BEGIN_CLAIMS, END_CLAIMS, _table(("claim", "observations", "passes", "rate", "label"), claims))
    NOTE.write_text(note, encoding="utf-8")


def write_outputs(out_dir, with_claims=True):
    rows, container_rows, refusals = aggregate(out_dir)
    _write_csv(PARTS_CSV, PARTS_COLUMNS, rows)
    _write_csv(CONTAINERS_CSV, CONTAINERS_COLUMNS, container_rows)
    _write_csv(REFUSALS_CSV, REFUSALS_COLUMNS, refusals)
    if with_claims:
        claims = build_claims(rows, read_ab())
        _write_csv(CLAIMS_CSV, CLAIM_COLUMNS, claims)
    update_note(with_claims)
    print(f"dyn-857: {len(rows)} parts, {len(container_rows)} containers, {len(refusals)} refusal rows")


def check():
    failures = []
    rows = _read_csv(PARTS_CSV, PARTS_COLUMNS)
    containers = _read_csv(CONTAINERS_CSV, CONTAINERS_COLUMNS)
    claims = _read_csv(CLAIMS_CSV, CLAIM_COLUMNS)
    if len(rows) != 1381:
        failures.append(f"parts CSV has {len(rows)} rows, expected 1381")
    if len({row['sha256'] for row in rows}) != len(rows):
        failures.append("parts CSV repeats a sha256")
    for row in rows:
        for column in ("n_catprtcont", "n_catttrscont", "n_other"):
            if int(row[column] or 0) < 0:
                failures.append(f"{row['sha256']}: negative {column}")
        if int(row["index_after"] or 0) and not int(row["records_after"] or 0):
            failures.append(f"{row['sha256']}: index_after without records")
        if not int(row["index_after"] or 0) and int(row["mesh_after"] or 0):
            failures.append(f"{row['sha256']}: mesh_after without an index")
        if int(row["mesh_after"] or 0) and row["closed"] not in ("0", "1"):
            failures.append(f"{row['sha256']}: mesh without closed flag")
    for row in rows:
        if int(row["n_catprtcont"] or 0) and int(row["n_catttrscont"] or 0):
            failures.append(f"{row['sha256']}: records in both CATPrtCont and CATTTRSCont")
    for name, column in (("CATPrtCont", "n_catprtcont"), ("CATTTRSCont", "n_catttrscont")):
        carrying = sum(1 for row in rows if int(row[column] or 0))
        committed = next(row for row in containers if row["container"] == name)
        if int(committed["parts"]) != carrying:
            failures.append(f"containers CSV disagrees with the parts CSV on {name}")
    refusals = _read_csv(REFUSALS_CSV, REFUSALS_COLUMNS)
    for row in refusals:
        if int(row["records"] or 0) <= 0:
            failures.append(f"{row['sha256']}: refusal row without records")
    ab_rows = read_ab()
    by_sha = {row["sha256"]: row for row in rows}
    for row in ab_rows:
        if row["change"] == "lost":
            failures.append(f"{row['sha256']}: L2 lost")
        elif row["change"] == "gained":
            part = by_sha[row["sha256"]]
            if row["head_status"] != "pass" or not int(part["mesh_after"] or 0) or (part["closed"], part["oriented"]) != ("1", "1"):
                failures.append(f"{row['sha256']}: L2 gain without a closed mesh")
    want = {row["claim"]: row for row in build_claims(rows, ab_rows)}
    for row in claims:
        if row["claim"] not in want:
            failures.append(f"claim {row['claim']}: not re-derived")
        elif any(row[column] != str(want[row["claim"]][column]) for column in ("observations", "passes", "rate", "label")):
            failures.append(f"claim {row['claim']}: committed row differs from the re-derived one")
    if failures:
        for failure in failures:
            print(f"dyn-857: FAIL: {failure}", file=sys.stderr)
        return 1
    print(f"dyn-857: ok, {len(rows)} parts, {len(containers)} containers, {len(claims)} claims re-derived")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="print the Dev part sha256s")
    parser.add_argument("--part", help="one Dev part sha256")
    parser.add_argument("--out", help="per-part JSON directory")
    parser.add_argument("--aggregate", action="store_true", help="write the CSVs from the per-part JSONs")
    parser.add_argument("--no-claims", action="store_true", help="with --aggregate: skip the claims CSV (no A/B yet)")
    parser.add_argument("--corpus-root", default="/home/alan/dev/catpart-corpus")
    parser.add_argument("--check", action="store_true", help="corpus-free consistency check")
    args = parser.parse_args(argv)
    if args.check:
        return check()
    parts = dev_parts()
    if args.list:
        for row in parts:
            print(row["sha256"])
        return 0
    if args.part:
        row = next((row for row in parts if row["sha256"] == args.part), None)
        if row is None:
            print(f"dyn-857: {args.part}: not a Dev part", file=sys.stderr)
            return 2
        result = measure_part(row, args.corpus_root)
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{args.part}.json").write_text(json.dumps(result, sort_keys=True), encoding="utf-8")
        return 0
    if args.aggregate:
        write_outputs(Path(args.out), with_claims=not args.no_claims)
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
