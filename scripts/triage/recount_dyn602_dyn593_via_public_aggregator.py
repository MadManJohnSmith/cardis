#!/usr/bin/env python3
"""dyn-602: independent recount of dyn-593's recount of dyn-578.

Every figure is re-derived from primary committed inputs only: the pinned
report ``fitness/reports/20261212T020324Z-9a461f.json`` (per-file dev
entries), ``manifests/corpus-manifest.csv`` (dev rows) and
``docs/evidence/data/header-scan.csv`` (dev rows). The dyn-142 CSV/note
and HEAD sources are claims under test, never count inputs; the report's
split aggregates and dyn-593's aggregates are only compared against
per-file counts, never used as derivation inputs.

The regeneration path differs from dyn-593's: >=32-byte errors are rebuilt
with the public ``check_invariants`` aggregator (dyn-593 walked
``INVARIANTS`` calling each callable individually), the dword-neutralised
magic failure resolves ``magic-v5-cfv2`` by name from ``dict(INVARIANTS)``
(dyn-593 imported ``_magic_v5_cfv2`` directly), the stub error is
regenerated catching ``NotACatiaContainerError`` specifically (dyn-593
caught the base ``ValueError``), source citations, the ``INVARIANTS``
tuple span and the HEAD runner class are located by scanning source lines
(dyn-593 parsed ``ast``), dyn-142 note-table rows are parsed by splitting
cells on ``|`` (dyn-593 used a single row regex), the dword text bytes are
obtained with ``struct.pack`` (dyn-593 used ``int.to_bytes``), the
header-scan margin starts from the ``min(tail_delta)`` column and only
then crosses the recomputed ``size_bytes - dword8_be`` minimum against it
(dyn-593 started from the recompute), the L1 rate is rounded to 5dp with
exact ``Fraction`` half-up arithmetic (dyn-593 used ``Decimal``
quantisation), frame counts come from a hand-rolled dict tally and set
equalities from sorted-list comparisons (dyn-593 used a ``Counter`` tally
and ``set`` comparisons), and per-row regeneration follows the manifest
dev ``magic_ok=no`` rows in file order (dyn-593 followed the dyn-142 CSV
rows into a by-sha mapping emitted in sha order). After derivation, the
script compares against dyn-593's published CSV field by field
(``category``, ``subject``, ``expected``, ``observed``, ``result``); the
comparison never feeds the derivation and is skipped without failing when
dyn-593's branch is unavailable (the CI case, until its CSV lands in the
tree). No corpus payload is read and only ``dev`` entries are inspected;
no held-out v2 file is touched.

Usage:
    python3 scripts/triage/recount_dyn602_dyn593_via_public_aggregator.py --build
    python3 scripts/triage/recount_dyn602_dyn593_via_public_aggregator.py --check
    python3 scripts/triage/recount_dyn602_dyn593_via_public_aggregator.py --out PATH
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import struct
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.fitness.invariants import INVARIANTS, check_invariants  # noqa: E402
from catpart.header import NotACatiaContainerError, parse_header  # noqa: E402

REPORT = ROOT / "fitness/reports/20261212T020324Z-9a461f.json"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
HEADER_SCAN = ROOT / "docs/evidence/data/header-scan.csv"
DYN142_CSV = ROOT / "docs/evidence/data/dyn-142-l1-fails.csv"
DYN142_MD = ROOT / "docs/evidence/2026-12-12-dyn-142-l1-fails.md"
TRIAGE_MD = ROOT / "docs/evidence/2026-11-07-container-triage.md"
INVARIANTS_PY = ROOT / "src/catpart/fitness/invariants.py"
HEADER_PY = ROOT / "src/catpart/header.py"
RUNNER_PY = ROOT / "src/catpart/fitness/runner.py"
# N-103 (#802): the pre-N-103 CSV stays byte-identical; this recount writes and
# checks dyn-806's superseding copy (build_dyn806_n103_supersedes_dyn142_recounts.py).
from build_dyn806_n103_supersedes_dyn142_recounts import as_published, supersede, superseding_csv  # noqa: E402

OUT = superseding_csv(ROOT / "docs/evidence/data/dyn-602-dyn593-recount-checks.csv")
PUBLISHED_REFS = (
    "origin/fleet/dyn-593-dyn578-recount",
    "origin/t3/dyn-593-dyn578-recount",
)
PUBLISHED_CSV = "docs/evidence/data/dyn-593-dyn578-recount-checks.csv"
LOCAL_PUBLISHED = ROOT / "docs/evidence/data/dyn-593-dyn578-recount-checks.csv"

COLUMNS = ("check_id", "category", "subject", "description", "expected", "observed", "result")
STUB = b"placeholder"


def esc(value: object) -> str:
    return str(value).replace("\n", "\\n").replace("\r", "\\r")


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def backtick_content(cell: str) -> str:
    text = cell.strip()
    if text.startswith("`"):
        closing = text.find("`", 1)
        if closing > 0:
            return text[1:closing]
    return text


def note_table_by_split(text: str) -> dict[str, dict[str, str]]:
    table: dict[str, dict[str, str]] = {}
    for line in text.splitlines():
        if not line.startswith("| "):
            continue
        cells = line.split("|")
        if len(cells) != 8:
            continue
        sha = cells[2].strip()
        if len(sha) != 12 or any(char not in "0123456789abcdef" for char in sha):
            continue
        table[sha] = {
            "path": backtick_content(cells[3]),
            "classification": cells[4].strip(),
            "magic": backtick_content(cells[5]),
            "size": cells[6].strip(),
        }
    return table


def invariants_span_by_lines(text: str) -> tuple[int, int]:
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("INVARIANTS") and "=" in line:
            for following in range(index + 1, len(lines)):
                if lines[following].strip() == ")":
                    return (index + 1, following + 1)
    return (0, 0)


def guard_line_by_lines(text: str) -> int:
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip() == "if len(head) < HEADER_SIZE:":
            return number
    return 0


def runner_first_except_by_lines(text: str) -> str:
    in_classify = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("def _classify_file"):
            in_classify = True
            continue
        if in_classify and stripped.startswith("except "):
            return stripped[len("except "):].split(" as ")[0].split(":")[0].strip()
    return ""


def rate_5dp_fraction(clean: int, total: int) -> str:
    units = int(Fraction(clean, total) * 100000 + Fraction(1, 2))
    return f"{units // 100000}.{units % 100000:05d}"


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(
        self,
        category: str,
        subject: str,
        description: str,
        expected: object,
        observed: object,
        result: str | None = None,
    ) -> None:
        exp, obs = esc(expected), esc(observed)
        if result is None:
            result = "MATCH" if exp == obs else "MISMATCH"
        self.rows.append(
            {
                "check_id": f"K{len(self.rows) + 1:03d}",
                "category": category,
                "subject": subject,
                "description": description,
                "expected": exp,
                "observed": obs,
                "result": result,
            }
        )


def build() -> list[dict[str, str]]:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    dev_entries = [entry for entry in report["files"] if entry.get("split") == "dev"]
    manifest_dev = [row for row in read_rows(MANIFEST) if row["split"] == "dev"]
    scan_dev = [row for row in read_rows(HEADER_SCAN) if row["split"] == "dev"]
    dyn142 = read_rows(DYN142_CSV)
    dyn142_by_sha = {row["sha256"]: row for row in dyn142}
    report_by_sha = {entry["sha256"]: entry for entry in dev_entries}
    manifest_by_sha = {row["sha256"]: row for row in manifest_dev}
    note_text = DYN142_MD.read_text(encoding="utf-8")
    checks = Checks()

    tally: dict[str, int] = {}
    for entry in dev_entries:
        tally[entry["classification"]] = tally.get(entry["classification"], 0) + 1
    clean = tally.get("clean", 0)
    non_clean = [entry for entry in dev_entries if entry["classification"] != "clean"]
    checks.add("report_frame", "dev", "per-file dev entries", 1751, len(dev_entries))
    checks.add("report_frame", "dev", "per-file dev clean", 1745, clean)
    checks.add("report_frame", "dev", "per-file dev non-clean", 6, len(non_clean))
    checks.add("report_frame", "dev", "per-file dev crash", 1, tally.get("crash", 0))
    checks.add("report_frame", "dev", "per-file dev missing-invariant", 5, tally.get("missing-invariant", 0))
    checks.add("report_frame", "dev", "per-file dev schema-invalid", 0, tally.get("schema-invalid", 0))
    checks.add(
        "report_frame",
        "dev",
        "L1 dev rate 5dp (Fraction half-up)",
        "0.99657",
        rate_5dp_fraction(clean, len(dev_entries)),
    )
    checks.add(
        "report_frame",
        "dev",
        "note states '<clean> clean / <total> total'",
        True,
        f"{clean} clean / {len(dev_entries)} total" in note_text,
    )
    checks.add(
        "report_frame",
        "dev",
        "report splits.dev.files == per-file count",
        report["splits"]["dev"]["files"],
        len(dev_entries),
    )
    checks.add(
        "report_frame",
        "dev",
        "report splits.dev.clean == per-file clean",
        report["splits"]["dev"]["clean"],
        clean,
    )
    checks.add("report_frame", "dev", "note names the report run_id", True, report["run_id"] in note_text)

    magic_no = {row["sha256"] for row in manifest_dev if row["magic_ok"] == "no"}
    non_clean_set = {entry["sha256"] for entry in non_clean}
    dyn142_set = {row["sha256"] for row in dyn142}
    checks.add("manifest_frame", "dev", "manifest dev rows", len(dev_entries), len(manifest_dev))
    checks.add(
        "manifest_frame",
        "dev",
        "manifest dev sorted sha list == report dev sorted sha list",
        True,
        sorted(manifest_by_sha) == sorted(entry["sha256"] for entry in dev_entries),
    )
    checks.add("manifest_frame", "dev", "manifest dev magic_ok=no", 6, len(magic_no))
    magic_yes = sum(1 for row in manifest_dev if row["magic_ok"] == "yes")
    checks.add("manifest_frame", "dev", "manifest dev magic_ok=yes", clean, magic_yes)
    checks.add(
        "manifest_frame",
        "dev",
        "report dev non-clean set == manifest dev magic_ok=no set",
        True,
        sorted(non_clean_set) == sorted(magic_no),
    )
    checks.add(
        "manifest_frame",
        "dev",
        "dyn-142 CSV sha set == manifest dev magic_ok=no set",
        True,
        sorted(dyn142_set) == sorted(magic_no),
    )

    scan_set = {row["sha256"] for row in scan_dev}
    checks.add("header_scan", "dev", "header-scan dev rows == report dev clean", clean, len(scan_dev))
    checks.add(
        "header_scan",
        "dev",
        "manifest dev minus header-scan dev == report dev non-clean set",
        True,
        sorted(set(manifest_by_sha) - scan_set) == sorted(non_clean_set),
    )
    checks.add(
        "header_scan",
        "dev",
        "header-scan dev rows with dword8_be < size_bytes",
        len(scan_dev),
        sum(1 for row in scan_dev if int(row["dword8_be"]) < int(row["size_bytes"])),
    )
    column_min = min(int(row["tail_delta"]) for row in scan_dev)
    recomputed_min = min(int(row["size_bytes"]) - int(row["dword8_be"]) for row in scan_dev)
    tail_matches = recomputed_min == column_min and all(
        int(row["tail_delta"]) == int(row["size_bytes"]) - int(row["dword8_be"]) for row in scan_dev
    )
    checks.add(
        "header_scan",
        "dev",
        "header-scan dev column min(tail_delta) == recomputed min(size_bytes-dword8_be) >= 3138 and tail_delta matches per row (triage note min)",
        True,
        column_min >= 3138 and tail_matches,
    )
    checks.add(
        "header_scan",
        "dev",
        "header-scan dev rows that are dyn-142 rows",
        0,
        len(scan_set & dyn142_set),
    )

    table = note_table_by_split(note_text)
    checks.add("note_table", "dyn-142", "note table rows parsed", 6, len(table))
    runner_first = runner_first_except_by_lines(RUNNER_PY.read_text(encoding="utf-8"))
    magic_check = dict(INVARIANTS)["magic-v5-cfv2"]

    regenerated: dict[str, dict[str, object]] = {}
    for manifest_row in manifest_dev:
        if manifest_row["magic_ok"] != "no":
            continue
        sha = manifest_row["sha256"]
        row = dyn142_by_sha.get(sha, {})
        size = int(manifest_row.get("size_bytes", "-1"))
        rebuilt = {
            "header_dword": int(row.get("header_dword") or 0),
            "file_size": size,
            "magic": row.get("magic", "").rstrip("\x00"),
            "header_dword12": 0,
            "trailer": None,
            "containers": [],
            "kind": "unknown",
        }
        entry: dict[str, object] = {}
        if size >= 32:
            dword = int(row.get("header_dword") or 0)
            tail = struct.pack(">I", dword).decode("latin-1")
            entry = {
                "first_failure": check_invariants(rebuilt),
                "magic_fails": magic_check(dict(rebuilt, header_dword=0)) is not None,
                "prefix": row.get("magic", "") + tail,
                "tail_printable": all(character.isprintable() or character in "\t\n\r" for character in tail),
            }
        else:
            try:
                parse_header(STUB)
                regenerated_stub = "no exception"
            except NotACatiaContainerError as exc:
                regenerated_stub = f"ValueError: {exc}"
            entry = {
                "stub_sha": hashlib.sha256(STUB).hexdigest(),
                "stub_len": len(STUB),
                "stub_magic": STUB[:8].decode(),
                "stub_error": regenerated_stub,
            }
        regenerated[sha] = entry

    for sha in sorted(non_clean_set):
        entry = report_by_sha[sha]
        tag = sha[:12]
        row = dyn142_by_sha.get(sha, {})
        manifest_row = manifest_by_sha.get(sha, {})
        size = int(manifest_row.get("size_bytes", "-1"))
        regen = regenerated.get(sha, {})
        checks.add("per_row_join", tag, "report classification == CSV", row.get("classification"), entry.get("classification"))
        checks.add("per_row_join", tag, "report error == CSV", row.get("error"), entry.get("error"))
        checks.add("per_row_join", tag, "report path == CSV", row.get("path"), entry.get("path"))
        checks.add("per_row_join", tag, "manifest size == CSV", row.get("size_bytes"), manifest_row.get("size_bytes"))
        checks.add("per_row_join", tag, "manifest magic_ok", "no", manifest_row.get("magic_ok"))
        checks.add("per_row_join", tag, "CSV magic is not V5_CFV2", True, row.get("magic", "").rstrip("\x00") != "V5_CFV2")
        checks.add(
            "per_row_size_law",
            tag,
            "class from size (>=32 B invariant, <32 B guard)",
            "missing-invariant" if size >= 32 else "crash",
            row.get("classification"),
        )
        if size >= 32:
            checks.add(
                "per_row_regen",
                tag,
                "check_invariants public aggregator (first failure) == reported first failure",
                entry.get("error"),
                regen.get("first_failure"),
            )
            checks.add(
                "per_row_regen",
                tag,
                "magic-v5-cfv2 resolved by name from dict(INVARIANTS) also fails once the dword is neutralised",
                True,
                regen.get("magic_fails"),
            )
            checks.add(
                "per_row_regen",
                tag,
                f"dword8 bytes (struct.pack) continue the text; 12-byte prefix {regen.get('prefix')!r}",
                True,
                regen.get("tail_printable"),
            )
        else:
            checks.add("per_row_regen", tag, "sha256(b'placeholder') == row sha", sha, regen.get("stub_sha"))
            checks.add("per_row_regen", tag, "len(b'placeholder') == manifest size", size, regen.get("stub_len"))
            checks.add("per_row_regen", tag, "first 8 stub bytes == CSV magic", row.get("magic"), regen.get("stub_magic"))
            checks.add(
                "per_row_regen",
                tag,
                "parse_header(stub) via NotACatiaContainerError handler == report error",
                entry.get("error"),
                regen.get("stub_error"),
            )
            checks.add(
                "per_row_regen",
                tag,
                "HEAD runner class for the guard exception (line-scan first except handler in _classify_file)",
                "crash",
                "not-catia-container" if runner_first == "NotACatiaContainerError" else "crash",
                "SUPERSEDED (dyn-169, 162a43a)",
            )
        note_row = table.get(tag, {})
        checks.add("note_table", tag, "note classification == recount", entry.get("classification"), note_row.get("classification"))
        checks.add("note_table", tag, "note size == manifest size", size, note_row.get("size"))
        checks.add("note_table", tag, "note magic == CSV magic", esc(row.get("magic")), note_row.get("magic"))
        head, _, tail_path = note_row.get("path", "").partition("...")
        report_path = entry.get("path", "")
        checks.add(
            "note_table",
            tag,
            "report path matches note path (with '...' elision)",
            True,
            bool(note_row) and report_path.startswith(head) and report_path.endswith(tail_path),
        )

    names = [name for name, _check in INVARIANTS]
    checks.add(
        "source",
        "invariants.py",
        "header-dword check precedes magic check (defect candidate)",
        True,
        "header-dword-below-file-size" in names
        and "magic-v5-cfv2" in names
        and names.index("header-dword-below-file-size") < names.index("magic-v5-cfv2"),
    )
    start, end = invariants_span_by_lines(INVARIANTS_PY.read_text(encoding="utf-8"))
    checks.add(
        "source",
        "invariants.py",
        f"dyn-142 citation line 139 inside INVARIANTS tuple span {start}-{end} (line scan)",
        True,
        start <= 139 <= end,
    )
    guard_line = guard_line_by_lines(HEADER_PY.read_text(encoding="utf-8"))
    checks.add(
        "source",
        "header.py",
        "parse_header length-guard line == dyn-142 citation (line scan)",
        46,
        guard_line,
        "MATCH" if guard_line == 46 else "STALE",
    )
    triage_text = TRIAGE_MD.read_text(encoding="utf-8")
    checks.add(
        "source",
        "container-triage",
        "triage note states 1818/1818 and 6 mislabeled",
        True,
        "1818/1818" in triage_text and "6 mislabeled" in triage_text,
    )
    return checks.rows


def published_rows() -> list[dict[str, str]] | None:
    for ref_name in PUBLISHED_REFS:
        ref = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", ref_name],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if ref.returncode == 0:
            blob = subprocess.run(
                ["git", "show", f"{ref_name}:{PUBLISHED_CSV}"],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            return list(csv.DictReader(io.StringIO(blob)))
    if LOCAL_PUBLISHED.is_file():
        return read_rows(LOCAL_PUBLISHED)
    return None


def compare_published(rows: list[dict[str, str]]) -> bool:
    published = published_rows()
    if published is None:
        print("dyn-593 published CSV unavailable: publication comparison skipped")
        return True
    fields = ("category", "subject", "expected", "observed", "result")
    differences = [
        (mine["check_id"], field, mine[field], theirs[field])
        for mine, theirs in zip(rows, published)
        for field in fields
        if mine[field] != theirs[field]
    ]
    if len(rows) != len(published):
        differences.append(("rows", "count", str(len(rows)), str(len(published))))
    if differences:
        print("published dyn-593 CSV differs from this recount:")
        for check_id, field, mine, theirs in differences[:10]:
            print(f"  {check_id} {field}: {mine!r} != {theirs!r}")
        return False
    print(f"published dyn-593 CSV reproduced field by field ({len(rows)} rows; description excluded)")
    return True


def write_rows(rows: list[dict[str, str]], destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def summary(rows: list[dict[str, str]]) -> str:
    tally: dict[str, int] = {}
    for row in rows:
        key = row["result"].split(" ")[0]
        tally[key] = tally.get(key, 0) + 1
    return f"{len(rows)} checks: " + ", ".join(f"{key}={tally[key]}" for key in sorted(tally))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true", help="rewrite the committed checks CSV")
    mode.add_argument("--check", action="store_true", help="compare against the committed checks CSV")
    mode.add_argument("--out", type=Path, default=None, help="write the checks CSV to this path")
    args = parser.parse_args()

    rows = supersede(build(), OUT)
    mismatch = any(row["result"].split(" ")[0] == "MISMATCH" for row in rows)
    published_ok = compare_published(as_published(rows, OUT))

    if args.build:
        write_rows(rows, OUT)
        print(f"wrote {OUT} ({summary(rows)})")
    elif args.out is not None:
        write_rows(rows, args.out)
        print(f"wrote {args.out} ({summary(rows)})")
    elif read_rows(OUT) != rows:
        print(f"{OUT} does not match the recount")
        return 1
    else:
        print(f"{OUT} reproduces byte for byte ({summary(rows)})")
    for row in rows:
        if row["result"] != "MATCH":
            print(f"  {row['check_id']} {row['subject']}: expected {row['expected']!r} observed {row['observed']!r} -> {row['result']}")
    return 1 if mismatch or not published_ok else 0


if __name__ == "__main__":
    raise SystemExit(main())
