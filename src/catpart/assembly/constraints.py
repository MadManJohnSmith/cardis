"""Typed CATIA assembly-constraint vocabulary for product framed names.

Assembly constraints (``Coincidence.1``, ``Offset.2``, ``Fix.1`` ...) are
ordinary framed names in a ``.CATProduct`` pool, sharing the ``X.N`` shape
of instance names.  The classifier is the phase-6 §2.3 separation
vocabulary measured by dyn-22 (``docs/evidence/2026-12-07-spec-tree-
product-vocab.md`` §3): the stem before the first dot is lower-cased and
matched against the canonical prefixes, longest first.

What is decoded is only what the evidence supports: the constraint
*exists* and its *kind*.  Its operands are a documented negative -- the
candidate id tokens near a constraint do not identify the instances it
relates (``constraint_target_ids`` in ``docs/format/dictionary.json``),
and an ``Offset`` distance is not a confirmable adjacent f64
(``offset_constraint_distance``).  The graph therefore emits
``operands: null`` with the reopen criterion, never a guessed target.
"""

from __future__ import annotations

#: Canonical CATIA constraint prefixes -> family, longest first (dyn-22).
CONSTRAINT_TYPES: tuple[tuple[str, str], ...] = (
    ("cx_surface contact", "contact"),
    ("surface contact", "contact"),
    ("contact surfacique", "contact"),
    ("cx_coincidence", "coincidence"),
    ("coïncidence", "coincidence"),
    ("coincidence", "coincidence"),
    ("contact linéique", "contact"),
    ("line contact", "contact"),
    ("contact ponctuel", "contact"),
    ("point contact", "contact"),
    ("parallelism", "parallelism"),
    ("parallélisme", "parallelism"),
    ("perpendicularity", "perpendicularity"),
    ("perpendicularité", "perpendicularity"),
    ("décalage", "offset"),
    ("offset", "offset"),
    ("fixe", "fix"),
    ("fix", "fix"),
    ("angle", "angle"),
)

#: The format-dictionary entries a constraint record points at.
DICTIONARY_ID = "assembly_constraints"
TARGETS_DICTIONARY_ID = "constraint_target_ids"
OFFSET_DICTIONARY_ID = "offset_constraint_distance"

#: Unit of an adjacent numeric parameter per family.  ``Offset`` distances are
#: read in product millimetres (the transform unit); angles are degrees by the
#: CATIA UI convention -- both stay ``candidate`` because the value site is not
#: confirmed (dyn-22 §6).
UNIT_BY_KIND: dict[str, str] = {
    "offset": "mm",
    "angle": "deg",
}


def constraint_kind(name: str) -> str:
    """The canonical constraint family of ``name``, or ``""``.

    Same rule as ``fixtures_assembly.is_constraint_name`` (exact stem match
    or optional boundary delimiter followed by ASCII digits, longest prefix
    first), with the family kept instead of collapsed to a boolean.
    """
    base = name.split(".")[0].strip().lower()
    for token, family in CONSTRAINT_TYPES:
        if base == token:
            return family
        if base.startswith(token):
            trimmed = base[len(token) :].lstrip(" -_")
            if trimmed and trimmed.isascii() and trimmed.isdigit():
                return family
    if base.startswith("cx_") and "contact" in base:
        return "contact"
    return ""


def constraint_unit(kind: str) -> str:
    """Unit attached to an adjacent numeric parameter (``unknown`` if none)."""
    return UNIT_BY_KIND.get(kind, "unknown")


def operands_reason() -> str:
    """Why ``operands`` is null, with the measured reopen criterion."""
    return (
        "constraint operand targets are not decoded: nearby e8/e9 id tokens "
        "resolve to no instance record and the AP ids shared by instances and "
        "constraints are many-to-many (dyn-22 negative; reopen criterion in "
        "docs/evidence/2026-12-07-spec-tree-product-vocab.md §5)"
    )
