---
sources:
  - docs/evidence/data/dyn-843-container-kind-probe.csv
  - docs/evidence/data/dyn-843-container-kind-probe-summary.csv
  - docs/evidence/data/dyn-843-container-kind-probe-control.csv
---
# dyn-843: no pinned geometry kind in the dyn-151 CATSeeBodyCont / CATXDocLinkCont blocks (N-211, 2026-12-15)

**Status**: negative result, delivered as evidence (ADR-0008). Report only:
no `src/` change, no metric moves. Issue #809, map #798, parent #808.

## Question

dyn-151 ([note](2026-12-12-dyn-151-l2-store-probes.md)) found
`CATSeeBodyCont` among the blocks of 43 of its 46 parts and
`CATXDocLinkCont` in 3, "but neither located a store in this frame". The
`missing-geometry-store` message (dyn-125) cites "no validated nested stream
store in any CATXDocLinkCont/CATSeeBodyCont region". Is there a second store
location there that the shipped framing law misses: does any of those blocks
carry a pinned geometry kind once the framing requirement is dropped?

## Method (`scripts/triage/build_dyn843_container_kind_probe.py`)

Frame: the `CATSeeBodyCont` and `CATXDocLinkCont` rows of
`dyn-151-store-probes-blocks.csv`, one output row per (part, block). The 3
`CATXDocLinkCont` parts also carry a `CATSeeBodyCont` block, and 3 of the
dyn-151 parts (`CAA-Rod-Part`, `fou`, `CAAPriPocket`) carry neither block,
so they have no row here. Every
part is Dev (the builder refuses any other split before opening a file) and
its bytes are checked against the manifest sha256.

Looser framing law: the shipped locator
(`catpart.geometry.store.locate_store`) needs a `V5_CFV2` header or a
header-less `CB0001` catalog whose tail passes the N6 trailer laws, and then
reads only the store body. This probe drops all of that and scans the whole
B3 block region (`store.probe_region`, the same region dyn-151 measured; the
builder fails if a region length differs) for each pinned kind, accepted only
under the gate its committed decoder applies:

| Kind | Accepted when |
| --- | --- |
| `pool-group` | `10 24 04 ff ff 00 00 00` + `01 06` and the walked `05 08 01` records equal the count field (`pool.scan_pool_groups`, G2 P2g/P3) |
| `edge-group`, `trailer-opener`, `wrapper-other` | the same wrapper with sub-kind `01 02`, `ff ..` or anything else (the W8 markers) |
| `facet-record` | a facet record with `n > 0` from `facets.scan_facets` whose refs all fall inside the pool decoded from the same region |
| `seebody-node` | a `04 04 fd ff` node whose declared vertex region walks exact (`seebody_gp._node_at`) |
| `face-gp-subrecord` | a sub-record inside a `CATSurfacicRep` class record that passes the strict per-sub-record gate (`face_gp`) |
| `surface-head` | an `a5 03 34` class-`0x34` frame whose head parses (`surface.parse_surface_head`) |

Fail-closed: a gate that raises or refuses yields no kind. Facet records with
no pool to index, and raw marker counts (`04 04 fd ff` magic, bag-rep
tokens, `V5_CFV2`, `CB0001`), are reported in their own columns and never
decide the row. The row's `result` is `<kind> found at offset <X>` (first
accepted kind by absolute file offset) or `no pinned kind`.

Liveness control (`--control`): the same probe over the same two container
families in every Dev CATPart present locally, so a kind that fires there but
not in the frame shows the frame's result is not a dead detector.

## Results

All 46 blocks (43 `CATSeeBodyCont`, 3 `CATXDocLinkCont`, over 43 parts) read
**`no pinned kind`**. No kind reproduces on any part, so the issue's bar for a
`src/` change (a found kind on at least 2 parts) is not met.

What the blocks do carry:

- no `V5_CFV2` header and no `CB0001` catalog in any block region, which is
  why the shipped locator returned `none` on all 46;
- no `10 24 04 ff ff 00 00 00` wrapper, no facet-header candidate, no
  face-GP sub-record inside a `CATSurfacicRep` record and no `a5 03 34`
  frame;
- 50 raw `04 04 fd ff` node magics in 5 blocks (35 in
  `online/CAAScdStrUseCases/samples/grille/grid.CATPart`), none of which
  walks the compact see-body vertex-region law;
- 72 raw `CAT3DBagRep`/`CATSurfacicRep` tokens in 3 blocks (41 in the same
  `grid.CATPart` block, 24 in `CAAGsiCreateJoinSurface`), with no face-GP
  sub-record behind them.

The control probed 1,381 Dev CATParts (none absent; every file matched its
manifest sha256). In their 1,375 `CATSeeBodyCont` blocks the same probe
accepts `pool-group` in 79, `facet-record` in 46, `seebody-node` in 45 and
`face-gp-subrecord` in 9; in the 175 `CATXDocLinkCont` blocks it accepts
`pool-group` in 35 and `facet-record` in 14. None of those blocks is in the
frame. `surface-head` fires in neither container anywhere in Dev (the shipped
surface route reads `CATPrtCont`).

So the dyn-151 frame's `CATSeeBodyCont`/`CATXDocLinkCont` blocks are not a
second store location with a looser framing: they hold no payload of any
pinned kind, while the same detector finds every non-surface kind in other
Dev parts' blocks of the same families. The geometry these parts lack, if
any, is not in these blocks under the current decode families.

## Honest limits

- "No pinned kind" is relative to the decode families committed today. An
  unpinned encoding (for example whatever the `grid.CATPart` node magics and
  bag tokens frame) is not ruled out; it is the obvious next lead and needs a
  new law, not a looser frame.
- The region is the B3 region dyn-151 used (next valid block, outer dword8 or
  EOF). Bytes past the outer dword8 are the outer catalog, not probed here.
- Corpus figures come from the local Dev copy (1,744 of 1,751 Dev files
  present; the 7 absent are CATProducts, every CATPart is present) and do not
  replace the owner's fitness run (ADR-0003). Held-out v2 was not touched.

## Reopen criterion (ADR-0008)

Reopen when a new or widened decode family (a pinned law for the raw
`04 04 fd ff` nodes or the bag-rep tokens these blocks carry) is committed,
or a pinned kind's gate is loosened: re-run this probe and `--control`, and
a kind that then reads `<kind> found at offset <X>` in frame blocks of at
least 2 parts reopens the `src/` question (the issue's bar). A change of the dyn-151 B3 region
law (the builder fails if a region length differs) also reopens it.

## Data and reproduction

- `docs/evidence/data/dyn-843-container-kind-probe.csv` (46 block rows)
- `docs/evidence/data/dyn-843-container-kind-probe-summary.csv`
- `docs/evidence/data/dyn-843-container-kind-probe-control.csv`

```bash
python scripts/triage/build_dyn843_container_kind_probe.py --corpus-root <corpus-root>
python scripts/triage/build_dyn843_container_kind_probe.py --corpus-root <corpus-root> --control
python scripts/triage/build_dyn843_container_kind_probe.py --check   # CI-safe
```

Both builds take seconds on one CPU. `tests/test_dyn843_container_kind_probe.py`
pins the committed rows and control, and checks on a synthetic header-less
block that a walk-exact pool group is found where `locate_store` sees no
store, and that a group whose count field does not walk is refused.
