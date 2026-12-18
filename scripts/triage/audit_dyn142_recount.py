#!/usr/bin/env python3
"""Independent recount audit of dyn-142 (L1 dev failures) and its dyn-154 join.

Recomputes every headline figure of ``docs/evidence/2026-12-12-dyn-142-l1-fails.md``
from the committed ``docs/evidence/data/dyn-142-l1-fails.csv``, joined against
``manifests/corpus-manifest.csv`` (dev frame) and the pinned fitness report
``fitness/reports/20261212T020324Z-9a461f.json`` named by the dyn-142 note, plus
the dyn-154 crash-repro join (``docs/evidence/data/dyn-154-l1-crash.csv``).
No corpus payload is read; no dyn-142/dyn-154 artifact is modified.

Exit code is 1 while any check mismatches. One intentional mismatch is
expected and documented in the dyn-178 note: dyn-142 cites
``src/catpart/header.py:46`` for the <32-byte guard, which no longer sits at
that line (dyn-154 already records the current frames).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from build_dyn806_n103_supersedes_dyn142_recounts import supersede, superseding_csv

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN142_CSV = DATA / "dyn-142-l1-fails.csv"
DYN142_MD = ROOT / "docs" / "evidence" / "2026-12-12-dyn-142-l1-fails.md"
DYN154_CSV = DATA / "dyn-154-l1-crash.csv"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
# N-103 (#802): the pre-N-103 checks CSV stays byte-identical; the audit writes
# dyn-806's superseding copy (build_dyn806_n103_supersedes_dyn142_recounts.py).
CHECKS_PRE_N103 = DATA / "dyn-178-dyn142-recount-checks.csv"
REPORT = ROOT / "fitness" / "reports" / "20261212T020324Z-9a461f.json"
HEADER_PY = ROOT / "src" / "catpart" / "header.py"
INVARIANTS_PY = ROOT / "src" / "catpart" / "fitness" / "invariants.py"

CRASH_SHA = "4097889236a2af26c293033feb964c4cf118c0224e0d063fec0a89e9d0569ef2"
CRASH_PATH = "templates/AssemblyTemplate.CATProduct"
CRASH_ERROR = "ValueError: not a CATIA V5 container: header needs 32 bytes, got 11"
NOTE_BASENAMES = {
    "230b0591fc55dd46bfd7f90300f20dcb0a0e1b2cb58467e1c4c7e7b323a0f719": "dummy.CATPart",
    CRASH_SHA: "AssemblyTemplate.CATProduct",
    "521f08e35ad8c141355130bbc7454360629f7119330a9992f0b788865bf58737": "fpb_assy_v3.CATPart",
    "6cab134d4405d3f8fb5f3af1fe4f06efb4d11b342c5136f42ed2d1ec1d974d23": "MyTextDocCheck.CATPart",
    "8046a05915207b5a51e12827d2617c204993f41996421aa0b17669a4e3585f8d": "fpb_assy_v3.CATProduct",
    "bafb33e5c3b05cf7e2e46a16ab2d7aa6f8b6cbffed30102cc3c4695d9f7fb9f9": "test_tolerence.CATPart",
}


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def esc(value: Any) -> str:
    return str(value).replace("\r", "\\r").replace("\n", "\\n")


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.n += 1
        cid = "C%03d" % self.n
        exp, obs = esc(expected), esc(observed)
        self.checks.append(
            {
                "check_id": cid,
                "category": category,
                "description": description,
                "expected": exp,
                "observed": obs,
                "result": "MATCH" if exp == obs else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(self.checks)


def first_line_containing(path: Path, needle: str) -> int:
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if needle in line:
            return i
    return -1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn142-csv", type=Path, default=DYN142_CSV)
    parser.add_argument("--dyn142-md", type=Path, default=DYN142_MD)
    parser.add_argument("--dyn154-csv", type=Path, default=DYN154_CSV)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument("--out", type=Path, default=superseding_csv(CHECKS_PRE_N103))
    args = parser.parse_args()

    audit = Audit()

    _h, dyn = read_csv(args.dyn142_csv)
    _h, man = read_csv(args.manifest)
    _h, d154 = read_csv(args.dyn154_csv)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    man_by = {r["sha256"]: r for r in man}
    rep_by = {f["sha256"]: f for f in report["files"]}

    # --- population / note headlines (report-derived) ---
    audit.add("population", "dyn-142 rows", 6, len(dyn))
    audit.add("population", "dyn-142 unique sha256", 6, len({r['sha256'] for r in dyn}))
    audit.add("population", "dyn-142 rows sorted by sha256", True,
              [r["sha256"] for r in dyn] == sorted(r["sha256"] for r in dyn))

    dev_files = [f for f in report["files"] if f.get("split") == "dev"]
    dev_clean = sum(1 for f in dev_files if f.get("classification") == "clean")
    audit.add("note_headline", "dev total (note title 6/1751)", 1751, len(dev_files))
    audit.add("note_headline", "dev clean (note: 1745 clean)", 1745, dev_clean)
    audit.add("note_headline", "dev non-clean == dyn-142 rows", 6, len(dev_files) - dev_clean)
    audit.add("note_headline", "dev L1 rate formatted 5dp", "0.99657",
              f"{dev_clean / len(dev_files):.5f}")
    audit.add("note_headline", "report splits.dev.files == recomputed dev files",
              len(dev_files), report["splits"]["dev"]["files"])
    audit.add("note_headline", "report splits.dev.clean == recomputed dev clean",
              dev_clean, report["splits"]["dev"]["clean"])
    audit.add("note_headline", "report run_id", "20261212T020324Z-9a461f", report.get("run_id", ""))

    # --- classification counts ---
    cls = Counter(r["classification"] for r in dyn)
    audit.add("classification", "missing-invariant count", 5, cls.get("missing-invariant", 0))
    audit.add("classification", "crash count", 1, cls.get("crash", 0))
    audit.add("classification", "report dev missing-invariant == dyn-142",
              cls.get("missing-invariant", 0),
              sum(1 for f in dev_files if f.get("classification") == "missing-invariant"))
    audit.add("classification", "report dev crash == dyn-142",
              cls.get("crash", 0),
              sum(1 for f in dev_files if f.get("classification") == "crash"))
    audit.add("classification", "rows >=32 bytes (missing-invariant)", 5,
              sum(1 for r in dyn if int(r["size_bytes"]) >= 32))
    audit.add("classification", "rows <32 bytes (crash)", 1,
              sum(1 for r in dyn if int(r["size_bytes"]) < 32))
    audit.add("classification", "kind not-a-catpart count", 5,
              sum(1 for r in dyn if r["kind"] == "not-a-catpart"))
    audit.add("classification", "kind empty count (crash row)", 1,
              sum(1 for r in dyn if r["kind"] == ""))

    # --- shared fields ---
    audit.add("shared_fields", "magic_ok=no count", 6,
              sum(1 for r in dyn if r["magic_ok"] == "no"))
    audit.add("shared_fields", "disposition honest-limit count", 6,
              sum(1 for r in dyn if r["disposition"] == "honest-limit"))
    audit.add("shared_fields", "root_cause non-catia-container count", 6,
              sum(1 for r in dyn if r["root_cause"] == "non-catia-container (magic != V5_CFV2)"))
    audit.add("shared_fields", "defect_candidate invariants.py:139 count", 5,
              sum(1 for r in dyn if "invariants.py:139" in r["defect_candidate"]))
    audit.add("shared_fields", "defect_candidate header.py:46 count (dyn-142 CSV text)", 1,
              sum(1 for r in dyn if "header.py:46" in r["defect_candidate"]))

    # --- note table (sha prefixes / sizes / magics, in csv=note order) ---
    audit.add("note_table", "sha256 prefixes in order",
              "230b0591fc55;4097889236a2;521f08e35ad8;6cab134d4405;8046a0591520;bafb33e5c3b0",
              ";".join(r["sha256"][:12] for r in dyn))
    audit.add("note_table", "sizes in order", "35;11;528;40;464;224643",
              ";".join(r["size_bytes"] for r in dyn))
    audit.add("note_table", "magics in order (newlines escaped)",
              "bootstra;placehol;# CATIA ;It is a ;# CATIA ;\\n\\n\\n\\n\\n\\n<!",
              ";".join(r["magic"] for r in dyn))
    audit.add("note_table", "no measured magic is V5_CFV2", True,
              all(r["magic"] != "V5_CFV2" for r in dyn))

    # --- manifest frame ---
    dev_man = [r for r in man if r["split"] == "dev"]
    dev_no = sorted(r["sha256"] for r in dev_man if r["magic_ok"] == "no")
    all_no = sorted(r["sha256"] for r in man if r["magic_ok"] == "no")
    dyn_shas = sorted(r["sha256"] for r in dyn)
    rep_nonclean = sorted(f["sha256"] for f in dev_files if f.get("classification") != "clean")
    audit.add("manifest_frame", "manifest dev rows", 1751, len(dev_man))
    audit.add("manifest_frame", "manifest dev magic_ok=yes", 1745,
              sum(1 for r in dev_man if r["magic_ok"] == "yes"))
    audit.add("manifest_frame", "manifest dev magic_ok=no", 6, len(dev_no))
    audit.add("manifest_frame", "manifest-wide magic_ok=yes (note: 1818)", 1818,
              sum(1 for r in man if r["magic_ok"] == "yes"))
    audit.add("manifest_frame", "manifest-wide magic_ok=no", 6, len(all_no))
    audit.add("manifest_frame", "manifest-wide total rows", 1824, len(man))
    audit.add("manifest_frame", "dyn-142 sha set == manifest dev magic_ok=no set",
              ";".join(dyn_shas), ";".join(dev_no))
    audit.add("manifest_frame", "dyn-142 sha set == manifest-wide magic_ok=no set",
              ";".join(dyn_shas), ";".join(all_no))
    audit.add("manifest_frame", "dyn-142 sha set == report dev non-clean set",
              ";".join(dyn_shas), ";".join(rep_nonclean))
    audit.add("manifest_frame", "manifest dev magic_no set == report dev non-clean set",
              ";".join(dev_no), ";".join(rep_nonclean))

    # --- per-row joins ---
    for r in dyn:
        p = r["sha256"][:12]
        m = man_by.get(r["sha256"], {})
        f = rep_by.get(r["sha256"], {})
        audit.add("per_row_manifest", f"{p} manifest split", "dev", m.get("split", ""))
        audit.add("per_row_manifest", f"{p} manifest magic_ok", "no", m.get("magic_ok", ""))
        audit.add("per_row_manifest", f"{p} manifest size == dyn size",
                  r["size_bytes"], m.get("size_bytes", ""))
        audit.add("per_row_manifest", f"{p} manifest path == dyn path",
                  r["path"], m.get("path", ""))
        audit.add("per_row_manifest", f"{p} manifest local_path == dyn local_path",
                  r["local_path"], m.get("local_path", ""))
        audit.add("per_row_report", f"{p} report classification == dyn",
                  r["classification"], f.get("classification", ""))
        audit.add("per_row_report", f"{p} report path == dyn path",
                  r["path"], f.get("path", ""))
        audit.add("per_row_report", f"{p} report error == dyn error",
                  r["error"], f.get("error") or "")
        audit.add("per_row_report", f"{p} report split", "dev", f.get("split", ""))
        derived = "crash" if int(r["size_bytes"]) < 32 else "missing-invariant"
        audit.add("per_row_class_derivation", f"{p} size-derived class == dyn class",
                  r["classification"], derived)
        audit.add("per_row_class_derivation", f"{p} header_dword present iff >=32B",
                  r["classification"] == "missing-invariant", r["header_dword"] != "")
        audit.add("note_table", f"{p} dyn path endswith note-table basename",
                  NOTE_BASENAMES.get(r["sha256"], ""), r["path"].rsplit("/", 1)[-1])
        if r["classification"] == "missing-invariant":
            audit.add("per_row_error_shape", f"{p} error names header-dword-below-file-size",
                      True, r["error"].startswith("header-dword-below-file-size:"))
            audit.add("per_row_error_shape", f"{p} error names its header_dword",
                      True, f"header_dword {r['header_dword']} is not below file_size {r['size_bytes']}" in r["error"])
        else:
            audit.add("per_row_error_shape", f"{p} crash error exact", CRASH_ERROR, r["error"])

    # --- dyn-154 join ---
    crash_rows = [r for r in dyn if r["classification"] == "crash"]
    audit.add("dyn154_join", "dyn-154 rows", 1, len(d154))
    audit.add("dyn154_join", "sole dyn-142 crash count", 1, len(crash_rows))
    if crash_rows and d154:
        c, d = crash_rows[0], d154[0]
        audit.add("dyn154_join", "dyn-154 sha == dyn-142 crash sha", c["sha256"], d["sha256"])
        audit.add("dyn154_join", "dyn-154 sha is the 4097889236a2… stub", CRASH_SHA, d["sha256"])
        audit.add("dyn154_join", "crash path", CRASH_PATH, c["path"])
        audit.add("dyn154_join", "dyn-154 path == dyn-142 crash path", c["path"], d["path"])
        audit.add("dyn154_join", "dyn-154 classification == dyn-142 crash class",
                  c["classification"], d["classification"])
        audit.add("dyn154_join", "dyn-154 error == dyn-142 crash error", c["error"], d["error"])
        audit.add("dyn154_join", "dyn-154 size == dyn-142 crash size", c["size_bytes"], d["size_bytes"])
        audit.add("dyn154_join", "dyn-154 magic_prefix == dyn-142 crash magic",
                  c["magic"], d["magic_prefix"])
        audit.add("dyn154_join", "dyn-154 repro_bytes", "placeholder", d["repro_bytes"])
        audit.add("dyn154_join", "sha256(b'placeholder') == crash sha",
                  c["sha256"], hashlib.sha256(b"placeholder").hexdigest())
        audit.add("dyn154_join", "len(b'placeholder') == crash size", c["size_bytes"], len(b"placeholder"))
        audit.add("dyn154_join", "dyn-154 disposition == dyn-142 crash disposition",
                  c["disposition"], d["disposition"])
        audit.add("dyn154_join", "dyn-154 root_cause exact (dyn-142 root cause + stub suffix)",
                  "non-catia-container (magic != V5_CFV2; 11-byte placeholder stub)",
                  d["root_cause"])
        audit.add("dyn154_join", "dyn-154 raising_frames cites cli.py:76",
                  True, "src/catpart/cli.py:76" in d["raising_frames"])
        audit.add("dyn154_join", "dyn-154 raising_frames cites header.py:70",
                  True, "src/catpart/header.py:70" in d["raising_frames"])
        audit.add("dyn154_join", "dyn-154 raising_frames cites runner.py:261",
                  True, "src/catpart/fitness/runner.py:261" in d["raising_frames"])

    # --- source citations (one expected mismatch, documented by dyn-154) ---
    audit.add("source_citation", "invariants first entry line == dyn-142:139", 139,
              first_line_containing(INVARIANTS_PY, '"header-dword-below-file-size", _header_dword_below_file_size'))
    audit.add("source_citation", "header.py guard line == dyn-142 CSV citation (stale; see dyn-154)", 46,
              first_line_containing(HEADER_PY, "header needs {HEADER_SIZE} bytes"))
    audit.add("source_citation", "invariants docstring states 1818 magic-verified files",
              True, "all 1818" in INVARIANTS_PY.read_text(encoding="utf-8"))

    # --- dyn-142 note text headlines present verbatim ---
    note = args.dyn142_md.read_text(encoding="utf-8") if args.dyn142_md.is_file() else ""
    for needle in ("(6/1751)", "1745 clean / 1751 total", "0.99657", "1818/1818",
                   "4097889236a2", "templates/AssemblyTemplate.CATProduct", "11 B"):
        audit.add("note_text", f"dyn-142 note contains {needle!r}", True, needle in note)

    audit.checks = supersede(audit.checks, CHECKS_PRE_N103)
    audit.write(args.out)
    print("dyn-142 recount audit: %d dyn rows, %d checks, %d mismatches"
          % (len(dyn), len(audit.checks), len(audit.failures)))
    print("output: %s" % args.out)
    if audit.failures:
        print("MISMATCHES:")
        for c in audit.failures:
            print("  %s %s: %s expected=%s observed=%s"
                  % (c["check_id"], c["category"], c["description"], c["expected"], c["observed"]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
