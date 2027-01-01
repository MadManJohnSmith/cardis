"""cp-10: CATIA TR-1700 fidelity matcher, CI-safe.

No ``w9-sub`` snapshot and no ``oracle_solids.jsonl`` are needed: the
positive/negative battery is synthetic, and the CLI round trip uses a
tiny in-tmp oracle JSONL + exported STEP + join CSV.
"""

from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TRIAGE = ROOT / "scripts" / "triage"
sys.path.insert(0, str(TRIAGE))

import step_oracle_fidelity as sof  # noqa: E402
from timing_guard import best_seconds  # noqa: E402

CUBE_STEP = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('selftest'),'1');
FILE_NAME('selftest.stp','2026-12-06',(' '),(' '),' ',' ',' ');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));
ENDSEC;
DATA;
#1=PRODUCT('Widget','Widget','',());
#2=PRODUCT_DEFINITION_FORMATION('','',#1);
#3=PRODUCT_DEFINITION('Widget','Widget',#2,#4);
#4=PRODUCT_DEFINITION_CONTEXT('',#5,'design');
#5=APPLICATION_CONTEXT('');
#6=PRODUCT_DEFINITION_SHAPE('NONE','NONE',#3);
#7=SHAPE_DEFINITION_REPRESENTATION(#6,#8);
#8=SHAPE_REPRESENTATION('Widget',(#9),#30);
#9=ADVANCED_BREP_SHAPE_REPRESENTATION('',(#100),#30);
#10=(REPRESENTATION_RELATIONSHIP('','',#8,#9)SHAPE_REPRESENTATION_RELATIONSHIP());
#30=(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#31))GLOBAL_UNIT_ASSIGNED_CONTEXT((#32))REPRESENTATION_CONTEXT('NONE','WORKSPACE'));
#31=UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.0E-05),#32,'','');
#32=(NAMED_UNIT(#33)LENGTH_UNIT()SI_UNIT(.MILLI.,.METRE.));
#33=DIMENSIONAL_EXPONENTS(1.0,0.0,0.0,0.0,0.0,0.0,0.0);
#40=CARTESIAN_POINT('',(3.0,-2.0,5.0));
#41=DIRECTION('',(0.0,1.0,0.0));
#42=DIRECTION('',(1.0,0.0,0.0));
#43=AXIS2_PLACEMENT_3D('',#40,#41,#42);
#44=CARTESIAN_POINT('',(10.0,0.0,0.0));
#45=AXIS2_PLACEMENT_3D('',#44,#41,#42);
#50=PLANE('',#43);
#51=PLANE('',#45);
#70=EDGE_LOOP('',());
#71=FACE_OUTER_BOUND('',#70,.T.);
#100=MANIFOLD_SOLID_BREP('box',#101);
#101=CLOSED_SHELL('',(#102,#103));
#102=ADVANCED_FACE('',(#71),#50,.T.);
#103=ADVANCED_FACE('',(#71),#51,.T.);
ENDSEC;
END-ISO-10303-21;
"""


def test_selftest():
    assert sof.selftest() == 0


@pytest.mark.parametrize("a,b,label", [
    (sof.plane((1, 2, 3), (0, 0, 1)), sof.plane((1, 2, 3), (0, 0, 1)),
     "plane"),
    (sof.cylinder((1, 2, 3), (0, 0, 1), 4.0),
     sof.cylinder((1, 2, 3), (0, 0, 1), 4.0), "cylinder"),
    (sof.cone((1, 2, 3), (0, 0, 1), 4.0, 0.5),
     sof.cone((1, 2, 3), (0, 0, 1), 4.0, 0.5), "cone"),
    (sof.sphere((1, 2, 3), 7.0), sof.sphere((1, 2, 3), 7.0), "sphere"),
    (sof.torus((1, 2, 3), (0, 1, 0), 10.0, 2.0),
     sof.torus((1, 2, 3), (0, 1, 0), 10.0, 2.0), "torus"),
    (sof.bspline(2, 2, [0, 0, 1, 1], [0, 0, 1, 1], [3, 1], [3, 1],
                 [(0, 0, 0), (1, 0, 1), (0, 1, 2), (1, 1, 0)]),
     sof.bspline(2, 2, [0, 0, 1, 1], [0, 0, 1, 1], [3, 1], [3, 1],
                 [(0, 0, 0), (1, 0, 1), (0, 1, 2), (1, 1, 0)]), "bspline"),
])
def test_positive_surface_types(a, b, label):
    diff = sof.compare_surfaces(a, b)
    assert diff.same_type, label
    assert diff.angle <= sof.STANDARD.angle, (label, diff)
    assert diff.distance <= sof.STANDARD.distance, (label, diff)
    assert sof.match_faces([b], [a], sof.STANDARD).strict == 1, label


def test_rigid_transform_plus_scale_1000():
    t = sof.Transform(sof.rotation_deg("z", 90.0), (100.0, -250.0, 30.0),
                      1000.0, "selftest")
    raw_cube = sof._cube_faces((0.0, 0.0, 0.0), (0.002, 0.002, 0.002))
    our_cube = sof._cube_faces((98.0, -250.0, 30.0),
                               (100.0, -248.0, 32.0))
    placed = [sof.transform_surface(f, t) for f in raw_cube]
    assert sof.match_faces(our_cube, placed, sof.STANDARD).strict == 6
    # without the transform the same faces do not match: it is doing the work
    assert sof.match_faces(our_cube, raw_cube, sof.STANDARD).strict == 0


def _half(origin=(0, 0, 0), radius=5.0, axial=(0.0, 10.0), angular=(0.0, 180.0),
          full=False):
    return sof.cylinder(origin, (0, 0, 1), radius, full_360=full,
                        axial=axial, angular=angular)


def test_half_cylinder_equivalence_differs_from_strict():
    full = _half(full=True, angular=None)
    half_a = _half(angular=(0.0, 180.0))
    half_b = _half(angular=(180.0, 180.0))
    fm = sof.match_faces([full], [half_a, half_b], sof.STANDARD,
                         halfcyl=True)
    assert fm.strict == 1
    assert fm.equiv == 2
    assert fm.equiv - fm.strict == 1
    # a non-co-cylindrical pair earns no extra credit
    other = _half(radius=6.0, angular=(180.0, 180.0))
    fm_bad = sof.match_faces([full], [half_a, other], sof.STANDARD,
                             halfcyl=True)
    assert fm_bad.equiv == fm_bad.strict == 1


def test_half_cylinder_needs_complementary_angles():
    full = _half(full=True, angular=None)
    # overlapping halves: 0..180 and 90..270 cover 270 with a 90 overlap
    overlap = [_half(angular=(0.0, 180.0)), _half(angular=(90.0, 180.0))]
    fm = sof.match_faces([full], overlap, sof.STANDARD, halfcyl=True)
    assert fm.equiv == fm.strict == 1
    # a gap: 0..120 and 200..320
    gap = [_half(angular=(0.0, 120.0)), _half(angular=(200.0, 120.0))]
    assert sof.match_faces([full], gap, sof.STANDARD, halfcyl=True).equiv == 1
    # no angular evidence at all: no credit
    bare = sof.match_faces(
        [full], [sof.cylinder((0, 0, 0), (0, 0, 1), 5.0),
                 sof.cylinder((0, 0, 0), (0, 0, 1), 5.0)],
        sof.STANDARD, halfcyl=True)
    assert bare.equiv == bare.strict == 1


def test_half_cylinder_group_of_three_quarter_faces():
    full = _half(full=True, angular=None)
    quarters = [_half(angular=(0.0, 120.0)), _half(angular=(120.0, 120.0)),
                _half(angular=(240.0, 120.0))]
    fm = sof.match_faces([full], quarters, sof.STANDARD, halfcyl=True)
    assert fm.strict == 1
    assert fm.equiv == 3  # the >= 3 group is handled, not ignored


def test_half_cylinder_needs_the_same_axial_range():
    full = _half(full=True, angular=None, axial=(0.0, 10.0))
    disjoint = [_half(axial=(0.0, 10.0), angular=(0.0, 180.0)),
                _half(axial=(5.0, 15.0), angular=(180.0, 180.0))]
    fm = sof.match_faces([full], disjoint, sof.STANDARD, halfcyl=True)
    assert fm.equiv == fm.strict == 1


def test_half_cylinder_source_credited_once():
    # two complementary groups inside the source's radius band, but not in
    # each other's: only the first group may consume the single source.
    full = _half(radius=5.0005, full=True, angular=None)
    group1 = [_half(radius=4.9996, angular=(0.0, 180.0)),
              _half(radius=4.9996, angular=(180.0, 180.0))]
    group2 = [_half(radius=5.0014, angular=(0.0, 180.0)),
              _half(radius=5.0014, angular=(180.0, 180.0))]
    fm = sof.match_faces([full], group1 + group2, sof.STANDARD, halfcyl=True)
    assert len({i for i, _ in fm.halfcyl_extra}) == 1
    # one group completed (2 oracle faces), the second got nothing
    assert fm.equiv == 2
    assert {k for _, k in fm.halfcyl_extra} <= {0, 1}


@pytest.mark.parametrize("a,b,field", [
    (sof.plane((0, 0, 0), (math.sin(1e-2), math.cos(1e-2), 0.0)),
     sof.plane((0, 0, 0), (0, 1, 0)), "angle"),
    (sof.cylinder((0, 0, 0), (0, 0, 1), 5.05),
     sof.cylinder((0, 0, 0), (0, 0, 1), 5.0), "distance"),
    (sof.plane((0, 0, 0), (0, 0, 1)),
     sof.cylinder((0, 0, 0), (0, 0, 1), 5.0), "type"),
])
def test_negative_discriminants(a, b, field):
    diff = sof.compare_surfaces(a, b)
    if field == "type":
        assert not diff.same_type
    elif field == "angle":
        assert diff.angle > sof.STANDARD.angle
    else:
        assert diff.distance > sof.STANDARD.distance
    assert not sof._within(diff, sof.STANDARD)
    assert sof.match_faces([b], [a], sof.STANDARD).strict == 0


@pytest.mark.parametrize("pcts,expected", [
    ([51.0] * 4 + [0.0] * 5, False),
    ([51.0] * 5 + [0.0] * 4, True),
    ([50.0] * 5 + [51.0] * 4, False),
    ([50.0] * 9, False),
    ([50.1] * 5 + [0.0] * 4, True),
    ([80.0, 70.0, 60.0, 55.0, 51.0, 10.0, 0.0, 0.0, 0.0], True),
])
def test_issue_83_verdict(pcts, expected):
    assert sof.issue_83_verdict(pcts) is expected


def test_step_transform_scales_and_local_frame():
    scaled = sof.step_transform("MD-swbd-panel-0A1w")
    assert scaled.scale == 1000.0
    assert scaled.label.startswith("w9_scale_1000")
    unit = sof.step_transform("VM-vela-Mast")
    assert unit.scale == 1.0
    # JOIN_SCALES None: the declared STEP length unit still normalises to mm.
    local = sof.step_transform(
        "BW-section-bow",
        unit_clause="SI_UNIT(.CENTI.,.METRE.);SI_UNIT(.MILLI.,.METRE.)")
    assert local.scale == 1.0  # finest declared prefix wins: MILLI
    assert local.label == "local_frame_unit_milli_mixed"
    centi = sof.step_transform(
        "BW-section-bow", unit_clause="SI_UNIT(.CENTI.,.METRE.)")
    assert centi.scale == 10.0
    assert centi.label == "local_frame_unit_centi"
    metre = sof.step_transform(
        "submarine-Tr-1700-S42-vela-Mast", unit_clause="SI_UNIT($,.METRE.)")
    assert metre.scale == 1000.0
    assert metre.label == "local_frame_unit_metre"


@pytest.mark.parametrize("clause,scale,name", [
    ("SI_UNIT(.MILLI.,.METRE.)", 1.0, "milli"),
    ("SI_UNIT(.CENTI.,.METRE.)", 10.0, "centi"),
    ("SI_UNIT($,.METRE.)", 1000.0, "metre"),
    ("SI_UNIT(.KILO.,.METRE.)", 1e6, "kilo"),
    ("SI_UNIT(.CENTI.,.METRE.);SI_UNIT(.MILLI.,.METRE.)", 1.0, "milli_mixed"),
    ("CONVERSION_BASED_UNIT('METRE',#7)LENGTH_UNIT()", 1000.0,
     "metre-conversion"),
    ("", 1.0, "undeclared"),
])
def test_declared_unit_scale(clause, scale, name):
    assert sof.declared_unit_scale(clause) == (scale, name)


# ---------------------------------------------------------------------------
# Per-instance pose (P0-3) and optimal solid pairing (P0-4)
# ---------------------------------------------------------------------------

def test_instance_transform_inverts_placement_round_trip():
    local = sof._cube_faces((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))
    pose = (sof.rotation_deg("z", 90.0), (100.0, -250.0, 30.0))
    placed = [sof.transform_surface(f, sof.Transform(pose[0], pose[1]))
              for f in local]
    back = [sof.transform_surface(f, sof.instance_transform(pose, 1.0))
            for f in placed]
    assert sof.match_faces(local, back, sof.STANDARD).strict == 6


def test_instance_transform_with_scale_1000():
    """Oracle raw values are placed and in raw units: p = (t + R l) / s."""
    local = sof._cube_faces((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))
    pose = (sof.rotation_deg("x", 30.0), (-4682.6207, 12.0, 345.0))
    scale = 1000.0
    placed = []
    for f in local:
        global_mm = sof.transform_surface(f, sof.Transform(pose[0], pose[1]))
        placed.append(sof.transform_surface(
            global_mm, sof.Transform(scale=1.0 / scale)))
    back = [sof.transform_surface(f, sof.instance_transform(pose, scale))
            for f in placed]
    assert sof.match_faces(local, back, sof.STANDARD).strict == 6


def test_two_instances_of_one_part_get_distinct_poses():
    local = sof._cube_faces((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))
    pose_a = (sof.rotation_deg("z", 90.0), (100.0, -250.0, 30.0))
    pose_b = (sof.rotation_deg("x", 90.0), (-400.0, 12.0, 700.0))

    def placed(pose):
        return [sof.transform_surface(f, sof.Transform(pose[0], pose[1]))
                for f in local]

    oracle = [
        sof.Solid("S", 1, "a", "PART-A", placed(pose_a)),
        sof.Solid("S", 2, "b", "PART-B", placed(pose_b)),
    ]
    mine = [
        sof.Solid("S", 1, "a", "PART-A", list(local)),
        sof.Solid("S", 2, "b", "PART-B", list(local)),
    ]
    transforms = {"PART-A": sof.instance_transform(pose_a, 1.0),
                  "PART-B": sof.instance_transform(pose_b, 1.0)}
    result, unmatched = sof.evaluate_step("S", oracle, mine, transforms)
    assert result.matched_strict_1to1 == 12
    assert result.n_solids_complete_strict == 2
    assert unmatched == []
    # one pose for the whole STEP (the old behaviour) cannot represent both:
    # PART-A matches, PART-B does not.
    result_one, _ = sof.evaluate_step("S", oracle, mine, transforms["PART-A"])
    assert result_one.matched_strict_1to1 == 6
    assert result_one.n_solids_complete_strict == 1


def test_hungarian_optimal_and_deterministic():
    cost = [[-5.0, -4.0], [-4.0, 0.0]]
    assert sof._hungarian(cost) == [1, 0]
    assert sof._hungarian(cost) == sof._hungarian([list(r) for r in cost])
    # rectangular: more columns than rows, each row picks its own column
    assert sof._hungarian([[-2.0, -1.0, 0.0], [-1.0, -2.0, 0.0]]) == [0, 1]


def test_pair_solids_optimal_beats_greedy():
    """Greedy takes O1-M1 (2 faces) first and ends at 2; optimal reaches 4.

    Scores: O1-M1=2, O1-M2=2, O2-M1=2, O2-M2=0.
    """
    band = sof.STANDARD

    def tilted(factor, axis):
        a = factor * band.angle
        n = ((math.sin(a), 0.0, math.cos(a)) if axis == "x"
             else (0.0, math.sin(a), math.cos(a)))
        return sof.plane((0.0, 0.0, 0.0), n)

    mine = [
        sof.Solid("S", 1, "m1", "P", [tilted(0.0, "x"), tilted(0.0, "y")]),
        sof.Solid("S", 2, "m2", "P", [tilted(1.5, "x"), tilted(1.5, "y")]),
    ]
    oracle = [
        sof.Solid("S", 1, "o1", "P", [tilted(0.9, "x"), tilted(0.9, "y")]),
        sof.Solid("S", 2, "o2", "P", [tilted(0.0, "x"), tilted(0.0, "y")]),
    ]
    scores = {
        (oi, mi): sof.match_faces(mine[mi].faces, oracle[oi].faces,
                                  band).strict
        for oi in range(2) for mi in range(2)
    }
    assert scores == {(0, 0): 2, (0, 1): 2, (1, 0): 2, (1, 1): 0}, scores
    paired = sof.pair_solids(mine, oracle, band)
    assert {oi: mi for oi, (mi, _fm) in paired.items()} == {0: 1, 1: 0}
    assert sum(fm.equiv for _mi, fm in paired.values()) == 4


def test_pair_solids_half_cylinders_pair_with_one_full():
    full = _half(full=True, angular=None)
    oracle = [sof.Solid("S", 1, "o", "P",
                        [_half(angular=(0.0, 180.0)),
                         _half(angular=(180.0, 180.0))])]
    mine = [sof.Solid("S", 1, "m", "P", [full])]
    paired = sof.pair_solids(mine, oracle, sof.STANDARD)
    assert paired[0][0] == 0
    assert paired[0][1].equiv == 2


def test_counts_gate_is_symmetric_and_stricter():
    def solid(n):
        return sof.Solid("S", n, "s", "P",
                         [sof.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))] * n)

    few, many = solid(3), solid(10)
    # the old asymmetric rule accepted (few, many) but not (many, few)
    assert sof._counts_compatible(few, many) is False
    assert sof._counts_compatible(many, few) is False
    # one extra face is always tolerated, in either direction
    assert sof._counts_compatible(solid(5), solid(6))
    assert sof._counts_compatible(solid(6), solid(5))


def test_pair_solids_respects_join_ownership():
    plane = sof.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    oracle = [sof.Solid("S", i, "o", "P", [plane]) for i in range(2)]
    mine = [sof.Solid("S", i, "m", "P", [plane]) for i in range(2)]
    # oracle 0 may only pair with mine 1, oracle 1 only with mine 0
    paired = sof.pair_solids(mine, oracle, sof.STANDARD,
                            allowed={0: {1}, 1: {0}})
    assert {oi: mi for oi, (mi, _fm) in paired.items()} == {0: 1, 1: 0}
    # a restriction that admits nothing pairs nothing
    assert sof.pair_solids(mine, oracle, sof.STANDARD,
                           allowed={0: set(), 1: set()}) == {}


def test_pair_solids_stress_10k_under_60s():
    """Synthetic 10,000-solid STEP (1,000 products x 10 instances)."""

    oracle: list[sof.Solid] = []
    mine: list[sof.Solid] = []
    allowed: dict[int, set[int]] = {}
    for product in range(1000):
        for k in range(10):
            lo = (product * 1.0, k * 2.0, 0.0)
            faces = sof._cube_faces(lo, (lo[0] + 1.0, lo[1] + 1.0, lo[2] + 1.0))
            faces.append(sof.cylinder((lo[0], lo[1], lo[2]), (0, 0, 1), 0.5))
            faces.append(sof.cylinder((lo[0], lo[1], lo[2] + 1.0), (0, 0, 1), 0.5))
            oi = len(oracle)
            oracle.append(sof.Solid("S", oi, "o", f"P{product}", faces))
            mi = len(mine)
            mine.append(sof.Solid("S", mi, "m", f"P{product}", list(faces)))
        # the join says product P owns its 10 exported solids
        for k in range(10):
            allowed[product * 10 + k] = set(range(product * 10, product * 10 + 10))
    (elapsed,), (paired,) = best_seconds(
        lambda: sof.pair_solids(mine, oracle, sof.STANDARD, allowed), repeats=3
    )
    assert len(paired) == 10000
    assert elapsed < 60.0, elapsed


def test_walk_poses_reads_instances_and_keeps_first(tmp_path, monkeypatch):
    (tmp_path / "Root.CATProduct").write_bytes(b"x")
    monkeypatch.setitem(sof.p32.JOIN_ROOTS, "STEP-X", "Root")
    tree = {"instances": [
        {"instance_name": "Arm.1",
         "transform": [10.0, 20.0, 30.0, 1.0, 0.0, 0.0, 0.0]},
        {"instance_name": "Arm.1",
         "transform": [99.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]},
        {"instance_name": "Base.1", "transform": None},
        {"instance_name": "Bolt.1",
         "transform": [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]},
    ]}
    monkeypatch.setattr("catpart.fixtures_assembly.resolve_owned_assembly",
                        lambda root, docs: tree)
    poses = sof.walk_poses(tmp_path, ["STEP-X"])
    assert poses["STEP-X"]["Arm.1"] == (sof._IDENTITY3, (10.0, 20.0, 30.0))
    assert "Base.1" not in poses["STEP-X"]
    assert poses["STEP-X"]["Bolt.1"] == (sof._IDENTITY3, (0.0, 0.0, 0.0))


def test_bspline_knot_insertion_tolerated():
    base = sof.bspline(2, 2, [0.0, 1.0], [0.0, 1.0], [3, 1], [3, 1],
                       [(0, 0, 0), (1, 0, 1), (0, 1, 2), (1, 1, 0)])
    inserted = sof.bspline(2, 2, [0.0, 0.5, 1.0], [0.0, 1.0], [3, 1, 1],
                           [3, 1], [(0, 0, 0), (1, 0, 1), (0, 1, 2), (1, 1, 0)])
    assert sof._within(sof.compare_surfaces(base, inserted), sof.STANDARD)


def test_bspline_multiplicity_jump_rejected():
    base = sof.bspline(2, 2, [0.0, 1.0], [0.0, 1.0], [3, 1], [3, 1], [])
    doubled = sof.bspline(2, 2, [0.0, 1.0], [0.0, 1.0], [3, 3], [3, 1], [])
    assert not sof._within(sof.compare_surfaces(base, doubled),
                           sof.STANDARD)


def test_bspline_hausdorff_is_bidirectional():
    poles = [(0, 0, 0), (1, 0, 1), (0, 1, 2), (1, 1, 0)]
    a = sof.bspline(2, 2, [0.0, 1.0], [0.0, 1.0], [3, 1], [3, 1], poles)
    b = sof.bspline(2, 2, [0.0, 1.0], [0.0, 1.0], [3, 1], [3, 1],
                    poles + [(100.0, 0, 0)])
    assert sof._within(sof.compare_surfaces(a, a), sof.STANDARD)
    # the outlier is only on b's side: one-directional a->b would miss it
    assert not sof._within(sof.compare_surfaces(a, b), sof.STANDARD)


def test_identity_fallback_frames_classify_frame_unaligned():
    ours = [sof.plane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))]
    far = sof.plane((0.0, 0.0, 5.0), (0.0, 0.0, 1.0))
    for frame in ("local_frame", "local_frame_unit_milli",
                  "w9_scale_1000_identity_rotation", "identity_no_pose"):
        assert sof.classify_unmatched(far, ours, sof.STANDARD, frame)[0] == \
            "frame_unaligned", frame
    # a real instance pose keeps the ordinary offset classification
    assert sof.classify_unmatched(far, ours, sof.STANDARD,
                                  "w9_instance_scale_1")[0] == \
        "offset_or_radius_mismatch"


def test_report_mode_on_tiny_oracle(tmp_path, capsys):
    step = "MD-swbd-panel-0A1w"
    oracle = tmp_path / "oracle.jsonl"
    rows = [
        {"step_file": step, "solid_eid": 1, "solid_name": "box",
         "product_name": "Widget", "unit_clause": "SI_UNIT(.MILLI.,.METRE.)",
         "faces": [{"entity": "PLANE", "origin": [0.0, 0.0, 0.0],
                    "normal": [0.0, 0.0, 1.0]}]},
        {"step_file": step, "solid_eid": 2, "solid_name": "box2",
         "product_name": "Widget", "unit_clause": "SI_UNIT(.MILLI.,.METRE.)",
         "faces": [{"entity": "PLANE", "origin": [1.0, 0.0, 0.0],
                    "normal": [0.0, 0.0, 1.0]}]},
    ]
    oracle.write_text("".join(json.dumps(r) + "\n" for r in rows),
                      encoding="utf-8")
    join = tmp_path / "join.csv"
    join.write_text("step_file,product_name,catpart_stem\n"
                    f"{step},Widget,Widget\n", encoding="utf-8")
    assert sof.main(["--report", "--oracle-jsonl", str(oracle),
                     "--join-csv", str(join)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    header = lines[0].split(",")
    row = dict(zip(header, lines[1].split(",")))
    assert row["step_file"] == step
    assert row["n_solids"] == "2"
    assert row["declared_unit"] == "milli"
    assert row["join_scale"] == "1000"


def test_volume_aggregation_sums_distinct_stems():
    step_stems = {
        "STEP-A": {"part-1", "part-2"},   # two CATParts -> sum
        "STEP-B": {"part-1"},             # one CATPart
        "STEP-C": {"part-1", "missing"},  # one failed -> partial, no sum
        "STEP-D": set(),                   # nothing exported
    }
    stem_volumes = {"part-1": ("ok", 10.0), "part-2": ("ok", 5.0)}
    got = sof.aggregate_stem_volumes(step_stems, stem_volumes)
    assert got["STEP-A"] == ("ok", 15.0)
    assert got["STEP-B"] == ("ok", 10.0)  # shared CATPart counted once
    assert got["STEP-C"] == ("missing_export", None)
    assert got["STEP-D"] == ("partial_volume", None)


def test_parse_exported_step(tmp_path):
    path = tmp_path / "Widget.stp"
    path.write_text(CUBE_STEP, encoding="utf-8")
    solids = sof.parse_exported_step(path)
    assert len(solids) == 1
    assert solids[0].product_name == "Widget"
    assert {f.entity for f in solids[0].faces} == {"PLANE"}
    assert len(solids[0].faces) == 2
    # AXIS2_PLACEMENT_3D is (name, location, axis, ref): a swapped parse
    # would read the origin from the DIRECTION and the normal from the point.
    got = {(tuple(f.params["origin"]), tuple(f.params["normal"]))
           for f in solids[0].faces}
    assert got == {
        ((3.0, -2.0, 5.0), (0.0, 1.0, 0.0)),
        ((10.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    }, got


def test_parse_exported_step_axis2_standard_order(tmp_path):
    """Verbatim real-style sequence: the point comes before the directions."""
    step = """ISO-10303-21;
HEADER;
ENDSEC;
DATA;
#12=CARTESIAN_POINT('',(12.5,-3.25,7.75));
#13=DIRECTION('',(0.0,1.0,0.0));
#14=DIRECTION('',(1.0,0.0,0.0));
#15=AXIS2_PLACEMENT_3D('',#12,#13,#14);
#16=PLANE('',#15);
#20=EDGE_LOOP('',());
#21=FACE_OUTER_BOUND('',#20,.T.);
#30=MANIFOLD_SOLID_BREP('real-style',#31);
#31=CLOSED_SHELL('',(#32));
#32=ADVANCED_FACE('',(#21),#16,.T.);
ENDSEC;
END-ISO-10303-21;
"""
    path = tmp_path / "real-style.stp"
    path.write_text(step, encoding="utf-8")
    solids = sof.parse_exported_step(path)
    assert len(solids) == 1, solids
    face = solids[0].faces[0]
    assert face.entity == "PLANE"
    assert tuple(face.params["origin"]) == (12.5, -3.25, 7.75)
    assert tuple(face.params["normal"]) == (0.0, 1.0, 0.0)


# ---------------------------------------------------------------------------
# CATPart -> STEP assignment
# ---------------------------------------------------------------------------

def _solid(stem: str, product: str = "") -> sof.Solid:
    return sof.Solid(stem, 1, "s", product, [])


def test_assign_shared_products_to_all_owning_steps():
    oracle_by_step = {
        "STEP-A": [_solid("STEP-A", "SharedProd")],
        "STEP-B": [_solid("STEP-B", "SharedProd")],
        "STEP-C": [_solid("STEP-C", "SharedProd")],
    }
    join_rows = [
        {"step_file": "STEP-A", "product_name": "SharedProd",
         "catpart_stem": "Shared-YL;Shared-YR"},
        {"step_file": "STEP-B", "product_name": "SharedProd",
         "catpart_stem": "Shared-YL;Shared-YR"},
        {"step_file": "STEP-C", "product_name": "SharedProd",
         "catpart_stem": "Shared-YL;Shared-YR"},
        {"step_file": "STEP-A", "product_name": "SoloProd",
         "catpart_stem": "Solo"},
        {"step_file": "STEP-B", "product_name": "SuffixProd",
         "catpart_stem": "Suffix"},
        {"step_file": "STEP-C", "product_name": "OtherProd",
         "catpart_stem": "Base-YL"},
    ]
    exported = [
        _solid("Shared-YL", "SharedProd"),
        _solid("Shared-YR", "SharedProd"),
        _solid("Solo", "SoloProd"),
        _solid("Suffix-G", "SuffixProd"),   # CATIA suffix absent from the join
        _solid("Base", "OtherProd"),        # join carries the -YL suffix
        _solid("STEP-B", "whatever"),       # explicit stem override
        _solid("Orphan", "NoSuchProduct"),
    ]
    assigned = sof._assign_step_files(exported, oracle_by_step, join_rows)
    names = {step: [s.step_file for s in solids]
             for step, solids in assigned.items()}
    assert names["STEP-A"] == ["Shared-YL", "Shared-YR", "Solo"]
    assert names["STEP-B"] == ["Shared-YL", "Shared-YR", "Suffix-G", "STEP-B"]
    assert names["STEP-C"] == ["Shared-YL", "Shared-YR", "Base"]
    assert "Orphan" not in {n for names_ in names.values() for n in names_}


def test_cli_end_to_end(tmp_path):
    step = "MD-swbd-panel-0A1w"  # JOIN_SCALES -> 1000.0
    exported = tmp_path / "exported"
    exported.mkdir()
    (exported / f"{step}.stp").write_text(CUBE_STEP, encoding="utf-8")
    oracle = tmp_path / "oracle.jsonl"
    rows = [
        {
            "step_file": step, "solid_eid": 1,
            "solid_type": "MANIFOLD_SOLID_BREP", "solid_name": "box",
            "product_name": "Widget", "unit_clause": "",
            "uncertainty_value": "", "occt_volume_status": "occt_unavailable",
            "occt_volume": "", "n_faces": 2,
            "surface_counts": {"plane": 2}, "ceiling_class": "planar_only",
            "cyl_single_360_faces": 0, "cyl_paired_180_groups": 0,
            # raw export units (metres): JOIN_SCALES 1000 brings them to
            # the exported STEP's millimetres.
            "faces": [
                {"entity": "PLANE", "origin": [0.003, -0.002, 0.005],
                 "normal": [0.0, 1.0, 0.0]},
                {"entity": "PLANE", "origin": [0.01, 0.0, 0.0],
                 "normal": [0.0, 1.0, 0.0]},
            ],
        },
        {
            "step_file": step, "solid_eid": 2,
            "solid_type": "MANIFOLD_SOLID_BREP", "solid_name": "ball",
            "product_name": "Widget", "unit_clause": "",
            "uncertainty_value": "", "occt_volume_status": "occt_unavailable",
            "occt_volume": "", "n_faces": 1,
            "surface_counts": {"spherical": 1},
            "ceiling_class": "five_analytic",
            "cyl_single_360_faces": 0, "cyl_paired_180_groups": 0,
            "faces": [
                {"entity": "SPHERICAL_SURFACE", "center": [0.0, 0.0, 0.0],
                 "radius": 0.001},
            ],
        },
    ]
    oracle.write_text("".join(json.dumps(r) + "\n" for r in rows),
                      encoding="utf-8")
    join = tmp_path / "join.csv"
    with join.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["step_file", "product_name", "catpart_stem",
                    "catpart_found", "walk_instances", "n_solids", "n_faces"])
        w.writerow([step, "Widget", "", 0, 1, 2, 3])
    out_csv = tmp_path / "out.csv"
    unmatched_csv = tmp_path / "unmatched.csv"
    assert sof.main([
        "--oracle-jsonl", str(oracle),
        "--join-csv", str(join),
        "--exported-dir", str(exported),
        "--out-csv", str(out_csv),
        "--unmatched-csv", str(unmatched_csv),
    ]) == 0
    with out_csv.open(newline="", encoding="utf-8") as fh:
        out = list(csv.DictReader(fh))
    assert len(out) == 2
    row, total = out[0], out[1]
    assert row["step_file"] == step
    assert row["frame"].startswith("w9_scale_1000")
    assert int(row["matched_strict_1to1"]) == 2
    assert int(row["matched_halfcyl_equiv"]) == 2
    assert int(row["n_solids_paired"]) == 1
    assert int(row["n_solids_complete_strict"]) == 1
    assert float(row["pct_faces_strict"]) == pytest.approx(2 / 3 * 100)
    assert total["step_file"] == "TOTAL"
    assert int(total["matched_strict_1to1"]) == 2
    with unmatched_csv.open(newline="", encoding="utf-8") as fh:
        unmatched = list(csv.DictReader(fh))
    assert [u["unmatched_reason"] for u in unmatched] == [
        "missing_solid_export"
    ]
    assert unmatched[0]["solid_eid"] == "2"
