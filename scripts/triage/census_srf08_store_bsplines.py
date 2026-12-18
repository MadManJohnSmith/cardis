#!/usr/bin/env python3
"""dyn-853 (N-301, #827): SRF-08 NURBS surface census on the shipped decoders.

SRF-08 (NURBS/BSpline Surface) was closed as a documented negative on "zero
knot/weight payload signatures" in the CGMGeom region (BR5-06d).  The store
surface decoders now in ``catpart.geometry.surface`` read two families of
B-spline surface heads:

* ``a5 03 34`` marker frames through ``parse_surface_head`` (two-lane,
  patch and compact heads);
* E5 class ``0x00e7`` records through ``parse_e5_surface`` (the compact
  head's u32 pole law).

This census asks whether Dev CATParts carry surface heads those shipped
decoders accept, whose pole net and rational weights pass the plausibility
gates, and whose ``assess`` battery reports ``evaluable``.  It reads every
Dev CATPart in the manifest (``split = dev``, ``kind = part``); held-out
rows are dropped before any path is built (ADR-0005).

Per family and grammar the builder records frames, decoded heads, plausible
nets and evaluable batteries, and per Dev part it records the same counts
for reconstruction and validation.  It writes three CSVs under the output
directory:

* ``br7-srf08-claims.csv`` -- the claim rows and ADR-0009 labels;
* ``br7-srf08-files.csv`` -- one row per Dev part in the manifest;
* ``br7-srf08-kinds.csv`` -- per surface family/grammar stage totals.

``--check`` reads the committed CSVs only and rebuilds the kinds, claims and
note tables without corpus access.  ``--selftest`` pins the pure helpers and
both shipped parser/assess paths on synthetic heads.

Usage::

    PYTHONPATH=src .venv/bin/python scripts/triage/census_srf08_store_bsplines.py \\
        --manifest manifests/corpus-manifest.csv \\
        --corpus-root /home/alan/dev/catpart-corpus \\
        --out docs/evidence/data/br7-srf08-claims.csv
    python3 scripts/triage/census_srf08_store_bsplines.py --check
    python3 scripts/triage/census_srf08_store_bsplines.py --selftest
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import csv
import hashlib
import io
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS_FILES = ROOT / "docs/evidence/data/brep-census-files.csv"
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-17-dyn-853-n301-srf08-nurbs-surface.md"

CLAIMS_CSV = "br7-srf08-claims.csv"
FILES_CSV = "br7-srf08-files.csv"
KINDS_CSV = "br7-srf08-kinds.csv"

BEGIN = (
    "<!-- dyn-853:result-table:begin "
    "(written by the builder from the CSV; do not edit) -->"
)
END = "<!-- dyn-853:result-table:end -->"

GROUPS = (
    ("a5-03-34", "two-lane", "a5_two_lane"),
    ("a5-03-34", "patch", "a5_patch"),
    ("a5-03-34", "compact", "a5_compact"),
    ("a5-03-34", "unparsed", "a5_unparsed"),
    ("e5-0xe7", "e5-compact", "e5"),
)
STAGES = ("frames", "decoded", "plausible", "evaluable")
FILE_COLUMNS = (
    "sha256",
    "l2_status",
    "status",
    *tuple(f"{prefix}_{stage}" for _family, _grammar, prefix in GROUPS for stage in STAGES),
)
KIND_COLUMNS = (
    "family",
    "grammar",
    "files",
    "frames",
    "decoded",
    "plausible",
    "evaluable",
    "refused_parse",
    "refused_net",
    "refused_battery",
)
CLAIM_COLUMNS = (
    "claim",
    "statement",
    "scope",
    "observations",
    "passes",
    "rate",
    "label",
    "note",
)

CONFIRMED_BAR = 0.98
CONFIRMED_MIN_OBS = 30
HELD_OUT_NOTE = "held-out parts not measured (ADR-0005)"


# --- pure helpers (exercised by --selftest) ---------------------------------


def fmt_rate(passes: int, observations: int) -> str:
    return f"{passes / observations:.6f}" if observations else ""


def label_for(passes: int, observations: int) -> str:
    """ADR-0009 label of a law: confirmed at >= 0.98 on >= 30 observations."""
    if observations == 0:
        return "unknown"
    if passes == 0:
        return "negative"
    if observations >= CONFIRMED_MIN_OBS and passes / observations >= CONFIRMED_BAR:
        return "confirmed"
    return "candidate"


def presence_label(passes: int) -> str:
    """Presence rows state a fact about the population, positive or negative."""
    return "confirmed" if passes else "negative"


def grammar_for_subtype(subtype: int) -> str:
    return {
        0: "a5_two_lane",
        2: "a5_compact",
        4: "a5_patch",
    }.get(subtype, "a5_unparsed")


def render_csv(rows: list[dict[str, str]], columns) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(columns), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({column: row.get(column, "") for column in columns})
    return buf.getvalue()


def render_markdown(rows: list[dict[str, str]], columns) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(cell(row[column]) for column in columns) + " |" for row in rows]
    return "\n".join(lines)


def render_note_table(kind_rows: list[dict[str, str]], claims: list[dict[str, str]]) -> str:
    return "\n\n".join(
        (
            "### Surface families and grammars\n"
            + render_markdown(kind_rows, KIND_COLUMNS),
            "### Claims\n" + render_markdown(claims, ("claim", "observations", "passes", "rate", "label")),
        )
    )


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def aggregate(results) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Build the file rows and the per-family/grammar rows from worker results."""
    file_rows: list[dict[str, str]] = []
    for sha, l2_status, status, counts in sorted(results, key=lambda item: item[0]):
        row = {column: 0 for column in FILE_COLUMNS}
        row.update({"sha256": sha, "l2_status": l2_status, "status": status})
        if counts:
            for _family, _grammar, prefix in GROUPS:
                for stage in STAGES:
                    row[f"{prefix}_{stage}"] = int(counts[(prefix, stage)])
        file_rows.append({column: str(row[column]) for column in FILE_COLUMNS})

    kind_rows: list[dict[str, str]] = []
    for family, grammar, prefix in GROUPS:
        sums = {
            stage: sum(int(row[f"{prefix}_{stage}"]) for row in file_rows) for stage in STAGES
        }
        files = sum(1 for row in file_rows if int(row[f"{prefix}_frames"]) > 0)
        kind_rows.append(
            {
                "family": family,
                "grammar": grammar,
                "files": str(files),
                "frames": str(sums["frames"]),
                "decoded": str(sums["decoded"]),
                "plausible": str(sums["plausible"]),
                "evaluable": str(sums["evaluable"]),
                "refused_parse": str(sums["frames"] - sums["decoded"]),
                "refused_net": str(sums["decoded"] - sums["plausible"]),
                "refused_battery": str(sums["plausible"] - sums["evaluable"]),
            }
        )
    return file_rows, kind_rows


def _sum_stage(rows: list[dict[str, str]], prefixes, stage: str) -> int:
    return sum(int(row[f"{prefix}_{stage}"]) for row in rows for prefix in prefixes)


def make_claims(file_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    claims: list[dict[str, str]] = []

    def add(claim, statement, scope, observations, passes, note, label=None):
        claims.append(
            {
                "claim": claim,
                "statement": statement,
                "scope": scope,
                "observations": str(observations),
                "passes": str(passes),
                "rate": fmt_rate(passes, observations),
                "label": label or label_for(passes, observations),
                "note": note,
            }
        )

    read_rows = [row for row in file_rows if row["status"] == "ok"]
    l2_rows = [row for row in read_rows if row["l2_status"] == "pass"]
    total = len(file_rows)
    read = len(read_rows)
    missing = sum(1 for row in file_rows if row["status"] == "missing")
    mismatch = sum(1 for row in file_rows if row["status"] == "sha-mismatch")
    add(
        "BR7_files_read",
        "Dev CATParts read with a matching manifest sha256",
        "dev parts",
        total,
        read,
        f"missing locally: {missing}; sha mismatch: {mismatch}; {HELD_OUT_NOTE}",
        label="fact",
    )

    a5_prefixes = ("a5_two_lane", "a5_patch", "a5_compact", "a5_unparsed")
    a5_decoded_prefixes = ("a5_two_lane", "a5_patch", "a5_compact")
    a5_frames = _sum_stage(read_rows, a5_prefixes, "frames")
    a5_decoded = _sum_stage(read_rows, a5_decoded_prefixes, "decoded")
    a5_plausible = _sum_stage(read_rows, a5_decoded_prefixes, "plausible")
    a5_evaluable = _sum_stage(read_rows, a5_decoded_prefixes, "evaluable")
    add(
        "BR7_a5_head_decode",
        "a5 03 34 candidate frames that parse_surface_head accepts",
        "a5 03 34 frames",
        a5_frames,
        a5_decoded,
        "two-lane, patch and compact heads; unparsed frames are the refused_parse count in files CSV",
    )
    add(
        "BR7_a5_net_plausible",
        "decoded a5 heads whose pole net and rational weights pass the plausibility gates",
        "a5 03 34 decoded heads",
        a5_decoded,
        a5_plausible,
        "surface.plausible_net and surface.plausible_weights, unchanged",
    )
    add(
        "BR7_a5_assess_evaluable",
        "a5 heads with a plausible net whose assess() battery reports evaluable",
        "a5 03 34 plausible heads",
        a5_plausible,
        a5_evaluable,
        "surface.assess().evaluable, unchanged",
    )

    e5_frames = _sum_stage(read_rows, ("e5",), "frames")
    e5_decoded = _sum_stage(read_rows, ("e5",), "decoded")
    e5_plausible = _sum_stage(read_rows, ("e5",), "plausible")
    e5_evaluable = _sum_stage(read_rows, ("e5",), "evaluable")
    add(
        "BR7_e5_head_decode",
        "E5 0x00e7 records that parse_e5_surface accepts",
        "E5 0x00e7 records",
        e5_frames,
        e5_decoded,
        "admitted e5 0d runs via surface.e5_surface_frames",
    )
    add(
        "BR7_e5_net_plausible",
        "decoded E5 heads whose pole net and rational weights pass the plausibility gates",
        "E5 0x00e7 decoded heads",
        e5_decoded,
        e5_plausible,
        "surface.plausible_net and surface.plausible_weights, unchanged",
    )
    add(
        "BR7_e5_assess_evaluable",
        "E5 heads with a plausible net whose assess() battery reports evaluable",
        "E5 0x00e7 plausible heads",
        e5_plausible,
        e5_evaluable,
        "surface.assess().evaluable, unchanged",
    )

    def add_presence(
        claim,
        statement,
        rows,
        passes,
        note,
        scope="dev parts read",
    ):
        add(claim, statement, scope, len(rows), passes, note, label=presence_label(passes))

    def count_any(rows, prefixes) -> int:
        return sum(
            1
            for row in rows
            if any(int(row[f"{prefix}_evaluable"]) > 0 for prefix in prefixes)
        )

    a5_dev = count_any(read_rows, a5_decoded_prefixes)
    a5_l2 = count_any(l2_rows, a5_decoded_prefixes)
    e5_dev = count_any(read_rows, ("e5",))
    e5_l2 = count_any(l2_rows, ("e5",))
    any_dev = count_any(read_rows, (*a5_decoded_prefixes, "e5"))
    any_l2 = count_any(l2_rows, (*a5_decoded_prefixes, "e5"))

    add_presence(
        "BR7_srf08_a5_evaluable_dev",
        "Dev parts with >= 1 a5 03 34 surface head that parse_surface_head accepts, "
        "has a plausible net and assess() calls evaluable",
        read_rows,
        a5_dev,
        f"presence fraction; {HELD_OUT_NOTE}",
    )
    add_presence(
        "BR7_srf08_a5_evaluable_l2pass_dev",
        "Dev L2-pass parts with >= 1 a5 03 34 surface head that parse_surface_head accepts, "
        "has a plausible net and assess() calls evaluable",
        l2_rows,
        a5_l2,
        f"presence fraction; the 56 held-out L2-pass parts of the 1,089 are not measured (ADR-0005)",
        scope="dev L2-pass parts (brep-census-files.csv)",
    )
    add_presence(
        "BR7_srf08_e5_evaluable_dev",
        "Dev parts with >= 1 E5 0x00e7 surface head that parse_e5_surface accepts, "
        "has a plausible net and assess() calls evaluable",
        read_rows,
        e5_dev,
        f"presence fraction; {HELD_OUT_NOTE}",
    )
    add_presence(
        "BR7_srf08_e5_evaluable_l2pass_dev",
        "Dev L2-pass parts with >= 1 E5 0x00e7 surface head that parse_e5_surface accepts, "
        "has a plausible net and assess() calls evaluable",
        l2_rows,
        e5_l2,
        "presence fraction; the 56 held-out L2-pass parts of the 1,089 are not measured (ADR-0005)",
        scope="dev L2-pass parts (brep-census-files.csv)",
    )
    add_presence(
        "BR7_srf08_any_evaluable_dev",
        "Dev parts with >= 1 surface head in either shipped family (a5 03 34 or E5 0x00e7) "
        "that its parser accepts, whose net is plausible and assess() calls evaluable",
        read_rows,
        any_dev,
        f"presence fraction; {HELD_OUT_NOTE}",
    )
    add_presence(
        "BR7_srf08_any_evaluable_l2pass_dev",
        "Dev L2-pass parts with >= 1 surface head in either shipped family (a5 03 34 or E5 0x00e7) "
        "that its parser accepts, whose net is plausible and assess() calls evaluable",
        l2_rows,
        any_l2,
        "presence fraction; the 56 held-out L2-pass parts of the 1,089 are not measured (ADR-0005)",
        scope="dev L2-pass parts (brep-census-files.csv)",
    )
    return claims


# --- corpus scan -------------------------------------------------------------


def _surface_module():
    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    from catpart.geometry import surface

    return surface


def dev_items(manifest_path: Path, corpus_root: Path):
    """Dev CATPart manifest rows and their L2 status, held-out rows dropped."""
    l2_by_sha: dict[str, str] = {}
    with CENSUS_FILES.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["split"] == "dev":
                l2_by_sha[row["sha256"]] = row["l2_status"]
    items = []
    with manifest_path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["split"] != "dev" or row["kind"] != "part":
                continue
            sha = row["sha256"]
            items.append(
                (
                    sha,
                    l2_by_sha.get(sha, ""),
                    corpus_root / row["local_path"],
                )
            )
    return items


def _evaluable(surface, head, poles, weights) -> bool:
    if not surface.plausible_net(poles) or not surface.plausible_weights(weights):
        return False
    try:
        return surface.assess(head, poles, weights).evaluable
    except (ArithmeticError, ValueError, IndexError):
        return False


def scan_data(data: bytes) -> dict[tuple[str, str], int]:
    """Stage counts for every accepted (or unparsed) surface frame in ``data``."""
    surface = _surface_module()
    counts: collections.Counter[tuple[str, str]] = collections.Counter()
    candidates = surface.candidate_frames(data)
    for _start, payload, end in candidates:
        head = surface.parse_surface_head(data, payload, end)
        if head is None:
            counts[("a5_unparsed", "frames")] += 1
            continue
        prefix = grammar_for_subtype(head.subtype)
        counts[(prefix, "frames")] += 1
        counts[(prefix, "decoded")] += 1
        poles, weights = surface.pole_data(data, head)
        if not surface.plausible_net(poles) or not surface.plausible_weights(weights):
            continue
        counts[(prefix, "plausible")] += 1
        if _evaluable(surface, head, poles, weights):
            counts[(prefix, "evaluable")] += 1
    for payload, end in surface.e5_surface_frames(data):
        prefix = "e5"
        counts[(prefix, "frames")] += 1
        head = surface.parse_e5_surface(data, payload, end)
        if head is None:
            continue
        counts[(prefix, "decoded")] += 1
        poles, weights = surface.e5_pole_data(data, head)
        if not surface.plausible_net(poles) or not surface.plausible_weights(weights):
            continue
        counts[(prefix, "plausible")] += 1
        if _evaluable(surface, head, poles, weights):
            counts[(prefix, "evaluable")] += 1
    return counts


def _scan_work(item):
    sha, l2_status, local = item
    if not local.is_file():
        return sha, l2_status, "missing", None
    data = local.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        return sha, l2_status, "sha-mismatch", None
    return sha, l2_status, "ok", scan_data(data)


def _scan_all(items, jobs: int):
    if jobs <= 1:
        return [_scan_work(item) for item in items]
    with concurrent.futures.ProcessPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(_scan_work, items, chunksize=4))


# --- CSV / note I/O ----------------------------------------------------------


def write_csv(path: Path, columns, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_csv(rows, columns), encoding="utf-8")


def read_csv(path: Path, columns) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != list(columns):
            raise SystemExit(
                f"{path.name}: header {reader.fieldnames!r} != {list(columns)!r}"
            )
        return list(reader)


def check(claims_path: Path) -> int:
    out_dir = claims_path.resolve().parent
    files_path = out_dir / FILES_CSV
    kinds_path = out_dir / KINDS_CSV
    problems: list[str] = []
    try:
        files = read_csv(files_path, FILE_COLUMNS)
        kinds = read_csv(kinds_path, KIND_COLUMNS)
        claims = read_csv(claims_path, CLAIM_COLUMNS)
    except (OSError, SystemExit) as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1

    def expect(label, got, want):
        if got != want:
            problems.append(f"{label}: {got!r} != {want!r}")

    shas = [row["sha256"] for row in files]
    expect("files: sha256 unique and sorted", shas, sorted(set(shas)))
    for row in files:
        if row["status"] not in ("ok", "missing", "sha-mismatch"):
            problems.append(f"files {row['sha256'][:12]}: unknown status {row['status']}")
        if row["l2_status"] not in ("pass", "fail", ""):
            problems.append(f"files {row['sha256'][:12]}: unknown l2 status {row['l2_status']}")
        for _family, _grammar, prefix in GROUPS:
            values = [int(row[f"{prefix}_{stage}"]) for stage in STAGES]
            if any(a < b for a, b in zip(values, values[1:])):
                problems.append(
                    f"files {row['sha256'][:12]} {prefix}: stages not monotone {values}"
                )
        if row["status"] != "ok":
            if any(int(row[column]) for column in FILE_COLUMNS if column not in ("sha256", "l2_status", "status")):
                problems.append(f"files {row['sha256'][:12]}: unread row carries counts")
    _rebuilt_files, rebuilt_kinds = aggregate(
        (
            row["sha256"],
            row["l2_status"],
            row["status"],
            {
                (prefix, stage): int(row[f"{prefix}_{stage}"])
                for _family, _grammar, prefix in GROUPS
                for stage in STAGES
            },
        )
        for row in files
    )
    expect("kinds rows", [dict(row) for row in kinds], rebuilt_kinds)
    rebuilt_claims = make_claims(files)
    expect("claim ids", [row["claim"] for row in claims], [row["claim"] for row in rebuilt_claims])
    for got, want in zip(claims, rebuilt_claims, strict=False):
        for column in CLAIM_COLUMNS:
            expect(f"claim {want['claim']} {column}", got[column], want[column])
    for path, rows, columns in (
        (files_path, files, FILE_COLUMNS),
        (kinds_path, kinds, KIND_COLUMNS),
        (claims_path, claims, CLAIM_COLUMNS),
    ):
        if path.read_text(encoding="utf-8") != render_csv(rows, columns):
            problems.append(f"{path.name} is not in canonical form")
    try:
        note_path = NOTE if out_dir == DATA.resolve() else out_dir / NOTE.name
        note = note_path.read_text(encoding="utf-8")
        if splice(note, render_note_table(rebuilt_kinds, rebuilt_claims)) != note:
            problems.append("note Result tables are out of date")
    except (OSError, SystemExit) as error:
        problems.append(str(error))
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print(
        f"ok: {len(files)} files, {len(kinds)} kind rows, {len(claims)} claims, "
        f"{sum(1 for row in files if row['status'] == 'ok')} read"
    )
    return 0


# --- --selftest ---------------------------------------------------------------


def _compact_lane(degree: int = 1, knots=(0.0, 1.0)) -> bytes:
    return (
        bytes(((degree << 2) | 1, (len(knots) << 2) | 1, 0x0C))
        + struct.pack(f"<{len(knots)}d", *knots)
    )


def _compact_payload() -> bytes:
    poles = (
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (1.0, 1.0, 0.0),
    )
    return (
        _compact_lane()
        + _compact_lane()
        + b"\x01"
        + b"".join(struct.pack("<3d", *pole) for pole in poles)
    )


def _e5_payload() -> bytes:
    def lane(degree: int = 1) -> bytes:
        return struct.pack("<5I", degree, 0, 0, 2, 0) + struct.pack("<2d", 0.0, 1.0) + struct.pack("<2I", 2, 2)

    coords = (
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (1.0, 1.0, 0.0),
    )
    return b"\x80" + lane() + lane() + b"\x00\x00" + b"".join(struct.pack("<3d", *point) for point in coords)


def selftest() -> int:
    problems: list[str] = []
    payload = _compact_payload()
    surface = _surface_module()
    head = surface.parse_surface_head(payload, 0, len(payload))
    if head is None:
        problems.append("compact head parse refused")
    else:
        if head.subtype != surface.SUBTYPE_COMPACT:
            problems.append(f"compact subtype {head.subtype}")
        poles, weights = surface.pole_data(payload, head)
        if not _evaluable(surface, head, poles, weights):
            problems.append("compact head assess refused")
        if grammar_for_subtype(head.subtype) != "a5_compact":
            problems.append("compact grammar map")
    if surface.parse_surface_head(payload[:-8], 0, len(payload) - 8) is not None:
        problems.append("short compact payload accepted")
    e5 = _e5_payload()
    e5_head = surface.parse_e5_surface(e5, 0, len(e5))
    if e5_head is None:
        problems.append("e5 head parse refused")
    else:
        poles, weights = surface.e5_pole_data(e5, e5_head)
        if not _evaluable(surface, e5_head, poles, weights):
            problems.append("e5 head assess refused")
    if surface.parse_e5_surface(e5[:-8], 0, len(e5) - 8) is not None:
        problems.append("short e5 payload accepted")
    if (
        label_for(0, 0) != "unknown"
        or label_for(0, 10) != "negative"
        or label_for(29, 29) != "candidate"
        or label_for(98, 100) != "confirmed"
        or presence_label(0) != "negative"
        or presence_label(3) != "confirmed"
        or fmt_rate(1, 2) != "0.500000"
        or fmt_rate(0, 0) != ""
    ):
        problems.append("labels/rates")
    toy = [
        {
            "sha256": "a" * 64,
            "l2_status": "pass",
            "status": "ok",
            "a5_two_lane_frames": "2",
            "a5_two_lane_decoded": "2",
            "a5_two_lane_plausible": "1",
            "a5_two_lane_evaluable": "1",
            "a5_patch_frames": "1",
            "a5_patch_decoded": "1",
            "a5_patch_plausible": "1",
            "a5_patch_evaluable": "0",
            "a5_compact_frames": "0",
            "a5_compact_decoded": "0",
            "a5_compact_plausible": "0",
            "a5_compact_evaluable": "0",
            "a5_unparsed_frames": "1",
            "a5_unparsed_decoded": "0",
            "a5_unparsed_plausible": "0",
            "a5_unparsed_evaluable": "0",
            "e5_frames": "1",
            "e5_decoded": "1",
            "e5_plausible": "1",
            "e5_evaluable": "1",
        }
    ]
    file_rows, kind_rows = aggregate(
        [
            (
                "a" * 64,
                "pass",
                "ok",
                {
                    (prefix, stage): int(toy[0][f"{prefix}_{stage}"])
                    for _family, _grammar, prefix in GROUPS
                    for stage in STAGES
                },
            )
        ]
    )
    claims = {row["claim"]: row for row in make_claims(file_rows)}
    if int(claims["BR7_srf08_a5_evaluable_dev"]["passes"]) != 1:
        problems.append("toy a5 presence")
    if int(claims["BR7_srf08_any_evaluable_l2pass_dev"]["observations"]) != 1:
        problems.append("toy l2pass denominator")
    if int(next(row for row in kind_rows if row["grammar"] == "unparsed")["refused_parse"]) != 1:
        problems.append("toy unparsed refused_parse")
    if render_csv(toy, FILE_COLUMNS) != render_csv(file_rows, FILE_COLUMNS):
        problems.append("render_csv canonical")
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    if problems:
        return 1
    print("selftest ok")
    return 0


# --- main ---------------------------------------------------------------------


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out", type=Path, default=DATA / CLAIMS_CSV)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.check:
        return check(args.out)
    if args.corpus_root is None:
        parser.error("--corpus-root is required to build the family")
    items = dev_items(args.manifest, args.corpus_root)
    file_rows, kind_rows = aggregate(_scan_all(items, args.jobs))
    claims = make_claims(file_rows)
    out_dir = args.out.resolve().parent
    write_csv(out_dir / FILES_CSV, FILE_COLUMNS, file_rows)
    write_csv(out_dir / KINDS_CSV, KIND_COLUMNS, kind_rows)
    write_csv(args.out, CLAIM_COLUMNS, claims)
    note_path = NOTE if out_dir == DATA.resolve() else out_dir / NOTE.name
    if note_path.is_file():
        note_path.write_text(
            splice(note_path.read_text(encoding="utf-8"), render_note_table(kind_rows, claims)),
            encoding="utf-8",
        )
    print(
        f"wrote {len(file_rows)} files, {len(kind_rows)} kind rows, "
        f"{len(claims)} claims to {args.out}"
    )
    return check(args.out)


if __name__ == "__main__":
    sys.exit(main())
