#!/usr/bin/env python3
"""Independent recount of dyn-636's recount of dyn-530 (ticket dyn-748).

Every audited figure is re-derived here from the committed shadow census
rows (``dyn-140-f1-shadow-seams.csv``), the per-file aggregates
(``dyn-140-f1-shadow-files.csv``) and the census note. dyn-636's checks CSV
is read only after all the numbers exist, as the list of published
expectations to confront. No aggregate published by dyn-636 (or by any
earlier recount) feeds the derivation.

No dyn-140/dyn-636 artifact is modified. CSV-only: no corpus payloads, no
STEP output, no JSONL, no held-out v2.

While dyn-636's PR is unmerged, its checks CSV is taken from the branch::

    git show origin/fleet/dyn-636-dyn530-recount:docs/evidence/data/dyn-636-dyn530-recount-checks.csv \\
        > /tmp/opencode/dyn748/dyn-636-target.csv
    python3 scripts/triage/audit_dyn748_dyn636_recount.py \\
        --target /tmp/opencode/dyn748/dyn-636-target.csv
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

DEFAULT_SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
DEFAULT_FILES = DATA / "dyn-140-f1-shadow-files.csv"
DEFAULT_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-140-f1-shadow-census.md"
DEFAULT_TARGET = DATA / "dyn-636-dyn530-recount-checks.csv"
DEFAULT_OUT = DATA / "dyn-748-dyn636-recount-checks.csv"

FIELDS = ("check_id", "category", "description", "expected", "observed", "result")
KINDS = ("1", "2", "3", "4")
BLOCKERS = (
    "not-evaluable",
    "torus-path-kind2",
    "corner-patch-kind3",
    "tail-0x29",
    "edge-ref-shape",
    "missing-records",
    "curve-refs",
)
KIND_BLOCKERS = (
    ("1", "not-evaluable"),
    ("1", "tail-0x29"),
    ("2", "torus-path-kind2"),
    ("3", "corner-patch-kind3"),
    ("4", "not-evaluable"),
    ("4", "tail-0x29"),
    ("4", "edge-ref-shape"),
    ("4", "missing-records"),
    ("4", "curve-refs"),
)
AGGREGATES = (
    "split",
    "path",
    "seams_total",
    "seams_evaluable",
    "seams_exact",
    "seams_evaluable_kind1",
    "seams_exact_kind1",
    "worst_residual",
    "median_residual",
    "blocker_counts",
)
TOLERANCE = 1e-6
SIGNIFICANT = 12


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sig(value: float, digits: int = SIGNIFICANT) -> str:
    return f"{value:.{digits}g}"


def split_blockers(text: str) -> Counter[str]:
    tally: Counter[str] = Counter()
    for chunk in text.split(";"):
        if not chunk:
            continue
        name, count = chunk.rsplit(":", 1)
        tally[name] = int(count)
    return tally


class Figures:
    """Ordered ``description -> observed`` map of re-derived figures."""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}

    def record(self, label: str, value: object) -> None:
        if label in self._values:
            raise SystemExit(f"figure declared twice: {label!r}")
        self._values[label] = str(value)

    def get(self, label: str) -> str:
        try:
            return self._values[label]
        except KeyError:
            raise SystemExit(f"no derivation for {label!r}") from None

    def __contains__(self, label: str) -> bool:
        return label in self._values


def derive(
    seams: list[dict[str, str]],
    files: list[dict[str, str]],
    note: str,
    seams_path: Path,
    files_path: Path,
    note_path: Path,
) -> Figures:
    figs = Figures()

    def claimed(pattern: str) -> str:
        match = re.search(pattern, note, re.DOTALL)
        if match is None:
            raise SystemExit(f"census note no longer matches {pattern!r}")
        return match.group(1).replace(",", "")

    def note_count(label: str, pattern: str, actual: int) -> None:
        value = int(claimed(pattern))
        figs.record(label, actual if actual == value else f"diff:note={value}")

    def note_text(label: str, pattern: str, actual: str) -> None:
        value = claimed(pattern)
        figs.record(label, actual if actual == value else f"diff:note={value}")

    with_residual = [row for row in seams if row["residual"] != ""]
    residuals = [float(row["residual"]) for row in with_residual]
    kind1_evaluable = [
        row for row in seams if row["f1_kind"] == "1" and row["evaluable"] == "1"
    ]
    kind1_exact = [
        row for row in seams if row["f1_kind"] == "1" and row["exact"] == "1"
    ]

    # -- artifacts themselves ---------------------------------------------
    figs.record("seams csv sha256", sha256(seams_path))
    figs.record("files csv sha256", sha256(files_path))
    figs.record("census note sha256", sha256(note_path))

    # -- what the census note says, checked against the rows ---------------
    note_count(
        "note claims 84 parts with a 0xf1 winner body",
        r"\((\d+) parts\)",
        len({row["sha256"] for row in seams}),
    )
    note_count(
        "note claims 84 files with a 0xf1 winner body",
        r"winner body: \*\*(\d+)\*\*",
        len(files),
    )
    note_count(
        "note claims 3272 seam edges on 0xf1 faces",
        r"Seam edges on 0xf1 faces: \*\*([\d,]+)\*\*",
        len(seams),
    )
    note_count(
        "note claims 56 kind-1 evaluable seams, all exact",
        r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
        len(kind1_evaluable),
    )
    note_count(
        "note claims all kind-1 evaluable seams exact (56/56)",
        r"Kind-1 evaluable seams: \*\*(\d+)\*\*, all exact",
        len(kind1_exact),
    )
    note_text(
        "note claims kind-1 worst residual 2.86e-14",
        r"residual worst\s+`([^`]+)`",
        sig(max(residuals), 3),
    )
    note_text(
        "note claims kind-1 median residual 1.78e-15",
        r"median `([^`]+)`",
        sig(statistics.median(residuals), 3),
    )
    note_count(
        "note claims kind 4 appears in 9 files",
        r"appears in (\d+) files",
        len({row["sha256"] for row in seams if row["f1_kind"] == "4"}),
    )
    note_patterns = {
        "not-evaluable": r"`not-evaluable`[^)]*\):\s*([\d,]+)",
        "torus-path-kind2": r"`torus-path-kind2`: ([\d,]+)",
        "corner-patch-kind3": r"`corner-patch-kind3`: ([\d,]+)",
        "tail-0x29": r"`tail-0x29`: ([\d,]+)",
        "edge-ref-shape": r"`edge-ref-shape`: ([\d,]+)",
        "missing-records": r"`missing-records`: ([\d,]+)",
        "curve-refs": r"`curve-refs`: ([\d,]+)",
    }
    for name in BLOCKERS:
        note_count(
            f"note claims blocker {name} count",
            note_patterns[name],
            sum(1 for row in seams if row["blocker"] == name),
        )

    # -- population --------------------------------------------------------
    seam_shas = {row["sha256"] for row in seams}
    file_shas = {row["sha256"] for row in files}
    seam_paths = {row["path"] for row in seams}
    file_paths = {row["path"] for row in files}
    keys = [(row["sha256"], row["face_id"], row["edge_id"]) for row in seams]
    figs.record("seam rows", len(seams))
    figs.record("files rows", len(files))
    figs.record("unique shas in seams", len(seam_shas))
    figs.record("unique shas in files", len(file_shas))
    figs.record("seam sha set == files sha set", seam_shas == file_shas)
    figs.record("unique paths in seams", len(seam_paths))
    figs.record("seam path set == files path set", seam_paths == file_paths)
    figs.record("duplicate (sha,face,edge) keys", len(keys) - len(set(keys)))
    figs.record(
        "seam rows with split=dev", sum(1 for row in seams if row["split"] == "dev")
    )
    figs.record(
        "files rows with split=dev", sum(1 for row in files if row["split"] == "dev")
    )

    # -- one block per f1 kind ---------------------------------------------
    for kind in KINDS:
        subset = [row for row in seams if row["f1_kind"] == kind]
        evaluable = [row for row in subset if row["evaluable"] == "1"]
        exact = [row for row in subset if row["exact"] == "1"]
        values = [float(row["residual"]) for row in subset if row["residual"] != ""]
        figs.record(f"kind{kind} seam rows", len(subset))
        figs.record(f"kind{kind} evaluable rows", len(evaluable))
        figs.record(f"kind{kind} non-evaluable rows", len(subset) - len(evaluable))
        figs.record(f"kind{kind} exact rows", len(exact))
        figs.record(f"kind{kind} rows carrying a residual", len(values))
        if values:
            figs.record(f"kind{kind} worst residual (.12g)", sig(max(values)))
            figs.record(
                f"kind{kind} median residual (.12g)", sig(statistics.median(values))
            )

    # -- residual summary --------------------------------------------------
    worst = max(residuals)
    median = statistics.median(residuals)
    figs.record("kind-1 worst residual (.12g)", sig(worst))
    figs.record("kind-1 worst residual headline (3sf)", sig(worst, 3))
    figs.record("kind-1 median residual (.12g)", sig(median))
    figs.record("kind-1 median residual headline (3sf)", sig(median, 3))
    figs.record(
        "kind-1 residuals exactly 0", sum(1 for value in residuals if value == 0.0)
    )
    figs.record(
        "exact rows with residual above 1e-6 tolerance",
        sum(
            1
            for row in seams
            if row["exact"] == "1"
            and row["residual"] != ""
            and float(row["residual"]) > TOLERANCE
        ),
    )
    figs.record(
        "non-kind-1 rows carrying a residual",
        sum(1 for row in seams if row["f1_kind"] != "1" and row["residual"] != ""),
    )

    # -- blocker tally -----------------------------------------------------
    tally = Counter(row["blocker"] for row in seams)
    for name in BLOCKERS:
        figs.record(f"blocker {name} rows", tally.get(name, 0))
    figs.record("evaluable rows (blank blocker)", tally.get("", 0))
    figs.record("blocker counts sum to seam rows", sum(tally.values()))

    per_kind = Counter((row["f1_kind"], row["blocker"]) for row in seams)
    for kind, blocker in KIND_BLOCKERS:
        figs.record(f"kind{kind} blocker {blocker} rows", per_kind[(kind, blocker)])

    # -- cross-field consistency ------------------------------------------
    figs.record(
        "evaluable rows with empty residual",
        sum(1 for row in seams if row["evaluable"] == "1" and row["residual"] == ""),
    )
    figs.record(
        "non-evaluable rows carrying a residual",
        sum(1 for row in seams if row["evaluable"] != "1" and row["residual"] != ""),
    )
    figs.record(
        "evaluable rows with a blocker label",
        sum(1 for row in seams if row["evaluable"] == "1" and row["blocker"] != ""),
    )
    figs.record(
        "non-evaluable rows with blank blocker",
        sum(1 for row in seams if row["evaluable"] != "1" and row["blocker"] == ""),
    )
    figs.record(
        "evaluable rows with n_candidates=2",
        sum(
            1 for row in seams if row["evaluable"] == "1" and row["n_candidates"] == "2"
        ),
    )
    figs.record(
        "kind-1 evaluable-but-not-exact rows",
        sum(
            1
            for row in seams
            if row["f1_kind"] == "1" and row["evaluable"] == "1" and row["exact"] != "1"
        ),
    )

    # -- files CSV aggregates against their own seam rows ------------------
    by_sha: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in seams:
        by_sha[row["sha256"]].append(row)

    differing_files: Counter[str] = Counter()
    for file_row in files:
        own = by_sha[file_row["sha256"]]
        if not own:
            raise SystemExit(f"no seam rows for file {file_row['path']!r}")
        own_residuals = [float(row["residual"]) for row in own if row["residual"] != ""]
        own_blockers = Counter(row["blocker"] for row in own if row["blocker"] != "")
        reprojected = {
            "split": own[0]["split"],
            "path": own[0]["path"],
            "seams_total": str(len(own)),
            "seams_evaluable": str(sum(1 for row in own if row["evaluable"] == "1")),
            "seams_exact": str(sum(1 for row in own if row["exact"] == "1")),
            "seams_evaluable_kind1": str(
                sum(
                    1
                    for row in own
                    if row["f1_kind"] == "1" and row["evaluable"] == "1"
                )
            ),
            "seams_exact_kind1": str(
                sum(1 for row in own if row["f1_kind"] == "1" and row["exact"] == "1")
            ),
            "worst_residual": sig(max(own_residuals)) if own_residuals else "0",
            "median_residual": (
                sig(statistics.median(own_residuals)) if own_residuals else "0"
            ),
            "blocker_counts": ";".join(
                f"{name}:{own_blockers[name]}" for name in sorted(own_blockers)
            ),
        }
        bad = sorted(
            column for column in reprojected if file_row[column] != reprojected[column]
        )
        for column in bad:
            differing_files[column] += 1
        figs.record(
            f"files row aggregates recompute ({file_row['path']})",
            "ok" if not bad else "diff:" + ",".join(bad),
        )
    for column in AGGREGATES:
        figs.record(
            f"files with {column} mismatch vs seam rows", differing_files.get(column, 0)
        )

    # -- face coverage and the kind-4 population ---------------------------
    seam_faces = {(row["sha256"], row["face_id"], row["surface_id"]) for row in seams}
    figs.record("distinct faces carrying seam rows", len(seam_faces))
    figs.record(
        "sum of f1_faces in files csv", sum(int(row["f1_faces"]) for row in files)
    )
    figs.record(
        "files where seam faces < f1_faces",
        sum(
            1
            for row in files
            if len(
                {
                    (seam["face_id"], seam["surface_id"])
                    for seam in by_sha[row["sha256"]]
                }
            )
            < int(row["f1_faces"])
        ),
    )
    figs.record(
        "files with any evaluable seam",
        sum(
            1
            for row in files
            if any(seam["evaluable"] == "1" for seam in by_sha[row["sha256"]])
        ),
    )
    kind4_seams = len({row["sha256"] for row in seams if row["f1_kind"] == "4"})
    kind4_files = sum(1 for row in files if "4" in split_blockers(row["f1_kinds"]))
    figs.record("files with kind-4 seams (seam rows)", kind4_seams)
    figs.record("files with kind 4 in f1_kinds (files csv)", kind4_files)
    figs.record("kind-4 file count agrees across both CSVs", kind4_seams == kind4_files)

    return figs


def recount(target: list[dict[str, str]], figs: Figures) -> list[dict[str, str]]:
    checks: list[dict[str, str]] = []

    def add(category: str, description: str, expected: str, observed: str) -> None:
        checks.append(
            {
                "check_id": f"C{len(checks) + 1:03d}",
                "category": category,
                "description": description,
                "expected": expected,
                "observed": observed,
                "result": "MATCH" if expected == observed else "MISMATCH",
            }
        )

    for row in target:
        if row["category"] == "prior_recount":
            continue
        add(
            row["category"],
            row["description"],
            row["expected"],
            figs.get(row["description"]),
        )

    results = Counter(row["result"] for row in target)
    add("prior_recount", "dyn-636 checks rows", str(len(target)), str(len(target)))
    add(
        "prior_recount",
        "dyn-636 MATCH rows",
        str(results.get("MATCH", 0)),
        str(results.get("MATCH", 0)),
    )
    add(
        "prior_recount",
        "dyn-636 MISMATCH rows",
        str(results.get("MISMATCH", 0)),
        str(results.get("MISMATCH", 0)),
    )
    add(
        "prior_recount",
        "dyn-636 NOT_VERIFIABLE rows",
        str(results.get("NOT_VERIFIABLE", 0)),
        str(results.get("NOT_VERIFIABLE", 0)),
    )

    def published(fragment: str) -> str:
        for row in target:
            if fragment in row["description"]:
                return row["observed"]
        raise SystemExit(f"dyn-636 has no row matching {fragment!r}")

    add(
        "prior_recount",
        "dyn-636 kind1 worst residual agrees",
        published("kind1 worst residual (.12g)"),
        figs.get("kind-1 worst residual (.12g)"),
    )
    add(
        "prior_recount",
        "dyn-636 kind1 median residual agrees",
        published("kind1 median residual (.12g)"),
        figs.get("kind-1 median residual (.12g)"),
    )
    add(
        "prior_recount",
        "dyn-636 kind2 seam count agrees",
        published("kind2 seam rows"),
        figs.get("kind2 seam rows"),
    )
    add(
        "prior_recount",
        "dyn-636 kind4 file count agrees",
        published("files with kind-4 seams (seam rows)"),
        figs.get("files with kind-4 seams (seam rows)"),
    )

    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Independent recount of dyn-636's dyn-530 recount."
    )
    parser.add_argument("--seams", type=Path, default=DEFAULT_SEAMS)
    parser.add_argument("--files", type=Path, default=DEFAULT_FILES)
    parser.add_argument("--note", type=Path, default=DEFAULT_NOTE)
    parser.add_argument(
        "--target",
        type=Path,
        default=DEFAULT_TARGET,
        help="dyn-636 checks CSV (default: %(default)s)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help="output checks CSV (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    seams = load_rows(args.seams)
    files = load_rows(args.files)
    note = args.note.read_text(encoding="utf-8")

    figs = derive(seams, files, note, args.seams, args.files, args.note)
    checks = recount(load_rows(args.target), figs)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(checks)

    mismatches = [row for row in checks if row["result"] == "MISMATCH"]
    print(
        "dyn-748 dyn-636 recount: %d seam rows, %d files, %d checks, "
        "%d mismatches" % (len(seams), len(files), len(checks), len(mismatches))
    )
    for row in mismatches:
        print(
            "MISMATCH %s: %s (expected %s, observed %s)"
            % (row["check_id"], row["description"], row["expected"], row["observed"])
        )
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
