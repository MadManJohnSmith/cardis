# dyn-810: #50's documented negatives mapped onto today's 101 L2 failures (2026-12-14)

Issue #921 (N-706), parent #50; related epic #806.

## Question

#50 lists five classes closed at the Phase-4 close (fitness row
`20261113T231506Z-c2ab64`, L2 Dev 1,033/1,381 = 74.80%): 128 no-pool,
125 missing-locator, 12 composite UV, 58 empty-mesh, 25 not-manifold (Dev;
#50's 26 adds one held-out part). Today's frame cuts the failures
differently. For each of today's 101 Dev L2 failures: which #50 class did
the part belong to, or is it new since #50? And what reopens each class?

## Frame

Today's frame is dyn-129 (`docs/evidence/data/dyn-129-census.csv`, the
pinned accepted run `20261212T020324Z-9a461f`). No newer frame supersedes
it on `main @ 7582553`:

* `fitness/history.jsonl` has no accepted row after `20261212T020324Z-9a461f`;
* the later notes on these failures (dyn-151 store probes, dyn-804 display
  recount, the dyn-171 ... dyn-775 recount chain) all read the same 101
  rows; dyn-804 found today's export agreeing with it at `main @ c450940`;
* this note re-exported the 101 parts at `main @ 7582553` through the
  fitness L2 scorer (`--remeasure`, local Dev corpus with all 1,381 parts
  present): 0 of 101 moved (72 `empty-mesh`, 19 `missing-geometry-store`,
  10 `empty-geometry-store`). This is a local count; it does not replace
  the owner's fitness run (ADR-0003).

## Method and reproduce

The mapping is by file membership: a part takes the #50 class its sha256
had in the Phase-4 per-file census
(`docs/evidence/data/stage15-identity-export-files.csv`, Dev rows). #50's
`undecoded-variant` is split into no-pool (128) and composite UV (12) by
`docs/evidence/data/stage13-membership.csv`. A part that passed at the
Phase-4 close would be `new-since-50`. The builder also carries, per row,
#50's own sub-family (stage-13 token nodes: scene-graph directory vs
template-node layout; stage-12 `cb0001_hits`; stage-14 mechanism), today's
dyn-129 disposition, today's documented-negative label (the 44
reference-plane-only parts of `docs/evidence/data/reference-plane-only-parts.csv`
and the 4 non-CATPart stubs) and the #806 child that owns the row, by the
rule of #806's table (dyn-151 `evidence_class` for the store and no-E5
rows). The builder checks the frame before writing: 101 rows, the Phase-4
Dev rows equal the manifest's 1,381 Dev parts, the five Phase-4 counts equal
#50's, and the documented negatives are 44 + 4.

`scripts/triage/build_dyn810_p50_negative_map.py` writes
`docs/evidence/data/dyn-810-p50-negative-map.csv` (one row per failure,
with the reopen criterion of its #50 class in `p50_reopen_criterion`) and
the tables under Result; `--check` recomputes both from committed CSVs and
writes nothing.

```sh
python scripts/triage/build_dyn810_p50_negative_map.py
python scripts/triage/build_dyn810_p50_negative_map.py --check
PYTHONPATH=src python scripts/triage/build_dyn810_p50_negative_map.py \
    --remeasure --corpus-root /path/to/corpus/root
```

## Result

<!-- dyn-810:result-table:begin (written by the builder from the CSV; do not edit) -->
| p50 class | Phase-4 Dev | fail today | ref-plane-only | non-CATPart stub | open | #806 owners | #50 sub-family (today) |
|---|---|---|---|---|---|---|---|
| no-pool | 128 | 62 | 35 | 0 | 27 | #807:35 #808:5 #813:12 #819:8 #820:2 | scene-graph-directory:18 template-node-layout:44 |
| missing-locator | 125 | 38 | 9 | 4 | 25 | #807:9 #808:2 #810:16 #813:5 #819:2 | cb0001-catalog:34 other:4 |
| composite-uv | 12 | 1 | 0 | 0 | 1 | #813:1 | bad44bdf-residue:1 |
| empty-mesh | 58 | 0 | 0 | 0 | 0 | - | - |
| not-manifold | 25 | 0 | 0 | 0 | 0 | - | - |
| new-since-50 | - | 0 | 0 | 0 | 0 | - | - |
| total | 348 | 101 | 44 | 4 | 53 |  |  |

| p50 class | dyn-129 disposition | L2 class today | parts |
|---|---|---|---|
| no-pool | reference-plane-only | empty-mesh | 30 |
| no-pool | no-e5-geometry | empty-mesh | 12 |
| no-pool | store-ausente | empty-geometry-store | 10 |
| no-pool | e5-candidate-no-link | empty-mesh | 8 |
| no-pool | e5-candidate-0xf1 | empty-mesh | 2 |
| missing-locator | store-ausente | missing-geometry-store | 15 |
| missing-locator | reference-plane-only | empty-mesh | 9 |
| missing-locator | no-e5-geometry | empty-mesh | 8 |
| missing-locator | stub | missing-geometry-store | 4 |
| missing-locator | e5-candidate-no-link | empty-mesh | 2 |
| composite-uv | no-e5-geometry | empty-mesh | 1 |

| p50 class | reopen criterion (CSV column `p50_reopen_criterion`) |
|---|---|
| no-pool | committed byte evidence that the part carries a bounded surface the exporter can mesh: an E5 face reached through a class-1 link (#819), a parsed 0xf1 face (#820), or a payload in a container the shipped store probes do not bound, turned into a mesh (#808, #813); a reference-plane-only row reopens only if #807 finds a bounded face. Not effort: the 128 stores carry zero facet records (stage-13) |
| missing-locator | a locator that bounds a validated span with payload in a part that has none today (dyn-151 probes; second store location #809), or byte evidence that a CB0001 catalog body carries geometry (#810); a non-CATPart stub (manifest magic_ok=no) never reopens under L2, it is a denominator decision (dyn-129 options 1/2) |
| composite-uv | the shipped B-spline evaluator (src/catpart/geometry/surface.py::evaluate) yields the UV elements' coordinates on committed evidence; the re-test of the 12 is #922 |
| empty-mesh | closed in today's frame (0 of 58 fail); reopen only if an accepted fitness row fails one of the 58 again, as a regression |
| not-manifold | closed in today's frame (0 of 25 fail); reopen only if an accepted fitness row fails one of the 25 again, as a regression |
| new-since-50 | no rows: every one of today's failures already failed in a #50 class at the Phase-4 close; a future row here needs its own family evidence (ADR-0008) |
<!-- dyn-810:result-table:end -->

**Every one of today's 101 failures was already a #50 failure; 0 are new
since #50.** 62 come from no-pool, 38 from missing-locator and 1 from
composite UV. The empty-mesh (58) and not-manifold (25) classes have no
failing part today, and 11 of the 12 composite UV parts pass.

What changed since #50 is the explanation, not the population:

* 48 of the 101 are today's documented negatives: 44 reference-plane-only
  (35 no-pool + 9 missing-locator) and 4 non-CATPart stubs. The 4 stubs are
  exactly the 4 missing-locator parts outside #50's 121 CB0001 catalogs.
  Neither label exists in #50.
* 53 are open, each owned by a #806 child (#808: 7, #810: 16, #813: 18,
  #819: 10, #820: 2), and 44 of the 48 negatives sit under #807.
* The one composite UV failure is bad44bdf (`model/PalmDown5motors2.CATPart`),
  #50's "unpinnable residue", not the UV family itself; under #806 it is a
  no-E5 part with payload evidence (#813, its child #814).
* The dyn-129 dispositions cut across #50's classes: `store-ausente`,
  `no-e5-geometry`, `reference-plane-only` and `e5-candidate-no-link` each
  occur under both no-pool and missing-locator (second table).

## What this does NOT show

* Membership, not mechanism: a part keeps its Phase-4 class even where
  today's reason differs (a no-pool part that is now reference-plane-only).
  The map does not re-verify #50's byte claims for these parts.
* The held-out split is not covered: #50's held-out failures (4
  undecoded-variant, 1 not-manifold) are not mapped and no held-out file
  was opened (ADR-0005).
* The 2 dyn-129 census rows that fail L1 but are not L2 parts are outside
  the 101 and outside this map.
* The re-export is local and Dev-only; L2 moves only through an accepted
  fitness row (ADR-0001).

## Reopen criterion (ADR-0008)

Per #50 class, in the CSV column `p50_reopen_criterion` and the third
table above. This map itself is redone when an accepted fitness row
changes the set of Dev L2 failures (rerun the builder on the new frame's
census), or when a part appears that passed at the Phase-4 close and fails
now (`new-since-50`).

## Sources

- `docs/evidence/data/dyn-810-p50-negative-map.csv` (generated)
- `scripts/triage/build_dyn810_p50_negative_map.py`
- `docs/evidence/data/dyn-129-census.csv`
- `docs/evidence/data/stage15-identity-export-files.csv`
- `docs/evidence/data/stage13-membership.csv`
- `docs/evidence/data/stage13-elementspace-census.csv`
- `docs/evidence/data/stage12-noncomposite-census.csv`
- `docs/evidence/data/stage14-export-failures-census.csv`
- `docs/evidence/data/reference-plane-only-parts.csv`
- `docs/evidence/data/dyn-151-store-probes.csv`
- `docs/evidence/2026-11-13-phase4-close.md`
- `docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md`
- `docs/evidence/2026-12-13-dyn-804-n630-display-recount.md`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issues #50, #806, #921
