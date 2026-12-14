#!/usr/bin/env python3
"""Build the dyn-816 summary CSV and the Result tables of its note (N-631, #911).

build() reads only the two committed CSVs written by
scripts/triage/probe_n631_circle_orientation.py (the Dev corpus run):

* docs/evidence/data/dyn-816-circle-orientation-parts.csv   (one row per Dev part)
* docs/evidence/data/dyn-816-circle-orientation-circles.csv (one row per circle
  owned by a decoded plane, the reference set)

and reduces them to one summary row per measured quantity.  Per family
(``3337`` / ``3333``) and law variant:

* ``owned``     -- circles owned by a decoded plane (the reference set);
* ``covered``   -- owned circles to which the variant gives an axis;
* ``success``   -- covered circles whose axis is within 1e-3 rad of the
  reference normal (``SUCCESS_RAD`` of the probe);
* ``loose``     -- the same within 1e-2 rad;
* ``perpendicular`` -- covered circles whose axis is within 1e-3 rad of
  perpendicular to the normal (the axis lies in the circle's plane);
* ``share``     -- success / owned;
* ``precision`` -- success / covered;
* ``share_wo_largest`` / ``precision_wo_largest`` -- the same two without
  the part that owns the most circles of the family (``largest_part``),
  so one large part cannot carry the result.

Outputs:

* docs/evidence/data/dyn-816-circle-orientation-summary.csv
* the tables between the markers under Result in
  docs/evidence/2026-12-14-dyn-816-n631-circle-orientation.md

Run::

    python scripts/triage/build_dyn816_circle_orientation.py          # write both
    python scripts/triage/build_dyn816_circle_orientation.py --check  # recompute, compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-14-dyn-816-n631-circle-orientation.md"
PARTS = DATA / "dyn-816-circle-orientation-parts.csv"
CIRCLES = DATA / "dyn-816-circle-orientation-circles.csv"
SUMMARY = DATA / "dyn-816-circle-orientation-summary.csv"
BEGIN = "<!-- dyn-816:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-816:result-table:end -->"

VARIANTS = ("cyl_nearest", "coax_nearest", "cyl_consensus", "cyl_line", "coax_coplanar")
FAMILIES = ("3337", "3333")
SUCCESS_RAD = 1e-3
LOOSE_RAD = 1e-2
COLUMNS = ("section", "family", "variant", "quantity", "value")


def _read(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(path.open(encoding="utf-8")))


def _ratio(num: int, den: int) -> str:
    return f"{num / den:.4f}" if den else ""


def build() -> list[dict[str, str]]:
    parts = _read(PARTS)
    circles = _read(CIRCLES)
    rows: list[dict[str, str]] = []

    def add(section: str, family: str, variant: str, quantity: str, value) -> None:
        rows.append(
            {
                "section": section,
                "family": family,
                "variant": variant,
                "quantity": quantity,
                "value": str(value),
            }
        )

    add("population", "", "", "dev_parts", len(parts))
    add("population", "", "", "parts_ok", sum(1 for p in parts if p["status"] == "ok"))
    add("population", "", "", "parts_with_decoded_plane",
        sum(1 for p in parts if int(p["decoded_planes"]) > 0))
    add("population", "", "", "decoded_planes", sum(int(p["decoded_planes"]) for p in parts))
    add("population", "", "", "parts_with_owned_circle",
        sum(1 for p in parts if int(p["owned"]) > 0))
    add("population", "", "", "owner_conflicts", sum(int(p["owner_conflict"]) for p in parts))
    for family in FAMILIES:
        add("population", family, "", "indexed_circles",
            sum(int(p[f"circles_{family}"]) for p in parts))

    for family in FAMILIES:
        fam = [c for c in circles if c["family"] == family]
        owned = len(fam)
        add("reference", family, "", "owned", owned)
        add("reference", family, "", "parts", len({c["sha12"] for c in fam}))
        add("reference", family, "", "oracle_cyl", sum(int(c["oracle_cyl"]) for c in fam))
        add("reference", family, "", "oracle_any",
            sum(1 for c in fam if c["oracle_cyl"] == "1" or c["oracle_cone"] == "1"))
        per_part: dict[str, int] = {}
        for c in fam:
            per_part[c["sha12"]] = per_part.get(c["sha12"], 0) + 1
        largest = min(per_part, key=lambda k: (-per_part[k], k)) if per_part else ""
        add("reference", family, "", "largest_part", largest)
        add("reference", family, "", "largest_part_owned", per_part.get(largest, 0))
        rest = [c for c in fam if c["sha12"] != largest]
        for variant in VARIANTS:
            angles = [float(c[f"angle_{variant}"]) for c in fam if c[f"angle_{variant}"] != ""]
            success = sum(1 for a in angles if a <= SUCCESS_RAD)
            add("law", family, variant, "owned", owned)
            add("law", family, variant, "covered", len(angles))
            add("law", family, variant, "success", success)
            add("law", family, variant, "loose", sum(1 for a in angles if a <= LOOSE_RAD))
            add("law", family, variant, "perpendicular",
                sum(1 for a in angles if a >= math.pi / 2 - SUCCESS_RAD))
            add("law", family, variant, "share", _ratio(success, owned))
            add("law", family, variant, "precision", _ratio(success, len(angles)))
            rest_angles = [
                float(c[f"angle_{variant}"]) for c in rest if c[f"angle_{variant}"] != ""
            ]
            rest_success = sum(1 for a in rest_angles if a <= SUCCESS_RAD)
            add("law", family, variant, "share_wo_largest", _ratio(rest_success, len(rest)))
            add("law", family, variant, "precision_wo_largest",
                _ratio(rest_success, len(rest_angles)))

    # Coverage over every indexed circle, and over the no-mesh (display) parts.
    nomesh = [p for p in parts if p["triangles"] == "0"]
    with_circles = [
        p for p in nomesh if int(p["circles_3337"]) + int(p["circles_3333"]) > 0
    ]
    add("display", "", "", "nomesh_parts", len(nomesh))
    add("display", "", "", "nomesh_parts_with_circles", len(with_circles))
    add("display", "", "", "nomesh_circles",
        sum(int(p["circles_3337"]) + int(p["circles_3333"]) for p in with_circles))
    for variant in VARIANTS:
        add("coverage", "", variant, "all_dev_circles",
            sum(int(p[f"covered_{variant}"]) for p in parts))
        add("display", "", variant, "nomesh_covered",
            sum(int(p[f"covered_{variant}"]) for p in with_circles))
    return rows


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _get(rows, section, family, variant, quantity) -> str:
    for row in rows:
        if (row["section"], row["family"], row["variant"], row["quantity"]) == (
            section, family, variant, quantity,
        ):
            return row["value"]
    raise KeyError((section, family, variant, quantity))


def _n(value: str) -> str:
    return f"{int(value):,}"


def _pct(value: str) -> str:
    return f"{100 * float(value):.1f}%" if value else "n/a"


def render_table(rows: list[dict[str, str]]) -> str:
    lines = []
    for family in FAMILIES:
        owned = _get(rows, "reference", family, "", "owned")
        lines.append(f"`{family[:2]} {family[2:]}` circles owned by a decoded plane: "
                     f"{_n(owned)} in {_n(_get(rows, 'reference', family, '', 'parts'))} parts.")
        lines.append("")
        lines.append(
            f"The part owning the most, `{_get(rows, 'reference', family, '', 'largest_part')}`, "
            f"owns {_n(_get(rows, 'reference', family, '', 'largest_part_owned'))}; "
            "the last two columns leave it out."
        )
        lines.append("")
        lines.append("| Variant | Covered | Success (≤ 1e-3 rad) | ≤ 1e-2 rad | Axis in the "
                     "circle's plane | Success share | Precision | Share w/o it "
                     "| Precision w/o it |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
        for variant in VARIANTS:
            lines.append(
                f"| `{variant}` | {_n(_get(rows, 'law', family, variant, 'covered'))} "
                f"| {_n(_get(rows, 'law', family, variant, 'success'))} "
                f"| {_n(_get(rows, 'law', family, variant, 'loose'))} "
                f"| {_n(_get(rows, 'law', family, variant, 'perpendicular'))} "
                f"| {_pct(_get(rows, 'law', family, variant, 'share'))} "
                f"| {_pct(_get(rows, 'law', family, variant, 'precision'))} "
                f"| {_pct(_get(rows, 'law', family, variant, 'share_wo_largest'))} "
                f"| {_pct(_get(rows, 'law', family, variant, 'precision_wo_largest'))} |"
            )
        lines.append(
            f"| ceiling: some equal-radius partner on the normal | | "
            f"{_n(_get(rows, 'reference', family, '', 'oracle_cyl'))} | | | | | | |"
        )
        lines.append(
            f"| ceiling: some partner of either kind on the normal | | "
            f"{_n(_get(rows, 'reference', family, '', 'oracle_any'))} | | | | | | |"
        )
        lines.append("")
    lines.append("| Population | Value |")
    lines.append("|---|---:|")
    for quantity, label in (
        ("dev_parts", "Dev parts probed"),
        ("parts_ok", "Parts probed without timeout or memory stop"),
        ("parts_with_decoded_plane", "Parts with a decoded plane"),
        ("decoded_planes", "Decoded planes"),
        ("parts_with_owned_circle", "Parts with an owned circle"),
        ("owner_conflicts", "Circles left out: two owning planes disagree"),
    ):
        lines.append(f"| {label} | {_n(_get(rows, 'population', '', '', quantity))} |")
    for family in FAMILIES:
        lines.append(
            f"| Indexed `{family[:2]} {family[2:]}` circles, all Dev parts | "
            f"{_n(_get(rows, 'population', family, '', 'indexed_circles'))} |"
        )
    lines.append(
        "| No-mesh parts / with an indexed circle / their circles | "
        f"{_n(_get(rows, 'display', '', '', 'nomesh_parts'))} / "
        f"{_n(_get(rows, 'display', '', '', 'nomesh_parts_with_circles'))} / "
        f"{_n(_get(rows, 'display', '', '', 'nomesh_circles'))} |"
    )
    lines.append("")
    lines.append("| Variant | Axis given, all indexed Dev circles | Axis given, no-mesh circles |")
    lines.append("|---|---:|---:|")
    for variant in VARIANTS:
        lines.append(
            f"| `{variant}` | {_n(_get(rows, 'coverage', '', variant, 'all_dev_circles'))} "
            f"| {_n(_get(rows, 'display', '', variant, 'nomesh_covered'))} |"
        )
    return "\n".join(lines) + "\n"


def splice(text: str, table: str) -> str:
    head, sep, rest = text.partition(BEGIN)
    if not sep:
        raise SystemExit(f"dyn-816: begin marker missing in {NOTE.relative_to(ROOT)}")
    _old, sep2, tail = rest.partition(END)
    if not sep2:
        raise SystemExit(f"dyn-816: end marker missing in {NOTE.relative_to(ROOT)}")
    return f"{head}{BEGIN}\n{table}{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    rows = build()
    want = {
        SUMMARY: render_csv(rows),
        NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows)),
    }
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(
                f"dyn-816: FAIL, out of date (rerun without --check): {', '.join(stale)}",
                file=sys.stderr,
            )
            return 1
        print(f"dyn-816: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-816: wrote {SUMMARY.relative_to(ROOT)} and the note's tables, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
