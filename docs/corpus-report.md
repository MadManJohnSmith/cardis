# Corpus report (Phase 0)

Generated 2026-11-07 from the validated GitHub route
(`docs/research/corpus-sources.md`). Binaries live in gitignored `corpus/`;
this report and `manifests/corpus-manifest.csv` are the committed record.

## Totals

- Downloaded files: 2527
- Unique files (by SHA-256): 1824 (1442 parts, 382 products)
- Duplicate copies removed by dedupe: 703
- Split: dev 1751 / held-out 73 (grouped by repo/author, per ADR-0001)
- Size: min 11 B / median 139307 B / max 375670078 B
  (largest: `diseño_3d/moldes/diente_superior/diente_superior_molde.CATPart`, Apoloo13/ASE_III)

## Quality

Container-magic scan (first 8 bytes must be `V5_CFV2\0`): 1818/1824
unique files are genuine CATIA V5 containers. The 6 flagged files
(`magic_ok=no` in the manifest) are mislabeled non-binaries (text notes,
an HTML page, a placeholder template, a test dummy) — kept for provenance,
excluded from fitness by the column.

- `CATIA/CATIA_vol/test_tolerence.CATPart` (224643 B) — povdoigt/SP-02
- `C-AMEDEO-FRAMEWORK/CA-DEOPTIMISE/CAD-DESIGN/H2-BWB-Q100-CONF0000/AAA-ARCHITECTURES_AIRFRAMES_AERODYNAMICS/CE-CAD-Q100-AAA-ATA-53-FUSELAGE/CC/CE-CC-CAD-Q100-AAA-ATA-53-10-STRUCTURE-1/CI/CE-CC-CI-CAD-Q100-AAA-ATA-53-10-01-COMPONENT-1/3DModels/fpb_assy_v3.CATPart` (528 B) — AmedeoPelliccia/Robbbo-T_OLD
- `C-AMEDEO-FRAMEWORK/CA-DEOPTIMISE/CAD-DESIGN/H2-BWB-Q100-CONF0000/AAA-ARCHITECTURES_AIRFRAMES_AERODYNAMICS/CE-CAD-Q100-AAA-ATA-53-FUSELAGE/CC/CE-CC-CAD-Q100-AAA-ATA-53-10-STRUCTURE-1/CI/CE-CC-CI-CAD-Q100-AAA-ATA-53-10-01-COMPONENT-1/3DModels/fpb_assy_v3.CATProduct` (464 B) — AmedeoPelliccia/Robbbo-T_OLD
- `CAAxPDMInterfaces.edu/InputData/DocCheck/MyTextDocCheck.CATPart` (40 B) — zhoujason457-stack/CAA_PrjSrc
- `caa_new/tests/dummy.CATPart` (35 B) — huanhuan233/CAAclean
- `templates/AssemblyTemplate.CATProduct` (11 B) — engine0751/Parametric-Assembly-Generator-Drawing-Automation-VBA-

## Per-repo

| Repo | Files | Unique |
|---|---|---|
| SSadayuki/B31CAADoc | 784 | 752 |
| zhoujason457-stack/CAA_PrjSrc | 640 | 52 |
| povdoigt/SP-02 | 639 | 560 |
| hssnadr/HTBX_01Ressources | 125 | 124 |
| Apoloo13/ASE_III | 111 | 111 |
| dolganin/SO_SPIDAR300 | 74 | 72 |
| Guilherme115/Motor-V6 | 73 | 73 |
| huanhuan233/CAAclean | 64 | 64 |
| HOLYNOTBAD/holydrone | 7 | 7 |
| Dictor/HaneulMyo | 5 | 5 |
| engine0751/Parametric-Assembly-Generator-Drawing-Automation-VBA- | 2 | 1 |
| AmedeoPelliccia/Robbbo-T_OLD | 2 | 2 |
| DLR-AMR/t8data | 1 | 1 |

## Version coverage (per-file detected)

Per-file CATIA release comes from the embedded CNEXTINFOS marker
(ticket #13; `scripts/triage/backfill_version.py` backfills the
manifest), not from paths or repo metadata. Separately, 124 unique files
carry a repo-level reported version (`reported_version` column, V5R21).

Detection over the 1818 magic_ok files reproduces the Phase 1 evidence
note (docs/evidence/2026-11-07-container-triage.md, "Per-file version
marker"):

- Marker within the first 8 KB: 1402/1818 (77.1%).
- Recovered by the 64 KB fallback window: +78 -> 1480/1818 (81.4%).
- No marker, `unknown` bucket (map decision on ticket #4): 338/1818
  (18.6%).
- **Official coverage (2027-01-01): 1,739/1,818 (95.7%)** with the current detector, in the same 64 KB.
  Measured on development files: 259 of the 338 rows the manifest records as `unknown` now get a version;
  held-out rows keep their manifest value. The two lines above and the manifest column predate the pre-R15 law
  ([dyn-976](evidence/2027-01-01-dyn-976-version-census.md)).

The 41 distinct release tokens span V5R15-V5R24; the leading ones in the
8 KB window are V5R19SP0HF0 (561), V5R21SP0HF0 (322) and V5R20SP0HF0
(132). Per-file values live in the manifest's `detected_version` column
(empty for the 6 non-container files, so its `unknown` count stays
comparable to the evidence's 338); the full distribution and the
8 KB-window view are in docs/evidence/data/header-scan.csv.

Regenerate the column with:
`.venv/bin/python -I scripts/triage/backfill_version.py`.

## Verification

- Every LFS-backed file digest-verified against its Git LFS pointer oid at
  download time.
- Spot-check: 10 random unique files re-hashed after download —
  0 mismatches.
- Failures: 0

## Acceptance (ROADMAP Phase 0)

- Manifest complete: yes — `manifests/corpus-manifest.csv`, one row per
  unique digest with source URL, reported version, size, split.
- Spot-check digests reproduce: yes.
- Version coverage summarized: above; now per-file detected (Phase 1, ticket #13).
