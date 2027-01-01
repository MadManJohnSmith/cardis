"""Unit tests for the shared STEP serialization primitives in step_format."""

from __future__ import annotations

import math
from collections import Counter

from catpart.brep import exact_solid, step_entities, step_export
from catpart.brep.step_format import (
    AP214_SCHEMA,
    StepWriter,
    assemble_part21,
    escape_step_string,
    format_step_real,
    step_ref_direction,
)


def test_format_step_real_edge_cases() -> None:
    assert format_step_real(0.0) == "0."
    assert format_step_real(-0.0) == "0."
    assert format_step_real(1.0) == "1."
    assert format_step_real(-2.0) == "-2."
    assert format_step_real(42.0, digits=9) == "42."
    assert format_step_real(0.1 + 0.2, digits=12) == "0.3"
    assert format_step_real(1e-7) == "1.E-7"
    assert format_step_real(1.5e-7, digits=12) == "1.5E-7"
    assert format_step_real(1e20) == "1.E20"
    assert format_step_real(-3.25e-9) == "-3.25E-9"


def test_escape_step_string() -> None:
    assert escape_step_string("plain") == "plain"
    assert escape_step_string("a'b") == "a''b"
    assert escape_step_string("''") == "''''"
    assert escape_step_string("") == ""


def test_step_ref_direction_orthogonal_unit_and_deterministic() -> None:
    for normal in (
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
        (1.0, 1.0, 1.0),
        (-0.3, 0.7, -0.5),
    ):
        ref = step_ref_direction(normal)
        length = math.sqrt(ref[0] ** 2 + ref[1] ** 2 + ref[2] ** 2)
        dot = ref[0] * normal[0] + ref[1] * normal[1] + ref[2] * normal[2]
        assert math.isclose(length, 1.0, abs_tol=1e-12)
        assert math.isclose(dot, 0.0, abs_tol=1e-12)

    # Zero and non-finite inputs fall back deterministically to +X.
    assert step_ref_direction((0.0, 0.0, 0.0)) == (1.0, 0.0, 0.0)
    assert step_ref_direction((math.nan, 0.0, 0.0)) == (1.0, 0.0, 0.0)
    assert step_ref_direction((math.inf, 0.0, 0.0)) == (1.0, 0.0, 0.0)


def test_step_writer_numbering_counts_and_comments() -> None:
    writer = StepWriter()
    assert isinstance(writer.counts, Counter)
    r1 = writer.add("CARTESIAN_POINT", "CARTESIAN_POINT('',(0.,0.,0.))")
    writer.comment("midpoint")
    r2 = writer.add("CARTESIAN_POINT", "CARTESIAN_POINT('',(1.,0.,0.))")
    r3 = writer.add("DIRECTION", "DIRECTION('',(1.,0.,0.))")

    assert (r1, r2, r3) == ("#1", "#2", "#3")
    assert writer.lines == [
        "#1=CARTESIAN_POINT('',(0.,0.,0.));",
        "/* midpoint */",
        "#2=CARTESIAN_POINT('',(1.,0.,0.));",
        "#3=DIRECTION('',(1.,0.,0.));",
    ]
    assert dict(writer.counts) == {"CARTESIAN_POINT": 2, "DIRECTION": 1}


def test_assemble_part21_defaults_and_custom_fields() -> None:
    default_text = assemble_part21(
        description="escaped''desc",
        file_name="part''name.stp",
        data_lines=["#1 = CARTESIAN_POINT('',(0.,0.,0.));"],
    )
    assert default_text.endswith("\n")
    assert default_text.splitlines() == [
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('escaped''desc'),'2;1');",
        "FILE_NAME('part''name.stp','',('catpart'),('catpart'),'catpart exact solid','CARDIS','');",
        f"FILE_SCHEMA(('{AP214_SCHEMA}'));",
        "ENDSEC;",
        "DATA;",
        "#1 = CARTESIAN_POINT('',(0.,0.,0.));",
        "ENDSEC;",
        "END-ISO-10303-21;",
    ]

    ap203_text = assemble_part21(
        description="raw 'desc'",
        file_name="cube.stp",
        time_stamp="2026-01-01T00:00:00",
        preprocessor_version="catpart brep graph",
        originating_system="catpart",
        schema="CONFIG_CONTROL_DESIGN",
        data_lines=["#1=CARTESIAN_POINT('',(0.,0.,0.));"],
    )
    assert ap203_text.splitlines() == [
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('raw 'desc''),'2;1');",
        "FILE_NAME('cube.stp','2026-01-01T00:00:00',('catpart'),('catpart'),'catpart brep graph','catpart','');",
        "FILE_SCHEMA(('CONFIG_CONTROL_DESIGN'));",
        "ENDSEC;",
        "DATA;",
        "#1=CARTESIAN_POINT('',(0.,0.,0.));",
        "ENDSEC;",
        "END-ISO-10303-21;",
    ]


def test_emitter_private_aliases_point_to_step_format() -> None:
    assert exact_solid._real is format_step_real
    assert exact_solid._step_string is escape_step_string
    assert exact_solid._ref_direction is step_ref_direction
    assert exact_solid._Writer is StepWriter

    assert step_entities._real is format_step_real
    assert step_entities._step_string is escape_step_string
    assert step_entities._ref_direction is step_ref_direction
    assert step_entities._Writer is StepWriter

    assert step_export._real is format_step_real
    assert step_export._ref_direction is step_ref_direction
    assert step_export._Writer is StepWriter
