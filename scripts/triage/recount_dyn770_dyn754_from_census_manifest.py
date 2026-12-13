#!/usr/bin/env python3
"""dyn-770: independent recount of dyn-754's recount of dyn-736.

Every figure is re-derived from the same three committed CSVs dyn-754 was
supposed to use, and from nothing else:

- ``docs/evidence/data/dyn-129-census.csv`` -- the 103 Dev failure rows,
- ``docs/evidence/data/reference-plane-only-parts.csv`` -- the
  reference-plane census joined by dyn-129 (Dev rows only),
- ``manifests/corpus-manifest.csv`` -- the Dev denominators.

dyn-754's published observations are transcribed in ``TARGETS`` and are
used only as the join target of the final comparison, one row per check.
No aggregate from its note, checks CSV, test or script feeds a derivation.
The dyn-129, dyn-698, dyn-736, dyn-754 and dyn-770 artifacts are never
edited. Only the Dev split is read: held-out v2 is never opened.

The one metadata exception is the ``full manifest sha256 is unique``
check: it counts distinct ``sha256`` values across all manifest rows,
which is a row count of a metadata column, not held-out geometry.

    python scripts/triage/recount_dyn770_dyn754_from_census_manifest.py
    python scripts/triage/recount_dyn770_dyn754_from_census_manifest.py --check
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
CENSUS = DATA / "dyn-129-census.csv"
REFERENCE = DATA / "reference-plane-only-parts.csv"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
OUT = DATA / "dyn-770-dyn754-recount-checks.csv"

DISPOSITION_ORDER = [
    "reference-plane-only", "store-ausente", "no-e5-geometry",
    "e5-candidate-no-link", "e5-candidate-0xf1", "stub",
]
REMAINING_ORDER = [
    "e5-candidate-0xf1", "e5-candidate-no-link", "no-e5-geometry",
    "store-ausente",
]
STORE_ERROR_CLASSES = frozenset({"missing-geometry-store", "empty-geometry-store"})
KNOWN_SPLITS = frozenset({"dev", "held-out"})

# (check_id, category, description, dyn-754 observation), transcribed from
# dyn-754's checks CSV ``observed`` column (all 109 rows MATCH there).
# Join target only: no derivation reads this table.
TARGETS: list[tuple[str, str, str, str]] = [
    ('D610-001', 'sources', 'census columns', "['sha256', 'split', 'path', 'kind', 'l1_status', 'l2_status', 'failed_check', 'error_class', 'disposition', 'e5_records', 'e5_linked_bodies', 'e5_winner_faces', 'e5_winner_surface_classes', 'e5_f1_kinds', 'f1_kind1_seam_identity', 'e5_first_blocker', 'detector_does_not_discriminate']"),
    ('D610-002', 'sources', 'reference columns', "['sha256', 'split', 'path', 'l2_status', 'l2_class', 'e5_records', 'faces', 'faces_bounded', 'faces_unbounded', 'faces_mixed', 'faces_unresolved', 'ab_face_frames', 'ab_loop_frames', 'fbb_longest_run', 'verdict']"),
    ('D610-003', 'sources', 'manifest columns', "['sha256', 'kind', 'size_bytes', 'split', 'reported_version', 'detected_version', 'repo', 'path', 'local_path', 'source_url', 'copies', 'magic_ok']"),
    ('D610-004', 'sources', 'census splits', "{'dev'}"),
    ('D610-005', 'sources', 'reference splits are known', 'True'),
    ('D610-006', 'sources', 'manifest splits are known', 'True'),
    ('D610-007', 'sources', 'census sha256 is unique', '103'),
    ('D610-008', 'sources', 'reference Dev sha256 is unique', '1381'),
    ('D610-009', 'sources', 'manifest Dev sha256 is unique', '1751'),
    ('D610-010', 'sources', 'full manifest sha256 is unique', '1824'),
    ('D610-011', 'census', 'census rows sorted by sha256', 'sha256:f105b394b76f231986535a1d905531bf0d6baa78ce8eeb0371a36f9804111462'),
    ('D610-012', 'census', 'every census row is a manifest row', '103'),
    ('D610-013', 'census', 'census paths match the manifest', '103'),
    ('D610-014', 'census', 'census sha256 values are distinct', '103'),
    ('D610-015', 'partitions', 'dispositions partition the census', '103'),
    ('D610-016', 'partitions', 'six disposition classes', '6'),
    ('D610-017', 'partitions', 'classes are the expected six names', 'True'),
    ('D610-018', 'partitions', 'every row carries a detector-limit line', '103'),
    ('D610-019', 'partitions', 'class to detector line is a bijection', 'True'),
    ('D610-020', 'partitions', 'each L2 failure has exactly one cause', '101'),
    ('D610-021', 'partitions', 'causes partition the L2 failures', '101'),
    ('D610-022', 'partitions', 'dispositions', '39+25+21+10+2+6'),
    ('D610-023', 'partitions', 'reference-plane-only is the largest class', 'reference-plane-only'),
    ('D610-024', 'l1', 'L1 failures', '6'),
    ('D610-025', 'l1', 'L1 statuses', '5+1'),
    ('D610-026', 'l1', 'L1 statuses partition the L1 failures', '6'),
    ('D610-027', 'l1', 'every L1 failure has a stub disposition', '6'),
    ('D610-028', 'l1', 'every L1 failure is magic_ok=no in the manifest', '6'),
    ('D610-029', 'l1', 'census L1-failure set equals manifest magic_ok=no set', 'True'),
    ('D610-030', 'l1', 'manifest Dev magic_ok splits the Dev rows', '1751'),
    ('D610-031', 'l1', 'manifest magic_ok values are known', "['no', 'yes']"),
    ('D610-032', 'l1', 'L1 Dev clean', '1745/1751'),
    ('D610-033', 'l1', 'L1 clean excluding stubs', '1745/1745'),
    ('D610-034', 'l2', 'L2 failures', '101'),
    ('D610-035', 'l2', 'L2 fail and non-fail rows cover the census', '103'),
    ('D610-036', 'l2', 'L2 status values are known', 'True'),
    ('D610-037', 'l2', 'L2 causes', '72+19+10'),
    ('D610-038', 'l2', 'store errors are missing plus empty', '29'),
    ('D610-039', 'l2', 'empty-mesh dominates the causes', 'empty-mesh'),
    ('D610-040', 'l2', 'every L2 failure is a Dev part', '101'),
    ('D610-041', 'l2', 'L2 non-failures are L1 failures', '2'),
    ('D610-042', 'l2', 'L1/L2 overlap', '4'),
    ('D610-043', 'l2', 'L2 Dev pass is parts minus failures', '1280'),
    ('D610-044', 'l2', 'L2 Dev parts', '1280/1381'),
    ('D610-045', 'reference', 'reference Dev sha set equals Dev parts', 'True'),
    ('D610-046', 'reference', 'every L2 failure fails in the reference census', '101'),
    ('D610-047', 'reference', 'reference-plane-only verdict rows failed L2', '44'),
    ('D610-048', 'reference', 'reference-plane-only rows are in the census', '44'),
    ('D610-049', 'reference', 'joined reference dispositions', '39+5'),
    ('D610-050', 'reference', 'joined reference rows split census plus store', '44'),
    ('D610-051', 'reference', 'joined store rows are empty-geometry-store', '5'),
    ('D610-052', 'reference', 'census reference-plane-only rows carry the verdict', '39'),
    ('D610-053', 'reference', 'census store rows inside the reference set', '5'),
    ('D610-054', 'ceiling', 'documented negatives are reference plus stubs', '48'),
    ('D610-055', 'ceiling', 'reference and stub negatives are disjoint', '0'),
    ('D610-056', 'ceiling', 'L2 stubs are kind=not-a-catpart', '4'),
    ('D610-057', 'ceiling', 'ceiling numerator is parts minus negatives', '1333'),
    ('D610-058', 'ceiling', 'remaining is failures minus negatives', '53'),
    ('D610-059', 'ceiling', 'pass plus remaining equals the ceiling', '1333'),
    ('D610-060', 'ceiling', 'remaining breakdown sums to remaining', '53'),
    ('D610-061', 'ceiling', 'remaining non-reference breakdown', '2+10+21+20'),
    ('D610-062', 'ceiling', 'percent is the rounded ceiling share', '96.5'),
    ('D610-063', 'ceiling', 'honest L2 ceiling', '1333/1381'),
    ('D610-064', 'f1', 'exactly two 0xf1 rows', '2'),
    ('D610-065', 'f1', '0xf1 rows have a linked winner body', '2'),
    ('D610-066', 'f1', '0xf1 rows are empty-mesh L2 failures', '2'),
    ('D610-067', 'f1', 'Support-Servo faces equal its surface-class total', '45'),
    ('D610-068', 'f1', 'Support-Servo 0xf1 kinds equal its 0xf1 faces', '11'),
    ('D610-069', 'f1', 'Bague faces equal its surface-class total', '17'),
    ('D610-070', 'f1', 'Bague 0xf1 kinds equal its 0xf1 faces', '4'),
    ('D610-071', 'f1', 'Support-Servo seam identity is consistent', 'True'),
    ('D610-072', 'f1', 'Support-Servo blockers are edge-pc or surface', 'True'),
    ('D610-073', 'f1', 'Support-Servo surface blocker equals its 0xf1 faces', '11'),
    ('D610-074', 'f1', 'Bague blockers are edge-pc or surface', 'True'),
    ('D610-075', 'f1', 'Bague surface blocker equals its 0xf1 faces', '4'),
    ('D610-076', 'internal', 'no-e5-geometry rows have no e5 records', '21'),
    ('D610-077', 'internal', 'no-link rows carry records but no link', '10'),
    ('D610-078', 'internal', 'reference-plane-only rows have no linked body', '39'),
    ('D610-079', 'internal', 'stub rows carry no e5 records', '6'),
    ('D610-080', 'internal', 'store rows carry a store error class', '25'),
    ('D610-081', 'dyn589_join', 'census rows', '103'),
    ('D610-082', 'dyn589_join', 'L2 failures', '101'),
    ('D610-083', 'dyn589_join', 'L1 failures', '6'),
    ('D610-084', 'dyn589_join', 'L1 statuses', '5+1'),
    ('D610-085', 'dyn589_join', 'L1/L2 overlap', '4'),
    ('D610-086', 'dyn589_join', 'L1 Dev clean', '1745/1751'),
    ('D610-087', 'dyn589_join', 'L1 clean excluding stubs', '1745/1745'),
    ('D610-088', 'dyn589_join', 'L2 Dev pass', '1280'),
    ('D610-089', 'dyn589_join', 'L2 Dev parts', '1280/1381'),
    ('D610-090', 'dyn589_join', 'L2 store errors', '29'),
    ('D610-091', 'dyn589_join', 'L2 causes', '72+19+10'),
    ('D610-092', 'dyn589_join', 'reference-plane-only verdict rows', '44'),
    ('D610-093', 'dyn589_join', 'joined reference dispositions', '39+5'),
    ('D610-094', 'dyn589_join', 'documented negatives', '48'),
    ('D610-095', 'dyn589_join', 'honest L2 ceiling', '1333/1381'),
    ('D610-096', 'dyn589_join', 'honest L2 ceiling numerator', '1333'),
    ('D610-097', 'dyn589_join', 'honest L2 ceiling percent', '96.5'),
    ('D610-098', 'dyn589_join', 'remaining open', '53'),
    ('D610-099', 'dyn589_join', 'remaining non-reference breakdown', '2+10+21+20'),
    ('D610-100', 'dyn589_join', 'dispositions', '39+25+21+10+2+6'),
    ('D610-101', 'dyn589_join', 'Support-Servo winner faces', '45'),
    ('D610-102', 'dyn589_join', 'Support-Servo surface classes', '0xc8:16;0xc9:18;0xf1:11'),
    ('D610-103', 'dyn589_join', 'Support-Servo 0xf1 kinds', '1:6;2:3;3:2'),
    ('D610-104', 'dyn589_join', 'Support-Servo kind-1 seam identity', 'pairs=1;match=1;worst=0'),
    ('D610-105', 'dyn589_join', 'Support-Servo edge blockers', 'edge-pc-0x96:11;edge-pc-0x97:4;edge-pc-0xa0:2'),
    ('D610-106', 'dyn589_join', 'Bague winner faces', '17'),
    ('D610-107', 'dyn589_join', 'Bague surface classes', '0xc8:3;0xc9:10;0xf1:4'),
    ('D610-108', 'dyn589_join', 'Bague 0xf1 kinds', '2:4'),
    ('D610-109', 'dyn589_join', 'Bague edge blockers', 'edge-pc-0x96:2;edge-pc-0x97:2'),
]

# dyn589_join rows that republish a headline figure already derived above.
JOIN_SOURCES = {
    "D610-081": "D610-012", "D610-082": "D610-034",
    "D610-083": "D610-024", "D610-084": "D610-025",
    "D610-085": "D610-042", "D610-086": "D610-032",
    "D610-087": "D610-033", "D610-088": "D610-043",
    "D610-089": "D610-044", "D610-090": "D610-038",
    "D610-091": "D610-037", "D610-092": "D610-047",
    "D610-093": "D610-049", "D610-094": "D610-054",
    "D610-095": "D610-063", "D610-096": "D610-057",
    "D610-097": "D610-062", "D610-098": "D610-058",
    "D610-099": "D610-061", "D610-100": "D610-022",
}


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def ordered_mix(mix: Counter[str], order: list[str]) -> str:
    """Join counts in a fixed class order, skipping empty classes."""
    return "+".join(str(mix[name]) for name in order if mix[name])


def colon_counts(text: str) -> dict[str, int]:
    """Parse ``key:count;key:count`` keeping the field order."""
    counts: dict[str, int] = {}
    for chunk in filter(None, text.split(";")):
        key, _, number = chunk.rpartition(":")
        counts[key] = int(number)
    return counts


def equals_counts(text: str) -> dict[str, int]:
    """Parse ``key=count;key=count`` keeping the field order."""
    counts: dict[str, int] = {}
    for chunk in filter(None, text.split(";")):
        key, _, number = chunk.partition("=")
        counts[key] = int(number)
    return counts


def derive() -> dict[str, str]:
    census = read_rows(CENSUS)
    reference_dev = [row for row in read_rows(REFERENCE) if row["split"] == "dev"]
    manifest_all = read_rows(MANIFEST)
    manifest_dev = [row for row in manifest_all if row["split"] == "dev"]

    census_by_sha = {row["sha256"]: row for row in census}
    reference_by_sha = {row["sha256"]: row for row in reference_dev}
    manifest_by_sha = {row["sha256"]: row for row in manifest_dev}
    dev_parts = {row["sha256"] for row in manifest_dev if row["kind"] == "part"}

    facts: dict[str, str] = {}

    def put(check_id: str, value: object) -> None:
        facts[check_id] = str(value)

    # -- sources: shapes, splits and sha uniqueness ----------------------
    put("D610-001", list(census[0]))
    put("D610-002", list(reference_dev[0]))
    put("D610-003", list(manifest_all[0]))
    put("D610-004", {row["split"] for row in census})
    put("D610-005", {row["split"] for row in reference_dev} <= KNOWN_SPLITS)
    put("D610-006", {row["split"] for row in manifest_dev} <= KNOWN_SPLITS)
    put("D610-007", len(census_by_sha))
    put("D610-008", len(reference_by_sha))
    put("D610-009", len(manifest_by_sha))
    put("D610-010", len({row["sha256"] for row in manifest_all}))

    # -- census rows against the manifest -------------------------------
    digest = hashlib.sha256(repr(sorted(census_by_sha)).encode()).hexdigest()
    put("D610-011", f"sha256:{digest}")
    put("D610-012", sum(1 for row in census if row["sha256"] in manifest_by_sha))
    put("D610-013", sum(
        1 for row in census
        if manifest_by_sha[row["sha256"]]["path"] == row["path"]))
    put("D610-014", len(census_by_sha))

    # -- disposition partitions and L2 causes ---------------------------
    disposition_mix = Counter(row["disposition"] for row in census)
    put("D610-015", sum(disposition_mix.values()))
    put("D610-016", len(disposition_mix))
    put("D610-017", set(disposition_mix) == set(DISPOSITION_ORDER))
    put("D610-018", sum(
        1 for row in census if row["detector_does_not_discriminate"]))
    put("D610-019", (
        len({(row["disposition"], row["detector_does_not_discriminate"])
             for row in census})
        == len(disposition_mix)
        == len({row["detector_does_not_discriminate"] for row in census})))

    l2_fail = [row for row in census if row["l2_status"] == "fail"]
    cause_mix = Counter(row["failed_check"] or row["error_class"]
                        for row in l2_fail)
    put("D610-020", sum(
        1 for row in l2_fail
        if bool(row["failed_check"]) + bool(row["error_class"]) == 1))
    put("D610-021", sum(cause_mix.values()))
    put("D610-022", ordered_mix(disposition_mix, DISPOSITION_ORDER))
    put("D610-023", disposition_mix.most_common(1)[0][0])

    # -- L1: magic failures ---------------------------------------------
    l1_fail = [row for row in census if row["l1_status"] != "clean"]
    l1_mix = Counter(row["l1_status"] for row in l1_fail)
    magic_mix = Counter(row["magic_ok"] for row in manifest_dev)
    magic_no = {row["sha256"] for row in manifest_dev if row["magic_ok"] == "no"}
    put("D610-024", len(l1_fail))
    put("D610-025", "+".join(str(n) for _, n in l1_mix.most_common()))
    put("D610-026", sum(l1_mix.values()))
    put("D610-027", sum(1 for row in l1_fail if row["disposition"] == "stub"))
    put("D610-028", sum(1 for row in l1_fail if row["sha256"] in magic_no))
    put("D610-029", {row["sha256"] for row in l1_fail} == magic_no)
    put("D610-030", sum(magic_mix.values()))
    put("D610-031", sorted(magic_mix))
    put("D610-032", f"{magic_mix['yes']}/{len(manifest_dev)}")
    put("D610-033", f"{magic_mix['yes']}/{len(manifest_dev) - magic_mix['no']}")

    # -- L2: failures against the Dev part denominator -------------------
    l2_pass = len(dev_parts) - len(l2_fail)
    put("D610-034", len(l2_fail))
    put("D610-035", sum(
        1 for row in census if row["l2_status"] in {"fail", ""}))
    put("D610-036", all(
        row["l2_status"] in {"fail", "pass", ""} for row in census))
    put("D610-037", "+".join(str(n) for _, n in cause_mix.most_common()))
    put("D610-038", sum(
        1 for row in census if row["error_class"] in STORE_ERROR_CLASSES))
    put("D610-039", cause_mix.most_common(1)[0][0])
    put("D610-040", sum(
        1 for row in l2_fail
        if manifest_by_sha[row["sha256"]]["kind"] == "part"))
    put("D610-041", sum(
        1 for row in census
        if row["l2_status"] != "fail" and row["l1_status"] != "clean"))
    put("D610-042", sum(
        1 for row in l2_fail if row["l1_status"] != "clean"))
    put("D610-043", l2_pass)
    put("D610-044", f"{l2_pass}/{len(dev_parts)}")

    # -- reference-plane census joined by dyn-129 -----------------------
    verdict_sha = {row["sha256"] for row in reference_dev
                   if row["verdict"] == "reference-plane-only"}
    put("D610-045", {row["sha256"] for row in reference_dev} == dev_parts)
    put("D610-046", sum(
        1 for row in l2_fail
        if reference_by_sha[row["sha256"]]["l2_status"] == "fail"))
    put("D610-047", sum(
        1 for row in reference_dev
        if row["verdict"] == "reference-plane-only"
        and row["l2_status"] == "fail"))
    put("D610-048", sum(1 for sha in verdict_sha if sha in census_by_sha))
    joined_mix = Counter(
        census_by_sha[sha]["disposition"] for sha in verdict_sha)
    put("D610-049", ordered_mix(joined_mix, DISPOSITION_ORDER))
    put("D610-050", sum(joined_mix.values()))
    put("D610-051", sum(
        1 for sha in verdict_sha
        if census_by_sha[sha]["error_class"] == "empty-geometry-store"))
    put("D610-052", sum(
        1 for row in census
        if row["disposition"] == "reference-plane-only"
        and row["sha256"] in verdict_sha))
    put("D610-053", sum(
        1 for row in census
        if row["disposition"] == "store-ausente"
        and row["sha256"] in verdict_sha))

    # -- documented negatives and the honest ceiling --------------------
    stub_fail = [row for row in l2_fail if row["disposition"] == "stub"]
    stub_sha = {row["sha256"] for row in stub_fail}
    negatives = verdict_sha | stub_sha
    ceiling = len(dev_parts) - len(negatives)
    remaining = [row for row in l2_fail if row["sha256"] not in negatives]
    remaining_mix = Counter(row["disposition"] for row in remaining)
    put("D610-054", len(negatives))
    put("D610-055", len(verdict_sha & stub_sha))
    put("D610-056", sum(
        1 for row in stub_fail if row["kind"] == "not-a-catpart"))
    put("D610-057", ceiling)
    put("D610-058", len(remaining))
    put("D610-059", l2_pass + len(remaining))
    put("D610-060", sum(remaining_mix.values()))
    put("D610-061", ordered_mix(remaining_mix, REMAINING_ORDER))
    put("D610-062", round(ceiling / len(dev_parts) * 100, 1))
    put("D610-063", f"{ceiling}/{len(dev_parts)}")

    # -- the two 0xf1 rows ----------------------------------------------
    f1_rows = [row for row in census
               if row["disposition"] == "e5-candidate-0xf1"]
    support = next(row for row in f1_rows if "Support-Servo" in row["path"])
    bague = next(row for row in f1_rows if "Bague" in row["path"])
    support_seam = equals_counts(support["f1_kind1_seam_identity"])
    support_block = colon_counts(support["e5_first_blocker"])
    bague_block = colon_counts(bague["e5_first_blocker"])
    put("D610-064", len(f1_rows))
    put("D610-065", sum(
        1 for row in f1_rows if int(row["e5_linked_bodies"]) > 0))
    put("D610-066", sum(
        1 for row in f1_rows
        if row["l2_status"] == "fail" and row["failed_check"] == "empty-mesh"))
    support_faces = int(support["e5_winner_faces"])
    put("D610-067", (
        support_faces
        if sum(colon_counts(support["e5_winner_surface_classes"]).values())
        == support_faces else -1))
    put("D610-068", sum(colon_counts(support["e5_f1_kinds"]).values()))
    bague_faces = int(bague["e5_winner_faces"])
    put("D610-069", (
        bague_faces
        if sum(colon_counts(bague["e5_winner_surface_classes"]).values())
        == bague_faces else -1))
    put("D610-070", sum(colon_counts(bague["e5_f1_kinds"]).values()))
    put("D610-071", (
        support_seam["match"] <= support_seam["pairs"]
        and support_seam["worst"] == support_seam["pairs"] - support_seam["match"]))
    put("D610-072", all(
        key.startswith("edge-pc") or key.startswith("surface")
        for key in support_block))
    put("D610-073", support_block.get("surface-0xf1", -1))
    put("D610-074", all(
        key.startswith("edge-pc") or key.startswith("surface")
        for key in bague_block))
    put("D610-075", bague_block.get("surface-0xf1", -1))

    # -- internal consistency of the census columns ---------------------
    put("D610-076", sum(
        1 for row in census
        if row["disposition"] == "no-e5-geometry"
        and int(row["e5_records"]) == 0))
    put("D610-077", sum(
        1 for row in census
        if row["disposition"] == "e5-candidate-no-link"
        and int(row["e5_records"]) > 0
        and int(row["e5_linked_bodies"]) == 0))
    put("D610-078", sum(
        1 for row in census
        if row["disposition"] == "reference-plane-only"
        and int(row["e5_linked_bodies"]) == 0))
    put("D610-079", sum(
        1 for row in census
        if row["disposition"] == "stub" and int(row["e5_records"]) == 0))
    put("D610-080", sum(
        1 for row in census
        if row["disposition"] == "store-ausente"
        and row["error_class"] in STORE_ERROR_CLASSES))

    # -- dyn589_join: republished headlines plus the raw 0xf1 fields -----
    for check_id, source in JOIN_SOURCES.items():
        facts[check_id] = facts[source]
    put("D610-101", support["e5_winner_faces"])
    put("D610-102", support["e5_winner_surface_classes"])
    put("D610-103", support["e5_f1_kinds"])
    put("D610-104", support["f1_kind1_seam_identity"])
    put("D610-105", ";".join(
        f"{key}:{number}" for key, number in support_block.items()
        if key.startswith("edge-pc")))
    put("D610-106", bague["e5_winner_faces"])
    put("D610-107", bague["e5_winner_surface_classes"])
    put("D610-108", bague["e5_f1_kinds"])
    put("D610-109", ";".join(
        f"{key}:{number}" for key, number in bague_block.items()
        if key.startswith("edge-pc")))

    return facts


def build_rows() -> list[dict[str, str]]:
    facts = derive()
    rows = []
    for check_id, category, description, expected in TARGETS:
        observed = facts[check_id]
        rows.append({
            "check_id": check_id,
            "category": category,
            "description": description,
            "expected": expected,
            "observed": observed,
            "result": "MATCH" if observed == expected else "MISMATCH",
        })
    return rows


def write_rows(rows: list[dict[str, str]], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["check_id", "category", "description",
                        "expected", "observed", "result"],
        )
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true",
                        help="verify the committed CSV without writing")
    args = parser.parse_args(argv)

    rows = build_rows()
    mismatches = [row["check_id"] for row in rows if row["result"] != "MATCH"]
    if args.check:
        with args.out.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        if committed != rows:
            print("committed checks CSV differs from the recount", file=sys.stderr)
            return 1
        if mismatches:
            print("MISMATCH: " + ", ".join(mismatches), file=sys.stderr)
            return 1
        print(f"{len(rows)}/{len(rows)} MATCH")
        return 0

    write_rows(rows, args.out)
    print(f"{len(rows) - len(mismatches)}/{len(rows)} MATCH -> {args.out}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
