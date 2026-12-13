#!/usr/bin/env python3
"""dyn-783: independent recount of dyn-770's recount of dyn-754.

Every figure is re-derived from three committed CSVs and nothing else:

- ``docs/evidence/data/dyn-129-census.csv`` -- the 103 Dev failure rows,
- ``docs/evidence/data/reference-plane-only-parts.csv`` -- the
  reference-plane census joined by dyn-129 (Dev rows only),
- ``manifests/corpus-manifest.csv`` -- the Dev denominators.

dyn-770's 109 published observations are transcribed in ``TARGETS`` and
used only as the join target of the final comparison, one row per check.
No aggregate from its note, checks CSV, test or script feeds a
derivation; its values are compared against, never read as input. The
dyn-129, dyn-698, dyn-736, dyn-754, dyn-770 and dyn-783 artifacts are
never edited. Only the Dev split is read: held-out v2 is never opened.

The one metadata exception is the ``full manifest sha256 is unique``
check: it counts distinct ``sha256`` values across all manifest rows,
which is a row count of a metadata column, not held-out geometry.

    python scripts/triage/recount_dyn783_dyn770_from_census_manifest.py
    python scripts/triage/recount_dyn783_dyn770_from_census_manifest.py --check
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
OUT = DATA / "dyn-783-dyn770-recount-checks.csv"

# Fixed class orders used when a mix is serialized as ``a+b+c``.
DISPOSITION_ORDER = [
    "reference-plane-only", "store-ausente", "no-e5-geometry",
    "e5-candidate-no-link", "e5-candidate-0xf1", "stub",
]
REMAINING_ORDER = [
    "e5-candidate-0xf1", "e5-candidate-no-link", "no-e5-geometry",
    "store-ausente",
]
STORE_ERRORS = frozenset({"missing-geometry-store", "empty-geometry-store"})
KNOWN_SPLITS = frozenset({"dev", "held-out"})
KNOWN_L2 = frozenset({"fail", "pass", ""})

# (check_id, category, description, dyn-770 observation), transcribed from
# dyn-770's checks CSV ``observed`` column (all 109 rows MATCH there).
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


def load(path: Path) -> list[dict[str, str]]:
    """Read a CSV into one dict per row, keyed by its header."""
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def mix_text(counter: Counter[str], order: list[str]) -> str:
    """Join counts in a fixed class order, skipping empty classes."""
    return "+".join(str(counter[name]) for name in order if counter[name])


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


def is_bijection(mapping: dict[str, set[str]]) -> bool:
    """True when every key points at exactly one distinct value."""
    return all(len(values) == 1 for values in mapping.values())


def derive() -> dict[str, str]:
    """Recompute every observation from the three committed CSVs."""
    census = load(CENSUS)
    reference_dev = [row for row in load(REFERENCE) if row["split"] == "dev"]
    manifest_all = load(MANIFEST)
    manifest_dev = [row for row in manifest_all if row["split"] == "dev"]

    census_by_sha = {row["sha256"]: row for row in census}
    reference_by_sha = {row["sha256"]: row for row in reference_dev}
    manifest_by_sha = {row["sha256"]: row for row in manifest_dev}
    dev_parts = {row["sha256"] for row in manifest_dev if row["kind"] == "part"}

    facts: dict[str, str] = {}

    # -- sources: shapes, splits and sha uniqueness ----------------------
    facts["census_columns"] = str(list(census[0]))
    facts["reference_columns"] = str(list(reference_dev[0]))
    facts["manifest_columns"] = str(list(manifest_all[0]))
    facts["census_splits"] = str({row["split"] for row in census})
    facts["reference_splits_known"] = str(
        {row["split"] for row in reference_dev} <= KNOWN_SPLITS)
    facts["manifest_dev_splits_known"] = str(
        {row["split"] for row in manifest_dev} <= KNOWN_SPLITS)
    facts["census_unique_sha"] = str(len(census_by_sha))
    facts["reference_dev_unique_sha"] = str(len(reference_by_sha))
    facts["manifest_dev_unique_sha"] = str(len(manifest_by_sha))
    facts["manifest_all_unique_sha"] = str(
        len({row["sha256"] for row in manifest_all}))

    # -- census rows against the manifest -------------------------------
    ordered = repr(sorted(census_by_sha)).encode()
    facts["census_sha_digest"] = "sha256:" + hashlib.sha256(ordered).hexdigest()
    facts["census_rows_in_manifest"] = str(sum(
        1 for row in census if row["sha256"] in manifest_by_sha))
    facts["census_paths_matching_manifest"] = str(sum(
        1 for row in census
        if manifest_by_sha[row["sha256"]]["path"] == row["path"]))
    facts["census_distinct_sha"] = str(len(census_by_sha))

    # -- disposition partitions and L2 causes ---------------------------
    dispositions = Counter(row["disposition"] for row in census)
    facts["disposition_total"] = str(sum(dispositions.values()))
    facts["disposition_classes"] = str(len(dispositions))
    facts["disposition_names_expected"] = str(
        set(dispositions) == set(DISPOSITION_ORDER))
    facts["rows_with_detector_line"] = str(sum(
        1 for row in census if row["detector_does_not_discriminate"]))
    by_disposition: dict[str, set[str]] = {}
    by_line: dict[str, set[str]] = {}
    for row in census:
        line = row["detector_does_not_discriminate"]
        by_disposition.setdefault(row["disposition"], set()).add(line)
        by_line.setdefault(line, set()).add(row["disposition"])
    facts["disposition_detector_bijection"] = str(
        is_bijection(by_disposition) and is_bijection(by_line)
        and "" not in by_line)

    l2_fail = [row for row in census if row["l2_status"] == "fail"]
    causes = Counter(row["failed_check"] or row["error_class"]
                     for row in l2_fail)
    facts["l2_failures_with_single_cause"] = str(sum(
        1 for row in l2_fail
        if bool(row["failed_check"]) + bool(row["error_class"]) == 1))
    facts["l2_causes_total"] = str(sum(causes.values()))
    facts["disposition_mix"] = mix_text(dispositions, DISPOSITION_ORDER)
    facts["largest_disposition"] = dispositions.most_common(1)[0][0]

    # -- L1: magic failures ---------------------------------------------
    l1_fail = [row for row in census if row["l1_status"] != "clean"]
    l1_statuses = Counter(row["l1_status"] for row in l1_fail)
    magic = Counter(row["magic_ok"] for row in manifest_dev)
    magic_no = {row["sha256"] for row in manifest_dev if row["magic_ok"] == "no"}
    facts["l1_failures"] = str(len(l1_fail))
    facts["l1_status_mix"] = "+".join(
        str(count) for _, count in l1_statuses.most_common())
    facts["l1_status_total"] = str(sum(l1_statuses.values()))
    facts["l1_failures_stub"] = str(sum(
        1 for row in l1_fail if row["disposition"] == "stub"))
    facts["l1_failures_magic_no"] = str(sum(
        1 for row in l1_fail if row["sha256"] in magic_no))
    facts["l1_failure_set_equals_magic_no"] = str(
        {row["sha256"] for row in l1_fail} == magic_no)
    facts["manifest_dev_rows"] = str(sum(magic.values()))
    facts["manifest_magic_values"] = str(sorted(magic))
    facts["l1_dev_clean"] = f"{magic['yes']}/{len(manifest_dev)}"
    facts["l1_dev_clean_excluding_stubs"] = (
        f"{magic['yes']}/{len(manifest_dev) - magic['no']}")

    # -- L2: failures against the Dev part denominator -------------------
    l2_nonfail = [row for row in census if row["l2_status"] != "fail"]
    l2_pass = len(dev_parts) - len(l2_fail)
    facts["l2_failures"] = str(len(l2_fail))
    facts["census_rows_l2_covered"] = str(len(l2_fail) + len(l2_nonfail))
    facts["l2_status_values_known"] = str(all(
        row["l2_status"] in KNOWN_L2 for row in census))
    facts["l2_cause_mix"] = "+".join(
        str(count) for _, count in causes.most_common())
    facts["store_error_rows"] = str(sum(
        1 for row in census if row["error_class"] in STORE_ERRORS))
    facts["largest_l2_cause"] = causes.most_common(1)[0][0]
    facts["l2_failures_that_are_dev_parts"] = str(sum(
        1 for row in l2_fail
        if manifest_by_sha[row["sha256"]]["kind"] == "part"))
    facts["l2_nonfailures_that_are_l1_failures"] = str(sum(
        1 for row in l2_nonfail if row["l1_status"] != "clean"))
    facts["l1_l2_overlap"] = str(sum(
        1 for row in l2_fail if row["l1_status"] != "clean"))
    facts["l2_dev_pass"] = str(l2_pass)
    facts["l2_dev_pass_over_parts"] = f"{l2_pass}/{len(dev_parts)}"

    # -- reference-plane census joined by dyn-129 -----------------------
    verdict_sha = {row["sha256"] for row in reference_dev
                   if row["verdict"] == "reference-plane-only"}
    joined = Counter(census_by_sha[sha]["disposition"] for sha in verdict_sha)
    facts["reference_dev_set_equals_dev_parts"] = str(
        {row["sha256"] for row in reference_dev} == dev_parts)
    facts["l2_failures_failing_in_reference"] = str(sum(
        1 for row in l2_fail
        if reference_by_sha[row["sha256"]]["l2_status"] == "fail"))
    facts["reference_verdict_rows_failed_l2"] = str(sum(
        1 for row in reference_dev
        if row["verdict"] == "reference-plane-only"
        and row["l2_status"] == "fail"))
    facts["reference_verdict_rows_in_census"] = str(
        sum(1 for sha in verdict_sha if sha in census_by_sha))
    facts["reference_joined_disposition_mix"] = mix_text(
        joined, DISPOSITION_ORDER)
    facts["reference_joined_rows_total"] = str(sum(joined.values()))
    facts["reference_joined_store_empty_geometry"] = str(sum(
        1 for sha in verdict_sha
        if census_by_sha[sha]["error_class"] == "empty-geometry-store"))
    facts["census_reference_rows_with_verdict"] = str(sum(
        1 for row in census
        if row["disposition"] == "reference-plane-only"
        and row["sha256"] in verdict_sha))
    facts["census_store_rows_in_reference"] = str(sum(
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
    facts["documented_negatives"] = str(len(negatives))
    facts["reference_stub_overlap"] = str(len(verdict_sha & stub_sha))
    facts["l2_stubs_not_a_catpart"] = str(sum(
        1 for row in stub_fail if row["kind"] == "not-a-catpart"))
    facts["ceiling_numerator"] = str(ceiling)
    facts["remaining_open"] = str(len(remaining))
    facts["pass_plus_remaining"] = str(l2_pass + len(remaining))
    facts["remaining_breakdown_total"] = str(sum(remaining_mix.values()))
    facts["remaining_breakdown"] = mix_text(remaining_mix, REMAINING_ORDER)
    facts["ceiling_percent"] = str(round(ceiling / len(dev_parts) * 100, 1))
    facts["ceiling"] = f"{ceiling}/{len(dev_parts)}"

    # -- the two 0xf1 rows ----------------------------------------------
    f1_rows = [row for row in census
               if row["disposition"] == "e5-candidate-0xf1"]
    support = next(row for row in f1_rows if "Support-Servo" in row["path"])
    bague = next(row for row in f1_rows if "Bague" in row["path"])
    support_seam = equals_counts(support["f1_kind1_seam_identity"])
    support_block = colon_counts(support["e5_first_blocker"])
    bague_block = colon_counts(bague["e5_first_blocker"])
    support_surface = colon_counts(support["e5_winner_surface_classes"])
    bague_surface = colon_counts(bague["e5_winner_surface_classes"])
    facts["f1_rows"] = str(len(f1_rows))
    facts["f1_rows_with_linked_body"] = str(sum(
        1 for row in f1_rows if int(row["e5_linked_bodies"]) > 0))
    facts["f1_rows_empty_mesh"] = str(sum(
        1 for row in f1_rows
        if row["l2_status"] == "fail" and row["failed_check"] == "empty-mesh"))
    facts["support_faces_vs_surface_total"] = str(
        int(support["e5_winner_faces"])
        if sum(support_surface.values()) == int(support["e5_winner_faces"])
        else -1)
    facts["support_f1_faces"] = str(
        sum(colon_counts(support["e5_f1_kinds"]).values()))
    facts["bague_faces_vs_surface_total"] = str(
        int(bague["e5_winner_faces"])
        if sum(bague_surface.values()) == int(bague["e5_winner_faces"])
        else -1)
    facts["bague_f1_faces"] = str(
        sum(colon_counts(bague["e5_f1_kinds"]).values()))
    facts["support_seam_consistent"] = str(
        support_seam["match"] <= support_seam["pairs"]
        and support_seam["worst"]
        == support_seam["pairs"] - support_seam["match"])
    facts["support_blockers_known"] = str(all(
        key.startswith("edge-pc") or key.startswith("surface")
        for key in support_block))
    facts["support_surface_0xf1"] = str(support_block.get("surface-0xf1", -1))
    facts["bague_blockers_known"] = str(all(
        key.startswith("edge-pc") or key.startswith("surface")
        for key in bague_block))
    facts["bague_surface_0xf1"] = str(bague_block.get("surface-0xf1", -1))

    # -- internal consistency of the census columns ---------------------
    facts["no_e5_rows_without_records"] = str(sum(
        1 for row in census
        if row["disposition"] == "no-e5-geometry"
        and int(row["e5_records"]) == 0))
    facts["no_link_rows_with_records_no_link"] = str(sum(
        1 for row in census
        if row["disposition"] == "e5-candidate-no-link"
        and int(row["e5_records"]) > 0
        and int(row["e5_linked_bodies"]) == 0))
    facts["reference_rows_without_linked_body"] = str(sum(
        1 for row in census
        if row["disposition"] == "reference-plane-only"
        and int(row["e5_linked_bodies"]) == 0))
    facts["stub_rows_without_records"] = str(sum(
        1 for row in census
        if row["disposition"] == "stub" and int(row["e5_records"]) == 0))
    facts["store_rows_with_store_error"] = str(sum(
        1 for row in census
        if row["disposition"] == "store-ausente"
        and row["error_class"] in STORE_ERRORS))

    # -- raw 0xf1 fields republished by the join ------------------------
    facts["support_winner_faces_raw"] = support["e5_winner_faces"]
    facts["support_surface_classes_raw"] = support["e5_winner_surface_classes"]
    facts["support_f1_kinds_raw"] = support["e5_f1_kinds"]
    facts["support_seam_raw"] = support["f1_kind1_seam_identity"]
    facts["support_edge_blockers_raw"] = ";".join(
        f"{key}:{number}" for key, number in support_block.items()
        if key.startswith("edge-pc"))
    facts["bague_winner_faces_raw"] = bague["e5_winner_faces"]
    facts["bague_surface_classes_raw"] = bague["e5_winner_surface_classes"]
    facts["bague_f1_kinds_raw"] = bague["e5_f1_kinds"]
    facts["bague_edge_blockers_raw"] = ";".join(
        f"{key}:{number}" for key, number in bague_block.items()
        if key.startswith("edge-pc"))

    return facts


# check_id -> fact key recomputed by ``derive``. The ``dyn589_join`` block
# republishes headline figures under their dyn-589 names.
CHECK_FACTS = {
    "D610-001": "census_columns",
    "D610-002": "reference_columns",
    "D610-003": "manifest_columns",
    "D610-004": "census_splits",
    "D610-005": "reference_splits_known",
    "D610-006": "manifest_dev_splits_known",
    "D610-007": "census_unique_sha",
    "D610-008": "reference_dev_unique_sha",
    "D610-009": "manifest_dev_unique_sha",
    "D610-010": "manifest_all_unique_sha",
    "D610-011": "census_sha_digest",
    "D610-012": "census_rows_in_manifest",
    "D610-013": "census_paths_matching_manifest",
    "D610-014": "census_distinct_sha",
    "D610-015": "disposition_total",
    "D610-016": "disposition_classes",
    "D610-017": "disposition_names_expected",
    "D610-018": "rows_with_detector_line",
    "D610-019": "disposition_detector_bijection",
    "D610-020": "l2_failures_with_single_cause",
    "D610-021": "l2_causes_total",
    "D610-022": "disposition_mix",
    "D610-023": "largest_disposition",
    "D610-024": "l1_failures",
    "D610-025": "l1_status_mix",
    "D610-026": "l1_status_total",
    "D610-027": "l1_failures_stub",
    "D610-028": "l1_failures_magic_no",
    "D610-029": "l1_failure_set_equals_magic_no",
    "D610-030": "manifest_dev_rows",
    "D610-031": "manifest_magic_values",
    "D610-032": "l1_dev_clean",
    "D610-033": "l1_dev_clean_excluding_stubs",
    "D610-034": "l2_failures",
    "D610-035": "census_rows_l2_covered",
    "D610-036": "l2_status_values_known",
    "D610-037": "l2_cause_mix",
    "D610-038": "store_error_rows",
    "D610-039": "largest_l2_cause",
    "D610-040": "l2_failures_that_are_dev_parts",
    "D610-041": "l2_nonfailures_that_are_l1_failures",
    "D610-042": "l1_l2_overlap",
    "D610-043": "l2_dev_pass",
    "D610-044": "l2_dev_pass_over_parts",
    "D610-045": "reference_dev_set_equals_dev_parts",
    "D610-046": "l2_failures_failing_in_reference",
    "D610-047": "reference_verdict_rows_failed_l2",
    "D610-048": "reference_verdict_rows_in_census",
    "D610-049": "reference_joined_disposition_mix",
    "D610-050": "reference_joined_rows_total",
    "D610-051": "reference_joined_store_empty_geometry",
    "D610-052": "census_reference_rows_with_verdict",
    "D610-053": "census_store_rows_in_reference",
    "D610-054": "documented_negatives",
    "D610-055": "reference_stub_overlap",
    "D610-056": "l2_stubs_not_a_catpart",
    "D610-057": "ceiling_numerator",
    "D610-058": "remaining_open",
    "D610-059": "pass_plus_remaining",
    "D610-060": "remaining_breakdown_total",
    "D610-061": "remaining_breakdown",
    "D610-062": "ceiling_percent",
    "D610-063": "ceiling",
    "D610-064": "f1_rows",
    "D610-065": "f1_rows_with_linked_body",
    "D610-066": "f1_rows_empty_mesh",
    "D610-067": "support_faces_vs_surface_total",
    "D610-068": "support_f1_faces",
    "D610-069": "bague_faces_vs_surface_total",
    "D610-070": "bague_f1_faces",
    "D610-071": "support_seam_consistent",
    "D610-072": "support_blockers_known",
    "D610-073": "support_surface_0xf1",
    "D610-074": "bague_blockers_known",
    "D610-075": "bague_surface_0xf1",
    "D610-076": "no_e5_rows_without_records",
    "D610-077": "no_link_rows_with_records_no_link",
    "D610-078": "reference_rows_without_linked_body",
    "D610-079": "stub_rows_without_records",
    "D610-080": "store_rows_with_store_error",
    "D610-081": "census_rows_in_manifest",
    "D610-082": "l2_failures",
    "D610-083": "l1_failures",
    "D610-084": "l1_status_mix",
    "D610-085": "l1_l2_overlap",
    "D610-086": "l1_dev_clean",
    "D610-087": "l1_dev_clean_excluding_stubs",
    "D610-088": "l2_dev_pass",
    "D610-089": "l2_dev_pass_over_parts",
    "D610-090": "store_error_rows",
    "D610-091": "l2_cause_mix",
    "D610-092": "reference_verdict_rows_failed_l2",
    "D610-093": "reference_joined_disposition_mix",
    "D610-094": "documented_negatives",
    "D610-095": "ceiling",
    "D610-096": "ceiling_numerator",
    "D610-097": "ceiling_percent",
    "D610-098": "remaining_open",
    "D610-099": "remaining_breakdown",
    "D610-100": "disposition_mix",
    "D610-101": "support_winner_faces_raw",
    "D610-102": "support_surface_classes_raw",
    "D610-103": "support_f1_kinds_raw",
    "D610-104": "support_seam_raw",
    "D610-105": "support_edge_blockers_raw",
    "D610-106": "bague_winner_faces_raw",
    "D610-107": "bague_surface_classes_raw",
    "D610-108": "bague_f1_kinds_raw",
    "D610-109": "bague_edge_blockers_raw",
}


def build_rows() -> list[dict[str, str]]:
    """Join every recomputed fact against its dyn-770 target."""
    facts = derive()
    rows = []
    for check_id, category, description, expected in TARGETS:
        observed = facts[CHECK_FACTS[check_id]]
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
