#!/usr/bin/env python3
"""dyn-398: independent recount of dyn-282's recount of dyn-142.

Every figure is re-derived from primary committed inputs only: the pinned
report ``fitness/reports/20261212T020324Z-9a461f.json`` (per-file dev
entries), ``manifests/corpus-manifest.csv`` (dev rows) and
``docs/evidence/data/header-scan.csv`` (dev rows). The dyn-142 CSV/note
and the HEAD sources are the claims under test, never count inputs; the
report's split aggregates are only compared against the per-file counts.
dyn-282's checks CSV is never used while deriving values; when it is
available (local file or ``origin/t3/dyn-282-dyn142-recount``) it is
compared against at the end, field by field, as a publication check.

The regeneration path differs from dyn-282's: the >=32-byte errors are
rebuilt with manual dword arithmetic from the dyn-142 CSV fields (not by
calling ``check_invariants``), the magic failure is a direct comparison
against ``V5_CFV2``, and the source-citation checks parse
``invariants.py``/``header.py`` with ``ast`` instead of searching lines.
The 11-byte stub is regenerated with HEAD ``parse_header`` catching the
base ``ValueError``. No corpus payload is read and only ``dev`` entries
are inspected; no held-out v2 file is touched.

Usage:
    python3 scripts/triage/recount_dyn398_dyn282_independent.py --build
    python3 scripts/triage/recount_dyn398_dyn282_independent.py --check
    python3 scripts/triage/recount_dyn398_dyn282_independent.py --out PATH
"""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import io
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.header import parse_header  # noqa: E402

REPORT = ROOT / "fitness/reports/20261212T020324Z-9a461f.json"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
HEADER_SCAN = ROOT / "docs/evidence/data/header-scan.csv"
DYN142_CSV = ROOT / "docs/evidence/data/dyn-142-l1-fails.csv"
DYN142_MD = ROOT / "docs/evidence/2026-12-12-dyn-142-l1-fails.md"
TRIAGE_MD = ROOT / "docs/evidence/2026-11-07-container-triage.md"
INVARIANTS_PY = ROOT / "src/catpart/fitness/invariants.py"
HEADER_PY = ROOT / "src/catpart/header.py"
RUNNER_PY = ROOT / "src/catpart/fitness/runner.py"
LOCAL_PUBLISHED = ROOT / "docs/evidence/data/dyn-282-dyn142-recount-checks.csv"
PUBLISHED_REF = "origin/t3/dyn-282-dyn142-recount"
PUBLISHED_CSV = "docs/evidence/data/dyn-282-dyn142-recount-checks.csv"
# N-103 (#802): the pre-N-103 CSV stays byte-identical; this recount writes and
# checks dyn-806's superseding copy (build_dyn806_n103_supersedes_dyn142_recounts.py).
from build_dyn806_n103_supersedes_dyn142_recounts import as_published, supersede, superseding_csv  # noqa: E402

OUT = superseding_csv(ROOT / "docs/evidence/data/dyn-398-dyn282-recount-checks.csv")

COLUMNS = ("check_id", "category", "subject", "description", "expected", "observed", "result")
STUB = b"placeholder"
V5_MAGIC = "V5_CFV2"


def esc(value: object) -> str:
    return str(value).replace("\n", "\\n").replace("\r", "\\r")


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def note_table(text: str) -> dict[str, dict[str, str]]:
    pattern = re.compile(
        r"^\| \d+ \| ([0-9a-f]{12}) \| `([^`]*)` \| ([a-z-]+) \| `([^`]*)`[^|]*\| (\d+) \|$"
    )
    parsed: dict[str, dict[str, str]] = {}
    for line in text.splitlines():
        match = pattern.match(line)
        if match:
            prefix, path, classification, magic, size = match.groups()
            parsed[prefix] = {
                "path": path,
                "classification": classification,
                "magic": magic,
                "size": size,
            }
    return parsed


def invariants_span_and_names() -> tuple[int, int, list[str]]:
    tree = ast.parse(INVARIANTS_PY.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "INVARIANTS":
            value = node.value
        elif isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "INVARIANTS" for t in node.targets
        ):
            value = node.value
        else:
            continue
        names: list[str] = []
        for element in value.elts:
            first = element.elts[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                names.append(first.value)
        return node.lineno, node.end_lineno or node.lineno, names
    return 0, 0, []


def header_guard_line() -> int:
    tree = ast.parse(HEADER_PY.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and "len(head) < HEADER_SIZE" in ast.unparse(node.test):
            return node.lineno
    return 0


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
    note_text = DYN142_MD.read_text(encoding="utf-8")
    checks = Checks()

    tally: dict[str, int] = {}
    for entry in dev_entries:
        tally[entry["classification"]] = tally.get(entry["classification"], 0) + 1
    non_clean = {
        entry["sha256"]: entry
        for entry in dev_entries
        if entry["classification"] != "clean"
    }
    clean = tally.get("clean", 0)
    checks.add("report_frame", "dev", "per-file dev entries", 1751, len(dev_entries))
    checks.add("report_frame", "dev", "per-file dev clean", 1745, clean)
    checks.add("report_frame", "dev", "per-file dev non-clean", 6, len(non_clean))
    checks.add("report_frame", "dev", "per-file dev crash", 1, tally.get("crash", 0))
    checks.add(
        "report_frame",
        "dev",
        "per-file dev missing-invariant",
        5,
        tally.get("missing-invariant", 0),
    )
    checks.add(
        "report_frame",
        "dev",
        "per-file dev schema-invalid",
        0,
        tally.get("schema-invalid", 0),
    )
    checks.add(
        "report_frame", "dev", "L1 dev rate 5dp (note text)", "0.99657", f"{clean / len(dev_entries):.5f}"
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
    checks.add(
        "report_frame", "dev", "note names the report run_id", True, report["run_id"] in note_text
    )

    magic_no = {row["sha256"] for row in manifest_dev if row["magic_ok"] == "no"}
    checks.add("manifest_frame", "dev", "manifest dev rows", len(dev_entries), len(manifest_dev))
    checks.add(
        "manifest_frame",
        "dev",
        "manifest dev sha set == report dev sha set",
        True,
        {row["sha256"] for row in manifest_dev} == {entry["sha256"] for entry in dev_entries},
    )
    checks.add("manifest_frame", "dev", "manifest dev magic_ok=no", 6, len(magic_no))
    checks.add(
        "manifest_frame",
        "dev",
        "manifest dev magic_ok=yes",
        clean,
        sum(1 for row in manifest_dev if row["magic_ok"] == "yes"),
    )
    checks.add(
        "manifest_frame",
        "dev",
        "report dev non-clean set == manifest dev magic_ok=no set",
        True,
        set(non_clean) == magic_no,
    )
    checks.add(
        "manifest_frame",
        "dev",
        "dyn-142 CSV sha set == manifest dev magic_ok=no set",
        True,
        {row["sha256"] for row in dyn142} == magic_no,
    )

    scan_shas = {row["sha256"] for row in scan_dev}
    checks.add("header_scan", "dev", "header-scan dev rows == report dev clean", clean, len(scan_dev))
    checks.add(
        "header_scan",
        "dev",
        "manifest dev minus header-scan dev == report dev non-clean set",
        True,
        {row["sha256"] for row in manifest_dev} - scan_shas == set(non_clean),
    )
    checks.add(
        "header_scan",
        "dev",
        "header-scan dev rows with dword8_be < size_bytes",
        len(scan_dev),
        sum(1 for row in scan_dev if int(row["dword8_be"]) < int(row["size_bytes"])),
    )
    checks.add(
        "header_scan",
        "dev",
        "header-scan dev min(size - dword8) >= 3138 (triage note min)",
        True,
        min(int(row["size_bytes"]) - int(row["dword8_be"]) for row in scan_dev) >= 3138,
    )
    checks.add(
        "header_scan",
        "dev",
        "header-scan dev rows that are dyn-142 rows",
        0,
        len(scan_shas & {row["sha256"] for row in dyn142}),
    )

    manifest_by_sha = {row["sha256"]: row for row in manifest_dev}
    table = note_table(note_text)
    checks.add("note_table", "dyn-142", "note table rows parsed", 6, len(table))
    for row in sorted(dyn142, key=lambda item: item["sha256"]):
        sha = row["sha256"]
        tag = sha[:12]
        entry = non_clean.get(sha, {})
        manifest_row = manifest_by_sha.get(sha, {})
        size = int(manifest_row.get("size_bytes", "-1"))
        checks.add("per_row_join", tag, "report classification == CSV", row["classification"], entry.get("classification"))
        checks.add("per_row_join", tag, "report error == CSV", row["error"], entry.get("error"))
        checks.add("per_row_join", tag, "report path == CSV", row["path"], entry.get("path"))
        checks.add("per_row_join", tag, "manifest size == CSV", row["size_bytes"], manifest_row.get("size_bytes"))
        checks.add("per_row_join", tag, "manifest magic_ok", "no", manifest_row.get("magic_ok"))
        checks.add("per_row_join", tag, "CSV magic is not V5_CFV2", True, row["magic"] != V5_MAGIC)
        checks.add(
            "per_row_size_law",
            tag,
            "class from size (>=32 B invariant, <32 B guard)",
            "missing-invariant" if size >= 32 else "crash",
            row["classification"],
        )
        if size >= 32:
            dword = int(row["header_dword"])
            manual_error = (
                f"header-dword-below-file-size: header_dword {dword} is not below file_size {size}"
                if dword >= size
                else "no-error"
            )
            checks.add(
                "per_row_regen",
                tag,
                "manual dword>=size error from CSV fields == report error",
                entry.get("error"),
                manual_error,
            )
            checks.add(
                "per_row_regen",
                tag,
                "magic-v5-cfv2 also fails on the rebuilt fields",
                True,
                row["magic"] != V5_MAGIC,
            )
            tail = dword.to_bytes(4, "big").decode("latin-1")
            prefix = row["magic"] + tail
            checks.add(
                "per_row_regen",
                tag,
                f"dword8 bytes continue the text; 12-byte prefix {prefix!r}",
                True,
                all(character.isprintable() or character in "\t\n\r" for character in tail),
            )
        else:
            checks.add("per_row_regen", tag, "sha256(b'placeholder') == row sha", sha, hashlib.sha256(STUB).hexdigest())
            checks.add("per_row_regen", tag, "len(b'placeholder') == manifest size", size, len(STUB))
            checks.add("per_row_regen", tag, "first 8 stub bytes == CSV magic", row["magic"], STUB[:8].decode())
            try:
                parse_header(STUB)
                regenerated = "no exception"
            except ValueError as exc:
                regenerated = f"ValueError: {exc}"
            checks.add(
                "per_row_regen",
                tag,
                "parse_header(stub) message == report error",
                entry.get("error"),
                regenerated,
            )
            checks.add(
                "per_row_regen",
                tag,
                "HEAD runner class for the guard exception",
                "crash",
                "not-catia-container"
                if "except NotACatiaContainerError" in RUNNER_PY.read_text(encoding="utf-8")
                else "crash",
                "SUPERSEDED (dyn-169, 162a43a)",
            )
        note_row = table.get(tag, {})
        checks.add("note_table", tag, "note classification == recount", entry.get("classification"), note_row.get("classification"))
        checks.add("note_table", tag, "note size == manifest size", size, note_row.get("size"))
        checks.add("note_table", tag, "note magic == CSV magic", esc(row["magic"]), note_row.get("magic"))
        head, _, tail_path = note_row.get("path", "").partition("...")
        report_path = entry.get("path", "")
        checks.add(
            "note_table",
            tag,
            "report path matches note path (with '...' elision)",
            True,
            bool(note_row) and report_path.startswith(head) and report_path.endswith(tail_path),
        )

    start, end, names = invariants_span_and_names()
    checks.add(
        "source",
        "invariants.py",
        "header-dword check precedes magic check (defect candidate)",
        True,
        names.index("header-dword-below-file-size") < names.index("magic-v5-cfv2"),
    )
    checks.add(
        "source",
        "invariants.py",
        f"dyn-142 citation line 139 inside INVARIANTS tuple span {start}-{end}",
        True,
        start <= 139 <= end,
    )
    guard_line = header_guard_line()
    checks.add(
        "source",
        "header.py",
        "parse_header length-guard line == dyn-142 citation",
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
    ref = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", PUBLISHED_REF],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if ref.returncode == 0:
        blob = subprocess.run(
            ["git", "show", f"{PUBLISHED_REF}:{PUBLISHED_CSV}"],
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
        print(f"{PUBLISHED_REF} and {LOCAL_PUBLISHED.name} unavailable: publication comparison skipped")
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
        print("published dyn-282 CSV differs from this recount:")
        for check_id, field, mine, theirs in differences[:10]:
            print(f"  {check_id} {field}: {mine!r} != {theirs!r}")
        return False
    print(f"published dyn-282 CSV reproduced field by field ({len(rows)} rows; description excluded for regenerated rows)")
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
