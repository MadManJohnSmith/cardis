# N-621: a synthetic multi-region (W1-B) fixture, and the route on Dev (dyn-813, 2026-12-14)

Issue [#907](https://github.com/MadManJohnSmith/catpart-parser/issues/907)
(parent #80). The laws registry records the W1-B multi-region decode
(`composite._decode_multiregion`, port `decode_multiregion`) as "invoked on
128 parts; the multi-region reading returned ok on 0"
(`docs/evidence/data/phase4-laws-registry.csv`). `tests/fixtures_gen.py` had
no file that reaches the route through the export seam. The issue asks for
such a fixture, or for the route to be retired if no fixture can be built
from the documented law.

This is a local measurement, not a fitness row. It does not replace the
owner's fitness run (ADR-0003) and moves no L1/L2/L3 scalar (ADR-0001).

## Question

1. Can a file built from the law in `_decode_multiregion`'s docstring and
   `docs/evidence/marathon/w1b-progress.md` reach the route through the
   export seam and be read correctly by it?
2. What does the route do on the Dev corpus on `main` today?

## Result 1: the fixture exists, so the route stays

`geometry-unrouted-elementspace-multi-region` (`tests/fixtures_gen.py`,
`_multi_region_store`) is the MB-Frames-middle-centr-YL shape in miniature:
no pool group, no edge group, two periods, each a token node followed by its
own facet records over that node's element space.

- Period 0: the 12-point composite box without its z = 60 face (an open
  shell, like that part's row of panels).
- Period 1: the same open box moved +200 in x, its five faces written over
  the other diagonal with the same winding (strip `(a, b, c, d)` becomes
  `(b, d, a, c)`, fan `(a, b, c, d)` becomes `(b, c, d, a)`).

Through `catpart-export`:

| Reading | Points | Triangles | Manifold | Degenerate | Stage |
|---|---:|---:|---|---:|---|
| single-rep (route answering `not-family`) | 12 | 20 | no | 0 | `identity-table-walk` |
| `main` and this branch (route adopted) | 24 | 20 | yes | 0 | `identity-multiregion`, 2 reps |

The single-rep reading resolves period 1's records over node 0's points:
every quad carries both diagonals and its boundary edges are over-used. No
triangle repeats, so the stage-15 dedup has nothing to drop, and the seam and
the #70 relist pass do not resolve it. The route reads each period against
its own node and is adopted, with the warning `composite-multiregion-decode`.
The PLY carries period 1 at its own +200 x coordinates.

The box has to stay open. Over the closed box the #70 relist pass adopts
first (`primary-loop-relist-skip`, 12 triangles): it drops period 1 and the
route is never reached.

Tests: `test_composite_multiregion_fixture_exports_both_periods` and
`test_composite_multiregion_fixture_needs_the_route`
(`tests/test_composite_export.py`). The fixture joins the fidelity fixture
matrix (`scripts/fidelity_run.py`, stage 3), so Python and Rust are compared
on it: 421/421 rows match, PLY byte-identical.

## A parity bug the fixture found

The first fidelity run on the fixture failed: `$.composite: key-set differs
python-only=['_space_offsets']`. When the fire gate adopts the multi-region
reading, `decode_composite_store` returned the route's `info` with the private
`_space_offsets` key still in it, so the Python export summary carried
`"_space_offsets": [0, 12]`. Every other arm pops that key; the pool-less
fallback arm already did. The port's summary has no such field. The fix pops
it in the adoption arm (`src/catpart/geometry/composite.py`); the port needs
no change. The new export test asserts the key is absent and fails on `main`.

No Dev part reaches that arm (below), which is why no corpus parity run saw it.
Any part that the route adopts elsewhere (the submarine snapshot) would have
shown it.

## Result 2: the route on Dev

Method: every Dev part (manifest rows with `split == dev` and `kind == part`:
1,381, all present under the local corpus root; no held-out file was opened,
decoded or downloaded, ADR-0005) through `build_inspect_report` and
`build_export`, 4 processes, once with `main` (`4422477`) and once with this
branch. A wrapper around `composite._decode_multiregion`, local and not
committed, recorded each call's call site and returned status without
changing the result.

| Call site in `decode_composite_store` | Parts | Calls | Status |
|---|---:|---:|---|
| pool-less fallback (the registry pass raised, no pool groups) | 128 | 128 | `not-family` on all 128 |
| fire gate (assembled mesh not manifold or with degenerates) | 0 | 0 | never reached |

The 128 parts are in 5 repositories (`SSadayuki/B31CAADoc` 106,
`zhoujason457-stack/CAA_PrjSrc` 8, `povdoigt/SP-02` 6, `huanhuan233/CAAclean`
6, `Apoloo13/ASE_III` 2); 118 still export by another route and 10 refuse
with `empty-geometry-store`, as on `main`. None has two decodable token nodes,
so the route has no Dev adopter. This matches the registry's 128 and its 0.

Data: `docs/evidence/data/dyn-813-n621-multiregion-route-dev.csv`, one row per
Dev part (export outcome, calls and `ok` results per call site, adopted,
baseline A identical).

## Baseline A

SHA-256 of the `build_inspect_report` JSON (sorted keys), of the
`build_export` summary JSON (sorted keys) or the error class plus the hash of
its detail, and of the PLY bytes, `main` against this branch: identical on
1,381/1,381 Dev parts (1,352 exports with a PLY, 29 refusals:
19 `missing-geometry-store`, 10 `empty-geometry-store`).

## What this does NOT show

- Whether the route still adopts on the external populations it was built
  for (the submarine snapshot: not-manifold 275 -> 40 on 2026-11-22, W1-B
  note; `acc-Cont-Lft`, `LS-seg-22`). None is on this machine.
- Nothing about held-out v2.
- The fixture shows the route reads its documented law correctly. It does not
  show that any real Dev part needs it.

## Decision and reopen criterion (ADR-0008)

Kept: a fixture built from the documented law reaches the route through the
export seam and is read correctly, and its only measured adopters are
external. Retire it in Python and Rust only when the owner's run on the
submarine snapshot on `main` shows `composite-multiregion-decode` on 0 parts;
the retirement then drops this fixture with it.

## Sources

- Code: `src/catpart/geometry/composite.py` (`_decode_multiregion`,
  `decode_composite_store`), `port/src/geometry/composite.rs` (twins).
- `docs/evidence/marathon/w1b-progress.md`, `w10-progress.md`,
  `w17-progress.md` (the law and its submarine numbers).
- `docs/evidence/2026-11-29-phase4-fidelity-and-laws.md` §4 (the earlier
  firings census).
- `docs/evidence/data/dyn-813-n621-multiregion-route-dev.csv`.
