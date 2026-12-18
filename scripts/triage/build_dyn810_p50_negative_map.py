#!/usr/bin/env python3
"""Build the dyn-810 CSV and the Result tables of its note (issue #921).

Maps each of today's 101 Dev L2 failures (the dyn-129 frame) to one of the
five classes #50 closed at the Phase-4 close (fitness row
``20261113T231506Z-c2ab64``, L2 Dev 1,033/1,381 = 74.80%) or to
``new-since-50``, and gives each #50 class its reopen criterion as a column.

The mapping is by file membership: a part belongs to the #50 class its
sha256 had in the Phase-4 per-file export census.  Inputs, all committed
CSVs (no corpus is read by ``build()``):

* ``docs/evidence/data/dyn-129-census.csv`` -- today's frame: the rows with
  ``split=dev`` and ``l2_status=fail`` (the pinned accepted run
  ``20261212T020324Z-9a461f``, still the last accepted row);
* ``docs/evidence/data/stage15-identity-export-files.csv`` -- the Phase-4
  close per-file L2 classes (Dev rows only);
* ``docs/evidence/data/stage13-membership.csv`` -- splits #50's
  ``undecoded-variant`` into ``no-pool`` (128) and the composite UV family
  (12);
* ``docs/evidence/data/stage13-elementspace-census.csv`` (``token_nodes``:
  38 scene-graph directories vs 90 template-node layouts),
  ``stage12-noncomposite-census.csv`` (``cb0001_hits``: 121 CB0001
  catalogs) and ``stage14-export-failures-census.csv`` (``mechanism``) --
  the #50 sub-families;
* ``docs/evidence/data/reference-plane-only-parts.csv`` and
  ``dyn-151-store-probes.csv`` -- today's documented negatives and the
  owner child of epic #806 per row.

Outputs:

* docs/evidence/data/dyn-810-p50-negative-map.csv (one row per failure)
* the tables between the markers under Result in
  docs/evidence/2026-12-14-dyn-810-p50-negative-map.md

``--remeasure --corpus-root DIR`` re-exports the 101 parts with today's
code through the fitness L2 scorer and prints whether any class moved; it
writes nothing and is not part of ``--check``.  Dev only: every row is
filtered to ``split=dev`` before anything is read; no held-out file is
opened (ADR-0005).

Run::

    python scripts/triage/build_dyn810_p50_negative_map.py          # write both
    python scripts/triage/build_dyn810_p50_negative_map.py --check  # recompute, compare, write nothing
    python scripts/triage/build_dyn810_p50_negative_map.py --remeasure --corpus-root DIR
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-14-dyn-810-p50-negative-map.md"
CSV = DATA / "dyn-810-p50-negative-map.csv"
BEGIN = "<!-- dyn-810:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-810:result-table:end -->"

CENSUS = DATA / "dyn-129-census.csv"
PHASE4 = DATA / "stage15-identity-export-files.csv"
MEMBERSHIP = DATA / "stage13-membership.csv"
ELEMENTSPACE = DATA / "stage13-elementspace-census.csv"
NONCOMPOSITE = DATA / "stage12-noncomposite-census.csv"
EXPORT_FAILURES = DATA / "stage14-export-failures-census.csv"
REFERENCE_PLANES = DATA / "reference-plane-only-parts.csv"
STORE_PROBES = DATA / "dyn-151-store-probes.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"

#: The five #50 classes, in #50's order, plus the bucket for parts that
#: passed at the Phase-4 close.
CLASSES = ("no-pool", "missing-locator", "composite-uv", "empty-mesh", "not-manifold", "new-since-50")

#: #50's Dev counts at the Phase-4 close (the not-manifold class is 24
#: not-manifold + 1 degenerate-triangles Dev rows; #50's 26 adds 1 held-out).
PHASE4_COUNTS = {
    "no-pool": 128, "missing-locator": 125, "composite-uv": 12,
    "empty-mesh": 58, "not-manifold": 25,
}

REOPEN = {
    "no-pool": (
        "committed byte evidence that the part carries a bounded surface the exporter can mesh: "
        "an E5 face reached through a class-1 link (#819), a parsed 0xf1 face (#820), or a "
        "payload in a container the shipped store probes do not bound, turned into a mesh "
        "(#808, #813); a reference-plane-only row reopens only if #807 finds a bounded face. "
        "Not effort: the 128 stores carry zero facet records (stage-13)"
    ),
    "missing-locator": (
        "a locator that bounds a validated span with payload in a part that has none today "
        "(dyn-151 probes; second store location #809), or byte evidence that a CB0001 catalog "
        "body carries geometry (#810); a non-CATPart stub (manifest magic_ok=no) never reopens "
        "under L2, it is a denominator decision (dyn-129 options 1/2)"
    ),
    "composite-uv": (
        "the shipped B-spline evaluator (src/catpart/geometry/surface.py::evaluate) yields "
        "the UV elements' coordinates on committed evidence; the re-test of the 12 is #922"
    ),
    "empty-mesh": (
        "closed in today's frame (0 of 58 fail); reopen only if an accepted fitness row "
        "fails one of the 58 again, as a regression"
    ),
    "not-manifold": (
        "closed in today's frame (0 of 25 fail); reopen only if an accepted fitness row "
        "fails one of the 25 again, as a regression"
    ),
    "new-since-50": (
        "no rows: every one of today's failures already failed in a #50 class at the "
        "Phase-4 close; a future row here needs its own family evidence (ADR-0008)"
    ),
}

FIELDS = (
    "sha256", "path", "l2_class_today", "dyn129_disposition", "documented_negative",
    "owner_issue", "p50_class", "p50_phase4_l2", "p50_subfamily", "p50_reopen_criterion",
)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _by_sha(path: Path, dev_only: bool = True) -> dict[str, dict[str, str]]:
    return {r["sha256"]: r for r in _read(path) if not dev_only or r.get("split", "dev") == "dev"}


def today_failures() -> list[dict[str, str]]:
    """The dyn-129 frame: Dev rows with ``l2_status=fail``, sorted by sha256."""
    rows = [r for r in _read(CENSUS) if r["split"] == "dev" and r["l2_status"] == "fail"]
    return sorted(rows, key=lambda r: r["sha256"])


def p50_class(phase4: dict[str, str] | None, membership: dict[str, str] | None) -> tuple[str, str]:
    """(#50 class, the Phase-4 L2 class) of one Dev part."""
    if phase4 is None:
        raise SystemExit("dyn-810: a dyn-129 failure is not in the Phase-4 per-file census")
    l2 = phase4["error_class"] or phase4["failed_check"] or phase4["l2_status"]
    if phase4["error_class"] == "missing-geometry-store":
        return "missing-locator", l2
    if phase4["error_class"] == "undecoded-variant":
        family = (membership or {}).get("family")
        if family == "no-pool":
            return "no-pool", l2
        if family == "composite-failclosed":
            return "composite-uv", l2
        raise SystemExit(f"dyn-810: undecoded-variant with stage-13 family {family!r}")
    if phase4["failed_check"] == "empty-mesh":
        return "empty-mesh", l2
    if phase4["failed_check"] in ("not-manifold", "degenerate-triangles"):
        return "not-manifold", l2
    if phase4["l2_status"] == "pass":
        return "new-since-50", l2
    raise SystemExit(f"dyn-810: unknown Phase-4 class {l2!r}")


def subfamily(cls: str, sha: str, tables: dict[str, dict[str, dict[str, str]]]) -> str:
    """#50's own sub-family of the part, from the committed stage censuses."""
    if cls == "no-pool":
        nodes = tables["elementspace"][sha]["token_nodes"]
        return "scene-graph-directory" if nodes == "0" else "template-node-layout"
    if cls == "missing-locator":
        hits = tables["noncomposite"][sha]["cb0001_hits"]
        return "cb0001-catalog" if hits not in ("", "0") else "other"
    if cls == "composite-uv":
        return "bad44bdf-residue" if sha.startswith("bad44bdf") else "uv-element-semantics"
    if cls in ("empty-mesh", "not-manifold"):
        return tables["export_failures"].get(sha, {}).get("mechanism", "")
    return ""


def negative_and_owner(row: dict[str, str], reference_planes: set[str],
                       probes: dict[str, dict[str, str]]) -> tuple[str, str]:
    """Today's documented-negative label and the #806 child that owns the row.

    The owner follows #806's table: reference-plane-only (39 + 5 store rows)
    is #807; store rows with ``topology`` evidence #808; store rows with no
    payload and no-E5 point-run rows #810; other no-E5 rows #813; no-link
    #819; 0xf1 #820.  The 4 non-CATPart stubs have no child.
    """
    sha, disposition = row["sha256"], row["disposition"]
    if sha in reference_planes:
        return "reference-plane-only", "#807"
    if disposition == "stub":
        return "non-catpart-stub", ""
    evidence = probes.get(sha, {}).get("evidence_class", "")
    if disposition == "store-ausente":
        return "open", "#808" if evidence == "topology" else "#810"
    if disposition == "no-e5-geometry":
        return "open", "#810" if evidence == "point-run" else "#813"
    if disposition == "e5-candidate-no-link":
        return "open", "#819"
    if disposition == "e5-candidate-0xf1":
        return "open", "#820"
    raise SystemExit(f"dyn-810: disposition {disposition!r} has no owner")


def build() -> list[dict[str, str]]:
    """One row per dyn-129 L2 failure, sorted by sha256."""
    phase4 = _by_sha(PHASE4)
    membership = _by_sha(MEMBERSHIP)
    tables = {
        "elementspace": _by_sha(ELEMENTSPACE),
        "noncomposite": _by_sha(NONCOMPOSITE),
        "export_failures": _by_sha(EXPORT_FAILURES),
    }
    reference_planes = {
        r["sha256"] for r in _read(REFERENCE_PLANES)
        if r["split"] == "dev" and r["verdict"] == "reference-plane-only"
    }
    probes = _by_sha(STORE_PROBES)
    rows = []
    for row in today_failures():
        sha = row["sha256"]
        cls, l2 = p50_class(phase4.get(sha), membership.get(sha))
        negative, owner = negative_and_owner(row, reference_planes, probes)
        rows.append({
            "sha256": sha,
            "path": row["path"],
            "l2_class_today": row["failed_check"] or row["error_class"],
            "dyn129_disposition": row["disposition"],
            "documented_negative": negative,
            "owner_issue": owner,
            "p50_class": cls,
            "p50_phase4_l2": l2,
            "p50_subfamily": subfamily(cls, sha, tables),
            "p50_reopen_criterion": REOPEN[cls],
        })
    check_frame(rows, phase4, membership)
    return rows


def check_frame(rows, phase4, membership) -> None:
    """The invariants the note's prose relies on; any drift stops the build."""
    errors = []
    if len(rows) != 101:
        errors.append(f"{len(rows)} failure rows, expected 101")
    dev_parts = {r["sha256"] for r in _read(MANIFEST) if r["split"] == "dev" and r["kind"] == "part"}
    if set(phase4) != dev_parts:
        errors.append("the Phase-4 census Dev rows are not the manifest's Dev parts")
    counts = Counter(p50_class(phase4[s], membership.get(s))[0] for s in phase4)
    for cls, want in PHASE4_COUNTS.items():
        if counts[cls] != want:
            errors.append(f"Phase-4 {cls}: {counts[cls]}, #50 says {want}")
    negatives = Counter(r["documented_negative"] for r in rows)
    if (negatives["reference-plane-only"], negatives["non-catpart-stub"]) != (44, 4):
        errors.append(f"documented negatives {dict(negatives)}, dyn-129 says 44 + 4")
    if errors:
        raise SystemExit("dyn-810: frame check failed: " + "; ".join(errors))


def summary_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Per #50 class: Phase-4 count, today's failures, negatives, open, owners."""
    phase4 = _by_sha(PHASE4)
    membership = _by_sha(MEMBERSHIP)
    at_close = Counter(p50_class(phase4[s], membership.get(s))[0] for s in phase4)
    out = []
    for cls in CLASSES:
        mine = [r for r in rows if r["p50_class"] == cls]
        neg = Counter(r["documented_negative"] for r in mine)
        owners = Counter(r["owner_issue"] for r in mine if r["owner_issue"])
        subs = Counter(r["p50_subfamily"] for r in mine if r["p50_subfamily"])
        out.append({
            "p50 class": cls,
            "Phase-4 Dev": str(at_close[cls]) if cls != "new-since-50" else "-",
            "fail today": str(len(mine)),
            "ref-plane-only": str(neg["reference-plane-only"]),
            "non-CATPart stub": str(neg["non-catpart-stub"]),
            "open": str(neg["open"]),
            "#806 owners": " ".join(f"{k}:{v}" for k, v in sorted(owners.items())) or "-",
            "#50 sub-family (today)": " ".join(f"{k}:{v}" for k, v in sorted(subs.items())) or "-",
        })
    total = {
        "p50 class": "total",
        "Phase-4 Dev": str(sum(PHASE4_COUNTS.values())),
        "fail today": str(len(rows)),
    }
    for key in ("ref-plane-only", "non-CATPart stub", "open"):
        total[key] = str(sum(int(r[key]) for r in out))
    total["#806 owners"] = total["#50 sub-family (today)"] = ""
    out.append(total)
    return out


def crosstab_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """#50 class x dyn-129 disposition (rows with at least one part)."""
    pairs = Counter((r["p50_class"], r["dyn129_disposition"], r["l2_class_today"]) for r in rows)
    order = {c: i for i, c in enumerate(CLASSES)}
    return [
        {"p50 class": c, "dyn-129 disposition": d, "L2 class today": l2, "parts": str(n)}
        for (c, d, l2), n in sorted(pairs.items(), key=lambda kv: (order[kv[0][0]], -kv[1], kv[0]))
    ]


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _table(rows: list[dict[str, str]]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    keys = list(rows[0])
    lines = ["| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
    lines += ["| " + " | ".join(cell(row[k]) for k in keys) + " |" for row in rows]
    return "\n".join(lines)


def render_table(rows: list[dict[str, str]]) -> str:
    reopen = [{"p50 class": c, "reopen criterion (CSV column `p50_reopen_criterion`)": REOPEN[c]}
              for c in CLASSES]
    return "\n\n".join((_table(summary_rows(rows)), _table(crosstab_rows(rows)), _table(reopen)))


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def _remeasure_one(task: tuple[str, str]) -> tuple[str, str]:
    import tempfile

    from catpart.fitness.runner import _measure_l2

    sha, path = task
    with tempfile.TemporaryDirectory(prefix="dyn810-") as tmp:
        record = _measure_l2(Path(path), Path(tmp) / "part.ply")
    if record["status"] == "pass":
        return sha, "pass"
    return sha, record.get("error_class") or record.get("failed_check") or record["status"]


def remeasure(corpus_root: Path, workers: int) -> int:
    """Re-export the 101 with today's code; print moves, write nothing."""
    from concurrent.futures import ProcessPoolExecutor

    local = {r["sha256"]: r["local_path"] for r in _read(MANIFEST) if r["split"] == "dev"}
    frame = today_failures()
    tasks = [(r["sha256"], str(corpus_root / local[r["sha256"]])) for r in frame]
    with ProcessPoolExecutor(workers) as pool:
        now = dict(pool.map(_remeasure_one, tasks))
    moved = [(r["sha256"][:12], r["failed_check"] or r["error_class"], now[r["sha256"]])
             for r in frame if now[r["sha256"]] != (r["failed_check"] or r["error_class"])]
    print(f"dyn-810 remeasure: {len(frame)} parts, classes today {dict(Counter(now.values()))}")
    for sha12, before, after in moved:
        print(f"  moved {sha12}: {before} -> {after}")
    print(f"dyn-810 remeasure: {len(moved)} moved")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument("--remeasure", action="store_true", help="re-export the 101 (needs --corpus-root)")
    parser.add_argument("--corpus-root", type=Path, help="directory holding the manifest's local_path")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args(argv)
    if args.remeasure:
        if args.corpus_root is None:
            parser.error("--remeasure needs --corpus-root")
        return remeasure(args.corpus_root, args.workers)
    rows = build()
    want = {CSV: render_csv(rows), NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-810: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-810: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-810: wrote {CSV.relative_to(ROOT)} and the note's tables, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
