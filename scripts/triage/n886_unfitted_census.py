#!/usr/bin/env python3
"""dyn-886: census of unfitted solid faces on the 222 Dev parts of issue #1192.

Wraps the real production path of ``scripts/triage/exact_step_emitter.py``
(``emit_exact_step`` -> ``_emit_from_groups``: shell closure,
``refine_face_groups``, decoded B-splines, store curves,
``fit_unfitted_from_store``, re-indexing, ``extract_closed_components``)
without copying it, captures the final closed-solid face groups that received
no surface, and measures why each one stayed unfitted.

Per unfitted solid face, the scan records geometry (triangles, distinct
vertices, bbox diagonal, area, edge components, max internal dihedral),
planarity and open-gate family residuals (plane, cylinder, cone, sphere,
torus at ``PROBE_TOL_MM = 1.0``), fitter gate-refusal probes, unsplit
parent fit probes (for ``record-subsplit`` groups), sliver-absorbability
(``sliver_absorb.absorb_slivers``), and whether any store surface record
(decoded B-spline or E5 ``0xc8``/``0xc9``/``0xca``/``0xcb``/``0xcc``/
``0xd2``/``0xd3``) lies within ``1e-3 mm`` or ``1e-2 mm`` of all distinct
vertices.

``--scan`` writes one JSONL row per part (external runtime path, never
committed).  ``--build`` reads that JSONL, writes
``docs/evidence/data/dyn886-unfitted-faces.csv`` and
``docs/evidence/data/dyn886-unfitted-parts.csv``, and splices the ranked
cause table into ``docs/evidence/2026-12-22-dyn-886-unfitted-faces.md``.
``--check`` needs no corpus: it verifies both CSVs, their cross-table
aggregation, and the note's table byte-for-byte.

Dev split only (ADR-0005): every part is checked against
``manifests/corpus-manifest.csv`` (``split == "dev"``) and any path holding
a held-out marker is refused before touching disk.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import io
import json
import math
import mmap
import signal
import struct
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
NOTE = ROOT / "docs" / "evidence" / "2026-12-22-dyn-886-unfitted-faces.md"
FACES_CSV = DATA / "dyn886-unfitted-faces.csv"
PARTS_CSV = DATA / "dyn886-unfitted-parts.csv"
CAUSES_CSV = DATA / "dyn886-unfitted-causes.csv"

BEGIN = "<!-- dyn-886:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-886:result-table:end -->"

TOL_MM = 1e-3
NEAR_TOL_MM = 1e-2
PROBE_TOL_MM = 1.0
SOFT_DIAG_S = 95.0
BSPLINE_SUBSET_POINTS = 16
DENSE_GRID = 24
DENSE_MAX_ITER = 48
DENSE_TOP_K = 3
HELDOUT_MARKERS = ("heldout-v2", "heldout_v2", "heldout")

#: Exact 222 (sha12, local_path) Dev parts listed in GitHub issue #1192.
ISSUE_1192_PARTS: tuple[tuple[str, str], ...] = (
    ('006395786be0', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/_NPart#194294.CATPart'),
    ('026d67260073', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/POWER_SUPPLY/RSP320/_NPart#308450.CATPart'),
    ('02ff71f5b7a3', 'corpus/povdoigt/SP-02/CATIA/catia_lucas/Composants_Generiques/ST3215_Servo.CATPart'),
    ('03b5adb6c020', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v1/lengua_6.CATPart'),
    ('059d871a5f0b', 'corpus/SSadayuki/B31CAADoc/online/CAAScdStrUseCases/samples/EditCoping/Shell_VStf_006.1.CATPart'),
    ('084841b3a206', 'corpus/SSadayuki/B31CAADoc/online/CAAScdPstUseCases/samples/CAAPstPad1_1.CATPart'),
    ('087f12bdaf05', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecSupport/Case2/Multi-branchable1.CATPart'),
    ('0b89e6a34a50', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/lengua_8.CATPart'),
    ('0e29aeff30cb', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/CONTROL_BOARD/Plexiglass_Bottom.CATPart'),
    ('0eaa4a6d73ec', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v1/lengua_8.CATPart'),
    ('0ece01cfa77e', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_BETA5_SEPA2_BAGUE-RETENUE.CATPart'),
    ('0f18f7721733', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAAEhiProtectionSample/Multi-branchable1.CATPart'),
    ('124ca5f20730', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecSupport/Case3/Multi-branchable1.CATPart'),
    ('1806b46f94cc', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Usinage/Gabarit_Trous_Para_Elec_Alpha.CATPart'),
    ('19be2c11ec1b', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Carte_elec_finales/SMD_L2.8-W2.8_ILPS28QSWTR~SMD_L2.8-W2.8_ILPS28QSWTR~7Q6T.CATPart'),
    ('1ee458de940a', 'corpus/povdoigt/SP-02/CATIA/preparation_commande_sepa/SP02_ALPHA_BETA_SEPA/SP02_ALPHA5_SEPA2_LOQUET_RESSORT.CATPart'),
    ('1f516ad5e568', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/main.CATPart'),
    ('1f9685813701', 'corpus/SSadayuki/B31CAADoc/online/CAAScdSddUseCases/samples/CAASddCreateStiffener.CATPart'),
    ('223c9965ae17', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/STRUCTURE/CASE/Case_Top_Front.CATPart'),
    ('234b04f89276', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/_standard/TerminalBlock10_CI.CATPart'),
    ('24e92c749608', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Carte_elec_finales/RunCam Thumb Pro V2.CATPart'),
    ('25122b070f39', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAAEhiProtectionSample/Corrugate002-2004_01_28-12_51_56_045.CATPart'),
    ('256e0fd42800', 'corpus/SSadayuki/B31CAADoc/online/CAAScdStrUseCases/samples/CreateCoping/BottShell_LStf_003.1.CATPart'),
    ('26075374acf9', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/CONTROL_BOARD/Hitbox_ControlBoardCase.CATPart'),
    ('26504a08b641', 'corpus/Dictor/HaneulMyo/model/Guntle.ver5.CATPart'),
    ('278015fe3d3d', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiBranchableSample/BranchableBundleSegment31.CATPart'),
    ('28a7585a1d91', 'corpus/Apoloo13/ASE_III/diseño_3d/teeth/upper_teeth/UPPER_teeth_blend_lqstl001_2.CATPart'),
    ('28b45358ed37', 'corpus/Apoloo13/ASE_III/diseño_3d/cachete/cachete_palanca_inferior_mirror.CATPart'),
    ('2a9bc7f3b6b6', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA5_SEPA2_(trouver-un-nom) .CATPart'),
    ('2bfc85fd0179', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_BETA/SP02_BETA5_SEPA2_PRINCIPALE.CATPart'),
    ('2c5d25429b84', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/tensor/resorte_tensor.CATPart'),
    ('2d92b6996a45', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/CONTROL_BOARD/TerminalBlockCI.CATPart'),
    ('2e6108a2cf51', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/STRUCTURE/MainFoam.CATPart'),
    ('2f59686f3623', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiBranchableSample/BranchableBundleSegment41.CATPart'),
    ('321f6e7c8683', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/tensor/presionado.CATPart'),
    ('335031e79838', 'corpus/SSadayuki/B31CAADoc/online/CAAScdPspUseCases/samples/V-GLOBE-FL-HW-RF-150-4in.CATPart'),
    ('341bd488e61d', 'corpus/Apoloo13/ASE_III/diseño_3d/frente/frente_&_UPPER_teeth.CATPart'),
    ('36c8ae72adc2', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA5_SEPA2_SUPPORT_MOTEUR.CATPart'),
    ('3a04c0a7840b', 'corpus/zhoujason457-stack/CAA_PrjSrc/CAAStructureInterfaces.edu/CNext/resources/graphic/CAASDD_Design_Unit.CATPart'),
    ('3a0f71e84397', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/TouchRows_Support.CATPart'),
    ('3d9e3fe61afd', 'corpus/SSadayuki/B31CAADoc/sample/CAAManufacturingItf.edu/CNext/resources/graphic/CAAMaiUdfFor2DProfileContouringInstance.CATPart'),
    ('3e322eab99c6', 'corpus/povdoigt/SP-02/CATIA/preparation_commande_sepa/SP02_ALPHA_BETA_SEPA/SP02_ALPHA5_SEPA2_ECROU.CATPart'),
    ('3e802cad6b8d', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/STRUCTURE/CASE/Case_Top_Footprint.CATPart'),
    ('3f72f37af40d', 'corpus/SSadayuki/B31CAADoc/online/CAAScdStrUseCases/samples/CreateCutout/Plate_0053.CATPart'),
    ('3fc4306983ff', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA5_SEPA2_CAPUCHON.CATPart'),
    ('3fe33236959e', 'corpus/povdoigt/SP-02/CATIA/preparation_commande_sepa/SP02_ALPHA_BETA_SEPA/_NPart#194294.CATPart'),
    ('40d765c7896d', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/_standard/M2.5_Nut.CATPart'),
    ('4184a863298c', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v1/lengua_5.CATPart'),
    ('4436caff13c9', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/TOP_PLATFORM/DB25_Female.CATPart'),
    ('44e63faa2d9a', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/_standard/M2.5_SerratedWasher.CATPart'),
    ('482a129f7ee3', 'corpus/SSadayuki/B31CAADoc/sample/CAAManufacturingItf.edu/CNext/resources/graphic/CAAMaiDumpToolPath7.CATPart'),
    ('49634184566d', 'corpus/povdoigt/SP-02/CATIA/old_catia/CATIA1/SEPA/RAIL.CATPart'),
    ('49b5981a0a13', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiSegmentSample/Ehi_Support2.CATPart'),
    ('49d43a336870', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/disco_2.CATPart'),
    ('4a21610fa101', 'corpus/povdoigt/SP-02/CATIA/catia_lucas/SEPARATION/SP02_ALPHA5_SEPA2_PRINCIPALE_1.CATPart'),
    ('4a56bca54697', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/tensor/presionador.CATPart'),
    ('4ad53b87c35a', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA5_SEPA2_MINI_RESSORTS.CATPart'),
    ('4dfef8f2d50b', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiBranchableSample/Multi-branchable6.CATPart'),
    ('4ea3214ae87e', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA5_SEPA2_BAGUE_VSF_N1.CATPart'),
    ('4f3ac4728a38', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Carte_elec_finales/SW-SMD_RM3AF-16R-V-B~SW-SMD_RM3AF-16R-V-B~iaXJ.CATPart'),
    ('4ff7b61bf8c6', 'corpus/povdoigt/SP-02/CATIA/preparation_commande_sepa/SP02_ALPHA_BETA_SEPA/Composant31.CATPart'),
    ('505a36f64a44', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/Ehi_Support2.CATPart'),
    ('507fdc4b9286', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Sepa_beta_Finale/SP02_BETA5_SEPA2_PRINCIPALE.CATPart'),
    ('51ec64afaa8f', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Usinage/Moule_retrein.CATPart'),
    ('52ac4219608d', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SEPARATION/Bague exeterieur.CATPart'),
    ('531350af90bc', 'corpus/SSadayuki/B31CAADoc/sample/CAAPlantShipInterfaces.edu/CNext/resources/graphic/P_Ve_6b52067b_1c44_419bd454_4adf.CATPart'),
    ('53d96aad3d19', 'corpus/Apoloo13/ASE_III/diseño_3d/mecanismos/movimiento_labios/manguera.CATPart'),
    ('554ef6339fcf', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/TouchCols_Solders.CATPart'),
    ('5689954c867a', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/_standard/M3x16_CHC.CATPart'),
    ('58ed8b2875b2', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Pinza/PINZA_DERECHA.CATPart'),
    ('5a1aadd6757d', 'corpus/povdoigt/SP-02/CATIA/preparation_commande_sepa/SP02_ALPHA_BETA_SEPA/CONE.CATPart'),
    ('5a5396cd8f61', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecSupport/Case1/Multi-branchable1.CATPart'),
    ('5a982112b4f5', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/_standard/M4x10_Poelier.CATPart'),
    ('5bd16caf5198', 'corpus/SSadayuki/B31CAADoc/online/CAAScdStrUseCases/samples/CreateCoping/Shell_VStf_005.1.CATPart'),
    ('5ce1efb5f265', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/ac1.CATPart'),
    ('5d60f707f853', 'corpus/Apoloo13/ASE_III/diseño_3d/mandibula/mandibula.CATPart'),
    ('5f63b708f124', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Composants_Generiques/ST3215_Servo.CATPart'),
    ('60a5d1d99ed0', 'corpus/Apoloo13/ASE_III/diseño_3d/cachete/servo_disco.CATPart'),
    ('60b36a5dfc8f', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA/SP02_ALPHA_Cage_Para.CATPart'),
    ('614bd5f7e31e', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/_standard/M4_Nut.CATPart'),
    ('6193dcab9646', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA5_SEPA2_ECROU.CATPart'),
    ('6489ed166ecf', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/LedStrips_WireControl_final.CATPart'),
    ('673e7e305b5c', 'corpus/Apoloo13/ASE_III/diseño_3d/cachete/mandibula_palanca_izquierda.CATPart'),
    ('6833358e2f84', 'corpus/povdoigt/SP-02/CATIA/preparation_commande_sepa/SP02_ALPHA_BETA_SEPA/ECROU (1).CATPart'),
    ('691bc4c0a537', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/MPU6050_Solders.CATPart'),
    ('69b2946e403b', 'corpus/povdoigt/SP-02/CATIA/old_catia/CATIA5/ALPHA/SP02_ALPHA_SEPA/SP02_ALPHA_SEPA_PRINCIPALE.CATPart'),
    ('6a92634b42b9', 'corpus/Dictor/HaneulMyo/model/HandUp.Final.CATPart'),
    ('6b05e15dfe31', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/TOP_PLATFORM/DB9_Female.CATPart'),
    ('6c6a2e9f3d5f', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Pinza/PINZA_IZQUIERDA.CATPart'),
    ('6dc601c83817', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/_standard/M3x20_CHC.CATPart'),
    ('6dfa89862f30', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecSupport/Case5/Multi-branchable1.CATPart'),
    ('70f0c9818097', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/_standard/M3x10_CHC.CATPart'),
    ('72e19c621908', 'corpus/SSadayuki/B31CAADoc/sample/CAAAssemblyUI.edu/CNext/resources/graphic/Nut.CATPart'),
    ('745b831d78fa', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/POWER_SUPPLY/Tight2.CATPart'),
    ('76bba22760d3', 'corpus/Apoloo13/ASE_III/diseño_3d/modelos_originales/lengua_medidas.CATPart'),
    ('77645787e3e5', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecConnect/Part3.CATPart'),
    ('7923455085a6', 'corpus/povdoigt/SP-02/CATIA/preparation_commande_sepa/SP02_ALPHA_BETA_SEPA/SP02_ALPHA5_SEPA2_BAGUE_VSF_N1.CATPart'),
    ('7adab700e597', 'corpus/povdoigt/SP-02/CATIA/preparation_commande_sepa/SP02_ALPHA_BETA_SEPA/SP02_ALPHA5_SEPA2_STRUCTURE.CATPart'),
    ('7b0a27674da7', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA/Bague exeterieur.CATPart'),
    ('7bfee99f85f2', 'corpus/huanhuan233/CAAclean/连接关系示例数据/连接关系示例数据/512.001 A.CATPart'),
    ('7cd94e29c4ad', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/lengua_3.CATPart'),
    ('802a113eb42b', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/CONE.CATPart'),
    ('8372dba76349', 'corpus/Apoloo13/ASE_III/diseño_3d/cachete/cachete_palanca_inferior.CATPart'),
    ('839fb40ca8ec', 'corpus/SSadayuki/B31CAADoc/online/CAAScdStrUseCases/samples/CreateCoping/Design_Unit_008.CATPart'),
    ('842294f4694f', 'corpus/SSadayuki/B31CAADoc/sample/CAAManufacturingItf.edu/CNext/resources/graphic/CAAMaiDumpToolPath8.CATPart'),
    ('842b5557792c', 'corpus/povdoigt/SP-02/CATIA/old_catia/CATIA3/SP02_Beta_Haut.CATPart'),
    ('86205bfb91f1', 'corpus/Apoloo13/ASE_III/diseño_3d/teeth/lower_teeth/LOWER_teeth_blend_lqstl001.CATPart'),
    ('86cb6a3e0a57', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/STRUCTURE/CASE/Case_Plexiglas_Front.CATPart'),
    ('87922c59fe7a', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecDeviceItf.edu/CNext/resources/graphic/PN-0812000-1707.CATPart'),
    ('8811e2f210dd', 'corpus/SSadayuki/B31CAADoc/online/CAAScdStrUseCases/samples/EditCoping/BottShell_LStf_003.1.CATPart'),
    ('88cd5a9a33b8', 'corpus/povdoigt/SP-02/CATIA/new_catia/SP02_ALPHA/SP02_ALPHA_AF/SP02_ALPHA_AF_BLOC_SUPPORT_SERVO.CATPart'),
    ('88fe100d5480', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA5_SEPA2_VIS-SANS-FIN2.CATPart'),
    ('89d9d6423df9', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/_NPart#194323.CATPart'),
    ('89f6f5ec67dd', 'corpus/povdoigt/SP-02/CATIA/old_catia/CATIA4/ALPHA/ALPHA_SEPA/ALPHA_SEPA_SG90_and_arm.CATPart'),
    ('8aa66b9e3445', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/Velostat.CATPart'),
    ('8c4f570454f5', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/TouchCols_Wires.CATPart'),
    ('8fbbd5372d8e', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA5_SEPA2_LOQUET_RESSORT.CATPart'),
    ('8fbfb9af921e', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/lengua_4.CATPart'),
    ('902e503432d7', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Sepa_beta_Finale/SP02_BETA5_SEPA2_BAGUE-RETENUE.CATPart'),
    ('90487e0d06f8', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/ECROU (1).CATPart'),
    ('91084cfa4cea', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecConnectCases/Case1/Part3.CATPart'),
    ('91fce1ad248b', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SEPARATION/SP02_BETA5_SEPA2_PRINCIPALE.CATPart'),
    ('9303831cfd3a', 'corpus/SSadayuki/B31CAADoc/online/CAAScdStrUseCases/samples/EditCoping/Deck_014.2.CATPart'),
    ('948aa8517b43', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiBranchableSample/BranchableBundleSegment11.CATPart'),
    ('94f3a5d856bd', 'corpus/SSadayuki/B31CAADoc/online/CAAScdStrUseCases/samples/EditCoping/Shell_VStf_005.1.CATPart'),
    ('95636572111e', 'corpus/SSadayuki/B31CAADoc/online/CAAScdKhwUseCases/samples/CAAKhwRuleBaseCreate.CATPart'),
    ('96a08dd2f098', 'corpus/zhoujason457-stack/CAA_PrjSrc/CAAAerospaceSheetMetal.edu/Data.d/SurfacicFlange/CAATestModifyFlangeSurf.CATPart'),
    ('995383c2e6aa', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/DB25_08.CATPart'),
    ('99cbee2764da', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Pinza/BASE_PINZA.CATPart'),
    ('9a9990e7bb9d', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/lengua_5.CATPart'),
    ('9b8fc438a6cc', 'corpus/zhoujason457-stack/CAA_PrjSrc/CAAAerospaceSheetMetal.edu/Data.d/Joggle/CAATestCreateJoggle.CATPart'),
    ('9c313c5fc016', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/TOP_PLATFORM/DB9_Male.CATPart'),
    ('9d3a36cac01e', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA/SP02_BETA5_SEPA2_PRINCIPALE.CATPart'),
    ('9e3ef68db7c0', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/POWER_SUPPLY/Tight1.CATPart'),
    ('9f0d2adf8bff', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/lengua_2.CATPart'),
    ('a199326ccae2', 'corpus/SSadayuki/B31CAADoc/online/CAAScdStrUseCases/samples/CreateCoping/Shell_VStf_006.1.CATPart'),
    ('a24fad697156', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/TOP_PLATFORM/TopPlatform_WorkFile.CATPart'),
    ('a4268a35ab1e', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecRoutingItf.edu/CNext/resources/graphic/CAAEwrListWiresInBundleSegment/command-shell-el.CATPart'),
    ('a47dff9239df', 'corpus/SSadayuki/B31CAADoc/sample/CAACommonLayoutItf.edu/CNext/resources/graphic/CAACloPspEduIn/V-GLOBE-FL-HW-RF-150-4in.CATPart'),
    ('a5cb309679a9', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Tornilleria/Tornillo horn pieza M1.6x4 CHEESE_HEAD_SCREW.CATPart'),
    ('a61588e5fe2c', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/_standard/M3_SerratedWasher.CATPart'),
    ('a7237029f4ac', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA/Support_Servo_Para_1.CATPart'),
    ('a7aef50eedd7', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/servo_disco.CATPart'),
    ('a8b505b47280', 'corpus/povdoigt/SP-02/CATIA/old_catia/CATIA6/ALPHA/SP02_ALPHA_SEPA/SP02_ALPHA_SEPA_PRINCIPALE.CATPart'),
    ('a9d296d61291', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Composant31.CATPart'),
    ('a9dc37110191', 'corpus/povdoigt/SP-02/CATIA/catia_lucas/SP02_ALPHA/SP02_ALPHA_AF/SP02_ALPHA_AF_BLOC_BAGUE1.CATPart'),
    ('aa6b7f2ef3eb', 'corpus/povdoigt/SP-02/CATIA/old_catia/SP02_Beta_test.CATPart'),
    ('aaea685477ca', 'corpus/povdoigt/SP-02/CATIA/preparation_commande_sepa/SP02_ALPHA_BETA_SEPA/_NPart#194321.CATPart'),
    ('abc92ce8f30b', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/TouchCols_Strips.CATPart'),
    ('abfd9e0d9e3a', 'corpus/povdoigt/SP-02/CATIA/catia_lucas/SP02_BETA/SP02_BETA5_SEPA2_PRINCIPALE.CATPart'),
    ('acdbeae229a3', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/STRUCTURE/CASE/Case_Logo_Red.CATPart'),
    ('ae857334925e', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Composants_Generiques/RunCam Thumb Pro V2.CATPart'),
    ('af75eacb9908', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Gimbal/suspension frame down.CATPart'),
    ('b0b76dc355b2', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/Ehi_Equipment.CATPart'),
    ('b1984dff1fe4', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v1/lengua_4.CATPart'),
    ('b4629da168fc', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA/SP02_ALPHA_AF/ST3215_Servo.CATPart'),
    ('b6713632931d', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiBranchableSample/Tape1.CATPart'),
    ('b694e9134b27', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/cuerpo/Base inferior.CATPart'),
    ('b912cbef805c', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/_NPart#194321.CATPart'),
    ('b98019663d0a', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecDeviceItf.edu/CNext/resources/graphic/PN-07122000-1609.CATPart'),
    ('b9ae7809dfac', 'corpus/povdoigt/SP-02/CATIA/catia_lucas/SP02_BETA/SP02_BETA5_SEPA2_BAGUE-RETENUE.CATPart'),
    ('ba5505989006', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/_standard/M4_SerratedWasher.CATPart'),
    ('bb8ac44103e7', 'corpus/SSadayuki/B31CAADoc/sample/CAAPlantShipInterfaces.edu/CNext/resources/graphic/V-GLOBE-FL-HW-RF-150-4in.CATPart'),
    ('bbd32daa3d89', 'corpus/Apoloo13/ASE_III/diseño_3d/cabeza_con_mecanismos/ac1.3.CATPart'),
    ('bd79fa8e39e8', 'corpus/povdoigt/SP-02/CATIA/old_catia/CATIA2/Corps.CATPart'),
    ('bdc4d328cd13', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/STRUCTURE/CASE/Case_Logo_Blue.CATPart'),
    ('bfcf8a949ea9', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Carte_elec_finales/Bloc_ELEC_Etage1.CATPart'),
    ('c101493e2327', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/STRUCTURE/CASE/Case_Logo_White.CATPart'),
    ('c30d09d088c6', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/lengua_7.CATPart'),
    ('c3d7913303cc', 'corpus/SSadayuki/B31CAADoc/sample/CAAPlantShipInterfaces.edu/CNext/resources/graphic/P_Ve_6b52067b_1c44_419bd478_5560.CATPart'),
    ('c40505a37527', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/POWER_BOARD/PowerBoard_CI/Board.CATPart'),
    ('c49381c2f038', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/STRUCTURE/TopCase_Foam.CATPart'),
    ('c4b7e908b409', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/POWER_SUPPLY/RSP320/tn.1.1.1.CATPart'),
    ('c502ce3c1384', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Gimbal/brazo 3.CATPart'),
    ('c594912a9853', 'corpus/povdoigt/SP-02/CATIA/preparation_commande_sepa/SP02_ALPHA_BETA_SEPA/SP02_BETA5_SEPA2_BAGUE-RETENUE.CATPart'),
    ('c631705964eb', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAAEhiProtectionSample/Tape001-2004_01_28-12_55_20_094.CATPart'),
    ('c6ea532ed7fe', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Gimbal/brazo 2.CATPart'),
    ('c73c54b1b6a7', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v1/lengua_3.CATPart'),
    ('c8de3cb0eb02', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecConnectCases/Case2/Part3.CATPart'),
    ('ca090500a25b', 'corpus/SSadayuki/B31CAADoc/online/CAAScdSddUseCases/samples/CAASddEditMember.CATPart'),
    ('cbdc1aa0309c', 'corpus/Apoloo13/ASE_III/diseño_3d/cachete/cachete_palanca_superior_mirror.CATPart'),
    ('cd76cab52cf2', 'corpus/povdoigt/SP-02/CATIA/preparation_commande_sepa/SP02_ALPHA_BETA_SEPA/SP02_ALPHA5_SEPA2_(trouver-un-nom) .CATPart'),
    ('cd88ae9d4d51', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/TouchRows_Wires.CATPart'),
    ('d059804034bd', 'corpus/SSadayuki/B31CAADoc/online/CAAScdSddUseCases/samples/CAASddEditConnection.CATPart'),
    ('d2c03ec9ecfd', 'corpus/Apoloo13/ASE_III/diseño_3d/labios/ac1.CATPart'),
    ('d39149ebbfcc', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA/SP02_ALPHA5_SEPA2_ECROU.CATPart'),
    ('d4b8d9919215', 'corpus/SSadayuki/B31CAADoc/sample/CAAArrangmentInterfaces.edu/CNext/resources/graphic/CAAArrRunMngt/TUBE_BENDABLE_TVII_d43e6887_12bc_555176d6_43b3.CATPart'),
    ('d594d37ad093', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Carte_elec_finales/CONN-TH_2P-P3.00_MOLEX_436500200~CONN-TH_2P-P3.00_MOLEX_436500200~U5Q5.CATPart'),
    ('d6848e7bf18e', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/TouchRows_Solders.CATPart'),
    ('d9e4d9dd6622', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/Composants_Generiques/MS580305BA01-00.CATPart'),
    ('da95d672ff59', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/MPU6050_Wires.CATPart'),
    ('db46c0e7ca6a', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecSupport/Case6/Multi-branchable1.CATPart'),
    ('dc69d8cb907b', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SEPARATION/SP02_ALPHA5_SEPA2_VIS-SANS-FIN2.CATPart'),
    ('dc7e292322cf', 'corpus/SSadayuki/B31CAADoc/online/CAAScdKhwUseCases/samples/CAAKhwRuleBaseRead.CATPart'),
    ('dcf614b94334', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Pata/Tibia.CATPart'),
    ('e0be842e051f', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/POWER_BOARD/PB_PlexiglasBottom.CATPart'),
    ('e1e7f5f056ee', 'corpus/Apoloo13/ASE_III/diseño_3d/lengua/tensor/husillo.CATPart'),
    ('e1eed72192bb', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_ALPHA/SP02_ALPHA5_SEPA2_PRINCIPALE_1.CATPart'),
    ('e2378a63b87b', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Gimbal/brazo 1.CATPart'),
    ('e254a37e2ba6', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/POWER_SUPPLY/RSP320/_NPart#310670.CATPart'),
    ('e30385fe62d9', 'corpus/SSadayuki/B31CAADoc/online/CAAScdStrUseCases/samples/EditCoping/Design_Unit_008.CATPart'),
    ('e398a3604d28', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiBranchableSample/BranchableBundleSegment21.CATPart'),
    ('e39fa1e63c80', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecSupport/Case4/Multi-branchable1.CATPart'),
    ('e3e2c140c9f0', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/cuerpo/Base superior.CATPart'),
    ('e46a65465124', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Tornilleria/Tuerca M2,5.CATPart'),
    ('e48e2ee05ca5', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/_standard/M3x30_CHC.CATPart'),
    ('e5ba9c67be57', 'corpus/povdoigt/SP-02/CATIA/preparation_commande_sepa/SP02_ALPHA_BETA_SEPA/SP02_ALPHA5_SEPA2_VIS-SANS-FIN2.CATPart'),
    ('e6338c4024b4', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/STRUCTURE/InnerCase_Cut.CATPart'),
    ('e723eb9790bc', 'corpus/Apoloo13/ASE_III/diseño_3d/cachete/cachete_palanca.CATPart'),
    ('e7fe38a146ee', 'corpus/Apoloo13/ASE_III/diseño_3d/cachete/mandibula_palanca_derecha.CATPart'),
    ('e9e06a925d79', 'corpus/dolganin/SO_SPIDAR300/spidar300/robot/cad/Gimbal/suspension frame up.CATPart'),
    ('ea0022868986', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SEPARATION/SP02_ALPHA5_SEPA2_ECROU.CATPart'),
    ('ed2637160af5', 'corpus/huanhuan233/CAAclean/连接关系示例数据/连接关系示例数据/510.001 A.CATPart'),
    ('eebed1d806a6', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/_NPart#194324.CATPart'),
    ('f41155d2d1eb', 'corpus/Apoloo13/ASE_III/diseño_3d/labios/manivela.CATPart'),
    ('f5b90eec19df', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/_standard/M3_Nut.CATPart'),
    ('f5f7741ebcaa', 'corpus/huanhuan233/CAAclean/连接关系示例数据/连接关系示例数据/511.001 A.CATPart'),
    ('f77303816bf3', 'corpus/Apoloo13/ASE_III/diseño_3d/labios/viela.CATPart'),
    ('f92a08b7d6e5', 'corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/STRUCTURE/CASE/Case_Logo_Yellow.CATPart'),
    ('f9dd9ba1cabe', 'corpus/povdoigt/SP-02/CATIA/CATIA_vol/SP02_BETA/Bague_centrage_propu_24.CATPart'),
    ('faa1ed869a80', 'corpus/SSadayuki/B31CAADoc/sample/CAAElecHarnessItf.edu/CNext/resources/graphic/CAA_EHIMultiBranchableSample/CorrugateTube1.CATPart'),
    ('fd4ff542aaea', 'corpus/Apoloo13/ASE_III/diseño_3d/cachete/rodamiento_9mm.CATPart'),
)

#: Closed cause list, refined from the 222-part scan (see dyn-886 note).
CAUSES: tuple[str, ...] = (
    "wrong-split",
    "stored-analytic-unused",
    "stored-bspline-refused",
    "stored-extrusion-or-revolution",
    "fitter-refused-gate",
    "too-few-vertices",
    "mixed-faces-in-one-group",
    "near-miss-1e-2",
    "no-record-no-family",
    "unknown",
)

FACE_COLUMNS: tuple[str, ...] = (
    "sha12",
    "local_path",
    "face_id",
    "orig_face_id",
    "component_id",
    "provenance",
    "n_triangles",
    "n_vertices",
    "size_mm",
    "area_mm2",
    "n_edge_components",
    "max_dihedral_deg",
    "plane_max_mm",
    "cyl_max_mm",
    "cone_max_mm",
    "sphere_max_mm",
    "torus_max_mm",
    "best_family",
    "best_family_max_mm",
    "fitter_refusal_gate",
    "curved_seed_fit",
    "parent_n_vertices",
    "parent_max_dihedral_deg",
    "parent_fits_family",
    "parent_store_band",
    "parent_store_kind",
    "sliver_label",
    "sliver_reasons",
    "store_match_band",
    "store_match_kind",
    "store_match_max_mm",
    "store_bspline_gate",
    "store_bspline_bbox_hits",
    "store_union_count",
    "dihedral_split_fits",
    "diag_truncated",
    "cause",
)

PART_COLUMNS: tuple[str, ...] = (
    "sha12",
    "local_path",
    "status",
    "elapsed_s",
    "solid_faces",
    "unfitted_faces",
    "unfitted_outside_solids",
    "sliver_absorbable_unfitted",
    "decoded_bsplines",
    "has_e5_index",
    "e5_0xc8",
    "e5_0xc9",
    "e5_0xca",
    "e5_0xcb",
    "e5_0xcc",
    "e5_0xd2",
    "e5_0xd3",
    "e5_0xe7",
    "e5_0xf1",
    "e5_0xf4",
    "diag_truncated",
    "causes",
    "blocked_alone_cause",
    *(f"n_{cause}" for cause in CAUSES),
)


# ---------------------------------------------------------------------------
# Formatting & safety guards
# ---------------------------------------------------------------------------


def _fmt(value: float | None, digits: int = 6) -> str:
    if value is None or not math.isfinite(value):
        return ""
    return f"{value:.{digits}g}"


def _refuse_heldout(text: str) -> None:
    lowered = text.lower()
    for marker in HELDOUT_MARKERS:
        if marker in lowered:
            raise SystemExit(f"dyn-886: refusing held-out marker {marker!r} in {text}")


def _raise_timeout(_signum: int, _frame: object) -> None:
    # Must be TimeoutError because exact_step_emitter only re-raises TimeoutError.
    raise TimeoutError("part-timeout")


@contextmanager
def _alarm(seconds: float | None) -> Iterator[None]:
    if not seconds or seconds <= 0:
        yield
        return
    prev = signal.signal(signal.SIGALRM, _raise_timeout)
    # It fires again: a broad `except` in the emitter can swallow the first one.
    signal.setitimer(signal.ITIMER_REAL, float(seconds), 5.0)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, prev)


def _load_triage_module(name: str):
    if name in sys.modules:
        return sys.modules[name]
    path = ROOT / "scripts" / "triage" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Read-only E5 surface parsing and vertex-distance checks
# ---------------------------------------------------------------------------


def _parse_sphere_cb(payload: bytes) -> tuple[tuple[float, float, float], float] | None:
    """Strict read-only check for E5 class-0xcb sphere records (145/153 B).

    Observed layout: ``0x80 | center(3d) | u(3d) | v(3d) | w(3d) | R(d)``
    where ``u, v, w`` are mutually orthogonal vectors of length ``R``.
    Fails closed on any deviation.
    """
    if len(payload) not in (145, 153) or payload[0] != 0x80:
        return None
    vals = struct.unpack_from("<13d", payload, 1)
    if not all(math.isfinite(x) for x in vals):
        return None
    center = vals[0:3]
    u, v, w = vals[3:6], vals[6:9], vals[9:12]
    radius = vals[12]
    if radius <= 0.0:
        return None
    for vec in (u, v, w):
        norm = math.sqrt(vec[0] * vec[0] + vec[1] * vec[1] + vec[2] * vec[2])
        if abs(norm - radius) > 1e-6 * radius:
            return None
    r2 = radius * radius
    for a, b in ((u, v), (u, w), (v, w)):
        dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
        if abs(dot) > 1e-6 * r2:
            return None
    return center, radius


def _dist_plane(pts: Sequence[tuple[float, float, float]], o, n, cutoff: float) -> float:
    worst = 0.0
    ox, oy, oz = o
    nx, ny, nz = n
    for px, py, pz in pts:
        d = abs((px - ox) * nx + (py - oy) * ny + (pz - oz) * nz)
        if d > worst:
            worst = d
            if worst > cutoff:
                return worst
    return worst


def _dist_cyl(pts: Sequence[tuple[float, float, float]], o, a, r: float, cutoff: float) -> float:
    worst = 0.0
    ox, oy, oz = o
    ax, ay, az = a
    for px, py, pz in pts:
        dx, dy, dz = px - ox, py - oy, pz - oz
        h = dx * ax + dy * ay + dz * az
        rx, ry, rz = dx - h * ax, dy - h * ay, dz - h * az
        d = abs(math.sqrt(rx * rx + ry * ry + rz * rz) - r)
        if d > worst:
            worst = d
            if worst > cutoff:
                return worst
    return worst


def _dist_cone(
    pts: Sequence[tuple[float, float, float]], o, w, r: float, ha: float, cutoff: float
) -> float:
    worst = 0.0
    ox, oy, oz = o
    ax, ay, az = w
    ta = math.tan(ha)
    ca = math.cos(ha)
    for px, py, pz in pts:
        dx, dy, dz = px - ox, py - oy, pz - oz
        h = dx * ax + dy * ay + dz * az
        rx, ry, rz = dx - h * ax, dy - h * ay, dz - h * az
        rho = math.sqrt(rx * rx + ry * ry + rz * rz)
        d = abs((rho - (r + h * ta)) * ca)
        if d > worst:
            worst = d
            if worst > cutoff:
                return worst
    return worst


def _dist_sphere(pts: Sequence[tuple[float, float, float]], c, r: float, cutoff: float) -> float:
    worst = 0.0
    cx, cy, cz = c
    for px, py, pz in pts:
        dx, dy, dz = px - cx, py - cy, pz - cz
        d = abs(math.sqrt(dx * dx + dy * dy + dz * dz) - r)
        if d > worst:
            worst = d
            if worst > cutoff:
                return worst
    return worst


def _dist_torus(
    pts: Sequence[tuple[float, float, float]], o, w, major: float, minor: float, cutoff: float
) -> float:
    worst = 0.0
    ox, oy, oz = o
    ax, ay, az = w
    for px, py, pz in pts:
        dx, dy, dz = px - ox, py - oy, pz - oz
        h = dx * ax + dy * ay + dz * az
        rx, ry, rz = dx - h * ax, dy - h * ay, dz - h * az
        rho = math.sqrt(rx * rx + ry * ry + rz * rz)
        d = abs(math.hypot(rho - major, h) - minor)
        if d > worst:
            worst = d
            if worst > cutoff:
                return worst
    return worst


def _dist_point_d2(p, poly_2d: Sequence[tuple[float, float]], u1, u2) -> float:
    pu = p[0] * u1[0] + p[1] * u1[1] + p[2] * u1[2]
    pv = p[0] * u2[0] + p[1] * u2[1] + p[2] * u2[2]
    best = math.inf
    for i in range(len(poly_2d) - 1):
        au, av = poly_2d[i]
        bu, bv = poly_2d[i + 1]
        du, dv = bu - au, bv - av
        len2 = du * du + dv * dv
        s = 0.0 if len2 == 0.0 else max(0.0, min(1.0, ((pu - au) * du + (pv - av) * dv) / len2))
        d = math.hypot(pu - au - s * du, pv - av - s * dv)
        if d < best:
            best = d
    return best


def _dist_point_d3(p, poly_hr: Sequence[tuple[float, float]], origin, axis) -> float:
    dx, dy, dz = p[0] - origin[0], p[1] - origin[1], p[2] - origin[2]
    h = dx * axis[0] + dy * axis[1] + dz * axis[2]
    rx, ry, rz = dx - h * axis[0], dy - h * axis[1], dz - h * axis[2]
    r = math.sqrt(rx * rx + ry * ry + rz * rz)
    best = math.inf
    for i in range(len(poly_hr) - 1):
        ah, ar = poly_hr[i]
        bh, br = poly_hr[i + 1]
        dh, dr = bh - ah, br - ar
        len2 = dh * dh + dr * dr
        s = 0.0 if len2 == 0.0 else max(0.0, min(1.0, ((h - ah) * dh + (r - ar) * dr) / len2))
        d = math.hypot(h - ah - s * dh, r - ar - s * dr)
        if d < best:
            best = d
    return best


def _build_store_inventory(data, decoded_shipped: Sequence[object]) -> dict[str, Any]:
    """Decode E5 analytic, extrusion, revolution and extra B-spline surfaces."""
    from catpart.brep import spline_geometry as sg
    from catpart.brep import surface_fit as sf
    from catpart.geometry import e5_planar, early_brep, grid
    from catpart.geometry import surface as surf_mod

    recs = e5_planar._record_index(data)
    source = "e5"
    if recs is None:
        recs = early_brep.frame_records(data)
        source = "early-brep" if recs is not None else "none"
    recs = recs or {}

    tracked_classes = (0xC8, 0xC9, 0xCA, 0xCB, 0xCC, 0xD2, 0xD3, 0xE7, 0xF1, 0xF4)
    class_counts = {hex(c): 0 for c in tracked_classes}
    for _rid, (cls, _pay) in recs.items():
        key = hex(cls)
        if key in class_counts:
            class_counts[key] += 1

    analytic: list[tuple[str, tuple[Any, ...]]] = []
    for rid, (cls, pay) in recs.items():
        if cls == e5_planar.PLANE:
            b = e5_planar._plane_basis(pay)
            if b is not None:
                n = sf._unit(sf._cross(b[1], b[2]))
                if n is not None:
                    analytic.append(("e5-plane", (rid, b[0], n)))
        elif cls == e5_planar.CYLINDER:
            b = e5_planar._cylinder_basis(pay)
            if b is not None:
                a = sf._unit(sf._cross(b[1], b[2]))
                if a is not None:
                    analytic.append(("e5-cyl", (rid, b[0], a, b[3])))
        elif cls == e5_planar.CONE:
            b = e5_planar._cone_basis(pay)
            if b is not None:
                analytic.append(("e5-cone", (rid, b[0], b[3], b[5], b[4])))
        elif cls == 0xCB:
            b = _parse_sphere_cb(pay)
            if b is not None:
                analytic.append(("e5-sphere", (rid, b[0], b[1])))
        elif cls == e5_planar.TORUS:
            b = e5_planar._torus_basis(pay)
            if b is not None:
                major, minor = b[4], b[5]
                kind = "e5-torus-spindle" if major <= minor * (1.0 + sf.TORUS_MIN_RING_MARGIN) else "e5-torus"
                analytic.append((kind, (rid, b[0], b[3], major, minor)))

    # Extra 0xe7 B-splines outside CATPrtCont (e.g. CATTTRSCont or early-brep).
    shipped_views = [sf._DecodedView(d) for d in decoded_shipped]
    extra_views: list[Any] = []
    shipped_e5_offsets = {
        int(d.source_offset) for d in decoded_shipped if getattr(d, "source_family", "") == "e5-0xe7"
    }
    if source == "e5":
        for container in ("CATTTRSCont",):
            for lo, hi in grid.regions(data, container):
                for _rs, payload, end, rcls in grid._records(data, lo, hi):
                    if rcls != surf_mod.E5_SURFACE_CLASS or payload in shipped_e5_offsets:
                        continue
                    head = surf_mod.parse_e5_surface(data, payload, end)
                    if head is None:
                        continue
                    poles, weights = surf_mod.e5_pole_data(data, head)
                    dec = surf_mod._decoded_surface(head, poles, weights, "e5-0xe7-extra", payload)
                    if dec is not None:
                        extra_views.append(sf._DecodedView(dec))
    elif source == "early-brep":
        for rid, (cls, pay) in recs.items():
            if cls != 0xE7:
                continue
            head = surf_mod.parse_e5_surface(pay, 0, len(pay))
            if head is None:
                continue
            poles, weights = surf_mod.e5_pole_data(pay, head)
            dec = surf_mod._decoded_surface(head, poles, weights, "e5-0xe7-extra", rid)
            if dec is not None:
                extra_views.append(sf._DecodedView(dec))

    # Lazily parse 0xd2 extrusions and 0xd3 revolutions using committed helpers.
    extrusions: list[tuple[int, tuple[Any, ...]]] = []
    revolutions: list[tuple[int, tuple[Any, ...]]] = []
    if class_counts["0xd2"] or class_counts["0xd3"]:
        d826 = _load_triage_module("dyn826_srf06_revolution_store")
        if class_counts["0xd2"]:
            d852 = _load_triage_module("build_dyn852_n305_srf07_extrusion_store")
            d820 = _load_triage_module("dyn820_crv06_bspline_curves")
            for rid, (cls, pay) in recs.items():
                if cls != 0xD2:
                    continue
                refs = e5_planar._references(pay)
                if refs is None or len(refs[0]) != 1:
                    continue
                d2 = d852.parse_d2(pay[refs[1]:])
                if d2 is None:
                    continue
                prof = d852.profile_eval(recs, refs[0][0], e5_planar, sg, d820, d826)
                if not prof or not prof["evaluable"]:
                    continue
                samples = d852._sample(prof["function"], prof["t0"], prof["t1"], 512)
                if not samples:
                    continue
                u1, u2 = d852._perpendicular_basis(d2["direction"])
                poly_2d = [(sf._dot(p, u1), sf._dot(p, u2)) for p in samples]
                us = [p[0] for p in poly_2d]
                vs = [p[1] for p in poly_2d]
                bbox2 = (min(us), max(us), min(vs), max(vs))
                extrusions.append((rid, (poly_2d, u1, u2, bbox2)))
        if class_counts["0xd3"]:
            for rid, (cls, pay) in recs.items():
                if cls != 0xD3:
                    continue
                refs = e5_planar._references(pay)
                if refs is None or len(refs[0]) != 1:
                    continue
                d3 = d826.parse_d3(pay[refs[1]:])
                if d3 is None:
                    continue
                prof = d826.profile_function(e5_planar, sg, recs, refs[0][0])
                if len(prof) != 4:
                    continue
                _lbl, t0, t1, fn = prof
                samples = d826._sample(fn, t0, t1, 512)
                if not samples:
                    continue
                origin, axis = d3["origin"], d3["w"]
                poly_hr = [d826.meridian(p, origin, axis)[:2] for p in samples]
                hs = [p[0] for p in poly_hr]
                rs = [p[1] for p in poly_hr]
                bbox_hr = (min(hs), max(hs), min(rs), max(rs))
                revolutions.append((rid, (poly_hr, origin, axis, bbox_hr)))

    return {
        "has_e5_index": 1 if recs else 0,
        "source": source,
        "class_counts": class_counts,
        "analytic": analytic,
        "extrusions": extrusions,
        "revolutions": revolutions,
        "shipped_views": shipped_views,
        "extra_views": extra_views,
    }


def _eval_analytic_dist(kind: str, params: tuple[Any, ...], pts, cutoff: float) -> float:
    if kind == "e5-plane":
        return _dist_plane(pts, params[1], params[2], cutoff)
    if kind == "e5-cyl":
        return _dist_cyl(pts, params[1], params[2], params[3], cutoff)
    if kind == "e5-cone":
        return _dist_cone(pts, params[1], params[2], params[3], params[4], cutoff)
    if kind == "e5-sphere":
        return _dist_sphere(pts, params[1], params[2], cutoff)
    if kind in ("e5-torus", "e5-torus-spindle"):
        return _dist_torus(pts, params[1], params[2], params[3], params[4], cutoff)
    return math.inf


def _analytic_point_dist(kind: str, params: tuple[Any, ...], point) -> float:
    return _eval_analytic_dist(kind, params, (point,), math.inf)


def _match_store_surfaces(
    pts: list[tuple[float, float, float]],
    inv: dict[str, Any],
    *,
    t0: float,
    dense_log: dict[int, bool],
    check_bspline: bool = True,
    check_union: bool = False,
) -> dict[str, Any]:
    """Check whether any stored surface matches all points within 1e-3 / 1e-2 mm."""
    from catpart.brep import surface_fit as sf

    best_dist = math.inf
    best_kind = ""
    best_id: Any = None
    best_is_bspline = False
    best_bspline_origin = ""
    bspline_gate = ""
    bbox_hits_1e2 = 0
    bbox_hits_1e3 = 0

    cutoff = NEAR_TOL_MM
    for kind, params in inv["analytic"]:
        d = _eval_analytic_dist(kind, params, pts, min(cutoff, best_dist))
        if d < best_dist:
            best_dist = d
            best_kind = kind
            best_id = params[0]

    for rid, (poly_2d, u1, u2, bbox2) in inv["extrusions"]:
        lim = min(cutoff, best_dist)
        lo_u, hi_u, lo_v, hi_v = bbox2
        ok = True
        for p in pts:
            pu = p[0] * u1[0] + p[1] * u1[1] + p[2] * u1[2]
            pv = p[0] * u2[0] + p[1] * u2[1] + p[2] * u2[2]
            if not (lo_u - lim <= pu <= hi_u + lim and lo_v - lim <= pv <= hi_v + lim):
                ok = False
                break
        if not ok:
            continue
        worst = 0.0
        for p in pts:
            d = _dist_point_d2(p, poly_2d, u1, u2)
            if d > worst:
                worst = d
                if worst > lim:
                    break
        if worst < best_dist:
            best_dist = worst
            best_kind = "e5-d2-extrusion"
            best_id = rid

    for rid, (poly_hr, origin, axis, bbox_hr) in inv["revolutions"]:
        lim = min(cutoff, best_dist)
        lo_h, hi_h, lo_r, hi_r = bbox_hr
        ok = True
        for p in pts:
            dx, dy, dz = p[0] - origin[0], p[1] - origin[1], p[2] - origin[2]
            h = dx * axis[0] + dy * axis[1] + dz * axis[2]
            rx, ry, rz = dx - h * axis[0], dy - h * axis[1], dz - h * axis[2]
            r = math.sqrt(rx * rx + ry * ry + rz * rz)
            if not (lo_h - lim <= h <= hi_h + lim and lo_r - lim <= r <= hi_r + lim):
                ok = False
                break
        if not ok:
            continue
        worst = 0.0
        for p in pts:
            d = _dist_point_d3(p, poly_hr, origin, axis)
            if d > worst:
                worst = d
                if worst > lim:
                    break
        if worst < best_dist:
            best_dist = worst
            best_kind = "e5-d3-revolution"
            best_id = rid

    # Decoded B-splines (shipped + extra outside CATPrtCont).
    matched_bspline_views: list[tuple[float, str, Any, bool, bool]] = []
    if check_bspline and (inv["shipped_views"] or inv["extra_views"]):
        sample = pts if len(pts) <= BSPLINE_SUBSET_POINTS else sf._representative_subset(pts, BSPLINE_SUBSET_POINTS)
        all_views = [("shipped", v) for v in inv["shipped_views"]] + [("extra", v) for v in inv["extra_views"]]
        dense_candidates: list[tuple[float, str, Any, bool]] = []
        for origin_tag, view in all_views:
            hit_1e2 = sf._bspline_bbox_hit(pts, view.bbox, NEAR_TOL_MM)
            if not hit_1e2:
                continue
            hit_1e3 = sf._bspline_bbox_hit(pts, view.bbox, TOL_MM)
            if origin_tag == "shipped":
                bbox_hits_1e2 += 1
                if hit_1e3:
                    bbox_hits_1e3 += 1
            proj_s = sf._project_decoded_points(
                view,
                sample,
                coarse_grid=sf.BSPLINE_COARSE_GRID,
                max_iterations=sf.BSPLINE_MAX_ITERATIONS,
                evaluate=sf._dense_evaluate,
            )
            if proj_s is None:
                continue
            s_max = max(proj_s[0], default=math.inf)
            if s_max <= NEAR_TOL_MM:
                if len(sample) == len(pts):
                    full_max = s_max
                else:
                    proj_f = sf._project_decoded_points(
                        view,
                        pts,
                        coarse_grid=sf.BSPLINE_COARSE_GRID,
                        max_iterations=sf.BSPLINE_MAX_ITERATIONS,
                        evaluate=sf._dense_evaluate,
                    )
                    full_max = max(proj_f[0], default=math.inf) if proj_f is not None else math.inf
                matched_bspline_views.append((full_max, origin_tag, view, hit_1e3, False))
            elif s_max <= 5.0 and time.monotonic() - t0 < SOFT_DIAG_S:
                dense_candidates.append((s_max, origin_tag, view, hit_1e3))

        if (not any(m[0] <= TOL_MM for m in matched_bspline_views)) and dense_candidates:
            dense_candidates.sort(key=lambda item: item[0])
            for _s_max, origin_tag, view, hit_1e3 in dense_candidates[:DENSE_TOP_K]:
                if time.monotonic() - t0 >= SOFT_DIAG_S:
                    break
                proj_ds = sf._project_decoded_points(
                    view,
                    sample,
                    coarse_grid=DENSE_GRID,
                    max_iterations=DENSE_MAX_ITER,
                    evaluate=sf._dense_evaluate,
                )
                if proj_ds is None or max(proj_ds[0], default=math.inf) > NEAR_TOL_MM:
                    continue
                if len(sample) == len(pts):
                    full_max = max(proj_ds[0], default=math.inf)
                else:
                    proj_df = sf._project_decoded_points(
                        view,
                        pts,
                        coarse_grid=DENSE_GRID,
                        max_iterations=DENSE_MAX_ITER,
                        evaluate=sf._dense_evaluate,
                    )
                    full_max = max(proj_df[0], default=math.inf) if proj_df is not None else math.inf
                matched_bspline_views.append((full_max, origin_tag, view, hit_1e3, True))

        if matched_bspline_views:
            matched_bspline_views.sort(key=lambda item: item[0])
            b_max, origin_tag, view, hit_1e3, used_dense = matched_bspline_views[0]
            if b_max < best_dist:
                best_dist = b_max
                best_is_bspline = True
                best_bspline_origin = origin_tag
                best_kind = "decoded-bspline" if origin_tag == "shipped" else "e5-bspline-extra"
                best_id = view.source_offset
                if b_max <= TOL_MM:
                    if origin_tag == "extra":
                        bspline_gate = "bspline-outside-catprtcont"
                    elif len(pts) < 4:
                        bspline_gate = "bspline-too-few-vertices"
                    elif not hit_1e3:
                        bspline_gate = "bspline-bbox-slack"
                    elif used_dense:
                        if len(pts) > sf.BSPLINE_DENSE_RETRY_MAX_POINTS:
                            bspline_gate = "bspline-dense-max-points"
                        elif bbox_hits_1e3 > sf.BSPLINE_DENSE_RETRY_SURFACES:
                            bspline_gate = "bspline-dense-top2"
                        elif dense_log.get("budget_exhausted"):
                            bspline_gate = "bspline-dense-budget"
                        else:
                            bspline_gate = "bspline-dense-subset-or-seed"
                    else:
                        bspline_gate = "bspline-verifier-miss"

    if best_dist <= TOL_MM:
        band = "<=1e-3"
    elif best_dist <= NEAR_TOL_MM:
        band = "<=1e-2"
    else:
        band = "none"

    union_count = 0
    if check_union and band != "<=1e-3" and len(pts) >= 12 and time.monotonic() - t0 < SOFT_DIAG_S:
        # Greedy cover over store surfaces (analytic + bbox-hit B-splines).
        min_cover = max(2, math.ceil(0.10 * len(pts)))
        covers: list[set[int]] = []
        for kind, params in inv["analytic"]:
            covered = {
                idx for idx, pt in enumerate(pts) if _analytic_point_dist(kind, params, pt) <= TOL_MM
            }
            if len(covered) >= min_cover:
                covers.append(covered)
        for origin_tag, view in [("shipped", v) for v in inv["shipped_views"]]:
            if time.monotonic() - t0 >= SOFT_DIAG_S:
                break
            lo_x, hi_x, lo_y, hi_y, lo_z, hi_z = view.bbox
            slack = 5.0 * TOL_MM
            inside = [
                idx
                for idx, (x, y, z) in enumerate(pts)
                if lo_x - slack <= x <= hi_x + slack
                and lo_y - slack <= y <= hi_y + slack
                and lo_z - slack <= z <= hi_z + slack
            ]
            if len(inside) < min_cover:
                continue
            sub_pts = [pts[idx] for idx in inside]
            proj = sf._project_decoded_points(
                view,
                sub_pts,
                coarse_grid=sf.BSPLINE_COARSE_GRID,
                max_iterations=sf.BSPLINE_MAX_ITERATIONS,
                evaluate=sf._dense_evaluate,
            )
            if proj is None:
                continue
            covered = {inside[k] for k, d in enumerate(proj[0]) if d <= TOL_MM}
            if len(covered) >= min_cover:
                covers.append(covered)
        if covers:
            remaining = set(range(len(pts)))
            picked = 0
            while remaining and picked < 4:
                best_cov = max(covers, key=lambda c: len(c & remaining))
                gain = len(best_cov & remaining)
                if gain < min_cover:
                    break
                remaining -= best_cov
                picked += 1
            if not remaining and picked >= 2:
                union_count = picked

    return {
        "band": band,
        "kind": best_kind if band != "none" else "",
        "max_mm": best_dist if band != "none" else None,
        "record_id": best_id if band != "none" else "",
        "is_bspline": best_is_bspline,
        "bspline_origin": best_bspline_origin,
        "bspline_gate": bspline_gate,
        "bbox_hits_1e3": bbox_hits_1e3,
        "bbox_hits_1e2": bbox_hits_1e2,
        "union_count": union_count,
    }


# ---------------------------------------------------------------------------
# Geometry and fitter gate-refusal probes
# ---------------------------------------------------------------------------


def _triangle_area(tri) -> float:
    a, b, c = tri
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    return 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)


def _max_internal_dihedral_deg(tris, refs, sf) -> float:
    normals = sf._triangle_normals(tris)
    owners: dict[tuple[object, object], list[int]] = {}
    for idx, tri_refs in enumerate(refs):
        for edge in sf._triangle_edges(tri_refs):
            owners.setdefault(edge, []).append(idx)
    worst = 0.0
    for idxs in owners.values():
        if len(idxs) < 2:
            continue
        for i in range(len(idxs)):
            ni = normals[idxs[i]]
            if ni is None:
                continue
            for j in range(i + 1, len(idxs)):
                nj = normals[idxs[j]]
                if nj is None:
                    continue
                c = min(1.0, max(-1.0, sf._dot(ni, nj)))
                ang = math.degrees(math.acos(c))
                if ang > worst:
                    worst = ang
    return worst


def _curved_neighbor_axes(neighbors: set[int], surf_list: list[Any], sf) -> list[Any]:
    axes: list[Any] = []
    for n in sorted(neighbors):
        s = surf_list[n]
        if s is None:
            continue
        ax = sf._coerce_axis(s)
        if ax is not None:
            sf._append_axis(axes, ax)
    return axes


def _probe_fitter_gates(
    verts,
    group,
    pts,
    tris,
    diag: float,
    plane_axes: list[Any],
    circle_recs: tuple[dict[str, Any], ...],
    sf,
) -> str:
    """Check whether a production analytic fitter passes <=1e-3 without one guard."""
    if len(pts) < 3 or diag <= 0.0:
        return ""
    prev_sense = sf.CYL_REJECT_UNDECIDED_SENSE
    sf.CYL_REJECT_UNDECIDED_SENSE = False
    try:
        cyl_no_sense = sf.fit_cylinder_group(
            verts,
            group,
            neighbor_axes=plane_axes,
            circles=circle_recs,
            tol_mm=TOL_MM,
            expand_neighbor_crosses=False,
        )
    finally:
        sf.CYL_REJECT_UNDECIDED_SENSE = prev_sense
    if cyl_no_sense is not None and cyl_no_sense.max_mm <= TOL_MM:
        return "cyl-undecided-sense"

    # Check cylinder candidate blocked by azimuth count or radius cap.
    centroid = sf._centroid(pts)
    centered = [sf._sub(p, centroid) for p in pts]
    lm_pts = sf._representative_subset(centered) if len(centered) > sf.LARGE_GROUP_POINTS else centered
    seeds: list[Any] = []
    gram = [[0.0, 0.0, 0.0] for _ in range(3)]
    for tri in tris:
        cr = sf._triangle_cross(tri)
        for i in range(3):
            for j in range(i, 3):
                gram[i][j] += cr[i] * cr[j]
    for i in range(3):
        for j in range(i):
            gram[i][j] = gram[j][i]
    sf._append_axis(seeds, sf._smallest_eigenvector(gram))
    for entry in plane_axes:
        sf._append_axis(seeds, entry)
    for seed in seeds[:6]:
        cand = sf._cylinder_candidate(centered, tris, seed, centroid, lm_points=lm_pts)
        if cand is None or cand.max_mm > TOL_MM:
            continue
        if sf._azimuth_direction_count(centered, cand.axis, cand.origin) < sf.CYL_MIN_AZIMUTH_DIRECTIONS:
            return "cyl-few-azimuths"
        if cand.radius > sf.CYL_MAX_RADIUS_FACTOR * diag:
            return "cyl-radius-cap"
        if sf.CYL_REJECT_UNDECIDED_SENSE and sf._sense_agreement(tris, cand.axis, cand.origin, centroid) <= sf.CYL_MIN_SENSE_AGREEMENT:
            return "cyl-undecided-sense"

    if len(pts) >= sf.SPHERE_MIN_POINTS:
        kasa = sf._kasa_sphere(centered)
        if kasa is not None:
            cs, rs = kasa
            if math.isfinite(rs) and rs > sf.SPHERE_MIN_RADIUS:
                steps = [1e-7 * max(1.0, diag)] * 3 + [1e-7 * max(1.0, rs)]
                ref = sf._levenberg_marquardt_generic(
                    lambda prm: sf._sphere_residuals(lm_pts, prm),
                    [cs[0], cs[1], cs[2], rs],
                    steps,
                )
                if ref is not None:
                    params, _ = ref
                    rad = params[3]
                    ex = sf._sphere_residuals(centered, params)
                    if ex is not None and math.isfinite(rad) and rad > sf.SPHERE_MIN_RADIUS and sf._max_abs(ex) <= TOL_MM:
                        if rad > sf.SPHERE_MAX_RADIUS_FACTOR * diag:
                            return "sphere-radius-cap"
                        ang_axes, second_spread = sf._sphere_spread(pts, (params[0], params[1], params[2]))
                        if ang_axes < sf.SPHERE_MIN_SPREAD_AXES or second_spread < 0.05 * diag:
                            return "sphere-spread"
    return ""


def _probe_open_gate_families(
    verts,
    group,
    pts,
    tris,
    plane_axes: list[Any],
    circle_recs: tuple[dict[str, Any], ...],
    sf,
    *,
    t0: float,
) -> tuple[dict[str, float | None], str, float | None]:
    pg = sf._plane_geometry(pts, tris)
    res: dict[str, float | None] = {
        "plane": float(pg[3]) if pg is not None else None,
        "cylinder": None,
        "cone": None,
        "sphere": None,
        "torus": None,
    }
    orig_pg = sf._plane_geometry
    sf._plane_geometry = lambda *_a, **_k: None
    try:
        cy = sf.fit_cylinder_group(
            verts,
            group,
            neighbor_axes=plane_axes,
            circles=circle_recs,
            tol_mm=PROBE_TOL_MM,
            expand_neighbor_crosses=False,
        )
        if cy is not None:
            res["cylinder"] = float(cy.max_mm)
        if len(pts) >= sf.CONE_MIN_POINTS and time.monotonic() - t0 < SOFT_DIAG_S:
            co = sf.fit_cone_group(
                verts,
                group,
                neighbor_axes=plane_axes,
                tol_mm=PROBE_TOL_MM,
                expand_neighbor_crosses=False,
                _cylinder=None,
            )
            if co is not None:
                res["cone"] = float(co.max_mm)
        if len(pts) >= sf.SPHERE_MIN_POINTS and time.monotonic() - t0 < SOFT_DIAG_S:
            sp = sf.fit_sphere_group(
                verts,
                group,
                tol_mm=PROBE_TOL_MM,
                _cylinder=None,
                _cone=None,
            )
            if sp is not None:
                res["sphere"] = float(sp.max_mm)
        if len(pts) >= sf.TORUS_MIN_POINTS and time.monotonic() - t0 < SOFT_DIAG_S:
            to = sf.fit_torus_group(
                verts,
                group,
                neighbor_axes=plane_axes,
                tol_mm=PROBE_TOL_MM,
                expand_neighbor_crosses=False,
                _cylinder=None,
                _cone=None,
                _sphere=None,
            )
            if to is not None:
                res["torus"] = float(to.max_mm)
    finally:
        sf._plane_geometry = orig_pg

    best_fam = ""
    best_val: float | None = None
    for fam in ("plane", "cylinder", "cone", "sphere", "torus"):
        v = res[fam]
        if v is not None and math.isfinite(v) and (best_val is None or v < best_val):
            best_fam = fam
            best_val = v
    return res, best_fam, best_val


def _probe_dihedral_split_fits(verts, tris, refs, max_dihedral_deg: float, sf) -> bool:
    if max_dihedral_deg <= 5.0 or len(tris) > 2000:
        return False
    comps = sf._split_components(tris, refs, math.radians(8.0))
    if not comps:
        return False
    from catpart.brep.exact_types import FaceGroup

    for idx, comp in enumerate(comps):
        sub_tris = tuple(tuple(refs[i]) for i in comp)
        sub_group = FaceGroup(face_id=0, component_id=idx, triangles=sub_tris, provenance="record-subsplit")
        st, _ = sf._group_triangles(verts, sub_group)
        spts = sf._unique_points(st)
        if len(spts) < 3:
            return False
        if sf.fit_plane_group(verts, sub_group, tol_mm=TOL_MM) is not None:
            continue
        if sf.fit_cylinder_group(verts, sub_group, tol_mm=TOL_MM) is not None:
            continue
        return False
    return True


# ---------------------------------------------------------------------------
# Cause classification (closed list; refined from the 222-part scan)
# ---------------------------------------------------------------------------


def classify_face(row: dict[str, Any]) -> str:
    """Assign one cause from the closed ``CAUSES`` list without forcing ``unknown``."""
    if row.get("parent_fits_family"):
        return "wrong-split"
    if row.get("parent_store_band") == "<=1e-3" and row.get("provenance") == "record-subsplit":
        return "wrong-split"
    band = row.get("store_match_band", "none")
    kind = row.get("store_match_kind", "")
    if band == "<=1e-3":
        if kind in ("decoded-bspline", "e5-bspline-extra"):
            return "stored-bspline-refused"
        if kind in ("e5-d2-extrusion", "e5-d3-revolution"):
            return "stored-extrusion-or-revolution"
        if kind.startswith("e5-"):
            return "stored-analytic-unused"
    if row.get("fitter_refusal_gate") or row.get("curved_seed_fit"):
        return "fitter-refused-gate"
    if int(row.get("n_edge_components", 1) or 1) >= 2:
        return "mixed-faces-in-one-group"
    if int(row.get("store_union_count", 0) or 0) >= 2 or row.get("dihedral_split_fits"):
        return "mixed-faces-in-one-group"
    n_verts = int(row.get("n_vertices", 0) or 0)
    if n_verts < 12:
        return "too-few-vertices"
    if row.get("diag_truncated"):
        return "unknown"
    best_val = row.get("best_family_max_mm")
    if band == "<=1e-2" or (best_val is not None and best_val != "" and float(best_val) <= NEAR_TOL_MM):
        return "near-miss-1e-2"
    if band == "none" and (best_val is None or best_val == "" or float(best_val) > NEAR_TOL_MM):
        return "no-record-no-family"
    return "unknown"


# ---------------------------------------------------------------------------
# Wrapped emitter execution + per-part scan
# ---------------------------------------------------------------------------


def _scan_one_part(args: tuple[str, str, str, float]) -> dict[str, Any]:
    sha12, local_path, corpus_root_str, timeout_s = args
    _refuse_heldout(local_path)
    part_path = Path(corpus_root_str) / local_path
    t0 = time.monotonic()

    import exact_step_emitter as ese
    from catpart.brep import sliver_absorb as sa
    from catpart.brep import surface_fit as sf

    cap: dict[str, Any] = {}
    dense_log: dict[int, bool] = {}

    orig_decode = ese.decode_exact_surfaces
    orig_curves = ese.extract_store_curves
    orig_refine = ese.refine_face_groups
    orig_store_fit = ese.fit_unfitted_from_store
    orig_reindex = ese._reindex_face_keys
    orig_extract = ese.exact_solid.extract_closed_components
    orig_render = ese.exact_solid.render_exact_solid_step
    orig_dense_retry = sf._dense_decoded_retry

    def w_decode(data):
        res = orig_decode(data)
        cap["decoded"] = res
        return res

    def w_curves(data, *a, **kw):
        res = orig_curves(data, *a, **kw)
        cap["store_curves"] = res
        return res

    def w_dense_retry(rejected, points, tol_mm, budget):
        if budget is not None and budget[0] <= 0:
            dense_log["budget_exhausted"] = True
        return orig_dense_retry(rejected, points, tol_mm, budget)

    def w_refine(verts, grps, **kw):
        cap["pre_groups"] = tuple(grps)
        return orig_refine(verts, grps, **kw)

    def w_store_fit(verts, refined, fitted, circles, **kw):
        res = orig_store_fit(verts, refined, fitted, circles, **kw)
        cap["store_stats"] = res[1]
        return res

    def w_reindex(refined, fitted):
        res = orig_reindex(refined, fitted)
        cap["refined"] = refined
        cap["fitted"] = fitted
        cap["rewritten"], cap["surfaces"], cap["reindex_stats"] = res
        return res

    def w_extract(verts, rewritten):
        res = orig_extract(verts, rewritten)
        cap["verts"] = verts
        cap["extraction"] = res
        return res

    def w_render(*_a, **_kw):
        return ese._refusal("census-all-fitted")

    ese.decode_exact_surfaces = w_decode
    ese.extract_store_curves = w_curves
    ese.refine_face_groups = w_refine
    ese.fit_unfitted_from_store = w_store_fit
    ese._reindex_face_keys = w_reindex
    ese.exact_solid.extract_closed_components = w_extract
    ese.exact_solid.render_exact_solid_step = w_render
    sf._dense_decoded_retry = w_dense_retry

    timed_out = False
    export = None
    try:
        with _alarm(timeout_s):
            export, _verts_out, _tris_out = ese.emit_exact_step(part_path)
    except TimeoutError:
        timed_out = True
    finally:
        ese.decode_exact_surfaces = orig_decode
        ese.extract_store_curves = orig_curves
        ese.refine_face_groups = orig_refine
        ese.fit_unfitted_from_store = orig_store_fit
        ese._reindex_face_keys = orig_reindex
        ese.exact_solid.extract_closed_components = orig_extract
        ese.exact_solid.render_exact_solid_step = orig_render
        sf._dense_decoded_retry = orig_dense_retry

    if timed_out or export is None:
        return {
            "sha12": sha12,
            "local_path": local_path,
            "status": "timeout",
            "elapsed_s": round(time.monotonic() - t0, 3),
            "solid_faces": 0,
            "unfitted_faces": 0,
            "unfitted_outside_solids": 0,
            "sliver_absorbable_unfitted": 0,
            "decoded_bsplines": len(cap.get("decoded", ())),
            "has_e5_index": 0,
            "class_counts": {hex(c): 0 for c in (0xC8, 0xC9, 0xCA, 0xCB, 0xCC, 0xD2, 0xD3, 0xE7, 0xF1, 0xF4)},
            "diag_truncated": True,
            "faces": [],
        }

    status = "all-fitted" if export.refusal == "census-all-fitted" else (export.refusal or "ok")
    ext = cap.get("extraction")
    solid_fids: set[int] = set()
    if ext is not None:
        for sol in ext.solids:
            for sh in (sol.outer, *sol.voids):
                for face in sh.faces:
                    solid_fids.add(int(face.face_id))

    surfs = cap.get("surfaces", {})
    refined = cap.get("refined", ())
    rewritten = cap.get("rewritten", ())
    fitted = cap.get("fitted", {})
    verts = cap.get("verts", ())
    unfitted_outside = sum(
        1 for wg in rewritten if int(wg.face_id) not in solid_fids and surfs.get(int(wg.face_id)) is None
    )
    unfitted_items = [
        (idx, rg, wg)
        for idx, (rg, wg) in enumerate(zip(refined, rewritten))
        if int(wg.face_id) in solid_fids and surfs.get(int(wg.face_id)) is None
    ]

    # Always inspect store class counts so even non-unfitted parts carry full inventory.
    inv: dict[str, Any]
    try:
        with _alarm(max(10.0, timeout_s - (time.monotonic() - t0))):
            with open(part_path, "rb") as fh:
                data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
                try:
                    inv = _build_store_inventory(data, cap.get("decoded", ()))
                finally:
                    data.close()
    except TimeoutError:
        return {
            "sha12": sha12,
            "local_path": local_path,
            "status": "timeout",
            "elapsed_s": round(time.monotonic() - t0, 3),
            "solid_faces": len(solid_fids),
            "unfitted_faces": len(unfitted_items),
            "unfitted_outside_solids": unfitted_outside,
            "sliver_absorbable_unfitted": 0,
            "decoded_bsplines": len(cap.get("decoded", ())),
            "has_e5_index": 0,
            "class_counts": {hex(c): 0 for c in (0xC8, 0xC9, 0xCA, 0xCB, 0xCC, 0xD2, 0xD3, 0xE7, 0xF1, 0xF4)},
            "diag_truncated": True,
            "faces": [],
        }

    faces_out: list[dict[str, Any]] = []
    part_truncated = False
    sliver_absorbable = 0

    if unfitted_items:
        adj = sf._group_adjacency(list(refined))
        surf_list = [fitted.get((g.face_id, g.component_id)) for g in refined]
        store_curves = cap.get("store_curves")
        circle_recs = tuple(
            {"center": c.center, "radius": c.radius} for c in (store_curves.circles if store_curves else ())
        )
        pre_by_fid: dict[Any, list[Any]] = {}
        for g in cap.get("pre_groups", ()):
            pre_by_fid.setdefault(g.face_id, []).append(g)

        sliv_map: dict[tuple[Any, Any], Any] = {}
        try:
            with _alarm(max(5.0, timeout_s - (time.monotonic() - t0))):
                sliv = sa.absorb_slivers(verts, refined, fitted, tol_mm=TOL_MM)
                sliv_map = {(lbl.face_id, lbl.component_id): lbl for lbl in sliv.labels}
        except Exception:  # noqa: BLE001 - diagnostic only
            sliv_map = {}

        parent_cache: dict[Any, dict[str, Any]] = {}
        try:
            with _alarm(max(5.0, timeout_s - (time.monotonic() - t0))):
                for idx, rg, wg in unfitted_items:
                    truncated = time.monotonic() - t0 >= SOFT_DIAG_S
                    tris, refs = sf._group_triangles(verts, rg)
                    pts = sf._unique_points(tris)
                    diag = sf._bbox_diagonal(pts) if pts else 0.0
                    area = sum(_triangle_area(t) for t in tris)
                    n_comp = sf._group_component_count(refs) if refs else 0
                    max_dih = _max_internal_dihedral_deg(tris, refs, sf) if tris else 0.0
                    plane_axes = sf._neighbor_axes(adj.get(idx, set()), surf_list)

                    sl = sliv_map.get((rg.face_id, rg.component_id))
                    sl_label = sl.label if sl is not None else ""
                    sl_reasons = sl.reasons if sl is not None else ""
                    if sl_label == sa.LABEL_ABSORBED:
                        sliver_absorbable += 1

                    # Store match (analytic + B-spline + d2/d3).
                    sm = _match_store_surfaces(
                        pts,
                        inv,
                        t0=t0,
                        dense_log=dense_log,
                        check_bspline=not truncated,
                        check_union=False,
                    )

                    # Open-gate production families + fitter gate check.
                    fam_res, best_fam, best_val = _probe_open_gate_families(
                        verts, rg, pts, tris, plane_axes, circle_recs, sf, t0=t0
                    )
                    gate_reason = ""
                    curved_seed_fit = ""
                    if not truncated and sm["band"] != "<=1e-3":
                        gate_reason = _probe_fitter_gates(verts, rg, pts, tris, diag, plane_axes, circle_recs, sf)
                        if not gate_reason:
                            c_axes = _curved_neighbor_axes(adj.get(idx, set()), surf_list, sf)
                            extra_axes = [
                                ax for ax in c_axes if not any(abs(sf._dot(ax, pa)) >= math.cos(sf.SEED_AXIS_ANGLE) for pa in plane_axes)
                            ]
                            if extra_axes and time.monotonic() - t0 < SOFT_DIAG_S:
                                all_axes = list(plane_axes) + extra_axes
                                if sf.fit_cylinder_group(verts, rg, neighbor_axes=all_axes, circles=circle_recs, tol_mm=TOL_MM, expand_neighbor_crosses=False) is not None:
                                    curved_seed_fit = "cylinder"
                                elif len(pts) >= sf.CONE_MIN_POINTS and sf.fit_cone_group(verts, rg, neighbor_axes=all_axes, tol_mm=TOL_MM, expand_neighbor_crosses=False, _cylinder=None) is not None:
                                    curved_seed_fit = "cone"
                                elif len(pts) >= sf.TORUS_MIN_POINTS and time.monotonic() - t0 < SOFT_DIAG_S and sf.fit_torus_group(verts, rg, neighbor_axes=all_axes, tol_mm=TOL_MM, expand_neighbor_crosses=False, _cylinder=None, _cone=None, _sphere=None) is not None:
                                    curved_seed_fit = "torus"

                    # Parent unsplit check for record-subsplit groups.
                    p_info = {
                        "n_vertices": "",
                        "max_dihedral_deg": "",
                        "fits_family": "",
                        "store_band": "",
                        "store_kind": "",
                    }
                    if rg.provenance == "record-subsplit" and len(pre_by_fid.get(rg.face_id, ())) == 1:
                        if rg.face_id not in parent_cache:
                            par = pre_by_fid[rg.face_id][0]
                            ptris, prefs = sf._group_triangles(verts, par)
                            ppts = sf._unique_points(ptris)
                            pdih = _max_internal_dihedral_deg(ptris, prefs, sf) if ptris else 0.0
                            pfits = ""
                            ps_band = ""
                            ps_kind = ""
                            if not truncated and time.monotonic() - t0 < SOFT_DIAG_S:
                                if len(ppts) >= sf.CONE_MIN_POINTS and sf.fit_cone_group(verts, par, neighbor_axes=plane_axes, tol_mm=TOL_MM, expand_neighbor_crosses=False, _cylinder=None) is not None:
                                    pfits = "cone"
                                elif len(ppts) >= sf.SPHERE_MIN_POINTS and sf.fit_sphere_group(verts, par, tol_mm=TOL_MM, _cylinder=None, _cone=None) is not None:
                                    pfits = "sphere"
                                elif len(ppts) >= sf.TORUS_MIN_POINTS and sf.fit_torus_group(verts, par, neighbor_axes=plane_axes, tol_mm=TOL_MM, expand_neighbor_crosses=False, _cylinder=None, _cone=None, _sphere=None) is not None:
                                    pfits = "torus"
                                elif inv["shipped_views"] and len(ppts) >= 4:
                                    if sf.match_decoded_bspline_group(verts, par, cap.get("decoded", ()), tol_mm=TOL_MM) is not None:
                                        pfits = "decoded-bspline"
                                psm = _match_store_surfaces(
                                    ppts,
                                    inv,
                                    t0=t0,
                                    dense_log=dense_log,
                                    check_bspline=False,
                                    check_union=False,
                                )
                                ps_band = psm["band"]
                                ps_kind = psm["kind"]
                            parent_cache[rg.face_id] = {
                                "n_vertices": len(ppts),
                                "max_dihedral_deg": pdih,
                                "fits_family": pfits,
                                "store_band": ps_band,
                                "store_kind": ps_kind,
                            }
                        p_info = parent_cache[rg.face_id]

                    # Mixed-face check only if still unexplained.
                    union_count = 0
                    dih_split_fits = False
                    if (
                        not truncated
                        and sm["band"] != "<=1e-3"
                        and not gate_reason
                        and not curved_seed_fit
                        and not p_info["fits_family"]
                        and p_info["store_band"] != "<=1e-3"
                        and len(pts) >= 12
                        and time.monotonic() - t0 < SOFT_DIAG_S
                    ):
                        sm_u = _match_store_surfaces(
                            pts, inv, t0=t0, dense_log=dense_log, check_bspline=False, check_union=True
                        )
                        union_count = sm_u["union_count"]
                        if union_count < 2 and n_comp == 1:
                            dih_split_fits = _probe_dihedral_split_fits(verts, tris, refs, max_dih, sf)

                    if time.monotonic() - t0 >= SOFT_DIAG_S:
                        truncated = True
                    if truncated:
                        part_truncated = True

                    row: dict[str, Any] = {
                        "sha12": sha12,
                        "local_path": local_path,
                        "face_id": int(wg.face_id),
                        "orig_face_id": rg.face_id,
                        "component_id": rg.component_id,
                        "provenance": rg.provenance,
                        "n_triangles": len(tris),
                        "n_vertices": len(pts),
                        "size_mm": diag,
                        "area_mm2": area,
                        "n_edge_components": n_comp,
                        "max_dihedral_deg": max_dih,
                        "plane_max_mm": fam_res["plane"],
                        "cyl_max_mm": fam_res["cylinder"],
                        "cone_max_mm": fam_res["cone"],
                        "sphere_max_mm": fam_res["sphere"],
                        "torus_max_mm": fam_res["torus"],
                        "best_family": best_fam,
                        "best_family_max_mm": best_val,
                        "fitter_refusal_gate": gate_reason,
                        "curved_seed_fit": curved_seed_fit,
                        "parent_n_vertices": p_info["n_vertices"],
                        "parent_max_dihedral_deg": p_info["max_dihedral_deg"],
                        "parent_fits_family": p_info["fits_family"],
                        "parent_store_band": p_info["store_band"],
                        "parent_store_kind": p_info["store_kind"],
                        "sliver_label": sl_label,
                        "sliver_reasons": sl_reasons,
                        "store_match_band": sm["band"],
                        "store_match_kind": sm["kind"],
                        "store_match_max_mm": sm["max_mm"],
                        "store_bspline_gate": sm["bspline_gate"],
                        "store_bspline_bbox_hits": sm["bbox_hits_1e3"],
                        "store_union_count": union_count,
                        "dihedral_split_fits": int(dih_split_fits),
                        "diag_truncated": int(truncated),
                    }
                    row["cause"] = classify_face(row)
                    faces_out.append(row)
        except TimeoutError:
            part_truncated = True
            status = "timeout"

    return {
        "sha12": sha12,
        "local_path": local_path,
        "status": status,
        "elapsed_s": round(time.monotonic() - t0, 3),
        "solid_faces": len(solid_fids),
        "unfitted_faces": len(unfitted_items),
        "unfitted_outside_solids": unfitted_outside,
        "sliver_absorbable_unfitted": sliver_absorbable,
        "decoded_bsplines": len(cap.get("decoded", ())),
        "has_e5_index": inv["has_e5_index"],
        "class_counts": inv["class_counts"],
        "diag_truncated": part_truncated,
        "faces": faces_out,
    }


# ---------------------------------------------------------------------------
# Scan / Build / Check commands
# ---------------------------------------------------------------------------


def _load_manifest_dev() -> dict[str, dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        return {
            row["sha256"][:12]: row
            for row in csv.DictReader(fh)
            if row["split"] == "dev" and row["kind"] == "part"
        }


def _cmd_scan(args: argparse.Namespace) -> int:
    manifest = _load_manifest_dev()
    corpus_root = args.corpus_root.resolve()
    _refuse_heldout(str(corpus_root))

    todo: list[tuple[str, str]] = []
    for sha12, rel in ISSUE_1192_PARTS:
        _refuse_heldout(rel)
        entry = manifest.get(sha12)
        if entry is None:
            raise SystemExit(f"dyn-886: {sha12} is not a dev part in {MANIFEST}")
        if entry["local_path"] != rel:
            raise SystemExit(f"dyn-886: path mismatch for {sha12}: {rel} != {entry['local_path']}")
        if not (corpus_root / rel).is_file():
            raise SystemExit(f"dyn-886: missing file {corpus_root / rel}")
        todo.append((sha12, rel))

    if args.limit is not None:
        todo = todo[: args.limit]

    done: set[str] = set()
    args.out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    if args.resume and args.out_jsonl.is_file():
        for line in args.out_jsonl.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            done.add(row["sha12"])
    pending = [(sha, rel, str(corpus_root), float(args.part_timeout_s)) for sha, rel in todo if sha not in done]
    print(
        f"dyn-886: scanning {len(pending)}/{len(todo)} parts ({len(done)} already done), "
        f"jobs={args.jobs}, timeout={args.part_timeout_s}s",
        flush=True,
    )
    if not pending:
        return 0

    mode = "a" if args.resume and args.out_jsonl.is_file() else "w"
    completed = failed = 0
    with args.out_jsonl.open(mode, encoding="utf-8") as out_fh:
        if args.jobs <= 1:
            for item in pending:
                res = _scan_one_part(item)
                out_fh.write(json.dumps(res) + "\n")
                out_fh.flush()
                completed += 1
                print(
                    f"[{completed}/{len(pending)}] {res['sha12']} {res['elapsed_s']:6.2f}s "
                    f"status={res['status']} unfit={res['unfitted_faces']}/{res['solid_faces']} "
                    f"diag={len(res['faces'])} trunc={int(res['diag_truncated'])}",
                    flush=True,
                )
        else:
            with ProcessPoolExecutor(max_workers=args.jobs) as pool:
                futs = {pool.submit(_scan_one_part, item): item[0] for item in pending}
                for fut in as_completed(futs):
                    if fut.exception() is not None:
                        # Without this the pool runs every other part and drops it.
                        print(f"{futs[fut]} FAILED {fut.exception()!r}", flush=True)
                        failed += 1
                        continue
                    res = fut.result()
                    out_fh.write(json.dumps(res) + "\n")
                    out_fh.flush()
                    completed += 1
                    print(
                        f"[{completed}/{len(pending)}] {res['sha12']} {res['elapsed_s']:6.2f}s "
                        f"status={res['status']} unfit={res['unfitted_faces']}/{res['solid_faces']} "
                        f"diag={len(res['faces'])} trunc={int(res['diag_truncated'])}",
                        flush=True,
                    )
    return 1 if failed else 0


def _ranked_table(
    face_rows: Sequence[dict[str, str]],
    part_rows: Sequence[dict[str, str]],
) -> str:
    face_counts = Counter(row["cause"] for row in face_rows)
    parts_with = Counter()
    blocked_alone = Counter()
    for prow in part_rows:
        for cause in CAUSES:
            if prow.get(f"n_{cause}"):
                parts_with[cause] += 1
        alone = prow.get("blocked_alone_cause", "")
        if alone:
            blocked_alone[alone] += 1
    ranked = sorted(
        CAUSES,
        key=lambda c: (-blocked_alone[c], -parts_with[c], -face_counts[c], c),
    )
    lines = [
        "| cause | faces | parts_with_cause | parts_blocked_alone |",
        "|---|---:|---:|---:|",
    ]
    for cause in ranked:
        lines.append(
            f"| {cause} | {face_counts[cause]} | {parts_with[cause]} | {blocked_alone[cause]} |"
        )
    return "\n".join(lines)


def _causes_csv(table: str) -> str:
    """The ranked table as CSV, so the figures of the note have a source."""
    rows = [line.strip("| ").split(" | ") for line in table.splitlines()]
    return "".join(",".join(row) + "\n" for row in [rows[0], *rows[2:]])


def _render_csv(rows: Sequence[dict[str, str]], columns: Sequence[str]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(columns), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _splice(note_text: str, table: str) -> str:
    head, begin, rest = note_text.partition(BEGIN + "\n")
    _, end, tail = rest.partition(END)
    if not begin or not end:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def _build_rows_from_jsonl(jsonl_path: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    by_sha: dict[str, dict[str, Any]] = {}
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        by_sha[rec["sha12"]] = rec

    want_shas = [sha for sha, _rel in ISSUE_1192_PARTS]
    missing = [sha for sha in want_shas if sha not in by_sha]
    if missing:
        raise SystemExit(f"dyn-886: {len(missing)} parts missing from {jsonl_path}: {missing[:5]}")

    face_rows: list[dict[str, str]] = []
    part_rows: list[dict[str, str]] = []
    for sha12, rel in ISSUE_1192_PARTS:
        _refuse_heldout(rel)
        rec = by_sha[sha12]
        cause_counts: Counter[str] = Counter()
        for f in rec.get("faces", []):
            reclassified = dict(f)
            reclassified["cause"] = classify_face(reclassified)
            cause_counts[reclassified["cause"]] += 1
            face_rows.append(
                {
                    "sha12": sha12,
                    "local_path": rel,
                    "face_id": str(reclassified["face_id"]),
                    "orig_face_id": str(reclassified["orig_face_id"]),
                    "component_id": str(reclassified["component_id"]),
                    "provenance": str(reclassified["provenance"]),
                    "n_triangles": str(reclassified["n_triangles"]),
                    "n_vertices": str(reclassified["n_vertices"]),
                    "size_mm": _fmt(reclassified["size_mm"]),
                    "area_mm2": _fmt(reclassified["area_mm2"]),
                    "n_edge_components": str(reclassified["n_edge_components"]),
                    "max_dihedral_deg": _fmt(reclassified["max_dihedral_deg"]),
                    "plane_max_mm": _fmt(reclassified["plane_max_mm"]),
                    "cyl_max_mm": _fmt(reclassified["cyl_max_mm"]),
                    "cone_max_mm": _fmt(reclassified["cone_max_mm"]),
                    "sphere_max_mm": _fmt(reclassified["sphere_max_mm"]),
                    "torus_max_mm": _fmt(reclassified["torus_max_mm"]),
                    "best_family": str(reclassified["best_family"]),
                    "best_family_max_mm": _fmt(reclassified["best_family_max_mm"]),
                    "fitter_refusal_gate": str(reclassified["fitter_refusal_gate"]),
                    "curved_seed_fit": str(reclassified["curved_seed_fit"]),
                    "parent_n_vertices": str(reclassified["parent_n_vertices"]),
                    "parent_max_dihedral_deg": (
                        _fmt(reclassified["parent_max_dihedral_deg"])
                        if isinstance(reclassified["parent_max_dihedral_deg"], (int, float))
                        else ""
                    ),
                    "parent_fits_family": str(reclassified["parent_fits_family"]),
                    "parent_store_band": str(reclassified["parent_store_band"]),
                    "parent_store_kind": str(reclassified["parent_store_kind"]),
                    "sliver_label": str(reclassified["sliver_label"]),
                    "sliver_reasons": str(reclassified["sliver_reasons"]),
                    "store_match_band": str(reclassified["store_match_band"]),
                    "store_match_kind": str(reclassified["store_match_kind"]),
                    "store_match_max_mm": _fmt(reclassified["store_match_max_mm"]),
                    "store_bspline_gate": str(reclassified["store_bspline_gate"]),
                    "store_bspline_bbox_hits": str(reclassified["store_bspline_bbox_hits"]),
                    "store_union_count": str(reclassified["store_union_count"]),
                    "dihedral_split_fits": str(reclassified["dihedral_split_fits"]),
                    "diag_truncated": str(reclassified["diag_truncated"]),
                    "cause": str(reclassified["cause"]),
                }
            )
        ordered_causes = sorted(cause_counts)
        alone = (
            ordered_causes[0]
            if len(ordered_causes) == 1
            and rec["status"] == "unfitted-faces"
            and len(rec.get("faces", [])) == rec.get("unfitted_faces", 0)
            and rec.get("unfitted_faces", 0) > 0
            else ""
        )
        cc = rec.get("class_counts", {})
        prow: dict[str, str] = {
            "sha12": sha12,
            "local_path": rel,
            "status": str(rec["status"]),
            "elapsed_s": f"{float(rec['elapsed_s']):.3f}",
            "solid_faces": str(rec["solid_faces"]),
            "unfitted_faces": str(rec["unfitted_faces"]),
            "unfitted_outside_solids": str(rec["unfitted_outside_solids"]),
            "sliver_absorbable_unfitted": str(rec["sliver_absorbable_unfitted"]),
            "decoded_bsplines": str(rec["decoded_bsplines"]),
            "has_e5_index": str(rec["has_e5_index"]),
            "e5_0xc8": str(cc.get("0xc8", 0)),
            "e5_0xc9": str(cc.get("0xc9", 0)),
            "e5_0xca": str(cc.get("0xca", 0)),
            "e5_0xcb": str(cc.get("0xcb", 0)),
            "e5_0xcc": str(cc.get("0xcc", 0)),
            "e5_0xd2": str(cc.get("0xd2", 0)),
            "e5_0xd3": str(cc.get("0xd3", 0)),
            "e5_0xe7": str(cc.get("0xe7", 0)),
            "e5_0xf1": str(cc.get("0xf1", 0)),
            "e5_0xf4": str(cc.get("0xf4", 0)),
            "diag_truncated": str(int(bool(rec.get("diag_truncated")))),
            "causes": ";".join(ordered_causes),
            "blocked_alone_cause": alone,
        }
        for cause in CAUSES:
            prow[f"n_{cause}"] = str(cause_counts[cause]) if cause_counts[cause] else ""
        part_rows.append(prow)

    face_rows.sort(key=lambda r: (r["sha12"], int(r["face_id"])))
    part_rows.sort(key=lambda r: r["sha12"])
    return face_rows, part_rows


def _cmd_build(args: argparse.Namespace) -> int:
    face_rows, part_rows = _build_rows_from_jsonl(args.parts_jsonl)
    DATA.mkdir(parents=True, exist_ok=True)
    FACES_CSV.write_text(_render_csv(face_rows, FACE_COLUMNS), encoding="utf-8")
    PARTS_CSV.write_text(_render_csv(part_rows, PART_COLUMNS), encoding="utf-8")
    table = _ranked_table(face_rows, part_rows)
    CAUSES_CSV.write_text(_causes_csv(table), encoding="utf-8")
    if NOTE.is_file():
        NOTE.write_text(_splice(NOTE.read_text(encoding="utf-8"), table), encoding="utf-8")
        print(f"dyn-886: wrote {FACES_CSV.relative_to(ROOT)}, {PARTS_CSV.relative_to(ROOT)}, and note table")
    else:
        print(f"dyn-886: wrote {FACES_CSV.relative_to(ROOT)} and {PARTS_CSV.relative_to(ROOT)}")
    print(table)
    return 0


def _read_csv(path: Path, expected_cols: Sequence[str]) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if tuple(reader.fieldnames or ()) != tuple(expected_cols):
            raise SystemExit(
                f"dyn-886: FAIL, {path.relative_to(ROOT)} header mismatch: {reader.fieldnames}"
            )
        return list(reader)


def _cmd_check() -> int:
    if len(ISSUE_1192_PARTS) != 222:
        print(f"dyn-886: FAIL, expected 222 issue parts, got {len(ISSUE_1192_PARTS)}", file=sys.stderr)
        return 1
    for path in (FACES_CSV, PARTS_CSV, CAUSES_CSV, NOTE):
        if not path.is_file():
            print(f"dyn-886: FAIL, missing {path.relative_to(ROOT)}", file=sys.stderr)
            return 1
    face_rows = _read_csv(FACES_CSV, FACE_COLUMNS)
    part_rows = _read_csv(PARTS_CSV, PART_COLUMNS)
    want_map = dict(ISSUE_1192_PARTS)
    got_map = {r["sha12"]: r["local_path"] for r in part_rows}
    if got_map != want_map:
        print("dyn-886: FAIL, part CSV rows do not match ISSUE_1192_PARTS", file=sys.stderr)
        return 1
    if len(part_rows) != 222:
        print(f"dyn-886: FAIL, expected 222 part rows, got {len(part_rows)}", file=sys.stderr)
        return 1
    by_part: dict[str, Counter[str]] = {sha: Counter() for sha in want_map}
    for row in face_rows:
        _refuse_heldout(row["local_path"])
        if row["sha12"] not in want_map or row["local_path"] != want_map[row["sha12"]]:
            print(f"dyn-886: FAIL, unexpected face row {row['sha12']}", file=sys.stderr)
            return 1
        if row["cause"] not in CAUSES:
            print(f"dyn-886: FAIL, invalid cause {row['cause']!r}", file=sys.stderr)
            return 1
        by_part[row["sha12"]][row["cause"]] += 1

    for prow in part_rows:
        _refuse_heldout(prow["local_path"])
        counts = by_part[prow["sha12"]]
        ordered = sorted(counts)
        if prow["causes"] != ";".join(ordered):
            print(f"dyn-886: FAIL, causes mismatch on {prow['sha12']}", file=sys.stderr)
            return 1
        for cause in CAUSES:
            want_cell = str(counts[cause]) if counts[cause] else ""
            if prow[f"n_{cause}"] != want_cell:
                print(f"dyn-886: FAIL, n_{cause} mismatch on {prow['sha12']}", file=sys.stderr)
                return 1
        total_diag = sum(counts.values())
        want_alone = (
            ordered[0]
            if len(ordered) == 1
            and prow["status"] == "unfitted-faces"
            and total_diag == int(prow["unfitted_faces"])
            and total_diag > 0
            else ""
        )
        if prow["blocked_alone_cause"] != want_alone:
            print(f"dyn-886: FAIL, blocked_alone_cause mismatch on {prow['sha12']}", file=sys.stderr)
            return 1

    note_text = NOTE.read_text(encoding="utf-8")
    table = _ranked_table(face_rows, part_rows)
    if CAUSES_CSV.read_text(encoding="utf-8") != _causes_csv(table):
        print("dyn-886: FAIL, causes CSV does not match the other CSVs", file=sys.stderr)
        return 1
    want_note = _splice(note_text, table)
    if want_note != note_text:
        print("dyn-886: FAIL, note result table does not match CSVs", file=sys.stderr)
        return 1
    print(f"dyn-886: ok, {len(part_rows)} parts, {len(face_rows)} unfitted solid faces")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scan", action="store_true", help="run wrapped emitter census over #1192 Dev parts")
    mode.add_argument("--build", action="store_true", help="write CSVs and note table from runtime JSONL")
    mode.add_argument("--check", action="store_true", help="verify committed CSVs and note table without corpus")
    parser.add_argument("--corpus-root", type=Path, default=Path("/home/alan/dev/catpart-corpus"))
    parser.add_argument("--out-jsonl", type=Path, default=Path("/tmp/n886-census.jsonl"))
    parser.add_argument("--parts-jsonl", type=Path, default=Path("/tmp/n886-census.jsonl"))
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--part-timeout-s", type=float, default=120.0)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    if args.scan:
        return _cmd_scan(args)
    if args.build:
        return _cmd_build(args)
    return _cmd_check()


if __name__ == "__main__":
    raise SystemExit(main())
