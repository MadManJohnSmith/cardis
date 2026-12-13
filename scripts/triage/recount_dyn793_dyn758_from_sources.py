#!/usr/bin/env python3
"""dyn-793: independent recount of dyn-758, re-derived from source rows.

Every observed value is recomputed from the dyn-129 census rows and the
dyn-151 part/block/summary rows: part verdicts, strongest evidence
classes and primitive tokens are re-applied from numeric cells, block
evidence text and container families are rebuilt from block rows, and
the 30 dyn-151 summary rows are reconstructed from parts and blocks.
No dyn-758 aggregate feeds an observed value: its checks CSV is loaded
only as the expected side, after every observed value exists, and only
when its raw bytes hash to the anchor bb1be79c...eeb6e8.

The dyn-758 CSV is read from ``origin/fleet/dyn-758-dyn742-recount``
with ``git show`` (a committed local copy under the same anchor is the
fallback once it merges).

Committed CSVs only: no corpus, no STEP, no runtime JSONL, no held-out
v2. Default mode writes the output CSV; --check verifies it.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
CENSUS = DATA / "dyn-129-census.csv"
PARTS = DATA / "dyn-151-store-probes.csv"
BLOCKS = DATA / "dyn-151-store-probes-blocks.csv"
SUMMARY = DATA / "dyn-151-store-probes-summary.csv"
OUTPUT = DATA / "dyn-793-dyn758-recount-checks.csv"
DY758_LOCAL = DATA / "dyn-758-dyn742-recount-checks.csv"
DY758_REF = "origin/fleet/dyn-758-dyn742-recount"
DY758_HEAD = "639b7071"  # reviewed head of that branch; the remote ref may be pruned after merge
DY758_PATH = "docs/evidence/data/dyn-758-dyn742-recount-checks.csv"
ANCHOR = "bb1be79cb36f268a318038d935b655abe9c2287fbc0ab4edb6f1c5e901eeb6e8"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]

FRAME = ("store-ausente", "no-e5-geometry")
DECIDING = ("pool_groups", "vrec_hits", "node_records", "bag_tokens")
RECOVERABLE = "store-recuperable-con-evidencia"
PROBED = "probado-sin-geometria"
FAMILIES = {"CATStdCont": "stdcont", "CATXDocLinkCont": "xdoclink", "CATSeeBodyCont": "seebody"}
# Primitive token: (part/block column, token, minimum count). Order is
# the order the tokens are joined in evidence_sources/evidence.
PRIMITIVES = (
    ("pool_groups", "pool", 1),
    ("vrec_hits", "vrec", 1),
    ("point_run", "points", 3),
    ("node_records", "nodes", 1),
    ("bag_tokens", "bag", 1),
)
# Strongest evidence ladder: first positive column wins.
LADDER = (
    ("pool_groups", "pool"),
    ("vrec_hits", "vertex-records"),
    ("node_records", "topology"),
    ("bag_tokens", "bag-rep"),
)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def part_signals(part: dict[str, str]) -> tuple[str, str, list[str]]:
    """Re-apply verdict, strongest class and primitive tokens from numeric cells."""
    tokens = [token for col, token, low in PRIMITIVES if int(part[col]) >= low]
    verdict = RECOVERABLE if any(int(part[col]) > 0 for col in DECIDING) else PROBED
    strongest = "point-run" if int(part["point_run"]) >= 3 else "none"
    for col, label in LADDER:
        if int(part[col]) > 0:
            strongest = label
            break
    return verdict, strongest, tokens


def block_evidence(block: dict[str, str]) -> str:
    return ";".join(f"{token}:{block[col]}" for col, token, low in PRIMITIVES if int(block[col]) >= low)


class Recount:
    """Re-derives every dyn-758 check from the dyn-129/dyn-151 rows."""

    def __init__(self) -> None:
        self.census = read_csv(CENSUS)
        self.parts = read_csv(PARTS)
        self.blocks = read_csv(BLOCKS)
        self.summary = read_csv(SUMMARY)
        self.census_by_hash = {row["sha256"]: row for row in self.census}
        self.frame = [row for row in self.census if row["disposition"] in FRAME]
        self.signals = {part["sha256"]: part_signals(part) for part in self.parts}
        self.blocks_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
        self.located_by_part: dict[str, list[dict[str, str]]] = defaultdict(list)
        for block in self.blocks:
            self.blocks_by_part[block["sha256"]].append(block)
            if block["outcome"] == "located":
                self.located_by_part[block["sha256"]].append(block)
        self.located = [block for block in self.blocks if block["outcome"] == "located"]
        self.observed: dict[tuple[str, str], str] = {}

    def record(self, category: str, description: str, value: object) -> None:
        self.observed[(category, description)] = str(value)

    def record_offenders(self, category: str, description: str, offenders: list[str]) -> None:
        if offenders:
            self.record(category, description, f"{len(offenders)} offenders: {'; '.join(offenders[:3])}")
        else:
            self.record(category, description, "0 offenders")

    def collect(self) -> dict[tuple[str, str], str]:
        self.check_file_hashes()
        self.check_frame()
        self.check_verdicts()
        self.check_blocks()
        self.check_cross_consistency()
        self.check_spans()
        self.check_union()
        self.check_palmdown()
        self.check_note_prose()
        self.check_summary()
        return self.observed

    def check_file_hashes(self) -> None:
        for label, path in (
            ("dyn-129 census csv", CENSUS),
            ("dyn-151 parts csv", PARTS),
            ("dyn-151 blocks csv", BLOCKS),
            ("dyn-151 summary csv", SUMMARY),
        ):
            self.record("file_hash", label + " sha256", sha256_file(path))

    def check_frame(self) -> None:
        frame, parts = self.frame, self.parts
        frame_hashes = [row["sha256"] for row in frame]
        part_hashes = [part["sha256"] for part in parts]
        self.record("frame", "frame parts", len(frame))
        self.record("frame", "frame no-e5-geometry", sum(r["disposition"] == "no-e5-geometry" for r in frame))
        self.record("frame", "frame store-ausente", sum(r["disposition"] == "store-ausente" for r in frame))
        self.record("frame", "frame unique sha256", len(set(frame_hashes)))
        self.record("frame", "frame sha256 ascending", yes_no(frame_hashes == sorted(frame_hashes)))
        self.record("frame", "parts sha256 equals frame set", yes_no(set(part_hashes) == set(frame_hashes)))
        self.record("frame", "parts sha256 ascending in file order", yes_no(part_hashes == sorted(part_hashes)))
        ranks = [int(part["sample_rank"]) for part in parts]
        self.record("frame", "sample_rank sequence", "0..45" if ranks == list(range(len(parts))) else "other")
        self.record("frame", "frame rows with split dev", sum(row["split"] == "dev" for row in frame))

        mismatched: list[str] = []
        for part in parts:
            source = self.census_by_hash.get(part["sha256"])
            if source is None:
                mismatched.append(part["path"])
                continue
            for col in ("path", "disposition", "error_class", "kind", "split"):
                if part[col] != source[col]:
                    mismatched.append(part["path"] + ":" + col)
        self.record_offenders("frame", "part fields match census row", mismatched)

        absent = [row for row in frame if row["disposition"] == "store-ausente"]
        self.record(
            "frame",
            "store-ausente with E5 records and no linked body (corrected note)",
            sum(int(row["e5_records"]) > 0 and int(row["e5_linked_bodies"]) == 0 for row in absent),
        )
        self.record("frame", "store-ausente with a linked E5 body",
                    sum(int(row["e5_linked_bodies"]) > 0 for row in absent))
        self.record(
            "frame",
            "no-e5-geometry rows with zero E5 records",
            sum(row["disposition"] == "no-e5-geometry" and int(row["e5_records"]) == 0 for row in frame),
        )

    def check_verdicts(self) -> None:
        parts, signals = self.parts, self.signals
        self.record_offenders(
            "verdict",
            "verdict recomputed from deciding primitives",
            [p["path"] for p in parts if p["verdict"] != signals[p["sha256"]][0]],
        )
        self.record_offenders(
            "evidence_class",
            "evidence_class recomputed from part totals",
            [p["path"] for p in parts if p["evidence_class"] != signals[p["sha256"]][1]],
        )
        self.record_offenders(
            "evidence_class",
            "evidence_sources recomputed from part totals",
            [p["path"] for p in parts if p["evidence_sources"] != ";".join(signals[p["sha256"]][2])],
        )

        verdicts = Counter(signals[p["sha256"]][0] for p in parts)
        pairs = Counter((p["disposition"], signals[p["sha256"]][0]) for p in parts)
        self.record("verdict", "store-recuperable-con-evidencia parts", verdicts[RECOVERABLE])
        self.record("verdict", "probado-sin-geometria parts", verdicts[PROBED])
        self.record("verdict", "verdict labels present", len(verdicts))
        for disposition in FRAME:
            self.record("verdict", disposition + " recoverable", pairs[(disposition, RECOVERABLE)])
            self.record("verdict", disposition + " probado", pairs[(disposition, PROBED)])

        classes = Counter(signals[p["sha256"]][1] for p in parts)
        for label in ("pool", "vertex-records", "topology", "bag-rep", "point-run", "none"):
            self.record("evidence_class", "strongest class " + label, classes[label])
        self.record("evidence_class", "evidence classes sum to frame", sum(classes.values()))

        for suffix, col, low in (
            ("pool primitive", "pool_groups", 1),
            ("vertex-record primitive", "vrec_hits", 1),
            ("node-record primitive", "node_records", 1),
            ("point-run primitive (>=3)", "point_run", 3),
            ("bag-rep primitive", "bag_tokens", 1),
        ):
            self.record("evidence_total", "parts with " + suffix, sum(int(p[col]) >= low for p in parts))
        for col in DECIDING:
            self.record("evidence_total", col + " part-union total", sum(int(p[col]) for p in parts))
        self.record("evidence_total", "point_run max over parts", max(int(p["point_run"]) for p in parts))

    def check_blocks(self) -> None:
        blocks, located = self.blocks, self.located
        outcomes = Counter(block["outcome"] for block in blocks)
        self.record("block", "block rows", len(blocks))
        self.record("block", "located blocks", len(located))
        self.record("block", "blocks without a store (none)", outcomes["none"])
        self.record("block", "malformed blocks", outcomes["malformed"])
        self.record("block", "part spans_malformed sum", sum(int(p["spans_malformed"]) for p in self.parts))
        self.record("block", "located CATStdCont", sum(b["block_name"] == "CATStdCont" for b in located))
        self.record("block", "located CATBRepModeContainer",
                    sum(b["block_name"] == "CATBRepModeContainer" for b in located))
        self.record("block", "located CATStdCont shipped",
                    sum(b["block_name"] == "CATStdCont" and b["tail_law"] == "shipped" for b in located))
        self.record("block", "located CATStdCont padded",
                    sum(b["block_name"] == "CATStdCont" and b["tail_law"] == "padded" for b in located))
        self.record("block", "located CATBRepModeContainer padded",
                    sum(b["block_name"] == "CATBRepModeContainer" and b["tail_law"] == "padded" for b in located))
        self.record("block", "parts with a CATSeeBodyCont block",
                    len({b["sha256"] for b in blocks if b["block_name"] == "CATSeeBodyCont"}))
        self.record("block", "parts with a CATXDocLinkCont block",
                    len({b["sha256"] for b in blocks if b["block_name"] == "CATXDocLinkCont"}))
        self.record("block", "located CATSeeBodyCont stores",
                    sum(b["block_name"] == "CATSeeBodyCont" for b in located))
        self.record("block", "located CATXDocLinkCont stores",
                    sum(b["block_name"] == "CATXDocLinkCont" for b in located))
        self.record("block", "located blocks elsewhere (other names)",
                    sum(b["block_name"] not in ("CATStdCont", "CATBRepModeContainer") for b in located))

    def check_cross_consistency(self) -> None:
        parts, blocks = self.parts, self.blocks
        bad_count, bad_names, bad_family, bad_interval, bad_text, bad_size = [], [], [], [], [], []
        for part in parts:
            own = self.blocks_by_part.get(part["sha256"], [])
            if len(own) != int(part["n_blocks"]) or len(own) != int(part["blocks_probed"]):
                bad_count.append(part["path"])
            declared = [name for name in part["block_names"].split(";") if name]
            if Counter(b["block_name"] for b in own) != Counter(declared):
                bad_names.append(part["path"])
            for block in own:
                tag = part["path"] + ":" + block["block_start"]
                if block["container_family"] != FAMILIES.get(block["block_name"], "other-container"):
                    bad_family.append(tag)
                if block_evidence(block) != block["evidence"]:
                    bad_text.append(tag)
                if block["outcome"] == "located":
                    start, lo, hi = int(block["block_start"]), int(block["body_lo"]), int(block["body_hi"])
                    if not start <= lo < hi <= start + int(block["region_bytes"]):
                        bad_interval.append(tag)
                    if int(block["body_bytes"]) != hi - lo:
                        bad_size.append(tag)
        self.record_offenders("cross_consistency", "part block count equals block rows", bad_count)
        self.record_offenders("cross_consistency", "part block_names equals block rows", bad_names)
        self.record_offenders("cross_consistency", "block container_family mapping", bad_family)
        self.record_offenders("cross_consistency", "located body interval inside block region", bad_interval)
        self.record_offenders("cross_consistency", "block evidence text from numeric cells", bad_text)
        self.record_offenders("cross_consistency", "block body_bytes equals body_hi-body_lo", bad_size)
        self.record("cross_consistency", "block sha256 keys outside parts",
                    len({b["sha256"] for b in blocks} - {p["sha256"] for p in parts}))
        keys = [(b["sha256"], b["block_start"]) for b in blocks]
        self.record("cross_consistency", "duplicate (sha256, block_start) block keys",
                    len(keys) - len(set(keys)))

        bad_spans = []
        for part in parts:
            total = (len(self.located_by_part.get(part["sha256"], []))
                     + int(part["self_named_spans"])
                     + int(part["outer_tail_shipped"])
                     + int(part["outer_tail_trimmed"]))
            if total != int(part["spans_located"]):
                bad_spans.append(part["path"])
        self.record_offenders("cross_consistency", "spans_located equals located+self-named+outer", bad_spans)

    def check_spans(self) -> None:
        parts = self.parts
        self.record("span", "parts carrying a self-named span",
                    sum(int(p["self_named_spans"]) > 0 for p in parts))
        self.record("span", "self-named spans total", sum(int(p["self_named_spans"]) for p in parts))
        self.record("span", "outer wrapper shipped parts", sum(int(p["outer_tail_shipped"]) for p in parts))
        self.record("span", "outer wrapper trimmed parts", sum(int(p["outer_tail_trimmed"]) for p in parts))
        self.record("span", "spans_located total over parts", sum(int(p["spans_located"]) for p in parts))

    def check_union(self) -> None:
        parts, signals = self.parts, self.signals
        overlapping, below = [], []
        for part in parts:
            own = self.located_by_part.get(part["sha256"], [])
            spans = sorted((int(b["body_lo"]), int(b["body_hi"])) for b in own)
            if any(spans[i][1] > spans[i + 1][0] for i in range(len(spans) - 1)):
                overlapping.append(part["path"])
            for col in DECIDING:
                if int(part[col]) < sum(int(b[col]) for b in own):
                    below.append(part["path"] + ":" + col)
            if int(part["point_run"]) < max((int(b["point_run"]) for b in own), default=0):
                below.append(part["path"] + ":point_run")
        self.record_offenders("union", "located block spans disjoint per part", overlapping)
        self.record_offenders("union", "part union totals at least located-block sums", below)

        located_hashes = {b["sha256"] for b in self.located}
        self.record("union", "parts with a located block", len(located_hashes))
        self.record("union", "parts with more than one located block",
                    sum(len(v) > 1 for v in self.located_by_part.values()))
        self.record("union", "recoverable parts without a located block",
                    sum(p["sha256"] not in located_hashes and signals[p["sha256"]][0] == RECOVERABLE for p in parts))
        self.record("union", "probado parts without a located block",
                    sum(p["sha256"] not in located_hashes and signals[p["sha256"]][0] == PROBED for p in parts))
        self.record_offenders(
            "union",
            "recoverable parts without located block are outer:trimmed only",
            [p["path"] for p in parts if p["sha256"] not in located_hashes
             and signals[p["sha256"]][0] == RECOVERABLE and p["located_sources"] != "outer:trimmed"],
        )
        bare = [p for p in parts if signals[p["sha256"]][1] == "none"]
        self.record("union", "no-evidence (none) parts", len(bare))
        self.record_offenders(
            "union",
            "no-evidence parts are outer:trimmed only",
            [p["path"] for p in bare if p["located_sources"] != "outer:trimmed" or int(p["spans_located"]) != 1],
        )
        for col in DECIDING:
            self.record("union", "located-block sum " + col, sum(int(b[col]) for b in self.located))
        self.record("union", "located-block point_run max",
                    max((int(b["point_run"]) for b in self.located), default=0))

    def check_palmdown(self) -> None:
        palm = next((p for p in self.parts if p["path"] == "model/PalmDown5motors2.CATPart"), None)
        self.record("palmdown", "PalmDown5motors2 in frame", yes_no(palm is not None))
        if palm is None:
            return
        std_blocks = [b for b in self.located_by_part.get(palm["sha256"], []) if b["block_name"] == "CATStdCont"]
        block = std_blocks[0] if std_blocks else None
        census = self.census_by_hash[palm["sha256"]]
        self.record("palmdown", "PalmDown5motors2 disposition", palm["disposition"])
        self.record("palmdown", "PalmDown5motors2 census failed_check", census["failed_check"])
        self.record("palmdown", "PalmDown5motors2 census e5_records", int(census["e5_records"]))
        self.record("palmdown", "PalmDown5motors2 verdict", self.signals[palm["sha256"]][0])
        self.record("palmdown", "PalmDown5motors2 has located CATStdCont", yes_no(block is not None))
        if block is not None:
            self.record("palmdown", "PalmDown5motors2 tail law", block["tail_law"])
            self.record("palmdown", "PalmDown5motors2 block pool_groups", int(block["pool_groups"]))
            self.record("palmdown", "PalmDown5motors2 block vrec_hits", int(block["vrec_hits"]))
            self.record("palmdown", "PalmDown5motors2 block node_records", int(block["node_records"]))
            self.record("palmdown", "PalmDown5motors2 block point_run", int(block["point_run"]))
            self.record("palmdown", "PalmDown5motors2 block-to-union vrec delta",
                        int(palm["vrec_hits"]) - int(block["vrec_hits"]))
        for col in ("pool_groups", "vrec_hits", "node_records", "point_run"):
            self.record("palmdown", "PalmDown5motors2 union " + col, int(palm[col]))

    def check_note_prose(self) -> None:
        parts, signals = self.parts, self.signals
        points_only = [p for p in parts if signals[p["sha256"]][1] == "point-run"]
        self.record("note_prose", "point-run-only parts", len(points_only))
        self.record("note_prose", "point-run-only parts stay probado",
                    sum(signals[p["sha256"]][0] == PROBED for p in points_only))
        if points_only:
            peak = max(points_only, key=lambda p: int(p["point_run"]))
            self.record("note_prose", "point-run-only max run", int(peak["point_run"]))
            self.record("note_prose", "point-run-only max part mentions CAAMaiUdfForMfgHoleInstance",
                        yes_no("CAAMaiUdfForMfgHoleInstance" in peak["path"]))
        bag_only = [p for p in parts if signals[p["sha256"]][1] == "bag-rep"]
        self.record("note_prose", "bag-rep-only parts", len(bag_only))
        self.record("note_prose", "bag-rep-only basenames",
                    ",".join(sorted(p["path"].rsplit("/", 1)[-1] for p in bag_only)))
        wt = [p for p in parts if "WT15x54" in p["path"] or "WT18x179.5" in p["path"]]
        self.record("note_prose", "WT15x54/WT18x179.5 parts", len(wt))
        self.record_offenders(
            "note_prose",
            "WT family: vrec>0, node_records=13, pool=0",
            [p["path"] for p in wt
             if int(p["vrec_hits"]) == 0 or int(p["node_records"]) != 13 or int(p["pool_groups"]) != 0],
        )
        non_std = [b for b in self.located if b["block_name"] != "CATStdCont"]
        self.record("note_prose", "non-CATStdCont located blocks", len(non_std))
        if non_std:
            sole = non_std[0]
            self.record("note_prose", "non-CATStdCont block name", sole["block_name"])
            self.record("note_prose", "non-CATStdCont part path", sole["path"])
            self.record("note_prose", "non-CATStdCont tail law", sole["tail_law"])
            self.record("note_prose", "non-CATStdCont node_records", int(sole["node_records"]))
            self.record("note_prose", "non-CATStdCont pool and vrec both zero",
                        yes_no(int(sole["pool_groups"]) == 0 and int(sole["vrec_hits"]) == 0))

    def check_summary(self) -> None:
        parts = self.parts
        rebuilt: dict[tuple[str, str], tuple[str, str]] = {}

        def emit(section: str, key: str, count: object, note: str = "") -> None:
            rebuilt[(section, key)] = (str(count), note)

        emit("frame", "parts", len(parts),
             "dyn-129 store-ausente + no-e5-geometry, sha256-sorted (full frame >= 30)")
        for key, qty in sorted(Counter(p["disposition"] for p in parts).items()):
            emit("frame_disposition", key, qty)
        verdicts = Counter(self.signals[p["sha256"]][0] for p in parts)
        for key, qty in sorted(verdicts.items()):
            emit("verdict", key, qty)
        pairs = Counter((p["disposition"], self.signals[p["sha256"]][0]) for p in parts)
        for (disposition, verdict), qty in sorted(pairs.items()):
            emit("disposition_verdict", disposition + "|" + verdict, qty)
        tokens: Counter[str] = Counter()
        for part in parts:
            tokens.update(self.signals[part["sha256"]][2])
        for key, qty in sorted(tokens.items()):
            emit("evidence_parts", key, qty, "parts with this primitive")
        classes = Counter(self.signals[p["sha256"]][1] for p in parts)
        for key, qty in sorted(classes.items()):
            emit("evidence_class", key, qty, "strongest evidence per part")
        for key, qty in sorted(Counter(b["outcome"] for b in self.blocks).items()):
            emit("block_outcome", key, qty)
        for key, qty in sorted(Counter(FAMILIES.get(b["block_name"], "other-container")
                                      for b in self.located).items()):
            emit("located_container", key, qty)
        emit("block_total", "probed", len(self.blocks))
        for col in DECIDING:
            emit("evidence_total", col, sum(int(p[col]) for p in parts))
        emit("evidence_total", "point_run_max", max(int(p["point_run"]) for p in parts))

        self.record("summary", "committed summary rows", len(self.summary))
        with SUMMARY.open(newline="", encoding="utf-8") as handle:
            self.record("summary", "summary header", ",".join(next(csv.reader(handle))))
        self.record("summary", "rebuilt summary rows", len(rebuilt))
        misses = 0
        for row in self.summary:
            count, note = rebuilt.get((row["section"], row["key"]), ("<missing>", "<missing>"))
            text = count + "|" + note
            self.record("summary", "summary row " + row["section"] + "|" + row["key"], text)
            if text != row["count"] + "|" + row["note"]:
                misses += 1
        self.record("summary", "summary rows not reproduced", misses)


def load_expected() -> list[dict[str, str]]:
    """Load the dyn-758 checks CSV as expected side, anchor checked on raw bytes first."""
    candidates: list[tuple[str, bytes]] = []
    for label, revision in (("origin branch", DY758_REF), ("origin branch head", DY758_HEAD)):
        proc = subprocess.run(
            ["git", "show", f"{revision}:{DY758_PATH}"],
            cwd=ROOT,
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            candidates.append((label, proc.stdout))
    if DY758_LOCAL.exists():
        candidates.append(("local copy", DY758_LOCAL.read_bytes()))
    for label, raw in candidates:
        if hashlib.sha256(raw).hexdigest() != ANCHOR:
            raise SystemExit(f"anchor sha256 mismatch on the dyn-758 checks CSV ({label}); refusing to parse")
        return list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
    raise SystemExit("no dyn-758 checks CSV available (origin branch and local copy both missing)")


def build_records() -> tuple[list[dict[str, str]], tuple[int, int, int, int, int]]:
    recount = Recount()
    observed = recount.collect()
    records = []
    for expected in load_expected():
        got = observed.get((expected["category"], expected["description"]), "<missing>")
        records.append({
            "check_id": expected["check_id"],
            "category": expected["category"],
            "description": expected["description"],
            "expected": expected["expected"],
            "observed": got,
            "result": "MATCH" if got == expected["expected"] else "MISMATCH",
        })
    verdicts = Counter(recount.signals[p["sha256"]][0] for p in recount.parts)
    headcounts = (
        len(recount.parts),
        verdicts[RECOVERABLE],
        verdicts[PROBED],
        len(recount.blocks),
        len(recount.located),
    )
    return records, headcounts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true",
                        help="recompute in memory and compare against the committed --out")
    args = parser.parse_args(argv)
    records, (n_parts, n_recoverable, n_probed, n_blocks, n_located) = build_records()
    bad = [record for record in records if record["result"] != "MATCH"]
    if args.check:
        if read_csv(args.out) != records:
            print(f"check: committed {args.out} differs from recomputation", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    print(f"checks={len(records)} matches={len(records) - len(bad)} mismatches={len(bad)}")
    print(f"parts={n_parts} recoverable={n_recoverable} probado={n_probed} "
          f"blocks={n_blocks} located={n_located}")
    for record in bad:
        print(f"MISMATCH {record['check_id']} {record['category']}: {record['description']} "
              f"expected={record['expected']} observed={record['observed']}", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
