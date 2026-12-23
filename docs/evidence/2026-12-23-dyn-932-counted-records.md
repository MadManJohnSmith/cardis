---
sources:
  - docs/evidence/data/dyn-932-counted-records.csv
---

# dyn-932: the list of the file says where each facet record ends (2026-12-23)

Issue #1275 (child of #845). It comes from the review of #1190 (last long facet
record) after its merge.

## Question

The readers of facet records look for the header of each record, and then have
to tell where it ends. The review shows four stores, made by hand, where they
tell wrong. Do Dev parts have such records, and does the file say the right end?

## The rule

`02 0a` and the number of records stand before the first one, a byte or `ff` and
four bytes. The records follow one another, and `X0 04 04 ff` closes the list.
dyn-922 used that for the bytes that no reader took. Now it goes first:
`_records_counted` reads the bytes after the count as that many records, up to
the end of the list. When there is one way only to do it, those are the records
of the store.

- `parse_extended_facet_records` gives them in place of its own.
- `parse_strip_records` takes out a short record that is not in the list. It asks
  only when its records show a break: one that does not end where a record starts,
  or a list that closes between two of them.
- The end of the list needs its four bytes. dyn-922 asked for two, and the
  references `00 04` look the same: `2b7d5e73dd24` had two ways for that reason.

A store with no count, or with more than one way, keeps the readers by header.
They get the four corrections of the review:

1. A reading that is a last resort cannot run over a record whose header escapes
   a count (`01 47 ff`), because no list of headers has it.
2. A reading that ends where the list closes stays, also when a strip repeats a
   reference.
3. A header with no references inside a reading does not stop it, because nobody
   loses a record there.
4. A loop with a point that has no place proves nothing.

No tolerance changes, and the Rust port has the same rules.

## Method and reproduce

`scripts/triage/dyn932_counted_records.py` exports each Dev part with and without
`_records_counted`, and compares for each store the records of the count with the
ones that the readers by header took.

```sh
python scripts/triage/dyn932_counted_records.py --corpus-root <corpus>
python scripts/triage/dyn932_counted_records.py --check
```

The run had 1,319 of the 1,381 Dev parts. The other 62 are `missing`: their
public source no longer serves the bytes that the manifest names.

## Result

The count reads 2,156 stores in one way. In 2,147 the readers by header had taken the same
records already, and in 9 they had not. All 9 are in Dev parts of their own, and the mesh of
each one gets more triangles and fewer open edges:

| Part | File | Triangles before | After | Open edges before | After |
| --- | --- | ---: | ---: | ---: | ---: |
| `13bb5c0c4961` | `LedStrips_Smooth.CATPart` | 270,136 | 273,660 | 4,850 | 0 |
| `38af32267ff7` | `Hitbox_Preview_01.CATPart` | 486,198 | 527,982 | 4,730 | 1,828 |
| `ef61cfc2c32c` | `Base.CATPart` | 340,968 | 381,168 | 3,188 | 530 |
| `50c37f72816f` | `CAASddEditPlate.CATPart` | 187,380 | 227,246 | 1,224 | 0 |
| `ca090500a25b` | `CAASddEditMember.CATPart` | 35,498 | 53,996 | 594 | 12 |
| `aed33a663178` | `_NPart#440520.CATPart` | 8,103 | 8,270 | 215 | 56 |
| `ccbb7862d8b2` | `head_ia.CATPart` | 484,980 | 485,448 | 7,686 | 7,532 |
| `086a4effaab7` | `head.CATPart` | 352,349 | 352,472 | 4,613 | 4,576 |
| `c101493e2327` | `Case_Logo_White.CATPart` | 2,242 | 2,246 | 120 | 110 |

In `aed33a663178` a record of two strips belongs to another store, which has its
own eight points. In `c101493e2327` a strip was read with references of one byte,
and they have two.

11 tries end with no reading. In each of those parts another try of the same
records does read them. I opened three (`03c6788852ef`, `c5b31a94fb54` and
`fcc76b636e75`), and there the failed try had the elements of another node, 8, 4
and 6 of them. One part, `cf7394eee6d4`, has four lists in one store and only the
last one has a count, so the readers by header read it.

No part loses triangles, and no edge gets a third use. None of the 9 parts was
exact STEP in dyn-930, so none can be lost, and none becomes exact here.

## What it does not say

The count is a property of these files, and not of a specification. A store whose
bytes have two ways keeps the old reading, and this note does not measure how
good that one is.
