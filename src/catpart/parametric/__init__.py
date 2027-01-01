"""Parametric records: the spec tree behind the framed CATIA names.

The writer stores the specification tree as length-framed ASCII names
(``L = strlen + 1`` over ``[A-Za-z0-9_.-]``) interleaved with binary
records; a parameter-name item is ``fe``-marked and followed by a value
record whose ``e6`` tag carries a little-endian float64.

- :mod:`catpart.parametric.spec_tree` -- the typed decoder
  (:func:`~catpart.parametric.spec_tree.scan_spec_tree`), returning the
  ordered item list ``{name, kind, tag, value, offset, confidence}``.
- :mod:`catpart.parametric.typed_values` -- integers, truth values,
  strings, magnitudes and relation text of the framed object streams
  (:func:`~catpart.parametric.typed_values.scan_typed_values`).

What is confirmed, candidate and negative is recorded in
``docs/format/parametric-records.md`` (evidence:
``docs/evidence/2026-12-06-spec-tree-forensics.md``). No parent/child
link is emitted, and no unit for the inline records: both are documented
negatives.
"""

from catpart.parametric.spec_tree import (
    KIND_FEATURE,
    KIND_PARAMETER,
    KIND_UNKNOWN,
    SCHEMA_VERSION,
    SpecTree,
    SpecTreeItem,
    scan_spec_tree,
)
from catpart.parametric.typed_values import (
    Relation,
    TypedValue,
    TypedValues,
    scan_typed_values,
)

__all__ = [
    "KIND_FEATURE",
    "KIND_PARAMETER",
    "KIND_UNKNOWN",
    "Relation",
    "SCHEMA_VERSION",
    "SpecTree",
    "SpecTreeItem",
    "TypedValue",
    "TypedValues",
    "scan_spec_tree",
    "scan_typed_values",
]
