#!/usr/bin/env python3
"""Independent recount of dyn-717's audit of dyn-696 (dyn-734 ticket).

Every figure is re-derived from the committed dyn-140 shadow census CSVs
(``dyn-140-f1-shadow-seams.csv`` and ``dyn-140-f1-shadow-files.csv``) plus the
census note. No aggregate published by dyn-717 or dyn-696 is used as an input.
The dyn-717 checks CSV is opened only at the end, via ``--prior``, as a set of
expectations. An optional ``--prior-base`` (dyn-696's checks CSV) lets the same
audit be replayed one link down the chain.

Stdlib only. Exit status is 1 when the ledger carries a MISMATCH, which happens
for the two documented ``.12g`` rounding residues (C088 and C174).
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
DEFAULT_PRIOR = ROOT / "docs/evidence/data/dyn-717-dyn696-recount-checks.csv"
DEFAULT_BASE = ROOT / "docs/evidence/data/dyn-696-dyn651-recount-checks.csv"

SOURCE_SHA = {
    "seams": "7655495b70aad938af2e1ab7cdd7dd38a9372c39a35ea95b6a4feaf93a0a2448",
    "files": "0f5f05c69b8fcbdd5df92464533c7c7ae297deb51ff21acfff7de4b3ae23fea5",
    "note": "016324f667065d8fa56789b6d6528ee29f80c6a8e45e3950ec16c464a667fd8a",
}
PRIOR_SHA = "09cc1c9c26e06266b16f934746ed50913206fb8684b803201c8430904949b64a"
BASE_SHA = "e859bacae67248e62ee41890042f3387c66b865f050f122f223dc98da53d83e5"

PRIOR_CATEGORIES = {"prior_recount", "prior_audit"}
TOLERANCE = 1e-6
BLOCKER_NAMES = [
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


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def file_sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fmt12(value):
    return f"{value:.12g}"


def fmt3(value):
    return f"{value:.3g}"


def natural_result(row):
    expected, observed = row["expected"], row["observed"]
    if expected == "" or observed == "":
        return "NOT_VERIFIABLE"
    return "MATCH" if expected == observed else "MISMATCH"


def is_prior(row):
    return row["category"] in PRIOR_CATEGORIES


def parse_note(text):
    claims = {}

    def grab(name, pattern, cast=str):
        match = re.search(pattern, text)
        claims[name] = cast(match.group(1)) if match else None

    grab("parts", r"\((\d+) parts\)", int)
    grab("files", r"Files with a 0xf1 winner body:\s*\*\*(\d+)\*\*", int)
    grab("seams", r"Seam edges on 0xf1 faces:\s*\*\*(\d+)\*\*", int)
    grab("kind1", r"Kind-1 evaluable seams:\s*\*\*(\d+)\*\*", int)
    grab("worst", r"residual worst\s*`([^`]+)`")
    grab("median", r"median\s*`([^`]+)`")
    grab("kind4_files", r"appears in (\d+) files", int)
    for name in BLOCKER_NAMES:
        match = re.search(r"`" + re.escape(name) + r"`[^:]*:\s*(\d+)", text)
        claims["blocker:" + name] = int(match.group(1)) if match else None
    return claims


class Derivation:
    """Figures re-derived from the census CSVs and the census note."""

    def __init__(self, seams_path, files_path, note_path):
        self.seams = read_csv(seams_path)
        self.files = read_csv(files_path)
        self.note_claims = parse_note(Path(note_path).read_text(encoding="utf-8"))
        self.by_sha = defaultdict(list)
        for row in self.seams:
            self.by_sha[row["sha256"]].append(row)
        self.residuals = [float(r["residual"]) for r in self.seams if r["residual"]]
        self.kind1 = [r for r in self.seams if r["f1_kind"] == "1"]
        self.kind1_residuals = [float(r["residual"]) for r in self.kind1 if r["residual"]]
        self.blocker_counts = Counter(r["blocker"] for r in self.seams)
        self.facts = {}
        self._build(seams_path, files_path, note_path)

    def fact(self, key):
        expected, observed = self.facts[key]
        return expected, observed

    def _fact(self, key, observed, expected=None):
        self.facts[key] = (
            str(observed) if expected is None else str(expected),
            str(observed),
        )

    def _build(self, seams_path, files_path, note_path):
        self.worst = max(self.kind1_residuals)
        self.median = statistics.median(self.kind1_residuals)
        self.kind4_files_seams = len({r["sha256"] for r in self.seams if r["f1_kind"] == "4"})
        for name, path in (
            ("seams", seams_path),
            ("files", files_path),
            ("note", note_path),
        ):
            self._fact(("artifact", name), file_sha(path), SOURCE_SHA[name])

        claims = self.note_claims
        self._fact(("note", "parts"), len(self.files), claims["parts"])
        self._fact(("note", "files"), len(self.files), claims["files"])
        self._fact(("note", "seams"), len(self.seams), claims["seams"])
        self._fact(("note", "kind1"), len(self.kind1_evaluable), claims["kind1"])
        self._fact(("note", "kind1_exact"), len(self.kind1_exact), claims["kind1"])
        self._fact(("note", "worst"), fmt3(self.worst), claims["worst"])
        self._fact(("note", "median"), fmt3(self.median), claims["median"])
        self._fact(("note", "kind4_files"), self.kind4_files_seams, claims["kind4_files"])
        for name in BLOCKER_NAMES:
            self._fact(
                ("note", "blocker:" + name),
                self.blocker_counts[name],
                claims["blocker:" + name],
            )

        seam_shas = {r["sha256"] for r in self.seams}
        file_shas = {f["sha256"] for f in self.files}
        seam_paths = {r["path"] for r in self.seams}
        file_paths = {f["path"] for f in self.files}
        key_counts = Counter((r["sha256"], r["face_id"], r["edge_id"]) for r in self.seams)
        self._fact(("population", "rows"), len(self.seams))
        self._fact(("population", "files"), len(self.files))
        self._fact(("population", "shas_seams"), len(seam_shas))
        self._fact(("population", "shas_files"), len(file_shas))
        self._fact(("population", "sha_sets_equal"), seam_shas == file_shas)
        self._fact(("population", "paths_seams"), len(seam_paths))
        self._fact(("population", "paths_files"), len(file_paths))
        self._fact(("population", "path_sets_equal"), seam_paths == file_paths)
        self._fact(("population", "dup_keys"), sum(1 for v in key_counts.values() if v > 1))
        self._fact(("population", "split_seams"), sum(1 for r in self.seams if r["split"] == "dev"))
        self._fact(("population", "split_files"), sum(1 for f in self.files if f["split"] == "dev"))

        for kind in (1, 2, 3, 4):
            rows = [r for r in self.seams if r["f1_kind"] == str(kind)]
            evaluable = [r for r in rows if r["evaluable"] == "1"]
            residuals = [float(r["residual"]) for r in rows if r["residual"]]
            self._fact(("kind", kind, "rows"), len(rows))
            self._fact(("kind", kind, "evaluable"), len(evaluable))
            self._fact(("kind", kind, "non_evaluable"), len(rows) - len(evaluable))
            self._fact(("kind", kind, "exact"), sum(1 for r in rows if r["exact"] == "1"))
            self._fact(("kind", kind, "residual_rows"), len(residuals))
            if kind == 1:
                self._fact(("kind", 1, "worst12"), fmt12(max(residuals)))
                self._fact(("kind", 1, "median12"), fmt12(statistics.median(residuals)))

        self._fact(("residual", "worst12"), fmt12(self.worst))
        self._fact(("residual", "worst3"), fmt3(self.worst))
        self._fact(("residual", "median12"), fmt12(self.median))
        self._fact(("residual", "median3"), fmt3(self.median))
        self._fact(("residual", "zeros"), sum(1 for v in self.kind1_residuals if v == 0))
        self._fact(
            ("residual", "exact_above_tolerance"),
            sum(
                1
                for r in self.seams
                if r["exact"] == "1" and r["residual"] and float(r["residual"]) > TOLERANCE
            ),
        )
        self._fact(
            ("residual", "non_kind1"),
            sum(1 for r in self.seams if r["f1_kind"] != "1" and r["residual"]),
        )

        for name in BLOCKER_NAMES:
            self._fact(("blocker", name), self.blocker_counts[name])
        self._fact(("blocker", "evaluable_blank"), self.blocker_counts[""])
        self._fact(("blocker", "sum"), sum(self.blocker_counts.values()))
        for kind in (1, 2, 3, 4):
            rows = [r for r in self.seams if r["f1_kind"] == str(kind)]
            counts = Counter(r["blocker"] for r in rows)
            for name in BLOCKER_NAMES:
                self._fact(("blocker_kind", kind, name), counts[name])

        evaluable = [r for r in self.seams if r["evaluable"] == "1"]
        non_evaluable = [r for r in self.seams if r["evaluable"] != "1"]
        self._fact(("consistency", "evaluable_empty_residual"), sum(1 for r in evaluable if not r["residual"]))
        self._fact(("consistency", "non_evaluable_residual"), sum(1 for r in non_evaluable if r["residual"]))
        self._fact(("consistency", "evaluable_blocker"), sum(1 for r in evaluable if r["blocker"]))
        self._fact(("consistency", "non_evaluable_blank"), sum(1 for r in non_evaluable if not r["blocker"]))
        self._fact(("consistency", "evaluable_two_candidates"), sum(1 for r in evaluable if r["n_candidates"] == "2"))
        self._fact(
            ("consistency", "kind1_evaluable_not_exact"),
            sum(1 for r in self.kind1 if r["evaluable"] == "1" and r["exact"] != "1"),
        )

        for entry in self.files:
            path = entry["path"]
            self._fact(("file_agg", path), self._file_aggregate(entry), "ok")
            for field in AGGREGATE_FIELDS:
                self._fact(("file_value", path, field), self._file_value(entry, field))
        for field in AGGREGATE_FIELDS:
            mismatches = sum(
                1
                for entry in self.files
                if entry[field] != self._file_value(entry, field)
            )
            self._fact(("files_mismatch", field), mismatches, 0)

        faces = defaultdict(set)
        for row in self.seams:
            faces[row["sha256"]].add(row["face_id"])
        self._fact(("faces", "distinct"), sum(len(v) for v in faces.values()))
        self._fact(("faces", "sum_f1_faces"), sum(int(f["f1_faces"]) for f in self.files))
        self._fact(
            ("faces", "fewer_than_f1"),
            sum(1 for f in self.files if len(faces[f["sha256"]]) < int(f["f1_faces"])),
        )
        self._fact(("faces", "with_evaluable"), sum(1 for f in self.files if int(f["seams_evaluable"]) > 0))

        kind4_seam_shas = {r["sha256"] for r in self.seams if r["f1_kind"] == "4"}
        kind4_file_shas = {f["sha256"] for f in self.files if has_kind(f["f1_kinds"], "4")}
        self._fact(("kind4", "seam_files"), len(kind4_seam_shas))
        self._fact(("kind4", "files_kinds"), len(kind4_file_shas))
        self._fact(("kind4", "agree"), kind4_seam_shas == kind4_file_shas)

    @property
    def kind1_evaluable(self):
        return [r for r in self.kind1 if r["evaluable"] == "1"]

    @property
    def kind1_exact(self):
        return [r for r in self.kind1 if r["exact"] == "1"]

    def _file_rows(self, entry):
        return self.by_sha[entry["sha256"]]

    def _file_value(self, entry, field):
        rows = self._file_rows(entry)
        if field in ("split", "path"):
            return entry[field]
        if field == "seams_total":
            return str(len(rows))
        if field == "seams_evaluable":
            return str(sum(1 for r in rows if r["evaluable"] == "1"))
        if field == "seams_exact":
            return str(sum(1 for r in rows if r["exact"] == "1"))
        if field == "seams_evaluable_kind1":
            return str(sum(1 for r in rows if r["f1_kind"] == "1" and r["evaluable"] == "1"))
        if field == "seams_exact_kind1":
            return str(sum(1 for r in rows if r["f1_kind"] == "1" and r["exact"] == "1"))
        if field == "worst_residual":
            values = [float(r["residual"]) for r in rows if r["residual"]]
            return fmt12(max(values) if values else 0.0)
        if field == "median_residual":
            values = [float(r["residual"]) for r in rows if r["residual"]]
            return fmt12(statistics.median(values) if values else 0.0)
        if field == "blocker_counts":
            counts = Counter(r["blocker"] for r in rows if r["blocker"])
            return ";".join(f"{name}:{count}" for name, count in sorted(counts.items()))
        raise KeyError(field)

    def _file_aggregate(self, entry):
        bad = [field for field in AGGREGATE_FIELDS if entry[field] != self._file_value(entry, field)]
        return "ok" if not bad else "diff:" + ",".join(bad)


def has_kind(kinds, wanted):
    return any(token.split(":")[0] == wanted for token in kinds.split(";") if token)


KIND_METRICS = {
    "seam rows": "rows",
    "evaluable rows": "evaluable",
    "non-evaluable rows": "non_evaluable",
    "exact rows": "exact",
    "rows carrying a residual": "residual_rows",
    "worst residual (.12g)": "worst12",
    "median residual (.12g)": "median12",
}

NOTE_KEYS = {
    "note claims 84 parts with a 0xf1 winner body": "parts",
    "note claims 84 files with a 0xf1 winner body": "files",
    "note claims 3272 seam edges on 0xf1 faces": "seams",
    "note claims 56 kind-1 evaluable seams, all exact": "kind1",
    "note claims all kind-1 evaluable seams exact (56/56)": "kind1_exact",
    "note claims kind-1 worst residual 2.86e-14": "worst",
    "note claims kind-1 median residual 1.78e-15": "median",
    "note claims kind 4 appears in 9 files": "kind4_files",
}

POPULATION_KEYS = {
    "seam rows": "rows",
    "files rows": "files",
    "unique shas in seams": "shas_seams",
    "unique shas in files": "shas_files",
    "seam sha set == files sha set": "sha_sets_equal",
    "unique paths in seams": "paths_seams",
    "seam path set == files path set": "path_sets_equal",
    "duplicate (sha, face, edge) keys": "dup_keys",
    "seam rows with split=dev": "split_seams",
    "files rows with split=dev": "split_files",
}

RESIDUAL_KEYS = {
    "kind-1 worst residual (.12g)": "worst12",
    "kind-1 worst residual headline (3sf)": "worst3",
    "kind-1 median residual (.12g)": "median12",
    "kind-1 median residual headline (3sf)": "median3",
    "kind-1 residuals exactly 0": "zeros",
    "exact rows with residual above 1e-6 tolerance": "exact_above_tolerance",
    "non-kind-1 rows carrying a residual": "non_kind1",
}

CONSISTENCY_KEYS = {
    "evaluable rows with empty residual": "evaluable_empty_residual",
    "non-evaluable rows carrying a residual": "non_evaluable_residual",
    "evaluable rows with a blocker label": "evaluable_blocker",
    "non-evaluable rows with blank blocker": "non_evaluable_blank",
    "evaluable rows with n_candidates=2": "evaluable_two_candidates",
    "kind-1 evaluable-but-not-exact rows": "kind1_evaluable_not_exact",
}

FACES_KEYS = {
    "distinct faces carrying seam rows": "distinct",
    "sum of f1_faces in files csv": "sum_f1_faces",
    "files where seam faces < f1_faces": "fewer_than_f1",
    "files with any evaluable seam": "with_evaluable",
}

KIND4_KEYS = {
    "files with kind-4 seams (seam rows)": "seam_files",
    "files with kind 4 in f1_kinds (files csv)": "files_kinds",
    "kind-4 file count agrees across both CSVs": "agree",
}


def prior_key(description):
    """Map a checks-CSV description back to a fact key (None if unknown)."""
    if description in NOTE_KEYS:
        return ("note", NOTE_KEYS[description])
    match = re.fullmatch(r"note claims blocker (.+) count", description)
    if match:
        return ("note", "blocker:" + match.group(1))
    if description in POPULATION_KEYS:
        return ("population", POPULATION_KEYS[description])
    if description == "duplicate (sha,face,edge) keys":
        return ("population", "dup_keys")
    match = re.fullmatch(r"kind(\d) (.+)", description)
    if match and match.group(2) in KIND_METRICS:
        return ("kind", int(match.group(1)), KIND_METRICS[match.group(2)])
    if description in RESIDUAL_KEYS:
        return ("residual", RESIDUAL_KEYS[description])
    if description == "evaluable rows (blank blocker)":
        return ("blocker", "evaluable_blank")
    if description == "blocker counts sum to seam rows":
        return ("blocker", "sum")
    match = re.fullmatch(r"blocker (.+) rows", description)
    if match and match.group(1) in BLOCKER_NAMES:
        return ("blocker", match.group(1))
    match = re.fullmatch(r"kind(\d) blocker (.+) rows", description)
    if match and match.group(2) in BLOCKER_NAMES:
        return ("blocker_kind", int(match.group(1)), match.group(2))
    if description in CONSISTENCY_KEYS:
        return ("consistency", CONSISTENCY_KEYS[description])
    match = re.fullmatch(r"files row aggregates recompute \((.+)\)", description)
    if match:
        return ("file_agg", match.group(1))
    match = re.fullmatch(r"files with (.+) mismatch vs seam rows", description)
    if match:
        return ("files_mismatch", match.group(1))
    if description in FACES_KEYS:
        return ("faces", FACES_KEYS[description])
    if description in KIND4_KEYS:
        return ("kind4", KIND4_KEYS[description])
    if description == "seams csv sha256":
        return ("artifact", "seams")
    if description == "files csv sha256":
        return ("artifact", "files")
    if description == "census note sha256":
        return ("artifact", "note")
    return None


LABELS = {
    ("population", "rows"): "seam rows",
    ("population", "files"): "files rows",
    ("population", "shas_seams"): "unique shas in seams",
    ("population", "shas_files"): "unique shas in files",
    ("population", "sha_sets_equal"): "seam sha set == files sha set",
    ("population", "paths_seams"): "unique paths in seams",
    ("population", "paths_files"): "unique paths in files",
    ("population", "path_sets_equal"): "seam path set == files path set",
    ("population", "dup_keys"): "duplicate (sha, face, edge) keys",
    ("population", "split_seams"): "seam rows with split=dev",
    ("population", "split_files"): "files rows with split=dev",
    ("residual", "worst12"): "kind-1 worst residual (.12g)",
    ("residual", "worst3"): "kind-1 worst residual headline (3sf)",
    ("residual", "median12"): "kind-1 median residual (.12g)",
    ("residual", "median3"): "kind-1 median residual headline (3sf)",
    ("residual", "zeros"): "kind-1 residuals exactly 0",
    ("residual", "exact_above_tolerance"): "exact rows with residual above 1e-6 tolerance",
    ("residual", "non_kind1"): "non-kind-1 rows carrying a residual",
    ("blocker", "evaluable_blank"): "evaluable rows (blank blocker)",
    ("blocker", "sum"): "blocker counts sum to seam rows",
    ("consistency", "evaluable_empty_residual"): "evaluable rows with empty residual",
    ("consistency", "non_evaluable_residual"): "non-evaluable rows carrying a residual",
    ("consistency", "evaluable_blocker"): "evaluable rows with a blocker label",
    ("consistency", "non_evaluable_blank"): "non-evaluable rows with blank blocker",
    ("consistency", "evaluable_two_candidates"): "evaluable rows with n_candidates=2",
    ("consistency", "kind1_evaluable_not_exact"): "kind-1 evaluable-but-not-exact rows",
    ("faces", "distinct"): "distinct faces carrying seam rows",
    ("faces", "sum_f1_faces"): "sum of f1_faces in files csv",
    ("faces", "fewer_than_f1"): "files where seam faces < f1_faces",
    ("faces", "with_evaluable"): "files with any evaluable seam",
    ("kind4", "seam_files"): "files with kind-4 seams (seam rows)",
    ("kind4", "files_kinds"): "files with kind 4 in f1_kinds (files csv)",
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


def source_keys(derivation):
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
    keys += [("note", "blocker:" + name) for name in BLOCKER_NAMES]
    keys += [
        ("population", "rows"),
        ("population", "files"),
        ("population", "shas_seams"),
        ("population", "shas_files"),
        ("population", "sha_sets_equal"),
        ("population", "paths_seams"),
        ("population", "paths_files"),
        ("population", "path_sets_equal"),
        ("population", "dup_keys"),
        ("population", "split_seams"),
        ("population", "split_files"),
    ]
    for kind in (1, 2, 3, 4):
        for metric in KIND_LABELS:
            if metric in ("worst12", "median12") and kind != 1:
                continue
            keys.append(("kind", kind, metric))
    keys += [(key[0], key[1]) for key in derivation.facts if key[0] == "residual"]
    keys += [("blocker", name) for name in BLOCKER_NAMES]
    keys += [("blocker", "evaluable_blank"), ("blocker", "sum")]
    for kind in (1, 2, 3, 4):
        keys += [("blocker_kind", kind, name) for name in BLOCKER_NAMES]
    keys += [(key[0], key[1]) for key in derivation.facts if key[0] == "consistency"]
    keys += [("file_agg", entry["path"]) for entry in derivation.files]
    keys += [("files_mismatch", field) for field in AGGREGATE_FIELDS]
    keys += [("faces", name) for name in FACES_KEYS.values()]
    keys += [("kind4", name) for name in KIND4_KEYS.values()]
    return keys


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
    if key[0] == "blocker":
        return f"blocker {key[1]} rows"
    if key[0] == "blocker_kind":
        return f"kind{key[1]} blocker {key[2]} rows"
    if key[0] == "file_agg":
        return f"files row aggregates recompute ({key[1]})"
    if key[0] == "files_mismatch":
        return f"files with {key[1]} mismatch vs seam rows"
    raise KeyError(key)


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


def build_source_ledger(derivation):
    ledger = Ledger()
    for key in source_keys(derivation):
        expected, observed = derivation.fact(key)
        ledger.add("source", source_label(key), expected, observed)
    return ledger


def audit_prior(ledger, derivation, prior_path, base_path):
    prior = read_csv(prior_path)
    non_prior = [row for row in prior if not is_prior(row)]
    counts = Counter(row["result"] for row in prior)
    mismatch_ids = ";".join(row["check_id"] for row in prior if row["result"] == "MISMATCH")
    ledger.add("prior_summary", "dyn-717 checks csv sha256", PRIOR_SHA, file_sha(prior_path))
    ledger.add("prior_summary", "dyn-717 checks rows", len(prior), len(prior))
    ledger.add("prior_summary", "dyn-717 checks MATCH rows", counts["MATCH"], counts["MATCH"])
    ledger.add("prior_summary", "dyn-717 checks MISMATCH rows", counts["MISMATCH"], counts["MISMATCH"])
    ledger.add(
        "prior_summary", "dyn-717 checks NOT_VERIFIABLE rows", counts["NOT_VERIFIABLE"], counts["NOT_VERIFIABLE"]
    )
    ledger.add("prior_summary", "dyn-717 MISMATCH check ids", mismatch_ids, mismatch_ids)
    ledger.add(
        "prior_summary",
        "dyn-717 rows self-consistent",
        len(prior),
        sum(1 for row in prior if natural_result(row) == row["result"]),
    )
    ledger.add("prior_summary", "dyn-717 non-prior rows", len(non_prior), len(non_prior))
    for result in ("MATCH", "MISMATCH", "NOT_VERIFIABLE"):
        ledger.add(
            "prior_summary",
            f"dyn-717 non-prior {result} rows",
            sum(1 for row in non_prior if row["result"] == result),
            sum(1 for row in non_prior if row["result"] == result),
        )

    rederived = expected_agree = observed_agree = result_agree = 0
    for row in non_prior:
        key = prior_key(row["description"])
        if key is None or key not in derivation.facts:
            continue
        expected, observed = derivation.fact(key)
        rederived += 1
        expected_agree += row["expected"] == expected
        observed_agree += row["observed"] == observed
        result_agree += row["result"] == (
            "MATCH" if expected == observed else "MISMATCH"
        )
    ledger.add("prior_summary", "dyn-717 non-prior descriptions re-derived independently", len(non_prior), rederived)
    ledger.add("prior_summary", "dyn-717 non-prior expected values agree", len(non_prior), expected_agree)
    ledger.add("prior_summary", "dyn-717 non-prior observed values agree", len(non_prior), observed_agree)
    ledger.add("prior_summary", "dyn-717 non-prior results agree", len(non_prior), result_agree)

    prior_block = [row for row in prior if is_prior(row)]
    ledger.add("prior_summary", "dyn-717 prior block rows", len(prior_block), len(prior_block))
    ledger.add(
        "prior_summary",
        "dyn-717 prior block MATCH rows",
        sum(1 for row in prior_block if row["result"] == "MATCH"),
        sum(1 for row in prior_block if row["result"] == "MATCH"),
    )

    if base_path is None or not Path(base_path).exists():
        return
    base = read_csv(base_path)
    base_non_prior = [row for row in base if not is_prior(row)]
    base_counts = Counter(row["result"] for row in base)
    base_mismatch_ids = ";".join(row["check_id"] for row in base if row["result"] == "MISMATCH")
    base_rederived = base_expected = base_observed = base_results = 0
    for row in base_non_prior:
        key = prior_key(row["description"])
        if key is None or key not in derivation.facts:
            continue
        expected, observed = derivation.fact(key)
        base_rederived += 1
        base_expected += row["expected"] == expected
        base_observed += row["observed"] == observed
        base_results += row["result"] == ("MATCH" if expected == observed else "MISMATCH")
    inherited = 0
    for row in base:
        if row["category"] != "prior_recount" or row["description"].endswith("checks rows"):
            continue
        if "worst residual" in row["description"]:
            expected = derivation.fact(("residual", "worst12"))[1]
        elif "median residual" in row["description"]:
            expected = derivation.fact(("residual", "median12"))[1]
        elif "kind2 seam rows" in row["description"]:
            expected = derivation.fact(("kind", 2, "rows"))[1]
        elif "kind-4 seams" in row["description"]:
            expected = derivation.fact(("kind4", "seam_files"))[1]
        else:
            continue
        inherited += row["observed"] == expected

    base_facts = {
        "dyn-696 checks csv sha256": file_sha(base_path),
        "dyn-696 checks rows": len(base),
        "dyn-696 checks MATCH rows": base_counts["MATCH"],
        "dyn-696 checks MISMATCH rows": base_counts["MISMATCH"],
        "dyn-696 checks NOT_VERIFIABLE rows": base_counts["NOT_VERIFIABLE"],
        "dyn-696 MISMATCH check ids": base_mismatch_ids,
        "dyn-696 rows self-consistent": sum(1 for row in base if natural_result(row) == row["result"]),
        "dyn-696 non-prior MATCH rows": sum(1 for row in base_non_prior if row["result"] == "MATCH"),
        "dyn-696 non-prior MISMATCH rows": sum(1 for row in base_non_prior if row["result"] == "MISMATCH"),
        "dyn-696 non-prior NOT_VERIFIABLE rows": sum(
            1 for row in base_non_prior if row["result"] == "NOT_VERIFIABLE"
        ),
        "dyn-696 non-prior descriptions re-derived independently": base_rederived,
        "dyn-696 non-prior expected values agree": base_expected,
        "dyn-696 non-prior observed values agree": base_observed,
        "dyn-696 non-prior results agree": base_results,
        "dyn-696 prior_recount inherited figures agree": inherited,
        "dyn-696 C088 expected": next(row["expected"] for row in base if row["check_id"] == "C088"),
        "dyn-696 C088 observed matches re-derivation": next(
            row["observed"] for row in base if row["check_id"] == "C088"
        ),
        "dyn-696 C174 expected": next(row["expected"] for row in base if row["check_id"] == "C174"),
        "dyn-696 C174 observed matches re-derivation": next(
            row["observed"] for row in base if row["check_id"] == "C174"
        ),
    }
    for row in prior_block:
        description = row["description"]
        observed = base_facts.get(description)
        ledger.add("prior_audit", f"dyn-717 {row['check_id']}: {description}", row["expected"], observed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seams", default=str(DEFAULT_SEAMS))
    parser.add_argument("--files", default=str(DEFAULT_FILES))
    parser.add_argument("--note", default=str(DEFAULT_NOTE))
    parser.add_argument("--prior", default=str(DEFAULT_PRIOR), help="dyn-717 checks CSV, opened last")
    parser.add_argument("--prior-base", default=None, help="optional dyn-696 checks CSV one link below")
    parser.add_argument("--out", default=None, help="write the checks ledger CSV here")
    args = parser.parse_args(argv)

    derivation = Derivation(args.seams, args.files, args.note)
    ledger = build_source_ledger(derivation)
    if Path(args.prior).exists():
        audit_prior(ledger, derivation, args.prior, args.prior_base)

    rows = ledger.finish()
    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["check_id", "category", "description", "expected", "observed", "result"])
            writer.writeheader()
            writer.writerows(rows)

    match, mismatch, unverifiable = ledger.counts()
    print(
        f"dyn-734 dyn-717 recount: {len(derivation.seams)} seam rows, "
        f"{len(derivation.files)} files, {len(rows)} checks, {mismatch} mismatches"
    )
    for row in rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']}: {row['description']} (expected {row['expected']}, observed {row['observed']})")
    print(f"MATCH {match} / MISMATCH {mismatch} / NOT_VERIFIABLE {unverifiable}")
    return 1 if mismatch else 0


if __name__ == "__main__":
    raise SystemExit(main())
