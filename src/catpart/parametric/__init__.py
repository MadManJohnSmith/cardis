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
``docs/evidence/2026-12-06-spec-tree-forensics.md``). The inline records
carry no parent/child link and no unit: both are documented negatives. The
framed object streams do name the owner of each value, on request
(``scan_typed_values(data, owners=True)``).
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
    ValueOwner,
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
    "ValueOwner",
    "scan_spec_tree",
    "scan_typed_values",
]
