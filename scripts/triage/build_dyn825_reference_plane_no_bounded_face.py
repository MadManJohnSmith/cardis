#!/usr/bin/env python3
"""Build the dyn-825 CSV and the Result tables of its note (issue #807, N-201).

For each of the 44 Dev parts with ``verdict=reference-plane-only`` in
``docs/evidence/data/reference-plane-only-parts.csv`` (39 dyn-129
``reference-plane-only`` rows + 5 ``store-ausente`` store rows), records the
census evidence that the part has no bounded face: the face counters
``faces_bounded``, ``faces_mixed`` and ``faces_unresolved`` (all three must be
0), the unbounded-face count, and the two independent face-carrier checks of
the probe (no A/B ``0x5f``/``0x62`` frame, no face-bound run of 3 or more).

Each row gets an ``outcome``:

* ``documented-negative`` -- at least one face, every face unbounded, all
  three counters 0 and both carrier checks clean;
* ``unresolved, not a documented negative`` -- ``faces_unresolved > 0``
  (manual follow-up);
* ``bounded face found: reopen`` -- ``faces_bounded`` or ``faces_mixed``
  is not 0, or a carrier check fires.

and the reopen criterion of ADR-0008 for its part list.

Inputs, all committed CSVs (no corpus is read by ``build()``):

* ``docs/evidence/data/reference-plane-only-parts.csv`` -- the census (the
  probe ``scripts/triage/probe_reference_plane_only.py``, 2026-11-29);
* ``docs/evidence/data/dyn-129-census.csv`` -- today's frame (L2 status,
  disposition, ``detector_does_not_discriminate``);
* ``docs/evidence/data/dyn-810-p50-negative-map.csv`` -- cross-check: the
  rows it labels ``documented_negative=reference-plane-only`` (owner #807)
  must be exactly these 44;
* ``docs/evidence/data/dyn-822-render-check.csv`` -- cross-check for the 39
  ``empty-mesh`` rows: float-triple runs longer than 50 points and the manual
  "shape visible" verdict (#931); no row may show a shape.

Outputs:

* docs/evidence/data/dyn-825-reference-plane-no-bounded-face.csv
* the tables between the markers under Result in
  docs/evidence/2026-12-15-dyn-825-reference-plane-no-bounded-face.md

``--remeasure --corpus-root DIR`` re-runs the probe's ``measure()`` with
today's code on the 44 Dev files (sha-verified) and prints any counter that
moved; it writes nothing and is not part of ``--check``.  Dev only: every
row is filtered to ``split=dev``; no held-out file is opened (ADR-0005).

Run::

    python scripts/triage/build_dyn825_reference_plane_no_bounded_face.py          # write both
    python scripts/triage/build_dyn825_reference_plane_no_bounded_face.py --check  # compare, write nothing
    PYTHONPATH=src python scripts/triage/build_dyn825_reference_plane_no_bounded_face.py \\
        --remeasure --corpus-root DIR
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-15-dyn-825-reference-plane-no-bounded-face.md"
CSV = DATA / "dyn-825-reference-plane-no-bounded-face.csv"
BEGIN = "<!-- dyn-825:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-825:result-table:end -->"

REFERENCE_PLANES = DATA / "reference-plane-only-parts.csv"
CENSUS = DATA / "dyn-129-census.csv"
NEGATIVE_MAP = DATA / "dyn-810-p50-negative-map.csv"
RENDER_CHECK = DATA / "dyn-822-render-check.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"

#: The two part lists of #807, keyed by today's dyn-129 disposition.
PART_LISTS = {
    "reference-plane-only": "L2/reference-plane-only",
    "store-ausente": "L2/reference-plane-only(store-row)",
}
EXPECTED = {"L2/reference-plane-only": 39, "L2/reference-plane-only(store-row)": 5}

NEGATIVE = "documented-negative"
UNRESOLVED = "unresolved, not a documented negative"
REOPENED = "bounded face found: reopen"
OUTCOMES = (NEGATIVE, UNRESOLVED, REOPENED)

COUNTERS = (
    "faces", "faces_bounded", "faces_unbounded", "faces_mixed", "faces_unresolved",
    "ab_face_frames", "ab_loop_frames", "fbb_longest_run",
)

_COMMON = (
    "new committed byte evidence of a bounded face in the part: "
    "probe_reference_plane_only.measure() at a later main gives faces_bounded>0, "
    "faces_mixed>0, an A/B 0x5f/0x62 frame or a face-bound run >=3; or a face carrier "
    "the probe does not walk is decoded with finite extent (an E5 face reached through "
    "a class-1 link #819, a parsed 0xf1 face #820); or an accepted fitness row passes "
    "the part at L2. Not a reopen: a move of the 1e6 infinity sentinel without its own "
    "ticket, or meshing the planes (that invents extent)"
)
REOPEN = {
    "L2/reference-plane-only": _COMMON,
    "L2/reference-plane-only(store-row)": (
        _COMMON + "; for this store row also: a located store (or a nested "
        "CATSeeBodyCont/CATXDocLinkCont stream the store probes do not bound, #808/#809) "
        "that carries a bounded face"
    ),
}

FIELDS = (
    "sha256", "path", "part_list", "dyn129_disposition", "l2_status_today", "l2_class_today",
    *COUNTERS, "dyn810_documented_negative", "dyn810_owner_issue",
    "dyn822_runs_gt50", "dyn822_shape_visible", "outcome",
    "detector_does_not_discriminate", "reopen_criterion",
)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def the_44() -> list[dict[str, str]]:
    """Census rows with ``split=dev`` and ``verdict=reference-plane-only``, by sha256."""
    rows = [r for r in _read(REFERENCE_PLANES) if r["split"] == "dev" and r["verdict"] == "reference-plane-only"]
    return sorted(rows, key=lambda r: r["sha256"])


def outcome(row: dict[str, str]) -> str:
    """The row's outcome from its census counters (see the module docstring)."""
    n = {k: int(row[k]) for k in COUNTERS}
    if n["faces_bounded"] or n["faces_mixed"] or n["ab_face_frames"] or n["ab_loop_frames"] \
            or n["fbb_longest_run"] >= 3:
        return REOPENED
    if n["faces_unresolved"] or not n["faces"] or n["faces_unbounded"] != n["faces"]:
        return UNRESOLVED
    return NEGATIVE


def build() -> list[dict[str, str]]:
    """One row per reference-plane-only Dev part, sorted by sha256."""
    census = {r["sha256"]: r for r in _read(CENSUS) if r["split"] == "dev"}
    negmap = {r["sha256"]: r for r in _read(NEGATIVE_MAP)}
    render = {r["sha256"]: r for r in _read(RENDER_CHECK)}
    rows = []
    for part in the_44():
        sha = part["sha256"]
        today = census.get(sha)
        if today is None:
            raise SystemExit(f"dyn-825: {sha[:12]} is not in the dyn-129 census")
        mapped = negmap.get(sha, {})
        row = {
            "sha256": sha,
            "path": part["path"],
            "part_list": PART_LISTS.get(today["disposition"], f"unexpected:{today['disposition']}"),
            "dyn129_disposition": today["disposition"],
            "l2_status_today": today["l2_status"],
            "l2_class_today": today["failed_check"] or today["error_class"],
            **{k: part[k] for k in COUNTERS},
            "dyn810_documented_negative": mapped.get("documented_negative", ""),
            "dyn810_owner_issue": mapped.get("owner_issue", ""),
            "dyn822_runs_gt50": render.get(sha, {}).get("runs_gt50", ""),
            "dyn822_shape_visible": render.get(sha, {}).get("shape_visible", ""),
            "outcome": outcome(part),
            "detector_does_not_discriminate": today["detector_does_not_discriminate"],
        }
        row["reopen_criterion"] = REOPEN.get(row["part_list"], "")
        rows.append(row)
    check_frame(rows, negmap)
    return rows


def check_frame(rows: list[dict[str, str]], negmap: dict[str, dict[str, str]]) -> None:
    """The invariants the note's prose relies on; any drift stops the build."""
    errors = []
    lists = Counter(r["part_list"] for r in rows)
    if dict(lists) != EXPECTED:
        errors.append(f"part lists {dict(lists)}, #807 says {EXPECTED}")
    if any(r["l2_status_today"] != "fail" for r in rows):
        errors.append("a reference-plane-only part does not fail L2 in the dyn-129 frame")
    dev = {r["sha256"] for r in _read(MANIFEST) if r["split"] == "dev"}
    if any(r["sha256"] not in dev for r in rows):
        errors.append("a row is not a Dev part of the manifest")
    mapped = {s for s, r in negmap.items() if r["documented_negative"] == "reference-plane-only"}
    if mapped != {r["sha256"] for r in rows}:
        errors.append(f"dyn-810 labels {len(mapped)} rows reference-plane-only, not these {len(rows)}")
    if any(r["dyn810_owner_issue"] != "#807" for r in rows):
        errors.append("a row's dyn-810 owner is not #807")
    for r in rows:
        empty_mesh = r["l2_class_today"] == "empty-mesh"
        if empty_mesh != (r["dyn822_shape_visible"] != ""):
            errors.append(f"{r['sha256'][:12]}: dyn-822 covers the empty-mesh rows only")
        if r["dyn822_shape_visible"] not in ("", "no"):
            errors.append(f"{r['sha256'][:12]}: dyn-822 shows a shape")
    if errors:
        raise SystemExit("dyn-825: frame check failed: " + "; ".join(errors))


def summary_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Per part list: parts, counter sums, outcomes."""
    out = []
    for name in (*EXPECTED, "total"):
        mine = [r for r in rows if name == "total" or r["part_list"] == name]
        sums = {k: sum(int(r[k]) for r in mine) for k in COUNTERS}
        outs = Counter(r["outcome"] for r in mine)
        out.append({
            "part list": name,
            "parts": str(len(mine)),
            "faces": str(sums["faces"]),
            "unbounded": str(sums["faces_unbounded"]),
            "bounded": str(sums["faces_bounded"]),
            "mixed": str(sums["faces_mixed"]),
            "unresolved": str(sums["faces_unresolved"]),
            "A/B 0x5f+0x62 frames": str(sums["ab_face_frames"] + sums["ab_loop_frames"]),
            "max FBB run": str(max((int(r["fbb_longest_run"]) for r in mine), default=0)),
            "dyn-822: covered / runs > 50 / shape": (
                f"{sum(r['dyn822_shape_visible'] != '' for r in mine)} / "
                f"{sum(int(r['dyn822_runs_gt50'] or 0) > 0 for r in mine)} / "
                f"{sum(r['dyn822_shape_visible'] == 'yes' for r in mine)}"
            ),
            **{o: str(outs[o]) for o in OUTCOMES},
        })
    return out


def faces_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Parts by face count (every face unbounded)."""
    by = Counter((int(r["faces"]), r["part_list"]) for r in rows)
    return [
        {"faces per part": str(f), "part list": name, "parts": str(n)}
        for (f, name), n in sorted(by.items())
    ]


def flagged_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Rows whose outcome is not a documented negative (manual follow-up)."""
    return [
        {"sha12": r["sha256"][:12], "part list": r["part_list"], "outcome": r["outcome"],
         "faces_unresolved": r["faces_unresolved"]}
        for r in rows if r["outcome"] != NEGATIVE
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
    flagged = flagged_rows(rows)
    flagged_text = (
        _table(flagged) if flagged
        else f"Rows flagged `{UNRESOLVED}` or `{REOPENED}`: none."
    )
    reopen = [{"part list": k, "reopen criterion (CSV column `reopen_criterion`)": v} for k, v in REOPEN.items()]
    return "\n\n".join((_table(summary_rows(rows)), _table(faces_rows(rows)), flagged_text, _table(reopen)))


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def remeasure(corpus_root: Path) -> int:
    """Re-run the probe's measure() on the 44 Dev files; print moves, write nothing."""
    sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(ROOT / "scripts/triage"))
    import probe_reference_plane_only as probe

    local = {r["sha256"]: r["local_path"] for r in _read(MANIFEST) if r["split"] == "dev"}
    moved, missing = [], []
    rows = the_44()
    for row in rows:
        path = corpus_root / local[row["sha256"]]
        data = path.read_bytes() if path.is_file() else b""
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            missing.append(row["sha256"][:12])
            continue
        now = probe.measure(data)
        for key in (*COUNTERS, "verdict"):
            if str(now[key]) != row[key]:
                moved.append((row["sha256"][:12], key, row[key], now[key]))
    print(f"dyn-825 remeasure: {len(rows)} parts, {len(rows) - len(missing)} sha-verified, "
          f"missing or mismatched {len(missing)} {missing}")
    for sha12, key, before, after in moved:
        print(f"  moved {sha12} {key}: {before} -> {after}")
    print(f"dyn-825 remeasure: {len(moved)} counter(s) moved")
    return 1 if moved or missing else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument("--remeasure", action="store_true", help="re-probe the 44 (needs --corpus-root)")
    parser.add_argument("--corpus-root", type=Path, help="directory holding the manifest's local_path")
    args = parser.parse_args(argv)
    if args.remeasure:
        if args.corpus_root is None:
            parser.error("--remeasure needs --corpus-root")
        return remeasure(args.corpus_root)
    rows = build()
    want = {CSV: render_csv(rows), NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-825: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-825: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-825: wrote {CSV.relative_to(ROOT)} and the note's tables, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
