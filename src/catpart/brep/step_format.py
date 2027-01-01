"""Shared stdlib-only STEP (ISO 10303-21) serialization primitives.

This internal leaf module centralizes the low-level formatting, reference-axis
selection, sequential entity writer, and Part-21 envelope assembly shared by
:mod:`catpart.brep.exact_solid`, :mod:`catpart.brep.step_entities`, and
:mod:`catpart.brep.step_export`.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable

AP214_SCHEMA = "AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }"


def format_step_real(value: float, digits: int = 15) -> str:
    """A deterministic STEP real (no ``-0`` and always a decimal point)."""
    if value == 0.0:
        return "0."
    text = f"{value:.{digits}g}"
    mantissa, separator, exponent = text.partition("e")
    if "." not in mantissa:
        mantissa += "."
    if separator:
        return f"{mantissa}E{int(exponent)}"
    return mantissa


def escape_step_string(value: str) -> str:
    """Escape single quotes for STEP string literals."""
    return value.replace("'", "''")


def step_ref_direction(
    normal: tuple[float, float, float],
) -> tuple[float, float, float]:
    """A deterministic unit placement X axis perpendicular to ``normal``."""
    axes: tuple[tuple[float, float, float], ...] = (
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    )
    candidate = min(
        axes,
        key=lambda axis: (
            abs(normal[0] * axis[0] + normal[1] * axis[1] + normal[2] * axis[2]),
            axis,
        ),
    )
    cx = candidate[1] * normal[2] - candidate[2] * normal[1]
    cy = candidate[2] * normal[0] - candidate[0] * normal[2]
    cz = candidate[0] * normal[1] - candidate[1] * normal[0]
    length = math.sqrt(cx * cx + cy * cy + cz * cz)
    if length == 0.0 or not math.isfinite(length):
        return (1.0, 0.0, 0.0)
    return (cx / length, cy / length, cz / length)


class StepWriter:
    """Deterministic sequential STEP instance numbering in emission order."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.counts: Counter[str] = Counter()
        self._next = 1
        self._context_2d_ref: str | None = None

    def add(self, entity_type: str, body: str) -> str:
        reference = f"#{self._next}"
        self._next += 1
        self.lines.append(f"{reference}={body};")
        self.counts[entity_type] += 1
        return reference

    def context_2d(self) -> str:
        if self._context_2d_ref is None:
            self._context_2d_ref = self.add(
                "PARAMETRIC_REPRESENTATION_CONTEXT",
                "( GEOMETRIC_REPRESENTATION_CONTEXT(2) "
                "PARAMETRIC_REPRESENTATION_CONTEXT() "
                "REPRESENTATION_CONTEXT('2D SPACE','') )",
            )
        return self._context_2d_ref

    def comment(self, text: str) -> None:
        self.lines.append(f"/* {text} */")


def assemble_part21(
    *,
    description: str,
    file_name: str,
    data_lines: Iterable[str],
    time_stamp: str = "",
    author: str = "catpart",
    organization: str = "catpart",
    preprocessor_version: str = "catpart exact solid",
    originating_system: str = "CARDIS",
    authorization: str = "",
    schema: str = AP214_SCHEMA,
    implementation_level: str = "2;1",
) -> str:
    """Assemble an ISO-10303-21 Part-21 STEP file with a trailing newline.

    ``description`` and ``file_name`` are interpolated verbatim so callers
    control escaping conventions.
    """
    lines = [
        "ISO-10303-21;",
        "HEADER;",
        f"FILE_DESCRIPTION(('{description}'),'{implementation_level}');",
        f"FILE_NAME('{file_name}','{time_stamp}',('{author}'),('{organization}'),"
        f"'{preprocessor_version}','{originating_system}','{authorization}');",
        f"FILE_SCHEMA(('{schema}'));",
        "ENDSEC;",
        "DATA;",
        *data_lines,
        "ENDSEC;",
        "END-ISO-10303-21;",
    ]
    return "\n".join(lines) + "\n"
