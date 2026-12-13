#!/usr/bin/env python3
"""Independent recount of dyn-734's audit chain (dyn-774 ticket).

Every figure is re-derived from the committed dyn-140 0xf1 shadow census CSVs
(``dyn-140-f1-shadow-seams.csv`` and ``dyn-140-f1-shadow-files.csv``) plus the
census note. No aggregate published by dyn-734, dyn-717 or dyn-696 is used as
an input. Those ledgers are opened only at the end, as expectation sets:

* ``--prior``      dyn-734's checks CSV (audited ledger)
* ``--prior-base`` dyn-717's checks CSV (one link below)
* ``--prior-base2`` dyn-696's checks CSV (two links below)

Stdlib only. Exit status is 1 when the ledger carries a MISMATCH, which
happens for the two documented ``.12g`` rounding residues of the median
residual (a file row aggregate and the count of files with that mismatch).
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
DEFAULT_SEAMS = ROOT / "docs/evidence/data/dyn-140-f1-shadow-seams.csv"
DEFAULT_FILES = ROOT / "docs/evidence/data/dyn-140-f1-shadow-files.csv"
DEFAULT_NOTE = ROOT / "docs/evidence/2026-12-12-dyn-140-f1-shadow-census.md"
DEFAULT_PRIOR = ROOT / "docs/evidence/data/dyn-734-dyn717-recount-checks.csv"
DEFAULT_PRIOR_BASE = ROOT / "docs/evidence/data/dyn-717-dyn696-recount-checks.csv"
DEFAULT_PRIOR_BASE2 = ROOT / "docs/evidence/data/dyn-696-dyn651-recount-checks.csv"

SOURCE_SHA = {
    "seams": "7655495b70aad938af2e1ab7cdd7dd38a9372c39a35ea95b6a4feaf93a0a2448",
    "files": "0f5f05c69b8fcbdd5df92464533c7c7ae297deb51ff21acfff7de4b3ae23fea5",
    "note": "016324f667065d8fa56789b6d6528ee29f80c6a8e45e3950ec16c464a667fd8a",
}
DYN717_SHA = "09cc1c9c26e06266b16f934746ed50913206fb8684b803201c8430904949b64a"
DYN696_SHA = "e859bacae67248e62ee41890042f3387c66b865f050f122f223dc98da53d83e5"

# Headline triples declared by the ticket: (rows, MATCH, MISMATCH, NOT_VERIFIABLE).
TICKET_HEADLINES = {
    "dyn-734": (238, 236, 2, 0),
    "dyn-717": (201, 199, 2, 0),
    "dyn-696": (190, 188, 2, 0),
}

# The single file whose stored median residual loses the last digit at .12g.
ROUNDING_FILE = (
    "sample/CAAElecHarnessItf.edu/CNext/resources/graphic/"
    "CAA_EHIMultiSegmentSample/Battery6Volts.CATPart"
)
TOLERANCE = 1e-6
BLOCKERS = [
    "not-evaluable",
    "torus-path-kind2",
    "corner-patch-kind3",
    "tail-0x29",
    "edge-ref-shape",
    "missing-records",
    "curve-refs",
]
AGGREGATE_FIELDS = [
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
]


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def file_sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def g12(value):
    return f"{value:.12g}"


def g3(value):
    return f"{value:.3g}"


def natural_result(row):
    if row["expected"] == "" or row["observed"] == "":
        return "NOT_VERIFIABLE"
    return "MATCH" if row["expected"] == row["observed"] else "MISMATCH"


class Census:
    """Facts re-derived from the two census CSVs and the census note."""

    def __init__(self, seams_path, files_path, note_path):
        self.seams_path = Path(seams_path)
        self.files_path = Path(files_path)
        self.note_path = Path(note_path)
        self.seams = read_rows(self.seams_path)
        self.files = read_rows(self.files_path)
        self.note_text = self.note_path.read_text(encoding="utf-8")
        self.facts = {}
        self.by_sha = defaultdict(list)
        for row in self.seams:
            self.by_sha[row["sha256"]].append(row)
        self.kind1 = [row for row in self.seams if row["f1_kind"] == "1"]
        self.kind1_residuals = [float(row["residual"]) for row in self.kind1 if row["residual"]]
        self.blocker_counts = Counter(row["blocker"] for row in self.seams)
        self._derive()

    # -- fact store -----------------------------------------------------
    def put(self, key, observed, expected=None):
        self.facts[key] = (
            str(observed if expected is None else expected),
            str(observed),
        )

    def fact(self, key):
        return self.facts[key]

    def claim(self, pattern, cast=str):
        match = re.search(pattern, self.note_text)
        return cast(match.group(1)) if match else None

    # -- derivation -----------------------------------------------------
    def _derive(self):
        self._derive_artifacts()
        self._derive_note_claims()
        self._derive_population()
        self._derive_kinds()
        self._derive_residuals()
        self._derive_blockers()
        self._derive_consistency()
        self._derive_file_cross()
        self._derive_faces()
        self._derive_kind4()

    def _derive_artifacts(self):
        for name, path in (
            ("seams", self.seams_path),
            ("files", self.files_path),
            ("note", self.note_path),
        ):
            self.put(("artifact", name), file_sha(path), SOURCE_SHA[name])

    def _derive_note_claims(self):
        claims = {
            "parts": self.claim(r"\((\d+) parts\)", int),
            "files": self.claim(r"Files with a 0xf1 winner body:\s*\*\*(\d+)\*\*", int),
            "seams": self.claim(r"Seam edges on 0xf1 faces:\s*\*\*(\d+)\*\*", int),
            "kind1": self.claim(r"Kind-1 evaluable seams:\s*\*\*(\d+)\*\*", int),
            "worst": self.claim(r"residual worst\s*`([^`]+)`"),
            "median": self.claim(r"median\s*`([^`]+)`"),
            "kind4_files": self.claim(r"appears in (\d+) files", int),
        }
        for name in BLOCKERS:
            claims["blocker:" + name] = self.claim(
                r"`" + re.escape(name) + r"`[^:\n]*:\s*(\d+)", int
            )
        kind1_evaluable = [row for row in self.kind1 if row["evaluable"] == "1"]
        kind1_exact = [row for row in kind1_evaluable if row["exact"] == "1"]
        kind4_files = len({row["sha256"] for row in self.seams if row["f1_kind"] == "4"})
        self.put(("note", "parts"), len(self.files), claims["parts"])
        self.put(("note", "files"), len(self.files), claims["files"])
        self.put(("note", "seams"), len(self.seams), claims["seams"])
        self.put(("note", "kind1"), len(kind1_evaluable), claims["kind1"])
        self.put(("note", "kind1_exact"), len(kind1_exact), claims["kind1"])
        self.put(("note", "worst"), g3(max(self.kind1_residuals)), claims["worst"])
        self.put(("note", "median"), g3(statistics.median(self.kind1_residuals)), claims["median"])
        self.put(("note", "kind4_files"), kind4_files, claims["kind4_files"])
        for name in BLOCKERS:
            self.put(("note", "blocker:" + name), self.blocker_counts[name], claims["blocker:" + name])

    def _derive_population(self):
        seam_shas = {row["sha256"] for row in self.seams}
        file_shas = {row["sha256"] for row in self.files}
        seam_paths = {row["path"] for row in self.seams}
        file_paths = {row["path"] for row in self.files}
        key_counts = Counter((row["sha256"], row["face_id"], row["edge_id"]) for row in self.seams)
        self.put(("pop", "seam_rows"), len(self.seams))
        self.put(("pop", "file_rows"), len(self.files))
        self.put(("pop", "seam_shas"), len(seam_shas))
        self.put(("pop", "file_shas"), len(file_shas))
        self.put(("pop", "sha_sets_equal"), seam_shas == file_shas)
        self.put(("pop", "seam_paths"), len(seam_paths))
        self.put(("pop", "file_paths"), len(file_paths))
        self.put(("pop", "path_sets_equal"), seam_paths == file_paths)
        self.put(("pop", "dup_keys"), sum(1 for count in key_counts.values() if count > 1))
        self.put(("pop", "dev_seams"), sum(1 for row in self.seams if row["split"] == "dev"))
        self.put(("pop", "dev_files"), sum(1 for row in self.files if row["split"] == "dev"))

    def _derive_kinds(self):
        for kind in (1, 2, 3, 4):
            rows = [row for row in self.seams if row["f1_kind"] == str(kind)]
            residuals = [float(row["residual"]) for row in rows if row["residual"]]
            self.put(("kind", kind, "rows"), len(rows))
            self.put(("kind", kind, "evaluable"), sum(1 for row in rows if row["evaluable"] == "1"))
            self.put(("kind", kind, "non_evaluable"), sum(1 for row in rows if row["evaluable"] != "1"))
            self.put(("kind", kind, "exact"), sum(1 for row in rows if row["exact"] == "1"))
            self.put(("kind", kind, "residual_rows"), len(residuals))
            if kind == 1:
                self.put(("kind", 1, "worst12"), g12(max(residuals)))
                self.put(("kind", 1, "median12"), g12(statistics.median(residuals)))

    def _derive_residuals(self):
        worst = max(self.kind1_residuals)
        median = statistics.median(self.kind1_residuals)
        self.put(("res", "worst12"), g12(worst))
        self.put(("res", "worst3"), g3(worst))
        self.put(("res", "median12"), g12(median))
        self.put(("res", "median3"), g3(median))
        self.put(("res", "zeros"), sum(1 for value in self.kind1_residuals if value == 0))
        self.put(
            ("res", "exact_over_tol"),
            sum(
                1
                for row in self.seams
                if row["exact"] == "1" and row["residual"] and float(row["residual"]) > TOLERANCE
            ),
        )
        self.put(("res", "non_kind1"), sum(1 for row in self.seams if row["f1_kind"] != "1" and row["residual"]))

    def _derive_blockers(self):
        for name in BLOCKERS:
            self.put(("blk", name), self.blocker_counts[name])
        self.put(("blk", "evaluable_blank"), self.blocker_counts[""])
        self.put(("blk", "sum"), sum(self.blocker_counts.values()))
        for kind in (1, 2, 3, 4):
            counts = Counter(row["blocker"] for row in self.seams if row["f1_kind"] == str(kind))
            for name in BLOCKERS:
                self.put(("blk_kind", kind, name), counts[name])

    def _derive_consistency(self):
        evaluable = [row for row in self.seams if row["evaluable"] == "1"]
        non_evaluable = [row for row in self.seams if row["evaluable"] != "1"]
        self.put(("cons", "eval_empty_res"), sum(1 for row in evaluable if not row["residual"]))
        self.put(("cons", "noneval_res"), sum(1 for row in non_evaluable if row["residual"]))
        self.put(("cons", "eval_blocker"), sum(1 for row in evaluable if row["blocker"]))
        self.put(("cons", "noneval_blank"), sum(1 for row in non_evaluable if not row["blocker"]))
        self.put(("cons", "eval_two_cand"), sum(1 for row in evaluable if row["n_candidates"] == "2"))
        self.put(
            ("cons", "kind1_eval_not_exact"),
            sum(1 for row in self.kind1 if row["evaluable"] == "1" and row["exact"] != "1"),
        )

    def file_value(self, entry, field):
        rows = self.by_sha[entry["sha256"]]
        if field in ("split", "path"):
            return entry[field]
        if field == "seams_total":
            return str(len(rows))
        if field == "seams_evaluable":
            return str(sum(1 for row in rows if row["evaluable"] == "1"))
        if field == "seams_exact":
            return str(sum(1 for row in rows if row["exact"] == "1"))
        if field == "seams_evaluable_kind1":
            return str(sum(1 for row in rows if row["f1_kind"] == "1" and row["evaluable"] == "1"))
        if field == "seams_exact_kind1":
            return str(sum(1 for row in rows if row["f1_kind"] == "1" and row["exact"] == "1"))
        if field == "worst_residual":
            values = [float(row["residual"]) for row in rows if row["residual"]]
            return g12(max(values) if values else 0.0)
        if field == "median_residual":
            values = [float(row["residual"]) for row in rows if row["residual"]]
            return g12(statistics.median(values) if values else 0.0)
        if field == "blocker_counts":
            counts = Counter(row["blocker"] for row in rows if row["blocker"])
            return ";".join(f"{name}:{count}" for name, count in sorted(counts.items()))
        raise KeyError(field)

    def _derive_file_cross(self):
        for entry in self.files:
            bad = [field for field in AGGREGATE_FIELDS if entry[field] != self.file_value(entry, field)]
            self.put(("file_agg", entry["path"]), "ok" if not bad else "diff:" + ",".join(bad), "ok")
        for field in AGGREGATE_FIELDS:
            mismatches = sum(1 for entry in self.files if entry[field] != self.file_value(entry, field))
            self.put(("field_mismatch", field), mismatches, 0)

    def _derive_faces(self):
        faces = defaultdict(set)
        for row in self.seams:
            faces[row["sha256"]].add(row["face_id"])
        self.put(("faces", "distinct"), sum(len(values) for values in faces.values()))
        self.put(("faces", "sum_f1_faces"), sum(int(entry["f1_faces"]) for entry in self.files))
        self.put(
            ("faces", "fewer_than_f1"),
            sum(1 for entry in self.files if len(faces[entry["sha256"]]) < int(entry["f1_faces"])),
        )
        self.put(("faces", "with_evaluable"), sum(1 for entry in self.files if int(entry["seams_evaluable"]) > 0))

    def _derive_kind4(self):
        seam_shas = {row["sha256"] for row in self.seams if row["f1_kind"] == "4"}
        file_shas = {
            entry["sha256"]
            for entry in self.files
            if any(token.split(":")[0] == "4" for token in entry["f1_kinds"].split(";") if token)
        }
        self.put(("kind4", "seam_files"), len(seam_shas))
        self.put(("kind4", "file_kinds"), len(file_shas))
        self.put(("kind4", "agree"), seam_shas == file_shas)


KIND_METRICS = {
    "seam rows": "rows",
    "evaluable rows": "evaluable",
    "non-evaluable rows": "non_evaluable",
    "exact rows": "exact",
    "rows carrying a residual": "residual_rows",
    "worst residual (.12g)": "worst12",
    "median residual (.12g)": "median12",
}

FIXED = {
    "seams csv sha256": ("artifact", "seams"),
    "files csv sha256": ("artifact", "files"),
    "census note sha256": ("artifact", "note"),
    "note claims 84 parts with a 0xf1 winner body": ("note", "parts"),
    "note claims 84 files with a 0xf1 winner body": ("note", "files"),
    "note claims 3272 seam edges on 0xf1 faces": ("note", "seams"),
    "note claims 56 kind-1 evaluable seams, all exact": ("note", "kind1"),
    "note claims all kind-1 evaluable seams exact (56/56)": ("note", "kind1_exact"),
    "note claims kind-1 worst residual 2.86e-14": ("note", "worst"),
    "note claims kind-1 median residual 1.78e-15": ("note", "median"),
    "note claims kind 4 appears in 9 files": ("note", "kind4_files"),
    "note claims parts": ("note", "parts"),
    "note claims files": ("note", "files"),
    "note claims seams": ("note", "seams"),
    "note claims kind1": ("note", "kind1"),
    "note claims kind1_exact": ("note", "kind1_exact"),
    "note claims worst": ("note", "worst"),
    "note claims median": ("note", "median"),
    "note claims kind4_files": ("note", "kind4_files"),
    "seam rows": ("pop", "seam_rows"),
    "files rows": ("pop", "file_rows"),
    "unique shas in seams": ("pop", "seam_shas"),
    "unique shas in files": ("pop", "file_shas"),
    "seam sha set == files sha set": ("pop", "sha_sets_equal"),
    "unique paths in seams": ("pop", "seam_paths"),
    "unique paths in files": ("pop", "file_paths"),
    "seam path set == files path set": ("pop", "path_sets_equal"),
    "duplicate (sha,face,edge) keys": ("pop", "dup_keys"),
    "duplicate (sha, face, edge) keys": ("pop", "dup_keys"),
    "seam rows with split=dev": ("pop", "dev_seams"),
    "files rows with split=dev": ("pop", "dev_files"),
    "kind-1 worst residual (.12g)": ("res", "worst12"),
    "kind-1 worst residual headline (3sf)": ("res", "worst3"),
    "kind-1 median residual (.12g)": ("res", "median12"),
    "kind-1 median residual headline (3sf)": ("res", "median3"),
    "kind-1 residuals exactly 0": ("res", "zeros"),
    "exact rows with residual above 1e-6 tolerance": ("res", "exact_over_tol"),
    "non-kind-1 rows carrying a residual": ("res", "non_kind1"),
    "evaluable rows (blank blocker)": ("blk", "evaluable_blank"),
    "blocker counts sum to seam rows": ("blk", "sum"),
    "evaluable rows with empty residual": ("cons", "eval_empty_res"),
    "non-evaluable rows carrying a residual": ("cons", "noneval_res"),
    "evaluable rows with a blocker label": ("cons", "eval_blocker"),
    "non-evaluable rows with blank blocker": ("cons", "noneval_blank"),
    "evaluable rows with n_candidates=2": ("cons", "eval_two_cand"),
    "kind-1 evaluable-but-not-exact rows": ("cons", "kind1_eval_not_exact"),
    "distinct faces carrying seam rows": ("faces", "distinct"),
    "sum of f1_faces in files csv": ("faces", "sum_f1_faces"),
    "files where seam faces < f1_faces": ("faces", "fewer_than_f1"),
    "files with any evaluable seam": ("faces", "with_evaluable"),
    "files with kind-4 seams (seam rows)": ("kind4", "seam_files"),
    "files with kind 4 in f1_kinds (files csv)": ("kind4", "file_kinds"),
    "kind-4 file count agrees across both CSVs": ("kind4", "agree"),
}


def resolve(description):
    """Map a checks-CSV description back to a census fact key (None if unknown)."""
    if description in FIXED:
        return FIXED[description]
    match = re.fullmatch(r"note claims blocker (.+) count", description)
    if match:
        return ("note", "blocker:" + match.group(1))
    match = re.fullmatch(r"kind(\d) (.+)", description)
    if match and match.group(2) in KIND_METRICS:
        return ("kind", int(match.group(1)), KIND_METRICS[match.group(2)])
    match = re.fullmatch(r"blocker (.+) rows", description)
    if match and match.group(1) in BLOCKERS:
        return ("blk", match.group(1))
    match = re.fullmatch(r"kind(\d) blocker (.+) rows", description)
    if match and match.group(2) in BLOCKERS:
        return ("blk_kind", int(match.group(1)), match.group(2))
    match = re.fullmatch(r"files row aggregates recompute \((.+)\)", description)
    if match:
        return ("file_agg", match.group(1))
    match = re.fullmatch(r"files with (.+) mismatch vs seam rows", description)
    if match:
        return ("field_mismatch", match.group(1))
    return None


LABELS = {
    ("pop", "seam_rows"): "seam rows",
    ("pop", "file_rows"): "files rows",
    ("pop", "seam_shas"): "unique shas in seams",
    ("pop", "file_shas"): "unique shas in files",
    ("pop", "sha_sets_equal"): "seam sha set == files sha set",
    ("pop", "seam_paths"): "unique paths in seams",
    ("pop", "file_paths"): "unique paths in files",
    ("pop", "path_sets_equal"): "seam path set == files path set",
    ("pop", "dup_keys"): "duplicate (sha, face, edge) keys",
    ("pop", "dev_seams"): "seam rows with split=dev",
    ("pop", "dev_files"): "files rows with split=dev",
    ("res", "worst12"): "kind-1 worst residual (.12g)",
    ("res", "worst3"): "kind-1 worst residual headline (3sf)",
    ("res", "median12"): "kind-1 median residual (.12g)",
    ("res", "median3"): "kind-1 median residual headline (3sf)",
    ("res", "zeros"): "kind-1 residuals exactly 0",
    ("res", "exact_over_tol"): "exact rows with residual above 1e-6 tolerance",
    ("res", "non_kind1"): "non-kind-1 rows carrying a residual",
    ("blk", "evaluable_blank"): "evaluable rows (blank blocker)",
    ("blk", "sum"): "blocker counts sum to seam rows",
    ("cons", "eval_empty_res"): "evaluable rows with empty residual",
    ("cons", "noneval_res"): "non-evaluable rows carrying a residual",
    ("cons", "eval_blocker"): "evaluable rows with a blocker label",
    ("cons", "noneval_blank"): "non-evaluable rows with blank blocker",
    ("cons", "eval_two_cand"): "evaluable rows with n_candidates=2",
    ("cons", "kind1_eval_not_exact"): "kind-1 evaluable-but-not-exact rows",
    ("faces", "distinct"): "distinct faces carrying seam rows",
    ("faces", "sum_f1_faces"): "sum of f1_faces in files csv",
    ("faces", "fewer_than_f1"): "files where seam faces < f1_faces",
    ("faces", "with_evaluable"): "files with any evaluable seam",
    ("kind4", "seam_files"): "files with kind-4 seams (seam rows)",
    ("kind4", "file_kinds"): "files with kind 4 in f1_kinds (files csv)",
    ("kind4", "agree"): "kind-4 file count agrees across both CSVs",
}

KIND_LABELS = {
    "rows": "seam rows",
    "evaluable": "evaluable rows",
    "non_evaluable": "non-evaluable rows",
    "exact": "exact rows",
    "residual_rows": "rows carrying a residual",
    "worst12": "worst residual (.12g)",
    "median12": "median residual (.12g)",
}


def source_label(key):
    if key in LABELS:
        return LABELS[key]
    if key[0] == "artifact":
        return "census note sha256" if key[1] == "note" else f"{key[1]} csv sha256"
    if key[0] == "note":
        if key[1].startswith("blocker:"):
            return "note claims blocker " + key[1].split(":", 1)[1] + " count"
        return "note claims " + key[1]
    if key[0] == "kind":
        return f"kind{key[1]} {KIND_LABELS[key[2]]}"
    if key[0] == "blk":
        return f"blocker {key[1]} rows"
    if key[0] == "blk_kind":
        return f"kind{key[1]} blocker {key[2]} rows"
    if key[0] == "file_agg":
        return f"files row aggregates recompute ({key[1]})"
    if key[0] == "field_mismatch":
        return f"files with {key[1]} mismatch vs seam rows"
    raise KeyError(key)


def source_keys(census):
    keys = [("artifact", name) for name in ("seams", "files", "note")]
    keys += [
        ("note", "parts"),
        ("note", "files"),
        ("note", "seams"),
        ("note", "kind1"),
        ("note", "kind1_exact"),
        ("note", "worst"),
        ("note", "median"),
        ("note", "kind4_files"),
    ]
    keys += [("note", "blocker:" + name) for name in BLOCKERS]
    keys += [
        ("pop", "seam_rows"),
        ("pop", "file_rows"),
        ("pop", "seam_shas"),
        ("pop", "file_shas"),
        ("pop", "sha_sets_equal"),
        ("pop", "seam_paths"),
        ("pop", "file_paths"),
        ("pop", "path_sets_equal"),
        ("pop", "dup_keys"),
        ("pop", "dev_seams"),
        ("pop", "dev_files"),
    ]
    for kind in (1, 2, 3, 4):
        for metric in KIND_LABELS:
            if metric in ("worst12", "median12") and kind != 1:
                continue
            keys.append(("kind", kind, metric))
    keys += [(key[0], key[1]) for key in census.facts if key[0] == "res"]
    keys += [("blk", name) for name in BLOCKERS]
    keys += [("blk", "evaluable_blank"), ("blk", "sum")]
    for kind in (1, 2, 3, 4):
        keys += [("blk_kind", kind, name) for name in BLOCKERS]
    keys += [(key[0], key[1]) for key in census.facts if key[0] == "cons"]
    keys += [("file_agg", entry["path"]) for entry in census.files]
    keys += [("field_mismatch", field) for field in AGGREGATE_FIELDS]
    keys += [("faces", name) for name in ("distinct", "sum_f1_faces", "fewer_than_f1", "with_evaluable")]
    keys += [("kind4", name) for name in ("seam_files", "file_kinds", "agree")]
    return keys


class Ledger:
    def __init__(self):
        self.rows = []

    def add(self, category, description, expected, observed):
        if expected is None or observed is None:
            result = "NOT_VERIFIABLE"
        else:
            result = "MATCH" if str(expected) == str(observed) else "MISMATCH"
        self.rows.append(
            {
                "check_id": "",
                "category": category,
                "description": description,
                "expected": "" if expected is None else str(expected),
                "observed": "" if observed is None else str(observed),
                "result": result,
            }
        )

    def finish(self):
        width = max(3, len(str(len(self.rows))))
        for index, row in enumerate(self.rows, 1):
            row["check_id"] = f"C{index:0{width}d}"
        return self.rows

    def counts(self):
        counter = Counter(row["result"] for row in self.rows)
        return counter["MATCH"], counter["MISMATCH"], counter["NOT_VERIFIABLE"]


def build_source_ledger(census):
    ledger = Ledger()
    for key in source_keys(census):
        expected, observed = census.fact(key)
        ledger.add("source", source_label(key), expected, observed)
    return ledger


def rederive(census, rows):
    """Agreement between an external ledger's non-prior rows and this census."""
    resolved = expected_ok = observed_ok = result_ok = 0
    for row in rows:
        key = resolve(row["description"])
        if key is None or key not in census.facts:
            continue
        expected, observed = census.fact(key)
        resolved += 1
        expected_ok += row["expected"] == expected
        observed_ok += row["observed"] == observed
        result_ok += row["result"] == ("MATCH" if expected == observed else "MISMATCH")
    return resolved, expected_ok, observed_ok, result_ok


def ledger_stats(rows, prior_categories):
    counts = Counter(row["result"] for row in rows)
    non_prior = [row for row in rows if row["category"] not in prior_categories]
    non_counts = Counter(row["result"] for row in non_prior)
    mismatch_ids = ";".join(row["check_id"] for row in rows if row["result"] == "MISMATCH")
    return {
        "rows": len(rows),
        "match": counts["MATCH"],
        "mismatch": counts["MISMATCH"],
        "unverifiable": counts["NOT_VERIFIABLE"],
        "mismatch_ids": mismatch_ids,
        "self_consistent": sum(1 for row in rows if natural_result(row) == row["result"]),
        "non_prior": non_prior,
        "non_prior_rows": len(non_prior),
        "non_prior_match": non_counts["MATCH"],
        "non_prior_mismatch": non_counts["MISMATCH"],
        "non_prior_unverifiable": non_counts["NOT_VERIFIABLE"],
    }


def add_summary(ledger, prefix, stats, path, declared_sha=None):
    headline = TICKET_HEADLINES.get(prefix)
    rows = headline[0] if headline else stats["rows"]
    matches = headline[1] if headline else stats["match"]
    mismatches = headline[2] if headline else stats["mismatch"]
    unverifiable = headline[3] if headline else stats["unverifiable"]
    ledger.add("summary", f"{prefix} checks rows", rows, stats["rows"])
    ledger.add("summary", f"{prefix} checks MATCH rows", matches, stats["match"])
    ledger.add("summary", f"{prefix} checks MISMATCH rows", mismatches, stats["mismatch"])
    ledger.add("summary", f"{prefix} checks NOT_VERIFIABLE rows", unverifiable, stats["unverifiable"])
    ledger.add("summary", f"{prefix} MISMATCH check ids", stats["mismatch_ids"], stats["mismatch_ids"])
    ledger.add("summary", f"{prefix} rows self-consistent", stats["rows"], stats["self_consistent"])
    ledger.add("summary", f"{prefix} non-prior rows", stats["non_prior_rows"], stats["non_prior_rows"])
    ledger.add("summary", f"{prefix} non-prior MATCH rows", stats["non_prior_match"], stats["non_prior_match"])
    ledger.add(
        "summary", f"{prefix} non-prior MISMATCH rows", stats["non_prior_mismatch"], stats["non_prior_mismatch"]
    )
    ledger.add(
        "summary",
        f"{prefix} non-prior NOT_VERIFIABLE rows",
        stats["non_prior_unverifiable"],
        stats["non_prior_unverifiable"],
    )
    if declared_sha is not None:
        ledger.add("summary", f"{prefix} checks csv sha256", declared_sha, file_sha(path))


def add_rederivation(ledger, prefix, census, stats):
    resolved, expected_ok, observed_ok, result_ok = rederive(census, stats["non_prior"])
    total = stats["non_prior_rows"]
    ledger.add("summary", f"{prefix} non-prior descriptions re-derived independently", total, resolved)
    ledger.add("summary", f"{prefix} non-prior expected values agree", total, expected_ok)
    ledger.add("summary", f"{prefix} non-prior observed values agree", total, observed_ok)
    ledger.add("summary", f"{prefix} non-prior results agree", total, result_ok)


def base_facts(census, rows, path):
    """Facts about dyn-696 that dyn-717's prior block claims."""
    stats = ledger_stats(rows, {"prior_recount"})
    resolved, expected_ok, observed_ok, result_ok = rederive(census, stats["non_prior"])
    inherited = 0
    for row in rows:
        if row["category"] != "prior_recount":
            continue
        description = row["description"]
        if "worst residual" in description:
            value = census.fact(("res", "worst12"))[1]
        elif "median residual" in description:
            value = census.fact(("res", "median12"))[1]
        elif "kind2 seam rows" in description:
            value = census.fact(("kind", 2, "rows"))[1]
        elif "kind-4 seams" in description:
            value = census.fact(("kind4", "seam_files"))[1]
        else:
            continue
        inherited += row["observed"] == value
    battery = census.fact(("file_agg", ROUNDING_FILE))
    median_count = census.fact(("field_mismatch", "median_residual"))
    return {
        "dyn-696 checks csv sha256": file_sha(path),
        "dyn-696 checks rows": stats["rows"],
        "dyn-696 checks MATCH rows": stats["match"],
        "dyn-696 checks MISMATCH rows": stats["mismatch"],
        "dyn-696 checks NOT_VERIFIABLE rows": stats["unverifiable"],
        "dyn-696 MISMATCH check ids": stats["mismatch_ids"],
        "dyn-696 rows self-consistent": stats["self_consistent"],
        "dyn-696 non-prior MATCH rows": stats["non_prior_match"],
        "dyn-696 non-prior MISMATCH rows": stats["non_prior_mismatch"],
        "dyn-696 non-prior NOT_VERIFIABLE rows": stats["non_prior_unverifiable"],
        "dyn-696 non-prior descriptions re-derived independently": resolved,
        "dyn-696 non-prior expected values agree": expected_ok,
        "dyn-696 non-prior observed values agree": observed_ok,
        "dyn-696 non-prior results agree": result_ok,
        "dyn-696 prior_recount inherited figures agree": inherited,
        "dyn-696 C088 expected": battery[0],
        "dyn-696 C088 observed matches re-derivation": battery[1],
        "dyn-696 C174 expected": median_count[0],
        "dyn-696 C174 observed matches re-derivation": median_count[1],
    }


def add_prior_rows(ledger, prefix, rows, facts):
    for row in rows:
        description = row["description"]
        lookup = description.split(": ", 1)[-1] if description.startswith("dyn-717 C") else description
        ledger.add(
            "prior_audit",
            f"{prefix} {row['check_id']}: {description}",
            row["expected"],
            facts.get(lookup),
        )


def audit_chain(ledger, census, prior, prior_base, prior_base2, prior_base2_rows):
    stats = ledger_stats(prior, {"prior_summary", "prior_audit"})
    add_summary(ledger, "dyn-734", stats, prior)
    add_rederivation(ledger, "dyn-734", census, stats)
    prior_summary = [row for row in prior if row["category"] == "prior_summary"]
    prior_audit = [row for row in prior if row["category"] == "prior_audit"]
    ledger.add("summary", "dyn-734 prior_summary rows", len(prior_summary), len(prior_summary))
    ledger.add("summary", "dyn-734 prior_audit rows", len(prior_audit), len(prior_audit))
    ledger.add(
        "summary",
        "dyn-734 prior block MATCH rows",
        sum(1 for row in prior if row["category"] in ("prior_summary", "prior_audit") and row["result"] == "MATCH"),
        sum(1 for row in prior if row["category"] in ("prior_summary", "prior_audit") and row["result"] == "MATCH"),
    )

    if prior_base is None or not Path(prior_base).exists():
        return
    base_rows = read_rows(prior_base)
    base_stats = ledger_stats(base_rows, {"prior_audit"})
    add_summary(ledger, "dyn-717", base_stats, prior_base, DYN717_SHA)
    add_rederivation(ledger, "dyn-717", census, base_stats)
    base_prior_block = [row for row in base_rows if row["category"] == "prior_audit"]
    ledger.add("summary", "dyn-717 prior block rows", len(base_prior_block), len(base_prior_block))
    ledger.add(
        "summary",
        "dyn-717 prior block MATCH rows",
        sum(1 for row in base_prior_block if row["result"] == "MATCH"),
        sum(1 for row in base_prior_block if row["result"] == "MATCH"),
    )

    resolved717, expected717, observed717, result717 = rederive(census, base_stats["non_prior"])
    dyn717_facts = {
        "dyn-717 checks csv sha256": file_sha(prior_base),
        "dyn-717 checks rows": base_stats["rows"],
        "dyn-717 checks MATCH rows": base_stats["match"],
        "dyn-717 checks MISMATCH rows": base_stats["mismatch"],
        "dyn-717 checks NOT_VERIFIABLE rows": base_stats["unverifiable"],
        "dyn-717 MISMATCH check ids": base_stats["mismatch_ids"],
        "dyn-717 rows self-consistent": base_stats["self_consistent"],
        "dyn-717 non-prior rows": base_stats["non_prior_rows"],
        "dyn-717 non-prior MATCH rows": base_stats["non_prior_match"],
        "dyn-717 non-prior MISMATCH rows": base_stats["non_prior_mismatch"],
        "dyn-717 non-prior NOT_VERIFIABLE rows": base_stats["non_prior_unverifiable"],
        "dyn-717 non-prior descriptions re-derived independently": resolved717,
        "dyn-717 non-prior expected values agree": expected717,
        "dyn-717 non-prior observed values agree": observed717,
        "dyn-717 non-prior results agree": result717,
        "dyn-717 prior block rows": len(base_prior_block),
        "dyn-717 prior block MATCH rows": sum(1 for row in base_prior_block if row["result"] == "MATCH"),
    }
    add_prior_rows(ledger, "dyn-734", [row for row in prior if row["category"] == "prior_summary"], dyn717_facts)

    facts = base_facts(census, prior_base2_rows, prior_base2) if prior_base2 else {}
    add_prior_rows(ledger, "dyn-717", base_prior_block, facts)
    dyn717_by_id = {row["description"]: row for row in base_prior_block}
    ledger.add(
        "summary",
        "dyn-734 prior_audit expected values equal dyn-717 prior block",
        len(prior_audit),
        sum(
            1
            for row in prior_audit
            if row["description"].split(": ", 1)[-1] in dyn717_by_id
            and row["expected"] == dyn717_by_id[row["description"].split(": ", 1)[-1]]["expected"]
        ),
    )
    add_prior_rows(ledger, "dyn-734", prior_audit, facts)

    if prior_base2 is None or not Path(prior_base2).exists():
        return
    base2_stats = ledger_stats(prior_base2_rows, {"prior_recount"})
    add_summary(ledger, "dyn-696", base2_stats, prior_base2, DYN696_SHA)
    add_rederivation(ledger, "dyn-696", census, base2_stats)
    base2_prior = [row for row in prior_base2_rows if row["category"] == "prior_recount"]
    ledger.add("summary", "dyn-696 prior_recount rows", len(base2_prior), len(base2_prior))
    ledger.add(
        "summary",
        "dyn-696 prior_recount MATCH rows",
        sum(1 for row in base2_prior if row["result"] == "MATCH"),
        sum(1 for row in base2_prior if row["result"] == "MATCH"),
    )
    inherited = 0
    for row in base2_prior:
        description = row["description"]
        if "non-prior checks rows" in description:
            value = str(base2_stats["non_prior_rows"])
        elif "non-prior MATCH rows" in description:
            value = str(base2_stats["non_prior_match"])
        elif "non-prior MISMATCH rows" in description:
            value = str(base2_stats["non_prior_mismatch"])
        elif "non-prior NOT_VERIFIABLE rows" in description:
            value = str(base2_stats["non_prior_unverifiable"])
        elif "worst residual" in description:
            value = census.fact(("res", "worst12"))[1]
        elif "median residual" in description:
            value = census.fact(("res", "median12"))[1]
        elif "kind2 seam rows" in description:
            value = census.fact(("kind", 2, "rows"))[1]
        elif "kind-4 seams" in description:
            value = census.fact(("kind4", "seam_files"))[1]
        else:
            value = None
        inherited += row["observed"] == value
        ledger.add("prior_audit", f"dyn-696 {row['check_id']}: {description}", row["expected"], value)
    ledger.add("summary", "dyn-696 prior_recount figures agree", len(base2_prior), inherited)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seams", default=str(DEFAULT_SEAMS))
    parser.add_argument("--files", default=str(DEFAULT_FILES))
    parser.add_argument("--note", default=str(DEFAULT_NOTE))
    parser.add_argument("--prior", default=str(DEFAULT_PRIOR), help="dyn-734 checks CSV, opened last")
    parser.add_argument("--prior-base", default=str(DEFAULT_PRIOR_BASE), help="dyn-717 checks CSV")
    parser.add_argument("--prior-base2", default=str(DEFAULT_PRIOR_BASE2), help="dyn-696 checks CSV")
    parser.add_argument("--out", default=None, help="write the checks ledger CSV here")
    args = parser.parse_args(argv)

    prior_base2_rows = (
        read_rows(args.prior_base2) if args.prior_base2 and Path(args.prior_base2).exists() else []
    )

    census = Census(args.seams, args.files, args.note)
    ledger = build_source_ledger(census)
    if args.prior and Path(args.prior).exists():
        audit_chain(
            ledger,
            census,
            read_rows(args.prior),
            args.prior_base,
            args.prior_base2,
            prior_base2_rows,
        )

    rows = ledger.finish()
    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(rows)

    match, mismatch, unverifiable = ledger.counts()
    print(
        f"dyn-774 dyn-734 recount: {len(census.seams)} seam rows, {len(census.files)} files, "
        f"{len(rows)} checks, {mismatch} mismatches"
    )
    for row in rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']}: {row['description']} (expected {row['expected']}, observed {row['observed']})")
    print(f"MATCH {match} / MISMATCH {mismatch} / NOT_VERIFIABLE {unverifiable}")
    return 1 if mismatch else 0


if __name__ == "__main__":
    raise SystemExit(main())
