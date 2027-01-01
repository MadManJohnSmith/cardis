"""The export summary's ``quality`` block (honesty audit 2026-11-29).

L2 only checks for a non-empty manifold mesh; ``quality`` names what a passing
export did not export or inferred so the viewer can badge it. Corpus-free:
synthetic summaries exercise every counted source and the status ladder.
"""

from __future__ import annotations

from catpart.geometry import export


def _summary(**blocks) -> dict:
    summary = {"warnings": blocks.pop("warnings", [])}
    summary.update(blocks)
    return summary


def test_complete_when_nothing_is_declined_or_inferred() -> None:
    q = export.quality_block(_summary(warnings=[{"class": "open-shell", "detail": "12 boundary edges"}]))
    assert q == {
        "status": "complete",
        "declined": {},
        "declined_total": 0,
        "filtered_degenerate": 0,
        "dup_pin_loops": 0,
        "inferred_grid_meshes": 0,
        "untrimmed_bspline_surfaces": 0,
    }


def test_declined_classes_and_route_refusals_make_it_partial() -> None:
    q = export.quality_block(
        _summary(
            warnings=[
                {"class": export.WARN_PRIMARY_SKIP, "detail": "71 primary facet loops skipped"},
                {"class": export.WARN_EXTENDED_DECLINED, "detail": "3 extended-header records"},
                {"class": export.WARN_EXTENDED_FILTERED, "detail": "9 degenerate members"},
            ],
            seebody_gp={"records_total": 10, "records_accepted": 7},
            bagrep_face_gp={"guard_refused": 2},
        )
    )
    assert q["status"] == "partial"
    assert q["declined"] == {
        export.WARN_EXTENDED_DECLINED: 3,
        export.WARN_PRIMARY_SKIP: 71,
        "route-records-refused": 5,
    }
    assert q["declined_total"] == 79
    assert q["filtered_degenerate"] == 9


def test_dup_pin_grids_and_untrimmed_surfaces() -> None:
    q = export.quality_block(
        _summary(
            warnings=[
                {"class": export.WARN_CURVE_ENTRY_EXPORTED, "detail": "58205 facet loops referencing skip slots"},
                {"class": export.WARN_CURVE_ENTRY, "detail": "1651 facet loops reference skip slots"},
            ],
            surface_tessellation={"tessellated": 4, "refused": 0},
        )
    )
    assert q["status"] == "partial+inferred"
    assert q["dup_pin_loops"] == 58205
    assert q["declined"] == {export.WARN_CURVE_ENTRY: 1651}
    assert q["untrimmed_bspline_surfaces"] == 4
    grid_only = export.quality_block(
        _summary(warnings=[{"class": export.WARN_GRID_MESHED, "detail": "2 structured point grid(s)"}])
    )
    assert grid_only["status"] == "inferred"
    assert grid_only["inferred_grid_meshes"] == 2


def test_unresolved_facet_candidates_make_it_partial() -> None:
    q = export.quality_block(
        _summary(
            warnings=[
                {
                    "class": export.WARN_UNRESOLVED_FAMILY,
                    "detail": "2 unparseable facet header candidates; "
                    "unexported families: none",
                }
            ]
        )
    )
    assert q["status"] == "partial"
    assert q["declined"] == {export.WARN_UNRESOLVED_FAMILY: 2}
    assert q["declined_total"] == 2


def test_partial_salvage_colliding_triangles_make_it_partial() -> None:
    q_ext = export.quality_block(
        _summary(
            warnings=[
                {
                    "class": export.WARN_EXTENDED_TRIANGLES_DECLINED,
                    "detail": "2 colliding triangles of partially-admitted "
                    "extended-header records (0x47/0x4f) declined",
                }
            ]
        )
    )
    assert q_ext["status"] == "partial"
    assert q_ext["declined"] == {export.WARN_EXTENDED_TRIANGLES_DECLINED: 2}
    assert q_ext["declined_total"] == 2

    q_curve = export.quality_block(
        _summary(
            warnings=[
                {
                    "class": export.WARN_CURVE_ENTRY_EXPORTED,
                    "detail": "1 facet loops referencing skip slots",
                },
                {
                    "class": export.WARN_CURVE_ENTRY_TRIANGLES_DECLINED,
                    "detail": "1 colliding triangles of partially-admitted "
                    "curve-entry loops declined",
                },
            ]
        )
    )
    assert q_curve["status"] == "partial+inferred"
    assert q_curve["declined"] == {export.WARN_CURVE_ENTRY_TRIANGLES_DECLINED: 1}
    assert q_curve["declined_total"] == 1
    assert q_curve["dup_pin_loops"] == 1
