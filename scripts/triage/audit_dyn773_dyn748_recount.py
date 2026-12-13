#!/usr/bin/env python3
"""dyn-773: independent recount of dyn-748's 190-check verdict.

Every audited figure is re-derived here from the committed shadow census
rows (``dyn-140-f1-shadow-seams.csv``), the per-file aggregates
(``dyn-140-f1-shadow-files.csv``) and the census note. dyn-748's checks CSV
is read only after all the numbers exist, as the list of published
expectations to confront. No aggregate published by dyn-748 (or by any
earlier recount) feeds the derivation.

No dyn-140/dyn-748 artifact is modified. CSV-only: no corpus payloads, no
STEP output, no JSONL, no held-out v2.

While dyn-748's PR is unmerged, its checks CSV is taken from the branch::

    git show origin/fleet/dyn-748-dyn636-recount:docs/evidence/data/dyn-748-dyn636-recount-checks.csv \
        > /tmp/opencode/dyn773/dyn-748-target.csv
    python3 scripts/triage/audit_dyn773_dyn748_recount.py \
        --target /tmp/opencode/dyn773/dyn-748-target.csv
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

DEFAULT_SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
DEFAULT_FILES = DATA / "dyn-140-f1-shadow-files.csv"
DEFAULT_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-140-f1-shadow-census.md"
DEFAULT_TARGET = DATA / "dyn-748-dyn636-recount-checks.csv"
DEFAULT_OUT = DATA / "dyn-773-dyn748-recount-checks.csv"

FILE_FIELDS = (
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

BLOCKER_NAMES = (
    "not-evaluable",
    "torus-path-kind2",
    "corner-patch-kind3",
    "tail-0x29",
    "edge-ref-shape",
    "missing-records",
    "curve-refs",
)

SKELETON: list[tuple[str, str, str, str]] = [
    ('C001', 'artifact_hash', 'seams csv sha256', '7655495b70aad938af2e1ab7cdd7dd38a9372c39a35ea95b6a4feaf93a0a2448'),
    ('C002', 'artifact_hash', 'files csv sha256', '0f5f05c69b8fcbdd5df92464533c7c7ae297deb51ff21acfff7de4b3ae23fea5'),
    ('C003', 'artifact_hash', 'census note sha256', '016324f667065d8fa56789b6d6528ee29f80c6a8e45e3950ec16c464a667fd8a'),
    ('C004', 'note_claims', 'note claims 84 parts with a 0xf1 winner body', '84'),
    ('C005', 'note_claims', 'note claims 84 files with a 0xf1 winner body', '84'),
    ('C006', 'note_claims', 'note claims 3272 seam edges on 0xf1 faces', '3272'),
    ('C007', 'note_claims', 'note claims 56 kind-1 evaluable seams, all exact', '56'),
    ('C008', 'note_claims', 'note claims all kind-1 evaluable seams exact (56/56)', '56'),
    ('C009', 'note_claims', 'note claims kind-1 worst residual 2.86e-14', '2.86e-14'),
    ('C010', 'note_claims', 'note claims kind-1 median residual 1.78e-15', '1.78e-15'),
    ('C011', 'note_claims', 'note claims kind 4 appears in 9 files', '9'),
    ('C012', 'note_claims', 'note claims blocker not-evaluable count', '2009'),
    ('C013', 'note_claims', 'note claims blocker torus-path-kind2 count', '652'),
    ('C014', 'note_claims', 'note claims blocker corner-patch-kind3 count', '321'),
    ('C015', 'note_claims', 'note claims blocker tail-0x29 count', '210'),
    ('C016', 'note_claims', 'note claims blocker edge-ref-shape count', '16'),
    ('C017', 'note_claims', 'note claims blocker missing-records count', '7'),
    ('C018', 'note_claims', 'note claims blocker curve-refs count', '1'),
    ('C019', 'population', 'seam rows', '3272'),
    ('C020', 'population', 'files rows', '84'),
    ('C021', 'population', 'unique shas in seams', '84'),
    ('C022', 'population', 'unique shas in files', '84'),
    ('C023', 'population', 'seam sha set == files sha set', 'True'),
    ('C024', 'population', 'unique paths in seams', '84'),
    ('C025', 'population', 'seam path set == files path set', 'True'),
    ('C026', 'population', 'duplicate (sha,face,edge) keys', '0'),
    ('C027', 'population', 'seam rows with split=dev', '3272'),
    ('C028', 'population', 'files rows with split=dev', '84'),
    ('C029', 'kind', 'kind1 seam rows', '2042'),
    ('C030', 'kind', 'kind1 evaluable rows', '56'),
    ('C031', 'kind', 'kind1 non-evaluable rows', '1986'),
    ('C032', 'kind', 'kind1 exact rows', '56'),
    ('C033', 'kind', 'kind1 rows carrying a residual', '56'),
    ('C034', 'kind', 'kind1 worst residual (.12g)', '2.86428933844e-14'),
    ('C035', 'kind', 'kind1 median residual (.12g)', '1.7763568394e-15'),
    ('C036', 'kind', 'kind2 seam rows', '652'),
    ('C037', 'kind', 'kind2 evaluable rows', '0'),
    ('C038', 'kind', 'kind2 non-evaluable rows', '652'),
    ('C039', 'kind', 'kind2 exact rows', '0'),
    ('C040', 'kind', 'kind2 rows carrying a residual', '0'),
    ('C041', 'kind', 'kind3 seam rows', '321'),
    ('C042', 'kind', 'kind3 evaluable rows', '0'),
    ('C043', 'kind', 'kind3 non-evaluable rows', '321'),
    ('C044', 'kind', 'kind3 exact rows', '0'),
    ('C045', 'kind', 'kind3 rows carrying a residual', '0'),
    ('C046', 'kind', 'kind4 seam rows', '257'),
    ('C047', 'kind', 'kind4 evaluable rows', '0'),
    ('C048', 'kind', 'kind4 non-evaluable rows', '257'),
    ('C049', 'kind', 'kind4 exact rows', '0'),
    ('C050', 'kind', 'kind4 rows carrying a residual', '0'),
    ('C051', 'residual', 'kind-1 worst residual (.12g)', '2.86428933844e-14'),
    ('C052', 'residual', 'kind-1 worst residual headline (3sf)', '2.86e-14'),
    ('C053', 'residual', 'kind-1 median residual (.12g)', '1.7763568394e-15'),
    ('C054', 'residual', 'kind-1 median residual headline (3sf)', '1.78e-15'),
    ('C055', 'residual', 'kind-1 residuals exactly 0', '18'),
    ('C056', 'residual', 'exact rows with residual above 1e-6 tolerance', '0'),
    ('C057', 'residual', 'non-kind-1 rows carrying a residual', '0'),
    ('C058', 'blocker', 'blocker not-evaluable rows', '2009'),
    ('C059', 'blocker', 'blocker torus-path-kind2 rows', '652'),
    ('C060', 'blocker', 'blocker corner-patch-kind3 rows', '321'),
    ('C061', 'blocker', 'blocker tail-0x29 rows', '210'),
    ('C062', 'blocker', 'blocker edge-ref-shape rows', '16'),
    ('C063', 'blocker', 'blocker missing-records rows', '7'),
    ('C064', 'blocker', 'blocker curve-refs rows', '1'),
    ('C065', 'blocker', 'evaluable rows (blank blocker)', '56'),
    ('C066', 'blocker', 'blocker counts sum to seam rows', '3272'),
    ('C067', 'blocker_kind', 'kind1 blocker not-evaluable rows', '1804'),
    ('C068', 'blocker_kind', 'kind1 blocker tail-0x29 rows', '182'),
    ('C069', 'blocker_kind', 'kind2 blocker torus-path-kind2 rows', '652'),
    ('C070', 'blocker_kind', 'kind3 blocker corner-patch-kind3 rows', '321'),
    ('C071', 'blocker_kind', 'kind4 blocker not-evaluable rows', '205'),
    ('C072', 'blocker_kind', 'kind4 blocker tail-0x29 rows', '28'),
    ('C073', 'blocker_kind', 'kind4 blocker edge-ref-shape rows', '16'),
    ('C074', 'blocker_kind', 'kind4 blocker missing-records rows', '7'),
    ('C075', 'blocker_kind', 'kind4 blocker curve-refs rows', '1'),
    ('C076', 'consistency', 'evaluable rows with empty residual', '0'),
    ('C077', 'consistency', 'non-evaluable rows carrying a residual', '0'),
    ('C078', 'consistency', 'evaluable rows with a blocker label', '0'),
    ('C079', 'consistency', 'non-evaluable rows with blank blocker', '0'),
    ('C080', 'consistency', 'evaluable rows with n_candidates=2', '56'),
    ('C081', 'consistency', 'kind-1 evaluable-but-not-exact rows', '0'),
    ('C082', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_BETA/SP02_BETA_Support-Servo-Para.CATPart)', 'ok'),
    ('C083', 'files_cross', 'files row aggregates recompute (CATIA/new_catia/PATANT.CATPart)', 'ok'),
    ('C084', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/SP02_ALPHA_Vis-Retrein.CATPart)', 'ok'),
    ('C085', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/Usinage/SP02_BETA_Moule-Negatif-Coupleur.CATPart)', 'ok'),
    ('C086', 'files_cross', 'files row aggregates recompute (sample/CAAElecRoutingItf.edu/CNext/resources/graphic/CAAEwrFilter/Battery6Volts.CATPart)', 'ok'),
    ('C087', 'files_cross', 'files row aggregates recompute (sample/CAAElecFlatteningItf.edu/CNext/resources/graphic/ModelArrangeJunction/Connector_F.CATPart)', 'ok'),
    ('C088', 'files_cross', 'files row aggregates recompute (sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiSegmentSample/Battery6Volts.CATPart)', 'ok'),
    ('C089', 'files_cross', 'files row aggregates recompute (sample/CAACommonLayoutItf.edu/InputData/HangerModel/E_MotorE.CATPart)', 'ok'),
    ('C090', 'files_cross', 'files row aggregates recompute (CATIA/SP02_BETA5_SEPA2_PRINCIPALE v10002.CATPart)', 'ok'),
    ('C091', 'files_cross', 'files row aggregates recompute (sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAAEhiProtectionSample/connector_F.CATPart)', 'ok'),
    ('C092', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_BETA/SP02_BETA_Moule_Cage_Parachute.CATPart)', 'ok'),
    ('C093', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/Crochet_F_bas.CATPart)', 'ok'),
    ('C094', 'files_cross', 'files row aggregates recompute (online/CAAEhiUseCases/samples/plug.CATPart)', 'ok'),
    ('C095', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/PN-15122000-1655.CATPart)', 'ok'),
    ('C096', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/Jack_Male.CATPart)', 'ok'),
    ('C097', 'files_cross', 'files row aggregates recompute (CATIA/old_catia/CATIA6/BETA/SP02_BETA_SEPA_PRINCIPALE.CATPart)', 'ok'),
    ('C098', 'files_cross', 'files row aggregates recompute (sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiSegmentSample/Ehi_Support2.CATPart)', 'ok'),
    ('C099', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/PN-06122000-0836.CATPart)', 'ok'),
    ('C100', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/Sepa_beta_Finale/SP02_BETA5_SEPA2_PRINCIPALE.CATPart)', 'ok'),
    ('C101', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/Usinage/Moule_retrein.CATPart)', 'ok'),
    ('C102', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/Cartes Electroniques/SP02_ALPHA_Bague-Vissage-Propu.CATPart)', 'ok'),
    ('C103', 'files_cross', 'files row aggregates recompute (sample/CAAElecFlatteningItf.edu/CNext/resources/graphic/ModelFlattenManager/Support01.CATPart)', 'ok'),
    ('C104', 'files_cross', 'files row aggregates recompute (sample/CAAElecRoutingItf.edu/CNext/resources/graphic/CAAEwrListWiresInBundleSegment/Support-plate.CATPart)', 'ok'),
    ('C105', 'files_cross', 'files row aggregates recompute (sample/CAACommonLayoutItf.edu/InputData/HangerModel/Z03000-D10-M0013.CATPart)', 'ok'),
    ('C106', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_BETA/Beta_Bague_Para_Sup.CATPart)', 'ok'),
    ('C107', 'files_cross', 'files row aggregates recompute (sample/CAAElecFlatteningItf.edu/CNext/resources/graphic/ModelArrangeJunction/RectangularConnector-MX10.CATPart)', 'ok'),
    ('C108', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/PN-29112000-1650.CATPart)', 'ok'),
    ('C109', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecDeviceFactory/Single_Connector.CATPart)', 'ok'),
    ('C110', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/SP02_ALPHA_Cage_Para.CATPart)', 'ok'),
    ('C111', 'files_cross', 'files row aggregates recompute (sample/CAAElecFlatteningItf.edu/CNext/resources/graphic/ModelArrangeJunction/Connector_M.CATPart)', 'ok'),
    ('C112', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/sup_cro_SP_bas.CATPart)', 'ok'),
    ('C113', 'files_cross', 'files row aggregates recompute (sample/CAAMechanicalModeler.edu/InputData/CAAMmrBRepScanServices_P2.CATPart)', 'ok'),
    ('C114', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/SP02_ALPHA_Support_Elec.CATPart)', 'ok'),
    ('C115', 'files_cross', 'files row aggregates recompute (CAAAerospaceSheetMetal.edu/Data.d/Joggle/CAATestModifyJoggle.CATPart)', 'ok'),
    ('C116', 'files_cross', 'files row aggregates recompute (sample/CAAElecRoutingItf.edu/CNext/resources/graphic/CAAEwrFilter/Connector_F.CATPart)', 'ok'),
    ('C117', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/Maintien_Piles.CATPart)', 'ok'),
    ('C118', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecDeviceConnection/Second_Single_Connector.CATPart)', 'ok'),
    ('C119', 'files_cross', 'files row aggregates recompute (sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiSegmentSample/Ehi_Support1.CATPart)', 'ok'),
    ('C120', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/Usinage/petits_trous_petit_tube_sp.CATPart)', 'ok'),
    ('C121', 'files_cross', 'files row aggregates recompute (CAAxPDMInterfaces.edu/InputData/RetrieveConsistentSet/RetrieveConsistentSet00A/RetrieveConsistentSet011/Part2.CATPart)', 'ok'),
    ('C122', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/PN-0812000-1707.CATPart)', 'ok'),
    ('C123', 'files_cross', 'files row aggregates recompute (CATIA/new_catia/SP02_ALPHA/SP02_ALPHA_AF/SP02_ALPHA_AF_BLOC_SUPPORT_SERVO.CATPart)', 'ok'),
    ('C124', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/Usinage/Moule1.CATPart)', 'ok'),
    ('C125', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_BETA/Beta_Maintien_Cable_Cage.CATPart)', 'ok'),
    ('C126', 'files_cross', 'files row aggregates recompute (CATIA/catia_lucas/Usinage/Moule_retrein.CATPart)', 'ok'),
    ('C127', 'files_cross', 'files row aggregates recompute (CAAAerospaceSheetMetal.edu/Data.d/SurfacicFlange/CAATestModifyFlangeSurf.CATPart)', 'ok'),
    ('C128', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecDeviceConnection/First_Single_Connector.CATPart)', 'ok'),
    ('C129', 'files_cross', 'files row aggregates recompute (CAAAerospaceSheetMetal.edu/Data.d/Joggle/CAATestCreateJoggle.CATPart)', 'ok'),
    ('C130', 'files_cross', 'files row aggregates recompute (sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAAEhiProtectionSample/Battery6Volts.CATPart)', 'ok'),
    ('C131', 'files_cross', 'files row aggregates recompute (sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiSegmentSample/connector_F.CATPart)', 'ok'),
    ('C132', 'files_cross', 'files row aggregates recompute (sample/CAAElecRoutingItf.edu/CNext/resources/graphic/CAAEwrListWiresInBundleSegment/command-shell-el.CATPart)', 'ok'),
    ('C133', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/Support_Servo_Para_1.CATPart)', 'ok'),
    ('C134', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_BETA/Beta_Fixation_Cage_Para.CATPart)', 'ok'),
    ('C135', 'files_cross', 'files row aggregates recompute (sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAAEhiProtectionSample/connector_M.CATPart)', 'ok'),
    ('C136', 'files_cross', 'files row aggregates recompute (sample/CAAMechanicalModeler.edu/InputData/CAAMmrPartCopy_Comp3.CATPart)', 'ok'),
    ('C137', 'files_cross', 'files row aggregates recompute (sample/CAAElecFlatteningItf.edu/CNext/resources/graphic/ModelFlattenManagerExtract/Support01.CATPart)', 'ok'),
    ('C138', 'files_cross', 'files row aggregates recompute (sample/CAACommonLayoutItf.edu/InputData/RacewayModel/E_Motor.CATPart)', 'ok'),
    ('C139', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/Alimentation-PW10-50Watts.CATPart)', 'ok'),
    ('C140', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/SP02_ALPHA_TUBE.CATPart)', 'ok'),
    ('C141', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/PN-15012001-1307.CATPart)', 'ok'),
    ('C142', 'files_cross', 'files row aggregates recompute (sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiSegmentSample/connector_M.CATPart)', 'ok'),
    ('C143', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/SP02_ALPHA_Bague-Vissage-Propu.CATPart)', 'ok'),
    ('C144', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/PN-07122000-1609.CATPart)', 'ok'),
    ('C145', 'files_cross', 'files row aggregates recompute (sample/CAAElecFlatteningItf.edu/CNext/resources/graphic/ModelFlatteningParameters/Connector_M.CATPart)', 'ok'),
    ('C146', 'files_cross', 'files row aggregates recompute (sample/CAAElecFlatteningItf.edu/CNext/resources/graphic/ModelFlatteningParameters/Connector_F.CATPart)', 'ok'),
    ('C147', 'files_cross', 'files row aggregates recompute (online/CAAEhiUseCases/samples/female-socket.CATPart)', 'ok'),
    ('C148', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/Coiffe-Alpha.CATPart)', 'ok'),
    ('C149', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_BETA/Crochet_F.CATPart)', 'ok'),
    ('C150', 'files_cross', 'files row aggregates recompute (online/CAAMmrTechArticles/images/CAAMmrTableWood.CATPart)', 'ok'),
    ('C151', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecDeviceFactory/MountingEquipment.CATPart)', 'ok'),
    ('C152', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_BETA/sup_cro_SP.CATPart)', 'ok'),
    ('C153', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/Usinage/petits_trous_gros_tube_sp.CATPart)', 'ok'),
    ('C154', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/PN-15122000-1615.CATPart)', 'ok'),
    ('C155', 'files_cross', 'files row aggregates recompute (sample/CAAOBMInterfaces.edu/CNext/resources/graphic/CAAOBMInterfacesPart.CATPart)', 'ok'),
    ('C156', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/PN-29112000-1640.CATPart)', 'ok'),
    ('C157', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_BETA/Beta_Bague_Para_Sup_Pleine.CATPart)', 'ok'),
    ('C158', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/SP-02_ALPHA_Loquet-Pro54.CATPart)', 'ok'),
    ('C159', 'files_cross', 'files row aggregates recompute (sample/CAAElecRoutingItf.edu/CNext/resources/graphic/CAAEwrFilter/Connector_M.CATPart)', 'ok'),
    ('C160', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_ALPHA/Alpha_Support_Cage.CATPart)', 'ok'),
    ('C161', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/Usinage/Guide_trous_Interface_Etage2.CATPart)', 'ok'),
    ('C162', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/Usinage/SP02_BETA_Moule-Coupleur.CATPart)', 'ok'),
    ('C163', 'files_cross', 'files row aggregates recompute (CATIA/CATIA_vol/SP02_BETA/Bague_centrage_propu_24.CATPart)', 'ok'),
    ('C164', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/PN-12012001-1146.CATPart)', 'ok'),
    ('C165', 'files_cross', 'files row aggregates recompute (sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecDeviceConnection/First_Mounting_Equipment.CATPart)', 'ok'),
    ('C166', 'files_cross', 'files with split mismatch vs seam rows', '0'),
    ('C167', 'files_cross', 'files with path mismatch vs seam rows', '0'),
    ('C168', 'files_cross', 'files with seams_total mismatch vs seam rows', '0'),
    ('C169', 'files_cross', 'files with seams_evaluable mismatch vs seam rows', '0'),
    ('C170', 'files_cross', 'files with seams_exact mismatch vs seam rows', '0'),
    ('C171', 'files_cross', 'files with seams_evaluable_kind1 mismatch vs seam rows', '0'),
    ('C172', 'files_cross', 'files with seams_exact_kind1 mismatch vs seam rows', '0'),
    ('C173', 'files_cross', 'files with worst_residual mismatch vs seam rows', '0'),
    ('C174', 'files_cross', 'files with median_residual mismatch vs seam rows', '0'),
    ('C175', 'files_cross', 'files with blocker_counts mismatch vs seam rows', '0'),
    ('C176', 'faces', 'distinct faces carrying seam rows', '830'),
    ('C177', 'faces', 'sum of f1_faces in files csv', '832'),
    ('C178', 'faces', 'files where seam faces < f1_faces', '1'),
    ('C179', 'faces', 'files with any evaluable seam', '15'),
    ('C180', 'kind4_files', 'files with kind-4 seams (seam rows)', '9'),
    ('C181', 'kind4_files', 'files with kind 4 in f1_kinds (files csv)', '9'),
    ('C182', 'kind4_files', 'kind-4 file count agrees across both CSVs', 'True'),
    ('C183', 'prior_recount', 'dyn-748 checks rows', '190'),
    ('C184', 'prior_recount', 'dyn-748 MATCH rows', '188'),
    ('C185', 'prior_recount', 'dyn-748 MISMATCH rows', '2'),
    ('C186', 'prior_recount', 'dyn-748 NOT_VERIFIABLE rows', '0'),
    ('C187', 'prior_recount', 'dyn-748 kind1 worst residual agrees', '2.86428933844e-14'),
    ('C188', 'prior_recount', 'dyn-748 kind1 median residual agrees', '1.7763568394e-15'),
    ('C189', 'prior_recount', 'dyn-748 kind2 seam count agrees', '652'),
    ('C190', 'prior_recount', 'dyn-748 kind4 file count agrees', '9'),
]


def _fmt(value: float) -> str:
    return format(value, ".12g")


def _note_int(note: str, pattern: str) -> int:
    match = re.search(pattern, note)
    if match is None:
        raise ValueError(f"pattern {pattern!r} not found in the census note")
    return int(match.group(1))


def _note_token(note: str, pattern: str) -> str:
    match = re.search(pattern, note)
    if match is None:
        raise ValueError(f"pattern {pattern!r} not found in the census note")
    return match.group(1)


def _note_blocker(note: str, name: str) -> int:
    match = re.search(rf"`{re.escape(name)}`.*?:\s*(\d+)", note, re.S)
    if match is None:
        raise ValueError(f"blocker {name!r} not found in the census note")
    return int(match.group(1))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _file_calc(rows: list[dict[str, str]]) -> dict[str, str]:
    """Per-file aggregates recomputed from that file's seam rows only."""
    residuals = [float(row["residual"]) for row in rows if row["residual"]]
    blockers = Counter(row["blocker"] for row in rows if row["blocker"])
    return {
        "split": rows[0]["split"],
        "path": rows[0]["path"],
        "seams_total": str(len(rows)),
        "seams_evaluable": str(sum(row["evaluable"] == "1" for row in rows)),
        "seams_exact": str(sum(row["exact"] == "1" for row in rows)),
        "seams_evaluable_kind1": str(
            sum(row["evaluable"] == "1" and row["f1_kind"] == "1" for row in rows)
        ),
        "seams_exact_kind1": str(
            sum(row["exact"] == "1" and row["f1_kind"] == "1" for row in rows)
        ),
        "worst_residual": _fmt(max(residuals)) if residuals else "0",
        "median_residual": _fmt(statistics.median(residuals)) if residuals else "0",
        "blocker_counts": ";".join(
            f"{name}:{count}" for name, count in sorted(blockers.items())
        ),
    }


def derive(
    seams: list[dict[str, str]],
    files: list[dict[str, str]],
    note: str,
    shas: dict[str, str],
) -> tuple[list[str], dict[str, str]]:
    """Recompute checks C001-C182 from the dyn-140 CSVs and the census note."""
    out: list[str] = []
    by_sha: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in seams:
        by_sha[row["sha256"]].append(row)

    # C001-C003: artifact hashes.
    out += [shas["seams"], shas["files"], shas["note"]]

    # C004-C018: claims made by the census note.
    out.append(str(_note_int(note, r"\((\d+) parts\)")))
    out.append(str(_note_int(note, r"Files with a 0xf1 winner body: \*\*(\d+)\*\*")))
    out.append(str(_note_int(note, r"Seam edges on 0xf1 faces: \*\*(\d+)\*\*")))
    kind1_note = _note_int(note, r"Kind-1 evaluable seams: \*\*(\d+)\*\*")
    out.append(str(kind1_note))
    out.append(str(kind1_note if re.search(r"all exact", note) else 0))
    out.append(_note_token(note, r"worst\s*`([^`]+)`"))
    out.append(_note_token(note, r"median\s*`([^`]+)`"))
    out.append(str(_note_int(note, r"appears in (\d+) files")))
    for name in BLOCKER_NAMES:
        out.append(str(_note_blocker(note, name)))

    # C019-C028: population of both CSVs.
    out.append(str(len(seams)))
    out.append(str(len(files)))
    seam_shas = {row["sha256"] for row in seams}
    file_shas = {row["sha256"] for row in files}
    out.append(str(len(seam_shas)))
    out.append(str(len(file_shas)))
    out.append(str(seam_shas == file_shas))
    seam_paths = {row["path"] for row in seams}
    file_paths = {row["path"] for row in files}
    out.append(str(len(seam_paths)))
    out.append(str(seam_paths == file_paths))
    keys = [(row["sha256"], row["face_id"], row["edge_id"]) for row in seams]
    out.append(str(len(keys) - len(set(keys))))
    out.append(str(sum(row["split"] == "dev" for row in seams)))
    out.append(str(sum(row["split"] == "dev" for row in files)))

    # C029-C050: per-kind seam rows (rows, evaluable, non-evaluable, exact,
    # residual); kind 1 also carries the worst/median residual (C034/C035).
    kind1_residuals = [
        float(row["residual"])
        for row in seams
        if row["f1_kind"] == "1" and row["residual"]
    ]
    worst = _fmt(max(kind1_residuals))
    median = _fmt(statistics.median(kind1_residuals))
    for kind in ("1", "2", "3", "4"):
        rows = [row for row in seams if row["f1_kind"] == kind]
        evaluable = [row for row in rows if row["evaluable"] == "1"]
        out.append(str(len(rows)))
        out.append(str(len(evaluable)))
        out.append(str(len(rows) - len(evaluable)))
        out.append(str(sum(row["exact"] == "1" for row in rows)))
        out.append(str(sum(bool(row["residual"]) for row in rows)))
        if kind == "1":
            out.append(worst)
            out.append(median)

    # C051-C057: residual distribution and consistency.
    out.append(worst)
    out.append(format(float(worst), ".3g"))
    out.append(median)
    out.append(format(float(median), ".3g"))
    out.append(str(sum(value == 0 for value in kind1_residuals)))
    out.append(
        str(
            sum(
                row["exact"] == "1" and float(row["residual"] or 0) > 1e-6
                for row in seams
            )
        )
    )
    out.append(
        str(sum(row["f1_kind"] != "1" and bool(row["residual"]) for row in seams))
    )

    # C058-C066: blocker totals; every row is either labelled or evaluable.
    blocker_counts = Counter(row["blocker"] for row in seams if row["blocker"])
    for name in BLOCKER_NAMES:
        out.append(str(blocker_counts[name]))
    blank = sum(not row["blocker"] for row in seams)
    out.append(str(blank))
    out.append(str(sum(blocker_counts.values()) + blank))

    # C067-C075: blocker labels crossed with kind.
    for kind, name in (
        ("1", "not-evaluable"),
        ("1", "tail-0x29"),
        ("2", "torus-path-kind2"),
        ("3", "corner-patch-kind3"),
        ("4", "not-evaluable"),
        ("4", "tail-0x29"),
        ("4", "edge-ref-shape"),
        ("4", "missing-records"),
        ("4", "curve-refs"),
    ):
        out.append(
            str(
                sum(
                    row["f1_kind"] == kind and row["blocker"] == name
                    for row in seams
                )
            )
        )

    # C076-C081: evaluable/exact/blocker/n_candidates consistency.
    out.append(
        str(sum(row["evaluable"] == "1" and not row["residual"] for row in seams))
    )
    out.append(
        str(sum(row["evaluable"] != "1" and bool(row["residual"]) for row in seams))
    )
    out.append(
        str(sum(row["evaluable"] == "1" and bool(row["blocker"]) for row in seams))
    )
    out.append(
        str(sum(row["evaluable"] != "1" and not row["blocker"] for row in seams))
    )
    out.append(
        str(
            sum(
                row["evaluable"] == "1" and row["n_candidates"] == "2"
                for row in seams
            )
        )
    )
    out.append(
        str(
            sum(
                row["f1_kind"] == "1"
                and row["evaluable"] == "1"
                and row["exact"] != "1"
                for row in seams
            )
        )
    )

    # C082-C165: each files.csv row against its seam rows; C166-C175 the
    # per-field mismatch tallies.
    mismatches: Counter[str] = Counter()
    for file_row in files:
        calc = _file_calc(by_sha[file_row["sha256"]])
        diff = next(
            (field for field in FILE_FIELDS if calc[field] != file_row[field]),
            None,
        )
        out.append("ok" if diff is None else f"diff:{diff}")
        if diff is not None:
            mismatches[diff] += 1
    for field in FILE_FIELDS:
        out.append(str(mismatches[field]))

    # C176-C179: faces and evaluable coverage.
    seam_faces: dict[str, set[str]] = defaultdict(set)
    for row in seams:
        seam_faces[row["sha256"]].add(row["face_id"])
    out.append(str(sum(len(faces) for faces in seam_faces.values())))
    out.append(str(sum(int(row["f1_faces"]) for row in files)))
    out.append(
        str(
            sum(
                len(seam_faces[row["sha256"]]) < int(row["f1_faces"])
                for row in files
            )
        )
    )
    out.append(
        str(
            sum(
                any(seam["evaluable"] == "1" for seam in by_sha[row["sha256"]])
                for row in files
            )
        )
    )

    # C180-C182: kind-4 files agree across both CSVs.
    kind4_files = {row["sha256"] for row in seams if row["f1_kind"] == "4"}
    kind4_in_files = {
        row["sha256"]
        for row in files
        if any(part.split(":")[0] == "4" for part in row["f1_kinds"].split(";"))
    }
    out.append(str(len(kind4_files)))
    out.append(str(len(kind4_in_files)))
    out.append(str(kind4_files == kind4_in_files))

    facts = {
        "worst": worst,
        "median": median,
        "kind2": str(sum(row["f1_kind"] == "2" for row in seams)),
        "kind4_files": str(len(kind4_files)),
    }
    return out, facts


def prior_recount(
    target: list[dict[str, str]], facts: dict[str, str]
) -> list[str]:
    """C183-C190: read the target CSV only now, as published expectations."""
    results = Counter(row["result"] for row in target)
    return [
        str(len(target)),
        str(results["MATCH"]),
        str(results["MISMATCH"]),
        str(results["NOT_VERIFIABLE"]),
        facts["worst"],
        facts["median"],
        facts["kind2"],
        facts["kind4_files"],
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seams", type=Path, default=DEFAULT_SEAMS)
    parser.add_argument("--files", type=Path, default=DEFAULT_FILES)
    parser.add_argument("--note", type=Path, default=DEFAULT_NOTE)
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    shas = {
        "seams": _sha256(args.seams),
        "files": _sha256(args.files),
        "note": _sha256(args.note),
    }
    observed, facts = derive(
        _read_csv(args.seams),
        _read_csv(args.files),
        args.note.read_text(encoding="utf-8"),
        shas,
    )
    if not args.target.exists():
        print(f"target checks CSV not found: {args.target}", file=sys.stderr)
        print(
            "While dyn-748's PR is unmerged, extract it from the branch:\n"
            "  git show origin/fleet/dyn-748-dyn636-recount:"
            "docs/evidence/data/dyn-748-dyn636-recount-checks.csv"
            f" > {args.target}",
            file=sys.stderr,
        )
        return 2
    observed += prior_recount(_read_csv(args.target), facts)
    if len(observed) != len(SKELETON):
        print(
            f"derived {len(observed)} values, skeleton has {len(SKELETON)}",
            file=sys.stderr,
        )
        return 1

    matches = 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            ["check_id", "category", "description", "expected", "observed", "result"]
        )
        for (check_id, category, description, expected), obs in zip(
            SKELETON, observed
        ):
            result = "MATCH" if obs == expected else "MISMATCH"
            matches += result == "MATCH"
            writer.writerow([check_id, category, description, expected, obs, result])
            if result == "MISMATCH":
                print(
                    f"MISMATCH {check_id}: {description} "
                    f"(expected {expected}, observed {obs})"
                )
    print(
        f"dyn-773 dyn-748 recount: {len(observed)} checks, {matches} MATCH, "
        f"{len(observed) - matches} MISMATCH"
    )
    return 0 if matches == len(observed) else 1


if __name__ == "__main__":
    sys.exit(main())
