#!/usr/bin/env python3
"""Wireframe-only detector over the 1,381 Dev parts: curves present, zero bounded faces (#818, N-235).

A part whose only shape is curves has nothing to mesh, like a
reference-plane-only part (dyn-825).  The detector of #818 is "at least one
curve record, zero bounded faces"; this script measures both sides on every
Dev CATPart and asks the issue's validation question: does the detector fire
on any of the 1,280 L2 passes (a hit there is a detector bug), and which of
the 53 open L2 failures does it name?

Curve side (``catpart.brep.curves``):

* ``curve_records`` -- every ``33 3X`` record ``iter_curve_records`` walks
  over the whole file, with the per-family split ``curve_32`` ... ``curve_38``;
* ``curve_decoded`` -- the records that also decode under their family's
  shipped decoder (``33 32`` canonical ``len == 2`` + ``decode_line``,
  ``decode_midring``, ``decode_circle``, ``decode_conic``).  ``33 36`` has
  no decoder, so it never counts here.

Face side, every face carrier a committed census walks:

* the E5 face census of ``scripts/triage/probe_reference_plane_only.py``
  (``measure()``): ``faces``, ``faces_bounded``, ``faces_unbounded``,
  ``faces_mixed``, ``faces_unresolved``, the A/B ``0x5f``/``0x62`` frames and
  the longest stride-8 face-bound run (FBB);
* ``face_gp_subrecords`` -- CAT3DFaceGP ``0x51`` / counter-table ``0x50``
  sub-record openings (``[20|30] 04 04 ff ff <BGR> [51|50]``) anywhere in the
  file, by ``catpart.geometry.face_gp._subrecord_positions``: the face
  tessellation the bag-rep and compact see-body routes mesh.

``face_evidence`` (derived):

* ``bounded`` -- ``faces_bounded``, ``faces_mixed`` or ``face_gp_subrecords``
  is not 0, or an FBB run of 3 or more;
* ``undecided`` -- not bounded, but an E5 face the census cannot resolve or an
  A/B face/loop frame (a face carrier whose extent is not measured);
* ``unbounded-only`` -- at least one E5 face, every one unbounded (reference
  planes), nothing else;
* ``none`` -- no face carrier at all.

"Zero bounded faces" is ``face_evidence`` in ``{none, unbounded-only}``.
Three detector readings, one column each:

* ``hit_e5_ab_fbb`` -- ``curve_records >= 1`` and zero bounded faces with the
  face-GP carrier left out (the #807 face census alone);
* ``hit_literal`` -- ``curve_records >= 1`` and zero bounded faces (#818's
  wording, all carriers);
* ``hit_decoded`` -- ``curve_decoded >= 1`` and zero bounded faces.

Cross-checks carried per row: ``l2_face_gp_route`` (the face-GP route
warning the pinned run records for the part) and ``dyn837_preview_shows``
(dyn-837's manual verdict on the embedded preview image, for the 72
``empty-mesh`` parts only; ``docs/evidence/data/dyn-837-empty-mesh-previews.csv``).

``candidate_if_ab_unbounded`` marks the rows that would be ``hit_decoded``
if their A/B face/loop frames turned out unbounded: ``curve_decoded >= 1``,
``face_evidence = undecided`` and no unresolved E5 face (the census does not
measure an A/B face's extent, so these are candidates, not hits).  The flag
columns ``curves_present``, ``decoded_curves_present`` and
``zero_bounded_faces`` spell out the two sides as ``yes``/``no``.

Population (``population``): ``pass`` when the pinned accepted fitness run
``fitness/reports/20261212T020324Z-9a461f.json`` passes the part at L2,
otherwise dyn-810's ``documented_negative`` label (``open``,
``reference-plane-only``, ``non-catpart-stub``).

Run::

    PYTHONPATH=src python scripts/triage/build_dyn840_wireframe_only_detector.py \\
        --measure --corpus-root DIR [--jobs 4]      # needs the Dev corpus; writes CSV + tables
    python scripts/triage/build_dyn840_wireframe_only_detector.py           # re-derive from the CSV
    python scripts/triage/build_dyn840_wireframe_only_detector.py --check   # compare, write nothing

``--measure`` opens only manifest rows with ``split = dev`` and
``kind = part`` and sha-verifies each file; no held-out file is opened
(ADR-0005).  The default and ``--check`` modes read committed files only.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-15-dyn-840-wireframe-only-detector.md"
CSV = DATA / "dyn-840-wireframe-only-detector.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
REPORT = ROOT / "fitness/reports/20261212T020324Z-9a461f.json"
NEGATIVE_MAP = DATA / "dyn-810-p50-negative-map.csv"
PREVIEWS = DATA / "dyn-837-empty-mesh-previews.csv"
BEGIN = "<!-- dyn-840:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-840:result-table:end -->"

FAMILIES = (0x32, 0x33, 0x36, 0x37, 0x38)
CURVES = ("curve_records", *(f"curve_{f:x}" for f in FAMILIES), "curve_decoded")
FACES = (
    "e5_records", "faces", "faces_bounded", "faces_unbounded", "faces_mixed",
    "faces_unresolved", "ab_face_frames", "ab_loop_frames", "fbb_longest_run",
    "face_gp_subrecords",
)
MEASURED = (*CURVES, *FACES)
FLAGS = ("curves_present", "decoded_curves_present", "zero_bounded_faces")
HITS = ("hit_e5_ab_fbb", "hit_literal", "hit_decoded", "candidate_if_ab_unbounded")
FIELDS = ("sha256", "path", "population", "l2_face_gp_route", "dyn837_preview_shows", *MEASURED, "face_evidence", *FLAGS, *HITS)
#: The pinned run's warning classes of the two face-GP mesh routes.
FACE_GP_ROUTES = ("seebody-compact-face-gp-meshed", "bagrep-face-gp-meshed")

POPULATIONS = ("pass", "open", "reference-plane-only", "non-catpart-stub")
EXPECTED = {"pass": 1280, "open": 53, "reference-plane-only": 44, "non-catpart-stub": 4}
EVIDENCE = ("bounded", "undecided", "unbounded-only", "none")
ZERO_BOUNDED = frozenset({"none", "unbounded-only"})

#: The five parts #818 names as wireframe or curve samples.
NAMED = {
    "258b2f1b47a8": "piston_wireframe",
    "8b4ff4016014": "rod_wireframe",
    "94c525cd7c08": "CAAAxisSystemBRep",
    "05fe6c233d50": "CAAV5V6ExtCombinedCurve",
    "d6aa6e71a25e": "curva_ejemplo",
}


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def dev_parts() -> list[dict[str, str]]:
    """Manifest rows with ``split = dev`` and ``kind = part``, by sha256."""
    rows = [r for r in _read(MANIFEST) if r["split"] == "dev" and r["kind"] == "part"]
    return sorted(rows, key=lambda r: r["sha256"])


def _report() -> list[dict]:
    return [f for f in json.loads(REPORT.read_text(encoding="utf-8"))["files"] if f["split"] == "dev"]


def face_gp_routes() -> dict[str, str]:
    """sha256 -> the face-GP route warning the pinned run records for the part (or "")."""
    out = {}
    for f in _report():
        classes = {w["class"] for w in ((f["l2"] or {}).get("warnings") or [])}
        out[f["sha256"]] = next((c for c in FACE_GP_ROUTES if c in classes), "")
    return out


def populations() -> dict[str, str]:
    """sha256 -> population, from the pinned fitness run and dyn-810."""
    l2 = {f["sha256"]: (f["l2"] or {}).get("status", "no-l2") for f in _report()}
    label = {r["sha256"]: r["documented_negative"] for r in _read(NEGATIVE_MAP)}
    out = {}
    for row in dev_parts():
        status = l2.get(row["sha256"], "not-in-report")
        out[row["sha256"]] = "pass" if status == "pass" else label.get(row["sha256"], f"unmapped:{status}")
    return out


# ---- measurement (needs the corpus) --------------------------------------


def _decodes(record, data) -> bool:
    from catpart.brep import curves
    from catpart.geometry.errors import ExportError

    try:
        if record.family == curves.FAMILY_LINE:
            if record.length != 2:
                return False
            curves.decode_line(record, data)
        elif record.family == curves.FAMILY_MIDRING:
            curves.decode_midring(record)
        elif record.family == curves.FAMILY_CIRCLE:
            curves.decode_circle(record)
        elif record.family == curves.FAMILY_CONIC:
            curves.decode_conic(record)
        else:
            return False
    except (ExportError, IndexError, ValueError):
        return False
    return True


def measure_part(data) -> dict[str, int]:
    """The curve and face counters of one part buffer."""
    for extra in (ROOT / "src", ROOT / "scripts/triage"):
        if str(extra) not in sys.path:
            sys.path.insert(0, str(extra))
    import probe_reference_plane_only as probe
    from catpart.brep import curves
    from catpart.geometry import face_gp

    records = curves.iter_curve_records(data, 0, len(data))
    fam = Counter(r.family for r in records)
    faces = probe.measure(data)
    out = {
        "curve_records": len(records),
        **{f"curve_{f:x}": fam[f] for f in FAMILIES},
        "curve_decoded": sum(_decodes(r, data) for r in records),
        **{k: int(faces[k]) for k in FACES if k in faces},
        "face_gp_subrecords": len(face_gp._subrecord_positions(data, 0, len(data))),
    }
    return out


def _measure_one(args: tuple[str, str, str]) -> dict[str, str]:
    sha, local_path, root = args
    path = Path(root) / local_path
    data = path.read_bytes() if path.is_file() else b""
    if hashlib.sha256(data).hexdigest() != sha:
        raise SystemExit(f"dyn-840: {sha[:12]} missing or sha mismatch under {root}")
    return {"sha256": sha, **{k: str(v) for k, v in measure_part(data).items()}}


def measure(corpus_root: Path, jobs: int) -> list[dict[str, str]]:
    """Measure every Dev part (sha-verified); one row per part."""
    parts = dev_parts()
    work = [(r["sha256"], r["local_path"], str(corpus_root)) for r in parts]
    if jobs > 1:
        from multiprocessing import Pool

        with Pool(jobs) as pool:
            measured = pool.map(_measure_one, work, chunksize=4)
    else:
        measured = [_measure_one(w) for w in work]
    paths = {r["sha256"]: r["path"] for r in parts}
    return [{"sha256": m["sha256"], "path": paths[m["sha256"]], **m} for m in measured]


# ---- derivation (committed files only) ------------------------------------


def face_evidence(row: dict[str, str]) -> str:
    """``bounded`` | ``undecided`` | ``unbounded-only`` | ``none`` (module docstring)."""
    n = {k: int(row[k]) for k in FACES}
    if n["faces_bounded"] or n["faces_mixed"] or n["face_gp_subrecords"] or n["fbb_longest_run"] >= 3:
        return "bounded"
    if n["faces_unresolved"] or n["ab_face_frames"] or n["ab_loop_frames"]:
        return "undecided"
    if n["faces"] and n["faces_unbounded"] == n["faces"]:
        return "unbounded-only"
    return "none"


def _without_face_gp(row: dict[str, str]) -> str:
    return face_evidence(row | {"face_gp_subrecords": "0"})


def derive(row: dict[str, str], population: str, route: str = "", preview: str = "") -> dict[str, str]:
    """One output row: the measured counters plus population, evidence and hits."""
    evidence = face_evidence(row)
    curves_any = int(row["curve_records"]) >= 1
    out = {"sha256": row["sha256"], "path": row["path"], "population": population,
           "l2_face_gp_route": route, "dyn837_preview_shows": preview}
    out |= {k: row[k] for k in MEASURED}
    out["face_evidence"] = evidence
    decoded = int(row["curve_decoded"]) >= 1
    out["curves_present"] = "yes" if curves_any else "no"
    out["decoded_curves_present"] = "yes" if decoded else "no"
    out["zero_bounded_faces"] = "yes" if evidence in ZERO_BOUNDED else "no"
    out["hit_e5_ab_fbb"] = "yes" if curves_any and _without_face_gp(row) in ZERO_BOUNDED else "no"
    out["hit_literal"] = "yes" if curves_any and evidence in ZERO_BOUNDED else "no"
    out["hit_decoded"] = "yes" if decoded and evidence in ZERO_BOUNDED else "no"
    out["candidate_if_ab_unbounded"] = (
        "yes" if decoded and evidence == "undecided" and row["faces_unresolved"] == "0" else "no"
    )
    return out


def build(measured: list[dict[str, str]] | None = None) -> list[dict[str, str]]:
    """Rows for every Dev part, from ``measured`` or the committed CSV's counters."""
    source = measured if measured is not None else _read(CSV)
    pops = populations()
    routes = face_gp_routes()
    previews = {r["sha256"]: r["preview_shows"] for r in _read(PREVIEWS)}
    rows = sorted(
        (
            derive(r, pops.get(r["sha256"], "not-in-report"), routes.get(r["sha256"], ""),
                   previews.get(r["sha256"], ""))
            for r in source
        ),
        key=lambda r: r["sha256"],
    )
    check_frame(rows)
    return rows


def check_frame(rows: list[dict[str, str]]) -> None:
    """The invariants the note's prose relies on; any drift stops the build."""
    errors = []
    dev = {r["sha256"] for r in dev_parts()}
    if {r["sha256"] for r in rows} != dev or len(rows) != len(dev):
        errors.append(f"{len(rows)} rows, not the manifest's {len(dev)} Dev parts")
    pops = Counter(r["population"] for r in rows)
    if dict(pops) != EXPECTED:
        errors.append(f"populations {dict(pops)}, expected {EXPECTED}")
    if not {s[:12] for s in dev} >= set(NAMED):
        errors.append("a part #818 names is not a Dev part")
    if errors:
        raise SystemExit("dyn-840: frame check failed: " + "; ".join(errors))


# ---- rendering -----------------------------------------------------------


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


def hits_table(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    out = []
    for pop in (*POPULATIONS, "total"):
        mine = [r for r in rows if pop == "total" or r["population"] == pop]
        out.append({
            "population": pop,
            "parts": str(len(mine)),
            **{k: str(sum(r[k] == "yes" for r in mine)) for k in (*FLAGS, *HITS)},
        })
    return out


def evidence_table(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    by = Counter((r["population"], r["face_evidence"]) for r in rows)
    return [
        {"population": pop, **{ev: str(by[(pop, ev)]) for ev in EVIDENCE}}
        for pop in POPULATIONS
    ]


def preview_table(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """dyn-837's manual preview verdict (the 72 empty-mesh parts) by population."""
    covered = [r for r in rows if r["dyn837_preview_shows"]]
    by = Counter((r["dyn837_preview_shows"], r["population"]) for r in covered)
    shows = sorted({r["dyn837_preview_shows"] for r in covered})
    pops = [p for p in POPULATIONS if any(r["population"] == p for r in covered)]
    return [{"dyn-837 preview": v, **{p: str(by[(v, p)]) for p in pops}} for v in shows]


def _families(row: dict[str, str]) -> str:
    parts = [f"{f:x}:{row[f'curve_{f:x}']}" for f in FAMILIES if row[f"curve_{f:x}"] != "0"]
    return " ".join(parts) or "-"


def _faces(row: dict[str, str]) -> str:
    keys = ("faces_bounded", "faces_unbounded", "faces_mixed", "faces_unresolved",
            "ab_face_frames", "ab_loop_frames", "face_gp_subrecords")
    parts = [f"{k}={row[k]}" for k in keys if row[k] != "0"]
    if int(row["fbb_longest_run"]) >= 3:
        parts.append(f"fbb_longest_run={row['fbb_longest_run']}")
    return " ".join(parts) or "-"


def _row_line(row: dict[str, str]) -> dict[str, str]:
    return {
        "sha12": row["sha256"][:12],
        "name": Path(row["path"]).stem,
        "population": row["population"],
        "curve records (family:count)": _families(row),
        "decoded": row["curve_decoded"],
        "face carriers": _faces(row),
        "face_evidence": row["face_evidence"],
        "dyn-837 preview": row["dyn837_preview_shows"] or "-",
        "literal / decoded / if A/B unbounded": (
            f"{row['hit_literal']} / {row['hit_decoded']} / {row['candidate_if_ab_unbounded']}"
        ),
    }


def listed_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """The five named parts, then every other row any reading hits outside the passes."""
    named = [r for r in rows if r["sha256"][:12] in NAMED]
    other = [
        r for r in rows
        if r["sha256"][:12] not in NAMED and r["population"] == "open"
        and ("yes" in (r[k] for k in HITS) or r["dyn837_preview_shows"] == "wireframe")
    ]
    return [_row_line(r) for r in named + other]


def pass_hits_without_face_gp(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    return [
        {"sha12": r["sha256"][:12], "name": Path(r["path"]).stem,
         "curve_records": r["curve_records"], "face_gp_subrecords": r["face_gp_subrecords"],
         "l2_face_gp_route": r["l2_face_gp_route"] or "-"}
        for r in rows if r["population"] == "pass" and r["hit_e5_ab_fbb"] == "yes"
    ]


def render_table(rows: list[dict[str, str]]) -> str:
    pass_hits = [r for r in rows if r["population"] == "pass" and r["hit_literal"] == "yes"]
    pass_text = (
        "Passes hit by `hit_literal`: none." if not pass_hits
        else _table([_row_line(r) for r in pass_hits])
    )
    gp = pass_hits_without_face_gp(rows)
    return "\n\n".join((
        _table(hits_table(rows)),
        _table(evidence_table(rows)),
        pass_text,
        _table(gp) if gp else "Passes hit by `hit_e5_ab_fbb`: none.",
        _table(preview_table(rows)),
        _table(listed_rows(rows)),
    ))


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument("--measure", action="store_true", help="re-measure the Dev parts (needs --corpus-root)")
    parser.add_argument("--corpus-root", type=Path, help="directory holding the manifest's local_path")
    parser.add_argument("--jobs", type=int, default=1, help="worker processes for --measure")
    args = parser.parse_args(argv)
    if args.measure and args.corpus_root is None:
        parser.error("--measure needs --corpus-root")
    if args.measure and args.check:
        parser.error("--measure writes; it does not combine with --check")
    rows = build(measure(args.corpus_root, args.jobs) if args.measure else None)
    want = {CSV: render_csv(rows), NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-840: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-840: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-840: wrote {CSV.relative_to(ROOT)} and the note's tables, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
