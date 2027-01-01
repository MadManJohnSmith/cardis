"""Corpus-free tests for assembly file resolution and the dyn-46 CSV checker.

The resolver is exercised on synthetic relative paths only (never a corpus
file): exact stems, extension/case, whitespace, instance ordinals, copy
suffixes, separator collapse, ambiguity and the fail-closed absent verdict.
The checker is exercised on a small synthetic CSV family in ``tmp_path`` with
one deliberate error per case.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import check_assembly_resolution_csvs as checker  # noqa: E402

from catpart.assembly.resolve import (  # noqa: E402
    ABSENT,
    AMBIGUOUS,
    EXACT,
    NORMALISED,
    Resolution,
    Resolver,
    reference_name,
    stage_keys,
)


# ---------------------------------------------------------------------------
# resolver


def test_exact_resolution_is_case_insensitive() -> None:
    resolver = Resolver(["sub/Plate.CATPart"])
    for reference in ("Plate", "plate", "PLATE.CATPart", " Plate "):
        resolution = resolver.resolve(reference)
        assert resolution.status == EXACT
        assert resolution.candidate == "sub/Plate.CATPart"
        assert resolution.rule == ""
        assert resolution.resolved


def test_exact_ambiguity_never_guesses() -> None:
    resolver = Resolver(["Plate.CATPart", "Plate.CATProduct"])
    resolution = resolver.resolve("Plate")
    assert resolution.status == AMBIGUOUS
    assert resolution.candidate is None
    assert "2 candidates" in resolution.detail
    assert not resolution.resolved


def test_whitespace_stage() -> None:
    resolver = Resolver(["Bague centrale .CATPart"])
    resolution = resolver.resolve("Bague centrale")
    assert resolution.status == NORMALISED
    assert resolution.rule == "whitespace"
    assert resolution.candidate == "Bague centrale .CATPart"


def test_instance_ordinal_stage() -> None:
    resolver = Resolver(["Adaptive.CATPart"])
    resolution = resolver.resolve("Adaptive.1")
    assert (resolution.status, resolution.rule) == (NORMALISED, "instance-ordinal")
    assert resolver.resolve("Adaptive.2").candidate == "Adaptive.CATPart"


def test_copy_suffix_stage() -> None:
    resolver = Resolver(["main.CATPart", "Foo.CATPart"])
    assert resolver.resolve("main_1").rule == "copy-suffix"
    assert resolver.resolve("main_1").candidate == "main.CATPart"
    assert resolver.resolve("Foo(1)").rule == "copy-suffix"
    assert resolver.resolve("Foo v2").rule == "copy-suffix"


def test_separator_stage() -> None:
    resolver = Resolver(["Battery6Volts.CATPart"])
    resolution = resolver.resolve("Battery 6Volts")
    assert (resolution.status, resolution.rule) == (NORMALISED, "separator")
    assert resolver.resolve("Battery_6-Volts").candidate == "Battery6Volts.CATPart"


def test_absent_is_labelled_and_never_falls_back_to_a_prefix() -> None:
    resolver = Resolver(["SpatialLoft-4056E.CATPart"])
    resolution = resolver.resolve("SpatialLoft-4056")
    assert resolution.status == ABSENT
    assert resolution.candidate is None
    assert resolution.detail == "no file named 'SpatialLoft-4056'"


def test_empty_reference_is_absent() -> None:
    resolver = Resolver(["Plate.CATPart"])
    assert resolver.resolve("") == Resolution(ABSENT, detail="empty reference")


def test_path_reference_matches_the_relative_path_only() -> None:
    resolver = Resolver(["sub/Foo.CATPart"])
    exact = resolver.resolve("sub/Foo")
    assert (exact.status, exact.candidate) == (EXACT, "sub/Foo.CATPart")
    # a path reference is never resolved by its basename
    assert resolver.resolve("other/Foo").status == ABSENT
    assert resolver.resolve("Foo").candidate == "sub/Foo.CATPart"


def test_exact_mode_is_the_pre_dyn46_rule() -> None:
    resolver = Resolver(["Bague centrale .CATPart"], max_stage=0)
    assert resolver.resolve("Bague centrale").status == ABSENT
    assert resolver.resolve("Bague centrale ").status == ABSENT
    assert Resolver(["Bague centrale.CATPart"], max_stage=0).resolve(
        "Bague centrale"
    ).status == EXACT


def test_stage_keys_are_cumulative() -> None:
    keys = stage_keys("Foo bar_v2.3")
    assert keys[0] == "foo bar_v2.3"
    assert keys[1] == "foo bar_v2.3"
    assert keys[2] == "foo bar_v2"
    assert keys[3] == "foo bar"
    assert keys[4] == "foobar"


def test_stage4_preserves_unicode_and_never_collides_on_empty_key() -> None:
    # #1301.8: unrelated CJK, Cyrillic and punctuation-only names must never
    # collapse to "" and collide at stage 4.
    assert stage_keys("零_件")[4] == "零件"
    assert stage_keys("Деталь-А")[4] == "детальа"
    assert stage_keys("___")[4] == ""

    resolver = Resolver(["零件.CATPart", "Деталь.CATPart", "___.CATPart"])
    assert resolver.resolve("螺丝").status == ABSENT
    assert resolver.resolve("Болт").status == ABSENT
    assert resolver.resolve("---").status == ABSENT

    # Exact matches on non-ASCII and punctuation-only stems still resolve.
    assert resolver.resolve("零件").status == EXACT
    assert resolver.resolve("Деталь").status == EXACT
    assert resolver.resolve("___").status == EXACT

    # Separator-only differences on non-ASCII names still normalise cleanly.
    sep_resolver = Resolver(["零_件.CATPart", "Деталь-А.CATPart"])
    cjk_hit = sep_resolver.resolve("零 件")
    assert (cjk_hit.status, cjk_hit.rule, cjk_hit.candidate) == (
        NORMALISED, "separator", "零_件.CATPart"
    )
    cyr_hit = sep_resolver.resolve("Деталь А")
    assert (cyr_hit.status, cyr_hit.rule, cyr_hit.candidate) == (
        NORMALISED, "separator", "Деталь-А.CATPart"
    )

    # Copy-suffix stripping that produces an empty key must not collide either.
    copy_resolver = Resolver(["_1.CATPart"])
    assert copy_resolver.resolve("_2").status == ABSENT


def test_reference_name_strips_only_the_catia_extension() -> None:
    assert reference_name("a/b/C.Part.CATPart") == "a/b/C.Part"
    assert reference_name("  a/b/C.CATProduct ") == "a/b/C"


# ---------------------------------------------------------------------------
# CSV checker


PRODUCTS = (
    "sha16,path,repo,detected_version,ok,nodes,products,parts,edges,leaves,"
    "leaves_with_bbox,instance_total,constraints,cycles,unresolved_total,"
    "unresolved_kinds,parts_max_instances,runtime_s,error\n"
    "abc,model/P.CATProduct,r,V5,1,1,1,0,3,0,0,1,0,0,5,"
    "missing-file:3;undecodable-placement:2,0,0.1,\n"
)
SUMMARY = (
    "assembly,frame,scale,graph_ok,graph_nodes,graph_edges,graph_leaves,"
    "leaves_with_pose,leaves_with_bbox,paired,within_1mm,within_5mm,pct_1mm,"
    "pct_5mm,pct_paired_1mm,pct_paired_5mm,oracle_solids,runtime_s,note\n"
    "BW-test,w9_scale_1,1,1,10,9,10,5,5,4,1,2,10.000,20.000,25.000,50.000,7,1.0,\n"
)


def _write(directory: Path, name: str, header: list[str], rows: list[dict]) -> None:
    with (directory / name).open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def _missing_rows() -> list[dict]:
    return [
        {"label": "normalised", "rule": "instance-ordinal", "count": 2,
         "documents": 1, "sample": "model/P.CATProduct::Adaptive.1"},
        {"label": "absent", "rule": "none", "count": 1, "documents": 1,
         "sample": "model/P.CATProduct::Ghost"},
    ]


def _placement_rows() -> list[dict]:
    return [
        {"class": "position-count-mismatch", "count": 2, "documents": 1,
         "position_records": 4, "own_children": 3, "explicit": 3, "identity": 1,
         "shared": 0, "records_129b": 0, "pool_position": 1,
         "hexdump": "8d81e8f40737", "detail": "count mismatch", "sample": "P::A"},
        {"class": "record-shape:8d81-explicit-decoded", "count": 3,
         "documents": "", "position_records": "", "own_children": "",
         "explicit": "", "identity": "", "shared": "", "records_129b": "",
         "pool_position": "", "hexdump": "", "detail": "census", "sample": ""},
    ]


def _tr1700_row(**overrides) -> dict:
    row = {
        "assembly": "BW-test", "before_leaves": 10, "before_with_pose": 5,
        "before_paired": 4, "before_within_1mm": 1, "before_within_5mm": 2,
        "after_leaves": 10, "after_with_pose": 5, "after_paired": 4,
        "after_within_1mm": 1, "after_within_5mm": 2, "after_no_pose": 5,
        "after_no_oracle_solid": 1, "after_unpaired": 0, "delta_leaves": 0,
        "delta_1mm": 0, "delta_5mm": 0, "note": "",
    }
    row.update(overrides)
    return row


def _family(directory: Path) -> None:
    (directory / checker.BEFORE_PRODUCTS).write_text(PRODUCTS, encoding="utf-8")
    (directory / checker.BEFORE_SUMMARY).write_text(SUMMARY, encoding="utf-8")
    _write(directory, checker.MISSING, checker.MISSING_HEADER, _missing_rows())
    _write(directory, checker.PLACEMENTS, checker.PLACEMENT_HEADER,
           _placement_rows())
    _write(directory, checker.TR1700, checker.TR1700_HEADER, [_tr1700_row()])


def test_checker_accepts_a_consistent_family(tmp_path) -> None:
    _family(tmp_path)
    assert checker.check_dir(tmp_path) == []


def test_checker_rejects_a_missing_file_total(tmp_path) -> None:
    _family(tmp_path)
    rows = _missing_rows()
    rows[1]["count"] = 2
    _write(tmp_path, checker.MISSING, checker.MISSING_HEADER, rows)
    errors = checker.check_dir(tmp_path)
    assert any("counts sum to 4, expected 3" in error for error in errors)


def test_checker_rejects_a_bad_hexdump(tmp_path) -> None:
    _family(tmp_path)
    rows = _placement_rows()
    rows[0]["hexdump"] = "zz"
    _write(tmp_path, checker.PLACEMENTS, checker.PLACEMENT_HEADER, rows)
    errors = checker.check_dir(tmp_path)
    assert any("hexdump" in error for error in errors)


def test_checker_rejects_a_placement_total(tmp_path) -> None:
    _family(tmp_path)
    rows = _placement_rows()
    rows[0]["count"] = 3
    _write(tmp_path, checker.PLACEMENTS, checker.PLACEMENT_HEADER, rows)
    errors = checker.check_dir(tmp_path)
    assert any("counts sum to 3, expected 2" in error for error in errors)


def test_checker_rejects_a_before_mismatch(tmp_path) -> None:
    _family(tmp_path)
    _write(tmp_path, checker.TR1700, checker.TR1700_HEADER,
           [_tr1700_row(before_leaves=11)])
    errors = checker.check_dir(tmp_path)
    assert any("before_leaves" in error for error in errors)


def test_checker_rejects_a_delta_mismatch(tmp_path) -> None:
    _family(tmp_path)
    _write(tmp_path, checker.TR1700, checker.TR1700_HEADER,
           [_tr1700_row(after_within_1mm=2, delta_1mm=0)])
    errors = checker.check_dir(tmp_path)
    assert any("delta_1mm" in error for error in errors)


def test_checker_rejects_a_status_split_mismatch(tmp_path) -> None:
    _family(tmp_path)
    _write(tmp_path, checker.TR1700, checker.TR1700_HEADER,
           [_tr1700_row(after_no_pose=4)])
    errors = checker.check_dir(tmp_path)
    assert any("status split" in error for error in errors)


def test_checker_rejects_a_held_out_path(tmp_path) -> None:
    _family(tmp_path)
    rows = _missing_rows()
    rows[1]["sample"] = "heldout-v2/x/P.CATProduct::Ghost"
    _write(tmp_path, checker.MISSING, checker.MISSING_HEADER, rows)
    errors = checker.check_dir(tmp_path)
    assert any("held-out" in error for error in errors)
