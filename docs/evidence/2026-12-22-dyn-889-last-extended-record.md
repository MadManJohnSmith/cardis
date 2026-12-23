---
sources:
  - docs/evidence/data/dyn-889-last-extended-record.csv
---

# dyn-889: a long facet record that ends on no known header is read when its content proves it (2026-12-22)

Issue #1186.

## Question

`composite.parse_extended_facet_records` dropped the last long facet record
(the 5 and 6 byte headers) of some stores, or read it at half its width. The
mesh then lost a cap. Which Dev parts does that touch, and does reading the
record change any other part?

## Cause

The references of a record can hold bytes that look like a facet header. The
law of #65 handles that inside a store: a record can run past such a false
header if it ends exactly on a later one. Two kinds of record have no later
header to end on:

1. **The last record of a store.** The store goes on with another list, in the
   measured parts the one of the colours (`next_bytes` `30 04 04 ...`).
2. **A record before an escaped header.** `01 47 ff` opens a record whose first
   count takes more than one byte. The scan that lists the ends does not list
   that form. The two-byte reading was refused, and the one-byte reading, which
   stops before the false header, won (`without_rule` is `read-at-1-byte`).

## Rule

An end past the next candidate header that is on no header is now accepted
when the reading proves itself on the decoded elements:

- every reference is inside the element space,
- none is repeated inside a triangle or a loop,
- every loop is on the plane of the stored normal, if the record has one.

A single triangle, a loop of fewer than three, or a normal without a
finite direction proves nothing. The proofs of one store may read at most 4
references per byte, so a damaged file cannot make them slow.

The rule is the last resort, after every form of the counts that the reader
knows. A reading that ends on a header stays, and so does one that stops before the next header and passes the same proof. A reading
never covers a record that is already accepted.

The proof can also hold by chance: in a large element space almost any bytes
pass as references, and a loop of three is always on some plane. So the reading
must also not run over a header that starts a record of its own: its counts add
up, and its references are in bounds. The made-up stores in
`tests/test_last_extended_record.py` lost a real record without these two
limits; the reviews of #1190 found them.

Without decoded elements nothing changes. The Rust port has the same rule.

## Method and reproduce

`scripts/triage/n1186_last_extended_record_census.py --corpus-root <corpus>`
exports every Dev part and lists the records that only this rule accepts.
Where there is one, it exports again without the rule and scores both meshes
with the L2 gate of the fitness runner. `--check` needs no corpus. It fails
when a part stops passing L2, gains open edges or loses triangles.

    .venv/bin/python scripts/triage/n1186_last_extended_record_census.py --check

The run had 1,319 of the 1,381 Dev parts. The other 62 are `missing` in the
CSV: their public source no longer serves the bytes that the manifest names.

## Result

8 parts have such a record, one each. All 8 meshes close. The other 1,311
parts are `no-such-record`: the rule accepts nothing in them.

| Part | File | Marker | References | Triangles before | Open edges before | Triangles after | Open edges after |
|---|---|---|---|---|---|---|---|
| `0d68dc7f536f` | SpatialLoft-4076E | `0x43` | 334 | 3,370 | 214 | 3,582 | 0 |
| `5110dfec8ac3` | Bout_Test_Tube | `0x4f` | 1,046 | 2,706 | 902 | 3,608 | 0 |
| `5a4dcd70ac92` | 6b52067b_1c44_419bd478_5560 | `0x46` | 5,039 | 14,973 | 141 | 19,872 | 0 |
| `5b38a50bcf85` | Etage1 | `0x4f` | 1,150 | 3,018 | 1,006 | 4,024 | 0 |
| `996fc82b2592` | 6b52067b_1c44_419bd478_5560 | `0x46` | 5,039 | 14,973 | 141 | 19,872 | 0 |
| `e3d4c2d11fdf` | 6b52067b_1c44_419bd454_4adf | `0x46` | 5,039 | 14,973 | 141 | 19,872 | 0 |
| `eefa07123a19` | Piece1 | `0x4f` | 536 | 1,422 | 474 | 1,896 | 0 |
| `fcc76b636e75` | 6b52067b_1c44_419bd454_4adf | `0x46` | 5,039 | 14,973 | 141 | 19,872 | 0 |

`0d68dc7f536f` is the second kind, the other 7 are the first.

The 8 pass L2 before and after, because L2 does not ask for a closed mesh.

## What this does not show

- A ninth part, `f761ee7ee0bb`, is not in this run. The issue lists it as
  closed by a prototype of the same rule.
- The `0x46` and `0x43` records store no normal, so only the element space and
  the repeats prove those 5 [derived: 4 + 1]. The closed mesh is the outside check.
- Exact STEP is not measured here. The exact comparison of the PR has it.

## Reopen criterion

Reopen if a Dev part loses a face or opens its mesh because a record was read
on its content, or if a store has a later header that such a record covers.
